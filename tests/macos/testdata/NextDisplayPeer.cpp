// Exercise the production listener in a separate signed process. Stand in
// only for AppKit and the gRPC client. This binary cannot reach a guest.
#include "Bridge.h"
#include "LocalEndpoint.h"
#include <cassert>
#include <cstdio>
#include <libproc.h>

namespace {
NDAuthorize gate;
void *owner;
bool opened, closed;
}

extern "C" void *nd_open_attached(uint16_t port, const char *credential, NDNotify, void *) {
    assert(!opened && port == 65535 && !strcmp(credential, "synthetic"));
    opened = true;
    return &opened;
}
extern "C" void nd_set_ime(void *client, int fd) {
    assert(client == &opened && fd >= 0);
    close(fd);
}
extern "C" void nd_set_authorizer(void *client, NDAuthorize check, void *context) {
    assert(client == &opened && check);
    gate = check;
    owner = context;
}
extern "C" void nd_close(void *client) {
    assert(client == &opened && !closed && !gate(owner, 0));
    closed = true;
}

int main(int argc, char **argv) {
    assert(argc == 3 || argc == 4);
    const bool holdFrame = argc == 4;
    umask(0077);
    const char *error = nullptr;
    auto *server = nd_listen(argv[1], argv[2], [](void *) {}, nullptr, &error);
    assert(server && !error);
    proc_bsdinfo p{};
    assert(proc_pidinfo(getpid(), PROC_PIDTBSDINFO, 0, &p, sizeof(p)) == sizeof(p));
    // The test process itself plays the role of a live QEMU incarnation.
    printf("%llu\n", p.pbi_start_tvsec * 1000000ULL + p.pbi_start_tvusec);
    fflush(stdout);
    bool frame = false, active = false, hidden = false;
    auto limit = nd::now() + 20 * nd::Second;
    while (nd::now() < limit) {
        auto event = nd_listener_event(server);
        if (event.closing) {
            assert((active || holdFrame) && !gate(owner, 0));
            assert(bool(gate(owner, 1)) == (active && !event.paused));
            nd_listener_close(server);
            assert(closed);
            puts(event.paused ? "paused" : "released");
            return 0;
        }
        if (event.client && !frame) {
            assert(!gate(owner, 0) && !gate(owner, 1));
            if (holdFrame) {
                puts("preparing");
                fflush(stdout);
            } else {
                nd_listener_frame(server, 1);
            }
            frame = true;
        }
        if (event.hide) {
            assert(!event.reveal);
            hidden = true;
            puts("hidden");
            fflush(stdout);
        }
        if (hidden && event.reveal) {
            hidden = false;
            puts("revealed");
            fflush(stdout);
        }
        if (event.granted && !active) {
            assert(frame && gate(owner, 0) && gate(owner, 1));
            active = true;
            puts("interactive");
            fflush(stdout);
        }
        usleep(1000);
    }
    nd_listener_close(server);
    return 1;
}
