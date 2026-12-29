// SPDX-License-Identifier: Apache-2.0
#include "android/skin/qt/host-frame-rate-badge.h"
#include <gtest/gtest.h>

using android::skin::HostFrameRateBadge;

TEST(HostFrameRateBadgeTest, UsesRealSubmissionCountsAndResets) {
    using namespace std::chrono_literals;
    HostFrameRateBadge badge;
    const auto start = HostFrameRateBadge::Clock::time_point{} + 1s;
    badge.reset(start);
    badge.countPresented(142);
    EXPECT_FALSE(badge.sample(start+500ms).has_value());
    ASSERT_EQ(badge.sample(start+1s),142);
    EXPECT_EQ(HostFrameRateBadge::text(113,142),QStringLiteral("FPS113(142)"));
    EXPECT_EQ(HostFrameRateBadge::text(-1,142),QStringLiteral("FPS?(142)"));
    badge.countPresented(60);
    EXPECT_EQ(badge.sample(start+2s),60);
    EXPECT_FALSE(badge.sample(start+5s).has_value());
    badge.countPresented(96);
    EXPECT_EQ(badge.sample(start+6s),96);
}
