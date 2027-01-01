"""The check that a finished Linux or macOS package has to pass, on small archives made here. No network."""
import contextlib
import gzip
import hashlib
import io
import json
from pathlib import Path
import plistlib
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[2]
PUBREL = REPO_ROOT / "tools/pubrel"
sys.path[:0] = [str(PUBREL), str(REPO_ROOT / "scripts")]
import desktop_package as desktop
import privacy

VERSION = "1.2.3"
ROOT = f"ModAVD-{VERSION}-linux-x64"
PACKAGE, SOURCES = f"{ROOT}.tar.gz", f"{ROOT}-sources.tar.gz"
MAC, MAC_SOURCES = f"ModAVD-{VERSION}-macos-arm64.zip", f"ModAVD-{VERSION}-macos-arm64-sources.tar.gz"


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


class Assets(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name) / "assets"
        self.dir.mkdir()
        self.notes = Path(temp.name) / "RELEASE-NOTES.md"
        self.notes.write_text("解压后运行 ./modavd-gui。\n\nUnpack it and run ./modavd-gui.\n", encoding="utf-8")

    def check(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return desktop.check(VERSION, self.dir, self.notes)

    def refuse(self, message):
        with self.assertRaisesRegex(ValueError, message):
            self.check()


class DesktopPackage(Assets):
    def setUp(self):
        super().setUp()
        pack(self.dir / PACKAGE, self.package())
        pack(self.dir / SOURCES, [folder("."), file("./README.md"), file("./src/main.go")])

    def package(self, *more, replace=None):
        return [folder(ROOT), replace or manifest(), file(f"{ROOT}/modavd", b"\x7fELF"), folder(f"{ROOT}/lib"), file(f"{ROOT}/lib/a.so.1"),
                link(f"{ROOT}/lib/a.so", "a.so.1"), *more]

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

    def test_home_folders(self):
        built = b"-I/home/%s/aosp/external/x.h"
        pack(self.dir / PACKAGE, self.package(file(f"{ROOT}/a", b"\n".join(built % n for n in (b"runner", b"user", b"usr")) + b"\nhttps://www.quad9.net/home/privacy/")))
        # Upstream sources name the homes of many people; only the packager's own is refused there.
        pack(self.dir / SOURCES, [file("src/ChangeLog", built % b"upstream")])
        with mock.patch.object(desktop.os.path, "expanduser", return_value="/home/packager"):
            self.check()
            pack(self.dir / SOURCES, [file("src/config.log", built % b"packager")])
            self.refuse("privacy scan found 1 files.*config.log \\(home-path, string_sha256 [0-9a-f]{64}")
            pack(self.dir / SOURCES, [file("src/window.tar", self.tar(file("config.log", built % b"packager")))])
            self.refuse("window.tar!config.log")
        for home in ("/home/runner", "/root", "~", "C:" + chr(92) + "somewhere"):
            with mock.patch.object(desktop.os.path, "expanduser", return_value=home):
                self.check()
        # Whoever checks it, the package itself names nobody's.
        pack(self.dir / PACKAGE, self.package(file(f"{ROOT}/fishtank", b"\0" + built % b"someone" + b"\0")))
        self.refuse("privacy scan found 1 files.*fishtank .home-path")
        self.assertNotIn("home-path", privacy.RULE_SPECS)

    @staticmethod
    def tar(*entries, mode="w:xz"):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode=mode) as tar:
            for info, content in entries:
                tar.addfile(info, content)
        return data.getvalue()

    def test_archives_in_the_sources_are_read(self):
        path = ("C:" + chr(92) + "Users" + chr(92) + "somebody" + chr(92) + "src").encode()
        broken = lambda: file("src/tests/broken.tar.gz", b"no archive")
        for name, mode in (("manager.tar", "w"), ("manager.tar.gz", "w:gz"), ("manager.tar.xz", "w:xz"), ("manager.tar.bz2", "w:bz2")):
            pack(self.dir / SOURCES, [broken(), file(f"src/{name}", self.tar(file("a.txt", b"fine"), mode=mode))])
            with self.subTest(name=name):
                self.check()
                pack(self.dir / SOURCES, [broken(), file(f"src/{name}", self.tar(file("a.txt", path), mode=mode))])
                self.refuse(f"found [12] files.*src/{name}!a.txt .user-path")

    def test_command_needs_nothing_but_python(self):
        """As the packager runs it: a copy of the few scripts, no configuration, no private rules."""
        repo = self.dir.parent / "repo"
        for rel in ("tools/pubrel/desktop_package.py", "tools/pubrel/release_records.py", "scripts/privacy.py", "scripts/privacy-allowlist.json"):
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_bytes((REPO_ROOT / rel).read_bytes())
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


class Unversioned(Assets):
    """Registered without a version: the release that takes the package puts its own in."""
    ROOT, PACKAGE, SOURCES = "ModAVD-0.0.0-linux-x64", "ModAVD-linux-x64.tar.gz", "ModAVD-linux-x64-sources.tar.gz"
    TEXTS = {"README.md": "# ModAVD 0.0.0 \u00b7 Linux x64\n0.0.0.0 1.0.0.0 v0.0.0-20240101\n".encode(), "README.en.md": b"no version\n"}
    COMPONENTS = {"manager": {"version": "1.13.0", "files": {}}, "digitalis": {"version": "1.2.6"}, "kernelsu": {"version": "3.3.2"}}

    def setUp(self):
        super().setUp()
        self.write()

    def write(self, *more, texts=None, files=None, **manifest):
        texts = self.TEXTS | (texts or {})
        listed = {name: {"size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "more": 1} for name, data in texts.items()}
        data = {"version": "0.0.0", "platform": "linux-x64", "components": self.COMPONENTS, "files": listed if files is None else files, **manifest}
        # A program can have 0.0.0 for any reason.
        pack(self.dir / self.PACKAGE, [folder(self.ROOT), *(file(f"{self.ROOT}/{name}", raw) for name, raw in texts.items()),
                                       file(f"{self.ROOT}/modavd-manifest.json", json.dumps(data).encode()), file(f"{self.ROOT}/modavd", b"\x7fELF\0 0.0.0 \0"),
                                       folder(f"{self.ROOT}/lib"), file(f"{self.ROOT}/lib/a.so.1"), link(f"{self.ROOT}/lib/a.so", "a.so.1"),
                                       file(f"{self.ROOT}/lib/{'long' * 30}"), *more])   # its path is in a header of its own
        pack(self.dir / self.SOURCES, [file("src/main.go")])

    def check(self, version="0.0.0"):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return desktop.check(version, self.dir, self.notes)

    def stamp(self, version="1.2.3", name="made"):
        target = self.dir.parent / name
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return target, desktop.stamp(version, self.dir, target, self.notes)

    @staticmethod
    def read(path):
        with tarfile.open(path) as tar:
            return {m.name: (m.type, m.mode, m.mtime, m.linkname, tar.extractfile(m).read() if m.isfile() else None) for m in tar}

    def test_names_have_no_version(self):
        self.assertEqual(set(self.check()), {self.PACKAGE, self.SOURCES})
        with self.assertRaisesRegex(ValueError, "must hold exactly"):
            self.check("1.2.3")
        (self.dir / self.PACKAGE).rename(self.dir / "ModAVD-0.0.0-linux-x64.tar.gz")
        self.refuse("must hold exactly ModAVD-linux-x64.tar.gz and ModAVD-linux-x64-sources.tar.gz")

    def test_a_release_puts_its_version_in(self):
        target, about = self.stamp()
        self.assertEqual(about, {"platform": "linux-x64", "components": {"manager": "1.13.0", "digitalis": "1.2.6"}, "files": {
            n: {"bytes": (target / n).stat().st_size, "sha256": hashlib.sha256((target / n).read_bytes()).hexdigest()} for n in (PACKAGE, SOURCES)}})
        self.assertEqual((target / SOURCES).read_bytes(), (self.dir / self.SOURCES).read_bytes())
        old, new = self.read(self.dir / self.PACKAGE), self.read(target / PACKAGE)
        self.assertEqual([n.replace(self.ROOT, ROOT, 1) for n in old], list(new))
        changed = {n.partition("/")[2] for n in old if old[n] != new[n.replace(self.ROOT, ROOT, 1)]}
        self.assertEqual(changed, {"README.md", "modavd-manifest.json"})
        readme = new[f"{ROOT}/README.md"][4]
        self.assertEqual(readme, self.TEXTS["README.md"].replace(b"ModAVD 0.0.0", b"ModAVD 1.2.3"))
        before, after = (json.loads(c[f"{r}/modavd-manifest.json"][4]) for c, r in ((old, self.ROOT), (new, ROOT)))
        self.assertEqual(after, {**before, "version": "1.2.3", "files": {**before["files"], "README.md": {
            "size": len(readme), "sha256": hashlib.sha256(readme).hexdigest(), "more": 1}}})
        self.assertEqual(self.stamp(name="again")[1], about)   # nothing in it depends on the time

    def test_the_version_may_not_be_anywhere_else(self):
        """Found out when it is registered, not when it is released."""
        for entry in (file(f"{self.ROOT}/about.json", b'{"v": "0.0.0"}'), file(f"{self.ROOT}/a/ModAVD-0.0.0.desktop"), link(f"{self.ROOT}/l", "../ModAVD-0.0.0-linux-x64/modavd"),
                      file(f"{self.ROOT}/SHA256SUMS", hashlib.sha256(self.TEXTS["README.md"]).hexdigest().encode() + b"  README.md")):
            self.write(entry)
            with self.subTest(name=entry[0].name):
                self.refuse(f"{entry[0].name.partition('/')[2]} would still say 0.0.0")
        self.write(inputs={"package": "0.0.0"})
        self.refuse("modavd-manifest.json would still say 0.0.0")
        self.write(files={"README.md": "one without a size"})
        self.check()
        self.write(files={"README.md": {"size": 1, "sha256": "0" * 64}})
        self.refuse("modavd-manifest.json does not list README.md as it is")
        self.write(files=[hashlib.sha256(self.TEXTS["README.md"]).hexdigest()])
        self.refuse("modavd-manifest.json would still")
        self.write(version="1.2.3")
        self.refuse("must say {'version': '0.0.0'")

    def test_the_privacy_scan_opens_the_same_archives(self):
        """It knows them by names with a version."""
        home = b"-I/home/packager/src/x.h"
        with mock.patch.object(desktop.os.path, "expanduser", return_value="/home/packager"):
            self.check()
            pack(self.dir / self.SOURCES, [file("src/window.tar", DesktopPackage.tar(file("config.log", home)))])
            self.refuse("privacy scan found 1 files.*window.tar!config.log")
            self.write(file(f"{self.ROOT}/modavd-gui", b"\0" + home + b"\0"))
            self.refuse("privacy scan found 1 files.*!ModAVD-0.0.0-linux-x64/modavd-gui")

    def test_the_announcement_needs_the_version_of_the_manager(self):
        for components in ({}, None, {"digitalis": {"version": "1.2.6"}}, {"manager": {"version": "main"}}, {"manager": {}}, {"manager": "1.13.0"}):
            self.write(components=components)
            with self.subTest(components=components):
                self.refuse("must have the version of the manager in components")
        self.write(components={"manager": {"version": "1.13.0"}})
        self.assertEqual(self.stamp()[1]["components"], {"manager": "1.13.0"})


REGULAR, LINK = stat.S_IFREG | 0o644, stat.S_IFLNK | 0o755


class MacPackage(Assets):
    """What ports/macos/release.py makes: the files at the root of a ZIP, and a manifest that lists them for the updater."""
    # path: (mode with the file type, content or link target)
    FILES = {"modavd-manifest.json": (REGULAR, json.dumps({"schema": 1, "version": VERSION, "build": "1.2.0", "platform": "macos-arm64"}).encode()),
             "ModAVD.app/Contents/MacOS/ModAVD": (stat.S_IFREG | 0o755, b"\xcf\xfa\xed\xfe"),
             "ModAVD.app/Contents/Frameworks/Qt.framework/Versions/A/Qt": (stat.S_IFREG | 0o755, b"qt"),
             "ModAVD.app/Contents/Frameworks/Qt.framework/Versions/Current": (LINK, b"A"),
             "ModAVD.app/Contents/Frameworks/Qt.framework/Qt": (LINK, b"Versions/Current/Qt"),
             "sdk/emulator/emulator": (stat.S_IFREG | 0o755, b"emulator"),
             "tools/modavd": (stat.S_IFREG | 0o755, b"cli")}
    UNITS = ["sdk/emulator", "ModAVD.app", "tools", "modavd-manifest.json"]

    def setUp(self):
        super().setUp()
        self.write()
        pack(self.dir / MAC_SOURCES, [file("README.md"), file("src/main.go")])

    @staticmethod
    def record(mode, data):
        digest = {"sha256": hashlib.sha256(data).hexdigest()}
        if stat.S_ISLNK(mode):
            return {"type": "symlink", "target": data.decode(), **digest}
        return {"type": "file", "mode": stat.S_IMODE(mode), "size": len(data), **digest}

    def write(self, more={}, *, manifest={}, extra={}, without=(), system=3, path=None):
        """`more` is in the package and in its list, `extra` only in the package, `without` in neither."""
        files = {name: entry for name, entry in {**self.FILES, **more}.items() if not name.startswith(tuple(without))}
        listed = {name: self.record(*entry) for name, entry in files.items()}
        listed.get("tools/modavd", {})["xattrs"] = {"com.apple.cs.CodeDirectory": "AA=="}
        data = {"schema": 1, "format": "modavd-macos-update-v1", "version": VERSION, "build": "1.2.0", "platform": "macos-arm64",
                "units": self.UNITS, "files": listed, **manifest}
        with zipfile.ZipFile(path or self.dir / MAC, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, (mode, content) in {"modavd-update-manifest.json": (0o600, json.dumps(data).encode()), **files, **extra}.items():
                info = zipfile.ZipInfo(name)
                info.create_system, info.external_attr = system, mode << 16
                archive.writestr(info, content)

    def test_accepts_the_update_archive_with_links_inside_the_app(self):
        self.assertEqual(self.check(), {n: hashlib.sha256((self.dir / n).read_bytes()).hexdigest() for n in (MAC, MAC_SOURCES)})
        self.write({"licenses/LICENSE": (REGULAR, b"x"), "README.md": (REGULAR, b"x")}, extra={"licenses/": (stat.S_IFDIR | 0o755, b"")},
                   manifest={"units": [*self.UNITS, "licenses", "README.md"], "build": 30})
        self.check()

    def test_folder_holds_the_package_and_sources_of_one_platform(self):
        (self.dir / MAC).rename(self.dir / MAC.replace(".zip", ".dmg"))
        self.refuse("must hold exactly .*macos-arm64.zip and .*it holds .*dmg")
        (self.dir / MAC.replace(".zip", ".dmg")).rename(self.dir / MAC.replace(VERSION, "1.2.4"))
        self.refuse("must hold exactly")
        (self.dir / MAC.replace(VERSION, "1.2.4")).rename(self.dir / MAC)
        (self.dir / MAC_SOURCES).rename(self.dir / SOURCES)
        self.refuse("must hold exactly")

    def test_manifests_name_this_format_version_and_platform(self):
        for change in ({"format": "modavd-macos-update-v2"}, {"format": None}, {"platform": "linux-x64"}, {"version": "1.2.4"}, {"version": "v1.2.3"}, {"schema": 2}, {"schema": None}):
            self.write(manifest=change)
            with self.subTest(change=change):
                self.refuse("modavd-update-manifest.json must say")
        for build in (None, "", 0, -1, True, "0.0.0", "mas-30", "1.2"):
            self.write(manifest={"build": build})
            with self.subTest(build=build):
                self.refuse("has no build of the emulator")
        for files in (None, [], {"tools/modavd": "x"}):
            self.write(manifest={"files": files})
            with self.subTest(files=files):
                self.refuse("no list of files")
        for change in ({"version": "1.2.4"}, {"platform": "win-x64"}):
            self.write({"modavd-manifest.json": (REGULAR, json.dumps({"version": VERSION, "platform": "macos-arm64", **change}).encode())})
            with self.subTest(installed=change):
                self.refuse(": modavd-manifest.json must say")
        for damaged in (b"[]", b"{", b"\xff"):
            self.write(extra={"modavd-update-manifest.json": (REGULAR, damaged)})
            with self.subTest(damaged=damaged):
                self.refuse("modavd-update-manifest.json (must say|is not JSON)")
        with zipfile.ZipFile(self.dir / MAC, "w") as archive:   # packed again, with a folder around it
            info = zipfile.ZipInfo("ModAVD/modavd-update-manifest.json")
            info.create_system, info.external_attr = 3, REGULAR << 16
            archive.writestr(info, b"{}")
        self.refuse("has no modavd-update-manifest.json")

    def test_files_are_what_the_manifest_says(self):
        """Otherwise the updater refuses the package on every Mac."""
        mode, data = self.FILES["tools/modavd"]
        for extra in ({"tools/new": (REGULAR, b"x")}, {"tools/modavd": (mode, b"other")}, {"tools/modavd": (REGULAR, data)}, {"tools/modavd": (LINK, b"new")}):
            self.write(extra=extra)
            with self.subTest(extra=extra):
                self.refuse(f"modavd-update-manifest.json and the files differ: {next(iter(extra))}")
        listed = {name: self.record(*entry) for name, entry in self.FILES.items()}
        self.write(manifest={"files": {**listed, "tools/gone": listed["tools/modavd"]}})
        self.refuse("differ: tools/gone")
        listed["tools/l"] = {**self.record(LINK, b"modavd"), "xattrs": {"com.apple.cs.CodeDirectory": "AA=="}}
        self.write({"tools/l": (LINK, b"modavd")}, manifest={"files": listed})
        self.refuse("differ: tools/l")

    def test_units(self):
        """The updater replaces unit by unit: each has to be there, and nothing outside them."""
        for units, message in ((None, "no list of units"), ([*self.UNITS, "tools"], "no list of units"), ([[]], "no list of units"),
                               (self.UNITS[1:], "units must have .*: sdk/emulator$"), ([*self.UNITS, "avd"], "units must have .*: avd$"),
                               ([*self.UNITS, "licenses"], "unit licenses is empty"), ([*self.UNITS, "NOTICE"], "unit NOTICE is empty")):
            self.write(manifest={"units": units})
            with self.subTest(units=units):
                self.refuse(message)
        for unit in ("sdk/emulator", "ModAVD.app"):
            self.write(without=[unit])
            with self.subTest(without=unit):
                self.refuse(f"unit {unit} is empty")
        self.write({"tools": (LINK, b"sdk")}, without=["tools/"])
        self.refuse("unit tools is empty or of the wrong type")
        self.write({"avd/mas_0.ini": (REGULAR, b"x")})
        self.refuse("avd/mas_0.ini is in none of the units")

    def test_size_limits(self):
        for limit in ("MACOS_ENTRIES", "MACOS_UNPACKED"):
            with mock.patch.object(desktop, limit, 5):
                self.refuse("more than .* entries or 4 GiB unpacked")

    def test_unix_permissions(self):
        self.write(system=0)   # as Windows writes a ZIP
        self.refuse("has no Unix permissions")
        self.write({"tools/x": (stat.S_IFREG | 0o4755, b"x")})
        self.refuse("tools/x has the permissions 4755")
        self.write({"tools/x": (stat.S_IFIFO | 0o644, b"")})
        self.refuse("tools/x is not a regular file")

    def test_links_stay_in_their_unit(self):
        app = "ModAVD.app/Contents/Frameworks/Qt.framework"
        self.write({"tools/a/b": (LINK, b"../c/./d"), "tools/c": (LINK, b"e"), "tools/e/d/f": (REGULAR, b"x")})
        self.check()
        for name, more in (("tools/x", {"tools/x": (LINK, b"../../x")}), ("tools/x", {"tools/x": (LINK, b"/usr/bin/x")}), ("tools/x", {"tools/x": (LINK, b"")}),
                           ("tools/x", {"tools/x": (LINK, b"..\\x")}), ("tools/x", {"tools/x": (LINK, b"modavd\n")}),
                           # another unit; the updater replaces them one by one
                           ("tools/x", {"tools/x": (LINK, b"../ModAVD.app")}), ("sdk/emulator/x", {"sdk/emulator/x": (LINK, b"../../tools/modavd")}),
                           (f"{app}/Up", {f"{app}/Up": (LINK, b"../../../../ModAVD.app")}),
                           # Read as text, tools/a/b/x is tools/a/y. But tools/a/b/l is tools/s, and two folders up from there is outside.
                           ("tools/a/b/x", {"tools/s/f": (REGULAR, b""), "tools/a/b/l": (LINK, b"../../s"), "tools/a/b/x": (LINK, b"l/../../y")})):
            self.write(more)
            with self.subTest(more=more):
                self.refuse(f"{name} links outside")
        for target in (b"gone", b"MODAVD", b"modavd/x"):
            self.write({"tools/x": (LINK, target)})
            with self.subTest(target=target):
                self.refuse("tools/x links to nothing in the package")
        self.write({"tools/x": (LINK, b"y"), "tools/y": (LINK, b"x")})
        self.refuse("links in a circle")
        self.write({"tools/x": (LINK, b"a" * 5000)})
        self.refuse("too long a target")
        self.write({"tools/d": (LINK, b"modavd"), "tools/d/x": (REGULAR, b"x")})
        self.refuse("tools/d/x is below tools/d, which is not a folder")

    def test_paths(self):
        for name in ("../x", "/etc/x", "tools/../x", "tools//x", "./tools/x", "a\\b", "c:d", "a\nb", "tools/\u00e9"):
            self.write(extra={name: (REGULAR, b"x")})
            if name == "a\\b":   # the writer turns it into a slash on Windows
                raw = (self.dir / MAC).read_bytes()
                (self.dir / MAC).write_bytes(raw.replace(b"a/b", b"a\\b"))
            with self.subTest(name=name):
                self.refuse("unsafe path")
        self.write(extra={"Tools/MODAVD": (REGULAR, b"x")})
        self.refuse("is in it twice")
        for name in ("tools/modavd/", "tools/x/"):   # a folder like a file, or one that is there twice
            self.write(extra={"tools/X/": (stat.S_IFDIR | 0o755, b""), name: (stat.S_IFDIR | 0o755, b"")})
            with self.subTest(name=name):
                self.refuse("is in it twice")
        self.write({"tools/Lib/a": (REGULAR, b"x"), "tools/lib/b": (REGULAR, b"x")})
        self.refuse("tools/lib and tools/Lib are the same on a Mac")
        self.write({"tools/modavd/x": (REGULAR, b"x")})
        self.refuse("tools/modavd/x is below tools/modavd, which is not a folder")
        pack(self.dir / MAC_SOURCES, [file("../x")])
        self.write()
        self.refuse("unsafe path")

    def test_archives_must_be_whole(self):
        good = (self.dir / MAC).read_bytes()
        at = good.index(b"ModAVD.app/Contents/MacOS/ModAVD") + 34   # in the packed bytes of that file
        for damaged in (good[:-30], good[:at] + bytes([good[at] ^ 255]) + good[at + 1:], b"no zip"):
            (self.dir / MAC).write_bytes(damaged)
            with self.subTest(size=len(damaged)):
                self.refuse(f"{MAC} is not a complete ZIP")
        (self.dir / MAC).write_bytes(good)
        raw = (self.dir / MAC_SOURCES).read_bytes()
        (self.dir / MAC_SOURCES).write_bytes(raw[:-20])
        self.refuse(f"{MAC_SOURCES} does not read to its end")

    def test_private_names_and_home_folders(self):
        rules = self.notes.with_name("rules.json")
        rules.write_text(json.dumps({"rules": {"realname": {"pattern": "Plonkett", "prefixes": ["Plonkett"]}}}), encoding="utf-8")
        self.addCleanup(privacy.use_rules, privacy.PRIVATE_RULES_FILE)
        privacy.use_rules(rules)
        built = lambda *names: b"".join(b"\0-I/Users/%s/src/x.h\0" % n for n in names)
        fine = {"tools/a": (REGULAR, built(b"runner", b"you") + b"\0https://api.github.com/users/octocat/repos\0")}
        pack(self.dir / MAC_SOURCES, [file("src/ChangeLog", built(b"upstream"))])
        with mock.patch.object(desktop.os.path, "expanduser", return_value="/Users/packager"):
            self.write(fine)
            self.check()
            pack(self.dir / MAC_SOURCES, [file("src/config.log", built(b"packager"))])
            self.refuse("privacy scan found 1 files.*config.log .home-path")
        for home in ("/Users/runner", "/var/root", "~", "C:" + chr(92) + "somewhere"):
            with mock.patch.object(desktop.os.path, "expanduser", return_value=home):
                self.check()
        for more, found in (({"tools/b": (REGULAR, built(b"someone"))}, "tools/b .home-path"), ({"tools/b": (REGULAR, b"by Plonkett")}, "tools/b .realname"),
                            ({"tools/b": (LINK, b"Plonkett"), "tools/Plonkett": (REGULAR, b"x")}, "tools/b .realname")):
            self.write({**fine, **more})
            with self.subTest(more=more):
                self.refuse(f"privacy scan found [123] files.*{found}")   # a link target is in the manifest too
        self.assertNotIn("home-path", privacy.RULE_SPECS)

    def test_other_zips_are_not_opened_by_the_scanner(self):
        """What is in the Windows packages is scanned as files; reading them here as well would change those releases."""
        for name in ("ModAVD-1.2.3-win-x64.zip", "ModAVD-1.2.3-win-x64-full.zip", "ModAVD-1.2.3-sources.zip", "engine.zip", MAC + ".bak"):
            self.assertFalse(privacy.is_source_archive(name), name)
        self.assertTrue(privacy.is_source_archive(MAC))

    def test_announcement_text_is_the_ports_own(self):
        with mock.patch.object(desktop, "REPO", self.notes.parent):
            for platform, folder in (("linux-x64", "linux"), ("macos-arm64", "macos")):
                with self.assertRaisesRegex(ValueError, f"ports/{folder}/RELEASE-NOTES.md is missing"):
                    desktop.release_notes(platform)
                (self.notes.parent / "ports" / folder).mkdir(parents=True)
                (self.notes.parent / "ports" / folder / "RELEASE-NOTES.md").write_text(f"{folder} 的说明\n", encoding="utf-8")
                self.assertEqual(desktop.release_notes(platform), f"{folder} 的说明")


class UnversionedMac(Assets):
    """The same for macOS. The manager comes from its official component, so the version of the package is in no signed file."""
    PLIST = "ModAVD.app/Contents/Info.plist"
    FILES, UNITS, record, write = MacPackage.FILES, MacPackage.UNITS, staticmethod(MacPackage.record), MacPackage.write

    def setUp(self):
        super().setUp()
        self.pack()
        pack(self.dir / "ModAVD-macos-arm64-sources.tar.gz", [file("src/main.go")])

    def pack(self, more={}, inventory={}, **options):
        plist = plistlib.dumps({"CFBundleVersion": "1.13.0", "CFBundleShortVersionString": "1.13.0"})
        manifest = json.dumps({"schema": 1, "version": "0.0.0", "build": "1.2.0", "platform": "macos-arm64", "components": {"manager": {"version": "1.13.0"}}}).encode()
        listed = {"modavd-manifest.json": {"mode": 0o644, "type": "file", "bytes": len(manifest), "sha256": hashlib.sha256(manifest).hexdigest()}}
        files = {"modavd-manifest.json": (REGULAR, manifest), self.PLIST: (REGULAR, plist), "README.zh-CN.txt": (REGULAR, b"ModAVD macOS ARM64\n"),
                 "PACKAGE-MANIFEST.json": (REGULAR, json.dumps({"schema": 3, "version": "0.0.0", "files": listed, **inventory}).encode()), **more}
        self.write(files, manifest={"version": "0.0.0", "units": [*self.UNITS, "README.zh-CN.txt", "PACKAGE-MANIFEST.json"]}, path=self.dir / "ModAVD-macos-arm64.zip", **options)

    def check(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return desktop.check("0.0.0", self.dir, self.notes)

    def test_a_release_puts_its_version_in(self):
        self.check()
        target = self.dir.parent / "made"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            about = desktop.stamp("1.2.3", self.dir, target, self.notes)   # its own check holds every file against the updater's list
        self.assertEqual((set(about["files"]), about["components"]), ({MAC, MAC_SOURCES}, {"manager": "1.13.0"}))
        with zipfile.ZipFile(self.dir / "ModAVD-macos-arm64.zip") as old, zipfile.ZipFile(target / MAC) as new:
            kept = lambda i: (i.filename, i.external_attr, i.create_system, i.date_time, i.compress_type)
            self.assertEqual([kept(i) for i in old.infolist()], [kept(i) for i in new.infolist()])
            self.assertEqual({n for n in old.namelist() if old.read(n) != new.read(n)}, {"modavd-manifest.json", "PACKAGE-MANIFEST.json", "modavd-update-manifest.json"})
            self.assertEqual(new.read("ModAVD.app/Contents/Frameworks/Qt.framework/Qt"), b"Versions/Current/Qt")
            installed, inventory, update = (json.loads(new.read(n)) for n in ("modavd-manifest.json", "PACKAGE-MANIFEST.json", "modavd-update-manifest.json"))
            raw = new.read("modavd-manifest.json")
            self.assertEqual([m["version"] for m in (installed, inventory, update)], ["1.2.3"] * 3)
            self.assertEqual(inventory["files"]["modavd-manifest.json"], {"mode": 0o644, "type": "file", "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
            self.assertEqual(update["files"]["tools/modavd"]["xattrs"], {"com.apple.cs.CodeDirectory": "AA=="})

    def test_a_signed_file_with_the_version_is_refused_when_it_is_registered(self):
        """As a manager that was built from source has it"""
        for style in (plistlib.FMT_XML, plistlib.FMT_BINARY):
            self.pack({self.PLIST: (REGULAR, plistlib.dumps({"CFBundleVersion": "0.0.0", "A": bytes(40)}, fmt=style))})
            with self.subTest(style=style):
                self.refuse(r"ModAVD.app/Contents/Info.plist would still say 0.0.0 .*Nothing signed can be changed: .*--manager-component")
        self.pack(inventory={"manager": {"version": "0.0.0"}})
        self.refuse("PACKAGE-MANIFEST.json would still say 0.0.0")
        self.pack({"tools/netsimd": (stat.S_IFREG | 0o755, b"\0 0.0.0 \0")})
        self.check()
        self.pack({"tools/netsimd": (stat.S_IFREG | 0o755, b"\0/Users/someone/src/x.h\0")})
        self.refuse("privacy scan found 1 files.*!tools/netsimd .home-path")


if __name__ == "__main__":
    unittest.main()