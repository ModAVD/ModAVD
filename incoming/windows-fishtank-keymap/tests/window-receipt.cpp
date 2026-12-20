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
#include <QDir>
#include <QEventLoop>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QTemporaryDir>
#include <QTimer>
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
    mapping.setEmergencyStopped(true);
    CHECK(!mapping.showEmergencyStop() && !mapping.emergencyStopped());
    qputenv("MODAVD_KEYMAP_MANAGED_CONTEXT", "{}");
    reportWindowCapabilities(id, caps);
    CHECK(!GetPropW(hwnd, protocol));
    CHECK(!canEditGuestKey("ESCAPE"));

    // A selected guest-key profile gets no legacy document variable at
    // cold start. Only a verified snapshot may install its bindings.
    qunsetenv("MODAVD_KEYMAP_DOCUMENT");
    qunsetenv("MODAVD_KEYMAP_MANAGER_PROTOCOL");
    const QString path = dir.filePath("avd/mas_7.avd/modavd-keymap.json");
    CHECK(QDir().mkpath(dir.filePath("avd/mas_7.avd")));
    CHECK(QFile::copy(document, path));
    QJsonObject context{{"protocol", 1}, {"session", "launch"}, {"instance", 7},
                        {"root", dir.path()}, {"document", document}, {"cli", app.applicationFilePath()}};
    const auto begin = [&] {
        qputenv("MODAVD_KEYMAP_NEXT", QJsonDocument(context).toJson(QJsonDocument::Compact));
        return beginNextSession();
    };
    CHECK(begin().isEmpty());
    context.insert("document", path);
    CHECK(begin() == path && hasEditorContext() && !isStandaloneSnapshot());
    CHECK(!windowCapabilities(true)["execute"].toArray().contains("macro.once.v2"));
    context.insert("maxSchemaVersion", 2);
    CHECK(begin() == path);
    for (const auto* operation : {"execute", "edit"}) {
        const auto features = windowCapabilities(true)[operation].toArray();
        CHECK(features.contains("keymap.v2") && features.contains("macro.once.v2"));
        CHECK(!features.contains("macro.pressRelease.v2"));
    }
    context.insert("features", QJsonArray{"macro.pressRelease.v2"});
    CHECK(begin() == path);
    for (const auto* operation : {"execute", "edit"})
        CHECK(windowCapabilities(true)[operation].toArray().contains("macro.pressRelease.v2"));
    std::function<void(QJsonObject)> reply;
    quint32 epoch = 0;
    int requests = 0;
    ModavdKeymap::Output managed;
    managed.changed = [] {};
    managed.guestKey = [&](int, bool down) { edges.push_back(down ? 2 : -2); };
    managed.snapshot = [&](QObject*, quint32 expected, auto done) {
        epoch = expected;
        ++requests;
        reply = std::move(done);
    };
    const auto complete = [&](const QJsonObject& doc) { auto done = std::move(reply); done(doc); };
    const auto doc = QJsonDocument::fromJson(json).object();
    ModavdKeymap paired(path, std::move(managed));
    paired.guestState(false, false);
    paired.viewportChanged(QSize(1280, 720), 0);
    paired.setCapabilities(windowCapabilities(true));
    CHECK(!requests && paired.runtime()["state"] == "guest_stopped");
    paired.guestState(true, false);
    CHECK(requests == 1 && !paired.hintsVisible() && paired.runtime()["state"] == "loading");
    const quint32 first = epoch;
    reportWindowCapabilities(id, windowCapabilities(true), paired.runtime());
    CHECK(canEditGuestKey("ESCAPE"));
    CHECK(quintptr(GetPropW(hwnd, L"ModAVD.Keymap.GuestEpoch")) == epoch);
    QFile pairedReport(path + ".capabilities.json");
    CHECK(pairedReport.open(QIODevice::ReadOnly));
    const auto next = QJsonDocument::fromJson(pairedReport.readAll()).object()["windowSession"].toObject();
    CHECK(next["session"] == "launch" && next["guestEpoch"].toInteger() == epoch);
    pairedReport.close();
    paired.guestState(false, false);
    paired.guestState(true, false);
    CHECK(!paired.reloadSaved(doc));
    complete(doc);
    CHECK(requests == 2 && epoch > first && !paired.hintsVisible());
    complete(doc);
    CHECK(paired.hintsVisible() && paired.runtime()["appliedRevision"] == 1 &&
          paired.runtime()["activeProfileId"] == "p");
    edges.clear();
    CHECK(paired.input(48, "KeyB", 0, true, false, true, false));
    paired.guestState(false, false);
    CHECK(!paired.runtime().contains("appliedRevision"));
    paired.guestState(true, false);
    CHECK(edges == (std::vector<int>{2, -2}));
    complete(doc);
    paired.setTextMode(true);
    CHECK(paired.runtime()["state"] == "text" && !paired.runtime().contains("activeProfileId"));
    paired.setTextMode(false);
    paired.setCapabilities(windowCapabilities(false));
    CHECK(paired.runtime()["state"] == "unsupported");
    paired.setCapabilities(windowCapabilities(true));
    paired.viewportChanged(QSize(720, 1280), 90);
    CHECK(paired.runtime()["state"] == "incompatible");
    paired.viewportChanged(QSize(1280, 720), 0);
    CHECK(paired.reloadSaved(doc));
    auto older = doc;
    older.insert("revision", 0);
    CHECK(!paired.reloadSaved(older) && !paired.hintsVisible());
    paired.reload();
    paired.reload();
    CHECK(requests == 4);
    complete(older);
    CHECK(requests == 5 && paired.runtime()["state"] == "loading");
    complete({});
    CHECK(paired.runtime()["state"] == "unavailable" && !paired.hintsVisible());
    CHECK(!paired.reloadSaved(doc));
    auto waitRetry = [] {
        QEventLoop wait;
        QTimer::singleShot(420, &wait, &QEventLoop::quit);
        wait.exec();
    };
    paired.guestState(false, false);
    paired.guestState(true, false);
    CHECK(requests == 6);
    complete({});
    CHECK(paired.runtime()["state"] == "loading" && !paired.hintsVisible() && !paired.reloadSaved(doc));
    waitRetry();
    CHECK(requests == 7 && !paired.hintsVisible());
    complete(doc);
    CHECK(paired.hintsVisible());
    paired.guestState(false, false);
    paired.guestState(true, false);
    complete({});
    waitRetry();
    CHECK(requests == 9);
    complete({});
    waitRetry();
    CHECK(requests == 9 && paired.runtime()["state"] == "unavailable" && !paired.hintsVisible());
    paired.guestState(false, false);
    paired.guestState(true, false);
    complete({});
    paired.guestState(false, false);
    paired.guestState(true, false);
    CHECK(requests == 11);
    complete(doc);
    waitRetry();
    CHECK(requests == 11 && paired.hintsVisible());
    CHECK(DestroyWindow(hwnd));
    std::puts("OK: legacy and paired receipts, HWND, cold start, bounded retry, stale callbacks, reload and release");
}
