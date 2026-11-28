/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// In-process chainer for ndk_translation 0.2.3 (build-id 553ba82b...): the Android
// side. EXPERIMENTAL, off by default; see chain_api.h for the properties.
//
// What it does, by modavd.chain.stage:
//   0  the translator calls four of its own functions through wrappers that forward
//      unchanged and count (what is translated, what is invalidated, how the code
//      pool grows, how many direct exits each heavy region has);
//   1  + code-pool blocks come out of one contiguous window and stay writable;
//   2  + the direct exits of every heavy region are rewritten, before the region is
//      published, into a jump to a per-target stub that does what the exit did;
//   3  + exits are pointed straight at their target's heavy code while its dispatch
//      slot holds that code, and back at the stub around every invalidation.
// A lower stage never performs a write that belongs to a higher one.
//
// Where it hooks (all four are reached through the translator's PLT from every
// call site, so replacing the GOT slot catches them all):
//   TranslationCache::SetTranslatedAndUnlock   GOT 0x240140   before / after publication
//   TranslationCache::InvalidateGuestRange     GOT 0x240150   around invalidation
//   ExecRegionAnonymousFactory::Create         GOT 0x23fda8   code-pool blocks
//   ExecRegion::Detach                         GOT 0x23fda0   "block is full"
//
// Rules this file keeps:
//   - zygote: only the GOT slots are written, and only when every check passes;
//     a wrapper in a process the chainer is not on for is a load and a jump;
//   - the chain lock is never held across a call into the translator, and no other
//     lock is taken while it is held;
//   - the hooks do not allocate and do not log per event: they bump counters, and
//     at most once a second one of them, on its way out and holding nothing, polls
//     the kill switch and prints the summary line (there is no timer thread:
//     an extra thread in a zygote-like process hangs its next fork);
//   - no thread-local storage (this library is dlopen()ed).
//
// The translator is a closed binary: only offsets into it are recorded here.

#include <android/log.h>
#include <elf.h>
#include <errno.h>
#include <link.h>
#include <linux/futex.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <sys/system_properties.h>
#include <time.h>
#include <unistd.h>

#include "chain_api.h"
#include "chain_table.h"
#include "chain_window.h"

#define CHAIN_LOG(...) __android_log_print(ANDROID_LOG_INFO, "modavd_chain", __VA_ARGS__)

namespace {

using modavd_chain::Chainer;

// ---------------------------------------------------------------------------
// The one translator build all of this is valid for.
// ---------------------------------------------------------------------------
constexpr unsigned char kBuildId[16] = {0x55, 0x3b, 0xa8, 0x2b, 0x76, 0xbb, 0x5a, 0x11,
                                        0xfd, 0x1d, 0x67, 0xb2, 0xc7, 0xe0, 0x1b, 0x75};

struct Hook {
  uintptr_t got;       // GOT slot, as an offset from the load base
  uintptr_t original;  // what the slot must hold before we touch it, same
  const char* name;
};
enum { kHookSetTranslated, kHookInvalidate, kHookCreate, kHookDetach,
       kHookEmitDirect, kHookLockUnsafe,
       kNumHooks };
constexpr int kNumCoreHooks = kHookDetach + 1;
constexpr Hook kHooks[kNumHooks] = {
    {0x240140, 0x18aba0, "SetTranslatedAndUnlock"},
    {0x240150, 0x18b560, "InvalidateGuestRange"},
    {0x23fda8, 0x2090d0, "ExecRegionAnonymousFactory::Create"},
    {0x23fda0, 0x2090a0, "ExecRegion::Detach"},
    // verify mode only
    {0x23fd50, 0x2021c0, "EmitDirectDispatch"},
    {0x240130, 0x18aa10, "LockForTranslationUnsafe"},
};

constexpr uintptr_t kTranslationCache = 0x242fb8;  // the instance; its mutex comes first
constexpr uintptr_t kTcFirstLevel = 0x80;          // -> first-level table (pointers to second-level tables)
constexpr uintptr_t kTcMaxGuestSize = 0xa0;        // widening InvalidateGuestRange applies
constexpr uintptr_t kEntrySlot = 0x0;              // GuestCodeEntry: address of the dispatch slot
constexpr uintptr_t kEntryKind = 0x10;
constexpr uint32_t kKindLight = 1;
constexpr uint32_t kKindHeavy = 2;

// "andl $0xffffff, %r14d" in EmitDirectDispatch. Its first immediate byte tells
// the stock table index (ff) from the B2 table patch (fc); the build-id cannot,
// the file patches keep it.
constexpr uintptr_t kIndexProbe = 0x20221e;
constexpr unsigned char kIndexProbeHead[3] = {0x41, 0x81, 0xe6};
constexpr unsigned char kIndexProbeTail[3] = {0xff, 0xff, 0x00};

constexpr int kMaxStage = 3;  // highest modavd.chain.stage this build implements


constexpr uint32_t kMaxTargets = 1u << 19;
constexpr uint32_t kMaxSites = 1u << 21;
constexpr int kDefaultWindowMb = 1024;
constexpr int kMinWindowMb = 16;
constexpr int kMaxWindowMb = 2040;

// The translator's types, as far as the calling convention needs them.
struct HostCodePiece {  // trivially copyable, 16 bytes: passed in memory after five integer args
  const void* code;
  uint32_t size;
};
static_assert(sizeof(HostCodePiece) == 16, "HostCodePiece is passed by value on the stack");
struct ExecRegionRaw {  // returned through a hidden pointer (it has a destructor)
  uint64_t begin;
  uint64_t size;
};
using SetTranslatedFn = void (*)(void* tc, uint64_t pc, void* entry, uint32_t guest_size,
                                 uint32_t kind, HostCodePiece code);
using InvalidateFn = void (*)(void* tc, uint64_t start, uint64_t end);
using CreateFn = ExecRegionRaw* (*)(ExecRegionRaw* result, uint64_t size);
using DetachFn = void (*)(ExecRegionRaw* self);
// The bool travels as a 32-bit register the callee tests whole; pass it through untouched.
using EmitDirectFn = void (*)(void* assembler, uint64_t pc, uint32_t check_signals);
using LockUnsafeFn = void (*)(void* tc, void* entry);

// ---------------------------------------------------------------------------
// State. Plain zero-initialised globals; anything two threads touch goes through
// the atomic builtins.
// ---------------------------------------------------------------------------

// Written once by modavd_chain_install() in zygote, read-only afterwards.
int g_installed = 0;
uintptr_t g_base = 0;
uintptr_t g_tc = 0;
void* g_original[kNumHooks] = {};
int g_verify_hooks = 0;
modavd_chain::ScanParams g_scan;  // text range and the slot oracle
int g_index_style = modavd_chain::kIndexUnknown;

// Per process, set by modavd_chain_on_initialize().
int g_active = 0;  // the wrappers do more than forward
int g_stage = 0;
int g_verify = 0;
int g_stats_sec = 0;
int g_core_on = 0;  // the tables are usable
// "Is this still the process the lock and the tables were set up in?" One int on a
// page of its own with MADV_WIPEONFORK: it reads 0 in every child made by a
// fork-like clone, whoever issued it, and keeps its value in threads and in
// vfork-style children that share our memory. Without that madvise (kernel older
// than 4.14) the pid is compared instead, which also fires for a vfork child.
int* g_fork_mark = nullptr;
int g_pid = 0;
Chainer g_core;
modavd_chain::Window g_window;
int g_window_on = 0;

constexpr int kMarkOwned = 1;      // *g_fork_mark: this process owns the state
constexpr int kMarkAdopting = 2;   // ... a fork child is taking it over
constexpr int kPidAdopting = -1;

// Counters the hooks bump without the chain lock.
struct HookCounters {
  uint64_t set_heavy, set_light, set_other, light_bytes;
  uint64_t pool_blocks, pool_bytes;        // blocks the default code pool asked for
  uint64_t detach;
  uint64_t win_blocks, win_fallback, win_mprotect_fail, win_detach_kept;
  uint64_t emit_calls, emit_mismatch, emit_table_full, lock_heavy;
  uint64_t foreign_tc;                     // a hook saw a TranslationCache that is not the instance
  uint64_t unknown_fork;
  uint64_t ticks;
};
HookCounters g_n = {};
inline void Bump(uint64_t* counter, uint64_t by = 1) {
  __atomic_fetch_add(counter, by, __ATOMIC_RELAXED);
}
inline uint64_t Peek(const uint64_t* counter) { return __atomic_load_n(counter, __ATOMIC_RELAXED); }

inline bool Active() { return __atomic_load_n(&g_active, __ATOMIC_ACQUIRE) != 0; }
inline bool CoreOn() { return __atomic_load_n(&g_core_on, __ATOMIC_ACQUIRE) != 0; }
inline int KernelPid() { return static_cast<int>(syscall(SYS_getpid)); }
inline int KernelTid() { return static_cast<int>(syscall(SYS_gettid)); }

// ---------------------------------------------------------------------------
// The chain lock. A three-state futex word and nothing else, so that a fork child
// can simply reset it, whatever the parent's threads were doing.
// ---------------------------------------------------------------------------
int g_lock = 0;         // 0 free, 1 held, 2 held and somebody may be waiting
int g_fork_holder = 0;  // tid holding the lock across a fork, 0 = none
int g_fork_own = 0;     // 1: taken by our own atfork handler, 0: by the companion's guard

void RawLock() {
  int c = 0;
  if (__atomic_compare_exchange_n(&g_lock, &c, 1, false, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) {
    return;
  }
  if (c != 2) c = __atomic_exchange_n(&g_lock, 2, __ATOMIC_ACQUIRE);
  while (c != 0) {
    syscall(SYS_futex, &g_lock, FUTEX_WAIT_PRIVATE, 2, nullptr, nullptr, 0);
    c = __atomic_exchange_n(&g_lock, 2, __ATOMIC_ACQUIRE);
  }
}

bool RawTryLock() {
  int c = 0;
  return __atomic_compare_exchange_n(&g_lock, &c, 1, false, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED);
}

void RawUnlock() {
  if (__atomic_exchange_n(&g_lock, 0, __ATOMIC_RELEASE) == 2) {
    syscall(SYS_futex, &g_lock, FUTEX_WAKE_PRIVATE, 1, nullptr, nullptr, 0);
  }
}

inline bool OwnProcess() {
  if (g_fork_mark != nullptr) return __atomic_load_n(g_fork_mark, __ATOMIC_ACQUIRE) == kMarkOwned;
  return __atomic_load_n(&g_pid, __ATOMIC_ACQUIRE) == KernelPid();
}

// Makes this process the owner. With `exclusive` it first waits out, or wins
// against, other threads of the same fork child trying the same; returns false to
// the losers (somebody else has done the adopting).
bool ClaimProcess(bool exclusive) {
  if (g_fork_mark != nullptr) {
    for (;;) {
      int seen = __atomic_load_n(g_fork_mark, __ATOMIC_ACQUIRE);
      if (seen == kMarkOwned) return false;
      if (seen == kMarkAdopting) {
        sched_yield();
        continue;
      }
      if (!exclusive) break;
      if (__atomic_compare_exchange_n(g_fork_mark, &seen, kMarkAdopting, false, __ATOMIC_ACQ_REL,
                                      __ATOMIC_RELAXED)) {
        return true;
      }
    }
    __atomic_store_n(g_fork_mark, kMarkOwned, __ATOMIC_RELEASE);
    return true;
  }
  const int pid = KernelPid();
  for (;;) {
    int owner = __atomic_load_n(&g_pid, __ATOMIC_ACQUIRE);
    if (owner == pid) return false;
    if (owner == kPidAdopting) {
      sched_yield();
      continue;
    }
    if (!exclusive) break;
    if (__atomic_compare_exchange_n(&g_pid, &owner, kPidAdopting, false, __ATOMIC_ACQ_REL,
                                    __ATOMIC_RELAXED)) {
      return true;
    }
  }
  __atomic_store_n(&g_pid, pid, __ATOMIC_RELEASE);
  return true;
}

void FinishClaim() {
  if (g_fork_mark != nullptr) {
    __atomic_store_n(g_fork_mark, kMarkOwned, __ATOMIC_RELEASE);
  } else {
    __atomic_store_n(&g_pid, KernelPid(), __ATOMIC_RELEASE);
  }
}

// A process that is a copy of ours but did not come through a fork handler (a
// guest clone() in a process the companion's guard is not installed in): the lock
// word and possibly half an update were copied with it. Take the conservative
// exit: reset the lock, send every exit back to its stub, stay off.
void AdoptUnknownFork() {
  if (!ClaimProcess(/*exclusive=*/true)) return;
  __atomic_store_n(&g_lock, 1, __ATOMIC_RELEASE);  // ours; nobody else can be queued yet
  g_fork_holder = 0;
  g_fork_own = 0;
  if (CoreOn()) g_core.DisableAll(modavd_chain::kDisabledUnknownFork);
  Bump(&g_n.unknown_fork);
  __atomic_store_n(&g_lock, 0, __ATOMIC_RELEASE);
  FinishClaim();
}

void Lock() {
  if (!OwnProcess()) AdoptUnknownFork();
  RawLock();
}
inline void Unlock() { RawUnlock(); }

// A fork handler (ours or the companion's guard) held the lock across the fork and
// is about to release it. In the child the tables are a consistent copy; the only
// thing that can be left over is an invalidation another thread was in the middle
// of, which nobody will finish here.
void SettleAfterGuardedFork() {
  if (OwnProcess()) return;  // still the parent
  ClaimProcess(/*exclusive=*/false);
  if (CoreOn() && g_core.invalidations_in_flight() != 0) g_core.ReconcileAfterFork();
}

void AtforkPrepare() {
  if (!Active()) return;
  const int tid = KernelTid();
  if (__atomic_load_n(&g_fork_holder, __ATOMIC_ACQUIRE) == tid) return;  // the guard has it
  Lock();
  g_fork_own = 1;
  __atomic_store_n(&g_fork_holder, tid, __ATOMIC_RELEASE);
}

void AtforkParent() {
  if (g_fork_own == 0 || __atomic_load_n(&g_fork_holder, __ATOMIC_ACQUIRE) != KernelTid()) return;
  g_fork_own = 0;
  __atomic_store_n(&g_fork_holder, 0, __ATOMIC_RELEASE);
  Unlock();
}

void AtforkChild() {
  // Only the forking thread exists here, so the mark can only be its own.
  if (g_fork_own == 0 || __atomic_load_n(&g_fork_holder, __ATOMIC_ACQUIRE) == 0) return;
  SettleAfterGuardedFork();
  g_fork_own = 0;
  __atomic_store_n(&g_fork_holder, 0, __ATOMIC_RELEASE);
  Unlock();
}

// ---------------------------------------------------------------------------
// Properties.
// ---------------------------------------------------------------------------
bool PropIsOne(const char* name) {
  char value[PROP_VALUE_MAX] = {};
  return __system_property_get(name, value) > 0 && value[0] == '1' && value[1] == '\0';
}

int PropInt(const char* name, int fallback, int lo, int hi) {
  char value[PROP_VALUE_MAX] = {};
  if (__system_property_get(name, value) <= 0) return fallback;
  int v = 0;
  const char* p = value;
  if (*p < '0' || *p > '9') return fallback;
  for (; *p >= '0' && *p <= '9' && v < 100000; ++p) v = v * 10 + (*p - '0');
  if (*p != '\0') return fallback;
  return v < lo ? lo : (v > hi ? hi : v);
}

// Exact match against one entry of a comma-separated list.
bool OnList(const char* list, const char* name) {
  const size_t want = strlen(name);
  if (want == 0) return false;
  for (const char* p = list; *p != '\0';) {
    const char* comma = strchr(p, ',');
    const size_t len = comma != nullptr ? static_cast<size_t>(comma - p) : strlen(p);
    if (len == want && strncmp(p, name, len) == 0) return true;
    p = comma != nullptr ? comma + 1 : p + len;
  }
  return false;
}

// ---------------------------------------------------------------------------
// The slot oracle (rule R4): where the translation table keeps pc's slot.
// ---------------------------------------------------------------------------
uint64_t ExpectedSlot(void*, uint64_t pc) {
  if (pc == 0 || (pc >> 48) != 0) return 0;
  const uint64_t* first_level = __atomic_load_n(
      reinterpret_cast<const uint64_t* const*>(g_tc + kTcFirstLevel), __ATOMIC_ACQUIRE);
  if (first_level == nullptr) return 0;
  const uint64_t second_level = __atomic_load_n(&first_level[pc >> 24], __ATOMIC_ACQUIRE);
  if (second_level == 0) return 0;
  return second_level + modavd_chain::SlotOffsetInSecondLevel(
                            static_cast<modavd_chain::IndexStyle>(g_index_style), pc);
}

// ---------------------------------------------------------------------------
// Verify mode: how many direct dispatches the translator emitted on this thread
// since its last publication. No TLS, so a small table keyed by tid.
// ---------------------------------------------------------------------------
struct EmitCell {
  int tid;
  uint32_t count;
};
constexpr int kEmitCells = 64;
EmitCell g_emit[kEmitCells] = {};
int g_pending_disable = 0;  // a hook that may not take the chain lock asks for a disable

EmitCell* EmitCellFor(int tid, bool create) {
  for (int i = 0, h = static_cast<unsigned>(tid) % kEmitCells; i < kEmitCells;
       ++i, h = (h + 1) % kEmitCells) {
    int seen = __atomic_load_n(&g_emit[h].tid, __ATOMIC_ACQUIRE);
    if (seen == tid) return &g_emit[h];
    if (seen != 0) continue;
    if (!create) return nullptr;
    if (__atomic_compare_exchange_n(&g_emit[h].tid, &seen, tid, false, __ATOMIC_ACQ_REL,
                                    __ATOMIC_ACQUIRE) ||
        seen == tid) {
      return &g_emit[h];
    }
  }
  return nullptr;
}

// ---------------------------------------------------------------------------
// The once-a-second chores, run by whichever hook finds them due, on its way out.
// ---------------------------------------------------------------------------
int64_t g_next_tick_ms = 0;
int64_t g_next_stats_ms = 0;
int64_t g_enabled_ms = 0;

int64_t NowMs() {
  timespec ts;
  clock_gettime(CLOCK_MONOTONIC_COARSE, &ts);
  return static_cast<int64_t>(ts.tv_sec) * 1000 + ts.tv_nsec / 1000000;
}

void LogStats(int64_t now) {
  modavd_chain::Counters c;
  bool disabled = false;
  int reason = 0;
  if (CoreOn()) {
    Lock();
    c = g_core.counters();
    disabled = g_core.disabled();
    reason = g_core.disable_reason();
    Unlock();
  }
  // One line, key=value, stable order. Documented in NOTES.md.
  CHAIN_LOG(
      "st pid=%d up=%llds stage=%d dis=%d set=%llu/%llu/%llu lightB=%llu heavy=%llu/%lluB"
      " out=%llu pub=%llu lost=%llu exits=%llu(adj=%llu,sig=%llu,max=%llu) unk=%llu mis=%llu"
      " ovf=%llu pool=%llu/%lluB det=%llu"
      " win=%llu/%lluB used=%llu/%llu fb=%llu mpf=%llu kept=%llu"
      " tg=%llu full=%llu"
      " sites=%llu unreach=%llu"
      " lnk=%llu/%llu inpl=%llu bf=%llu/%llu tout=%llu"
      " inv=%llu/%lluB/max=%llu hit=%llu fullscan=%llu"
      " susp=%llu rel=%llu late=%llu"
      " trip=%llu/%llu selfmis=%llu conflict=%llu"
      " chk=%llu"
      " aud=%llu/%llu emit=%llu/%llu/%llu lockheavy=%llu unl=%llu"
      " ftc=%llu ufork=%llu",
      KernelPid(), static_cast<long long>((now - g_enabled_ms) / 1000), g_stage,
      disabled ? reason : 0,
      (unsigned long long)Peek(&g_n.set_heavy), (unsigned long long)Peek(&g_n.set_light),
      (unsigned long long)Peek(&g_n.set_other), (unsigned long long)Peek(&g_n.light_bytes),
      (unsigned long long)c.heavy_regions, (unsigned long long)c.heavy_bytes,
      (unsigned long long)c.heavy_outside, (unsigned long long)c.heavy_published,
      (unsigned long long)c.heavy_lost, (unsigned long long)c.exits,
      (unsigned long long)c.exits_adjacent, (unsigned long long)c.exits_signal,
      (unsigned long long)c.exits_max_region, (unsigned long long)c.shape_unknown,
      (unsigned long long)c.slot_mismatch, (unsigned long long)c.scan_overflow,
      (unsigned long long)Peek(&g_n.pool_blocks), (unsigned long long)Peek(&g_n.pool_bytes),
      (unsigned long long)Peek(&g_n.detach),
      (unsigned long long)Peek(&g_n.win_blocks),
      (unsigned long long)(g_window_on ? g_window.used() : 0),
      (unsigned long long)(g_window_on ? g_window.used() >> 20 : 0),
      (unsigned long long)(g_window_on ? g_window.capacity() >> 20 : 0),
      (unsigned long long)Peek(&g_n.win_fallback), (unsigned long long)Peek(&g_n.win_mprotect_fail),
      (unsigned long long)Peek(&g_n.win_detach_kept),
      (unsigned long long)c.targets, (unsigned long long)c.table_full,
      (unsigned long long)c.sites, (unsigned long long)c.left_unreachable,
      (unsigned long long)c.linked_sites, (unsigned long long)c.linked_targets,
      (unsigned long long)c.linked_inplace, (unsigned long long)c.backfilled,
      (unsigned long long)c.backfill_targets, (unsigned long long)c.target_outside,
      (unsigned long long)c.inv_calls, (unsigned long long)c.inv_bytes,
      (unsigned long long)c.inv_max_bytes, (unsigned long long)c.inv_heavy_hit,
      (unsigned long long)c.inv_full_scans,
      (unsigned long long)c.inv_suspended, (unsigned long long)c.inv_relinked,
      (unsigned long long)c.inv_late,
      (unsigned long long)c.tripwire, (unsigned long long)c.tripwire_benign,
      (unsigned long long)c.self_slot_mismatch, (unsigned long long)c.slot_conflict,
      (unsigned long long)c.self_check_fail,
      (unsigned long long)c.audit_checked, (unsigned long long)c.audit_fail,
      (unsigned long long)Peek(&g_n.emit_calls), (unsigned long long)Peek(&g_n.emit_mismatch),
      (unsigned long long)Peek(&g_n.emit_table_full), (unsigned long long)Peek(&g_n.lock_heavy),
      (unsigned long long)c.disable_unlinked,
      (unsigned long long)Peek(&g_n.foreign_tc), (unsigned long long)Peek(&g_n.unknown_fork));
}

// Called by a hook that holds nothing. Never from the code-pool hooks: those run
// under the translator's pool lock.
void Tick() {
  const int64_t now = NowMs();
  int64_t due = __atomic_load_n(&g_next_tick_ms, __ATOMIC_RELAXED);
  if (now < due) return;
  if (!__atomic_compare_exchange_n(&g_next_tick_ms, &due, now + 1000, false, __ATOMIC_ACQ_REL,
                                   __ATOMIC_RELAXED)) {
    return;  // another thread took this round
  }
  const int saved_errno = errno;
  Bump(&g_n.ticks);
  if (CoreOn()) {
    // The way to stop a running process from outside: setprop modavd.chain.disable 1.
    int reason = PropIsOne("modavd.chain.disable") ? modavd_chain::kDisabledExternal : 0;
    const int pending = __atomic_exchange_n(&g_pending_disable, 0, __ATOMIC_ACQ_REL);
    if (pending != 0) reason = pending;
    Lock();
    if (reason != 0 && !g_core.disabled()) g_core.DisableAll(reason);
    if (g_verify != 0) g_core.Audit(4096);
    Unlock();
  }
  if (g_stats_sec > 0 && now >= __atomic_load_n(&g_next_stats_ms, __ATOMIC_RELAXED)) {
    __atomic_store_n(&g_next_stats_ms, now + static_cast<int64_t>(g_stats_sec) * 1000,
                     __ATOMIC_RELAXED);
    LogStats(now);
  }
  errno = saved_errno;
}

// ---------------------------------------------------------------------------
// The wrappers.
// ---------------------------------------------------------------------------
void WrapSetTranslatedAndUnlock(void* tc, uint64_t pc, void* entry, uint32_t guest_size,
                                uint32_t kind, HostCodePiece code) {
  const auto original = reinterpret_cast<SetTranslatedFn>(g_original[kHookSetTranslated]);
  if (!Active()) {
    original(tc, pc, entry, guest_size, kind, code);
    return;
  }
  const bool heavy = kind == kKindHeavy;
  if (heavy) {
    Bump(&g_n.set_heavy);
  } else if (kind == kKindLight) {
    Bump(&g_n.set_light);
    Bump(&g_n.light_bytes, code.size);
  } else {
    Bump(&g_n.set_other);
  }
  const bool mine = reinterpret_cast<uintptr_t>(tc) == g_tc && entry != nullptr;
  if (!mine) Bump(&g_n.foreign_tc);
  const bool core = mine && CoreOn();
  const uint64_t host = reinterpret_cast<uint64_t>(code.code);
  uint64_t slot = 0;
  if (core) {
    const int saved_errno = errno;
    // Read before the call: the translator frees the entry when the translation
    // was invalidated under it.
    slot = *reinterpret_cast<const uint64_t*>(reinterpret_cast<uintptr_t>(entry) + kEntrySlot);
    // Verify mode: direct dispatches emitted on this thread since its last
    // publication, i.e. while this region was being translated.
    uint32_t emitted = 0;
    const bool counting = g_verify_hooks != 0 && g_verify != 0 &&
                          Peek(&g_n.emit_table_full) == 0;
    if (counting) {
      if (EmitCell* cell = EmitCellFor(KernelTid(), false)) {
        emitted = __atomic_exchange_n(&cell->count, 0, __ATOMIC_ACQ_REL);
      }
    }
    Lock();
    const int pending = __atomic_exchange_n(&g_pending_disable, 0, __ATOMIC_ACQ_REL);
    if (pending != 0) g_core.DisableAll(pending);
    const uint32_t accepted = g_core.BeforePublish(pc, slot, host, code.size, heavy);
    const bool compared = heavy && counting && !g_core.disabled();
    Unlock();
    // Counted, not acted on: a pc below 4 GiB gets a shorter exit the scanner does
    // not accept, so a difference alone is not proof of anything.
    if (compared && emitted != accepted) Bump(&g_n.emit_mismatch);
    errno = saved_errno;
  }
  original(tc, pc, entry, guest_size, kind, code);
  if (core && heavy) {
    const int saved_errno = errno;
    Lock();
    g_core.AfterPublish(pc, slot, host, true);
    Unlock();
    errno = saved_errno;
  }
  Tick();
}

void WrapInvalidateGuestRange(void* tc, uint64_t start, uint64_t end) {
  const auto original = reinterpret_cast<InvalidateFn>(g_original[kHookInvalidate]);
  if (!Active() || !CoreOn() || reinterpret_cast<uintptr_t>(tc) != g_tc) {
    original(tc, start, end);
    return;
  }
  const int saved_errno = errno;
  const uint64_t* max_guest_size = reinterpret_cast<const uint64_t*>(g_tc + kTcMaxGuestSize);
  Lock();
  g_core.BeforeInvalidate(start, end, __atomic_load_n(max_guest_size, __ATOMIC_ACQUIRE));
  Unlock();
  errno = saved_errno;
  original(tc, start, end);
  const int after_errno = errno;
  // Read again: it only grows, and the translator used the value it saw under its
  // own lock, which is no larger than what we see now.
  Lock();
  g_core.AfterInvalidate(start, end, __atomic_load_n(max_guest_size, __ATOMIC_ACQUIRE));
  Unlock();
  errno = after_errno;
  Tick();
}

// Both code-pool hooks run with the translator's pool lock held: no chain lock, no
// logging, no Tick() in here.
ExecRegionRaw* WrapCreate(ExecRegionRaw* result, uint64_t size) {
  const auto original = reinterpret_cast<CreateFn>(g_original[kHookCreate]);
  if (!Active()) return original(result, size);
  Bump(&g_n.pool_blocks);
  Bump(&g_n.pool_bytes, (size + 0xfff) & ~uint64_t{0xfff});
  if (__atomic_load_n(&g_window_on, __ATOMIC_ACQUIRE) != 0) {
    uint64_t rounded = 0;
    const uint64_t block = g_window.Take(size, &rounded);
    if (block == 0) {
      Bump(&g_n.win_fallback);  // window used up: the translator's own allocator from here on
    } else {
      const int saved_errno = errno;
      const int rc = mprotect(reinterpret_cast<void*>(block), rounded,
                              PROT_READ | PROT_WRITE | PROT_EXEC);
      errno = saved_errno;
      if (rc == 0) {
        Bump(&g_n.win_blocks);
        result->begin = block;
        result->size = rounded;
        return result;
      }
      // Not allowed here after all: stop using the window, regions outside it are
      // never rewritten.
      Bump(&g_n.win_mprotect_fail);
      __atomic_store_n(&g_window_on, 0, __ATOMIC_RELEASE);
    }
  }
  return original(result, size);
}

void WrapDetach(ExecRegionRaw* self) {
  const auto original = reinterpret_cast<DetachFn>(g_original[kHookDetach]);
  if (!Active()) {
    original(self);
    return;
  }
  Bump(&g_n.detach);
  // A block of ours stays writable and executable; anything else (the translator's
  // own blocks, the ELF-backed pool of function wrappers) is none of our business.
  if (g_window.valid() && self != nullptr && g_window.ContainsCode(self->begin)) {
    Bump(&g_n.win_detach_kept);
    return;
  }
  original(self);
}

void WrapEmitDirectDispatch(void* assembler, uint64_t pc, uint32_t check_signals) {
  if (Active() && g_verify != 0) {
    Bump(&g_n.emit_calls);
    if (EmitCell* cell = EmitCellFor(KernelTid(), true)) {
      __atomic_fetch_add(&cell->count, 1, __ATOMIC_RELAXED);
    } else {
      Bump(&g_n.emit_table_full);
    }
  }
  reinterpret_cast<EmitDirectFn>(g_original[kHookEmitDirect])(assembler, pc, check_signals);
}

// Runs under the translation-cache lock. An entry that already has heavy code must
// never be locked for translation again (design.md 1.1); if it is, a slot is about
// to leave the heavy state on a path the hooks do not bracket.
void WrapLockForTranslationUnsafe(void* tc, void* entry) {
  if (Active() && g_verify != 0 && entry != nullptr &&
      *reinterpret_cast<const uint32_t*>(reinterpret_cast<uintptr_t>(entry) + kEntryKind) ==
          kKindHeavy) {
    Bump(&g_n.lock_heavy);
    __atomic_store_n(&g_pending_disable, modavd_chain::kDisabledTripwire, __ATOMIC_RELEASE);
  }
  reinterpret_cast<LockUnsafeFn>(g_original[kHookLockUnsafe])(tc, entry);
}

void* const kWrappers[kNumHooks] = {
    reinterpret_cast<void*>(&WrapSetTranslatedAndUnlock),
    reinterpret_cast<void*>(&WrapInvalidateGuestRange),
    reinterpret_cast<void*>(&WrapCreate),
    reinterpret_cast<void*>(&WrapDetach),
    reinterpret_cast<void*>(&WrapEmitDirectDispatch),
    reinterpret_cast<void*>(&WrapLockForTranslationUnsafe),
};

// ---------------------------------------------------------------------------
// Installation (zygote).
// ---------------------------------------------------------------------------
struct Translator {
  uintptr_t base = 0;
  uintptr_t text_begin = 0;
  uintptr_t text_end = 0;
  bool build_id_ok = false;
};

int FindTranslator(struct dl_phdr_info* info, size_t, void* opaque) {
  // "libndk_translation.so" does not match the "..._proxy_*.so" libraries.
  if (info->dlpi_name == nullptr || strstr(info->dlpi_name, "libndk_translation.so") == nullptr) {
    return 0;
  }
  auto* out = static_cast<Translator*>(opaque);
  const uintptr_t base = static_cast<uintptr_t>(info->dlpi_addr);
  out->base = base;
  for (int i = 0; i < info->dlpi_phnum; ++i) {
    const ElfW(Phdr)& ph = info->dlpi_phdr[i];
    if (ph.p_type == PT_LOAD && (ph.p_flags & PF_X) != 0 && out->text_begin == 0) {
      out->text_begin = base + ph.p_vaddr;
      out->text_end = out->text_begin + ph.p_memsz;
    }
    if (ph.p_type != PT_NOTE) continue;
    const unsigned char* p = reinterpret_cast<const unsigned char*>(base + ph.p_vaddr);
    const unsigned char* end = p + ph.p_memsz;
    while (p + sizeof(ElfW(Nhdr)) <= end) {
      const auto* nh = reinterpret_cast<const ElfW(Nhdr)*>(p);
      const unsigned char* name = p + sizeof(ElfW(Nhdr));
      const unsigned char* desc = name + ((nh->n_namesz + 3u) & ~3u);
      if (nh->n_type == NT_GNU_BUILD_ID && nh->n_namesz == 4 && memcmp(name, "GNU", 4) == 0) {
        out->build_id_ok =
            nh->n_descsz == sizeof(kBuildId) && memcmp(desc, kBuildId, sizeof(kBuildId)) == 0;
      }
      p = desc + ((nh->n_descsz + 3u) & ~3u);
    }
  }
  return 1;
}

bool WriteGotSlot(uintptr_t slot, void* value) {
  const uintptr_t page = slot & ~uintptr_t{0xfff};
  if (mprotect(reinterpret_cast<void*>(page), 0x1000, PROT_READ | PROT_WRITE) != 0) return false;
  __atomic_store_n(reinterpret_cast<void**>(slot), value, __ATOMIC_RELEASE);
  // The translator is BIND_NOW with RELRO: these pages are read-only once loaded.
  mprotect(reinterpret_cast<void*>(page), 0x1000, PROT_READ);
  return true;
}

// Reserves the window: address space only, nothing is committed and nothing is
// accessible until a block is handed out.
bool ReserveWindow(int window_mb, uint64_t stub_bytes) {
  const uint64_t total = static_cast<uint64_t>(window_mb) << 20;
  void* p = mmap(nullptr, total, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
  if (p == MAP_FAILED) return false;
  if (!g_window.Init(reinterpret_cast<uint64_t>(p), total, stub_bytes)) {
    munmap(p, total);
    return false;
  }
  return true;
}

}  // namespace

extern "C" __attribute__((visibility("hidden"))) int modavd_chain_install(void) {
  if (g_installed != 0) return 1;
  // Read here, in zygote: without the master switch not a single slot is touched.
  // Turning it on later therefore needs a zygote restart; see NOTES.md.
  if (!PropIsOne("modavd.chain")) return 0;

  Translator tr;
  if (dl_iterate_phdr(&FindTranslator, &tr) == 0 || tr.base == 0) {
    CHAIN_LOG("install: translator not mapped; chainer not installed");
    return 0;
  }
  if (!tr.build_id_ok || tr.text_begin == 0) {
    CHAIN_LOG("install: translator build-id is not the one the offsets were taken from; "
              "chainer not installed");
    return 0;
  }
  const unsigned char* probe = reinterpret_cast<const unsigned char*>(tr.base + kIndexProbe);
  int style = modavd_chain::kIndexUnknown;
  if (memcmp(probe, kIndexProbeHead, 3) == 0 && memcmp(probe + 4, kIndexProbeTail, 3) == 0) {
    if (probe[3] == 0xff) style = modavd_chain::kIndexStock;
    if (probe[3] == 0xfc) style = modavd_chain::kIndexB2;
  }
  if (style == modavd_chain::kIndexUnknown) {
    CHAIN_LOG("install: table index code at +0x%lx is neither the stock nor the B2 form; "
              "chainer not installed", static_cast<unsigned long>(kIndexProbe));
    return 0;
  }
  g_verify_hooks = PropIsOne("modavd.chain.verify") ? 1 : 0;
  const int hooks = g_verify_hooks != 0 ? kNumHooks : kNumCoreHooks;
  // All or nothing: every slot must hold exactly the function we expect to wrap.
  for (int i = 0; i < hooks; ++i) {
    void* now = __atomic_load_n(reinterpret_cast<void**>(tr.base + kHooks[i].got),
                                __ATOMIC_ACQUIRE);
    if (now != reinterpret_cast<void*>(tr.base + kHooks[i].original)) {
      CHAIN_LOG("install: GOT slot of %s holds %p, expected base+0x%lx; chainer not installed",
                kHooks[i].name, now, static_cast<unsigned long>(kHooks[i].original));
      return 0;
    }
  }
  g_base = tr.base;
  g_tc = tr.base + kTranslationCache;
  g_index_style = style;
  g_scan.text_begin = tr.text_begin;
  g_scan.text_end = tr.text_end;
  g_scan.expected_slot = &ExpectedSlot;
  g_scan.ctx = nullptr;
  for (int i = 0; i < hooks; ++i) g_original[i] = reinterpret_cast<void*>(tr.base + kHooks[i].original);
  int done = 0;
  for (; done < hooks; ++done) {
    if (!WriteGotSlot(tr.base + kHooks[done].got, kWrappers[done])) break;
  }
  if (done != hooks) {
    const int saved_errno = errno;
    while (done > 0) {
      --done;
      WriteGotSlot(tr.base + kHooks[done].got, g_original[done]);
    }
    CHAIN_LOG("install: could not write the translator GOT (errno=%d); rolled back, chainer "
              "not installed", saved_errno);
    return 0;
  }
  // Our own fork handlers; the companion's guard, where it is active, takes the
  // chain lock first and these then stand back.
  pthread_atfork(&AtforkPrepare, &AtforkParent, &AtforkChild);
  __atomic_store_n(&g_installed, 1, __ATOMIC_RELEASE);
  CHAIN_LOG("install: ok pid=%d base=%p index=%s hooks=%d (forwarding until a process is enabled)",
            static_cast<int>(getpid()), reinterpret_cast<void*>(tr.base),
            style == modavd_chain::kIndexB2 ? "b2" : "stock", hooks);
  return 1;
}

extern "C" __attribute__((visibility("default"))) int modavd_chain_on_initialize(
    const char* package) {
  if (__atomic_load_n(&g_installed, __ATOMIC_ACQUIRE) == 0 || package == nullptr) return 0;
  if (Active()) return 1;  // inherited: an app-zygote child, or a second initialize()
  if (!PropIsOne("modavd.chain")) return 0;
  char targets[PROP_VALUE_MAX] = {};
  if (__system_property_get("modavd.chain.target", targets) <= 0 || !OnList(targets, package)) {
    return 0;
  }
  int stage = PropInt("modavd.chain.stage", 0, 0, 3);
  if (stage > kMaxStage) stage = kMaxStage;
  g_verify = PropIsOne("modavd.chain.verify") ? 1 : 0;
  g_stats_sec = PropInt("modavd.chain.stats_sec", 0, 0, 3600);
  g_pid = KernelPid();
  g_lock = 0;
  g_fork_holder = 0;
  g_fork_own = 0;
  g_fork_mark = nullptr;
  void* mark = mmap(nullptr, 0x1000, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  if (mark != MAP_FAILED) {
    if (madvise(mark, 0x1000, MADV_WIPEONFORK) == 0) {
      g_fork_mark = static_cast<int*>(mark);
      *g_fork_mark = kMarkOwned;
    } else {
      munmap(mark, 0x1000);
    }
  }

  uint64_t stub_bytes = 0;
  if (stage >= 2) stub_bytes = static_cast<uint64_t>(kMaxTargets) * modavd_chain::kStubLen;
  const int window_mb = PropInt("modavd.chain.window_mb", kDefaultWindowMb, kMinWindowMb,
                                kMaxWindowMb);
  if (stage >= 1) {
    if (ReserveWindow(window_mb, stub_bytes)) {
      __atomic_store_n(&g_window_on, 1, __ATOMIC_RELEASE);
    } else {
      CHAIN_LOG("enable: could not reserve a %d MiB window (errno=%d); falling back to stage 0",
                window_mb, errno);
      stage = 0;
    }
  }
  if (stage >= 2 &&
      mprotect(reinterpret_cast<void*>(g_window.code_end), stub_bytes,
               PROT_READ | PROT_WRITE | PROT_EXEC) != 0) {
    CHAIN_LOG("enable: stub area cannot be made executable (errno=%d); falling back to stage 1",
              errno);
    stage = 1;
  }

  // The tables: address space now, pages as they are used.
  const size_t arena_bytes = Chainer::ArenaBytes(kMaxTargets, kMaxSites);
  void* arena = mmap(nullptr, arena_bytes, PROT_READ | PROT_WRITE,
                     MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
  modavd_chain::CoreConfig cfg;
  cfg.mode = stage >= 3 ? modavd_chain::kModeLink
                        : stage == 2 ? modavd_chain::kModeRewrite : modavd_chain::kModeObserve;
  cfg.stubs = stage >= 2 ? reinterpret_cast<uint8_t*>(g_window.code_end) : nullptr;
  cfg.self_check = g_verify != 0;
  cfg.arena = static_cast<uint8_t*>(arena);
  cfg.arena_size = arena_bytes;
  cfg.max_targets = kMaxTargets;
  cfg.max_sites = kMaxSites;
  if (stage >= 1) {
    cfg.window_begin = g_window.begin;
    cfg.window_end = g_window.code_end;
  }
  cfg.scan = g_scan;
  const bool core = arena != MAP_FAILED && g_core.Init(cfg);
  if (!core) {
    // Without tables there is nothing to rewrite with; the window may stay.
    if (arena != MAP_FAILED) munmap(arena, arena_bytes);
    CHAIN_LOG("enable: tables unavailable; counting only");
    if (stage > 1) stage = 1;
  }
  g_stage = stage;
  g_enabled_ms = NowMs();
  g_next_tick_ms = g_enabled_ms + 1000;
  g_next_stats_ms = g_enabled_ms + static_cast<int64_t>(g_stats_sec) * 1000;
  __atomic_store_n(&g_core_on, core ? 1 : 0, __ATOMIC_RELEASE);
  __atomic_store_n(&g_active, 1, __ATOMIC_RELEASE);
  CHAIN_LOG("enable: pid=%d pkg=%s stage=%d verify=%d stats_sec=%d tables=%d window=%p+%lluM "
            "code_end=%p",
            g_pid, package, stage, g_verify, g_stats_sec, core ? 1 : 0,
            reinterpret_cast<void*>(g_window.begin),
            static_cast<unsigned long long>((g_window.end - g_window.begin) >> 20),
            reinterpret_cast<void*>(g_window.code_end));
  return 1;
}

extern "C" __attribute__((visibility("default"))) void modavd_chain_pre_zygote_fork(void) {
  if (!Active() || !CoreOn()) return;
  // Conservative (design.md 8.3 point 6, kept after verify.md corrected its
  // reason): children of an app-zygote run without chaining.
  Lock();
  g_core.DisableAll(modavd_chain::kDisabledPreZygoteFork);
  Unlock();
}

extern "C" __attribute__((visibility("hidden"))) int modavd_chain_fork_trylock(void) {
  if (!Active()) return 1;
  if (!OwnProcess()) AdoptUnknownFork();
  if (!RawTryLock()) return 0;
  g_fork_own = 0;
  __atomic_store_n(&g_fork_holder, KernelTid(), __ATOMIC_RELEASE);
  return 1;
}

extern "C" __attribute__((visibility("hidden"))) void modavd_chain_fork_unlock(void) {
  // Parent: only the thread that took it. Child: whoever is left is that thread.
  if (!Active() || g_fork_own != 0 || __atomic_load_n(&g_fork_holder, __ATOMIC_ACQUIRE) == 0) {
    return;
  }
  const bool child = !OwnProcess();
  if (!child && __atomic_load_n(&g_fork_holder, __ATOMIC_ACQUIRE) != KernelTid()) return;
  if (child) SettleAfterGuardedFork();
  __atomic_store_n(&g_fork_holder, 0, __ATOMIC_RELEASE);
  Unlock();
}
