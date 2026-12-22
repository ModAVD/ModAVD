"""Offline guard tests; never import Frida or access an emulator."""
import importlib.util
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest

spec = importlib.util.spec_from_file_location("loader", Path(__file__).parents[1] / "loader.py")
loader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loader)


class LoaderTests(unittest.TestCase):
    def setUp(self):
        self.args = SimpleNamespace(package="com.example.game", apk_sha256="a"*64,
                                    library_sha256=loader.expected_payload_digest(), guest_library=loader.LIBRARIES[0],
                                    frida_port=27142, fps=240)
        self.data = {
            ("emu","avd","name"): "mas_8\nOK",
            ("shell","getenforce"): "Enforcing",
            ("shell","su","0","id"): "uid=0(root)",
            ("shell","getprop","ro.product.cpu.abi"): "x86_64",
            ("shell","su","0","ss","-lntp"): 'LISTEN 0 10 127.0.0.1:27042 0.0.0.0:* users:(("frida-server",pid=321,fd=5))',
            ("shell","su","0","sha256sum","/proc/321/exe"): loader.SERVER_X86_64_SHA256+"  server",
            ("shell","dumpsys","display"): "mActiveRenderFrameRate=240.00005",
            ("shell","pm","path",self.args.package): "package:/data/app/test/base.apk",
            ("shell","sha256sum","/data/app/test/base.apk"): "a"*64+"  /data/app/test/base.apk",
            ("shell","sha256sum",self.args.guest_library): loader.expected_payload_digest()+"  payload",
            ("shell","pidof",self.args.package): "1234",
            ("shell","su","0","cat","/proc/1234/maps"): "/lib/libunity.so\n/lib/libil2cpp.so",
            ("forward","--list"): "emulator-20080 tcp:27142 tcp:27042",
        }

    def valid(self):
        return loader.validate(lambda *a: self.data[a], self.args, "emulator-20080", "mas_8", "1234")

    def test_manager_private_port_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            avd = root / "avd" / "mas_8.avd"
            avd.mkdir(parents=True)
            (avd.parent / "mas_8.ini").write_text(f"path={avd}\n", encoding="utf-8")
            adb = root / "sdk" / "platform-tools" / "adb.exe"
            adb.parent.mkdir(parents=True)
            adb.touch()
            metadata = {"instances": {"8": {"engine":"next", "initialized":True}}}
            def configure(**fields):
                (root / "mas-avd.json").write_text(json.dumps(metadata | fields), encoding="utf-8")
                return loader.device_config(root, 8)
            self.assertEqual(configure(scriptAdbServerPort=20049), (adb,20050,"emulator-20080","mas_8"))
            self.assertEqual(configure(portBase=21000,adbServerPort=21099,scriptAdbServerPort=21098),
                             (adb,21099,"emulator-21080","mas_8"))
            for port in (5037,20080,20081,20082,20001,20049):
                with self.assertRaises(RuntimeError): configure(adbServerPort=port,scriptAdbServerPort=20049)

    def test_valid(self):
        self.assertEqual(self.valid(), "1234")

    def test_wrong_instance(self):
        self.data[("emu","avd","name")] = "mas_1"
        with self.assertRaises(RuntimeError): self.valid()

    def test_protection(self):
        self.data[("shell","su","0","cat","/proc/1234/maps")] += "\n/lib/libanogs.so"
        with self.assertRaises(RuntimeError): self.valid()

    def test_network_exposure(self):
        self.data[("shell","su","0","ss","-lntp")] = "LISTEN 0 10 0.0.0.0:27042 0.0.0.0:*"
        with self.assertRaises(RuntimeError): self.valid()

    def test_display_cap(self):
        self.data[("shell","dumpsys","display")] = "mActiveRenderFrameRate=60.0"
        with self.assertRaises(RuntimeError): self.valid()

    def test_server_digest(self):
        self.data[("shell","su","0","sha256sum","/proc/321/exe")] = "c"*64+"  server"
        with self.assertRaises(RuntimeError): self.valid()

    def test_library_digest(self):
        self.data[("shell","sha256sum",self.args.guest_library)] = "c"*64+"  payload"
        with self.assertRaises(RuntimeError): self.valid()

    def test_forged_matching_library_digest(self):
        self.args.library_sha256 = "b"*64
        self.data[("shell","sha256sum",self.args.guest_library)] = "b"*64+"  replacement"
        with self.assertRaises(RuntimeError): self.valid()

    def test_app_digest(self):
        self.data[("shell","sha256sum","/data/app/test/base.apk")] = "c"*64+"  base"
        with self.assertRaises(RuntimeError): self.valid()

    def test_process_change(self):
        self.data[("shell","pidof",self.args.package)] = "2222"
        with self.assertRaises(RuntimeError): self.valid()

    def test_forward_mismatch(self):
        self.data[("forward","--list")] = "emulator-20010 tcp:27142 tcp:27042"
        with self.assertRaises(RuntimeError): self.valid()

if __name__ == "__main__":
    unittest.main()
