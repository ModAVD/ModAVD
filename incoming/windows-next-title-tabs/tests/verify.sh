#!/usr/bin/env bash
# Copyright 2026 wess09
# SPDX-License-Identifier: Apache-2.0
# Run on a patched QEMU source tree with Qt 6 Core, Widgets, Test and moc.
set -euo pipefail
qemu=$(cd "${1:?Usage: bash verify.sh /path/to/patched/qemu}" && pwd)
here=$(cd "$(dirname "$0")" && pwd)
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
qt="$qemu/android/android-ui/modules/aemu-ui-qt/src"
win="$qemu/android/android-ui/modules/aemu-ui-window"
fish="$qemu/android/android-ui/apps/fishtank"
bar="$qt/android/skin/qt/lean-title-bar"
cxx=${CXX:-c++}
moc=${MOC:-$(pkg-config --variable=libexecdir Qt6Core)/moc}
read -ra core_inc <<< "$(pkg-config --cflags Qt6Core)"
read -ra core_lib <<< "$(pkg-config --libs Qt6Core)"
read -ra qt_inc <<< "$(pkg-config --cflags Qt6Widgets Qt6Test)"
read -ra qt_lib <<< "$(pkg-config --libs Qt6Widgets Qt6Test)"
"$cxx" -std=c++17 -fPIC -I"$fish" "${core_inc[@]}" \
    "$fish/app-tabs/modavd-app-task-model.cpp" "$here/api37-task-names-test.cpp" \
    "${core_lib[@]}" -o "$out/api37-task-names"
"$out/api37-task-names"
"$moc" "${qt_inc[@]}" "$bar.h" -o "$out/moc_lean_title_bar.cpp"
"$cxx" -std=c++17 -fPIC -I"$qt" -I"$win/include" "${qt_inc[@]}" \
    "$bar.cpp" "$out/moc_lean_title_bar.cpp" \
    "$win/src/android/lean-title-bar-logic.cpp" "$win/src/android/lean-window-frame.cpp" \
    "$here/instance-name-home-smoke.cpp" "${qt_lib[@]}" -o "$out/title-bar"
QT_QPA_PLATFORM=offscreen QT_SCALE_FACTOR=1 "$out/title-bar"
QT_QPA_PLATFORM=offscreen QT_SCALE_FACTOR=1.5 "$out/title-bar"