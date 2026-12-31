#include "LocalEndpoint.h"
#include <bsm/libbsm.h>
#include <fcntl.h>
#include <libproc.h>
#include <mach/mach.h>
#include <sys/file.h>
#include <sys/proc.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>

namespace nd {
// The guest cannot send heartbeats while its host sleeps. Measure all
// listener deadlines against awake time, including the input lease.
uint64_t now() { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }

bool alive(uint32_t pid, uint64_t created) {
    proc_bsdinfo info{};
    return pid && created &&
           proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, &info, sizeof(info)) == sizeof(info) &&
           info.pbi_uid == geteuid() && info.pbi_status != SZOMB &&
           info.pbi_start_tvsec * 1000000ULL + info.pbi_start_tvusec == created;
}

static bool owned(const struct stat &st, mode_t mode) {
    return st.st_uid == geteuid() && (st.st_mode & (S_IFMT | 07777)) == mode;
}
static bool same(int parent, const char *name, const struct stat &before) {
    struct stat after{};
    return before.st_ino && fstatat(parent, name, &after, AT_SYMLINK_NOFOLLOW) == 0 &&
           before.st_ino == after.st_ino && before.st_dev == after.st_dev &&
           before.st_uid == after.st_uid && before.st_mode == after.st_mode &&
           (S_ISDIR(before.st_mode) || before.st_nlink == after.st_nlink);
}

template <class T> struct Ref {
    T value = nullptr;
    ~Ref() {
        if (value)
            CFRelease(value);
    }
};
static bool requirement(const string &text, SecRequirementRef *out) {
    Ref<CFStringRef> expr{CFStringCreateWithCString(nullptr, text.c_str(), kCFStringEncodingASCII)};
    return expr.value && SecRequirementCreateWithString(expr.value, 0, out) == errSecSuccess;
}

static string signingTeam(SecCodeRef code) {
    Ref<SecStaticCodeRef> binary;
    Ref<CFDictionaryRef> info;
    if (SecCodeCopyStaticCode(code, 0, &binary.value) ||
        SecCodeCopySigningInformation(binary.value, kSecCSSigningInformation, &info.value))
        return {};
    auto team = (CFStringRef)CFDictionaryGetValue(info.value, kSecCodeInfoTeamIdentifier);
    char id[11]{};
    if (!team || CFGetTypeID(team) != CFStringGetTypeID() ||
        !CFStringGetCString(team, id, sizeof(id), kCFStringEncodingASCII))
        return {};
    string s(id);
    if (s.size() != 10 || s.find_first_not_of("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789") != string::npos)
        return {};
    return s;
}

// A development manifest is a local pin, never a digest from the connection.
// Production peers must both be Developer ID applications on our own team.
static bool trust(int root, string_view manifest, SecRequirementRef *peer) {
    Ref<SecCodeRef> self;
    Ref<SecRequirementRef> own;
    if (SecCodeCopySelf(0, &self.value))
        return false;
    string display, manager;
    if (!manifest.empty()) {
        if (!hex(manifest, 16))
            return false;
        auto name = "mv.peer." + string(manifest);
        FD file(openat(root, name.c_str(), O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK));
        struct stat st{};
        char bytes[165]{};
        if (file.value < 0 || fstat(file.value, &st) || !owned(st, S_IFREG | 0600) ||
            st.st_nlink != 1 || (st.st_size != 82 && st.st_size != 164) ||
            read(file.value, bytes, sizeof(bytes)) != st.st_size || !same(root, name.c_str(), st))
            return false;
        // Two entries are a legacy single development pair. The installed
        // four-role variant also binds each code hash to its signing role.
        const char *roles[]{ND_CLI_ID, ND_DISPLAY_ID, ND_MANAGER_CLI_ID, ND_MANAGER_ID};
        string hashes[4];
        for (int i = 0; i < st.st_size / 41; ++i) {
            hashes[i].assign(bytes + i * 41, 40);
            if (!hex(hashes[i], 40) || bytes[i * 41 + 40] != '\n')
                return false;
            for (int j = 0; j < i; ++j)
                if (hashes[j] == hashes[i])
                    return false;
            auto rule = "cdhash H\"" + hashes[i] + "\"";
            if (st.st_size == 164)
                rule = "(" + rule + " and identifier \"" + roles[i] + "\")";
            if (i == 1)
                display = rule;
            else
                manager += (manager.empty() ? "" : " or ") + rule;
        }
    } else {
        auto team = signingTeam(self.value);
        if (team.empty())
            return false;
        auto rule = "anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists"
                    " and certificate leaf[field.1.2.840.113635.100.6.1.13] exists"
                    " and certificate leaf[subject.OU] = \"" + team + "\" and ";
        manager = rule + "(identifier \"" ND_CLI_ID "\" or identifier \"" ND_MANAGER_CLI_ID
                         "\" or identifier \"" ND_MANAGER_ID "\")";
        display = rule + "identifier \"" ND_DISPLAY_ID "\"";
    }
    return requirement(display, &own.value) &&
           SecCodeCheckValidity(self.value, 0, own.value) == errSecSuccess &&
           requirement(manager, peer);
}

bool authenticated(int fd, SecRequirementRef requirement, audit_token_t &identity, bool again) {
    audit_token_t token{}, self{};
    socklen_t length = sizeof(token);
    mach_msg_type_number_t count = TASK_AUDIT_TOKEN_COUNT;
    if (!requirement || getsockopt(fd, SOL_LOCAL, LOCAL_PEERTOKEN, &token, &length) ||
        length != sizeof(token) ||
        task_info(mach_task_self(), TASK_AUDIT_TOKEN, (task_info_t)&self, &count) != KERN_SUCCESS ||
        count != TASK_AUDIT_TOKEN_COUNT || audit_token_to_euid(token) != geteuid() ||
        audit_token_to_auid(token) == (au_id_t)-1 || audit_token_to_asid(token) <= 0 ||
        audit_token_to_auid(token) != audit_token_to_auid(self) ||
        audit_token_to_asid(token) != audit_token_to_asid(self) ||
        audit_token_to_pid(token) <= 0 || audit_token_to_pidversion(token) <= 0 ||
        (again && memcmp(&identity, &token, sizeof(token))))
        return false;
    Ref<CFDataRef> data{CFDataCreate(nullptr, (const UInt8 *)&token, sizeof(token))};
    if (!data.value)
        return false;
    const void *key = kSecGuestAttributeAudit, *value = data.value;
    Ref<CFDictionaryRef> attrs{CFDictionaryCreate(nullptr, &key, &value, 1, nullptr, nullptr)};
    Ref<SecCodeRef> guest;
    if (!attrs.value || SecCodeCopyGuestWithAttributes(nullptr, attrs.value, 0, &guest.value) ||
        SecCodeCheckValidity(guest.value, 0, requirement))
        return false;
    identity = token;
    return true;
}

bool secureSocket(int fd) {
    int yes = 1;
    return fd >= 0 && fcntl(fd, F_SETFD, FD_CLOEXEC) == 0 &&
           setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, sizeof(yes)) == 0;
}

const char *Endpoint::start(string_view id, string_view manifest) {
    if (!hex(id, 16))
        return "invalid_rendezvous";
    char raw[PATH_MAX], resolved[PATH_MAX];
    auto n = confstr(_CS_DARWIN_USER_TEMP_DIR, raw, sizeof(raw));
    if (!n || n > sizeof(raw) || !realpath(raw, resolved) ||
        string_view(resolved).find("/private/var/folders/") != 0)
        return "unsafe_temporary_root";
    root.reset(open(resolved, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW));
    struct stat st{};
    if (root.value < 0 || fstat(root.value, &st) || !owned(st, S_IFDIR | 0700))
        return "unsafe_temporary_root";
    name = "mv." + string(id);
    auto path = string(resolved) + "/" + name + "/w";
    if (!addressFits(path))
        return "socket_path_too_long";
    if (!trust(root.value, manifest, &manager))
        return "untrusted_peer";
    if (mkdirat(root.value, name.c_str(), 0700))
        return "rendezvous_busy";
    // Take the nonblocking lock on open, before inspecting the new
    // directory, then verify the locked inode is still at that name.
    dir.reset(openat(root.value, name.c_str(),
                     O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW | O_EXLOCK | O_NONBLOCK));
    if (dir.value < 0 || fstat(dir.value, &st) || !owned(st, S_IFDIR | 0700) ||
        !same(root.value, name.c_str(), st))
        return "unsafe_rendezvous";
    // Only verified identities may be used for cleanup on a later failure.
    directory = st;
    sockaddr_un address{};
    address.sun_family = AF_UNIX;
    address.sun_len = sizeof(address);
    memcpy(address.sun_path, path.c_str(), path.size() + 1);
    listener.reset(socket(AF_UNIX, SOCK_STREAM, 0));
    if (!secureSocket(listener.value) || fcntl(listener.value, F_SETFL, O_NONBLOCK) ||
        bind(listener.value, (sockaddr *)&address, sizeof(address)) ||
        fstatat(dir.value, "w", &st, AT_SYMLINK_NOFOLLOW) ||
        !S_ISSOCK(st.st_mode) || st.st_uid != geteuid() || st.st_nlink != 1)
        return "listen_failed";
    node = st;
    if (fchmodat(dir.value, "w", 0600, AT_SYMLINK_NOFOLLOW))
        return "listen_failed";
    node.st_mode = S_IFSOCK | 0600;
    if (!current() || listen(listener.value, 8))
        return "listen_failed";
    return nullptr;
}

bool Endpoint::current() const {
    return same(root.value, name.c_str(), directory) && same(dir.value, "w", node);
}

// The lock belongs to a kernel process incarnation, not an instance number
// or a replaceable record. Keep it until the last old RPC has drained.
bool Endpoint::lock(uint32_t pid, uint64_t created) {
    lockName = ND_INPUT_LOCK_PREFIX + std::to_string(pid) + "." + std::to_string(created);
    FD file(openat(root.value, lockName.c_str(), O_RDWR | O_CREAT | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK,
                   0600));
    struct stat st{};
    if (file.value < 0 || fstat(file.value, &st) || !owned(st, S_IFREG | 0600) || st.st_nlink != 1 ||
        flock(file.value, LOCK_EX | LOCK_NB) || !same(root.value, lockName.c_str(), st))
        return false;
    exclusive.reset(file.take());
    return true;
}

Endpoint::~Endpoint() {
    if (manager)
        CFRelease(manager);
    listener.reset();
    struct stat held{};
    if (exclusive.value >= 0 && !fstat(exclusive.value, &held) &&
        same(root.value, lockName.c_str(), held))
        unlinkat(root.value, lockName.c_str(), 0);
    if (dir.value >= 0 && same(dir.value, "w", node))
        unlinkat(dir.value, "w", 0);
    if (root.value >= 0 && same(root.value, name.c_str(), directory))
        unlinkat(root.value, name.c_str(), AT_REMOVEDIR);
}
} // namespace nd
