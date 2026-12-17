// Copyright 2026 wess09
// SPDX-License-Identifier: Apache-2.0
#include "android/skin/qt/lean-title-bar.h"

#include <QApplication>
#include <QLabel>
#include <QImage>
#include <QFrame>
#include <QPushButton>
#include <QTest>

#include <cassert>
#include <iostream>

QString modavdKeymapEditorTitle() { return QStringLiteral("Key mapper"); }

QPushButton* firstTab(LeanTitleBar& bar) {
    auto* button = bar.findChild<QPushButton*>(QStringLiteral("leanDesktopTab"));
    assert(button);
    return button;
}

void resizeBar(QWidget& window, LeanTitleBar& bar, int width) {
    window.resize(width, 250);
    bar.resize(width, LeanTitleBar::kHeight);
    QApplication::processEvents();
}

void checkNameAndHome(const QByteArray& theme) {
    qputenv("MODAVD_THEME", theme);
    QWidget window;
    window.setFocusPolicy(Qt::StrongFocus);
    window.setWindowTitle(QStringLiteral("emu-12"));
    LeanTitleBar bar(&window, true, true);
    bar.enableAppTabs();
    bar.setAppTabsEnabled(true);
    window.show();
    resizeBar(window, bar, 980);

    auto* instance = firstTab(bar);
    auto* home = bar.homeButton();
    assert(home != instance && home->isVisible() && home->isEnabled());
    assert(instance->text() == window.windowTitle());
    assert(instance->accessibleName() == window.windowTitle());
    // No second visible caption duplicates the first tab.
    for (const auto* label : bar.findChildren<QLabel*>()) {
        assert(!label->isVisible() || label->text() != window.windowTitle());
    }

    int navigatedHome = 0;
    QObject::connect(home, &QPushButton::clicked, [&] { ++navigatedHome; });
    // Mirror the production Fishtank binding: the instance tab also goes Home.
    QObject::connect(&bar, &LeanTitleBar::appTabActivated, [&](const QString& id) {
        if (id.isEmpty()) home->click();
    });
    QTest::mouseClick(home, Qt::LeftButton);
    QTest::mouseClick(instance, Qt::LeftButton);
    assert(navigatedHome == 2);
    assert(instance->isChecked());

    const LeanTitleBar::AppTab game{QStringLiteral("1"), QStringLiteral("Game One"), {}};
    bar.setAppTabs({game}, game.id);
    QApplication::processEvents();
    assert(!instance->isChecked() && home->isVisible());
    auto* gameButton = bar.findChild<QPushButton*>(QStringLiteral("leanAppTab"));
    assert(gameButton && gameButton->text() == game.title && gameButton->isChecked());
    assert(bar.appTabClientRect().right() < bar.buttonsLeft());

    window.setWindowTitle(QStringLiteral("& <N> 42"));
    QApplication::processEvents();
    assert(instance->text() == QStringLiteral("&& <N> 42"));
    assert(instance->accessibleName() == window.windowTitle());
    assert(instance->toolTip().contains(QStringLiteral("&amp; &lt;N&gt;")));

    // Both controls still fit at portrait widths. The suffix distinguishes
    // otherwise similarly named instances even when the icon has to give way.
    window.setWindowTitle(QStringLiteral("Long shared emulator instance 42"));
    for (const int width : {334, 235, 200}) {
        resizeBar(window, bar, width);
        assert(home->isVisible() && home->width() >= home->minimumWidth());
        assert(instance->isVisible() && instance->text().endsWith(QStringLiteral("42")));
        assert(bar.appTabClientRect().right() < bar.buttonsLeft());
    }

    bar.setBootCovered(true);
    assert(instance->isVisible() && home->isVisible());
    assert(!instance->isEnabled() && !home->isEnabled());
    QTest::mouseClick(home, Qt::LeftButton);
    QTest::mouseClick(instance, Qt::LeftButton);
    assert(navigatedHome == 2);
    assert(bar.closeButton()->isEnabled());
    bar.setBootCovered(false);
    assert(instance->isEnabled() && home->isEnabled());
    bar.setAppTabsEnabled(false);
    assert(instance->isEnabled() && home->isEnabled());

    QWidget classic;
    classic.setWindowTitle(QStringLiteral("Classic remains unchanged"));
    LeanTitleBar classicBar(&classic, true, true);
    classic.show();
    resizeBar(classic, classicBar, 800);
    assert(classicBar.homeButton()->isVisible());
    assert(!classicBar.findChild<QPushButton*>(QStringLiteral("leanDesktopTab")));
    auto hasOriginalTitle = false;
    for (const auto* label : classicBar.findChildren<QLabel*>()) {
        hasOriginalTitle |= label->isVisible() && label->text() == classic.windowTitle();
    }
    assert(hasOriginalTitle);
}

void checkEvenTabs(const QByteArray& theme) {
    qputenv("MODAVD_THEME", theme);
    QWidget window;
    window.setWindowTitle(QStringLiteral("emu-42"));
    LeanTitleBar bar(&window, true, true);
    bar.enableAppTabs();
    bar.setAppTabsEnabled(true);
    window.show();
    const QString longTitle = QStringLiteral(
            "Exceptionally Long Android Application Name & Buttons <test> That Must Elide");
    QList<LeanTitleBar::AppTab> tabs;
    tabs.push_back({QStringLiteral("1"), QStringLiteral("A"), {}, true});
    tabs.push_back({QStringLiteral("2"), longTitle, {}, true});
    tabs.push_back({QStringLiteral("3"), QStringLiteral("App Three"), {}, true});
    tabs.push_back({QStringLiteral("4"), QStringLiteral("D"), {}, true});
    auto* instance = firstTab(bar);
    auto* overflow = bar.findChild<QPushButton*>(QStringLiteral("leanAppTabsOverflow"));
    assert(overflow);
    const auto activeId = tabs.last().id;
    const auto activeLabel = tabs.last().title;
    bar.setAppTabs(tabs, activeId);
    QString clickedClose;
    QObject::connect(&bar, &LeanTitleBar::appTabClosed,
                     [&](const QString& id) { clickedClose = id; });

    int oldWidth = 0;
    for (const int width : {1700, 1200, 810, 550, 411, 334, 235, 200}) {
        resizeBar(window, bar, width);
        const int instanceWidth = instance->parentWidget()->width();
        assert(instanceWidth > 0);
        assert(bar.appTabClientRect().right() < bar.buttonsLeft());
        assert(bar.homeButton()->isVisible());
        assert(bar.closeButton()->isVisible());
        if (width == 1700) assert(instanceWidth >= 190);
        if (width == 810) assert(instanceWidth < oldWidth);
        oldWidth = instanceWidth;
        int visibleApps = 0;
        bool activeVisible = false;
        bool longSeen = false;
        int separatorCount = 0;
        const auto buttons = bar.findChildren<QPushButton*>(QStringLiteral("leanAppTab"));
        for (auto* tab : buttons) {
            if (!tab->isVisible()) continue;
            ++visibleApps;
            auto* chip = tab->parentWidget();
            assert(chip->width() == instanceWidth);
            auto* close = chip->findChild<QPushButton*>(QStringLiteral("leanAppTabClose"));
            assert(close && close->isVisible() && close->x() == tab->width());
            assert(chip->width() - close->geometry().right() >= 5);
            auto* separator = chip->findChild<QFrame*>(QStringLiteral("leanTabSeparator"));
            separatorCount += separator && separator->isVisible() ? 1 : 0;
            if (tab->accessibleName() == longTitle) {
                longSeen = true;
                assert(tab->text() != longTitle);
                assert(tab->toolTip().contains(QStringLiteral("&amp;")));
                assert(tab->toolTip().contains(QStringLiteral("&lt;test&gt;")));
            }
            if (tab->accessibleName() == activeLabel) {
                assert(tab->isChecked());
                assert(!separator || !separator->isVisible());
                activeVisible = true;
                QTest::mouseClick(close, Qt::LeftButton);
                assert(clickedClose == activeId);
            }
        }
        if (width >= 810) assert(visibleApps == 4 && longSeen && separatorCount == 3);
        if (width == 1200) {
            QPushButton* selected = nullptr;
            for (auto* tab : buttons) {
                if (tab->isVisible() && tab->isChecked()) selected = tab;
            }
            assert(selected);
            const auto* chip = selected->parentWidget();
            const auto topLeft = chip->mapTo(&bar, QPoint(0, 0));
            const int left = topLeft.x(), right = left + chip->width();
            const int top = topLeft.y(), bottom = top + chip->height() - 1;
            const qreal dpr = bar.devicePixelRatioF();
            QImage image(bar.size() * dpr, QImage::Format_ARGB32_Premultiplied);
            image.setDevicePixelRatio(dpr);
            image.fill(Qt::transparent);
            bar.render(&image);
            auto pixel = [&](int x, int y) {
                return image.pixelColor(qRound(x * dpr), qRound(y * dpr));
            };
            // At both sides, the active color extends outside the hit
            // rectangle only at the bottom; the top corners are inset.
            assert(image.save(QStringLiteral("chrome-tabs-%1-%2.png").arg(QString::fromUtf8(theme)).arg(dpr)));
            for (const int x : {left - 4, right + 3}) {
                const QColor foot = pixel(x, bottom - 1), clear = pixel(x, bottom - 11);
                assert(qAbs(foot.red() - clear.red()) >= 8);
            }
            assert(pixel(left + 1, top + 1) != pixel(left + 1, top + 12));
            assert(pixel(right - 2, top + 1) != pixel(right - 2, top + 12));
        }

        if (width == 411) {
            assert(visibleApps >= 1 && visibleApps < 4);
            assert(overflow->isVisible() && activeVisible);
        }
        if (visibleApps > 0) assert(activeVisible);

        // Replacing both a long and short title must not change any geometry.
        auto snapshot = [&] {
            QList<QRect> positions{instance->parentWidget()->geometry()};
            for (auto* tab : buttons) {
                positions.push_back(tab->isVisible() ? tab->parentWidget()->geometry() : QRect());
            }
            return positions;
        };
        const auto before = snapshot();
        auto relabeled = tabs;
        relabeled[0].title = longTitle;
        relabeled[1].title = QStringLiteral("Tiny");
        window.setWindowTitle(longTitle);
        bar.setAppTabs(relabeled, activeId);
        QApplication::processEvents();
        assert(before == snapshot());
        bar.setAppTabs(tabs, activeId);
        window.setWindowTitle(QStringLiteral("emu-42"));
    }
}

int main(int argc, char** argv) {
    QApplication app(argc, argv);
    QFont fixtureFont = app.font();
    fixtureFont.setPixelSize(12);
    app.setFont(fixtureFont);
    checkNameAndHome("light");
    checkNameAndHome("dark");
    checkEvenTabs("light");
    checkEvenTabs("dark");
    std::cout << "Fishtank instance name and separate Home passed\n";
}
