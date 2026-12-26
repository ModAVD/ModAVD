// Copyright 2026 jinghero
// SPDX-License-Identifier: Apache-2.0
// Link with modavd-keymap.cpp, modavd-keymap-macro-panel.cpp and Qt Core/Gui/Widgets.
#include "android/skin/qt/modavd-keymap-macro-panel.h"
#include "android/skin/qt/modavd-keymap-macro-edit.h"
#include "android/skin/qt/modavd-keymap-style.h"
#include <QApplication>
#include <QKeyEvent>
#include <QLineEdit>
#include <QListWidget>
#include <QMenu>
#include <QMouseEvent>
#include <QScrollBar>
#include <QPushButton>
#include <QSpinBox>
#include <cstdio>

bool leanChinese() { return false; }
namespace modavd::keymap {
void setRole(QWidget*, const char*) {}
void dress(QMenu*) {}
}

#define CHECK(condition) do { if (!(condition)) qFatal("Failed at line %d: %s", __LINE__, #condition); } while (false)

int main(int argc, char** argv) {
    using namespace modavd::keymap;
    QApplication app(argc, argv);
    const QRect rect(0, 0, 1001, 501);
    QJsonObject view{{"width", rect.width()}, {"height", rect.height()}, {"rotation", 0}, {"displayId", 0}};
    QJsonObject macro{{"id", "test"}, {"name", "test"}, {"mode", "once"}, {"reentry", "ignore"},
                      {"viewport", view}, {"onPress", QJsonArray{}}};
    QWidget parent;
    MacroPanel panel(&parent, macro, true, "F", false);
    panel.alignCanvas(QRect(0, 0, 1, 1), true);
    QJsonObject result;
    panel.apply = [&](QJsonObject value) { result = value; };
    auto click = [&](const char* text) {
        for (auto* b : panel.findChildren<QPushButton*>()) {
            if (b->text() == text) {
                b->click();
                return;
            }
        }
        qFatal("Missing control: %s", text);
    };
    auto move = [&](QPointF a, QPointF b, bool abort = false) {
        panel.pointer(a, rect, PointEvent::Press);
        panel.pointer(b, rect, PointEvent::Move);
        panel.pointer(b, rect, abort ? PointEvent::Cancel : PointEvent::Release);
    };
    auto apply = [&] {
        result = {};
        click("Apply to draft");
        return result["onPress"].toArray();
    };
    auto* list = panel.findChild<QListWidget*>();
    CHECK(list);
    click("Wait");
    CHECK(apply().isEmpty());
    click("Swipe");
    move({100, 100}, {100, 100});
    CHECK(list->count() == 1);
    click("Swipe");
    move({100, 100}, {700, 300});
    auto swipe = apply().at(1).toObject();
    CHECK(swipe["from"] == QJsonArray({0.1, 0.2}));
    CHECK(swipe["to"] == QJsonArray({0.7, 0.6}));
    move({700, 300}, {850, 350}, true);
    CHECK(apply().at(1) == swipe);
    move({700, 300}, {850, 350});
    CHECK(apply().at(1).toObject()["to"] == QJsonArray({0.85, 0.7}));
    click("Undo");
    CHECK(apply().at(1) == swipe);
    click("Redo");
    CHECK(apply().at(1) != swipe);
    click("Undo");
    move({400, 200}, {1000, 500});
    const auto shifted = apply().at(1).toObject();
    CHECK(shifted["to"] == QJsonArray({1., 1.}));
    CHECK(qAbs(shifted["from"].toArray()[0].toDouble() - .4) < 1e-9);
    CHECK(qAbs(shifted["from"].toArray()[1].toDouble() - .6) < 1e-9);
    click("Tap");
    move({-1, 501}, {-1, 501});
    CHECK(apply().at(2).toObject()["point"] == QJsonArray({0., 1.}));
    CHECK(list->model()->moveRow({}, 2, {}, 0));
    app.processEvents();
    CHECK(apply().first().toObject()["op"] == "tap");

    // The overlay never takes focus. Arrow keys still reach the list while
    // the mouse is down. The drag must not add a point to the adjacent wait.
    const auto original = apply();
    auto key = [list](int code) {
        QKeyEvent press(QEvent::KeyPress, code, Qt::NoModifier);
        QApplication::sendEvent(list, &press);
    };
    panel.pointer({0, 500}, rect, PointEvent::Press);
    panel.pointer({80, 460}, rect, PointEvent::Move);
    key(Qt::Key_Down);
    panel.pointer({150, 400}, rect, PointEvent::Release);
    const auto moved = apply();
    CHECK(moved.size() == 3 && moved[1] == original[1] && moved[2] == original[2]);
    CHECK(moved[0].toObject()["point"] == QJsonArray({0.15, 0.8}));
    CHECK(list->currentRow() == 0);
    click("Undo");
    CHECK(apply() == original);

    // A second touch action is a valid coordinate target too, so verify its
    // contents rather than relying only on validation to detect a wrong edit.
    panel.pointer({0, 500}, rect, PointEvent::Press);
    list->setCurrentRow(2);
    panel.pointer({100, 350}, rect, PointEvent::Release);
    CHECK(apply()[2] == original[2] && list->currentRow() == 0);
    click("Undo");
    click("Tap");
    panel.pointer({300, 150}, rect, PointEvent::Press);
    key(Qt::Key_Up);
    panel.pointer({350, 100}, rect, PointEvent::Release);
    auto inserted = apply();
    CHECK(inserted.size() == 4 && inserted[0] == original[0]);
    CHECK(inserted[1].toObject()["point"] == QJsonArray({0.35, 0.2}));
    click("Undo");
    CHECK(apply() == original);
    key(Qt::Key_Down);
    CHECK(list->currentRow() == 1);

    // Do not snapshot a half-finished drag through another edit. Switching
    // phases cancels it, and mouse-up must not modify the new phase.
    panel.pointer({0, 500}, rect, PointEvent::Press);
    panel.pointer({75, 450}, rect, PointEvent::Move);
    click("Copy");
    click("Next");
    CHECK(list->count() == 3 && list->currentRow() == 0);
    click("On release");
    panel.pointer({150, 400}, rect, PointEvent::Release);
    CHECK(list->count() == 0 && apply() == original && !result.contains("onRelease"));
    click("Hold");
    move({200, 250}, {200, 250});
    apply();
    CHECK(result["mode"] == "pressRelease" && result["onRelease"].toArray().size() == 1);
    click("Delete");
    apply();
    CHECK(result["mode"] == "once" && !result.contains("onRelease"));
    click("On press");
    for (auto* spin : panel.findChildren<QSpinBox*>())
        if (spin->accessibleName() == "Duration") spin->setValue(10000);
    for (int i = 0; i < 5; ++i) click("Copy");
    CHECK(apply().isEmpty());
    click("Undo");
    CHECK(!apply().isEmpty());
    click("Swipe");
    panel.pointer({100, 50}, rect, PointEvent::Press);
    panel.alignCanvas({}, false);
    CHECK(apply().size() == 7);
    QJsonObject action{{"type", "macroRef"}, {"macroId", "test"}};
    QJsonArray bindings{QJsonObject{{"id", "f"}, {"action", action}}};
    QJsonObject profile{{"id", "one"}, {"bindings", bindings}, {"viewport", view}};
    auto other = profile;
    other.insert("id", "two");
    QJsonObject doc{{"profiles", QJsonArray{profile, other}}, {"macros", QJsonArray{result}}};
    CHECK(editMacros(doc, profile, view, 0) == MacroEdit::Ok);
    CHECK(doc["macros"].toArray().size() == 2 && doc["macros"].toArray().first() == result);
    CHECK(profile["bindings"] != bindings && other["bindings"] == bindings);
    QJsonObject held{{"op", "touchDown"}, {"slot", 1}, {"point", QJsonArray{0.25, 0.5}}};
    QJsonObject wait{{"op", "wait"}, {"durationMs", 50}};
    QJsonObject up{{"op", "touchUp"}, {"slot", 1}};
    macro.insert("onPress", QJsonArray{held, wait, up});
    MacroPanel advanced(&parent, macro, true, "F", false);
    advanced.alignCanvas(QRect(0, 0, 1, 1), true);
    advanced.apply = [&](QJsonObject value) { result = value; };
    CHECK(!advanced.changed());
    advanced.pointer({250, 250}, rect, PointEvent::Press);
    advanced.pointer({500, 100}, rect, PointEvent::Release);
    CHECK(advanced.changed());
    result = {};
    for (auto* b : advanced.findChildren<QPushButton*>())
        if (b->text() == "Apply to draft") b->click();
    held.insert("point", QJsonArray{0.5, 0.2});
    CHECK(result["onPress"] == QJsonArray({held, wait, up}));
    // Relayout must keep the controls inside the selected item, even after
    // a scroll, an edit which rebuilds the model, and a timeline drag.
    QJsonArray many;
    for (int i = 0; i < 36; ++i) many.append(i % 2 ? swipe : wait);
    macro.insert("onPress", many);
    MacroPanel longPanel(&parent, macro, true, "G", false);
    longPanel.apply = [&](QJsonObject value) { result = value; };
    longPanel.alignCanvas(QRect(0, 0, 1, 1), true);
    longPanel.resize(450, 560);
    parent.setAttribute(Qt::WA_DontShowOnScreen);
    parent.show();
    app.processEvents();
    auto* rows = longPanel.findChild<QListWidget*>();
    auto* details = longPanel.findChild<QWidget*>("macroDetails");
    CHECK(rows && details && rows->verticalScrollBar()->maximum() > 0);
    auto checkPosition = [&] {
        app.processEvents();
        const auto bounds = rows->visualItemRect(rows->currentItem());
        CHECK(details->isVisible());
        CHECK(bounds.contains(details->geometry()));
        CHECK(rows->viewport()->rect().contains(details->geometry()));
    };
    for (int i : {35, 3, 14, 18, 31}) {
        rows->setCurrentRow(i);
        checkPosition();
    }
    for (auto* spin : details->findChildren<QSpinBox*>())
        if (spin->accessibleName() == "Duration") spin->setValue(720);
    checkPosition();
    for (auto* b : longPanel.findChildren<QPushButton*>())
        if (b->text() == "Apply to draft") b->click();
    const auto saved = result["onPress"].toArray();
    CHECK(saved.size() == 36 && saved[31].toObject()["durationMs"] == 720);
    CHECK(saved[30] == wait && saved[32] == wait && saved[33] == swipe);
    QWidget* timeline = nullptr;
    for (auto* child : longPanel.findChildren<QWidget*>())
        if (child->accessibleName() == "Preview timeline") timeline = child;
    CHECK(timeline);
    auto scrub = [&](QEvent::Type type, double x) {
        const QPointF position(timeline->width() * x, 8);
        QMouseEvent event(type, position, position, Qt::LeftButton,
                          type == QEvent::MouseButtonRelease ? Qt::NoButton : Qt::LeftButton,
                          Qt::NoModifier);
        QApplication::sendEvent(timeline, &event);
    };
    scrub(QEvent::MouseButtonPress, 0.);
    CHECK(rows->currentRow() == 0 && details->isHidden());
    scrub(QEvent::MouseButtonRelease, 1.);
    CHECK(rows->currentRow() == 35);
    checkPosition();

    // The canvas and the timeline never take focus. A number still being
    // typed must survive a press on either, on the step it was typed for.
    auto typeDuration = [&](int row, const char* text) {
        rows->setCurrentRow(row);
        app.processEvents();
        for (auto* spin : details->findChildren<QSpinBox*>())
            if (spin->accessibleName() == "Duration") spin->findChild<QLineEdit*>()->setText(text);
    };
    auto press = [&](const char* text) {
        for (auto* b : longPanel.findChildren<QPushButton*>())
            if (b->text() == text) return b->click();
        qFatal("Missing control: %s", text);
    };
    auto stepsNow = [&] {
        press("Apply to draft");
        return result["onPress"].toArray();
    };
    auto durationOf = [](const QJsonArray& steps, int row) {
        return steps[row].toObject()["durationMs"].toInt();
    };
    typeDuration(31, "650");
    longPanel.pointer({700, 300}, rect, PointEvent::Press);
    longPanel.pointer({800, 350}, rect, PointEvent::Release);
    auto typed = stepsNow();
    CHECK(durationOf(typed, 31) == 650);
    CHECK(typed[31].toObject()["to"] == QJsonArray({0.8, 0.7}));
    CHECK(typed[29] == swipe && typed[33] == swipe);
    typeDuration(31, "660");
    scrub(QEvent::MouseButtonPress, 0.);
    scrub(QEvent::MouseButtonRelease, 0.);
    typed = stepsNow();
    CHECK(typed[0] == wait && durationOf(typed, 31) == 660);
    // The chosen tool still places its point after the number is applied.
    rows->setCurrentRow(31);
    press("Tap");
    for (auto* spin : details->findChildren<QSpinBox*>())
        if (spin->accessibleName() == "Duration") spin->findChild<QLineEdit*>()->setText("670");
    longPanel.pointer({500, 250}, rect, PointEvent::Press);
    longPanel.pointer({500, 250}, rect, PointEvent::Release);
    typed = stepsNow();
    CHECK(typed.size() == 37 && durationOf(typed, 31) == 670);
    CHECK(typed[32].toObject()["point"] == QJsonArray({0.5, 0.5}));
    std::puts("Macro panel tests passed.");
}
