#!/usr/bin/env bash
set -euo pipefail
if [ "$#" != 2 ]; then echo "usage: $0 /absolute/complete-aosp-root lunch-target-userdebug" >&2; exit 2; fi
root="$(realpath "$1")"
target="$2"
case "$target" in *-userdebug|*-eng) ;; *) echo "Only an explicitly built userdebug/eng QA image is allowed" >&2; exit 2;; esac
test -f "$root/build/envsetup.sh" && test -d "$root/build/soong" && test -d "$root/frameworks/native"
mesa="$root/external/mesa3d"
test "$(git -C "$mesa" rev-parse HEAD)" = "7de9416c5f8ec8154978f99d0f22e876f67684fe"
patch="$(cd "$(dirname "$0")" && pwd)/mesa-owned-qa-tag-forward-v1.patch"
test "$(sha256sum "$patch" | cut -d' ' -f1)" = "df9cac4367e8b1284f279b4b595e1e612a934a931f6a468fb5c91eb63cf7c5d7"
# Require the operator to apply the reviewed patch explicitly to their own QA checkout.
git -C "$mesa" apply --reverse --check "$patch"
cd "$root"
set +u
source build/envsetup.sh
lunch "$target"
set -u
case "$(get_build_var TARGET_BUILD_VARIANT)" in userdebug|eng) ;; *) exit 2;; esac
m vulkan.ranchu
m emu_img_zip
echo "QA image output: $(get_build_var PRODUCT_OUT)"
echo "Keep the original release image untouched. Run the owned Vulkan fixture on the locally built QA image."
