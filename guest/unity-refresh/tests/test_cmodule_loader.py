"""Offline profile guards. Never access an emulator."""
import importlib.util
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock

HERE=Path(__file__).parents[1]
sys.path.insert(0,str(HERE))
spec=importlib.util.spec_from_file_location("cmodule_loader",HERE/"loader-cmodule.py")
controller=importlib.util.module_from_spec(spec)
spec.loader.exec_module(controller)
FP={"package":"com.example.game","abi":"x86_64","apk":"a"*64,"unity":"b"*64,"il2cpp":"c"*64,"policy":"d"*64}


class Tests(unittest.TestCase):
    def setUp(self):
        self.pref=mock.patch.object(controller,"preference_enabled",return_value=True)
        self.pref.start()
        self.addCleanup(self.pref.stop)
        for patch in (mock.patch.object(controller.loader,"check_avd"),
                      mock.patch.object(controller.loader,"select_target",side_effect=lambda fps,_:fps)):
            patch.start()
            self.addCleanup(patch.stop)
    def test_exact_fingerprint(self):
        entries=[{"fingerprint":FP,"rates":[60]}]
        self.assertEqual(controller.profile_match(entries,FP),[60])
        for key in FP:
            self.assertFalse(controller.profile_match(entries,{**FP,key:"changed"}))
        self.assertFalse(controller.profile_match(entries+entries,FP))
        self.assertFalse(controller.profile_match([{"fingerprint":FP,"rates":[120]}],FP))

    def test_local_profile_replaces_old_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"profiles.json"
            controller.save_profile(p,FP,[30,60])
            self.assertEqual(controller.profile_match(controller.load_profiles(p),FP),[30,60])
            changed={**FP,"apk":"d"*64}
            controller.save_profile(p,changed,[60])
            self.assertFalse(controller.profile_match(controller.load_profiles(p),FP))
            self.assertEqual(controller.profile_match(controller.load_profiles(p),changed),[60])

    def test_unknown_or_disabled_no_attachment(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            args=SimpleNamespace(root=d,instance=8,package=FP["package"],fps=240,disabled=False,
                                 status=False,self_test=False,on_launch=False)
            with mock.patch.object(controller.loader,"device_config",return_value=("adb",20050,"emulator-20080","mas_8")),\
                 mock.patch.object(controller.loader,"adb_for") as adb, mock.patch.object(controller.loader,"Transport") as transport:
                result={}
                controller.run(args,result)
                self.assertEqual(result["state"],"skipped")
                args.disabled=True
                controller.run(args,result)
                self.assertEqual(result["state"],"skipped")
                adb.assert_not_called();transport.assert_not_called()

    def test_profile_saved_only_after_observation_and_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp); (d/"avd"/"mas_8.avd").mkdir(parents=True)
            args=SimpleNamespace(root=d,instance=8,package=FP["package"],fps=240,disabled=False,
                                 status=False,self_test=True,on_launch=False)
            def observed(*a):
                a[-1].update(observed=1,modified=1,requests=[60])
            t=mock.Mock()
            with mock.patch.object(controller.loader,"device_config",return_value=("adb",20050,"emulator-20080","mas_8")),\
                 mock.patch.object(controller.loader,"adb_for"),mock.patch.object(controller,"fingerprint",return_value=(FP,"123","/data/app/test/base.apk")),\
                 mock.patch.object(controller.loader,"Transport",return_value=t),mock.patch.object(controller,"observe",side_effect=observed):
                result={}
                controller.run(args,result)
                self.assertEqual(result["state"],"observed")
                self.assertTrue(result["cleaned"])
                t.close.assert_called_once()
            self.assertEqual(controller.profile_match(controller.load_profiles(d/"avd"/"mas_8.avd"/"unity-refresh-profiles.json"),FP),[60])

    def test_normal_manager_launch_consumes_exact_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);(d/"avd"/"mas_8.avd").mkdir(parents=True)
            controller.save_profile(d/"avd"/"mas_8.avd"/"unity-refresh-profiles.json",FP,[60])
            args=SimpleNamespace(root=d,instance=8,package=FP["package"],fps=240,disabled=False,
                                 status=False,self_test=False,on_launch=True,expected_boot_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
            with mock.patch.object(controller.loader,"device_config",return_value=("adb",20050,"emulator-20080","mas_8")),\
                 mock.patch.object(controller.loader,"adb_for"),mock.patch.object(controller,"wait_launch_ready",return_value=True) as ready,\
                 mock.patch.object(controller,"fingerprint",return_value=(FP,"123","/data/app/test/base.apk")),\
                 mock.patch.object(controller.loader,"Transport"),mock.patch.object(controller,"observe") as observe:
                result={}
                controller.run(args,result)
                ready.assert_called_once()
                observe.assert_called_once()
                self.assertEqual(observe.call_args.args[-2],[60])
                self.assertEqual(result["state"],"unsupported")  # no natural call, no fake success

    def test_no_natural_call_unsupported_no_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);(d/"avd"/"mas_8.avd").mkdir(parents=True)
            args=SimpleNamespace(root=d,instance=8,package=FP["package"],fps=240,disabled=False,status=False,self_test=True,on_launch=False)
            with mock.patch.object(controller.loader,"device_config",return_value=("adb",20050,"emulator-20080","mas_8")),\
                 mock.patch.object(controller.loader,"adb_for"),mock.patch.object(controller,"fingerprint",return_value=(FP,"123","/data/app/test/base.apk")),\
                 mock.patch.object(controller.loader,"Transport"),mock.patch.object(controller,"observe"):
                result={}
                controller.run(args,result)
                self.assertEqual(result["state"],"unsupported")
            self.assertFalse((d/"avd"/"mas_8.avd"/"unity-refresh-profiles.json").exists())


if __name__=="__main__":unittest.main()
