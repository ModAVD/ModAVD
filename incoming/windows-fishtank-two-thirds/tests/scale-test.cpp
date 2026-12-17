// Compare with the original three-plane filter for 1/2 < dst/src < 1.
// Build with the same compiler flags and libyuv as ui-frame-scaler.
#include "android/skin/qt/frame-scaler.h"

#include <libyuv.h>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <random>
#include <vector>

using android::skin::FrameScaler;

struct Reference {
    std::vector<uint8_t> before[3], after[3];
    void scale(const uint8_t* src, int ss, int w, int h,
               uint8_t* dst, int ds, int dw, int dh) {
        for (int c = 0; c != 3; ++c) {
            before[c].resize(w * h);
            after[c].resize(dw * dh);
        }
        libyuv::SplitARGBPlane(src, ss, before[0].data(), w, before[1].data(), w,
                               before[2].data(), w, nullptr, 0, w, h);
        for (int c = 0; c != 3; ++c) {
            libyuv::ScalePlane(before[c].data(), w, w, h, after[c].data(), dw,
                               dw, dh, libyuv::kFilterBilinear);
        }
        libyuv::MergeARGBPlane(after[0].data(), dw, after[1].data(), dw,
                               after[2].data(), dw, nullptr, 0, dst, ds, dw, dh);
    }
};

static double percentile(std::vector<double> values, int p) {
    std::sort(values.begin(), values.end());
    return values[(p * values.size() + 99) / 100 - 1];
}

static void check(int w, int h, int dw, int dh, int pad, bool benchmark) {
    const int ss = 4 * w + pad, ds = 4 * dw + 2 * pad;
    const int offset = pad ? 1 : 0;
    std::vector<uint8_t> input(offset + ss * h);
    std::vector<uint8_t> expected(offset + ds * dh, 0x5a);
    std::vector<uint8_t> actual = expected;
    Reference reference;
    FrameScaler candidate;
    std::mt19937 rng(w * 123u + h + pad);
    const auto run = [&](int mode) {
        if (mode == 0) {
            reference.scale(input.data() + offset, ss, w, h,
                            expected.data() + offset, ds, dw, dh);
        } else if (!candidate.scale(input.data() + offset, ss, w, h,
                                    actual.data() + offset, ds, dw, dh)) {
            std::abort();
        }
    };
    // Constant colours, saturated channels, arbitrary alpha, then random.
    for (int trial = 0; trial < 4; ++trial) {
        for (size_t i = 0; i < input.size(); ++i) {
            input[i] = trial == 0 ? 250 : trial == 1 ? (i & 4 ? 255 : 0)
                                                    : static_cast<uint8_t>(rng());
        }
        run(0);
        run(1);
        if (actual != expected) {
            const auto i = std::mismatch(actual.begin(), actual.end(), expected.begin()).first
                           - actual.begin();
            std::fprintf(stderr, "%dx%d -> %dx%d, pad=%d, byte %zu: %d vs %d\n",
                         w, h, dw, dh, pad, static_cast<size_t>(i), actual[i], expected[i]);
            std::exit(1);
        }
    }
    if (!benchmark) return;
    for (int i = 0; i < 12; ++i) {
        run(0);
        run(1);
    }
    std::vector<double> samples[2];
    for (int round = 0; round < 10; ++round) {
        for (int phase = 0; phase < 2; ++phase) {
            const int mode = (phase + round) & 1;
            for (int i = 0; i < 16; ++i) {
                using Clock = std::chrono::steady_clock;
                const auto start = Clock::now();
                run(mode);
                const auto end = Clock::now();
                samples[mode].push_back(std::chrono::duration<double, std::milli>(end - start).count());
            }
        }
    }
    std::printf("%dx%d -> %dx%d CPU scale only (n=160 each), P50/P95 ms: "
                "%.3f/%.3f -> %.3f/%.3f\n",
                w, h, dw, dh, percentile(samples[0], 50), percentile(samples[0], 95),
                percentile(samples[1], 50), percentile(samples[1], 95));
}

int main() {
    libyuv::MaskCpuFlags(1);  // Scalar oracle for small, deliberately misaligned test rows.
    for (int blocks = 1; blocks <= 24; ++blocks) {
        for (int rows : {1, 2, 7, 16}) {
            for (int pad : {0, 1, 4, 17})
                check(6 * blocks, 3 * rows, 4 * blocks, 2 * rows, pad, false);
        }
    }
    // An incomplete SIMD group or a non-exact scale must stay on the old path.
    check(9, 9, 6, 6, 0, false);
    check(1279, 719, 853, 480, 5, false);
    libyuv::MaskCpuFlags(-1);  // Restore native SIMD before the performance runs.
    check(1280, 720, 853, 480, 0, false);
    check(1920, 1080, 1279, 720, 0, false);
    check(1920, 1080, 1280, 719, 0, false);
    check(1920, 1080, 1280, 720, 0, true);
    check(1080, 1920, 720, 1280, 0, true);
    check(1440, 810, 960, 540, 0, true);
    std::puts("PASS: byte-for-byte pixel and padding comparisons");
}
