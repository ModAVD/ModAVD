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
//     lock is taken while it is held; asynchronous signals are blocked while it is
//     held, so a handler on this thread can never wait for it (review-conc C5);
//   - the hooks do not allocate and do not log per event: they bump counters, and
//     at most once a second the publication hook, on its way out and holding
//     nothing, polls the kill switch and prints the summary line (there is no
//     timer thread: an extra thread in a zygote-like process hangs its next fork);
//   - the invalidation hook takes the chain lock only when a target was ever
//     recorded on the guest pages it can reach (chain_invalidate.h); otherwise it
//     costs a few loads and one compare-and-swap, no lock, no system call;
//   - no thread-local storage (this library is dlopen()ed).
//
// The translator is a closed binary: only offsets into it, and hashes of the few
// bytes the install checks compare (chain_probe.h), are recorded.

#include <android/log.h>
#include <cpuid.h>
#include <elf.h>
#include <errno.h>
#include <link.h>
#include <linux/futex.h>
#include <linux/membarrier.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <sys/system_properties.h>
#include <time.h>
#include <unistd.h>

#include "chain_api.h"
#include "chain_config.h"
#include "chain_invalidate.h"
#include "chain_lock.h"
#include "chain_probe.h"
#include "chain_publish.h"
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
// The values a dispatch slot holds while its region cannot be entered: the
// translator keeps them in two variables (kEntryTranslating, kEntryInvalidating),
// set by its constructors to its exported entry stubs.
constexpr uintptr_t kEntryTranslatingVar = 0x241d10;
constexpr uintptr_t kEntryInvalidatingVar = 0x241d20;
constexpr uintptr_t kEntryTranslatingStub = 0x208fd0;   // ndk_translation_entry_Translating
constexpr uintptr_t kEntryInvalidatingStub = 0x208ff0;  // ndk_translation_entry_Invalidating
// chain_probe.h checks every one of these against the mapped library.

constexpr uint32_t kMaxTargets = 1u << 19;
constexpr uint32_t kMaxSites = 1u << 21;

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
int g_core_on = 0;  // the tables are usable (and with them the chain lock)
Chainer g_core;
modavd_chain::Window g_window;
int g_window_on = 0;

// Counters the hooks bump without the chain lock.
struct HookCounters {
  uint64_t set_heavy, set_light, set_other, light_bytes;
  uint64_t set_unlocked;                   // publications that needed neither the chain lock nor BeforePublish()
  uint64_t pool_blocks, pool_bytes;        // blocks the default code pool asked for
  uint64_t detach;
  uint64_t win_blocks, win_fallback, win_mprotect_fail, win_detach_kept;
  uint64_t emit_calls, emit_mismatch, emit_table_full, lock_heavy;
  uint64_t foreign_tc;                     // a hook saw a TranslationCache that is not the instance
  uint64_t unknown_fork;
  uint64_t fork_gave_up;                   // our fork handler did not take the lock (review-conc C1)
  uint64_t sync_calls, sync_fail;          // membarrier SYNC_CORE after moves off heavy code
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
// The chain lock (chain_lock.h) on the real system.
// ---------------------------------------------------------------------------
struct RealOs {
  static int Tid() { return KernelTid(); }
  static int64_t NowNs() {
    timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return static_cast<int64_t>(ts.tv_sec) * 1000000000 + ts.tv_nsec;
  }
  static void Yield() { sched_yield(); }
  static void FutexWait(int* word, int expected) {
    syscall(SYS_futex, word, FUTEX_WAIT_PRIVATE, expected, nullptr, nullptr, 0);
  }
  static void FutexWake(int* word) { syscall(SYS_futex, word, FUTEX_WAKE_PRIVATE, 1, nullptr, nullptr, 0); }
};
modavd_chain::ChainLock<RealOs> g_cl;

// review-abi P2-2 / premises.md 3.5: after exits were moved off heavy code (an
// invalidation's first half, a late unlink, a disable), make every other thread
// of this process serialise before the caller returns, so none of them enters the
// old code again through an instruction it had already fetched. On AMD an aligned
// store alone is documented to be enough for the switch itself; this only closes
// the "already fetched" window. Registered at enable time; 0 = not available.
int g_sync_core = 0;

void SyncCores() {
  if (__atomic_load_n(&g_sync_core, __ATOMIC_RELAXED) == 0) return;
  const int saved_errno = errno;
  if (syscall(__NR_membarrier, MEMBARRIER_CMD_PRIVATE_EXPEDITED_SYNC_CORE, 0, 0) == 0) {
    Bump(&g_n.sync_calls);
  } else {
    Bump(&g_n.sync_fail);
  }
  errno = saved_errno;
}

bool CpuIsAmd() {
  unsigned a = 0, b = 0, c = 0, d = 0;
  if (__get_cpuid(0, &a, &b, &c, &d) == 0) return false;
  return b == 0x68747541 && d == 0x69746e65 && c == 0x444d4163;  // "AuthenticAMD"
}

// Holding the lock with nothing on this thread able to interrupt us: every signal
// that is not raised by our own instructions is blocked for the duration. Raw
// syscall, kernel-sized set, so bionic's reserved signals are covered too.
constexpr uint64_t kSyncSignals = (1ull << (SIGSEGV - 1)) | (1ull << (SIGBUS - 1)) |
                                  (1ull << (SIGILL - 1)) | (1ull << (SIGFPE - 1)) |
                                  (1ull << (SIGTRAP - 1)) | (1ull << (SIGABRT - 1));

// A fork child was recognised. Both callbacks below run inside the chain lock's own
// bookkeeping, where nothing may be logged: they leave a note, and the publication
// hook prints the "fork:" line (and, with stats on, the child's first "st" line) on
// its way out, holding nothing.
enum { kNoteGuardedChild = 1, kNoteAdoptedChild = 2 };
int g_note_fork = 0;      // one of the two above, 0 = nothing owed
int g_note_fork_dis = 0;  // the disable reason at that moment
int64_t g_next_tick_ms = 0;
int64_t g_next_stats_ms = 0;
int64_t g_stats_gap_ms = 0;

void NoteForkChild(int kind) {
  __atomic_store_n(&g_note_fork_dis, CoreOn() ? g_core.disable_reason() : 0, __ATOMIC_RELAXED);
  __atomic_store_n(&g_note_fork, kind, __ATOMIC_RELEASE);
  // Its own lines, soon: a child that lives for a second would otherwise never
  // print one.
  __atomic_store_n(&g_stats_gap_ms, 0, __ATOMIC_RELAXED);
  __atomic_store_n(&g_next_stats_ms, 0, __ATOMIC_RELAXED);
  __atomic_store_n(&g_next_tick_ms, 0, __ATOMIC_RELEASE);
}

void OnAdopt() {
  // A copy of our process that did not come through a fork handler holding the
  // lock (a guest clone() in a process the companion's guard is not installed
  // in): reset, send every exit back to its stub, stay off. If the copy caught the
  // parent inside its own DisableAll(), this finishes that walk (and keeps the
  // parent's reason).
  if (CoreOn()) g_core.DisableAll(modavd_chain::kDisabledUnknownFork);
  Bump(&g_n.unknown_fork);
  NoteForkChild(kNoteAdoptedChild);
}

void OnSettle() {
  if (CoreOn() && g_core.invalidations_in_flight() != 0) g_core.ReconcileAfterFork();
  NoteForkChild(kNoteGuardedChild);
}

class Held {
 public:
  Held() {
    Block();
    g_cl.Lock(&OnAdopt);
    held_ = true;
    unlinks_ = g_core.unlink_writes();
  }
  // For the line printed when the process exits: never waits for long and never
  // adopts. held() says whether the tables may be read.
  struct AtExitTag {};
  explicit Held(AtExitTag) {
    Block();
    for (int i = 0; i < 200 && !held_ && g_cl.OwnProcess(); ++i) {
      held_ = g_cl.RawTryLock();
      if (!held_) sched_yield();
    }
    if (held_) unlinks_ = g_core.unlink_writes();
  }
  ~Held() {
    bool moved = false;
    if (held_) {
      moved = g_core.unlink_writes() != unlinks_;
      g_cl.Unlock();
    }
    syscall(SYS_rt_sigprocmask, SIG_SETMASK, &saved_, nullptr, sizeof(uint64_t));
    if (moved) SyncCores();
  }
  Held(const Held&) = delete;
  Held& operator=(const Held&) = delete;
  bool held() const { return held_; }

 private:
  void Block() {
    const uint64_t block = ~kSyncSignals;
    syscall(SYS_rt_sigprocmask, SIG_BLOCK, &block, &saved_, sizeof(uint64_t));
  }
  uint64_t saved_ = 0;
  uint64_t unlinks_ = 0;
  bool held_ = false;
};

void AtforkPrepare() {
  if (!Active() || !CoreOn()) return;
  const modavd_chain::PrepareResult r = g_cl.PrepareFork(&OnAdopt);
  if (r == modavd_chain::PrepareResult::kOtherForking ||
      r == modavd_chain::PrepareResult::kTimedOut) {
    Bump(&g_n.fork_gave_up);  // the child adopts and stays off; the parent is unaffected
  }
}
void AtforkParent() {
  if (!Active() || !CoreOn()) return;
  g_cl.ParentAfterFork();
}
void AtforkChild() {
  if (!Active() || !CoreOn()) return;
  g_cl.ChildAfterFork(&OnSettle);
}

// ---------------------------------------------------------------------------
// Properties.
// ---------------------------------------------------------------------------
bool PropGet(const char* name, char value[PROP_VALUE_MAX]) {
  value[0] = '\0';
  return __system_property_get(name, value) > 0;
}
bool PropIsOne(const char* name) {
  char value[PROP_VALUE_MAX];
  return PropGet(name, value) && modavd_chain::IsOne(value);
}
int PropInt(const char* name, int fallback, int lo, int hi) {
  char value[PROP_VALUE_MAX];
  return modavd_chain::IntFromProperty(PropGet(name, value) ? value : nullptr, fallback, lo, hi);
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
// since its last publication. No TLS, so a small table keyed by tid. The count
// covers every caller of EmitDirectDispatch (light tier and EmitSyscall too); it
// is compared only at heavy publications and only counted, never acted on.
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
// The once-a-second chores, run by the publication hook when it finds them due,
// on its way out.
// ---------------------------------------------------------------------------
int64_t g_enabled_ms = 0;
// The first summary lines come early (a quarter of a second after the process was
// enabled, then at twice the gap each time) until the gap reaches
// modavd.chain.stats_sec: a process that lives for a second still leaves a line.
constexpr int64_t kFirstStatsGapMs = 250;

int64_t NowMs() {
  timespec ts;
  clock_gettime(CLOCK_MONOTONIC_COARSE, &ts);
  return static_cast<int64_t>(ts.tv_sec) * 1000 + ts.tv_nsec / 1000000;
}

// at_exit: 0 for the periodic line; 1 when the process is exiting (the line then
// ends in exit=1, or exit=2 when the tables could not be read without waiting and
// the fields that come from them are 0).
void LogStats(int64_t now, int at_exit) {
  modavd_chain::Counters c;
  bool disabled = false;
  int reason = 0;
  if (CoreOn()) {
    if (at_exit == 0) {
      Held held;
      c = g_core.Snapshot();
      disabled = g_core.disabled();
      reason = g_core.disable_reason();
    } else {
      Held held{Held::AtExitTag()};
      if (held.held()) {
        c = g_core.Snapshot();
        disabled = g_core.disabled();
        reason = g_core.disable_reason();
      } else {
        at_exit = 2;
      }
    }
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
      " ftc=%llu ufork=%llu fgu=%llu live=%llu sync=%llu/%llu padw=%llu untr=%llu"
      " invf=%llu/%llu invr=%llu/%llu/%llu/%llu/%llu mgs=%llu pubf=%llu%s",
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
      (unsigned long long)Peek(&g_n.foreign_tc), (unsigned long long)Peek(&g_n.unknown_fork),
      (unsigned long long)Peek(&g_n.fork_gave_up), (unsigned long long)c.published_live,
      (unsigned long long)Peek(&g_n.sync_calls), (unsigned long long)Peek(&g_n.sync_fail),
      (unsigned long long)c.pad_writes, (unsigned long long)c.inv_untracked,
      (unsigned long long)c.inv_fast, (unsigned long long)c.inv_fast_escalated,
      (unsigned long long)c.inv_refused_range, (unsigned long long)c.inv_refused_pages,
      (unsigned long long)c.inv_refused_bit, (unsigned long long)c.inv_refused_tickets,
      (unsigned long long)c.inv_refused_unadopted,
      (unsigned long long)c.max_guest_seen, (unsigned long long)Peek(&g_n.set_unlocked),
      at_exit == 0 ? "" : (at_exit == 1 ? " exit=1" : " exit=2"));
}

// The line a recognised fork child owes (see NoteForkChild). Holding nothing.
void FlushNotes() {
  if (__atomic_load_n(&g_note_fork, __ATOMIC_ACQUIRE) == 0) return;
  const int kind = __atomic_exchange_n(&g_note_fork, 0, __ATOMIC_ACQ_REL);
  if (kind == 0) return;
  const int saved_errno = errno;
  // guarded=1: the fork went through a handler that held the chain lock (the
  // companion's guard or our own atfork handler); the tables are a consistent copy
  // and chaining goes on. guarded=0: it did not; this process took the state over
  // by turning chaining off (dis=6; its parent's reason if one was already set).
  CHAIN_LOG("fork: pid=%d ppid=%d guarded=%d dis=%d ufork=%llu fgu=%llu stage=%d",
            KernelPid(), static_cast<int>(syscall(SYS_getppid)),
            kind == kNoteGuardedChild ? 1 : 0, __atomic_load_n(&g_note_fork_dis, __ATOMIC_RELAXED),
            (unsigned long long)Peek(&g_n.unknown_fork), (unsigned long long)Peek(&g_n.fork_gave_up),
            g_stage);
  errno = saved_errno;
}

// Called only by the publication hook, holding nothing (review-conc C6: not from
// the invalidation hook, whose callers may hold the translator's mapping lock).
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
    Held held;
    if (reason != 0 && !g_core.disabled()) g_core.DisableAll(reason);
    if (g_verify != 0) {
      g_core.NoteMaxGuestSize(
          __atomic_load_n(reinterpret_cast<const uint64_t*>(g_tc + kTcMaxGuestSize), __ATOMIC_ACQUIRE));
      g_core.Audit(4096);
    }
  }
  if (g_stats_sec > 0) {
    const int64_t full_gap = static_cast<int64_t>(g_stats_sec) * 1000;
    if (now >= __atomic_load_n(&g_next_stats_ms, __ATOMIC_RELAXED)) {
      const int64_t gap = modavd_chain::NextStatsGapMs(
          __atomic_load_n(&g_stats_gap_ms, __ATOMIC_RELAXED), kFirstStatsGapMs, full_gap);
      __atomic_store_n(&g_stats_gap_ms, gap, __ATOMIC_RELAXED);
      __atomic_store_n(&g_next_stats_ms, now + gap, __ATOMIC_RELAXED);
      LogStats(now, 0);
    }
    // While the lines are still closer together than a second, look again in time
    // for the next one.
    const int64_t next_stats = __atomic_load_n(&g_next_stats_ms, __ATOMIC_RELAXED);
    if (next_stats < now + 1000) {
      __atomic_store_n(&g_next_tick_ms, next_stats > now ? next_stats : now + 1, __ATOMIC_RELEASE);
    }
  }
  errno = saved_errno;
}

// exit() in this process (a Java System.exit, a host library calling exit): the
// last summary line. A process that ends in the guest's _exit, or is killed, never
// gets here; the early lines above are what such a process leaves.
void AtExit() {
  if (!Active()) return;
  FlushNotes();
  if (g_stats_sec > 0) LogStats(NowMs(), 1);
}

// ---------------------------------------------------------------------------
// The wrappers.
// ---------------------------------------------------------------------------
// chain_publish.h on the real system. The caller saves and restores errno.
struct PublishEnv {
  bool OwnProcess() { return g_cl.OwnProcess(); }
  uint64_t MaxGuestSize() {
    return __atomic_load_n(reinterpret_cast<const uint64_t*>(g_tc + kTcMaxGuestSize), __ATOMIC_ACQUIRE);
  }
  bool DisablePending() { return __atomic_load_n(&g_pending_disable, __ATOMIC_ACQUIRE) != 0; }
  int TakePendingDisable() { return __atomic_exchange_n(&g_pending_disable, 0, __ATOMIC_ACQ_REL); }
  template <class F>
  void Locked(F f) {
    Held held;
    f();
  }
};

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
    // chain_publish.h: a region that is not heavy takes the chain lock only when
    // its pc has a record holding heavy code; a heavy one is scanned before the
    // lock and recorded and rewritten under it.
    PublishEnv env;
    const modavd_chain::PublishFront front =
        modavd_chain::PublishBefore(&g_core, &env, pc, slot, host, code.size, heavy);
    if (!front.locked) Bump(&g_n.set_unlocked);
    // Counted, not acted on: a pc below 4 GiB gets a shorter exit the scanner does
    // not accept, so a difference alone is not proof of anything.
    if (heavy && counting && !front.disabled && emitted != front.accepted) Bump(&g_n.emit_mismatch);
    errno = saved_errno;
  }
  original(tc, pc, entry, guest_size, kind, code);
  if (core && heavy) {
    const int saved_errno = errno;
    {
      Held held;
      // The widening the lock-free front of the invalidation hook uses must cover
      // this region before anything is linked to it (chain_table.h). The
      // translator has folded guest_size into its max_guest_size_ by now; pass
      // whichever is larger.
      const uint64_t translator_max =
          __atomic_load_n(reinterpret_cast<const uint64_t*>(g_tc + kTcMaxGuestSize), __ATOMIC_ACQUIRE);
      g_core.AfterPublish(pc, slot, host, true,
                          translator_max > guest_size ? translator_max : guest_size);
    }
    errno = saved_errno;
  }
  FlushNotes();
  Tick();
}

// chain_invalidate.h on the real system. Locked(): errno comes out as it went in
// (the lock's system calls are ours, not the translator's).
struct InvalidateEnv {
  void* tc;
  uint64_t start, end;
  bool OwnProcess() { return g_cl.OwnProcess(); }
  uint64_t MaxGuestSize() {
    return __atomic_load_n(reinterpret_cast<const uint64_t*>(g_tc + kTcMaxGuestSize), __ATOMIC_ACQUIRE);
  }
  void Original() { reinterpret_cast<InvalidateFn>(g_original[kHookInvalidate])(tc, start, end); }
  template <class F>
  void Locked(F f) {
    const int saved_errno = errno;
    {
      Held held;
      f();
    }
    errno = saved_errno;
  }
};

// No logging and no Tick() in here: the callers may hold the translator's mapping
// lock (review-conc C6).
void WrapInvalidateGuestRange(void* tc, uint64_t start, uint64_t end) {
  if (!Active() || !CoreOn() || reinterpret_cast<uintptr_t>(tc) != g_tc) {
    reinterpret_cast<InvalidateFn>(g_original[kHookInvalidate])(tc, start, end);
    return;
  }
  InvalidateEnv env{tc, start, end};
  modavd_chain::InvalidateAround(&g_core, &env, start, end);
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
// to leave the heavy state on a path the hooks do not bracket. (rdi = this, rsi =
// the entry, kind at +0x10, new entries start at kind 0: review-abi 1.2 / 1.3.)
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
  // Readable PT_LOAD ranges, as offsets from base, for the layout probes.
  struct Seg {
    uintptr_t begin, end;
  } segs[8] = {};
  int n_segs = 0;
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
    if (ph.p_type == PT_LOAD && (ph.p_flags & PF_R) != 0 && out->n_segs < 8) {
      out->segs[out->n_segs++] = {ph.p_vaddr, ph.p_vaddr + ph.p_filesz};
    }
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

// The page size from the system, and refuse a slot that straddles two pages (as
// the companion's PatchOneGotSlot does; review-abi P3-5).
bool WriteGotSlot(uintptr_t slot, void* value) {
  const long ps = sysconf(_SC_PAGESIZE);
  const uintptr_t page_size = ps > 0 ? static_cast<uintptr_t>(ps) : 0x1000;
  const uintptr_t page = slot & ~(page_size - 1);
  if (((slot + sizeof(void*) - 1) & ~(page_size - 1)) != page) return false;
  if (mprotect(reinterpret_cast<void*>(page), page_size, PROT_READ | PROT_WRITE) != 0) return false;
  __atomic_store_n(reinterpret_cast<void**>(slot), value, __ATOMIC_RELEASE);
  // The translator is BIND_NOW with RELRO: these pages are read-only once loaded.
  mprotect(reinterpret_cast<void*>(page), page_size, PROT_READ);
  return true;
}

// Reserves the window: address space only, nothing is committed and nothing is
// accessible until a block is handed out.
bool ReserveWindow(uint64_t total, uint64_t stub_bytes) {
  void* p = mmap(nullptr, total, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
  if (p == MAP_FAILED) return false;
  if (!g_window.Init(reinterpret_cast<uint64_t>(p), total, stub_bytes)) {
    munmap(p, total);
    return false;
  }
  return true;
}

const char* DowngradeText(unsigned bit) {
  switch (bit) {
    case modavd_chain::kDownNoWindow: return "the window could not be reserved";
    case modavd_chain::kDownStubsNotExec: return "the stub area cannot be made executable";
    case modavd_chain::kDownNoTables: return "table memory unavailable";
    case modavd_chain::kDownNoForkMark: return "no MADV_WIPEONFORK, fork children cannot be told apart";
    case modavd_chain::kDownNoEntryValues: return "the translator's translating/invalidating values are not the expected ones";
    case modavd_chain::kDownNoSyncCore: return "membarrier SYNC_CORE unavailable and the CPU is not AMD";
    default: return "?";
  }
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
  const modavd_chain::ProbeResult probe =
      modavd_chain::CheckTranslatorLayout([&tr](uint32_t vaddr, uint32_t len) -> const uint8_t* {
        for (int i = 0; i < tr.n_segs; ++i) {
          if (vaddr >= tr.segs[i].begin && vaddr + len <= tr.segs[i].end) {
            return reinterpret_cast<const uint8_t*>(tr.base + vaddr);
          }
        }
        return nullptr;
      });
  if (probe.style == modavd_chain::kIndexUnknown) {
    CHAIN_LOG("install: translator code at +0x%x is not what the wrappers assume (%s); "
              "chainer not installed", static_cast<unsigned>(probe.failed_vaddr),
              probe.failed != nullptr ? probe.failed : "?");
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
  g_index_style = probe.style;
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
  const int atfork_rc = pthread_atfork(&AtforkPrepare, &AtforkParent, &AtforkChild);
  __atomic_store_n(&g_installed, 1, __ATOMIC_RELEASE);
  CHAIN_LOG("install: ok pid=%d base=%p index=%s hooks=%d probes=%d atfork=%d "
            "(forwarding until a process is enabled)",
            static_cast<int>(getpid()), reinterpret_cast<void*>(tr.base),
            probe.style == modavd_chain::kIndexB2 ? "b2" : "stock", hooks,
            static_cast<int>(sizeof(modavd_chain::kLayoutProbes) / sizeof(modavd_chain::kLayoutProbes[0]) +
                             sizeof(modavd_chain::kIndexProbes) / sizeof(modavd_chain::kIndexProbes[0])),
            atfork_rc);
  if (atfork_rc != 0) {
    // Not fatal: a child of a host fork() then adopts the state and stays off.
    CHAIN_LOG("install: pthread_atfork failed (%d); fork children of enabled processes will "
              "run unchained", atfork_rc);
  }
  return 1;
}

extern "C" __attribute__((visibility("default"))) int modavd_chain_on_initialize(
    const char* package) {
  if (package == nullptr) return 0;
  if (__atomic_load_n(&g_installed, __ATOMIC_ACQUIRE) == 0) {
    // Say so where someone looking for this package's enable: line will look
    // (review-abi P3-4); the reason is in zygote's install: line.
    char targets[PROP_VALUE_MAX];
    if (PropIsOne("modavd.chain") && PropGet("modavd.chain.target", targets) &&
        modavd_chain::OnList(targets, package)) {
      CHAIN_LOG("enable: pkg=%s is a target but the chainer is not installed in this zygote "
                "(see its install: line, or restart zygote after setting modavd.chain=1); not enabled",
                package);
    }
    return 0;
  }
  if (Active()) return 1;  // inherited: an app-zygote child, or a second initialize()
  if (!PropIsOne("modavd.chain")) return 0;
  char targets[PROP_VALUE_MAX];
  if (!PropGet("modavd.chain.target", targets) || !modavd_chain::OnList(targets, package)) {
    return 0;
  }
  if (PropIsOne("modavd.chain.disable")) {
    // Left set from an earlier test: starting and stopping a second later would only
    // look like a failure (review-conc C10).
    CHAIN_LOG("enable: pkg=%s modavd.chain.disable=1; not enabled", package);
    return 0;
  }
  char stage_value[PROP_VALUE_MAX];
  bool bad_stage = false;
  const int requested =
      modavd_chain::StageFromProperty(PropGet("modavd.chain.stage", stage_value) ? stage_value : nullptr,
                                      &bad_stage);
  if (bad_stage) {
    CHAIN_LOG("enable: pkg=%s modavd.chain.stage='%s' is not 0..%d; using stage 0", package,
              stage_value, modavd_chain::kMaxStage);
  }
  g_verify = PropIsOne("modavd.chain.verify") ? 1 : 0;
  g_stats_sec = PropInt("modavd.chain.stats_sec", 0, 0, modavd_chain::kMaxStatsSec);
  // The way back to "every invalidation takes the lock": modavd.chain.fastinv=0.
  char fast_value[PROP_VALUE_MAX];
  const bool fast_inv =
      modavd_chain::IsNotZero(PropGet("modavd.chain.fastinv", fast_value) ? fast_value : nullptr);
  // And to "every publication takes the lock and is scanned under it": modavd.chain.fastpub=0.
  char fastpub_value[PROP_VALUE_MAX];
  const bool fast_pub = modavd_chain::IsNotZero(
      PropGet("modavd.chain.fastpub", fastpub_value) ? fastpub_value : nullptr);
  const int pid = KernelPid();

  // The fork mark first: without it nothing that needs the lock is set up.
  int* mark = nullptr;
  void* mark_page = mmap(nullptr, 0x1000, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  if (mark_page != MAP_FAILED) {
    if (madvise(mark_page, 0x1000, MADV_WIPEONFORK) == 0) {
      mark = static_cast<int*>(mark_page);
    } else {
      munmap(mark_page, 0x1000);
    }
  }
  g_cl.Reset(mark);

  modavd_chain::StageInputs in;
  in.requested = requested;
  in.fork_mark = mark != nullptr;
  // Stubs from stage 2 on; in verify mode at stage 3 an rcx pad per target as well,
  // right above them (review-abi P2-3). Everything follows from window_mb.
  const int window_mb = PropInt("modavd.chain.window_mb", modavd_chain::kDefaultWindowMb,
                                modavd_chain::kMinWindowMb, modavd_chain::kMaxWindowMb);
  const modavd_chain::WindowPlan plan =
      modavd_chain::PlanWindow(window_mb, requested, g_verify != 0, kMaxTargets);
  const uint64_t stub_bytes = plan.stub_bytes, pad_bytes = plan.pad_bytes;
  int window_errno = 0;
  if (requested >= 1) {
    in.window = ReserveWindow(plan.total_bytes, stub_bytes + pad_bytes);
    if (!in.window) window_errno = errno;
  }
  if (requested >= 2 && in.window) {
    in.stubs = mprotect(reinterpret_cast<void*>(g_window.code_end), stub_bytes + pad_bytes,
                        PROT_READ | PROT_WRITE | PROT_EXEC) == 0;
  }

  // The tables: address space now, pages as they are used.
  const size_t arena_bytes = Chainer::ArenaBytes(kMaxTargets, kMaxSites);
  void* arena = MAP_FAILED;
  if (in.fork_mark) {
    arena = mmap(nullptr, arena_bytes, PROT_READ | PROT_WRITE,
                 MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
  }
  in.tables = arena != MAP_FAILED;
  // review-conc C3: a region is rewritten only while its slot says one of these.
  const uint64_t translating = *reinterpret_cast<const uint64_t*>(g_base + kEntryTranslatingVar);
  const uint64_t invalidating = *reinterpret_cast<const uint64_t*>(g_base + kEntryInvalidatingVar);
  in.entry_values = translating == g_base + kEntryTranslatingStub &&
                    invalidating == g_base + kEntryInvalidatingStub;
  in.vendor_amd = CpuIsAmd();
  if (requested >= 3) {
    // Still single-threaded here; the registration is per process (mm).
    in.sync_core = syscall(__NR_membarrier, MEMBARRIER_CMD_REGISTER_PRIVATE_EXPEDITED_SYNC_CORE, 0, 0) == 0;
  }
  modavd_chain::StageDecision d = modavd_chain::DecideStage(in);
  bool core = false;
  if (d.tables) {
    modavd_chain::CoreConfig cfg;
    cfg.mode = d.stage >= 3 ? modavd_chain::kModeLink
                            : d.stage == 2 ? modavd_chain::kModeRewrite : modavd_chain::kModeObserve;
    cfg.stubs = d.stage >= 2 ? reinterpret_cast<uint8_t*>(g_window.code_end) : nullptr;
    cfg.pads = d.stage >= 3 && pad_bytes != 0
                   ? reinterpret_cast<uint8_t*>(g_window.code_end + stub_bytes)
                   : nullptr;
    cfg.self_check = g_verify != 0;
    cfg.fast_invalidate = fast_inv;
    cfg.fast_publish = fast_pub;
    cfg.slot_translating = translating;
    cfg.slot_invalidating = invalidating;
    cfg.arena = static_cast<uint8_t*>(arena);
    cfg.arena_size = arena_bytes;
    cfg.max_targets = kMaxTargets;
    cfg.max_sites = kMaxSites;
    if (in.window) {
      cfg.window_begin = g_window.begin;
      cfg.window_end = g_window.code_end;
    }
    cfg.scan = g_scan;
    core = g_core.Init(cfg);
    if (!core) {
      in.tables = false;
      d = modavd_chain::DecideStage(in);
    }
  }
  if (!core && arena != MAP_FAILED) munmap(arena, arena_bytes);
  for (unsigned bit = 1; bit != 0 && bit <= d.downgrades; bit <<= 1) {
    if ((d.downgrades & bit) == 0) continue;
    CHAIN_LOG("enable: pkg=%s %s (errno=%d); asked for stage %d, running at stage %d%s", package,
              DowngradeText(bit), bit == modavd_chain::kDownNoWindow ? window_errno : 0, requested,
              d.stage, core ? "" : ", counting only");
  }
  g_stage = d.stage;
  g_enabled_ms = NowMs();
  g_stats_gap_ms = 0;
  g_next_stats_ms = g_enabled_ms +
                    modavd_chain::NextStatsGapMs(0, kFirstStatsGapMs,
                                                 static_cast<int64_t>(g_stats_sec) * 1000);
  g_next_tick_ms = g_stats_sec > 0 ? g_next_stats_ms : g_enabled_ms + 1000;
  __atomic_store_n(&g_sync_core, d.stage >= 3 && in.sync_core ? 1 : 0, __ATOMIC_RELEASE);
  __atomic_store_n(&g_window_on, in.window && d.stage >= 1 ? 1 : 0, __ATOMIC_RELEASE);
  __atomic_store_n(&g_core_on, core ? 1 : 0, __ATOMIC_RELEASE);
  __atomic_store_n(&g_active, 1, __ATOMIC_RELEASE);
  // The last summary line, for the exits that go through exit() (see AtExit).
  const int atexit_rc = g_stats_sec > 0 ? atexit(&AtExit) : 0;
  CHAIN_LOG("enable: pid=%d pkg=%s stage=%d verify=%d stats_sec=%d tables=%d mark=%d "
            "sync_core=%d amd=%d rcx_pads=%d window=%p+%lluM code_end=%p fastinv=%d fastpub=%d "
            "atexit=%d",
            pid, package, d.stage, g_verify, g_stats_sec, core ? 1 : 0, mark != nullptr ? 1 : 0,
            g_sync_core, in.vendor_amd ? 1 : 0, d.stage >= 3 && pad_bytes != 0 ? 1 : 0,
            reinterpret_cast<void*>(g_window.begin),
            static_cast<unsigned long long>((g_window.end - g_window.begin) >> 20),
            reinterpret_cast<void*>(g_window.code_end), core && fast_inv ? 1 : 0,
            core && fast_pub ? 1 : 0, atexit_rc);
  return 1;
}

extern "C" __attribute__((visibility("default"))) void modavd_chain_pre_zygote_fork(void) {
  if (!Active() || !CoreOn()) return;
  // Conservative (design.md 8.3 point 6, kept after verify.md corrected its
  // reason): children of an app-zygote run without chaining.
  Held held;
  g_core.DisableAll(modavd_chain::kDisabledPreZygoteFork);
}

extern "C" __attribute__((visibility("hidden"))) int modavd_chain_fork_trylock(void) {
  if (!Active() || !CoreOn()) return 1;  // nothing to hold
  return g_cl.GuardTryLock(&OnAdopt) ? 1 : 0;
}

extern "C" __attribute__((visibility("hidden"))) void modavd_chain_fork_unlock(void) {
  if (!Active() || !CoreOn()) return;
  g_cl.GuardUnlock(&OnSettle);
}
