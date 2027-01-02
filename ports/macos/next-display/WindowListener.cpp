#define __STDC_WANT_LIB_EXT1__ 1
#include "Bridge.h"
#include "LocalEndpoint.h"
#include <condition_variable>
#include <memory>
#include <mutex>
#include <poll.h>
#include <sys/socket.h>
#include <thread>

namespace nd {
namespace {
using namespace std::chrono_literals;
using Guard = std::unique_lock<std::mutex>;

string challenge() {
    unsigned char bytes[16];
    arc4random_buf(bytes, sizeof(bytes));
    const char digits[] = "0123456789abcdef";
    string result;
    for (auto b : bytes) {
        result += digits[b >> 4];
        result += digits[b & 15];
    }
    return result;
}
struct Body {
    string text;
    void clear() {
        if (!text.empty())
            memset_s(text.data(), text.size(), 0, text.size());
        text.clear();
    }
    ~Body() { clear(); }
};

struct Listener {
    Endpoint endpoint;
    NDNotify notify;
    void *context;
    std::thread worker, monitor;
    std::mutex mutex;
    std::condition_variable change;
    Grant grant;
    uint64_t expires = now() + 30 * Second, firstBeat = 0;
    uint32_t pid = 0;
    uint64_t created = 0;
    FD heartbeat;
    void *client = nullptr;
    bool reveal = false, hide = false, drained = false;

    void stop(bool lost) {
        grant.paused |= lost;
        grant.closing = true;
        change.notify_all();
        notify(context);
    }
    static int authorize(void *opaque, int release) {
        auto &l = *static_cast<Listener *>(opaque);
        Guard guard(l.mutex);
        return l.grant.input(now(), release) && alive(l.pid, l.created);
    }
    // Independent of AppKit tracking loops, slow handshakes and RPCs.
    void watch() {
        Heartbeats beats;
        Guard guard(mutex);
        while (!drained) {
            auto t = now();
            if (!grant.closing && !grant.committed && t >= expires)
                stop(true);
            if (!grant.attached || grant.paused) {
                change.wait_for(guard, 100ms);
                continue;
            }
            if (!alive(pid, created) || (grant.beat && !grant.fresh(t)) ||
                (!grant.beat && t >= firstBeat)) {
                stop(true);
                continue;
            }
            pollfd p{heartbeat.value, POLLIN, 0};
            guard.unlock();
            int rc = poll(&p, 1, 80);
            guard.lock();
            if (drained)
                break;
            if (rc == 0 || (rc < 0 && errno == EINTR))
                continue;
            char bytes[128];
            ssize_t n = rc > 0 ? read(p.fd, bytes, sizeof(bytes)) : -1;
            if (n <= 0 || (p.revents & (POLLHUP | POLLERR | POLLNVAL))) {
                stop(true);
                continue;
            }
            if (!beats.consume(string_view(bytes, size_t(n)), grant, now()))
                stop(true);
            else
                change.notify_all();
        }
    }

    bool attach(const Request &r, FD &stream, FD &ime, Body &body) {
        if (!alive(r.pid, r.created) || !endpoint.lock(r.pid, r.created))
            return false;
        // The view ends at the closing JSON quote in this mutable buffer.
        body.text[r.token.data() - body.text.data() + r.token.size()] = 0;
        client = nd_open_attached(uint16_t(r.port), r.token.data(), notify, context);
        body.clear();
        if (!client)
            return false;
        nd_set_authorizer(client, authorize, this);
        if (r.ime)
            nd_set_ime(client, ime.take());
        pid = r.pid;
        created = r.created;
        heartbeat.reset(stream.take());
        grant.attach(r);
        firstBeat = now() + 3 * Second;
        expires = now() + 20 * Second;
        change.notify_all();
        notify(context);
        return true;
    }

    void handle(int fd) {
        audit_token_t peer{};
        if (!secureSocket(fd) || !endpoint.current() ||
            !authenticated(fd, endpoint.manager, peer, false))
            return;
        Request hello, r;
        Body intro, body;
        FD stream, ime;
        if (!receive(fd, intro.text, stream, false) || !Packet(intro.text).read(hello, true))
            return;
        hello.nonce = challenge();
        if (!respond(fd, hello.reply("Challenge")) ||
            !receive(fd, body.text, stream, hello.command == "Attach", &ime) ||
            !Packet(body.text).read(r, false) || r.ime != (ime.value >= 0))
            return;
        if (!hello.matches(r) || !endpoint.current() ||
            !authenticated(fd, endpoint.manager, peer, true)) {
            respond(fd, hello.reply("Rejected", "stale_session"));
            return;
        }
        Guard guard(mutex);
        const char *error = nullptr;
        if (grant.closing)
            error = "stale_session";
        else if (r.command == "Attach") {
            if (grant.attached)
                error = "stale_session";
            else if (!attach(r, stream, ime, body)) {
                error = "attach_failed";
                stop(true);
            }
            // Reply Preparing under the attach lock. The first frame
            // and heartbeat must never block Status or Revoke.
        } else if (!grant.same(r)) {
            error = "stale_session";
        } else if (!alive(pid, created) || (grant.beat && !grant.fresh(now()))) {
            stop(true);
            error = "stale_session";
        } else if (r.command == "Revoke" || r.command == "Detach") {
            stop(false);
            change.wait(guard, [&] { return drained; });
        } else if (r.command == "Commit") {
            const bool already = grant.committed;
            if (!grant.commit(r, now()))
                error = "stale_session";
            else if (!already) {
                reveal = true;
                notify(context);
            }
        } else if (r.command != "Status") {
            if (!grant.active(now()))
                error = "stale_session";
            else {
                hide = r.command == "Hide";
                reveal = !hide;
                notify(context);
            }
        }
        auto reply = r.reply(error ? "Rejected" : drained ? "Closed" : grant.state(now()),
                             error ? error : "");
        guard.unlock();
        respond(fd, reply);
    }

    void serve() {
        for (;;) {
            {
                Guard guard(mutex);
                if (grant.closing)
                    return;
            }
            pollfd p{endpoint.listener.value, POLLIN, 0};
            if (poll(&p, 1, 100) <= 0)
                continue;
            FD connection(accept(p.fd, nullptr, nullptr));
            if (connection.value >= 0)
                handle(connection.value);
        }
    }
    ~Listener() {
        {
            Guard guard(mutex);
            grant.closing = true;
            change.notify_all();
        }
        // No new attach can publish a client. AppKit has drained both queues.
        if (client)
            nd_close(client);
        {
            Guard guard(mutex);
            drained = true;
            change.notify_all();
        }
        if (monitor.joinable())
            monitor.join();
        heartbeat.reset();
        if (worker.joinable())
            worker.join();
    }
};
} // namespace
} // namespace nd

using nd::Listener;
extern "C" void *nd_listen(const char *id, const char *manifest, NDNotify callback, void *context,
                           const char **error) {
    if (!error || !id || !callback)
        return nullptr;
    try {
        auto listener = std::make_unique<Listener>();
        auto *l = listener.get();
        *error = l->endpoint.start(id, manifest ? manifest : "");
        if (*error)
            return nullptr;
        l->notify = callback;
        l->context = context;
        l->monitor = std::thread([l] { l->watch(); });
        l->worker = std::thread([l] { l->serve(); });
        return listener.release();
    } catch (...) {
        *error = "listener_unavailable";
        return nullptr;
    }
}
extern "C" NDListenerEvent nd_listener_event(void *ptr) {
    auto &l = *static_cast<Listener *>(ptr);
    std::lock_guard<std::mutex> guard(l.mutex);
    NDListenerEvent e{l.client, l.grant.committed && !l.grant.paused && l.grant.fresh(nd::now()), l.reveal, l.hide,
                      l.grant.closing, l.grant.paused};
    l.reveal = l.hide = false;
    return e;
}
extern "C" void nd_listener_frame(void *ptr, int ready) {
    auto &l = *static_cast<Listener *>(ptr);
    std::lock_guard<std::mutex> guard(l.mutex);
    l.grant.frame = ready != 0;
    l.change.notify_all();
}
extern "C" void nd_listener_stopping(void *ptr) {
    auto &l = *static_cast<Listener *>(ptr);
    std::lock_guard<std::mutex> guard(l.mutex);
    l.stop(false);
}
extern "C" void nd_listener_close(void *ptr) { delete static_cast<Listener *>(ptr); }
