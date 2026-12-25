"""The check that a finished Linux package has to pass, on small archives made here. No network."""
import contextlib
import gzip
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "scripts")]
import desktop_package as desktop
import privacy

VERSION = "1.2.3"
ROOT = f"ModAVD-{VERSION}-linux-x64"
PACKAGE, SOURCES = f"{ROOT}.tar.gz", f"{ROOT}-sources.tar.gz"


def link(name, target, kind=tarfile.SYMTYPE):
    info = tarfile.TarInfo(name)
    info.type, info.linkname = kind, target
    return info, None


def file(name, data=b"x"):
    info = tarfile.TarInfo(name)
    info.size = len(data)
    return info, io.BytesIO(data)


def folder(name):
    info = tarfile.TarInfo(name)
    info.type = tarfile.DIRTYPE
    return info, None


def manifest(**changes):
    # As ports/linux/package.py writes it; what else is in it is not looked at.
    data = {"version": VERSION, "platform": "linux-x64", "flutterui_sha256": "0" * 64, "format": "modavd-linux-desktop-v1", "files": {}, **changes}
    return file(f"{ROOT}/modavd-manifest.json", json.dumps(data).encode())


def pack(path, entries):
    with tarfile.open(path, "w:gz") as tar:
        for info, data in entries:
            tar.addfile(info, data)


class DesktopPackage(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name) / "assets"
        self.dir.mkdir()
        self.notes = Path(temp.name) / "RELEASE-NOTES.md"
        self.notes.write_text("解压后运行 ./modavd-gui。\n\nUnpack it and run ./modavd-gui.\n", encoding="utf-8")
        pack(self.dir / PACKAGE, self.package())
        pack(self.dir / SOURCES, [folder("."), file("./README.md"), file("./src/main.go")])

    def package(self, *more, replace=None):
        return [folder(ROOT), replace or manifest(), file(f"{ROOT}/modavd", b"\x7fELF"), folder(f"{ROOT}/lib"), file(f"{ROOT}/lib/a.so.1"),
                link(f"{ROOT}/lib/a.so", "a.so.1"), *more]

    def check(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return desktop.check(VERSION, self.dir, self.notes)

    def refuse(self, message):
        with self.assertRaisesRegex(ValueError, message):
            self.check()

    def test_accepts_the_two_files_and_names_their_hashes(self):
        self.assertEqual(self.check(), {n: hashlib.sha256((self.dir / n).read_bytes()).hexdigest() for n in (PACKAGE, SOURCES)})
        # The package may get files and folders without a change here.
        pack(self.dir / PACKAGE, self.package(folder(f"{ROOT}/new"), file(f"{ROOT}/new/thing"), link(f"{ROOT}/new/lib", "../lib/a.so.1")))
        self.check()

    def test_folder_holds_exactly_the_two_files_of_this_version(self):
        (self.dir / "SHA256SUMS.txt").write_text("x")
        self.refuse("must hold exactly")
        (self.dir / "SHA256SUMS.txt").unlink()
        (self.dir / SOURCES).rename(self.dir / "ModAVD-1.2.4-linux-x64-sources.tar.gz")
        self.refuse("must hold exactly")
        (self.dir / "ModAVD-1.2.4-linux-x64-sources.tar.gz").write_bytes(b"")
        (self.dir / "ModAVD-1.2.4-linux-x64-sources.tar.gz").rename(self.dir / SOURCES)
        self.refuse("not empty")
        (self.dir / SOURCES).unlink()
        (self.dir / SOURCES).mkdir()
        self.refuse("must be a regular file")
        for bad in ("1.2", "01.2.3", "v1.2.3", ""):
            with self.assertRaisesRegex(ValueError, "not X.Y.Z"):
                desktop.check(bad, self.dir, self.notes)

    def test_archives_must_be_whole(self):
        good = (self.dir / PACKAGE).read_bytes()
        for damaged in (good[:-20], good[:-8] + bytes(8), good + b"more", b"no gzip", gzip.compress(b"no tar" * 200), gzip.compress(b"")):
            (self.dir / PACKAGE).write_bytes(damaged)
            with self.subTest(size=len(damaged)):
                self.refuse(f"{PACKAGE}.*(does not read to its end|not a complete tar.gz|has no files)")

    def test_paths_and_links_stay_in_the_package(self):
        for entry, message in ((file(f"{ROOT}/../x"), "unsafe path"), (file("/etc/x"), "unsafe path"), (file(f"{ROOT}/a\\b"), "unsafe path"),
                               (file(f"{ROOT}/c:d"), "unsafe path"), (file(f"{ROOT}/a\nb"), "unsafe path"), (file("other/x"), "is not below"),
                               (file(ROOT), "is not below"), (file(f"{ROOT}/modavd"), "twice"),
                               (link(f"{ROOT}/x", "../../x"), "links outside"), (link(f"{ROOT}/x", "/usr/bin/x"), "links outside"),
                               (link(f"{ROOT}/x", f"{ROOT}/modavd", tarfile.LNKTYPE), "not a regular file"),
                               (link(f"{ROOT}/x", "", tarfile.FIFOTYPE), "not a regular file")):
            pack(self.dir / PACKAGE, self.package(entry))
            with self.subTest(name=entry[0].name, message=message):
                self.refuse(message)
        pack(self.dir / PACKAGE, self.package(link(f"{ROOT}/d", "lib"), file(f"{ROOT}/d/x")))
        self.refuse("is below a link")
        pack(self.dir / PACKAGE, self.package())
        pack(self.dir / SOURCES, [file("../x")])
        self.refuse("unsafe path")

    def test_manifest_names_this_version_and_platform(self):
        for replace in (manifest(version="1.2.4"), manifest(version="v1.2.3"), manifest(platform="linux-arm64"), manifest(platform=None),
                        file(f"{ROOT}/modavd-manifest.json", b"[]"), file(f"{ROOT}/modavd-manifest.json", b"{"), file(f"{ROOT}/sub/modavd-manifest.json")):
            pack(self.dir / PACKAGE, self.package(replace=replace))
            with self.subTest(replace=replace[0].name):
                self.refuse("modavd-manifest.json")

    def test_announcement_text(self):
        for text in ("", "x" * 2001, "a <!-- modavd:github-only -->", "{{VERSION}}", "f" * 64, "## 下载\n"):
            self.notes.write_text(text, encoding="utf-8")
            with self.subTest(text=text[:20]):
                self.refuse("RELEASE-NOTES.md")
        self.notes.unlink()
        self.refuse("RELEASE-NOTES.md is missing")

    def test_private_names_are_found_in_both_archives(self):
        rules = self.notes.with_name("rules.json")
        rules.write_text(json.dumps({"rules": {"realname": {"pattern": "Plonkett", "prefixes": ["Plonkett"]}}}), encoding="utf-8")
        self.addCleanup(privacy.use_rules, privacy.PRIVATE_RULES_FILE)
        privacy.use_rules(rules)
        self.check()
        pack(self.dir / PACKAGE, self.package(file(f"{ROOT}/README", b"by Plonkett")))
        self.refuse("privacy scan found 1 files.*README")
        pack(self.dir / PACKAGE, self.package())
        pack(self.dir / SOURCES, [file("AUTHORS", b"Plonkett")])
        self.refuse("privacy scan found 1 files.*AUTHORS")

    def test_command_needs_nothing_but_python(self):
        """As the packager runs it: a copy of the few scripts, no configuration, no private rules."""
        repo = self.dir.parent / "repo"
        for rel in ("tools/pubrel/desktop_package.py", "tools/pubrel/release_records.py", "scripts/privacy.py", "scripts/privacy-allowlist.json"):
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_bytes((HERE.parents[1] / rel).read_bytes())
        (repo / "ports/linux").mkdir(parents=True)

        def run():
            return subprocess.run([sys.executable, "-I", str(repo / "tools/pubrel/desktop_package.py"), "--version", VERSION, "--assets", str(self.dir)],
                                  capture_output=True, encoding="utf-8", env={})
        missing = run()
        self.assertEqual(missing.returncode, 1)
        self.assertIn("ports/linux/RELEASE-NOTES.md is missing", missing.stderr)
        (repo / "ports/linux/RELEASE-NOTES.md").write_bytes(self.notes.read_bytes())
        done = run()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.splitlines(), [f"{hashlib.sha256((self.dir / n).read_bytes()).hexdigest()}  {n}" for n in (PACKAGE, SOURCES)])


if __name__ == "__main__":
    unittest.main()