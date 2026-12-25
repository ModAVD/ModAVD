#!/usr/bin/env python3
"""Collect the real Android17 native compositor and policy component outputs."""
import hashlib
import json
import pathlib
import re
import shutil
import struct
import subprocess
import sys

product, out, root, here = map(pathlib.Path, sys.argv[1:])
out.mkdir(parents=True, exist_ok=True)
records = {}
def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()
def save(src, rel):
    if not src.is_file() or not src.stat().st_size:
        raise SystemExit(f"Missing build output {src}")
    dst=out/rel
    dst.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(src,dst)
    records[str(rel)]={"size":dst.stat().st_size,"sha256":sha(dst)}
    return dst
def elf(src, rel):
    raw=src.read_bytes()
    if raw[:6]!=b"\x7fELF\x02\x01" or struct.unpack_from("<HH",raw,16)[1]!=62:
        raise SystemExit(f"Expected x86_64 Android ELF: {src}")
    if struct.unpack_from("<H",raw,16)[0] not in (2,3):
        raise SystemExit(f"Expected executable/shared ELF: {src}")
    details=subprocess.check_output(["readelf","-h","-d","-n","--dyn-syms","--wide",str(src)],text=True)
    if ".note.android.ident" not in details or "Android" not in details:
        raise SystemExit(f"Android ELF note missing: {src}")
    needed=sorted(set(re.findall(r"Shared library: \[(.*?)\]",details)))
    if rel.name=="vulkan.ranchu.so":
        expected={x+".so" for x in ("libOpenglCodecCommon","libbase","libdrm","libzstd","libcutils","libhardware","liblog","libnativewindow","libsync","libc++","libc","libm","libdl")}
        if set(needed)!=expected or not re.search(r"\bHMI\b",details):
            raise SystemExit("Unexpected Android Vulkan HAL ABI")
    save(src,rel)
    records[str(rel)]["dynamic_dependencies"]=needed
    summary=out/(rel.as_posix().replace("/","_")+".elf.txt")
    summary.write_text(details)

for item in ("system/bin/surfaceflinger","vendor/bin/hw/android.hardware.graphics.composer3-service.ranchu","vendor/lib64/hw/vulkan.ranchu.so"):
    rel=pathlib.PurePosixPath(item)
    elf(product/rel,rel)
for partition in ("system","system_ext","product","vendor","odm"):
    rel=pathlib.PurePosixPath(partition)/"etc/selinux"
    policy=product/rel
    if policy.is_dir():
        for p in sorted(policy.rglob("*")):
            if p.is_file():
                save(p,rel/p.relative_to(policy))
for item in ("system/etc/selinux/plat_sepolicy.cil","vendor/etc/selinux/vendor_sepolicy.cil","vendor/etc/selinux/vendor_file_contexts"):
    if item not in records:
        raise SystemExit("Missing required compiled policy output: "+item)
if not any(x.endswith("/precompiled_sepolicy") for x in records):
    raise SystemExit("Missing precompiled SELinux policy")
ueventd=root/"device/generic/goldfish/init/ueventd.rc"
installed=product/"vendor/etc/ueventd.rc"
if installed.is_file() and installed.read_bytes()!=ueventd.read_bytes():
    raise SystemExit("Goldfish product ueventd configuration differs from its source")
source=ueventd.read_text()
for port in ("28","29"):
    if not re.search(rf"(?m)^/dev/vport0p{port}\s+0600\s+system\s+system\s*$",source):
        raise SystemExit("Missing restricted composer port in ueventd config")
save(installed if installed.is_file() else ueventd,pathlib.PurePosixPath("vendor/etc/ueventd.rc"))
base_lock=here/"guest-hal-aosp-lock.json"
companion_lock=here/"guest-companion-aosp-lock.json"
patches=(
    "mesa-owned-qa-tag-forward-v1.patch",
    "mesa-android17-production-render-input-command-v2.patch",
    "android17-surfaceflinger-present-broker-v2.patch",
    "android17-goldfish-present-broker-v2.patch",
    "android17-gfxstream-rc-mpr2-bind.patch",
)
receipt={
    "schema":"modavd-present-mpr2-companion-components-v1",
    "product":"sdk_phone64_x86_64-cp2a-userdebug",
    "android_platform_sdk":37,
    "android_vendor_api":202604,
    "base_source_lock_sha256":sha(base_lock),
    "companion_source_lock_sha256":sha(companion_lock),
    "product_makefile_lock_sha256":sha(here/"guest-companion-product-lock.json"),
    "android17_superproject": json.loads(companion_lock.read_text())["android17_superproject"],
    "patches":{p:sha(here/p) for p in patches},
    "files":records,
}
(out/"build-receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
(out/"SHA256SUMS.txt").write_text("".join(f"{v['sha256']}  {k}\n" for k,v in sorted(records.items())))
print(f"Verified {len(records)} companion component files for {receipt['product']}")
