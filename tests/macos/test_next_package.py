"""Portable checks for the Next-only build and update boundaries."""

from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ports/macos"))
import next_build as build
import next_engine as engine
import next_package as package
import package as pkg
from manager import component
import release


class TemporaryRoot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def write(self, name, data=b"fixture"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(0o600)
        return path


class EngineTests(TemporaryRoot):
    def test_pinned_darwin_projects(self):
        projects = build.projects()
        self.assertEqual(projects[build.GOLD][1], engine.GOLDFISH)
        self.assertEqual(projects[build.GFX][1], "5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942")
        self.assertTrue(build.DARWIN.keys() <= projects.keys())
        self.assertFalse(any("windows-x86" in p for p in projects))
        self.assertEqual(pkg.digest(build.GFX_PATCH), "5f12e1a43246b308531fb770444697fecf37b6e06f1b9f3979acb77224c4dd0d")

    def test_manifest_rejects_duplicate_or_escaping_paths(self):
        xml = self.root / "manifest.xml"
        with patch.object(build, "MANIFEST", xml):
            for path in ("../external", "/tmp", "repo"):
                entry = f'<extend-project path="{path}" name="a" revision="{"a" * 40}"/>'
                xml.write_text("<manifest>" + entry * 2 + "</manifest>")
                with self.subTest(path=path), self.assertRaisesRegex(RuntimeError, "manifest"):
                    build.projects()

    def test_overlay_only_replaces_selected_leaf(self):
        original = self.write("src/resources/file")
        other = self.write("src/resources/other")
        replacement = self.write("fixture", b"replacement")
        target = self.root / "overlay"
        args = (self.root / "src", target, "resources/file", replacement)
        build.overlay(*args)
        build.overlay(*args)
        self.assertTrue((target / "resources/file").samefile(replacement))
        self.assertTrue((target / "resources/other").samefile(other))
        self.assertEqual(original.read_bytes(), b"fixture")
        (target / "resources/other").unlink()
        (target / "resources/other").symlink_to(replacement)
        with self.assertRaisesRegex(RuntimeError, "overlay link"):
            build.overlay(*args)

    def test_only_regular_files_inside_emulator(self):
        archive = self.root / "sdk.zip"
        target = self.root / "stage"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("other/user.img", b"unrelated")
            z.writestr("emulator/bin/tool", b"program")
        engine.unpack(archive, target)
        self.assertEqual((target / "bin/tool").read_bytes(), b"program")
        self.assertFalse((target / "other").exists())
        for name, mode in (("../outside", stat.S_IFREG), ("/absolute", stat.S_IFREG),
                           ("symlink", stat.S_IFLNK), ("pipe", stat.S_IFIFO)):
            with zipfile.ZipFile(archive, "w") as z:
                item = zipfile.ZipInfo("emulator/" + name)
                item.external_attr = (mode | 0o755) << 16
                z.writestr(item, b"bad")
            with self.subTest(name=name), self.assertRaises((RuntimeError, ValueError)):
                engine.unpack(archive, target)
        self.assertFalse((self.root / "outside").exists())

    def test_marker_requires_real_patched_programs_and_exact_build(self):
        for name in engine.PROGRAM:
            self.write(name, b"ANDROID_EMU_SHARE_VID " + engine.BUILD.encode())
        self.write("source.properties", (f"Pkg.Path=modavd;engine-next\nPkg.Revision={engine.REVISION}\n"
                                         f"ModAVD.Build={engine.BUILD}\nPkg.BuildId=1.2.3\n").encode())
        pkg.write_json(self.root / engine.MARKER, engine.marker(self.root, "1.2.3"))
        for method in ("verify_hypervisor", "arm64_executable", "verify_signatures"):
            self.enterContext(patch.object(pkg, method))
        engine.verify(self.root, "1.2.3")
        with self.assertRaisesRegex(RuntimeError, "stamp"):
            engine.verify(self.root, "1.2.4")
        self.write(engine.QEMU, b"substituted")
        with self.assertRaisesRegex(RuntimeError, "stamp"):
            engine.verify(self.root, "1.2.3")
        (self.root / "link").symlink_to(engine.QEMU)
        with self.assertRaisesRegex(RuntimeError, "links"):
            engine.verify(self.root, "1.2.3")


class NextPackageTests(TemporaryRoot):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(pkg, "signature_xattrs", return_value={}))
        self.enterContext(patch.object(package, "verify_role"))
        self.enterContext(patch.object(engine, "verify"))
        self.meta = package.identity("1.2.3", "1.2.2")
        self.manager = dict(schema=3, revision="1" * 40, tree="a" * 40, platform=pkg.PLATFORM,
                            upstream=pkg.manager_module().UPSTREAM, checks="test-and-vet",
                            version=self.meta["version"], build=self.meta["build"])
        owner = "4" * 32
        pkg.write_json(self.root / pkg.MARKER, dict(schema=1, tool=package.TOOL, owner=owner))
        pkg.write_json(self.root / "modavd-manifest.json", {"schema": 1, **self.meta})
        self.write("README.zh-CN.txt")
        self.write(package.ENGINE + "/emulator")
        self.write(package.DISPLAY + "/Contents/MacOS/NextDisplay")
        self.write(package.EXTRAS, b"modavd-next-v1")
        self.write(package.REGISTER, Path(package.__file__).with_name("next_display.py").read_bytes())
        pkg.write_json(self.root / "provenance/manager.json", self.manager)
        hashes = {component.RECEIPT: pkg.digest(self.root / "provenance/manager.json")}
        for name in component.FILES - {component.RECEIPT, component.CHECKSUMS}:
            dst = "licenses/Manager-" + name if name in ("LICENSE", "NOTICE") else name
            hashes[name] = pkg.digest(self.write(dst))
        pkg.write_json(self.root / "provenance/manager-files.json", hashes)
        for name in ("ModAVD-LICENSE", "Extras-LICENSE", "Extras-COPYING"):
            self.write("licenses/" + name)
        self.index = dict(schema=pkg.INVENTORY_SCHEMA, owner=owner, manager=self.manager, **self.meta)
        self.seal()

    def seal(self):
        self.index["files"] = pkg.inventory(self.root, program_dirs=package.UNITS)
        pkg.write_json(self.root / pkg.MANIFEST, self.index)

    def test_only_next_units_in_update(self):
        for name in ("runtime/next/home/.emulator_console_auth_token", "avd/user.img", "sdk/emulator/sdk",
                     "sdk/platform-tools/adb", "components/local", "mas-avd.json"):
            self.write(name, b"outside the package")
        self.assertEqual(package.verify(self.root), self.index)
        units, files = release.collect(self.root, next_engine=True)
        self.assertEqual(set(units), set(package.UNITS) | set(release.ROOT_FILES))
        self.assertFalse(any(n.startswith(("runtime/", "avd/", "sdk/emulator/", "components/",
                                           "sdk/platform-tools/")) or n == "mas-avd.json" for n in files))
        with self.assertRaises(RuntimeError):
            release.collect(self.root, include_components=True, next_engine=True)

    def test_no_undeclared_files_even_with_regenerated_inventory(self):
        for name in ("tools/other", "ModAVD.app/extra", package.IME, "licenses/private", "provenance/receipt"):
            extra = self.write(name)
            self.seal()
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                package.verify(self.root)
            extra.unlink()

    def test_registration_and_manager_hashes(self):
        for name in (package.REGISTER, component.GUI, "licenses/Manager-NOTICE"):
            old = (self.root / name).read_bytes()
            self.write(name, b"changed")
            self.seal()
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                package.verify(self.root)
            self.write(name, old)

    def test_no_links_and_unsafe_modes(self):
        target = self.root / component.CLI
        target.chmod(0o666)
        self.seal()
        with self.assertRaisesRegex(RuntimeError, "unsafe"):
            package.verify(self.root)
        target.unlink()
        target.symlink_to(Path(component.GUI).name)
        self.seal()
        with self.assertRaisesRegex(RuntimeError, "unsafe"):
            package.verify(self.root)

    def test_no_downgrade_or_mismatched_provenance(self):
        with self.assertRaisesRegex(RuntimeError, "exceed"):
            package.identity("1.2.3", "1.2.4")
        self.manager["version"] = "1.2.4"
        pkg.write_json(self.root / "provenance/manager.json", self.manager)
        self.seal()
        with self.assertRaisesRegex(RuntimeError, "versions"):
            package.verify(self.root)


if __name__ == "__main__":
    unittest.main()
