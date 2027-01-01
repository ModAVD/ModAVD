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


def unversioned(platform, digit="1"):
    """The section of a package that goes into whatever release is next"""
    return {"package": {**package(platform, digit, records.UNVERSIONED)["package"], "tag": f"package-{platform}-1"}}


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

    def test_a_package_without_a_version_is_checked_as_0_0_0(self):
        now = table(linux_x64=unversioned("linux-x64"))
        self.assertEqual(platforms.changed(now), [{"platform": "linux-x64", "version": "0.0.0"}])
        self.assertEqual(platforms.changed(now, now), [])
        for before in (table(linux_x64=unversioned("linux-x64", "2")), table(linux_x64=package("linux-x64"))):
            self.assertEqual(self.changed(now, before), ["linux-x64"])
        self.assertEqual(self.changed(table(linux_x64={"window": {}})), [])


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
        if path in (f"repos/ModAVD/ModAVDPrebuilts/releases/tags/package-linux-x64-{tag}" for tag in (f"v{VERSION}", "1")):
            return self.release
        if path.startswith("repos/ModAVD/ModAVD/actions/workflows/desktop-package.yml/runs?branch=main"):
            return {"workflow_runs": self.runs}
        return {"jobs": self.jobs[int(path.split("/runs/")[1].split("/")[0])]}

    def command(self, *args):
        printed = io.StringIO()
        with (mock.patch.object(platforms.ci, "api", self.api), mock.patch.object(platforms, "REPO_ROOT", self.repo),
              mock.patch.object(platforms.inputs, "PINS", self.repo / platforms.TABLE), mock.patch.object(sys, "argv", ["platform_packages.py", *args]),
              contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed)):
            return platforms.main(), printed.getvalue()

    def record(self, *options, version=VERSION):
        target = self.dir / "record.json"
        target.unlink(missing_ok=True)
        code, text = self.command("record", "--version", version, "--output", str(target), *(options or ("--platform", "linux-x64")))
        self.assertEqual(code == 0, target.is_file())
        return code, json.loads(target.read_text(encoding="utf-8")) if code == 0 else text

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

    def register_unversioned(self, digit="1"):
        """Registered on main and checked there"""
        self.pin = unversioned("linux-x64", digit)["package"]
        self.runs = [self.run_of(self.commit(table(linux_x64={"package": self.pin})), 3)]
        self.jobs[3] = [self.job("linux-x64 0.0.0")]
        self.release = {"draft": False, "assets": [{"name": n, "size": 5, "digest": f"sha256:{d}"} for n, d in self.pin["files"].items()]}

    def released(self, version, registered=None, platform="linux-x64"):
        """Publish `version` with a package of the platform: one that was given its version, one that had it, or none (platform=None)"""
        assets = {f"ModAVD-{version}-win-x64.zip": {"bytes": 1, "sha256": "0" * 64, "platform": "win-x64", "full": False}}
        if platform:
            assets[f"ModAVD-{version}-{platform}.tar.gz"] = {"platform": platform, "full": False, **({"registered": registered} if registered else {})}
        path = self.repo / f"release/{version}.assets.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(assets), encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", version)
        self.git("tag", f"v{version}")

    def test_a_registration_without_a_version_names_no_files_of_the_release_yet(self):
        self.register_unversioned()
        for version in (VERSION, "1.9.0"):
            self.assertEqual(self.record(version=version), (0, {"platform": "linux-x64", "registered": self.pin}))
        self.jobs[3] = [self.job("linux-x64 0.0.0", conclusion="failure")]
        self.refused("did not pass")
        self.register_unversioned("2")   # the check was of the one before
        self.runs = [self.run_of(self.git("rev-parse", "HEAD~1"), 3)]
        self.refused("linux-x64 0.0.0 package was never checked on main")

    def test_the_same_package_goes_out_once(self):
        self.register_unversioned()
        first = self.pin
        carried = lambda version=VERSION: self.command("carried", "--version", version, "--platform", "linux-x64")
        self.assertEqual(carried(), (0, "\n"))
        self.git("tag", "v1.1.0")   # a release that keeps its records as attachments
        self.released("1.1.1", first, "macos-arm64")
        self.assertEqual(carried(), (0, "\n"))
        self.released("1.2.0", first)
        self.released("1.2.1", platform=None)
        self.assertEqual(carried(), (0, "v1.2.0\n"))   # also when a release without the platform came after it
        self.assertEqual(carried("1.2.0"), (0, "\n"))   # only what came before counts
        moved = {**first, "tag": "elsewhere"}
        self.commit(table(linux_x64={"package": moved}))
        self.assertEqual(carried(), (0, "v1.2.0\n"))   # the same files
        self.register_unversioned("2")
        self.assertEqual(carried(), (0, "\n"))
        self.released("1.2.2", self.pin)
        self.commit(table(linux_x64={"package": first}))
        self.assertEqual(carried(), (0, "\n"))   # back to the one before
        self.released("1.2.3")   # one with the version in it
        self.register_unversioned("2")
        self.assertEqual(carried("1.2.4"), (0, "\n"))

    def test_every_waiting_package_gets_the_version(self):
        self.register_unversioned()
        mac = unversioned("macos-arm64")["package"]
        self.commit(table(linux_x64={"package": self.pin}, macos_arm64={"package": mac}))
        taken, output = [], self.dir / "out"
        output.mkdir()

        def download(parts, root):
            taken.append(parts["package"])
            (root / "package").mkdir()

        def stamp(version, source, target):
            self.assertEqual(source.name, "package")
            platform = "macos-arm64" if taken[-1] == mac else "linux-x64"
            target.mkdir()
            files = {}
            for name in package(platform, version=version)["package"]["files"]:
                (target / name).write_bytes(name.encode())
                files[name] = {"bytes": len(name), "sha256": "5" * 64}
            return {"platform": platform, "components": {"manager": "1.13.0"}, "files": files}

        def run():
            with mock.patch.object(platforms.inputs, "download", download), mock.patch.object(platforms.desktop, "stamp", stamp):
                return self.command("stamp", "--version", VERSION, "--output", str(output))
        self.released("1.2.0", self.pin)
        code, text = run()
        self.assertEqual((code, taken), (0, [mac]), text)
        self.assertIn(f"linux-x64: v1.2.0 had this package already, {VERSION} goes without one", text)
        names = list(package("macos-arm64")["package"]["files"])
        self.assertEqual({p.relative_to(output).as_posix() for p in output.rglob("*") if p.is_file()}, {*names, "platforms/macos-arm64.json"})
        self.assertEqual(json.loads((output / "platforms/macos-arm64.json").read_text(encoding="utf-8")), {
            "platform": "macos-arm64", "components": {"manager": "1.13.0"}, "files": {n: {"bytes": len(n), "sha256": "5" * 64} for n in names}, "registered": mac})
        taken.clear()
        self.commit(table(linux_x64=package("linux-x64"), macos_arm64={"window": {}}))
        self.assertEqual((run()[0], taken), (0, []))   # nothing waits: those with a version are left alone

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
