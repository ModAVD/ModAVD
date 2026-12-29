// Copyright 2026 ModAVD contributors. SPDX-License-Identifier: Apache-2.0
// Build with Qt6Core and the aemu-ui-qt/src path.
#include "android/skin/qt/modavd-native-contacts.h"

#include <cassert>
#include <cmath>

#ifdef NDEBUG
#error Compile this test with assertions enabled.
#endif

int main() {
    constexpr int max = 0x400;
    // Down without a pressure: many screens report none, and 0 would lift the finger.
    assert(modavdTouchPressure(true, 0, max) == max / 2);
    assert(modavdTouchPressure(true, -1, max) == max / 2);
    assert(modavdTouchPressure(true, std::nan(""), max) == max / 2);
    // Down with one: kept, never rounded to 0, never above the maximum.
    assert(modavdTouchPressure(true, .5, max) == max / 2);
    assert(modavdTouchPressure(true, .25, max) == max / 4);
    assert(modavdTouchPressure(true, 1e-6, max) == 1);
    assert(modavdTouchPressure(true, 1, max) == max);
    assert(modavdTouchPressure(true, 1e30, max) == max);
    // Lifted: always 0, whatever the screen still reports.
    assert(modavdTouchPressure(false, 0, max) == 0);
    assert(modavdTouchPressure(false, 1, max) == 0);
}
