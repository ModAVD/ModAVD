// Copyright 2026 The ModAVD Contributors
// SPDX-License-Identifier: Apache-2.0
// Standalone QtCore regression: link with modavd-app-task-model.cpp.
#include "app-tabs/modavd-app-task-model.h"
#include <cstdio>
namespace {
QByteArray example(bool app) {
    const QByteArray book("1\n12345678-aaaa-bbbb-cccc-0123456789ab\n0\n");
    return "MODAVD_APP_TASKS_1\n" + book +
        "MODAVD_STACKS\nRootTask id=1 bounds=[0,0][800,600] displayId=0 userId=0\n"
        "  taskId=2: org.example.home/.Main bounds=[0,0][800,600] userId=0 visible=true\n"
        "RootTask id=10 bounds=[0,0][800,600] displayId=0 userId=0\n"
        "  taskId=10: org.example.game/.Main bounds=[0,0][800,600] userId=0 visible=true\n"
        "MODAVD_ACTIVITIES\nACTIVITY MANAGER ACTIVITIES (dumpsys activity activities)\n"
        "Display #0 (activities from top to bottom):\n"
        "  * Task{aaa #1 type=home U=0 visible=true mode=fullscreen sz=1}\n"
        "    * Task{bbb #2 type=home U=0 visible=true mode=fullscreen sz=1}\n"
        "  * Task{ccc #10 type=standard U=0 visible=true mode=fullscreen sz=1}\n"
        "  * Task{ddd #3 name=Bubbles type=undefined U=0 visible=false mode=multi-window sz=1}\n"
        "    * Task{eee #0 name=Bubbles-visibility-barrier type=undefined U=0 visible=false mode=multi-window sz=0}\n"
        "  * Task{fff #4 name=SplitRoot type=undefined U=0 visible=false mode=fullscreen sz=0}\n"
        + (app ? "  ResumedActivity: ActivityRecord{abc u0 org.example.game/.Main t10}\n"
               : "  ResumedActivity: ActivityRecord{def u0 org.example.home/.Main t2}\n")
        + "ActivityTaskSupervisor state:\nMODAVD_SNAPSHOT_END\n" + book;
}
}
int main() {
    using modavd_app_tasks::parseSnapshot;
    auto home=parseSnapshot(example(false));
    auto app=parseSnapshot(example(true));
    if (!home || !home->ready || !home->homeFocused || !app || !app->ready ||
        app->homeFocused || app->focusedId!=10 || app->tasks.size()!=1 ||
        app->tasks.first().packageName()!="org.example.game" || !app->attached.contains(3)) return 1;
    auto s=example(true); s.replace("#10 type=standard", "#10 name=Game-task type=standard");
    auto named=parseSnapshot(s);
    if (!named || named->focusedId!=10) return 2;
    s=example(true); s.replace("#3 name=Bubbles type=undefined", "#3 malformed type=undefined");
    if (parseSnapshot(s)) return 3;
    s=example(true); s.replace("Task{fff #4", "Task{fff #3");
    if (parseSnapshot(s)) return 4;
    s=example(true); s.replace("#10 type=standard U=0", "#10 type=standard U=10");
    auto wrongUser=parseSnapshot(s);
    if (!wrongUser || !wrongUser->tasks.isEmpty() || wrongUser->focusedId!=-1) return 5;
    std::puts("PASS API37 named task containers, home/app focus, malformed, duplicate, cross-user");
}
