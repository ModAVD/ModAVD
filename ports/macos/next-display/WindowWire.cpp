#include "LocalEndpoint.h"
#include <arpa/inet.h>
#include <fcntl.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/un.h>

namespace nd {
static bool waitFor(int socket, short events, uint64_t deadline) {
    for (;;) {
        auto t = now();
        if (t >= deadline)
            return false;
        pollfd p{socket, events, 0};
        int rc = poll(&p, 1, int((deadline - t) / 1000000) + 1);
        if (rc >= 0 || errno != EINTR)
            return rc > 0 && (p.revents & events);
    }
}

// A bound control socket, a TCP connection to adb, a regular file and a
// pipe are invalid. Heartbeats are read-only. Optional commits require a
// distinct, unbound local socketpair and an explicit Attach field.
static bool dataStream(int fd, bool writable) {
    int type = 0;
    socklen_t size = sizeof(type);
    struct stat st{};
    sockaddr_un peer{};
    socklen_t len = sizeof(peer);
    return !fstat(fd, &st) && S_ISSOCK(st.st_mode) &&
           !getsockopt(fd, SOL_SOCKET, SO_TYPE, &type, &size) && type == SOCK_STREAM &&
           !getpeername(fd, (sockaddr *)&peer, &len) && peer.sun_family == AF_UNIX &&
           peer.sun_path[0] == 0 &&
           (writable ? send(fd, "", 0, MSG_DONTWAIT) == 0 :
                       (send(fd, "", 0, MSG_DONTWAIT) == -1 && errno == EPIPE)) &&
           !fcntl(fd, F_SETFL, O_NONBLOCK);
}

static bool readPart(int socket, void *to, size_t size, uint64_t deadline, FD &heartbeat, bool allowFD, FD *ime) {
    auto *dst = (uint8_t *)to;
    while (size) {
        if (!waitFor(socket, POLLIN, deadline))
            return false;
        iovec io{dst, size};
        alignas(cmsghdr) unsigned char ancillary[CMSG_SPACE(256 * sizeof(int))]{};
        msghdr msg{};
        msg.msg_iov = &io;
        msg.msg_iovlen = 1;
        msg.msg_control = ancillary;
        msg.msg_controllen = sizeof(ancillary);
        ssize_t n = recvmsg(socket, &msg, MSG_DONTWAIT);
        if (n < 0 && (errno == EINTR || errno == EAGAIN))
            continue;
        if (n <= 0)
            return false;
        bool ok = !(msg.msg_flags & (MSG_CTRUNC | MSG_TRUNC));
        // Visit even rejected rights, immediately mark each close-on-exec
        // and close all extras. Darwin has no MSG_CMSG_CLOEXEC.
        for (auto *h = CMSG_FIRSTHDR(&msg); h; h = CMSG_NXTHDR(&msg, h)) {
            if (h->cmsg_level != SOL_SOCKET || h->cmsg_type != SCM_RIGHTS ||
                h->cmsg_len < CMSG_LEN(0)) {
                ok = false;
                continue;
            }
            auto bytes = h->cmsg_len - CMSG_LEN(0);
            if (bytes != sizeof(int) && !(ime && bytes == 2 * sizeof(int)))
                ok = false;
            for (size_t i = 0; i < bytes / sizeof(int); ++i) {
                int fd;
                memcpy(&fd, CMSG_DATA(h) + i * sizeof(fd), sizeof(fd));
                FD received(fd);
                const bool second = heartbeat.value >= 0;
                FD *target = second ? ime : &heartbeat;
                if (!secureSocket(fd) || !ok || !allowFD || !target || target->value >= 0 ||
                    !dataStream(fd, second))
                    ok = false;
                else
                    target->reset(received.take());
            }
        }
        if (!ok)
            return false;
        allowFD = false;
        size -= n;
        dst += n;
    }
    return true;
}

bool receive(int socket, string &buffer, FD &heartbeat, bool attach, FD *ime) {
    uint32_t length;
    auto deadline = now() + 2 * Second;
    if (!readPart(socket, &length, sizeof(length), deadline, heartbeat, attach, ime) ||
        (heartbeat.value >= 0) != attach)
        return false;
    auto n = ntohl(length);
    if (!n || n > MaxPacket)
        return false;
    buffer.resize(n);
    return readPart(socket, buffer.data(), n, deadline, heartbeat, false, nullptr);
}

// One bounded, ordered commit on a private socketpair. No retry if the
// receiver may have observed a partial write or if the status was lost.
int commitText(FD &ime, string_view text) {
    if (ime.value < 0 || text.empty() || text.size() > 1024)
        return 76;
    auto n = htonl(uint32_t(text.size()));
    iovec buffers[] = {{&n, sizeof(n)}, {const_cast<char *>(text.data()), text.size()}};
    msghdr packet{};
    packet.msg_iov = buffers;
    packet.msg_iovlen = 2;
    unsigned char status = 0;
    if (sendmsg(ime.value, &packet, MSG_DONTWAIT) == ssize_t(sizeof(n) + text.size()) &&
        waitFor(ime.value, POLLIN, now() + 4 * Second) &&
        recv(ime.value, &status, 1, MSG_DONTWAIT) == 1 && status <= 2)
        return status == 0 ? 0 : status == 1 ? 77 : 76;
    ime.reset();
    return 78;
}

bool respond(int socket, const string &body) {
    auto n = htonl(uint32_t(body.size()));
    string packet(reinterpret_cast<const char *>(&n), sizeof(n));
    packet += body;
    auto deadline = now() + 2 * Second;
    size_t sent = 0;
    while (sent < packet.size()) {
        auto rc = send(socket, packet.data() + sent, packet.size() - sent, MSG_DONTWAIT);
        if (rc < 0 && (errno == EINTR || errno == EAGAIN)) {
            if (!waitFor(socket, POLLOUT, deadline))
                return false;
            continue;
        }
        if (rc <= 0)
            return false;
        sent += rc;
    }
    return true;
}
} // namespace nd
