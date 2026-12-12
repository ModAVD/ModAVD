// Copyright 2026 jinghero
// Run in a Visual Studio developer prompt with the patched QEMU include path:
// cl /W4 /I <qemu>/android/android-emu-base socket-handles.c ws2_32.lib

#include "android/utils/socket-win32.h"
#include <stdio.h>

#define CHECK(expr) do { if (!(expr)) {                                      \
    fprintf(stderr, "%s failed on line %d (%lu)\n", #expr, __LINE__,         \
            GetLastError());                                                 \
    return 1;                                                                \
} } while (0)

static int is_private(SOCKET sock)
{
    DWORD flags;
    return sock != INVALID_SOCKET && GetHandleInformation((HANDLE)sock, &flags)
           && !(flags & HANDLE_FLAG_INHERIT);
}

int main(void)
{
    WSADATA data;
    struct sockaddr_in addr = {0};
    int len = sizeof(addr);
    SOCKET server, client, peer, udp;
    char byte;

    CHECK(WSAStartup(MAKEWORD(2, 2), &data) == 0);
    udp = socket_win32_create(AF_INET, SOCK_DGRAM, 0);
    CHECK(is_private(udp));
    closesocket(udp);

    server = socket_win32_create(AF_INET, SOCK_STREAM, 0);
    CHECK(is_private(server));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    CHECK(bind(server, (struct sockaddr *)&addr, len) == 0);
    CHECK(getsockname(server, (struct sockaddr *)&addr, &len) == 0);
    CHECK(listen(server, 1) == 0);

    // Exercise accept even when an external listener permits inheritance.
    CHECK(SetHandleInformation((HANDLE)server, HANDLE_FLAG_INHERIT,
                               HANDLE_FLAG_INHERIT));
    client = socket_win32_create(AF_INET, SOCK_STREAM, 0);
    CHECK(is_private(client));
    CHECK(connect(client, (struct sockaddr *)&addr, len) == 0);
    peer = socket_win32_accept(server, NULL, NULL);
    CHECK(is_private(peer));
    CHECK(send(client, "x", 1, 0) == 1);
    CHECK(recv(peer, &byte, 1, 0) == 1 && byte == 'x');
    closesocket(peer);
    closesocket(client);
    closesocket(server);

    CHECK(socket_win32_accept(INVALID_SOCKET, NULL, NULL) == INVALID_SOCKET);
    CHECK(WSAGetLastError() == WSAENOTSOCK);
    CHECK(WSACleanup() == 0);
    return 0;
}
