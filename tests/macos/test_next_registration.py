"""Local NextDisplay authorization is per installation and never implicit."""

import hashlib
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ports" / "macos"))
import next_display as display


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve()
        self.root = self.home / "Next 测试"
        self.root.mkdir(mode=0o700)
        for entry in display.ROLES:
            path = self.root / entry
            if entry.endswith(".app"):
                path.mkdir(mode=0o700)
            else:
                path.parent.mkdir(mode=0o700, exist_ok=True)
                path.write_bytes(b"test")
                path.chmod(0o700)
        self.pins = {role: str(index) * 40 for index, role in enumerate(display.ROLES.values(), 1)}
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch.object(display, "signature", side_effect=lambda path, role: self.pins[role]))
        key = hashlib.sha256(os.fsencode(self.root)).hexdigest()
        self.record = self.home / "Library/Application Support/ModAVD/NextDisplay" / (key + ".pair")

    def test_private_library_requires_explicit_reauthorization(self):
        display.register(self.root)
        self.pins["org.modavd.extras"] = "5" * 40
        library = self.root / display.EXTRAS
        library.parent.mkdir(mode=0o700)
        library.write_bytes(b"test")
        library.chmod(0o700)
        with self.assertRaises(ValueError):
            display.register(self.root)
        display.register(self.root, replace=True)
        self.assertEqual(self.record.read_text(), "".join(str(i) * 40 + "\n" for i in range(1, 6)))
        library.unlink()
        library.symlink_to(self.root / "tools/modavd")
        with self.assertRaises(ValueError):
            display.register(self.root, replace=True)

    def test_register_and_upgrade(self):
        link = self.home / "linked"
        link.symlink_to(self.root)
        display.register(link)
        expected = "".join(str(i) * 40 + "\n" for i in range(1, 5))
        self.assertEqual(self.record.read_text(), expected)
        self.assertEqual(stat.S_IMODE(self.record.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.record.parent.stat().st_mode), 0o700)
        display.register(self.root)
        self.pins[display.ROLES[display.DISPLAY]] = "a" * 40
        with self.assertRaises(ValueError):
            display.register(self.root)
        self.assertEqual(self.record.read_text(), expected)
        display.register(self.root, replace=True)
        self.assertEqual(self.record.read_text(), expected.replace("2", "a"))

    def test_reject_redirects(self):
        display.register(self.root)
        backup = self.record.with_suffix(".saved")
        self.record.rename(backup)
        self.record.symlink_to(backup)
        with self.assertRaises(ValueError):
            display.register(self.root, replace=True)
        self.record.unlink()
        tools = self.root / "tools"
        tools.rename(self.root / "elsewhere")
        tools.symlink_to("elsewhere")
        with self.assertRaises(ValueError):
            display.register(self.root)
        self.assertFalse(self.record.exists())

    def test_unsafe_permissions_and_duplicate_signatures(self):
        self.root.chmod(0o777)
        with self.assertRaises(ValueError):
            display.register(self.root)
        self.root.chmod(0o700)
        self.pins[display.ROLES[display.DISPLAY]] = "1" * 40
        with self.assertRaises(ValueError):
            display.register(self.root)
        self.assertFalse(self.record.exists())
