/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Host tests for the chain lock and its fork bookkeeping (chain_lock.h), with a
// fake OS: thread ids are set by the test, the clock moves only when somebody
// yields, and a "fork" is a copy of the lock object whose mark page reads 0, which
// is what MADV_WIPEONFORK does. Covers review-conc C1 (a fork handler waiting on a
// thread that is itself forking) and C4.1 (none of this ran on the host before).
#include <stdint.h>

#include "../../chain/chain_lock.h"
#include "chain_test.h"

using modavd_chain::PrepareResult;

namespace {

struct FakeOs {
  static int tid;
  static int64_t now_ns;
  static int yields;
  static int futex_waits;
  static int futex_wakes;
  static int Tid() { return tid; }
  static int64_t NowNs() { return now_ns; }
  static void Yield() {
    ++yields;
    now_ns += 1000 * 1000;  // 1 ms per yield
  }
  // A real wait would block this single-threaded test for ever. Count it and
  // play the holder letting go, so the caller's loop ends.
  static void FutexWait(int* word, int) {
    ++futex_waits;
    __atomic_store_n(word, 0, __ATOMIC_RELEASE);
  }
  static void FutexWake(int*) { ++futex_wakes; }
  static void Reset() {
    tid = 100;
    now_ns = 0;
    yields = futex_waits = futex_wakes = 0;
  }
};
int FakeOs::tid = 100;
int64_t FakeOs::now_ns = 0;
int FakeOs::yields = 0;
int FakeOs::futex_waits = 0;
int FakeOs::futex_wakes = 0;

using Lock = modavd_chain::ChainLock<FakeOs>;

int g_adopts = 0;
int g_settles = 0;
void Adopt() { ++g_adopts; }
void Settle() { ++g_settles; }

struct Process {
  int mark = 0;
  Lock lock;
  Process() { lock.Reset(&mark); }
  // fork(): the child gets a copy of every word, and a mark page that reads 0.
  Process(const Process& parent) : mark(0), lock(parent.lock) { lock.mark = &mark; }
};

void Fresh() {
  FakeOs::Reset();
  g_adopts = g_settles = 0;
}

}  // namespace

CHAIN_TEST(prepare_never_waits_for_a_thread_that_is_forking_itself) {
  // review-conc C1: thread A (the companion's guard) holds the chain lock across its
  // fork and is stuck behind bionic's atfork lock, which thread B holds while it
  // runs the prepare handlers. B's handler must return, not wait for A.
  Fresh();
  Process p;
  FakeOs::tid = 1;                                 // A
  CHECK(p.lock.GuardTryLock(&Adopt));
  FakeOs::tid = 2;                                 // B
  const PrepareResult r = p.lock.PrepareFork(&Adopt);
  CHECK(r == PrepareResult::kOtherForking);
  CHECK_EQ(FakeOs::futex_waits, 0);
  CHECK_EQ(FakeOs::yields, 0);
  CHECK_EQ(p.lock.fork_own, 0);
  CHECK_EQ(p.lock.fork_holder, 1);                 // still A's
  // B's parent side: nothing of B's to release; A's hold is untouched.
  p.lock.ParentAfterFork();
  CHECK_EQ(p.lock.word != 0, true);
  // B's child inherits A's hold. If the companion releases it there (its ForkChild
  // runs because the held flag was copied too), the child settles and is usable.
  Process child_b(p);
  child_b.lock.ChildAfterFork(&Settle);           // ours: own == 0, nothing to do
  CHECK_EQ(g_settles, 0);
  child_b.lock.GuardUnlock(&Settle);
  CHECK_EQ(g_settles, 1);
  CHECK_EQ(child_b.lock.word, 0);
  CHECK_EQ(child_b.mark, Lock::kMarkOwned);
  // If nobody releases it there, the child's first Lock() adopts instead.
  Process child_b2(p);
  child_b2.lock.Lock(&Adopt);
  CHECK_EQ(g_adopts, 1);
  CHECK_EQ(child_b2.lock.fork_holder, 0);
  child_b2.lock.Unlock();
  CHECK_EQ(child_b2.lock.word, 0);
  CHECK_EQ(FakeOs::futex_waits, 0);
  // A carries on in the parent: its child and its parent release as before.
  FakeOs::tid = 1;
  Process child_a(p);
  child_a.lock.GuardUnlock(&Settle);
  CHECK_EQ(child_a.lock.word, 0);
  p.lock.GuardUnlock(&Settle);
  CHECK_EQ(p.lock.word, 0);
  CHECK_EQ(p.lock.fork_holder, 0);
}

CHAIN_TEST(prepare_gives_up_after_the_budget_when_an_ordinary_holder_keeps_the_lock) {
  Fresh();
  Process p;
  FakeOs::tid = 7;
  p.lock.RawLock();                                // a hook holding it, not for a fork
  FakeOs::tid = 8;
  const PrepareResult r = p.lock.PrepareFork(&Adopt);
  CHECK(r == PrepareResult::kTimedOut);
  CHECK_EQ(FakeOs::futex_waits, 0);
  CHECK(FakeOs::now_ns >= Lock::kForkWaitNs);
  CHECK(FakeOs::now_ns <= Lock::kForkWaitNs + 1000 * 1000);
  CHECK_EQ(p.lock.fork_own, 0);
  CHECK_EQ(p.lock.fork_holder, 0);
  // The child of that fork inherits a held lock and maybe half an update: its
  // first Lock() resets and turns everything off, exactly once.
  Process child(p);
  child.lock.ChildAfterFork(&Settle);
  CHECK_EQ(g_settles, 0);
  child.lock.Lock(&Adopt);
  CHECK_EQ(g_adopts, 1);
  child.lock.Unlock();
  child.lock.Lock(&Adopt);
  CHECK_EQ(g_adopts, 1);
  child.lock.Unlock();
  CHECK_EQ(child.lock.adopted, 1);
  // The parent is unaffected; the holder releases as usual.
  FakeOs::tid = 7;
  p.lock.Unlock();
  CHECK_EQ(p.lock.word, 0);
  CHECK_EQ(p.mark, Lock::kMarkOwned);
}

CHAIN_TEST(prepare_takes_a_free_lock_and_both_sides_release_it) {
  Fresh();
  Process p;
  FakeOs::tid = 3;
  CHECK(p.lock.PrepareFork(&Adopt) == PrepareResult::kTaken);
  CHECK_EQ(p.lock.fork_own, 1);
  CHECK_EQ(p.lock.fork_holder, 3);
  // A second prepare on the same thread (nested handlers) stands back.
  CHECK(p.lock.PrepareFork(&Adopt) == PrepareResult::kGuardHolds);
  Process child(p);
  // The companion's release is a no-op for a lock our own handler took.
  child.lock.GuardUnlock(&Settle);
  CHECK(child.lock.word != 0);
  child.lock.ChildAfterFork(&Settle);
  CHECK_EQ(g_settles, 1);
  CHECK_EQ(child.lock.word, 0);
  CHECK_EQ(child.lock.fork_own, 0);
  CHECK_EQ(child.mark, Lock::kMarkOwned);
  // Another thread's parent handler does not release it; the forking thread's does.
  FakeOs::tid = 4;
  p.lock.ParentAfterFork();
  CHECK(p.lock.word != 0);
  FakeOs::tid = 3;
  p.lock.ParentAfterFork();
  CHECK_EQ(p.lock.word, 0);
  CHECK_EQ(p.lock.fork_holder, 0);
  CHECK_EQ(g_adopts, 0);
  CHECK_EQ(FakeOs::futex_waits, 0);
}

CHAIN_TEST(guarded_fork_settles_the_child_and_only_the_holder_releases_in_the_parent) {
  Fresh();
  Process p;
  FakeOs::tid = 5;
  CHECK(p.lock.GuardTryLock(&Adopt));
  // The guard's lock is not taken twice.
  CHECK(!p.lock.GuardTryLock(&Adopt));
  // Our own prepare on the guard's thread stands back.
  CHECK(p.lock.PrepareFork(&Adopt) == PrepareResult::kGuardHolds);
  Process child(p);
  child.lock.ChildAfterFork(&Settle);  // ours runs first in the child: own == 0
  CHECK_EQ(g_settles, 0);
  child.lock.GuardUnlock(&Settle);
  CHECK_EQ(g_settles, 1);
  CHECK_EQ(child.lock.word, 0);
  CHECK_EQ(child.lock.fork_holder, 0);
  FakeOs::tid = 6;
  p.lock.GuardUnlock(&Settle);          // not the holder
  CHECK(p.lock.word != 0);
  FakeOs::tid = 5;
  p.lock.GuardUnlock(&Settle);
  CHECK_EQ(p.lock.word, 0);
  CHECK_EQ(g_settles, 1);               // the parent never settles
}

CHAIN_TEST(a_shared_memory_child_is_the_same_process_and_never_resets_the_lock) {
  // review-abi P1-1: a vfork-style child runs on our memory with our mark. It must
  // not adopt (that would reset the lock under the parent's threads).
  Fresh();
  Process p;
  FakeOs::tid = 10;
  p.lock.RawLock();       // a parent thread in the middle of an update
  FakeOs::tid = 11;       // the vfork child, same memory: same object
  CHECK(p.lock.OwnProcess());
  CHECK(!p.lock.RawTryLock());
  CHECK(p.lock.PrepareFork(&Adopt) == PrepareResult::kTimedOut);
  CHECK_EQ(g_adopts, 0);
  CHECK(p.lock.word != 0);
  FakeOs::tid = 10;
  p.lock.Unlock();
  // Without a mark page nothing can tell the two apart; the lock then always
  // reports "own process" and the runtime does not use it at all (config_test).
  Lock bare;
  bare.Reset(nullptr);
  CHECK(bare.OwnProcess());
  CHECK(!bare.Claim(true));
}

CHAIN_TEST(two_threads_of_a_child_adopt_once) {
  Fresh();
  Process p;
  FakeOs::tid = 20;
  p.lock.RawLock();
  Process child(p);
  // The first thread in the child wins the claim...
  FakeOs::tid = 20;
  child.lock.Lock(&Adopt);
  CHECK_EQ(g_adopts, 1);
  child.lock.Unlock();
  // ...a second thread created later sees an owned mark and just locks.
  FakeOs::tid = 21;
  child.lock.Lock(&Adopt);
  CHECK_EQ(g_adopts, 1);
  child.lock.Unlock();
  // A grandchild made without a handler adopts again in its own copy.
  Process grandchild(child);
  grandchild.lock.Lock(&Adopt);
  CHECK_EQ(g_adopts, 2);
  grandchild.lock.Unlock();
  CHECK_EQ(grandchild.lock.word, 0);
}

CHAIN_TEST(contended_lock_goes_through_the_futex_and_wakes) {
  Fresh();
  Process p;
  FakeOs::tid = 30;
  p.lock.RawLock();
  CHECK_EQ(p.lock.word, 1);
  FakeOs::tid = 31;
  p.lock.RawLock();       // waits (the fake lets the holder go), then owns it
  CHECK_EQ(FakeOs::futex_waits, 1);
  CHECK_EQ(p.lock.word, 2);
  p.lock.Unlock();
  CHECK_EQ(FakeOs::futex_wakes, 1);
  CHECK_EQ(p.lock.word, 0);
}

int main() { return chain_test::RunAll("lock_test"); }
