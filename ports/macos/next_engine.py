#!/usr/bin/env python3
"""Build and seal a macOS Next program from the pinned AOSP sources."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import package as pkg

GOLDFISH = "e5796de409e8e612fa969f313ceabb4a9ea61d93"
BUILD = "modavd-17124834"
REVISION = "37.1.11"
PATCHES = (1, 2, 3, 4, 6, 7, 29, 13, 30, 31)
QEMU = "bin/qemu-system-aarch64"
PROGRAM = ("source.properties", "emulator", "emulator-check", QEMU)
MARKER = "modavd-engine.json"


def check_build(build):
    if not isinstance(build, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}", build):
        pkg.fail("Expected an engine build number like 0.63.1")
    return build


def marker(engine, build):
    return {"version": check_build(build), "base_commit": GOLDFISH,
            "sha256": {name: pkg.digest(engine / name) for name in PROGRAM}}


def verify(engine, build):
    if engine.is_symlink() or not engine.is_dir() or any(p.is_symlink() for p in pkg.entries(engine)):
        pkg.fail("The Next engine must be a self-contained directory without links")
    for name in PROGRAM[1:]:
        pkg.arm64_executable(engine / name)
    props = pkg.properties(engine / "source.properties")
    if (props.get("Pkg.Path") != "modavd;engine-next" or props.get("Pkg.Revision") != REVISION or
            props.get("ModAVD.Build") != BUILD or props.get("Pkg.BuildId") != check_build(build) or
            not pkg.contains(engine / "emulator", b"ANDROID_EMU_SHARE_VID") or
            not pkg.contains(engine / "emulator", BUILD.encode()) or
            json.loads((engine / MARKER).read_text()) != marker(engine, build)):
        pkg.fail("Unexpected Next engine, build stamp or program digest")
    pkg.verify_hypervisor(engine, (QEMU,))
    pkg.verify_signatures(engine)


def unpack(archive, target):
    """Only copy regular files in emulator/. Never use entitlements from the archive."""
    with zipfile.ZipFile(archive) as source:
        remaining = 2 << 30
        for item in source.infolist():
            if item.is_dir() or not item.filename.startswith("emulator/"):
                continue
            relative = pkg.relative_name(item.filename.removeprefix("emulator/"))
            path = target / relative
            remaining -= item.file_size
            mode = item.external_attr >> 16
            if remaining < 0 or stat.S_IFMT(mode) not in (0, stat.S_IFREG):
                pkg.fail("Unexpected size or file type in Next build")
            path.parent.mkdir(exist_ok=True, parents=True)
            with source.open(item) as src, path.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            path.chmod(0o755 if mode & 0o111 else 0o644)


def stage(archive, output, build):
    """The input must be the local release target, never an SDK downloaded by a user."""
    check_build(build)
    output = output.absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    pkg.space(output.parent, 2 << 30)
    if os.path.lexists(output):
        pkg.fail("Choose a new output directory")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        engine = Path(tmp) / "engine-next"
        unpack(archive, engine)
        props = pkg.properties(engine / "source.properties")
        if (props.get("Pkg.Path") != f"emulators;{BUILD}" or props.get("Pkg.Revision") != REVISION or
                not pkg.contains(engine / "emulator", b"ANDROID_EMU_SHARE_VID") or
                not pkg.contains(engine / "emulator", BUILD.encode())):
            pkg.fail("Expected a patched and stamped local Goldfish release")
        props.update({"Pkg.Path": "modavd;engine-next", "Pkg.BuildId": build,
                      "Pkg.Desc": "ModAVD Next (arm64)", "ModAVD.Build": BUILD})
        (engine / "source.properties").write_text("".join(f"{k}={v}\n" for k, v in props.items()))
        entitlements = Path(tmp) / "hvf.plist"
        entitlements.write_bytes(plistlib.dumps({pkg.HVF: True}))
        for path in pkg.entries(engine):
            if path.is_file() and pkg.macho(path):
                flags = ["--entitlements", entitlements] if path == engine / QEMU else []
                subprocess.run(["/usr/bin/codesign", "-f", "-s", "-", "--timestamp=none", *flags, path],
                               check=True, timeout=60)
        pkg.write_json(engine / MARKER, marker(engine, build))
        verify(engine, build)
        pkg.rename_exclusive(engine, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True, help="Trusted local Bazel release target")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--build", required=True)
    args = parser.parse_args()
    stage(args.archive, args.output, args.build)


if __name__ == "__main__":
    main()
