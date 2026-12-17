// Copyright 2026 qiyinxi
// SPDX-License-Identifier: Apache-2.0

// Windows, C++17: use the aemu-ui-qt include paths, modavd-keymap.cpp,
// modavd-keymap-save.cpp, Qt6Core and user32. No engine or input devices.
#include "android/skin/qt/modavd-keymap.h"
#include "android/skin/qt/modavd-keymap-guest-label.h"
#include "android/skin/qt/modavd-keymap-save.h"
#include "android/skin/linux_keycodes.h"
#include "android/android-ui/apps/fishtank/agents/keymap_vm_state.h"
#include <QCoreApplication>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QTemporaryDir>
#include <cstdio>
#include <vector>
#include <windows.h>

#define CHECK(condition) do { if (!(condition)) { \
    std::fprintf(stderr, "Failed at %d: %s\n", __LINE__, #condition); \
    return 1; } } while (0)

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    QTemporaryDir dir;
    CHECK(dir.isValid());
    const QString document = dir.filePath("map.json");
    const QString report = document + ".capabilities.json";
    const QJsonObject owner{{"instance", 7}, {"root", dir.path()}, {"document", document}};
    qputenv("MODAVD_KEYMAP_MANAGER_PROTOCOL", "1");
    qputenv("MODAVD_KEYMAP_INSTANCE", "7");
    qputenv("MODAVD_KEYMAP_ROOT", dir.path().toUtf8());
    qputenv("MODAVD_KEYMAP_DOCUMENT", document.toUtf8());
    qputenv("MODAVD_KEYMAP_CAPABILITY_REPORT", report.toUtf8());
    qputenv("MODAVD_KEYMAP_MANAGED_CONTEXT", QJsonDocument(owner).toJson(QJsonDocument::Compact));
    QFile file(document);
    CHECK(file.open(QIODevice::WriteOnly));
    const QByteArray json = R"({
        "schemaVersion":1, "revision":1, "enabled":true, "showHints":true,
        "activeProfileId":"p", "profiles":[{"id":"p","name":"test",
        "viewport":{"width":1280,"height":720,"rotation":0,"displayId":0},
        "bindings":[
            {"id":"a","trigger":{"type":"button","device":"keyboard","code":"KeyA"},
             "action":{"type":"hold","point":[0.25,0.75]}},
            {"id":"b","trigger":{"type":"button","device":"keyboard","code":"KeyB"},
             "action":{"type":"guestKey","key":"ESCAPE","mode":"hold"}}]}]})";
    CHECK(file.write(json) == json.size());
    file.close();

    using namespace modavd::keymap;
    CHECK(QString::fromUtf8(guestKeyLabel(false, false).en) == "Press Android Escape");
    CHECK(QString::fromUtf8(guestKeyLabel(false, true).zh) == QString::fromUtf8("按住 Android Esc"));
    CHECK(QString::fromUtf8(guestKeyLabel(true, false).zh) == QString::fromUtf8("点按 Android 返回"));
    CHECK(QString::fromUtf8(guestKeyLabel(true, true).en) == "Hold Android Back");
    CHECK(QString::fromUtf8(systemBackLabel(true).en) == "Android Back (system action)");
    const auto hwnd = CreateWindowExW(0, L"STATIC", L"", 0, 0, 0, 0, 0,
                                      HWND_MESSAGE, nullptr, nullptr, nullptr);
    CHECK(hwnd);
    const auto id = reinterpret_cast<quintptr>(hwnd);
    const auto protocol = L"ModAVD.Keymap.Protocol";
    const auto caps = windowCapabilities(true);
    reportWindowCapabilities(id, caps);
    CHECK(GetPropW(hwnd, protocol) == reinterpret_cast<HANDLE>(1));
    CHECK(canEditGuestKey("ESCAPE"));
    QFile receipt(report);
    CHECK(receipt.open(QIODevice::ReadOnly));
    const auto obj = QJsonDocument::fromJson(receipt.readAll()).object();
    receipt.close();
    CHECK(obj["protocol"] == 1 && obj["instance"] == 7 && obj["document"] == document);
    CHECK(obj["pid"].toInteger() == GetCurrentProcessId());
    CHECK(obj["creationTime"].toString().toULongLong() != 0);
    CHECK(obj["execute"].toArray().contains("guestKey.v1"));
    CHECK(obj["guestKeys"].toArray() == QJsonArray{"ESCAPE"});
    CHECK(!windowCapabilities(false)["execute"].toArray().contains("guestKey.v1"));

    std::vector<int> edges;
    ModavdKeymap::Output output{};
    output.changed = [] {};
    output.touch = [&](ModavdKeymap::Touch phase, int, QPointF pos) {
        edges.push_back(pos != QPointF(0.25, 0.75) ? 0 :
            phase == ModavdKeymap::Touch::Down ? 1 : -1);
    };
    output.guestKey = [&](int key, bool down) {
        edges.push_back(key != LINUX_KEY_ESC ? 0 : down ? 2 : -2);
    };
    static qint64 now = 1000;
    ModavdKeymap mapping(document, std::move(output), [] { return now; });
    mapping.guestState(false, false);
    CHECK(mapping.reload());
    mapping.viewportChanged(QSize(1280, 720), 0);
    mapping.setCapabilities(caps);
    CHECK(!mapping.hintsVisible());
    android::fishtank::KeymapVmState state;
    using Result = android::fishtank::KeymapVmState::Result;
    auto poll = [&](bool running) {
        state.poll([&](auto done) { done(running ? Result::Running : Result::Stopped); },
                   [&](bool next) { mapping.guestState(next, false); });
    };
    poll(true);
    poll(false);
    CHECK(mapping.hintsVisible());
    CHECK(mapping.input(30, "KeyA", 0, true, false, true, false));
    CHECK(mapping.input(48, "KeyB", 0, true, false, true, false));
    CHECK(edges == (std::vector<int>{1, 2}));
    poll(true);
    CHECK(!mapping.hintsVisible());
    CHECK(edges.size() == 2);
    poll(true);
    CHECK(mapping.hintsVisible());
    CHECK(edges == (std::vector<int>{1, 2, -1, -2}));
    mapping.setGuestKeyReplayWindow(1000);
    edges.clear();
    CHECK(mapping.input(48, "KeyB", 0, false, false, true, false));
    CHECK(mapping.input(48, "KeyB", 0, true, false, true, false));
    CHECK(mapping.input(48, "KeyB", 0, false, false, true, false));
    now += 1000;
    mapping.guestState(false, false);
    mapping.guestState(true, false);
    CHECK(edges == (std::vector<int>{2, -2, -2}));  // one replay candidate
    edges.clear();
    CHECK(mapping.input(48, "KeyB", 0, true, false, true, false));
    CHECK(mapping.input(48, "KeyB", 0, false, false, true, false));
    now += 1001;
    mapping.guestState(false, false);
    mapping.guestState(true, false);
    CHECK(edges == (std::vector<int>{2, -2}));  // old release is never replayed
    edges.clear();
    CHECK(mapping.input(48, "KeyB", 0, true, false, true, false));
    mapping.inputLost();  // normal close sends a release before teardown
    mapping.inputLost();
    CHECK(edges == (std::vector<int>{2, -2}));
    mapping.setCapabilities(windowCapabilities(false));
    CHECK(!mapping.hintsVisible());
    qputenv("MODAVD_KEYMAP_MANAGED_CONTEXT", "{}");
    reportWindowCapabilities(id, caps);
    CHECK(!GetPropW(hwnd, protocol));
    CHECK(!canEditGuestKey("ESCAPE"));
    CHECK(DestroyWindow(hwnd));
    std::puts("OK: managed receipt, HWND, tap/hold, pause/resume, capability downgrade, invalid owner");
}
