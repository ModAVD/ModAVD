"""Compile the patched active queues against mock descriptors and real Windows memory."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def part(source, first, stop):
    start = source.index(first)
    return source[start:source.index(stop, start)]


def extract(source, work):
    balloon = (source / "hw/virtio/virtio-balloon.c").read_text(encoding="utf-8")
    ram = (source / "include/system/ramblock.h").read_text(encoding="utf-8")
    win32 = (source / "util/oslib-win32.c").read_text(encoding="utf-8")
    begin = "bool qemu_win32_trim_reported_pages("
    prefix = ""
    if "static bool win32_trim_committed(" in win32:
        begin = "static bool win32_trim_committed("
        prefix = "#define GROW 1\n" + part(win32, "#define LAZY_UNIT ", "static bool lazy_commit(")
    backend = prefix + part(win32, begin, "#ifndef _POSIX_THREAD_SAFE_FUNCTIONS")
    helpers = (
        part(ram, "static inline bool offset_in_ramblock(", "/* memory API */")
        + part(balloon, "static bool virtio_balloon_inhibited(", "#ifndef _WIN32")
        + part(balloon, "static bool balloon_win32_private_ram(", "static void balloon_win32_trim(")
        + part(balloon, "static void virtio_balloon_handle_output(",
               "static void virtio_balloon_receive_stats(")
    )
    (work / "backend.inc").write_text(backend, encoding="utf-8")
    (work / "active.inc").write_text(helpers, encoding="utf-8")
    shutil.copyfile(Path(__file__).with_name("test_active.c"), work / "test_active.c")


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python test_active.py <patched QEMU directory>")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        extract(Path(sys.argv[1]), work)
        subprocess.run(
            ["cl", "/nologo", "/std:c17", "/W3", "/O2", "test_active.c"],
            cwd=work, check=True, timeout=60,
        )
        subprocess.run([work / "test_active.exe"], cwd=work, check=True, timeout=30)


if __name__ == "__main__":
    main()
