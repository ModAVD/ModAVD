"""Exercise the replay workflow with temporary Git repositories, without AOSP access."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import checks


class ReplayTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / "source"
        self.source.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Replay Fixture")
        self.git("config", "user.email", "fixture@users.noreply.github.com")
        self.git("config", "commit.gpgsign", "false")
        self.git("commit", "--allow-empty", "-qm", "initial")
        self.commit("patches/BASE.md", "baseline")
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return checks.git(self.source, *args)

    def commit(self, name, value):
        path = self.source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value + "\n", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-qm", value)

    def test_pr_diff(self):
        self.git("switch", "-qc", "docs")
        for path in ("docs/a.md", "ports/macos/code.py", "tests/macos/a.py", "changelog.d/a.fix.md", "README.en.md"):
            self.commit(path, path)
        head = self.git("rev-parse", "HEAD")
        self.git("switch", "-q", "main")
        self.commit("scripts/checks.py", "unrelated")
        self.git("merge", "-q", "--no-ff", "-m", "merge docs", "docs")
        self.assertTrue(checks.can_skip_replay(self.source, head))
        for wrong in ("", self.base, "HEAD", "a" * 39, "f" * 41, "z" * 40):
            self.assertFalse(checks.can_skip_replay(self.source, wrong))
        self.git("switch", "-qc", "move")
        self.git("mv", "patches/BASE.md", "docs/base.md")
        self.git("commit", "-qm", "move")
        head = self.git("rev-parse", "HEAD")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "move", "move")
        self.assertFalse(checks.can_skip_replay(self.source, head))

    def test_uncertain_or_relevant_pr_runs_replay(self):
        # A single-parent docs commit is not the merge result from GitHub.
        self.commit("docs/intro.md", "docs")
        self.assertFalse(checks.can_skip_replay(self.source, self.base))
        for branch, path in (("empty", None), ("unknown", "new/input"), ("series", "patches/series.json")):
            with self.subTest(branch=branch):
                self.git("switch", "-qc", branch)
                if path is None:
                    self.git("commit", "--allow-empty", "-qm", branch)
                else:
                    self.commit(path, branch)
                head = self.git("rev-parse", "HEAD")
                self.git("switch", "-q", "main")
                self.git("merge", "-q", "--no-ff", "-m", branch, branch)
                self.assertFalse(checks.can_skip_replay(self.source, head))

    def test_git_preserves_untrimmed_output_on_request(self):
        self.assertEqual(checks.git(self.source, "log", "-1", "--format=  %s", strip=False),
                         "  baseline\n")

    def test_fetch_is_tried_three_times(self):
        for failures, pauses in ((0, []), (2, [15, 45]), (3, [15, 45])):
            with self.subTest(failures=failures):
                answers = [RuntimeError("HTTP 500")] * failures + ["fetched"]
                with patch.object(checks, "git", side_effect=answers) as git, patch.object(checks.time, "sleep") as sleep, \
                        patch.object(checks.sys, "stderr"):
                    if failures == 3:
                        with self.assertRaisesRegex(RuntimeError, "HTTP 500"):
                            checks.fetch_base(self.root, "platform/a", self.base)
                    else:
                        self.assertEqual(checks.fetch_base(self.root, "platform/a", self.base), "fetched")
                self.assertEqual([c.args[0] for c in sleep.call_args_list], pauses)
                self.assertEqual(git.call_count, len(pauses) + 1)
                for call in git.call_args_list:
                    self.assertEqual(call.args[1:], ("fetch", "--no-tags", "--depth=1",
                                                     "https://android.googlesource.com/platform/a", self.base))

    def test_isolated_replay(self):
        series, rows, fetches = [], [], []
        for i, project in enumerate(("platform/a", "platform/a", "platform/b")):
            self.git("checkout", "-q", "--detach", self.base)
            self.commit("same-file", str(i))
            directory = f"qemu/{i}"
            self.git("format-patch", "-q", "-1", "-o", self.root / "patches" / directory)
            head = self.git("rev-parse", "HEAD")
            series.append(dict(dir=directory, upstream=project, base=self.base, head=head, count=1,
                               tree=self.git("rev-parse", "HEAD^{tree}"), platforms=[["all"]]))
            rows.append(f"| `{directory}` | {project} | {self.base} | 1 | {head} |")
        (self.root / "patches/series.json").write_text(json.dumps(series), encoding="utf-8")
        (self.root / "patches/BASE.md").write_text("\n".join(rows), encoding="utf-8")
        git = checks.git

        def local(repo, *args):
            if args[:2] == ("worktree", "add"):
                self.assertFalse(Path(args[-2]).exists())
            if args[0] == "fetch":
                fetches.append(args[-2:])
                args = (*args[:-2], self.source.as_uri(), args[-1])
            return git(repo, *args)

        work = self.root / "replay"
        with patch.object(checks, "git", local):
            checks.replay(self.root, work)
        self.assertEqual(len(fetches), 2)
        result = json.loads((work / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result, [dict(series=s["dir"], commits=1, tree=s["tree"], depth=1) for s in series])
        for i in range(3):
            repo = work / f"qemu-{i}"
            self.assertEqual(git(repo, "rev-parse", "--is-shallow-repository"), "true")
            self.assertEqual(git(repo, "show", "HEAD:same-file"), str(i))


if __name__ == "__main__":
    unittest.main()
