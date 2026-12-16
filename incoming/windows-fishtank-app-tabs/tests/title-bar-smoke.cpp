// Copyright 2026 wess09
// SPDX-License-Identifier: Apache-2.0
#include "android/skin/qt/lean-title-bar.h"
#include "android/lean-title-bar-logic.h"

#include <QAction>
#include <QApplication>
#include <QCoreApplication>
#include <QImage>
#include <QLabel>
#include <QColor>
#include <QMenu>
#include <QPushButton>
#include <QFontMetrics>
#include <QPixmap>
#include <QTest>

#include <cassert>
#include <iostream>

QString modavdKeymapEditorTitle() { return QStringLiteral("Key mapper"); }

QPushButton* find(QList<QPushButton*> buttons, const QString& text) {
    for (auto* button : buttons) {
        if (button->accessibleName() == text) {
            return button;
        }
    }
    std::cerr << "Missing button: " << text.toStdString() << '\n';
    std::abort();
}

void checkTheme(const QByteArray& theme) {
    qputenv("MODAVD_THEME", theme);
    QWidget window;
    window.setFocusPolicy(Qt::StrongFocus);
    window.setWindowTitle(QStringLiteral("ModAVD Pixel 7"));
    LeanTitleBar bar(&window, true, true);
    bar.enableAppTabs();
    const auto resize = [&](int width) {
        window.resize(width, 250);
        bar.resize(width, LeanTitleBar::kHeight);
        QApplication::processEvents();
    };
    resize(760);
    window.show();
    window.activateWindow();
    window.setFocus();
    QApplication::processEvents();

    using Tab = LeanTitleBar::AppTab;
    const Tab game{QStringLiteral("0:17:1"), QStringLiteral("AzurPilot"), {}};
    const Tab store{QStringLiteral("0:99:2"), QStringLiteral("应用商店 <&>"), {}};
    const Tab third{QStringLiteral("0:70:3"), QStringLiteral("Settings"), {}, false};
    const auto desktop = bar.findChild<QPushButton*>("leanDesktopTab");
    const auto menuButton = bar.findChild<QPushButton*>("leanAppTabsOverflow");
    assert(desktop && menuButton);
    QList<QString> activate, close;
    QObject::connect(&bar, &LeanTitleBar::appTabActivated,
                     [&](const QString& id) { activate.push_back(id); });
    QObject::connect(&bar, &LeanTitleBar::appTabClosed,
                     [&](const QString& id) { close.push_back(id); });
    bar.setAppTabsEnabled(true);
    bar.setAppTabs({game, store, third}, game.id);
    QApplication::processEvents();

    const auto apps = bar.findChildren<QPushButton*>("leanAppTab");
    assert(apps.size() == 3);
    auto* gameButton = find(apps, game.title);
    auto* storeButton = find(apps, store.title);
    auto* closeStore = find(bar.findChildren<QPushButton*>("leanAppTabClose"),
                            QStringLiteral("关闭 ") + store.title);
    auto* closeThird = find(bar.findChildren<QPushButton*>("leanAppTabClose"),
                            QStringLiteral("关闭 ") + third.title);
    assert(desktop->isVisible() && gameButton->isVisible() &&
           storeButton->isVisible() && closeStore->isVisible());
    assert(!menuButton->isVisible() && !closeThird->isVisible());
    const auto gap = [](QWidget* left, QWidget* right) {
        return right->geometry().left() - left->geometry().right() - 1;
    };
    assert(gap(desktop->parentWidget(), gameButton->parentWidget()) == 6);
    assert(gap(gameButton->parentWidget(), storeButton->parentWidget()) == 6);
    assert(closeStore->width() == 22);
    assert(closeStore->geometry().right() == storeButton->parentWidget()->width() - 1);
    assert(!desktop->isChecked() && gameButton->isChecked() && !storeButton->isChecked());
    assert(storeButton->toolTip().contains(QStringLiteral("&lt;&amp;&gt;")));
    assert(window.windowTitle() == QStringLiteral("ModAVD Pixel 7"));
    assert(bar.appTabClientRect().right() < bar.buttonsLeft());
    assert(bar.buttonsLeft() - bar.appTabClientRect().right() >= 18);
    assert(bar.closeButton()->isVisible() && bar.maximizeButton()->isVisible());
    QTest::mouseClick(storeButton, Qt::LeftButton);
    assert(activate == QList<QString>{store.id});
    assert(window.hasFocus());
    assert(gameButton->isChecked() && !storeButton->isChecked());
    bar.setAppTabs({game, store, third}, store.id);
    assert(storeButton->isChecked() && !gameButton->isChecked());
    assert(bar.findChildren<QPushButton*>("leanAppTab").contains(storeButton));
    QTest::mouseClick(closeStore, Qt::LeftButton);
    assert(close == QList<QString>{store.id});
    assert(activate.size() == 1);
    QTest::mouseClick(desktop, Qt::LeftButton);
    assert(activate.size() == 2 && activate.back().isEmpty());
    bar.setAppTabs({game, store, third}, {});
    assert(desktop->isChecked());
    bar.setAppTabs({game, store, third}, QStringLiteral("unavailable"));
    assert(!desktop->isChecked() && !gameButton->isChecked() &&
            !storeButton->isChecked());

    QTest::keyClick(&window, Qt::Key_Tab);
    assert(window.hasFocus());  // host tabs do not steal guest Tab
    QTest::keyClick(&window, Qt::Key_T, Qt::ControlModifier | Qt::AltModifier);
    QApplication::processEvents();
    assert(desktop->hasFocus());
    QTest::keyClick(desktop, Qt::Key_Tab);
    assert(gameButton->hasFocus());
    QTest::keyClick(gameButton, Qt::Key_Return);
    assert(activate.back() == game.id);
    QTest::keyClick(gameButton, Qt::Key_Escape);
    assert(window.hasFocus());

    resize(200);
    assert(desktop->isVisible() && menuButton->isVisible());
    assert(bar.maximizeButton()->isVisible() && bar.closeButton()->isVisible());
    const auto rect = bar.appTabClientRect();
    assert(rect.width() >= 43 && rect.right() < bar.buttonsLeft());
    assert(!gameButton->isVisible());
    assert(gap(desktop->parentWidget(), menuButton) >= 2);
    assert(gap(desktop->parentWidget(), menuButton) <= 6);
    QTest::mouseClick(menuButton, Qt::LeftButton);
    QMenu* menu = menuButton->findChild<QMenu*>(QString(), Qt::FindDirectChildrenOnly);
    assert(menu && menu->isVisible());
    assert(menu->actions().front()->text() == game.title);
    auto* action = menu->actions().front();
    auto* closeMenu = menu->actions().back()->menu();
    assert(closeMenu && closeMenu->actions().size() == 2);
    closeMenu->actions().front()->trigger();
    assert(close.back() == game.id);
    menu->hide();
    bar.setAppTabs({store, third}, {});
    const auto count = activate.size();
    action->trigger();
    assert(activate.size() == count);

    bar.setBootCovered(true);
    assert(!desktop->isEnabled() && !menuButton->isEnabled());
    assert(bar.closeButton()->isEnabled());  // safe shutdown still available
    bar.setBootCovered(false);
    bar.setAppTabsEnabled(false);
    assert(desktop->isEnabled() && !menuButton->isEnabled());
    bar.setButtonsEnabled(false);
    assert(!desktop->isEnabled() && !bar.closeButton()->isEnabled());
    window.hide();
}

void checkDesktopAndCloseHover(const QByteArray& theme) {
    qputenv("MODAVD_THEME", theme);
    QWidget window;
    window.setWindowTitle(QStringLiteral("My AVD"));
    window.resize(820, 250);
    LeanTitleBar bar(&window, true, true);
    bar.enableAppTabs();
    bar.resize(820, LeanTitleBar::kHeight);
    bar.setBootCovered(true);
    window.show();
    QApplication::processEvents();
    const auto desktop = bar.findChild<QPushButton*>("leanDesktopTab");
    assert(desktop->isVisible() && !desktop->isEnabled());
    assert(desktop->text() == QStringLiteral("桌面"));
    window.setWindowTitle(QStringLiteral("Renamed instance during boot"));
    QApplication::processEvents();
    assert(desktop->text() == QStringLiteral("桌面"));
    bar.setBootCovered(false);
    bar.setAppTabsEnabled(true);
    using Tab = LeanTitleBar::AppTab;
    const Tab settings{QStringLiteral("0:99:2"), QStringLiteral("设置"), {}};
    bar.setAppTabs({settings}, {});
    auto* button = find(bar.findChildren<QPushButton*>("leanAppTab"), settings.title);
    auto* close = find(bar.findChildren<QPushButton*>("leanAppTabClose"),
                       QStringLiteral("关闭 设置"));
    auto* chip = button->parentWidget();
    const auto colorAt = [&](int x, int y) {
        const auto screenshot = bar.grab();
        const auto at = chip->mapTo(&bar, QPoint(x, y));
        const auto dpr = screenshot.devicePixelRatio();
        return screenshot.toImage().pixelColor(qRound(at.x() * dpr), qRound(at.y() * dpr));
    };
    const auto expect = QColor(android::lean_title_bar::palette(theme == "dark").hover);
    QTest::mouseMove(button, button->rect().center());
    QApplication::processEvents();
    assert(chip->underMouse());
    assert(colorAt(3, chip->height() - 3) == expect);
    // Hovering the label also fills the entire close column, with no seam.
    assert(colorAt(chip->width() - 4, chip->height() - 3) == expect);
    QTest::mouseMove(close, close->rect().center());
    QApplication::processEvents();
    assert(chip->underMouse());
    assert(close->underMouse());
    assert(colorAt(chip->width() - 4, chip->height() - 3) != expect);
    QTest::mouseMove(&window, QPoint(5, 100));
    QApplication::processEvents();
    assert(!chip->underMouse());
}
void checkWidthPriority() {
    QWidget window;
    window.setWindowTitle(QStringLiteral("Tablet with a deliberately long emulator name"));
    LeanTitleBar bar(&window, true, true);
    bar.enableAppTabs();
    const auto resize = [&](int width) {
        window.resize(width, 250);
        bar.resize(width, LeanTitleBar::kHeight);
        QApplication::processEvents();
    };
    using Tab = LeanTitleBar::AppTab;
    QPixmap pixmap(16, 16);
    pixmap.fill(Qt::red);
    const Tab longApp{QStringLiteral("long"),
                      QStringLiteral("Azur Lane Test Client & Regional Settings"),
                      QIcon(pixmap)};
    const Tab shortApp{QStringLiteral("short"), QStringLiteral("T1"), {}, false};
    const Tab otherApp{QStringLiteral("other"), QStringLiteral("文件管理器"), {}};
    bar.setAppTabsEnabled(true);
    bar.setAppTabs({longApp, shortApp, otherApp}, longApp.id);
    window.show();
    resize(1080);
    auto* longButton = find(bar.findChildren<QPushButton*>("leanAppTab"), longApp.title);
    auto* shortButton = find(bar.findChildren<QPushButton*>("leanAppTab"), shortApp.title);
    const auto full = QStringLiteral("Azur Lane Test Client && Regional Settings");
    assert(longButton->text() == full);
    assert(find(bar.findChildren<QPushButton*>("leanAppTab"), otherApp.title)->text() == otherApp.title);
    assert(longButton->width() > 164);
    assert(longButton->icon().cacheKey() == longApp.icon.cacheKey());
    const int natural = longButton->width();
    bool shortened = false;
    for (int width = 890; width >= 330 && !shortened; width -= 10) {
        resize(width);
        assert(bar.appTabClientRect().right() < bar.buttonsLeft());
        shortened = longButton->isVisible() && longButton->width() < natural;
    }
    assert(shortened && longButton->text() != full);
    assert(shortButton->parentWidget()->x() - longButton->parentWidget()->geometry().right() - 1 == 2);
    assert(longButton->accessibleName() == longApp.title);
    assert(shortButton->isVisible() && shortButton->text() == shortApp.title);
    resize(1080);
    assert(longButton->width() == natural && longButton->text() == full);
}
void checkTwoNamedInstances() {
    QWidget classic;
    classic.setWindowTitle(QStringLiteral("Original Classic host title"));
    LeanTitleBar unchanged(&classic, true, true);
    classic.resize(600, 250);
    unchanged.resize(600, LeanTitleBar::kHeight);
    classic.show();
    QApplication::processEvents();
    assert(unchanged.appTabClientRect().isEmpty());
    assert(!unchanged.findChild<QPushButton*>("leanDesktopTab"));
    bool original = false;
    for (const auto* label : unchanged.findChildren<QLabel*>()) {
        original |= label->text() == classic.windowTitle();
    }
    assert(original);

    QWidget windows[2];
    LeanTitleBar first(&windows[0], false, false);
    LeanTitleBar second(&windows[1], false, false);
    const QString title[] = {
        QStringLiteral("很长的模拟器实例名: Azur Lane test 0401"),
        QStringLiteral("很长的模拟器实例名: Azur Lane test 0402"),
    };
    const LeanTitleBar::AppTab active{QStringLiteral("app"), QStringLiteral("Chrome"), {}};
    const LeanTitleBar::AppTab docs{QStringLiteral("docs"), QStringLiteral("Documents"), {}};
    const LeanTitleBar::AppTab settings{QStringLiteral("settings"), QStringLiteral("Settings"), {}};
    for (int i = 0; i < 2; ++i) {
        auto& window = windows[i];
        LeanTitleBar& bar = i ? second : first;
        window.setWindowTitle(title[i]);
        bar.enableAppTabs();
        bar.setAppTabsEnabled(true);
        bar.setAppTabs({active, docs, settings}, active.id);
        window.resize(900, 250);
        bar.resize(900, LeanTitleBar::kHeight);
        window.show();
        QApplication::processEvents();
        const auto name = bar.findChild<QLabel*>("leanInstanceName");
        assert(name && name->isVisible() && name->text() == title[i]);
        for (int width : {334, 235, 200}) {
            window.resize(width, 250);
            bar.resize(width, LeanTitleBar::kHeight);
            QApplication::processEvents();
            const auto rect = bar.appTabClientRect();
            assert(name->isVisible() && name->text().endsWith(title[i].right(4)));
            assert(name->text() != title[i] && name->accessibleName() == title[i]);
            assert(rect.right() < name->mapTo(&bar, QPoint()).x());
            assert(name->mapTo(&bar, QPoint()).x() + name->width() <= bar.buttonsLeft());
            assert(bar.closeButton()->isVisible() && bar.maximizeButton()->isVisible());
            const auto tab = find(bar.findChildren<QPushButton*>("leanAppTab"), active.title);
            const auto more = bar.findChild<QPushButton*>("leanAppTabsOverflow");
            if (!tab->isVisible()) {
                assert(more->isVisible() && more->isEnabled());
                QTest::mouseClick(more, Qt::LeftButton);
                const auto menu = more->findChild<QMenu*>(QString(), Qt::FindDirectChildrenOnly);
                assert(menu && menu->isVisible());
                bool found = false;
                for (auto* act : menu->actions()) {
                    found |= act->text() == active.title;
                }
                assert(found);
                menu->hide();
            }
        }
    }
    assert(first.findChild<QLabel*>("leanInstanceName")->text() !=
           second.findChild<QLabel*>("leanInstanceName")->text());
}
int main(int argc, char** argv) {
    QApplication app(argc, argv);
    checkTheme("light");
    checkTheme("dark");
    checkWidthPriority();
    checkTwoNamedInstances();
    checkDesktopAndCloseHover("light");
    checkDesktopAndCloseHover("dark");
    std::cout << "Qt app tabs passed: wide/narrow, titles, switch/close, fallback, stale menu, keyboard, boot/shutdown, light/dark\n";
}
