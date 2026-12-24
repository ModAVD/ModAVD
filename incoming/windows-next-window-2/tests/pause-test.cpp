// What the window may show and take as input right after its picture stream was
// paused (0017). Compile and run it as ../../windows-next-display-rotation/tests/
// test.ps1 does with presentation-test.cpp: the same Qt, flags and folders, with
// the window's patches applied.
#include "fishtank-presentation.h"

#include <cstdio>
#include <cstdlib>
#include <string>

#define CHECK(x) \
    ((x) ? void() : (std::fprintf(stderr, "line %d: %s\n", __LINE__, #x), std::exit(1)))

namespace {

// Frames of one stream after the other, as the window handles it in updateFishtankFrame().
struct Window {
    FishtankView view;

    // Running, with a rotation that adb has confirmed.
    Window() {
        view.turn(1);
        CHECK(!frame(100));  // Not confirmed yet.
        confirm(110);
        CHECK(frame(120));
        CHECK(view.fresh);
    }

    // Returns whether the frame is shown.
    bool frame(uint64_t captured) {
        std::string rgb(12, '\0');
        view.pending.push(2, 2, 0, captured, &rgb, nullptr);
        const auto previous = view.current.stream;
        if (!view.pending.take(&view.current) || !view.connected()) return false;
        if (view.current.stream != previous) view.invalidate();
        if (view.display >= 0 && !view.accepts(captured) && !view.resumes(captured)) {
            return false;
        }
        if (view.display >= 0) {
            view.fresh = true;
            view.settled = -1;
        }
        return true;
    }

    // adb has answered: frames from |now| on have this rotation.
    void confirm(uint64_t now) { view.after = now; }

    void pause() {
        view.pause(true);
        view.invalidate();
        view.pending.disconnect();
        view.invalidate();
    }

    void resume() {
        view.pause(false);
        view.invalidate();
        view.pending.disconnect();
        view.invalidate();
    }
};

}  // namespace

int main() {
    {  // The usual case: the first frame counts, and so do those after it.
        Window w;
        w.pause();
        CHECK(!w.view.fresh);
        CHECK(!w.frame(200));  // Late, from the old stream.
        w.resume();
        CHECK(!w.view.fresh);
        CHECK(w.frame(150));  // A still screen: taken before the pause.
        CHECK(w.view.fresh);
        CHECK(w.frame(150));
        CHECK(w.frame(300));
        CHECK(!w.frame(140));
    }
    {  // Paused again before a frame came: what was confirmed still holds.
        Window w;
        w.pause();
        w.resume();
        w.pause();
        w.resume();
        CHECK(w.frame(400));
    }
    {  // Android turned its display meanwhile.
        Window w;
        w.pause();
        w.view.turn(0);
        w.resume();
        CHECK(!w.frame(400));
        w.confirm(410);
        CHECK(w.frame(420));
    }
    {  // It turned and turned back: nobody knows which frame is which.
        Window w;
        w.pause();
        w.view.turn(0);
        w.view.turn(1);
        w.resume();
        CHECK(!w.frame(400));
    }
    {  // The observer was gone for a while.
        Window w;
        w.pause();
        w.view.turn(-1);
        w.view.turn(1);
        w.resume();
        CHECK(!w.frame(400));
    }
    {  // Turned after the pause, but before the first frame.
        Window w;
        w.pause();
        w.resume();
        w.view.turn(0);
        w.view.invalidate();
        CHECK(!w.frame(400));
    }
    {  // The rotation was not confirmed when the pause began.
        Window w;
        w.view.turn(0);
        w.view.invalidate();
        w.pause();
        w.resume();
        CHECK(!w.frame(400));
    }
    {  // The engine ended the stream, the window did not: as before.
        Window w;
        w.view.pending.disconnect();
        w.view.invalidate();
        CHECK(!w.frame(400));
    }
    {  // The host's clock stepped back while the stream was open.
        Window w;
        w.view.invalidate();
        CHECK(!w.frame(50));
    }
    std::puts("ok");
}
