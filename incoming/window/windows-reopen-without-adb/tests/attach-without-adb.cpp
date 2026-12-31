// Copyright 2026 qiyinxi. SPDX-License-Identifier: Apache-2.0
// A window that opens while adb does not reach a running guest (ModAVD#1081).
// Compile with the include paths of aemu-ui-qt and aemu-ui-window and assertions, link Qt6 Core and Gui.
#include "android/guest-state.h"
#include "android/skin/qt/fishtank-presentation.h"

#include <QCoreApplication>
#include <cassert>
#include <cstdio>

#ifdef NDEBUG
#error Compile this test with assertions enabled.
#endif

namespace {

using android::AttachWithoutAdb;
using android::guestSaysUp;

const QRect kArea(0, 0, 1280, 720);
constexpr const char* kUp = " boot=1 ss=612 down=0 bootid=1f0c";

// A frame arrives; true when it is shown, as in showFishtankFrame().
bool frame(FishtankView& view, uint64_t captured) {
    std::string pixels(4 * 2 * 3, 'x');
    view.pending.push(4, 2, 0, captured, &pixels, nullptr);
    if (!view.pending.take(&view.current) || !view.connected()) return false;
    if (view.display >= 0 && !view.accepts(captured) && !view.resumes(captured) &&
        !view.holds(captured)) {
        return false;
    }
    if (view.display >= 0) view.fresh = true;
    view.content = view.hitArea(kArea, kArea, view.display);
    return true;
}

// One question to the guest, and what adb does if it is asked after it.
struct Round {
    const char* answer;
    bool adbReaches;
};

struct Outcome {
    int waitedMs;  // from the opening to the last question
    bool released;
    bool operator==(const Outcome&) const = default;
};

// The rounds as LeanRotateControl runs them, without the time each one takes.
Outcome run(std::initializer_list<Round> rounds) {
    AttachWithoutAdb waiting;
    int waited = 0;
    int next = 0;
    for (const Round& round : rounds) {
        waited += next;
        if (waiting.guestAnswered(round.answer) &&
            waiting.adbAnswered(round.adbReaches)) {
            return {waited, true};
        }
        next = waiting.askAgainMs();
    }
    return {waited, false};
}

}  // namespace

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    {
        assert(guestSaysUp(kUp));
        assert(guestSaysUp(" boot=1 ss=612 down=0\r"));
        assert(!guestSaysUp(""));
        assert(!guestSaysUp(" boot=0 ss=612 down=0"));  // still booting
        assert(!guestSaysUp(" boot=1 ss=0 down=0"));    // no framework
        assert(!guestSaysUp(" boot=1 ss= down=0"));
        assert(!guestSaysUp(" boot=1 ss=612 down=1"));  // shutting down
        assert(!guestSaysUp(" boot=1 ss=612"));         // an older guest program
        assert(!guestSaysUp(" boot=10 ss=612 down=0"));
    }
    {
        // While Android boots adb is not asked, and nothing is counted.
        AttachWithoutAdb waiting;
        for (int i = 0; i < 10; ++i) {
            assert(!waiting.guestAnswered(" boot=0 ss=612 down=0"));
        }
        for (int i = 1; i < AttachWithoutAdb::kMisses; ++i) {
            assert(waiting.guestAnswered(kUp) && !waiting.adbAnswered(false));
        }
        assert(waiting.guestAnswered(kUp) && waiting.adbAnswered(false));
    }
    {
        // An adb that reaches the guest starts the count over, and so does a
        // guest that no longer says it is up, or does not answer.
        AttachWithoutAdb waiting;
        for (const char* interruption : {"reached", "down", "silent"}) {
            for (int i = 1; i < AttachWithoutAdb::kMisses; ++i) {
                assert(!waiting.adbAnswered(false));
            }
            if (std::string(interruption) == "reached") {
                assert(!waiting.adbAnswered(true));
            } else if (std::string(interruption) == "down") {
                assert(!waiting.guestAnswered(" boot=1 ss=612 down=1"));
            } else {
                assert(!waiting.guestAnswered(""));
            }
        }
        assert(!waiting.adbAnswered(false));
    }
    {
        const char* booting = " boot=0 ss=612 down=0";
        // A cold boot: seldom until Android is up, soon after, and adb gets
        // there before the window gives up on it.
        assert((run({{"", false},
                     {booting, false},
                     {booting, false},
                     {kUp, false},
                     {kUp, true}}) == Outcome{32000, false}));
        // A window reopened while adbd is down: released after four seconds.
        assert((run({{kUp, false}, {kUp, false}, {kUp, false}}) ==
                Outcome{4000, true}));
    }
    {
        // The stream runs and no observer has spoken: a picture, no input.
        FishtankView view;
        assert(frame(view, 100) && !view.ready() && !view.fresh);
        // openWithoutAdb(): the frame on the screen is placed where it is, so a
        // still screen can be touched.
        assert(view.hold(3));
        view.invalidate();
        assert(!view.ready());
        assert(view.holds(view.current.captured));
        view.fresh = true;  // presentFishtankFrame()
        view.content = view.hitArea(kArea, kArea, 3);
        assert(view.ready() && view.held && view.display == 3);
        assert(frame(view, 200) && view.ready());
        assert(!frame(view, 50));
        // adb is back and the observer says where Android is.
        view.turn(0);
        view.invalidate();
        assert(!view.held && !frame(view, 300) && !view.ready());
    }
    {
        // No frame yet when it opens: the first one is taken.
        FishtankView view;
        assert(view.hold(0));
        view.invalidate();
        assert(!view.holds(view.current.captured) && !view.ready());
        assert(frame(view, 10) && view.ready());
    }
    std::puts("ok");
}
