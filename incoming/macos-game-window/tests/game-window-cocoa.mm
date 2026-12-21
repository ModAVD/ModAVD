// Native smoke test for the first-show boundary. Exercise Classic's real
// NSWindow helpers with a small Qt frame, without starting a guest.
#import <Cocoa/Cocoa.h>

#include "android/skin/qt/game-window-presentation.h"
#include "android/skin/qt/internal/posix/game-window-gate.h"
#include "android/skin/qt/mac-native-window.h"

#include <QApplication>
#include <QScreen>
#include <QWidget>
#include <cassert>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <sys/file.h>
#include <unistd.h>

static NSWindow* nativeWindow(QWidget& widget) {
    auto* native = static_cast<NSWindow*>(getNSWindow(reinterpret_cast<void*>(widget.winId())));
    assert(native);
    return native;
}

class Frame final : public QWidget {
public:
    Frame() : QWidget(nullptr, Qt::Window | Qt::FramelessWindowHint) {
        resize(240, 160);
        move(screen()->availableGeometry().center() - rect().center());
        tools.resize(32, height());
    }

    QWidget tools{this, Qt::Dialog | Qt::FramelessWindowHint | Qt::NoDropShadowWindowHint};
    int shows = 0;

    void showEvent(QShowEvent* event) override {
        QWidget::showEvent(event);
        ++shows;
        NSWindow* parent = nativeWindow(*this);
        nsWindowHideWindowButtons(parent);
        tools.showNormal();
        nsWindowAdopt(parent, nativeWindow(tools));
        // The Classic frameless toolbar has a four-point gap, no insets here.
        tools.move(frameGeometry().right() + 1 + 4, geometry().top());
    }
};

int main(int argc, char** argv) {
    char path[] = "/tmp/modavd-game-XXXXXX";
    const int lock = mkstemp(path);
    assert(lock >= 0 && flock(lock, LOCK_EX | LOCK_NB) == 0);
    assert(setenv("MODAVD_GAME_WINDOW_GATE", path, 1) == 0);
    auto gate = android::skin::GameWindowGate::fromEnvironment();
    assert(gate && !getenv("MODAVD_GAME_WINDOW_GATE"));
    assert(unlink(path) == 0);

    QApplication app(argc, argv);
    assert(app.platformName() == QStringLiteral("cocoa"));
    Frame frame;
    android::skin::GameWindowPresentation presentation;
    const auto mask = QRegion(frame.rect()) - QRegion(0, 0, 8, 8);
    bool verified = false;
    presentation.hold(&frame, [&](bool requested) { return gate->waiting(requested); },
                      [&](bool requested) {
        assert(requested && !presentation.held() && frame.shows == 0);
        assert(!frame.isVisible() && frame.mask() == mask);
        frame.showNormal();
        frame.show();
        QTimer::singleShot(400, &frame, [&] {
            NSWindow* parent = nativeWindow(frame);
            NSWindow* child = nativeWindow(frame.tools);
            assert(frame.shows == 1 && frame.mask() == mask);
            assert(parent.visible && child.visible && child.parentWindow == parent);
            const double gap = NSMinX(child.frame) - NSMaxX(parent.frame);
            const double offset = NSMaxY(child.frame) - NSMaxY(parent.frame);
            assert(std::abs(gap - 4) <= 1 && std::abs(offset) <= 1);
            std::printf("Cocoa: hidden mask preserved, shows=%d, toolbar gap=%.1f top offset=%.1f, active=%d\n",
                        frame.shows, gap, offset, NSApp.active);
            verified = true;
            app.quit();
        });
    });
    frame.setMask(mask);
    assert(presentation.deferShow());
    QTimer::singleShot(500, &frame, [&] {
        assert(presentation.held() && frame.shows == 0);
        assert(!nativeWindow(frame).visible && !nativeWindow(frame.tools).visible);
        assert(close(lock) == 0);
    });
    QTimer::singleShot(10000, &app, &QCoreApplication::quit);
    app.exec();
    assert(verified);
}
