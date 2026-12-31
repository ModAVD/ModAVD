#pragma once
#include "WindowProtocol.h"
#include <Security/Security.h>
#include <sys/stat.h>
#include <unistd.h>

namespace nd {
struct FD {
    int value = -1;
    FD() = default;
    explicit FD(int fd) : value(fd) {}
    FD(const FD &) = delete;
    FD &operator=(const FD &) = delete;
    ~FD() { reset(); }
    void reset(int next = -1) {
        if (value >= 0)
            close(value);
        value = next;
    }
    int take() {
        int fd = value;
        value = -1;
        return fd;
    }
};

struct Endpoint {
    FD root, dir, listener, exclusive;
    string name, lockName;
    struct stat directory{}, node{};
    SecRequirementRef manager = nullptr;
    const char *start(string_view id, string_view manifest);
    bool lock(uint32_t pid, uint64_t created);
    bool current() const;
    ~Endpoint();
};

bool authenticated(int fd, SecRequirementRef requirement, audit_token_t &token, bool again);
bool receive(int socket, string &buffer, FD &heartbeat, bool attach, FD *ime = nullptr);
int commitText(FD &ime, string_view text);
bool respond(int socket, const string &body);
bool secureSocket(int fd);
bool alive(uint32_t pid, uint64_t created);
uint64_t now();
} // namespace nd
