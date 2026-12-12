// Copyright 2026 Ji Mao Cai. SPDX-License-Identifier: MIT
#undef NDEBUG
#include <cassert>

// Only the queue contract needs QKeyCode. No generated QAPI headers are
// required for this standalone test, and no extra key is advertised.
enum QKeyCode { Q_KEY_CODE_UNMAPPED, Q_KEY_CODE_ESC, OtherKey, Q_KEY_CODE__MAX };
#include "hw/input/ps2-keymap.h"

static void pulse(PS2KeymapQueue& queue) {
    ps2_keymap_push(&queue, Q_KEY_CODE_ESC, true, true);
    ps2_keymap_push(&queue, Q_KEY_CODE_ESC, false, true);
}

static void burst(int pulses, int breakBytes) {
    PS2KeymapQueue queue{};
    int used = 0, makes = 0, breaks = 0;
    auto flush = [&] {
        PS2KeymapEvent edge;
        while (ps2_keymap_pop(&queue, true, 15 - used, &edge)) {
            assert(edge.code == Q_KEY_CODE_ESC);
            if (edge.down) {
                assert(makes == breaks);
                ++makes;
                ++used;
            } else {
                assert(makes == breaks + 1);
                ++breaks;
                used += breakBytes;
            }
            assert(used <= 15);
        }
    };
    for (int i = 0; i < pulses; ++i) {
        pulse(queue);
        flush();
    }
    assert(queue.count && !queue.reserved);
    while (used) {
        --used;
        flush();
    }
    assert(!queue.count && makes == breaks);
    assert(pulses == 8 ? makes == 8 : (makes >= 8 && makes < pulses));
}

int main() {
    for (int width = 1; width <= 2; ++width) {
        burst(8, width);    // Set 1 / translated, or raw sets 2 and 3.
        burst(256, width);  // Saturation drops complete presses only.
    }

    PS2KeymapQueue queue{};
    PS2KeymapEvent edge;
    ps2_keymap_push(&queue, Q_KEY_CODE_ESC, true, true);
    assert(ps2_keymap_pop(&queue, true, 15, &edge) && edge.down);
    // The UI has already relinquished ownership when the VM stops.
    ps2_keymap_push(&queue, Q_KEY_CODE_ESC, false, false);
    ps2_keymap_push(&queue, Q_KEY_CODE_ESC, true, false);
    assert(!ps2_keymap_pop(&queue, false, 15, &edge));
    assert(!ps2_keymap_pop(&queue, true, 1, &edge));
    assert(ps2_keymap_pop(&queue, true, 15, &edge) && !edge.down);
    assert(!queue.count && !queue.reserved);

    // Keep one release slot even if unrelated pulses fill the pending queue.
    ps2_keymap_push(&queue, OtherKey, true, true);
    assert(ps2_keymap_pop(&queue, true, 15, &edge) && edge.down);
    for (int i = 0; i < 100; ++i) pulse(queue);
    ps2_keymap_push(&queue, OtherKey, false, false);
    assert(!queue.reserved);
    while (queue.count) assert(ps2_keymap_pop(&queue, true, 15, &edge));
    assert(edge.code == OtherKey && !edge.down);
}
