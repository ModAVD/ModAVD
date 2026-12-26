"""Taking in a package assembled on GitHub: where it is from, how it is unpacked, what it was made from. No network."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
import warnings
import zipfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "scripts")]
import ci_package as ci
import release_tools as release

VERSION, BUILD = "1.2.3", "0.53.0"
CONTENT, TOOLS = "c" * 40, "d" * 40
STANDARD = {"ModAVD.exe": b"program", "sdk/emulator/a.dll": b"dll"}
COMMUNITY = {"ui/flutter/b.dll": b"ui"}
SOURCES = {"SOURCES.txt": b"text", "manifest-1.xml": b"<manifest/>"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def zipped(files, top=""):
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        for name, data in files.items():
            z.writestr(top + name, data)
    return raw.getvalue()


def snapshot(**changes):
    return {"version": VERSION, "build": BUILD, "packages": release.release_records.release_packages(VERSION), "next_only": True,
            "min_updater": "0.54.0", "engine_next": {"artifact": {"sha256": "1" * 64}}, "window_runtime": {"archive": {"sha256": "2" * 64}},
            "component_resolution_sha256": "3" * 64, **changes}


def uploaded(built=None, **changes):
    """The files of the artifact below the output folder's name"""
    built = {"version": VERSION, "content": CONTENT, "tools": TOOLS, "run_id": "77", "run_attempt": "1", **(built or {})}
    return {".modavd-release.json": json.dumps({"owner": "modavd-release-v1", "path": "D:/runner", "build": BUILD}).encode(),
            "snapshot.json": json.dumps(snapshot()).encode(), "logs/built-from.json": json.dumps(built).encode(), "patches/BASE.md": b"base",
            f"ModAVD-{VERSION}-win-x64.zip": zipped(STANDARD), f"ModAVD-{VERSION}-win-x64-full.zip": zipped({**STANDARD, **COMMUNITY}),
            f"ModAVD-{VERSION}-sources.zip": zipped(SOURCES, f"ModAVD-{VERSION}-sources/"), **changes}


def run(**changes):
    return {"id": 77, "run_attempt": 2, "run_started_at": "2027-01-01T10:00:00Z", "repository": {"full_name": "ModAVD/ModAVD"},
            "head_repository": {"full_name": "ModAVD/ModAVD"}, "path": ".github/workflows/package-windows.yml@refs/heads/main",
            "event": "workflow_dispatch", "head_branch": "main", "status": "completed", "conclusion": "success", "head_sha": TOOLS, **changes}


def artifact(data=b"", **changes):
    return {"id": 5, "name": f"ModAVD-{VERSION}-win-x64", "created_at": "2027-01-01T10:20:00Z", "expired": False,
            "digest": "sha256:" + sha(data), **changes}


class Origin(unittest.TestCase):
    def test_only_a_finished_manual_run_on_main_counts(self):
        name = f"ModAVD-{VERSION}-win-x64"
        old = artifact(id=4, created_at="2027-01-01T09:00:00Z")   # of attempt 1
        self.assertEqual(ci.check_run(run(), [old, artifact(), artifact(id=6, name="other")], name)["id"], 5)
        ci.check_run(run(path=".github/workflows/package-windows.yml"), [artifact()], name)
        fork = {"full_name": "someone/ModAVD"}
        for change in (dict(repository=fork), dict(head_repository=fork), dict(head_repository=None), dict(path=".github/workflows/check.yml"),
                       dict(event="pull_request"), dict(event="push"), dict(head_branch="release/0.60"), dict(status="in_progress"),
                       dict(conclusion="failure"), dict(conclusion=None), dict(head_sha="main")):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "^Run 77"):
                ci.check_run(run(**change), [artifact()], name)
        for listed in ([], [old], [artifact(), artifact(id=8)], [artifact(name="other")], [artifact(expired=True)], [artifact(digest=None)],
                       [artifact(digest="sha1:x")]):
            with self.subTest(listed=listed), self.assertRaisesRegex(ValueError, "^Run 77"):
                ci.check_run(run(), listed, name)


class Artifact(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name).resolve()

    def fetch(self, data, which="77", *, answer=None, served=None, code=0):
        """`ci_package.py fetch` against a fake gh; its JSON"""
        def gh(cmd, stdout, check):
            self.assertEqual(cmd[-1], "repos/ModAVD/ModAVD/actions/artifacts/5/zip")
            self.downloaded += 1
            stdout.write(data if served is None else served)
            return SimpleNamespace(returncode=code)

        def api(path):
            self.asked += 1
            return {"artifacts": [artifact(data)]} if "artifacts" in path else (answer or run())
        self.asked, self.downloaded, printed = 0, 0, io.StringIO()
        with mock.patch.object(ci, "api", side_effect=api), mock.patch.object(ci.subprocess, "run", side_effect=gh), contextlib.redirect_stdout(printed):
            ci.fetch_command(SimpleNamespace(version=VERSION, run=which, folder=self.dir / "ci"))
        return json.loads(printed.getvalue())

    def test_download_is_checked_and_kept(self):
        data = zipped(uploaded(), f"{BUILD}-v{VERSION}/")
        about = self.fetch(data)
        self.assertEqual(about, {"run": "77", "attempt": "2", "tools": TOOLS, "content": CONTENT, "digest": "sha256:" + sha(data),
                                 "path": str(self.dir / "ci/77-2.zip")})
        self.assertEqual(self.fetch(data), about)
        self.assertEqual(self.asked, 0)   # the artifact may be gone from GitHub by now
        (self.dir / "ci/77-2.zip").write_bytes(b"damaged")
        self.assertEqual(self.fetch(data), about)
        self.assertEqual(self.asked, 2)

    def keep(self, attempt, data):
        folder = self.dir / "ci"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"77-{attempt}.zip"
        target.write_bytes(data)
        release.save(target.with_suffix(".json"), {"run": "77", "attempt": str(attempt), "tools": TOOLS,
                                                  "digest": "sha256:" + sha(data), "path": str(target)})

    def test_latest_cached_attempt_uses_its_number(self):
        data = zipped(uploaded())
        self.keep(2, data)
        self.keep(10, data)
        about = self.fetch(data)
        self.assertEqual((about["attempt"], about["path"], self.asked, self.downloaded),
                         ("10", str(self.dir / "ci/77-10.zip"), 0, 0))

    def test_missing_or_damaged_old_attempt_does_not_hide_newer(self):
        data = zipped(uploaded())
        folder = self.dir / "ci"
        self.keep(10, data)
        old = {"run": "77", "attempt": "2", "tools": TOOLS, "digest": "sha256:" + sha(data), "path": str(folder / "77-2.zip")}
        for damaged in (False, True):
            with self.subTest(damaged=damaged):
                if damaged:
                    (folder / "77-2.zip").write_bytes(b"damaged")
                release.save(folder / "77-2.json", old)
                about = self.fetch(data)
                self.assertEqual((about["attempt"], about["path"], self.asked, self.downloaded),
                                 ("10", str(folder / "77-10.zip"), 0, 0))

    def test_unrelated_cache_names_are_ignored(self):
        data = zipped(uploaded())
        self.keep(2, data)
        (self.dir / "ci/77-tmp.json").write_text("not JSON", encoding="utf-8")
        about = self.fetch(data)
        self.assertEqual((about["attempt"], about["path"], self.asked, self.downloaded),
                         ("2", str(self.dir / "ci/77-2.zip"), 0, 0))

    def test_broken_or_foreign_downloads_are_not_kept(self):
        data = zipped(uploaded())
        for options in (dict(served=data[:-1]), dict(code=1)):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "run the same command again"):
                self.fetch(data, **options)
            self.assertFalse(list((self.dir / "ci").glob("*.zip")))
        with self.assertRaisesRegex(ValueError, "conclusion"):
            self.fetch(data, answer=run(conclusion="failure"))
        for built in (dict(run_id="78"), dict(tools="e" * 40), dict(version="1.2.4"), dict(content="main")):
            other = tempfile.TemporaryDirectory(dir=self.dir)
            self.addCleanup(other.cleanup)
            with self.subTest(built=built), mock.patch.object(self, "dir", Path(other.name)), self.assertRaisesRegex(ValueError, "built-from.json is"):
                self.fetch(zipped(uploaded(built)))
        old = uploaded()
        del old["logs/built-from.json"]
        with self.assertRaisesRegex(ValueError, "older tools"):
            self.fetch(zipped(old), "78", answer=run(id=78))

    def test_artifact_that_is_already_here(self):
        """For a dry run: a ZIP, or the folder `gh run download` makes."""
        zip_path, folder = self.dir / "a.zip", self.dir / "folder"
        zip_path.write_bytes(zipped(uploaded(dict(run_id=""))))
        for name, data in uploaded(dict(run_id="")).items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(data)
        for path in (zip_path, folder):
            about = self.fetch(b"", str(path))
            self.assertEqual((about["run"], about["content"], about["tools"], about["path"]), ("", CONTENT, TOOLS, str(path)))
        self.assertEqual(self.asked, 0)

    def restore(self, files, prefix=""):
        path = self.dir / "a.zip"
        path.write_bytes(files if isinstance(files, bytes) else zipped(files, prefix))
        output = self.dir / f"out{len(list(self.dir.glob('out*')))}" / f"{BUILD}-v{VERSION}"
        ci.restore(path, output, VERSION, BUILD)
        return output

    def test_folders_that_are_not_uploaded_come_back(self):
        for prefix in ("", f"{BUILD}-v{VERSION}/"):
            output = self.restore(uploaded(), prefix)

            def files(folder):
                return {p.relative_to(output / folder).as_posix(): p.read_bytes() for p in (output / folder).rglob("*") if p.is_file()}
            self.assertEqual(files(f"release/ModAVD-{VERSION}-win-x64"), STANDARD)
            self.assertEqual(files(f"release/ModAVD-{VERSION}-win-x64-full"), COMMUNITY)
            self.assertEqual(files("source"), SOURCES)
            self.assertEqual((output / "patches/BASE.md").read_bytes(), b"base")
            release.owned(SimpleNamespace(output=str(output), build=BUILD))   # ours now, not the runner's

    def test_archives_cannot_write_elsewhere(self):
        standard = f"ModAVD-{VERSION}-win-x64.zip"
        for name in ("../x", "/x", "a/../../x", "c:/x", "a/x:stream", "a./x", "a /x", "aux?", "a//x", "MODAVD.EXE"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.restore(uploaded(**{standard: zipped({**STANDARD, name: b"x"})}))
        for name in ("../x", "SNAPSHOT.json", "logs/x."):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.restore(uploaded(**{name: b"x"}))
        for name, mode, message in (("link", 0o120777, "Not a plain file"), ("a\\x", 0o100644, "Unsafe relative path")):
            raw, info = io.BytesIO(), zipfile.ZipInfo("x")
            info.filename, info.external_attr = name, mode << 16   # ZipInfo() would turn the backslash around on Windows
            with zipfile.ZipFile(raw, "w") as z:
                z.writestr(info, "../x")
            with self.assertRaisesRegex(ValueError, message):
                self.restore(uploaded(**{standard: raw.getvalue()}))
        with self.assertRaisesRegex(ValueError, "is not below"):
            self.restore(uploaded(**{f"ModAVD-{VERSION}-sources.zip": zipped(SOURCES)}))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            raw = io.BytesIO(zipped(uploaded()))
            with zipfile.ZipFile(raw, "a") as z:
                z.writestr("snapshot.json", b"{}")
        with self.assertRaisesRegex(ValueError, "Twice"):
            self.restore(raw.getvalue())
        self.assertFalse((self.dir / "x").exists())

    def test_other_artifacts_are_refused(self):
        self.assertRaisesRegex(ValueError, "0 files named", self.restore, {"a.txt": b"x"})
        with self.assertRaisesRegex(ValueError, "outside its package folder"):
            self.restore(zipped({**{f"a/{n}": d for n, d in uploaded().items()}, "b.txt": b"x"}))
        for change in (dict(version="1.2.4"), dict(packages=[]), dict(packages=release.release_records.release_packages(VERSION)[:1])):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "not the two Windows packages"):
                self.restore(uploaded(**{"snapshot.json": json.dumps(snapshot(**change)).encode()}))

    def test_every_input_has_to_be_this_releases(self):
        output = self.dir / "output"
        release.save(output / "logs/built-from.json", {"content": CONTENT})
        expected = {"version": VERSION, "build": BUILD, "content commit": CONTENT, "Next-only": True, "minimum updater": "0.54.0",
                    "new engine": "1" * 64, "window": "2" * 64, "component table": "3" * 64}
        for minimum in ("0.54.0", "v0.54.0"):
            release.save(output / "snapshot.json", snapshot(min_updater=minimum))
            ci.check_inputs(output, expected)
        for name in expected:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, f"something else. {name}: the package has .*, this release other"):
                ci.check_inputs(output, {**expected, name: "other"})
        release.save(output / "snapshot.json", {"version": VERSION})
        with self.assertRaisesRegex(ValueError, "new engine: the package has None"):
            ci.check_inputs(output, expected)

    def test_components_are_worked_out_again_here(self):
        def own(root, commit=CONTENT, version="1.5.0", archive="a.tar.gz"):
            return {"manager": {"repo": f"{root}/manager", "release_repo": "ModAVD/ModAVDManager", "version": version},
                    "installer": {"repo": "ModAVD/ModAVDInstallerX", "archive": archive, "archive_path": f"{root}/{archive}"},
                    "community": {"repo": "ModAVD/ModAVD-NuxtUI", "source_checkout": f"{root}/ui", "files": {"a": "1"}},
                    "digitalis": {"repo": f"{root}/digitalis", "upstream": {"berberis": ("url", "commit")}},
                    "bridge_next": {"a.so": {"size": 1}}, "modavd": {"repo": f"{root}/content", "commit": commit}}
        output = self.dir / "output"
        args = SimpleNamespace(content=CONTENT)

        def adopt(there, here):
            release.save(output / "snapshot.json", {"own": there, "version": VERSION})
            with mock.patch.object(release, "public_sources", return_value=here):
                ci.adopt_components(output, args)
        # The release branch is some records further by the time the package is taken in again.
        adopt(own("D:/a/_temp"), own("E:/work", commit="e" * 40))
        data = release.load(output / "snapshot.json")
        self.assertEqual((data["version"], data["own"]["manager"]["repo"], data["own"]["modavd"]),
                         (VERSION, "E:/work/manager", {"repo": "E:/work/content", "commit": CONTENT}))
        for here, name in ((own("E:/work", version="1.5.1"), "manager"), (own("E:/work", archive="b.tar.gz"), "installer")):
            with self.assertRaisesRegex(ValueError, f"other components: {name}"):
                adopt(own("D:/a/_temp"), here)
        with self.assertRaisesRegex(ValueError, "other components: modavd"):
            adopt(own("D:/a/_temp", commit="e" * 40), own("E:/work"))


if __name__ == "__main__":
    unittest.main()