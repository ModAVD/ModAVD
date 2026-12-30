// Copyright 2026 ModAVD contributors. SPDX-License-Identifier: Apache-2.0
// Link modavd-keymap.cpp, modavd-keymap-capture.cpp and Qt6 Widgets.
// Use the offscreen platform plugin. Only styling and pairing are stubbed.
#include "android/skin/qt/modavd-keymap-capture.h"
#include "android/skin/qt/modavd-keymap-save.h"
#include "android/skin/qt/modavd-keymap-style.h"
#include <QApplication>
#include <QDialog>
#include <QJsonArray>
#include <QKeyEvent>
#include <QMouseEvent>
#include <QTimer>
#include <QWheelEvent>
#include <cassert>

#ifdef NDEBUG
#error Compile this test with assertions enabled.
#endif

bool paired = true;
bool leanChinese() { return false; }
namespace modavd::keymap {
void dress(QWidget*) {}
bool canEditWheelAim() { return paired; }
bool canEditExtendedKeys() { return paired; }
}

int main(int argc, char** argv) {
    QApplication app(argc, argv);
    auto record = [](int scan, int key, Qt::KeyboardModifiers mods = {}) {
        QTimer::singleShot(0, [=] {
            auto* dialog = qobject_cast<QDialog*>(QApplication::activeModalWidget());
            assert(dialog);
            for (bool down : {true, false}) {
                if (scan) {
                    QKeyEvent event(down ? QEvent::KeyPress : QEvent::KeyRelease,
                                    key, mods, scan, 0, 0);
                    QApplication::sendEvent(dialog, &event);
                } else {
                    QMouseEvent event(down ? QEvent::MouseButtonPress : QEvent::MouseButtonRelease,
                                      {}, {}, Qt::MiddleButton, down ? Qt::MiddleButton : Qt::NoButton, mods);
                    QApplication::sendEvent(dialog, &event);
                }
            }
            if (dialog->isVisible()) dialog->reject();
        });
        return captureModavdKeymapTrigger(nullptr, {}, false);
    };
    assert(record(0x4f, Qt::Key_End, Qt::KeypadModifier)["code"] == "Numpad1");
    assert(record(0x4f, Qt::Key_1, Qt::KeypadModifier)["code"] == "Numpad1");
    assert(record(0x14f, Qt::Key_End)["code"] == "End");
    assert(record(0x57, Qt::Key_F11).isEmpty());
    assert(record(0x57, Qt::Key_F11, Qt::ShiftModifier)["code"] == "F11");
    assert(record(0x3e, Qt::Key_F4, Qt::AltModifier).isEmpty());
    assert(record(0x27, Qt::Key_Colon, Qt::ShiftModifier)["code"] == "Semicolon");
    const auto mouse = record(0, 0, Qt::ControlModifier);
    assert(mouse["code"] == "MouseMiddle" && mouse["modifiers"].toArray().contains("Control"));
    auto wheel = [](QPoint angle, Qt::KeyboardModifiers mods) {
        QTimer::singleShot(0, [=] {
            auto* dialog = qobject_cast<QDialog*>(QApplication::activeModalWidget());
            assert(dialog);
            QWheelEvent event({}, {}, {}, angle, Qt::NoButton, mods,
                              Qt::NoScrollPhase, false);
            QApplication::sendEvent(dialog, &event);
            if (dialog->isVisible()) dialog->reject();
        });
        return captureModavdKeymapTrigger(nullptr, {}, false);
    };
    assert(wheel({0, 120}, Qt::NoModifier)["code"] == "MouseWheelUp");
    assert(wheel({120, 0}, Qt::NoModifier).isEmpty());
    assert(wheel({120, -120}, Qt::AltModifier)["code"] == "MouseWheelDown");
#ifdef _WIN32
    const auto up = wheel({120, 0}, Qt::AltModifier);
    assert(up["code"] == "MouseWheelUp" && up["modifiers"].toArray().contains("Alt"));
    assert(wheel({-120, 0}, Qt::AltModifier)["code"] == "MouseWheelDown");
#endif
    paired = false;
    assert(wheel({0, 120}, Qt::NoModifier).isEmpty());
    assert(record(0, 0).isEmpty());
    assert(record(0x3b, Qt::Key_F1).isEmpty());
    assert(record(2, Qt::Key_1)["code"] == "Digit1");
}
