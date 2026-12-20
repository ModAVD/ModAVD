"""Run on Linux with cc, zlib headers and e2fsprogs. Pass the patched goldfish tree."""

from pathlib import Path
import struct
import subprocess
import sys
import tempfile


DRIVER = r"""
#include <stdlib.h>
#include "make_ext4fs.h"
int main(int argc, char **argv) {
    if (argc != 4 && argc != 5) return 2;
    return make_ext4fs_from_dir(argv[1], argc == 5 ? argv[4] : NULL,
                                atoll(argv[2]) << 30, argv[3], -1);
}
"""


def compile_formatter(tree, work):
    ext = tree / "third_party/ext4_utils"
    sparse = tree / "third_party/sparse"
    sources = "allocate contents crc16 ext4_sb ext4_utils extent fs_config indirect make_ext4fs sha1 uuid wipe"
    libs = "backed_block output_file sparse sparse_crc32 sparse_err sparse_read"
    driver = work / "driver.c"
    driver.write_text(DRIVER, encoding="ascii")
    program = work / "format"
    subprocess.run([
        "cc", "-O2", "-D_FILE_OFFSET_BITS=64", "-I", ext / "src", "-I", ext / "include",
        "-I", sparse / "include", *(ext / (s + ".c") for s in sources.split()),
        *(sparse / "src" / (s + ".c") for s in libs.split()), driver, "-lz", "-o", program,
    ], check=True)
    return program


def check(program, work, gb, mount="data", populated=False):
    # Work on a new sparse file in a private temporary directory for each case.
    image = work / f"{mount}-{gb}-{populated}.img"
    args = [program, image, str(gb), mount]
    if populated:
        src = work / "seed"
        src.mkdir()
        (src / "test").write_bytes(b"test")
        args.append(src)
    subprocess.run(args, check=True)
    with image.open("rb") as f:
        f.seek(1024)
        sb = f.read(1024)
    count, blocks = struct.unpack_from("<II", sb)
    per_group, = struct.unpack_from("<I", sb, 40)
    groups = gb * 8
    budget = gb * 65536
    if mount == "data" and not populated:
        budget = min(budget, 1 << 20)
    expected = (budget + groups * 16 - 1) // (groups * 16) * 16
    if image.stat().st_size != gb << 30 or blocks != gb << 18:
        raise ValueError(f"{image.name}: wrong disk size")
    if per_group != expected or count != groups * expected:
        raise ValueError(f"{image.name}: {count} inodes, {per_group} per group")
    subprocess.run(["e2fsck", "-fn", image], check=True)
    if gb == 64 and mount == "data" and not populated:
        with image.open("r+b") as f:
            f.truncate(256 << 30)
        subprocess.run(["resize2fs", image], check=True)
        subprocess.run(["e2fsck", "-fn", image], check=True)
        with image.open("rb") as f:
            f.seek(1028)
            if struct.unpack("<I", f.read(4))[0] != 256 << 18:
                raise ValueError("resize did not reach 256 GiB")
    image.unlink()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        program = compile_formatter(Path(sys.argv[1]).resolve(), work)
        for size in (8, 16, 17, 32, 33, 64, 128, 255, 256, 512):
            check(program, work, size)
        check(program, work, 32, "cache")
        check(program, work, 32, populated=True)
