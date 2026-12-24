#!/usr/bin/env bash
set -euo pipefail
if [ "$#" != 4 ]; then echo "usage: $0 /absolute/aosp-root lunch-target-userdebug /absolute/output-dir /absolute/pinned-build-tools" >&2; exit 2; fi
root="$(realpath "$1")"
target="$2"
output="$(realpath -m "$3")"
tools="$(realpath "$4")"
here="$(cd "$(dirname "$0")" && pwd)"
case "$target" in *-userdebug|*-eng) ;; *) echo "Only an explicitly built userdebug/eng QA target is allowed" >&2; exit 2;; esac
test -f "$root/build/envsetup.sh" && test -d "$root/build/soong" && test -d "$root/frameworks/native"
test "$(git -C "$tools" rev-parse HEAD)" = "631dc9b3fae1a55bff2aa9f67bc546a09c3365fc"
mesa="$root/external/mesa3d"
test "$(git -C "$mesa" rev-parse HEAD)" = "875160ed32cc5bc32777fa04870a0a57ed38c987"
patch="$here/mesa-owned-qa-tag-forward-v1.patch"
test "$(sha256sum "$patch" | cut -d' ' -f1)" = "3e3390c11302752ebe2f8979830b0603ff71d3d89d5a5947c54f806fabe30150"
# Require the reviewed patch to be applied on the isolated QA checkout.
git -C "$mesa" apply --reverse --check "$patch"
git -C "$mesa" diff --check
cd "$root"
export ALLOW_MISSING_DEPENDENCIES=true
export TARGET_BUILD_UNBUNDLED=true
export SOONG_ONLY=true
export SOONG_NINJA=ninja
export SKIP_ABI_CHECKS=true
export UNSAFE_DISABLE_HIDDENAPI_FLAGS=true
export DISABLE_ARTIFACT_PATH_REQUIREMENTS=true
export BUILD_USERNAME=modavd-guest-qa
export BUILD_HOSTNAME=github-actions
set +u
source build/envsetup.sh
lunch "$target"
set -u
case "$(get_build_var TARGET_BUILD_VARIANT)" in userdebug|eng) ;; *) exit 2;; esac
test "$(get_build_var TARGET_ARCH)" = x86_64
test "$(get_build_var PLATFORM_SDK_VERSION)" = 37
product="$(get_build_var TARGET_PRODUCT)"
product_out="$(get_build_var PRODUCT_OUT)"
hal="$product_out/vendor/lib64/hw/vulkan.ranchu.so"
m -j2 --skip-ninja "$hal"
# Allow missing *unrelated* AOSP modules during analysis, but reject missing leaves in the actual selected HAL graph.
python3 "$tools/scripts/check_ninja_inputs.py" \
    --top "$root" --ninja "$root/prebuilts/build-tools/linux-x86/bin/ninja" \
    --file "$root/out/combined-$product.ninja" --report "$root/out/guest-hal-missing-inputs.txt" "$hal"
m -j2 "$hal"
test -s "$hal"
mkdir -p "$output"
python3 "$here/verify-guest-hal.py" "$hal" "$output" "$here/guest-hal-aosp-lock.json" "$patch"
echo "QA x86_64 Vulkan HAL: $output/vulkan.ranchu.so"
