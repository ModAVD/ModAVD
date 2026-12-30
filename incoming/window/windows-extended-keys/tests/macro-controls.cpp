// Copyright 2026 ModAVD contributors. SPDX-License-Identifier: Apache-2.0
// Link with modavd-keymap.cpp and Qt6Core, with assertions enabled.
#include "android/skin/qt/modavd-keymap.h"
#include "android/skin/linux_keycodes.h"
#include <QCoreApplication>
#include <QJsonArray>
#include <cassert>
#include <functional>
#ifdef NDEBUG
#error Compile with assertions enabled
#endif

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    using Touch = ModavdKeymap::Touch;
    static qint64 now = 0;
    QJsonObject doc;
    QVector<int> events;
    ModavdKeymap::Output out;
    out.snapshot = [&](QObject*, quint32, auto done) { done(doc); };
    std::function<void()> onChange;
    out.cursorTarget = [](QPointF, std::optional<QPoint>) { return QPointF(.5, .5); };
    out.changed = [&] { if (onChange) onChange(); };
    out.touch = [&](Touch phase, int, QPointF) { events.append(phase == Touch::Down ? 1 : -1); };
    out.key = [&](int code, bool down) { events.append(down ? code : -code); };
    ModavdKeymap map({}, out, [] { return now; });
    map.viewportChanged({800, 400}, 0);
    const QJsonObject caps{{"protocol", 1}, {"execute", QJsonArray{
        "keymap.v1", "keymap.v2", "wheelAim.v1", "extendedKeys.v1", "macro.once.v2", "macro.controls.v2", "macro.pressRelease.v2"}}};
    map.setCapabilities(caps);
    const QJsonObject view{{"displayId", 0}, {"width", 800}, {"height", 400}, {"rotation", 0}};
    const QJsonObject tap{{"op", "tap"}, {"slot", 0}, {"point", QJsonArray{.5, .5}}, {"durationMs", 40}};
    const QJsonObject button{{"type", "button"}, {"device", "keyboard"}, {"code", "KeyA"}};
    QJsonObject macro{{"id", "m"}, {"name", "test"}, {"viewport", view}, {"mode", "holdLoop"},
                     {"loopIntervalMs", 60}, {"reentry", "ignore"}, {"onPress", QJsonArray{tap}}};
    auto load = [&](QJsonObject trigger, QJsonArray bindings = {}) {
        events.clear();
        QJsonObject binding{{"id", "a"}, {"trigger", trigger},
                            {"action", QJsonObject{{"type", "macroRef"}, {"macroId", "m"}}}};
        bindings.append(binding);
        QJsonObject p{{"id", "p"}, {"name", "test"}, {"viewport", view}, {"bindings", bindings}};
        doc = {{"schemaVersion", 2}, {"revision", 1}, {"enabled", true}, {"activeProfileId", "p"},
               {"profiles", QJsonArray{p}}, {"macros", QJsonArray{macro}}};
        map.reload();
        assert(map.runtime()["state"] == "active");
    };
    auto key = [&](bool down, bool repeat = false, int mods = 0) {
        return map.input(30, "KeyA", mods, down, repeat, true, false);
    };
    auto shift = [&](bool down) {
        return map.input(42, "Shift", down ? ModavdKeymap::Shift : 0, down, false, true, false);
    };
    auto advance = [&](int ms) {
        now += ms;
        map.input(99, {}, 0, false, false, false, false);
    };
    load(button);
    assert(key(true) && key(true, true) && map.looping());
    advance(40);
    advance(59);
    assert(events == QVector<int>({1, -1}));
    advance(1);
    assert(key(false) && !map.looping());
    advance(100);
    assert(events == QVector<int>({1, -1, 1, -1}));
    assert(key(true));
    advance(40);
    now += 60;
    assert(key(false) && !map.looping() && events.size() == 6); // release exactly at next run
    QJsonObject chord = button;
    chord["modifiers"] = QJsonArray{"Shift"};
    load(chord);
    assert(shift(true) && key(true, false, ModavdKeymap::Shift));
    assert(shift(false) && key(false) && !map.looping());
    assert(events == QVector<int>({1, -1}));
    QJsonObject bare{{"type", "modifier"}, {"key", "Shift"}, {"mode", "immediateHold"}};
    load(bare);
    assert(shift(true) && map.looping() && shift(false) && !map.looping());
    macro["mode"] = "toggleLoop";
    bare["mode"] = "isolatedTap";
    load(bare);
    assert(shift(true) && !map.looping() && shift(false) && map.looping());
    assert(shift(true) && shift(false) && !map.looping());
    assert(events == QVector<int>({1, -1}));
    // Enter and NumpadEnter share a virtual key, including its repeat flag.
    QJsonObject keypad = button;
    keypad["code"] = "NumpadEnter";
    load(keypad);
    assert(map.input(0x11c, "NumpadEnter", 0, true, false, true, false));
    assert(map.input(0x11c, "NumpadEnter", 0, false, false, true, false));
    advance(40);
    assert(!map.input(0x1c, "Enter", 0, true, false, true, false));
    now += 60;
    assert(map.input(0x11c, "NumpadEnter", 0, true, true, true, false));
    assert(!map.looping() && events == QVector<int>({1, -1}));
    assert(map.input(0x11c, "NumpadEnter", 0, false, false, true, false));
    assert(!map.input(0x1c, "Enter", 0, false, false, true, false));
    macro["loopCount"] = 2;
    load(button);
    assert(key(true) && key(true, true) && key(false) && map.looping());
    advance(40);
    advance(60);
    advance(40);
    assert(!map.looping() && events.size() == 4);
    macro["loopDurationMs"] = 25;
    assert(!ModavdKeymap::validMacro(macro));
    macro.remove("loopCount");
    load(button);
    assert(key(true) && key(false));
    advance(25);
    assert(!map.looping() && events == QVector<int>({1, -1}));
    macro.remove("loopDurationMs");
    load(button);
    assert(key(true) && key(false));
    map.setEmergencyStopped(true);
    advance(100);
    assert(!map.looping() && events.size() == 2);
    map.setEmergencyStopped(false);
    assert(key(true) && key(false));
    map.setCapabilities({{"protocol", 1}, {"execute", QJsonArray{"keymap.v2", "macro.once.v2"}}});
    assert(!map.looping() && events.size() == 4 && map.runtime()["state"] == "unsupported");
    map.setCapabilities(caps);
    macro["loopIntervalMs"] = 19;
    assert(!ModavdKeymap::validMacro(macro));
    macro.remove("loopIntervalMs");
    macro["mode"] = "once";
    macro["reentry"] = "restart";
    load(button);
    assert(key(true) && key(false));
    advance(10);
    assert(key(true) && key(false));
    advance(30);
    assert(events == QVector<int>({1, -1, 1}));
    advance(10);
    assert(events.size() == 4);
    const QJsonObject back{{"op", "systemKey"}, {"key", "BACK"}};
    const QJsonObject home{{"op", "systemKey"}, {"key", "HOME"}};
    // A new press at the timer boundary replaces the old navigation or tap.
    for (const auto& next : {home, tap}) {
        macro["onPress"] = QJsonArray{QJsonObject{{"op", "wait"}, {"durationMs", 100}}, next};
        load(button);
        assert(key(true) && key(false));
        now += 100;
        assert(key(true) && key(false) && events.isEmpty());
        advance(99);
        assert(events.isEmpty());
        advance(1);
        advance(40);
        assert(events == (next == home ? QVector<int>({LINUX_KEY_HOME, -LINUX_KEY_HOME})
                                      : QVector<int>({1, -1})));
    }
    // An automatic repeat must not postpone the original run.
    load(button);
    assert(key(true));
    now += 100;
    assert(key(true, true) && events == QVector<int>({1}));
    assert(key(false));
    advance(40);
    assert(events == QVector<int>({1, -1}));

    macro["onPress"] = QJsonArray{tap, back, home};
    load(button);
    assert(key(true) && key(false));
    advance(40);
    advance(1);
    assert(events == QVector<int>({1, -1, LINUX_KEY_BACK, -LINUX_KEY_BACK, LINUX_KEY_HOME, -LINUX_KEY_HOME}));

    // Navigation cancels a sequence whose second tap is due in the same tick.
    QJsonObject triggerB = button;
    triggerB["code"] = "KeyB";
    const QJsonObject step{{"type", "tap"}, {"point", QJsonArray{.2, .2}}, {"durationMs", 40}};
    const QJsonObject sequence{{"type", "sequence"}, {"steps", QJsonArray{step, step}}};
    const QJsonObject bindingB{{"id", "b"}, {"trigger", triggerB}, {"action", sequence}};
    macro["reentry"] = "ignore";
    for (const auto& navigation : {back, home}) {
        const int code = navigation == back ? LINUX_KEY_BACK : LINUX_KEY_HOME;
        macro["onPress"] = QJsonArray{QJsonObject{{"op", "wait"}, {"durationMs", 40}}, navigation};
        load(button, QJsonArray{bindingB});
        assert(map.input(48, "KeyB", 0, true, false, true, false));
        assert(map.input(48, "KeyB", 0, false, false, true, false));
        assert(key(true) && key(false));
        assert(events == QVector<int>({1}));
        advance(40);
        advance(1);
        advance(100);
        assert(events == QVector<int>({1, -1, code, -code}));
    }

    // An on-time release cancels a queued press frame before navigation.
    macro["mode"] = "pressRelease";
    macro["onRelease"] = QJsonArray{tap};
    load(button);
    assert(key(true));
    now += 40;
    assert(key(false));
    advance(40);
    assert(events == QVector<int>({1, -1}));
    macro.remove("onRelease");
    macro["mode"] = "once";

    // The second wheel notch must not tap the screen after navigation.
    const QJsonObject wheel{{"type", "button"}, {"device", "mouse"}, {"code", "MouseWheelUp"}};
    const QJsonObject wheelBinding{{"id", "w"}, {"trigger", wheel}, {"action", step}};
    load(button, QJsonArray{wheelBinding});
    assert(map.wheelInput(240, 0, {}));
    assert(key(true) && key(false));
    advance(40);
    advance(40);
    assert(events == QVector<int>({1, -1, LINUX_KEY_HOME, -LINUX_KEY_HOME}));

    // The slot error callback can revoke capabilities before beginContact returns.
    QJsonArray full;
    for (int slot = 0; slot < 8; ++slot)
        full.append(QJsonObject{{"op", "touchDown"}, {"slot", slot}, {"point", QJsonArray{.5, .5}}});
    full.append(QJsonObject{{"op", "wait"}, {"durationMs", 40}});
    full.append(QJsonObject{{"op", "releaseMacroTouches"}});
    macro["onPress"] = full;
    load(button, QJsonArray{bindingB});
    assert(key(true) && key(false) && events.size() == 8);
    onChange = [&] { map.setCapabilities({}); };
    assert(map.input(48, "KeyB", 0, true, false, true, false));
    onChange = {};
    assert(map.runtime()["state"] == "unsupported");
    advance(100);
    assert(events.count(1) == 8 && events.count(-1) == 8);

    // Releasing the first held contact clears the slot error. A synchronous
    // capability change can then cancel even the navigating macro itself.
    map.setCapabilities(caps);
    QJsonArray held{bindingB};
    for (int i = 0; i < 8; ++i) {
        QJsonObject trigger = button;
        trigger["code"] = "Key" + QString(QChar('C' + i));
        held.append(QJsonObject{{"id", QString::number(i)}, {"trigger", trigger},
                               {"action", QJsonObject{{"type", "hold"}, {"point", QJsonArray{.4, .4}}}}});
    }
    macro["onPress"] = QJsonArray{QJsonObject{{"op", "wait"}, {"durationMs", 40}}, back, tap};
    load(button, held);
    assert(key(true) && key(false));
    for (int i = 0; i < 8; ++i)
        assert(map.input(100 + i, "Key" + QString(QChar('C' + i)), 0, true, false, true, false));
    assert(map.input(48, "KeyB", 0, true, false, true, false));
    assert(events.size() == 8);
    onChange = [&] { map.setCapabilities({}); };
    advance(40);
    onChange = {};
    advance(100);
    assert(map.runtime()["state"] == "unsupported");
    assert(events.size() == 16 && events.count(-1) == 8);

    macro["onPress"] = QJsonArray{QJsonObject{{"op", "systemKey"}, {"key", "ESCAPE"}}};
    assert(!ModavdKeymap::validMacro(macro));
}
