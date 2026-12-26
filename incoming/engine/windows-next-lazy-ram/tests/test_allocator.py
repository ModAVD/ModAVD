"""Run from an x64 Native Tools prompt with a patched QEMU checkout as argument."""

from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    source = (Path(sys.argv[1]) / "util/oslib-win32.c").read_text(encoding="utf-8")
    begin = source.index("static int get_allocation_granularity(")
    end = source.index("void *qemu_anon_ram_alloc(", begin)
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        (work / "allocator.inc").write_text(source[begin:end], encoding="utf-8")
        test = Path(__file__).resolve().with_name("allocator.c")
        subprocess.run(
            ["cl", "/nologo", "/std:c17", "/W3", "/O2", "/I.", str(test)],
            cwd=work, check=True, timeout=60,
        )
        subprocess.run([work / "allocator.exe"], cwd=work, check=True, timeout=30)


if __name__ == "__main__":
    main()
