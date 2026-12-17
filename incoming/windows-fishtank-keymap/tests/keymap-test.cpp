// Copyright 2026 qiyinxi
// SPDX-License-Identifier: Apache-2.0

// Compile this instead of user_event_agent_unittest.cpp in fishtank_unittests
// on the patched QEMU tree. Reuse the existing capturing writer and tests.
#include "android/android-ui/apps/fishtank/agents/user_event_agent_unittest.cpp"

#include <functional>
#include "android/android-ui/apps/fishtank/agents/keymap_vm_state.h"
#include "android/skin/linux_keycodes.h"

using android::emulation::control::KeyboardEvent;
using android::fishtank::KeymapVmState;

// The wire scan stays KEY_ESC; the Android Next guest layout delivers Back.
TEST_F(UserEventAgentTest, KeymapGuestKeyPreservesWireScanAndEdges) {
    ASSERT_NE(mAgent->hasKeymapKeyboard, nullptr);
    ASSERT_NE(mAgent->sendKeymapGuestKey, nullptr);
    ASSERT_TRUE(mAgent->hasKeymapKeyboard());
    mAgent->sendKeymapGuestKey(LINUX_KEY_ESC, true);
    SkinEvent tap = {};
    tap.type = kEventTouchBegin;
    tap.u.multi_touch_point.id = 3;
    tap.u.multi_touch_point.x = 100;
    tap.u.multi_touch_point.y = 250;
    tap.u.multi_touch_point.pressure = 200;
    mAgent->sendTouchEvents(&tap, 0);
    tap.type = kEventTouchEnd;
    tap.u.multi_touch_point.pressure = 0;
    mAgent->sendTouchEvents(&tap, 0);
    mAgent->sendKeymapGuestKey(LINUX_KEY_ESC, false);

    const auto& events = mCapturingWriter->captured;
    ASSERT_EQ(events.size(), 4u);
    for (int i : {0, 3}) {
        ASSERT_TRUE(events[i].has_key_event());
        EXPECT_EQ(events[i].key_event().codetype(), KeyboardEvent::Evdev);
        EXPECT_EQ(events[i].key_event().keycode(), LINUX_KEY_ESC);
        EXPECT_EQ(events[i].key_event().eventtype(),
                  i ? KeyboardEvent::keyup : KeyboardEvent::keydown);
    }
    for (int i : {1, 2}) {
        ASSERT_TRUE(events[i].has_touch_event());
        EXPECT_EQ(events[i].touch_event().display(), 0);
        ASSERT_EQ(events[i].touch_event().touches_size(), 1);
        const auto& touch = events[i].touch_event().touches(0);
        EXPECT_EQ(touch.identifier(), 3);
        EXPECT_EQ(touch.x(), 100);
        EXPECT_EQ(touch.y(), 250);
        EXPECT_EQ(touch.pressure(), i == 1 ? 200 : 0);
    }
}

TEST_F(UserEventAgentTest, KeymapDoesNotInjectOtherKeysOrWriteWhenDisconnected) {
    ASSERT_NE(mAgent->hasKeymapKeyboard, nullptr);
    ASSERT_NE(mAgent->sendKeymapGuestKey, nullptr);
    mAgent->sendKeymapGuestKey(LINUX_KEY_BACK, true);
    mAgent->sendKeymapGuestKey(0x400 | LINUX_KEY_ESC, false);
    EXPECT_TRUE(mCapturingWriter->captured.empty());
    initializeGrpcUserEventAgent(nullptr);
    EXPECT_FALSE(mAgent->hasKeymapKeyboard());
    mAgent->sendKeymapGuestKey(LINUX_KEY_ESC, true);
    EXPECT_TRUE(mCapturingWriter->captured.empty());
}

TEST_F(UserEventAgentTest, KeymapRequiresAnInputWriter) {
    ASSERT_NE(mAgent->hasKeymapKeyboard, nullptr);
    ASSERT_NE(mAgent->sendKeymapGuestKey, nullptr);
    EXPECT_CALL(mMockClient, asyncInputEventWriter())
            .WillRepeatedly(testing::Return(nullptr));
    EXPECT_FALSE(mAgent->hasKeymapKeyboard());
    mAgent->sendKeymapGuestKey(LINUX_KEY_ESC, true);
    EXPECT_TRUE(mCapturingWriter->captured.empty());
}

class TouchReplayTestWriter : public SimpleClientWriter<InputEvent> {
public:
    TouchReplayTestWriter() : SimpleClientWriter<InputEvent>(std::make_shared<grpc::ClientContext>()) {}
    void Write(const InputEvent& message) override { events.push_back(message); }
    std::vector<InputEvent> events;
};

TEST_F(UserEventAgentTest, ReplaysOnlyTheLatestReleasePerTouchOnTheSameWriter) {
    TouchReplayTestWriter writer;
    EXPECT_CALL(mMockClient, asyncInputEventWriter()).WillRepeatedly(testing::Return(&writer));
    setGrpcTouchReplayWindow(1000);
    grpcTouchVmStateChanged(true);
    auto touch = [this](int display, int id, bool down, int x) {
        SkinEvent event = {};
        event.type = down ? kEventTouchBegin : kEventTouchEnd;
        event.u.multi_touch_point.id = id;
        event.u.multi_touch_point.x = x;
        event.u.multi_touch_point.pressure = down ? 100 : 0;
        mAgent->sendTouchEvents(&event, display);
    };
    touch(0, -16, true, 50);
    touch(0, -16, false, 51);
    touch(0, -16, false, 52);  // de-duplicate; retain the last release
    touch(1, -16, true, 100);
    touch(1, -16, false, 101);
    touch(1, -16, true, 102);  // id reused; the old release must stay dead
    grpcTouchVmStateChanged(false);
    touch(1, 7, false, 103);  // release received while already stopped
    ASSERT_EQ(writer.events.size(), 7u);
    grpcTouchVmStateChanged(true);
    ASSERT_EQ(writer.events.size(), 9u);
    const auto& first = writer.events[7].touch_event();
    const auto& second = writer.events[8].touch_event();
    ASSERT_EQ(first.touches_size(), 1);
    ASSERT_EQ(second.touches_size(), 1);
    EXPECT_EQ(first.display(), 0);
    EXPECT_EQ(first.touches(0).identifier(), -16);
    EXPECT_EQ(first.touches(0).x(), 52);
    EXPECT_EQ(first.touches(0).pressure(), 0);
    EXPECT_EQ(second.display(), 1);
    EXPECT_EQ(second.touches(0).identifier(), 7);
    EXPECT_EQ(second.touches(0).pressure(), 0);
    grpcTouchVmStateChanged(true);
    grpcTouchVmStateChanged(false);
    grpcTouchVmStateChanged(true);
    EXPECT_EQ(writer.events.size(), 9u);
}

TEST_F(UserEventAgentTest, DoesNotReplayAcrossWriterChangeOrWithoutTheWatcher) {
    TouchReplayTestWriter writer;
    EXPECT_CALL(mMockClient, asyncInputEventWriter()).WillRepeatedly(testing::Return(&writer));
    SkinEvent event = {};
    event.type = kEventTouchEnd;
    event.u.multi_touch_point.id = 3;
    grpcTouchVmStateChanged(true);  // Default: unmanaged Fishtank is unchanged.
    mAgent->sendTouchEvents(&event, 0);
    grpcTouchVmStateChanged(false);
    grpcTouchVmStateChanged(true);
    ASSERT_EQ(writer.events.size(), 1u);
    setGrpcTouchReplayWindow(1000);
    grpcTouchVmStateChanged(true);
    mAgent->sendTouchEvents(&event, 0);
    grpcTouchVmStateChanged(false);
    TouchReplayTestWriter replacement;
    EXPECT_CALL(mMockClient, asyncInputEventWriter()).WillRepeatedly(testing::Return(&replacement));
    grpcTouchVmStateChanged(true);
    EXPECT_TRUE(replacement.events.empty());
}

TEST(KeymapVmStateTest, SingleFlightExplicitStopsAndConsecutiveFailuresOnly) {
    using Result = KeymapVmState::Result;
    std::function<void(Result)> finish;
    std::vector<bool> changes;
    int calls = 0;
    auto query = [&](auto done) { ++calls; finish = done; };
    auto changed = [&](bool running) { changes.push_back(running); };
    {
        KeymapVmState state;
        state.poll(query, changed);
        state.poll(query, changed);
        EXPECT_EQ(calls, 1);
        EXPECT_TRUE(changes.empty());
        auto reply = [&](Result result) {
            finish(result);
            state.poll(query, changed);
        };
        reply(Result::Failed);
        EXPECT_TRUE(changes.empty());  // never assume running at startup
        reply(Result::Running);
        reply(Result::Failed);
        EXPECT_EQ(changes, (std::vector<bool>{true}));
        reply(Result::Running);  // clears the failure count
        reply(Result::Failed);
        EXPECT_EQ(changes, (std::vector<bool>{true}));
        reply(Result::Stopped);  // real pause still takes effect immediately
        reply(Result::Running);
        reply(Result::Failed);
        reply(Result::Failed);
        reply(Result::Failed);  // reports transitions, not repeated failures
        reply(Result::Running);
        EXPECT_EQ(calls, 12);
        EXPECT_EQ(changes, (std::vector<bool>{true, false, true, false, true}));
    }
    finish(Result::Failed);  // Completion after the window and its timer are gone.
    EXPECT_EQ(changes.size(), 5u);
}
