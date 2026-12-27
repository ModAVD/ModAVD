"""Check the native window without a guest, graphical session or gRPC SDK."""

import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


HERE = Path(__file__).resolve().parent
DISPLAY = HERE.parents[1] / "ports" / "macos" / "next-display"
CONTRACT = HERE.parent / "contracts" / "window" / "v1"
sys.path.insert(0, str(DISPLAY.parent))
from manager import component


MANIFEST = json.loads((CONTRACT / "manifest.json").read_bytes())
CONTROL = json.loads((CONTRACT / "control.json").read_bytes())


class WindowManifestTests(unittest.TestCase):
    def test_pins(self):
        manifest = MANIFEST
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
        for key in ("proto_sha256", "descriptor_sha256"):
            self.assertRegex(manifest[key], r"^[a-f0-9]{64}$")
        if proto := os.getenv("ND_PROTO"):
            self.assertEqual(hashlib.sha256(Path(proto).read_bytes()).hexdigest(), manifest["proto_sha256"])

    def test_signing_roles(self):
        cli, display = CONTROL["cli_identifier"], CONTROL["display_identifier"]
        self.assertEqual(component.IDENTIFIERS[component.CLI], cli)
        self.assertEqual(len(set(component.IDENTIFIERS.values())), len(component.IDENTIFIERS))
        self.assertNotIn(display, component.IDENTIFIERS.values())
        docs = (CONTRACT / "README.md").read_text(encoding="utf-8")
        for role in (cli, display):
            self.assertIn(role, docs)

    def test_engine_profile(self):
        packages = json.loads((DISPLAY.parent / "next-headless.json").read_bytes())
        preview, = [p for p in packages if p["package"] == "emulators;" + MANIFEST["engine_build"]]
        self.assertEqual(preview["revision"], CONTROL["engine_version"])

    @unittest.skipUnless(os.getenv("ND_DISPLAY_APP"), "requires a built display bundle")
    def test_built_display(self):
        app = Path(os.environ["ND_DISPLAY_APP"]).resolve(strict=True)
        info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
        self.assertEqual(info["CFBundleIdentifier"], CONTROL["display_identifier"])
        subprocess.run(["codesign", "--verify", "--strict", app], check=True, capture_output=True)
        signed = subprocess.run(["codesign", "-dv", app], text=True, check=True, capture_output=True)
        roles = [line.removeprefix("Identifier=") for line in signed.stderr.splitlines()
                 if line.startswith("Identifier=")]
        self.assertEqual(roles, [info["CFBundleIdentifier"]])

    @unittest.skipUnless(os.getenv("ND_MANAGER_SOURCE"), "requires a paired Manager checkout")
    def test_manager_profile(self):
        # Read data only. The paired repository tests its own compiled constants.
        source = Path(os.environ["ND_MANAGER_SOURCE"])
        profile = json.loads((source / "internal/displayproto/testdata/window-v1.json").read_bytes())
        self.assertEqual(profile, {**CONTROL, "engine_build": MANIFEST["engine_build"],
                                   "window_protocol": MANIFEST["window_protocol"]})
        guides = [source / "docs" / lang / "macos.md" for lang in ("zh", "en")]
        if not any(path.exists() for path in guides):
            # Earlier v1 releases documented both roles in internal/engine.
            guides = [source / "internal/engine" / name for name in ("README.md", "README.en.md")]
        for path in guides:
            guide = path.read_text(encoding="utf-8")
            for role in ("cli_identifier", "display_identifier"):
                self.assertIn(CONTROL[role], guide, str(path))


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
            f'-DND_INPUT_LOCK_PREFIX="{CONTROL["input_lock_prefix"]}"',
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
                    DISPLAY / "ListenerArguments.swift",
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
