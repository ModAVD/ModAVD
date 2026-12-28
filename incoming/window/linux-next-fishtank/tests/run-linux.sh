#!/usr/bin/env bash
# Run against a patched AOSP external/qemu checkout with the host Qt 6 SDK.
# On a shared tree, start with patches/qemu/0.53.0 and apply the complete
# linux-next-fishtank group before windows-fishtank-keymap and windows-next-title-tabs
# using git am --keep-cr. Linux 0005 separates the hooks changed by Windows 0004.
set -euo pipefail
qemu=${1:?Usage: run-linux.sh /path/to/external/qemu}
ui="$qemu/android/android-ui"
qt="$ui/modules/aemu-ui-qt/src"
tests=$(cd -- "$(dirname -- "$0")" && pwd -P)
work=$(mktemp -d)
trap 'rm -f -- "$work/app-switch" "$work/volume"; rmdir "$work"' EXIT
read -ra flags <<< "$(pkg-config --cflags --libs Qt6Core)"
"${CXX:-c++}" -std=c++17 -fPIC -I"$ui/apps/fishtank/linux" \
    -I"$qt" -I"$qt/android/skin/qt" -I"$ui/modules/aemu-ui-common/include" \
    "$tests/app-switch.cpp" "$qt/android/skin/qt/modavd-keymap.cpp" \
    "${flags[@]}" -o "$work/app-switch"
"$work/app-switch" "$tests/example.json"

read -ra flags <<< "$(pkg-config --cflags --libs Qt6Widgets)"
"${CXX:-c++}" -std=c++17 -fPIC -I"$ui/apps/fishtank/linux" \
    "$tests/volume.cpp" "${flags[@]}" -o "$work/volume"
QT_QPA_PLATFORM=offscreen "$work/volume"
