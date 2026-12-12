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
    using namespace modavd::keymap;
    using Touch = ModavdKeymap::Touch;
    QCoreApplication app(argc, argv);
    qunsetenv("MODAVD_KEYMAP_MANAGER_PROTOCOL");
    QTemporaryDir root;
    const QString path = root.filePath("keymap.json");
    const QByteArray bytes = R"({"schemaVersion":1,"revision":1,"activeProfileId":"p","enabled":true,"profiles":[
        {"id":"p","viewport":{"displayId":0,"width":1280,"height":720,"rotation":0},"bindings":[
        {"id":"a","trigger":{"type":"button","device":"keyboard","code":"Digit0"},"action":{"type":"guestKey","key":"ESCAPE","mode":"hold"}},
        {"id":"d","trigger":{"type":"button","device":"keyboard","code":"Digit9"},"action":{"type":"guestKey","key":"ESCAPE","mode":"hold"}},
        {"id":"b","trigger":{"type":"button","device":"keyboard","code":"KeyF"},"action":{"type":"guestKey","key":"ESCAPE","mode":"pulse"}},
        {"id":"c","trigger":{"type":"button","device":"keyboard","code":"KeyJ"},"action":{"type":"hold","point":[0.5,0.5]}}]}]})";
    auto write = [&](QByteArray document) {
        QFile file(path);
        assert(file.open(QIODevice::WriteOnly) && file.write(document) == document.size());
    };
    write(bytes);
    QList<bool> keys;
    QList<Touch> touches;
    ModavdKeymap::Output output;
    output.touch = [&](auto phase, int, QPointF) { touches.append(phase); };
    output.key = [](int, bool) { assert(false); };  // No navigation/modifier output.
    output.guestKey = [&](int code, bool down) {
        assert(code == LINUX_KEY_ESC);
        keys.append(down);
    };
    output.changed = [] {};
    ModavdKeymap runtime(path, output);
    assert(runtime.reload());
    runtime.viewportChanged({1280, 720}, 0);
    const int hold = 0x0b, second = 0x0a, pulse = 0x21, touch = 0x24, shift = 0x2a;
    auto press = [&](int scan, bool down, bool repeat = false, int mods = 0) {
        assert(runtime.input(scan, modavdKeymapCodeForScan(scan), mods, down, repeat, true, false));
    };
    const auto executable = windowCapabilities(true);  // No Manager callback required.
    auto unavailable = [&](const QJsonObject& caps) {
        runtime.setCapabilities(caps);
        assert(runtime.status(false).contains("Android key unavailable"));
        assert(!runtime.input(pulse, "KeyF", 0, true, false, true, false));
        assert(!runtime.input(pulse, "KeyF", 0, false, false, true, false));
        assert(keys.isEmpty());
    };
    unavailable({});
    for (auto field : {"protocol", "execute", "guestKeys"}) {
        auto missing = executable;
        missing.remove(field);
        unavailable(missing);
    }
    for (auto names : {QJsonArray{}, QJsonArray{"escape"}, QJsonArray{"TAB"}}) {
        auto caps = executable;
        caps["guestKeys"] = names;
        unavailable(caps);
    }
    auto editOnly = executable;
    editOnly["edit"] = executable["execute"];
    editOnly["execute"] = QJsonArray{"keymap.v1", "GuestKey.v1"};
    unavailable(editOnly);

    // Plain touch bindings work without any guest keyboard capabilities.
    const QByteArray plain = R"({"schemaVersion":1,"revision":1,"activeProfileId":"p","enabled":true,"profiles":[
        {"id":"p","viewport":{"displayId":0,"width":1280,"height":720,"rotation":0},"bindings":[
        {"id":"c","trigger":{"type":"button","device":"keyboard","code":"KeyJ"},"action":{"type":"hold","point":[0.5,0.5]}}]}]})";
    write(plain);
    assert(runtime.reload());
    runtime.setCapabilities({});
    press(touch, true, false, ModavdKeymap::Shift);
    press(touch, false);
    assert((touches == QList<Touch>{Touch::Down, Touch::Up}));
    touches.clear();

    // Shift+F falls back to F, unless there is a more specific binding.
    write(bytes);
    assert(runtime.reload());
    runtime.setCapabilities(executable);
    press(pulse, true, false, ModavdKeymap::Shift);
    press(pulse, false);
    assert((keys == QList<bool>{true, false}));
    keys.clear();
    write(QByteArray(bytes).replace(R"("code":"KeyJ")", R"("code":"KeyF","modifiers":["Shift"])"));
    assert(runtime.reload());
    press(shift, true, false, ModavdKeymap::Shift);
    press(pulse, true, false, ModavdKeymap::Shift);
    press(pulse, false, false, ModavdKeymap::Shift);
    press(shift, false);
    assert((touches == QList<Touch>{Touch::Down, Touch::Up}) && keys.isEmpty());
    press(pulse, true);
    press(pulse, false);
    assert((keys == QList<bool>{true, false}));
    touches.clear();
    keys.clear();
    write(bytes);
    assert(runtime.reload());

    // Both release orders retain a shared hold until the last physical key is up.
    for (int firstUp : {hold, second}) {
        press(hold, true);
        press(second, true);
        press(second, true, true);
        press(firstUp, false);
        assert((keys == QList<bool>{true}));
        press(firstUp == hold ? second : hold, false);
        assert((keys == QList<bool>{true, false}));
        keys.clear();
    }
    // A pulse ends all prior holds. Stale releases cannot cancel a new hold.
    press(hold, true);
    press(second, true);
    press(pulse, true);
    assert((keys == QList<bool>{true, false}));
    press(pulse, false);
    press(second, false);
    press(second, true);
    press(hold, false);
    assert((keys == QList<bool>{true, false, true}));
    press(second, false);
    assert((keys == QList<bool>{true, false, true, false}));
    keys.clear();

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
    assert((touches == QList<Touch>{Touch::Down}));
    press(touch, false);
    keys.clear();
    press(pulse, true);
    press(hold, true);
    press(pulse, false);
    press(second, true);
    runtime.inputLost();
    runtime.inputLost();
    press(second, false);
    press(hold, false);
    press(hold, true);
    press(second, true);
    runtime.guestState(false, false);
    assert((keys == QList<bool>{true, false, true, false, true}));
    runtime.guestState(true, false);
    press(second, false);
    press(hold, false);
    press(hold, true);
    press(hold, false);
    assert((keys == QList<bool>{true, false, true, false, true, false, true, false}));
    keys.clear();
    press(hold, true);
    press(second, true);
    runtime.setCapabilities(windowCapabilities(false));
    press(second, false);
    press(hold, false);  // consume the matching release after cancellation
    assert(!runtime.input(pulse, "KeyF", 0, true, false, true, false));
    assert((keys == QList<bool>{true, false}));
    runtime.setCapabilities(executable);
    for (auto value : {"Enter", "Escape", "MouseBack", "Keyf"}) {
        write(QByteArray(bytes).replace("Digit0", value));
        assert(!runtime.reload());
    }
    for (auto value : {"BACK", "HOME", "111", "escape", "TAB"}) {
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
    assert(loadDocument(&error).isEmpty() && !error.isEmpty());
    qputenv("MODAVD_KEYMAP_MANAGER_PROTOCOL", "1");
    assert(!canEditGuestKey("ESCAPE"));
    const auto hwnd = CreateWindowExW(0, L"STATIC", L"", 0, 0, 0, 0, 0, HWND_MESSAGE,
                                      nullptr, nullptr, nullptr);
    assert(hwnd);
    const auto report = path + ".capabilities.json";
    qputenv("MODAVD_KEYMAP_CAPABILITY_REPORT", report.toUtf8());
    auto capabilities = [&](bool hasKeyboard) {
        reportWindowCapabilities(reinterpret_cast<quintptr>(hwnd), windowCapabilities(hasKeyboard));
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
    assert((full.value("execute") == QJsonArray{"keymap.v1", "guestKey.v1"}));
    assert(full.value("edit") == full.value("execute") && full.value("guestKeys") == QJsonArray{"ESCAPE"});
    assert(canEditGuestKey("ESCAPE") && !canEditGuestKey("escape") && !canEditGuestKey("TAB"));
    assert(!modavdKeymapGuestKeys(editOnly, "edit").isEmpty());
    for (auto field : {"protocol", "edit", "guestKeys"}) {
        auto incomplete = full;
        incomplete.remove(field);
        assert(modavdKeymapGuestKeys(incomplete, "edit").isEmpty());
    }
    write(QByteArray(bytes).replace("ESCAPE", "TAB"));
    assert(loadDocument(&error).isEmpty() && !error.isEmpty());
    write(bytes);
    assert(GetPropW(hwnd, L"ModAVD.Keymap.Protocol") == reinterpret_cast<HANDLE>(1));
    assert(loadDocument(&error) == QJsonDocument::fromJson(bytes).object());
    const HANDLE reader = CreateFileW(reinterpret_cast<LPCWSTR>(report.utf16()), GENERIC_READ,
            FILE_SHARE_READ, nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    assert(reader != INVALID_HANDLE_VALUE);
    // A read lock permits an unchanged report, but prevents replacing it.
    assert(capabilities(true) == full && canEditGuestKey("ESCAPE"));
    assert(GetPropW(hwnd, L"ModAVD.Keymap.Protocol") == reinterpret_cast<HANDLE>(1));
    assert(capabilities(false) == full);
    assert(GetPropW(hwnd, L"ModAVD.Keymap.Protocol") == nullptr && !canEditGuestKey("ESCAPE"));
    assert(loadDocument(&error).isEmpty());
    CloseHandle(reader);
    const auto absent = capabilities(false);
    assert(absent.value("execute") == QJsonArray{"keymap.v1"} && absent.value("guestKeys") == QJsonArray{});
    assert(absent.value("edit") == absent.value("execute") && !canEditGuestKey("ESCAPE"));
    assert(capabilities(true) == full && canEditGuestKey("ESCAPE"));
    assert(QFile::remove(report));
    assert(capabilities(true) == full);
    assert(RemovePropW(hwnd, L"ModAVD.Keymap.Protocol"));
    assert(capabilities(true) == full);
    assert(GetPropW(hwnd, L"ModAVD.Keymap.Protocol") == reinterpret_cast<HANDLE>(1));
    qunsetenv("MODAVD_KEYMAP_MANAGER_PROTOCOL");
    const auto legacy = capabilities(true);
    assert(legacy.value("edit") == absent.value("edit") && legacy.value("execute") == full.value("execute"));
    assert(legacy.value("guestKeys") == full.value("guestKeys") && !canEditGuestKey("ESCAPE"));
    assert(DestroyWindow(hwnd));
    qunsetenv("MODAVD_KEYMAP_MANAGED_CONTEXT");
    assert(!canEditGuestKey("ESCAPE"));
}
