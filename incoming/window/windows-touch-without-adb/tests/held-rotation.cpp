// Copyright 2026 qiyinxi. SPDX-License-Identifier: Apache-2.0
// The rotation of the picture and the input while the adb observer is gone.
// Compile with the include paths of aemu-ui-qt and assertions, link Qt6 Core and Gui.
#include "android/skin/qt/fishtank-presentation.h"

#include <QCoreApplication>
#include <cassert>
#include <cstdio>

#ifdef NDEBUG
#error Compile this test with assertions enabled.
#endif

namespace {

const QRect kArea(0, 0, 1280, 720);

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

// The observer has confirmed display, and the picture is there.
void settle(FishtankView& view, int display) {
    view.turn(display);
    view.invalidate();
    view.after = 100;
    assert(frame(view, 100) && view.ready());
}

}  // namespace

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    {
        // adb goes while the picture is there: nothing is placed anew, so a
        // finger that is down stays down, and a still screen can be touched.
        FishtankView view;
        settle(view, 1);
        const auto revision = view.revision;
        assert(!view.hold(view.display));
        assert(view.held && view.ready() && view.display == 1 && view.revision == revision);
        assert(frame(view, 200) && view.ready());
    }
    {
        // It goes in the middle of a turn: the next frame is taken.
        FishtankView view;
        settle(view, 0);
        view.turn(-2);
        view.invalidate();
        assert(!view.ready());
        assert(view.hold(0));
        view.invalidate();
        assert(!view.ready());
        assert(frame(view, 50) && view.ready());
        assert(!frame(view, 40));  // older than what is shown
    }
    {
        // The stream begins anew meanwhile, or the window was paused.
        FishtankView view;
        settle(view, 3);
        view.hold(3);
        view.pending.disconnect();
        assert(!view.connected() && !view.ready());
        view.invalidate();
        assert(frame(view, 300) && view.ready());
        view.pause(true);
        view.invalidate();
        assert(!view.ready() && !view.holds(400));
        view.pause(false);
        assert(frame(view, 400) && view.ready());
    }
    {
        // With an observer a frame still waits for the confirmation.
        FishtankView view;
        settle(view, 0);
        view.hold(0);
        view.turn(1);  // it is back and says that Android has turned
        view.invalidate();
        assert(!view.held && !frame(view, 500) && !view.ready());
    }
    {
        // Pixels are there with a mapping, or when there are as many as said.
        fishtank::LatestFrame::Frame empty;
        assert(!empty.hasPixels());
        empty.width = 4;
        empty.height = 2;
        assert(!empty.hasPixels());
        empty.rgb.assign(24, 'x');
        assert(empty.hasPixels());
    }
    std::puts("ok");
}