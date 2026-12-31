// Copyright 2026 qiyinxi. SPDX-License-Identifier: Apache-2.0
// queryGuest() and requestFromGuest() against a socket that answers as the
// guest's control program does. Windows. Compile with the include path of
// aemu-ui-window, its guest-control-request.cpp and assertions, link ws2_32.
// Argument: a path for the socket, shorter than 108 bytes.
#include "android/guest-control-request.h"
#include "android/guest-state.h"

#include <winsock2.h>
#include <afunix.h>

#include <cassert>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <string>
#include <thread>

#ifdef NDEBUG
#error Compile this test with assertions enabled.
#endif

namespace {

// Answers one client: a line for somebody else first, then |kind| with its id.
void serve(SOCKET listener, const char* verb, const char* kind,
           const char* values) {
    const SOCKET client = accept(listener, nullptr, nullptr);
    assert(client != INVALID_SOCKET);
    std::string request;
    char buffer[64];
    // "\n<verb> <16 hex digits>\n"
    const size_t length = 1 + std::strlen(verb) + 1 + 16 + 1;
    while (request.size() < length) {
        const int n = recv(client, buffer, sizeof(buffer), 0);
        assert(n > 0);
        request.append(buffer, n);
    }
    assert(request.compare(1, std::strlen(verb), verb) == 0);
    const std::string id = request.substr(length - 17, 16);
    const std::string answer = "OK 0000000000000000 boot=0\n" +
                               std::string(kind) + " " + id + values + "\n";
    send(client, answer.data(), static_cast<int>(answer.size()), 0);
    closesocket(client);
}

// How long queryGuest() takes to give up; it must give up.
long long giveUpMs(const std::string& path, const std::string& verb,
                   int limitMs) {
    const auto start = std::chrono::steady_clock::now();
    assert(android::queryGuest(path, verb, limitMs).empty());
    return std::chrono::duration_cast<std::chrono::milliseconds>(
                   std::chrono::steady_clock::now() - start)
            .count();
}

}  // namespace

int main(int argc, char** argv) {
    assert(argc == 2);
    const std::string path = argv[1];
    WSADATA data;
    assert(WSAStartup(MAKEWORD(2, 2), &data) == 0);
    std::remove(path.c_str());

    // No socket yet: nothing to say, at once.
    assert(android::queryGuest(path, "STATUS", 1000).empty());
    assert(android::queryGuest("", "STATUS", 1000).empty());

    sockaddr_un address = {};
    address.sun_family = AF_UNIX;
    assert(path.size() < sizeof(address.sun_path));
    std::memcpy(address.sun_path, path.data(), path.size());
    const SOCKET listener = socket(AF_UNIX, SOCK_STREAM, 0);
    assert(bind(listener, reinterpret_cast<const sockaddr*>(&address),
                sizeof(address)) == 0);
    assert(listen(listener, 1) == 0);

    {
        std::thread guest(serve, listener, "STATUS", "OK",
                          " boot=1 ss=612 down=0 bootid=1f0c");
        const auto answer = android::queryGuest(path, "STATUS", 2000);
        guest.join();
        assert(answer == " boot=1 ss=612 down=0 bootid=1f0c");
        assert(android::guestSaysUp(answer));
    }
    {
        std::thread guest(serve, listener, "STATUS", "ERR", " unknown request");
        assert(android::queryGuest(path, "STATUS", 2000).empty());
        guest.join();
    }
    {
        std::thread guest(serve, listener, "SYNC", "OK", "");
        assert(android::requestFromGuest(path, "SYNC", 2000));
        guest.join();
    }
    closesocket(listener);
    std::remove(path.c_str());

    // Nobody accepts: every call returns in time, also once the queue of the
    // listener is full.
    const SOCKET deaf = socket(AF_UNIX, SOCK_STREAM, 0);
    assert(bind(deaf, reinterpret_cast<const sockaddr*>(&address),
                sizeof(address)) == 0);
    assert(listen(deaf, 1) == 0);
    for (int i = 0; i < 8; ++i) {
        const auto took = giveUpMs(path, "STATUS", 300);
        std::printf("not accepted %d: %lld ms\n", i, took);
        assert(took < 600);
    }
    closesocket(deaf);
    std::remove(path.c_str());

    // Accepted, and then nothing is read and nothing answered. The long verb
    // does not fit what the socket takes at once.
    const SOCKET mute = socket(AF_UNIX, SOCK_STREAM, 0);
    assert(bind(mute, reinterpret_cast<const sockaddr*>(&address),
                sizeof(address)) == 0);
    assert(listen(mute, 1) == 0);
    for (const std::string& verb :
         {std::string("STATUS"), std::string(1 << 24, 'x')}) {
        SOCKET client = INVALID_SOCKET;
        std::thread guest(
                [&client, mute] { client = accept(mute, nullptr, nullptr); });
        const auto took = giveUpMs(path, verb, 300);
        guest.join();
        std::printf("not answered, %zu bytes: %lld ms\n", verb.size(), took);
        assert(client != INVALID_SOCKET && took >= 250 && took < 900);
        closesocket(client);
    }

    closesocket(mute);
    std::remove(path.c_str());
    WSACleanup();
    std::puts("ok");
}
