"""engine_sources.py against repositories on this disk: ModAVD with its patches, and the repositories of the engine."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PUBREL = Path(__file__).resolve().parents[2] / "tools/pubrel"
sys.path.insert(0, str(PUBREL))
import engine_sources as sources

IDENTITY = ("-c", "user.name=Somebody", "-c", "user.email=somebody@example.com", "-c", "core.autocrlf=false")
GOLDFISH, QEMU = "hardware/generic/goldfish", "third_party/qemu"


def git(repo, *args, **options):
    return subprocess.run(["git", "-C", str(repo), *IDENTITY, *args], check=True, capture_output=True, encoding="utf-8", **options).stdout.strip()


def commit(repo, files, message="x"):
    for path, text in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_bytes(text.encode())
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def base_md(*versions):
    return "\n".join(["## 新一代引擎（`patches/engine/`）", "", "| 新引擎版本 | 编成品的版本 | 成品 SHA-256 | goldfish 补丁目录 | QEMU 提交 | gfxstream 提交 |",
                      "| --- | --- | --- | --- | --- | --- |", *(f"| {v} | {v} | {'1' * 64} | g | q | x |" for v in versions), ""])


class EngineSources(unittest.TestCase):
    """1.2.0 had an engine, 1.2.1 kept it, 1.3.0 has a new one: one more patch for goldfish and none for QEMU."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.series, self.hosted = {}, {}
        self.repo = self.root / "ModAVD"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        for repo, count in ((GOLDFISH, 2), (QEMU, 1)):
            self.make(repo, count)
        self.record("v1.2.0", GOLDFISH, QEMU)
        commit(self.repo, {"package/a.bat": "new"})
        git(self.repo, "tag", "v1.2.1")
        self.add(GOLDFISH, "third.txt", "three\r\n")
        self.release = self.record("v1.3.0", GOLDFISH, QEMU, built="1.2.0")
        self.jobs = 0

    def make(self, repo, count):
        """A repository of the engine: upstream, the patches of 1.2.0, its branch and tag on GitHub"""
        name, full, branch, tag = sources.ENGINE[repo]
        upstream = self.root / f"upstream-{name}"
        upstream.mkdir()
        git(upstream, "init", "-q", "-b", "main")
        start = commit(upstream, {"a.txt": "a\r\nb\n"})
        self.series[repo] = {"dir": f"engine/{name}/1", "repo": repo, "base": start, "count": 0, "tree": "", "head": "0" * 40}
        self.hosted[full] = self.root / f"{name}.git"
        for i in range(count):
            self.add(repo, f"{i}.txt", f"{i}\n")
        subprocess.run(["git", "init", "-q", "--bare", str(self.hosted[full])], check=True)
        head = git(upstream, "rev-parse", "HEAD")
        git(upstream, "push", "-q", str(self.hosted[full]), f"{head}:refs/heads/{branch}release/1.2", f"{head}:refs/tags/{tag}v1.2.0")

    def add(self, repo, path, text, message="add a file"):
        """One more patch in ModAVD, made from a commit in the upstream repository"""
        entry, upstream = self.series[repo], self.root / f"upstream-{sources.ENGINE[repo][0]}"
        commit(upstream, {path: text}, message)
        patch = subprocess.run(["git", "-C", str(upstream), "format-patch", "-1", "--stdout"], check=True, capture_output=True).stdout
        entry.update(count=entry["count"] + 1, tree=git(upstream, "rev-parse", "HEAD^{tree}"))
        target = self.repo / "patches" / entry["dir"] / f"{entry['count']:04d}-add.patch"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(patch)

    def record(self, tag, *repos, built=None):
        window = {"dir": "window/qemu/1.2.0", "repo": "external/qemu", "base": "b" * 40, "count": 9, "tree": "t" * 40, "head": "0" * 40}
        made = commit(self.repo, {sources.SERIES: json.dumps([window, *(self.series[r] for r in repos)]), sources.BASE: base_md(built or tag[1:])})
        git(self.repo, "tag", "-f", tag)
        return made

    def replay(self, fails=None, version="1.3.0", previous="v1.2.1"):
        self.jobs += 1
        self.work = self.root / f"work-{self.jobs}"
        with contextlib.redirect_stdout(io.StringIO()):
            if fails:
                with self.assertRaisesRegex(ValueError, fails):
                    sources.replay(self.repo, f"v{version}", previous, version, self.work, self.url)
                return None
            return sources.replay(self.repo, f"v{version}", previous, version, self.work, self.url)

    def url(self, full):
        return str(self.hosted[full])

    def push(self, made, fails=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            if fails:
                with self.assertRaisesRegex(ValueError, fails):
                    sources.push(made, self.work, "secret", self.url)
            else:
                sources.push(made, self.work, "secret", self.url)
        self.assertNotIn("secret", out.getvalue())
        return out.getvalue()

    def refs(self, repo):
        listed = git(self.hosted[sources.ENGINE[repo][1]], "for-each-ref", "--format=%(refname) %(objectname)")
        return dict(line.split() for line in listed.splitlines())

    def test_the_new_patches_go_on_top_of_the_last_engine(self):
        before = self.refs(GOLDFISH), self.refs(QEMU)
        goldfish, qemu = self.replay()
        self.assertEqual({k: goldfish[k] for k in ("Name", "Repo", "Dir", "Branch", "Tag", "PrevBranch")},
                         {"Name": "goldfish", "Repo": "ModAVD/ModAVDGoldfish", "Dir": "engine/goldfish/1", "Branch": "release/1.3", "Tag": "v1.3.0", "PrevBranch": "release/1.2"})
        self.assertEqual({k: qemu[k] for k in ("Name", "Branch", "Tag", "PrevBranch")},
                         {"Name": "qemu11", "Branch": "next/release/1.3", "Tag": "next-v1.3.0", "PrevBranch": "next/release/1.2"})
        clone = self.work / "goldfish"
        self.assertEqual(git(clone, "rev-parse", f"{goldfish['Head']}^{{tree}}"), self.series[GOLDFISH]["tree"])
        self.assertEqual(git(clone, "rev-parse", f"{goldfish['Head']}^"), goldfish["Prev"])
        self.assertEqual(qemu["Head"], qemu["Prev"], "no new patches: the same source under the new names")
        self.assertEqual(git(clone, "log", "-1", "--format=%an|%cn|%ad|%cd").split("|")[:2], ["Somebody", sources.COMMITTER[0]])
        self.assertEqual(*git(clone, "log", "-1", "--format=%ad|%cd").split("|"))
        self.assertEqual((self.refs(GOLDFISH), self.refs(QEMU)), before, "nothing is pushed")

    def test_the_same_commits_every_time(self):
        first = self.replay()
        # What release-chain.ps1 has set for its own commits
        with mock.patch.dict(os.environ, {"GIT_AUTHOR_NAME": "x", "GIT_AUTHOR_EMAIL": "x@example.com", "GIT_AUTHOR_DATE": "2027-01-01T00:00:00Z", "GIT_COMMITTER_NAME": "x",
                                          "GIT_COMMITTER_EMAIL": "x@example.com", "GIT_COMMITTER_DATE": "2027-01-01T00:00:00Z"}):
            self.assertEqual(self.replay(), first)

    def test_push_creates_and_goes_on(self):
        made = self.replay()
        self.push(made)
        self.assertEqual({k: v for k, v in self.refs(GOLDFISH).items() if "1.3" in k}, {"refs/heads/release/1.3": made[0]["Head"], "refs/tags/v1.3.0": made[0]["Head"]})
        self.assertEqual({k: v for k, v in self.refs(QEMU).items() if "1.3" in k}, {"refs/heads/next/release/1.3": made[1]["Head"], "refs/tags/next-v1.3.0": made[1]["Head"]})
        self.assertIn("已经有", self.push(self.replay()))
        git(self.hosted["ModAVD/ModAVDQemu"], "update-ref", "-d", "refs/tags/next-v1.3.0")   # it stopped halfway
        self.push(self.replay())
        self.assertEqual(self.refs(QEMU)["refs/tags/next-v1.3.0"], made[1]["Head"])

    def test_push_stops_before_the_first_one_when_a_name_is_taken(self):
        made = self.replay()
        qemu = self.hosted["ModAVD/ModAVDQemu"]
        git(qemu, "update-ref", "refs/heads/next/release/1.3", git(qemu, "rev-parse", "refs/tags/next-v1.2.0^"))
        self.push(made, fails="ModAVD/ModAVDQemu 已经有 refs/heads/next/release/1.3.*都还没动")
        self.assertNotIn("refs/heads/release/1.3", self.refs(GOLDFISH))

    def test_a_repository_that_refuses(self):
        made = self.replay()
        real = subprocess.run

        def run(args, **options):
            if "push" in args:
                self.assertEqual(options["env"]["GH_TOKEN"], "secret")
                self.assertNotIn("secret", " ".join(args))
                return subprocess.CompletedProcess(args, 1, "", "remote: Permission denied")
            return real(args, **options)
        with mock.patch.object(sources.subprocess, "run", run):
            self.push(made, fails="(?s)推不上 ModAVD/ModAVDGoldfish.*Permission denied.*应用没装到")

    def test_the_patches_have_to_continue_the_last_engine(self):
        first = self.repo / "patches/engine/goldfish/1/0001-add.patch"
        text = first.read_bytes()
        first.write_bytes(text.replace(b"add a file", b"add this file"))
        self.record("v1.3.0", GOLDFISH, QEMU, built="1.2.0")
        self.replay(fails="上一版带过的补丁改过.*RELEASING")
        first.write_bytes(text)
        for key, value, why in (("base", "f" * 40, "换了基线或目录"), ("dir", "engine/goldfish/2", "换了基线或目录"), ("count", 7, "有 3 个补丁.*记的是 7"),
                                ("tree", "f" * 40, "回放出来的源码 是 3 个补丁.*记的是 3 个、ffff")):
            with self.subTest(key=key):
                with mock.patch.dict(self.series[GOLDFISH], {key: value}):
                    self.record("v1.3.0", GOLDFISH, QEMU, built="1.2.0")
                self.replay(fails=why)
        self.record("v1.3.0", GOLDFISH, built="1.2.0")
        self.replay(fails="third_party/qemu 没有了")

    def test_a_first_or_unknown_group(self):
        self.make("third_party/libslirp", 1)
        self.record("v1.3.0", GOLDFISH, QEMU, "third_party/libslirp", built="1.2.0")
        self.replay(fails="第一次带的.*RELEASING")
        with mock.patch.dict(self.series[QEMU], {"repo": "third_party/other"}):
            self.record("v1.3.0", GOLDFISH, QEMU, built="1.2.0")
        self.replay(fails="不知道它的源码推到哪里")

    def test_what_is_published_has_to_be_what_was_recorded(self):
        goldfish = self.hosted["ModAVD/ModAVDGoldfish"]
        git(goldfish, "update-ref", "refs/tags/v1.2.0", git(goldfish, "rev-parse", "refs/tags/v1.2.0^"))
        self.replay(fails="ModAVD/ModAVDGoldfish 的 v1.2.0 是 1 个补丁.*记的是 2 个")

    def test_a_patch_that_does_not_apply_or_names_a_co_author(self):
        self.add(GOLDFISH, "fourth.txt", "4\n", "add\n\nCo-authored-by: Tool <tool@example.com>")
        self.record("v1.3.0", GOLDFISH, QEMU, built="1.2.0")
        self.replay(fails="Co-authored-by")
        (self.repo / "patches/engine/goldfish/1/0004-add.patch").write_bytes((self.repo / "patches/engine/goldfish/1/0001-add.patch").read_bytes())
        self.record("v1.3.0", GOLDFISH, QEMU, built="1.2.0")
        self.replay(fails="git am")

    def test_the_command(self):
        out, err, listed = io.StringIO(), io.StringIO(), self.root / "made.json"
        options = ["replay", "--repository", str(self.repo), "--commit", "v1.3.0", "--previous", "v1.2.1", "--version", "1.3.0", "--work", str(self.root / "c"), "--output", str(listed)]
        with mock.patch.object(sources, "github", self.url), mock.patch.object(sources.replay, "__defaults__", (self.url,)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(sources.main(options), 0)
            self.assertEqual(sources.main([*options[:-4], "--work", str(self.root / "d"), "--output", str(listed), "--previous", "v0.0.1"]), 1)
        self.assertEqual([m["Name"] for m in json.loads(listed.read_text(encoding="utf-8"))], ["goldfish", "qemu11"])
        self.assertIn("引擎源码：", err.getvalue())


if __name__ == "__main__":
    unittest.main()
