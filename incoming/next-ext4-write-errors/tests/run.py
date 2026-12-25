# Copyright 2026 jinghero
"""从 VS x64 开发者终端用 clang-cl 构建 Goldfish 的真实 ext4 和 sparse 库。"""
import argparse
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser()
parser.add_argument("goldfish", type=Path, help="已打补丁的 Goldfish 根目录")
parser.add_argument("compat", type=Path, help="aemu/windows/includes 目录")
parser.add_argument("zlib", type=Path, help="含 zlib.h 与 zconf.h 的目录")
parser.add_argument("libs", type=Path, nargs="+", help="compat.lib 和 z.lib")
args = parser.parse_args()
third = args.goldfish.resolve() / "third_party"
ext4, sparse, mman = (third / d for d in ("ext4_utils", "sparse", "windows/mman"))
includes = [args.compat, args.compat / "dirent", args.zlib, ext4, ext4 / "src",
            ext4 / "include", sparse / "include", sparse / "src", mman / "include"]
sources = [ext4 / (n + ".c") for n in "allocate contents crc16 ext4_sb ext4_utils extent "
           "fs_config indirect sha1 uuid wipe".split()]
sources += [sparse / "src" / (n + ".c") for n in "backed_block sparse sparse_crc32 sparse_err sparse_read".split()]
sources += [mman / "mman.c", Path(__file__).resolve().with_name("probe.c")]

with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    # 仅在两个编译单元中替换系统调用，保留构建、写块、收尾和错误传递的原代码。
    (work / "writer.c").write_text("""
#include <windows.h>
#include <io.h>
#include <unistd.h>
long long probe_seek(int, long long, int);
#undef lseek64
#define lseek64 probe_seek
int probe_write(int, const void*, unsigned);
BOOL probe_end(HANDLE);
BOOL probe_position(HANDLE, LARGE_INTEGER, PLARGE_INTEGER, DWORD);
#define SetFilePointerEx probe_position
#define write probe_write
#define SetEndOfFile probe_end
#include "output_file.c"
""")
    (work / "maker.c").write_text("""
#include <io.h>
int probe_close(int);
#define close probe_close
#include "make_ext4fs.c"
""")
    subprocess.run(["clang-cl", "/nologo", "/MD", "/O1", "-Wno-macro-redefined",
                    "-DAEMU_WIN_COMPAT", "-DWIN32_LEAN_AND_MEAN", "-D_CRT_SECURE_NO_WARNINGS",
                    "-D_CRT_NONSTDC_NO_WARNINGS", "-D_FILE_OFFSET_BITS=64", "-D_WIN32_WINNT=0x0A00",
                    *(f"/I{p.resolve()}" for p in includes), *sources, "writer.c", "maker.c",
                    *(lib.resolve() for lib in args.libs), "Rpcrt4.lib", "Ws2_32.lib",
                    "/Feprobe.exe", "/link", "/entry:mainCRTStartup"], cwd=work, check=True)
    subprocess.run([work / "probe.exe"], cwd=work, check=True, timeout=60)
    if list(work.glob("probe-867.img*")):
        raise RuntimeError("测试留下残缺文件")
