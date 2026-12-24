#!/usr/bin/env python3
"""Validate real linked Android ELF and preserve immutable QA evidence."""
import hashlib
import json
import pathlib
import re
import shutil
import struct
import subprocess
import sys

src, out, lockfile, patch, production = map(pathlib.Path, sys.argv[1:])
out.mkdir(parents=True, exist_ok=True)
raw = src.read_bytes()
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
assert raw[:6] == b"\x7fELF\x02\x01", "expected ELF64 little endian"
assert struct.unpack_from("<HH", raw, 16) == (3, 62), "expected ET_DYN x86_64"
text = subprocess.check_output(["readelf", "-h", "-d", "-n", "--dyn-syms", "--wide", str(src)], text=True)
(out / "elf-abi.txt").write_text(text)
needed = set(re.findall(r"Shared library: \[(.*?)\]", text))
expected = {x + ".so" for x in (
    "libOpenglCodecCommon", "libbase", "libdrm", "libzstd", "libcutils",
    "libhardware", "liblog", "libnativewindow", "libsync", "libc++", "libc", "libm", "libdl",
)}
assert needed == expected, f"vendor link dependency mismatch: missing={sorted(expected-needed)}, extra={sorted(needed-expected)}"
assert re.search(r"\bHMI\b", text), "Android HAL module export HMI missing"
# The Android note's descriptor begins with its minimum SDK API.
shoff = struct.unpack_from("<Q", raw, 40)[0]
shentsize, shnum, shstrndx = struct.unpack_from("<HHH", raw, 58)
assert shentsize == 64 and 0 < shstrndx < shnum
def sh(i):
    return struct.unpack_from("<IIQQQQIIQQ", raw, shoff + i * shentsize)
ss = sh(shstrndx)
names = raw[ss[4]:ss[4]+ss[5]]
api = None
for i in range(shnum):
    s = sh(i)
    name = names[s[0]:].split(b"\0", 1)[0]
    if name == b".note.android.ident":
        n = s[4]
        while n + 12 <= s[4] + s[5]:
            nsz, dsz, typ = struct.unpack_from("<III", raw, n)
            n += 12
            owner = raw[n:n+nsz].rstrip(b"\0")
            n += (nsz+3)&~3
            if owner == b"Android" and typ == 1 and dsz >= 4:
                api = struct.unpack_from("<I", raw, n)[0]
                break
            n += (dsz+3)&~3
        break
assert api is not None and 1 <= api <= 37, f"Android API37-compatible note missing: {api}"
lock = json.loads(lockfile.read_text())
receipt = {
    "artifact": "vulkan.ranchu.so",
    "size": len(raw),
    "sha256": hashlib.sha256(raw).hexdigest(),
    "architecture": "x86_64",
    "android_note_api": api,
    "android_platform_sdk": 37,
    "android_vendor_api": 202604,
    "dynamic_dependencies": sorted(needed),
    "mesa_commit": lock["mesa_exact"],
    "android17_superproject": lock["android17_superproject"],
    "source_lock_sha256": digest(lockfile),
    "guest_patch_sha256": digest(patch),
    "guest_production_patch_sha256": digest(production),
    "scope": "Owned QA vendor HAL only; not a signed vendor image or deployment",
}
shutil.copy2(src, out / "vulkan.ranchu.so")
(out / "build-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
(out / "SHA256SUMS.txt").write_text(receipt["sha256"] + "  vulkan.ranchu.so\n")
print(json.dumps(receipt, indent=2))
