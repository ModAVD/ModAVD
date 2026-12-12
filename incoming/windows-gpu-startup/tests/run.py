"""Compare the patched Windows GPU probe with D3D9 in an x64 VS developer shell."""
import argparse
from pathlib import Path
from statistics import median
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qemu", type=Path, help="Patched QEMU source tree")
    parser.add_argument("--compiler", default="cl")
    args = parser.parse_args()
    native = args.qemu / "android/emu/feature/src/android/opengl/NativeGpuInfo_windows.cpp"
    source = native.read_text(encoding="utf-8-sig")
    probes = source[source.index("static void recordGpu("):source.index("void getGpuInfoListNative(")]
    with tempfile.TemporaryDirectory(prefix="gpu-test-") as tmp:
        work = Path(tmp)
        (work / "probes.inc").write_text(probes, encoding="utf-8")
        test = Path(__file__).resolve().with_name("gpu_test.cpp")
        exe = work / "gpu_test.exe"
        subprocess.run([args.compiler, "/nologo", "/std:c++17", "/EHsc", "/O2",
                        "/I.", str(test), "/Fe:" + str(exe), "dxgi.lib", "d3d9.lib", "user32.lib"],
                       cwd=work, check=True)
        subprocess.run([str(exe), "test"], cwd=work, check=True)
        samples = {}
        expected = None
        # Fresh process per query, alternating the order of the two probes.
        for mode in ("d3d9", "patched", "patched", "d3d9") * 3:
            line = subprocess.check_output([str(exe), mode], cwd=work)
            path, elapsed, gpu = line.rstrip(b"\r\n").split(b" ", 2)
            if expected is None:
                expected = gpu
            if gpu != expected:
                raise RuntimeError(f"{mode} returned {gpu!r}, expected {expected!r}")
            samples.setdefault(path.decode(), []).append(float(elapsed))
        print("GPU:", expected.decode("utf-8", errors="replace"))
        for path, times in samples.items():
            print(f"{path} probe only: median {median(times):.2f} ms, samples {times}")


if __name__ == "__main__":
    main()
