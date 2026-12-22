"""Offline overlay layout and pin verification tests."""
from pathlib import Path
import hashlib
import importlib.util
import tempfile
import unittest
import zipfile

spec=importlib.util.spec_from_file_location("overlay",Path(__file__).parents[1]/"build-overlay.py")
overlay=importlib.util.module_from_spec(spec)
spec.loader.exec_module(overlay)

class OverlayTest(unittest.TestCase):
    def test_additive_module(self):
        old = overlay.HERE
        try:
            with tempfile.TemporaryDirectory() as folder:
                root=Path(folder)
                overlay.HERE=root/"repo"/"guest"/"unity-refresh"
                overlay.HERE.mkdir(parents=True)
                payload=root/"payload"
                abi=payload/"x86_64"
                abi.mkdir(parents=True)
                data=b"fixture"
                (abi/overlay.LIB).write_bytes(data)
                (overlay.HERE/"payload.SHA256SUMS.txt").write_text(
                    hashlib.sha256(data).hexdigest()+"  x86_64/"+overlay.LIB+"\n")
                (overlay.HERE/overlay.PUBLIC).write_bytes((overlay.LIB+"\n").encode())
                (overlay.HERE/"LICENSE").write_bytes(b"license fixture")
                (overlay.HERE/"NOTICE").write_bytes(b"notice fixture")
                out=root/"overlay.zip"
                overlay.build(payload,"x86_64",out)
                with zipfile.ZipFile(out) as z:
                    self.assertEqual(set(z.namelist()), {"module.prop","customize.sh","LICENSE","NOTICE",
                        "system/lib64/"+overlay.LIB,"system/etc/"+overlay.PUBLIC})
                    self.assertEqual(z.read("system/lib64/"+overlay.LIB),data)
                    self.assertEqual(z.read("LICENSE"),b"license fixture")
                    self.assertEqual(z.read("NOTICE"),b"notice fixture")
                    guard=z.read("customize.sh").decode()
                    self.assertIn("abort",guard)
                    self.assertNotIn("setenforce",guard)
                with self.assertRaises(FileExistsError): overlay.build(payload,"x86_64",out)
                (abi/overlay.LIB).write_bytes(b"tampered")
                with self.assertRaises(ValueError): overlay.build(payload,"x86_64",root/"bad.zip")
        finally:
            overlay.HERE=old

if __name__ == "__main__":
    unittest.main()
