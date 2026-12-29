// Copyright 2026 ModAVD contributors. SPDX-License-Identifier: Apache-2.0
// Build with modavd-keymap.cpp, Qt6Core and the aemu-ui-{qt/src,common/include} paths.
#include "android/skin/qt/modavd-keymap.h"

#include <QCoreApplication>
#include <QJsonArray>
#include <QJsonDocument>
#include <cassert>

#ifdef NDEBUG
#error Compile this test with assertions enabled.
#endif

using Touch = ModavdKeymap::Touch;
struct Edge {
    Touch phase;
    QPointF point;
};

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    const QRect display(20, 10, 401, 201);
    const QPointF from(.25, .5);
    assert(modavdKeymapCursorTarget(display, {20, 10}, from) == QPointF(0, 0));
    assert(modavdKeymapCursorTarget(display, {420, 210}, from) == QPointF(1, 1));
    assert(!modavdKeymapCursorTarget(display, {421, 210}, from));
    assert(!modavdKeymapCursorTarget(display, {19, 10}, from));
    assert(!modavdKeymapCursorTarget(display, {120, 110}, {.2501, .5}));
    assert(!modavdKeymapCursorTarget({20, 10, 1, 10}, {20, 12}, from));

    auto doc = QJsonDocument::fromJson(R"({
        "schemaVersion":1,"revision":1,"enabled":true,"activeProfileId":"p",
        "profiles":[{"id":"p","name":"test",
        "viewport":{"displayId":0,"width":800,"height":400,"rotation":0},
        "bindings":[
          {"id":"q","trigger":{"type":"button","device":"keyboard","code":"KeyQ"},
           "action":{"type":"swipeToCursor","from":[0.25,0.5],"durationMs":100}},
          {"id":"r","trigger":{"type":"button","device":"mouse","code":"MouseRight"},
           "action":{"type":"swipeToCursor","from":[0.25,0.5],"durationMs":100}},
          {"id":"f","trigger":{"type":"button","device":"keyboard","code":"KeyF"},
           "action":{"type":"swipe","from":[0.25,0.5],"to":[0.5,0.25],"durationMs":100}}
        ]}]
    })").object();
    const QJsonObject caps{{"protocol", 1}, {"execute", QJsonArray{
            "keymap.v1", "swipeToCursor.v1", "keymap.v2", "macro.once.v2"}}};
    static qint64 now = 0;
    int samples = 0;
    QPoint cursor(320, 110);
    QVector<Edge> edges;
    ModavdKeymap::Output output;
    output.changed = [] {};
    output.touch = [&](Touch phase, int, QPointF point) { edges.append(Edge{phase, point}); };
    output.snapshot = [&](QObject*, quint32, auto done) { done(doc); };
    output.cursorTarget = [&](QPointF start, std::optional<QPoint> pos) {
        ++samples;
        return modavdKeymapCursorTarget(display, pos.value_or(cursor), start);
    };
    ModavdKeymap map({}, output, [] { return now; });
    map.viewportChanged({800, 400}, 0);
    map.reload();
    auto q = [&](bool down, bool repeat = false) {
        return map.input(16, "KeyQ", 0, down, repeat, true, false);
    };
    auto advance = [&](int ms) {
        now += ms;
        // Any event dispatches due timers before routing the new input.
        map.input(99, "", 0, false, false, false, false);
    };
    assert(map.runtime()["state"] == "unsupported");
    assert(!q(true) && edges.isEmpty());
    map.setCapabilities(caps);
    assert(q(true) && q(true, true) && q(false));
    cursor = {20, 10};
    advance(50);
    assert(q(true) && q(false)); // re-press while running
    advance(50);
    assert(samples == 1 && edges.size() == 4);
    assert(edges[0].phase == Touch::Down && edges[0].point == from);
    assert(edges[1].phase == Touch::Move && edges[1].point == QPointF(.5, .5));
    assert(edges[2].phase == Touch::Move && edges[2].point == QPointF(.75, .5));
    assert(edges[3].phase == Touch::Up && edges[3].point == edges[2].point);

    edges.clear();
    cursor = {10, 10};
    assert(q(true) && q(false));
    cursor = {120, 110};
    assert(q(true) && q(false));
    assert(edges.isEmpty());
    assert(map.input(-2, "MouseRight", 0, true, false, true, false, false, QPoint(420, 210)));
    advance(100);
    assert(map.input(-2, "MouseRight", 0, false, false, false, false));
    assert(edges.size() == 3 && edges.last().phase == Touch::Up && edges.last().point == QPointF(1, 1));
    const int before = samples;
    assert(map.input(33, "KeyF", 0, true, false, true, false));
    advance(100);
    assert(map.input(33, "KeyF", 0, false, false, true, false));
    assert(samples == before && edges.last().point == QPointF(.5, .25));

    doc["schemaVersion"] = 2;
    doc["macros"] = QJsonArray{};
    map.reload();
    cursor = {20, 10};
    edges.clear();
    assert(q(true));
    map.inputLost();
    assert(q(false));
    advance(100);
    assert(edges.size() == 2 && edges.last().phase == Touch::Up);
    assert(q(true));
    map.setCapabilities({});
    advance(100);
    assert(edges.size() == 4 && edges.last().phase == Touch::Up);
    assert(map.runtime()["state"] == "unsupported");
}
