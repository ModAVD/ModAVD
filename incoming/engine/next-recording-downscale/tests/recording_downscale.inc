// Append to screen_recording_impl_test.cc in a disposable Goldfish checkout.
#include <algorithm>
#include <cstring>
#include <vector>

#include "absl/types/span.h"
extern "C" {
#include "pixman.h"
}

#include "goldfish/display/cpu_slot_storage.h"
#include "goldfish/display/frame.h"
#include "goldfish/display/slot_storage.h"

namespace android::emulation::control::incubating {
namespace {

// A generic slot may discover an error after starting to write.
class PartialRgbSlot final : public ::goldfish::display::Slot {
  public:
    explicit PartialRgbSlot(int& calls) : calls_(calls) {}
    ::goldfish::display::Dimensions size() const override { return {12, 8}; }

  protected:
    absl::Status DoReadInto(const ::goldfish::display::ReadRequest&,
                            const ::goldfish::display::ReadTarget& dst) const override {
        auto rgb = std::get<::goldfish::display::Rgb888Target>(dst).plane.data;
        std::memset(rgb.data(), 0xCD, rgb.size() / 2);
        ++calls_;
        return absl::UnavailableError("Interrupted after half the frame");
    }

  private:
    int& calls_;
};

}  // namespace

TEST_F(ScreenRecordingServiceImplTest, FailedPartialDownscalePreservesEveryPreviousPixel) {
    namespace gd = ::goldfish::display;
    auto display = std::make_shared<gd::test::FakePixmanDisplay>(
            loop.get(), 1, static_cast<::pixman_image_t*>(nullptr));
    const auto& frames = gd::DisplayTestPeer::frames(*display);
    ASSERT_NE(frames, nullptr);
    ScreenRecordingFrameGenerator generator(display);
    std::vector<uint8_t> pixels(6 * 4 * 3, 0xEE);
    frames->PublishFrame(gd::SlotLease(std::make_unique<TestRgbSlot>(
                                 gd::Dimensions{6, 4}, 0x5A)), absl::Now());
    generator(pixels.data(), 6, 4, 0, 0.0);
    const auto id = generator.LastFrameId();
    ASSERT_NE(id, 0U);
    ASSERT_EQ(pixels, std::vector<uint8_t>(pixels.size(), 0x5A));

    int calls = 0;
    frames->PublishFrame(gd::SlotLease(std::make_unique<PartialRgbSlot>(calls)), absl::Now());
    generator(pixels.data(), 6, 4, 1, 0.04);
    EXPECT_EQ(calls, 1);
    EXPECT_GE(generator.BufferedBytes(), pixels.size());
    EXPECT_EQ(generator.LastFrameId(), id);
    EXPECT_EQ(pixels, std::vector<uint8_t>(pixels.size(), 0x5A));

    ScreenRecordingFrameGenerator first(display);
    first(pixels.data(), 6, 4, 0, 0.0);
    EXPECT_EQ(calls, 2);
    EXPECT_GE(first.BufferedBytes(), pixels.size());
    EXPECT_EQ(first.LastFrameId(), 0U);
    EXPECT_EQ(pixels, std::vector<uint8_t>(pixels.size(), 0U));
}

TEST_F(ScreenRecordingServiceImplTest, CpuDownscaleMatchesStagedRgbAndReleasesScratch) {
    namespace gd = ::goldfish::display;
    struct Case {
        gd::Dimensions src;
        gd::Dimensions dst;
    };
    const Case cases[] = {
        {{5, 9}, {7, 4}},          // Horizontal borders.
        {{11, 9}, {7, 5}},         // Odd, both axes downscaled.
        {{12, 3}, {6, 6}},         // Vertical borders, odd remainder.
        {{12, 4}, {6, 4}},         // Width only.
        {{7, 10}, {7, 5}},         // Height only.
        {{1, 7}, {1, 3}},          // ScaleColumn.
        {{3, 5}, {1, 1}},
        {{7, 5}, {7, 5}},          // Unchanged geometry.
        {{1920, 1080}, {1280, 720}},
    };
    auto display = std::make_shared<gd::test::FakePixmanDisplay>(
            loop.get(), 1, static_cast<::pixman_image_t*>(nullptr));
    const auto& frames = gd::DisplayTestPeer::frames(*display);
    ASSERT_NE(frames, nullptr);
    ScreenRecordingFrameGenerator generator(display);
    gd::CpuSlotStorage storage;
    for (const auto& c : cases) {
        for (const bool bgr : {false, true}) {
            SCOPED_TRACE(::testing::Message() << c.src.width << "x" << c.src.height
                                              << " -> " << c.dst.width << "x" << c.dst.height
                                              << " bgr=" << bgr);
            const size_t stride = static_cast<size_t>(c.src.width) * 4 + 12;
            std::vector<uint8_t> source(stride * c.src.height, 0xEF);
            for (uint32_t y = 0; y < c.src.height; ++y) {
                for (uint32_t x = 0; x < c.src.width; ++x) {
                    auto* p = source.data() + y * stride + x * 4;
                    p[bgr ? 2 : 0] = 23;
                    p[1] = static_cast<uint8_t>(x * 17 + y * 31);
                    p[bgr ? 0 : 2] = 211;
                    p[3] = static_cast<uint8_t>(x ^ y);
                }
            }
            auto slot = storage.Allocate(c.src);
            ASSERT_TRUE(slot.ok()) << slot.status();
            bool captured = false;
            storage.Capture(**slot,
                            {.data = source.data(),
                             .dimensions = c.src,
                             .stride = stride,
                             .pixman_format = static_cast<uint32_t>(
                                     bgr ? PIXMAN_a8r8g8b8 : PIXMAN_x8b8g8r8)},
                            [&](gd::CaptureResult r) { captured = r.status.ok(); });
            ASSERT_TRUE(captured);

            // Preserve the original tightly packed read and centered, black-bordered copy as oracle.
            const gd::Dimensions fit{std::min(c.src.width, c.dst.width),
                                     std::min(c.src.height, c.dst.height)};
            std::vector<uint8_t> packed(static_cast<size_t>(fit.width) * fit.height * 3);
            const gd::Rgb888Target target{.plane = {.data = absl::MakeSpan(packed)}};
            ASSERT_TRUE((*slot)->ReadInto({.output = fit}, target).ok());
            ASSERT_LT(packed[0], packed[2]);
            std::vector<uint8_t> expected(static_cast<size_t>(c.dst.width) * c.dst.height * 3, 0);
            const size_t offset_x = (c.dst.width - fit.width) / 2;
            const size_t offset_y = (c.dst.height - fit.height) / 2;
            for (uint32_t y = 0; y < fit.height; ++y) {
                std::memcpy(expected.data() + ((offset_y + y) * c.dst.width + offset_x) * 3,
                            packed.data() + static_cast<size_t>(y) * fit.width * 3, fit.width * 3);
            }
            frames->PublishFrame(gd::SlotLease(std::move(*slot)), absl::Now());
            std::vector<uint8_t> guarded(expected.size() + 2, 0xA7);
            generator(guarded.data() + 1, c.dst.width, c.dst.height, 0, 0.0);
            const auto id = generator.LastFrameId();
            ASSERT_NE(id, 0U);
            ASSERT_TRUE(std::equal(expected.begin(), expected.end(), guarded.begin() + 1));
            if (fit == c.dst) {
                EXPECT_EQ(generator.BufferedBytes(), 0U);
            } else {
                EXPECT_GE(generator.BufferedBytes(), packed.size());
            }
            generator(guarded.data() + 1, c.dst.width, c.dst.height, 1, 0.04);
            EXPECT_EQ(generator.LastFrameId(), id);
            EXPECT_TRUE(std::equal(expected.begin(), expected.end(), guarded.begin() + 1));
            EXPECT_EQ(guarded.front(), 0xA7);
            EXPECT_EQ(guarded.back(), 0xA7);
        }
    }
}

}  // namespace android::emulation::control::incubating
