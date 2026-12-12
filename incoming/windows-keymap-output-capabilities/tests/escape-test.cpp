// Copyright 2026 ModAVD contributors. SPDX-License-Identifier: Apache-2.0
#undef NDEBUG
#include <cassert>
#include <windows.h>
#include <QCoreApplication>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QTemporaryDir>
#include "android/skin/linux_keycodes.h"
#include "android/skin/qt/modavd-keymap.h"
#include "android/skin/qt/modavd-keymap-save.h"

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    QTemporaryDir root;
    const QString path = root.filePath("keymap.json");
    const QByteArray bytes = R"({"schemaVersion":1,"revision":1,"activeProfileId":"p","enabled":true,"profiles":[
        {"id":"p","viewport":{"displayId":0,"width":1280,"height":720,"rotation":0},"bindings":[
        {"id":"a","trigger":{"type":"button","device":"keyboard","code":"Digit0"},"action":{"type":"guestKey","key":"ESCAPE","mode":"hold"}},
        {"id":"b","trigger":{"type":"button","device":"keyboard","code":"KeyF"},"action":{"type":"guestKey","key":"ESCAPE","mode":"pulse"}},
        {"id":"c","trigger":{"type":"button","device":"keyboard","code":"KeyJ"},"action":{"type":"hold","point":[0.5,0.5]}}]}]})";
    auto write = [&](QByteArray document) {
        QFile file(path);
        assert(file.open(QIODevice::WriteOnly) && file.write(document) == document.size());
    };
    write(bytes);
    QList<bool> keys;
    QList<ModavdKeymap::Touch> touches;
    ModavdKeymap runtime(path, {[&](auto phase, int, QPointF) { touches.append(phase); },
                                [&](int code, bool down) {
                                    assert(code == LINUX_KEY_ESC);
                                    keys.append(down);
                                }, [] {}});
    assert(runtime.reload());
    runtime.viewportChanged({1280, 720}, 0);
    assert(runtime.status(false).contains("Escape unavailable"));
    assert(!runtime.input(0x21, "KeyF", 0, true, false, true, false));
    assert(!runtime.input(0x21, "KeyF", 0, false, false, true, false));
    assert(keys.isEmpty());
    runtime.setEscapeAvailable(true);  // Execution does not require a Manager callback.
    auto press = [&](int scan, bool down, bool repeat = false) {
        assert(runtime.input(scan, modavdKeymapCodeForScan(scan), 0, down, repeat, true, false));
    };
    const int hold = 0x0b, pulse = 0x21, touch = 0x24;
    press(touch, true);
    press(hold, true);
    press(hold, true, true);
    assert((keys == QList<bool>{true}));
    press(pulse, true);
    // The pulse releases the shared guest key before either physical key is up.
    assert((keys == QList<bool>{true, false}));
    press(pulse, true, true);
    press(hold, false);
    assert((keys == QList<bool>{true, false}));
    press(pulse, false);
    assert((keys == QList<bool>{true, false}));
    assert((touches == QList<ModavdKeymap::Touch>{ModavdKeymap::Touch::Down}));
    press(touch, false);
    keys.clear();
    press(pulse, true);
    press(hold, true);
    press(pulse, false);
    runtime.inputLost();
    runtime.inputLost();
    press(hold, false);
    press(hold, true);
    runtime.guestState(false, false);
    assert((keys == QList<bool>{true, false, true, false, true}));
    runtime.guestState(true, false);
    press(hold, false);
    press(hold, true);
    press(hold, false);
    assert((keys == QList<bool>{true, false, true, false, true, false, true, false}));
    keys.clear();
    press(hold, true);
    runtime.setEscapeAvailable(false);
    press(hold, false);  // consume the matching release after cancellation
    assert(!runtime.input(pulse, "KeyF", 0, true, false, true, false));
    assert((keys == QList<bool>{true, false}));
    runtime.setEscapeAvailable(true);
    for (auto value : {"Enter", "Escape", "MouseBack", "Keyf"}) {
        write(QByteArray(bytes).replace("Digit0", value));
        assert(!runtime.reload());
    }
    for (auto value : {"BACK", "HOME", "111"}) {
        write(QByteArray(bytes).replace("ESCAPE", value));
        assert(!runtime.reload());
    }
    write(QByteArray(bytes).replace("\"pulse\"", "\"repeat\""));
    assert(!runtime.reload());
    write(bytes);
    qputenv("MODAVD_KEYMAP_DOCUMENT", path.toUtf8());
    qputenv("MODAVD_KEYMAP_ROOT", root.path().toUtf8());
    qputenv("MODAVD_KEYMAP_INSTANCE", "1");
    qputenv("MODAVD_KEYMAP_MANAGED_CONTEXT", QJsonDocument(QJsonObject{
            {"root", root.path()}, {"instance", 1}, {"document", path}}).toJson());
    qunsetenv("MODAVD_KEYMAP_MANAGER_PROTOCOL");
    QString error;
    assert(modavd::keymap::loadDocument(&error).isEmpty() && !error.isEmpty());
    qputenv("MODAVD_KEYMAP_MANAGER_PROTOCOL", "1");
    assert(!modavd::keymap::canEditGuestKey());
    const auto hwnd = CreateWindowExW(0, L"STATIC", L"", 0, 0, 0, 0, 0, HWND_MESSAGE,
                                      nullptr, nullptr, nullptr);
    assert(hwnd);
    const auto report = path + ".capabilities.json";
    qputenv("MODAVD_KEYMAP_CAPABILITY_REPORT", report.toUtf8());
    auto capabilities = [&](bool hasEscape) {
        modavd::keymap::reportWindowCapabilities(reinterpret_cast<quintptr>(hwnd), hasEscape);
        QFile file(report);
        assert(file.open(QIODevice::ReadOnly));
        return QJsonDocument::fromJson(file.readAll()).object();
    };
    const auto full = capabilities(true);
    assert(full.value("protocol") == 1 && full.value("pid").toInteger() == GetCurrentProcessId());
    assert(full.value("document") == path && full.value("instance") == 1);
    FILETIME created, exited, kernel, user;
    assert(GetProcessTimes(GetCurrentProcess(), &created, &exited, &kernel, &user));
    assert(full.value("creationTime").toString().toULongLong() ==
           ((quint64(created.dwHighDateTime) << 32) | created.dwLowDateTime));
    assert(full.value("execute").toArray().contains("guestKey.escape.v1") &&
           full.value("edit") == full.value("execute"));
    assert(GetPropW(hwnd, L"ModAVD.Keymap.Protocol") == reinterpret_cast<HANDLE>(1));
    assert(modavd::keymap::loadDocument(&error) == QJsonDocument::fromJson(bytes).object());
    const HANDLE reader = CreateFileW(reinterpret_cast<LPCWSTR>(report.utf16()), GENERIC_READ,
            FILE_SHARE_READ, nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    assert(reader != INVALID_HANDLE_VALUE);
    assert(capabilities(false) == full);
    assert(GetPropW(hwnd, L"ModAVD.Keymap.Protocol") == nullptr && !modavd::keymap::canEditGuestKey());
    assert(modavd::keymap::loadDocument(&error).isEmpty());
    CloseHandle(reader);
    const auto absent = capabilities(false);
    assert(!absent.value("execute").toArray().contains("guestKey.escape.v1") &&
           absent.value("edit") == absent.value("execute"));
    qunsetenv("MODAVD_KEYMAP_MANAGER_PROTOCOL");
    const auto legacy = capabilities(true);
    assert(legacy.value("edit") == absent.value("edit") && legacy.value("execute") == full.value("execute"));
    assert(DestroyWindow(hwnd));
    qunsetenv("MODAVD_KEYMAP_MANAGED_CONTEXT");
    assert(!modavd::keymap::canEditGuestKey());
}
