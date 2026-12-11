/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Host tests, stage 3: linking, backfill and the two halves around an
// invalidation, driven through the same call order the hooks use, with fake slots
// and a fake translator (fake_world.h). Interleavings of two threads are replayed
// step by step.
#include <algorithm>
#include <memory>
#include <tuple>
#include <set>

#include "../../chain/chain_patch.h"
#include "../../chain/chain_table.h"
#include "chain_test.h"
#include "dump_data.h"
#include "dump_world.h"
#include "fake_world.h"

using namespace chain_test;
using modavd_chain::EncodeExit;
using modavd_chain::ExitRelAddr;
using modavd_chain::kExitLen;
using Via = World::Via;

namespace {

std::unique_ptr<World> LinkWorld(uint32_t max_targets = 1u << 12, uint32_t max_sites = 1u << 14,
                                 bool poison = false) {
  auto w = std::make_unique<World>();
  CHECK(w->Init(modavd_chain::kModeLink, max_targets, max_sites, true, poison));
  return w;
}

// The exit at `site` is, byte for byte, the rewritten form pointing at dest.
void CheckExitBytes(uint64_t site, uint64_t dest) {
  uint8_t want[kExitLen];
  const bool encodable = dest != 0 && EncodeExit(want, site, dest);
  CHECK(encodable);
  if (!encodable) return;
  CHECK(memcmp(reinterpret_cast<const void*>(site), want, kExitLen) == 0);
}

// Watches "generated code" across one operation: in everything that had been
// emitted before it, the only bytes allowed to change are rel32 fields of
// rewritten exits in the window.
class LiveCodeWatch {
 public:
  explicit LiveCodeWatch(World* w) : w_(w) { Arm(); }
  void Arm() {
    const uint8_t* in = reinterpret_cast<const uint8_t*>(w_->window_begin());
    const uint8_t* out = reinterpret_cast<const uint8_t*>(w_->out_begin());
    in_.assign(in, in + (w_->in_used_end() - w_->window_begin()));
    out_.assign(out, out + (w_->out_used_end() - w_->out_begin()));
    known_ = w_->regions.size();
  }
  void Verify() {
    std::vector<bool> allowed(in_.size(), false);
    for (size_t i = 0; i < known_; ++i) {
      const Region& r = w_->regions[i];
      if (!r.in_window) continue;
      for (uint64_t site : r.sites) {
        const uint64_t rel = ExitRelAddr(site) - w_->window_begin();
        for (int j = 0; j < 4; ++j) allowed[rel + j] = true;
      }
    }
    const uint8_t* in = reinterpret_cast<const uint8_t*>(w_->window_begin());
    size_t bad = 0;
    for (size_t i = 0; i < in_.size(); ++i) bad += (in[i] != in_[i] && !allowed[i]) ? 1 : 0;
    CHECK_EQ(bad, 0);
    CHECK(memcmp(reinterpret_cast<const void*>(w_->out_begin()), out_.data(), out_.size()) == 0);
    Arm();
  }

 private:
  World* w_;
  std::vector<uint8_t> in_, out_;
  size_t known_ = 0;
};
}  // namespace

CHAIN_TEST(backfill_and_in_place_linking) {
  auto w = LinkWorld();
  LiveCodeWatch watch(w.get());
  const uint64_t A = World::Pc(10), B = World::Pc(20), C = World::Pc(30), D = World::Pc(40);
  // A is published first: neither of its targets has heavy code yet.
  Region& a = w->Publish(A, {{B, false}, {C, true}});
  watch.Verify();
  CHECK(w->Follow(a.sites[0]).via == Via::kStub);
  CHECK_EQ(w->Follow(a.sites[0]).host, w->NotTranslated());
  CHECK_EQ(w->core.Lookup(A).state, 1);
  // B arrives: A's exit to it is backfilled; B's own exit to A is linked as written.
  Region& b = w->Publish(B, {{A, false}, {C, false}}, true, 16, 1);
  watch.Verify();
  CHECK(w->Follow(a.sites[0]).via == Via::kDirect);
  CHECK_EQ(w->Follow(a.sites[0]).host, b.code);
  CHECK(w->Follow(b.sites[0]).via == Via::kDirect);
  CHECK_EQ(w->Follow(b.sites[0]).host, a.code);
  CHECK(w->Follow(a.sites[1]).via == Via::kStub);
  CHECK(w->Follow(b.sites[1]).via == Via::kStub);
  const auto& c = w->core.counters();
  CHECK_EQ(c.backfilled, 1);
  CHECK_EQ(c.backfill_targets, 1);
  CHECK_EQ(c.linked_inplace, 1);
  // C arrives: two exits backfilled at once.
  Region& cr = w->Publish(C, {}, true, 16, 2);
  watch.Verify();
  CHECK_EQ(w->Follow(a.sites[1]).host, cr.code);
  CHECK(w->Follow(a.sites[1]).via == Via::kDirect);
  CHECK(w->Follow(b.sites[1]).via == Via::kDirect);
  CHECK_EQ(c.backfilled, 3);
  CHECK_EQ(c.backfill_targets, 2);
  // A region that jumps back to its own start: linked when it is published.
  Region& d = w->Publish(D, {{D, true}, {A, false}}, true, 16, 3);
  watch.Verify();
  CHECK(w->Follow(d.sites[0]).via == Via::kDirect);
  CHECK_EQ(w->Follow(d.sites[0]).host, d.code);
  CHECK_EQ(c.linked_targets, 4);
  CHECK_EQ(c.linked_sites, 6);
  CHECK_EQ(w->CountVia(Via::kDirect), 6);
  w->CheckExitsAgreeWithSlots();
  CHECK_EQ(c.self_check_fail, 0);
}

CHAIN_TEST(invalidation_unlinks_and_retranslation_links_again) {
  auto w = LinkWorld();
  const uint64_t A = World::Pc(10), B = World::Pc(20);
  Region& a = w->Publish(A, {{B, false}});
  Region& b = w->Publish(B, {{A, true}});
  CHECK(w->Follow(a.sites[0]).via == Via::kDirect);
  LiveCodeWatch watch(w.get());
  w->Invalidate(B, B + 4);
  watch.Verify();
  // Back at the stub, byte for byte what the exit was right after the rewrite.
  CHECK(w->Follow(a.sites[0]).via == Via::kStub);
  CHECK_EQ(w->Follow(a.sites[0]).host, w->NotTranslated());
  CheckExitBytes(a.sites[0], w->core.Lookup(B).stub);
  CHECK_EQ(w->core.Lookup(B).host, 0);
  CHECK_EQ(w->core.Lookup(B).state, 0);
  // B's old code is unreachable but its exit still points at valid code for A.
  CHECK(w->Follow(b.sites[0]).via == Via::kDirect);
  CHECK_EQ(w->Follow(b.sites[0]).host, a.code);
  const auto& c = w->core.counters();
  CHECK_EQ(c.inv_suspended, 1);
  CHECK_EQ(c.inv_heavy_hit, 1);
  CHECK_EQ(c.inv_relinked, 0);
  CHECK_EQ(c.inv_late, 0);
  w->CheckExitsAgreeWithSlots();
  // The guest code at B is translated again, to a new place.
  Region& b2 = w->Publish(B, {});
  watch.Verify();
  CHECK(b2.code != b.code);
  CHECK(w->Follow(a.sites[0]).via == Via::kDirect);
  CHECK_EQ(w->Follow(a.sites[0]).host, b2.code);
  CheckExitBytes(a.sites[0], b2.code);
  CHECK_EQ(c.tripwire, 0);
  w->CheckExitsAgreeWithSlots();
  // And once more, to be sure the cycle repeats.
  w->Invalidate(B, B + 4);
  CheckExitBytes(a.sites[0], w->core.Lookup(B).stub);
  w->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(race_backfill_between_the_two_halves_of_an_invalidation) {
  // design.md 8.3: thread T2 publishes B (and links A's exit to it) after T1's
  // first half has looked at the range and before the translator invalidates it.
  auto w = LinkWorld();
  const uint64_t A = World::Pc(10), B = World::Pc(20);
  Region& a = w->Publish(A, {{B, false}});
  w->BeginTranslation(B);                 // T2
  Region& b = w->Emit(B, {{A, false}});   // T2
  w->InvBefore(B, B + 4);                 // T1, first half: B is not linked, nothing to do
  CHECK_EQ(w->core.counters().inv_suspended, 0);
  w->HookBefore(b);                       // T2
  w->OrigSetTranslated(b);                // T2: B is published
  w->HookAfter(b);                        // T2: A's exit now jumps straight into B
  CHECK(w->Follow(a.sites[0]).via == Via::kDirect);
  CHECK_EQ(w->Follow(a.sites[0]).host, b.code);
  w->OrigInvalidate(B, B + 4);            // T1: the translator takes B's slot
  CHECK_EQ(w->SlotValue(B), w->NotTranslated());
  // This is the window the design accepts: it closes before T1's call returns.
  CHECK_EQ(w->Follow(a.sites[0]).host, b.code);
  LiveCodeWatch watch(w.get());
  w->InvAfter(B, B + 4);                  // T1, second half
  watch.Verify();
  CHECK(w->Follow(a.sites[0]).via == Via::kStub);
  CHECK_EQ(w->Follow(a.sites[0]).host, w->NotTranslated());
  CHECK_EQ(w->core.counters().inv_late, 1);
  CHECK_EQ(w->core.counters().inv_heavy_hit, 1);
  CHECK_EQ(w->core.Lookup(B).host, 0);
  CHECK_EQ(w->core.invalidations_in_flight(), 0);
  CHECK(!w->core.disabled());
  w->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(race_translation_invalidated_while_it_was_being_made) {
  auto w = LinkWorld();
  const uint64_t A = World::Pc(10), B = World::Pc(20);
  Region& a = w->Publish(A, {{B, true}});
  w->BeginTranslation(B);                // T2
  Region& b = w->Emit(B, {{A, false}});  // T2
  w->HookBefore(b);                      // T2: B's exits are rewritten, A is linked: in place
  CHECK(w->Follow(b.sites[0]).via == Via::kDirect);
  w->InvBefore(B, B + 4);                // T1
  w->OrigInvalidate(B, B + 4);           // T1: B is "translating" -> "invalidating"
  CHECK_EQ(w->SlotValue(B), w->Invalidating());
  w->OrigSetTranslated(b);               // T2: the translator drops the translation
  CHECK_EQ(w->SlotValue(B), w->NotTranslated());
  w->HookAfter(b);                       // T2: nothing may be linked to the dropped code
  w->InvAfter(B, B + 4);                 // T1
  CHECK(w->Follow(a.sites[0]).via == Via::kStub);
  CHECK_EQ(w->core.Lookup(B).host, 0);
  CHECK_EQ(w->core.counters().heavy_lost, 1);
  CHECK_EQ(w->core.counters().backfilled, 0);
  // Nobody can enter b; its exit to A is still correct should somebody be in it.
  CHECK_EQ(w->Follow(b.sites[0]).host, w->SlotValue(A));
  w->CheckExitsAgreeWithSlots();
  // B is translated again later and now it does get linked.
  Region& b2 = w->Publish(B, {});
  CHECK_EQ(w->Follow(a.sites[0]).host, b2.code);
  CHECK(!w->core.disabled());
}

CHAIN_TEST(widened_range_suspends_and_then_relinks_untouched_targets) {
  auto w = LinkWorld();
  // X sits 40 bytes below Y. Y's region is 64 guest bytes long, so the translator
  // widens every range downwards by 64 and our halves look at X too.
  const uint64_t X = World::Pc(100), Y = X + 40, P = World::Pc(200);
  Region& x = w->Publish(X, {}, true, 16);
  w->Publish(Y, {}, true, 64);
  CHECK_EQ(w->max_guest_size(), 64);
  Region& p = w->Publish(P, {{X, false}, {Y, true}});
  CHECK(w->Follow(p.sites[0]).via == Via::kDirect);
  CHECK(w->Follow(p.sites[1]).via == Via::kDirect);
  w->InvBefore(Y + 8, Y + 12);
  // First half: both are within the widened range, both read their slots again.
  CHECK(w->Follow(p.sites[0]).via == Via::kStub);
  CHECK(w->Follow(p.sites[1]).via == Via::kStub);
  CHECK_EQ(w->core.Lookup(X).state, 2);
  w->CheckExitsAgreeWithSlots();  // slots are unchanged: behaviour identical to unlinked
  w->OrigInvalidate(Y + 8, Y + 12);
  CHECK_EQ(w->SlotValue(X), x.code);  // X does not overlap the range: the translator kept it
  w->InvAfter(Y + 8, Y + 12);
  CHECK(w->Follow(p.sites[0]).via == Via::kDirect);
  CHECK_EQ(w->Follow(p.sites[0]).host, x.code);
  CHECK(w->Follow(p.sites[1]).via == Via::kStub);
  const auto& c = w->core.counters();
  CHECK_EQ(c.inv_suspended, 2);
  CHECK_EQ(c.inv_relinked, 1);
  CHECK_EQ(c.inv_heavy_hit, 1);
  CHECK_EQ(c.linked_sites, 1);
  w->CheckExitsAgreeWithSlots();
  // A range that starts below the widening distance must not underflow.
  w->Invalidate(8, 16);
  w->Invalidate(0, ~uint64_t{0});
  CHECK_EQ(w->CountVia(Via::kDirect), 0);
  CHECK_EQ(c.linked_targets, 0);
  w->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(range_bounds_are_inclusive_below_and_exclusive_above) {
  // With no widening at all, [start, end) still covers a target at exactly `start`
  // and does not cover one at exactly `end`.
  auto w = LinkWorld();
  const uint64_t A = World::Pc(10), B = World::Pc(11), P = World::Pc(100);
  Region& a = w->Publish(A, {}, true, 4);
  w->Publish(B, {}, true, 4);
  Region& p = w->Publish(P, {{A, false}, {B, true}});
  CHECK(w->Follow(p.sites[0]).via == Via::kDirect);
  w->core.BeforeInvalidate(A, A + 4, 0);
  CHECK(w->Follow(p.sites[0]).via == Via::kStub);    // A is the first pc of the range
  CHECK(w->Follow(p.sites[1]).via == Via::kDirect);  // B == end is outside it
  CHECK_EQ(w->core.counters().inv_suspended, 1);
  w->OrigInvalidate(A, A + 4);
  w->core.AfterInvalidate(A, A + 4, 0);
  CHECK(w->Follow(p.sites[0]).via == Via::kStub);
  CHECK(w->Follow(p.sites[1]).via == Via::kDirect);
  CHECK_EQ(w->core.Lookup(A).host, 0);
  w->CheckExitsAgreeWithSlots();
  // The same bounds on the other path through the table: a range that spans more
  // guest pages than there are targets is handled by walking every target.
  Region& a2 = w->Publish(A, {}, true, 4);
  CHECK_EQ(w->Follow(p.sites[0]).host, a2.code);
  CHECK(a2.code != a.code);
  const uint64_t far_below = A - 16 * 4096;
  const uint64_t full_scans = w->core.counters().inv_full_scans;
  w->core.BeforeInvalidate(far_below, B, 0);
  CHECK_EQ(w->core.counters().inv_full_scans, full_scans + 1);
  CHECK(w->Follow(p.sites[0]).via == Via::kStub);
  CHECK(w->Follow(p.sites[1]).via == Via::kDirect);
  w->core.AfterInvalidate(far_below, B, 0);  // nothing was actually invalidated
  CHECK(w->Follow(p.sites[0]).via == Via::kDirect);
  CHECK(w->Follow(p.sites[1]).via == Via::kDirect);
  w->core.BeforeInvalidate(A, A + 16 * 4096, 0);
  CHECK(w->Follow(p.sites[0]).via == Via::kStub);
  CHECK(w->Follow(p.sites[1]).via == Via::kStub);
  w->core.AfterInvalidate(A, A + 16 * 4096, 0);
  CHECK_EQ(w->core.counters().linked_sites, 2);
  w->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(the_range_grows_between_the_two_halves) {
  // Another thread publishes a longer region between our first half and the
  // translator's invalidation: the translator then reaches further down than our
  // first half looked. The second half, with the new widening, catches it.
  auto w = LinkWorld();
  const uint64_t X = World::Pc(100), P = World::Pc(300), Big = World::Pc(400);
  w->Publish(X, {}, true, 16);
  Region& p = w->Publish(P, {{X, false}});
  CHECK(w->Follow(p.sites[0]).via == Via::kDirect);
  CHECK_EQ(w->max_guest_size(), 16);
  w->core.BeforeInvalidate(X + 100, X + 104, 16);  // T1: X is 100 below, out of reach of 16
  CHECK_EQ(w->core.Lookup(X).state, 1);
  w->Publish(Big, {}, true, 4096);                 // T2: the widening is 4096 from now on
  // The model's translator invalidates by overlap; make it take X as a real one
  // would if X's region had been that long.
  *w->Slot(X) = w->NotTranslated();
  w->core.AfterInvalidate(X + 100, X + 104, w->max_guest_size());  // T1
  CHECK(w->Follow(p.sites[0]).via == Via::kStub);
  CHECK_EQ(w->core.counters().inv_late, 1);
  w->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(nothing_outside_the_window_is_rewritten_or_linked_to) {
  auto w = LinkWorld();
  const uint64_t T = World::Pc(1), S = World::Pc(2), U = World::Pc(3);
  // As after the window ran out: T's code lives in a block of the translator's own.
  Region& t = w->Publish(T, {}, /*in_window=*/false);
  Region& s = w->Publish(S, {{T, false}, {S, true}});
  // S's exit to T is rewritten (S is in the window) but can only go through the stub.
  CHECK(w->Follow(s.sites[0]).via == Via::kStub);
  CHECK_EQ(w->Follow(s.sites[0]).host, t.code);
  CHECK(w->Follow(s.sites[1]).via == Via::kDirect);
  // U is outside: its exits stay exactly as the translator wrote them.
  Region& u = w->Publish(U, {{S, false}, {T, true}}, /*in_window=*/false);
  CHECK(memcmp(reinterpret_cast<const void*>(u.code), u.emitted.data(), u.size) == 0);
  CHECK(memcmp(reinterpret_cast<const void*>(t.code), t.emitted.data(), t.size) == 0);
  const auto& c = w->core.counters();
  CHECK_EQ(c.heavy_outside, 2);
  CHECK_EQ(c.target_outside, 2);
  CHECK_EQ(w->core.Lookup(T).state, 0);
  CHECK_EQ(w->core.Lookup(T).host, t.code);
  w->CheckExitsAgreeWithSlots();
  w->Invalidate(T, T + 4);
  w->CheckExitsAgreeWithSlots();
  CHECK_EQ(c.inv_heavy_hit, 1);
  CHECK(!w->core.disabled());
}

CHAIN_TEST(disable_sends_every_exit_back_to_its_stub_for_good) {
  auto w = LinkWorld();
  std::vector<uint64_t> pcs;
  for (int i = 0; i < 40; ++i) pcs.push_back(World::Pc(10 + 3 * i));
  Rng rng(0x5eed0003);
  for (uint64_t pc : pcs) {
    std::vector<ExitSpec> exits;
    for (int k = 0; k < 3; ++k) exits.push_back({pcs[rng.Below(pcs.size())], rng.Below(2) == 0});
    w->Publish(pc, exits, true, 16, static_cast<unsigned>(rng.Below(4)));
  }
  const size_t direct = w->CountVia(Via::kDirect);
  CHECK(direct > 60);
  CHECK_EQ(w->core.counters().linked_sites, direct);
  LiveCodeWatch watch(w.get());
  w->core.DisableAll(modavd_chain::kDisabledExternal);
  watch.Verify();
  CHECK(w->core.disabled());
  CHECK_EQ(w->CountVia(Via::kDirect), 0);
  CHECK_EQ(w->CountVia(Via::kStub), 120);
  CHECK_EQ(w->core.counters().disable_unlinked, direct);
  CHECK_EQ(w->core.counters().linked_sites, 0);
  CHECK_EQ(w->core.counters().linked_targets, 0);
  for (const Region& r : w->regions) {
    for (size_t i = 0; i < r.sites.size(); ++i) CheckExitBytes(r.sites[i], w->core.Lookup(r.site_pcs[i]).stub);
  }
  w->CheckExitsAgreeWithSlots();
  // From here on the process behaves as "one extra jump, otherwise stock".
  const std::vector<uint8_t> frozen = w->SnapshotCode();
  const uint64_t used_end = w->regions.back().code + w->regions.back().size;
  Region& late = w->Publish(World::Pc(500), {{pcs[0], false}});
  CHECK(memcmp(reinterpret_cast<const void*>(late.code), late.emitted.data(), late.size) == 0);
  w->Invalidate(pcs[0], pcs[0] + 4);
  w->Publish(pcs[0], {{pcs[1], true}});
  w->Invalidate(World::Pc(0), World::Pc(World::kNumPcs - 1));
  const std::vector<uint8_t> now = w->SnapshotCode();
  CHECK(memcmp(frozen.data(), now.data(), static_cast<size_t>(used_end - w->window_begin())) == 0);
  CHECK_EQ(w->CountVia(Via::kDirect), 0);
  w->CheckExitsAgreeWithSlots();
  CHECK_EQ(w->core.Audit(1000), 0);
}

CHAIN_TEST(tripwire_a_heavy_slot_changed_behind_our_back) {
  // The failure the design fears most: a slot leaves the heavy state on a path the
  // hooks do not see. The link is stale until something notices; these are the two
  // places in the publication path that do.
  for (int variant = 0; variant < 2; ++variant) {
    auto w = LinkWorld();
    const uint64_t A = World::Pc(10), B = World::Pc(20), C = World::Pc(30);
    w->Publish(A, {});
    Region& b = w->Publish(B, {{A, false}});
    CHECK(w->Follow(b.sites[0]).via == Via::kDirect);
    *w->Slot(A) = w->NotTranslated();  // not through InvalidateGuestRange
    if (variant == 0) {
      w->Publish(A, {});               // A is being translated again
    } else {
      w->Publish(C, {{A, true}});      // or a new region wants to link to A
    }
    CHECK(w->core.disabled());
    CHECK_EQ(w->core.disable_reason(), modavd_chain::kDisabledTripwire);
    CHECK_EQ(w->core.counters().tripwire, 1);
    CHECK_EQ(w->CountVia(Via::kDirect), 0);
    w->CheckExitsAgreeWithSlots();
  }
}

CHAIN_TEST(retranslation_during_an_invalidation_in_flight_is_not_a_tripwire) {
  auto w = LinkWorld();
  const uint64_t A = World::Pc(10), B = World::Pc(20);
  w->Publish(A, {});
  Region& b = w->Publish(B, {{A, false}});
  w->InvBefore(A, A + 4);       // T1: A suspended
  w->OrigInvalidate(A, A + 4);  // T1: A's slot is free again
  // T2 translates A anew before T1 reaches its second half.
  Region& a2 = w->Publish(A, {{B, true}});
  CHECK(!w->core.disabled());
  CHECK_EQ(w->core.counters().tripwire, 0);
  CHECK_EQ(w->core.counters().tripwire_benign, 1);
  CHECK_EQ(w->Follow(b.sites[0]).host, a2.code);
  w->InvAfter(A, A + 4);        // T1: A holds valid new code; the link stays
  CHECK(w->Follow(b.sites[0]).via == Via::kDirect);
  CHECK_EQ(w->Follow(b.sites[0]).host, a2.code);
  CHECK_EQ(w->core.Lookup(A).state, 1);
  CHECK_EQ(w->core.invalidations_in_flight(), 0);
  CHECK_EQ(w->core.counters().linked_sites, w->CountVia(Via::kDirect));
  w->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(retranslation_in_the_light_tier_unlinks_and_the_upgrade_links_again) {
  // review-conc C4.2: on the device the code at an invalidated pc comes back
  // through the light tier first, and only later as heavy code.
  auto w = LinkWorld();
  const uint64_t A = World::Pc(10), B = World::Pc(20), C = World::Pc(30);
  Region& a = w->Publish(A, {{B, false}});
  w->Publish(B, {{A, true}});
  CHECK(w->Follow(a.sites[0]).via == Via::kDirect);
  // A light region's exits are left exactly as the translator wrote them.
  Region& l = w->Publish(C, {{A, false}, {B, true}}, true, 16, 0, /*heavy=*/false);
  CHECK(memcmp(reinterpret_cast<const void*>(l.code), l.emitted.data(), l.size) == 0);
  CHECK(w->Follow(l.sites[0]).via == Via::kSlot);
  // B is invalidated; while T1 is between its halves T2 publishes B's light code.
  w->InvBefore(B, B + 4);
  w->OrigInvalidate(B, B + 4);
  Region& bl = w->Publish(B, {}, true, 16, 1, /*heavy=*/false);
  CHECK(!w->core.disabled());
  CHECK_EQ(w->core.counters().tripwire, 0);
  CHECK_EQ(w->core.counters().tripwire_benign, 1);
  CHECK(w->Follow(a.sites[0]).via == Via::kStub);
  CHECK_EQ(w->Follow(a.sites[0]).host, bl.code);
  w->InvAfter(B, B + 4);
  CHECK(w->Follow(a.sites[0]).via == Via::kStub);
  CHECK_EQ(w->core.Lookup(B).host, 0);
  w->CheckExitsAgreeWithSlots();
  // The upgrade to heavy links A's exit again.
  Region& bh = w->Publish(B, {{C, false}});
  CHECK(w->Follow(a.sites[0]).via == Via::kDirect);
  CHECK_EQ(w->Follow(a.sites[0]).host, bh.code);
  // Light code of B published while nothing is in flight, B still heavy-linked:
  // that would be a slot leaving the heavy state behind our back.
  *w->Slot(B) = w->NotTranslated();
  w->Publish(B, {}, true, 16, 2, /*heavy=*/false);
  CHECK(w->core.disabled());
  CHECK_EQ(w->core.disable_reason(), modavd_chain::kDisabledTripwire);
  CHECK_EQ(w->CountVia(Via::kDirect), 0);
  w->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(retranslation_of_a_target_that_was_linked_in_the_gap) {
  // Both races at once: B is linked between the halves of T1's invalidation, the
  // translator takes its slot, and a third thread starts translating B again before
  // T1's second half. The stale link has to go the moment that translation is seen,
  // because it may itself be dropped and then nothing would ever repoint it.
  auto w = LinkWorld();
  const uint64_t A = World::Pc(10), B = World::Pc(20);
  Region& a = w->Publish(A, {{B, false}});
  w->BeginTranslation(B);          // T2
  Region& b1 = w->Emit(B, {});
  w->InvBefore(B, B + 4);          // T1, first half
  w->HookBefore(b1);
  w->OrigSetTranslated(b1);
  w->HookAfter(b1);                // T2: A's exit -> b1
  w->OrigInvalidate(B, B + 4);     // T1: slot taken
  w->BeginTranslation(B);          // T3
  Region& b2 = w->Emit(B, {});
  w->HookBefore(b2);               // T3: sees B's old host with an invalidation in flight
  CHECK(w->Follow(a.sites[0]).via == Via::kStub);
  CHECK_EQ(w->core.counters().tripwire_benign, 1);
  w->InvBefore(B, B + 4);          // T4: another invalidation of the same page
  w->OrigInvalidate(B, B + 4);     // T4: B is "translating" -> "invalidating"
  w->OrigSetTranslated(b2);        // T3: dropped
  w->HookAfter(b2);
  w->InvAfter(B, B + 4);           // T1
  w->InvAfter(B, B + 4);           // T4
  CHECK(w->Follow(a.sites[0]).via == Via::kStub);
  CHECK_EQ(w->SlotValue(B), w->NotTranslated());
  CHECK_EQ(w->core.Lookup(B).host, 0);
  CHECK_EQ(w->core.invalidations_in_flight(), 0);
  CHECK_EQ(w->core.counters().linked_sites, w->CountVia(Via::kDirect));
  CHECK(!w->core.disabled());
  w->CheckExitsAgreeWithSlots();
  CHECK(w->core.Audit(1000) > 0);
  CHECK(!w->core.disabled());
}

CHAIN_TEST(a_new_exit_to_a_target_caught_mid_invalidation_starts_at_the_stub) {
  auto w = LinkWorld();
  const uint64_t A = World::Pc(10), B = World::Pc(20), C = World::Pc(30);
  w->Publish(A, {});
  w->BeginTranslation(B);
  Region& b = w->Emit(B, {});
  w->InvBefore(B, B + 4);   // T1, first half (B not linked yet)
  w->HookBefore(b);
  w->OrigSetTranslated(b);
  w->HookAfter(b);          // T2: B linked
  w->OrigInvalidate(B, B + 4);  // T1: B's slot is gone, B is still marked linked
  // T3 publishes a region with an exit to B right now.
  Region& c = w->Publish(C, {{B, false}, {A, false}});
  CHECK(w->Follow(c.sites[0]).via == Via::kStub);   // not into the dead code
  CHECK(w->Follow(c.sites[1]).via == Via::kDirect);
  CHECK(!w->core.disabled());
  w->InvAfter(B, B + 4);    // T1
  CHECK_EQ(w->core.counters().linked_sites, w->CountVia(Via::kDirect));
  CHECK_EQ(w->core.Audit(100000) > 0, true);
  CHECK(!w->core.disabled());
  w->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(a_publication_that_names_another_slot_is_not_recorded) {
  // The target table knows one slot per guest pc. A publication for the same pc
  // through a different slot does not fit the table model: nothing may be linked
  // on the strength of it.
  auto w = LinkWorld();
  const uint64_t A = World::Pc(10), B = World::Pc(20), Other = World::Pc(999);
  Region& a = w->Publish(A, {{B, false}});
  w->BeginTranslation(B);
  Region& b = w->Emit(B, {});
  w->HookBefore(b);
  w->OrigSetTranslated(b);
  *w->Slot(Other) = b.code;  // some other slot that happens to hold B's code
  w->core.AfterPublish(B, w->SlotAddr(Other), b.code, true, w->max_guest_size());
  CHECK_EQ(w->core.Lookup(B).host, 0);
  CHECK(w->Follow(a.sites[0]).via == Via::kStub);
  *w->Slot(Other) = w->NotTranslated();
  w->HookAfter(b);  // the real one
  CHECK(w->Follow(a.sites[0]).via == Via::kDirect);
  w->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(full_tables_degrade_to_fewer_links) {
  auto w = LinkWorld(16, 8);
  std::vector<uint64_t> pcs;
  for (int i = 0; i < 40; ++i) pcs.push_back(World::Pc(10 + i));
  for (size_t i = 0; i < pcs.size(); ++i) {
    w->Publish(pcs[i], {{pcs[(i + 1) % pcs.size()], false}, {pcs[(i + 7) % pcs.size()], true}});
  }
  CHECK(w->core.counters().table_full > 0);
  CHECK_EQ(w->core.counters().targets, 16);
  CHECK_EQ(w->core.counters().sites, 8);
  CHECK(!w->core.disabled());
  CHECK_EQ(w->CountVia(Via::kBroken), 0);
  CHECK_EQ(w->core.counters().linked_sites, w->CountVia(Via::kDirect));
  w->CheckExitsAgreeWithSlots();
  w->Invalidate(World::Pc(0), World::Pc(World::kNumPcs - 1));
  w->CheckExitsAgreeWithSlots();
  CHECK_EQ(w->CountVia(Via::kDirect), 0);
}

CHAIN_TEST(audit_passes_on_a_healthy_table_and_catches_damage) {
  {
    auto w = LinkWorld();
    const uint64_t A = World::Pc(10), B = World::Pc(20), C = World::Pc(30);
    w->Publish(A, {{B, false}, {C, true}});
    w->Publish(B, {{A, false}});
    w->Invalidate(B, B + 4);
    w->Publish(B, {{C, false}});
    for (int i = 0; i < 5; ++i) CHECK_EQ(w->core.Audit(2), 2);  // in small steps, wrapping around
    CHECK(w->core.Audit(1000) > 0);
    CHECK_EQ(w->core.counters().audit_fail, 0);
    CHECK(!w->core.disabled());
  }
  {
    // A linked target whose slot no longer holds its code, with no invalidation
    // under way (verify.md: the case the publication-path tripwires cannot see).
    auto w = LinkWorld();
    const uint64_t A = World::Pc(10), B = World::Pc(20);
    w->Publish(A, {});
    Region& b = w->Publish(B, {{A, false}});
    *w->Slot(A) = w->NotTranslated();
    w->core.Audit(1000);
    CHECK(w->core.disabled());
    CHECK_EQ(w->core.disable_reason(), modavd_chain::kDisabledAudit);
    CHECK(w->Follow(b.sites[0]).via == Via::kStub);
    w->CheckExitsAgreeWithSlots();
  }
  {
    // A rel32 that is not what the table says.
    auto w = LinkWorld();
    const uint64_t A = World::Pc(10), B = World::Pc(20);
    w->Publish(A, {});
    Region& b = w->Publish(B, {{A, false}});
    uint32_t* rel = reinterpret_cast<uint32_t*>(ExitRelAddr(b.sites[0]));
    *rel += 16;
    w->core.Audit(1000);
    CHECK(w->core.disabled());
    CHECK_EQ(w->core.counters().audit_fail, 1);
    CHECK(w->Follow(b.sites[0]).via == Via::kStub);  // and the disable repaired it
  }
  {
    // While an invalidation is between its halves, a linked target without its
    // slot is expected, not damage.
    auto w = LinkWorld();
    const uint64_t A = World::Pc(10), B = World::Pc(20);
    Region& a = w->Publish(A, {{B, false}});
    w->BeginTranslation(B);
    Region& b = w->Emit(B, {});
    w->InvBefore(B, B + 4);
    w->HookBefore(b);
    w->OrigSetTranslated(b);
    w->HookAfter(b);
    w->OrigInvalidate(B, B + 4);
    w->core.Audit(1000);
    CHECK(!w->core.disabled());
    w->InvAfter(B, B + 4);
    w->core.Audit(1000);
    CHECK(!w->core.disabled());
    CHECK(w->Follow(a.sites[0]).via == Via::kStub);
  }
}

CHAIN_TEST(verify_mode_links_through_an_rcx_pad) {
  // review-abi P2-3: in verify mode a linked exit reaches its target through the
  // target's pad, which loads a non-canonical rcx first.
  auto w = LinkWorld(1u << 12, 1u << 14, /*poison=*/true);
  const uint64_t A = World::Pc(10), B = World::Pc(20);
  Region& a = w->Publish(A, {{B, false}});
  Region& b = w->Publish(B, {{A, true}});
  for (const auto& [site, target, host] : {std::make_tuple(a.sites[0], B, b.code),
                                          std::make_tuple(b.sites[0], A, a.code)}) {
    const World::Landing l = w->Follow(site);
    CHECK(l.via == Via::kDirect);
    CHECK(l.padded);
    CHECK_EQ(l.host, host);
    CheckExitBytes(site, w->core.Lookup(target).pad);
    uint64_t poison = 0, dest = 0;
    const uint64_t pad = w->core.Lookup(target).pad;
    CHECK(pad >= w->pads_begin() && pad < w->pads_end());
    CHECK(modavd_chain::DecodePad(reinterpret_cast<const uint8_t*>(pad), pad, &poison, &dest));
    CHECK_EQ(poison, modavd_chain::kRcxPoison);
    CHECK_EQ(poison >> 47 != 0 && poison >> 47 != 0x1ffff, true);  // not canonical
    CHECK_EQ(dest, host);
  }
  CHECK_EQ(w->core.counters().pad_writes, 0);  // each pad written whole once so far
  // Invalidation: the exit goes back to the stub; the moves are counted so that the
  // runtime can make other cores drop what they fetched (review-abi P2-2).
  const uint64_t unlinks = w->core.unlink_writes();
  w->Invalidate(B, B + 4);
  CHECK_EQ(w->core.unlink_writes(), unlinks + 1);
  CHECK(w->Follow(a.sites[0]).via == Via::kStub);
  // Relinked to new code: the pad is retargeted with its rel32 only.
  const uint64_t pad = w->core.Lookup(B).pad;
  uint8_t head[12];
  memcpy(head, reinterpret_cast<const void*>(pad), 12);
  LiveCodeWatch watch(w.get());
  Region& b2 = w->Publish(B, {});
  watch.Verify();
  CHECK(memcmp(head, reinterpret_cast<const void*>(pad), 12) == 0);
  CHECK_EQ(w->core.counters().pad_writes, 1);
  CHECK_EQ(w->Follow(a.sites[0]).host, b2.code);
  CHECK(w->Follow(a.sites[0]).padded);
  w->CheckExitsAgreeWithSlots();
  CHECK(w->Audit(1000) > 0);
  CHECK(!w->core.disabled());
  // A pad that does not lead where the table says is damage.
  uint32_t* rel = reinterpret_cast<uint32_t*>(pad + modavd_chain::kPadRelOffset);
  *rel += 16;
  w->Audit(1000);
  CHECK(w->core.disabled());
  CHECK_EQ(w->core.disable_reason(), modavd_chain::kDisabledAudit);
  CHECK_EQ(w->CountVia(Via::kDirect), 0);
  w->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(an_unrelated_invalidation_does_not_excuse_a_changed_slot) {
  // review-conc C7: "an invalidation is in flight" is per range now.
  auto w = LinkWorld();
  const uint64_t A = World::Pc(10), B = World::Pc(20), Far = World::Pc(5000);
  w->Publish(A, {});
  Region& b = w->Publish(B, {{A, false}});
  CHECK(w->Follow(b.sites[0]).via == Via::kDirect);
  w->InvBefore(Far, Far + 4);              // somebody invalidates far away, and stays between halves
  *w->Slot(A) = w->NotTranslated();        // A's slot changes behind our back
  w->Audit(1000);
  CHECK(w->core.disabled());               // before: skipped because "something is in flight"
  CHECK_EQ(w->core.disable_reason(), modavd_chain::kDisabledAudit);
  CHECK(w->Follow(b.sites[0]).via == Via::kStub);
  // The same with the range covering A (widened by the largest guest size seen)
  // is the accepted window, not damage.
  auto w2 = LinkWorld();
  w2->Publish(A, {}, true, 16);
  Region& b2 = w2->Publish(B, {{A, false}});
  w2->InvBefore(A + 8, A + 12);            // reaches A through the widening of 16
  CHECK(w2->Follow(b2.sites[0]).via == Via::kStub);  // suspended
  w2->OrigInvalidate(A + 8, A + 12);
  CHECK(w2->Audit(1000) > 0);
  CHECK(!w2->core.disabled());
  w2->InvAfter(A + 8, A + 12);
  CHECK(!w2->core.disabled());
  // More invalidations in flight than the table holds: then any pc is excused.
  auto w3 = LinkWorld();
  w3->Publish(A, {});
  Region& b3 = w3->Publish(B, {{A, false}});
  for (int i = 0; i < 20; ++i) w3->InvBefore(Far + 8 * i, Far + 8 * i + 4);
  CHECK_EQ(w3->core.counters().inv_untracked, 4);
  *w3->Slot(A) = w3->NotTranslated();
  w3->Audit(1000);
  CHECK(!w3->core.disabled());
  for (int i = 0; i < 20; ++i) w3->InvAfter(Far + 8 * i, Far + 8 * i + 4);
  CHECK_EQ(w3->core.invalidations_in_flight(), 0);
  w3->Audit(1000);
  CHECK(w3->core.disabled());              // nothing in flight any more: now it is damage
  CHECK(w3->Follow(b3.sites[0]).via == Via::kStub);
}

CHAIN_TEST(fork_child_finishes_an_invalidation_nobody_is_left_to_finish) {
  {
    // Forked between the first half and the translator's invalidation: the slot is
    // intact, the target is linked again.
    auto w = LinkWorld();
    const uint64_t A = World::Pc(10), B = World::Pc(20);
    w->Publish(A, {});
    Region& b = w->Publish(B, {{A, false}});
    w->InvBefore(A, A + 4);
    CHECK(w->Follow(b.sites[0]).via == Via::kStub);
    w->core.ReconcileAfterFork();
    CHECK_EQ(w->core.invalidations_in_flight(), 0);
    CHECK(w->Follow(b.sites[0]).via == Via::kDirect);
    w->CheckExitsAgreeWithSlots();
  }
  {
    // Forked after the translator took the slot of a target that had been linked in
    // the gap: the child must not keep that link.
    auto w = LinkWorld();
    const uint64_t A = World::Pc(10), B = World::Pc(20);
    Region& a = w->Publish(A, {{B, false}});
    w->BeginTranslation(B);
    Region& b = w->Emit(B, {});
    w->InvBefore(B, B + 4);
    w->HookBefore(b);
    w->OrigSetTranslated(b);
    w->HookAfter(b);
    w->OrigInvalidate(B, B + 4);
    CHECK_EQ(w->Follow(a.sites[0]).host, b.code);  // stale in the parent until its second half
    w->core.ReconcileAfterFork();                   // the child has no second half coming
    CHECK(w->Follow(a.sites[0]).via == Via::kStub);
    CHECK_EQ(w->core.Lookup(B).host, 0);
    CHECK_EQ(w->core.counters().linked_sites, w->CountVia(Via::kDirect));
    w->CheckExitsAgreeWithSlots();
    CHECK(!w->core.disabled());
  }
}

namespace {

// A ring of heavy regions, each with two exits to others, all published: every exit
// jumps straight to its target and every target has two exits pointing at it.
constexpr size_t kRing = 24;
uint64_t RingPc(size_t i) { return World::Pc(16 * (i % kRing)); }
std::unique_ptr<World> LinkedRing(bool poison) {
  auto w = LinkWorld(1u << 12, 1u << 14, poison);
  for (size_t i = 0; i < kRing; ++i) {
    w->Publish(RingPc(i), {{RingPc(i + 1), i % 3 == 0}, {RingPc(i + 7), false}}, true, 16,
               static_cast<unsigned>(i % 4));
  }
  return w;
}

}  // namespace

CHAIN_TEST(a_fork_child_finishes_a_disable_its_parent_left_half_done) {
  // PR #510 review (P2). DisableAll() marks chaining off first and then sends the
  // exits back to their stubs target by target, all under the chain lock. A fork
  // that no handler holding the lock went through (a guest clone in a process the
  // companion's guard is not installed in, an atfork prepare that gave up) can copy
  // that walk half done. The child adopts the state by calling DisableAll() itself
  // (chain_runtime.cc OnAdopt): it has to finish the walk, not take the reason it
  // copied for "done" and keep the rest of the links for good.
  const int failures_at_start = chain_test::Failures();
  for (bool poison : {false, true}) {
    const uint32_t targets = static_cast<uint32_t>(LinkedRing(poison)->core.counters().targets);
    CHECK_EQ(targets, kRing);
    for (uint32_t at = 0; at < targets; ++at) {
      auto w = LinkedRing(poison);
      CHECK_EQ(w->CountVia(Via::kDirect), 2 * kRing);
      CHECK_EQ(w->core.counters().linked_sites, 2 * kRing);
      World::Image child;
      bool forked = false;
      w->in_disable = [&](uint32_t walked) {
        if (walked != at || forked) return;
        w->Capture(&child);  // the clone, `at` targets into the walk
        forked = true;
      };
      w->core.DisableAll(modavd_chain::kDisabledExternal);  // the parent's thread, to the end
      w->in_disable = nullptr;
      CHECK(forked);
      CHECK_EQ(w->CountVia(Via::kDirect), 0);
      w->CheckExitsAgreeWithSlots();
      // The child: the cloning thread alone, the walk as far as the parent had got.
      w->Restore(child);
      CHECK(w->core.disabled());
      CHECK_EQ(w->CountVia(Via::kDirect), 2 * (kRing - at));
      // What OnAdopt does when the child first takes the lock.
      w->core.DisableAll(modavd_chain::kDisabledUnknownFork);
      CHECK_EQ(w->CountVia(Via::kDirect), 0);
      CHECK_EQ(w->core.disable_reason(), modavd_chain::kDisabledExternal);  // the parent's
      CHECK_EQ(w->core.counters().linked_sites, 0);
      CHECK_EQ(w->core.counters().linked_targets, 0);
      CHECK_EQ(w->core.FastInvalidateBegin(RingPc(0), RingPc(0) + 64, 0),
               modavd_chain::Chainer::kFastOff);
      w->CheckExitsAgreeWithSlots();
      // And the child goes on: its guest drops all of that code, and nothing still
      // jumps to what the invalidation took.
      w->Invalidate(RingPc(0), RingPc(kRing - 1) + 4);
      CHECK_EQ(w->CountStaleDirect(), 0);
      w->CheckExitsAgreeWithSlots();
      for (size_t i = 0; i < kRing; ++i) CHECK_EQ(w->SlotValue(RingPc(i)), w->NotTranslated());
      // A second adoption (a grandchild of the same copy) finds nothing left to do.
      const auto before = w->CountVia(Via::kStub);
      w->core.DisableAll(modavd_chain::kDisabledUnknownFork);
      CHECK_EQ(w->CountVia(Via::kStub), before);
      if (chain_test::Failures() > failures_at_start) return;  // one fork point is enough to show it
    }
  }
}

CHAIN_TEST(lower_modes_never_perform_a_higher_stages_write) {
  // The same graph in the three modes, in a build that contains all the code.
  for (int mode : {static_cast<int>(modavd_chain::kModeObserve),
                   static_cast<int>(modavd_chain::kModeRewrite),
                   static_cast<int>(modavd_chain::kModeLink)}) {
    auto w = std::make_unique<World>();
    CHECK(w->Init(mode));
    const std::vector<uint8_t> stubs_before = w->SnapshotStubs();
    const uint64_t A = World::Pc(10), B = World::Pc(20), C = World::Pc(30);
    w->Publish(A, {{B, false}, {C, true}});
    w->Publish(B, {{A, false}});
    w->Publish(C, {{A, true}, {B, false}});
    w->Invalidate(B, B + 4);
    w->Publish(B, {{A, false}});
    w->core.Audit(100);
    const size_t direct = w->CountVia(Via::kDirect), stub = w->CountVia(Via::kStub),
                 slot = w->CountVia(Via::kSlot);
    if (mode == modavd_chain::kModeObserve) {
      CHECK_EQ(slot, 6);
      CHECK(w->SnapshotStubs() == stubs_before);
      for (const Region& r : w->regions) {
        CHECK(memcmp(reinterpret_cast<const void*>(r.code), r.emitted.data(), r.size) == 0);
      }
    } else if (mode == modavd_chain::kModeRewrite) {
      CHECK_EQ(stub, 6);
      CHECK_EQ(direct, 0);
      CHECK_EQ(w->core.counters().linked_sites, 0);
      CHECK_EQ(w->core.counters().backfilled, 0);
    } else {
      CHECK_EQ(slot, 0);
      CHECK(direct > 0);
    }
    w->CheckExitsAgreeWithSlots();
    CHECK(!w->core.disabled());
  }
}

namespace {

// Random interleavings of several translating threads and several invalidating
// ones. After every single step: no exit may land anywhere but where its target's
// slot points, except for targets inside the range of an invalidation whose
// translator half has run and whose second half has not (the accepted window).
//
// Options (review-conc C4.3): audits in the middle of the run; a disable at one
// step, after which nothing may be linked and no code byte may change; a fork at
// one step, after which only the forking thread goes on (every other actor
// vanishes with whatever it was doing) and the strict invariant must hold at once;
// verify mode's rcx pads.
struct StressOpts {
  int audit_every = 0;
  int disable_at = -1;
  int fork_at = -1;
  bool poison = false;
};

void Stress(uint64_t seed, int steps, const StressOpts& o = StressOpts()) {
  auto w = LinkWorld(1u << 10, 1u << 14, o.poison);
  Rng rng(seed);
  constexpr int kPcs = 160;
  struct Translator {
    int step = 0;  // 0 idle, 1 begun+emitted, 2 hooked before, 3 published
    size_t region = 0;
  };
  struct Invalidator {
    int step = 0;  // 0 idle, 1 first half done, 2 translator done
    uint64_t start = 0, end = 0;
  };
  Translator tr[3];
  Invalidator inv[2];
  size_t rotate = 0;
  const int failures_at_start = chain_test::Failures();
  auto in_stale_window = [&](uint64_t pc) {
    for (const Invalidator& i : inv) {
      // The translator's own reach: everything that overlaps the range.
      if (i.step == 2 && pc < i.end && pc + 64 > i.start) return true;
    }
    return false;
  };
  size_t max_direct = 0;
  std::vector<uint8_t> frozen;  // code bytes at the disable
  size_t regions_at_disable = 0;
  bool forked = false;
  for (int s = 0; s < steps; ++s) {
    if (s == o.disable_at) {
      w->core.DisableAll(modavd_chain::kDisabledExternal);
      const uint8_t* b = reinterpret_cast<const uint8_t*>(w->window_begin());
      frozen.assign(b, b + (w->in_used_end() - w->window_begin()));
      regions_at_disable = w->regions.size();
    }
    if (s == o.fork_at) {
      // The child: only this thread is left. What the companion's guard / our
      // atfork child handler do there: settle an invalidation left half done.
      for (Translator& t : tr) t.step = 0;
      for (Invalidator& i : inv) i.step = 0;
      if (w->core.invalidations_in_flight() != 0) w->core.ReconcileAfterFork();
      CHECK_EQ(w->core.invalidations_in_flight(), 0);
      w->CheckExitsAgreeWithSlots();
      CHECK_EQ(w->core.counters().linked_sites, w->CountVia(Via::kDirect));
      forked = true;
    }
    if (o.audit_every > 0 && s % o.audit_every == 0) {
      w->Audit(64);
      if (o.disable_at < 0 || s < o.disable_at) CHECK(!w->core.disabled());
    }
    const int actor = static_cast<int>(rng.Below(5));
    if (actor < 3) {
      Translator& t = tr[actor];
      switch (t.step) {
        case 0: {
          if (w->regions.size() >= 3500) break;
          const uint64_t pc = World::Pc(rng.Below(kPcs));
          // New code goes to either tier; code in the light tier is upgraded now and
          // then (review-conc C4.2: retranslation after an invalidation starts light).
          bool heavy = true;
          if (w->SlotValue(pc) == w->NotTranslated()) {
            heavy = rng.Below(3) != 0;
          } else if (!(w->HoldsLight(pc) && rng.Below(2) == 0)) {
            break;  // AddAndLockForTranslation refuses
          }
          w->BeginTranslation(pc);
          std::vector<ExitSpec> exits;
          const int n = static_cast<int>(rng.Below(5));
          for (int k = 0; k < n; ++k) exits.push_back({World::Pc(rng.Below(kPcs)), rng.Below(3) == 0});
          const uint32_t guest_size = 4 * static_cast<uint32_t>(1 + rng.Below(16));
          w->Emit(pc, exits, rng.Below(16) != 0, guest_size, static_cast<unsigned>(rng.Below(4)), heavy);
          t.region = w->regions.size() - 1;
          t.step = 1;
          break;
        }
        case 1:
          w->HookBefore(w->regions[t.region]);
          t.step = 2;
          break;
        case 2:
          w->OrigSetTranslated(w->regions[t.region]);
          t.step = 3;
          break;
        case 3:
          w->HookAfter(w->regions[t.region]);
          t.step = 0;
          break;
      }
    } else {
      Invalidator& i = inv[actor - 3];
      switch (i.step) {
        case 0:
          if (rng.Below(4) != 0) break;  // translation is the common event
          i.start = World::Pc(rng.Below(kPcs)) + 4 * rng.Below(2);
          i.end = i.start + 4 * (1 + rng.Below(rng.Below(40) == 0 ? 400 : 12));
          w->InvBefore(i.start, i.end);
          i.step = 1;
          break;
        case 1:
          w->OrigInvalidate(i.start, i.end);
          i.step = 2;
          break;
        case 2:
          w->InvAfter(i.start, i.end);
          i.step = 0;
          break;
      }
    }
    // Outside their exits, regions never change (a few each step, all at the end).
    // Inside them, once hooked, only a rewritten exit's rel32 (review-conc C4.4).
    for (int k = 0; k < 48 && !w->regions.empty(); ++k) {
      const Region& r = w->regions[rotate++ % w->regions.size()];
      w->CheckBytesOutsideExits(r);
      w->CheckExitShapes(r);
    }
    // The invariant, after every step.
    size_t direct = 0;
    for (const Region& r : w->regions) {
      for (size_t k = 0; k < r.sites.size(); ++k) {
        const World::Landing l = w->Follow(r.sites[k]);
        if (l.via == Via::kBroken) {
          CHECK(l.via != Via::kBroken);
          continue;
        }
        direct += l.via == Via::kDirect ? 1 : 0;
        if (l.host != w->SlotValue(r.site_pcs[k])) {
          // Only a direct link may disagree, and only inside the accepted window.
          CHECK(l.via == Via::kDirect && in_stale_window(r.site_pcs[k]));
        }
      }
    }
    max_direct = std::max(max_direct, direct);
    if (!frozen.empty()) {
      // Disabled: nothing linked, nothing written, new regions left as they are.
      CHECK_EQ(direct, 0);
      CHECK(memcmp(reinterpret_cast<const void*>(w->window_begin()), frozen.data(), frozen.size()) == 0);
      if (w->regions.size() > regions_at_disable) {
        const Region& r = w->regions.back();
        CHECK(memcmp(reinterpret_cast<const void*>(r.code), r.emitted.data(), r.size) == 0);
      }
    }
    const bool quiet = inv[0].step == 0 && inv[1].step == 0;
    if (quiet) {
      CHECK_EQ(w->core.invalidations_in_flight(), 0);
      CHECK_EQ(w->core.counters().linked_sites, direct);
    }
    if (chain_test::Failures() > failures_at_start) break;  // one broken step is enough
  }
  // Let everybody finish, then the strict form of the invariant.
  for (Invalidator& i : inv) {
    if (i.step == 1) w->OrigInvalidate(i.start, i.end);
    if (i.step != 0) w->InvAfter(i.start, i.end);
  }
  for (Translator& t : tr) {
    if (t.step == 1) w->HookBefore(w->regions[t.region]);
    if (t.step == 1 || t.step == 2) w->OrigSetTranslated(w->regions[t.region]);
    if (t.step != 0) w->HookAfter(w->regions[t.region]);
  }
  w->CheckExitsAgreeWithSlots();
  for (const Region& r : w->regions) {
    w->CheckBytesOutsideExits(r);
    w->CheckExitShapes(r);
  }
  const auto& c = w->core.counters();
  CHECK_EQ(c.tripwire, 0);
  CHECK_EQ(c.self_check_fail, 0);
  CHECK_EQ(c.audit_fail, 0);
  if (o.disable_at >= 0) {
    CHECK(w->core.disabled());
    CHECK_EQ(w->core.disable_reason(), modavd_chain::kDisabledExternal);
    CHECK_EQ(w->CountVia(Via::kDirect), 0);
    printf("    seed %llx: disabled at step %d, %zu regions after it left alone\n",
           static_cast<unsigned long long>(seed), o.disable_at, w->regions.size() - regions_at_disable);
    CHECK(w->regions.size() > regions_at_disable + 50);
    return;
  }
  CHECK(!w->core.disabled());
  CHECK(w->Audit(100000) > 0);
  CHECK_EQ(c.audit_fail, 0);
  CHECK(!w->core.disabled());
  printf("    seed %llx: %zu regions, %llu exits rewritten, in place %llu, backfilled %llu, "
         "invalidations %llu (suspended %llu, relinked %llu, late %llu, benign tripwires %llu), "
         "lost translations %llu, peak direct links %zu, audited %llu%s%s\n",
         static_cast<unsigned long long>(seed), w->regions.size(),
         static_cast<unsigned long long>(c.sites), static_cast<unsigned long long>(c.linked_inplace),
         static_cast<unsigned long long>(c.backfilled), static_cast<unsigned long long>(c.inv_calls),
         static_cast<unsigned long long>(c.inv_suspended), static_cast<unsigned long long>(c.inv_relinked),
         static_cast<unsigned long long>(c.inv_late), static_cast<unsigned long long>(c.tripwire_benign),
         static_cast<unsigned long long>(c.heavy_lost), max_direct,
         static_cast<unsigned long long>(c.audit_checked), forked ? ", forked" : "",
         o.poison ? ", rcx pads" : "");
  if (o.poison) CHECK(c.pad_writes > 0);
  // The run must actually have exercised the interesting paths.
  CHECK(c.backfilled > 100);
  CHECK(c.linked_inplace > 60);  // a third of the translations are light ones
  CHECK(c.inv_suspended > 100);
  CHECK(c.inv_relinked > 0);
  CHECK(c.inv_late > 0);
  CHECK(c.heavy_lost > 0);
  w->core.DisableAll(modavd_chain::kDisabledExternal);
  CHECK_EQ(w->CountVia(Via::kDirect), 0);
  w->CheckExitsAgreeWithSlots();
}

}  // namespace

CHAIN_TEST(random_interleavings_seed_1) { Stress(0x1badc0de1ull, 12000); }
CHAIN_TEST(random_interleavings_seed_2) { Stress(0x2feedface2ull, 12000); }
CHAIN_TEST(random_interleavings_seed_3) { Stress(0x3c0ffee003ull, 12000); }
CHAIN_TEST(random_interleavings_with_audits_and_rcx_pads) {
  StressOpts o;
  o.audit_every = 37;
  o.poison = true;
  Stress(0x4a0d17ed04ull, 12000, o);
}
CHAIN_TEST(random_interleavings_disabled_in_the_middle) {
  StressOpts o;
  o.audit_every = 101;
  o.disable_at = 6000;
  Stress(0x5d15ab1e05ull, 12000, o);
}
CHAIN_TEST(random_interleavings_forked_in_the_middle) {
  // Several fork points, so that some land between the halves of an invalidation.
  for (int at : {2001, 4003, 6007, 8009}) {
    StressOpts o;
    o.audit_every = 53;
    o.fork_at = at;
    Stress(0x6f0124ed06ull + static_cast<uint64_t>(at), 12000, o);
  }
}

namespace {

void DumpLinkAndRestore(const char* tag) {
  const Dump& d = Dump::Get(tag);
  if (!d.loaded) SKIP(d.why.c_str());
  auto w = std::make_unique<DumpWorld>();
  CHECK(w->Init(d, modavd_chain::kModeLink));
  std::set<uint64_t> heavy;
  std::vector<const DumpWorld::Placed*> order;
  for (const DumpWorld::Placed& p : w->placed) {
    if (!heavy.insert(p.src->guest_pc).second) continue;
    w->Publish(p);
    order.push_back(&p);
  }
  // Every exit whose target is one of the published regions is a direct jump to
  // it now, whichever of the two was published first; every other exit goes
  // through its stub.
  size_t direct = 0, via_stub = 0;
  for (const DumpWorld::Placed* p : order) {
    for (size_t i = 0; i < p->sites.size(); ++i) {
      uint64_t host = 0;
      const DumpWorld::Via via = w->Follow(p->sites[i], &host);
      CHECK(via == DumpWorld::Via::kDirect || via == DumpWorld::Via::kStub);
      CHECK_EQ(host, w->SlotValue(p->site_pcs[i]));
      if (heavy.count(p->site_pcs[i]) != 0) {
        CHECK(via == DumpWorld::Via::kDirect);
        ++direct;
      } else {
        CHECK(via == DumpWorld::Via::kStub);
        ++via_stub;
      }
    }
  }
  const auto& c = w->core.counters();
  CHECK_EQ(c.linked_sites, direct);
  CHECK_EQ(c.linked_inplace + c.backfilled, direct);
  CHECK(w->core.Audit(1u << 30) > 0);
  CHECK_EQ(c.audit_fail, 0);
  // Invalidate every region, one by one, as an munmap of its guest page would.
  for (const DumpWorld::Placed* p : order) w->Invalidate(p->src->guest_pc);
  size_t restored = 0;
  for (const DumpWorld::Placed* p : order) {
    for (size_t i = 0; i < p->sites.size(); ++i) {
      // Byte for byte the form the exit had when it was first rewritten to its stub.
      CheckExitBytes(p->sites[i], w->core.Lookup(p->site_pcs[i]).stub);
      uint64_t host = 0;
      CHECK(w->Follow(p->sites[i], &host) == DumpWorld::Via::kStub);
      CHECK_EQ(host, w->SlotValue(p->site_pcs[i]));
      ++restored;
    }
  }
  printf("    %s: %zu regions; %zu exits linked directly (%llu in place, %llu backfilled), "
         "%zu through stubs; after invalidating all regions %zu exits are back to their "
         "first rewritten bytes\n",
         tag, order.size(), direct, static_cast<unsigned long long>(c.linked_inplace),
         static_cast<unsigned long long>(c.backfilled), via_stub, restored);
  CHECK(direct > 500);
  CHECK_EQ(c.linked_sites, 0);
  CHECK_EQ(c.tripwire, 0);
  CHECK(!w->core.disabled());
}

}  // namespace

CHAIN_TEST(dump_pA_link_everything_then_invalidate_everything) { DumpLinkAndRestore("pA"); }
CHAIN_TEST(dump_pB_link_everything_then_invalidate_everything) { DumpLinkAndRestore("pB"); }

int main() { return RunAll("link_test"); }
