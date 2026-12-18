"""Offline self-contained producer/consumer exercise; no build or release."""
import importlib.util
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

HERE = Path(__file__).resolve().parent
PRODUCER = importlib.util.spec_from_file_location("package_window", HERE / "package-window.py")
window = importlib.util.module_from_spec(PRODUCER)
PRODUCER.loader.exec_module(window)
sys.path.insert(0, str(HERE.parent / "pubrel"))
import release_tools


class WindowProducerTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        root = Path(d.name)
        self.install = root / "install"
        self.licenses = root / "legal"
        self.out = root / "out"
        for name in window.INVENTORY.read_text(encoding="utf-8").splitlines():
            p = self.install / name
            p.parent.mkdir(exist_ok=True, parents=True)
            p.write_text(name, encoding="utf-8")
        self.licenses.mkdir()
        for name in ("NOTICE.txt", "NOTICE.csv", "GPL-3.0.txt", "LGPL-3.0.txt"):
            (self.licenses / name).write_text("synthetic only", encoding="utf-8")
        self.version = "0.54.0"
        self.kw = dict(version=self.version, commit="1" * 40, toolchain="CI example",
                       protocol="CI example", source_lock=b'{"fixture":true}')

    def create(self):
        return window.build_archive(self.install, self.licenses, self.out, **self.kw)

    def test_public_lock_matches_manifest_and_exact_windows_projects(self):
        import xml.etree.ElementTree as ET
        manifest = (window.ROOT / "manifests/window.xml").read_bytes()
        root = ET.fromstring(manifest)
        records = json.loads(window.LOCK.read_bytes())
        self.assertRegex(records["manifest_commit"], r"^[a-f0-9]{40}$")
        self.assertRegex(records["manifest_sha256"], r"^[a-f0-9]{64}$")
        self.assertEqual(len(records["projects"]), 53)
        self.assertEqual({x["path"] for x in records["projects"]}, {x.get("path") for x in root.findall("project")})
        for record in records["projects"]:
            self.assertRegex(record["commit"], r"^[a-f0-9]{40}$")
            entry = root.find(f"project[@path='{record['path']}']")
            if len(entry.get("revision")) == 40:
                self.assertEqual(record["commit"], entry.get("revision"))

    def test_real_zip_round_trip_and_canonical_required_case(self):
        archive, manifest = self.create()
        info, transport = release_tools.checked_window_archive(archive, manifest, self.version)
        written = json.loads(manifest.read_bytes())
        self.assertEqual(info["file"], release_tools.checks.WINDOW_PATH)
        self.assertEqual(transport["archive"], written["archive"])
        self.assertEqual(len(written["files"]), 170 + 4 + 1)
        self.assertIn("MSVCP140.dll", written["files"])
        self.assertNotIn("msvcp140.dll", written["files"])
        self.assertIn("lib64/qt/bin/qtwebengine_locales/am.pak", written["files"])
        self.assertIn("lib64/qt/translations/qtwebengine_locales/am.pak", written["files"])
        with zipfile.ZipFile(archive) as z:
            self.assertEqual(json.loads(z.read(window.LOCK_MEMBER)), {"fixture": True})

    def test_tampering_detected_even_with_new_zip_transport_hash(self):
        archive, manifest = self.create()
        altered = archive.with_name("altered.zip")
        with zipfile.ZipFile(archive) as src, zipfile.ZipFile(altered, "x") as dst:
            for name in src.namelist():
                blob = src.read(name)
                dst.writestr(name, bytes([blob[0] ^ 1]) + blob[1:] if name == "fishtank.exe" else blob)
        with self.assertRaisesRegex(ValueError, "ZIP size or SHA-256 differs"):
            release_tools.checked_window_archive(altered, manifest, self.version)
        descriptor = json.loads(manifest.read_bytes())
        descriptor["archive"] = {"size": altered.stat().st_size, "sha256": hashlib.sha256(altered.read_bytes()).hexdigest()}
        manifest.write_text(json.dumps(descriptor), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "file SHA-256 differs: fishtank.exe"):
            release_tools.checked_window_archive(altered, manifest, self.version)

    def test_missing_optional_looking_resource_or_extra_payload_rejected(self):
        p = self.install / "lib64/qt/bin/qtwebengine_locales/am.pak"
        p.unlink()
        with self.assertRaisesRegex(ValueError, "missing.*am\\.pak"):
            self.create()
        p.write_text("new", encoding="utf-8")
        (self.install / "emulator.exe").write_text("not a window component", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unexpected.*emulator.exe"):
            self.create()
        self.assertFalse(self.out.exists())

    def test_notice_and_license_are_required(self):
        (self.licenses / "LGPL-3.0.txt").unlink()
        with self.assertRaisesRegex(ValueError, "LGPL-3.0"):
            self.create()
        self.assertFalse(self.out.exists())

    def test_no_overwrite(self):
        archive, _ = self.create()
        old = archive.read_bytes()
        with self.assertRaises(FileExistsError):
            self.create()
        self.assertEqual(archive.read_bytes(), old)


if __name__ == "__main__":
    unittest.main()
