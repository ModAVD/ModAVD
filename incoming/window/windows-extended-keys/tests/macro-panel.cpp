// Copyright 2026 ModAVD contributors. SPDX-License-Identifier: Apache-2.0
// Link modavd-keymap.cpp and modavd-keymap-macro-panel.cpp with Qt6 Widgets.
// Only styling and language are stubbed. Use the offscreen platform plugin.
#include "android/skin/qt/modavd-keymap-macro-panel.h"
#include "android/skin/qt/modavd-keymap-style.h"
#include <QApplication>
#include <QComboBox>
#include <QDialog>
#include <QMenu>
#include <QPushButton>
#include <QSpinBox>
#include <cassert>
#ifdef NDEBUG
#error Compile with assertions enabled
#endif

bool leanChinese() { return false; }
namespace modavd::keymap {
void dress(QWidget*) {}
void dress(QMenu*) {}
void setRole(QWidget*, const char*) {}
}

int main(int argc, char** argv) {
    QApplication app(argc, argv);
    QJsonObject step{{"op", "tap"}, {"slot", 0}, {"point", QJsonArray{.3, .4}}, {"durationMs", 40}};
    QJsonObject m{{"id", "m"}, {"name", "test"}, {"viewport", QJsonObject{}}, {"mode", "once"},
                  {"reentry", "ignore"}, {"onPress", QJsonArray{step}}};
    modavd::keymap::MacroPanel panel(nullptr, m, true, "A", false, true);
    QJsonObject result;
    panel.apply = [&](QJsonObject value) { result = value; };
    panel.show();
    assert(!panel.changed());
    panel.alignCanvas(QRect(20, 360, 720, 120), true);
    auto button = [&](QString text) -> QPushButton* {
        for (auto* b : panel.findChildren<QPushButton*>())
            if (b->text() == text) return b;
        return nullptr;
    };
    button("Once")->click();
    auto* dialog = qobject_cast<QDialog*>(QApplication::activeModalWidget());
    assert(dialog);
    const auto options = dialog->findChildren<QComboBox*>();
    assert(options.size() == 3);
    options[0]->setCurrentIndex(options[0]->findData("holdLoop"));
    options[2]->setCurrentIndex(1);
    dialog->accept();
    assert(panel.holdLoop() && !button("On release")->isEnabled());
    button("Apply to draft")->click();
    assert(result["mode"] == "holdLoop" && result["loopCount"] == 3 && result["loopIntervalMs"] == 100);
    button("Undo")->click();
    assert(!panel.holdLoop() && button("On release")->isEnabled());
    auto* menu = button("More")->menu();
    for (auto* action : menu->actions())
        if (action->text() == "Android Home") action->trigger();
    button("Apply to draft")->click();
    assert(result["onPress"].toArray().size() == 2);
    assert(result["onPress"].toArray().last().toObject()["key"] == "HOME");
}
