/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// The chain lock and the fork bookkeeping around it, as a state machine over a
// handful of words. The operating system is a template parameter so that the
// host tests can replay fork orders with fake thread ids, a fake clock and a fake
// "fork" (copy the object, give the copy a zeroed mark):
//
//   struct Os {
//     static int Tid();                        // kernel thread id of the caller
//     static int64_t NowNs();                  // monotonic
//     static void Yield();
//     static void FutexWait(int* word, int expected);
//     static void FutexWake(int* word);
//   };
//
// "Is this still the process the state was set up in?" is answered by one int on
// a page with MADV_WIPEONFORK (`mark`): it reads 0 in every child made by a
// fork-like clone and keeps its value in threads and in vfork-style children that
// share our memory. There is deliberately no fallback (comparing pids, say): a
// vfork child would then be taken for a fork child and reset the parent's lock
// under its running threads (review-abi P1-1). Without the mark the tables, and
// with them every use of this lock, stay off.
//
// Rules (review-conc C1): a fork handler never waits for this lock without a
// bound, and never waits at all while another thread holds it across its own
// fork; giving up is safe because a child that inherits a held lock adopts the
// state: it resets the lock and turns chaining off before touching anything.
#ifndef MODAVD_BRIDGE_CHAIN_CHAIN_LOCK_H_
#define MODAVD_BRIDGE_CHAIN_CHAIN_LOCK_H_

#include <stdint.h>

namespace modavd_chain {

enum class PrepareResult {
  kTaken,         // the lock is held for this fork by our own handler
  kGuardHolds,    // the companion's guard took it for this thread already
  kOtherForking,  // another thread holds it across its fork: not waited for
  kTimedOut,      // held by an ordinary holder for longer than the budget
};

template <class Os>
struct ChainLock {
  static constexpr int kMarkOwned = 1;     // *mark: this process owns the state
  static constexpr int kMarkAdopting = 2;  // ... a fork child is taking it over
  static constexpr int64_t kForkWaitNs = 200LL * 1000 * 1000;  // as the companion's guard

  int word = 0;         // 0 free, 1 held, 2 held and somebody may be waiting
  int fork_holder = 0;  // tid holding the lock across a fork, 0 = none
  int fork_own = 0;     // 1: taken by our own atfork handler, 0: by the companion's guard
  int* mark = nullptr;
  uint64_t adopted = 0;  // children that took the state over without a handler

  void Reset(int* fork_mark) {
    word = 0;
    fork_holder = 0;
    fork_own = 0;
    adopted = 0;
    mark = fork_mark;
    if (mark != nullptr) __atomic_store_n(mark, kMarkOwned, __ATOMIC_RELEASE);
  }

  bool OwnProcess() const {
    return mark == nullptr || __atomic_load_n(mark, __ATOMIC_ACQUIRE) == kMarkOwned;
  }

  void RawLock() {
    int c = 0;
    if (__atomic_compare_exchange_n(&word, &c, 1, false, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return;
    if (c != 2) c = __atomic_exchange_n(&word, 2, __ATOMIC_ACQUIRE);
    while (c != 0) {
      Os::FutexWait(&word, 2);
      c = __atomic_exchange_n(&word, 2, __ATOMIC_ACQUIRE);
    }
  }
  bool RawTryLock() {
    int c = 0;
    return __atomic_compare_exchange_n(&word, &c, 1, false, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED);
  }
  void RawUnlock() {
    if (__atomic_exchange_n(&word, 0, __ATOMIC_RELEASE) == 2) Os::FutexWake(&word);
  }

  // Makes this process the owner. With `exclusive` it first waits out, or wins
  // against, other threads of the same child trying the same; returns false to the
  // losers (somebody else has done the adopting).
  bool Claim(bool exclusive) {
    if (mark == nullptr) return false;
    for (;;) {
      int seen = __atomic_load_n(mark, __ATOMIC_ACQUIRE);
      if (seen == kMarkOwned) return false;
      if (seen == kMarkAdopting) {
        Os::Yield();
        continue;
      }
      if (!exclusive) break;
      if (__atomic_compare_exchange_n(mark, &seen, kMarkAdopting, false, __ATOMIC_ACQ_REL,
                                      __ATOMIC_RELAXED)) {
        return true;
      }
    }
    __atomic_store_n(mark, kMarkOwned, __ATOMIC_RELEASE);
    return true;
  }
  void FinishClaim() {
    if (mark != nullptr) __atomic_store_n(mark, kMarkOwned, __ATOMIC_RELEASE);
  }

  // A copy of our process that did not come through a fork handler that held the
  // lock: the lock word and maybe half an update were copied with it. Reset the
  // lock and let `on_adopt` (holding it) turn everything off.
  template <class F>
  void Adopt(F on_adopt) {
    if (!Claim(/*exclusive=*/true)) return;
    __atomic_store_n(&word, 1, __ATOMIC_RELEASE);  // ours; nobody else can be queued yet
    fork_holder = 0;
    fork_own = 0;
    on_adopt();
    ++adopted;
    __atomic_store_n(&word, 0, __ATOMIC_RELEASE);
    FinishClaim();
  }

  template <class F>
  void Lock(F on_adopt) {
    if (!OwnProcess()) Adopt(on_adopt);
    RawLock();
  }
  void Unlock() { RawUnlock(); }

  // A fork handler held the lock across the fork and is about to release it. In
  // the child the tables are a consistent copy; `settle` finishes what another
  // thread may have left half done (an invalidation between its halves).
  template <class S>
  void Settle(S settle) {
    if (OwnProcess()) return;  // still the parent
    Claim(/*exclusive=*/false);
    settle();
  }

  // --- our own pthread_atfork handlers (processes without the companion's guard)
  template <class F>
  PrepareResult PrepareFork(F on_adopt) {
    const int tid = Os::Tid();
    const int holder = __atomic_load_n(&fork_holder, __ATOMIC_ACQUIRE);
    if (holder == tid) return PrepareResult::kGuardHolds;
    if (holder != 0) return PrepareResult::kOtherForking;
    if (!OwnProcess()) Adopt(on_adopt);
    const int64_t deadline = Os::NowNs() + kForkWaitNs;
    for (;;) {
      if (RawTryLock()) {
        fork_own = 1;
        __atomic_store_n(&fork_holder, tid, __ATOMIC_RELEASE);
        return PrepareResult::kTaken;
      }
      if (__atomic_load_n(&fork_holder, __ATOMIC_ACQUIRE) != 0) return PrepareResult::kOtherForking;
      if (Os::NowNs() >= deadline) return PrepareResult::kTimedOut;
      Os::Yield();
    }
  }
  void ParentAfterFork() {
    if (fork_own == 0 || __atomic_load_n(&fork_holder, __ATOMIC_ACQUIRE) != Os::Tid()) return;
    fork_own = 0;
    __atomic_store_n(&fork_holder, 0, __ATOMIC_RELEASE);
    Unlock();
  }
  template <class S>
  void ChildAfterFork(S settle) {
    // Only the forking thread exists here, so a set holder can only be this thread.
    if (fork_own == 0 || __atomic_load_n(&fork_holder, __ATOMIC_ACQUIRE) == 0) return;
    Settle(settle);
    fork_own = 0;
    __atomic_store_n(&fork_holder, 0, __ATOMIC_RELEASE);
    Unlock();
  }

  // --- the companion's fork guard (TryForkLocks / ForkRelease) ---------------
  template <class F>
  bool GuardTryLock(F on_adopt) {
    if (!OwnProcess()) Adopt(on_adopt);
    if (!RawTryLock()) return false;
    fork_own = 0;
    __atomic_store_n(&fork_holder, Os::Tid(), __ATOMIC_RELEASE);
    return true;
  }
  template <class S>
  void GuardUnlock(S settle) {
    // Parent: only the thread that took it. Child: whoever is left is that thread.
    if (fork_own != 0 || __atomic_load_n(&fork_holder, __ATOMIC_ACQUIRE) == 0) return;
    const bool child = !OwnProcess();
    if (!child && __atomic_load_n(&fork_holder, __ATOMIC_ACQUIRE) != Os::Tid()) return;
    if (child) Settle(settle);
    __atomic_store_n(&fork_holder, 0, __ATOMIC_RELEASE);
    Unlock();
  }
};

}  // namespace modavd_chain

#endif  // MODAVD_BRIDGE_CHAIN_CHAIN_LOCK_H_
