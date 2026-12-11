/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Replay: the jobs a manifest turns into, who takes which, and how the background
// workers stop at a region boundary when the process is about to fork.
//
// One job per manifest entry:
//   - an entry that only ever reached the light tier -> a light job
//     (TranslateRegionAtFirstGear); off with modavd.pt.light=0;
//   - an entry that reached the heavy tier -> a heavy job: light first if the pc has
//     no translation yet, then the translator's own gear-up sequence. Keyed by the
//     entry's first appearance (default) or by its first heavy appearance.
// A module's jobs become claimable once the module is found mapped with the
// recorded identity (MapModule) AND some thread has published a translation inside
// its executable segments (the module has run, so the guest linker is done with it).
// Workers take the claimable job with the smallest key over all ready modules.
//
// Concurrency:
//   - the publication hook (any thread) calls ObservePublish: lock-free, no system
//     call; it moves a module from mapped to ready, and marks a pending job "taken by
//     the game" when the game publishes that pc at the job's tier first;
//   - workers claim under the plan mutex (only workers take it; it is never held
//     across a call into the translator);
//   - fork: Paused() is checked between jobs; a worker announces busy[w] (seq_cst)
//     before it checks Paused() (seq_cst), and the forking thread sets the pause
//     before it reads busy[] (BeginForkPause / WaitIdle): one of the two always sees
//     the other, so once WaitIdle returns true no worker is inside the translator and
//     none will enter it until EndForkPause. How long a fork waits: ForkGate below.
//
// Pure: the OS is a template parameter (Env); plan_test.cc runs it with fakes.
#ifndef MODAVD_BRIDGE_PRETRANS_PT_PLAN_H_
#define MODAVD_BRIDGE_PRETRANS_PT_PLAN_H_

#include <stddef.h>
#include <stdint.h>

#include "pt_format.h"
#include "pt_modules.h"
#include "pt_record.h"

namespace modavd_pt {

constexpr int kMaxWorkers = 4;
constexpr uint32_t kKindNoExec = 6;  // what the translator publishes for non-executable code

enum ModState : uint32_t {
  kModWaiting = 0,  // not seen mapped yet
  kModMapped = 1,   // mapped with the recorded identity, has not run yet
  kModReady = 2,    // has run: its jobs are claimable
  kModGone = 3,     // given up (not found in time, identity mismatch, a job saw it unmapped)
};

enum JobKind : uint8_t { kJobLight = 0, kJobHeavy = 1 };

enum JobState : uint8_t {
  kJobPending = 0,
  kJobClaimed = 1,
  kJobDone = 2,      // a worker published it
  kJobGame = 3,      // the game published it at the job's tier before a worker claimed it
  kJobSkipped = 4,   // a worker tried and the translator had nothing to do / refused
};

enum Outcome {
  kOutDone = 0,     // published by the worker at the job's tier
  kOutAlready,      // translator had it already (or another thread was on it)
  kOutNotExec,      // not executable guest code any more: the module is given up
  kOutFail,         // anything else (counted, not acted on)
};

struct Job {
  uint64_t pc;      // absolute; valid once the module is mapped
  uint32_t offset;  // ELF vaddr
  uint32_t key;     // claim order within the whole plan
  uint8_t kind;     // JobKind
  uint8_t state;    // JobState, atomic
  uint16_t module;
};

struct PlanModule {
  ModuleId id;
  uint32_t first, count;  // jobs[first, first + count), sorted by key
  uint32_t cursor;        // next unclaimed, under the plan mutex
  uint32_t state;         // ModState, atomic
  uint32_t unlisted;      // not on modavd.pt.modules: no jobs, gone from the start
  int n_exec;
  uint64_t exec_begin[kMaxExecSegs], exec_end[kMaxExecSegs];
  uint64_t load_bias;
};

// Counters; all atomic, relaxed.
struct PlanCounters {
  uint64_t jobs_light, jobs_heavy;     // in the plan
  uint64_t done_light, done_heavy;     // published by a worker
  uint64_t game_light, game_heavy;     // the game got there first (job then skipped)
  uint64_t game_light_of_heavy;        // the game translated the light tier of a heavy job first
  uint64_t already_light, already_heavy;  // a worker found nothing to do
  uint64_t notexec, fail;
  uint64_t skipped_gone;               // jobs never run because their module went away
  uint64_t modules_mapped, modules_ready, modules_gone, modules_mismatch;
  uint64_t modules_unlisted;           // in the manifest, not on modavd.pt.modules (no jobs)
  uint64_t dup_pc;                     // manifest pcs that appeared twice (second dropped)
  uint64_t pauses, pause_timeouts;
};

enum ClaimResult { kClaimJob, kClaimWait, kClaimPaused, kClaimStop };

class Plan {
 public:
  struct Options {
    bool light = true;          // light jobs for light-only entries
    bool heavy = true;          // heavy jobs for heavy entries
    bool heavy_at_gearup = false;  // key heavy jobs by heavy_seq instead of first_seq
    // modavd.pt.modules (nullptr: all): a manifest module that cannot be on it
    // (ModuleIdMayBeListed) gets no jobs.
    const char* modules = nullptr;
  };

  // Turns a parsed manifest into jobs. jobs: capacity >= m.n_entries.
  // hash_keys / hash_vals: n_slots entries, n_slots a power of two >= 2 * jobs, zeroed.
  bool Build(const Manifest& m, const Options& opt, Job* jobs, uint32_t job_cap,
             uint64_t* hash_keys, uint32_t* hash_vals, uint32_t n_slots);

  int n_modules() const { return n_modules_; }
  const PlanModule& module(int i) const { return mod_[i]; }
  uint32_t n_jobs() const { return n_jobs_; }
  const Job& job(uint32_t i) const { return jobs_[i]; }
  uint32_t module_state(int i) const { return __atomic_load_n(&mod_[i].state, __ATOMIC_ACQUIRE); }

  // Control thread: module i of the manifest is mapped now as `now` (identity
  // already checked by the caller). Fills the absolute pcs, publishes them to the
  // hash, then marks the module mapped. Returns false (and gives the module up)
  // when the recorded extent does not fit the mapped one.
  bool MapModule(int i, const Module& now);
  // Control thread: give up module i (not found in time, identity mismatch).
  void GiveUp(int i, bool mismatch);
  // Control thread: no more modules will be mapped (scan window over).
  void CloseScan() { __atomic_store_n(&scan_closed_, 1u, __ATOMIC_RELEASE); BumpGen(); }
  // Anyone: everyone stops at the next job boundary.
  void Stop() { __atomic_store_n(&stop_, 1u, __ATOMIC_RELEASE); BumpGen(); }
  bool stopped() const { return __atomic_load_n(&stop_, __ATOMIC_ACQUIRE) != 0; }

  // Workers' stacks, so the hook can tell a worker's own publication from the game's
  // without a system call. Set before the worker runs.
  void SetWorkerStack(int w, uint64_t lo, uint64_t hi) {
    __atomic_store_n(&stack_lo_[w], lo, __ATOMIC_RELAXED);
    __atomic_store_n(&stack_hi_[w], hi, __ATOMIC_RELEASE);
  }
  int WorkerOfStack(uint64_t sp) const {
    for (int w = 0; w < kMaxWorkers; ++w) {
      const uint64_t hi = __atomic_load_n(&stack_hi_[w], __ATOMIC_ACQUIRE);
      if (hi != 0 && sp < hi && sp >= __atomic_load_n(&stack_lo_[w], __ATOMIC_RELAXED)) return w;
    }
    return -1;
  }

  // The publication hook. sp: an address on the publishing thread's stack.
  // Returns true when a module became ready (the caller wakes the workers).
  bool ObservePublish(uint64_t pc, uint32_t kind, uint64_t sp);

  // --- workers ---
  // last_kind_[w]: what this worker's own last call published (set by the hook on
  // the worker's thread). kNone when nothing.
  static constexpr uint32_t kNone = 0xffffffffu;
  void ResetPublished(int w) { last_kind_[w] = kNone; }
  uint32_t Published(int w) const { return last_kind_[w]; }

  template <class Env>
  ClaimResult Claim(Env* env, int w, uint32_t* job);
  template <class Env>
  void Finish(Env* env, int w, uint32_t job, Outcome out);

  // --- fork ---
  void BeginForkPause() {
    __atomic_fetch_add(&fork_pause_, 1u, __ATOMIC_SEQ_CST);
    __atomic_fetch_add(&c_.pauses, 1u, __ATOMIC_RELAXED);
  }
  void EndForkPause() {
    __atomic_fetch_sub(&fork_pause_, 1u, __ATOMIC_SEQ_CST);
    BumpGen();
  }
  // A pause that ends by itself (the fork guard's attempts have no "after" hook).
  void PauseUntil(int64_t until_ns) {
    int64_t cur = __atomic_load_n(&pause_until_, __ATOMIC_RELAXED);
    while (cur < until_ns && !__atomic_compare_exchange_n(&pause_until_, &cur, until_ns, true,
                                                          __ATOMIC_SEQ_CST, __ATOMIC_RELAXED)) {
    }
    __atomic_thread_fence(__ATOMIC_SEQ_CST);
  }
  void EndTimedPause() {
    __atomic_store_n(&pause_until_, int64_t{0}, __ATOMIC_SEQ_CST);
    BumpGen();
  }
  bool Paused(int64_t now_ns) const {
    return __atomic_load_n(&fork_pause_, __ATOMIC_SEQ_CST) != 0 ||
           now_ns < __atomic_load_n(&pause_until_, __ATOMIC_SEQ_CST);
  }
  bool AnyBusy() const {
    for (int w = 0; w < kMaxWorkers; ++w) {
      if (__atomic_load_n(&busy_[w], __ATOMIC_SEQ_CST) != 0) return true;
    }
    return false;
  }
  // For a log line: a worker inside a job and the job it took, or -1.
  int64_t BusyJob(int* worker) const {
    for (int w = 0; w < kMaxWorkers; ++w) {
      if (__atomic_load_n(&busy_[w], __ATOMIC_SEQ_CST) != 0) {
        *worker = w;
        return __atomic_load_n(&cur_job_[w], __ATOMIC_RELAXED);
      }
    }
    *worker = -1;
    return -1;
  }
  // Waits (bounded) until no worker is inside a job. True when idle.
  template <class Env>
  bool WaitIdle(Env* env, int64_t deadline_ns) {
    while (AnyBusy()) {
      if (env->NowNs() >= deadline_ns) {
        __atomic_fetch_add(&c_.pause_timeouts, 1u, __ATOMIC_RELAXED);
        return false;
      }
      env->Relax();
    }
    return true;
  }

  // The word workers wait on (futex) and the hook / control thread bump.
  uint32_t* gen_word() { return &gen_; }
  uint32_t gen() const { return __atomic_load_n(&gen_, __ATOMIC_ACQUIRE); }
  void BumpGen() { __atomic_fetch_add(&gen_, 1u, __ATOMIC_RELEASE); }

  const PlanCounters& counters() const { return c_; }
  // Modules mapped and not yet ready: the hook's fast exit when 0.
  uint32_t mapped_waiting() const { return __atomic_load_n(&mapped_waiting_, __ATOMIC_ACQUIRE); }
  uint64_t Count(const uint64_t* field) const { return __atomic_load_n(field, __ATOMIC_RELAXED); }

  // For the tests and the log: is everything that can ever be done, done.
  bool Finished() const;

 private:
  int64_t FindJob(uint64_t pc) const;
  // Jobs of a module that will never run: pending -> skipped (the hook may be
  // turning some of them into "game" at the same time; each is counted once).
  void SkipRest(PlanModule* m, uint32_t from) {
    for (uint32_t k = from; k < m->count; ++k) {
      if (CasJob(m->first + k, kJobPending, kJobSkipped)) Inc(&c_.skipped_gone);
    }
  }
  bool InsertJob(uint64_t pc, uint32_t index);
  static void Inc(uint64_t* f, uint64_t by = 1) { __atomic_fetch_add(f, by, __ATOMIC_RELAXED); }
  bool CasJob(uint32_t j, uint8_t from, uint8_t to) {
    return __atomic_compare_exchange_n(&jobs_[j].state, &from, to, false, __ATOMIC_ACQ_REL,
                                       __ATOMIC_ACQUIRE);
  }

  PlanModule mod_[kMaxModules] = {};
  int n_modules_ = 0;
  Job* jobs_ = nullptr;
  uint32_t n_jobs_ = 0;
  uint64_t* hkey_ = nullptr;
  uint32_t* hval_ = nullptr;
  uint32_t hmask_ = 0;
  uint32_t mapped_waiting_ = 0;  // modules in kModMapped (the hook's fast exit)
  uint32_t scan_closed_ = 0;
  uint32_t stop_ = 0;
  uint32_t gen_ = 0;
  uint32_t fork_pause_ = 0;
  int64_t pause_until_ = 0;
  uint32_t busy_[kMaxWorkers] = {};
  int64_t cur_job_[kMaxWorkers] = {};  // the job a busy worker took (for logs only)
  uint32_t last_kind_[kMaxWorkers] = {};
  uint64_t stack_lo_[kMaxWorkers] = {}, stack_hi_[kMaxWorkers] = {};
  PlanCounters c_ = {};

 public:
  // Env::Lock / Unlock guard this; only workers take it.
  int mutex_word = 0;
};

// ---------------------------------------------------------------------------

template <class Env>
ClaimResult Plan::Claim(Env* env, int w, uint32_t* job) {
  if (stopped()) return kClaimStop;
  // Announce first, then look at the pause (see the class comment).
  __atomic_store_n(&busy_[w], 1u, __ATOMIC_SEQ_CST);
  if (Paused(env->NowNs())) {
    __atomic_store_n(&busy_[w], 0u, __ATOMIC_SEQ_CST);
    return kClaimPaused;
  }
  env->Lock(&mutex_word);
  ClaimResult r = kClaimWait;
  for (;;) {
    int best = -1;
    uint32_t best_key = 0;
    bool open = __atomic_load_n(&scan_closed_, __ATOMIC_ACQUIRE) == 0;
    for (int i = 0; i < n_modules_; ++i) {
      PlanModule& m = mod_[i];
      const uint32_t st = __atomic_load_n(&m.state, __ATOMIC_ACQUIRE);
      if (st == kModWaiting || st == kModMapped) {
        open = true;  // may still become ready
        continue;
      }
      if (st != kModReady) continue;
      // Step over what the game already did.
      while (m.cursor < m.count &&
             __atomic_load_n(&jobs_[m.first + m.cursor].state, __ATOMIC_ACQUIRE) != kJobPending) {
        ++m.cursor;
      }
      if (m.cursor >= m.count) continue;
      const uint32_t key = jobs_[m.first + m.cursor].key;
      if (best < 0 || key < best_key) {
        best = i;
        best_key = key;
      }
    }
    if (best < 0) {
      r = open && !stopped() ? kClaimWait : kClaimStop;
      break;
    }
    PlanModule& m = mod_[best];
    const uint32_t j = m.first + m.cursor++;
    // Only the hook races with us here (pending -> game); the mutex orders workers.
    if (CasJob(j, kJobPending, kJobClaimed)) {
      *job = j;
      __atomic_store_n(&cur_job_[w], static_cast<int64_t>(j), __ATOMIC_RELAXED);
      r = kClaimJob;
      break;
    }
    // The game took it between the look and the claim: look again.
  }
  env->Unlock(&mutex_word);
  if (r != kClaimJob) __atomic_store_n(&busy_[w], 0u, __ATOMIC_SEQ_CST);
  return r;
}
template <class Env>
void Plan::Finish(Env* env, int w, uint32_t j, Outcome out) {
  Job& job = jobs_[j];
  const bool heavy = job.kind == kJobHeavy;
  switch (out) {
    case kOutDone:
      Inc(heavy ? &c_.done_heavy : &c_.done_light);
      __atomic_store_n(&job.state, static_cast<uint8_t>(kJobDone), __ATOMIC_RELEASE);
      break;
    case kOutAlready:
      Inc(heavy ? &c_.already_heavy : &c_.already_light);
      __atomic_store_n(&job.state, static_cast<uint8_t>(kJobSkipped), __ATOMIC_RELEASE);
      break;
    case kOutNotExec: {
      Inc(&c_.notexec);
      __atomic_store_n(&job.state, static_cast<uint8_t>(kJobSkipped), __ATOMIC_RELEASE);
      // The module's code is not there any more (unloaded, remapped): stop working on it.
      uint32_t ready = kModReady;
      if (__atomic_compare_exchange_n(&mod_[job.module].state, &ready, kModGone, false,
                                      __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        Inc(&c_.modules_gone);
        env->Lock(&mutex_word);
        PlanModule& m = mod_[job.module];
        SkipRest(&m, m.cursor);
        m.cursor = m.count;
        env->Unlock(&mutex_word);
      }
      break;
    }
    case kOutFail:
      Inc(&c_.fail);
      __atomic_store_n(&job.state, static_cast<uint8_t>(kJobSkipped), __ATOMIC_RELEASE);
      break;
  }
  // Leaving the translator: the region boundary a fork waits for.
  __atomic_store_n(&busy_[w], 0u, __ATOMIC_SEQ_CST);
}

// What one worker does with one job. Tr is the translator:
//   bool IsExecutable(uint64_t pc, uint64_t size)
//   void FirstGear(uint64_t pc)                 TranslateRegionAtFirstGear
//   void* LockGearUp(uint64_t pc)               TranslationCache::LockForGearUpTranslation
//   void GearUp(uint64_t pc, void* entry)       the rest of the translator's gear-up
// Each publication the calls make reaches ObservePublish on this thread, which
// leaves its tier in Published(w).
template <class Env, class Tr>
Outcome ExecuteJob(Plan* p, Env* env, Tr* tr, int w, uint32_t j) {
  const Job& job = p->job(j);
  const uint64_t pc = job.pc;
  if (!tr->IsExecutable(pc, 4)) return kOutNotExec;
  p->ResetPublished(w);
  tr->FirstGear(pc);
  const uint32_t first = p->Published(w);
  if (first == kKindNoExec) return kOutNotExec;
  if (job.kind == kJobLight) {
    if (first == kKindLight) return kOutDone;
    return first == Plan::kNone ? kOutAlready : kOutFail;
  }
  // A fork is being prepared: do not start the expensive half (the forking thread
  // may already hold the translator's locks and wait for us to leave).
  if (p->Paused(env->NowNs())) return kOutAlready;
  // Heavy: the light tier is there now (ours or the game's), unless another thread
  // is still translating it; the gear-up lock takes only a light entry.
  void* entry = tr->LockGearUp(pc);
  if (entry == nullptr) return kOutAlready;
  p->ResetPublished(w);
  tr->GearUp(pc, entry);
  const uint32_t second = p->Published(w);
  if (second == kKindHeavy) return kOutDone;
  if (second == kKindNoExec) return kOutNotExec;
  return kOutFail;
}

// The worker loop. Env: NowNs(), Lock(int*), Unlock(int*), Relax(),
// WaitGen(uint32_t* word, uint32_t seen) (bounded wait for a change), SleepPause(),
// AfterJob(int w) (bookkeeping outside the translator, e.g. CPU time).
template <class Env, class Tr>
void RunWorker(Plan* p, Env* env, Tr* tr, int w) {
  for (;;) {
    const uint32_t seen = p->gen();
    uint32_t j = 0;
    const ClaimResult r = p->Claim(env, w, &j);
    if (r == kClaimStop) return;
    if (r == kClaimPaused) {
      env->SleepPause();
      continue;
    }
    if (r == kClaimWait) {
      env->WaitGen(p->gen_word(), seen);
      continue;
    }
    p->Finish(env, w, j, ExecuteJob(p, env, tr, w, j));
    env->AfterJob(w);
  }
}

// ---------------------------------------------------------------------------
// Host fork() (pthread_atfork): how long the forking thread waits for the workers.
//
// What a worker inside the translator can hold: the Translating mark of the region
// it translates (for the whole translation: well under a millisecond for the light
// tier, milliseconds to tens of milliseconds for the heavy one, longer when the
// worker is starved of CPU or the guest pages come in from a slow disk) and, for
// moments, the translator's mutexes (translation cache, code pool). A child forked
// then keeps them with no thread to give them back: it hangs the first time it runs
// that region or needs that mutex. So a fork waits until no worker is inside the
// translator -- they start nothing new once a fork is pending, and a heavy job does
// not start its second half -- and it may wait long, because nothing the workers
// need is held by the forking thread while it waits:
//   - our atfork prepare runs before the chainer's (registered earlier, pthread_atfork
//     runs prepare handlers last-in first-out) and before libc's malloc handlers, and
//     fork() is not called from inside the translator;
//   - the companion's fork guard (registered later, so its prepare runs before ours)
//     calls GuardPrepare(held=false) BEFORE it tries the translator locks: the
//     workers are out by the time it takes them. When the guard holds those locks
//     already (its clone wrapper took them), it calls GuardPrepare(held=true) and
//     nothing is waited for: it found the cache quiescent under the cache mutex, so
//     no worker is in the middle of a region, and a busy worker may be blocked on one
//     of the held locks -- waiting for it could only run out the clock.
// The wait is still bounded (kForkWaitNs, far above any region): a worker still
// inside after it (blocked on something we cannot see) lets the fork go ahead,
// counted (pause_timeouts) and logged by the caller. The child has the pretranslator
// off in any case (no threads, the mark page reads 0); a host fork's child normally
// execs at once and never runs translated code, the one way what the worker held
// could bite.
//
// One pause per fork per thread: whichever of GuardPrepare / AtforkPrepare comes
// first on the forking thread begins it, AtforkParent ends it. Threads with a fork
// pending are kept in a small table (no thread_local in this library).
// ---------------------------------------------------------------------------
constexpr int64_t kForkWaitNs = 5000000000ll;
constexpr int kMaxForkers = 16;

enum ForkWait {
  kForkAlready = 0,  // this fork on this thread is paused already (the guard did it)
  kForkIdle,         // every worker is outside the translator
  kForkHeld,         // the guard holds the translator locks: not waited for (see above)
  kForkTimedOut,     // a worker is still inside after kForkWaitNs
  kForkNoSlot,       // more simultaneous forks than kMaxForkers: not paused at all
};

class ForkGate {
 public:
  template <class Env>
  ForkWait GuardPrepare(Plan* p, Env* env, int tid, bool held) {
    const int m = Mark(tid);
    if (m == 0) return kForkAlready;
    if (m < 0) return kForkNoSlot;
    p->BeginForkPause();
    if (held) return kForkHeld;
    return p->WaitIdle(env, env->NowNs() + kForkWaitNs) ? kForkIdle : kForkTimedOut;
  }
  template <class Env>
  ForkWait AtforkPrepare(Plan* p, Env* env, int tid) {
    return GuardPrepare(p, env, tid, false);
  }
  // True when this thread had a pause (now ended).
  bool AtforkParent(Plan* p, int tid) {
    for (int i = 0; i < kMaxForkers; ++i) {
      int want = tid;
      if (tid != 0 && __atomic_compare_exchange_n(&tids_[i], &want, 0, false, __ATOMIC_ACQ_REL,
                                                  __ATOMIC_ACQUIRE)) {
        p->EndForkPause();
        return true;
      }
    }
    return false;
  }
  bool Pending(int tid) const {
    for (int i = 0; i < kMaxForkers; ++i) {
      if (tid != 0 && __atomic_load_n(&tids_[i], __ATOMIC_ACQUIRE) == tid) return true;
    }
    return false;
  }

 private:
  // 1: marked now; 0: was marked already; -1: no room (or no tid).
  int Mark(int tid) {
    if (tid == 0) return -1;
    if (Pending(tid)) return 0;  // only this thread marks or unmarks its own tid
    for (int i = 0; i < kMaxForkers; ++i) {
      int free_slot = 0;
      if (__atomic_compare_exchange_n(&tids_[i], &free_slot, tid, false, __ATOMIC_ACQ_REL,
                                      __ATOMIC_ACQUIRE)) {
        return 1;
      }
    }
    return -1;
  }
  int tids_[kMaxForkers] = {};
};

}  // namespace modavd_pt

#endif  // MODAVD_BRIDGE_PRETRANS_PT_PLAN_H_
