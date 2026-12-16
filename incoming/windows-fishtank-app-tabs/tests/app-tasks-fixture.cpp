// Copyright 2026 wess09
// SPDX-License-Identifier: Apache-2.0
#include "app-tabs/modavd-app-tasks.h"

#include <QCoreApplication>
#include <QElapsedTimer>
#include <QEventLoop>
#include <QFile>
#include <QProcess>
#include <QTemporaryDir>
#include <QThread>

#include <cstdio>

namespace {

constexpr auto kBoot = "9d57f775-26e8-423a-8e79-2bf7a9012760";
constexpr auto kStackHeader =
        "RootTask id=22 bounds=[0,0][1280,720] displayId=0 userId=0\n"
        " configuration={0.0 x winConfig={ mActivityType=standard }}\n";
constexpr auto kSettingsLeaf =
        "  taskId=9: com.android.settings/com.android.settings.Settings bounds=[0,0][1280,720] "
        "userId=0 visible=true topActivity=ComponentInfo{com.android.settings/.Settings}\n";
constexpr auto kSiblingLeaf =
        "  taskId=10: com.android.settings/com.android.settings.Settings bounds=[0,0][1280,720] "
        "userId=0 visible=true topActivity=ComponentInfo{com.android.settings/.Settings}\n";
constexpr auto kHomeLeaf =
        "  taskId=2: com.test.launcher/com.test.launcher.Main bounds=[0,0][1280,720] "
        "userId=0 visible=false topActivity=ComponentInfo{com.test.launcher/.Main}\n";
constexpr auto kSettingsTask =
        "    * Task{aaa0001 #9 type=standard A=10111:com.android.settings U=0 "
        "rootTaskId=22 visible=true visibleRequested=true mode=fullscreen translucent=false sz=1}\n";

QByteArray stacks(bool firstApp) {
    QByteArray out = kStackHeader;
    if (firstApp) {
        out += kSettingsLeaf;
    }
    out += kSiblingLeaf;
    out += "RootTask id=1 bounds=[0,0][1280,720] displayId=0 userId=0\n"
           " configuration={0.0 x winConfig={ mActivityType=home }}\n";
    out += kHomeLeaf;
    out += "RootTask id=5 bounds=[0,0][1280,720] displayId=3 userId=0\n"
           " configuration={0.0 x winConfig={ mActivityType=standard }}\n"
           "  taskId=5: com.other.display/com.other.display.Main bounds=[0,0][1280,720] "
           "userId=0 visible=true\n";
    return out;
}

QByteArray activities(bool firstApp, bool foregroundHome, bool reused) {
    QByteArray out = "ACTIVITY MANAGER ACTIVITIES (dumpsys activity activities)\n"
                     "Display #3 (activities from top to bottom):\n"
                     "  * Task{fff0001 #5 type=standard U=0 visible=true "
                     "mode=fullscreen translucent=false sz=1}\n\n"
                     "Display #0 (activities from top to bottom):\n"
                     "  * Task{bbb0001 #22 type=standard U=0 visible=true "
                     "mode=fullscreen translucent=false sz=2}\n";
    if (firstApp) {
        QByteArray first = kSettingsTask;
        if (reused) {
            first.replace("aaa0001", "aaa9999");
        }
        out += first;
    }
    out += "    * Task{aaa0002 #10 type=standard A=10111:com.android.settings U=0 "
           "rootTaskId=22 visible=true visibleRequested=true mode=fullscreen translucent=false sz=1}\n"
           "  * Task{bbb0002 #1 type=home U=0 visible=true visibleRequested=true "
           "mode=fullscreen translucent=false sz=1}\n"
           "    * Task{aaa0003 #2 type=home I=com.test.launcher/.Main U=0 rootTaskId=1 visible=true "
           "visibleRequested=true mode=fullscreen translucent=false sz=1}\n"
           "    Resumed: ActivityRecord{123abc u0 com.test.launcher/.Main t2}\n";
    if (foregroundHome) {
        out += "  ResumedActivity: ActivityRecord{123abc u0 com.test.launcher/.Main t2}\n";
    } else if (firstApp) {
        // A different package's sub-Activity is still part of the existing task.
        out += "  ResumedActivity: ActivityRecord{234abc u0 com.test.picker/.Choose t9}\n";
    } else {
        out += "  ResumedActivity: ActivityRecord{345abc u0 com.android.settings/.Settings t10}\n";
    }
    out += "\nActivityTaskSupervisor state:\n";
    if (firstApp) {
        out += "  ";
        out += kSettingsTask;
    }
    return out;
}

QByteArray snapshot(bool firstApp, bool foregroundHome, bool reused = false) {
    const QByteArray banner = QByteArray("1\n") + kBoot + "\n0\n";
    return QByteArray("MODAVD_APP_TASKS_1\n") + banner + "MODAVD_STACKS\n" +
           stacks(firstApp) + "MODAVD_ACTIVITIES\n" +
           activities(firstApp, foregroundHome, reused) + "MODAVD_SNAPSHOT_END\n" + banner;
}

void check(bool condition, const char* what) {
    if (!condition) {
        qFatal("%s", what);
    }
}

QByteArray read(const QString& path) {
    QFile file(path);
    return file.open(QIODevice::ReadOnly) ? file.readAll() : QByteArray();
}

void write(const QString& path, const QByteArray& data,
           QIODevice::OpenMode mode = QIODevice::WriteOnly) {
    QFile file(path);
    check(file.open(mode) && file.write(data) == data.size(), "fixture write");
}

template <typename Predicate>
bool until(Predicate predicate, int limit = 5000) {
    QElapsedTimer elapsed;
    elapsed.start();
    while (!predicate() && elapsed.elapsed() < limit) {
        QCoreApplication::processEvents(QEventLoop::AllEvents, 20);
        QThread::msleep(10);
    }
    return predicate();
}

int fakeAdb(const QStringList& args) {
    const QStringList selected = {"-H", "127.0.0.1", "-P", "5039", "-s",
                                  "emulator-5582", "shell", "-T"};
    if (args.size() != 10 || args.mid(1, 8) != selected) {
        return 99;
    }
    const QString dir = qEnvironmentVariable("MODAVD_TASK_TEST_DIR");
    const auto stateFile = dir + "/state";
    const auto mode = read(stateFile);
    const auto script = args.last();
    if (script.contains(QStringLiteral("exec logcat"))) {
        std::fputs("MODAVD_TASK_EVENTS_1\n", stdout);
        std::fflush(stdout);
        while (read(stateFile) != "offline") {
            if (QFile::exists(dir + "/event")) {
                const auto line = read(dir + "/event");
                QFile::remove(dir + "/event");
                const char* event = line == "ignored" ? "I/other ( 17): record\n" :
                    "I/wm_task_to_front ( 17): [0,9,0]\n";
                std::fputs(event, stdout);
                std::fflush(stdout);
            }
            QThread::msleep(20);
        }
        return 1;
    }
    if (script.contains("com.modavd.tabs.ModavdAppMetadata")) {
        const bool prime = script.contains(" --launcher\n");
        if ((!prime && script.count("com.android.settings") != 1) ||
            !script.contains("get-current-user") ||
            !script.contains(QLatin1String(kBoot)) ||
            !script.contains("chmod 400") || !script.contains("trap 'rm -f")) {
            return 93;
        }
        QFile input;
        if (!input.open(stdin, QIODevice::ReadOnly)) {
            return 92;
        }
        const auto dex = QByteArray::fromBase64(input.readAll(), QByteArray::AbortOnBase64DecodingErrors);
        if (!dex.startsWith("dex\n") || !dex.contains("Lcom/modavd/tabs/ModavdAppMetadata;")) {
            return 91;
        }
        if (prime) {
            const auto pixels = QByteArray(48 * 48 * 4, char(0xee)).toBase64();
            QByteArray data = "MODAVD_APP_METADATA_1\r\n";
            if (mode == "launcher-empty") {
                data += "com.android.chrome\t" + QByteArray("Chrome").toBase64() +
                        "\t" + pixels + "\r\n";
            }
            data += "MODAVD_APP_METADATA_END\r\n";
            std::fwrite(data.constData(), 1, data.size(), stdout);
            write(dir + "/primes", "prime\n", QIODevice::WriteOnly | QIODevice::Append);
            return 0;
        }
        write(dir + "/queries", "lookup\n", QIODevice::WriteOnly | QIODevice::Append);
        if (mode == "slow-meta") {
            QThread::sleep(3);
        }
        const auto name = mode == "english" ? QByteArray("Settings") :
                          QStringLiteral("设\t置　& 应用").toUtf8();
        const auto pixels = QByteArray(48 * 48 * 4, char(0xff)).toBase64();
        QByteArray out = "MODAVD_APP_METADATA_1\r\ncom.android.settings\t" +
                         name.toBase64() + "\t" + pixels + "\r\nMODAVD_APP_METADATA_END\r\n";
        if (mode == "truncated-meta") {
            out.chop(7);
        } else if (mode == "oversize-meta") {
            out = QByteArray(300 * 1024, '!');
        } else if (mode == "bad-meta") {
            out.replace(pixels, "AQI=");
            out.replace(name.toBase64(), "/w==");
        } else if (mode == "wrong-meta") {
            out.replace("com.android.settings", "com.android.launcher");
        }
        std::fwrite(out.constData(), 1, out.size(), stdout);
        return 0;
    }
    if (script.startsWith(QStringLiteral("set -e\nprintf"))) {
        if (mode == "offline") {
            return 1;
        }
        write(dir + "/task-polls", "query\n", QIODevice::WriteOnly | QIODevice::Append);
        if (mode == "slow") {
            QThread::sleep(2);
        }
        auto out = snapshot(mode != "removed", mode != "focused" && mode != "noop",
                            mode == "reused");
        if (mode == "launcher-empty") {
            out = snapshot(false, true);
            out.replace(kSiblingLeaf, "");
        } else if (mode == "open-chrome") {
            out = snapshot(false, false);
            out.replace("com.android.settings", "com.android.chrome");
        }
        out.replace("0.0 x winConfig", mode == "english" ?
                    "1.0 310mcc260mnc [en_US] ldltr winConfig" :
                    "1.0 310mcc260mnc [zh_CN] ldltr winConfig");
        std::fwrite(out.constData(), 1, out.size(), stdout);
        return 0;
    }
    const bool focus = script.contains(QStringLiteral("\nam task focus 9\n"));
    const bool remove = script.contains(QStringLiteral("\nam stack remove 9\n"));
    if (focus == remove) {
        return 98;
    }
    write(dir + "/mutations", focus ? "focus 9\n" : "close 9\n",
          QIODevice::WriteOnly | QIODevice::Append);
    if (mode != "noop") {
        write(stateFile, focus ? "focused" : "removed");
    }
    std::fputs("MODAVD_ACTION_SENT\n", stdout);  // Still 0 when mutation is ignored.
    return 0;
}

void testParser() {
    using modavd_app_tasks::parseSnapshot;
    const auto initial = parseSnapshot(snapshot(true, true));
    check(initial && initial->ready && initial->homeFocused, "read Home fixture");
    check(initial->tasks.size() == 2 && initial->tasks[0].id == 9 &&
          initial->tasks[1].id == 10, "standard leaf tasks only (including same-package siblings)");
    check(initial->attached.contains(22) && initial->attached.contains(5), "track across displays");
    const auto app = parseSnapshot(snapshot(true, false));
    check(app && app->focusedId == 9 && !app->homeFocused, "cross-package picker keeps tab");
    check(!parseSnapshot(snapshot(true, false).chopped(7)), "truncated packet denied");
    auto data = snapshot(true, false);
    data.replace("MODAVD_SNAPSHOT_END\n1", "MODAVD_SNAPSHOT_END\n0");
    check(!parseSnapshot(data), "incomplete boot denied");
    data = snapshot(true, false);
    data.replace(QByteArray("MODAVD_SNAPSHOT_END\n1\n") + kBoot + "\n0\n",
                 QByteArray("MODAVD_SNAPSHOT_END\n1\n") + kBoot + "\n10\n");
    check(!parseSnapshot(data), "user changed mid-read denied");
    data = snapshot(true, false);
    data.replace("mode=fullscreen", "mode=pinned");
    const auto pinned = parseSnapshot(data);
    check(pinned && pinned->tasks.empty(), "pinned windows not actionable");
    data = snapshot(true, false);
    data.replace("taskId=9:", "RootTask id=9 foo:");
    check(!parseSnapshot(data), "unrecognized root/leaf structure denied");
    data = snapshot(true, false);
    data.replace("taskId=10:", "taskId=9:");
    check(!parseSnapshot(data), "ambiguous identity denied");
}

void testShellGuard(const QTemporaryDir& tmp) {
    const auto state = modavd_app_tasks::parseSnapshot(snapshot(true, false)).value();
    const auto task = state.tasks[0];
    const auto command = modavd_app_tasks::actionCommand(state, task, true);
    check(!command.isEmpty(), "well-formed guarded target");
    const QString prefix = QStringLiteral(
            "getprop() { printf '1\\n'; }\n"
            "cat() { case \"$1\" in '/proc/sys/kernel/random/boot_id') printf '%%s\\n' '%1';; "
            "*) command cat \"$@\";; esac; }\n"
            "am() { case \"$*\" in 'get-current-user') printf '%%s\\n' '%2';; "
            "'stack list') cat <<'STACK'\n%3STACK\n;; 'stack remove 9') printf 'MUTATION\\n';;"
            "*) exit 87;; esac; }\n"
            "dumpsys() { cat <<'ACTIVITY'\n%4ACTIVITY\n}\n");
    const auto run = [&](const char* boot, int user, bool leaf, bool reused) {
        const auto script = prefix.arg(QString::fromLatin1(boot), QString::number(user),
                QString::fromUtf8(stacks(leaf)),
                QString::fromUtf8(activities(true, false, reused)))
                .replace("%%s", "%s") + command;
        QProcess shell;
        shell.start("/bin/sh", {"-c", script});
        check(shell.waitForFinished(3000), "isolated guard timeout");
        const auto out = shell.readAllStandardOutput();
        const bool acted = out.contains("MUTATION\n");
        check(acted == (shell.exitCode() == 0), "guarded script's result tracks dispatch");
        return acted;
    };
    check(run(kBoot, 0, true, false), "guard accepts verified task");
    check(!run(kBoot, 0, false, false), "guard rejects a missing leaf");
    check(!run(kBoot, 0, true, true), "guard rejects same ID with a new Task object");
    check(!run(kBoot, 10, true, false), "guard rejects a user switch");
    check(!run("c1234567-1111-1111-2222-000000000001", 0, true, false),
          "guard rejects changed boot");
    auto forged = task;
    forged.component = QStringLiteral("x');echo bad");
    check(modavd_app_tasks::actionCommand(state, forged, true).isEmpty(),
          "shell metacharacters in inputs rejected");
    Q_UNUSED(tmp);
}

void testMetadata() {
    const QTemporaryDir tmp;
    check(tmp.isValid(), "metadata fixture dir");
    const auto dir = tmp.path();
    qputenv("MODAVD_TASK_TEST_DIR", dir.toUtf8());
    const auto state = dir + "/state";
    const auto queries = dir + "/queries";
    ModavdAppTaskSnapshot current;
    ModavdAppTasks controller;
    controller.onSnapshot = [&](const auto& s) { current = s; };
    write(state, "home");
    controller.start(QCoreApplication::applicationFilePath(), 5039, "emulator-5582");
    check(until([&] { return current.tasks.size() == 2 &&
                current.tasks[0].label == QStringLiteral("设 置 & 应用"); }),
          "UTF-8 names, CRLF, strip controls");
    const auto original = current.tasks[0].token;
    check(!controller.waitingForMetadata("com.android.settings"), "completed metadata can render");
    check(current.tasks[0].iconRgba == QByteArray(48 * 48 * 4, char(0xff)) &&
          current.tasks[1].iconRgba == current.tasks[0].iconRgba &&
          current.tasks[0].label == current.tasks[1].label &&
          current.localeKey == "zh_CN", "sibling tabs share valid raw pixels and title");
    controller.requestRefresh();
    check(!until([&] { return read(queries) != "lookup\n"; }, 450), "cache normal polls");
    write(state, "english");
    controller.requestRefresh();
    check(until([&] { return current.ready && current.tasks[0].label == "Settings"; }) &&
          current.tasks[0].token == original && read(queries) == "lookup\nlookup\n",
          "locale change invalidates metadata but preserves task identity");
    controller.stop();
    for (const auto mode : {"wrong-meta", "bad-meta", "truncated-meta", "oversize-meta"}) {
        const auto before = read(queries).size();
        write(state, mode);
        controller.start(QCoreApplication::applicationFilePath(), 5039, "emulator-5582");
        check(until([&] { return read(queries).size() > before; }), "expected new session lookup");
        check(!until([&] { return !current.ready || current.tasks.size() != 2 ||
                      !current.tasks[0].label.isEmpty() || !current.tasks[0].iconRgba.isEmpty(); }, 250),
              "malformed metadata did not change task or leak cached data");
        controller.stop();
    }
    const auto before = read(queries).size();
    write(state, "slow-meta");
    controller.start(QCoreApplication::applicationFilePath(), 5039, "emulator-5582");
    check(until([&] { return read(queries).size() > before; }), "pending metadata request");
    check(controller.waitingForMetadata("com.android.settings"), "no provisional tab on cache miss");
    controller.focus(current.tasks[0].token);
    check(until([&] { return current.focusedId == 9; }, 1800), "metadata cannot block switching");
    controller.stop();
    check(!current.ready, "shutdown with pending metadata");
}

void testLauncherPrime() {
    const QTemporaryDir tmp;
    check(tmp.isValid(), "launcher fixture dir");
    const auto dir = tmp.path();
    qputenv("MODAVD_TASK_TEST_DIR", dir.toUtf8());
    const auto state = dir + "/state";
    ModavdAppTaskSnapshot current;
    ModavdAppTasks controller;
    int chromeSnapshots = 0;
    controller.onSnapshot = [&](const auto& s) {
        current = s;
        for (const auto& task : s.tasks) {
            if (task.packageName() != "com.android.chrome") continue;
            ++chromeSnapshots;
            check(!controller.waitingForMetadata(task.packageName()) &&
                  task.label == "Chrome" &&
                  task.iconRgba == QByteArray(48 * 48 * 4, char(0xee)),
                  "Chrome visible with metadata on first snapshot, not a package placeholder");
        }
    };
    write(state, "launcher-empty");
    controller.start(QCoreApplication::applicationFilePath(), 5039, "emulator-5582");
    check(until([&] { return current.ready && current.tasks.isEmpty() &&
                  !controller.waitingForMetadata("com.android.chrome"); }),
          "preload before any app opens");
    for (int cycle = 0; cycle < 2; ++cycle) {
        write(state, "open-chrome");
        controller.requestRefresh();
        check(until([&] { return current.tasks.size() == 1 && current.focusedId == 10; }),
              "cold launch/reopen");
        write(state, "launcher-empty");
        controller.requestRefresh();
        check(until([&] { return current.ready && current.tasks.isEmpty(); }),
              "closed app removed while package stays warm");
    }
    check(chromeSnapshots >= 2 && !QFile::exists(dir + "/queries") &&
          read(dir + "/primes") == "prime\n", "no new lookup or repeated priming on reopen");
    controller.stop();
    check(controller.waitingForMetadata("com.android.chrome"), "session metadata cleared");
}

void testManagedBootAndIdleRefresh() {
    using modavd_app_tasks::managedEndpoint;
    const auto valid = managedEndpoint("5582", "5582", "5039", "5039");
    check(valid && valid->serial == "emulator-5582" && valid->serverPort == 5039,
          "manager's verified device and non-default port");
    for (const auto* port : {"", "5037", "0", "-2", "not-a-port", " 5039", "65536"}) {
        check(!managedEndpoint("5582", "5582", port, port), "no implicit adb");
    }
    check(!managedEndpoint("default", "5582", "5039", "5039") &&
          !managedEndpoint("5582", "5583", "5039", "5039") &&
          !managedEndpoint("5582", "5582", "5039", "5040"),
          "discovery matched and arguments must agree");
    const QTemporaryDir tmp;
    check(tmp.isValid(), "private event fixture");
    const auto dir = tmp.path();
    qputenv("MODAVD_TASK_TEST_DIR", dir.toUtf8());
    write(dir + "/state", "home");
    const auto polls = dir + "/task-polls";
    ModavdAppTasks controller;
    ModavdAppTaskSnapshot state;
    controller.onSnapshot = [&](const auto& current) { state = current; };
    controller.start(QCoreApplication::applicationFilePath(), valid->serverPort, valid->serial);
    check(until([&] { return state.ready; }), "initial snapshot after watcher starts");
    write(dir + "/event", "ignored");
    check(!until([&] { return read(polls) != "query\n"; }, 3200),
          "no automatic 2.5s poll or refresh on unrelated log");
    write(dir + "/event", "task");
    check(until([&] {return read(polls) == "query\nquery\n";}, 1800),
          "a task event drives a refresh before the slow fallback");
    controller.stop();
}

void testController(const QTemporaryDir& temp) {
    const auto dir = temp.path();
    qputenv("MODAVD_TASK_TEST_DIR", dir.toUtf8());
    const auto state = dir + "/state";
    const auto mutations = dir + "/mutations";
    ModavdAppTaskSnapshot current;
    int warnings = 0;
    ModavdAppTasks controller;
    controller.onSnapshot = [&](const auto& s) { current = s; };
    controller.onActionNotConfirmed = [&] { ++warnings; };

    write(state, "home");
    controller.start(QCoreApplication::applicationFilePath(), 5039, "emulator-5582");
    check(until([&] { return current.ready && current.homeFocused; }), "async startup");
    const auto original = current.tasks[0].token;
    controller.focus(original);
    check(until([&] { return current.focusedId == 9; }), "real QProcess focus then verify");
    check(read(mutations) == "focus 9\n", "only one scoped focus command");

    write(state, "noop");
    controller.close(original);
    check(until([&] { return warnings == 1; }), "exit 0 without removal still fails verification");
    check(read(mutations) == "focus 9\nclose 9\n", "no mutation retry");
    check(current.tasks.size() == 2, "task kept when guest did not remove it");

    write(state, "reused");
    controller.close(original);
    check(until([&] { return warnings == 2; }), "stale ID rejected before mutation");
    check(read(mutations) == "focus 9\nclose 9\n", "stale token sends no command");
    const auto replaced = current.tasks[1].token; // New incarnation appended.
    check(current.tasks[0].id == 10 && current.tasks[1].id == 9 && original != replaced,
          "unchanged sibling order and new opaque token");

    controller.close(replaced);
    check(until([&] { return current.tasks.size() == 1; }), "verified remove");
    check(current.tasks[0].id == 10 && read(mutations) == "focus 9\nclose 9\nclose 9\n",
          "same-package sibling remains");

    write(state, "offline");
    check(until([&] { return !current.ready; }), "event stream crash invalidates state");
    controller.close(replaced);
    check(read(mutations) == "focus 9\nclose 9\nclose 9\n", "offline action blocked");

    write(state, "home");
    check(until([&] { return current.ready; }), "watcher reconnected");
    controller.close(replaced);
    check(read(mutations) == "focus 9\nclose 9\nclose 9\n", "old session token blocked");
    write(state, "slow");
    controller.close(current.tasks[0].token); // Preflight starts, no mutation yet.
    controller.stop();
    check(!current.ready, "shutdown invalidates state");
    check(!until([&] { return read(mutations) != "focus 9\nclose 9\nclose 9\n"; }, 250),
          "shutdown cancels a pending preflight, no mutation");
}

}  // namespace

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    if (app.arguments().size() > 1 && app.arguments()[1] == "-H") {
        return fakeAdb(app.arguments());
    }
    if (app.arguments().size() == 2) {
        const auto real = modavd_app_tasks::parseSnapshot(read(app.arguments()[1]));
        if (!real) {
            std::fputs("Fixture rejected\n", stderr);
            return 2;
        }
        std::printf("Fixture: %lld app tabs, focused task %d, Home focused %d\n",
                    static_cast<long long>(real->tasks.size()), real->focusedId, real->homeFocused);
        for (const auto& task : real->tasks) {
            std::printf("  user %d task %d %s\n", task.user, task.id,
                        task.packageName().toUtf8().constData());
        }
        return 0;
    }
    const QTemporaryDir temp;
    check(temp.isValid(), "temporary fixture directory");
    testParser();
    testShellGuard(temp);
    testController(temp);
    testMetadata();
    testLauncherPrime();
    testManagedBootAndIdleRefresh();
    std::puts("PASS: Android task parser, guarded leaf operations, async per-instance ADB, and localized tab metadata");
}
