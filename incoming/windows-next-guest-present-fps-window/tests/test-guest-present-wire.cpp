// Copyright 2026 ModAVD contributors.
// SPDX-License-Identifier: Apache-2.0

#include "guest-present-fps-wire.h"

#include <cassert>
#include <cstdio>
#include <string>

int main() {
    using namespace guest_present_fps_wire;
    const std::string prefix(kPrefix);
    assert(!decode(true, prefix + "60"));
    assert(!decode(false, ""));
    assert(!decode(false, prefix));
    assert(!decode(false, prefix + "-1"));
    assert(!decode(false, prefix + "75x"));
    assert(!decode(false, prefix + "10000"));
    assert(!decode(false, "modavd.guest-present-fps.v2:48"));
    assert(decode(false, prefix + "9999") == 9999);

    int actual = kUnknownRate;
    auto apply = [&](bool has_format, const std::string& payload) {
        if (const auto sample = decode(has_format, payload)) actual = *sample;
    };
    assert(actual < 0);
    apply(false, prefix + "60");
    assert(actual == 60);
    apply(false, prefix + "0");
    assert(actual == 0);
    apply(true, prefix + "60");
    apply(false, "");
    assert(actual == 0);
    apply(false, prefix + "48");
    assert(actual == 48);
    actual = kUnknownRate;  // Connection teardown or reconnect.
    apply(false, prefix + "0");
    assert(actual == 0);
    std::puts("v1 decode, unknown/reconnect, 60 -> 0 -> 48, pixel isolation, supported range: PASS");
}
