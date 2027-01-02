#pragma once
#include <algorithm>
#include <array>
#include <charconv>
#include <cstdint>
#include <string>
#include <string_view>

// v1 has a small flat ASCII vocabulary. Parse directly in the bounded,
// erasable receive buffer, without putting credentials in a JSON object.
namespace nd {
using std::string;
using std::string_view;
constexpr size_t MaxPacket = 65536;
constexpr size_t MaxToken = 8192;
constexpr uint64_t Second = 1000000000;

inline bool wireText(string_view value) {
    return !value.empty() && std::all_of(value.begin(), value.end(), [](unsigned char c) {
        return c >= '!' && c <= '~' && c != '"' && c != '\\';
    });
}
inline bool hex(string_view value, size_t size) {
    return value.size() == size && value.find_first_not_of("0123456789abcdef") == string_view::npos;
}
inline bool uuid(string_view s) {
    if (s.size() != 36)
        return false;
    for (size_t i = 0; i < s.size(); ++i) {
        bool dash = i == 8 || i == 13 || i == 18 || i == 23;
        if (dash ? s[i] != '-' : !hex(s.substr(i, 1), 1))
            return false;
    }
    return true;
}
inline bool addressFits(string_view path) {
    return !path.empty() && path.size() < 103 && path.find('\0') == string_view::npos;
}
struct Target {
    string session, launch, boot;
    bool operator==(const Target &t) const {
        return session == t.session && launch == t.launch && boot == t.boot;
    }
};
struct Request {
    Target target;
    string command, request, clientNonce, nonce;
    string_view token;
    bool ime = false;
    uint32_t port = 0, pid = 0;
    uint64_t created = 0;
    bool matches(const Request &r) const {
        return target == r.target && request == r.request && command == r.command &&
               clientNonce == r.clientNonce && nonce == r.nonce;
    }
    string reply(string_view state, string_view error = {}) const {
        // Every interpolated field has passed the restricted alphabet check.
        string s = "{\"window_protocol\":1,\"window_session_id\":\"" + target.session +
                   "\",\"launch_id\":\"" + target.launch + "\",\"boot_id\":\"" + target.boot +
                   "\",\"request_id\":\"" + request + "\",\"command\":\"" + command +
                   "\",\"client_nonce\":\"" + clientNonce + "\",\"nonce\":\"" + nonce +
                   "\",\"state\":\"" + string(state) + "\"";
        if (!error.empty())
            s += ",\"error\":\"" + string(error) + "\"";
        return s + "}";
    }
};

class Packet {
    string_view rest;
    struct Field {
        string_view key, value;
        bool number;
    };
    std::array<Field, 13> fields{};
    size_t count = 0;

    bool take(char c) {
        auto n = rest.find_first_not_of(" \t\r\n");
        if (n == string_view::npos || rest[n] != c)
            return false;
        rest.remove_prefix(n + 1);
        return true;
    }
    bool quoted(string_view &out) {
        if (!take('"'))
            return false;
        auto n = rest.find('"');
        if (n == string_view::npos)
            return false;
        out = rest.substr(0, n);
        rest.remove_prefix(n + 1);
        return wireText(out);
    }
    bool parse() {
        if (!take('{'))
            return false;
        do {
            if (count == fields.size())
                return false;
            auto &f = fields[count];
            if (!quoted(f.key) || !take(':'))
                return false;
            for (size_t i = 0; i < count; ++i)
                if (fields[i].key == f.key)
                    return false;
            auto before = rest;
            if (!quoted(f.value)) {
                if (rest.size() != before.size())
                    return false;
                auto start = rest.find_first_not_of(" \t\r\n");
                if (start == string_view::npos)
                    return false;
                rest.remove_prefix(start);
                size_t n = rest.find_first_not_of("0123456789");
                if (!n || n > 20 || rest.front() == '0')
                    return false;
                f.value = rest.substr(0, n);
                f.number = true;
                rest.remove_prefix(n);
            }
            ++count;
        } while (take(','));
        return take('}') && rest.find_first_not_of(" \t\r\n") == string_view::npos;
    }
    string_view get(string_view name, bool number = false) const {
        for (size_t i = 0; i < count; ++i)
            if (fields[i].key == name && fields[i].number == number)
                return fields[i].value;
        return {};
    }
    template <typename T> bool number(string_view key, T &out) const {
        auto s = get(key, true);
        return !s.empty() && std::from_chars(s.data(), s.data() + s.size(), out).ec == std::errc{};
    }

  public:
    explicit Packet(string_view text) : rest(text) {}
    bool read(Request &r, bool hello) {
        if (rest.size() > MaxPacket || !parse() || get("window_protocol", true) != "1")
            return false;
        auto cmd = get("command");
        if (cmd != "Attach" && cmd != "Commit" && cmd != "Status" && cmd != "Activate" &&
            cmd != "Reveal" && cmd != "Hide" && cmd != "Revoke" && cmd != "Detach")
            return false;
        auto launch = get("launch_id");
        if (launch.empty() || launch.size() > 64 ||
            launch.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-") !=
                string_view::npos ||
            !hex(get("window_session_id"), 32) || !uuid(get("boot_id")) ||
            !hex(get("request_id"), 32) || !hex(get("client_nonce"), 32))
            return false;
        r.target = {string(get("window_session_id")), string(launch), string(get("boot_id"))};
        r.command = cmd;
        r.request = get("request_id");
        r.clientNonce = get("client_nonce");
        if (hello)
            return count == 7;
        r.nonce = get("nonce");
        if (!hex(r.nonce, 32))
            return false;
        if (cmd != "Attach")
            return count == 8;
        r.token = get("grpc_token");
        r.ime = get("ime_stream") == "commit-v1";
        return count == (r.ime ? 13 : 12) && !r.token.empty() && r.token.size() <= MaxToken &&
               number("grpc_port", r.port) && r.port >= 1024 && r.port <= 65535 &&
               number("qemu_pid", r.pid) && r.pid <= INT32_MAX && number("qemu_created", r.created);
    }
};

// The wire-visible phase is independent of the lifetime of any control FD.
struct Grant {
    Target target;
    string request;
    bool attached = false, frame = false, committed = false, paused = false, closing = false;
    uint64_t beat = 0;
    bool same(const Request &r) const { return attached && target == r.target; }
    bool attach(const Request &r) {
        if (attached || closing || r.command != "Attach")
            return false;
        target = r.target;
        request = r.request;
        return attached = true;
    }
    bool fresh(uint64_t now) const { return beat && now >= beat && now - beat < 3 * Second; }
    bool heartbeat(string_view id, uint64_t now) {
        if (!attached || paused || id != target.boot || (beat && !fresh(now))) {
            paused = true;
            return false;
        }
        beat = now;
        return true;
    }
    bool ready(uint64_t now) const { return !paused && !closing && frame && fresh(now); }
    // A frame reset gates new input, not the committed session's identity.
    bool active(uint64_t now) const { return committed && !paused && !closing && fresh(now); }
    bool commit(const Request &r, uint64_t now) {
        if (r.command != "Commit" || !same(r) || r.request != request)
            return false;
        if (!committed)
            committed = ready(now);
        return active(now);
    }
    bool input(uint64_t now, bool release) const {
        return committed && !paused && fresh(now) && (release || (frame && !closing));
    }
    const char *state(uint64_t now) const {
        if (closing)
            return "Closing";
        if (paused || (beat && !fresh(now)))
            return "Paused";
        if (active(now))
            return "Active";
        return ready(now) ? "Ready" : "Preparing";
    }
};
// Private ADB shell v2 stdout, copied through a one-way local stream.
// A frame may be split over reads and a line may span several frames.
// Never interpret diagnostics, exit packets or partial lines as liveness.
class Heartbeats {
    std::array<unsigned char, 5> header{};
    size_t used = 0, left = 0;
    string line;

  public:
    bool consume(string_view bytes, Grant &grant, uint64_t now) {
        for (unsigned char c : bytes) {
            if (!left) {
                header[used++] = c;
                if (used != header.size())
                    continue;
                used = 0;
                if (header[0] != 1 || !header[1] || header[1] > 37 - line.size() ||
                    header[2] || header[3] || header[4])
                    return false;
                left = header[1];
                continue;
            }
            --left;
            if (c == '\n') {
                if (left || !grant.heartbeat(line, now))
                    return false;
                line.clear();
            } else if (line.size() < grant.target.boot.size() && c == grant.target.boot[line.size()]) {
                line.push_back(char(c));
            } else {
                return false;
            }
        }
        return true;
    }
};
} // namespace nd
