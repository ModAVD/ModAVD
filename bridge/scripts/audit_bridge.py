# Copyright 2026 qiyinxi
# SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)
"""Fail-closed checks for bridge DSOs built with Android NDK r27c."""

import argparse
import re
import subprocess
from pathlib import Path


LIBS = {"libc.so", "libm.so", "libdl.so", "liblog.so"}
GATE = {"modavd_gate_init", "modavd_gate_segv_first_chance"}
CLASSIC_GATE = GATE | {
    "modavd_gate_detach_unless_target", "modavd_gate_register_host",
    "Java_com_modavd_isabridge_MainActivity_companionRegisterHost",
    "modavd_chain_on_initialize", "modavd_chain_pre_zygote_fork",
}
NEXT_GATE = GATE | {"modavd_gate_select_next"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(readelf, path):
    proc = subprocess.run(
        [str(readelf), "-W", "-h", "-l", "-d", "--dyn-syms", "-r", "-n", str(path)],
        capture_output=True, check=True, encoding="utf-8",
    )
    require(not proc.stderr, proc.stderr)
    return proc.stdout


def audit(report, part, mode):
    shim = part == "nbshim"
    next_build = mode == "next"
    page = 16384 if next_build else 4096
    soname = "libmodavd_bridge.so" if shim else (
        "libmodavd_gate_next.so" if next_build else "libmodavd_gate.so")
    expected = {"NativeBridgeItf"} if shim else (NEXT_GATE if next_build else CLASSIC_GATE)
    for field, pattern in [
        ("Class", "ELF64"), ("Data", ".*little endian"),
        ("Type", "DYN .*"), ("Machine", "Advanced Micro Devices X86-64"),
    ]:
        require(re.findall(rf"(?m)^\s*{field}:\s*({pattern})[ \t]*$", report), f"wrong ELF {field}")
    require(re.search(r"NT_ANDROID_TYPE_IDENT\s+description data: 1e 00 00 00 72 32 37 63 00 ", report),
            "expected Android API 30 and NDK r27c")
    require("STATIC_TLS" not in report and "TEXTREL" not in report, "static TLS or text relocations")
    require("BIND_NOW" in report and "GNU_RELRO" in report, "expected full RELRO")
    require(not re.search(r"\((?:RPATH|RUNPATH)\)", report), "unexpected library search path")
    require(re.findall(r"\(SONAME\).*\[(.*?)\]", report) == [soname], "wrong SONAME")
    needed = re.findall(r"\(NEEDED\).*\[(.*?)\]", report)
    require(len(needed) == len(LIBS) and set(needed) == LIBS, f"unexpected dependencies: {needed}")

    rows = [line.split() for line in report.splitlines() if line.strip()]
    loads = [r for r in rows if r[0] == "LOAD"]
    require(len(loads) == 4, "expected four LOAD segments")
    for i, row in enumerate(loads):
        offset, va, _, filesz, memsz = (int(s, 16) for s in row[1:6])
        align = int(row[-1], 16)
        flags = "".join(row[6:-1])
        require(align >= page and align & (align - 1) == 0 and (va - offset) % align == 0,
                f"misaligned LOAD: {row}")
        # A final RW LOAD consisting solely of .bss has zero file size.
        require(flags == ("R", "RE", "RW", "RW")[i] and 0 <= filesz <= memsz
                and memsz > 0 and (filesz > 0 or i == len(loads) - 1),
                f"unexpected LOAD permissions/size: {row}")
    require([r[6:-1] for r in rows if r[0] == "GNU_STACK"] == [["RW"]], "unexpected stack flags")

    symbols = [r for r in rows if re.fullmatch(r"\d+:", r[0])]
    count = re.search(r"Symbol table '\.dynsym' contains (\d+) entries", report)
    require(count and int(count[1]) == len(symbols), "incomplete dynamic symbol table")
    if next_build:
        imports = {r[7].split("@")[0] for r in symbols if len(r) >= 8 and r[6] == "UND"}
        require({"__system_property_find", "__system_property_read_callback"} <= imports
                and not ({"__system_property_get", "setenv"} & imports), "wrong Next property API")
    exports = []
    for row in symbols:
        require(len(row) >= 7 and row[3] != "TLS", f"unexpected dynamic symbol: {row}")
        if row[6] == "UND":
            continue
        require(len(row) == 8 and row[4:6] == ["GLOBAL", "DEFAULT"] and row[6].isdigit()
                and int(row[1], 16) and int(row[2]) > 0, f"unexpected export: {row}")
        require((row[2:4] == ["168", "OBJECT"]) if shim else row[3] == "FUNC",
                f"wrong export kind/size: {row}")
        exports.append(row[7])
    require(len(exports) == len(expected) and set(exports) == expected, f"unexpected exports: {exports}")

    relocs = re.findall(r"(?m)^[0-9a-f]+\s+[0-9a-f]+\s+(R_X86_64_\w+)", report)
    counts = re.findall(r"(?m)^Relocation section .* contains (\d+) entr", report)
    require(counts and sum(map(int, counts)) == len(relocs), "incomplete relocation table")
    other = [r for r in relocs if r not in {"R_X86_64_RELATIVE", "R_X86_64_GLOB_DAT", "R_X86_64_JUMP_SLOT"}]
    require("R_X86_64_JUMP_SLOT" in relocs, "missing relocation table")
    require(other == ([] if shim else ["R_X86_64_DTPMOD64"]), f"unexpected relocations: {other}")
    tls = [r for r in rows if r[0] == "TLS"]
    if shim:
        require(not tls and "__tls_get_addr" not in report, "shim must have no TLS")
    else:
        require(len(tls) == 1 and [int(tls[0][i], 16) for i in (4, 5, -1)] == [0, 1, 1],
                "expected one byte of dynamic TLS")
        require(len(re.findall(r"R_X86_64_JUMP_SLOT.*__tls_get_addr@LIBC_Q\b", report)) == 1,
                "unexpected TLS resolver")
    return f"{mode} {soname}: LOAD x{len(loads)} >= {page}, {len(exports)} exports, TLS " + (
        "none" if shim else "dynamic 1 B")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("readelf", type=Path)
    parser.add_argument("part", choices=["nbshim", "companion"])
    parser.add_argument("mode", choices=["classic", "next"])
    parser.add_argument("library", type=Path)
    args = parser.parse_args()
    try:
        print(audit(read(args.readelf, args.library), args.part, args.mode))
    except (OSError, ValueError, IndexError, subprocess.CalledProcessError) as err:
        parser.exit(1, f"REFUSING {args.library}: {err}\n")
