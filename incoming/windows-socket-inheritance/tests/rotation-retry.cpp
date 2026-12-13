// Windows, Qt Core. Compile this file alone with the patched aemu-ui-qt/src
// on the include path. The watcher starts this test executable, never adb.
#include <QCoreApplication>
#include <QProcess>
#include <QRegularExpression>
#include <QTimer>
#include <windows.h>

#include <cstdio>
#include <cstdlib>
#include <functional>
#include <utility>

namespace {

#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "%d: %s\n", __LINE__, #x); std::exit(1); } } while (0)

enum Step { Size, Init, Update, Normal };
Step failAt;
std::function<void()> retry;

BOOL initList(LPPROC_THREAD_ATTRIBUTE_LIST list, DWORD count, DWORD flags,
              PSIZE_T size) {
    if (failAt == (list ? Init : Size)) {
        SetLastError(ERROR_NOT_ENOUGH_MEMORY);
        return FALSE;
    }
    return InitializeProcThreadAttributeList(list, count, flags, size);
}

BOOL updateList(LPPROC_THREAD_ATTRIBUTE_LIST list, DWORD flags,
                DWORD_PTR attribute, PVOID value, SIZE_T size,
                PVOID previous, PSIZE_T returned) {
    if (failAt == Update) {
        SetLastError(ERROR_NOT_ENOUGH_MEMORY);
        return FALSE;
    }
    return UpdateProcThreadAttribute(list, flags, attribute, value, size,
                                     previous, returned);
}

// Capture the actual retry instead of sleeping for five seconds each time.
struct Timer {
    static void singleShot(int delay, QProcess*, std::function<void()> task) {
        CHECK(delay == 5000 && !retry);
        retry = std::move(task);
    }
};

}  // namespace

#define InitializeProcThreadAttributeList initList
#define UpdateProcThreadAttribute updateList
#define QTimer Timer
#include "android/skin/qt/lean-display-rotation.cpp"
#undef QTimer
#undef UpdateProcThreadAttribute
#undef InitializeProcThreadAttributeList

int main(int argc, char** argv) {
    if (argc > 1) return 0;
    QCoreApplication app(argc, argv);
    QObject owner;
    failAt = Size;
    watchLeanDisplayRotation(&owner, app.applicationFilePath(), {}, {}, [](int) {});
    auto* stream = owner.findChild<QProcess*>();
    CHECK(stream && stream->error() == QProcess::FailedToStart && retry);
    int starts = 0;
    QObject::connect(stream, &QProcess::started, [&] { ++starts; });
    const auto run = [&](Step step) {
        CHECK(retry);
        failAt = step;
        std::exchange(retry, {})();
        if (step != Normal) {
            CHECK(stream->error() == QProcess::FailedToStart);
        }
    };
    run(Init);
    // Successful setup followed by a normal disconnect resets the budget.
    run(Normal);
    CHECK(stream->waitForFinished(5000));
    CHECK(stream->exitCode() == 0 && starts == 1 && retry);
    run(Update);
    run(Size);
    run(Init);
    CHECK(starts == 1 && !retry);
    std::puts("Rotation handle setup retries and reconnect passed");
}
