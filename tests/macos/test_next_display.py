"""Check the native window without a guest, graphical session or gRPC SDK."""

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


HERE = Path(__file__).resolve().parent
DISPLAY = HERE.parents[1] / "ports" / "macos" / "next-display"


CONTRACT = HERE.parent / "contracts" / "window" / "v1"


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
