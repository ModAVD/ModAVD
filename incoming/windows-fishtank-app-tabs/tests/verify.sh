#!/usr/bin/env bash
# Copyright 2026 wess09
# SPDX-License-Identifier: Apache-2.0
# Linux: C++17, pkg-config, Qt 6 development packages (Core, Widgets, Test, moc),
# the Qt offscreen platform plugin, and GoogleTest. Apply the patch first.
set -euo pipefail
qemu=$(cd "${1:?Usage: bash verify.sh /path/to/patched/external/qemu}" && pwd)
here=$(cd "$(dirname "$0")" && pwd)
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
src="$qemu/android/android-ui/modules/aemu-ui-qt/src"
qt="$src/android/skin/qt"
win="$qemu/android/android-ui/modules/aemu-ui-window"
fish="$qemu/android/android-ui/apps/fishtank"
cxx=${CXX:-c++}
moc=${MOC:-$(pkg-config --variable=libexecdir Qt6Core)/moc}
if [[ ! -x "$moc" ]]; then
    printf '%s\n' 'Set MOC to the absolute path to Qt 6 moc.' >&2
    exit 1
fi
read -ra core_inc <<< "$(pkg-config --cflags Qt6Core)"
read -ra core_lib <<< "$(pkg-config --libs Qt6Core)"
read -ra qt_inc <<< "$(pkg-config --cflags Qt6Widgets Qt6Test)"
read -ra qt_lib <<< "$(pkg-config --libs Qt6Widgets Qt6Test)"
read -ra gtest_inc <<< "$(pkg-config --cflags gtest_main)"
read -ra gtest_lib <<< "$(pkg-config --libs gtest_main)"

"$cxx" -std=c++17 -fPIC -pthread -Wall -Wextra -Werror -I"$src" -I"$fish" \
    "${core_inc[@]}" "$fish/app-tabs/modavd-app-task-model.cpp" "$fish/app-tabs/modavd-app-tasks.cpp" \
    "$qt/lean-display-rotation.cpp" "$here/app-tasks-fixture.cpp" "${core_lib[@]}" \
    -o "$out/app-tasks"
"$out/app-tasks"

"$moc" "${qt_inc[@]}" "$qt/lean-title-bar.h" -o "$out/moc_lean_title_bar.cpp"
"$cxx" -std=c++17 -fPIC -pthread -I"$src" -I"$win/include" "${qt_inc[@]}" \
    "$qt/lean-title-bar.cpp" "$out/moc_lean_title_bar.cpp" \
    "$win/src/android/lean-title-bar-logic.cpp" "$win/src/android/lean-window-frame.cpp" \
    "$here/title-bar-smoke.cpp" "${qt_lib[@]}" -o "$out/title-bar"
"$cxx" -std=c++17 -pthread -I"$win/include" "${gtest_inc[@]}" \
    "$win/src/android/lean-window-frame.cpp" "$win/test/android/lean-window-frame_unittest.cpp" \
    "${gtest_lib[@]}" -o "$out/window-frame"
"$out/window-frame"
QT_QPA_PLATFORM=offscreen QT_SCALE_FACTOR=1 "$out/title-bar"
QT_QPA_PLATFORM=offscreen QT_SCALE_FACTOR=1.5 "$out/title-bar"
