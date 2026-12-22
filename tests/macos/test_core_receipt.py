"""Portable Core contract tests. Native signatures are checked by smoke.py."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
PORT = ROOT / "ports/macos"
sys.path.insert(0, str(PORT))
import core
import package


class CoreReceipt(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.emulator = self.root / "emulator"
        self.emulator.mkdir()
        self.payload = self.emulator / "payload"
        self.payload.write_bytes(b"test")
        self.build = "0.55.0"
        self.props = {"Pkg.Revision": "37.2.13", "Pkg.BuildId": self.build}
        self.manifest = self.root / "manifest.xml"
        self.manifest.write_text('<manifest><project name="external/qemu" revision="' + 'a' * 40 + '"/></manifest>')
        self.record = self.root / "build.txt"
        self.record.write_bytes(b"build input")
        self.enterContext(patch.object(package, "signature_xattrs", return_value={}))
        self.enterContext(patch.object(package, "check_core", return_value=self.props))
        self.signatures = self.enterContext(patch.object(package, "verify_signatures"))

    def inspect(self):
        return core.inspect(self.emulator, self.build, self.manifest, self.record)

    def test_single_hash_and_verified_package_inventory(self):
        with patch.object(package, "digest", wraps=package.digest) as digest:
            receipt = self.inspect()
            self.assertEqual(sum(c.args[0] == self.payload for c in digest.call_args_list), 1)
            checked = {"sdk/emulator/payload": {**receipt["files"]["payload"], "bytes": 4}}
            with patch.object(package, "digest", side_effect=AssertionError("hashed twice")):
                package.verify_core_receipt(self.emulator, receipt, self.props, verified=checked)
            checked["sdk/emulator/payload"]["sha256"] = "1" * 64
            with self.assertRaises(RuntimeError):
                package.verify_core_receipt(self.emulator, receipt, self.props, verified=checked)

    def test_change_during_signature_check(self):
        self.signatures.side_effect = lambda *a, **kw: self.payload.write_bytes(b"replaced")
        with self.assertRaisesRegex(RuntimeError, "changed"):
            self.inspect()

    def test_only_unversioned_legacy_receipts_can_use_bare_digests(self):
        v1 = self.inspect()
        legacy = {"source": {"fixture": "test"}, "files": {"payload": package.digest(self.payload)}}
        package.verify_core_receipt(self.emulator, legacy, self.props)
        for bad in (dict(legacy, format="v2"), dict(legacy, platform=package.PLATFORM),
                    dict(v1, files=legacy["files"]), {k: v for k, v in v1.items() if k != "format"}):
            with self.subTest(keys=bad.keys()), self.assertRaises(RuntimeError):
                package.verify_core_receipt(self.emulator, bad, self.props)

    def test_duplicate_fields_and_builder_reuse(self):
        path = self.root / "core.json"
        path.write_text('{"source":{"a":1,"a":2},"files":{}}')
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            package.mgr_component.read_json(path)
        self.assertIs(package.manager_module(), package.manager_module())


if __name__ == "__main__":
    unittest.main()
