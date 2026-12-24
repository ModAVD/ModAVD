#!/usr/bin/env python3
"""Fetch the pinned reduced Android 17 tree, not a complete Android image."""
import argparse
import json
import pathlib
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

here = pathlib.Path(__file__).resolve().parent
lock = json.loads((here / "guest-hal-aosp-lock.json").read_text())
sha = re.compile(r"^[a-f0-9]{40}$")
args = argparse.ArgumentParser(description=__doc__)
args.add_argument("--top", type=pathlib.Path, required=True)
args.add_argument("--build-tools", type=pathlib.Path, required=True)
args.add_argument("--jobs", type=int, default=4)
a = args.parse_args()
top = a.top.resolve()
top.mkdir(parents=True, exist_ok=True)
tools = a.build_tools.resolve()
assert subprocess.check_output(["git", "-C", str(tools), "rev-parse", "HEAD"], text=True).strip() == lock["pinned_build_tools"]["commit"]
sys.path.insert(0, str(tools / "scripts"))
import fetch_source as fetch
import lock as android_lock

def disk_guard():
    if shutil.disk_usage(top).free < 6 * 1024**3:
        raise RuntimeError("Less than 6 GiB disk available before starting another source fetch")

markers = top / ".modavd-guest-source-checks"
markers.mkdir(exist_ok=True)
def one(p, clang=(), rust=()):
    assert sha.fullmatch(p["commit"])
    assert (
        p["url"].startswith("https://android.googlesource.com/platform/")
        or (p["path"] == "toolchain/pgo-profiles" and p["url"] == "https://android.googlesource.com/toolchain/pgo-profiles")
    )
    path = pathlib.PurePosixPath(p["path"])
    assert not path.is_absolute() and ".." not in path.parts
    marker = markers / p["path"].replace("/", "__")
    if marker.exists() and marker.read_text().strip() == p["commit"] and (top / path).is_dir():
        return
    disk_guard()
    fetch.fetch_project(top, p, clang, rust)
    fetch.materialize_links(top, p)
    marker.write_text(p["commit"] + "\n")

projects = {p["path"]: p for p in lock["projects"]}
assert len(projects) == len(lock["projects"])
for name in ("build/soong", "build/release"):
    one(projects.pop(name))
clang = android_lock.detect_clang_versions(top)
rust = android_lock.detect_rust_versions(top)
print("Pinned Android toolchains", clang, rust, flush=True)
remaining = sorted(projects.values(), key=lambda p: (not p["path"].startswith("prebuilts/"), p["path"]))
with ThreadPoolExecutor(max_workers=min(max(a.jobs, 1), 6)) as pool:
    for f in [pool.submit(one, p, clang, rust) for p in remaining]:
        f.result()

mesa = top / "external/mesa3d"
if not (mesa / ".git").is_dir():
    disk_guard()
    mesa.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(mesa)], check=True)
    subprocess.run(["git", "-C", str(mesa), "fetch", "--depth=1", "--no-tags", lock["mesa_url"], lock["mesa_exact"]], check=True)
    subprocess.run(["git", "-C", str(mesa), "checkout", "--detach", "FETCH_HEAD"], check=True)
assert subprocess.check_output(["git", "-C", str(mesa), "rev-parse", "HEAD"], text=True).strip() == lock["mesa_exact"]
subprocess.run(["git", "-C", str(mesa), "diff", "--exit-code"], check=True)
subprocess.run(["git", "-C", str(mesa), "diff", "--cached", "--exit-code"], check=True)
for p in lock["projects"]:
    assert (markers / p["path"].replace("/", "__")).read_text().strip() == p["commit"]
print("All pinned source and toolchain checkouts completed.", flush=True)

# Fetch additional HAL dependencies at the same Android17 source pins.
supplements = [
    {
        "path": "hardware/interfaces",
        "url": "https://android.googlesource.com/platform/hardware/interfaces",
        "commit": "0162af698935100a590b7359581ac8b1b80693e5",
        "cone": ["security", "drm", "input"],
    },
    {
        "path": "frameworks/hardware/interfaces",
        "url": "https://android.googlesource.com/platform/frameworks/hardware/interfaces",
        "commit": "9de6d032a248523c22d0bd86e224d1762355c41e",
        "cone": ["stats"],
    },
    {
        "path": "system/apex",
        "url": "https://android.googlesource.com/platform/system/apex",
        "commit": "ce2bb9f710183c864040401d859874b5723e44d8",
        "cone": ["libs/libapexsupport", "proto"],
    },
    {
        "path": "external/rust/android-crates-io",
        "url": "https://android.googlesource.com/platform/external/rust/android-crates-io",
        "commit": "1f5e95cd6e996995023c9c0f7df0f15a8a43269e",
        "cone": [
            "crates/protobuf", "crates/protobuf-support",
            "crates/protobuf-codegen", "crates/protobuf-parse",
            "crates/bytes", "crates/anyhow", "crates/tempfile",
            "crates/which", "crates/fastrand", "crates/getrandom",
        ],
    },
]
extra = top.parent / "guest-hal-source-supplement"
for p in supplements:
    marker = markers / (p["path"].replace("/", "__") + "__native-extra")
    dest = top / p["path"]
    if marker.exists() and marker.read_text().strip() == p["commit"]:
        assert all((dest / d).is_dir() for d in p["cone"])
        continue
    disk_guard()
    fetch.fetch_project(extra, p, clang, rust)
    source = extra / p["path"]
    if dest.exists():
        base_pin = next(v for v in lock["projects"] if v["path"] == p["path"])["commit"]
        assert base_pin == p["commit"]
        for directory in p["cone"]:
            assert not (dest / directory).exists()
            (dest / directory).parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source / directory, dest / directory, symlinks=True)
    else:
        shutil.copytree(source, dest, symlinks=True)
    marker.write_text(p["commit"] + "\n")
    shutil.rmtree(source)
keymint = top / "hardware/interfaces/security/keymint/aidl/Android.bp"
assert '"android.hardware.security.keymint-V5"' in keymint.read_text()
for path in (
    "hardware/interfaces/drm/common/aidl/Android.bp",
    "hardware/interfaces/input/common/aidl/Android.bp",
    "frameworks/hardware/interfaces/stats/aidl/Android.bp",
):
    assert (top / path).is_file()
print("Pinned HAL supplemental sources materialized.", flush=True)

# The host Python launcher links SQLite and its ICU implementation.
one({
    "path": "external/sqlite",
    "url": "https://android.googlesource.com/platform/external/sqlite",
    "commit": "7961228217942c86f2b0bd2ae4115d00e157fc0b",
}, clang, rust)
one({
    "path": "external/icu",
    "url": "https://android.googlesource.com/platform/external/icu",
    "commit": "00c713278f65a4db343c388f0c4f8501f70387b9",
    "cone": ["icu4c", "android_icu4c", "libandroidicuinit", "libandroidicu", "libicu", "build"],
}, clang, rust)

# This product only asks Soong for the vendor Vulkan HAL; no emu_img_zip or system image.
device = top / "device/modavd/guest_vulkan_qa"
device.mkdir(parents=True, exist_ok=True)
(device / "AndroidProducts.mk").write_text(
    "PRODUCT_MAKEFILES := $(LOCAL_DIR)/modavd_guest_vulkan_qa.mk\n"
    "COMMON_LUNCH_CHOICES := modavd_guest_vulkan_qa-trunk_staging-userdebug\n"
)
(device / "BoardConfig.mk").write_text(
    "TARGET_CPU_ABI := x86_64\nTARGET_ARCH := x86_64\n"
    "TARGET_ARCH_VARIANT := x86_64\nTARGET_CPU_VARIANT := generic\n"
    "TARGET_COPY_OUT_VENDOR := vendor\n"
    "TARGET_NO_KERNEL := true\nTARGET_NO_BOOTLOADER := true\nWITH_DEXPREOPT := false\n"
)
(device / "modavd_guest_vulkan_qa.mk").write_text(
    "$(call inherit-product, $(SRC_TARGET_DIR)/product/module_common.mk)\n"
    "$(call inherit-product, $(SRC_TARGET_DIR)/product/core_64_bit_only.mk)\n"
    "PRODUCT_NAME := modavd_guest_vulkan_qa\nPRODUCT_DEVICE := guest_vulkan_qa\n"
    "PRODUCT_BRAND := Android\nPRODUCT_MODEL := ModAVD Vulkan guest QA\n"
    "PRODUCT_PACKAGES += vulkan.ranchu\nPRODUCT_SHIPPING_API_LEVEL := 37\n"
)
