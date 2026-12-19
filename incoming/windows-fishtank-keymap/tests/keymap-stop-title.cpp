// SPDX-License-Identifier: Apache-2.0
// Link the Qt title bar, its moc and resources, lean-title-bar-logic and
// lean-window-frame. No emulator window, application data or guest required.
#include "android/skin/qt/lean-title-bar.h"
#include "android/skin/qt/modavd-keymap-editor.h"
#include <QApplication>
#include <QFontDatabase>
#include <QFontMetrics>
#include <QLayout>
#include <QPixmap>
#include <QPushButton>
#include <cstdio>

#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "Line %d: %s\n", __LINE__, #x); return 1; } } while (0)

// Editor strings are the only external UI dependency of this fixture.
QString modavdKeymapEditorTitle() { return "Key mapping"; }
QString modavdKeymapStopTitle(bool stopped) { return stopped ? "Stopped" : "Stop mapping"; }

int main(int argc, char** argv) {
    qputenv("QT_QPA_PLATFORM", "offscreen");
    if (qgetenv("MODAVD_THEME") != "dark") qputenv("MODAVD_THEME", "light");
    QApplication app(argc, argv);
    // Offscreen plugins may not load system fonts. Supply one for pixel checks.
    const QString path = qEnvironmentVariable("MODAVD_TEST_FONT");
    if (!path.isEmpty()) {
        const int font = QFontDatabase::addApplicationFont(path);
        const auto families = QFontDatabase::applicationFontFamilies(font);
        CHECK(!families.isEmpty());
        app.setFont(QFont(families.first(), 10));
        CHECK(QFontMetrics(app.font()).inFont(QChar('G')));
    }
    QWidget window;
    window.setWindowTitle("Next - 1");
    LeanTitleBar without(&window, false, false);
    CHECK(!without.keymapStopButton());
    without.setKeymapStopState(true, false);
    int cases = 0;
    for (bool tabs : {false, true}) {
        for (bool sound : {false, true}) {
            LeanTitleBar bar(&window, sound, true);
            if (tabs) {
                bar.enableAppTabs();
                bar.setAppTabs({{"one", QStringLiteral("按键练习"), {}}, {"two", "Application two", {}}}, "two");
                bar.setAppTabsEnabled(true);
            }
            auto* stop = bar.keymapStopButton();
            CHECK(stop && stop->isHidden());
            CHECK(!stop->icon().pixmap(16, 16).isNull());
            int presses = 0;
            QObject::connect(stop, &QPushButton::pressed, &bar, [&] {
                ++presses;
                bar.setKeymapStopState(true, true);
            });
            window.show();
            bar.show();
            for (int width : {320, 480, 800, 1280}) {
                window.resize(width, 44);
                bar.resize(width, LeanTitleBar::kHeight);
                bar.setKeymapStopState(true, false);
                bar.layout()->activate();
                app.processEvents();
                CHECK(stop->isVisible() && stop->isEnabled());
                CHECK(stop->accessibleName() == "Stop mapping" && !stop->toolTip().isEmpty());
                CHECK(bar.buttonsLeft() == bar.keymapButton()->x());
                int last = -1;
                for (auto* b : {bar.keymapButton(), stop, bar.volumeButton(), bar.rotateButton(),
                                bar.backButton(), bar.homeButton(), bar.minimizeButton(),
                                bar.maximizeButton(), bar.closeButton()}) {
                    if (!b || b->isHidden()) continue;
                    CHECK(b->x() > last && b->width() >= b->minimumWidth());
                    last = b->geometry().right();
                }
                CHECK(last < width);
                if (tabs) CHECK(!bar.appTabClientRect().intersects(stop->geometry()));
                if (tabs && sound && argc > 1 && width == 800)
                    CHECK(bar.grab().save(QString::fromLocal8Bit(argv[1])));
                stop->click();
                stop->click();
                ++cases;
                CHECK(presses == cases && !stop->isEnabled());
                CHECK(stop->accessibleName() == "Stopped");
                bar.setBootCovered(true);
                bar.setBootCovered(false);
                bar.setButtonsEnabled(false);
                bar.setButtonsEnabled(true);
                CHECK(!stop->isEnabled());
                bar.setKeymapStopState(false, false);
                CHECK(!stop->isVisible());
            }
            cases = 0;
        }
    }
    std::puts("OK: 16 title-bar layouts, stop latch, accessibility, boot cover and disabled state");
}
