"""Run against a built Windows x86_64 Release QEMU from an x64 VS developer prompt."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--compiler", type=Path, required=True, help="The build's clang-cl.exe")
    args = parser.parse_args()
    build = args.build.resolve()
    compiler = args.compiler.absolute()
    source = Path(__file__).with_name("skin-test.cpp").resolve()

    # CMake's include paths include generated files as well as AOSP checkouts.
    ninja = (build / "build.ninja").read_text(encoding="utf-8")
    target = re.search(r"(?ms)^build [^\n]*/aemu-ui-common\.dir/[^\n]*/generic-event\.cpp\.obj:.*?\n\n", ninja)
    if not target:
        parser.error("This Ninja build lacks the Windows aemu-ui-common object target")
    options = dict(re.findall(r"(?m)^  (DEFINES|INCLUDES|FLAGS) = (.*)$", target[0]))
    libraries = (
        "aemu-ui-common", "android-emu-agents", "android-emu-utils", "android-emu-base",
        "android-emu-base-logging", "android-emu-files", "android-emu-base-memory",
        "abseil_dll", "logging-base", "emugl_common", "gfxstream_common_base", "gfxstream_common_logging",
    )
    with tempfile.TemporaryDirectory() as temporary:
        directory = Path(temporary)
        compile_rsp = directory / "compile.rsp"
        compile_rsp.write_text(" ".join(options[key] for key in ("DEFINES", "FLAGS", "INCLUDES")) +
                               f' /c /Fo"skin-test.obj" "{source.as_posix()}"', encoding="utf-8")
        subprocess.run([compiler, f"@{compile_rsp}"], cwd=directory, check=True)
        binary = directory / "skin-test.exe"
        subprocess.run([compiler.with_name("lld-link.exe"), f"/out:{binary}", "/subsystem:console",
                        "/nodefaultlib:libcmt", directory / "skin-test.obj",
                        *(build / "archives" / (lib + ".lib") for lib in libraries),
                        "user32.lib", "ws2_32.lib", "advapi32.lib", "shell32.lib"], check=True)
        env = os.environ.copy()
        env["PATH"] = os.pathsep.join((str(build), str(build / "lib64"), env["PATH"]))
        subprocess.run([binary], env=env, check=True)


if __name__ == "__main__":
    main()
