"""Portable contract checks. Actual Mach-O, codesign and double assembly are tested by smoke.py --component."""

import io
import json
from pathlib import Path
import plistlib
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import warnings
import zipfile


TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parents[1]
PORT = ROOT / "ports/macos"
sys.path.insert(0, str(PORT))
from manager import build, component
sys.path.insert(0, str(TESTS))
from smoke import catalogue_sources


class Contract(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.root = self.work / "source"
        self.root.mkdir()
        self.tag = "v1.0.0"
        self.state = {"managerVersion": "0.55.0", "protocol": 2, "revision": "a" * 40, "tree": "b" * 40}
        self.record = {
            "schema": 4, "upstream": build.UPSTREAM, **self.state, "component": "manager", "tag": self.tag,
            "managerVersion": "1.0.0", "platform": "macos-arm64", "builderRepo": "ModAVD/ModAVD",
            "builderCommit": "d" * 40, "toolchain": "go1.26.5", "checks": "test-and-vet", "signature": "ad-hoc-integrity",
            "appNotarized": False, "notarySubmission": None, "builtBinarySha256": {"modavd": "8"*64, "modavd-manager": "9"*64},
            "guestPayloads": {abi: {"machine": m, "bytes": 20, "filename": str(m), "sha256": "c" * 64}
                              for abi, m in build.PROXY_MACHINES.items()},
        }
        self.info = {"CFBundleIdentifier": "org.modavd.manager", "CFBundleExecutable": "ModAVD", "CFBundlePackageType": "APPL",
                     "CFBundleShortVersionString": "1.0.0", "CFBundleVersion": "1.0.0", "LSMinimumSystemVersion": "13.0"}
        for name in component.FILES:
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"fixture")
        (self.root / component.RECEIPT).write_text(json.dumps(self.record))
        (self.root / component.PLIST).write_bytes(plistlib.dumps(self.info))
        self.hashes = {n: component.sha(self.root / n) for n in component.FILES - {component.CHECKSUMS}}
        (self.root / component.CHECKSUMS).write_text(json.dumps(self.hashes))

    def verify(self, record=None, tag=None, state=None, builder=None):
        component.check_metadata(self.root, self.record if record is None else record, tag or self.tag,
                                 state or self.state, build, expected_builder=builder)

    def test_catalogue_uses_unique_pins_in_production_files(self):
        tools, image = "a" * 64, "b" * 64
        items = [{"id": name, "archive": {"sha256": sha}}
                 for name, sha in (("platform-tools", tools), ("system-image", image))]
        first, second = self.root / "renamed.go", self.root / "split.go"
        (self.root / "copy_test.go").write_text(f'const example = "{image}"')
        first.write_text(f'var archives = []string{{"{tools}", "{image}"}}')
        chosen, sources = catalogue_sources(self.root, items)
        self.assertEqual(chosen, {"platform-tools": first, "system-image": first})
        self.assertEqual(list(sources), [first])
        second.write_text(f'const image = "{image}"')
        with self.assertRaisesRegex(RuntimeError, "system-image"):
            catalogue_sources(self.root, items)
        first.write_text(f'const tools = "{tools}"')
        self.assertEqual(catalogue_sources(self.root, items)[0]["system-image"], second)
        for text in ("", f'var duplicates = []string{{"{image}", "{image}"}}'):
            second.write_text(text)
            with self.assertRaisesRegex(RuntimeError, "system-image"):
                catalogue_sources(self.root, items)

    def test_receipt_not_bound_to_development_version(self):
        self.verify()
        self.verify(state={**self.state, "managerVersion": "0.56.1"})
        self.verify(builder="d" * 40)

    def test_receipt_mutations(self):
        for changes in ({"schema": 3}, {"schema": 4.0}, {"version": "0.56.1"}, {"build": "0.55.0"},
                        {"tag": "v1.0.1"}, {"managerVersion": "0.55.0"}, {"protocol": True}, {"revision": "2" * 40},
                        {"tree": "3" * 40}, {"platform": "win-x64"}, {"builderCommit": "branch"}, {"checks": "proxy-daemon-only"},
                        {"signature": "unknown"}, {"appNotarized": None}, {"toolchain": "auto"}, {"guestPayloads": {}},
                        {"builtBinarySha256": {}}, {"notarySubmission": "accepted"}):
            with self.subTest(changes=changes), self.assertRaises((ValueError, RuntimeError)):
                self.verify({**self.record, **changes})
        with self.assertRaises(ValueError):
            self.verify(builder="e" * 40)
        with self.assertRaises(ValueError):
            self.verify(tag="v1.0.1")

    def test_plist_version_and_digest(self):
        (self.root / component.PLIST).write_bytes(plistlib.dumps({**self.info, "CFBundleVersion": "0.56.1"}))
        with self.assertRaisesRegex(ValueError, "plist"):
            self.verify()
        (self.root / component.PLIST).write_bytes(plistlib.dumps(self.info))
        (self.root / component.ENTRY).write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "SHA256 mismatch"):
            self.verify()

    def test_exact_hashes_and_unique_fields(self):
        self.hashes.pop(component.GUI)
        (self.root / component.CHECKSUMS).write_text(json.dumps(self.hashes))
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.verify()
        (self.root / component.CHECKSUMS).write_text('{"same":0,"same":1}')
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.verify()

    def archive(self, *, extra=(), omit=(), change=None):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive, warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            for name in sorted(component.FILES - set(omit)) + list(extra):
                entry = zipfile.ZipInfo(name)
                entry.create_system = 3
                mode = stat.S_IFREG | (0o755 if name in component.PROGRAMS else 0o644)
                entry.external_attr = mode << 16
                if change:
                    change(entry)
                archive.writestr(entry, b"fixture")
        data.seek(0)
        return data

    def test_archive_roundtrip_and_existing_destination(self):
        output = self.work / "from-zip"
        component.unpack(self.archive(), output)
        self.assertEqual({p.relative_to(output).as_posix() for p in output.rglob("*") if p.is_file()}, component.FILES)
        if sys.platform != "win32":
            component.check_tree(output)
        with self.assertRaises(FileExistsError):
            component.unpack(self.archive(), output)

    def test_archive_layout_before_write(self):
        def mode(value):
            def change(entry):
                if entry.filename == component.CLI:
                    entry.external_attr = value << 16
            return change
        for kwargs in ({"extra": ["README.txt"]}, {"extra": [component.GUI]}, {"extra": ["Tools/modavd"]},
                       {"omit": [component.ENTRY]}, {"omit": ["LICENSE"]}, {"change": mode(stat.S_IFLNK | 0o755)},
                       {"change": mode(stat.S_IFREG | 0o644)}, {"change": mode(stat.S_IFREG | 0o4777)}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                component.unpack(self.archive(**kwargs), self.work / "rejected")
            self.assertFalse((self.work / "rejected").exists())

    def test_frozen_consumer_checks_before_assembly_or_download(self):
        sys.path.insert(0, str(ROOT / "tools/pubrel"))
        import component_pins as pins
        cache = self.work / "cache"
        v = "0.56.1"
        table = pins.load_pins()
        table["version"] = v
        for row in table["components"].values():
            row.update(tag=self.tag, commit="1" * 40)
        paths = cache / "manager" / self.tag
        paths.mkdir(parents=True)
        filename = component.asset_name(self.tag)
        win = "0" * 64 + "  ModAVDManager-1.0.0-win-x64.zip\n"
        local = paths / filename
        (paths / "SHA256SUMS.txt").write_text(win, encoding="ascii", newline="\n")
        frozen = cache / "components.resolved.json"
        frozen.write_text(json.dumps(table), encoding="utf-8")
        args = [sys.executable, "-B", PORT / "package.py", "assemble", "--manager-component", "--components-dir", cache,
                "--manager-source", self.root, "--runtime-root", self.root, "--emulator", self.root, "--profile", "custom",
                "--version", v, "--build", "0.55.0", "--output", self.work / "never-created", "--manager-revision"]

        def rejected(rev, text):
            r = subprocess.run([*args, rev], capture_output=True, encoding="utf-8", errors="replace", timeout=20)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn(text, r.stderr)
            self.assertFalse((self.work / "never-created").exists())
        rejected("2" * 40, "differs from the frozen Manager release")
        rejected("1" * 40, filename)
        local.write_bytes(self.archive().getvalue())
        (paths / "SHA256SUMS.txt").write_text("0"*64 + "  " + filename + "\n" + win, encoding="ascii", newline="\n")
        rejected("1" * 40, "differs from SHA256SUMS.txt")
        table["version"] = "0.56.0"
        frozen.write_text(json.dumps(table))
        rejected("1" * 40, "Resolved component table is for")
        table["version"] = v
        table["components"]["manager"]["tag"] = "v0.55.0"
        frozen.write_text(json.dumps(table))
        rejected("1" * 40, "historical Manager")

    def test_actual_injection_protocol_and_exact_tag(self):
        snapshot = self.work / "dirty-copy"
        (snapshot / "scripts").mkdir(parents=True)
        (snapshot / "internal/buildinfo").mkdir(parents=True)
        version = snapshot / "internal/buildinfo/buildinfo.go"
        version.write_text('var Version = "0.55.0"\nconst Protocol = 2\n')
        shutil.copyfile(TESTS / "fixture_prepare_version.py", snapshot / "scripts/prepare_component_version.py")
        build.inject_version(snapshot, "1.0.0", 2)
        self.assertIn('var Version = "1.0.0"', version.read_text())
        self.assertIn("const Protocol = 2", version.read_text())
        with self.assertRaises(RuntimeError):
            build.inject_version(snapshot, "1.0.0", 3)
        def git(*args):
            return subprocess.check_output(["git", "-C", snapshot, *args], text=True).strip()
        git("init", "--quiet", "--template=")
        def commit():
            git("-c", "user.name=Local fixture", "-c", "user.email=fixture@example.invalid",
                "-c", "commit.gpgSign=false", "commit", "--allow-empty", "--quiet", "-m", "Local component fixture")
            return git("rev-parse", "HEAD")
        (snapshot / "scripts/macos-builder.sha").write_text("d" * 40 + "\n", encoding="ascii")
        git("add", "scripts/macos-builder.sha")
        first = commit()
        self.assertEqual(build.manager_builder_pin(snapshot, first), "d" * 40)
        git("-c", "tag.gpgSign=false", "tag", "v1.0.0")
        (snapshot / "scripts/macos-builder.sha").write_text("not-a-commit\n", encoding="ascii")
        git("add", "scripts/macos-builder.sha")
        second = commit()
        with self.assertRaisesRegex(RuntimeError, "must pin an exact"):
            build.manager_builder_pin(snapshot, second)
        self.assertEqual(build.manager_builder_pin(snapshot, first), "d" * 40)
        build.checked_tag(snapshot, "v1.0.0", first)
        with self.assertRaisesRegex(RuntimeError, "does not point"):
            build.checked_tag(snapshot, "v1.0.0", second)


if __name__ == "__main__":
    unittest.main()
