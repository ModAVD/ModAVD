// Copyright 2026 ModAVD contributors. SPDX-License-Identifier: Apache-2.0
// Build with modavd-keymap.cpp, Qt6Core and assertions enabled.
#include "android/skin/qt/modavd-keymap.h"
#include "android/skin/linux_keycodes.h"
#include <QCoreApplication>
#include <cassert>
#ifdef NDEBUG
#error Compile with assertions enabled
#endif

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    static qint64 now = 0;
    using Touch = ModavdKeymap::Touch;
    QVector<int> log;
    ModavdKeymap* interrupt = nullptr;
    ModavdKeymap::Output out;
    out.snapshot = [](QObject*, quint32, auto done) { done({{"schemaVersion", 1}, {"enabled", false}, {"profiles", QJsonArray{}}}); };
    out.changed = [] {};
    out.key = [&](int code, bool down) { log.append(down ? code : -code); };
    out.touch = [&](Touch op, int id, QPointF) {
        log.append(op == Touch::Down ? -id : op == Touch::Up ? id : 0);
        if (interrupt && op == Touch::Down) interrupt->inputLost();
    };
    ModavdKeymap map({}, out, [] { return now; });
    map.viewportChanged({1280, 720}, 0);
    auto& r = map.recording();
    assert(map.startRecording());
    r.touch("touchMove", 1, {.1, .1}); // hover
    r.touch("touchDown", 1, {.2, .3});
    r.touch("touchDown", 1, {.2, .3}); // duplicate
    r.touch("touchDown", -16, {.7, .8});
    now += 20;
    r.touch("touchMove", 1, {.3, .3});
    r.touch("touchUp", 1, {.3, .3});
    r.pause();
    now += 1000;
    r.navigation("HOME");
    r.pause();
    now += 20;
    r.navigation("BACK");
    map.inputLost();
    const auto draft = r.draft();
    const auto events = draft["events"].toArray();
    assert(!r.active() && events.size() == 6);
    assert(events[4].toObject()["op"] == "touchUp");
    assert(events[5].toObject()["atMs"] == 40);
    assert(!map.startRecording());
    auto item = draft;
    item["playback"] = QJsonObject{{"speed", 2}, {"loopMode", "count"},
                                   {"loopCount", 2}, {"loopIntervalMs", 50}};
    auto advance = [&](int ms) { now += ms; r.advance(); };
    assert(map.startRecording(item));
    assert(log == QVector<int>({16, 17}));
    advance(9);
    assert(log.size() == 2);
    advance(1);
    assert(log == QVector<int>({16, 17, 0, -16, -17}));
    advance(10);
    assert(log.size() == 7 && log.back() == -LINUX_KEY_BACK);
    advance(49);
    assert(log.size() == 7);
    advance(1);
    assert(log.size() == 9);
    advance(20);
    assert(!r.active() && log.size() == 14 && log.mid(0, 7) == log.mid(7));

    log.clear();
    assert(map.startRecording(item));
    r.pause();
    assert(log == QVector<int>({16, 17, -16, -17}));
    advance(1000);
    r.pause();
    assert(log.size() == 6);
    map.setTextMode(true);
    assert(!r.active() && !map.startRecording(item));
    map.setTextMode(false);
    advance(100);
    assert(log.size() == 8);
    map.viewportChanged({720, 1280}, 90);
    assert(!map.startRecording(item));
    map.viewportChanged({1280, 720}, 0);

    log.clear();
    item["playback"] = QJsonObject{{"speed", 1}, {"loopMode", "duration"},
                                   {"loopDurationMs", 5}, {"loopIntervalMs", 50}};
    assert(map.startRecording(item));
    advance(5);
    assert(!r.active() && log == QVector<int>({16, 17, -16, -17}));
    // Pause can arrive before the timer queued for the five-ms deadline.
    for (int elapsed : {4, 5, 6}) {
        log.clear();
        assert(map.startRecording(item));
        now += elapsed;
        r.pause();
        assert(log == QVector<int>({16, 17, -16, -17}));
        now += 1000;
        r.pause();
        advance(1);
        assert(!r.active());
        if (elapsed < 5)
            assert(log == QVector<int>({16, 17, -16, -17, 16, 17, -16, -17}));
        else
            assert(log == QVector<int>({16, 17, -16, -17}));
    }
    item["playback"] = QJsonObject{{"speed", 1}, {"loopMode", "manual"}, {"loopIntervalMs", 50}};
    assert(map.startRecording(item));
    map.setEmergencyStopped(true);
    assert(!r.active() && !map.startRecording(item));
    map.setEmergencyStopped(false);
    assert(map.startRecording(item));
    map.guestState(false, false);
    assert(!r.active() && log.size() == 10);
    map.guestState(true, false);
    assert(log.size() == 12);
    log.clear();
    interrupt = &map;
    assert(map.startRecording(item));
    interrupt = nullptr;
    assert(!r.active() && log == QVector<int>({16, -16}));
    assert(map.startRecording(item));
    map.inputLost();
    assert(!r.active() && log.size() == 6);
    using Reason = ModavdRecording::StopReason;
    assert(r.takeStopReason() == Reason::InputLost && r.stoppedStep() == 3);
    assert(r.takeStopReason() == Reason::Normal);
    assert(map.startRecording(item));
    advance(521);
    assert(!r.active() && r.takeStopReason() == Reason::Late && r.stoppedStep() == 3);
    ModavdRecording full([] { return now; }, [](const QString&, int, QPointF) { return false; }, [] {});
    assert(full.play(item) && !full.active());
    assert(full.takeStopReason() == Reason::NoContact && full.stoppedStep() == 1);

    r.discard();
    assert(map.startRecording());
    r.touch("touchDown", 1, {0., 0.});
    map.viewportChanged({720, 1280}, 90);
    assert(!r.active() && r.draft()["events"].toArray().size() == 2);

    // One finger has already finished when the pause overtakes the timer.
    auto split = item;
    split["events"] = QJsonArray{events[0], events[1], events[2], events[3], events[4]};
    auto samples = split["events"].toArray();
    auto last = samples.last().toObject();
    last["atMs"] = 100;
    samples.replace(4, last);
    split["events"] = samples;
    map.viewportChanged({1280, 720}, 0);
    log.clear();
    assert(map.startRecording(split));
    now += 21;
    r.pause();
    now += 300;
    r.pause();
    advance(100);
    r.stop();
    assert(log == QVector<int>({16, 17, -16, -17, 16, -16}));

    // Resume must not re-press a completed single tap or a stale run.
    split["events"] = QJsonArray{events[0], events[3]};
    split["playback"] = QJsonObject{{"speed", 1}, {"loopMode", "count"},
                                    {"loopCount", 1}, {"loopIntervalMs", 50}};
    for (int delay : {20, 21, 521}) {
        log.clear();
        assert(map.startRecording(split));
        now += delay;
        r.pause();
        now += 800;
        r.pause();
        assert(!r.active() && log == QVector<int>({16, -16}));
        assert(r.takeStopReason() == (delay > 520 ? Reason::Late : Reason::Normal));
    }

    // Moving to the title bar is not the same as leaving the window.
    r.discard();
    assert(map.startRecording());
    map.inputLost(true);
    assert(r.recording());
    r.pause();
    map.inputLost(true);
    assert(r.paused() && r.active());
    map.inputLost();
    assert(!r.active());

    // Finish leaves input available. Emergency stop latches it until resumed.
    r.discard();
    assert(map.startRecording());
    r.touch("touchDown", 1, {.1, .1});
    map.cancel();
    assert(!map.emergencyStopped() && r.draft()["events"].toArray().size() == 2);
    r.discard();
    assert(map.startRecording());
    r.touch("touchDown", 1, {.2, .2});
    map.setEmergencyStopped(true);
    assert(map.emergencyStopped() && !r.active() && r.draft()["events"].toArray().size() == 2);
    r.discard();
    assert(!map.startRecording());
    map.setEmergencyStopped(false);
    assert(map.startRecording());
    r.stop();
    assert(r.takeStopReason() == Reason::Normal);
    assert(map.startRecording());
    r.touch("touchDown", 1, {.1, .1});
    for (int i = 0; i < 60000; ++i) r.touch("touchMove", 1, {double(i % 2), .1});
    assert(!r.active() && r.limited() && r.takeStopReason() == Reason::Limit);
    const auto capped = r.draft()["events"].toArray();
    assert(capped.size() <= 60000 && capped.last().toObject()["op"] == "touchUp");
}
