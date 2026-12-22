"""Offline native developer transport tests. No emulator or official server needed."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).parents[1]
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("cmodule_loader", HERE / "loader-cmodule.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class Tests(unittest.TestCase):
    def args(self, **overrides):
        data = dict(package="com.example.owned", apk_sha256="a"*64, frida_port=27080,
                    fps=240, seconds=15, authorized_app=True, experimental_async_unity_main=False,
                    owned_boundary_module="libowned.so", owned_boundary_symbol="frame_boundary",
                    activity=None)
        data.update(overrides)
        return SimpleNamespace(**data)

    def test_modes_fail_closed(self):
        probe.validate_args(self.args())
        probe.validate_args(self.args(experimental_async_unity_main=True,
                                      owned_boundary_module=None, owned_boundary_symbol=None,
                                      activity="com.example.owned.Activity"))
        for opts in [dict(authorized_app=False),dict(package="bad"),dict(apk_sha256="b"),
                     dict(owned_boundary_module="libunity.so"),dict(owned_boundary_symbol=None),
                     dict(experimental_async_unity_main=True),dict(seconds=61),dict(fps=60),
                     dict(experimental_async_unity_main=True,owned_boundary_module=None,
                          owned_boundary_symbol=None,activity="invalid"),
                     dict(experimental_async_unity_main=True,owned_boundary_module=None,
                          owned_boundary_symbol=None,activity="com.example.owned.Activity",seconds=31)]:
            with self.subTest(opts=opts),self.assertRaises(RuntimeError):
                probe.validate_args(self.args(**opts))

    def test_top_activity_exact(self):
        target="com.example.owned"
        text="topResumedActivity=ActivityRecord{42 u0 com.example.owned/.MainActivity t1}"
        self.assertTrue(probe.foreground(text,target))
        self.assertTrue(probe.foreground(text,target,target+".MainActivity"))
        self.assertFalse(probe.foreground(text,target,target+".OtherActivity"))
        self.assertFalse(probe.foreground(text.replace(target,"com.example.owned.extra"),target))
        self.assertFalse(probe.foreground(text+"\n"+text,target))
        self.assertFalse(probe.foreground("topResumedActivity=null\nmResumedActivity="+text,target))

    def test_payload_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"test.so"
            p.write_bytes(b"fake")
            with self.assertRaisesRegex(RuntimeError,"payload size"):
                probe.payload(p)
            p.write_bytes(bytes(probe.PAYLOAD_SIZE))
            with self.assertRaisesRegex(RuntimeError,"source pin"):
                probe.payload(p)
        self.assertIn(probe.loader.expected_payload_digest(),(HERE/"loader-cmodule.js").read_text())

    def test_cancellation_sentinel(self):
        with tempfile.TemporaryDirectory() as d:
            directory = Path(d).resolve()
            path = probe.cancellation_path(str(directory/"cancel"), directory)
            self.assertFalse(probe.cancelled(path))
            path.touch()
            self.assertTrue(probe.cancelled(path))
            for invalid in ("cancel", str(directory/"another")):
                with self.assertRaises(RuntimeError):
                    probe.cancellation_path(invalid, directory)

    def test_adb_dwell_deadline_limits_each_call(self):
        with mock.patch.object(probe.loader.time, "monotonic", return_value=10), \
             mock.patch.object(probe.loader.subprocess, "run", return_value=SimpleNamespace(stdout="ok")) as run:
            adb = probe.loader.adb_for("adb", 20050, "emulator-20080", deadline=12)
            self.assertEqual(adb("shell", "id"), "ok")
            self.assertEqual(run.call_args.kwargs["timeout"], 2)
        with mock.patch.object(probe.loader.time, "monotonic", return_value=12), \
             mock.patch.object(probe.loader.subprocess, "run") as run:
            with self.assertRaises(TimeoutError):
                adb("shell", "id")
            run.assert_not_called()

    def session_fixture(self, directory, *, cancel_during_apply=False, refuse_after_apply=False):
        sentinel = directory/"cancel"
        args = self.args()
        args.root = directory
        args.instance = 8
        args.native_library = directory/"fixture.so"
        args.apply = True
        state = {"applied": False, "restore": 0}
        def apply(*_):
            state["applied"] = True
            if cancel_during_apply:
                sentinel.touch()
            return {"code": 0, "before": 60, "after": 240}
        def restore(*_):
            state["restore"] += 1
            return {"code": 0, "before": 240, "after": 60, "disposed": True}
        script = SimpleNamespace(load=lambda: None, unload=lambda: None, exports_sync=SimpleNamespace(
            probe=lambda *_: {"mapped": True, "disposed": True}, apply=apply, restore=restore, status=lambda *_: True))
        session = SimpleNamespace(create_script=lambda *_: script, detach=lambda: None)
        device = SimpleNamespace(enumerate_applications=lambda: [SimpleNamespace(identifier=args.package,pid=123,name="app")],
                                 enumerate_processes=lambda: [SimpleNamespace(pid=123,name="app")], attach=lambda *_: session)
        class Cancellable:
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def cancel(self): pass
        frida = SimpleNamespace(__version__=probe.loader.VERSION, Cancellable=Cancellable,
            get_device_manager=lambda: SimpleNamespace(add_remote_device=lambda *_,**__: device))
        def validate(*_):
            if state["applied"] and refuse_after_apply:
                raise RuntimeError("Known protection module loaded; stop")
            return "123"
        with mock.patch.dict(sys.modules, {"frida": frida}), \
             mock.patch.dict(probe.os.environ, {"MODAVD_FRIDA_TOKEN":"a"*64,"MODAVD_FRIDA_CANCEL":str(sentinel)}), \
             mock.patch.object(probe, "cancellation_path", return_value=sentinel), \
             mock.patch.object(probe, "payload", return_value=b"native"), \
             mock.patch.object(probe.loader, "device_config", return_value=("adb",20050,"emulator-20080","mas_8")), \
             mock.patch.object(probe.loader, "adb_for", return_value=lambda *_:"package:/data/app/test/base.apk"), \
             mock.patch.object(probe, "validate", side_effect=validate), \
             mock.patch.object(probe.time, "sleep"), mock.patch("builtins.print"):
            if refuse_after_apply:
                with self.assertRaisesRegex(RuntimeError, "Dwell guard refused"):
                    probe.run(args)
            else:
                probe.run(args)
        return state

    def test_cancellation_during_apply_restores_once(self):
        with tempfile.TemporaryDirectory() as d:
            state = self.session_fixture(Path(d).resolve(), cancel_during_apply=True)
        self.assertEqual(state, {"applied": True, "restore": 1})

    def test_protection_after_apply_stops_without_second_native_call(self):
        with tempfile.TemporaryDirectory() as d:
            state = self.session_fixture(Path(d).resolve(), refuse_after_apply=True)
        self.assertEqual(state, {"applied": True, "restore": 0})

    def test_receipts_original_or_newer(self):
        applied={"code":0,"before":-1,"after":240}
        probe.checked_restore({"code":0,"after":-1,"disposed":True},applied)
        probe.checked_restore({"code":2,"before":120,"after":120,"disposed":True},applied)
        for bad in [{"code":0,"after":60,"disposed":True},{"code":2,"before":120,"after":240,"disposed":True},
                    {"code":2,"before":240,"after":240,"disposed":True},{"code":1,"disposed":True},
                    {"code":0,"after":-1,"disposed":False}]:
            with self.assertRaises(RuntimeError):
                probe.checked_restore(bad,applied)
        probe.checked_restore({"code":1,"disposed":True},{"code":1,"before":240,"after":240})


if __name__ == "__main__":
    unittest.main()
