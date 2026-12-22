"""Version-preparation interface fixture for older, pinned Manager commits in the native PR smoke only."""

import argparse
from pathlib import Path
import re


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--version", choices=("1.0.0",), required=True)
    args = parser.parse_args()
    file = args.source / "internal/buildinfo/buildinfo.go"
    old = file.read_bytes()
    pattern = rb'(?m)^var Version = "[0-9]+\.[0-9]+\.[0-9]+"(?=\r?$)'
    result, count = re.subn(pattern, b'var Version = "1.0.0"', old)
    if count != 1 or len(re.findall(rb"(?m)^\s*var\s+Version\b", old)) != 1:
        parser.error("fixture expected exactly one Version declaration")
    file.write_bytes(result)
