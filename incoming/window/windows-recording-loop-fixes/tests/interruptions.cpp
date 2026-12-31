// Copyright 2026 qiyinxi. SPDX-License-Identifier: Apache-2.0
// What ends a capture, and what the title bar's navigation stops.
// Build with modavd-keymap.cpp, Qt6Core and assertions enabled.
#include "android/skin/qt/modavd-keymap.h"

#include <QCoreApplication>
#include <QJsonArray>
#include <cassert>
#include <cstdio>

#ifdef NDEBUG
#error Compile with assertions enabled
#endif

using Reason = ModavdRecording::StopReason;

static qint64 now = 0;

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    using Touch = ModavdKeymap::Touch;
    const QJsonObject view{{"displayId", 0}, {"width", 1280}, {"height", 720}, {"rotation", 0}};
    const QJsonObject tap{{"op", "tap"}, {"slot", 0}, {"point", QJsonArray{.4, .4}}, {"durationMs", 40}};
    const QJsonObject macro{{"id", "m"}, {"name", "loop"}, {"viewport", view}, {"mode", "toggleLoop"},
                            {"loopIntervalMs", 100}, {"reentry", "ignore"}, {"onPress", QJsonArray{tap}}};
    const auto bind = [](const char* id, const char* code, QJsonObject action) {
        return QJsonObject{{"id", id}, {"trigger", QJsonObject{{"type", "button"}, {"device", "keyboard"}, {"code", code}}},
                           {"action", action}};
    };
    const QJsonObject profile{{"id", "p"}, {"name", "test"}, {"viewport", view},
        {"bindings", QJsonArray{bind("loop", "KeyB", {{"type", "macroRef"}, {"macroId", "m"}}),
                                bind("hold", "KeyW", {{"type", "hold"}, {"point", QJsonArray{.7, .7}}})}}};
    const QJsonObject doc{{"schemaVersion", 2}, {"revision", 1}, {"enabled", true}, {"activeProfileId", "p"},
                          {"profiles", QJsonArray{profile}}, {"macros", QJsonArray{macro}}};
    int downs = 0, ups = 0;
    ModavdKeymap* sink = nullptr;
    ModavdKeymap::Output out;
    out.changed = [] {};
    out.key = [](int, bool) {};
    out.snapshot = [&](QObject*, quint32, auto done) { done(doc); };
    out.cursorTarget = [](QPointF p, std::optional<QPoint>) { return std::optional<QPointF>(p); };
    // The window feeds every contact back into the recorder.
    out.touch = [&](Touch op, int id, QPointF p) {
        ++(op == Touch::Down ? downs : ups);
        if (sink) sink->recording().touch(op == Touch::Down ? "touchDown" : "touchUp", id, p);
    };
    ModavdKeymap map({}, out, [] { return now; });
    sink = &map;
    map.viewportChanged({1280, 720}, 0);
    map.setCapabilities({{"protocol", 1}, {"execute", QJsonArray{"keymap.v1", "keymap.v2", "macro.once.v2",
                                                                 "macro.controls.v2", "macro.pressRelease.v2"}}});
    map.reload();
    assert(map.runtime()["state"] == "active");
    auto& r = map.recording();
    const auto ops = [&] {
        QStringList list;
        for (const auto& e : r.draft()["events"].toArray()) list << e.toObject()["op"].toString();
        return list.join(' ');
    };
    const auto key = [&](int id, const char* code, bool down) { return map.input(id, code, 0, down, false, true, false); };
    const auto tick = [&](int ms) { now += ms; map.input(99, {}, 0, false, false, false, false); };

    // A menu or a new window size: the finger lifts, the capture goes on.
    assert(map.startRecording());
    r.touch("touchDown", 1, {.2, .3});
    now += 10;
    map.inputLost(true);
    assert(r.recording());
    r.touch("touchMove", 1, {.9, .9});  // the late rest of the lost press
    r.touch("touchUp", 1, {.9, .9});
    now += 10;
    r.touch("touchDown", 1, {.5, .5});
    r.touch("touchUp", 1, {.5, .5});
    // Twice in a row, as a resize sends it, and while paused.
    map.inputLost(true);
    map.inputLost(true);
    r.pause();
    map.inputLost(true);
    assert(r.paused());
    r.pause();
    r.navigation("HOME");
    // A mapped key that is down is released into the capture once.
    assert(key(17, "KeyW", true));
    map.inputLost(true);
    assert(r.recording() && downs == 1 && ups == 1);
    key(17, "KeyW", false);
    assert(ups == 1);
    // Leaving the window does end it, and says so.
    map.inputLost();
    assert(!r.active() && r.takeStopReason() == Reason::Interrupted);
    assert(ops() == "touchDown touchUp touchDown touchUp systemKey touchDown touchUp");
    assert(r.takeStopReason() == Reason::Normal);
    r.discard();

    // So does a turned screen. Finishing is no interruption.
    assert(map.startRecording());
    map.viewportChanged({720, 1280}, 90);
    assert(!r.active() && r.takeStopReason() == Reason::Interrupted && r.draft().isEmpty());
    map.viewportChanged({1280, 720}, 0);

    // A resized window loses its surface and gets another one of the same size.
    assert(map.startRecording());
    r.touch("touchDown", 1, {.1, .1});
    map.viewportChanged({}, 0);
    assert(r.recording());
    map.viewportChanged({1280, 720}, 0);
    assert(r.recording());
    r.pause();
    map.viewportChanged({}, 0);
    map.viewportChanged({1280, 720}, 0);
    assert(r.paused());
    map.viewportChanged({}, 0);
    map.viewportChanged({720, 1280}, 90);
    assert(!r.active() && r.takeStopReason() == Reason::Interrupted && ops() == "touchDown touchUp");
    map.viewportChanged({1280, 720}, 0);
    r.discard();

    assert(map.startRecording());
    r.navigation("BACK");
    r.stop();
    map.cancel();
    assert(r.takeStopReason() == Reason::Normal && !r.draft().isEmpty());
    r.discard();

    // The title bar's Home stops a loop that has no end, and held keys.
    downs = ups = 0;
    assert(key(48, "KeyB", true) && key(48, "KeyB", false) && map.looping());
    tick(40);
    tick(100);
    assert(downs == 2 && ups == 1);
    assert(key(17, "KeyW", true) && downs == 3);
    map.screenLeft();
    assert(!map.looping() && ups == 3);
    for (int i = 0; i < 20; ++i) tick(50);
    assert(downs == 3 && ups == 3);
    key(17, "KeyW", false);
    assert(ups == 3);
    // The same key starts it again.
    assert(key(48, "KeyB", true) && key(48, "KeyB", false) && map.looping());
    map.screenLeft();
    assert(!map.looping());

    // A capture survives that navigation and contains it.
    assert(map.startRecording());
    assert(key(17, "KeyW", true));
    map.screenLeft();
    r.navigation("HOME");
    assert(r.recording());
    r.stop();
    assert(ops() == "touchDown touchUp systemKey");
    puts("ok");
}
