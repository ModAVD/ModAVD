// Copyright 2026 ModAVD contributors. SPDX-License-Identifier: Apache-2.0
// Link modavd-keymap.cpp and Qt6Core. Run with assertions enabled.
#include "android/skin/qt/modavd-keymap.h"
#include "android/skin/linux_keycodes.h"
#include <QCoreApplication>
#include <QJsonArray>
#include <cassert>

#ifdef NDEBUG
#error Compile this test with assertions enabled.
#endif

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    using Touch = ModavdKeymap::Touch;
    const QJsonObject viewport{{"displayId", 0}, {"width", 800}, {"height", 400}, {"rotation", 0}};
    const QJsonObject aim{{"type", "aim"}, {"center", QJsonArray{0.5, 0.5}}, {"radius", .2}};
    const QJsonObject tap{{"type", "tap"}, {"point", QJsonArray{.2, .3}}, {"durationMs", 40}};
    const QJsonObject wheel{{"type", "button"}, {"device", "mouse"}, {"code", "MouseWheelUp"}};
    const QJsonObject middle{{"type", "button"}, {"device", "mouse"}, {"code", "MouseMiddle"}};
    const QJsonObject down{{"type", "button"}, {"device", "mouse"}, {"code", "MouseWheelDown"}};
    auto shiftDown = down;
    shiftDown["modifiers"] = QJsonArray{"Shift"};
    const QJsonObject back{{"type", "systemKey"}, {"key", "BACK"}};
    const QJsonObject home{{"type", "systemKey"}, {"key", "HOME"}};
    const QJsonObject key{{"type", "button"}, {"device", "keyboard"}, {"code", "KeyA"}};
    auto chord = key;
    chord["modifiers"] = QJsonArray{"Shift"};
    const QJsonArray bindings{QJsonObject{{"id", "middle"}, {"trigger", middle}, {"action", aim}},
                              QJsonObject{{"id", "back"}, {"trigger", down}, {"action", back}},
                              QJsonObject{{"id", "home"}, {"trigger", shiftDown}, {"action", home}},
                              QJsonObject{{"id", "chord"}, {"trigger", chord}, {"action", aim}},
                              QJsonObject{{"id", "one"}, {"trigger", wheel}, {"action", tap}},
                              QJsonObject{{"id", "two"}, {"trigger", key}, {"action", aim}}};
    const QJsonObject profile{{"id", "p"}, {"name", "test"}, {"viewport", viewport}, {"bindings", bindings}};
    const QJsonObject doc{{"schemaVersion", 1}, {"revision", 1}, {"enabled", true},
                          {"activeProfileId", "p"}, {"profiles", QJsonArray{profile}}};
    static qint64 now = 100;
    QHash<int, QPointF> contacts;
    int downs = 0, ups = 0;
    QPointF lifted;
    std::optional<QPointF> cursor = QPointF(1., .5);
    ModavdKeymap::Output output;
    output.changed = [] {};
    QVector<int> keys;
    ModavdKeymap* loseFocus = nullptr;
    output.key = [&](int code, bool pressed) {
        keys.append(pressed ? code : -code);
        if (!pressed && loseFocus) loseFocus->inputLost();
    };
    output.snapshot = [&](QObject*, quint32, auto done) { done(doc); };
    output.cursorTarget = [&](QPointF, std::optional<QPoint>) { return cursor; };
    output.touch = [&](Touch phase, int id, QPointF point) {
        assert((phase == Touch::Down) != contacts.contains(id));
        if (phase == Touch::Down) ++downs;
        if (phase == Touch::Up) {
            lifted = point;
            ++ups;
            contacts.remove(id);
        } else contacts[id] = point;
    };
    ModavdKeymap map({}, output, [] { return now; });
    map.viewportChanged({800, 400}, 0);
    map.reload();
    assert(map.runtime()["state"] == "unsupported");
    assert(!map.wheelInput(120, 0, {}));
    map.setCapabilities({{"protocol", 1}, {"execute", QJsonArray{"keymap.v1", "wheelAim.v1", "extendedKeys.v1"}}});
    assert(map.wheelInput(-120, 0, {}) && map.wheelInput(-120, 0, {}));
    const QVector<int> twice{LINUX_KEY_BACK, -LINUX_KEY_BACK, LINUX_KEY_BACK, -LINUX_KEY_BACK};
    assert(keys == twice);
    keys.clear();
    assert(map.wheelInput(-240, 0, {}) && keys == twice);
    keys.clear();
    assert(map.wheelInput(-180, 0, {}) && map.wheelInput(-60, 0, {}) && keys == twice);

    keys.clear();
    assert(map.input(42, "Shift", ModavdKeymap::Shift, true, false, true, false));
    assert(map.wheelInput(-240, ModavdKeymap::Shift, {}));
    assert(map.input(42, "Shift", 0, false, false, true, false));
    assert(keys == QVector<int>({LINUX_KEY_HOME, -LINUX_KEY_HOME, LINUX_KEY_HOME, -LINUX_KEY_HOME}));

    keys.clear();
    loseFocus = &map;
    assert(map.wheelInput(-300, 0, {}));
    loseFocus = nullptr;
    assert(map.wheelInput(-60, 0, {}));
    assert(keys == QVector<int>({LINUX_KEY_BACK, -LINUX_KEY_BACK}));
    map.inputLost();
    assert(map.wheelInput(60, 0, {}) && downs == 0);
    assert(map.wheelInput(180, 0, {}) && downs == 1);
    auto advance = [&] {
        now += 41;
        map.input(999, {}, 0, false, false, true, false);
    };
    advance();
    assert(ups == 1 && downs == 2);
    advance();
    assert(contacts.isEmpty() && ups == 2);
    auto press = [&](bool down) { return map.input(30, "KeyA", 0, down, false, true, false); };
    assert(press(true) && contacts.size() == 1);
    assert(contacts.constBegin().value() == QPointF(.6, .5));
    cursor = QPointF(.5, .1);
    advance();
    assert(contacts.constBegin().value() == QPointF(.5, .3));
    cursor.reset();
    advance();
    assert(contacts.constBegin().value() == QPointF(.5, .3));
    cursor = QPointF(.52, .5);
    advance();
    assert(contacts.constBegin().value() == *cursor);
    assert(press(false) && contacts.isEmpty());
    assert(press(true) && map.wheelInput(360, 0, {}) && contacts.size() == 2);
    map.setPaused(true);
    assert(contacts.isEmpty() && ups == downs);
    map.setPaused(false);
    advance();
    assert(contacts.isEmpty() && downs == 5);
    assert(map.input(42, "Shift", ModavdKeymap::Shift, true, false, true, false));
    assert(map.input(30, "KeyA", ModavdKeymap::Shift, true, false, true, false));
    cursor = QPointF(.48, .51);
    assert(map.input(42, "Shift", 0, false, false, true, false));
    assert(lifted == *cursor && contacts.isEmpty() && ups == 6);
    assert(press(false) && ups == 6);

    assert(map.startRecording());
    auto& recorder = map.recording();
    recorder.touch("touchDown", 1, {.3, .4});
    now += 100;
    recorder.touch("touchUp", 1, {.3, .4});
    map.inputLost();
    auto item = recorder.draft();
    item["playback"] = QJsonObject{{"speed", 1}, {"loopMode", "count"},
                                   {"loopCount", 1}, {"loopIntervalMs", 50}};
    assert(map.startRecording(item) && contacts.size() == 1);
    assert(map.wheelInput(60, 0, {}));
    assert(!recorder.playing() && contacts.isEmpty() && downs == 7);
    const auto held = Qt::LeftButton | Qt::MiddleButton;
    assert(map.nativeButtons(held) == held);
    assert(map.input(-int(Qt::MiddleButton), "MouseMiddle", 0, true, false, true, false));
    assert(map.nativeButtons(held) == Qt::LeftButton);
    assert(map.nativeButtons(Qt::MiddleButton) == Qt::NoButton);
    map.cancel();
    assert(map.nativeButtons(held) == Qt::LeftButton);
    assert(map.input(-int(Qt::MiddleButton), "MouseMiddle", 0, false, false, true, false));
    assert(map.nativeButtons(held) == held);
    map.setTextMode(true);
    assert(!map.wheelInput(120, 0, {}));
}
