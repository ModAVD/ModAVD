// Copyright 2026 qiyinxi
// SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)
//
// The execution bridge's package list (bridge/README.md, "只对名单里的应用生效"): the
// list compiled into the companion and the rule a process name is matched by. Plain
// string code with no Android header, so bridge/companion/test/gate_list_test.cc runs
// it on the host (CI does); native_to_guest_companion.cc reads modavd.gate.target and
// calls GateListMatches.

#ifndef MODAVD_BRIDGE_COMPANION_GATE_LIST_H_
#define MODAVD_BRIDGE_COMPANION_GATE_LIST_H_

#include <stddef.h>
#include <string.h>

namespace modavd_gate {

// Packages the bridge arms for when `modavd.gate.target` is unset. Keep this list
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
// 12-11: 《明日方舟》 official and bilibili (ModAVD/ModAVD#506). Not for the
// native->guest bridge — it runs on the stock translator, so nothing it calls
// through a host GOT slot lands in guest code — but for the fork protection that
// only listed processes get: the guard on the translator's own `syscall` slot for a
// raw clone, the wrapped proxy fork(), the atfork handlers. Every thread running
// guest code translates on demand, the pretranslator adds worker threads that do
// nothing else, and a child forked while one of them holds a translator lock hangs;
// a raw clone from the game's ARM code runs no fork handler at all, so only the
// guard on that slot can make them let go first.
constexpr char kDefaultGateTargets[] =
    "com.netease.onmyoji,com.netease.onmyoji.wyzymnqsd_cps,com.netease.onmyoji.bili,"
    "com.netease.onmyoji.huawei,com.netease.onmyoji.nearme.gamecenter,"
    "com.netease.onmyoji.vivo,com.tencent.tmgp.yys.zqb,com.lingxigames.yuan.cn,"
    "com.hypergryph.arknights,com.hypergryph.arknights.bilibili";

// PROP_VALUE_MAX, spelled out here so this header needs no Android one; the
// companion static_asserts that the two agree.
constexpr size_t kPropValueMax = 92;

// Size of every buffer that holds a gate list: the list above, or the value of
// modavd.gate.target, which __system_property_get writes up to kPropValueMax bytes
// of (91 characters and the NUL). That property stays capped at 91 characters, so an
// override still holds about four package names; only the built-in list is longer.
constexpr size_t kGateListCap = 512;
static_assert(sizeof(kDefaultGateTargets) <= kGateListCap,
              "The built-in list must fit the gate buffers; raise kGateListCap");
static_assert(kPropValueMax <= kGateListCap,
              "A modavd.gate.target value must fit the gate buffers");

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
// Anything else after an entry is a different package: com.hypergryph.arknights does
// not match com.hypergryph.arknights.bilibili, which is why both are listed. Empty
// entries are skipped; nothing is trimmed.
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

}  // namespace modavd_gate

#endif  // MODAVD_BRIDGE_COMPANION_GATE_LIST_H_
