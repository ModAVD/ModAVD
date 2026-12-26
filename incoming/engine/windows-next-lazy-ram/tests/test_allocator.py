"""Run from an x64 Native Tools prompt with a patched QEMU checkout as argument."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python test_allocator.py <patched QEMU directory>")
    source = (Path(sys.argv[1]) / "util/oslib-win32.c").read_text(encoding="utf-8")
    begin = source.index("static int get_allocation_granularity(")
    end = source.index("void *qemu_anon_ram_alloc(", begin)
    trim = source.index("static bool win32_trim_committed(", end)
    stop = source.index("#ifndef _POSIX_THREAD_SAFE_FUNCTIONS", trim)
    allocator = source[begin:end] + "\n" + source[trim:stop]
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        (work / "allocator.inc").write_text(allocator, encoding="utf-8")
        shutil.copyfile(Path(__file__).with_name("allocator.c"), work / "allocator.c")
        subprocess.run(
            ["cl", "/nologo", "/std:c17", "/W3", "/O2", "allocator.c"],
            cwd=work, check=True, timeout=60,
        )
        subprocess.run([work / "allocator.exe"], cwd=work, check=True, timeout=30)


if __name__ == "__main__":
    main()
