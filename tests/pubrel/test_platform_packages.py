"""Linux and macOS packages that a release takes in by their registration alone. No network: GitHub's answers are fixed."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
PUBREL = ROOT / "tools/pubrel"
sys.path[:0] = [str(PUBREL), str(ROOT / "scripts")]
import platform_packages as platforms
import release_records as records

VERSION = "1.2.3"


def package(platform, digit="1", version=VERSION):
    names = records.release_files(version, [records.platform_package(version, platform)])
    return {"version": version, "package": {"repo": "ModAVD/ModAVDPrebuilts", "tag": f"package-{platform}-v{version}",
                                            "files": {name: digit * 64 for name in names}}}


def table(**sections):
    return json.dumps({"schema": 1, "version": "1.2.3", **{k.replace("_", "-"): v for k, v in sections.items()}})


class Registrations(unittest.TestCase):
    def changed(self, now, before=None):
        return [p["platform"] for p in platforms.changed(now, before)]

    def test_only_packages_that_are_new_are_checked(self):
        linux, mac = package("linux-x64"), package("macos-arm64")
        both = table(linux_x64=linux, macos_arm64=mac)
        self.assertEqual(platforms.changed(table(linux_x64=linux)), [{"platform": "linux-x64", "version": VERSION}])
        self.assertEqual(self.changed(both), ["linux-x64", "macos-arm64"])
        self.assertEqual(self.changed(both, table(linux_x64=linux)), ["macos-arm64"])
        self.assertEqual(self.changed(both, table(linux_x64=package("linux-x64", "2"), macos_arm64=mac)), ["linux-x64"])
        for before in (both, table(linux_x64={**linux, "window": {"tag": "a"}}, macos_arm64=mac, version="1.2.2")):
            self.assertEqual(self.changed(both, before), [])   # neither the inputs nor the Windows ones matter
        self.assertEqual(self.changed(table(linux_x64={"version": VERSION, "window": {}})), [])
        self.assertEqual(self.changed(table(), both), [])
        broken = package("linux-x64")
        broken["package"]["files"].popitem()
        with self.assertRaisesRegex(ValueError, "needs exactly"):
            self.changed(table(linux_x64=broken))


class Record(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        notes = mock.patch.object(platforms.desktop, "release_notes", return_value="text")
        self.port_notes = notes.start()
        self.addCleanup(notes.stop)
        self.repo = self.dir / "repo"
        self.repo.mkdir()
        self.git("init", "-q")
        self.linux = package("linux-x64")
        self.before = self.commit(table())
        self.registered = self.commit(table(linux_x64=self.linux))
        self.later = self.commit(table(linux_x64=self.linux, version="1.2.4"))
        self.git("checkout", "-q", "--detach", self.before)
        self.elsewhere = self.commit(table(linux_x64=self.linux), "elsewhere")
        self.git("checkout", "-q", "--detach", self.later)
        self.runs = [self.run_of(self.registered)]
        self.jobs = {1: [self.job()]}
        self.release = {"draft": False, "assets": [{"name": n, "size": 10 + i, "digest": f"sha256:{d}"}
                                                   for i, (n, d) in enumerate(self.linux["package"]["files"].items())]}

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
                               "-c", "core.autocrlf=false", *args], check=True, capture_output=True, encoding="utf-8").stdout.strip()

    def commit(self, text, message="table"):
        path = self.repo / platforms.TABLE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    @staticmethod
    def run_of(commit, number=1, **changes):
        here = {"full_name": "ModAVD/ModAVD"}
        return {"id": number, "repository": here, "head_repository": here, "path": platforms.WORKFLOW, "head_branch": "main",
                "event": "push", "head_sha": commit, **changes}

    @staticmethod
    def job(name=f"linux-x64 {VERSION}", status="completed", conclusion="success"):
        return {"name": name, "status": status, "conclusion": conclusion, "html_url": "https://github.com/job"}

    def api(self, path):
        if path == f"repos/ModAVD/ModAVDPrebuilts/releases/tags/package-linux-x64-v{VERSION}":
            return self.release
        if path.startswith("repos/ModAVD/ModAVD/actions/workflows/desktop-package.yml/runs?branch=main"):
            return {"workflow_runs": self.runs}
        return {"jobs": self.jobs[int(path.split("/runs/")[1].split("/")[0])]}

    def record(self, *options, version=VERSION):
        printed, target = io.StringIO(), self.dir / "record.json"
        target.unlink(missing_ok=True)
        argv = ["platform_packages.py", "record", "--version", version, "--output", str(target), *(options or ("--platform", "linux-x64"))]
        with (mock.patch.object(platforms.ci, "api", self.api), mock.patch.object(platforms, "REPO_ROOT", self.repo),
              mock.patch.object(platforms.inputs, "PINS", self.repo / platforms.TABLE), mock.patch.object(sys, "argv", argv),
              contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed)):
            code = platforms.main()
        self.assertEqual(code == 0, target.is_file())
        return code, json.loads(target.read_text(encoding="utf-8")) if code == 0 else printed.getvalue()

    def refused(self, message, **options):
        code, text = self.record(**options)
        self.assertEqual(code, 1, text)
        self.assertRegex(text, message)

    def test_sizes_come_from_the_release(self):
        code, record = self.record()
        self.assertEqual(code, 0, record)
        self.assertEqual(record, {"platform": "linux-x64", "repo": "ModAVD/ModAVDPrebuilts", "tag": f"package-linux-x64-v{VERSION}", "files": {
            f"ModAVD-{VERSION}-linux-x64.tar.gz": {"bytes": 10, "sha256": "1" * 64},
            f"ModAVD-{VERSION}-linux-x64-sources.tar.gz": {"bytes": 11, "sha256": "1" * 64}}})

    def test_the_release_must_have_the_registered_files(self):
        good = self.release["assets"]
        for assets in (good[:1], [{**good[0], "digest": "sha256:" + "2" * 64}, good[1]], [{**good[0], "digest": None}, good[1]],
                       [{**good[0], "size": 0}, good[1]]):
            self.release["assets"] = assets
            self.refused("does not have ModAVD-1.2.3-linux-x64")
        self.release = {"draft": True, "assets": good}
        self.refused("is a draft")

    def test_the_check_must_have_passed_for_this_registration_on_main(self):
        self.runs = []
        self.refused("never checked on main: gh workflow run desktop-package.yml")
        fork = {"full_name": "someone/ModAVD"}
        for run in (self.run_of(self.before), self.run_of(self.elsewhere), self.run_of("f" * 40), self.run_of("--all"),
                    self.run_of(self.registered, event="pull_request"), self.run_of(self.registered, head_branch="feat/x"),
                    self.run_of(self.registered, repository=fork), self.run_of(self.registered, head_repository=fork),
                    self.run_of(self.registered, path=".github/workflows/check.yml")):
            self.runs = [run]
            with self.subTest(run=run):
                self.refused("never checked on main")
        self.runs = [self.run_of(self.registered)]
        for job in (self.job("linux-x64 1.2.2"), self.job("macos-arm64 1.2.3"), self.job("Newly registered packages")):
            self.jobs[1] = [job]
            self.refused("never checked on main")
        for job in (self.job(conclusion="failure"), self.job(conclusion="cancelled"), self.job(status="in_progress", conclusion=None)):
            self.jobs[1] = [self.job("macos-arm64 1.2.3"), job]
            self.refused("did not pass .*https://github.com/job")

    def test_the_last_check_counts(self):
        self.runs = [self.run_of(self.later, 2, event="workflow_dispatch"), self.run_of(self.registered)]
        self.jobs[2] = [self.job(conclusion="failure")]
        self.refused("did not pass")
        self.jobs = {1: [self.job(conclusion="failure")], 2: [self.job()]}
        self.assertEqual(self.record()[0], 0)
        self.jobs = {1: [self.job()], 2: []}   # a run in which the other platform was new
        self.assertEqual(self.record()[0], 0)

    def test_only_what_is_registered_for_this_version(self):
        self.refused("is for '1.2.3', not 1.2.5", version="1.2.5")
        self.commit(table(linux_x64={"version": VERSION, "window": self.linux["package"]}))
        self.refused("no finished package for linux-x64")

    def test_the_announcement_text_must_be_there(self):
        self.port_notes.side_effect = ValueError("ports/linux/RELEASE-NOTES.md is missing")
        self.refused("RELEASE-NOTES.md is missing")

    def test_a_folder_is_checked_here(self):
        folder = self.dir / "assets"
        folder.mkdir()
        names = list(self.linux["package"]["files"])
        for name in names:
            (folder / name).write_bytes(b"x" * len(name))
        self.runs = None   # nothing is asked
        with mock.patch.object(platforms.desktop, "check", return_value=dict.fromkeys(names, "3" * 64)):
            code, record = self.record("--assets", str(folder))
        self.assertEqual((code, record["repo"], record["files"][names[0]]), (0, "", {"bytes": len(names[0]), "sha256": "3" * 64}))
        with mock.patch.object(platforms.desktop, "check", side_effect=ValueError("unsafe path")):
            self.assertRegex(self.record("--assets", str(folder))[1], "unsafe path")


if __name__ == "__main__":
    unittest.main()
