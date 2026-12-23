// SPDX-License-Identifier: Apache-2.0
// Link modavd-keymap.cpp and Qt Core. No guest, real clock or input device.
#include "android/skin/qt/modavd-keymap.h"
#include <QCoreApplication>
#include <QJsonArray>
#include <QJsonDocument>
#include <cstdio>
#include <vector>

#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "Line %d: %s\n", __LINE__, #x); return 1; } } while (0)

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    using Touch = ModavdKeymap::Touch;
    QJsonObject doc = QJsonDocument::fromJson(R"({
        "schemaVersion":2,"revision":1,"enabled":true,"activeProfileId":"p","showHints":true,
        "profiles":[{"id":"p","name":"profile","viewport":{"width":1280,"height":720,"displayId":0,"rotation":0},
        "bindings":[{"id":"f","trigger":{"type":"button","device":"keyboard","code":"KeyF"},
                     "action":{"type":"macroRef","macroId":"two"}},
                    {"id":"g","trigger":{"type":"button","device":"keyboard","code":"KeyG"},
                     "action":{"type":"macroRef","macroId":"two"}}]}],
        "macros":[{"id":"two","name":"two","mode":"once","reentry":"ignore",
           "viewport":{"width":1280,"height":720,"displayId":0,"rotation":0},
           "onPress":[{"op":"touchDown","slot":0,"point":[0.30,0.60]},
                      {"op":"wait","durationMs":40},
                      {"op":"touchDown","slot":1,"point":[0.70,0.60]},
                      {"op":"wait","durationMs":80},{"op":"touchUp","slot":1},
                      {"op":"wait","durationMs":40},{"op":"touchUp","slot":0}]}]
    })").object();
    const auto original = doc;
    static qint64 now = 0;
    std::vector<int> edges;
    bool valid = true;
    QSet<int> live;
    ModavdKeymap::Output out;
    std::function<void()> onChange = [] {};
    out.changed = [&] { onChange(); };
    out.snapshot = [&](QObject*, quint32, auto done) { done(doc); };
    out.touch = [&](Touch phase, int id, QPointF point) {
        if ((phase == Touch::Down) == live.contains(id) || id > -16 || id < -23 ||
            point.x() < 0 || point.x() > 1) valid = false;
        if (phase == Touch::Down) live.insert(id);
        if (phase == Touch::Up) live.remove(id);
        edges.push_back(phase == Touch::Move ? 0 : phase == Touch::Down ? -id : id);
    };
    const QJsonObject caps{{"protocol", 1}, {"execute", QJsonArray{"keymap.v1", "keymap.v2", "macro.once.v2"}}};
    ModavdKeymap map({}, std::move(out), [] { return now; });
    map.viewportChanged({1280, 720}, 0);
    map.setCapabilities(caps);
    map.reload();
    CHECK(map.hintsVisible());
    auto key = [&](int scan, bool down) {
        return map.input(scan, scan == 33 ? "KeyF" : "KeyG", 0, down, false, true, false);
    };
    auto tick = [&](qint64 ms) {
        now = ms;
        map.input(999, "", 0, false, false, true, false);
    };
    CHECK(key(33, true) && key(33, false));
    tick(10);
    CHECK(key(33, true) && key(33, false));
    tick(39);
    CHECK(edges == (std::vector<int>{16}));
    tick(40);
    tick(80);
    CHECK(edges == (std::vector<int>{16, 17}));
    tick(120);
    CHECK(edges == (std::vector<int>{16, 17, -17}));
    tick(160);
    CHECK(edges == (std::vector<int>{16, 17, -17, -16}) && live.isEmpty());
    edges.clear();
    CHECK(key(33, true) && key(34, true));
    tick(200);
    CHECK(live.size() == 4);
    map.inputLost();
    CHECK(live.isEmpty() && edges.size() == 8);
    tick(400);
    CHECK(edges.size() == 8);
    key(33, false);
    key(34, false);
    CHECK(key(33, true) && key(33, false));
    map.guestState(false, false);
    CHECK(live.size() == 1);
    map.guestState(true, false);
    CHECK(live.isEmpty());
    CHECK(key(34, true) && key(34, false));
    tick(800);
    CHECK(live.isEmpty() && map.status(false).contains("delay"));

    auto steps = [&](const QJsonArray& actions) {
        auto macro = original["macros"].toArray().first().toObject();
        macro.insert("onPress", actions);
        doc.insert("macros", QJsonArray{macro});
        map.reload();
    };
    const QJsonObject wait{{"op","wait"}, {"durationMs",25}};
    const QJsonObject release{{"op","releaseMacroTouches"}};
    QJsonArray fingers;
    for (int slot = 0; slot < 8; ++slot)
        fingers.append(QJsonObject{{"op","touchDown"}, {"slot",slot}, {"point",QJsonArray{0.1,0.5}}});
    steps({fingers.first(), fingers.first(), wait, release});
    CHECK(!map.hintsVisible());
    steps({fingers.first(), release});
    CHECK(!map.hintsVisible());
    steps({fingers.first(), wait});
    CHECK(!map.hintsVisible());
    steps({QJsonObject{{"op","touchUp"}, {"slot",1}}});
    CHECK(!map.hintsVisible());
    steps({QJsonObject{{"op","tap"}, {"slot",8}, {"durationMs",20}, {"point",QJsonArray{0.1,0.5}}}});
    CHECK(!map.hintsVisible());
    steps({fingers.first(), QJsonObject{{"op","wait"}, {"durationMs",10001}}, release});
    CHECK(!map.hintsVisible());
    steps({fingers.first(), wait, QJsonObject{{"op","touchMove"}, {"slot",0},
                                               {"point",QJsonArray{0.8,0.1}}}, release});
    edges.clear();
    CHECK(key(33, true) && key(33, false));
    tick(825);
    CHECK(edges == (std::vector<int>{16, 0, -16}));
    steps({QJsonObject{{"op","swipe"}, {"slot",1}, {"from",QJsonArray{0.1,0.1}},
                       {"to",QJsonArray{0.7,0.9}}, {"durationMs",32}}});
    edges.clear();
    CHECK(key(33, true) && key(33, false));
    tick(841);
    tick(857);
    CHECK(edges == (std::vector<int>{16,0,0,-16}));
    fingers.append(wait);
    fingers.append(release);
    steps(fingers);
    edges.clear();
    CHECK(map.nativeTouch(9, 1, Touch::Down, {0.5,0.5}));
    CHECK(key(33, true) && key(33, false));
    CHECK(edges.empty());
    CHECK(map.nativeTouch(9, 1, Touch::Up, {0.5,0.5}));
    CHECK(key(33, true) && key(33, false) && live.size() == 8);
    CHECK(key(34, true) && key(34, false) && edges.size() == 8);
    tick(882);
    CHECK(live.isEmpty() && edges.size() == 16);
    // All eight releases and the next eight presses share one deadline.
    // Reusing any id before its Up would be visible in the output callback.
    auto reused = fingers;
    for (const auto step : fingers) reused.append(step);
    steps(reused);
    edges.clear();
    CHECK(key(33, true) && key(33, false) && live.size() == 8);
    tick(907);
    CHECK(valid && live.size() == 8 && edges.size() == 24);
    for (int i = 8; i < 16; ++i) CHECK(edges[i] < 0 && edges[i + 8] > 0);
    tick(932);
    CHECK(live.isEmpty() && edges.size() == 32);
    CHECK(key(33, true) && key(33, false));
    map.setCapabilities({{"protocol",1},{"execute",QJsonArray{"keymap.v1"}}});
    CHECK(live.isEmpty() && !map.hintsVisible() && map.runtime()["state"] == "unsupported");
    tick(990);
    CHECK(live.isEmpty() && edges.size() == 48);
    map.setCapabilities(caps);
    CHECK(map.hintsVisible() && live.isEmpty());
    CHECK(key(33, true) && key(33, false));
    map.setTextMode(true);
    CHECK(live.isEmpty() && valid);
    map.setTextMode(false);
    auto phased = original["macros"].toArray().first().toObject();
    const QJsonObject tap{{"op","tap"}, {"slot",0}, {"point",QJsonArray{0.5,0.35}}, {"durationMs",40}};
    phased.insert("mode", "pressRelease");
    phased.insert("onPress", QJsonArray{fingers[0], wait, fingers[1]});
    phased.insert("onRelease", QJsonArray{tap});
    doc.insert("macros", QJsonArray{phased});
    map.reload();
    CHECK(!map.hintsVisible() && map.runtime()["state"] == "unsupported");
    const QJsonObject both{{"protocol",1}, {"execute",QJsonArray{"keymap.v1", "keymap.v2",
                                                                  "macro.once.v2", "macro.pressRelease.v2"}}};
    map.setCapabilities(both);
    CHECK(map.hintsVisible());
    // Early physical release discards the second finger, ends the first
    // and starts the tap with its own deadline. Re-pressing is ignored.
    edges.clear();
    CHECK(key(33, true));
    tick(1000);
    CHECK(key(33, false));
    CHECK(edges == (std::vector<int>{16, -16, 16}));
    CHECK(key(33, true) && key(33, false));
    tick(1039);
    CHECK(edges.size() == 3);
    tick(1040);
    CHECK(live.isEmpty() && edges == (std::vector<int>{16, -16, 16, -16}));
    // A held phase is allowed to outlive every timer. An unrelated Up
    // cannot release its contacts or start the second phase.
    edges.clear();
    CHECK(key(33, true));
    tick(1065);
    tick(5000);
    CHECK(live.size() == 2 && edges.size() == 2);
    CHECK(map.input(55, "KeyF", 0, true, false, true, false));
    CHECK(map.input(55, "KeyF", 0, false, false, true, false));
    CHECK(live.size() == 2 && edges.size() == 2);
    CHECK(key(33, false));
    CHECK(edges.size() == 5 && edges[2] < 0 && edges[3] < 0 && edges[4] > 0);
    tick(5040);
    CHECK(live.isEmpty() && edges.size() == 6);
    // Missing Up followed by a real press cancels the old run, without
    // injecting the old release tap. Focus loss then cancels the new one.
    edges.clear();
    CHECK(key(33, true) && key(33, true));
    map.inputLost();
    CHECK(key(33, false));
    tick(5100);
    CHECK(live.isEmpty() && edges == (std::vector<int>{16, -16, 16, -16}));
    edges.clear();
    CHECK(key(33, true));
    map.guestState(false, false);
    map.guestState(true, false);
    CHECK(key(33, false));
    CHECK(live.isEmpty() && edges.size() == 2);
    CHECK(key(33, true));
    map.setCapabilities(caps);
    CHECK(key(33, false));
    CHECK(live.isEmpty() && edges.size() == 4);
    map.setCapabilities(both);
    CHECK(key(33, true) && key(33, false));
    map.setPaused(true);
    map.setPaused(false);
    tick(5200);
    CHECK(live.isEmpty() && edges.size() == 8);
    // The title-bar stop is a separate latch. Neither a regular pause
    // reset, a fresh file nor a VM reconnect should rearm the profile.
    edges.clear();
    CHECK(map.showEmergencyStop() && !map.emergencyStopped());
    CHECK(key(33, true));
    tick(5225);
    CHECK(live.size() == 2);
    map.setEmergencyStopped(true);
    map.setEmergencyStopped(true);
    CHECK(map.emergencyStopped() && !map.hintsVisible() && live.isEmpty());
    CHECK(map.runtime()["state"] == "paused" && !map.runtime().contains("appliedRevision"));
    CHECK(edges.size() == 4 && map.document()["enabled"].toBool());
    map.setPaused(true);
    map.setPaused(false);
    doc.insert("revision", 2);
    map.reload();
    map.inputLost();
    map.guestState(false, false);
    map.guestState(true, false);
    CHECK(map.runtime()["state"] == "paused" && !map.hintsVisible());
    CHECK(!key(34, true) && !key(34, false));
    map.setEditing(true);
    map.setEmergencyStopped(false);
    CHECK(map.runtime()["state"] == "editing");
    map.setEditing(false);
    CHECK(map.runtime()["state"] == "active" && map.runtime()["appliedRevision"] == 2);
    CHECK(map.input(33, "KeyF", 0, true, true, true, false));
    CHECK(key(33, false));
    tick(5340);
    CHECK(edges.size() == 4 && live.isEmpty());
    CHECK(key(33, true) && key(33, false));
    tick(5380);
    CHECK(edges.size() == 8 && live.isEmpty());
    // Two runs need two more fingers at the same deadline. Reporting
    // the first failure can synchronously revoke the window's capabilities.
    steps({fingers[0], wait, fingers[1], fingers[2], wait, release});
    edges.clear();
    CHECK(key(33, true) && key(33, false) && key(34, true) && key(34, false));
    for (int id = 1; id <= 5; ++id)
        CHECK(map.nativeTouch(9, id, Touch::Down, {0.5, 0.5}));
    CHECK(live.size() == 2);
    onChange = [&] { map.setCapabilities({}); };
    tick(5405);
    onChange = [] {};
    CHECK(map.runtime()["state"] == "unsupported");
    CHECK(live.isEmpty() && edges.size() == 4);
    for (int id = 1; id <= 5; ++id)
        CHECK(map.nativeTouch(9, id, Touch::Up, {0.5, 0.5}));
    map.setCapabilities(both);
    tick(5500);
    CHECK(live.isEmpty() && edges.size() == 4);

    // The release phase must be balanced and cannot reuse press slots.
    for (const auto invalid : {QJsonArray{}, QJsonArray{fingers.first()},
                               QJsonArray{QJsonObject{{"op","touchUp"},{"slot",0}}}}) {
        phased.insert("onRelease", invalid);
        doc.insert("macros", QJsonArray{phased});
        map.reload();
        CHECK(!map.hintsVisible());
    }
    CHECK(valid);
    std::puts("OK: two fingers, reentry, focus, pause, timing, slot reuse, downgrade, release phases and emergency stop");
}
