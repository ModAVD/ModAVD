"""release.yml from the first step to the last against a GitHub that is not there: its commits, branches and tags are a real
repository on this disk, its pull requests, runs and releases are lists. release-chain.ps1 is played by two commits; what it
does itself is in test-release-chain.ps1."""
import contextlib
import hashlib
import io
import itertools
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "scripts")]
import release_ci as ci
import release_on_github as flow
import release_records
import release_tools as release

APP = "modavd-release[bot]"
WORKFLOW = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
COMPONENTS = json.loads((HERE / "fixtures/components.resolved.fixture.json").read_text(encoding="utf-8"))
NOTES = "ModAVD {v}\n\n- fixed\n<!-- modavd:github-only -->\nWhat's new\n"
FILES = ("manifests/window.xml", "tools/build/window-source-lock.json", "tools/build/window-runtime-files.txt", "package/a.bat", "scripts/x.py",
         "tools/pubrel/x.py", "tools/local.ps1", *(f".github/workflows/{name}" for name in flow.FOLLOW))


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.autocrlf=false", *args],
                          check=True, capture_output=True, encoding="utf-8").stdout.strip()


def commit(repo, files, message="x"):
    for path, text in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text, encoding="utf-8", newline="\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return git(repo, "rev-parse", "HEAD")


class Hub:
    """GitHub. `bare` holds the refs; what a workflow does when it is started is in `started`."""

    def __init__(self, bare):
        self.bare, self.pulls, self.runs, self.releases, self.sent = bare, [], [], [], []
        self.ci, self.follow, self.draft_ok, self.change_draft, self.race = "success", "success", True, lambda made: None, lambda pull: None
        self.closed_issues = set()

    def ref(self, name):
        found = subprocess.run(["git", "-C", str(self.bare), "rev-parse", "--verify", "--quiet", f"refs/{name}^{{commit}}"],
                               capture_output=True, encoding="utf-8")
        return found.stdout.strip()

    def run(self, workflow, event, title, sha, branch, conclusion):
        made = {"id": len(self.runs) + 1, "path": f".github/workflows/{workflow}", "event": event, "display_title": title, "head_sha": sha,
                "head_branch": branch, "status": "completed", "conclusion": conclusion, "run_attempt": 1, "run_started_at": "2027-01-01T10:00:00Z",
                "html_url": f"https://example.invalid/runs/{len(self.runs) + 1}",
                "repository": {"full_name": flow.REPO}, "head_repository": {"full_name": flow.REPO}}
        self.runs.append(made)
        return made

    def open_pull(self, head, base, body):
        pull = {"number": len(self.pulls) + 1, "state": "open", "branch": head, "base": {"ref": base}, "body": body, "merged_at": None,
                "merged_by": None, "merge_commit_sha": None, "mergeable": True, "html_url": f"https://example.invalid/pull/{len(self.pulls) + 1}"}
        self.pulls.append(pull)
        self.run("check.yml", "pull_request", "x", self.ref(f"heads/{head}"), head, self.ci)
        return self.seen(pull)

    def seen(self, pull):
        if pull["state"] == "open":
            pull["head"] = {"sha": self.ref(f"heads/{pull['branch']}")}
        return dict(pull)

    def merge(self, number, sha, login):
        pull = self.pulls[number - 1]
        self.race(pull)
        assert self.seen(pull)["head"]["sha"] == sha, "HTTP 409: head changed"
        base = f"refs/heads/{pull['base']['ref']}"
        tree = git(self.bare, "merge-tree", "--write-tree", base, sha)
        merged = git(self.bare, "commit-tree", tree, "-p", base, "-p", sha, "-m", "merge")
        git(self.bare, "update-ref", base, merged)
        pull.update(state="closed", merged_at="2027-01-01T11:00:00Z", merged_by={"login": login}, merge_commit_sha=merged)

    def started(self, workflow, values):
        main = self.ref("heads/main")
        if workflow == "package-windows.yml":
            self.run(workflow, "workflow_dispatch", f"Package for Windows {values['version']} {values['content']}", main, "main", "success")
            return
        assert workflow == "release-draft.yml", workflow
        version = values["version"]
        self.drafted = values
        self.run(workflow, "workflow_dispatch", f"Release draft v{version}", main, "main", "success" if self.draft_ok else "failure")
        if self.draft_ok:
            files, _ = flow.package.recorded_files(version, json.loads(self.text(values["commit"], f"release/{version}.assets.json")),
                                                   self.text(values["commit"], f"release/{version}.SHA256SUMS.txt"))
            made = {"id": 9, "tag_name": f"v{version}", "draft": True, "name": f"ModAVD {version}", "prerelease": False,
                    "body": self.text(values["commit"], f"release/{version}.md"), "html_url": f"https://example.invalid/v{version}",
                    "assets": [{"name": n, "size": size, "digest": f"sha256:{digest}"} for n, (size, digest) in flow.draft.upload_list(files)[1].items()]}
            self.change_draft(made)
            self.releases.append(made)

    def text(self, ref, path):
        return git(self.bare, "show", f"{ref}:{path}") + "\n"

    def published(self, tag):
        for name in flow.FOLLOW:
            self.run(name, "release", "x", self.ref(f"tags/{tag}"), tag, self.follow)


class Client(flow.GitHub):
    """What one token may do: GITHUB_TOKEN reads and starts workflows, the app's token writes and sees drafts."""
    hub = None

    def __init__(self, token):
        self.token = token
        assert token in ("actions", "app"), token

    def get(self, path):
        hub, path = self.hub, path.removeprefix(f"repos/{flow.REPO}/")
        if m := re.fullmatch(r"actions/workflows/([a-z_.-]+)/runs\?event=(\w+)&per_page=100", path):
            return {"workflow_runs": [r for r in hub.runs if r["path"].endswith("/" + m[1]) and r["event"] == m[2]]}
        if m := re.fullmatch(r"actions/runs\?event=pull_request&head_sha=(\w+)&per_page=100", path):
            return {"workflow_runs": [r for r in hub.runs if r["event"] == "pull_request" and r["head_sha"] == m[1]]}
        if m := re.fullmatch(r"actions/runs/(\d+)", path):
            return hub.runs[int(m[1]) - 1]
        if m := re.fullmatch(r"actions/runs/(\d+)/artifacts\?per_page=100", path):
            run = hub.runs[int(m[1]) - 1]
            return {"artifacts": [{"name": f"ModAVD-{run['display_title'].split()[3]}-records", "created_at": "2027-01-01T10:09:00Z",
                                   "expired": run.get("expired", False), "digest": "sha256:" + "0" * 64}]}
        if m := re.fullmatch(r"branches/release%2F([\d.]+)", path):
            return {"commit": {"sha": hub.ref(f"heads/release/{m[1]}")}}
        raise AssertionError(path)

    def pages(self, path):
        hub, path = self.hub, path.removeprefix(f"repos/{flow.REPO}/")
        if path == "releases":
            return [r for r in hub.releases if self.token == "app" or not r["draft"]]
        m = re.fullmatch(r"pulls\?state=(open|closed)&head=ModAVD:([\w./-]+)&base=([\w./-]+)", path)
        return [{k: v for k, v in hub.seen(p).items() if k != "merged_by"} for p in hub.pulls
                if (p["state"], p["branch"], p["base"]["ref"]) == m.groups()]

    def pull(self, repo, number):
        return self.hub.seen(self.hub.pulls[number - 1])

    def ref_commit(self, repo, ref):
        if repo != flow.REPO:
            return next(r["commit"] for r in COMPONENTS["components"].values() if r["repo"] == repo)
        return self.hub.ref(ref)

    def release_by_tag(self, repo, tag):
        if repo != flow.REPO:
            return {"tag_name": tag, "draft": False, "prerelease": False}
        return next((r for r in self.hub.releases if r["tag_name"] == tag and not r["draft"]), None)

    def commit_tree(self, repo, sha):
        return git(self.hub.bare, "rev-parse", f"{sha}^{{tree}}")

    def compare_status(self, repo, base, head):
        def ancestor(a, b):
            return not subprocess.run(["git", "-C", str(self.hub.bare), "merge-base", "--is-ancestor", a, b], check=False).returncode
        return "ahead" if ancestor(base, head) else "diverged"

    def file_bytes(self, repo, path, ref):
        found = subprocess.run(["git", "-C", str(self.hub.bare), "show", f"{ref}:{path}"], capture_output=True, check=False)
        return None if found.returncode else found.stdout

    def issue(self, repo, number):
        return {"state": "closed" if number in self.hub.closed_issues else "open", "title": "t", "labels": []}

    def send(self, method, path, body):
        hub, path = self.hub, path.removeprefix(f"repos/{flow.REPO}/")
        hub.sent.append((method, path))
        if m := re.fullmatch(r"actions/workflows/([a-z.-]+)/dispatches", path):
            assert (method, body["ref"], self.token) == ("POST", "main", "actions")
            hub.started(m[1], body["inputs"])
            return
        assert self.token == "app", "GITHUB_TOKEN cannot write"
        if m := re.fullmatch(r"pulls/(\d+)/merge", path):
            assert (method, body["merge_method"]) == ("PUT", "merge")
            hub.merge(int(m[1]), body["sha"], APP)
        elif (method, path) == ("POST", "git/refs"):
            git(hub.bare, "update-ref", body["ref"], body["sha"], "")
        elif (method, path) == ("POST", "pulls"):
            return hub.open_pull(body["head"], body["base"], body["body"])
        elif (method, path) == ("PATCH", "releases/9"):
            assert body == {"draft": False} and hub.releases[-1]["draft"], "a published release is not changed"
            assert hub.ref("tags/" + hub.releases[-1]["tag_name"]), "without a tag GitHub would put one on main"
            hub.releases[-1]["draft"] = False
            hub.published(hub.releases[-1]["tag_name"])
        else:
            raise AssertionError((method, path))


class Release(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.repo, bare = self.root / "repo", self.root / "bare"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        head = commit(self.repo, {**{path: path for path in FILES}, **self.record_files("1.2.0")})
        git(self.repo, "tag", "v1.1.0")
        git(self.repo, "tag", "v1.2.0")
        git(self.repo, "branch", "release/1.2")
        subprocess.run(["git", "clone", "-q", "--bare", str(self.repo), str(bare)], check=True)
        git(self.repo, "remote", "add", "origin", str(bare))
        self.hub = Hub(bare)
        self.hub.releases = [{"id": 1, "tag_name": "v1.2.0", "draft": False}]
        self.base = head
        clock = itertools.count(0, 60)   # a minute passes each time somebody looks
        for patcher in (mock.patch.object(Client, "hub", self.hub), mock.patch.object(flow, "time", SimpleNamespace(sleep=lambda _: None, monotonic=lambda: next(clock))),
                        mock.patch.object(flow.release, "prepare_history", self.history),
                        mock.patch.dict(os.environ, {"GH_TOKEN": "actions", "RELEASE_TOKEN": "app", "GITHUB_STEP_SUMMARY": str(self.root / "summary.md")})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def history(self, args):
        tag = f"v1.2.{int(args.version[-1]) - 1}"
        release.save(Path(args.output) / tag / "changelog.json", [{"version": tag, "next_only": True, "min_updater": "1.0.0"}])

    def record_files(self, version, run="1"):
        packages = release_records.release_packages(version)
        kind = {p["file"]: {"platform": p["platform"], "full": p["full"]} for p in packages}
        digest = {n: hashlib.sha256((n + run).encode()).hexdigest() for n in release_records.release_files(version, packages)}
        table = {**COMPONENTS, "version": version}
        tags = {name: record["tag"] for name, record in table["components"].items()}
        issues = {"version": version, "manager": tags["manager"][1:], "components": tags, "issues": [
            {"issue": 7, "prs": ["ModAVD#5"], "kind": "close", "note": ""}, {"issue": 8, "prs": [], "kind": "hold", "note": "later"}]}
        return {f"release/{version}.{k}": v for k, v in {
            "md": NOTES.format(v=version), "SHA256SUMS.txt": "".join(f"{d}  {n}\n" for n, d in sorted(digest.items())),
            "assets.json": json.dumps({n: {"bytes": 5, "sha256": d, **kind.get(n, {})} for n, d in digest.items()}),
            "components.json": json.dumps(table), "issues.json": json.dumps(issues)}.items()}

    def step(self, *args, fails=None):
        """One step of the workflow. Returns its outputs."""
        output = self.root / "output.txt"
        output.write_text("", encoding="utf-8")
        args = [a if a != "OUT" else str(output) for a in args]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = flow.main(args, connect=Client)
        text = out.getvalue() + err.getvalue()
        if fails:
            self.assertEqual(code, 1, text)
            self.assertRegex(text, re.compile(fails, re.S))
        else:
            self.assertEqual(code, 0, text)
        return dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())

    def start(self, version="", **options):
        return self.step("start", f"--version={version}", "--repository", str(self.fetch()), "--history", str(self.root / "history"), "--login", APP, "--output", "OUT", **options)

    def fetch(self):
        """The checkout of a new run"""
        path = self.root / f"run-{len(list(self.root.glob('run-?')))}"
        subprocess.run(["git", "clone", "-q", str(self.hub.bare), str(path)], check=True)
        self.tools, self.checkout = path, path.with_name(path.name + "-release")
        return path

    def notes_commit(self):
        """What release-chain.ps1 -Until changelog commits: with its fixed name and date, the same commit every time"""
        git(self.tools, "worktree", "add", "-q", "-b", "release-prep/1.2.1", str(self.checkout), "origin/release/1.2")
        with mock.patch.dict(os.environ, {"GIT_AUTHOR_DATE": "2027-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2027-01-01T00:00:00Z"}):
            return commit(self.checkout, {"tools/pubrel/config/changelog.json": "1.2.1"})

    def release_pull(self, run):
        """What the rest of the chain does: the records, the push, the pull request"""
        with mock.patch.dict(os.environ, {"GIT_AUTHOR_DATE": "2027-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2027-01-01T00:00:00Z"}):
            head = commit(self.checkout, self.record_files("1.2.1", run))
        git(self.checkout, "push", "-q", "origin", "HEAD:refs/heads/release-prep/1.2.1")
        if not any(p["state"] == "open" for p in self.hub.pulls):
            self.hub.open_pull("release-prep/1.2.1", "release/1.2", f"text\r\nPackage-Run: {run}\r\n\r\nReviewed-Head: {head}\r\n")
        return head

    PLACES = ("start", "push", "package", "pull-request", "checks", "merge", "draft", "publish", "follow", "merge-back")

    def go(self, version="", until=None, **fails):
        """The steps of the workflow in its order, with its conditions; `until` is where the runner dies, after that step."""
        out = self.start(version, fails=fails.get("start"))
        if fails.get("start") or until == "start":
            return out
        version, done = out["version"], out["commit"]

        def do(name, *args):
            wrong = fails.get(name.replace("-", "_"))
            return self.step(name, "--version", version, *args, fails=wrong), bool(wrong) or until == name
        if not done:
            self.notes_commit()
            got, stop = do("push", "--checkout", str(self.checkout), "--output", "OUT")
            if stop:
                return
            got, stop = do("package", "--repository", str(self.tools), "--content", got["content"], "--output", "OUT")
            if stop:
                return
            self.release_pull(got["run"])
            if until == "pull-request" or do("checks", "--checkout", str(self.checkout))[1]:
                return
            got, stop = do("merge", "--checkout", str(self.checkout), "--output", "OUT")
            if stop:
                return
            done = got["commit"]
        for name, more in (("draft", ("--login", APP)), ("publish", ()), ("follow", ()), ("merge-back", ())):
            stop = do(name, *(() if name == "follow" else ("--commit", done)), *more)[1]
            if stop and (name != "follow" or until):   # what follows may fail: it is merged back all the same
                return
        return done

    def check_released(self, done):
        hub = self.hub
        self.assertEqual(hub.ref("tags/v1.2.1"), done)
        self.assertEqual([(r["tag_name"], r["draft"]) for r in hub.releases], [("v1.2.0", False), ("v1.2.1", False)])
        self.assertEqual([p["state"] for p in hub.pulls], ["closed", "closed"])
        git(hub.bare, "merge-base", "--is-ancestor", done, "main")
        self.assertEqual(len(git(hub.bare, "log", "-1", "--format=%P", "main").split()), 2, "a merge commit")
        self.assertEqual(sum(r["path"].endswith("package-windows.yml") for r in hub.runs), 1)
        self.assertEqual(sum(r["path"].endswith("release-draft.yml") for r in hub.runs), 1)
        self.assertEqual(hub.drafted, {"version": "1.2.1", "commit": done, "run": "1"})

    def test_from_start_to_end(self):
        done = self.go()
        self.check_released(done)
        self.hub.closed_issues = {7}
        self.step("report", "--version", "1.2.1", "--previous", "v1.2.0", "--commit", done, "--job", "success", "start=success", "merge-back=success")
        text = (self.root / "summary.md").read_text(encoding="utf-8")
        for part in ("## 发版 1.2.1", "发布了 ModAVD 1.2.1", "`ModAVD-1.2.1-win-x64.zip`", "- 没换", "#7（随这一版关，现在已关）", "#8（留到以后，现在开着）：later"):
            self.assertIn(part, text)

    def test_goes_on_after_every_step(self):
        for place in self.PLACES:
            with self.subTest(stopped_after=place):
                self.setUp()
                self.go(until=place)
                before = len(self.hub.sent)
                done = self.go("1.2.1" if place in ("publish", "follow", "merge-back") else "")
                self.check_released(done)
                if place == "merge-back":
                    self.assertEqual(len(self.hub.sent), before, "nothing is left to do")
                self.doCleanups()

    def test_a_finished_version_is_followed_by_the_next(self):
        self.go()
        self.assertEqual(self.start()["version"], "1.2.2")

    def test_an_unfinished_version_comes_first(self):
        self.go(until="publish")
        self.go(start="v1.2.1 还没做完.*版本号填 1.2.1")
        self.go("1.2.2", start="v1.2.1 还没做完")
        self.check_released(self.go("1.2.1"))

    def test_versions_that_are_not_next(self):
        for version, why in (("1.2.2", "只能发 1.2.1"), ("1.3.0", "只能发 1.2.1.*RELEASING"), ("1.1.9", "只能发"), ("v1.2.1", "X.Y.Z"), ("1.2.1\n", "X.Y.Z"),
                             ("1.2.0", "不是这样发的")):
            with self.subTest(version=version):
                self.go(version, start=why)
        self.assertEqual(self.hub.sent, [])

    def test_other_commits_on_the_branch(self):
        git(self.repo, "checkout", "-q", "-b", "other", "release/1.2")
        commit(self.repo, {"package/a.bat": "other"})
        git(self.repo, "push", "-q", "origin", "HEAD:refs/heads/release-prep/1.2.1")
        self.go(push="推不上 release-prep/1.2.1.*删掉这条分支")
        self.assertEqual(self.hub.sent, [])

    def test_the_release_branch_moves_on(self):
        self.go(until="package")
        git(self.repo, "checkout", "-q", "release/1.2")
        commit(self.repo, {"package/a.bat": "new"})
        git(self.repo, "push", "-q", "origin", "release/1.2")
        self.go(push="release/1.2 前进了")
        self.setUp()
        self.go(until="pull-request")
        git(self.repo, "checkout", "-q", "release/1.2")
        commit(self.repo, {"package/a.bat": "new"})
        git(self.repo, "push", "-q", "origin", "release/1.2")
        self.step("merge", "--version", "1.2.1", "--checkout", str(self.checkout), "--output", "OUT", fails="在做这一版的时候进了提交")
        self.assertFalse(self.hub.pulls[0]["merged_at"])

    def test_the_pull_request_changes(self):
        def push(_=None):
            git(self.repo, "fetch", "-q", "origin")
            git(self.repo, "checkout", "-q", "--detach", "origin/release-prep/1.2.1")
            commit(self.repo, {"package/a.bat": "sneaked in"})
            git(self.repo, "push", "-q", "origin", "HEAD:refs/heads/release-prep/1.2.1")
        self.go(until="pull-request")
        push()
        for name in ("checks", "merge"):
            self.step(name, "--version", "1.2.1", "--checkout", str(self.checkout), *(("--output", "OUT") if name == "merge" else ()), fails="有人动过它")
        self.setUp()
        self.hub.race = push   # after the last look, before the merge: the merge names the head
        self.go(until="checks")
        with self.assertRaisesRegex(AssertionError, "409"):
            self.step("merge", "--version", "1.2.1", "--checkout", str(self.checkout), "--output", "OUT")
        self.assertFalse(self.hub.pulls[0]["merged_at"])

    def test_checks_that_fail(self):
        self.hub.ci = "failure"
        self.go(checks="CI 没过.*Re-run failed jobs")
        self.assertFalse(self.hub.pulls[0]["merged_at"])
        self.hub.ci = self.hub.runs[-1]["conclusion"] = "success"   # somebody pressed it
        self.check_released(self.go())

    def test_checks_that_never_start_or_end(self):
        self.go(until="pull-request")
        for change in (lambda: self.hub.runs.__setitem__(slice(1, None), []), lambda: self.hub.run("check.yml", "pull_request", "x",
                       self.hub.ref("heads/release-prep/1.2.1"), "x", None).update(status="in_progress")):
            change()
            self.step("checks", "--version", "1.2.1", "--checkout", str(self.checkout), fails="等了 60 分钟.*CI 还没好")

    def test_a_merge_by_somebody_else_does_not_count(self):
        self.go(until="pull-request")
        self.hub.merge(1, self.hub.ref("heads/release-prep/1.2.1"), "contributor")
        self.go(start="不是这个工作流合的.*contributor")
        self.setUp()
        self.go(until="merge")
        self.hub.pulls[0]["body"] = "Package-Run: 1\nReviewed-Head: " + "0" * 40
        self.go(start="Reviewed-Head 不是合进去的头")

    def test_commits_after_the_release_pull_request(self):
        self.go(until="draft")
        git(self.repo, "fetch", "-q", "origin")
        git(self.repo, "checkout", "-q", "-B", "release/1.2", "origin/release/1.2")
        commit(self.repo, {"package/a.bat": "later"})
        done = self.hub.ref("heads/release/1.2")
        git(self.repo, "push", "-q", "origin", "release/1.2")
        self.step("publish", "--version", "1.2.1", "--commit", done, fails="合了以后又进了提交")
        self.go(start="又进了提交")
        self.assertFalse(self.hub.ref("tags/v1.2.1"))

    def test_a_draft_that_is_something_else(self):
        for change in (lambda d: d["assets"][0].update(digest="sha256:" + "0" * 64), lambda d: d["assets"][0].update(size=6), lambda d: d["assets"].pop(),
                       lambda d: d["assets"].append({"name": "x", "size": 1, "digest": "sha256:0"}), lambda d: d.update(body="x"), lambda d: d.update(name="x")):
            self.setUp()
            self.hub.change_draft = change
            with self.subTest():
                self.go(publish="not what was uploaded; delete it")
                self.assertFalse(self.hub.ref("tags/v1.2.1"))
                self.assertTrue(self.hub.releases[-1]["draft"])
                self.hub.releases.pop()   # deleted; the merged pull request and its package are still good
                self.hub.change_draft = lambda _: None
                self.go()
                self.assertFalse(self.hub.releases[-1]["draft"])

    def test_a_published_release_is_only_read(self):
        self.go(until="publish")
        self.hub.releases[-1]["assets"].pop()
        before = list(self.hub.sent)
        self.go("1.2.1", publish="published release .* stays as it is")
        self.assertEqual(self.hub.sent, before)

    def test_a_tag_that_is_somewhere_else(self):
        self.go(until="draft")
        done = self.hub.ref("heads/release/1.2")
        git(self.hub.bare, "update-ref", "refs/tags/v1.2.1", self.base)
        self.step("publish", "--version", "1.2.1", "--commit", done, fails="已经在 .* 上，不是发版提交")
        self.assertTrue(self.hub.releases[-1]["draft"])

    def test_a_draft_run_that_fails(self):
        self.hub.draft_ok = False
        self.go(draft="建草稿没成功.*把它删掉")
        self.hub.draft_ok = True
        self.go()
        self.assertFalse(self.hub.releases[-1]["draft"])

    def test_components_that_are_gone(self):
        self.go(until="draft")
        done = self.hub.ref("heads/release/1.2")
        with mock.patch.object(Client, "release_by_tag", lambda *_: None):
            self.step("publish", "--version", "1.2.1", "--commit", done, fails="不是公开的正式 Release")
        real = Client.ref_commit
        with mock.patch.object(Client, "ref_commit", lambda s, repo, ref: "0" * 40 if repo != flow.REPO else real(s, repo, ref)):
            self.step("publish", "--version", "1.2.1", "--commit", done, fails="发版记录里是")
        self.assertFalse(self.hub.ref("tags/v1.2.1"))

    def test_main_moves_on_before_the_merge_back(self):
        self.go(until="follow")
        git(self.repo, "checkout", "-q", "main")
        commit(self.repo, {"README.md": "new"})
        git(self.repo, "push", "-q", "origin", "main")
        self.check_released(self.go("1.2.1"))
        self.assertEqual(git(self.hub.bare, "show", "main:README.md"), "new")

    def test_a_conflict_with_main(self):
        self.go(until="follow")
        done = self.hub.ref("heads/release/1.2")
        opened = self.hub.open_pull
        self.hub.open_pull = lambda *a: {**opened(*a), **(self.hub.pulls[-1].update(mergeable=False) or {})}
        self.step("merge-back", "--version", "1.2.1", "--commit", done, fails="和 main 有冲突")
        self.hub.pulls[-1]["mergeable"] = True
        self.step("merge-back", "--version", "1.2.1", "--commit", done)
        self.assertEqual(len(self.hub.pulls), 2, "the open one is taken again")

    def test_what_follows_a_release_fails(self):
        self.hub.follow = "failure"
        done = self.go(follow="版本已经公开.*close-released-issues.*mirrorchyan_release.yml.*mirrorchyan_release_note.yml")
        self.check_released(done)   # and it is merged back all the same

    def test_one_package_for_one_commit(self):
        self.go(until="package")
        content = self.hub.ref("heads/release-prep/1.2.1")
        again = ("package", "--version", "1.2.1", "--repository", str(self.tools), "--content", content, "--output", "OUT")
        title = f"Package for Windows 1.2.1 {content}"
        self.hub.run("package-windows.yml", "workflow_dispatch", title, self.base, "main", "success")
        self.assertEqual(self.step(*again)["run"], "1", "the first one stays the one")
        self.hub.runs[0]["conclusion"] = "failure"
        self.assertEqual(self.step(*again)["run"], "2")
        self.hub.runs[1]["expired"] = True
        self.assertEqual(self.step(*again)["run"], "3", "a new one when the files are gone")
        self.hub.runs = self.hub.runs[:1]
        self.hub.run("package-windows.yml", "workflow_dispatch", title, self.base, "main", "success")["head_branch"] = "elsewhere"
        self.assertEqual(self.step(*again)["run"], "3", "only main counts")
        self.hub.runs = self.hub.runs[:1]
        git(self.repo, "checkout", "-q", "main")
        other = commit(self.repo, {"scripts/x.py": "other tools"})
        git(self.tools, "fetch", "-q", str(self.repo), other)
        self.hub.run("package-windows.yml", "workflow_dispatch", title, other, "main", "success")
        self.assertEqual(self.step(*again)["run"], "3", "and only these tools")

    def test_a_short_failure_of_github_does_not_end_a_wait(self):
        answers = iter([RuntimeError("GET x: HTTP 502 b''"), flow.urllib.error.URLError("reset"), None, "good"])

        def check():
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return answer
        self.assertEqual(flow.wait(check, 9, "it"), "good")
        with self.assertRaisesRegex(RuntimeError, "403"):
            flow.wait(mock.Mock(side_effect=RuntimeError("GET x: HTTP 403 b''")), 1, "it")

    def test_the_report_says_how_to_go_on(self):
        report = ("report", "--version", "1.2.1", "--previous", "v1.2.0", "--commit", "")
        names = re.findall(r"([a-z-]+)=\$\{\{ steps\.\1\.outcome \}\}", WORKFLOW)
        self.assertEqual(set(names), set(flow.NEXT))
        for i, name in enumerate(names):
            self.step(*report, "--job", "failure", *(f"{n}={'success' if j < i else 'failure' if j == i else 'skipped'}" for j, n in enumerate(names)))
            self.assertIn(flow.NEXT[name], (self.root / "summary.md").read_text(encoding="utf-8"))
        self.step(*report, "--job", "failure", *(f"{n}=skipped" for n in names))
        self.step(*report, "--dry-run", "--job", "success", *(f"{n}=success" for n in names))
        self.assertIn("这次是试跑", (self.root / "summary.md").read_text(encoding="utf-8"))


class Inputs(unittest.TestCase):
    """What has to be as the previous release left it, and that something is new."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.addCleanup(setattr, release, "HISTORY", release.HISTORY)
        self.root = Path(folder.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        engine = "e" * 64
        base = "\n".join(["## 新一代引擎（`patches/engine/`）", "", "| 新引擎版本 | 编成品的版本 | 成品 SHA-256 | goldfish 补丁目录 | QEMU 提交 | gfxstream 提交 |",
                          "| --- | --- | --- | --- | --- | --- |", f"| 1.2.0 | 1.2.0 | {engine} | g | q | x |", f"| 1.1.0 | 1.1.0 | {'1' * 64} | g | q | x |", ""])
        self.table = {**COMPONENTS, "version": "1.2.0"}
        commit(self.repo, {**{path: path for path in FILES}, "patches/BASE.md": base,
                           "tools/build/window-source-lock.json": '{"release_version": "1.2.0"}', "release/1.2.0.components.json": json.dumps(self.table)})
        git(self.repo, "tag", "v1.2.0")
        release.save(self.root / "engine.json", {"artifact": {"sha256": engine}})
        release.save(self.root / "window.json", {"version": "1.2.0"})
        self.choose(manager="v9.0.0")

    def choose(self, **tags):
        table = json.loads(json.dumps({**self.table, "version": "1.2.1"}))
        for name, tag in tags.items():
            table["components"][name].update(tag=tag, commit="9" * 40)
        release.save(self.root / "components.json", table)

    def inputs(self, fails=None, platforms=""):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = flow.main(["inputs", "--version", "1.2.1", "--repository", str(self.repo), "--base", "HEAD", "--previous", "v1.2.0", "--history", str(self.root),
                              "--engine-manifest", str(self.root / "engine.json"), "--window-manifest", str(self.root / "window.json"),
                              "--components", str(self.root / "components.json"), "--platforms", platforms])
        self.assertEqual(code, 1 if fails else 0, err.getvalue())
        self.assertRegex(err.getvalue() if fails else out.getvalue(), fails or "这一版换的")
        return out.getvalue()

    def test_a_new_component_is_enough(self):
        old = self.table["components"]["manager"]["tag"]
        self.assertIn(f"- ModAVD/ModAVDManager：{old} → v9.0.0", self.inputs())

    def test_nothing_new(self):
        self.choose()
        self.inputs("没有任何变化")
        commit(self.repo, {"changelog.d/a.fix.md": "说明\nnote\n"})
        self.inputs("没有任何变化")
        self.assertIn("带 linux-x64 的包", self.inputs(platforms="linux-x64"))
        commit(self.repo, {"package/a.bat": "new"})
        self.assertIn("随包文件改了 1 个", self.inputs())

    def test_another_engine_window_or_patch(self):
        release.save(self.root / "engine.json", {"artifact": {"sha256": "1" * 64}})
        self.inputs("登记的新引擎.*不是 v1.2.0 带的那份.*RELEASING")
        release.save(self.root / "engine.json", {"artifact": {"sha256": "e" * 64}})
        for version in ("1.2.1", "1.1.0"):
            release.save(self.root / "window.json", {"version": version})
            self.inputs(f"登记的窗口是 {version} 的")
        release.save(self.root / "window.json", {"version": "1.2.0"})
        for path in ("patches/engine/x/0001.patch", "manifests/window.xml", "tools/build/window-source-lock.json", "tools/build/window-runtime-files.txt"):
            commit(self.repo, {path: "new"})
            self.inputs("补丁或窗口登记在 v1.2.0 以后变了")
            git(self.repo, "reset", "-q", "--hard", "v1.2.0")

    def test_the_previous_release_reused_an_older_engine(self):
        record = self.root / "v1.2.0/1.2.0.engine-sources.json"
        release.save(record, {"artifact_sha256": "1" * 64})
        self.inputs("登记的新引擎")
        release.save(self.root / "engine.json", {"artifact": {"sha256": "1" * 64}})
        self.inputs()


class Workflow(unittest.TestCase):
    """What nobody would notice until a release."""

    def test_the_tokens(self):
        action = (ROOT / ".github/actions/release-token/action.yml").read_text(encoding="utf-8")
        self.assertRegex(action, r"uses: actions/create-github-app-token@[0-9a-f]{40} #")
        self.assertEqual(len(re.findall(r"uses: \./\.github/actions/release-token", WORKFLOW)), WORKFLOW.count("secrets."))
        self.assertNotIn("create-github-app-token", WORKFLOW)
        for name in ("package-windows.yml", "release-draft.yml"):
            text = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
            self.assertNotIn("environment:", text)
            self.assertNotIn("secrets.", text)

    def test_the_gate(self):
        self.assertIn("\npermissions: {}\n", WORKFLOW)
        self.assertIn("github.ref == 'refs/heads/main'", WORKFLOW)
        self.assertEqual(len(re.findall(r"^    environment: release\b", WORKFLOW, re.M)), len(re.findall(r"^    runs-on:", WORKFLOW, re.M)))
        self.assertNotRegex(WORKFLOW, r"run:[^\n]*\$\{\{")

    def test_the_names_it_looks_for(self):
        self.assertIn("run-name: Package for Windows ${{ inputs.version }} ${{ inputs.content }}\n",
                      (ROOT / flow.package.WORKFLOW).read_text(encoding="utf-8"))
        self.assertIn("run-name: Release draft v${{ inputs.version }}\n", (ROOT / ".github/workflows/release-draft.yml").read_text(encoding="utf-8"))
        self.assertIn("\n  pull_request:\n", (ROOT / flow.CHECKS).read_text(encoding="utf-8"))
        for name in flow.FOLLOW:
            self.assertRegex((ROOT / ".github/workflows" / name).read_text(encoding="utf-8"), r"\n  release:\n    types: \[published")
        self.assertIn("Package-Run: $($CiPackage.run)", (HERE / "release-chain.ps1").read_text(encoding="utf-8"))
        self.assertEqual(flow.PACKAGE_RUN.findall("x\nPackage-Run: 12\nPackage-Run: 0\n"), ["12"])


if __name__ == "__main__":
    unittest.main()
