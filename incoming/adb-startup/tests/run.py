"""Test ADB discovery in a patched QEMU tree without running adb or a daemon."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def section(source, start, end):
    first = source.index(start)
    return source[first:source.index(end, first)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qemu", type=Path)
    parser.add_argument("--cxx", default=os.environ.get("CXX", "cl" if os.name == "nt" else "c++"))
    args = parser.parse_args()
    root = args.qemu / "android/emu/adb/interface"
    header = (root / "include/android/emulation/control/adb/AdbInterface.h").read_text(encoding="utf-8")
    source = (root / "src/android/emulation/control/adb/AdbInterface.cpp").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="adb-test-") as tmp:
        work = Path(tmp)
        (work / "locator.inc").write_text(
            section(header, "class AdbLocator {", "class AdbDaemon {") +
            section(source, "static const int kMinAdbProtocol", "class AdbInterfaceImpl;") +
            section(source, "using AdbEntry =", "class AdbInterfaceImpl final") +
            section(source, "class AdbLocatorImpl :", "std::unique_ptr<AdbInterface> AdbInterface::Builder::build()"),
            encoding="utf-8")
        (work / "discovery.inc").write_text(
            section(source, "void AdbInterfaceImpl::discoverAdbInstalls(",
                    "AdbCommandPtr AdbInterfaceImpl::runAdbCommand("), encoding="utf-8")
        test = Path(__file__).resolve().with_name("discovery_test.cpp")
        binary = work / ("discovery_test.exe" if os.name == "nt" else "discovery_test")
        if Path(args.cxx).stem.lower() in {"cl", "clang-cl"}:
            flags = ["/nologo", "/std:c++17", "/EHsc", "/I.", str(test), "/Fe:" + str(binary)]
        else:
            flags = ["-std=c++17", "-I.", str(test), "-o", str(binary)]
        subprocess.run([args.cxx, *flags], check=True, cwd=work)
        subprocess.run([str(binary)], check=True, cwd=work)


if __name__ == "__main__":
    main()
