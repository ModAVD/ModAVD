// Real discovery and selection methods, with no external commands or sockets.
#define _CRT_SECURE_NO_WARNINGS
#include <algorithm>
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <iostream>
#include <map>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <tuple>
#include <vector>

#define CHECK(expr) do { if (!(expr)) { \
    std::fprintf(stderr, "line %d: %s\n", __LINE__, #expr); std::exit(1); \
} } while (false)
#define LOG(level) if (false) std::cerr

namespace base {
template<class T> using Optional = std::optional<T>;
Optional<std::string> makeOptional(const std::string& path) { return path; }
constexpr auto kNullopt = std::nullopt;
}
using base::Optional;
struct Settings { bool android_qemu_mode() { return true; } } settings;
struct Agents { Settings* settings; } agents{&settings};
Agents* getConsoleAgents() { return &agents; }

namespace android::ConfigDirs {
std::string env, launcher;
std::string getSdkRootDirectoryByEnv() { return env; }
std::string getSdkRootDirectoryByPath() { return launcher; }
}
namespace PathUtils {
std::string toExecutableName(const char* name) { return name; }
std::string join(std::string root, const char* dir, std::string exe) {
    return root + "/" + dir + "/" + exe;
}
}
struct System {
    static System* get() { static System fake; return &fake; }
    Optional<std::string> path;
    std::map<std::string, Optional<std::string>> replies;
    std::vector<std::string> probes;
    bool pathCanExec(const std::string& file) { return replies.count(file) != 0; }
    Optional<std::string> which(const std::string&) { return path; }
    Optional<std::string> runCommandWithResult(const std::vector<std::string>& cmd, int, int*) {
        CHECK(cmd.size() == 2 && cmd[1] == "version");
        probes.push_back(cmd[0]);
        return replies.at(cmd[0]);
    }
};
#include "locator.inc"

struct AdbDaemon {
    Optional<int> version;
    int calls = 0;
    Optional<int> getProtocolVersion() { ++calls; return version; }
};
struct Looper;
struct AdbInterfaceImpl {
    AdbInterfaceImpl(Looper* = nullptr, AdbLocator* = new AdbLocatorImpl, AdbDaemon* = new AdbDaemon);
    void discoverAdbInstalls();
    void selectAdbPath();
    const std::string& adbPath();
    Looper* mLooper;
    std::unique_ptr<AdbLocator> mLocator;
    std::unique_ptr<AdbDaemon> mDaemon;
    std::string mAutoAdbPath, mCustomAdbPath;
    std::vector<AdbEntry> mAvailableAdbInstalls;
    bool mAdbVersionCurrent = false;
};
#include "discovery.inc"

int main() {
    using namespace android::ConfigDirs;
    // The environment wins ties even when its SDK sorts last.
    const std::string a = "z/platform-tools/adb", b = "a/platform-tools/adb";
    const std::string current = "Android Debug Bridge version 1.0.41\n";
    auto& sys = *System::get();
    env = launcher = "z";
    sys.replies[a] = current;
    AdbInterfaceImpl first;
    CHECK(first.adbPath() == a && first.mAdbVersionCurrent);
    std::printf("Same adb in both SDK roots: %zu version probe(s)\n", sys.probes.size());
    CHECK(sys.probes == std::vector<std::string>{a});
    CHECK(first.mAvailableAdbInstalls.size() == 1 && first.mDaemon->calls == 0);

    // A fresh interface must re-check the same path, even if it worked before.
    sys.probes.clear();
    sys.replies[a] = std::nullopt;
    sys.path = b;
    sys.replies[b] = "malformed output";
    AdbInterfaceImpl broken;
    CHECK(broken.adbPath().empty() && broken.mAvailableAdbInstalls.empty());
    CHECK(sys.probes == std::vector<std::string>({a, b}));

    sys.probes.clear();
    sys.replies[b] = current;
    AdbInterfaceImpl fallback;
    CHECK(fallback.adbPath() == b && fallback.mDaemon->calls == 0);
    CHECK(sys.probes == std::vector<std::string>({a, b}));

    sys.probes.clear();
    launcher = "a";
    sys.path = a;  // Non-adjacent duplicate from PATH.
    sys.replies[a] = current;
    AdbInterfaceImpl same;
    CHECK(same.adbPath() == a && same.mDaemon->calls == 0);
    CHECK(sys.probes == std::vector<std::string>({a, b}));

    sys.probes.clear();
    sys.replies[a] = "Android Debug Bridge version 1.0.31";
    AdbInterfaceImpl mixed;
    CHECK(mixed.mAutoAdbPath == b);
    mixed.mDaemon->version = 31;
    CHECK(mixed.adbPath() == a && !mixed.mAdbVersionCurrent);
    mixed.mCustomAdbPath = "custom/adb";
    mixed.mDaemon->version = 41;
    CHECK(mixed.adbPath() == "custom/adb");
    mixed.mCustomAdbPath.clear();
    CHECK(mixed.adbPath() == b && mixed.mAdbVersionCurrent);
    CHECK(sys.probes == std::vector<std::string>({a, b}));

    // An unmatched daemon must not reorder the two equally new candidates.
    sys.probes.clear();
    const std::string c = "bin/adb";
    sys.path = c;
    sys.replies[c] = current;
    AdbInterfaceImpl tied;
    tied.mDaemon->version = 40;
    CHECK(tied.adbPath() == b);
    CHECK(tied.mAvailableAdbInstalls == std::vector<AdbEntry>({{a, 31}, {b, 41}, {c, 41}}));
    tied.mDaemon->version = 41;
    CHECK(tied.adbPath() == b);
    CHECK(sys.probes == std::vector<std::string>({a, b, c}));
}
