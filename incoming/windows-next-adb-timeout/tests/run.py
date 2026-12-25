# Copyright 2026 jinghero
"""用 VS x64 开发者终端和已构建 fishtank 的 Ninja 目录运行。"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

cli = argparse.ArgumentParser()
cli.add_argument("qemu", type=Path, help="已打补丁的窗口源码目录")
cli.add_argument("objs", type=Path, help="含 build.ninja 的窗口构建目录")
cli.add_argument("--before", action="store_true", help="在未修复的源码上复现")
args = cli.parse_args()
objs = args.objs.resolve()
src = args.qemu.resolve()
graph = (objs / "build.ninja").read_text(encoding="utf-8")


def flags(target, key):
    block = re.search(r"^build [^\n:]*" + re.escape(target) + r":.*?\n\n", graph, re.M | re.S)
    line = re.search(r"^  " + key + " = (.*)$", block[0], re.M)
    return line[1].replace("$:", ":").replace("$ ", " ")


with tempfile.TemporaryDirectory(prefix="adb wait ") as tmp:
    work = Path(tmp)
    exe = work / "fake client.exe"
    system = "android/base/system/System.cpp"
    units = [src / "android/android-emu-base" / system,
             src / "android/emu/adb/interface/src/android/emulation/control/adb/AdbInterface.cpp",
             Path(__file__).resolve().with_name("probe.cpp")]
    for unit in units:
        target = ("AdbInterface.cpp" if unit.name == "AdbInterface.cpp" else system) + ".obj"
        opts = [flags(target, key) for key in ("DEFINES", "INCLUDES", "FLAGS")]
        if args.before:
            opts.append("-DBEFORE_FIX")
        (work / "compile.rsp").write_text("\n".join(opts), encoding="utf-8")
        subprocess.run(["clang-cl", "/nologo", "/c", f"/I{src / 'android/emu/base/include'}",
                        "@compile.rsp", unit], cwd=work, check=True)
    (work / "link.rsp").write_text(flags("fishtank.exe", "LINK_LIBRARIES"), encoding="utf-8")
    subprocess.run(["lld-link", "/subsystem:console", "/NODEFAULTLIB:LIBCMT",
                    f"/OUT:{exe}", work / "probe.obj", work / "System.obj",
                    f"@{work / 'link.rsp'}"], cwd=objs, check=True)
    env = dict(os.environ, PATH=f"{objs};{os.environ['PATH']}")
    subprocess.run([exe], cwd=work, env=env, check=True, timeout=30)
    (work / "client.pid").unlink()
    (work / "connected").unlink()
    subprocess.run([exe, "exit"], cwd=work, env=env, check=True, timeout=10)
    (work / "connected").touch()
    time.sleep(0.5)
    if (work / "late").exists():
        raise RuntimeError("窗口退出后旋转命令仍能执行")
    print("PASS: window exit before client timeout")
