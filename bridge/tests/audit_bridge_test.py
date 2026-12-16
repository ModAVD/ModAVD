# Copyright 2026 qiyinxi
# SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)
"""Exercise the audit on both Next reports, mutating text only, never a DSO."""

import argparse
import re
import runpy
from pathlib import Path


audit_module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts" / "audit_bridge.py"))
audit = audit_module["audit"]
read = audit_module["read"]


def exercise(report, part):
    audit(report, part, "next")
    count = 0

    def reject(pattern, replacement):
        nonlocal count
        changed, n = re.subn(pattern, replacement, report, count=1, flags=re.MULTILINE)
        if not n or changed == report:
            raise AssertionError(f"unmatched fixture: {pattern}")
        try:
            audit(changed, part, "next")
        except ValueError:
            count += 1
        else:
            raise AssertionError(f"unexpected pass: {pattern} -> {replacement}")

    reject("ELF64", "ELF32")
    reject("little endian", "big endian")
    reject("Advanced Micro Devices X86-64", "AArch64")
    reject("DYN \\(", "EXEC (")
    reject("description data: 1e", "description data: 1d")
    reject(r"(LOAD .*)0x4000$", r"\g<1>0x1000")
    reject(r"(LOAD +)0x0+ ", r"\g<1>0x000001 ")
    reject(r"(LOAD .*)R E ", r"\1RWE ")
    reject("GNU_RELRO", "IGNORED")
    reject("BIND_NOW", "BIND_NOW STATIC_TLS")
    reject("BIND_NOW", "BIND_NOW TEXTREL")
    reject("liblog.so", "libunknown.so")
    reject(r"\(NEEDED\)", "(RPATH)")
    reject("Library soname: \\[lib", "Library soname: [wrong")
    reject("__system_property_read_callback@LIBC_O(?=\\s*$)", "__system_property_get@LIBC")
    reject("R_X86_64_RELATIVE", "R_X86_64_TPOFF64")
    reject("R_X86_64_RELATIVE", "R_X86_64_TLSDESC")
    reject("R_X86_64_RELATIVE", "UNKNOWN")
    if part == "nbshim":
        reject("168 OBJECT", "160 OBJECT")
        reject("OBJECT +GLOBAL", "OBJECT  WEAK")
        reject("NativeBridgeItf$", "Other")
        reject("R_X86_64_RELATIVE", "R_X86_64_DTPMOD64")
        reject("GNU_STACK", "TLS 0 0 0 0 1 R 1\n  GNU_STACK")
        reject("BIND_NOW", "BIND_NOW __tls_get_addr")
    else:
        reject("modavd_gate_select_next$", "modavd_gate_detach_unless_target")
        reject("modavd_gate_init$", "unknown")
        reject("DTPMOD64", "TPOFF64")
        reject("DTPMOD64", "RELATIVE")
        reject("R_X86_64_RELATIVE", "R_X86_64_DTPMOD64")
        reject("TLS +0x", "NULL 0x")
        reject(r"(TLS +0x.*)0x000001 R", r"\g<1>0x000002 R")
        reject("__tls_get_addr@LIBC_Q", "__unexpected_resolver")
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("readelf", type=Path)
    parser.add_argument("shim", type=Path)
    parser.add_argument("gate", type=Path)
    args = parser.parse_args()
    refused = exercise(read(args.readelf, args.shim), "nbshim")
    refused += exercise(read(args.readelf, args.gate), "companion")
    print(f"Next audit: 2 good reports accepted, {refused} altered reports rejected")
