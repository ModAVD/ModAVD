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
            ("shell","pidof",self.args.package): "1234",
            ("shell","su","0","cat","/proc/1234/maps"): "/lib/libunity.so\n/lib/libil2cpp.so",
            ("forward","--list"): "emulator-20080 tcp:27142 tcp:27042",
        }

    def valid(self):
        return loader.validate_app(lambda *a: self.data[a], self.args, "mas_8", "1234")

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

    def test_protection_module_is_not_detected(self):
        self.data[("shell","su","0","cat","/proc/1234/maps")] += "\n/lib/libanogs.so"
        self.assertEqual(self.valid(), "1234")

    def test_network_exposure(self):
        self.data[("shell","su","0","ss","-lntp")] = "LISTEN 0 10 0.0.0.0:27042 0.0.0.0:*"
        with self.assertRaises(RuntimeError): loader.listener(lambda *a: self.data[a])

    def test_configured_target_clamps_to_active_rate(self):
        self.assertEqual(loader.select_target(300,"mActiveRenderFrameRate=300.00005"),300)
        self.assertEqual(loader.select_target(500,"mActiveRenderFrameRate=499.99997"),500)
        self.assertEqual(loader.select_target(500,"mActiveRenderFrameRate=300.0"),300)
        self.assertEqual(loader.select_target(300,"mActiveRenderFrameRate=500"),300)
        self.assertEqual(loader.select_target(500,"mActiveRenderFrameRate=500\nmActiveRenderFrameRate=120"),120)
        for configured in (14,501,-1):
            with self.assertRaises(RuntimeError):loader.select_target(configured,"mActiveRenderFrameRate=500")
        with self.assertRaises(RuntimeError):loader.select_target(500,"invalid")

    def test_display_cap(self):
        self.data[("shell","dumpsys","display")] = "mActiveRenderFrameRate=60.0"
        with self.assertRaises(RuntimeError): self.valid()

    def test_server_owner(self):
        remote="/data/local/tmp/example"
        self.data[("shell","su","0","readlink","/proc/321/exe")] = remote+"/frida-server"
        self.data[("shell","su","0","sha256sum","/proc/321/exe")] = loader.SERVER_X86_64_SHA256+"  /proc/321/exe"
        t=SimpleNamespace(adb=lambda *a:self.data[a],remote=remote)
        self.assertTrue(loader.Transport.owned(t,"321"))
        self.data[("shell","su","0","sha256sum","/proc/321/exe")] = "c"*64+"  /proc/321/exe"
        self.assertFalse(loader.Transport.owned(t,"321"))

    def test_listener_no_owner_or_other_address(self):
        self.assertEqual(loader.listener(lambda *a:self.data[a]),"321")
        self.data[("shell","su","0","ss","-lntp")] = ""
        self.assertIsNone(loader.listener(lambda *a:self.data[a]))

    def test_app_digest(self):
        self.data[("shell","sha256sum","/data/app/test/base.apk")] = "c"*64+"  base"
        with self.assertRaises(RuntimeError): self.valid()

    def test_process_change(self):
        self.data[("shell","pidof",self.args.package)] = "2222"
        with self.assertRaises(RuntimeError): self.valid()

    def test_forward_mismatch(self):
        self.data[("forward","--list")] = "emulator-20010 tcp:27142 tcp:27042"
        with self.assertRaises(RuntimeError): loader.forward_matches(lambda *a:self.data[a],"emulator-20080",27142)

if __name__ == "__main__":
    unittest.main()
