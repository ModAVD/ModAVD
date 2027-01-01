"""Taking in a package assembled on GitHub: where it is from, what its records say, what it was made from. No network."""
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

ROOT = Path(__file__).resolve().parents[2]
PUBREL = ROOT / "tools/pubrel"
sys.path[:0] = [str(PUBREL), str(ROOT / "scripts")]
import ci_package as ci
import release_tools as release

VERSION, BUILD = "1.2.3", "0.53.0"
CONTENT, TOOLS = "c" * 40, "d" * 40
PACKAGE, FULL, BUNDLE = (f"ModAVD-{VERSION}-{kind}.zip" for kind in ("win-x64", "win-x64-full", "sources"))
STANDARD = {}   # more files in the standard package
SOURCES = {"SOURCES.txt": b"text", "manifest-1.xml": b"<manifest/>", "big.tar.xz": b"archive"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def zipped(files, top=""):
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        for name, data in files.items():
            info = zipfile.ZipInfo(top + name)   # its fixed date: the same files are always the same bytes
            info.external_attr = 0o600 << 16
            z.writestr(info, data)
    return raw.getvalue()


def snapshot(**changes):
    return {"version": VERSION, "build": BUILD, "packages": release.release_records.release_packages(VERSION), "next_only": True,
            "min_updater": "0.54.0", "upstream": "37.2.10", "components": {"manager": {"version": "1.6.1"}}, "window": {"file": "a.exe"},
            "engine_next": {"artifact": {"sha256": "1" * 64}}, "window_runtime": {"archive": {"sha256": "2" * 64}},
            "component_resolution_sha256": "3" * 64, **changes}


def manifest(**changes):
    data = snapshot()
    files = {"ModAVD.exe": {"size": 7, "sha256": sha(b"program")}}
    return json.dumps({"version": f"v{VERSION}", "build": BUILD, "files": files, **{k: data[k] for k in (
        "upstream", "components", "engine_next", "window", "next_only", "min_updater")}, **changes}).encode()


def sums(files):
    return "".join(f"{sha(data)}  {name}\n" for name, data in sorted(files.items())).encode()


def output(built=None, full_manifest=None):
    """What release.ps1 leaves: {path: content}"""
    standard = {release.MANIFEST: manifest(), "ModAVD.exe": b"program", **STANDARD}
    packages = {PACKAGE: zipped(standard), FULL: zipped({**standard, release.MANIFEST: full_manifest or manifest(), "ui/b.dll": b"ui"}),
                BUNDLE: zipped(SOURCES, f"ModAVD-{VERSION}-sources/")}
    kind = {p["file"]: {"platform": p["platform"], "full": p["full"]} for p in release.release_records.release_packages(VERSION)}
    assets = {n: {"bytes": len(d), "sha256": sha(d), **kind.get(n, {})} for n, d in {**packages, **SOURCES}.items()}
    notes = "\n".join(f"| `{n}` | {len(d):,} 字节 | `{sha(d)}` |" for n, d in packages.items())
    built = {"version": VERSION, "content": CONTENT, "tools": TOOLS, "run_id": "77", "run_attempt": "1", **(built or {})}
    return {".modavd-release.json": json.dumps({"owner": "modavd-release-v1", "path": "D:/runner", "build": BUILD}).encode(),
            "snapshot.json": json.dumps(snapshot()).encode(), "SHA256SUMS.txt": sums(packages), "release-assets.json": json.dumps(assets).encode(),
            "release-notes.md": notes.encode(), "removed-files.txt": b"\n", "patches/BASE.md": b"base", "patches/series.json": b"[]",
            "patches/engine/a/1.patch": b"patch", "logs/built-from.json": json.dumps(built).encode(), "logs/incoming.json": b"[]",
            "logs/patch-dirs.json": b"{}", "logs/patch-series.json": b"[]", "logs/privacy.json": b'{"failures": [], "rules": "public"}',
            "logs/verify-zip.json": b'{"files": 2, "hash_differences": 0}', "work/a": b"left behind", "release/a/b": b"left behind",
            "source/SHA256SUMS.txt": sums(SOURCES), **{f"source/{n}": d for n, d in SOURCES.items()}, **packages}


def uploaded(built=None, **changes):
    """The records, as `record` copies them out of the output"""
    manifests = dict.fromkeys(ci.manifest_records(VERSION), manifest())
    left_out = {"source/big.tar.xz", "work/a", "release/a/b", PACKAGE, FULL, BUNDLE}
    return {**{n: d for n, d in output(built).items() if n not in left_out}, **manifests, **changes}


def write(folder, files):
    for name, data in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
    return folder


def read(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def run(**changes):
    return {"id": 77, "run_attempt": 2, "run_started_at": "2027-01-01T10:00:00Z", "repository": {"full_name": "ModAVD/ModAVD"},
            "head_repository": {"full_name": "ModAVD/ModAVD"}, "path": ".github/workflows/package-windows.yml@refs/heads/main",
            "event": "workflow_dispatch", "head_branch": "main", "status": "completed", "conclusion": "success", "head_sha": TOOLS, **changes}


def artifact(data=b"", **changes):
    return {"id": 5, "name": f"ModAVD-{VERSION}-records", "created_at": "2027-01-01T10:20:00Z", "expired": False,
            "digest": "sha256:" + sha(data), **changes}


class Origin(unittest.TestCase):
    def test_only_a_finished_manual_run_on_main_counts(self):
        name = ci.records_name(VERSION)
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
        data = zipped(uploaded())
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
        write(folder, uploaded(dict(run_id="")))
        for path in (zip_path, folder):
            about = self.fetch(b"", str(path))
            self.assertEqual((about["run"], about["content"], about["tools"], about["path"]), ("", CONTENT, TOOLS, str(path)))
        self.assertEqual(self.asked, 0)

    def restore(self, files):
        path = self.dir / "a.zip"
        path.write_bytes(files if isinstance(files, bytes) else zipped(files))
        output = self.dir / f"out{len(list(self.dir.glob('out*')))}" / f"{BUILD}-v{VERSION}"
        ci.restore(path, output, VERSION, BUILD)
        return output

    def test_packages_that_got_their_version_in_the_run(self):
        """Their records go along; the files are hashed once more like the others. They are no ZIPs of the Windows kind."""
        name = f"ModAVD-{VERSION}-linux-x64.tar.gz"
        about = json.dumps({"platform": "linux-x64", "files": {name: {"bytes": 5, "sha256": sha(b"linux")}}}).encode()
        records = read(self.record({**output(), name: b"linux", "platforms/linux-x64.json": about}))
        self.assertEqual((records["platforms/linux-x64.json"], name in records), (about, False))
        self.assertEqual(read(self.restore(records))["platforms/linux-x64.json"], about)
        for other in (b"linus", b"linux "):
            with self.subTest(other=other), self.assertRaisesRegex(ValueError, f"{name} is not the file that platforms/"):
                self.record({**output(), name: other, "platforms/linux-x64.json": about})

    def record(self, files):
        folder = tempfile.mkdtemp(dir=self.dir)
        package = write(Path(folder) / "package", files)
        with contextlib.redirect_stdout(io.StringIO()):
            ci.record_command(SimpleNamespace(package=package, records=Path(folder) / "records", version=VERSION))
        return Path(folder) / "records"

    def test_the_run_leaves_the_small_files_and_the_manifests(self):
        self.assertEqual(read(self.record(output())), uploaded())
        reused = self.record({**output(), "source/engine-sources.json": b"{}", "source/SHA256SUMS.txt": sums({**SOURCES, "engine-sources.json": b"{}"}),
                              "release-assets.json": json.dumps({**json.loads(output()["release-assets.json"]),
                                                                 "engine-sources.json": {"bytes": 2, "sha256": sha(b"{}")}}).encode()})
        self.assertEqual((reused / "source/engine-sources.json").read_bytes(), b"{}")

    def test_the_run_stops_before_uploading_other_files(self):
        for name in (PACKAGE, FULL, BUNDLE):
            good = output()[name]
            for data in (good + b"x", good[:-1] + bytes([good[-1] ^ 1])):
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, f"{name} is not the file that SHA256SUMS.txt lists"):
                    self.record({**output(), name: data})
        for member in ("a/x:stream", "a./x", "aux?", "MODAVD.EXE"):   # paths that verify-zip does not look at
            with self.subTest(member=member), mock.patch(f"{__name__}.STANDARD", {member: b"x"}), self.assertRaisesRegex(ValueError, "path"):
                self.record(output())
        with self.assertRaisesRegex(ValueError, "another modavd-manifest.json than the standard one"):
            self.record(output(full_manifest=manifest(build="0.54.0")))

    def test_records_become_the_output_folder(self):
        output = self.restore(uploaded())
        want = uploaded()
        got = read(output)
        self.assertEqual({n: d for n, d in got.items() if n != ci.OWNER}, {n: d for n, d in want.items() if n != ci.OWNER})
        release.owned(SimpleNamespace(output=str(output), build=BUILD))   # ours now, not the runner's

    def test_records_cannot_write_elsewhere(self):
        for name in ("../x", "/x", "a/../../x", "c:/x", "a/x:stream", "a./x", "a /x", "aux?", "a//x", "SNAPSHOT.json", "logs/x."):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.restore(uploaded(**{name: b"x"}))
        for name, mode, message in (("link", 0o120777, "Not a plain file"), ("a\\x", 0o100644, "Unsafe relative path")):
            raw, info = io.BytesIO(zipped(uploaded())), zipfile.ZipInfo("x")
            info.filename, info.external_attr = name, mode << 16   # ZipInfo() would turn the backslash around on Windows
            with zipfile.ZipFile(raw, "a") as z:
                z.writestr(info, "../x")
            with self.assertRaisesRegex(ValueError, message):
                self.restore(raw.getvalue())
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            raw = io.BytesIO(zipped(uploaded()))
            with zipfile.ZipFile(raw, "a") as z:
                z.writestr("snapshot.json", b"{}")
        with self.assertRaisesRegex(ValueError, "Twice"):
            self.restore(raw.getvalue())
        self.assertFalse((self.dir / "x").exists())

    def test_records_that_lack_a_file(self):
        for name in (*ci.RECORDS, *ci.manifest_records(VERSION)):
            files = uploaded()
            del files[name]
            if name == ci.OWNER:   # written here
                continue
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, f"The records lack {name}: .*run the workflow again"):
                self.restore(files)

    def test_records_that_contradict_each_other(self):
        packages = release.release_records.release_packages(VERSION)
        assets = json.loads(uploaded()["release-assets.json"])
        both = ci.manifest_records(VERSION)
        for changes, message in (
                ({"snapshot.json": json.dumps(snapshot(version="1.2.4")).encode()}, "not of the two Windows packages"),
                ({"snapshot.json": json.dumps(snapshot(packages=[])).encode()}, "not of the two Windows packages"),
                ({"snapshot.json": json.dumps(snapshot(packages=packages[:1])).encode()}, "not of the two Windows packages"),
                ({"snapshot.json": json.dumps(snapshot(components={})).encode()}, "packing snapshot: components"),
                ({"snapshot.json": json.dumps(snapshot(min_updater="0.55.0")).encode()}, "packing snapshot: min_updater"),
                ({"SHA256SUMS.txt": uploaded()["SHA256SUMS.txt"].replace(sha(output()[PACKAGE]).encode(), b"0" * 64)}, f"records differ for {PACKAGE}"),
                ({"SHA256SUMS.txt": uploaded()["SHA256SUMS.txt"] + b"0" * 64 + b"  extra.zip\n"}, "lists .*extra.zip"),
                ({"release-assets.json": json.dumps({**assets, PACKAGE: {**assets[PACKAGE], "bytes": 0}}).encode()}, f"records differ for {PACKAGE}"),
                ({"release-assets.json": json.dumps({**assets, "big.tar.xz": {"bytes": 7, "sha256": "0" * 64}}).encode()}, "different source files"),
                ({"release-notes.md": b"no table"}, "ZIP|asset|checksum"),
                ({both[1]: manifest(build="0.54.0")}, "another modavd-manifest.json"),
                ({name: manifest(version="v1.2.4") for name in both}, "packing snapshot: version"),
                ({name: manifest(engine_next=None) for name in both}, "packing snapshot: engine_next"),
                ({name: manifest(files={}) for name in both}, "verify-zip.json is not of the package"),
                ({"logs/verify-zip.json": b'{"files": 2, "hash_differences": 1}'}, "verify-zip.json is not of the package"),
                ({"logs/privacy.json": b'{"failures": [1]}'}, "privacy.json has failures")):
            with self.subTest(changes=list(changes), message=message), self.assertRaisesRegex(ValueError, message):
                self.restore(uploaded(**changes))

    def test_one_package_for_the_regression(self):
        good, name, asked = output(), PACKAGE, []
        records = write(self.dir / "output", uploaded())

        def take(served, *options, members=None):
            data = zipped(members or {name: served})

            def fetched(found, target):
                asked.append(found["name"])
                target.write_bytes(data)
            printed = io.StringIO()
            argv = ["ci_package.py", "package", "--version", VERSION, "--run", "77", "--output", str(records), "--folder", str(self.dir / "ci"), *options]
            listed = [artifact(name=n, id=i) for i, n in enumerate((Path(PACKAGE).stem, Path(FULL).stem, ci.records_name(VERSION)))]
            with (mock.patch.object(ci, "list_run", return_value=(run(), listed)), mock.patch.object(ci, "download", fetched),
                  mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed)):
                return ci.main(), printed.getvalue()
        for served in (good[name] + b"x", good[FULL]):
            code, text = take(served)
            self.assertEqual((code, list((self.dir / "ci").iterdir())), (1, []), text)
            self.assertIn(f"it has {sha(served)}", text)
            self.assertIn("not Re-run", text)
        code, text = take(b"", members={name: b"x", "other": b"x"})
        self.assertEqual((code, list((self.dir / "ci").iterdir())), (1, []), text)
        self.assertIn("alone", text)
        code, text = take(good[name])
        self.assertEqual((code, text.split()[0], (self.dir / "ci" / name).read_bytes()), (0, sha(good[name]), good[name]), text)
        asked.clear()
        self.assertEqual((take(b"other")[0], asked), (0, []))   # here already
        name = FULL
        self.assertEqual((take(good[FULL], "--which", "full")[0], asked), (0, [Path(FULL).stem]))

    def test_every_input_has_to_be_this_releases(self):
        output = self.dir / "output"
        release.save(output / "logs/built-from.json", {"content": CONTENT})
        expected = {"version": VERSION, "build": BUILD, "content commit": CONTENT, "Next-only": True, "minimum updater": "0.54.0",
                    "new engine": "1" * 64, "window": "2" * 64, "component table": "3" * 64,
                    "minor reason": "", "major reason": ""}
        for minimum in ("0.54.0", "v0.54.0"):
            release.save(output / "snapshot.json", snapshot(min_updater=minimum))
            ci.check_inputs(output, expected)
        for name in expected:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, f"something else. {name}: the package has .*, this release other"):
                ci.check_inputs(output, {**expected, name: "other"})
        release.save(output / "snapshot.json", {"version": VERSION})
        with self.assertRaisesRegex(ValueError, "new engine: the package has None"):
            ci.check_inputs(output, expected)

    def test_the_reasons_given_here_are_compared(self):
        args = SimpleNamespace(build="0.53", version=VERSION, path="a.zip", output="out", content=CONTENT, min_updater="v0.54.0", next_engine="e",
                               window_archive="w", resolved_components="c", repository="r", minor_reason=" why now ", major_reason="")
        with mock.patch.object(ci, "restore"), mock.patch.object(ci, "check_inputs") as check, mock.patch.object(ci, "check_components"), \
                mock.patch.object(ci.release, "sha"), mock.patch.object(ci.release, "sync_manifests"), mock.patch("builtins.print"):
            ci.import_command(args)
        self.assertEqual([check.call_args.args[1][f"{which} reason"] for which in ("minor", "major")], ["why now", ""])

    def test_components_are_worked_out_again_here(self):
        def own(root, commit=CONTENT, version="1.5.0", archive="a.tar.gz"):
            return {"manager": {"repo": f"{root}/manager", "release_repo": "ModAVD/ModAVDManager", "version": version},
                    "installer": {"repo": "ModAVD/ModAVDInstallerX", "archive": archive, "archive_path": f"{root}/{archive}"},
                    "community": {"repo": "ModAVD/ModAVD-NuxtUI", "source_checkout": f"{root}/ui", "files": {"a": "1"}},
                    "digitalis": {"repo": f"{root}/digitalis", "upstream": {"berberis": ("url", "commit")}},
                    "bridge_next": {"a.so": {"size": 1}}, "modavd": {"repo": f"{root}/content", "commit": commit}}
        output = self.dir / "output"
        args = SimpleNamespace(content=CONTENT)

        def compare(there, here):
            release.save(output / "snapshot.json", {"own": there, "version": VERSION})
            before = (output / "snapshot.json").read_bytes()
            with mock.patch.object(release, "public_sources", return_value=here):
                ci.check_components(output, args)
            self.assertEqual((output / "snapshot.json").read_bytes(), before)
        # The release branch is some records further by the time the package is taken in again.
        compare(own("D:/a/_temp"), own("E:/work", commit="e" * 40))
        for here, name in ((own("E:/work", version="1.5.1"), "manager"), (own("E:/work", archive="b.tar.gz"), "installer")):
            with self.assertRaisesRegex(ValueError, f"other components: {name}"):
                compare(own("D:/a/_temp"), here)
        with self.assertRaisesRegex(ValueError, "other components: modavd"):
            compare(own("D:/a/_temp", commit="e" * 40), own("E:/work"))


if __name__ == "__main__":
    unittest.main()