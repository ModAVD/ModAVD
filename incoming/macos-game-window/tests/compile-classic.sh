#!/usr/bin/env bash
# Use a new, disposable directory for a focused Classic 0.53.0 compile.
set -euo pipefail
incoming=$(cd "$(dirname "$0")/.." && pwd)
mkdir "$1"
cd "$1"

checkout() {
    local name=$1 repo=$2 commit=$3 tree=$4
    git init --quiet "$name"
    git -C "$name" fetch --quiet --no-tags --depth=1 "$repo" "$commit"
    test "$(git -C "$name" rev-parse 'FETCH_HEAD^{tree}')" = "$tree"
    git -C "$name" checkout --quiet --detach FETCH_HEAD
}

checkout qemu https://github.com/ModAVD/ModAVDQemu.git \
    60c5ff63766a552b507545c9d2fd7dc3918144b5 84626d9af25f9937b5d7cb6c623648e15f28e5e7
checkout aemu https://android.googlesource.com/platform/hardware/google/aemu \
    b556b00ac5fffde13c5cbad1b659c528832f9da6 13c1b37feeaf98961dfe4df63a14198bde31a00e
checkout gfx https://github.com/ModAVD/ModAVDGfxstream.git \
    f9217a1b39a29a5e2779dea2fde13252608d6b12 074ec6c70a22e779f5af8e76e6b7d497e2c13fc3
checkout crash https://github.com/ModAVD/ModAVDCrashpad.git \
    048e02250ad89bad0a11d3c5d16702556f2aaf51 0a3c056231f5257034514ae8d83192de388351f0

git -C qemu apply --index "$incoming/0001-macos-delay-first-game-window.patch"
git -C qemu diff --cached --check

mkdir -p generated/android/avd
python3 -I -B qemu/android/scripts/gen-hw-config.py \
    qemu/android/emu/avd/src/android/avd/hardware-properties.ini generated/android/avd/hw-config-defs.h
for proto in aemu/protos/services/emulator-controller/emulator_controller.proto \
             qemu/android/android-grpc/client/proto/grpc_endpoint_description.proto \
             qemu/android/emu/metrics/protos/studio_stats.proto \
             qemu/android/emu/protos/automation.proto qemu/android/emu/protos/xr_emulator_conn.proto; do
    protoc -I "$(dirname "$proto")" -I "$(brew --prefix protobuf)/include" --cpp_out=generated "$proto"
done

# Homebrew splits QtBase and QtSvg between different formula prefixes.
svg=$(brew --prefix qtsvg)
cmake -S "$incoming/tests" -B build -DCLASSIC_ROOT="$PWD" \
    -DAEMU_UI_SRC="$PWD/qemu/android/android-ui/modules/aemu-ui-qt/src" \
    -DQt6Svg_DIR="$svg/lib/cmake/Qt6Svg" \
    -DQt6SvgWidgets_DIR="$svg/lib/cmake/Qt6SvgWidgets" \
    -DCMAKE_PREFIX_PATH="$(brew --prefix qtbase);$svg;$(brew --prefix)"
cmake --build build --target classic-window classic-headless game-window-cocoa --parallel 2
ctest --test-dir build -R '^classic-.*-imports$' --no-tests=error
ctest --test-dir build -R '^qt-cocoa$' --no-tests=error --verbose --output-on-failure
