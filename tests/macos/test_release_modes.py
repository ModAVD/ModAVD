"""Portable checks for the Unix permissions recorded in macOS updates."""

from pathlib import Path
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ports/macos"))
import release


class ReleaseModes(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.unit = Path(temp.name)
        self.payload = self.unit / "modavd"
        self.payload.write_bytes(b"test")
        self.enterContext(patch.object(release.assembler, "signature_xattrs", return_value={}))

    def record_file(self, mode):
        info = SimpleNamespace(st_mode=stat.S_IFREG | mode, st_size=4)
        with patch.object(Path, "lstat", return_value=info):
            return release.record(self.payload, self.unit)

    def test_preserves_private_and_readable_files(self):
        for mode in (0o400, 0o600, 0o644, 0o700, 0o755):
            with self.subTest(mode=oct(mode)):
                self.assertEqual(self.record_file(mode)["mode"], mode)

    def test_rejects_group_or_other_write(self):
        for mode in (0o664, 0o646, 0o775, 0o757, 0o777):
            with self.subTest(mode=oct(mode)), self.assertRaisesRegex(RuntimeError, f"modavd.*{mode:04o}"):
                self.record_file(mode)

    def test_rejects_special_bits(self):
        for mode in (0o4755, 0o2755, 0o1755):
            with self.subTest(mode=oct(mode)), self.assertRaisesRegex(RuntimeError, "特殊权限"):
                self.record_file(mode)

    def test_link_has_no_manifest_mode(self):
        link = Mock(spec=Path)
        link.lstat.return_value.st_mode = stat.S_IFLNK | 0o777
        link.resolve.return_value = self.payload
        with patch.object(release.os, "readlink", return_value="modavd"):
            record = release.record(link, self.unit)
        self.assertEqual(record["type"], "symlink")
        self.assertEqual(record["target"], "modavd")
        self.assertNotIn("mode", record)


if __name__ == "__main__":
    unittest.main()
