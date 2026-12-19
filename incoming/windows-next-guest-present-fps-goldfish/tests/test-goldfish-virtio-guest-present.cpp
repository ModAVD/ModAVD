// Copyright 2026 ModAVD contributors.
// SPDX-License-Identifier: Apache-2.0

#include "goldfish/display/guest_present_meter.h"

#include <cassert>
#include <chrono>
#include <cstdio>

using namespace std::chrono;
using goldfish::display::GuestPresentMeter;

int main() {
    const auto start = GuestPresentMeter::Clock::time_point{} + minutes(1);
    const auto unknown = GOLDFISH_GUEST_PRESENT_FPS_UNKNOWN;
    GuestPresentMeter meter;
    assert(meter.Read(start) == unknown);
    for (int i = 0; i < 60; ++i) meter.Record(start + microseconds(i * 1000000 / 60));
    assert(meter.Read(start + milliseconds(999)) == unknown);
    meter.Record(start + seconds(1));
    assert(meter.Read(start + seconds(1)) == 60);
    // Nine frames from a partial bucket are not a new FPS sample.
    for (int i = 1; i < 9; ++i) meter.Record(start + seconds(1) + milliseconds(10 * i));
    const auto last = start + milliseconds(1080);
    assert(meter.Read(last + microseconds(999999)) == 60);
    assert(meter.Read(last + seconds(1)) == 0);
    assert(meter.Read(last + hours(3)) == 0);

    const auto resume = start + hours(4);
    for (int i = 0; i < 48; ++i) {
        const auto now = resume + microseconds(i * 1000000 / 48);
        meter.Record(now);
        assert(meter.Read(now) == 0);
    }
    meter.Record(resume + seconds(1));
    assert(meter.Read(resume + seconds(1)) == 48);
    // A stream that never polled during a second pause must not publish the
    // prior one-frame bucket at the first recovered present.
    meter.Record(resume + seconds(8));
    assert(meter.Read(resume + seconds(8)) == 0);

    GuestPresentMeter lone;
    lone.Record(start);
    lone.Record(start + seconds(2));
    assert(lone.Read(start + seconds(4)) == unknown);

    // Bursts with gaps under a second never trip the idle reset. A window that
    // only closes at 1.5 s reports presents per second, not the raw count.
    GuestPresentMeter uneven;
    for (int i = 0; i < 6; ++i) uneven.Record(start + milliseconds(150 * i));
    uneven.Record(start + milliseconds(1500));
    assert(uneven.Read(start + milliseconds(1500)) == 4);
    // 55 presents in 0.9 s, then 0.9 s of silence, repeated: about 31, not 55.
    GuestPresentMeter bursty;
    for (int cycle = 0; cycle < 3; ++cycle) {
        const auto base = start + milliseconds(1800 * cycle);
        for (int i = 0; i < 55; ++i) bursty.Record(base + microseconds(i * 900000 / 55));
    }
    assert(bursty.Read(start + milliseconds(4500)) == 31);

    assert(goldfish_read_primary_guest_present_fps() == unknown);
    goldfish_record_primary_guest_present();
    assert(goldfish_read_primary_guest_present_fps() == unknown);
    std::puts("60FPS -> 0FPS -> 48FPS; startup, exact idle boundary, first-frame recovery, C ABI: PASS");
}
