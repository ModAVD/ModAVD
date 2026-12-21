// Build with the patched aemu-ui-qt/src directory on the include path.
#include "android/skin/qt/internal/posix/game-window-gate.h"

#include <cassert>
#include <chrono>
#include <cstdlib>
#include <string>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

int main() {
    using android::skin::GameWindowGate;
    using namespace std::chrono;
    const auto now = steady_clock::now();
    char path[] = "/tmp/modavd-game-XXXXXX";
    const int fd = mkstemp(path);
    assert(fd != -1);
    assert(!GameWindowGate(nullptr, now).waiting(now));
    assert(!GameWindowGate("relative", now).waiting(now));
    assert(!GameWindowGate(path, now).waiting(now));
    assert(flock(fd, LOCK_EX | LOCK_NB) == 0);
    const auto alias = std::string(path) + "-link";
    assert(symlink(path, alias.c_str()) == 0);
    assert(!GameWindowGate(alias.c_str(), now).waiting(now));
    assert(unlink(alias.c_str()) == 0);
    assert(link(path, alias.c_str()) == 0);
    assert(!GameWindowGate(path, now).waiting(now));
    assert(unlink(alias.c_str()) == 0);
    assert(ftruncate(fd, 1) == 0);
    assert(!GameWindowGate(path, now).waiting(now));
    assert(ftruncate(fd, 0) == 0);
    assert(fchmod(fd, 0644) == 0);
    assert(!GameWindowGate(path, now).waiting(now));
    assert(fchmod(fd, 0600) == 0);
    {
        GameWindowGate timeout(path, now);
        assert(timeout.waiting(now));
        assert(timeout.waiting(now + seconds(29)));
        assert(!timeout.waiting(now + seconds(30)));
    }
    GameWindowGate first(path, now);
    assert(first.waiting(now));
    assert(unlink(path) == 0);
    // A second launcher at the old path cannot prolong an existing wait.
    const int replacement = open(path, O_RDWR | O_CREAT | O_EXCL, 0600);
    assert(replacement != -1 && flock(replacement, LOCK_EX | LOCK_NB) == 0);
    GameWindowGate second(path, now);
    assert(second.waiting(now));
    assert(close(fd) == 0);
    assert(!first.waiting(now));
    assert(second.waiting(now));
    assert(close(replacement) == 0);
    assert(!second.waiting(now));
    assert(unlink(path) == 0);

    // Manager dies without unlocking or unlinking. The emulator has its
    // own descriptor and must observe the kernel dropping the lock.
    int ready[2], finish[2];
    assert(pipe(ready) == 0 && pipe(finish) == 0);
    const pid_t manager = fork();
    assert(manager >= 0);
    if (manager == 0) {
        close(ready[0]);
        close(finish[1]);
        const int hold = open(path, O_RDWR | O_CREAT | O_EXCL, 0600);
        assert(hold >= 0 && flock(hold, LOCK_EX | LOCK_NB) == 0);
        assert(write(ready[1], "1", 1) == 1);
        char c;
        assert(read(finish[0], &c, 1) == 1);
        _exit(0);
    }
    close(ready[1]);
    close(finish[0]);
    char c;
    assert(read(ready[0], &c, 1) == 1);
    GameWindowGate abandoned(path);
    assert(abandoned.waiting());
    assert(write(finish[1], "1", 1) == 1);
    int status;
    assert(waitpid(manager, &status, 0) == manager);
    assert(WIFEXITED(status) && WEXITSTATUS(status) == 0);
    assert(!abandoned.waiting());
    close(ready[0]);
    close(finish[1]);
    assert(unlink(path) == 0);
}
