// Copyright 2026 ModAVD contributors. SPDX-License-Identifier: Apache-2.0
// Link modavd-keymap.cpp and Qt6Core. Run with assertions enabled.
#include "android/skin/qt/modavd-keymap.h"
#include <QCoreApplication>
#include <QJsonArray>
#include <cassert>

#ifdef NDEBUG
#error Compile this test with assertions enabled.
#endif

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    using Touch = ModavdKeymap::Touch;
    assert(modavdKeymapCodeForScan(0x1c) == "Enter");
    assert(modavdKeymapCodeForScan(0x11c) == "NumpadEnter");
    assert(modavdKeymapCodeForScan(0x35) == "Slash");
    assert(modavdKeymapCodeForScan(0x135) == "NumpadDivide");
    assert(modavdKeymapCodeForScan(0x53) == "NumpadDecimal");
    assert(modavdKeymapCodeForScan(0x153) == "Delete");
    assert(modavdKeymapCodeForScan(0x48) == "Numpad8");
    assert(modavdKeymapCodeForScan(0x148) == "ArrowUp");
    assert(modavdKeymapCodeForScan(0x27) == "Semicolon");
    assert(modavdKeymapCodeForScan(0x57) == "F11");
    assert(modavdKeymapCodeForScan(0x58) == "F12");
    assert(modavdKeymapCodeForScan(0x76) == "F24");
    assert(modavdReservedKey("F11", false, false, false));
    assert(!modavdReservedKey("F11", false, false, true));
    assert(modavdReservedKey("F4", false, true, false));
    assert(modavdReservedKey("Delete", true, true, false));

    QJsonArray bindings;
    QSet<QString> codes;
    for (int scan = 0; scan < 512; ++scan) {
        const auto code = modavdKeymapCodeForScan(scan);
        if (!modavdExtendedKey(code)) continue;
        assert(!codes.contains(code));
        codes.insert(code);
    }
    assert(codes.size() == 58);
    codes << "Digit1" << "Enter" << "MouseMiddle";
    for (const auto& code : codes) {
        QJsonObject trigger{{"type", "button"}, {"code", code},
                            {"device", code == "MouseMiddle" ? "mouse" : "keyboard"}};
        if (code == "F11") trigger["modifiers"] = QJsonArray{"Shift"};
        const QJsonObject action{{"type", "hold"}, {"point", QJsonArray{.25, .5}}};
        bindings.append(QJsonObject{{"id", code}, {"trigger", trigger}, {"action", action}});
    }
    const QJsonObject viewport{{"displayId", 0}, {"width", 800}, {"height", 400}, {"rotation", 0}};
    const QJsonObject profile{{"id", "p"}, {"name", "keys"}, {"viewport", viewport}, {"bindings", bindings}};
    const QJsonObject doc{{"schemaVersion", 1}, {"revision", 1}, {"enabled", true},
                          {"activeProfileId", "p"}, {"profiles", QJsonArray{profile}}};
    QSet<int> contacts;
    ModavdKeymap::Output output;
    output.changed = [] {};
    output.snapshot = [&](QObject*, quint32, auto done) { done(doc); };
    output.touch = [&](Touch phase, int id, QPointF) {
        if (phase == Touch::Down) {
            assert(!contacts.contains(id));
            contacts.insert(id);
        } else {
            assert(phase == Touch::Up && contacts.contains(id));
            contacts.remove(id);
        }
    };
    ModavdKeymap map({}, output);
    map.viewportChanged({800, 400}, 0);
    map.reload();
    assert(map.runtime()["state"] == "unsupported");
    map.setCapabilities({{"protocol", 1}, {"execute", QJsonArray{"keymap.v1", "extendedKeys.v1"}}});
    auto key = [&](int scan, bool down, bool repeat = false) {
        const auto code = modavdKeymapCodeForScan(scan);
        return map.input(scan, code, code == "F11" ? ModavdKeymap::Shift : 0,
                         down, repeat, true, false);
    };
    for (int scan = 0; scan < 512; ++scan) {
        if (!modavdExtendedKey(modavdKeymapCodeForScan(scan))) continue;
        assert(key(scan, true) && key(scan, true, true) && contacts.size() == 1);
        assert(key(scan, false) && contacts.isEmpty());
    }
    for (int scan : {0x1c, 0x11c, 0x4f, 0x14f, 0x53, 0x153}) {
        const int other = scan ^ 0x100;
        assert(!key(scan, true, true)); // no prior press after focus loss
        assert(key(scan, true) && key(other, true, true) && contacts.size() == 2);
        assert(key(other, true, true) && contacts.size() == 2);
        assert(key(scan, false) && contacts.size() == 1);
        assert(key(other, false) && contacts.isEmpty());
    }
    assert(key(2, true) && key(0x4f, true) && contacts.size() == 2);
    assert(key(2, false) && contacts.size() == 1);
    assert(key(0x4f, false) && contacts.isEmpty());
    assert(map.input(-4, "MouseMiddle", 0, true, false, true, false));
    assert(map.input(-4, "MouseMiddle", 0, false, false, false, false));
    assert(contacts.isEmpty());
    assert(key(0x3b, true));
    map.setCapabilities({});
    assert(contacts.isEmpty() && map.runtime()["state"] == "unsupported");
}
