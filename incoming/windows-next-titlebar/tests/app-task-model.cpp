// Copyright 2026 qiyinxi
// SPDX-License-Identifier: Apache-2.0
//
// What a click on an app tab shows and asks of the guest. See README.md.
#include "app-tabs/modavd-app-task-model.h"

#include <gtest/gtest.h>

using namespace modavd_app_tasks;

namespace {

const char kBoot[] = "01234567-89ab-cdef-0123-456789abcdef";

ModavdAppTask task(int id, const char* component = "com.example/.Main") {
    return {id, 0, QStringLiteral("abc%1").arg(id), QLatin1String(component),
            QStringLiteral("token%1").arg(id)};
}

ModavdAppTaskSnapshot snapshot(int focused) {
    ModavdAppTaskSnapshot s;
    s.tasks = {task(11), task(12), task(13)};
    for (const auto& t : s.tasks) s.attached.insert(t.id, t.object);
    s.boot = QLatin1String(kBoot);
    s.user = 0;
    s.focusedId = focused;
    s.homeFocused = focused < 0;
    s.ready = true;
    return s;
}

QList<int> ids(const ModavdAppTaskSnapshot& s) {
    QList<int> out;
    for (const auto& t : s.tasks) out << t.id;
    return out;
}

}  // namespace

TEST(AppTaskModel, ExpectedShowsTheClicksAtOnce) {
    Clicks clicks;
    EXPECT_TRUE(clicks.empty());
    clicks.front = task(13);
    clicks.closed = {task(11), task(12)};
    const auto shown = expected(snapshot(11), clicks);
    EXPECT_EQ(ids(shown), QList<int>{13});
    EXPECT_EQ(shown.focusedId, 13);
    clicks.front.reset();
    clicks.home = true;
    EXPECT_TRUE(expected(snapshot(11), clicks).homeFocused);
    EXPECT_EQ(expected(snapshot(11), clicks).focusedId, -1);
    // Another task that got the same id is not the closed one.
    auto reused = snapshot(12);
    reused.tasks[0].object = QStringLiteral("fff");
    EXPECT_EQ(ids(expected(reused, clicks)), (QList<int>{11, 13}));
}

TEST(AppTaskModel, TheNeighbourIsTheNextOneElseTheOneBefore) {
    EXPECT_EQ(neighbour(snapshot(11), task(11))->id, 12);
    EXPECT_EQ(neighbour(snapshot(12), task(12))->id, 13);
    EXPECT_EQ(neighbour(snapshot(13), task(13))->id, 12);
    auto alone = snapshot(11);
    alone.tasks = {task(11)};
    EXPECT_FALSE(neighbour(alone, task(11)));
    EXPECT_FALSE(neighbour(alone, task(12)));
}

TEST(AppTaskModel, TheScriptFocusesBeforeItCloses) {
    const auto script = actionCommand(snapshot(11), task(12), {task(11), task(13)});
    const auto focus = script.indexOf(QStringLiteral("am task focus 12"));
    const auto first = script.indexOf(QStringLiteral("am stack remove 11"));
    const auto second = script.indexOf(QStringLiteral("am stack remove 13"));
    EXPECT_GT(focus, 0);
    EXPECT_GT(first, focus);
    EXPECT_GT(second, first);
    EXPECT_TRUE(script.endsWith(snapshotCommand()));
    EXPECT_TRUE(script.contains(QStringLiteral("same 11 'com.example/.Main' 'abc11' &&")));
    EXPECT_FALSE(script.contains('%')  && script.contains(QStringLiteral("%1")));
}

TEST(AppTaskModel, NothingUnusualGetsIntoTheScript) {
    const auto s = snapshot(11);
    for (const char* bad : {"com.example/.Main'; reboot; '", "com.example", "a b/.C", "a/.B\n"}) {
        EXPECT_TRUE(actionCommand(s, task(12, bad), {}).isEmpty()) << bad;
        EXPECT_TRUE(actionCommand(s, std::nullopt, {task(12), task(11, bad)}).isEmpty()) << bad;
    }
    EXPECT_FALSE(actionCommand(s, task(12, "com.example/.Outer$Inner"), {}).isEmpty());
    auto object = task(12);
    object.object = QStringLiteral("xyz");
    EXPECT_TRUE(actionCommand(s, object, {}).isEmpty());
    auto user = task(12);
    user.user = 10;
    EXPECT_TRUE(actionCommand(s, user, {}).isEmpty());
    EXPECT_TRUE(actionCommand({}, task(12), {}).isEmpty());
}

TEST(AppTaskModel, TheAnswerNamesWhatWasDone) {
    QList<int> sent;
    EXPECT_EQ(actionAnswer("MODAVD_SENT 12\nMODAVD_SENT 11\r\nMODAVD_APP_TASKS_1\n1\n", &sent),
              QByteArray("MODAVD_APP_TASKS_1\n1\n"));
    EXPECT_EQ(sent, (QList<int>{12, 11}));
    sent.clear();
    EXPECT_EQ(actionAnswer("MODAVD_APP_TASKS_1\n", &sent), QByteArray("MODAVD_APP_TASKS_1\n"));
    EXPECT_TRUE(sent.isEmpty());
    EXPECT_EQ(actionAnswer("MODAVD_SENT 1", &sent), QByteArray("MODAVD_SENT 1"));
}
