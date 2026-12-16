// Standalone test for fishtank's EngineExitWatcher (plain C++17, no Qt/gRPC).
// Compile with the patched android/android-ui/apps/fishtank/agents directory
// on the include path together with engine_watcher.cpp.
#include "engine_watcher.h"

#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <future>
#include <string>

#ifdef _WIN32
#include <windows.h>
#else
#include <signal.h>
#include <sys/wait.h>
#include <unistd.h>
#endif

namespace {

#define CHECK(expr)                                                          \
    do {                                                                     \
        if (!(expr)) {                                                       \
            std::fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__,     \
                         #expr);                                             \
            std::exit(1);                                                    \
        }                                                                    \
    } while (0)

class ChildProcess {
public:
    ChildProcess() = default;
    ~ChildProcess() { stop(); }

    bool start() {
#ifdef _WIN32
        wchar_t exePath[MAX_PATH] = {};
        const DWORD len = GetModuleFileNameW(nullptr, exePath, MAX_PATH);
        if (len == 0 || len >= MAX_PATH) {
            return false;
        }
        std::wstring cmd = std::wstring(L"\"") + exePath + L"\" --child";
        STARTUPINFOW si = {};
        si.cb = sizeof(si);
        PROCESS_INFORMATION pi = {};
        if (!CreateProcessW(exePath, cmd.data(), nullptr, nullptr, FALSE,
                            CREATE_SUSPENDED | CREATE_NO_WINDOW, nullptr,
                            nullptr, &si, &pi)) {
            return false;
        }
        mProcess = pi.hProcess;
        mThread = pi.hThread;
        mPid = static_cast<uint32_t>(pi.dwProcessId);
        return true;
#else
        if (pipe(mPipe) != 0) {
            return false;
        }
        const pid_t child = fork();
        if (child < 0) {
            close(mPipe[0]);
            close(mPipe[1]);
            mPipe[0] = mPipe[1] = -1;
            return false;
        }
        if (child == 0) {
            close(mPipe[1]);
            char buf = 0;
            (void)read(mPipe[0], &buf, 1);
            _exit(0);
        }
        close(mPipe[0]);
        mPipe[0] = -1;
        mPid = static_cast<uint32_t>(child);
        return true;
#endif
    }

    uint32_t pid() const { return mPid; }

    void stop() {
#ifdef _WIN32
        if (mProcess) {
            TerminateProcess(mProcess, 0);
            WaitForSingleObject(mProcess, 5000);
            CloseHandle(mProcess);
            mProcess = nullptr;
        }
        if (mThread) {
            CloseHandle(mThread);
            mThread = nullptr;
        }
#else
        if (mPipe[1] >= 0) {
            close(mPipe[1]);
            mPipe[1] = -1;
        }
        if (mPid != 0) {
            int status = 0;
            waitpid(static_cast<pid_t>(mPid), &status, 0);
            mPid = 0;
        }
#endif
    }

private:
    uint32_t mPid = 0;
#ifdef _WIN32
    HANDLE mProcess = nullptr;
    HANDLE mThread = nullptr;
#else
    int mPipe[2] = {-1, -1};
#endif
};

}  // namespace

int main(int argc, char** argv) {
    if (argc > 1 && std::string(argv[1]) == "--child") {
        return 0;
    }

    using android::fishtank::EngineExitWatcher;
    using android::fishtank::parseDiscoveryPid;

    // 1. Strict discovery filename parsing.
    CHECK(parseDiscoveryPid("pid_1234.ini") == 1234u);
    CHECK(parseDiscoveryPid("C:\\Temp\\avd\\running\\pid_42.ini") == 42u);
    CHECK(parseDiscoveryPid("/tmp/avd/running/pid_99999.ini") == 99999u);
    CHECK(parseDiscoveryPid("") == 0u);
    CHECK(parseDiscoveryPid("custom.ini") == 0u);
    CHECK(parseDiscoveryPid("pid_.ini") == 0u);
    CHECK(parseDiscoveryPid("pid_0.ini") == 0u);
    CHECK(parseDiscoveryPid("pid_0123.ini") == 0u);
    CHECK(parseDiscoveryPid("pid_-1.ini") == 0u);
    CHECK(parseDiscoveryPid("pid_12a.ini") == 0u);
    CHECK(parseDiscoveryPid("xpid_12.ini") == 0u);
    CHECK(parseDiscoveryPid("pid_12.ini.bak") == 0u);
    CHECK(parseDiscoveryPid("pid_99999999999999999999.ini") == 0u);

    // 2. Reject invalid and self PIDs.
    CHECK(EngineExitWatcher::open("") == nullptr);
    CHECK(EngineExitWatcher::open("custom.ini") == nullptr);
    CHECK(EngineExitWatcher::openPid(0) == nullptr);
#ifdef _WIN32
    const uint32_t selfPid = static_cast<uint32_t>(GetCurrentProcessId());
#else
    const uint32_t selfPid = static_cast<uint32_t>(getpid());
#endif
    CHECK(EngineExitWatcher::openPid(selfPid) == nullptr);
    CHECK(EngineExitWatcher::open("pid_" + std::to_string(selfPid) + ".ini") ==
          nullptr);

    // 3. Fires promptly when the engine process exits (and not before).
    {
        ChildProcess child;
        CHECK(child.start());
        auto watcher = EngineExitWatcher::open(
                "C:\\avd\\running\\pid_" + std::to_string(child.pid()) + ".ini");
        CHECK(watcher != nullptr);

        std::promise<void> exited;
        auto future = exited.get_future();
        std::atomic<int> calls{0};
        watcher->start([&] {
            if (++calls == 1) {
                exited.set_value();
            }
        });

        CHECK(future.wait_for(std::chrono::milliseconds(150)) ==
              std::future_status::timeout);
        CHECK(calls.load() == 0);

        const auto t0 = std::chrono::steady_clock::now();
        child.stop();
        CHECK(future.wait_for(std::chrono::seconds(5)) ==
              std::future_status::ready);
        const auto elapsedMs =
                std::chrono::duration_cast<std::chrono::milliseconds>(
                        std::chrono::steady_clock::now() - t0)
                        .count();
        watcher->stop();
        CHECK(calls.load() == 1);
        std::printf("Engine exit detected in %lld ms\n",
                    static_cast<long long>(elapsedMs));
    }

    // 4. Fires immediately if the engine already exited between open() and start().
    {
        ChildProcess child;
        CHECK(child.start());
        auto watcher = EngineExitWatcher::openPid(child.pid());
        CHECK(watcher != nullptr);

        child.stop();

        std::promise<void> exited;
        auto future = exited.get_future();
        watcher->start([&] { exited.set_value(); });
        CHECK(future.wait_for(std::chrono::seconds(5)) ==
              std::future_status::ready);
        watcher->stop();
    }

    // 5. stop() cancels cleanly without invoking the callback.
    {
        ChildProcess child;
        CHECK(child.start());
        auto watcher = EngineExitWatcher::openPid(child.pid());
        CHECK(watcher != nullptr);

        std::atomic<int> calls{0};
        watcher->start([&] { ++calls; });
        watcher->stop();
        watcher->stop();

        child.stop();
        CHECK(calls.load() == 0);
    }

    std::puts("All EngineExitWatcher tests passed");
    return 0;
}
