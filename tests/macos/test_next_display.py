"""Check the native window without a guest, graphical session or gRPC SDK."""

import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


HERE = Path(__file__).resolve().parent
DISPLAY = HERE.parents[1] / "ports" / "macos" / "next-display"
CONTRACT = HERE.parent / "contracts" / "window" / "v1"
CONTROL = json.loads((CONTRACT / "control.json").read_bytes())


class WindowManifestTests(unittest.TestCase):
    def test_pins(self):
        manifest = json.loads((CONTRACT / "manifest.json").read_bytes())
        self.assertEqual(manifest["fixture"], "replay.json")
        data = (CONTRACT / manifest["fixture"]).read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), manifest["fixture_sha256"])
        fixture = json.loads(data)
        for key in ("window_protocol", "engine_build"):
            self.assertEqual(manifest[key], fixture[key])
        self.assertEqual(len(fixture["events"]), 31)
        checks = HERE.parents[1] / "docs" / "macos" / "ModAVD-macOS-Next-Checks.md"
        section = checks.read_text(encoding="utf-8").split("#### B3.2", 1)[1]
        example = section.split("```json", 1)[1].split("```", 1)[0]
        self.assertEqual(json.loads(example), fixture)
        self.assertIn(manifest["proto_sha256"], (DISPLAY / "Offline.cmake").read_text())
        self.assertIn(
            f'verify(controller.pb {manifest["descriptor_sha256"]})',
            (DISPLAY / "VerifyGenerated.cmake").read_text(),
        )

    def test_signing_roles(self):
        # Derive the pins from the packaging inputs, not another copy of
        # the listener's requirements. Never execute a paired checkout.
        packaging = DISPLAY.parent / "manager"
        component = (packaging / "component.py").read_text()
        cli = re.search(r'^CLI_IDENTIFIER = "([^"]+)"$', component, re.M)[1]
        self.assertIn('(CLI, CLI_IDENTIFIER)', component)
        self.assertIn('component.CLI_IDENTIFIER if name == "modavd"', (packaging / "build.py").read_text())
        self.assertEqual(cli, CONTROL["cli_identifier"])
        display = CONTROL["display_identifier"]
        self.assertNotEqual(display, cli)
        template = plistlib.loads((DISPLAY / "Info.plist").read_bytes())["CFBundleIdentifier"]
        self.assertEqual(template, "${display_id}")
        build = (DISPLAY / "CMakeLists.txt").read_text()
        server = (DISPLAY / "LocalEndpoint.cpp").read_text()
        for name, target in (("cli", "manager"), ("display", "display")):
            macro = f"ND_{name.upper()}_ID"
            self.assertIn(f'string(JSON {name}_id GET "${{profile}}" {name}_identifier)', build)
            self.assertIn(f'{macro}="${{{name}_id}}"', build)
            self.assertIn(f'{target} = rule + "\\"" {macro} "\\""', server)
        docs = (CONTRACT / "README.md").read_text()
        for role in (cli, display):
            self.assertIn(role, docs)
        if source := os.getenv("ND_MANAGER_SOURCE"):
            mac = Path(source) / "internal" / "macos"
            client = (mac / "display_darwin.m").read_text()
            self.assertIn(f'requirement(self, manager, @"{cli}")', client)
            self.assertIn(f'displayID = @"{display}"', client)
            for role in ("display", "pin"):
                self.assertIn(f'requirement(self, {role}, displayID)', client)
            for name in ("README.md", "README.en.md"):
                guide = (mac.parent / "engine" / name).read_text()
                for role in (cli, display):
                    self.assertIn(role, guide)

    def test_engine_profile(self):
        manifest = json.loads((CONTRACT / "manifest.json").read_bytes())
        build = manifest["engine_build"]
        packages = json.loads((DISPLAY.parent / "next-headless.json").read_bytes())
        preview, = [p for p in packages if p["package"] == "emulators;" + build]
        bridge = (DISPLAY / "Bridge.cpp").read_text()
        version = preview["revision"]
        self.assertEqual(version, CONTROL["engine_version"])
        self.assertIn('ND_ENGINE_VERSION " (" ND_ENGINE_VERSION "-" ND_ENGINE_BUILD ")"', bridge)
        self.assertNotIn(version, bridge)
        self.assertNotIn(build, bridge)
        if source := os.getenv("ND_MANAGER_SOURCE"):
            src = Path(source) / "internal"
            profile = (src / "root" / "engine_components.go").read_text()
            self.assertRegex(profile, rf'StockPreviewBuild\s*=\s*"{build}"')
            self.assertRegex(profile, rf'StockPreviewVersion\s*=\s*"{re.escape(version)}"')
            self.assertRegex(profile, r'StockPreviewPackage\s*=\s*"emulators;" \+ StockPreviewBuild')
            credential = (src / "adb" / "credential_darwin.go").read_text()
            self.assertIn("root.StockPreviewBuild", credential)
            self.assertNotIn(build, credential)


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires macOS CLT")
class NextDisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Reuse SDK modules within this run without reading the user's cache.
        cache = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.swiftc = ["xcrun", "--sdk", "macosx", "swiftc", "-swift-version", "5",
                      "-target", "arm64-apple-macos13.0", "-module-cache-path", cache.name]

    def build_peer(self, work, source, *extra):
        executable = Path(work) / "peer"
        subprocess.run([
            "xcrun", "clang++", "-std=c++17", "-mmacosx-version-min=13",
            "-Wall", "-Wextra", "-Werror", "-I", DISPLAY,
            f'-DND_CLI_ID="{CONTROL["cli_identifier"]}"',
            f'-DND_DISPLAY_ID="{CONTROL["display_identifier"]}"',
            DISPLAY / "LocalEndpoint.cpp", DISPLAY / "WindowWire.cpp", *extra,
            HERE / "testdata" / source, "-framework", "Security",
            "-framework", "CoreFoundation", "-lbsm", "-o", executable,
        ], check=True)
        subprocess.run(["codesign", "--force", "--sign", "-", "--timestamp=none",
                        executable], check=True, stderr=subprocess.PIPE)
        return executable

    def test_local_control(self):
        with tempfile.TemporaryDirectory() as work:
            executable = self.build_peer(work, "NextDisplayControl.cpp")
            subprocess.run([executable], check=True, timeout=15)

    def test_standalone_session(self):
        with tempfile.TemporaryDirectory() as work:
            self.build_peer(work, "NextDisplayPeer.cpp", DISPLAY / "WindowListener.cpp")
            shutil.copyfile(HERE / "testdata" / "NextDisplaySession.py", Path(work) / "session.py")
            subprocess.run([sys.executable, "-B", "-I", "session.py"], cwd=work,
                           check=True, timeout=45)

    def test_window_contract(self):
        with tempfile.TemporaryDirectory() as work:
            executable = Path(work) / "replay"
            subprocess.run(
                [
                    *self.swiftc,
                    "-import-objc-header", DISPLAY / "FrameRules.h",
                    DISPLAY / "Projection.swift", DISPLAY / "Modifiers.swift", DISPLAY / "FrameWait.swift",
                    HERE / "testdata" / "NextDisplayModifiers.swift",
                    HERE / "testdata" / "NextDisplayReplay.swift",
                    "-o", executable,
                ],
                check=True,
            )
            counts = subprocess.check_output([executable, CONTRACT / "replay.json"], text=True)
            self.assertEqual(list(map(int, counts.split())), [31, 1, 48])

    def test_measurement_windows(self):
        with tempfile.TemporaryDirectory() as work:
            executable = Path(work) / "meter"
            subprocess.run(
                [
                    *self.swiftc,
                    "-D", "ND_TESTING", "-Xcc", "-DND_TESTING",
                    "-import-objc-header", DISPLAY / "Bridge.h", DISPLAY / "Metrics.swift",
                    HERE / "testdata" / "NextDisplayMeter.swift", "-o", executable,
                ],
                check=True,
            )
            subprocess.run([executable], check=True, timeout=10)

    def test_default_and_probe_interfaces(self):
        for testing in (False, True):
            with self.subTest(testing=testing):
                files = sorted(DISPLAY.glob("*.swift"))
                if testing:
                    files.extend([HERE / "NextDisplayLab.swift", HERE / "testdata" / "NextDisplayModifiers.swift"])
                subprocess.run(
                    [
                        *self.swiftc,
                        "-parse-as-library", "-typecheck",
                        "-import-objc-header", DISPLAY / "Bridge.h",
                        *(["-D", "ND_TESTING", "-Xcc", "-DND_TESTING"] if testing else []),
                        *files,
                    ],
                    check=True,
                )

    def test_projection(self):
        with tempfile.TemporaryDirectory() as work:
            executable = Path(work) / "projection"
            subprocess.run(
                [
                    *self.swiftc,
                    str(DISPLAY / "Projection.swift"),
                    str(HERE / "testdata" / "NextDisplayProjection.swift"),
                    "-o", str(executable),
                ],
                check=True,
            )
            counts = subprocess.check_output([executable], text=True).split()
            self.assertEqual(list(map(int, counts)), [13608, 1008, 168])


if __name__ == "__main__":
    unittest.main()
