// Copyright 2026 qiyinxi
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
// http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.
#include "android/next-title-bar-logic.h"

#include "android/lean-title-bar-logic.h"

#include <gtest/gtest.h>

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <string>

namespace nb = android::next_title_bar;

namespace {

// What the buttons of an instance with sound, back and home take.
int buttonsWidth(int window) {
    const nb::Buttons b = nb::buttonsFor(window);
    return (1 + b.volume + b.back + b.home) * b.tool + b.divider + 3 * b.window;
}

int roomFor(int window) {
    return window - buttonsWidth(window) - nb::kDragRoom - nb::kMargin;
}

int tabsWidth(const nb::Tabs& tabs, int count) {
    return tabs.shown * tabs.width + (tabs.shown - 1) * nb::kTabGap +
           (tabs.shown < count ? nb::kTabGap + nb::kOverflow : 0);
}

double luminance(const std::string& color) {
    double sum = 0;
    const double weight[] = {0.2126, 0.7152, 0.0722};
    for (int i = 0; i < 3; ++i) {
        const double c = std::strtol(color.substr(1 + 2 * i, 2).c_str(), nullptr, 16) / 255.0;
        sum += weight[i] * (c <= 0.04045 ? c / 12.92 : std::pow((c + 0.055) / 1.055, 2.4));
    }
    return sum;
}

double contrast(const char* a, const char* b) {
    const double x = luminance(a), y = luminance(b);
    return (std::max(x, y) + 0.05) / (std::min(x, y) + 0.05);
}

}  // namespace

TEST(NextTitleBarLogic, WholePixelsAtTheUsualScales) {
    for (int percent : {100, 125, 150, 175, 200, 225, 250}) {
        EXPECT_EQ(nb::kHeight * percent % 100, 0) << percent;
    }
}

TEST(NextTitleBarLogic, ButtonsGoIntoTheMenuOneByOne) {
    const auto shown = [](int window) {
        const nb::Buttons b = nb::buttonsFor(window);
        return std::string(b.volume ? "volume " : "") + (b.back ? "back " : "") +
               (b.home ? "home " : "");
    };
    EXPECT_EQ(shown(1280), "volume back home ");
    EXPECT_EQ(shown(560), "volume back home ");
    EXPECT_EQ(shown(559), "back home ");
    EXPECT_EQ(shown(360), "back home ");
    EXPECT_EQ(shown(359), "back ");
    EXPECT_EQ(shown(324), "back ");
    EXPECT_EQ(shown(323), "");
    EXPECT_TRUE(nb::buttonsFor(560).stopName);
    EXPECT_FALSE(nb::buttonsFor(559).stopName);
}

TEST(NextTitleBarLogic, ButtonsAreNeverSqueezed) {
    for (int window = 200; window <= 2560; ++window) {
        const nb::Buttons b = nb::buttonsFor(window);
        EXPECT_GE(b.tool, 36) << window;
        EXPECT_GE(b.window, 40) << window;
        EXPECT_LT(buttonsWidth(window), window) << window;
    }
    // A portrait window on a 200 % screen: room for a short name.
    EXPECT_EQ(roomFor(360), 100);
}

TEST(NextTitleBarLogic, PortraitWindowsHaveOneTab) {
    for (int room : {60, 100, 220, 900}) {
        for (int count : {1, 2, 9}) {
            EXPECT_TRUE(nb::tabsFor(room, count, true).single);
        }
    }
}

TEST(NextTitleBarLogic, TabsShareTheRoomEvenly) {
    // As wide as they get.
    EXPECT_EQ(nb::tabsFor(1000, 3, false).width, nb::kTabMax);
    // 640 logical pixels, 1280 x 720 on a 200 % screen, with two apps.
    const nb::Tabs tabs = nb::tabsFor(roomFor(640), 3, false);
    EXPECT_FALSE(tabs.single);
    EXPECT_EQ(tabs.shown, 3);
    EXPECT_EQ(tabs.width, (roomFor(640) - 2 * nb::kTabGap) / 3);
    // Exactly the narrowest.
    EXPECT_EQ(nb::tabsFor(3 * 96 + 2 * 4, 3, false).shown, 3);
    EXPECT_EQ(nb::tabsFor(3 * 96 + 2 * 4, 3, false).width, 96);
    EXPECT_EQ(nb::tabsFor(3 * 96 + 2 * 4 - 1, 3, false).shown, 2);
}

TEST(NextTitleBarLogic, TabsNeverLeaveTheirRoom) {
    for (int window = 200; window <= 2560; ++window) {
        const int room = std::max(0, roomFor(window));
        for (int count = 1; count <= 20; ++count) {
            const nb::Tabs tabs = nb::tabsFor(room, count, false);
            if (tabs.single) {
                // Only where two tabs, and the arrow for the others, do not fit.
                EXPECT_GT(count, 1) << window;
                EXPECT_LT(room, 2 * nb::kTabMin + nb::kTabGap +
                                        (count > 2 ? nb::kTabGap + nb::kOverflow : 0))
                        << window << " " << count;
                continue;
            }
            EXPECT_LE(tabsWidth(tabs, count), room) << window << " " << count;
            EXPECT_LE(tabs.width, nb::kTabMax);
            EXPECT_GE(tabs.shown, std::min(count, 2));
            if (count > 1) {
                EXPECT_GE(tabs.width, nb::kTabMin) << window << " " << count;
            }
        }
    }
}

TEST(NextTitleBarLogic, NothingFitsNowhere) {
    EXPECT_EQ(nb::tabsFor(0, 1, false).width, 0);
    EXPECT_EQ(nb::tabsFor(0, 0, false).shown, 1);
}

TEST(NextTitleBarLogic, TextCanBeRead) {
    for (bool dark : {false, true}) {
        const auto& p = android::lean_title_bar::palette(dark);
        const auto& c = nb::colors(dark);
        // Text and icons at rest, under the mouse and pressed.
        EXPECT_GE(contrast(c.quiet, p.background), 4.5);
        EXPECT_GE(contrast(c.quiet, p.hover), 4.5);
        EXPECT_GE(contrast(p.text, p.pressed), 4.5);
        EXPECT_GE(contrast(p.text, p.divider), 4.5);
        EXPECT_GE(contrast(p.text, c.tab), 4.5);
        EXPECT_GE(contrast(c.note, c.panel), 4.5);
        EXPECT_GE(contrast(c.note, c.panelHover), 4.5);
        EXPECT_GE(contrast(c.accentText, p.background), 4.5);
        // The slider on its panel.
        EXPECT_GE(contrast(c.slider, c.panel), 3.0);
    }
}
