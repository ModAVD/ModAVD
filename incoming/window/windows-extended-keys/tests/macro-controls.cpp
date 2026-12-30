// Copyright 2026 ModAVD contributors. SPDX-License-Identifier: Apache-2.0
// Link with modavd-keymap.cpp and Qt6Core, with assertions enabled.
#include "android/skin/qt/modavd-keymap.h"
#include "android/skin/linux_keycodes.h"
#include <QCoreApplication>
#include <QJsonArray>
#include <cassert>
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
    out.changed = [] {};
    out.touch = [&](Touch phase, int, QPointF) { events.append(phase == Touch::Down ? 1 : -1); };
    out.key = [&](int code, bool down) { events.append(down ? code : -code); };
    ModavdKeymap map({}, out, [] { return now; });
    map.viewportChanged({800, 400}, 0);
    const QJsonObject caps{{"protocol", 1}, {"execute", QJsonArray{
        "keymap.v1", "keymap.v2", "macro.once.v2", "macro.controls.v2", "macro.pressRelease.v2"}}};
    map.setCapabilities(caps);
    const QJsonObject view{{"displayId", 0}, {"width", 800}, {"height", 400}, {"rotation", 0}};
    const QJsonObject tap{{"op", "tap"}, {"slot", 0}, {"point", QJsonArray{.5, .5}}, {"durationMs", 40}};
    const QJsonObject button{{"type", "button"}, {"device", "keyboard"}, {"code", "KeyA"}};
    QJsonObject macro{{"id", "m"}, {"name", "test"}, {"viewport", view}, {"mode", "holdLoop"},
                     {"loopIntervalMs", 60}, {"reentry", "ignore"}, {"onPress", QJsonArray{tap}}};
    auto load = [&](QJsonObject trigger) {
        events.clear();
        QJsonObject binding{{"id", "a"}, {"trigger", trigger},
                            {"action", QJsonObject{{"type", "macroRef"}, {"macroId", "m"}}}};
        QJsonObject p{{"id", "p"}, {"name", "test"}, {"viewport", view}, {"bindings", QJsonArray{binding}}};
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
    macro["onPress"] = QJsonArray{tap, back, home};
    load(button);
    assert(key(true) && key(false));
    advance(40);
    advance(1);
    assert(events == QVector<int>({1, -1, LINUX_KEY_BACK, -LINUX_KEY_BACK, LINUX_KEY_HOME, -LINUX_KEY_HOME}));
    macro["onPress"] = QJsonArray{QJsonObject{{"op", "systemKey"}, {"key", "ESCAPE"}}};
    assert(!ModavdKeymap::validMacro(macro));
}
