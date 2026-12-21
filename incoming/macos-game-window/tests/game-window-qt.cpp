// Use Qt Widgets on macOS and Qt Core for a headless event-loop check.
#include "android/skin/qt/game-window-presentation.h"
#include "android/skin/qt/internal/posix/game-window-gate.h"

#include <QCoreApplication>
#include <QElapsedTimer>
#include <QEventLoop>
#include <QTimer>
#ifdef QT_WIDGETS_LIB
#include <QApplication>
#include <QWidget>
#endif
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sys/file.h>
#include <unistd.h>

using android::skin::GameWindowGate;
using android::skin::GameWindowPresentation;

int main(int argc, char** argv) {
#ifdef QT_WIDGETS_LIB
    QApplication app(argc, argv);
    app.setQuitOnLastWindowClosed(false);
    QWidget frame;
#else
    QCoreApplication app(argc, argv);
#endif
    const bool cold = argc == 2 && !std::strcmp(argv[1], "--cold");
    char path[] = "/tmp/modavd-game-XXXXXX";
    const int fd = mkstemp(path);
    assert(fd >= 0);
    GameWindowPresentation ordinary;
    ordinary.hold(&app, [](bool) { return false; }, [](bool) { std::abort(); });
    assert(!ordinary.held() && !ordinary.deferShow());
    assert(flock(fd, LOCK_EX | LOCK_NB) == 0);
    QElapsedTimer elapsed;
    elapsed.start();
    GameWindowGate gate(path);
    char idlePath[] = "/tmp/modavd-game-XXXXXX";
    const int idleFd = mkstemp(idlePath);
    assert(idleFd >= 0 && flock(idleFd, LOCK_EX | LOCK_NB) == 0);
    GameWindowGate idleGate(idlePath);
    GameWindowPresentation closed, pending, noFrame;
    {
        GameWindowGate closingGate(path);
        QObject owner;  // Destroy the timer before its captured gate.
        closed.hold(&owner, [&](bool request) { return closingGate.waiting(request); },
                    [](bool) { std::abort(); });
        assert(closed.deferShow());
    }  // Closing the window must cancel its pending callback.

    int shown = 0, startup = 0, unrequested = 0;
    QEventLoop loop;
    QTimer startupTimer;
    startupTimer.setSingleShot(true);
    QObject::connect(&startupTimer, &QTimer::timeout, [&] { ++startup; });
    noFrame.hold(&app, [&](bool requested) {
        assert(!requested);
        return idleGate.waiting(requested);
    }, [&](bool requested) {
        assert(!requested);
        ++unrequested;
        QTimer::singleShot(350, &loop, &QEventLoop::quit);
    });
    auto maskWindowFrame = [&] {
#ifdef QT_WIDGETS_LIB
        frame.setMask(QRegion(0, 0, 64, 64));
        assert(pending.held() && !frame.isVisible());
#endif
    };
    pending.hold(&app, [&](bool request) { return gate.waiting(request); }, [&](bool requested) {
        assert(requested && !pending.held() && !pending.deferShow());
        if (cold) {
            assert(elapsed.elapsed() >= 30000);
        }
        // The real release path shows the already masked frame. An idle
        // second window has not started its deadline and must still wait.
        assert(noFrame.held() && unrequested == 0);
#ifdef QT_WIDGETS_LIB
        assert(!frame.isVisible() && frame.mask() == QRegion(0, 0, 64, 64));
        frame.show();
        assert(frame.isVisible());
#endif
        ++shown;
        assert(close(idleFd) == 0);
    });
    if (!pending.held()) {
        startupTimer.start(500);
    }
    maskWindowFrame();
    assert(pending.deferShow() && pending.deferShow());
    QTimer::singleShot(750, &loop, [&] {
        assert(pending.held() && shown == 0 && startup == 0);
        maskWindowFrame();
        if (!cold) {
            assert(close(fd) == 0);
        }
    });
    QTimer::singleShot(cold ? 45000 : 5000, &loop, &QEventLoop::quit);
    loop.exec();
    assert(shown == 1 && unrequested == 1 && startup == 0);
    if (cold) {
        assert(close(fd) == 0);
    }
    assert(unlink(path) == 0);
    assert(unlink(idlePath) == 0);
    std::printf("Qt %s: %s after %lld ms, one show, no startup popup\n",
                qVersion(), cold ? "timeout" : "unlock",
                static_cast<long long>(elapsed.elapsed()));
}
