// Copyright 2026 qiyinxi
// SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)
//
// The execution bridge's package list (bridge/README.md, "只对名单里的应用生效"): the
// list compiled into the companion, the rule a process name is matched by, and which
// of the three sources (override property, per-package properties the manager sets,
// built-in list) decides. Plain string code with no Android header, so
// bridge/companion/test/gate_list_test.cc runs it on the host (CI does) with a fake
// property getter; native_to_guest_companion.cc calls DecideGate with
// __system_property_get.

#ifndef MODAVD_BRIDGE_COMPANION_GATE_LIST_H_
#define MODAVD_BRIDGE_COMPANION_GATE_LIST_H_

#include <stddef.h>
#include <string.h>

namespace modavd_gate {

// Packages the bridge arms for when neither `modavd.gate.target` nor
// `modavd.gate.managed` is set (see DecideGate below). Keep this list
// to titles whose behaviour under the bridge is known: every entry is a process
// that gets a process-wide SIGSEGV handler, and an unknown one is a regression
// waiting to be blamed on something else.
//
// 10-30: every 《阴阳师》 channel package MaaYYs knows (resource_pack/*/pipeline/
// 启动游戏.json) — official/TapTap, the 雷电/MuMu download, bilibili, Huawei, OPPO,
// vivo, 应用宝. They are the same game with the same hardening; only
// com.netease.onmyoji has been measured. Without the bridge none of them starts at
// all, so listing the rest cannot make them worse than stock.
//
// 《如鸢》 China server is listed for the fork protection only listed processes get
// (bridge/README.md).
constexpr char kDefaultGateTargets[] =
    "com.netease.onmyoji,com.netease.onmyoji.wyzymnqsd_cps,com.netease.onmyoji.bili,"
    "com.netease.onmyoji.huawei,com.netease.onmyoji.nearme.gamecenter,"
    "com.netease.onmyoji.vivo,com.tencent.tmgp.yys.zqb,com.lingxigames.yuan.cn";

// PROP_VALUE_MAX, spelled out here so this header needs no Android one; the
// companion static_asserts that the two agree.
constexpr size_t kPropValueMax = 92;

// Whether process `name` belongs to a package on the comma-separated `list`. Walks
// the list without allocating. An entry matches the package's MAIN process, any of
// its sub-processes, and its app-zygote:
//
//   <pkg>            the main process
//   <pkg>:<name>     a sub-process declared with android:process=":name"
//   <pkg>_zygote     an app-zygote
//
// The sub-process form is not an edge case — it is how the hardening behaves.
// Measured: with only the exact name matched, com.netease.onmyoji ran fine while
// com.netease.onmyoji:PushService crash-looped with the identical signature
// (SEGV_ACCERR, same hook offset), because it loads libunisec too and was not
// armed. A per-package gate has to cover the whole package.
//
// Anything else after an entry is a different package: com.netease.onmyoji does not
// match com.netease.onmyoji.bili, which is why every channel is listed. Empty entries
// are skipped; nothing is trimmed.
inline bool GateListMatches(const char* list, const char* name) {
  if (list == nullptr || name == nullptr) return false;
  for (const char* p = list; *p != '\0';) {
    const char* comma = strchr(p, ',');
    const size_t len = comma != nullptr ? static_cast<size_t>(comma - p) : strlen(p);
    if (len != 0 && strncmp(name, p, len) == 0) {
      const char suffix = name[len];
      if (suffix == '\0' || suffix == ':' || strcmp(name + len, "_zygote") == 0) return true;
    }
    p = comma != nullptr ? comma + 1 : p + len;
  }
  return false;
}

// --- where the list comes from (ModAVD/ModAVD#506) ---------------------------------
//
// Three sources, the first that is set wins:
//
//   1. modavd.gate.target   set and not empty: a comma-separated list that replaces
//                           everything below, "none" being the kill switch. For
//                           debugging and for setups that already use it. A value is
//                           at most 91 characters, about four package names.
//   2. modavd.gate.managed  "1": the manager is in charge. A package is on the list
//                           exactly when modavd.gate.on.<package> is "1"; any other
//                           value, or none, is off. One property per package because a
//                           property NAME has no 91-byte limit, the same scheme as
//                           modavd.ndk.nosigsegv.<package> (ModAVD/ModAVD#488).
//   3. neither              the list compiled in above (an instance started without
//                           the manager), matched in place: no copy, so no length cap.
//
// Runs in a process that has just been forked from zygote: no heap, no file, only
// property reads into buffers on the caller's stack.

constexpr char kGateTargetProp[] = "modavd.gate.target";
constexpr char kGateManagedProp[] = "modavd.gate.managed";
constexpr char kGateOnPrefix[] = "modavd.gate.on.";
constexpr char kAppZygoteSuffix[] = "_zygote";  // sizeof() counts the NUL

// Longest package (or process name before ':') a per-package property is built for. A
// longer one is off. Android itself refuses package names past 223 characters
// (FrameworkParsingPackageUtils.MAX_FILE_NAME_SIZE), so this cuts off no real package.
constexpr size_t kMaxPackageLen = 255;
constexpr size_t kGateOnNameCap = sizeof(kGateOnPrefix) + kMaxPackageLen;

// --- reading the process name (/proc/self/cmdline) ---------------------------------
//
// The buffer the companion reads its process name into: the longest package plus
// "_zygote" plus the NUL, so "<pkg>_zygote" always fits whole. "<pkg>:<sub>" may not
// (the sub-process name has no limit), but only the part before ':' is ever looked at.
constexpr size_t kProcNameCap = kMaxPackageLen + sizeof(kAppZygoteSuffix);

enum class ProcNameRead {
  kOk,         // out holds argv[0] whole, or at least the whole package part before ':'
  kEmpty,      // nothing readable
  kTruncated,  // argv[0] is longer than the buffer and has no ':' in it: out holds only
               // its start, which must not be matched (it could equal a shorter package
               // or miss the "_zygote" suffix); the caller treats it as unknown
};

// read(2)'s shape on an already opened /proc/self/cmdline, bytes or <= 0 at the end. A
// parameter so the host test can hand in short reads; the companion passes read().
using CmdlineReadFn = long (*)(void* ctx, char* buf, size_t n);

// Reads argv[0] into `out` (`cap` bytes, kProcNameCap in the companion) and says
// whether it may be matched. Reads until the buffer is full or the file ends, so a
// short read is not mistaken for the whole name. No heap; `out` is always terminated.
inline ProcNameRead ReadProcName(CmdlineReadFn rd, void* ctx, char* out, size_t cap) {
  if (out == nullptr || cap == 0) return ProcNameRead::kEmpty;
  out[0] = '\0';
  if (rd == nullptr || cap < 2) return ProcNameRead::kEmpty;
  size_t n = 0;
  bool at_end = false;
  while (n < cap) {
    const long got = rd(ctx, out + n, cap - n);
    if (got <= 0) {
      at_end = true;
      break;
    }
    n += static_cast<size_t>(got) < cap - n ? static_cast<size_t>(got) : cap - n;
    if (memchr(out, '\0', n) != nullptr) break;  // argv[0] is complete
  }
  if (memchr(out, '\0', n) != nullptr) {
    return out[0] != '\0' ? ProcNameRead::kOk : ProcNameRead::kEmpty;
  }
  if (at_end && n < cap) {  // the whole file, without a trailing NUL
    out[n] = '\0';
    return n != 0 ? ProcNameRead::kOk : ProcNameRead::kEmpty;
  }
  // Full buffer, no NUL: argv[0] goes on past it. Keep what fits (for a log line).
  out[cap - 1] = '\0';
  return strchr(out, ':') != nullptr ? ProcNameRead::kOk : ProcNameRead::kTruncated;
}

// __system_property_get's shape: writes at most kPropValueMax bytes (NUL included) to
// `value`, returns the length, 0 when the property is not set. A parameter so the host
// test can hand in a fake.
using PropGetFn = int (*)(const char* name, char* value);

enum class GateSource { kOverride, kManaged, kBuiltIn };

inline const char* GateSourceName(GateSource s) {
  switch (s) {
    case GateSource::kOverride: return "override";
    case GateSource::kManaged: return "managed";
    case GateSource::kBuiltIn: return "builtin";
  }
  return "?";
}

struct GateDecision {
  bool match = false;
  GateSource source = GateSource::kBuiltIn;
  // kOverride: the value of modavd.gate.target.
  // kManaged: the per-package property that decided — the one that is "1" on a match,
  // otherwise the last one looked at — and its value ("" when unset); prop is "" when
  // the name had no package to look up (empty, or too long).
  char list[kPropValueMax] = {};
  char prop[kGateOnNameCap] = {};
  char value[kPropValueMax] = {};
};

// Writes "modavd.gate.on." followed by the first `len` bytes of `pkg` into `out`
// (kGateOnNameCap bytes); false for an empty or too long package.
inline bool GateOnPropName(const char* pkg, size_t len, char* out) {
  out[0] = '\0';
  if (pkg == nullptr || len == 0 || len > kMaxPackageLen) return false;
  const size_t a = sizeof(kGateOnPrefix) - 1;
  memcpy(out, kGateOnPrefix, a);
  memcpy(out + a, pkg, len);
  out[a + len] = '\0';
  return true;
}

// Whether modavd.gate.on.<first len bytes of pkg> is "1"; records what it read in `d`.
inline bool GateOnFor(PropGetFn get, const char* pkg, size_t len, GateDecision& d) {
  char name[kGateOnNameCap];
  if (!GateOnPropName(pkg, len, name)) return false;
  memcpy(d.prop, name, sizeof(name));
  d.value[0] = '\0';
  if (get(name, d.value) <= 0) d.value[0] = '\0';
  return strcmp(d.value, "1") == 0;
}

// The managed source for process `name`, with the same reach as a list entry
// (GateListMatches): <pkg>, <pkg>:<sub> and <pkg>_zygote all look up <pkg>. A name
// ending in "_zygote" is looked up both whole and without the suffix, because a
// package may itself end in "_zygote" — exactly as list entry "a_zygote" matches
// process "a_zygote" and entry "a" matches it too.
inline bool GateManagedMatches(PropGetFn get, const char* name, GateDecision& d) {
  const char* colon = strchr(name, ':');
  const size_t len = colon != nullptr ? static_cast<size_t>(colon - name) : strlen(name);
  if (GateOnFor(get, name, len, d)) return true;
  const size_t sfx = sizeof(kAppZygoteSuffix) - 1;
  if (colon == nullptr && len > sfx && strcmp(name + len - sfx, kAppZygoteSuffix) == 0) {
    return GateOnFor(get, name, len - sfx, d);
  }
  return false;
}

// Decides whether process (or package) `name` is on the gate list, and from which
// source. `get` is __system_property_get in the companion.
inline GateDecision DecideGate(PropGetFn get, const char* name) {
  GateDecision d;
  if (get == nullptr || name == nullptr) return d;
  if (get(kGateTargetProp, d.list) > 0 && d.list[0] != '\0') {
    d.source = GateSource::kOverride;
    d.match = GateListMatches(d.list, name);
    return d;
  }
  d.list[0] = '\0';
  char managed[kPropValueMax] = {};
  if (get(kGateManagedProp, managed) > 0 && strcmp(managed, "1") == 0) {
    d.source = GateSource::kManaged;
    d.match = GateManagedMatches(get, name, d);
    return d;
  }
  d.source = GateSource::kBuiltIn;
  d.match = GateListMatches(kDefaultGateTargets, name);
  return d;
}

}  // namespace modavd_gate

#endif  // MODAVD_BRIDGE_COMPANION_GATE_LIST_H_
