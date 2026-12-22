#!/usr/bin/env python3
"""Run a disposable native Hypervisor.framework guest on Apple Silicon."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import platform
import plistlib
import subprocess
import sys
import tempfile

TESTS = Path(__file__).resolve().parent
PORT = TESTS.parents[1] / "ports/macos"


def run(*args, timeout=30):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, timeout=timeout).stdout


def probe(parent, assembler):
    supported = run("/usr/sbin/sysctl", "-n", "kern.hv_support").strip()
    if supported != b"1":
        raise RuntimeError("Hypervisor.framework is unavailable on this host")
    with tempfile.TemporaryDirectory(prefix="modavd-hvf-", dir=parent) as tmp:
        binary = Path(tmp) / "hvf-probe"
        entitlements = Path(tmp) / "hvf.plist"
        entitlements.write_bytes(plistlib.dumps({assembler.HVF: True}))
        source = TESTS / "testdata/hvf_guest.c"
        run("/usr/bin/xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=13.0",
            "-Wall", "-Wextra", "-Werror", source, "-framework", "Hypervisor", "-o", binary, timeout=90)
        run("/usr/bin/codesign", "--force", "--sign", "-", "--entitlements", entitlements, binary)
        run("/usr/bin/codesign", "--verify", "--strict", binary)
        assembler.verify_hypervisor_slice(binary, binary.name, "arm64")
        result = json.loads(run(binary, timeout=10))
        if result.get("guest_arch") != "arm64" or result.get("exit") != "hvc" or result.get("x0") != 42:
            raise RuntimeError("Guest result was not confirmed")
        return result


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Run from the Core repository root.\n  python3 -B -I tests/macos/hvf.py")
    parser.add_argument("--work-parent", type=Path, help="Parent of the temporary build directory")
    parser.add_argument("--core", type=Path, help="Also inspect both QEMU signatures in an emulator directory")
    args = parser.parse_args()
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.error("Apple Silicon macOS required")
    # Keep --help and unsupported hosts independent of the packaging toolchain.
    sys.path.insert(0, str(PORT))
    import package as assembler

    result = {"hvf": probe(args.work_parent, assembler), "qemu_checked": []}
    if args.core:
        assembler.verify_hypervisor(args.core)
        for name in assembler.QEMU:
            run("/usr/bin/codesign", "--verify", "--strict", args.core / name)
            result["qemu_checked"].append(Path(name).name)
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
