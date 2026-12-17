// Copyright 2026 wess09
// SPDX-License-Identifier: Apache-2.0
#include "android/skin/qt/lean-title-bar.h"

#include <QApplication>
#include <QLabel>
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
    window.setWindowTitle(QStringLiteral("Next instance 12"));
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

    window.setWindowTitle(QStringLiteral("Renamed & <Next> 42"));
    QApplication::processEvents();
    assert(instance->text() == QStringLiteral("Renamed && <Next> 42"));
    assert(instance->accessibleName() == window.windowTitle());
    assert(instance->toolTip().contains(QStringLiteral("&amp; &lt;Next&gt;")));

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

int main(int argc, char** argv) {
    QApplication app(argc, argv);
    checkNameAndHome("light");
    checkNameAndHome("dark");
    std::cout << "Fishtank instance name and separate Home passed\n";
}
