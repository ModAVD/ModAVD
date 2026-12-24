// SPDX-License-Identifier: Apache-2.0
#include "display_slots.h"
#include "fishtank-rgb.h"

#include <algorithm>
#include <atomic>
#include <cassert>
#include <cstdio>
#include <string>
#include <thread>
#include <vector>

using android::emulation::control::DisplaySlots;
using fishtank::RgbSlots;

enum class Result { Copied, Replaced, Unsupported };
struct Reader : RgbSlots {
    using RgbSlots::RgbSlots;
    Result read(int w, int h, std::string* bytes) {
        int64_t t = RgbSlots::ticketOf(*bytes);
        if (t <= 0) return Result::Unsupported;
        if (RgbSlots::read(w, h, t, [&](const char* pixels) {
                bytes->assign(pixels, size_t(w) * h * 3);
        })) return Result::Copied;
        return Result::Replaced;
    }
};

static std::string ticket(int64_t value) {
    return std::string(reinterpret_cast<const char*>(&value), sizeof(value));
}

int main() {
    static_assert(DisplaySlots::kHeader == RgbSlots::kHeader);
    constexpr int width = 127, height = 63, size = width * height * 3;
    std::vector<int64_t> mem(2 + (2 * size + 7) / 8);
    DisplaySlots writer(mem.data(), size);
    Reader reader(mem.data(), size);
    auto write = [&](int n) {
        auto* pixels = writer.Reserve(size);
        assert(pixels);
        std::fill_n(pixels, size, static_cast<uint8_t>(n));
        return writer.Publish();
    };
    assert(!writer.Reserve(size + 1) && !writer.Reserve(0));
    std::string legacy;
    assert(reader.read(width, height, &legacy) == Result::Unsupported);
    auto old = ticket(write(1));
    auto newer = ticket(write(2));
    auto last = ticket(write(3));
    assert(reader.read(width, height, &old) == Result::Replaced);
    assert(reader.read(height, width, &newer) == Result::Copied);
    assert(reader.read(width, height, &last) == Result::Copied);
    assert(newer == std::string(size, 2));
    assert(last == std::string(size, 3));
    auto invalid = ticket(-1);
    assert(reader.read(width, height, &invalid) == Result::Unsupported);
    invalid = ticket(3);
    assert(reader.read(height, width + 1, &invalid) == Result::Replaced);
    assert(reader.read(-1, width, &invalid) == Result::Replaced);
    // A stalled reader keeps one slot, the writer can still send the last
    // static frame. The old bytes cannot be replaced until the release.
    auto held = write(4);
    int index = held & 1;
    assert(_InterlockedCompareExchange64(&mem[index], -1, held) == held);
    int64_t current;
    for (int n = 5; n < 100; ++n) {
        current = write(n);
        assert((current & 1) != index);
    }
    assert(std::string(reinterpret_cast<char*>(mem.data() + 2) + index * size,
                       size) == std::string(size, 4));
    _InterlockedExchange64(&mem[index], 0);
    auto end = ticket(current);
    assert(reader.read(height, width, &end) == Result::Copied);
    assert(end == std::string(size, 99));

    // Reordered / delayed deliveries. Validate every returned byte while the
    // writer competes for both slots. Ticket high bits are the write number.
    std::atomic<int64_t> latest{0};
    constexpr int rounds = 50000;
    std::thread producer([&] {
        for (int n = 100; n <= rounds; ++n) {
            auto* data = writer.Reserve(size);
            while (!data) data = writer.Reserve(size);
            std::fill_n(data, size, static_cast<uint8_t>(n));
            latest.store(writer.Publish());
            if (n % 17 == 0) std::this_thread::yield();
        }
    });
    int got = 0, dropped = 0;
    int64_t consumed = 0;
    while (consumed < rounds) {
        auto t = latest.load();
        if ((t >> 1) <= consumed) continue;
        auto bytes = ticket(t);
        consumed = t >> 1;
        const auto result = reader.read(width, height, &bytes);
        if (result == Result::Replaced) {
            ++dropped;
        } else {
            assert(result == Result::Copied && bytes.size() == size);
            assert(std::all_of(bytes.begin(), bytes.end(), [&](char v) {
                return uint8_t(v) == uint8_t(consumed);
            }));
            ++got;
        }
    }
    producer.join();
    assert(got && consumed == rounds);
    std::printf("writes=%d copied=%d superseded_before_read=%d final=%lld intact\n",
                rounds, got, dropped, consumed);
}
