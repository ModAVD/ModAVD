/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Host tests for the lock-free front of the invalidation hook (chain_invalidate.h,
// Chainer::FastInvalidate*):
//   - each decision it makes, one case per decision;
//   - the same operations driven through a world that always takes the locked path
//     and one that asks the lock-free front first: every counter, every target and
//     every exit must agree, step by step, in all three modes, with a disable and
//     with a fork in the middle, and on the call pattern measured on the device
//     (millions of 64-byte ranges that hit nothing, a few that do);
//   - real threads: invalidations through InvalidateAround() against publication
//     and backfill, checked whenever everybody is between operations;
//   - what one call costs on this host on either path.
#include <algorithm>
#include <atomic>
#include <chrono>
#include <functional>
#include <memory>
#include <mutex>
#include <thread>

#include "../../chain/chain_invalidate.h"
#include "../../chain/chain_lock.h"
#include "../../chain/chain_table.h"
#include "chain_test.h"
#include "fake_world.h"

using namespace chain_test;
using modavd_chain::Chainer;
using modavd_chain::Counters;
using Via = World::Via;

namespace {

constexpr uint64_t kPcsPerPage = 1024;  // World::Pc() is 4 bytes apart
// A guest pc by page and index within the page.
uint64_t At(uint64_t page, uint64_t index) { return World::Pc(page * kPcsPerPage + index); }
// Guest addresses no target can ever have (far outside the slots the world has).
constexpr uint64_t kCold = 0x5000000000ull;

std::unique_ptr<World> FastWorld(int mode = modavd_chain::kModeLink, bool fast = true,
                                 size_t num_pcs = World::kNumPcs, uint32_t max_targets = 1u << 12,
                                 uint32_t max_sites = 1u << 14, bool poison = false) {
  auto w = std::make_unique<World>();
  w->num_pcs = num_pcs;
  w->fast_inv = fast;
  CHECK(w->Init(mode, max_targets, max_sites, true, poison));
  return w;
}

// chain_invalidate.h's environment over a World: counts what the hook took.
struct CountingEnv {
  World* w = nullptr;
  uint64_t start = 0, end = 0;
  bool own = true;
  int locked = 0;
  int original = 0;
  // Invalidations in flight as the last Locked() began and as it ended: a second
  // half that runs inside the lock releases its ticket there.
  unsigned in_flight_entering_lock = ~0u, in_flight_leaving_lock = ~0u;
  std::function<void()> while_translator_runs;  // "another thread", after the translator's half
  std::function<void()> holds_the_lock_first;   // "another thread", got the lock just before us
  bool OwnProcess() { return own; }
  uint64_t MaxGuestSize() { return w->max_guest_size(); }
  void Original() {
    ++original;
    w->OrigInvalidate(start, end);
    if (while_translator_runs) while_translator_runs();
  }
  template <class F>
  void Locked(F f) {
    if (holds_the_lock_first) holds_the_lock_first();
    ++locked;
    in_flight_entering_lock = w->core.invalidations_in_flight();
    f();
    in_flight_leaving_lock = w->core.invalidations_in_flight();
  }
};

CountingEnv Around(World* w, uint64_t start, uint64_t end, bool own = true,
                   std::function<void()> meanwhile = nullptr,
                   std::function<void()> lock_holder = nullptr) {
  CountingEnv env;
  env.w = w;
  env.start = start;
  env.end = end;
  env.own = own;
  env.while_translator_runs = std::move(meanwhile);
  env.holds_the_lock_first = std::move(lock_holder);
  modavd_chain::InvalidateAround(&w->core, &env, start, end);
  return env;
}

}  // namespace

// --- one case per decision -------------------------------------------------------

CHAIN_TEST(no_lock_when_no_target_was_ever_on_the_pages) {
  auto w = FastWorld();
  // Code elsewhere: page 0 has targets, pages 2.. and the cold range have none.
  Region& a = w->Publish(At(0, 10), {{At(0, 20), false}});
  w->Publish(At(0, 20), {});
  CHECK(w->Follow(a.sites[0]).via == Via::kDirect);
  CountingEnv cold = Around(w.get(), kCold, kCold + 64);
  CHECK_EQ(cold.locked, 0);
  CHECK_EQ(cold.original, 1);
  CountingEnv page2 = Around(w.get(), At(2, 0), At(2, 0) + 64);
  CHECK_EQ(page2.locked, 0);
  CHECK_EQ(page2.original, 1);
  const Counters c = w->core.Snapshot();
  CHECK_EQ(c.inv_calls, 2);
  CHECK_EQ(c.inv_fast, 2);
  CHECK_EQ(c.inv_fast_escalated, 0);
  CHECK_EQ(c.inv_bytes, 128);
  CHECK_EQ(c.inv_max_bytes, 64);
  CHECK_EQ(w->core.counters().inv_calls, 0);  // none of it went through the locked calls
  CHECK_EQ(w->core.invalidations_in_flight(), 0);
  CHECK(w->Follow(a.sites[0]).via == Via::kDirect);  // nothing was touched
  w->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(a_page_with_a_target_takes_the_locked_path) {
  auto w = FastWorld();
  const uint64_t A = At(0, 10), B = At(0, 20);
  Region& a = w->Publish(A, {{B, false}});
  w->Publish(B, {});
  // The filter bit is set as soon as the target exists: a range on its page that
  // does not even reach it is refused.
  CHECK_EQ(w->core.FastInvalidateBegin(At(0, 500), At(0, 500) + 64, w->max_guest_size()),
           Chainer::kFastRefused);
  CountingEnv other = Around(w.get(), At(0, 500), At(0, 500) + 64);
  CHECK_EQ(other.locked, 2);
  CHECK_EQ(w->core.Snapshot().inv_fast, 0);
  // And a linked target in the range is sent back to its stub before the
  // translator touches the slots, exactly as without the front.
  const int ticket = w->InvBefore(B, B + 4);
  CHECK_EQ(ticket, Chainer::kFastRefused);
  CHECK(w->Follow(a.sites[0]).via == Via::kStub);
  CHECK_EQ(w->core.counters().inv_suspended, 1);
  w->OrigInvalidate(B, B + 4);
  w->InvAfter(B, B + 4, ticket);
  CHECK_EQ(w->core.counters().inv_heavy_hit, 1);
  CHECK_EQ(w->core.counters().inv_late, 0);
  CHECK_EQ(w->core.invalidations_in_flight(), 0);
  w->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(a_target_recorded_and_linked_while_the_translator_runs_is_settled_before_return) {
  // The race the locked path has between its halves, on the lock-free front: the
  // pages were clean when the first half looked, then another thread publishes a
  // region there and links to it, then the translator takes its slot.
  auto w = FastWorld();
  const uint64_t A = At(5, 10), B = At(2, 100);
  const int ticket = w->InvBefore(B, B + 4);  // T1
  CHECK(ticket >= 0);
  CHECK_EQ(w->core.invalidations_in_flight(), 1);
  Region& a = w->Publish(A, {{B, false}});    // T2: records B as a target
  Region& b = w->Publish(B, {});              // T2: A's exit jumps straight into B
  CHECK(w->Follow(a.sites[0]).via == Via::kDirect);
  w->OrigInvalidate(B, B + 4);                // T1: the translator takes B's slot
  CHECK_EQ(w->Follow(a.sites[0]).host, b.code);  // the accepted window ...
  w->InvAfter(B, B + 4, ticket);              // T1: ... closes before the hook returns
  CHECK(w->Follow(a.sites[0]).via == Via::kStub);
  CHECK_EQ(w->Follow(a.sites[0]).host, w->NotTranslated());
  CHECK_EQ(w->core.Lookup(B).host, 0);
  const Counters c = w->core.Snapshot();
  CHECK_EQ(c.inv_calls, 1);
  CHECK_EQ(c.inv_fast, 1);
  CHECK_EQ(c.inv_fast_escalated, 1);
  CHECK_EQ(c.inv_late, 1);
  CHECK_EQ(c.inv_heavy_hit, 1);
  CHECK_EQ(c.inv_suspended, 0);
  CHECK_EQ(w->core.invalidations_in_flight(), 0);
  CHECK(!w->core.disabled());
  w->CheckExitsAgreeWithSlots();
  // The same through the hook's own control flow: one lock instead of two.
  auto w2 = FastWorld();
  Region* a2 = nullptr;
  CountingEnv env = Around(w2.get(), B, B + 4, true, [&] {
    // After the translator's half here, so the slot is taken a second time below;
    // what matters is that B was recorded while the ticket was out.
    a2 = &w2->Publish(A, {{B, false}});
  });
  CHECK_EQ(env.locked, 1);
  // ... and that one lock is where the second half runs: the ticket is still out
  // when it is taken and released inside it.
  CHECK_EQ(env.in_flight_entering_lock, 1u);
  CHECK_EQ(env.in_flight_leaving_lock, 0u);
  CHECK_EQ(w2->core.Snapshot().inv_fast_escalated, 1);
  CHECK(a2 != nullptr && w2->Follow(a2->sites[0]).via == Via::kStub);
  CHECK_EQ(w2->core.invalidations_in_flight(), 0);
  w2->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(retranslation_while_a_ticket_is_out_is_not_a_tripwire) {
  auto w = FastWorld();
  const uint64_t B = At(2, 100);
  const int ticket = w->InvBefore(B, B + 4);  // T1
  CHECK(ticket >= 0);
  w->Publish(B, {});                          // T2: recorded and published in the gap
  w->OrigInvalidate(B, B + 4);                // T1: slot taken
  Region& b2 = w->Publish(B, {});             // T3: translated anew before T1's second half
  CHECK(!w->core.disabled());
  CHECK_EQ(w->core.counters().tripwire, 0);
  CHECK_EQ(w->core.counters().tripwire_benign, 1);
  w->InvAfter(B, B + 4, ticket);              // T1: B holds valid new code; it stays
  CHECK_EQ(w->core.Lookup(B).host, b2.code);
  CHECK_EQ(w->core.Lookup(B).state, 1);
  CHECK_EQ(w->core.invalidations_in_flight(), 0);
  CHECK(!w->core.disabled());
  w->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(a_lock_holder_between_end_and_finish_still_sees_the_ticket) {
  // FastInvalidateEnd() has answered false (a target was recorded on the range's
  // pages while the translator ran) and T1 waits for the lock; T3 gets it first and
  // translates B anew. The ticket must still be out then, or T3 takes the slot
  // change for one behind our back (Q1: stage 3 would turn chaining off, stages
  // 0-2 would count it as trip=1/0). review-fastpath P2-1.
  auto w = FastWorld();
  const uint64_t A = At(5, 10), B = At(2, 100);
  const int ticket = w->core.FastInvalidateBegin(B, B + 4, w->max_guest_size());  // T1
  CHECK(ticket >= 0);
  Region& a = w->Publish(A, {{B, false}});   // T2: records B
  w->Publish(B, {});                          // T2: B published and linked in the gap
  w->OrigInvalidate(B, B + 4);                // T1: slot taken
  CHECK(!w->core.FastInvalidateEnd(ticket, B, B + 4, w->max_guest_size()));
  CHECK_EQ(w->core.invalidations_in_flight(), 1);
  Region& b2 = w->Publish(B, {});             // T3, holding the lock before T1 gets it
  CHECK(!w->core.disabled());
  CHECK_EQ(w->core.counters().tripwire, 0);
  CHECK_EQ(w->core.counters().tripwire_benign, 1);
  w->core.FastInvalidateFinish(ticket, B, B + 4, w->max_guest_size());  // T1
  CHECK(!w->core.disabled());
  CHECK_EQ(w->core.invalidations_in_flight(), 0);
  CHECK(w->Follow(a.sites[0]).via == Via::kDirect);
  CHECK_EQ(w->Follow(a.sites[0]).host, b2.code);
  w->CheckExitsAgreeWithSlots();
  // The same through the hook's own control flow, in the counting mode as well
  // (there the tripwire only counts, so only the class it lands in tells).
  for (int mode : {modavd_chain::kModeLink, modavd_chain::kModeObserve}) {
    auto w2 = FastWorld(mode);
    Region* a2 = nullptr;
    bool retranslated = false;
    CountingEnv env = Around(
        w2.get(), B, B + 4, true,
        [&] {
          a2 = &w2->Publish(A, {{B, false}});
          w2->Publish(B, {});
          // The translator's half again (it ran before the publication here): the
          // slot B was just given is taken.
          w2->OrigInvalidate(B, B + 4);
        },
        [&] {
          if (retranslated) return;
          retranslated = true;
          w2->Publish(B, {});
        });
    CHECK(retranslated);
    CHECK_EQ(env.locked, 1);
    CHECK(!w2->core.disabled());
    CHECK_EQ(w2->core.counters().tripwire, 0);
    CHECK_EQ(w2->core.counters().tripwire_benign, 1);
    CHECK_EQ(w2->core.Snapshot().inv_fast_escalated, 1);
    CHECK_EQ(w2->core.invalidations_in_flight(), 0);
    CHECK(a2 != nullptr);
    if (mode == modavd_chain::kModeLink) CHECK(w2->Follow(a2->sites[0]).via == Via::kDirect);
    w2->CheckExitsAgreeWithSlots();
  }
}

CHAIN_TEST(a_second_half_after_chaining_went_off_counts_nothing) {
  // Chaining turned off between FastInvalidateEnd() and FastInvalidateFinish():
  // the ticket is released, nothing is counted (like the locked halves, which
  // return at once). review-fastpath P3-5.
  auto w = FastWorld();
  const uint64_t A = At(5, 10), B = At(2, 100);
  const int ticket = w->core.FastInvalidateBegin(B, B + 4, w->max_guest_size());
  CHECK(ticket >= 0);
  w->Publish(A, {{B, false}});
  w->Publish(B, {});
  w->OrigInvalidate(B, B + 4);
  CHECK(!w->core.FastInvalidateEnd(ticket, B, B + 4, w->max_guest_size()));
  w->core.DisableAll(modavd_chain::kDisabledExternal);
  const Counters before = w->core.Snapshot();
  w->core.FastInvalidateFinish(ticket, B, B + 4, w->max_guest_size());
  const Counters after = w->core.Snapshot();
  CHECK_EQ(after.inv_fast_escalated, 0);
  CHECK_EQ(after.inv_heavy_hit, before.inv_heavy_hit);
  CHECK_EQ(after.inv_late, before.inv_late);
  CHECK_EQ(after.inv_calls, 1);  // counted when the ticket was taken, before the switch-off
  CHECK_EQ(w->core.invalidations_in_flight(), 0);
  w->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(a_ticket_excuses_exactly_its_own_range) {
  {
    // Exclusive above: a slot at `end` that changes behind our back is damage.
    auto w = FastWorld();
    const uint64_t R = At(3, 0), X = R + 64, A = At(5, 0);
    const int ticket = w->InvBefore(R, R + 64);
    CHECK(ticket >= 0);
    w->Publish(X, {});
    Region& a = w->Publish(A, {{X, false}});
    CHECK(w->Follow(a.sites[0]).via == Via::kDirect);
    *w->Slot(X) = w->NotTranslated();  // not through InvalidateGuestRange
    w->Publish(X, {});
    CHECK(w->core.disabled());
    CHECK_EQ(w->core.disable_reason(), modavd_chain::kDisabledTripwire);
    CHECK_EQ(w->core.counters().tripwire, 1);
    w->InvAfter(R, R + 64, ticket);
    CHECK_EQ(w->core.invalidations_in_flight(), 0);
  }
  {
    // Widened below by the largest guest size seen, like the locked path's ranges:
    // a region that starts below the range and reaches into it is the translator's
    // to take.
    auto w = FastWorld();
    const uint64_t R = At(3, 8), X = R - 8;
    const int ticket = w->InvBefore(R, R + 64);
    CHECK(ticket >= 0);
    w->Publish(X, {}, true, 16);   // [X, X+16) overlaps R
    w->OrigInvalidate(R, R + 64);
    CHECK_EQ(w->SlotValue(X), w->NotTranslated());
    w->Publish(X, {}, true, 16);
    CHECK(!w->core.disabled());
    CHECK_EQ(w->core.counters().tripwire, 0);
    CHECK_EQ(w->core.counters().tripwire_benign, 1);
    w->InvAfter(R, R + 64, ticket);
    CHECK(!w->core.disabled());
    w->CheckExitsAgreeWithSlots();
  }
  {
    // And all of it, up to its last byte.
    auto w = FastWorld();
    const uint64_t R = At(3, 0), X = R + 60;
    const int ticket = w->InvBefore(R, R + 64);
    CHECK(ticket >= 0);
    w->Publish(X, {});
    w->OrigInvalidate(R, R + 64);
    w->Publish(X, {});
    CHECK(!w->core.disabled());
    CHECK_EQ(w->core.counters().tripwire, 0);
    CHECK_EQ(w->core.counters().tripwire_benign, 1);
    w->InvAfter(R, R + 64, ticket);
    CHECK(!w->core.disabled());
    CHECK_EQ(w->core.invalidations_in_flight(), 0);
  }
}

CHAIN_TEST(ranges_a_ticket_cannot_describe_or_check_are_refused) {
  auto w = FastWorld();
  Chainer& core = w->core;
  // Empty and reversed.
  CHECK_EQ(core.FastInvalidateBegin(kCold + 8, kCold + 8, 0), Chainer::kFastRefused);
  CHECK_EQ(core.FastInvalidateBegin(kCold + 64, kCold, 0), Chainer::kFastRefused);
  // Longer than the 16-bit length of a ticket; the longest that fits is taken.
  CHECK_EQ(core.FastInvalidateBegin(kCold, kCold + 0x10000, 0), Chainer::kFastRefused);
  int t = core.FastInvalidateBegin(kCold, kCold + 0xffff, 0);
  CHECK(t >= 0);
  CHECK(core.FastInvalidateEnd(t, kCold, kCold + 0xffff, 0));
  // A start that does not fit in 48 bits.
  const uint64_t high = uint64_t{1} << 48;
  CHECK_EQ(core.FastInvalidateBegin(high + kCold, high + kCold + 64, 0), Chainer::kFastRefused);
  // More pages than a ticket is checked for (the widening counts).
  CHECK_EQ(core.FastInvalidateBegin(kCold, kCold + 64, 40 * 4096), Chainer::kFastRefused);
  auto w2 = FastWorld();
  t = w2->core.FastInvalidateBegin(kCold, kCold + 64, 20 * 4096);
  CHECK(t >= 0);
  // ... also when it only grew while the translator ran: then the lock decides.
  CHECK(!w2->core.FastInvalidateEnd(t, kCold, kCold + 64, 40 * 4096));
  w2->core.FastInvalidateFinish(t, kCold, kCold + 64, 40 * 4096);
  CHECK_EQ(w2->core.invalidations_in_flight(), 0);
  CHECK_EQ(core.Snapshot().inv_fast, 1);
  CHECK_EQ(core.invalidations_in_flight(), 0);
  // What a refused range does next is the locked path, as before.
  CountingEnv env = Around(w.get(), kCold, kCold + 0x10000);
  CHECK_EQ(env.locked, 2);
  CHECK_EQ(core.Snapshot().inv_calls, 2);
  CHECK_EQ(core.Snapshot().inv_fast, 1);
}

CHAIN_TEST(the_widening_covers_everything_that_is_linked) {
  // X sits at the end of page 0 and is 64 guest bytes long: it reaches into page 1.
  const uint64_t X = At(0, 1020), A = At(0, 10), A_far = At(5, 10);
  const uint64_t start = At(1, 2), end = start + 8;  // page 1 only, inside X
  {
    // Linked before the first half looks: the pages to check include X's.
    auto w = FastWorld();
    w->Publish(X, {}, true, 64);
    Region& a = w->Publish(A, {{X, false}});
    CHECK(w->Follow(a.sites[0]).via == Via::kDirect);
    const int ticket = w->InvBefore(start, end);
    CHECK_EQ(ticket, Chainer::kFastRefused);
    CHECK(w->Follow(a.sites[0]).via == Via::kStub);  // before the translator runs
    CHECK_EQ(w->core.counters().inv_suspended, 1);
    w->OrigInvalidate(start, end);
    CHECK_EQ(w->SlotValue(X), w->NotTranslated());
    w->InvAfter(start, end, ticket);
    w->CheckExitsAgreeWithSlots();
  }
  {
    // The caller's reading of max_guest_size_ may be older than the link: the core
    // widens by what it was told when the region was published, and it was told
    // before the region was linked. X is the last thing published here, so nothing
    // after it has had a chance to pass the new size along; the range starts more
    // than any earlier region's length past the page boundary.
    auto w = FastWorld();
    Region& a = w->Publish(A, {{X, false}});  // 16 guest bytes
    w->Publish(X, {}, true, 64);              // links A's exit
    CHECK(w->Follow(a.sites[0]).via == Via::kDirect);
    const uint64_t deep = At(1, 8);           // inside X, 32 bytes into page 1
    CHECK_EQ(w->core.Snapshot().max_guest_seen, 64);
    CHECK_EQ(w->core.FastInvalidateBegin(deep, deep + 8, 0), Chainer::kFastRefused);
    CHECK_EQ(w->core.FastInvalidateBegin(deep, deep + 8, 16), Chainer::kFastRefused);
  }
  {
    // Published and linked while the ticket is out, by a region longer than
    // anything seen before: the second look uses the widening as it is then.
    auto w = FastWorld();
    const int ticket = w->InvBefore(start, end);
    CHECK(ticket >= 0);
    w->Publish(X, {}, true, 64);
    Region& a = w->Publish(A_far, {{X, false}});
    w->OrigInvalidate(start, end);
    CHECK_EQ(w->SlotValue(X), w->NotTranslated());
    CHECK(w->Follow(a.sites[0]).via == Via::kDirect);  // stale until the second half
    w->InvAfter(start, end, ticket);
    CHECK(w->Follow(a.sites[0]).via == Via::kStub);
    CHECK_EQ(w->core.Snapshot().inv_fast_escalated, 1);
    CHECK_EQ(w->core.Snapshot().inv_late, 1);
    w->CheckExitsAgreeWithSlots();
  }
}

CHAIN_TEST(a_fork_child_drops_the_tickets_of_threads_it_does_not_have) {
  auto w = FastWorld();
  const uint64_t A = At(5, 10), B = At(2, 100);
  const int ticket = w->InvBefore(B, B + 4);  // T1, which the child will not have
  CHECK(ticket >= 0);
  Region& a = w->Publish(A, {{B, false}});
  Region& b = w->Publish(B, {});
  w->OrigInvalidate(B, B + 4);
  CHECK_EQ(w->Follow(a.sites[0]).host, b.code);
  // The child: what the fork handlers do there (chain_runtime.cc OnSettle).
  if (w->core.invalidations_in_flight() != 0) w->core.ReconcileAfterFork();
  CHECK_EQ(w->core.invalidations_in_flight(), 0);
  CHECK(w->Follow(a.sites[0]).via == Via::kStub);
  CHECK_EQ(w->core.Lookup(B).host, 0);
  w->CheckExitsAgreeWithSlots();
  // The dead ticket excuses nothing any more.
  Region& b2 = w->Publish(B, {});
  CHECK_EQ(w->Follow(a.sites[0]).host, b2.code);
  *w->Slot(B) = w->NotTranslated();
  w->Publish(B, {});
  CHECK(w->core.disabled());
  CHECK_EQ(w->core.disable_reason(), modavd_chain::kDisabledTripwire);
}

CHAIN_TEST(with_chaining_off_the_call_is_forwarded_and_not_counted) {
  auto w = FastWorld();
  w->Publish(At(0, 10), {});
  Around(w.get(), kCold, kCold + 64);
  CHECK_EQ(w->core.Snapshot().inv_calls, 1);
  w->core.DisableAll(modavd_chain::kDisabledExternal);
  CHECK_EQ(w->core.FastInvalidateBegin(kCold, kCold + 64, 0), Chainer::kFastOff);
  CountingEnv env = Around(w.get(), kCold, kCold + 64);
  CHECK_EQ(env.locked, 0);
  CHECK_EQ(env.original, 1);
  CountingEnv on_page = Around(w.get(), At(0, 10), At(0, 10) + 64);
  CHECK_EQ(on_page.locked, 0);
  CHECK_EQ(on_page.original, 1);
  CHECK_EQ(w->core.Snapshot().inv_calls, 1);  // as the locked path: nothing is counted once off
  CHECK_EQ(w->core.Snapshot().inv_fast, 1);
  CHECK_EQ(w->core.invalidations_in_flight(), 0);
}

CHAIN_TEST(the_front_says_off_only_once_every_exit_is_back) {
  // DisableAll() walks the targets under the chain lock; the front reads "off"
  // without it and, seeing it, forwards the call without the lock. Were "off"
  // visible before the walk is through, a call on another thread could take a
  // linked target's slot and return while an exit still jumped straight to the code
  // it took (P). So in the middle of the walk the front answers as if chaining were
  // on: a range with a target is refused (its caller waits for the lock, behind the
  // walk, and finds chaining off there); a range no target was ever on gets a ticket.
  auto w = FastWorld();
  const uint64_t A = At(0, 10), B = At(0, 20), C = At(3, 0);
  Region& a = w->Publish(A, {{B, false}});
  Region& b = w->Publish(B, {{A, false}, {C, true}});
  Region& c = w->Publish(C, {{B, false}});
  CHECK_EQ(w->CountVia(Via::kDirect), 4);
  bool asked = false;
  int on_b = 0, cold = 0;
  size_t stale_at_return = 0;
  w->in_disable = [&](uint32_t walked) {
    if (asked || walked != 0) return;  // nothing walked yet: every link is still there
    asked = true;
    on_b = w->core.FastInvalidateBegin(B, B + 4, w->max_guest_size());
    cold = w->core.FastInvalidateBegin(kCold, kCold + 64, w->max_guest_size());
    if (cold >= 0) CHECK(w->core.FastInvalidateEnd(cold, kCold, kCold + 64, w->max_guest_size()));
    if (on_b == Chainer::kFastOff) {
      // What the hook does with that answer: the translator's call, then return.
      w->OrigInvalidate(B, B + 4);
      stale_at_return = w->CountStaleDirect();
    }
  };
  w->core.DisableAll(modavd_chain::kDisabledExternal);
  w->in_disable = nullptr;
  CHECK(asked);
  CHECK_EQ(on_b, Chainer::kFastRefused);
  CHECK(cold >= 0);
  CHECK_EQ(stale_at_return, 0);
  if (on_b == Chainer::kFastRefused) {
    // The refused call goes on the locked way (chain_invalidate.h), getting the lock
    // once the walk has let go of it: both halves find chaining off, count nothing
    // and return at once.
    const uint64_t calls = w->core.counters().inv_calls;
    w->core.CountFastRefusal(Chainer::kWhyBit);
    w->core.BeforeInvalidate(B, B + 4, w->max_guest_size());
    w->OrigInvalidate(B, B + 4);
    w->core.AfterInvalidate(B, B + 4, w->max_guest_size());
    CHECK_EQ(w->core.counters().inv_calls, calls);
    CHECK_EQ(w->core.counters().inv_refused_bit, 0);
  }
  CHECK_EQ(w->SlotValue(B), w->NotTranslated());
  CHECK_EQ(w->CountStaleDirect(), 0);
  CHECK_EQ(w->CountVia(Via::kDirect), 0);
  CHECK(w->Follow(a.sites[0]).via == Via::kStub);
  CHECK(w->Follow(c.sites[0]).via == Via::kStub);
  CHECK(w->Follow(b.sites[1]).via == Via::kStub);
  w->CheckExitsAgreeWithSlots();
  // Done now: the front forwards without the lock.
  CHECK_EQ(w->core.FastInvalidateBegin(kCold, kCold + 64, 0), Chainer::kFastOff);
  CHECK_EQ(w->core.invalidations_in_flight(), 0);
}

CHAIN_TEST(a_fork_child_that_has_not_adopted_the_state_takes_the_lock) {
  // Only taking the lock adopts the state (and turns chaining off there); a child
  // that never took it must not get past the front.
  auto w = FastWorld();
  CountingEnv env = Around(w.get(), kCold, kCold + 64, /*own=*/false);
  CHECK_EQ(env.locked, 2);
  CHECK_EQ(env.original, 1);
  CHECK_EQ(w->core.Snapshot().inv_fast, 0);
  CHECK_EQ(w->core.Snapshot().inv_calls, 1);
}

CHAIN_TEST(the_switch_off_means_every_call_takes_the_lock) {
  auto w = std::make_unique<World>();
  w->core_fast_invalidate = false;  // modavd.chain.fastinv=0
  w->fast_inv = true;
  CHECK(w->Init(modavd_chain::kModeLink));
  CHECK_EQ(w->core.FastInvalidateBegin(kCold, kCold + 64, 0), Chainer::kFastRefused);
  CountingEnv env = Around(w.get(), kCold, kCold + 64);
  CHECK_EQ(env.locked, 2);
  CHECK_EQ(w->core.Snapshot().inv_fast, 0);
  CHECK_EQ(w->core.Snapshot().inv_calls, 1);
}

CHAIN_TEST(tickets_run_out_and_come_back) {
  auto w = FastWorld();
  Chainer& core = w->core;
  int tickets[Chainer::kFastSlots];
  for (int i = 0; i < Chainer::kFastSlots; ++i) {
    tickets[i] = core.FastInvalidateBegin(kCold + 4096 * i, kCold + 4096 * i + 64, 0);
    CHECK(tickets[i] >= 0);
    for (int j = 0; j < i; ++j) CHECK(tickets[j] != tickets[i]);
  }
  CHECK_EQ(core.invalidations_in_flight(), static_cast<unsigned>(Chainer::kFastSlots));
  CHECK_EQ(core.FastInvalidateBegin(kCold, kCold + 64, 0), Chainer::kFastRefused);
  for (int i = 0; i < Chainer::kFastSlots; ++i) {
    CHECK(core.FastInvalidateEnd(tickets[i], kCold + 4096 * i, kCold + 4096 * i + 64, 0));
  }
  CHECK_EQ(core.invalidations_in_flight(), 0);
  // A ticket is given back every time, so a single thread never runs out.
  for (int i = 0; i < 1000; ++i) {
    const int t = core.FastInvalidateBegin(kCold + 64 * i, kCold + 64 * i + 64, 0);
    CHECK(t >= 0);
    CHECK(core.FastInvalidateEnd(t, kCold + 64 * i, kCold + 64 * i + 64, 0));
  }
  CHECK_EQ(core.Snapshot().inv_fast, static_cast<uint64_t>(Chainer::kFastSlots) + 1000);
  CHECK_EQ(core.invalidations_in_flight(), 0);
}

CHAIN_TEST(refusals_are_counted_by_their_reason) {
  // invr= on the st line (review-fastpath P3-3): when invf= is low on a device,
  // this says which of the front's conditions sent the calls to the locked path.
  auto w = FastWorld();
  const uint64_t A = At(5, 10), B = At(2, 100);
  w->Publish(A, {{B, false}});
  w->Publish(B, {});
  auto refused = [&](uint64_t start, uint64_t end, int expect_why) {
    int why = -1;
    CHECK_EQ(w->core.FastInvalidateBegin(start, end, w->max_guest_size(), &why),
             Chainer::kFastRefused);
    CHECK_EQ(why, expect_why);
  };
  int why = -1;
  const int t = w->core.FastInvalidateBegin(kCold, kCold + 64, w->max_guest_size(), &why);
  CHECK(t >= 0);
  CHECK_EQ(why, Chainer::kWhyNone);
  CHECK(w->core.FastInvalidateEnd(t, kCold, kCold + 64, w->max_guest_size()));
  refused(kCold + 64, kCold, Chainer::kWhyRange);
  refused(kCold, kCold + 0x10000, Chainer::kWhyRange);
  refused(At(5, 500), At(5, 500) + 64, Chainer::kWhyBit);
  // Through the hook: one of each, counted under the lock.
  CHECK_EQ(Around(w.get(), kCold, kCold + 0x10000).locked, 2);              // range
  CHECK_EQ(Around(w.get(), At(5, 500), At(5, 500) + 64).locked, 2);         // bit
  CHECK_EQ(Around(w.get(), At(5, 500), At(5, 500) + 64).locked, 2);         // bit
  CHECK_EQ(Around(w.get(), kCold, kCold + 64, /*own=*/false).locked, 2);    // unadopted
  int tickets[Chainer::kFastSlots];
  for (int i = 0; i < Chainer::kFastSlots; ++i) {
    tickets[i] = w->core.FastInvalidateBegin(kCold + 4096 * i, kCold + 4096 * i + 64, 0);
    CHECK(tickets[i] >= 0);
  }
  refused(kCold, kCold + 64, Chainer::kWhyTickets);
  CHECK_EQ(Around(w.get(), kCold, kCold + 64).locked, 2);                   // tickets
  for (int i = 0; i < Chainer::kFastSlots; ++i) {
    CHECK(w->core.FastInvalidateEnd(tickets[i], kCold + 4096 * i, kCold + 4096 * i + 64, 0));
  }
  CHECK_EQ(Around(w.get(), kCold, kCold + 64).locked, 0);                   // not a refusal
  Counters c = w->core.Snapshot();
  CHECK_EQ(c.inv_refused_range, 1);
  CHECK_EQ(c.inv_refused_pages, 0);
  CHECK_EQ(c.inv_refused_bit, 2);
  CHECK_EQ(c.inv_refused_tickets, 1);
  CHECK_EQ(c.inv_refused_unadopted, 1);
  // Every call that took the locked path from the start is one of them.
  CHECK_EQ(c.inv_calls - c.inv_fast, 5);
  // Widened past kFastMaxPages: its own world, the widening only ever grows.
  auto wide = FastWorld();
  wide->SetMaxGuestSize(40 * 4096);
  why = -1;
  CHECK_EQ(wide->core.FastInvalidateBegin(kCold, kCold + 64, wide->max_guest_size(), &why),
           Chainer::kFastRefused);
  CHECK_EQ(why, Chainer::kWhyPages);
  CHECK_EQ(Around(wide.get(), kCold, kCold + 64).locked, 2);
  CHECK_EQ(wide->core.Snapshot().inv_refused_pages, 1);
  CHECK_EQ(wide->core.Snapshot().inv_refused_range + wide->core.Snapshot().inv_refused_bit, 0);
  // The switch off: every call refused, none of them counted by reason.
  auto off = std::make_unique<World>();
  off->core_fast_invalidate = false;
  off->fast_inv = true;
  CHECK(off->Init(modavd_chain::kModeLink));
  why = -1;
  CHECK_EQ(off->core.FastInvalidateBegin(kCold, kCold + 64, 0, &why), Chainer::kFastRefused);
  CHECK_EQ(why, Chainer::kWhyOff);
  CHECK_EQ(Around(off.get(), kCold, kCold + 64).locked, 2);
  const Counters o = off->core.Snapshot();
  CHECK_EQ(o.inv_refused_range + o.inv_refused_pages + o.inv_refused_bit + o.inv_refused_tickets +
               o.inv_refused_unadopted,
           0);
  // Once chaining is off nothing is counted, by reason or otherwise.
  w->core.DisableAll(modavd_chain::kDisabledExternal);
  Around(w.get(), kCold, kCold + 64, /*own=*/false);
  c = w->core.Snapshot();
  CHECK_EQ(c.inv_refused_unadopted, 1);
}

// --- the same operations on both paths -------------------------------------------

namespace {

// Everything a Counters holds except what legitimately differs between the paths:
// inv_full_scans (how often the locked halves walked the whole table: a cost, and
// the lock-free front never walks it) and the front's own two counters.
#define DIFF_COUNTERS(X)                                                                        \
  X(heavy_regions) X(heavy_bytes) X(heavy_outside) X(heavy_published) X(heavy_lost) X(exits)     \
  X(exits_adjacent) X(exits_signal) X(exits_max_region) X(shape_unknown) X(slot_mismatch)        \
  X(scan_overflow) X(targets) X(table_full) X(slot_conflict) X(sites) X(left_unreachable)        \
  X(published_live) X(linked_inplace) X(backfilled) X(backfill_targets) X(target_outside)        \
  X(linked_targets) X(linked_sites) X(inv_calls) X(inv_bytes) X(inv_max_bytes) X(inv_heavy_hit)  \
  X(inv_suspended) X(inv_relinked) X(inv_late) X(tripwire) X(tripwire_benign)                    \
  X(self_slot_mismatch) X(self_check_fail) X(audit_checked) X(audit_fail) X(disable_unlinked)    \
  X(unlink_writes) X(pad_writes) X(inv_untracked) X(max_guest_seen)

struct DiffOpts {
  uint64_t seed = 1;
  int steps = 12000;
  int mode = modavd_chain::kModeLink;
  int full_every = 1;      // compare every target and every exit each N steps
  int cold_burst = 0;      // whole cold-line invalidations per flusher burst; 0: no flusher
  int disable_at = -1;
  int fork_at = -1;
  int audit_every = 0;
  bool poison = false;
  size_t max_regions = 3500;
  uint64_t frontier_step = 64;  // pcs the frontier of new code moves per pick (1024 = a page)
};

struct DiffStats {
  uint64_t inv_calls = 0, fast = 0, escalated = 0, late = 0, suspended = 0, relinked = 0, hits = 0;
  uint64_t benign = 0, lost = 0, backfilled = 0;
  size_t regions = 0;
};

// Where a value points, in terms that do not depend on where a world's memory is.
uint64_t Rel(const World& w, uint64_t v) {
  if (v == 0) return 0;
  if (v == w.NotTranslated()) return 1;
  if (v == w.Translating()) return 2;
  if (v == w.Invalidating()) return 3;
  if (v >= w.window_begin() && v < w.pads_end() + World::kOutsideBytes) {
    return (uint64_t{1} << 40) + (v - w.window_begin());  // window, stubs, pads, outside: one block
  }
  return ~uint64_t{0};
}

class Pair {
 public:
  explicit Pair(const DiffOpts& o) : o_(o), rng_(o.seed) {
    for (int k = 0; k < 2; ++k) {
      w_[k] = FastWorld(o.mode, /*fast=*/k == 1, kNumPcs, 1u << 15, 1u << 16, o.poison);
    }
  }
  World& ref() { return *w_[0]; }
  World& fast() { return *w_[1]; }

  DiffStats Run() {
    const int failures_at_start = Failures();
    for (int s = 0; s < o_.steps && Failures() == failures_at_start; ++s) {
      if (s == o_.disable_at) {
        for (auto& w : w_) w->core.DisableAll(modavd_chain::kDisabledExternal);
      }
      if (s == o_.fork_at) Fork();
      if (o_.audit_every > 0 && s % o_.audit_every == 0) {
        for (auto& w : w_) w->Audit(64);
      }
      const int actor = static_cast<int>(rng_.Below(o_.cold_burst > 0 ? 6 : 5));
      if (actor < 3) {
        StepTranslator(&tr_[actor]);
      } else if (actor < 5) {
        StepInvalidator(&inv_[actor - 3], /*flusher=*/false);
      } else {
        StepFlusher();
      }
      CompareCounters();
      if (o_.full_every > 0 && s % o_.full_every == 0) CompareEverything(/*strict=*/false);
    }
    // Let everybody finish, then the strict form.
    for (Invalidator& i : inv_) {
      while (i.step != 0) StepInvalidator(&i, false);
    }
    while (flush_.step != 0) StepInvalidator(&flush_, true);
    for (Translator& t : tr_) {
      while (t.step != 0) StepTranslator(&t);
    }
    CompareCounters();
    CompareEverything(/*strict=*/true);
    DiffStats st;
    const Counters c = fast().core.Snapshot();
    st.inv_calls = c.inv_calls;
    st.fast = c.inv_fast;
    st.escalated = c.inv_fast_escalated;
    st.late = c.inv_late;
    st.suspended = c.inv_suspended;
    st.relinked = c.inv_relinked;
    st.hits = c.inv_heavy_hit;
    st.benign = c.tripwire_benign;
    st.lost = c.heavy_lost;
    st.backfilled = c.backfilled;
    st.regions = fast().regions.size();
    CHECK_EQ(ref().core.Snapshot().inv_fast, 0);
    CHECK_EQ(c.tripwire, 0);
    CHECK_EQ(c.audit_fail, 0);
    CHECK_EQ(c.self_check_fail, 0);
    if (o_.disable_at < 0) CHECK(!fast().core.disabled());
    return st;
  }

 private:
  static constexpr size_t kNumPcs = size_t{1} << 19;  // 512 guest pages
  static constexpr uint64_t kHot = 160;               // pcs on page 0 that everything keeps hitting
  struct Translator {
    int step = 0;  // 0 idle, 1 begun+emitted, 2 hooked before, 3 published
    size_t region = 0;
  };
  struct Invalidator {
    int step = 0;  // 0 idle, 1 first half done, 2 translator done
    uint64_t start = 0, end = 0;
    int ticket[2] = {Chainer::kFastRefused, Chainer::kFastRefused};
  };

  uint64_t HotPc() { return World::Pc(rng_.Below(kHot) * 4); }
  // New code keeps appearing on pages nothing has run on yet: the frontier moves
  // up a page every few picks.
  uint64_t RoamingPc() {
    const uint64_t pc = World::Pc(frontier_ + rng_.Below(1024));
    if (frontier_ + 16384 < kNumPcs) frontier_ += o_.frontier_step;
    return pc;
  }
  // Where an invalidation of "new code" goes: the page being filled or one of the
  // next three, which nothing has run on yet.
  uint64_t NearFrontier() { return World::Pc(frontier_ + rng_.Below(4096)); }
  uint64_t SomePc() { return rng_.Below(2) == 0 ? HotPc() : RoamingPc(); }

  void StepTranslator(Translator* t) {
    switch (t->step) {
      case 0: {
        if (ref().regions.size() >= o_.max_regions) break;
        const uint64_t pc = SomePc();
        bool heavy = true;
        CHECK_EQ(Rel(ref(), ref().SlotValue(pc)), Rel(fast(), fast().SlotValue(pc)));
        if (ref().SlotValue(pc) == ref().NotTranslated()) {
          heavy = rng_.Below(3) != 0;
        } else if (!(ref().HoldsLight(pc) && rng_.Below(2) == 0)) {
          break;  // AddAndLockForTranslation refuses
        }
        std::vector<ExitSpec> exits;
        const int n = static_cast<int>(rng_.Below(5));
        for (int k = 0; k < n; ++k) exits.push_back({SomePc(), rng_.Below(3) == 0});
        const uint32_t guest_size = 4 * static_cast<uint32_t>(1 + rng_.Below(16));
        const bool in_window = rng_.Below(16) != 0;
        const unsigned lead = static_cast<unsigned>(rng_.Below(4));
        for (auto& w : w_) {
          w->BeginTranslation(pc);
          w->Emit(pc, exits, in_window, guest_size, lead, heavy);
        }
        known_.push_back(pc);
        for (const ExitSpec& e : exits) known_.push_back(e.pc);
        t->region = ref().regions.size() - 1;
        t->step = 1;
        break;
      }
      case 1:
        for (auto& w : w_) w->HookBefore(w->regions[t->region]);
        t->step = 2;
        break;
      case 2:
        for (auto& w : w_) w->OrigSetTranslated(w->regions[t->region]);
        t->step = 3;
        break;
      case 3:
        for (auto& w : w_) w->HookAfter(w->regions[t->region]);
        t->step = 0;
        break;
    }
  }

  void StepInvalidator(Invalidator* i, bool flusher) {
    switch (i->step) {
      case 0:
        if (!flusher) {
          if (rng_.Below(3) != 0) break;  // translation is the common event
          // On hot code, or where new code is appearing right now.
          i->start = (rng_.Below(3) == 0 ? HotPc() : NearFrontier()) + 4 * rng_.Below(2);
          i->end = i->start + 4 * (1 + rng_.Below(rng_.Below(40) == 0 ? 400 : 16));
        }
        for (int k = 0; k < 2; ++k) i->ticket[k] = w_[k]->InvBefore(i->start, i->end);
        CHECK_EQ(i->ticket[0], Chainer::kFastRefused);  // the reference never asks the front
        i->step = 1;
        break;
      case 1:
        for (auto& w : w_) w->OrigInvalidate(i->start, i->end);
        i->step = 2;
        break;
      case 2:
        for (int k = 0; k < 2; ++k) w_[k]->InvAfter(i->start, i->end, i->ticket[k]);
        i->step = 0;
        break;
    }
  }

  // The guest flushing its instruction cache one 64-byte line at a time: mostly
  // over code that has never run (whole calls, back to back), now and then over a
  // page that has (interleaved with everybody else).
  void StepFlusher() {
    if (flush_.step != 0) {
      StepInvalidator(&flush_, true);
      return;
    }
    const uint64_t kind = rng_.Below(16);
    if (kind < 13) {
      for (int n = 0; n < o_.cold_burst; ++n, cold_line_ += 64) {
        for (auto& w : w_) w->Invalidate(cold_line_, cold_line_ + 64);
      }
      flushed_ += static_cast<uint64_t>(o_.cold_burst);
      return;
    }
    // A line of real code: on the hot page, or near where code is appearing.
    const uint64_t line = (kind == 13 ? HotPc() : NearFrontier()) & ~uint64_t{63};
    flush_.start = line;
    flush_.end = line + 64;
    ++flushed_;
    StepInvalidator(&flush_, true);
  }

  void Fork() {
    // The child: only this thread is left; everybody else vanishes with whatever
    // they were doing.
    for (Translator& t : tr_) t.step = 0;
    for (Invalidator& i : inv_) i.step = 0;
    flush_.step = 0;
    for (auto& w : w_) {
      if (w->core.invalidations_in_flight() != 0) w->core.ReconcileAfterFork();
      CHECK_EQ(w->core.invalidations_in_flight(), 0);
      w->CheckExitsAgreeWithSlots();
    }
  }

  void CompareCounters() {
    const Counters a = ref().core.Snapshot();
    const Counters b = fast().core.Snapshot();
#define X(field) CHECK_EQ(a.field, b.field);
    DIFF_COUNTERS(X)
#undef X
    CHECK_EQ(ref().core.disabled() ? 1 : 0, fast().core.disabled() ? 1 : 0);
    CHECK_EQ(ref().core.disable_reason(), fast().core.disable_reason());
    // (Once disabled the locked path leaves its in-flight count where it was.)
    if (!ref().core.disabled()) {
      CHECK_EQ(ref().core.invalidations_in_flight(), fast().core.invalidations_in_flight());
    }
  }

  bool InStaleWindow(uint64_t pc) const {
    auto covers = [pc](const Invalidator& i) {
      return i.step == 2 && pc < i.end && pc + 64 > i.start;
    };
    return covers(inv_[0]) || covers(inv_[1]) || covers(flush_);
  }

  void CompareEverything(bool strict) {
    std::sort(known_.begin(), known_.end());
    known_.erase(std::unique(known_.begin(), known_.end()), known_.end());
    for (uint64_t pc : known_) {
      CHECK_EQ(Rel(ref(), ref().SlotValue(pc)), Rel(fast(), fast().SlotValue(pc)));
      const Chainer::TargetView a = ref().core.Lookup(pc);
      const Chainer::TargetView b = fast().core.Lookup(pc);
      CHECK_EQ(a.found ? 1 : 0, b.found ? 1 : 0);
      CHECK_EQ(a.state, b.state);
      CHECK_EQ(a.sites, b.sites);
      CHECK_EQ(Rel(ref(), a.host), Rel(fast(), b.host));
      CHECK_EQ(Rel(ref(), a.stub), Rel(fast(), b.stub));
      CHECK_EQ(Rel(ref(), a.pad), Rel(fast(), b.pad));
    }
    CHECK_EQ(ref().regions.size(), fast().regions.size());
    size_t direct = 0;
    for (size_t r = 0; r < ref().regions.size() && r < fast().regions.size(); ++r) {
      const Region& ra = ref().regions[r];
      const Region& rb = fast().regions[r];
      CHECK_EQ(Rel(ref(), ra.code), Rel(fast(), rb.code));
      for (size_t k = 0; k < ra.sites.size(); ++k) {
        const World::Landing la = ref().Follow(ra.sites[k]);
        const World::Landing lb = fast().Follow(rb.sites[k]);
        CHECK(lb.via != Via::kBroken);
        CHECK_EQ(static_cast<int>(la.via), static_cast<int>(lb.via));
        CHECK_EQ(Rel(ref(), la.host), Rel(fast(), lb.host));
        CHECK_EQ(la.padded ? 1 : 0, lb.padded ? 1 : 0);
        direct += lb.via == Via::kDirect ? 1 : 0;
        // The property itself, on the world that used the lock-free front: an exit
        // lands where its target's slot points, except a direct link inside a
        // range whose translator half has run and whose second half has not.
        if (lb.host != fast().SlotValue(rb.site_pcs[k])) {
          CHECK(!strict && lb.via == Via::kDirect && InStaleWindow(rb.site_pcs[k]));
        }
      }
    }
    if (strict) {
      // (A locked first half that ran before a disable is never counted back out:
      // AfterInvalidate returns at once when chaining is off. Tickets always are.)
      if (!fast().core.disabled()) CHECK_EQ(fast().core.invalidations_in_flight(), 0);
      CHECK(fast().core.invalidations_in_flight() <= ref().core.invalidations_in_flight());
      CHECK_EQ(fast().core.counters().linked_sites, direct);
      fast().CheckExitsAgreeWithSlots();
      ref().CheckExitsAgreeWithSlots();
    }
  }

  DiffOpts o_;
  Rng rng_;
  std::unique_ptr<World> w_[2];
  Translator tr_[3];
  Invalidator inv_[2];
  Invalidator flush_;
  uint64_t frontier_ = 4096;  // pc index: page 4 and up is where new code appears
  uint64_t cold_line_ = kCold;
  uint64_t flushed_ = 0;
  std::vector<uint64_t> known_;
};

void Report(const char* what, const DiffStats& s) {
  printf("    %s: %zu regions, %llu invalidations (%llu through the front, %llu of those finished "
         "under the lock), suspended %llu, relinked %llu, late %llu, hits %llu, benign tripwires "
         "%llu, lost translations %llu, backfilled %llu\n",
         what, s.regions, static_cast<unsigned long long>(s.inv_calls),
         static_cast<unsigned long long>(s.fast), static_cast<unsigned long long>(s.escalated),
         static_cast<unsigned long long>(s.suspended), static_cast<unsigned long long>(s.relinked),
         static_cast<unsigned long long>(s.late), static_cast<unsigned long long>(s.hits),
         static_cast<unsigned long long>(s.benign), static_cast<unsigned long long>(s.lost),
         static_cast<unsigned long long>(s.backfilled));
}

}  // namespace

CHAIN_TEST(both_paths_agree_step_by_step_when_linking) {
  for (uint64_t seed : {0x71a5c0de01ull, 0x72feedf00dull, 0x73c0ffee03ull}) {
    DiffOpts o;
    o.seed = seed;
    const DiffStats s = Pair(o).Run();
    Report("link", s);
    // The run must have used the front, and must have hit its race.
    CHECK(s.fast > 200);
    CHECK(s.escalated > 5);
    CHECK(s.suspended > 50);
    CHECK(s.late > 0);
    CHECK(s.relinked > 0);
    CHECK(s.lost > 0);
    CHECK(s.backfilled > 100);
  }
}

CHAIN_TEST(both_paths_agree_with_audits_and_rcx_pads) {
  DiffOpts o;
  o.seed = 0x74a0d17ed4ull;
  o.audit_every = 37;
  o.poison = true;
  const DiffStats s = Pair(o).Run();
  Report("link, verify mode", s);
  CHECK(s.fast > 200);
  CHECK(s.escalated > 0);
}

CHAIN_TEST(both_paths_agree_in_the_counting_and_rewrite_modes) {
  // Stages 0/1 and 2: nothing is linked, so the front only has to keep the counts
  // (inv=, hit=, trip=) what they were.
  for (int mode : {static_cast<int>(modavd_chain::kModeObserve), static_cast<int>(modavd_chain::kModeRewrite)}) {
    DiffOpts o;
    o.seed = 0x75badc0de5ull + static_cast<uint64_t>(mode);
    o.mode = mode;
    const DiffStats s = Pair(o).Run();
    Report(mode == modavd_chain::kModeObserve ? "observe" : "rewrite", s);
    CHECK(s.fast > 200);
    CHECK(s.escalated > 5);
    CHECK(s.hits > 50);
    CHECK_EQ(s.suspended, 0);
    CHECK_EQ(s.late, 0);
  }
}

CHAIN_TEST(both_paths_agree_when_disabled_in_the_middle) {
  DiffOpts o;
  o.seed = 0x76d15ab1e6ull;
  o.disable_at = 6000;
  o.audit_every = 101;
  Pair p(o);
  const DiffStats s = p.Run();
  Report("disabled at step 6000", s);
  CHECK(p.fast().core.disabled());
  CHECK_EQ(p.fast().CountVia(Via::kDirect), 0);
  CHECK(s.fast > 100);
}

CHAIN_TEST(both_paths_agree_when_forked_in_the_middle) {
  // Several fork points, so that some land while tickets are out.
  for (int at : {1501, 3003, 5007, 7009, 9011}) {
    DiffOpts o;
    o.seed = 0x77f0124ed7ull + static_cast<uint64_t>(at);
    o.fork_at = at;
    o.audit_every = 53;
    const DiffStats s = Pair(o).Run();
    CHECK(s.fast > 100);
  }
}

CHAIN_TEST(the_startup_flush_pattern_agrees_on_both_paths) {
  // What the device showed (round1.md): millions of invalidations in the first
  // seconds, each exactly one 64-byte cache line, nearly all of them over code
  // that has never run, a handful over code that has; translation, backfill and
  // other invalidations go on at the same time.
  DiffOpts o;
  o.seed = 0x78f1a5400dull;
  o.steps = 120000;
  o.full_every = 4096;
  o.cold_burst = 192;
  o.max_regions = 9000;
  o.frontier_step = 16;
  const DiffStats s = Pair(o).Run();
  Report("startup flush", s);
  CHECK(s.inv_calls > 2000000);
  CHECK(s.fast > 2000000);
  CHECK(s.fast * 1000 > s.inv_calls * 990);  // the front took more than 99 % of them
  CHECK(s.escalated > 5);
  CHECK(s.hits > 50);
  CHECK(s.suspended > 50);
}

// --- real threads ----------------------------------------------------------------

namespace {

struct ThreadedEnv {
  World* w;
  std::mutex* translator;  // plays the translator's own lock
  std::mutex* chain;       // plays the chain lock
  uint64_t start, end;
  int linger;  // how long this thread is "preempted" right after the translator's half
  bool OwnProcess() { return true; }
  uint64_t MaxGuestSize() { return w->max_guest_size(); }
  void Original() {
    {
      std::lock_guard<std::mutex> g(*translator);
      w->OrigInvalidate(start, end);
    }
    for (int i = 0; i < linger; ++i) std::this_thread::yield();
  }
  template <class F>
  void Locked(F f) {
    std::lock_guard<std::mutex> g(*chain);
    f();
  }
};

}  // namespace

CHAIN_TEST(threads_invalidate_through_the_front_while_others_publish_and_backfill) {
  // Two threads translate and publish (new code on fresh pages, exits into code
  // that is hot already), two invalidate through InvalidateAround(), aiming at
  // the page the publishers are about to use. The publishers hold the chain lock
  // exactly where the hooks do; the invalidators only when the front sends them
  // there. Whenever all four are between operations the strict invariant must hold.
  constexpr size_t kNumPcs = size_t{1} << 21;  // 2048 guest pages
  auto w = FastWorld(modavd_chain::kModeLink, true, kNumPcs, 1u << 16, 1u << 17);
  std::mutex translator, chain;
  std::atomic<uint64_t> frontier{4096}, fresh_page{0}, aim{World::Pc(4096)};
  std::atomic<int> pause{0}, parked{0}, exited{0};
  std::atomic<bool> stop{false};
  std::atomic<uint64_t> invalidations{0}, published{0};
  constexpr int kWorkers = 4;
  constexpr size_t kMaxRegions = 24000;
  auto park_if_asked = [&] {
    if (pause.load() == 0) return;
    parked.fetch_add(1);
    while (pause.load() != 0) std::this_thread::yield();
    parked.fetch_sub(1);
  };
  // New code walks up through the guest pages and starts over when it runs out.
  auto roaming = [](uint64_t index) {
    return World::Pc(4096 + index % (kNumPcs - 8192));
  };
  auto publisher = [&](uint64_t seed) {
    Rng rng(seed);
    for (;;) {
      park_if_asked();
      if (stop.load()) break;
      const uint64_t kind = rng.Below(6);
      const bool hot = kind < 2;
      uint64_t pc;
      if (hot) {
        pc = World::Pc(rng.Below(160) * 4);
      } else if (kind < 4) {
        pc = roaming(frontier.fetch_add(24) + rng.Below(64));
      } else {
        // A page nothing has run on yet (until the pages run out and it wraps).
        pc = roaming(4096 * 100 + fresh_page.fetch_add(1) * 1024 + rng.Below(1024));
      }
      // Tell the invalidators where, before anything is recorded there.
      if (!hot) aim.store(pc);
      std::vector<ExitSpec> exits;
      const int n = static_cast<int>(rng.Below(4));
      for (int k = 0; k < n; ++k) {
        exits.push_back({rng.Below(2) == 0 ? World::Pc(rng.Below(160) * 4)
                                           : roaming(frontier.load() + rng.Below(512)),
                         rng.Below(3) == 0});
      }
      Region* r = nullptr;
      {
        std::lock_guard<std::mutex> g(translator);
        if (w->regions.size() >= kMaxRegions) break;
        if (w->SlotValue(pc) != w->NotTranslated()) continue;
        w->BeginTranslation(pc);
        r = &w->Emit(pc, exits, true, 4 * static_cast<uint32_t>(1 + rng.Below(16)),
                     static_cast<unsigned>(rng.Below(4)), rng.Below(4) != 0);
      }
      {
        std::lock_guard<std::mutex> g(chain);
        w->HookBefore(*r);
      }
      {
        std::lock_guard<std::mutex> g(translator);
        w->OrigSetTranslated(*r);
      }
      {
        std::lock_guard<std::mutex> g(chain);
        w->HookAfter(*r);
      }
      published.fetch_add(1);
    }
    exited.fetch_add(1);
  };
  auto invalidator = [&](uint64_t seed) {
    Rng rng(seed);
    for (;;) {
      park_if_asked();
      if (stop.load()) break;
      uint64_t start;
      int linger = 0;
      const uint64_t kind = rng.Below(8);
      if (kind == 0) {
        start = World::Pc(rng.Below(160) * 4);  // hot code
      } else if (kind < 4) {
        start = aim.load() & ~uint64_t{63};     // where a publisher is working right now
        linger = static_cast<int>(rng.Below(4));
      } else {
        start = kCold + 64 * rng.Below(1u << 20);  // code that never ran
      }
      ThreadedEnv env{w.get(), &translator, &chain, start, start + 64, linger};
      modavd_chain::InvalidateAround(&w->core, &env, start, start + 64);
      invalidations.fetch_add(1);
    }
    exited.fetch_add(1);
  };
  std::vector<std::thread> threads;
  threads.emplace_back(publisher, 0x81ull);
  threads.emplace_back(publisher, 0x82ull);
  threads.emplace_back(invalidator, 0x83ull);
  threads.emplace_back(invalidator, 0x84ull);
  int rounds = 0;
  uint64_t next_check = 1500;
  const auto t0 = std::chrono::steady_clock::now();
  const int failures_at_start = Failures();
  for (;;) {
    // A check every 1500 published regions, however fast this machine is.
    while (published.load() < next_check && exited.load() == 0 &&
           std::chrono::steady_clock::now() - t0 < std::chrono::seconds(30)) {
      std::this_thread::yield();
    }
    next_check = published.load() + 1500;
    pause.store(1);
    while (parked.load() + exited.load() != kWorkers) std::this_thread::yield();
    // A publisher leaves its loop when the world is full: that ends the run.
    const bool done = exited.load() != 0 ||
                      std::chrono::steady_clock::now() - t0 >= std::chrono::seconds(30);
    if (!done) {
      ++rounds;
      // Everybody is between operations: nothing in flight, every exit where its
      // target's slot points.
      CHECK_EQ(w->core.invalidations_in_flight(), 0);
      w->CheckExitsAgreeWithSlots();
      CHECK_EQ(w->core.counters().linked_sites, w->CountVia(Via::kDirect));
      CHECK(!w->core.disabled());
      CHECK_EQ(w->core.counters().tripwire, 0);
    }
    if (done || Failures() != failures_at_start) stop.store(true);
    pause.store(0);
    if (stop.load()) break;
  }
  for (auto& t : threads) t.join();
  CHECK_EQ(w->core.invalidations_in_flight(), 0);
  w->CheckExitsAgreeWithSlots();
  CHECK_EQ(w->core.counters().linked_sites, w->CountVia(Via::kDirect));
  CHECK(!w->core.disabled());
  CHECK(w->Audit(1u << 20) > 0);
  CHECK(!w->core.disabled());
  const Counters c = w->core.Snapshot();
  CHECK_EQ(c.tripwire, 0);
  CHECK_EQ(c.audit_fail, 0);
  printf("    %d quiescent checks, %zu regions, %llu invalidations (%llu through the front, %llu "
         "finished under the lock), suspended %llu, late %llu, hits %llu, backfilled %llu\n",
         rounds, w->regions.size(), static_cast<unsigned long long>(c.inv_calls),
         static_cast<unsigned long long>(c.inv_fast),
         static_cast<unsigned long long>(c.inv_fast_escalated),
         static_cast<unsigned long long>(c.inv_suspended), static_cast<unsigned long long>(c.inv_late),
         static_cast<unsigned long long>(c.inv_heavy_hit), static_cast<unsigned long long>(c.backfilled));
  CHECK(rounds > 3);
  CHECK(c.inv_fast > 1000);
  CHECK(c.inv_fast_escalated > 0);
  CHECK(c.backfilled > 100);
  CHECK_EQ(c.inv_calls, invalidations.load());
}

// --- what it costs here ----------------------------------------------------------

namespace {

struct HostOs {
  static int Tid() { return 1; }
  static int64_t NowNs() { return 0; }
  static void Yield() {}
  static void FutexWait(int*, int) {}
  static void FutexWake(int*) {}
};

// The hook's environment with the real chain lock (uncontended) and a translator
// that does nothing: what is left is what the hook itself adds to a call. The
// four rt_sigprocmask calls the locked path makes on the device are NOT in here
// (there is no equivalent on this host); see NOTES.md for the device figure.
struct TimingEnv {
  modavd_chain::ChainLock<HostOs>* lock;
  uint64_t max_guest_size;
  uint64_t calls = 0, locks = 0;
  bool OwnProcess() { return lock->OwnProcess(); }
  uint64_t MaxGuestSize() { return max_guest_size; }
  void Original() { ++calls; }
  template <class F>
  void Locked(F f) {
    ++locks;
    lock->Lock([] {});
    f();
    lock->Unlock();
  }
};

// `lines`: how many consecutive 64-byte lines the calls sweep over, again and again
// (a power of two), like the guest flushing a range line by line.
double NsPerCall(World* w, uint64_t first, uint64_t lines, uint64_t count, TimingEnv* env) {
  double best = 1e30;
  for (int rep = 0; rep < 3; ++rep) {
    const auto t0 = std::chrono::steady_clock::now();
    for (uint64_t i = 0; i < count; ++i) {
      const uint64_t start = first + 64 * (i & (lines - 1));
      modavd_chain::InvalidateAround(&w->core, env, start, start + 64);
    }
    const double ns = std::chrono::duration<double, std::nano>(std::chrono::steady_clock::now() - t0).count();
    best = std::min(best, ns / static_cast<double>(count));
  }
  return best;
}

}  // namespace

CHAIN_TEST(cost_of_one_call_on_this_host) {
  int mark = 0;
  modavd_chain::ChainLock<HostOs> lock;
  lock.Reset(&mark);
  // A table of the size a game has after its first seconds, so the filter and the
  // page index are not unrealistically empty.
  constexpr size_t kNumPcs = size_t{1} << 19;
  auto populate = [](World* w) {
    Rng rng(0x9001);
    for (int i = 0; i < 6000; ++i) {
      const uint64_t pc = World::Pc(rng.Below(kNumPcs - 64));
      if (w->SlotValue(pc) != w->NotTranslated()) continue;
      w->Publish(pc, {{World::Pc(rng.Below(kNumPcs - 64)), false}, {World::Pc(rng.Below(kNumPcs - 64)), true}});
    }
  };
  auto fast = FastWorld(modavd_chain::kModeLink, true, kNumPcs, 1u << 15, 1u << 16);
  populate(fast.get());
  auto locked = std::make_unique<World>();
  locked->num_pcs = kNumPcs;
  locked->core_fast_invalidate = false;
  CHECK(locked->Init(modavd_chain::kModeLink, 1u << 15, 1u << 16));
  populate(locked.get());

  TimingEnv fe{&lock, 256};
  const double fast_ns = NsPerCall(fast.get(), kCold, 1u << 20, 10000000, &fe);  // 64 MiB of lines
  CHECK_EQ(fe.calls, uint64_t{3} * 10000000);
  // The page filter is a hash: a page without targets can share a bit with one
  // that has some and then takes the lock for nothing. Rare, never wrong.
  const double false_hits = static_cast<double>(fe.locks) / 2.0 / static_cast<double>(fe.calls);
  CHECK(false_hits < 0.01);
  TimingEnv le{&lock, 256};
  const double locked_ns = NsPerCall(locked.get(), kCold, 1u << 20, 3000000, &le);
  CHECK_EQ(le.locks, uint64_t{2} * 3 * 3000000);
  // The locked path when the page does have targets (the front refuses, then both
  // halves look the range up): lines inside the populated guest range.
  TimingEnv he{&lock, 256};
  const double refused_ns = NsPerCall(fast.get(), World::Pc(0), 1u << 15, 3000000, &he);  // the 2 MiB that have code
  printf("    per call on this host (best of 3; the translator's part is an empty function,\n"
         "    and the locked path's four rt_sigprocmask calls are not in these numbers):\n"
         "      lock-free front, pages without targets ........... %.1f ns (%.3f %% of calls hit a\n"
         "                                                          shared filter bit and took the lock)\n"
         "      locked path, same pages (fastinv=0) .............. %.1f ns\n"
         "      front refuses, locked path, pages with targets ... %.1f ns (locks per call %.2f)\n",
         fast_ns, 100.0 * false_hits, locked_ns, refused_ns,
         static_cast<double>(he.locks) / (3.0 * 3000000));
  printf("TIMING fast_ns=%.1f locked_ns=%.1f refused_ns=%.1f false_hit_pct=%.3f\n", fast_ns,
         locked_ns, refused_ns, 100.0 * false_hits);
  // Not a benchmark assertion, only "the front is not slower than what it replaces".
  CHECK(fast_ns < locked_ns);
  CHECK_EQ(fast->core.invalidations_in_flight(), 0);
  CHECK_EQ(locked->core.invalidations_in_flight(), 0);
}

int main() { return RunAll("invalidate_test"); }
