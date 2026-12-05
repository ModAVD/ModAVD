// Copyright 2026 ModAVD contributors. SPDX-License-Identifier: Apache-2.0
#include "android/skin/qt/modavd-keymap-capture.h"

#include <QAction>
#include <QApplication>
#include <QDialog>
#include <QJsonArray>
#include <QKeyEvent>
#include <QMouseEvent>
#include <QTimer>
#include <QToolButton>
#include <cstdlib>
#include <functional>

namespace {
void check(bool result, const char* what) {
    if (!result) qFatal("Capture regression: %s", what);
}

void key(QWidget& target, QEvent::Type type, Qt::Key code, int scan,
         Qt::KeyboardModifiers mods = {}) {
    QKeyEvent event(type, code, mods, scan, 0, 0);
    QApplication::sendEvent(&target, &event);
}

void right(QDialog& target, QEvent::Type type) {
    const QPointF pos(10, 10);
    QMouseEvent event(type, pos, target.mapToGlobal(pos.toPoint()), Qt::RightButton,
                      type == QEvent::MouseButtonPress ? Qt::RightButton : Qt::NoButton,
                      Qt::ShiftModifier);
    QApplication::sendEvent(&target, &event);
}

QJsonObject capture(QWidget& parent, bool hold,
                    const std::function<void(QDialog&)>& interact) {
    // The public capture call opens a nested event loop.
    QTimer::singleShot(0, &parent, [&] {
        auto* dialog = qobject_cast<QDialog*>(QApplication::activeModalWidget());
        check(dialog != nullptr, "capture did not open a modal dialog");
        interact(*dialog);
        check(!dialog->isVisible(), "draft was not accepted after the last release");
    });
    return captureModavdKeymapTrigger(&parent, {}, hold);
}
}  // namespace

int main(int argc, char** argv) {
    QApplication app(argc, argv);
    QWidget parent;
    QAction normal("Normal action", &parent);
    QToolButton button(&parent);
    button.setDefaultAction(&normal);
    int activations = 0;
    QObject::connect(&normal, &QAction::triggered, [&] { ++activations; });
    parent.show();
    app.processEvents();
    check(argc == 2 && qFuzzyCompare(parent.devicePixelRatioF(), std::atof(argv[1])),
          "offscreen device pixel ratio does not match the requested scale");

    struct Modifier {
        Qt::Key key;
        Qt::KeyboardModifier flag;
        int left, right;
        const char* name;
    };
    const Modifier modifiers[] = {
        {Qt::Key_Shift, Qt::ShiftModifier, 0x2a, 0x36, "Shift"},
        {Qt::Key_Control, Qt::ControlModifier, 0x1d, 0x11d, "Control"},
        {Qt::Key_Alt, Qt::AltModifier, 0x38, 0x138, "Alt"},
    };
    for (const auto& m : modifiers) {
        for (int scan : {m.left, m.right}) {
            for (bool hold : {false, true}) {
                const auto trigger = capture(parent, hold, [&](QDialog& d) {
                    // QKeyEvent::modifiers() toggles the key's own bit. Cover
                    // both Qt-reported forms on both physical sides.
                    const auto mask = hold ? m.flag : Qt::NoModifier;
                    key(d, QEvent::KeyPress, m.key, scan, mask);
                    check(d.isVisible(), "bare modifier accepted on press");
                    key(d, QEvent::KeyRelease, m.key, scan, mask);
                });
                check(trigger == QJsonObject{{"type", "modifier"}, {"key", m.name},
                        {"mode", hold ? "immediateHold" : "isolatedTap"}},
                      "bare modifier captured as the wrong trigger");
            }
        }
    }
    for (const auto& m : modifiers) {
        for (bool hold : {false, true}) {
            for (bool releaseLeftFirst : {false, true}) {
                const auto trigger = capture(parent, hold, [&](QDialog& d) {
                    key(d, QEvent::KeyPress, m.key, m.left);
                    key(d, QEvent::KeyPress, m.key, m.right, m.flag);
                    const int first = releaseLeftFirst ? m.left : m.right;
                    const int last = releaseLeftFirst ? m.right : m.left;
                    key(d, QEvent::KeyRelease, m.key, first);
                    check(d.isVisible(), "same-family modifier accepted before both sides released");
                    key(d, QEvent::KeyRelease, m.key, last);
                });
                check(trigger == QJsonObject{{"type", "modifier"}, {"key", m.name},
                            {"mode", hold ? "immediateHold" : "isolatedTap"}},
                      "same-family modifier did not capture after both sides released");
            }
        }
    }
    const auto rearmed = capture(parent, false, [&](QDialog& d) {
        key(d, QEvent::KeyPress, Qt::Key_Shift, 0x2a);
        key(d, QEvent::KeyPress, Qt::Key_Control, 0x1d, Qt::ShiftModifier);
        key(d, QEvent::KeyRelease, Qt::Key_Control, 0x1d, Qt::ShiftModifier);
        check(d.isVisible(), "opposite-family release accepted a bare modifier");
        key(d, QEvent::KeyPress, Qt::Key_Shift, 0x36, Qt::ShiftModifier);
        key(d, QEvent::KeyRelease, Qt::Key_Shift, 0x2a);
        key(d, QEvent::KeyRelease, Qt::Key_Shift, 0x36);
        check(d.isVisible(), "second physical side rearmed an invalidated modifier");
        key(d, QEvent::KeyPress, Qt::Key_Shift, 0x36);
        key(d, QEvent::KeyRelease, Qt::Key_Shift, 0x36);
    });
    check(rearmed == QJsonObject{{"type", "modifier"}, {"key", "Shift"}, {"mode", "isolatedTap"}},
          "fresh modifier press did not rearm capture after all keys released");
    for (bool mouseFirst : {false, true}) {
        const auto chord = capture(parent, false, [&](QDialog& d) {
            key(d, QEvent::KeyPress, Qt::Key_Shift, 0x36);
            right(d, QEvent::MouseButtonPress);
            if (mouseFirst) right(d, QEvent::MouseButtonRelease);
            else key(d, QEvent::KeyRelease, Qt::Key_Shift, 0x36);
            check(d.isVisible(), "chord closed while a physical input remained down");
            if (mouseFirst) key(d, QEvent::KeyRelease, Qt::Key_Shift, 0x36);
            else right(d, QEvent::MouseButtonRelease);
        });
        check(chord == QJsonObject{{"type", "button"}, {"device", "mouse"},
                    {"code", "MouseRight"}, {"modifiers", QJsonArray{"Shift"}}},
              "Shift and right mouse did not produce one mouse chord");
    }
    const auto escape = capture(parent, false, [&](QDialog& d) {
        QKeyEvent shortcut(QEvent::ShortcutOverride, Qt::Key_Escape, {});
        shortcut.ignore();
        QApplication::sendEvent(&d, &shortcut);
        check(shortcut.isAccepted(), "shortcut override escaped the recorder");
        key(d, QEvent::KeyPress, Qt::Key_Escape, 1);
        key(d, QEvent::KeyRelease, Qt::Key_Escape, 1);
    });
    check(escape["code"] == "Escape", "Escape dismissed the dialog instead of binding");
    const auto recovered = capture(parent, false, [&](QDialog& d) {
        key(d, QEvent::KeyPress, Qt::Key_Shift, 0x2a);
        right(d, QEvent::MouseButtonPress);
        QEvent deactivate(QEvent::WindowDeactivate);
        QApplication::sendEvent(&d, &deactivate);
        right(d, QEvent::MouseButtonRelease);
        key(d, QEvent::KeyRelease, Qt::Key_Shift, 0x2a);
        check(d.isVisible(), "stale release accepted a chord after deactivation");
        key(d, QEvent::KeyPress, Qt::Key_Q, 0x10);
        key(d, QEvent::KeyRelease, Qt::Key_Q, 0x10);
    });
    check(recovered["code"] == "KeyQ" && recovered["modifiers"].toArray().isEmpty(),
          "abandoned modifiers or mouse button remained in a fresh binding");
    check(activations == 0, "capture triggered the parent action");
    key(button, QEvent::KeyPress, Qt::Key_Space, 0x39);
    key(button, QEvent::KeyRelease, Qt::Key_Space, 0x39);
    check(activations == 1, "normal tool button action did not resume after capture");
}
