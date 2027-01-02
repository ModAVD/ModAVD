#include "Bridge.h"
#include "FrameRules.h"
#include "LocalEndpoint.h"
#include "emulator_controller.grpc.pb.h"
#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cstring>
#include <fcntl.h>
#include <grpc/impl/channel_arg_names.h>
#include <grpcpp/grpcpp.h>
#include <mach-o/dyld.h>
#include <mach/mach.h>
#include <memory>
#include <mutex>
#include <string>
#include <sys/resource.h>
#include <sys/stat.h>
#include <thread>
#include <unistd.h>

namespace {
using namespace std::chrono;
struct Point {
    int x, y;
};

bool validFrame(uint32_t w, uint32_t h, size_t bytes) {
    return nd_decide(1, 1, -1, 0, 1, w, h, bytes) == ND_ACCEPT;
}

#ifdef ND_TESTING
// Read the same 24-bit frame number on both sides of the moving test chart.
struct Pixels {
    const unsigned char *base;
    int w, h;
    uint32_t pix(int x, int y) const {
        if (!base || x < 0 || x >= w || y < 0 || y >= h)
            return 0;
        auto p = base + 4 * (size_t(y) * w + x);
        return uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 | uint32_t(p[3]);
    }
    int stamp(int line) const {
        int stamp = 0;
        for (int i = 0; i < 24; ++i) {
            auto c = pix(w / 2 - 138 + i * 12, h / 2 + line);
            if (c == 0xffffffffu)
                stamp |= (1 << i);
            else if (c != 255)
                return -1;
        }
        return stamp;
    }
};

inline double cpuS() {
    struct rusage r{};
    if (getrusage(RUSAGE_SELF, &r))
        return -1;
    return r.ru_utime.tv_sec + r.ru_stime.tv_sec + (r.ru_utime.tv_usec + r.ru_stime.tv_usec) * 1e-6;
}

#endif

static void wipe(std::string &s) {
    volatile char *q = s.data();
    for (size_t i = 0; i < s.size(); i++)
        q[i] = 0;
    s.clear();
}
using std::string;
struct Cmd {
    int port, limit;
};
namespace ec = android::emulation::control;
using Empty = google::protobuf::Empty;
class Client final {
    std::unique_ptr<ec::EmulatorController::Stub> stub;
    string header;
    void setup(grpc::ClientContext &x, int secs) {
        x.set_deadline(std::chrono::system_clock::now() + seconds(secs));
        if (!header.empty())
            x.AddMetadata("authorization", header);
    }

  public:
    Client(Cmd const &c, string const &credential) {
        if (!credential.empty())
            header = "Bearer " + credential;
        grpc::ChannelArguments args;
        if (c.limit)
            args.SetMaxReceiveMessageSize(c.limit * 1048576);
        args.SetInt(GRPC_ARG_ENABLE_HTTP_PROXY, 0);
        args.SetInt(GRPC_ARG_ENABLE_RETRIES, 0);
        args.SetInt(GRPC_ARG_USE_LOCAL_SUBCHANNEL_POOL, 1);
        stub = ec::EmulatorController::NewStub(grpc::CreateCustomChannel(
            "127.0.0.1:" + std::to_string(c.port), grpc::InsecureChannelCredentials(), args));
    }
    ~Client() { wipe(header); }
    int status(bool &booted, bool pinned = false) {
        grpc::ClientContext x;
        setup(x, 4);
        Empty req;
        ec::EmulatorStatus resp;
        auto result = stub->getStatus(&x, req, &resp);
        // N11 reports the release followed by a parenthesized build ID.
        booted = result.ok() && resp.booted() &&
                 (!pinned || (resp.variant() == ec::EmulatorStatus::QEMU &&
                              (resp.version() == ND_ENGINE_VERSION " (" ND_ENGINE_VERSION "-" ND_ENGINE_BUILD ")" ||
                               resp.version() == ND_ENGINE_VERSION " (" ND_ENGINE_VERSION "-" ND_CUSTOM_BUILD ")")));
        return int(result.error_code());
    }
    int key(bool down, int k) {
        grpc::ClientContext x;
        setup(x, 4);
        ec::KeyboardEvent req;
        Empty resp;
        req.set_codetype(ec::KeyboardEvent::Evdev);
        req.set_keycode(k);
        req.set_eventtype(down ? ec::KeyboardEvent::keydown : ec::KeyboardEvent::keyup);
        return int(stub->sendKey(&x, req, &resp).error_code());
    }
    int touch(const NDContact *points, size_t count) {
        grpc::ClientContext x;
        setup(x, 4);
        ec::TouchEvent req;
        Empty resp;
        req.set_display(0);
        for (size_t i = 0; i < count; ++i) {
            auto *p = req.add_touches();
            p->set_identifier(points[i].id);
            p->set_x(points[i].x);
            p->set_y(points[i].y);
            p->set_pressure(points[i].pressure);
        }
        return int(stub->sendTouch(&x, req, &resp).error_code());
    }
    int rotate(int turns) {
        grpc::ClientContext x;
        setup(x, 4);
        ec::PhysicalModelValue req;
        Empty resp;
        req.set_target(ec::PhysicalModelValue::ROTATION);
        req.set_interpolation(ec::PhysicalModelValue::STEP);
        auto *value = req.mutable_value();
        value->add_data(0);
        value->add_data(0);
        value->add_data(turns == 3 ? -90.0f : 90.0f * turns);
        return int(stub->setPhysicalModel(&x, req, &resp).error_code());
    }

#ifdef ND_EXPERIMENTAL_CLIPBOARD
    grpc::Status pasteText(const string &text) {
        grpc::ClientContext x;
        setup(x, 2);
        ec::ClipData data;
        data.set_text(text);
        Empty out;
        auto res = stub->setClipboard(&x, data, &out);
        wipe(*data.mutable_text());
        return res;
    }
    int readText(const string &expected) {
        grpc::ClientContext x;
        setup(x, 2);
        ec::ClipData data;
        Empty in;
        auto s = stub->getClipboard(&x, in, &data);
        auto result = s.ok() ? (data.text() == expected ? 0 : 1) : 2;
        wipe(*data.mutable_text());
        return result;
    }
#endif
    int typeAscii(const string &text) {
        grpc::ClientContext x;
        setup(x, 2);
        ec::KeyboardEvent req;
        Empty resp;
        req.set_text(text);
        return (int)stub->sendKey(&x, req, &resp).error_code();
    }
    // Only negotiate downscaling when the primary panel is known. Some
    // builds disable multi-display, in which case request native pixels.
    Point panel() {
        grpc::ClientContext x;
        setup(x, 1);
        Empty req;
        ec::DisplayConfigurations config;
        if (stub->getDisplayConfigurations(&x, req, &config).ok()) {
            for (const auto &d : config.displays()) {
                if (!d.display() && ((d.width() == 1080 && d.height() == 2400) ||
                                     (d.width() == 2400 && d.height() == 1080)))
                    return {int(d.width()), int(d.height())};
            }
        }
        return {};
    }
    std::unique_ptr<grpc::ClientReader<ec::Image>> frames(grpc::ClientContext *ctx, Point panel) {
        ctx->AddMetadata("authorization", header);
        ec::ImageFormat req;
        req.set_format(ec::ImageFormat::RGBA8888);
        req.set_display(0);
        req.set_width(panel.x ? 1920 : 0);
        req.set_height(panel.y ? 1920 : 0);
        req.mutable_transport()->set_channel(ec::ImageTransport::TRANSPORT_CHANNEL_UNSPECIFIED);
        return stub->streamScreenshot(ctx, req);
    }
};
struct Frame {
    ec::Image image;
    uint64_t epoch = 0, geo = 0;
    uint32_t panelWidth = 0, panelHeight = 0;
#ifdef ND_TESTING
    int stamp = -1;
#endif
    bool active = false;
};
// Lifecycle operations drain both input and control queues. The stream reader
// publishes one replaceable frame under lock. The callback only signals a
// dispatch source and must never call back into the session synchronously.
struct Session {
    const int port;
    Client ctrl, display;
    NDNotify callback;
    void *cookie;
    std::mutex lock;
    NDStats stats{};
    std::unique_ptr<Frame> latest;
    std::unique_ptr<grpc::ClientContext> stream;
    std::thread thread;
    bool enabled = false;
    bool attached = false;
    nd::FD ime;
    NDAuthorize gate = nullptr;
    void *authority = nullptr;
    bool allowed(bool release = false) const {
        return !attached || (gate && gate(authority, release));
    }
    Point panel{};
    int w = 0, h = 0, rot = -1;
    Session(int port, const string &secret, NDNotify cb, void *cookie)
        : port(port), ctrl({port, 1}, secret), display({port, 12}, secret), callback(cb),
          cookie(cookie) {}
    bool safe(uint64_t epoch, uint64_t geometry = 0) {
        std::lock_guard<std::mutex> g(lock);
        return enabled && stats.state == 2 && stats.epoch == epoch &&
               (!geometry || geometry == stats.geometry);
    }
    bool acceptsTouch(const NDContact *points, size_t count, bool release, uint64_t epoch, uint64_t geometry) {
        std::lock_guard<std::mutex> g(lock);
        if (!enabled || stats.epoch != epoch)
            return false;
        // A release belongs to the old geometry, even after rotation or sleep.
        if (release)
            return true;
        if (stats.state != 2 || stats.geometry != geometry)
            return false;
        int naturalWidth = panel.x ? panel.x : (rot % 2 ? h : w);
        int naturalHeight = panel.y ? panel.y : (rot % 2 ? w : h);
        for (size_t i = 0; i < count; ++i) {
            if (points[i].x >= naturalWidth || points[i].y >= naturalHeight)
                return false;
        }
        return true;
    }
    void read(uint64_t epoch) {
        int64_t last = -1;
        auto reader = display.frames(stream.get(), panel);
        std::unique_ptr<Frame> f(new Frame);
        while (reader->Read(&f->image)) {
            auto &p = f->image;
            auto &fmt = p.format();
            uint32_t width = fmt.width(), height = fmt.height(), angle = fmt.rotation().rotation();
            auto &bytes = p.image();
            {
                std::unique_lock<std::mutex> g(lock);
                if (epoch != stats.epoch || !enabled)
                    break;
                ++stats.received;
                bool line =
                    fmt.display() == 0 && fmt.format() == ec::ImageFormat::RGBA8888 &&
                    fmt.transport().channel() == ec::ImageTransport::TRANSPORT_CHANNEL_UNSPECIFIED &&
                    angle <= 3;
                auto decision =
                    nd_decide(epoch, stats.epoch, last, p.seq(), line, width, height, bytes.size());
                if (decision == ND_INVALID || decision == ND_STALE) {
                    ++stats.invalid;
                    continue;
                }
                if (decision != ND_INACTIVE) {
                    if (decision == ND_OLD || decision == ND_DUPLICATE) {
                        ++stats.duplicates;
                        // Never display a repeated sequence. An independent subscription
                        // can confirm the panel when N11 sends a sensor-only notification.
                        if (int64_t(p.seq()) == last && stats.state == 2 &&
                            (int(angle) != rot || int(width) != w || int(height) != h)) {
                            stats.hint = 1;
                            g.unlock();
                            callback(cookie);
                        }
                        continue;
                    }
                    f->panelWidth = angle % 2 ? panel.y : panel.x;
                    f->panelHeight = angle % 2 ? panel.x : panel.y;
                    if (panel.x && !nd_matches_panel(width, height, f->panelWidth, f->panelHeight)) {
                        ++stats.invalid;
                        continue;
                    }
                    stats.latest_seq = p.seq();
                    stats.latest_rot = angle;
                    stats.hint = 0;
                    if (last < 0)
                        stats.first_seq = p.seq();
                    else
                        stats.gaps += int64_t(p.seq()) - last - 1;
                    last = p.seq();
                    ++stats.valid;
                    if (int(width) != w || int(height) != h || int(angle) != rot) {
                        ++stats.geometry;
                        w = int(width);
                        h = int(height);
                        rot = int(angle);
                    }
                    f->active = true;

#ifdef ND_TESTING
                    Pixels pix{reinterpret_cast<const unsigned char *>(bytes.data()), w, h};
                    int a = pix.stamp(-130), b = pix.stamp(130);
                    f->stamp = a >= 0 && a == b ? a : -1;
#endif
                    stats.state = 2;
                } else {
                    f->active = false;
                    stats.state = 3;
                    stats.hint = 0;
                    w = h = 0;
                    rot = -1;
                }
                f->epoch = epoch;
                f->geo = stats.geometry;
                if (latest)
                    ++stats.superseded;
                f.swap(latest);
            }
            callback(cookie);
            if (!f)
                f.reset(new Frame);
        }
        auto res = reader->Finish();
        {
            std::lock_guard<std::mutex> g(lock);
            if (stats.epoch == epoch && enabled) {
                enabled = false;
                stats.state = 4;
                stats.reason = int(res.error_code());
                latest.reset();
            }
        }
        callback(cookie);
    }
    bool verify_orientation(uint64_t epoch, uint64_t geometry) {
        if (!safe(epoch, geometry))
            return false;
        {
            std::lock_guard<std::mutex> g(lock);
            if (!stats.hint)
                return false;
            stats.hint = 0;
        }
        grpc::ClientContext ctx;
        ctx.set_deadline(std::chrono::system_clock::now() + milliseconds(800));
        auto check = display.frames(&ctx, panel);
        ec::Image image;
        bool ok = check->Read(&image);
        ctx.TryCancel();
        check->Finish();
        if (!ok)
            return false;
        auto &f = image.format();
        if (f.display() != 0 || f.format() != ec::ImageFormat::RGBA8888 ||
            f.transport().channel() != ec::ImageTransport::TRANSPORT_CHANNEL_UNSPECIFIED ||
            unsigned(f.rotation().rotation()) > 3 ||
            !validFrame(f.width(), f.height(), image.image().size()))
            return false;
        std::lock_guard<std::mutex> g(lock);
        return enabled && stats.state == 2 && stats.epoch == epoch && stats.geometry == geometry &&
               (int(f.rotation().rotation()) != rot || int(f.width()) != w || int(f.height()) != h);
    }
    void stop() {
        {
            std::lock_guard<std::mutex> g(lock);
            enabled = false;
            stats.state = 0;
            latest.reset();
        }
        if (stream)
            stream->TryCancel();
        if (thread.joinable())
            thread.join();
        stream.reset();
    }
    int start() {
        stop();
        bool booted = false;
        int rc = ctrl.status(booted, attached);
        if (rc || !booted) {
            std::lock_guard<std::mutex> g(lock);
            stats.state = 4;
            stats.reason = rc ? rc : 50;
            return int(stats.reason);
        }
        int denied = 0;
        for (const auto &s : {string{}, string{"invalid-local-check"}}) {
            Client neg({port, 1}, s);
            bool no = false;
            if (neg.status(no) == 16 && !no)
                denied++;
        }
        if (denied != 2) {
            std::lock_guard<std::mutex> g(lock);
            stats.state = 4;
            stats.reason = 51;
            return 51;
        }
        panel = ctrl.panel();
        stream = std::make_unique<grpc::ClientContext>();
        uint64_t epoch = 0;
        {
            std::lock_guard<std::mutex> g(lock);
            epoch = stats.epoch + 1;
            stats = {};
            stats.epoch = epoch;
            stats.state = 1;
            stats.booted = 1;
            stats.auth_refused = denied;
            w = h = 0;
            rot = -1;
            enabled = true;
        }
        thread = std::thread([this, epoch] { read(epoch); });
        return 0;
    }
    ~Session() { stop(); }
};
static bool lineFrom(int fd, std::string &s, size_t max) {
    char c;
    s.reserve(max);
    for (;;) {
        ssize_t n = ::read(fd, &c, 1);
        if (n < 0 && errno == EINTR)
            continue;
        if (n != 1)
            return false;
        if (c == '\n')
            return !s.empty();
        if (s.size() == max || c < '!' || c > '~')
            return false;
        s.push_back(c);
    }
}
} // namespace

extern "C" void *nd_open(int fd, NDNotify fn, void *opaque) {
    struct stat mode{};
    int flags = fcntl(fd, F_GETFD);
    if (!fn || fd < 0 || fstat(fd, &mode) != 0 || !S_ISFIFO(mode.st_mode) || flags < 0 ||
        fcntl(fd, F_SETFD, flags | FD_CLOEXEC) < 0)
        return nullptr;
    std::string port, auth;
    Session *s = nullptr;
    if (lineFrom(fd, port, 5) && (port == "21002" || port == "21102") && lineFrom(fd, auth, 8192)) {
        try {
            s = new Session(std::stoi(port), auth, fn, opaque);
        } catch (...) {
        }
    }
    wipe(auth);
    return s;
}
extern "C" void *nd_open_attached(uint16_t port, const char *credential, NDNotify fn, void *opaque) {
    if (port < 1024 || !fn || !credential || !*credential)
        return nullptr;
    size_t length = strnlen(credential, nd::MaxToken + 1);
    if (length > nd::MaxToken || !nd::wireText({credential, length}))
        return nullptr;
    std::string auth;
    Session *s = nullptr;
    try {
        auth.assign(credential, length);
        s = new Session(port, auth, fn, opaque);
        s->attached = true;
    } catch (...) {
    }
    wipe(auth);
    return s;
}
extern "C" void nd_set_authorizer(void *c, NDAuthorize gate, void *authority) {
    auto &s = *(Session *)c;
    s.authority = authority;
    s.gate = gate;
}
extern "C" void nd_set_ime(void *c, int fd) { ((Session *)c)->ime.reset(fd); }
extern "C" int nd_start(void *c) { return c ? ((Session *)c)->start() : -1; }
extern "C" int nd_verify_orientation(void *c, uint64_t epoch, uint64_t geometry) {
    return c && ((Session *)c)->verify_orientation(epoch, geometry) ? 1 : 0;
}
extern "C" void nd_stop(void *c) {
    if (c)
        ((Session *)c)->stop();
}
extern "C" void nd_close(void *c) { delete (Session *)c; }
extern "C" int nd_take(void *c, NDFrame *dst) {
    if (!c || !dst)
        return 0;
    Session &s = *(Session *)c;
    std::unique_ptr<Frame> f;
    {
        std::lock_guard<std::mutex> g(s.lock);
        f.swap(s.latest);
    }
    if (!f)
        return 0;
    auto &p = f->image;
    auto &a = p.format();
    *dst = {f.get(),
            reinterpret_cast<const uint8_t *>(p.image().data()),
            a.width(),
            a.height(),
            (uint32_t)a.rotation().rotation(),
            p.seq(),
            f->epoch,
            f->geo,
            f->panelWidth,
            f->panelHeight,
            f->active ? 1 : 0,
#ifdef ND_TESTING
            f->stamp,
#endif
    };
    f.release();
    return 1;
}
extern "C" void nd_release(NDFrame *f) {
    if (f) {
        delete (Frame *)f->owned;
        *f = {};
    }
}
extern "C" NDStats nd_stats(void *c) {
    if (!c)
        return {};
    auto &s = *(Session *)c;
    std::lock_guard<std::mutex> g(s.lock);
    return s.stats;
}
extern "C" int nd_touch(void *c, int32_t x, int32_t y, int32_t pressure, uint64_t epoch,
                        uint64_t geo) {
    const NDContact single{0, x, y, pressure};
    return nd_contacts(c, &single, 1, epoch, geo);
}
extern "C" int nd_contacts(void *c, const NDContact *points, size_t count, uint64_t epoch,
                           uint64_t geo) {
    if (!c || !points || !count || count > 10)
        return -1;
    bool release = true;
    unsigned used = 0;
    for (size_t i = 0; i < count; ++i) {
        const auto &p = points[i];
        if (p.id < 0 || p.id >= 10 || (used & (1u << p.id)) ||
            p.x < 0 || p.x >= 2400 || p.y < 0 || p.y >= 2400 ||
            p.pressure < 0 || p.pressure > 1024)
            return -1;
        used |= 1u << p.id;
        release &= p.pressure == 0;
    }
    auto &s = *(Session *)c;
    if (!s.acceptsTouch(points, count, release, epoch, geo) || !s.allowed(release))
        return -2;
    return s.ctrl.touch(points, count);
}
extern "C" int nd_rotate(void *c, int32_t turns, uint64_t epoch, uint64_t geo) {
    if (!c || turns < 0 || turns > 3 || !geo)
        return -1;
    auto &s = *(Session *)c;
    if (!s.safe(epoch, geo) || !s.allowed())
        return -2;
    return s.ctrl.rotate(turns);
}
extern "C" int nd_key(void *c, int32_t code, int32_t down, uint64_t epoch) {
    if (!c || code < 1 || code > 256)
        return -1;
    auto &s = *(Session *)c;
    {
        std::lock_guard<std::mutex> g(s.lock);
        if (!s.enabled || epoch != s.stats.epoch || (down && s.stats.state != 2))
            return -2;
    }
    return s.allowed(!down) ? s.ctrl.key(down != 0, code) : -2;
}
extern "C" int nd_commit(void *c, const char *utf8, uint64_t epoch) {
    if (!c || !utf8 || !*utf8 || strlen(utf8) > 1024)
        return -1;
    auto &s = *(Session *)c;
    if (!s.safe(epoch) || !s.allowed())
        return -2;
    string text(utf8);
    if (std::all_of(text.begin(), text.end(), [](unsigned char x) { return x >= 32 && x <= 126; })) {
        int rc = s.ctrl.typeAscii(text);
        wipe(text);
        return rc;
    }
    if (s.attached && s.ime.value >= 0) {
        int rc = s.safe(epoch) && s.allowed() ? nd::commitText(s.ime, text) : -2;
        wipe(text);
        return rc;
    }
#ifndef ND_EXPERIMENTAL_CLIPBOARD
    wipe(text);
    return 76;
#else
    if (std::any_of(text.begin(), text.end(), [](unsigned char c) { return c < 32 || c == 127; })) {
        wipe(text);
        return 76;
    }
    // The clipboard experiment is exclusively for the old lab harness.
    if (s.attached) {
        wipe(text);
        return 76;
    }
    // Refuse a visibly nonempty guest clipboard. Never access the host pasteboard.
    if (s.ctrl.readText("") != 0) {
        wipe(text);
        return 71;
    }
    if (!s.ctrl.pasteText(text).ok()) {
        wipe(text);
        return 72;
    }
    // N11 accepts a guest write but neither a second connection nor its event
    // stream echoes the write. This fallback is confined to the private AVD.
    std::this_thread::sleep_for(milliseconds(185));
    int rc = 73;
    auto compatible = [&] { return s.ctrl.readText(text) == 0 || s.ctrl.readText("") == 0; };
    if (s.safe(epoch) && compatible()) {
        int a = s.ctrl.key(true, 29), b = s.ctrl.key(true, 47);
        std::this_thread::sleep_for(milliseconds(36));
        int d = s.ctrl.key(false, 47), e = s.ctrl.key(false, 29);
        rc = a || b || d || e ? 74 : 0;
        std::this_thread::sleep_for(milliseconds(320));
    }
    if (compatible() && !s.ctrl.pasteText("").ok())
        rc = 75;
    wipe(text);
    return rc;
#endif
}
#ifdef ND_TESTING
extern "C" NDResources nd_resources() {
    task_vm_info_data_t vm{};
    mach_msg_type_number_t count = TASK_VM_INFO_COUNT;
    if (task_info(mach_task_self(), TASK_VM_INFO, reinterpret_cast<task_info_t>(&vm), &count) !=
        KERN_SUCCESS)
        vm = {};
    uint32_t brew = 0;
    for (uint32_t i = 0; i < _dyld_image_count(); i++) {
        auto path = _dyld_get_image_name(i);
        if (path && (strstr(path, "/opt/homebrew/") || strstr(path, "/usr/local/Cellar/") ||
                     strstr(path, "/usr/local/opt/")))
            ++brew;
    }
    return {cpuS(), vm.resident_size, vm.phys_footprint, brew};
}
#endif
