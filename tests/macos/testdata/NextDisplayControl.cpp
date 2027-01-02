#include "LocalEndpoint.h"
#include <arpa/inet.h>
#include <cassert>
#include <fcntl.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>

using namespace nd;

static void protocol() {
    auto before = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
    auto sample = now();
    assert(before <= sample && sample <= clock_gettime_nsec_np(CLOCK_UPTIME_RAW));
    assert(wireText("synthetic-+/.="));
    for (const char *bad : {"", "a b", "a\"b", "a\\b", "a\nb", "a\x7f"})
        assert(!wireText(bad));
    assert(addressFits(string(102, 'x')));
    assert(!addressFits(string(103, 'x')));
    assert(!addressFits(string(104, 'x')));
    assert(addressFits(string(98, 'x') + " 中"));
    assert(!addressFits(string(99, 'x') + " 中"));
    assert(!addressFits(string("a\0b", 3)));
    string intro = R"({"window_protocol":1,"command":"Attach","window_session_id":"11111111111111111111111111111111","launch_id":"launch","boot_id":"abcdabcd-abcd-abcd-abcd-abcdabcdabcd","request_id":"22222222222222222222222222222222","client_nonce":"33333333333333333333333333333333")";
    string attach = intro + R"(,"nonce":"44444444444444444444444444444444","grpc_port":65535,"grpc_token":"synthetic","qemu_pid":2,"qemu_created":123})";
    Request h, r;
    assert(Packet(intro + "}").read(h, true));
    assert(Packet(attach).read(r, false) && !r.ime);
    Request commits;
    auto extended = attach.substr(0, attach.size() - 1) + R"(,"ime_stream":"commit-v1"})";
    assert(Packet(extended).read(commits, false) && commits.ime);
    for (const auto *bad : {R"(,"ime_stream":"rw"})", R"(,"ime_stream":1})", R"(,"extra":"commit-v1"})"})
        assert(!Packet(attach.substr(0, attach.size() - 1) + bad).read(commits, false));
    for (int port : {0, 1, 1023, 1024, 65535, 65536}) {
        auto withPort = attach;
        withPort.replace(withPort.find("65535"), 5, std::to_string(port));
        Request offer;
        assert(Packet(withPort).read(offer, false) == (port >= 1024 && port <= 65535));
    }
    auto wrongVersion = attach;
    wrongVersion.replace(wrongVersion.find(":1,"), 3, ":2,");
    Request invalid;
    assert(!Packet(wrongVersion).read(invalid, false));
    assert(!Packet(intro + ",\"launch_id\":\"b\"}").read(h, true));
    assert(!Packet(intro + ",\"nonce\":\"x\"}").read(h, true));
    assert(!Packet(string(MaxPacket, ' ') + attach).read(h, false));
    assert(!r.matches(h));
    h.nonce = r.nonce;
    assert(r.matches(h));
    h.command = "Revoke";
    assert(!r.matches(h));
    assert(r.reply("Active").find("synthetic") == string::npos);

    Grant g;
    assert(!g.input(1, true) && !g.commit(r, 1));
    assert(g.attach(r) && !g.attach(r));
    r.command = "Commit";
    assert(!g.commit(r, 1));
    g.frame = true;
    assert(!g.commit(r, 1));
    // The first line spans an incomplete header and two stdout frames.
    Heartbeats beats;
    const string header("\x01\x24\0\0\0", 5);
    assert(beats.consume(header.substr(0, 2), g, 1));
    assert(beats.consume(header.substr(2) + r.target.boot, g, 1));
    assert(!g.ready(1));
    assert(beats.consume(string("\x01\x01\0\0\0\n", 6), g, 2));
    for (unsigned char id : {0, 2, 3, 4, 255}) {
        Heartbeats bad;
        auto badHeader = header;
        badHeader[0] = id;
        assert(!bad.consume(badHeader, g, 2));
    }
    for (unsigned char len : {0, 38, 255}) {
        Heartbeats bad;
        auto badHeader = header;
        badHeader[1] = len;
        assert(!bad.consume(badHeader, g, 2));
    }
    assert(string(g.state(3)) == "Ready" && !g.input(3, true));
    auto stale = r;
    stale.target.session[0] = 'a';
    assert(!g.commit(stale, 3) && !g.same(stale));
    stale = r;
    stale.request[0] = 'b';
    assert(!g.commit(stale, 3));
    assert(g.commit(r, 3) && g.commit(r, 4));
    assert(string(g.state(4)) == "Active" && g.input(4, false));
    // Reconnecting the video stream pauses input without losing the grant.
    g.frame = false;
    assert(string(g.state(4)) == "Active" && !g.input(4, false) && g.input(4, true));
    assert(g.commit(r, 4) && !g.commit(stale, 4));
    g.frame = true;
    assert(g.input(3 * Second + 1, false) && !g.input(3 * Second + 2, true));
    Grant lost = g;
    assert(!lost.heartbeat(r.target.boot, 3 * Second + 2));
    assert(!lost.input(3 * Second + 3, true));
    g.closing = true;
    assert(g.input(5, true) && !g.input(5, false));
    assert(!g.heartbeat("changed", 6) && !g.input(6, true));
}

static void rights(size_t count, bool readonly, bool attach, bool accepted, bool ime = false) {
    int pair[2];
    assert(!socketpair(AF_UNIX, SOCK_STREAM, 0, pair));
    FD out(pair[0]), in(pair[1]);
    assert(!socketpair(AF_UNIX, SOCK_STREAM, 0, pair));
    FD source(pair[0]), other(pair[1]);
    assert(!socketpair(AF_UNIX, SOCK_STREAM, 0, pair));
    FD textSource(pair[0]), receiver(pair[1]);
    if (readonly)
        assert(!shutdown(source.value, SHUT_WR));
    char payload[] = "\0\0\0\2{}";
    iovec io{payload, sizeof(payload) - 1};
    msghdr msg{};
    msg.msg_iov = &io;
    msg.msg_iovlen = 1;
    alignas(cmsghdr) char aux[CMSG_SPACE(2 * sizeof(int))]{};
    if (count) {
        msg.msg_control = aux;
        msg.msg_controllen = CMSG_SPACE(count * sizeof(int));
        auto *h = CMSG_FIRSTHDR(&msg);
        h->cmsg_level = SOL_SOCKET;
        h->cmsg_type = SCM_RIGHTS;
        h->cmsg_len = CMSG_LEN(count * sizeof(int));
        for (size_t i = 0; i < count; ++i)
            memcpy(CMSG_DATA(h) + i * sizeof(int), i && ime ? &textSource.value : &source.value, sizeof(int));
    }
    assert(sendmsg(out.value, &msg, 0) == 6);
    string text;
    FD stream, input;
    assert(receive(in.value, text, stream, attach, ime ? &input : nullptr) == accepted);
    if (!accepted)
        return;
    assert(text == "{}" && (fcntl(stream.value, F_GETFD) & FD_CLOEXEC));
    if (ime) {
        assert((fcntl(input.value, F_GETFD) & FD_CLOEXEC) != 0);
        for (unsigned char code : {0, 1, 2, 3}) {
            assert(write(receiver.value, &code, 1) == 1);
            assert(commitText(input, "中文") == (code == 0 ? 0 : code == 1 ? 77 : code == 2 ? 76 : 78));
            unsigned char raw[10];
            assert(read(receiver.value, raw, sizeof(raw)) == 10);
            assert(!memcmp(raw, "\0\0\0\6中文", sizeof(raw)));
        }
        assert(input.value < 0 && commitText(input, "x") == 76);
    }
    int flag = 0;
    socklen_t size = sizeof(flag);
    assert(!getsockopt(stream.value, SOL_SOCKET, SO_NOSIGPIPE, &flag, &size) && flag);
    assert(send(stream.value, "x", 1, 0) < 0 && errno == EPIPE);
    assert(send(other.value, "x", 1, 0) == 1 && read(stream.value, payload, 1) == 1);
}

// Pin the signed test executable to the display role. Refuse a caller
// presenting this same code in the other role, even under the same UID.
static string ownHash() {
    SecCodeRef self;
    SecStaticCodeRef binary;
    CFDictionaryRef info;
    assert(!SecCodeCopySelf(0, &self) && !SecCodeCopyStaticCode(self, 0, &binary));
    assert(!SecCodeCopySigningInformation(binary, 0, &info));
    auto hash = (CFDataRef)CFDictionaryGetValue(info, kSecCodeInfoUnique);
    assert(hash && CFDataGetLength(hash) == 20);
    string result;
    auto bytes = CFDataGetBytePtr(hash);
    for (int i = 0; i < 20; ++i) {
        char b[3];
        snprintf(b, sizeof(b), "%02x", bytes[i]);
        result += b;
    }
    CFRelease(info);
    CFRelease(binary);
    CFRelease(self);
    return result;
}

static void endpoint() {
    char raw[PATH_MAX], root[PATH_MAX], key[17];
    assert(confstr(_CS_DARWIN_USER_TEMP_DIR, raw, sizeof(raw)) && realpath(raw, root));
    snprintf(key, sizeof(key), "%08x%08x", arc4random(), arc4random());
    auto pin = string(root) + "/mv.peer." + key;
    auto path = string(root) + "/mv." + key;
    auto self = ownHash();
    auto pins = string(40, '0') + "\n" + self + "\n";
    FD file(open(pin.c_str(), O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600));
    assert(file.value >= 0 && write(file.value, pins.data(), pins.size()) == 82);
    assert(!symlink(root, path.c_str()));
    {
        Endpoint bad;
        assert(bad.start(key, key));
    }
    struct stat st{};
    assert(!lstat(path.c_str(), &st) && S_ISLNK(st.st_mode));
    assert(!unlink(path.c_str()));
    {
        Endpoint server;
        assert(!server.start(key, key));
        assert(server.current());
        FD dir(open(path.c_str(), O_RDONLY | O_DIRECTORY));
        assert(dir.value >= 0 && flock(dir.value, LOCK_EX | LOCK_NB) && errno == EWOULDBLOCK);
        {
            Endpoint busy;
            assert(busy.start(key, key));
            assert(server.lock(getpid(), 1));
            assert(!busy.lock(getpid(), 1));
        }
        assert(server.current());
        sockaddr_un addr{};
        addr.sun_family = AF_UNIX;
        addr.sun_len = sizeof(addr);
        strcpy(addr.sun_path, (path + "/w").c_str());
        FD controller(socket(AF_UNIX, SOCK_STREAM, 0));
        assert(!connect(controller.value, (sockaddr *)&addr, sizeof(addr)));
        FD connection(accept(server.listener.value, nullptr, nullptr));
        audit_token_t identity{};
        assert(!authenticated(connection.value, server.manager, identity, false));
        SecRequirementRef expected;
        auto expression = "cdhash H\"" + self + "\"";
        auto cf = CFStringCreateWithCString(nullptr, expression.c_str(), kCFStringEncodingASCII);
        assert(!SecRequirementCreateWithString(cf, 0, &expected));
        assert(authenticated(connection.value, expected, identity, false));
        assert(authenticated(controller.value, expected, identity, true));
        identity = {};
        assert(!authenticated(connection.value, expected, identity, true));
        CFRelease(cf);
        CFRelease(expected);
        assert(!unlink((path + "/w").c_str()));
        assert(!symlink(pin.c_str(), (path + "/w").c_str()));
        assert(!server.current());
    }
    assert(!lstat((path + "/w").c_str(), &st) && S_ISLNK(st.st_mode));
    assert(!unlink((path + "/w").c_str()) && !rmdir(path.c_str()));
    // A restrictive umask lets open and fstat succeed but fails the
    // directory mode check. The rejected inode must not be unlinked.
    const char *error;
    {
        Endpoint rejected;
        auto previous = umask(0277);
        error = rejected.start(key, key);
        umask(previous);
    }
    assert(!unlink(pin.c_str()));
    assert(error && string_view(error) == "unsafe_rendezvous");
    assert(!lstat(path.c_str(), &st) && S_ISDIR(st.st_mode) && (st.st_mode & 0777) == 0500);
    assert(!rmdir(path.c_str()));
}
int main() {
    umask(0077);
    protocol();
    rights(1, true, true, true);
    rights(1, false, true, false);
    rights(0, true, true, false);
    rights(2, true, true, false);
    rights(2, true, true, true, true);
    rights(2, false, true, false, true);
    rights(1, true, false, false);
    endpoint();
}
