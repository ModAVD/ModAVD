"""Test the actual Swift viewport math without a guest, display or gRPC SDK."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


HERE = Path(__file__).resolve().parent
DISPLAY = HERE.parents[1] / "ports" / "macos" / "next-display"


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires macOS CLT")
class NextDisplayTests(unittest.TestCase):
    def test_projection(self):
        with tempfile.TemporaryDirectory() as work:
            executable = Path(work) / "projection"
            subprocess.run(
                [
                    "xcrun", "--sdk", "macosx", "swiftc", "-swift-version", "5",
                    "-module-cache-path", str(Path(work) / "modules"),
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
