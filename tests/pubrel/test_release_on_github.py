"""release.yml from the first step to the last against a GitHub that is not there: its commits, branches and tags are a real
repository on this disk, its pull requests, runs and releases are lists. release-chain.ps1 is played by two commits; what it
does itself is in test-release-chain.ps1."""
import contextlib
import hashlib
import http.client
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
import urllib.error
import zipfile

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parents[1]
PUBREL = ROOT / "tools/pubrel"
sys.path[:0] = [str(PUBREL), str(ROOT / "scripts"), str(TESTS)]
import release_ci as ci
import release_on_github as flow
import release_records
import release_tools as release
from test_engine_sources import base_md

WORKFLOW = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
COMPONENTS = json.loads((PUBREL / "fixtures/components.resolved.fixture.json").read_text(encoding="utf-8"))
NOTES = "ModAVD {v}\n\n- fixed\n<!-- modavd:github-only -->\nWhat's new\n"
FILES = ("manifests/window.xml", "tools/build/window-source-lock.json", "tools/build/window-runtime-files.txt", "package/a.bat", "scripts/x.py",
         "tools/pubrel/x.py", "tools/local.ps1", flow.package.WORKFLOW, *(f".github/workflows/{name}" for name in flow.FOLLOW))


def lock(version):
    return {flow.LOCK: json.dumps({"release_version": version})}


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
        self.ci, self.follow, self.draft_ok, self.returns_id = "success", "success", True, False
        self.change_draft = self.race = self.tagging = self.publishing = lambda _: None
        self.more_files = []   # of the packaging run, besides those for Windows
        self.closed_issues, self.community = set(), "sha256:" + "c" * 64
        self.unseen, self.asked = 0, {}   # how often a new run cannot be read yet

    def ref(self, name):
        found = subprocess.run(["git", "-C", str(self.bare), "rev-parse", "--verify", "--quiet", f"refs/{name}^{{commit}}"],
                               capture_output=True, encoding="utf-8")
        return found.stdout.strip()

    def run(self, workflow, event, title, sha, branch, conclusion, repo=flow.REPO):
        made = {"id": len(self.runs) + 1, "path": f".github/workflows/{workflow}", "event": event, "display_title": title, "head_sha": sha,
                "head_branch": branch, "status": "completed", "conclusion": conclusion, "run_attempt": 1, "run_started_at": "2027-01-01T10:00:00Z",
                "html_url": f"https://example.invalid/runs/{len(self.runs) + 1}",
                "repository": {"full_name": flow.REPO}, "head_repository": {"full_name": repo}}
        self.runs.append(made)
        return made

    def open_pull(self, head, base, body):
        pull = {"number": len(self.pulls) + 1, "state": "open", "branch": head, "base": {"ref": base}, "body": body, "merged_at": None,
                "merge_commit_sha": None, "mergeable": True, "html_url": f"https://example.invalid/pull/{len(self.pulls) + 1}"}
        pull["head"] = {"ref": head, "repo": {"full_name": flow.REPO}, "sha": self.ref(f"heads/{head}")}
        self.pulls.append(pull)
        clean = not subprocess.run(["git", "-C", str(self.bare), "merge-tree", "--write-tree", base, head], capture_output=True).returncode
        pull["mergeable"] = clean
        if clean:   # GitHub runs nothing for a pull request with conflicts
            self.run("check.yml", "pull_request", "x", self.ref(f"heads/{head}"), head, self.ci)
        return self.seen(pull)

    def seen(self, pull):
        if pull["state"] == "open":
            pull["head"]["sha"] = self.ref(f"heads/{pull['branch']}")
        return {**pull, "head": dict(pull["head"])}

    def merge(self, number, sha):
        pull = self.pulls[number - 1]
        self.race(pull)
        assert self.seen(pull)["head"]["sha"] == sha, "HTTP 409: head changed"
        base = f"refs/heads/{pull['base']['ref']}"
        tree = git(self.bare, "merge-tree", "--write-tree", base, sha)
        merged = git(self.bare, "commit-tree", tree, "-p", base, "-p", sha, "-m", "merge")
        git(self.bare, "update-ref", base, merged)
        pull.update(state="closed", merged_at="2027-01-01T11:00:00Z", merge_commit_sha=merged)

    def started(self, workflow, values):
        main = self.ref("heads/main")
        if workflow == "package-windows.yml":
            return self.run(workflow, "workflow_dispatch", f"Package for Windows {values['version']} {values['content']}", main, "main", "success")
        assert workflow == "release-draft.yml", workflow
        version = values["version"]
        self.drafted = values
        made_run = self.run(workflow, "workflow_dispatch", f"Release draft v{version}", main, "main", "success" if self.draft_ok else "failure")
        if self.draft_ok:
            files, _ = flow.package.recorded_files(version, json.loads(self.text(values["commit"], f"release/{version}.assets.json")),
                                                   self.text(values["commit"], f"release/{version}.SHA256SUMS.txt"))
            made = {"id": 9, "tag_name": f"v{version}", "draft": True, "name": f"ModAVD {version}", "prerelease": False,
                    "body": self.text(values["commit"], f"release/{version}.md"), "html_url": f"https://example.invalid/v{version}",
                    "assets": [{"name": n, "size": size, "digest": f"sha256:{digest}"} for n, (size, digest) in flow.draft.upload_list(files)[1].items()]}
            self.change_draft(made)
            self.releases.append(made)
        return made_run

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
            # Listed are all open pull requests of the branch, whichever of them started the run
            return {"workflow_runs": [{**r, "pull_requests": [{"number": p["number"]} for p in hub.pulls if p["state"] == "open" and p["branch"] == r["head_branch"]
                                                              and r["head_repository"]["full_name"] == flow.REPO]}
                                      for r in hub.runs if r["event"] == "pull_request" and r["head_sha"] == m[1]]}
        if m := re.fullmatch(r"actions/runs/(\d+)", path):
            if hub.unseen and hub.asked.setdefault(m[1], 0) < hub.unseen:
                hub.asked[m[1]] += 1
                raise ci.NotFound(path)
            return hub.runs[int(m[1]) - 1]
        if m := re.fullmatch(r"actions/runs/(\d+)/artifacts\?per_page=100", path):
            run = hub.runs[int(m[1]) - 1]
            if run.get("deleted"):
                raise ci.NotFound(path)
            version = run["display_title"].split()[3]
            names = [Path(n).stem for n in (*release_records.release_files(version, release_records.release_packages(version)), *hub.more_files)]
            return {"artifacts": [{"name": n, "id": run["id"], "created_at": "2027-01-01T10:09:00Z", "expired": run.get("expired", False),
                                   "digest": "sha256:" + "0" * 64} for n in (*names, f"ModAVD-{version}-records")]}
        if path == "releases/9" and self.token == "app":
            return hub.releases[-1]
        if m := re.fullmatch(r"git/commits/(\w{40})", path):
            return {"parents": [{"sha": sha} for sha in git(hub.bare, "log", "-1", "--format=%P", m[1]).split()]}
        raise AssertionError(path)

    def pages(self, path):
        hub, path = self.hub, path.removeprefix(f"repos/{flow.REPO}/")
        if path == "releases":
            return [r for r in hub.releases if self.token == "app" or not r["draft"]]
        m = re.fullmatch(r"pulls\?state=(open|closed)&head=ModAVD:([\w./-]+)&base=([\w./-]+)", path)
        return [hub.seen(p) for p in hub.pulls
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
            assert (method, body["ref"], self.token, body["return_run_details"]) == ("POST", "main", "actions", True)
            run = hub.started(m[1], body["inputs"])
            return {"workflow_run_id": run["id"], "html_url": run["html_url"]} if hub.returns_id else None
        assert self.token == "app", "GITHUB_TOKEN cannot write"
        if m := re.fullmatch(r"pulls/(\d+)/merge", path):
            assert (method, body["merge_method"]) == ("PUT", "merge")
            hub.merge(int(m[1]), body["sha"])
        elif (method, path) == ("POST", "git/refs"):
            git(hub.bare, "update-ref", body["ref"], body["sha"], "")
            hub.tagging(hub.releases[-1])
            return {"ref": body["ref"], "object": {"type": "commit", "sha": body["sha"]}}
        elif (method, path) == ("POST", "pulls"):
            return hub.open_pull(body["head"], body["base"], body["body"])
        elif (method, path) == ("PATCH", "releases/9"):
            assert set(body) == {"tag_name", "name", "body", "draft", "prerelease"} and hub.releases[-1]["draft"], "a published release is not changed"
            tag = hub.releases[-1]["tag_name"]
            assert hub.ref(f"tags/{tag}"), "without a tag GitHub would put one on main"
            assert body == {"tag_name": tag, "name": f"ModAVD {tag[1:]}", "body": hub.text(f"refs/tags/{tag}", f"release/{tag[1:]}.md"), "draft": False, "prerelease": False}, body
            hub.releases[-1].update(body)
            hub.publishing(hub.releases[-1])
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
        self.base = commit(self.repo, {**{path: path for path in FILES}, **lock("1.2.0"), flow.BASE: base_md("1.2.0"), **self.record_files("1.2.0")})
        git(self.repo, "tag", "v1.1.0")
        git(self.repo, "tag", "v1.2.0")
        git(self.repo, "branch", "release/1.2")
        subprocess.run(["git", "clone", "-q", "--bare", str(self.repo), str(bare)], check=True)
        git(self.repo, "remote", "add", "origin", str(bare))
        self.hub = Hub(bare)
        self.hub.releases = [{"id": 1, "tag_name": "v1.2.0", "draft": False}]
        self.manager, self.latest, self.unusable, self.files, self.change = COMPONENTS["components"]["manager"]["tag"], None, None, ["a"], "修好了 (#5)"
        self.version, self.line, self.previous, self.new_window = "1.2.1", "1.2", "v1.2.0", {}
        self.platforms = {}   # {platform: what release-chain.ps1 recorded about its package}
        clock = itertools.count(0, 60)   # a minute passes each time somebody looks
        for patcher in (mock.patch.object(Client, "hub", self.hub), mock.patch.object(flow, "time", SimpleNamespace(sleep=lambda _: None, monotonic=lambda: next(clock))),
                        mock.patch.object(flow.release, "prepare_history", self.history),
                        mock.patch.object(flow.package, "download", self.download),
                        mock.patch.object(flow.pins, "published_assets", lambda repo, tag, with_digests: {
                            f"{repo.split('/')[1]}-{tag[1:]}-win-x64.zip": self.hub.community, "x": None}),
                        mock.patch.dict(os.environ, {"GITHUB_RUN_ID": "77", "GITHUB_RUN_ATTEMPT": "1",
                                                       "GITHUB_SHA": "5" * 40, "GH_TOKEN": "actions", "RELEASE_TOKEN": "app", "GITHUB_STEP_SUMMARY": str(self.root / "summary.md")})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def history(self, args):
        tag = self.previous if args.version == self.version else f"v{self.version}"
        release.save(Path(args.output) / tag / "changelog.json", [
            {"version": tag}, {"version": "v1.1.0", "next_only": True, "min_updater": "1.0.0"}])   # the last one was not for Windows

    def summary(self):
        path = self.root / "summary.md"
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        path.unlink(missing_ok=True)
        return text

    def download(self, artifact, target):
        self.assertEqual(artifact["name"], flow.package.records_name(self.version))
        records = self.record_files(self.version, str(artifact["id"]))
        with zipfile.ZipFile(target, "w") as archive:
            archive.writestr(flow.package.SUMS, records[f"release/{self.version}.SHA256SUMS.txt"])

    def record_files(self, version, run="1", platforms=()):
        packages = release_records.release_packages(version) + [release_records.platform_package(version, p) for p in platforms]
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
        self.said = out.getvalue() + err.getvalue()
        if fails:
            self.assertEqual(code, 1, self.said)
            self.assertRegex(self.said, re.compile(fails, re.S))
        else:
            self.assertEqual(code, 0, self.said)
        return dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())

    def start(self, version="", **options):
        """A job of its own: a new checkout and work folder"""
        path = self.root / f"run-{len(list(self.root.glob('run-*')))}"
        self.tools, self.work = path / "tools", path / "rel"
        self.checkout = self.work / "ModAVD"
        subprocess.run(["git", "clone", "-q", str(self.hub.bare), str(self.tools)], check=True)
        git(self.tools, "remote", "add", "upstream", str(self.hub.bare))
        git(self.tools, "fetch", "-q", "upstream")
        return self.step("start", f"--version={version}", "--repository", str(self.tools), "--history", str(self.root / "history"), "--output", "OUT", **options)

    @contextlib.contextmanager
    def fixed_dates(self):
        with mock.patch.dict(os.environ, {"GIT_AUTHOR_DATE": "2027-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2027-01-01T00:00:00Z"}):
            yield

    def prepare(self):
        """What release-chain.ps1 -Until changelog leaves: with its fixed name and date, the same commit every time"""
        line = f"release/{self.line}" if self.hub.ref(f"heads/release/{self.line}") else "main"
        git(self.tools, "worktree", "add", "-q", "--detach", str(self.checkout), f"upstream/{line}")
        table = json.loads(json.dumps({**COMPONENTS, "version": self.version}))
        table["components"]["manager"]["tag"] = self.manager
        if self.latest:
            table["components"]["ime"]["latest"] = self.latest
        if self.unusable:
            table["components"]["community_flutter"].update(latest="v99.0.0", unusable=self.unusable)
        release.save(self.work / "components.resolved.json", table)
        for platform, record in self.platforms.items():
            release.save(self.work / f"platforms/{platform}.json", {"platform": platform, **record})
        release.save(self.work / "inputs.json", {"components": [["ModAVD/ModAVDManager", "v1.0.0", self.manager]], "files": self.files, "platforms": list(self.platforms),
                                                 "engine": "e" * 64, "window": "1.2.0", **self.new_window})
        release.save(self.work / "issues.planned.json", [{"Issue": 7, "Prs": ["ModAVD#5"], "Kind": "close", "Note": ""},
                                                         {"Issue": 8, "Prs": [], "Kind": "hold", "Note": "later"}])
        entry = {"version": f"v{self.version}", "changes": {"修复": [self.change]}, "changes_en": {"Fixed": ["Fixed it (#5)"]}, "component_updates": {}}
        with self.fixed_dates():
            commit(self.checkout, {"tools/pubrel/config/changelog.json": json.dumps([entry]), f"release/{self.version}.components.json": json.dumps(table),
                                   "tools/pubrel/config/changelog-held.json": json.dumps({f"v{self.version}": {"ModAVDManager": ["mac.fix.md"], "_auto_modavd": ["x"]}})})

    def release_pull(self, run):
        """What the rest of the chain does: the records, the push, the pull request"""
        with self.fixed_dates():
            head = commit(self.checkout, self.record_files(self.version, run))
        git(self.checkout, "push", "-q", "origin", f"HEAD:refs/heads/release-prep/{self.version}")
        body = f"text\r\nPackage-Run: {run}\r\n\r\nReviewed-Head: {head}\r\n"
        if self.new_window:
            body += f"Regression: pending head={head} run={run} attempt=1\r\n"
        if opened := [p for p in self.hub.pulls if p["state"] == "open" and p["base"]["ref"] == f"release/{self.line}"]:
            opened[0]["body"] = body
        else:
            self.hub.open_pull(f"release-prep/{self.version}", f"release/{self.line}", body)

    PLACES = ("push", "package", "pull-request", "checks", "merge", "draft", "publish", "merge-back", "follow")

    def plan(self, version="", dry_run=False, **fails):
        """The job that needs no approval"""
        out = self.start(version, fails=fails.get("start"))
        if fails.get("start"):
            return None
        if not out["commit"] and out["gate"] != "ready":
            self.prepare()
        shown = self.step("show", "--version", out["version"], "--previous", out["previous"], "--repository", str(self.tools), "--work", str(self.work),
                          "--output", "OUT", *["--dry-run"] * dry_run, fails=fails.get("show"))
        return None if fails.get("show") else (out["version"], shown["plan"])

    def go(self, version="", until=None, between=lambda: None, **fails):
        """Both jobs, with the conditions of the workflow; `until` is where the runner dies, after that step. `between` is what happens
        before somebody approves."""
        before = len(self.hub.sent)
        planned = self.plan(version, **fails)
        self.assertEqual(len(self.hub.sent), before, "nothing changes before the approval")
        if not planned:
            return None
        version, plan = planned
        between()
        out = self.start(version)
        done, gate = out["commit"], out["gate"]

        def do(name, *args):
            wrong = fails.get(name.replace("-", "_"))
            return self.step(name, "--version", version, *args, fails=wrong), bool(wrong) or until == name
        if not done and gate != "ready":
            self.prepare()
        with mock.patch.dict(os.environ, {"PLAN": plan}):
            if gate == "ready":
                self.assembled, stop = do("tested", "--repository", str(self.tools), "--checkout", str(self.checkout), "--output", "OUT")
                if stop:
                    return None
            elif do("agree", f"--commit={done}", "--work", str(self.work))[1]:
                return None
        if not done and gate != "ready":
            got, stop = do("push", "--checkout", str(self.checkout), "--output", "OUT")
            if stop:
                return None
            self.assembled, stop = do("package", "--repository", str(self.tools), "--content", got["content"], "--output", "OUT")
            if stop:
                return None
            self.release_pull(self.assembled["run"])
            if until == "pull-request":
                return None
        if not done:
            if do("checks", "--checkout", str(self.checkout))[1]:
                return None
            if gate == "make":
                do("hand-over", "--checkout", str(self.checkout), "--run", self.assembled["run"], "--attempt", self.assembled["attempt"])
                return None
            got, stop = self.merge(fails.get("merge")), bool(fails.get("merge")) or until == "merge"
            if stop:
                return None
            done = got["commit"]
        if out["engine"] == "true" and do("sources", "--previous", out["previous"], "--commit", done, "--repository", str(self.tools), "--work", str(self.work / "engine"))[1]:
            return None
        if do("draft", "--commit", done)[1]:
            return None
        published, stop = do("publish", "--commit", done, "--output", "OUT")
        if until == "publish" or published.get("public") != "true":
            return None
        back = do("merge-back", "--commit", done)[1]
        if until == "merge-back":
            return None
        if not stop:
            do("follow")
        return None if back else done

    def merge(self, fails=None):
        return self.step("merge", "--version", self.version, "--checkout", str(self.checkout), "--run", self.assembled["run"], "--attempt", self.assembled["attempt"],
                         "--output", "OUT", fails=fails)

    def move(self, branch="release/1.2", files=None):
        """Somebody else merges something"""
        git(self.repo, "fetch", "-q", "origin")
        git(self.repo, "checkout", "-q", "--detach", f"origin/{branch}")
        made = commit(self.repo, files or {"package/a.bat": f"new {len(self.hub.runs)}"})
        git(self.repo, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")
        return made

    def check_released(self, done, pulls=2, packages=1):
        hub = self.hub
        self.assertEqual(hub.ref(f"tags/v{self.version}"), done)
        self.assertEqual([(r["tag_name"], r["draft"]) for r in hub.releases], [("v1.2.0", False), (f"v{self.version}", False)])
        self.assertEqual([p["state"] for p in hub.pulls], ["closed"] * pulls)
        git(hub.bare, "merge-base", "--is-ancestor", done, "main")
        self.assertEqual(len(git(hub.bare, "log", "-1", "--format=%P", "main").split()), 2, "a merge commit")
        self.assertEqual(sum(r["path"].endswith("package-windows.yml") for r in hub.runs), packages)
        self.assertEqual({k: hub.drafted[k] for k in ("version", "commit")}, {"version": self.version, "commit": done})

    def report(self, done, *more, **options):
        self.step("report", "--version", self.version, "--previous", "v1.2.0", f"--commit={done or ''}", *more, **options)
        return self.summary()

    # ---- the whole way

    def test_from_start_to_end(self):
        for returns_id in (False, True):   # the API may or may not say which run a dispatch started
            self.setUp()
            self.hub.returns_id = returns_id
            done = self.go()
            self.check_released(done)
        self.hub.closed_issues = {7}
        self.summary()
        text = self.report(done, "--job", "success", "start=success", "merge-back=success")
        for part in ("### 发布了 ModAVD 1.2.1", "`ModAVD-1.2.1-win-x64.zip`", "- 没换", "#7（随这一版关，现在已关）：ModAVD#5", "#8（留着，不关，现在开着）：later"):
            self.assertIn(part, text)
        self.assertNotIn("怎么接着做", text)
        self.assertEqual(flow.issue_lines([{"issue": 7, "prs": ["ModAVD#5", "ModAVD#6"], "kind": "close", "note": "ModAVD/ModAVD#4 还没进 release/1.2。"}]),
                         ["- #7（随这一版关）：ModAVD#5、ModAVD#6；ModAVD/ModAVD#4 还没进 release/1.2。"])

    def test_goes_on_after_every_step(self):
        for place in self.PLACES:
            with self.subTest(stopped_after=place):
                self.setUp()
                self.go(until=place)
                before = len(self.hub.sent)
                done = self.go("1.2.1" if place in ("publish", "merge-back", "follow") else "")
                self.check_released(done)
                if place in ("merge-back", "follow"):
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
        for version, why in (("1.2.2", "只能发 1.2.1"), ("1.3.0", "登记表里还没有为 1.3.0 编的引擎：先上传、登记.*RELEASING"), ("2.0.0", "只能发 1.2.1.*RELEASING"), ("1.1.9", "只能发"), ("v1.2.1", "X.Y.Z"), ("1.2.1\n", "X.Y.Z"),
                             ("1.1.0", "早就发过了"), ("1.2.0", "没有这个工作流的发版 PR.*先把 release/1.2 用合并提交并回 main")):
            with self.subTest(version=version):
                self.go(version, start=why)
        self.assertEqual(self.hub.sent, [])

    # ---- what is approved

    def test_the_summary_shows_what_would_be_released(self):
        self.manager, self.latest = "v9.0.0", "v7.0.0"
        head = self.move(files={"package/a.bat": "new"})
        _, plan = self.plan()
        text = self.summary()
        for part in ("## 要发的版本：1.2.1", "上一版 v1.2.0", f"- ModAVD/ModAVDHostIME 钉在 {COMPONENTS['components']['ime']['tag']}，最新是 v7.0.0", "- ModAVD/ModAVDManager：v1.0.0 → v9.0.0", f"现在的头 `{head}`", "### 改了的随包文件：1 个\n\n- a\n", f"- `{head[:7]}` x（t）",
                     f"[全部改动](https://github.com/ModAVD/ModAVD/compare/v1.2.0...{head})", f"main 的 `{'5' * 40}`，[和 v1.2.0 比改了什么](https://github.com/ModAVD/ModAVD/compare/v1.2.0...{'5' * 40})",
                     f"- ModAVD/ModAVD-NuxtUI：`{self.hub.community}`", "issue 名单在开发版 PR 时再定一次",
                     "- 修好了 (#5)", "- Fixed it (#5)", "- ModAVDManager：mac.fix.md", "- #7（随这一版关）：ModAVD#5", "- #8（留着，不关）：later", "窗口沿用 1.2.0", "### 批准以后"):
            self.assertIn(part, text)
        for part in ("_auto_modavd", "做到一半", "沿用上次推到"):
            self.assertNotIn(part, text)
        self.assertEqual(json.loads(plan)["components"]["ModAVD/ModAVDManager"], "v9.0.0")

    def test_the_summary_says_when_a_community_interface_stays_behind(self):
        self.unusable = "a.zip lacks <b>ModAVD.exe</b>"
        self.plan()
        text, tag = self.summary(), COMPONENTS["components"]["community_flutter"]["tag"]
        self.assertIn(f"- **ModAVD/ModAVD-FlutterUI 用 {tag}，最新的 v99.0.0 放不进 full 包**：", text)
        self.assertNotIn("<b>", text)
        self.assertNotIn("ModAVD-FlutterUI 钉在", text)

    def test_the_summary_says_how_far_an_earlier_run_got(self):
        for place, where, left in (("push", "推过 `release-prep/1.2.1`", "拼包"), ("pull-request", "发版 PR [#1]", "等 CI、合并"), ("merge", "合了，还没公开", "建草稿"),
                                   ("publish", "已经公开，还没并回 main", "并回 main → 等关 issue"), ("merge-back", "也并回了 main", "等关 issue")):
            with self.subTest(place=place):
                self.setUp()
                self.go(until=place)
                self.summary()
                self.plan("1.2.1")
                text = self.summary()
                self.assertRegex(text, re.escape(where))
                self.assertIn(f"依次：{left}", text)
                self.assertIn("修好了 (#5)" if place in ("push", "pull-request") else "What's new", text)
                self.assertEqual("issue 名单在开发版 PR 时再定一次" in text, place == "push")

    def test_a_dry_run_shows_the_same_and_asks_for_nothing(self):
        self.plan(dry_run=True)
        self.assertNotIn("批准以后", self.summary())
        text = self.report("", "--dry-run", "--job", "failure", "start=success", "rehearse=failure")
        self.assertIn("仍然勾「试跑」", text)
        self.assertNotIn("再批准一次", text)
        self.assertIn("没有验到的：取应用的令牌", text)
        self.go(until="merge")
        self.summary()
        self.plan(dry_run=True)
        self.assertIn("没有可验的", self.summary())

    def test_components_that_were_pushed_earlier(self):
        self.go(until="push")
        self.start()
        self.prepare()
        (self.work / "components.pushed.json").write_text("{}", encoding="utf-8")
        now = {name: {"repo": r["repo"], "tag": "v9.9.9" if name == "ime" else r["tag"]} for name, r in COMPONENTS["components"].items()}
        self.summary()
        with mock.patch.object(flow.pins, "resolve_records", lambda policy, names: now):
            self.step("show", "--version", "1.2.1", "--previous", "v1.2.0", "--repository", str(self.tools), "--work", str(self.work), "--output", "OUT")
        text = self.summary()
        self.assertIn("组件沿用上次推到", text)
        self.assertIn("要换就关掉它的发版 PR、删掉这条分支", text)
        self.assertIn("ModAVD/ModAVDHostIME 已经有 v9.9.9，这一版带的还是 v", text)
        self.assertEqual(text.count("已经有 v"), 1)

    def test_something_changes_before_the_approval(self):
        def newer():
            self.manager = "v9.0.0"

        def replaced():
            self.hub.community = "sha256:" + "d" * 64

        def pinned():
            self.latest = "v7.1.0"
        for between, why in ((newer, "ModAVD/ModAVDManager 从 v1.0.0 变成 v9.0.0"), (self.move, "release/1.2 从 .* 前进到 "),
                             (replaced, "ModAVD/ModAVD-FlutterUI 的附件被换过：sha256:c+ 变成 sha256:d+；ModAVD/ModAVD-NuxtUI 的附件被换过"),
                             (pinned, "ModAVD/ModAVDHostIME 用的是 v.*，它的最新版从 v7.0.0 变成 v7.1.0")):
            self.setUp()
            self.latest = "v7.0.0"
            self.go(between=between, agree=f"和批准时看到的不一样了：{why}.*还什么都没推")
            self.assertEqual(self.hub.sent, [])
        pin = lambda digit, tag="package-linux-x64-1": {"repo": "ModAVD/Port", "tag": tag, "files": {"ModAVD-linux-x64.tar.gz": digit * 64}}
        versioned = {**pin("3"), "files": {"ModAVD-1.2.1-linux-x64.tar.gz": {"bytes": 5, "sha256": "3" * 64}}}
        for first, then, why in (({"registered": pin("1")}, {"registered": pin("2")}, "换了登记"), ({"registered": pin("1")}, {"registered": pin("1", "moved")}, "换了登记"),
                                 ({"registered": pin("1")}, None, "这次不带了"), (None, {"registered": pin("1")}, "现在要带"),
                                 (versioned, {**versioned, "files": {"ModAVD-1.2.1-linux-x64.tar.gz": {"bytes": 5, "sha256": "4" * 64}}}, "换了登记")):
            self.setUp()
            self.platforms = {"linux-x64": first} if first else {}
            self.go(between=lambda: setattr(self, "platforms", {"linux-x64": then} if then else {}), agree=f"linux-x64 的包{why}.*还什么都没推")
            self.assertEqual(self.hub.sent, [])
        self.setUp()
        self.go(until="pull-request")
        before = len(self.hub.sent)
        self.go(between=lambda: self.hub.merge(1, self.hub.ref("heads/release-prep/1.2.1")), agree="批准的时候发版 PR 还没合，现在合在")
        self.assertEqual(len(self.hub.sent), before)

    # ---- until the merge

    def test_other_commits_on_the_branch(self):
        git(self.repo, "checkout", "-q", "-b", "other", "release/1.2")
        commit(self.repo, {"package/a.bat": "other"})
        git(self.repo, "push", "-q", "origin", "HEAD:refs/heads/release-prep/1.2.1")
        self.go(show="接不上了.*删掉这条分支")
        self.setUp()   # between the approval and the push
        self.go(until="agree")
        git(self.repo, "push", "-q", "origin", f"{commit(self.repo, {'package/a.bat': 'other'})}:refs/heads/release-prep/1.2.1")
        self.step("push", "--version", "1.2.1", "--checkout", str(self.checkout), "--output", "OUT", fails="推不上 release-prep/1.2.1.*删掉这条分支.*同一个版本号（1.2.1）")
        self.assertEqual(self.hub.sent, [])

    def test_the_release_branch_moves_on(self):
        self.go(until="package")
        self.move()
        self.go(show="release-prep/1.2.1 接不上了：release/1.2 或.*关掉它的发版 PR（有的话）、删掉这条分支")   # before anybody approves
        git(self.hub.bare, "update-ref", "-d", "refs/heads/release-prep/1.2.1")
        self.check_released(self.go(), packages=2)
        self.setUp()
        self.go(until="pull-request")
        self.move()
        self.merge(fails="在做这一版的时候进了提交")
        self.assertFalse(self.hub.pulls[0]["merged_at"])

        self.setUp()   # after everything was checked, right before the merge
        self.go(until="checks")
        real = Client.release_by_tag
        moved = []

        def move(client, repo, tag):
            if not moved:
                moved.append(self.move())
            return real(client, repo, tag)
        with mock.patch.object(Client, "release_by_tag", move):
            self.merge(fails="在做这一版的时候进了提交")
        self.assertFalse(self.hub.pulls[0]["merged_at"])

    def test_the_pull_request_changes(self):
        def push(_=None):
            self.move("release-prep/1.2.1", {"package/a.bat": "sneaked in"})
        self.go(until="pull-request")
        push()
        self.step("checks", "--version", "1.2.1", "--checkout", str(self.checkout), fails="有人动过它")
        self.merge(fails="有人动过它")
        self.setUp()
        self.hub.race = push   # after the last look, before the merge: the merge names the head
        self.go(until="checks")
        with self.assertRaisesRegex(AssertionError, "409"):
            self.merge()
        self.assertFalse(self.hub.pulls[0]["merged_at"])

    def test_checks_that_fail(self):
        self.hub.ci = "failure"
        self.go(checks="CI 没过.*Re-run failed jobs.*不要自己合并")
        self.assertFalse(self.hub.pulls[0]["merged_at"])
        self.hub.ci = self.hub.runs[-1]["conclusion"] = "success"   # somebody pressed it
        self.check_released(self.go())

    def test_checks_of_another_pull_request(self):
        look = lambda: ("checks", "--version", "1.2.1", "--checkout", str(self.checkout))
        for repo, branch in (("somebody/ModAVD", "release-prep/1.2.1"), (flow.REPO, "elsewhere")):
            self.setUp()
            self.go(until="pull-request")
            head = self.hub.ref("heads/release-prep/1.2.1")
            self.hub.run("check.yml", "pull_request", "x", head, branch, "action_required", repo)
            self.step(*look())
            self.hub.runs[-2]["conclusion"] = "failure"
            self.hub.runs[-1]["conclusion"] = "success"
            self.step(*look(), fails="CI 没过")

    def test_the_branch_has_another_pull_request_that_stays_open(self):
        self.go(until="checks")
        self.hub.open_pull("release-prep/1.2.1", "main", "")
        done = self.go()
        self.assertEqual(self.hub.ref("tags/v1.2.1"), done)
        self.assertEqual([p["state"] for p in self.hub.pulls], ["closed", "open", "closed"])

    def test_a_new_run_cannot_be_read_at_once(self):
        self.hub.returns_id, self.hub.unseen = True, 3
        self.check_released(self.go())
        self.assertEqual(self.hub.asked, {"1": 3, "3": 3}, "the package and the draft")

    def test_which_runs_are_the_checks(self):
        def run(workflow, conclusion, **more):
            self.hub.run(workflow, "pull_request", "x", self.hub.ref("heads/release-prep/1.2.1"), "release-prep/1.2.1", conclusion).update(more)
        for runs, why in ((lambda: run("other.yml", "success"), "CI 还没好"),   # check.yml is missing
                          (lambda: (run("check.yml", "success"), run("other.yml", None, status="in_progress")), "CI 还没好"),
                          (lambda: run("check.yml", "cancelled"), "CI 没过"), (lambda: (run("check.yml", "success"), run("check.yml", "failure")), "CI 没过"),
                          (lambda: (run("check.yml", "failure"), run("check.yml", "success"), run("other.yml", "skipped")), None)):
            self.setUp()
            self.go(until="pull-request")
            del self.hub.runs[1:]
            runs()
            self.step("checks", "--version", "1.2.1", "--checkout", str(self.checkout), fails=why)

    def test_the_tools_change_while_the_pull_request_is_open(self):
        self.hub.ci = "failure"
        self.go(checks="CI 没过")
        self.hub.ci = "success"
        self.move("main", {"tools/pubrel/x.py": "fixed"})
        self.go(show="接不上了.*发版工具后来变过")
        self.assertEqual(sum(r["path"].endswith("package-windows.yml") for r in self.hub.runs), 1)
        self.hub.pulls[0]["state"] = "closed"
        git(self.hub.bare, "update-ref", "-d", "refs/heads/release-prep/1.2.1")
        self.check_released(self.go(), pulls=3, packages=2)

    def test_the_tools_change_after_the_pull_request_was_closed(self):
        self.hub.ci = "failure"
        self.go(checks="CI 没过")
        self.hub.pulls[0]["state"] = "closed"
        self.move("main", {"tools/pubrel/x.py": "fixed"})
        self.go(show="接不上了")
        self.assertEqual(sum(r["path"].endswith("package-windows.yml") for r in self.hub.runs), 1)

    def test_the_text_of_the_open_pull_request_is_made_anew(self):
        self.go(until="pull-request")
        self.hub.pulls[0]["body"] = None
        self.check_released(self.go())

    def test_the_issues_of_a_merge_that_did_not_count(self):
        self.go(until="merge")
        self.hub.runs[0]["deleted"] = True
        self.go(until="push")   # on top of the old records
        self.summary()
        self.plan()
        self.assertIn("issue 名单在开发版 PR 时再定一次", self.summary())
        self.go(until="pull-request")
        self.summary()
        self.plan()
        self.assertNotIn("issue 名单在开发版 PR 时再定一次", self.summary())

    def test_checks_that_never_start_or_end(self):
        self.go(until="pull-request")
        for change in (lambda: self.hub.runs.__setitem__(slice(1, None), []), lambda: self.hub.run("check.yml", "pull_request", "x",
                       self.hub.ref("heads/release-prep/1.2.1"), "release-prep/1.2.1", None).update(status="in_progress")):
            change()
            self.step("checks", "--version", "1.2.1", "--checkout", str(self.checkout), fails="等了 60 分钟.*CI 还没好")

    def test_everything_is_checked_before_the_merge(self):
        def body(text):
            self.hub.pulls[0]["body"] = self.hub.pulls[0]["body"].replace("Package-Run: 1", text)

        def broken(files):
            """A release commit that is wrong in itself"""
            real = self.record_files
            return mock.patch.object(self, "record_files", lambda version, run="1": {**real(version, run), **files})
        for change, why in ((lambda: self.hub.runs[0].update(run_attempt=2), "点了 Re-run.*关掉发版 PR #1"), (lambda: self.hub.runs[0].update(expired=True), "has expired"),
                            (lambda: self.hub.runs[0].update(deleted=True), "NotFound"), (lambda: body("Package-Run: 2"), "这次认领的是 1"),
                            (lambda: body(""), "有 0 行"), (lambda: body("Package-Run: 1\r\nPackage-Run: 1"), "有 2 行"),
                            (lambda: body("x\r\nReviewed-Head: " + "0" * 40), "Reviewed-Head 不是")):
            with self.subTest(why=why):
                self.setUp()
                self.go(until="checks")
                change()
                self.merge(fails=why)
                self.assertFalse(self.hub.pulls[0]["merged_at"])
        for files, why in (({"release/1.2.1.md": "x"}, "没有 <!-- modavd:github-only"), ({"release/1.2.1.issues.json": "{}"}, "issues.json"),
                           ({"release/1.2.1.SHA256SUMS.txt": "x"}, "SHA256SUMS"), ({f".github/workflows/{flow.FOLLOW[1]}": ""}, None)):
            with self.subTest(files=files):
                self.setUp()
                with broken(files):
                    self.go(until="checks")
                if why:
                    self.merge(fails=why)
                    self.assertFalse(self.hub.pulls[0]["merged_at"])
        self.setUp()
        self.go(until="checks")
        with mock.patch.object(Client, "release_by_tag", lambda *_: None):
            self.merge(fails="不是公开的正式 Release")
        real = Client.ref_commit
        with mock.patch.object(Client, "ref_commit", lambda s, repo, ref: "0" * 40 if repo != flow.REPO else real(s, repo, ref)):
            self.merge(fails="发版记录里是")
        real_file = Client.file_bytes
        with mock.patch.object(Client, "file_bytes", lambda s, repo, path, ref: None if path.endswith(flow.FOLLOW[1]) else real_file(s, repo, path, ref)):
            self.merge(fails="发布时不会触发它")
        self.assertFalse(self.hub.pulls[0]["merged_at"])
        self.merge()

    def test_notes_may_have_any_brackets(self):
        real = self.record_files
        with mock.patch.object(self, "record_files", lambda version, run="1": {
                k: v.replace("- fixed", "- 修复【签到】点不开") if k.endswith(".md") else v for k, v in real(version, run).items()}):
            self.check_released(self.go())

    # ---- after the merge

    def test_somebody_else_merges(self):
        self.go(until="pull-request")
        self.hub.merge(1, self.hub.ref("heads/release-prep/1.2.1"))
        self.check_released(self.go())
        for change, why in ((lambda: self.hub.runs[-1].update(conclusion="failure"), "已经合了，它的 CI 没过"),
                            (lambda: self.hub.runs[-1].update(status="in_progress", conclusion=None), "已经合了，它的 CI 还没跑完"),
                            (lambda: self.hub.pulls[0].update(body="Package-Run: 1\nReviewed-Head: " + "0" * 40), "Reviewed-Head 不是合进去的头"),
                            (lambda: self.hub.pulls[0].update(body=self.hub.pulls[0]["body"].replace("Package-Run", "x")), "有 0 行"),
                            (lambda: self.hub.pulls[0]["head"]["repo"].update(full_name="somebody/ModAVD"), "Reviewed-Head 不是")):
            with self.subTest(why=why):
                self.setUp()
                self.go(until="pull-request")
                self.hub.merge(1, self.hub.ref("heads/release-prep/1.2.1"))
                change()
                before = len(self.hub.sent)
                self.go(start=why)
                self.assertEqual(len(self.hub.sent), before)

    def test_merged_with_checks_that_really_fail(self):
        self.hub.ci = "failure"
        self.go(checks="CI 没过")
        self.hub.merge(1, self.hub.ref("heads/release-prep/1.2.1"))
        self.hub.ci = "success"
        self.move()   # the repair
        self.go(start="CI 没过.*同一个版本号（1.2.1）.*先在 release/1.2 上修，再把拼包的运行 1 整个删掉")
        self.hub.runs[0]["deleted"] = True
        self.check_released(self.go(), pulls=3, packages=2)

    def test_checks_that_are_run_again_after_the_tag(self):
        self.go(until="publish")
        next(r for r in self.hub.runs if r["path"].endswith("check.yml"))["conclusion"] = "failure"
        self.check_released(self.go("1.2.1"))

    def test_a_merged_pull_request_without_the_records(self):
        for place, body in (("push", ""), ("package", ""), ("package", "Reviewed-Head: {head}\nPackage-Run: 1"), ("package", "Reviewed-Head: " + "0" * 40)):
            with self.subTest(place=place, body=body):
                self.setUp()
                self.go(until=place)
                head = self.hub.ref("heads/release-prep/1.2.1")
                self.hub.open_pull("release-prep/1.2.1", "release/1.2", body.format(head=head))
                self.hub.merge(1, head)
                self.summary()
                self.plan()
                text = self.summary()
                self.assertRegex(text, r"发版 PR \[#1\]\(.*\) 合了但不算（它没有带进发版记录.*全部重新做，组件重新选过")
                self.assertIn("依次：推更新内容和组件表 → 拼包", text)
                self.assertNotIn("推过 `", text)
                self.check_released(self.go(), pulls=3, packages=1 if place == "push" else 2)

    def test_records_that_were_in_the_release_branch_before(self):
        """Somebody assembles another commit, has its records merged unnoticed, and merges release-prep before the workflow is done."""
        theirs = self.hub.run("package-windows.yml", "workflow_dispatch", f"Package for Windows 1.2.1 {'6' * 40}", self.base, "main", "success")["id"]
        forged = self.record_files("1.2.1", str(theirs))
        self.move(files=forged)
        self.go(until="package")
        head = self.hub.ref("heads/release-prep/1.2.1")
        self.hub.open_pull("release-prep/1.2.1", "release/1.2", f"Reviewed-Head: {head}\nPackage-Run: {theirs}")
        self.hub.merge(1, head)
        self.check_released(self.go(), pulls=3, packages=3)
        self.assertNotEqual(self.hub.drafted["run"], str(theirs))
        public = {a["name"]: a["digest"] for a in self.hub.releases[-1]["assets"]}
        for files, same in ((forged, False), (self.record_files("1.2.1", self.hub.drafted["run"]), True)):
            for line in files["release/1.2.1.SHA256SUMS.txt"].splitlines():
                digest, name = line.split("  ")
                self.assertEqual(public[name] == f"sha256:{digest}", same, name)

    def test_commits_after_the_release_pull_request(self):
        for place in ("merge", "draft"):
            with self.subTest(place=place):
                self.setUp()
                self.go(until=place)
                done = self.hub.ref("heads/release/1.2")
                self.move()
                self.assertEqual(self.go(), done, "they are for the next version")
                self.check_released(done)
        self.setUp()   # tagged, not published
        self.go(until="draft")
        done = self.hub.ref("heads/release/1.2")
        git(self.hub.bare, "update-ref", "refs/tags/v1.2.1", done)
        self.move()
        self.go(start="v1.2.1 还没做完")
        self.check_released(self.go("1.2.1"))

    def test_the_release_branch_moves_at_the_moment_of_the_merge(self):
        self.hub.race = lambda pull: self.move() if pull["number"] == 1 else None
        self.go(merge="这次合并不算.*重新做")
        self.assertTrue(self.hub.pulls[0]["merged_at"])
        self.summary()
        self.plan()
        self.assertIn("合了但不算（合并的那一刻 release/1.2 进了别的提交），全部重新做", self.summary())
        self.check_released(self.go(), pulls=3, packages=2)
        self.assertEqual(self.hub.drafted["run"], "3")

    def test_the_package_is_gone_after_the_merge(self):
        for gone in ({"expired": True}, {"deleted": True}):
            self.setUp()
            self.go(until="merge")
            self.hub.runs[0].update(gone)
            self.check_released(self.go(), pulls=3, packages=2)

    def test_the_packaging_run_is_run_again_after_the_merge(self):
        self.go(until="merge")
        self.hub.runs[0].update(run_attempt=2, status="in_progress", conclusion=None)   # its first files stay
        self.check_released(self.go())

    def test_a_draft_that_is_something_else(self):
        for change in (lambda d: d["assets"][0].update(digest="sha256:" + "0" * 64), lambda d: d["assets"][0].update(size=6), lambda d: d["assets"].pop(),
                       lambda d: d["assets"].append({"name": "x", "size": 1, "digest": "sha256:0"}), lambda d: d.update(body="x"), lambda d: d.update(name="x"),
                       lambda d: d.update(prerelease=True)):
            with self.subTest():
                self.setUp()
                self.hub.change_draft = change
                self.go(publish="not what was uploaded .*; delete it")
                self.assertFalse(self.hub.ref("tags/v1.2.1"))
                self.assertTrue(self.hub.releases[-1]["draft"])
                self.hub.releases.pop()   # deleted; the merged pull request and its package are still good
                self.hub.change_draft = lambda _: None
                self.check_released(self.go())

    def test_a_draft_that_changes_after_the_tag(self):
        for change in (lambda d: d["assets"][0].update(digest="sha256:" + "0" * 64), lambda d: d.update(body="x"), lambda d: d.update(tag_name="v6.6.6")):
            with self.subTest():
                self.setUp()
                self.hub.tagging = change
                self.go(publish="not what was uploaded")
                self.assertTrue(self.hub.releases[-1]["draft"])
                self.assertNotIn(("PATCH", "releases/9"), self.hub.sent)

    def test_the_last_look_is_right_before_publishing(self):
        asked = []
        real_get, real_send = Client.get, Client.send
        with (mock.patch.object(Client, "get", lambda s, path: (asked.append(path), real_get(s, path))[1]),
              mock.patch.object(Client, "send", lambda s, method, path, body: (asked.append(f"{method} {path}"), real_send(s, method, path, body))[1])):
            self.go()
        at = next(i for i, call in enumerate(asked) if call.startswith("PATCH"))
        self.assertEqual(asked[at - 1], f"repos/{flow.REPO}/releases/9")

    def test_other_files_become_public(self):
        self.hub.publishing = lambda made: made["assets"][0].update(digest="sha256:" + "0" * 64)
        self.summary()
        done = self.go(publish="附件和发版记录不一样.*取消 mirrorchyan_release")
        self.check_released(done)   # merged back all the same, or the next version could never come
        text = self.report(done, "--job", "failure", "publish=failure", "merge-back=success")
        self.assertIn("先别当它发好了", text)
        self.assertNotIn("发布了", text)

    def test_a_published_release_is_only_read(self):
        for change in ({"body": "edited"}, {"name": "edited"}):
            self.setUp()
            self.go(until="publish")
            self.hub.releases[-1].update(change)
            before = self.hub.sent.count(("PATCH", "releases/9"))
            self.check_released(self.go("1.2.1"))   # somebody corrected the text: that stays, and stops nothing
            self.assertEqual(self.hub.sent.count(("PATCH", "releases/9")), before)
            self.assertEqual({k: self.hub.releases[-1][k] for k in change}, change)
            self.assertIn("有人改过", self.summary())
        self.hub.releases[-1].update({**change, "name": "ModAVD 1.2.1", "prerelease": True})
        self.summary()
        self.go("1.2.1")
        text = self.summary()
        self.assertIn("取消勾选", text)
        self.assertNotIn("不影响发布", text)

    def test_a_tag_that_is_somewhere_else(self):
        self.go(until="draft")
        done = self.hub.ref("heads/release/1.2")
        git(self.hub.bare, "update-ref", "refs/tags/v1.2.1", self.base)
        self.step("publish", "--version", "1.2.1", "--commit", done, "--output", "OUT", fails="已经在 .* 上，不是发版提交")
        self.assertTrue(self.hub.releases[-1]["draft"])
        self.hub.releases[-1]["draft"] = False
        self.assertEqual(self.step("publish", "--version", "1.2.1", "--commit", done, "--output", "OUT", fails="已经在"), {})
        self.step("merge-back", "--version", "1.2.1", "--commit", done, fails="tag 不在")

    def test_nothing_is_merged_back_before_it_is_public(self):
        self.go(until="draft")
        self.step("merge-back", "--version", "1.2.1", "--commit", self.hub.ref("heads/release/1.2"), fails="还没公开.*不并回 main")
        git(self.hub.bare, "update-ref", "refs/tags/v1.2.1", self.hub.ref("heads/release/1.2"))
        self.step("merge-back", "--version", "1.2.1", "--commit", self.hub.ref("heads/release/1.2"), fails="还没公开.*不并回 main")
        self.assertEqual(len(self.hub.pulls), 1)

    def test_github_answers_badly_around_the_tag(self):
        self.go(until="draft")
        done = self.hub.ref("heads/release/1.2")
        publish = ("publish", "--version", "1.2.1", "--commit", done, "--output", "OUT")
        real_send, real_get, failed = Client.send, Client.get, []
        with mock.patch.object(Client, "send", lambda s, method, path, body: {"object": {"sha": "0" * 40}} if path.endswith("git/refs") else real_send(s, method, path, body)):
            self.step(*publish, fails="它在 0{40} 上")
        self.assertTrue(self.hub.releases[-1]["draft"])

        def get(client, path):
            if path.endswith("releases/9") and not failed:
                failed.append(path)
                raise RuntimeError("GET x: HTTP 502 b''")
            return real_get(client, path)
        with mock.patch.object(Client, "get", get):
            self.step(*publish)
        self.assertTrue(failed)

    def test_the_package_is_gone_after_the_tag(self):
        self.go(until="draft")
        git(self.hub.bare, "update-ref", "refs/tags/v1.2.1", self.hub.ref("heads/release/1.2"))
        self.hub.releases.pop()
        self.hub.runs[0]["deleted"], self.hub.draft_ok = True, False
        self.go("1.2.1", draft="先找管理员删掉 v1.2.1 这个还没公开的 tag，再把拼包的运行 1 整个删掉")
        git(self.hub.bare, "update-ref", "-d", "refs/tags/v1.2.1")
        self.hub.draft_ok = True
        self.check_released(self.go(), pulls=3, packages=2)

    def test_a_commit_that_is_not_on_the_release_branch(self):
        self.go(until="draft")
        done = self.hub.ref("heads/release/1.2")
        git(self.hub.bare, "update-ref", "refs/heads/release/1.2", self.base)
        self.step("publish", "--version", "1.2.1", "--commit", done, "--output", "OUT", fails="不在 release/1.2 上")
        self.go(start="的合并提交 .* 不在 release/1.2 上")
        self.assertFalse(self.hub.ref("tags/v1.2.1"))

    def test_a_draft_run_that_fails_or_is_still_going(self):
        self.hub.draft_ok = False
        self.go(draft="建草稿没成功.*把它删掉.*package-inputs.json.*不要删拼包运行.*运行 1 整个删掉")
        self.hub.draft_ok = True
        self.check_released(self.go())
        self.setUp()
        self.go(until="merge")
        done = self.hub.ref("heads/release/1.2")
        going = self.hub.started("release-draft.yml", {"version": "1.2.1", "commit": done, "run": "1"})
        made, going["status"] = self.hub.releases.pop(), "in_progress"
        real = Client.get

        def finish(client, path):
            if path.endswith(f"/runs/{going['id']}"):
                going["status"], self.hub.releases[1:] = "completed", [made]
            return real(client, path)
        with mock.patch.object(Client, "get", finish):
            self.check_released(self.go())
        self.assertEqual(sum(r["path"].endswith("release-draft.yml") for r in self.hub.runs), 1)

    # ---- main

    def test_the_checks_of_the_merge_back(self):
        for change, why in (({"conclusion": "failure"}, "CI 没过"), ({"conclusion": "cancelled"}, "CI 没过"), ({"status": "in_progress", "conclusion": None}, "CI 还没好")):
            self.setUp()
            self.go(until="publish")
            real = self.hub.open_pull

            def open_pull(*args):
                made = real(*args)
                self.hub.runs[-1].update(change)
                return made
            with mock.patch.object(self.hub, "open_pull", open_pull):
                self.go("1.2.1", merge_back=why)
            self.assertFalse(self.hub.pulls[1]["merged_at"])
            self.hub.runs[-1].update(status="completed", conclusion="success")
            self.check_released(self.go("1.2.1"))

    def test_the_release_branch_moves_on_during_the_merge_back(self):
        self.go(until="publish")
        real, moved = Client.pull, []

        def pull(client, repo, number):
            if number == 2 and not moved:
                moved.append(self.move())
            return real(client, repo, number)
        with mock.patch.object(Client, "pull", pull):
            self.go("1.2.1", merge_back="release/1.2 又进了提交.*会带上它")
        self.hub.run("check.yml", "pull_request", "x", moved[0], "release/1.2", "success")
        self.check_released(self.go("1.2.1"))

    def test_a_release_from_a_computer_that_is_not_merged_back(self):
        made = self.move()
        git(self.hub.bare, "update-ref", "refs/tags/v1.2.0", made)
        for version in ("", "1.2.1"):
            self.go(version, start="v1.2.0 还没做完：已经公开，还没并回 main.*是在电脑上发的，先把 release/1.2 用合并提交并回 main")
        self.go("1.2.0", start="它是在电脑上发的，先把 release/1.2 用合并提交并回 main")

    def test_main_moves_on_before_the_merge_back(self):
        self.go(until="publish")
        self.move("main", {"README.md": "new"})
        self.check_released(self.go("1.2.1"))
        self.assertEqual(git(self.hub.bare, "show", "main:README.md"), "new")

    def test_a_conflict_with_main(self):
        self.go(until="publish")
        done = self.hub.ref("heads/release/1.2")
        self.move("main", {"release/1.2.1.md": "something else"})
        self.step("merge-back", "--version", "1.2.1", "--commit", done, fails="和 main 有冲突.*从 main 开一条新分支.*管理员用合并提交合")
        self.assertNotIn("分钟", self.said)   # it did not wait for checks that never come
        self.go("1.2.1", merge_back="和 main 有冲突")
        self.assertEqual(len(self.hub.pulls), 2, "the open one is taken again")
        git(self.repo, "fetch", "-q", "origin")   # as the message says
        git(self.repo, "checkout", "-q", "--detach", "origin/main")
        git(self.repo, "merge", "-q", "-X", "theirs", "origin/release/1.2")
        git(self.repo, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.go("1.2.1")
        self.assertEqual(self.start()["version"], "1.2.2")

    def test_what_follows_a_release_fails(self):
        self.hub.follow = "failure"
        done = self.go(follow="版本已经公开.*close-released-issues.*mirrorchyan_release.yml.*mirrorchyan_release_note.yml")
        self.check_released(done)   # and it is merged back all the same

    # ---- a window that was built again

    LINK = "https://github.com/ModAVD/ModAVD/pull/1#issuecomment-7"

    def rebuild(self):
        """The window of 1.2.1 is in the release branch"""
        self.new_window = {"window": "1.2.1", "window_before": "1.2.0"}
        return self.move(files=lock("1.2.1"))

    def result(self, link=LINK, **other):
        """Somebody writes the result into the release PR"""
        pull = self.hub.pulls[0]
        of = {"head": self.hub.ref("heads/release-prep/1.2.1"), "run": 1, "attempt": 1, **other}
        body = re.sub(r"Regression:.*\r\n", "", pull["body"])
        pull["body"] = body + f"Regression: {link} head={of['head']} run={of['run']} attempt={of['attempt']}\r\n"

    def nothing_released(self):
        self.assertFalse(self.hub.pulls[0]["merged_at"])
        self.assertFalse(self.hub.ref("tags/v1.2.1"))
        self.assertEqual(len(self.hub.releases), 1)

    def test_a_new_window_takes_two_approvals(self):
        self.rebuild()
        self.summary()
        _, plan = self.plan()
        text = self.summary()
        for part in ("**窗口从 1.2.0 换到 1.2.1，要上机回归**", "开发版 PR → 等 CI → 停下，等回归。", "这次批准只做到发版 PR，不合并、不发布"):
            self.assertIn(part, text)
        for part in ("不上机回归", "建草稿", "公开 →"):
            self.assertNotIn(part, text)
        self.assertNotIn("head", json.loads(plan))
        self.go()
        self.nothing_released()
        text, head = self.summary(), self.hub.ref("heads/release-prep/1.2.1")
        digest = hashlib.sha256(b"ModAVD-1.2.1-win-x64.zip1").hexdigest()
        for part in ("等回归", "gh run download 1 --repo ModAVD/ModAVD --name ModAVD-1.2.1-win-x64 --dir", f"`ModAVD-1.2.1-win-x64.zip`：`{digest}`",
                     f"Regression: <回归结果的链接> head={head} run=1 attempt=1", *flow.CHECKLIST):
            self.assertIn(part, text)
        self.result()
        sent = len(self.hub.sent)
        _, plan = self.plan("1.2.1")
        text = self.summary()
        for part in ("**窗口从 1.2.0 换到 1.2.1。** 回归结果：" + self.LINK, f"发版 PR 的头 `{head}`", f"- `ModAVD-1.2.1-win-x64.zip`：`{digest}`", "依次：等 CI、合并 → 建草稿"):
            self.assertIn(part, text)
        self.assertEqual(json.loads(plan), {"version": "1.2.1", "head": head, "run": "1", "attempt": "1", "regression": self.LINK})
        self.assertEqual(len(self.hub.sent), sent)
        self.move("main", {"tools/pubrel/x.py": "newer tools"})   # the test may take days: nothing is made again
        done = self.go("1.2.1")
        self.check_released(done)
        self.assertEqual(self.hub.drafted["run"], "1")
        self.assertEqual(git(self.hub.bare, "rev-parse", f"{done}^2"), head, "what was tested")

    def test_rerun_while_regression_is_pending(self):
        self.rebuild()
        self.go()
        self.summary()
        self.hub.runs[0]["run_attempt"] = 2
        self.go("1.2.1", start="点了 Re-run，现在是第 2 次.*要重新回归")
        self.assertNotIn("attempt=2", self.summary())
        self.result("https://example.com/x", attempt=2)
        self.go("1.2.1", start="核对.*Regression")
        self.assertNotIn("attempt=2", self.summary())
        self.result("pending", attempt=2)  # the first successful run may already have been a second attempt
        self.go("1.2.1", start="还没有回归结果")
        self.assertIn("attempt=2", self.summary())
        self.nothing_released()

    def test_resume_with_another_packaging_run_in_both_lines(self):
        self.rebuild()
        self.go()
        first = self.hub.runs[0]
        other = self.hub.run("package-windows.yml", "workflow_dispatch", first["display_title"], first["head_sha"], "main", "success")
        pull = self.hub.pulls[0]
        pull["body"] = pull["body"].replace("Package-Run: 1", f"Package-Run: {other['id']}")
        self.result(run=other["id"])
        self.go("1.2.1", merge="拼包运行 .*SHA-256")
        self.nothing_released()

    def test_result_link_changes_after_approval(self):
        self.rebuild()
        self.go()
        self.result()
        self.go("1.2.1", until="checks")
        path = self.work / "tested.json"
        original = path.read_bytes()
        path.unlink()
        self.merge(fails="批准记录")
        for field in ("workflow", "workflow_attempt", "version", "head", "run", "attempt"):
            with self.subTest(changed=field):
                release.save(path, {**json.loads(original), field: "other"})
                self.merge(fails="批准记录")
        path.write_bytes(original)
        real = Client.pull

        def changed(client, repo, number):
            self.result(self.LINK + "8")  # while waiting for the PR to be mergeable
            return real(client, repo, number)

        with mock.patch.object(Client, "pull", changed):
            self.merge(fails="回归结果.*批准")
        self.nothing_released()

        def merged(client, repo, number):
            self.hub.merge(number, self.hub.ref("heads/release-prep/1.2.1"))
            return changed(client, repo, number)

        self.result()
        with mock.patch.object(Client, "pull", merged):
            self.merge(fails="已经合了.*再批准")
        self.assertFalse(self.hub.ref("tags/v1.2.1"))

    def test_platform_registration_changes_while_testing(self):
        self.rebuild()
        version, platforms = "1.2.1", ("linux-x64", "macos-arm64")
        records = self.record_files(version, platforms=platforms)
        assets = json.loads(records[f"release/{version}.assets.json"])
        path = "tools/pubrel/config/package-inputs.json"
        pins = {"schema": 1}
        for platform in platforms:
            files = release_records.release_files(version, [release_records.platform_package(version, platform)])
            pins[platform] = {"version": version, "package": {"repo": "ModAVD/Port", "tag": "v1", "files": {
                name: assets[name]["sha256"] for name in files}}}
        self.move("main", {path: json.dumps(pins)})
        with mock.patch.object(self, "record_files", return_value=records):
            self.go()
        self.result()
        self.go("1.2.1", until="checks")
        for platform in platforms:
            with self.subTest(platform=platform):
                pins[platform]["version"] = "1.2.2"
                self.move("main", {path: json.dumps(pins)})
                self.merge(fails=f"package-inputs.json.*{platform}.*恢复原登记")
                self.nothing_released()
                pins[platform]["version"] = version
            files = pins[platform]["package"]["files"]
            for name, digest in list(files.items()):
                with self.subTest(file=name):
                    files[name] = "f" * 64
                    self.move("main", {path: json.dumps(pins)})
                    self.merge(fails=f"package-inputs.json.*{name}")
                    self.nothing_released()
                    files[name] = digest
        self.move("main", {path: json.dumps(pins)})
        self.merge()

    def linux_from_the_run(self):
        """A Linux package that was registered without a version, in the records of the release and in those of the packaging run"""
        version, real = self.version, self.record_files
        package = release_records.platform_package(version, "linux-x64")
        self.hub.more_files = release_records.release_files(version, [package])

        def record_files(version, run="1", platforms=()):
            made = real(version, run, ("linux-x64",))
            assets = json.loads(made[f"release/{version}.assets.json"])
            assets[package["file"]]["registered"] = {"repo": "ModAVD/Port", "tag": "v1", "files": {}}
            return made | {f"release/{version}.assets.json": json.dumps(assets)}

        def download(artifact, target):
            files = flow.package.recorded_files(version, *(f(record_files(version, str(artifact["id"]))[f"release/{version}.{n}"]) for f, n in (
                (json.loads, "assets.json"), (str, "SHA256SUMS.txt"))))[0]
            linux = {n: {"bytes": size, "sha256": self.linux_hash or digest} for n, (size, digest) in files.items() if n in self.hub.more_files}
            with zipfile.ZipFile(target, "w") as archive:
                archive.writestr(flow.package.SUMS, "".join(f"{digest}  {n}\n" for n, (_, digest) in files.items() if n not in linux))
                archive.writestr("platforms/linux-x64.json", json.dumps({"files": linux}))
        self.linux_hash = ""
        for patcher in (mock.patch.object(self, "record_files", record_files), mock.patch.object(flow.package, "download", download)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_a_package_from_the_run_does_not_need_its_registration_any_more(self):
        """The next package may be registered while this release waits for its test."""
        self.rebuild()
        self.linux_from_the_run()
        self.platforms = {"linux-x64": {"registered": {"repo": "ModAVD/Port", "tag": "v1", "files": {"ModAVD-linux-x64.tar.gz": "1" * 64}}}}
        _, plan = self.plan()
        self.assertEqual(json.loads(plan)["platforms"], {"linux-x64": self.platforms["linux-x64"]["registered"]})
        self.assertIn(f"- 带 linux-x64 的包，取自 ModAVD/Port v1，登记时没写版本，拼包时盖上 1.2.1：\n  - `ModAVD-linux-x64.tar.gz`：`{'1' * 64}`\n", self.summary())
        self.go()
        self.result()
        self.move("main", {"tools/pubrel/config/package-inputs.json": "{}"})
        self.linux_hash = "f" * 64
        self.go("1.2.1", merge="拼包运行 1 的 ModAVD-1.2.1-linux-x64.tar.gz 和发版 PR 里的 SHA-256 不同")
        self.nothing_released()
        self.linux_hash = ""
        self.check_released(self.go("1.2.1"))

    def test_the_run_must_still_have_the_package_that_it_made(self):
        self.linux_from_the_run()
        self.hub.more_files.pop()
        self.go(merge="has 0 artifacts named ModAVD-1.2.1-linux-x64-sources.tar")
        self.assertFalse(self.hub.pulls[0]["merged_at"])

    def test_published_window_without_regression_can_merge_back(self):
        self.rebuild()
        self.go()
        self.result()
        self.go("1.2.1", until="publish")
        pull = self.hub.pulls[0]
        pull["body"] = re.sub("Regression:.*", "", pull["body"])
        self.summary()
        self.check_released(self.go("1.2.1"))
        self.assertIn("已经公开，还没并回 main", self.summary())

    def test_a_result_that_does_not_count(self):
        self.rebuild()
        self.go()
        head, body = self.hub.ref("heads/release-prep/1.2.1"), self.hub.pulls[0]["body"]
        good = f"Regression: {self.LINK} head={head} run=1 attempt=1"
        for change, why in ((lambda: None, "还没有回归结果.*先回归拼好的包.*同一个版本号（1.2.1）"),
                            (lambda: self.hub.pulls[0].update(body=re.sub("Regression:.*", "", body)), "有 0 行"),
                            (lambda: self.hub.pulls[0].update(body=f"{body}{good}\r\n"), "有 2 行"),
                            (lambda: self.result(head="0" * 40), f"回归结果是 0{{12}} 的，现在的头是 {head[:12]}"),
                            (lambda: self.result(run=2), "回归结果是拼包运行 2 第 1 次的，这一版用的是 1 "),
                            (lambda: self.result(attempt=2), "拼包运行 1 第 2 次的，这一版用的是 1 第 1 次"),
                            (lambda: self.result("https://example.com/x"), "还没有回归结果"),
                            (lambda: self.result("https://github.com/ModAVD/x`$(y)"), "还没有回归结果"),
                            (lambda: self.result("https://github.com/ModAVD/x)[y](z"), "还没有回归结果")):
            with self.subTest(why=why):
                self.hub.pulls[0]["body"] = body
                change()
                self.summary()
                self.go("1.2.1", start=why)
                self.nothing_released()
                self.assertIn(f"Regression: <回归结果的链接> head={head} run=1 attempt=1", self.summary())
        self.result()
        self.check_released(self.go("1.2.1"))

    def test_the_tested_pull_request_changes(self):
        def body(old, new):
            self.hub.pulls[0]["body"] = self.hub.pulls[0]["body"].replace(old, new)
        for between, why in ((lambda: self.result(self.LINK + "8"), "回归结果从 .*7 变成 .*78"), (lambda: self.hub.pulls[0].update(state="closed"), None)):
            self.setUp()
            self.rebuild()
            self.go()
            self.result()
            sent = len(self.hub.sent)
            if why:
                self.go("1.2.1", between=between, tested=f"和批准时看到的不一样了：{why}")
            else:   # it would be made anew, which is not what was approved
                self.go("1.2.1", between=between, agree="批准的时候发版 PR 等着合，现在要重新做")
            self.assertEqual(len(self.hub.sent), sent)
            self.assertFalse(self.hub.pulls[0]["merged_at"])
        for change, why in ((lambda: body(self.LINK, "pending"), "还没有回归结果"), (lambda: body("run=1", "run=2"), "拼包运行 2"),
                            (lambda: body("Package-Run: 1", "Package-Run: 2"), "这次认领的是 1"),
                            (lambda: self.move("release-prep/1.2.1", {"package/a.bat": "sneaked in"}), "有人动过它")):
            with self.subTest(why=why):   # after the approval was compared, before the merge
                self.setUp()
                self.rebuild()
                self.go()
                self.result()
                self.go("1.2.1", until="checks")
                change()
                self.merge(fails=why)
                self.nothing_released()
        self.setUp()   # another commit on the branch: it is not the finished one any more, whatever the result says of it
        self.rebuild()
        self.go()
        self.move("release-prep/1.2.1", {"package/a.bat": "sneaked in"})
        self.result()
        self.assertEqual(self.start("1.2.1")["gate"], "make")
        self.nothing_released()

    def test_the_approval_was_for_something_that_was_not_there_yet(self):
        self.rebuild()
        self.go(until="push")
        _, plan = self.plan()
        self.go()
        self.result()
        out = self.start("1.2.1")
        self.assertEqual(out["gate"], "ready")
        with mock.patch.dict(os.environ, {"PLAN": plan}):
            self.step("tested", "--version", "1.2.1", "--repository", str(self.tools), "--checkout", str(self.checkout), "--output", "OUT", fails="还没做好，现在做好了")

    def test_the_package_run_of_a_tested_pull_request(self):
        for change, why in ((lambda: self.hub.runs[0].update(expired=True), "已经没有那几个文件.*要重新回归"), (lambda: self.hub.runs[0].update(deleted=True), "已经没有那几个文件"),
                            (lambda: self.hub.runs[0].update(display_title=f"Package for Windows 1.2.1 {self.base[::-1]}"), "不是拼这一版的"),
                            (lambda: self.hub.runs[0].update(head_branch="elsewhere"), "head_branch"), (lambda: self.hub.runs[0].update(run_attempt=2), "点了 Re-run，现在是第 2 次.*要重新回归"),
                            (self.move, "在做这一版的时候进了提交：关掉发版 PR")):
            with self.subTest(why=why):
                self.setUp()
                self.rebuild()
                self.go()
                self.result()
                change()
                self.go("1.2.1", start=why)
                self.nothing_released()

    def test_a_new_window_goes_on_after_every_step(self):
        for place in ("push", "package", "pull-request", "checks"):
            with self.subTest(stopped_after=place):
                self.setUp()
                self.rebuild()
                self.go(until=place)
                if place in ("push", "package"):
                    self.go()
                self.nothing_released()
                self.go("1.2.1", start="还没有回归结果")
                self.result()
                self.check_released(self.go("1.2.1"))
        for place in ("tested", "checks", "merge", "draft", "publish", "merge-back", "follow"):
            with self.subTest(second_run_stopped_after=place):
                self.setUp()
                self.rebuild()
                self.go()
                self.result()
                self.go("1.2.1", until=place)
                self.check_released(self.go("1.2.1"))

    def test_merged_without_waiting_for_the_test(self):
        self.rebuild()
        self.go()
        self.hub.merge(1, self.hub.ref("heads/release-prep/1.2.1"))
        sent = len(self.hub.sent)
        self.go("1.2.1", start="没等回归就合了.*还没有回归结果")
        self.assertEqual(len(self.hub.sent), sent)
        self.assertFalse(self.hub.ref("tags/v1.2.1"))
        self.result()
        self.summary()
        _, plan = self.plan("1.2.1")
        self.assertIn("回归结果：" + self.LINK, self.summary())
        with mock.patch.dict(os.environ, {"PLAN": plan}):
            self.step("agree", "--version", "1.2.1", "--commit=", "--work", str(self.work),
                      fails=f"批准的时候发版 PR 合在 {self.hub.pulls[0]['merge_commit_sha']}，现在要重新做")
        self.go("1.2.1", between=lambda: self.result(self.LINK + "8"), agree="回归结果.*再批准")
        self.assertEqual(len(self.hub.sent), sent)
        self.check_released(self.go("1.2.1"))

    def test_an_old_window_with_a_result_is_not_a_new_one(self):
        self.go(until="pull-request")
        self.hub.pulls[0]["body"] += "Regression: pending\r\n"
        self.assertEqual(self.start()["gate"], "")
        self.check_released(self.go())

    def test_a_dry_run_of_a_new_window(self):
        self.rebuild()
        self.plan(dry_run=True)
        self.assertNotIn("批准以后", self.summary())
        self.go()
        self.result()
        self.summary()
        self.plan("1.2.1", dry_run=True)
        self.assertIn("发版 PR 已经做好了，没有可验的", self.summary())

    def test_the_report_after_the_first_run(self):
        names = ("start", "prepare", "agree", "tested", "push", "checks", "hand-over", "merge", "publish")
        text = self.report("", "--job", "success", *(f"{n}={'skipped' if n in ('tested', 'merge', 'publish') else 'success'}" for n in names))
        self.assertIn("| hand-over | 做了 |", text)
        self.assertNotIn("没做", text)
        text = self.report("", "--job", "success", "engine-identity=skipped", "agree=success", "tested=skipped", "hand-over=skipped", "merge=skipped", "sources=skipped")
        self.assertNotIn("hand-over", text)
        self.assertNotIn("engine-identity", text)
        self.assertNotIn("sources", text)
        self.assertNotIn("tested", text)
        self.assertIn("| merge | 没做 |", text)

    # ---- an engine that was built again

    def rebuild_engine(self, window=False):
        """The engine of 1.3.0 is registered on main; nobody made the branch release/1.3."""
        self.version, self.line, self.new_window = "1.3.0", "1.3", {"engine_before": "1.2.0", **({"window": "1.3.0", "window_before": "1.2.0"} if window else {})}
        self.pushed = []
        made = [{"Name": "goldfish", "Repo": "ModAVD/ModAVDGoldfish", "Branch": "release/1.3", "Tag": "v1.3.0", "Head": "8" * 40}]

        def push(entries, work, token):
            self.assertEqual((entries, token), (made, "app"))
            self.assertTrue(self.hub.pulls[0]["merged_at"], "until then the engine may still change")
            self.pushed.append(len(self.hub.releases))
        for name, to in (("registered_engine", lambda: "1.3.0"), ("sources", SimpleNamespace(push=push, built_version=flow.sources.built_version, replay=self.replayed(made)))):
            patcher = mock.patch.object(flow, name, to)
            patcher.start()
            self.addCleanup(patcher.stop)
        if window:
            self.move("main", lock("1.3.0"))

    def replayed(self, made):
        def replay(repository, commit, previous, version, work):
            self.assertEqual((git(repository, "cat-file", "-t", commit), previous, version), ("commit", "v1.2.0", "1.3.0"))
            return made
        return replay

    def engine_result(self):
        self.result(head=self.hub.ref("heads/release-prep/1.3.0"))

    def test_a_new_engine_is_the_next_version(self):
        self.rebuild_engine()
        out = self.start()
        self.assertEqual((out["version"], out["previous"], out["gate"], out["engine"]), ("1.3.0", "v1.2.0", "make", "true"))
        self.go("1.2.1", start="新引擎是为 1.3.0 编的，这里只能发 1.3.0.*RELEASING")
        self.assertEqual(self.hub.sent, [])
        with mock.patch.object(flow, "registered_engine", lambda: "1.2.0"):
            self.assertEqual(self.start()["engine"], "false")

    def test_a_new_engine_takes_two_approvals(self):
        self.rebuild_engine()
        base = self.hub.ref("heads/main")
        _, plan = self.plan()
        text = self.summary()
        for part in ("## 要发的版本：1.3.0", "上一版 v1.2.0。窗口沿用 1.2.0 的，**引擎从 1.2.0 换到 1.3.0，要上机回归**", "停下，等回归。", f"现在的头 `{base}`"):
            self.assertIn(part, text)
        self.assertEqual(json.loads(plan)["base"], base)
        self.go()
        self.assertEqual(self.hub.ref("heads/release/1.3"), base, "the new line starts where main was approved")
        self.assertEqual((self.pushed, len(self.hub.releases)), ([], 1))
        text = self.summary()
        for part in ("### 1.3.0 换了引擎，等回归", "换好引擎再从头发", *flow.CHECKLIST, *flow.ENGINE_CHECKLIST):
            self.assertIn(part, text)
        self.go("1.3.0", start="换了引擎或窗口，还没有回归结果")
        self.engine_result()
        self.summary()
        self.plan("1.3.0")
        text = self.summary()
        for part in ("**引擎从 1.2.0 换到 1.3.0。** 回归结果：" + self.LINK, "依次：等 CI、合并 → 推引擎源码 → 建草稿"):
            self.assertIn(part, text)
        self.assertNotIn("窗口从", text)
        self.move("main", {"tools/pubrel/x.py": "newer tools"})
        self.check_released(self.go("1.3.0"))
        self.assertEqual(self.pushed, [1], "before there was a draft")
        self.assertIn("ModAVD/ModAVDGoldfish：`release/1.3`、`v1.3.0`，`888888888888`", self.summary())
        with mock.patch.object(flow, "registered_engine", lambda: "1.3.0"):
            self.assertEqual({k: v for k, v in self.start().items() if k in ("version", "engine", "gate")}, {"version": "1.3.1", "engine": "false", "gate": ""})

    def test_a_new_engine_and_a_new_window(self):
        self.rebuild_engine(window=True)
        self.plan()
        self.assertIn("上一版 v1.2.0。**引擎从 1.2.0 换到 1.3.0，窗口从 1.2.0 换到 1.3.0，要上机回归**", self.summary())
        self.go()
        self.assertIn("### 1.3.0 换了引擎和窗口，等回归", self.summary())
        self.engine_result()
        self.check_released(self.go("1.3.0"))

    def test_a_new_engine_goes_on_after_every_step(self):
        for place in ("push", "package", "pull-request", "checks"):
            with self.subTest(stopped_after=place):
                self.setUp()
                self.rebuild_engine()
                self.go(until=place)
                if place in ("push", "package"):
                    self.go()
                self.engine_result()
                self.check_released(self.go("1.3.0"))
        for place in ("tested", "merge", "sources", "draft", "publish", "merge-back"):
            with self.subTest(second_run_stopped_after=place):
                self.setUp()
                self.rebuild_engine()
                self.go()
                self.engine_result()
                self.go("1.3.0", until=place)
                self.check_released(self.go("1.3.0"))
                self.assertLessEqual(self.pushed[0], 1)

    def test_main_moves_on_before_a_new_line_is_approved(self):
        self.rebuild_engine()
        self.go(between=lambda: self.move("main", {"package/a.bat": "new"}), agree="release/1.3 从 .* 前进到 .*还什么都没推")
        self.assertFalse(self.hub.ref("heads/release/1.3"))
        self.assertEqual(self.hub.sent, [])

    def test_the_sources_cannot_be_pushed(self):
        self.rebuild_engine()
        self.go()
        self.engine_result()

        def refused(*_):
            raise ValueError("推不上 ModAVD/ModAVDGoldfish：Permission denied")
        with mock.patch.object(flow.sources, "push", refused):
            self.go("1.3.0", sources="推不上 ModAVD/ModAVDGoldfish")
        self.assertEqual(len(self.hub.releases), 1, "no draft")
        text = self.report(self.hub.pulls[0]["merge_commit_sha"], "--job", "failure", "merge=success", "sources=failure", "draft=skipped")
        self.assertIn("找管理员把它装上去", text)
        self.check_released(self.go("1.3.0"))

    def test_sources_only_of_a_new_engine(self):
        self.step("sources", "--version", "1.2.1", "--previous", "v1.2.0", "--commit", "a" * 40, "--repository", ".", "--work", "x", fails="1.2.1 没有重编引擎")

    def test_a_rebuild_without_notes_of_its_own(self):
        """0.62.0 came out like that."""
        warning = "却没有本体的更新内容"
        self.rebuild_engine()
        self.plan()
        self.assertNotIn(warning, self.summary())
        with mock.patch.object(flow.release, "render_release_changes", lambda entry, english=False: ("", "## 组件更新\n\n- x")):
            self.plan()
            self.assertIn(warning, self.summary())
            self.new_window, self.version, self.line = {}, "1.2.1", "1.2"
            with mock.patch.object(flow, "registered_engine", lambda: "1.2.0"):
                self.plan()
            self.assertNotIn(warning, self.summary())

    # ---- runs of other workflows, GitHub itself

    def test_one_package_for_one_commit(self):
        self.go(until="package")
        content = self.hub.ref("heads/release-prep/1.2.1")
        again = ("package", "--version", "1.2.1", "--repository", str(self.tools), "--content", content, "--output", "OUT")
        title = f"Package for Windows 1.2.1 {content}"
        first = lambda: self.step(*again)["run"]
        add = lambda sha=self.base, branch="main": self.hub.run("package-windows.yml", "workflow_dispatch", title, sha, branch, "success")
        add()
        self.assertEqual(first(), "1", "the first one stays the one")
        self.hub.runs[0]["conclusion"] = "failure"
        self.assertEqual(first(), "2")
        self.hub.runs[1]["expired"] = True
        self.assertEqual(first(), "3", "a new one when the files are gone")
        self.hub.runs = self.hub.runs[:1]
        add(branch="elsewhere")
        self.assertEqual(first(), "3", "only main counts")
        for files, run in (({"README.md": "x"}, "2"), ({"tools/pubrel/README.md": "x", "tools/pubrel/test_x.py": "x", "tools/pubrel/test-x.ps1": "x"}, "2"),
                           ({"tests/pubrel/test_x.py": "x"}, "2"),
                           ({"scripts/x.py": "other tools"}, "3"), ({".github/workflows/package-windows.yml": "x"}, "3")):
            with self.subTest(files=files):   # main moved on between the checkout here and the start of that run
                self.setUp()
                self.go(until="package")
                again = (*again[:4], str(self.tools), *again[5:])
                self.hub.runs[0]["conclusion"] = "failure"
                add(self.move("main", files))
                self.assertEqual(first(), run)
        self.hub.runs = self.hub.runs[:1]
        git(self.repo, "checkout", "-q", "-b", "unmerged", self.base)
        add(commit(self.repo, {"README.md": "not on main"}))
        git(self.tools, "fetch", "-q", str(self.repo), "unmerged")
        self.assertEqual(first(), "3")

    def test_a_short_failure_of_github_does_not_end_a_wait(self):
        broken = [RuntimeError("GET x: HTTP 502 b''"), RuntimeError("GET x: HTTP 429 b''"), RuntimeError("GET x: HTTP 403 b'... secondary rate limit ...'"),
                  urllib.error.URLError("reset"), http.client.RemoteDisconnected("x"), ConnectionResetError("x"), http.client.IncompleteRead(b""), TimeoutError()]
        self.assertEqual(flow.wait(mock.Mock(side_effect=[*broken, None, "good"]), 60, "it"), "good")
        for lasting in (RuntimeError("GET x: HTTP 403 b'Resource not accessible'"), RuntimeError("GET x: HTTP 422 b''"), ci.NotFound("GET x: 404")):
            with self.assertRaises(type(lasting)):
                flow.wait(mock.Mock(side_effect=lasting), 1, "it")

    def test_the_report_says_how_to_go_on(self):
        jobs = [re.findall(r"([a-z-]+)=\$\{\{ steps\.\1\.outcome \}\}", part) for part in WORKFLOW.split("\n  release:\n")]
        self.assertEqual(set(jobs[0]) | set(jobs[1]), set(flow.NEXT))
        for names in jobs:
            for i, name in enumerate(names):
                text = self.report("", "--job", "failure", *(f"{n}={'success' if j < i else 'failure' if j == i else 'skipped'}" for j, n in enumerate(names)))
                self.assertIn(flow.NEXT[name], text)
                self.assertIn("同一个版本号（1.2.1）", text)
        self.assertIn("标红的那一步", self.report("", "--job", "failure", "identity=success", "start=success", "push=skipped"))
        text = self.report("0" * 40, "--job", "failure", "publish=failure")   # its records cannot be read
        self.assertIn("读不出 1.2.1 的发版记录", text)
        self.assertIn(flow.NEXT["publish"], text)
        with mock.patch.object(Client, "file_bytes", mock.Mock(side_effect=http.client.IncompleteRead(b""))):
            text = self.report("0" * 40, "--job", "failure", "merge-back=failure", "follow=failure")
        for part in ("读不出 1.2.1 的发版记录", flow.NEXT["merge-back"], flow.NEXT["follow"]):
            self.assertIn(part, text)

    def test_the_previous_records_are_only_attached(self):
        done = self.go(until="publish") or self.hub.ref("tags/v1.2.1")
        name, real = "1.2.0.components.json", Client.file_bytes
        table = json.dumps({**COMPONENTS, "version": "1.2.0"}).encode()
        self.hub.releases[0]["assets"] = [{"name": name}]
        with (mock.patch.object(Client, "file_bytes", lambda s, repo, path, ref: None if path.endswith(name) else real(s, repo, path, ref)),
              mock.patch.object(Client, "asset_bytes", lambda s, repo, asset: table)):
            self.summary()
            self.plan("1.2.1")
            for text in (self.summary(), self.report(done, "--job", "success")):
                self.assertIn("- 没换", text)
                self.assertNotIn("（新）", text)

    def test_nothing_in_the_summary_can_look_like_a_part_of_it(self):
        git(self.repo, "checkout", "-q", "--detach", "origin/release/1.2") if git(self.repo, "branch", "-r") else git(self.repo, "checkout", "-q", "release/1.2")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "tidy</li></ul><h3>更新内容</h3><details>")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "odd\u2028one\x85two\vthree\ffour")
        side = git(self.repo, "rev-parse", "HEAD")
        (self.repo / "package/a.bat").write_text("hidden", encoding="utf-8")
        git(self.repo, "add", "-A")
        merged = git(self.repo, "commit-tree", git(self.repo, "write-tree"), "-p", side, "-p", self.base, "-m", "a merge that changes something")
        git(self.repo, "push", "-q", "origin", f"{merged}:refs/heads/release/1.2")
        self.files, self.change = [f"package/{i}" for i in range(31)], "修好了<details>"
        self.plan()
        text = self.summary()
        self.assertNotIn("<", text)
        for part in ("tidy&lt;/li>", "odd\u2028one\x85two\vthree\ffour（t）", f"- `{merged[:7]}` a merge that changes something", "修好了&lt;details>", "31 个", "- package/29\n- ……一共 31 个，只列了前 30 个"):
            self.assertIn(part, text)
        self.assertNotIn("- package/30", text)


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
                           **lock("1.2.0"), flow.SERIES: json.dumps([{"dir": "engine/x", "count": 1}, {"dir": "window/qemu/1.2.0", "count": 1}]),
                           "release/1.2.0.components.json": json.dumps(self.table)})
        git(self.repo, "tag", "v1.2.0")
        self.version = "1.2.1"
        self.engine(engine)
        release.save(self.root / "window.json", {"version": "1.2.0"})
        self.releases = {"v1.2.0": ["ModAVD-1.2.0-win-x64.zip"]}
        self.choose(manager="v9.0.0")

    def engine(self, digest, built="1.2.0"):
        release.save(self.root / "engine.json", {"artifact": {"sha256": digest, "marker": {"version": built}}})

    def choose(self, **tags):
        table = json.loads(json.dumps({**self.table, "version": self.version}))
        for name, tag in tags.items():
            table["components"][name].update(tag=tag, commit="9" * 40)
        release.save(self.root / "components.json", table)

    def client(self, _):
        """Which packages the releases have, and their records on the tag"""
        return SimpleNamespace(
            release_by_tag=lambda repo, tag: {"draft": False, "assets": [{"name": n} for n in self.releases[tag]]} if tag in self.releases else None,
            file_bytes=lambda repo, path, ref: (found := flow.shown(self.repo, ref, path)) and found.encode())

    def inputs(self, fails=None, platforms="", says=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = flow.main(["inputs", "--version", self.version, "--repository", str(self.repo), "--base", "HEAD", "--previous", getattr(self, "previous", "v1.2.0"), "--history", str(self.root),
                              "--engine-manifest", str(self.root / "engine.json"), "--window-manifest", str(self.root / "window.json"),
                              "--components", str(self.root / "components.json"), "--platforms", platforms, "--output", str(self.root / "about.json")], connect=self.client)
        self.assertEqual(code, 1 if fails else 0, err.getvalue())
        self.assertRegex(err.getvalue() if fails else out.getvalue(), fails or says or "引擎和它的补丁和 v1.2.[01] 相同；窗口还是 1.2.0 的")
        return None if fails else release.load(self.root / "about.json")

    def test_a_new_component_is_enough(self):
        old = self.table["components"]["manager"]["tag"]
        about = self.inputs()
        self.assertEqual(about["components"], [["ModAVD/ModAVDManager", old, "v9.0.0"]])
        self.assertEqual((about["engine"], about["window"]), ("e" * 64, "1.2.0"))
        self.assertNotIn("window_before", about)

    def test_nothing_new(self):
        self.choose()
        self.inputs("没有任何变化")
        commit(self.repo, {"changelog.d/a.fix.md": "说明\nnote\n"})
        self.inputs("没有任何变化")
        self.assertEqual(self.inputs(platforms="linux-x64")["platforms"], ["linux-x64"])
        commit(self.repo, {"package/a.bat": "new"})
        self.assertEqual(self.inputs()["files"], ["package/a.bat"])

    def test_another_engine_window_or_patch(self):
        self.engine("1" * 64)
        self.inputs("登记的新引擎.*不是 v1.2.0 带的那份.*第二位要加一")
        self.engine("e" * 64)
        for version in ("1.2.1", "1.1.0"):
            release.save(self.root / "window.json", {"version": version})
            self.inputs(f"登记的窗口是 {version} 的")
        release.save(self.root / "window.json", {"version": "1.2.0"})
        for path in ("patches/engine/x/0001.patch", "manifests/window.xml", "tools/build/window-source-lock.json", "tools/build/window-runtime-files.txt"):
            commit(self.repo, {path: "new"})
            self.inputs("补丁或窗口登记在 v1.2.0 以后变了")
            git(self.repo, "reset", "-q", "--hard", "v1.2.0")

    def test_a_window_built_for_this_version(self):
        self.choose()   # nothing else is new
        series = [{"dir": "engine/x", "count": 1}, {"dir": "window/qemu/1.2.1", "count": 2}]
        base = flow.shown(self.repo, "v1.2.0", flow.BASE)
        window = {**lock("1.2.1"), "manifests/window.xml": "new", "tools/build/window-runtime-files.txt": "new", "patches/window/qemu/1.2.1/0001.patch": "new",
                  flow.SERIES: json.dumps(series), flow.BASE: "a new line in the table of folders\n" + base}
        commit(self.repo, window)
        self.inputs("补丁或窗口登记在 v1.2.0 以后变了")   # what is registered on main is still the old one
        release.save(self.root / "window.json", {"version": "1.2.1"})
        about = self.inputs(says="窗口从 1.2.0 换到 1.2.1")
        self.assertEqual((about["window"], about["window_before"]), ("1.2.1", "1.2.0"))
        ready = git(self.repo, "rev-parse", "HEAD")
        for files, named in (({"patches/engine/x/0001.patch": "new"}, "patches/engine/x/0001.patch"), ({"patches/gfxstream/1/0001.patch": "new"}, "patches/gfxstream/1/0001.patch"),
                             ({"manifests/manifest-1.xml": "new"}, "manifests/manifest-1.xml"),
                             ({flow.SERIES: json.dumps([{"dir": "engine/x", "count": 2}, series[1]])}, flow.SERIES),
                             ({flow.BASE: base.replace("| 1.2.0 | 1.2.0 |", "| 1.2.1 | 1.2.1 |")}, flow.BASE)):
            with self.subTest(named=named):
                commit(self.repo, files)
                self.inputs(f"变了（{re.escape(named)}）.*RELEASING")
                git(self.repo, "reset", "-q", "--hard", ready)
        self.engine("1" * 64)
        self.inputs("登记的新引擎.*第二位要加一")
        self.engine("e" * 64)
        commit(self.repo, lock("1.1.0"))   # `start` would not see that it has to be tested
        self.inputs("补丁或窗口登记在 v1.2.0 以后变了")

    def test_an_engine_built_for_this_version(self):
        self.version = "1.3.0"
        self.choose()
        self.inputs("第二位加一的版本要带为它重编的引擎，登记的是为 1.2.0 编的")
        self.engine("2" * 64, "1.2.0")
        self.inputs("登记的是为 1.2.0 编的")
        self.engine("2" * 64, "1.3.0")
        window = {"dir": "window/qemu/1.2.0", "count": 1}
        commit(self.repo, {"patches/engine/x/0002.patch": "new", flow.SERIES: json.dumps([{"dir": "engine/x", "count": 2}, window])})
        about = self.inputs(says="引擎从 1.2.0 换到 1.3.0；窗口还是 1.2.0 的")
        self.assertEqual((about["engine"], about["engine_before"], about["window"]), ("2" * 64, "1.2.0", "1.2.0"))
        self.assertNotIn("window_before", about)
        ready = git(self.repo, "rev-parse", "HEAD")
        for files, named in (({"patches/window/qemu/1.2.0/0002.patch": "new"}, "patches/window/qemu/1.2.0/0002.patch"), ({"manifests/window.xml": "new"}, "manifests/window.xml"),
                             ({"patches/gfxstream/1/0001.patch": "new"}, "patches/gfxstream/1/0001.patch"),
                             ({flow.SERIES: json.dumps([{"dir": "engine/x", "count": 2}, {**window, "count": 2}])}, flow.SERIES)):
            with self.subTest(named=named):
                commit(self.repo, files)
                self.inputs(f"变了（{re.escape(named)}）.*RELEASING")
                git(self.repo, "reset", "-q", "--hard", ready)
        # Both at once
        commit(self.repo, {**lock("1.3.0"), "patches/window/qemu/1.3.0/0001.patch": "new",
                           flow.SERIES: json.dumps([{"dir": "engine/x", "count": 2}, {"dir": "window/qemu/1.3.0", "count": 1}])})
        self.inputs("补丁或窗口登记在 v1.2.0 以后变了")
        release.save(self.root / "window.json", {"version": "1.3.0"})
        about = self.inputs(says="引擎从 1.2.0 换到 1.3.0；窗口从 1.2.0 换到 1.3.0")
        self.assertEqual((about["engine_before"], about["window_before"]), ("1.2.0", "1.2.0"))

    def test_which_engine_is_registered(self):
        pins = self.root / "pins.json"
        with mock.patch.object(flow.inputs, "PINS", pins):
            for tag, version in (("engine-win-x64-v1.3.0", "1.3.0"), ("engine-win-x64-v1.3.0-r2", "1.3.0")):
                release.save(pins, {"win-x64": {"engine": {"tag": tag}}})
                self.assertEqual(flow.registered_engine(), version)
            release.save(pins, {"win-x64": {"engine": {"tag": "something"}}})
            with self.assertRaisesRegex(ValueError, "认不出"):
                flow.registered_engine()
        self.assertRegex(flow.registered_engine(), r"^\d+\.\d+\.\d+$")

    def test_the_previous_release_reused_an_older_engine(self):
        commit(self.repo, {"release/1.2.0.engine-sources.json": json.dumps({"artifact_sha256": "1" * 64})})
        git(self.repo, "tag", "-f", "v1.2.0")
        self.inputs("登记的新引擎")
        self.engine("1" * 64)
        self.inputs()

    def test_the_previous_release_had_no_windows_package(self):
        commit(self.repo, {"release/1.2.0.engine-sources.json": json.dumps({"artifact_sha256": "1" * 64})})
        git(self.repo, "tag", "-f", "v1.2.0")
        self.engine("1" * 64)
        git(self.repo, "rm", "-q", "release/1.2.0.engine-sources.json")
        commit(self.repo, {"release/1.2.1.components.json": json.dumps({**self.table, "version": "1.2.1"})})
        git(self.repo, "tag", "v1.2.1")
        self.releases["v1.2.1"] = ["ModAVD-1.2.1-linux-x64.tar.gz"]
        with mock.patch.object(self, "previous", "v1.2.1", create=True):
            self.inputs()   # the engine of 1.2.0 counts
        self.releases["v1.2.1"].append("ModAVD-1.2.1-win-x64.zip")
        with mock.patch.object(self, "previous", "v1.2.1", create=True):
            self.inputs("登记的新引擎")


class Workflow(unittest.TestCase):
    """What nobody would notice until a release."""

    def setUp(self):
        self.plan, self.release = WORKFLOW[WORKFLOW.index("\n  plan:\n"):WORKFLOW.index("\n  release:\n")], WORKFLOW[WORKFLOW.index("\n  release:\n"):]

    def test_the_tokens(self):
        action = (ROOT / ".github/actions/release-token/action.yml").read_text(encoding="utf-8")
        self.assertRegex(action, r"uses: actions/create-github-app-token@[0-9a-f]{40} #")
        self.assertEqual(len(re.findall(r"uses: \$/\.github/actions/release-token", self.release)), WORKFLOW.count("secrets."))
        self.assertGreater(WORKFLOW.count("secrets."), 0)
        self.assertNotIn("create-github-app-token", WORKFLOW)
        for name in ("package-windows.yml", "release-draft.yml"):
            text = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
            self.assertNotIn("environment:", text)
            self.assertNotIn("secrets.", text)

    def test_what_runs_without_approval(self):
        for word in ("secrets.", "vars.", "environment:", "write", "RELEASE_TOKEN", "release-token", "secrets:"):
            self.assertNotIn(word, self.plan.replace("GITHUB_", "").replace("merge-tree --write-tree", ""), word)
        chain = re.findall(r"release-chain\.ps1(?:.*`\n)*.*", self.plan)
        self.assertEqual([("-DryRun" in c, "-Until changelog" in c) for c in chain], [(True, True), (True, False)])
        self.assertEqual(set(re.findall(r"\$env:TOOL ([a-z-]+)", self.plan)), {"start", "show", "report"})
        self.assertNotIn("dispatches", self.plan)
        self.assertEqual(re.findall(r"^    permissions:\n((?:      .*\n)+)", self.plan, re.M),
                         ["      actions: read\n      contents: read\n      issues: read\n      pull-requests: read\n"])

    def test_the_gate(self):
        self.assertIn("\npermissions: {}\n", WORKFLOW)
        self.assertIn("github.ref == 'refs/heads/main'", self.plan)
        self.assertRegex(self.release, r"\n    needs: plan\n    if: \$\{\{ !inputs\.dry_run \}\}\n(.*\n){2}    environment: release\b")
        self.assertEqual(len(re.findall(r"^    runs-on:", WORKFLOW, re.M)), 2)
        self.assertNotRegex(WORKFLOW, r"run:[^\n]*\$\{\{")
        # Nothing is pushed before the key was tried and what was approved was compared.
        steps = re.findall(r"^        id: ([a-z-]+)", self.release, re.M)
        self.assertEqual(steps[:8], ["identity", "start", "engine-identity", "prepare", "agree", "tested", "push-token", "push"])

    def test_every_step_does_what_its_name_says(self):
        gate = "steps.start.outputs.gate"
        unmerged, waits, goes = "steps.start.outputs.commit == ''", f"{gate} == 'make'", f"{gate} != 'make'"
        new, public = f"{unmerged} && {gate} != 'ready'", "!cancelled() && steps.publish.outputs.public == 'true'"
        engine = "steps.start.outputs.engine == 'true'"
        wanted = {"identity": (None, None), "start": ("start", None), "engine-identity": (None, engine), "prepare": (None, new), "agree": ("agree", f"{gate} != 'ready'"),
                  "tested": ("tested", f"{gate} == 'ready'"), "push-token": (None, new), "push": ("push", new),
                  "package": ("package", new), "pull-token": (None, new), "pull-request": (None, new), "checks": ("checks", unmerged),
                  "hand-over": ("hand-over", waits), "merge-token": (None, goes), "merge": ("merge", f"{unmerged} && {goes}"),
                  "sources-token": (None, f"{engine} && {goes}"), "sources": ("sources", f"{engine} && {goes}"), "draft": ("draft", goes),
                  "publish-token": (None, goes), "publish": ("publish", goes), "back-token": (None, public),
                  "merge-back": ("merge-back", public), "follow": ("follow", "!cancelled() && steps.publish.outcome == 'success'")}
        found = {}
        for step in re.split(r"\n      - ", self.release)[1:]:
            if name := re.search(r"^        id: ([a-z-]+)", step, re.M):
                command, when = re.findall(r"\$env:TOOL ([a-z-]+)", step), re.search(r"^        if: \$\{\{ (.*?) \}\}", step, re.M)
                found[name[1]] = (command[0] if command else None, when and when[1])
                self.assertLessEqual(len(command), 1)
        self.assertEqual(list(found.items()), list(wanted.items()))

    def test_the_first_token_asks_for_everything_the_later_ones_do(self):
        asked = [set(re.findall(r"^          (contents|pull-requests|workflows): write", step, re.M))
                 for step in re.split(r"\n      - ", self.release) if "/release-token" in step and "repositories:" not in step]
        self.assertEqual(asked[0], set().union(*asked[1:]))
        self.assertEqual(asked[0], {"contents", "pull-requests", "workflows"})

    def test_the_tokens_for_the_engine(self):
        """They are for its repositories and for nothing else, and the first is tried before anything is pushed."""
        steps = [s for s in re.split(r"\n      - ", self.release) if "repositories:" in s]
        self.assertEqual([re.search(r"id: (\S+)", s)[1] for s in steps], ["engine-identity", "sources-token"])
        for step in steps:
            named = re.search(r"repositories: (\S+)", step)[1].split(",")
            self.assertEqual({f"ModAVD/{n}" for n in named}, {repo for _, repo, _, _ in flow.sources.ENGINE.values()})
            self.assertEqual(re.findall(r"^          ([a-z-]+): write", step, re.M), ["contents", "workflows"])
        self.assertEqual(self.release.count("steps.sources-token.outputs.token"), 1)
        self.assertNotIn("steps.engine-identity.outputs", self.release)
        self.assertIn("        repositories: ${{ inputs.repositories }}\n", (ROOT / ".github/actions/release-token/action.yml").read_text(encoding="utf-8"))

    def test_a_dry_run_ends_with_what_the_checks_and_main_would_say(self):
        rehearse = self.plan[self.plan.index("        id: rehearse"):]
        places = [rehearse.index(part) for part in ("-DryRun", "scripts/checks.py') metadata", "scripts/privacy.py') $made", "merge-tree --write-tree refs/remotes/upstream/main HEAD", "id: how" if "id: how" in rehearse else "name: How to go on")]
        self.assertEqual(places, sorted(places))

    def test_merging_back_only_depends_on_the_release_being_public(self):
        for name in ("back-token", "merge-back"):
            self.assertRegex(self.release, rf"id: {name}\n        if: \$\{{\{{ !cancelled\(\) && steps\.publish\.outputs\.public == 'true' \}}\}}\n")

    def test_the_names_it_looks_for(self):
        self.assertIn("run-name: Package for Windows ${{ inputs.version }} ${{ inputs.content }}\n",
                      (ROOT / flow.package.WORKFLOW).read_text(encoding="utf-8"))
        self.assertIn("run-name: Release draft v${{ inputs.version }}\n", (ROOT / ".github/workflows/release-draft.yml").read_text(encoding="utf-8"))
        self.assertIn("\n  pull_request:\n", (ROOT / flow.CHECKS).read_text(encoding="utf-8"))
        for name in flow.FOLLOW:
            self.assertRegex((ROOT / ".github/workflows" / name).read_text(encoding="utf-8"), r"\n  release:\n    types: \[published")
        self.assertIn("Package-Run: $($CiPackage.run)", (PUBREL / "release-chain.ps1").read_text(encoding="utf-8"))
        self.assertEqual(flow.PACKAGE_RUN.findall("x\nPackage-Run: 12\nPackage-Run: 0\n"), ["12"])
        self.assertIn('"Regression: pending $mark"', (PUBREL / "release-chain.ps1").read_text(encoding="utf-8"))
        self.assertIn('"head=$head run=$($ci.run) attempt=$($ci.attempt)"', (PUBREL / "release-chain.ps1").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
