// Build against Qt Core and the patched aemu-ui-qt/src tree.
#include "android/skin/qt/internal/macos/game-window-presentation.h"

#include <QCoreApplication>
#include <QEventLoop>
#include <QTimer>
#include <cassert>
#include <cstdlib>
#include <sys/file.h>
#include <unistd.h>

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    using android::skin::waitForGameWindow;
    char path[] = "/tmp/modavd-game-XXXXXX";
    int fd = mkstemp(path);
    assert(fd >= 0);
    int released = 0;
    auto ready = [&] { ++released; };
    QObject owner;
    assert(!waitForGameWindow(&owner, nullptr, ready));
    assert(!waitForGameWindow(&owner, path, ready));
    assert(flock(fd, LOCK_EX | LOCK_NB) == 0);
    {
        QObject closedWindow;
        assert(waitForGameWindow(&closedWindow, path, ready));
    }  // Closing the window must cancel pending callbacks.
    assert(waitForGameWindow(&owner, path, ready));
    bool ticked = false;
    QEventLoop loop;
    QTimer::singleShot(160, &loop, [&] {
        assert(released == 0);
        ticked = true;
        assert(close(fd) == 0);
    });
    QTimer::singleShot(600, &loop, &QEventLoop::quit);
    loop.exec();
    assert(ticked && released == 1);
    assert(unlink(path) == 0);
}
