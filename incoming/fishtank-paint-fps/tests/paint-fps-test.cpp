// Copyright 2026 wess09
// SPDX-License-Identifier: Apache-2.0
// Compile as C++17 with the patched aemu-ui-qt/src on the include path;
// link Qt 6 Core, Gui, Widgets and, on Windows, user32. With offscreen
// QPA set QT_QPA_FONTDIR to a directory containing a system font.
#include "android/skin/qt/fishtank-paint-fps.h"

#include <QApplication>
#include <QEventLoop>
#include <QShortcutEvent>
#include <QPaintEvent>
#include <cstdio>
#include <cstdlib>

#define CHECK(expr) do { if (!(expr)) { \
    std::fprintf(stderr, "Line %d: %s\n", __LINE__, #expr); \
    std::exit(1); \
} } while (false)

static void counters() {
    FishtankPaintCounter count;
    count.painted();
    CHECK(count.sample(1000) == 0);
    for (int i = 0; i < 240; ++i) {
        count.setFrame(true);
        if (i % 2) {
            count.painted();
            count.painted();  // Repaint without another delivery.
        }
    }
    CHECK(count.sample(1000) == 120);
    count.setFrame(true);
    CHECK(count.sample(1000) == 0);
    count.painted();
    CHECK(count.sample(1000) == 1);
    count.setFrame(true);
    count.setFrame(false);
    count.painted();
    CHECK(count.sample(1000) == 0);
    for (int i = 0; i < 300; ++i) {
        count.setFrame(true);
        count.painted();
    }
    CHECK(count.sample(1500) == 200);
    CHECK(count.sample(1000) == 0);
}

class Screen final : public QWidget {
public:
    FishtankPaintFps hud{this};
    int paints = 0;

    void frame() {
        hud.setFrame(true);
        update();
    }
    QImage image() { return grab().toImage(); }

    void shortcut() {
        auto* key = findChild<QShortcut*>();
        CHECK(key && !key->autoRepeat() &&
              key->key() == QKeySequence(QStringLiteral("Ctrl+Shift+F12")));
        QShortcutEvent event(key->key(), key->id());
        QApplication::sendEvent(key, &event);
        QApplication::processEvents();
    }

protected:
    void paintEvent(QPaintEvent* event) override {
        ++paints;
        QPainter p(this);
        p.fillRect(rect(), Qt::white);
        hud.paint(p, rect(), devicePixelRatioF(), *event);
    }

#ifdef _WIN32
    bool nativeEvent(const QByteArray& type, void* msg, qintptr* result) override {
        if (type == "windows_generic_MSG" && hud.nativeMenu(msg, result)) {
            return true;
        }
        return QWidget::nativeEvent(type, msg, result);
    }
#endif
};

static void waitInterval() {
    QEventLoop loop;
    QTimer::singleShot(1170, &loop, &QEventLoop::quit);
    loop.exec();
}

#ifdef _WIN32
static void windowMenu(Screen& screen, const QImage& plain) {
    if (QApplication::platformName() != QStringLiteral("windows")) return;
    auto hwnd = reinterpret_cast<HWND>(screen.winId());
    auto menu = GetSystemMenu(hwnd, FALSE);
    CHECK(menu);
    auto refresh = [=] {
        SendMessageW(hwnd, WM_INITMENUPOPUP, reinterpret_cast<WPARAM>(menu),
                     MAKELPARAM(0, 1));
    };
    const int before = GetMenuItemCount(menu);
    refresh();
    refresh();
    CHECK(GetMenuItemCount(menu) == before + 1);
    for (int i = 0; i < GetMenuItemCount(menu); ++i) {
        wchar_t title[100] = {};
        GetMenuStringW(menu, i, title, 100, MF_BYPOSITION);
        const QString label = QString::fromWCharArray(title);
        if (!label.contains("Ctrl+Shift+F12")) continue;
        CHECK(label == QStringLiteral("显示窗口绘制帧率\tCtrl+Shift+F12") ||
              label == QStringLiteral("Show window paint FPS\tCtrl+Shift+F12"));
        auto id = GetMenuItemID(menu, i);
        CHECK(!(GetMenuState(menu, id, MF_BYCOMMAND) & MF_CHECKED));
        SendMessageW(hwnd, WM_SYSCOMMAND, id, 0);
        refresh();
        CHECK(GetMenuState(menu, id, MF_BYCOMMAND) & MF_CHECKED);
        CHECK(screen.image() != plain);
        SendMessageW(hwnd, WM_SYSCOMMAND, id, 0);
        CHECK(screen.image() == plain);
        std::puts("Windows system menu OK");
        return;
    }
    CHECK(false);
}
#endif

int main(int argc, char** argv) {
    QApplication app(argc, argv);
    counters();
    CHECK(fishtankPaintFpsBadgeText(155) == QStringLiteral("155FPS"));
    CHECK(fishtankPaintFpsBadgeText(-1) == QStringLiteral("0FPS"));
    CHECK(fishtankPaintFpsBadgeText(0) == QStringLiteral("0FPS"));
    CHECK(fishtankPaintFpsBadgeText(9999) == QStringLiteral("9999FPS"));
    qunsetenv("MODAVD_SHOW_FPS");
    Screen screen;
    screen.setAttribute(Qt::WA_ShowWithoutActivating);
    screen.move(-10000, -10000);
    screen.resize(480, 200);
    screen.show();
    QApplication::processEvents();
    screen.frame();
    QApplication::processEvents();
    const auto plain = screen.image();
    CHECK(plain.pixelColor(20, 20) == QColor(Qt::white));
#ifdef _WIN32
    windowMenu(screen, plain);
#endif
    screen.shortcut();
    const auto initial = screen.image();
    CHECK(plain != initial);
    CHECK(plain.pixelColor(5, 5) == initial.pixelColor(5, 5));
    for (int i = 0; i < 200; ++i) screen.frame();
    QApplication::processEvents();
    CHECK(screen.image() == initial);
    waitInterval();
    const auto first = screen.image();
    CHECK(initial != first);
    for (int i = 0; i < 20; ++i) screen.repaint();
    waitInterval();
    const auto idle = screen.image();
    CHECK(first != idle && idle == initial);
    waitInterval();
    CHECK(screen.image() == idle);
    screen.hide();
    screen.frame();
    screen.show();
    QApplication::processEvents();
    CHECK(screen.image() == initial);
    waitInterval();
    CHECK(screen.image() == idle);
    screen.shortcut();
    CHECK(screen.image() == plain);
    QApplication::processEvents();
    const int last = screen.paints;
    waitInterval();
    CHECK(screen.paints == last);
    qputenv("MODAVD_SHOW_FPS", "1");
    Screen optedIn;
    optedIn.setAttribute(Qt::WA_ShowWithoutActivating);
    optedIn.move(-10000, -10000);
    optedIn.resize(screen.size());
    optedIn.show();
    QApplication::processEvents();
    CHECK(optedIn.image() == initial);
    if (app.arguments().size() == 3 && app.arguments().at(1) == "--save-badge") {
        CHECK(first.copy(0, 0, qRound(112 * screen.devicePixelRatioF()),
                         qRound(40 * screen.devicePixelRatioF()))
                      .save(app.arguments().at(2)));
    }
    std::puts("Window paint FPS: compact text, coalescing, idle, toggles and startup OK");
}
