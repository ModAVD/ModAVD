// Copyright 2026 jinghero
// Build on Windows with Qt Core and lean-display-rotation.cpp from the
// patched aemu-ui-qt/src tree. Add that directory to the include path.

#include "android/skin/qt/lean-display-rotation.h"

#include <QCoreApplication>
#include <QProcess>

#include <cstdio>
#include <windows.h>

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    if (argc == 3) {
        // The numeric handle might have been reused. Compare the objects.
        HANDLE probe = OpenEventW(SYNCHRONIZE, FALSE,
                                  app.arguments()[1].toStdWString().c_str());
        if (!probe) {
            return 1;
        }
        HANDLE original = reinterpret_cast<HANDLE>(app.arguments()[2].toULongLong());
        // OpenEventW itself can reuse the missing handle's slot.
        bool inherited = original != probe && CompareObjectHandles(original, probe);
        CloseHandle(probe);
        std::fprintf(stderr, "err");
        return inherited || std::getchar() != 'x' || std::putchar('y') != 'y';
    }

    SECURITY_ATTRIBUTES attr{sizeof(attr), nullptr, TRUE};
    auto name = QStringLiteral("Local\\rotation-test-%1").arg(GetCurrentProcessId());
    HANDLE event = CreateEventW(&attr, TRUE, FALSE, name.toStdWString().c_str());
    if (!event || GetLastError() == ERROR_ALREADY_EXISTS) {
        return 1;
    }
    QProcess child;
    limitToStandardHandles(&child);
    bool ok = true;
    // A watcher restarts with fresh pipes after adbd disconnects.
    for (int i = 0; i < 2 && ok; ++i) {
        child.start(app.applicationFilePath(),
                    {name, QString::number(reinterpret_cast<quintptr>(event))});
        ok = child.waitForStarted(5000) && child.write("x") == 1 &&
             child.waitForFinished(5000) && child.exitStatus() == QProcess::NormalExit &&
             child.exitCode() == 0 && child.readAllStandardOutput() == "y" &&
             child.readAllStandardError() == "err";
    }
    CloseHandle(event);
    return ok ? 0 : 1;
}
