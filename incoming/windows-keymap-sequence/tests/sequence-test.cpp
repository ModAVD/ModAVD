// Copyright 2026 ModAVD contributors. SPDX-License-Identifier: Apache-2.0
#undef NDEBUG
#include <cassert>

#include <QCoreApplication>
#include <QFile>
#include <QEventLoop>
#include <QJsonArray>
#include <QJsonDocument>
#include <QTemporaryDir>

#include "android/skin/qt/modavd-keymap.h"

namespace {
qint64 now = 100;
qint64 clockMs() { return now; }
using Touch = ModavdKeymap::Touch;
struct Event {
    Touch phase;
    int finger;
    QPointF position;
    qint64 time;
};
const QJsonObject wait{{"type", "wait"}, {"durationMs", 17}};
const QJsonObject tap{{"type", "tap"}, {"durationMs", 11},
                      {"point", QJsonArray{.2, .3}}};
const QJsonObject second{{"type", "tap"}, {"durationMs", 13},
                         {"point", QJsonArray{.8, .9}}};

void writeMap(const QString& path, QJsonArray steps, int revision = 1, QJsonArray others = {}) {
    QJsonObject trigger{{"type", "button"}, {"device", "keyboard"}, {"code", "KeyR"}};
    QJsonObject binding{{"id", "macro"}, {"trigger", trigger},
                        {"action", QJsonObject{{"type", "sequence"}, {"steps", steps}}}};
    others.append(binding);
    QJsonObject profile{{"id", "p"}, {"bindings", others},
                        {"viewport", QJsonObject{{"width", 1280}, {"height", 720},
                                                 {"rotation", 0}, {"displayId", 0}}}};
    QJsonObject doc{{"enabled", true}, {"schemaVersion", 1}, {"revision", revision},
                    {"activeProfileId", "p"}, {"profiles", QJsonArray{profile}}};
    QFile file(path);
    assert(file.open(QIODevice::WriteOnly));
    const auto bytes = QJsonDocument(doc).toJson();
    assert(file.write(bytes) == bytes.size());
}

class Fixture {
public:
    QTemporaryDir dir;
    QString path = dir.filePath("keymap.json");
    QVector<Event> events;
    ModavdKeymap map{path, {[this](Touch phase, int id, QPointF p) {
                              events.append(Event{phase, id, p, now});
                          }, [](int, bool) {}, [] {}, [](int, QPointF) {}, [] {}}, clockMs};

    explicit Fixture(QJsonArray steps) {
        writeMap(path, steps);
        assert(map.reload());
        map.viewportChanged({1280, 720}, 0);
    }
    void key(bool down, bool repeat = false) {
        assert(map.input(0x13, "KeyR", 0, down, repeat, true, false));
    }
    void advance(int ms) {
        now += ms;
        // The normal host input path services overdue timers before dispatch.
        map.input(0, {}, 0, false, false, false, false);
    }
};

void orderedTaps() {
    Fixture f({tap, wait, second, tap});
    const auto start = now;
    f.key(true);
    f.key(true, true);
    f.key(false);
    f.advance(10);
    assert(f.events.size() == 1);
    f.advance(1);
    assert(f.events.size() == 2);
    f.key(true);
    f.key(false);
    f.advance(16);
    assert(f.events.size() == 2);
    f.advance(100); // A late wakeup must still give the second tap its full duration.
    assert(f.events.size() == 3);
    f.advance(12);
    assert(f.events.size() == 3);
    f.advance(1);
    f.advance(11);
    f.advance(1000);
    assert(f.events.size() == 6);
    const QPointF positions[] = {{.2, .3}, {.8, .9}, {.2, .3}};
    for (int i = 0; i < 3; ++i) {
        const auto down = f.events[2*i], up = f.events[2*i+1];
        assert(down.phase == Touch::Down && up.phase == Touch::Up);
        assert(down.finger == up.finger && down.position == positions[i]);
        assert(up.position == down.position && up.time - down.time == (i == 1 ? 13 : 11));
    }
    assert(f.events[0].time == start && f.events[2].time == start + 127);
    f.key(true);
    assert(f.events.size() == 7);
    f.advance(200);
    f.advance(200);
    f.advance(200);
    f.advance(200);
    assert(f.events.size() == 12);
    f.key(true, true);
    assert(f.events.size() == 12);
    f.key(false);
}

enum class Stop { Focus, Pause, Emergency, Guest, Reload, Editor, Viewport };
void cancelAt(Stop stop, bool betweenTaps) {
    Fixture f({tap, wait, second});
    f.key(true);
    if (betweenTaps) f.advance(11);
    switch (stop) {
    case Stop::Focus: f.map.inputLost(); break;
    case Stop::Pause: f.map.setPaused(true); f.map.setPaused(false); break;
    case Stop::Emergency: f.map.cancel(); break;
    case Stop::Guest:
        f.map.guestState(false, false);
        assert(f.events.size() == (betweenTaps ? 2 : 1));
        f.advance(200);
        f.map.guestState(true, false);
        break;
    case Stop::Reload:
        writeMap(f.path, {second}, 2);
        assert(f.map.reload());
        break;
    case Stop::Editor: f.map.setEditing(true); f.map.setEditing(false); break;
    case Stop::Viewport: f.map.viewportChanged({720, 1280}, 90); break;
    }
    f.key(true, true);
    f.key(false);
    f.advance(200);
    assert(f.events.size() == 2 && f.events[1].phase == Touch::Up);
    assert(f.events[0].finger == f.events[1].finger);
}
void timerWithoutFurtherInput() {
    QTemporaryDir dir;
    const auto path = dir.filePath("profile.json");
    writeMap(path, {tap, wait, second});
    QEventLoop loop;
    QVector<Touch> phases;
    ModavdKeymap map(path, {[&](Touch phase, int, QPointF) {
                                phases.append(phase);
                                if (phases.size() == 4) loop.quit();
                            }, [](int, bool) {}, [] {}, [](int, QPointF) {}, [] {}});
    assert(map.reload());
    map.viewportChanged({1280, 720}, 0);
    assert(map.input(0x13, "KeyR", 0, true, false, true, false));
    QTimer::singleShot(2000, &loop, &QEventLoop::quit);
    loop.exec();
    assert((phases == QVector<Touch>{Touch::Down, Touch::Up, Touch::Down, Touch::Up}));
}

QJsonArray holdBindings(const QString& letters) {
    QJsonArray holds;
    for (const auto letter : letters) {
        QJsonObject trigger{{"type", "button"}, {"device", "keyboard"}, {"code", "Key" + QString(letter)}};
        QJsonObject hold{{"type", "hold"}, {"point", QJsonArray{.4, .5}}};
        holds.append(QJsonObject{{"id", QString(letter)}, {"trigger", trigger}, {"action", hold}});
    }
    return holds;
}

void occupiedSlots() {
    Fixture f({wait, tap});
    const auto holds = holdBindings("ABCDEFGH");
    writeMap(f.path, {wait, tap}, 2, holds);
    assert(f.map.reload());
    f.key(true);
    f.key(false);
    auto hold = [&](int index, bool down) {
        const QString code = holds[index].toObject()["trigger"].toObject()["code"].toString();
        assert(f.map.input(100 + index, code, 0, down, false, true, false));
    };
    for (int i = 0; i < 8; ++i) hold(i, true);
    assert(f.events.size() == 8);
    f.advance(17);  // Cannot acquire a finger. Abort without releasing another binding's finger.
    assert(f.events.size() == 8);
    hold(0, false);
    f.advance(100);
    assert(f.events.size() == 9);
    f.key(true);
    f.advance(17);
    assert(f.events.size() == 10 && f.events.last().finger == f.events.first().finger);
    f.advance(11);
    for (int i = 1; i < 8; ++i) hold(i, false);
    assert(f.events.size() == 18);
}

void simultaneousSlotHandoff(bool competingTap) {
    Fixture f({tap});
    auto bindings = holdBindings("ABCDEFG");
    const QJsonObject wait11{{"type", "wait"}, {"durationMs", 11}};
    auto addSequence = [&](QString key, QJsonObject nextTap) {
        const QJsonObject trigger{{"type", "button"}, {"device", "keyboard"}, {"code", key}};
        const QJsonObject action{{"type", "sequence"}, {"steps", QJsonArray{wait11, nextTap}}};
        bindings.append(QJsonObject{{"id", key}, {"trigger", trigger}, {"action", action}});
    };
    addSequence("KeyZ", second);
    if (competingTap) addSequence("KeyY", tap);
    writeMap(f.path, {tap}, 2, bindings);
    assert(f.map.reload());

    auto press = [&](const QString& key) {
        assert(f.map.input(key.back().unicode(), key, 0, true, false, true, false));
    };
    for (const auto letter : QStringLiteral("ABCDEFG")) press("Key" + QString(letter));
    f.key(true);  // R owns the eighth finger.
    if (competingTap) press("KeyY");  // Z precedes Y in the profile, even when pressed later.
    press("KeyZ");
    assert(f.events.size() == 8);
    const auto r = f.events.last();
    f.advance(11);
    assert(f.events.size() == 10);
    const auto up = f.events[8], down = f.events[9];
    assert(up.phase == Touch::Up && up.finger == r.finger && up.position == r.position);
    assert(down.phase == Touch::Down && down.finger == r.finger && down.position == QPointF(.8, .9));
    assert(up.time == now && down.time == now);
    f.advance(13);
    assert(f.events.size() == 11 && f.events.last().phase == Touch::Up);
    assert(f.events.last().finger == down.finger && f.events.last().position == down.position);
    f.advance(100);
    assert(f.events.size() == 11);
}

void invalidSteps() {
    Fixture f({wait, tap, wait});
    f.key(true);
    assert(f.events.isEmpty());
    f.advance(17);
    f.advance(11);
    assert(f.events.size() == 2);
    f.key(false);
    f.key(true);
    assert(f.events.size() == 2);
    f.key(false);
    f.advance(17);
    f.key(true);
    f.advance(17);
    assert(f.events.size() == 3);
    auto rejects = [&](QJsonArray steps) {
        writeMap(f.path, steps);
        assert(!f.map.reload());
    };
    rejects({});
    rejects({wait});
    for (auto duration : {QJsonValue(0), QJsonValue(10001), QJsonValue(1.5), QJsonValue("2")}) {
        auto bad = tap;
        bad["durationMs"] = duration;
        rejects({bad});
    }
    auto bad = tap;
    bad["point"] = QJsonArray{.1, 1.1};
    rejects({bad});
    rejects({tap, QJsonObject{{"type", "repeat"}, {"durationMs", 1}}});
    rejects({tap, QJsonObject{{"type", "wait"}, {"durationMs", 1}, {"point", QJsonArray{0, 0}}}});
    QJsonArray many;
    for (int i = 0; i < 64; ++i) many.append(tap);
    writeMap(f.path, many);
    assert(f.map.reload());
    many.append(tap);
    rejects(many);
    QJsonArray longRun;
    auto slow = tap;
    slow["durationMs"] = 10000;
    for (int i = 0; i < 6; ++i) longRun.append(slow);
    writeMap(f.path, longRun);
    assert(f.map.reload());
    longRun.append(tap);
    rejects(longRun);
}
}

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    orderedTaps();
    timerWithoutFurtherInput();
    occupiedSlots();
    simultaneousSlotHandoff(false);
    simultaneousSlotHandoff(true);
    for (auto stop : {Stop::Focus, Stop::Pause, Stop::Emergency, Stop::Guest, Stop::Reload,
                      Stop::Editor, Stop::Viewport}) {
        cancelAt(stop, false);
        cancelAt(stop, true);
    }
    invalidSteps();
}
