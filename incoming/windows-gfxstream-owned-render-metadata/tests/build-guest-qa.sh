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
test "$(sha256sum "$patch" | cut -d' ' -f1)" = "84c058f2ad2f800dfb5fe51638b80bfbdf3bdfe22dd9d6ba47cd9ec79dbc4ed1"
production="$here/mesa-android17-production-render-input-command-v2.patch"
test "$(sha256sum "$production" | cut -d' ' -f1)" = "03cd41691d8c319722b90e808213bcb3dd0f17e679bb122a4ddeeb511f11ea8d"
# Compare the worktree to the two exact patches applied in order.
(
    index_dir="$(mktemp -d)"
    trap 'rm -rf "$index_dir"' EXIT
    export GIT_INDEX_FILE="$index_dir/index"
    git -C "$mesa" read-tree HEAD
    git -C "$mesa" apply --cached "$patch"
    git -C "$mesa" apply --cached "$production"
    git -C "$mesa" diff --cached --check
    git -C "$mesa" diff --exit-code
)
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
test "$(get_build_var BOARD_API_LEVEL)" = 202604
product="$(get_build_var TARGET_PRODUCT)"
# The reduced Android17 source set includes frameworks/native libraries but
# not the private owner metadata needed by its unrelated serial service.
# Soong validates default_team globally before reaching the requested HAL.
# Exclude only this exact non-HAL module in our temporary product; restore
# the original Blueprint on exit. Do not fabricate teams or change HAL deps.
if [[ "$product" == modavd_guest_vulkan_qa && -f frameworks/native/services/serialservice/Android.bp ]] &&
   ! grep -Fq 'name: "trendy_team_webapps_cros_android"' build/make/teams/Android.bp; then
    omitted="$root/frameworks/native/services/serialservice/Android.bp"
    test "$(sha256sum "$omitted" | cut -d' ' -f1)" = "9f1f577d4c747e85e765d43c72ff8bfa25ec6d21c951e6d19e3d62b4ca583f30"
    excluded="$root/out/modavd-guest-excluded/serialservice.Android.bp"
    mkdir -p "$(dirname "$excluded")"
    test ! -e "$excluded"
    mv "$omitted" "$excluded"
    trap 'mv "$excluded" "$omitted"' EXIT
fi
product_out="$(get_build_var PRODUCT_OUT)"
vendor_path="$(get_build_var TARGET_COPY_OUT_VENDOR)"
test "$vendor_path" = vendor
install_hal="$product_out/$vendor_path/lib64/hw/vulkan.ranchu.so"
m -j2 --skip-ninja vulkan.ranchu
ninja="$root/prebuilts/build-tools/linux-x86/bin/ninja"
graph="$root/out/combined-$product.ninja"
hal="$(python3 - "$ninja" "$graph" "$install_hal" <<'PYTARGET'
import re, subprocess, sys
ninja, graph, install = sys.argv[1:]
targets = {}
with subprocess.Popen([ninja, "-f", graph, "-t", "targets", "all"],
                      stdout=subprocess.PIPE, text=True) as proc:
    for line in proc.stdout:
        path, sep, rule = line.rstrip("\n").rpartition(": ")
        if sep and path.endswith("/vulkan.ranchu.so"):
            targets[path] = rule
    if proc.wait():
        sys.exit("Cannot enumerate Soong targets")
if install in targets and targets[install] != "phony":
    print(install)
else:
    pattern = r"out/soong/\.intermediates/external/mesa3d/src/gfxstream/guest/vulkan/vulkan\.ranchu/android_vendor(?:\.[^/_]+)?_x86_64(?:_[^/_]+)*_shared/vulkan\.ranchu\.so"
    matches = [p for p, rule in targets.items()
               if rule != "phony" and re.fullmatch(pattern, p)]
    if len(matches) != 1:
        print("Actual Vulkan HAL outputs:", file=sys.stderr)
        for path, rule in sorted(targets.items()):
            print(f"  {path}: {rule}", file=sys.stderr)
        sys.exit(f"Expected one Android vendor x86_64 shared HAL; found {len(matches)}")
    print(matches[0])
PYTARGET
)"
echo "Selected Android Vulkan output: $hal"
# Soong represents unresolved module dependencies as failing Ninja commands.
python3 - "$ninja" "$graph" "$hal" <<'PYDEPS'
import subprocess, sys
ninja, graph, target = sys.argv[1:]
missing = set()
with subprocess.Popen([ninja, "-f", graph, "-t", "commands", target],
                      stdout=subprocess.PIPE, text=True) as proc:
    for command in proc.stdout:
        if "missing dependencies:" in command and "&& false" in command:
            missing.add(command.rstrip())
    if proc.wait():
        sys.exit("Cannot enumerate Vulkan HAL dependencies")
if missing:
    print("Unresolved Vulkan HAL build modules:", file=sys.stderr)
    for command in sorted(missing):
        print(command, file=sys.stderr)
    sys.exit(1)
PYDEPS
python3 "$tools/scripts/check_ninja_inputs.py" \
    --top "$root" --ninja "$ninja" --file "$graph" \
    --report "$root/out/guest-hal-missing-inputs.txt" "$hal"
m -j2 "$hal"
test -s "$hal"
mkdir -p "$output"
python3 "$here/verify-guest-hal.py" "$hal" "$output" "$here/guest-hal-aosp-lock.json" "$patch" "$production"
echo "QA x86_64 Vulkan HAL: $output/vulkan.ranchu.so"
