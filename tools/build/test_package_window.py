"""Offline self-contained producer/consumer exercise; no build or release."""
import importlib.util
import hashlib
import json
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest import mock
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
        for name in ("NOTICE.txt", "NOTICE.csv", "GPL-2.0.txt", "GPL-3.0.txt", "LGPL-3.0.txt"):
            (self.licenses / name).write_text("synthetic only", encoding="utf-8")
        self.version = "0.54.0"
        self.registration = {"lock": json.loads(window.LOCK.read_bytes())}
        commit = next(p["commit"] for p in self.registration["lock"]["projects"] if p["path"] == "external/qemu")
        self.kw = dict(version=self.version, commit=commit, toolchain="CI example",
                       protocol="CI example", source_lock=window.LOCK.read_bytes())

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
        info, transport = release_tools.checked_window_archive(archive, manifest, self.version, registration=self.registration)
        written = json.loads(manifest.read_bytes())
        self.assertEqual(info["file"], release_tools.checks.WINDOW_PATH)
        self.assertEqual(transport["archive"], written["archive"])
        self.assertEqual(len(written["files"]), 170 + 5 + 1)
        self.assertIn("MSVCP140.dll", written["files"])
        self.assertNotIn("msvcp140.dll", written["files"])
        self.assertIn("lib64/qt/bin/qtwebengine_locales/am.pak", written["files"])
        self.assertIn("lib64/qt/translations/qtwebengine_locales/am.pak", written["files"])
        with zipfile.ZipFile(archive) as z:
            self.assertEqual(json.loads(z.read(window.LOCK_MEMBER)), self.registration["lock"])

    def test_tampering_detected_even_with_new_zip_transport_hash(self):
        archive, manifest = self.create()
        altered = archive.with_name("altered.zip")
        with zipfile.ZipFile(archive) as src, zipfile.ZipFile(altered, "x") as dst:
            for name in src.namelist():
                blob = src.read(name)
                dst.writestr(name, bytes([blob[0] ^ 1]) + blob[1:] if name == "fishtank.exe" else blob)
        with self.assertRaisesRegex(ValueError, "ZIP size or SHA-256 differs"):
            release_tools.checked_window_archive(altered, manifest, self.version, registration=self.registration)
        descriptor = json.loads(manifest.read_bytes())
        descriptor["archive"] = {"size": altered.stat().st_size, "sha256": hashlib.sha256(altered.read_bytes()).hexdigest()}
        manifest.write_text(json.dumps(descriptor), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "file SHA-256 differs: fishtank.exe"):
            release_tools.checked_window_archive(altered, manifest, self.version, registration=self.registration)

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

    def test_checkout_lock_fails_closed_on_manifest_git_and_remote_errors(self):
        src = self.install.parent / "src"
        checkout = src / ".repo/manifests"
        manifest = checkout / "manifests/window.xml"
        manifest.parent.mkdir(parents=True)
        original = (window.ROOT / "manifests/window.xml").read_bytes() + b"\n<!-- mock checkout manifest bytes -->\n"
        manifest.write_bytes(original)
        # With a mocked checkout, pin the byte identity of that fixture. The
        # PR merge worktree may have changed an unrelated public branch hint
        # since the real checkout lock was pinned at its historic commit.
        lock = {**self.registration["lock"],
                "manifest_sha256": hashlib.sha256(original.replace(b"\r\n", b"\n")).hexdigest()}
        fixture_lock = src / "fixture-producer-lock.json"
        fixture_lock.write_text(json.dumps(lock), encoding="utf-8")
        expected = {src / p["path"]: p for p in lock["projects"]}
        for project in expected:
            project.mkdir(parents=True)
        changed = next(iter(expected))
        issue = ""

        def verify_git(repo, *args):
            if repo == checkout:
                self.assertEqual(args, ("rev-parse", "HEAD"))
                return "0" * 40 if issue == "manifest-head" else lock["manifest_commit"]
            p = expected[repo]
            if args == ("rev-parse", "--show-toplevel"):
                return str(src) if issue == "wrong-top" and repo == changed else str(repo)
            if args == ("rev-parse", "HEAD"):
                return "0" * 40 if issue == "project-head" and repo == changed else p["commit"]
            if args == ("status", "--porcelain=v1", "--untracked-files=normal"):
                return " M source.c" if issue == "dirty" and repo == changed else ""
            if args == ("remote",):
                return "official"
            if args == ("remote", "get-url", "official"):
                return "https://example.com/other" if issue == "remote" and repo == changed else p["repo"] + ".git"
            self.fail(f"Unexpected command: {args}")

        with mock.patch.object(window, "LOCK", fixture_lock), mock.patch.object(window, "git", side_effect=verify_git):
            commit, raw = window.lock_checkout(src)
            self.assertEqual(commit, self.kw["commit"])
            self.assertEqual(json.loads(raw), lock)
            for issue, why in (("manifest-head", "53-project checkout lock"), ("project-head", "locked public commit"),
                               ("wrong-top", "locked public commit"), ("dirty", "Tracked build source differs"),
                               ("remote", "Expected public source URL not found")):
                with self.subTest(issue=issue), self.assertRaisesRegex(ValueError, why):
                    window.lock_checkout(src)
            issue = ""
            manifest.write_bytes(original + b" changed")
            with self.assertRaisesRegex(ValueError, "53-project checkout lock"):
                window.lock_checkout(src)
            manifest.write_bytes(original)
            overlays = src / ".repo/local_manifests"
            overlays.mkdir()
            (overlays / "overlay.xml").write_text("<manifest/>", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Local manifest overrides"):
                window.lock_checkout(src)

    def test_cli_rejects_non_source_install_directory(self):
        script = HERE / "package-window.py"
        p = subprocess.run([sys.executable, "-I", str(script), "--source", str(self.install.parent / "source"),
                            "--install", str(self.install), "--licenses", str(self.licenses), "--output", str(self.out),
                            "--version", self.version, "--toolchain", "CI fixture", "--protocol", "CI fixture"],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("install must be under objs/", p.stderr)
        self.assertFalse(self.out.exists())


    def test_qemu_license_is_the_checkout_full_text(self):
        source = self.install.parent / "source"
        original = source / "external/qemu/COPYING"
        original.parent.mkdir(parents=True)
        original.write_bytes(b"fixture complete license line 1\nline 2\n")
        supplied = self.licenses / "GPL-2.0.txt"
        supplied.write_bytes(b"fixture complete license line 1\r\nline 2\r\n")
        window.check_qemu_full_license(source, self.licenses)
        supplied.write_bytes(b"fixture truncated license")
        with self.assertRaisesRegex(ValueError, "differs from the full COPYING"):
            window.check_qemu_full_license(source, self.licenses)

    def test_no_overwrite(self):
        archive, _ = self.create()
        old = archive.read_bytes()
        with self.assertRaises(FileExistsError):
            self.create()
        self.assertEqual(archive.read_bytes(), old)


if __name__ == "__main__":
    unittest.main()
