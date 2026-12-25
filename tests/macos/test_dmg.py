"""Portable Mac-UI packaging tests. No Apple services or real signatures are used."""

import hashlib
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ports/macos"))
import dmg


class DiskImage(unittest.TestCase):
    identity = "Developer ID Application: Test (ABCD123456)"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.app = root / "ModAVD.app"
        self.output = root / "out/ModAVD-1.2.3-macos-arm64.dmg"
        self.preview = self.output.with_name("ModAVD-1.2.3-macos-arm64-preview.dmg")
        contents = self.app / "Contents"
        self.plist = contents / "Info.plist"
        self.info = {"CFBundleIdentifier": "org.modavd.manager.mac", "ModAVDLocalBuild": False,
                     "CFBundleExecutable": "modavd-macos", "CFBundlePackageType": "APPL",
                     "LSMinimumSystemVersion": "13.0", "CFBundleVersion": "1.0.0",
                     "CFBundleShortVersionString": "1.0.0"}
        for name in ("modavd-macos", "modavd", "NextDisplay.app/Contents/MacOS/NextDisplay"):
            binary = contents / "MacOS" / name
            binary.parent.mkdir(parents=True, exist_ok=True)
            binary.write_bytes(bytes.fromhex("cffaedfe0c000001") + bytes(24))
            binary.chmod(0o755)
        self.plist.write_bytes(plistlib.dumps(self.info))
        display = contents / "MacOS/NextDisplay.app/Contents"
        (display / "Info.plist").write_bytes(plistlib.dumps({
            "CFBundleIdentifier": "org.modavd.NextDisplay.lab", "CFBundleExecutable": "NextDisplay",
            "CFBundlePackageType": "APPL", "LSMinimumSystemVersion": "13.0",
        }))
        (display / "Resources/Legal").mkdir(parents=True)
        (display / "Resources/Legal/grpc.txt").write_text("license")
        (contents / "Resources").mkdir()
        for name in dmg.NOTICES:
            (contents / "Resources" / name).write_text("license")
        # A real synthetic rule keeps these tests independent of the maintainer's configuration.
        rules = root / "test-rules.json"
        rules.write_text('{"rules":{"example":{"pattern":"sensitive_fixture","prefixes":["sensitive"]}}}')
        self.addCleanup(dmg.privacy.use_rules, dmg.privacy.PRIVATE_RULES_FILE)
        dmg.privacy.use_rules(rules)
        (root / "sdk").mkdir()
        (root / "sdk/local").write_text("sensitive_fixture")
        self.calls = []
        self.enterContext(patch.object(subprocess, "run", side_effect=self.command))

    def command(self, argv, **kwargs):
        args = list(map(str, argv))
        tool = Path(args[0]).name
        self.calls.append(args)
        path = Path(args[-1])
        if tool == "ditto":
            self.assertEqual(Path(args[1]), self.app)
            shutil.copytree(args[1], path, symlinks=True)
        elif tool == "codesign" and "--display" in args:
            return subprocess.CompletedProcess(args, 0, stderr=(
                "TeamIdentifier=ABCD123456\nAuthority=Developer ID Application: Test (ABCD123456)\n"
                "CodeDirectory v=20500 size=42 flags=0x10000(runtime)\nTimestamp=fixture\n"))
        elif tool == "codesign" and "--verify" in args:
            roles = {"ModAVD.app": "org.modavd.manager.mac", "NextDisplay.app": "org.modavd.NextDisplay.lab",
                     "modavd": "org.modavd.cli"}
            role = "org.modavd.manager.mac.dmg" if path.suffix == ".dmg" else roles[path.name]
            self.assertEqual(args[1:3], ["--verify", "--strict"])
            self.assertTrue(args[-2].startswith("-R=anchor apple generic and "))
            self.assertIn(f'identifier "{role}"', args[-2])
            self.assertIn('leaf[subject.OU] = "ABCD123456"', args[-2])
        elif tool == "codesign" and "--sign" in args:
            self.assertEqual(path.suffix, ".dmg")
            self.assertIn(self.identity, args)
        elif tool == "hdiutil" and args[1] == "create":
            stage = Path(args[args.index("-srcfolder") + 1])
            self.assertEqual({p.name for p in stage.iterdir()}, {"ModAVD.app", "Applications"})
            self.assertEqual((stage / "Applications").readlink(), Path("/Applications"))
            self.assertIn("UDZO", args)
            path.write_bytes(b"image")
        elif args[1:3] == ["notarytool", "submit"]:
            self.assertEqual(Path(args[3]).read_bytes(), b"image")
            self.assertIn("profile", args)
            return subprocess.CompletedProcess(args, 0, stdout='{"status":"Accepted","id":"submission"}')
        elif args[1:3] == ["stapler", "staple"]:
            path.write_bytes(b"stapled")
        elif args[1:3] == ["stapler", "validate"] or tool == "spctl":
            if tool == "spctl":
                self.assertEqual(args[1:-1], ["--assess", "--type", "open", "--context", "context:primary-signature"])
            self.assertEqual(path.read_bytes(), b"stapled")
        elif tool != "hdiutil" or args[1] != "verify":
            self.fail(f"Unexpected command {args}")
        return subprocess.CompletedProcess(args, 0)

    def create(self):
        return dmg.create(self.app, "1.2.3", self.output, self.identity, "profile")

    def test_distribution_hashes_stapled_image_and_keeps_manager_version(self):
        result = self.create()
        self.assertEqual(result["version"], "1.2.3")
        self.assertEqual(result["managerVersion"], "1.0.0")
        self.assertEqual(result["privacy"], {"filesScanned": sum(p.is_file() for p in self.app.rglob("*")),
                                             "privateRules": True})
        self.assertEqual(result["notarySubmission"], "submission")
        self.assertEqual(result["sha256"], hashlib.sha256(b"stapled").hexdigest())
        self.assertEqual(result["bytes"], len(b"stapled"))
        self.assertFalse(result["published"])
        self.assertEqual(self.output.read_bytes(), b"stapled")
        self.assertEqual([a[2] for a in self.calls if a[1] in ("notarytool", "stapler")],
                         ["submit", "staple", "validate"])
        self.assertTrue(any(a[0] == "/usr/sbin/spctl" for a in self.calls))
        self.assertTrue(any("--timestamp" in a for a in self.calls))

    def test_distribution_requires_private_rules(self):
        dmg.privacy.use_rules(None)
        with self.assertRaisesRegex(RuntimeError, "MODAVD_PRIVATE_RULES"):
            self.create()
        self.assertFalse(self.calls)
        self.assertFalse(self.output.exists())

    def test_private_match_in_staged_copy_stops_before_imaging(self):
        def inject(argv, **kwargs):
            result = self.command(argv, **kwargs)
            if argv[0] == "/usr/bin/ditto":
                (Path(argv[-1]) / "Contents/Resources/NOTICE").write_text("sensitive_fixture")
            return result

        with patch.object(subprocess, "run", side_effect=inject):
            with self.assertRaisesRegex(RuntimeError, "privacy scan") as error:
                self.create()
        self.assertNotIn("sensitive_fixture", str(error.exception))
        self.assertEqual((self.app / "Contents/Resources/NOTICE").read_text(), "license")
        self.assertFalse(any("create" in a or "notarytool" in a for a in self.calls))
        self.assertFalse(self.output.exists())

    def test_preview_never_submits_and_cannot_use_public_name(self):
        dmg.privacy.use_rules(None)
        with self.assertRaises(RuntimeError):
            dmg.create(self.app, "1.2.3", self.output, self.identity)
        result = dmg.create(self.app, "1.2.3", self.preview, self.identity)
        self.assertEqual(result["profile"], "local-preview")
        self.assertFalse(result["privacy"]["privateRules"])
        self.assertIsNone(result["notarySubmission"])
        self.assertTrue(any("--timestamp=none" in a for a in self.calls))
        self.assertFalse(any(a[0].endswith(("xcrun", "spctl")) for a in self.calls))

    def test_reject_wrong_app_local_build_or_development_binding(self):
        for change in ({"CFBundleIdentifier": "org.modavd.manager"}, {"ModAVDLocalBuild": True},
                       {"ModAVDLocalBuild": 0}, {"CFBundleExecutable": "ModAVD"}):
            self.plist.write_bytes(plistlib.dumps({**self.info, **change}))
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                self.create()
        self.plist.write_bytes(plistlib.dumps(self.info))
        for root in (self.app, self.app.parent):
            binding = root / ".next-session"
            binding.touch()
            with self.assertRaises(RuntimeError):
                self.create()
            binding.unlink()
        self.assertFalse(any("notarytool" in a for a in self.calls))

    def test_reject_incorrect_display_or_signature(self):
        with patch.object(dmg, "verify_role", side_effect=subprocess.CalledProcessError(1, ["codesign"])):
            with self.assertRaises(subprocess.CalledProcessError):
                self.create()
        plist = self.app / "Contents/MacOS/NextDisplay.app/Contents/Info.plist"
        display = plistlib.loads(plist.read_bytes())
        for change in ({"CFBundleIdentifier": "org.modavd.cli"}, {"ModAVDLocalBuildNumber": "1"}):
            plist.write_bytes(plistlib.dumps({**display, **change}))
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                self.create()
        self.assertFalse(any("notarytool" in a for a in self.calls))

    def test_reject_missing_cli_and_wrong_team(self):
        with patch.object(dmg.release, "distribution_team", side_effect=["ABCD123456", "ZZZZ123456"]):
            with self.assertRaisesRegex(RuntimeError, "signing team"):
                self.create()
        (self.app / "Contents/MacOS/modavd").unlink()
        with self.assertRaisesRegex(RuntimeError, "ARM64"):
            self.create()
        self.assertFalse(self.output.exists())

    def test_refuse_overwrite_and_bad_paths_before_packaging(self):
        self.output.parent.mkdir()
        self.output.write_bytes(b"prior")
        for source, output in ((self.app, self.output), (self.app, self.app / self.output.name),
                               (self.app.parent, self.output.parent.parent / self.output.name)):
            with self.subTest(source=source, output=output), self.assertRaises(RuntimeError):
                dmg.create(source, "1.2.3", output, self.identity, "profile")
        self.assertEqual(self.output.read_bytes(), b"prior")
        self.assertFalse(self.calls)

    def test_notary_failure_leaves_no_image(self):
        with patch.object(dmg.build, "submit_notary", side_effect=RuntimeError("rejected")):
            with self.assertRaisesRegex(RuntimeError, "rejected"):
                self.create()
        self.assertEqual(list(self.output.parent.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
