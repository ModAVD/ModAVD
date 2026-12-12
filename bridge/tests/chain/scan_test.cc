/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Host tests, stage 0: the exit scanner (rules R2-R4) and the counting-only mode of
// the tables. Runs on any host; see README.md in this directory.
#include <algorithm>
#include <memory>
#include <set>
#include <tuple>

#include "../../chain/chain_scan.h"
#include "../../chain/chain_table.h"
#include "chain_test.h"
#include "dump_data.h"
#include "fake_world.h"

using namespace chain_test;
using modavd_chain::ExitSite;
using modavd_chain::ScanExits;
using modavd_chain::ScanParams;
using modavd_chain::ScanStats;

namespace {

constexpr uint64_t kText = 0x7e9998ee7000ull;
constexpr uint64_t kTextEnd = 0x7e9999036000ull;
constexpr uint64_t kTable = 0x7e9061000000ull;

// The table model used by the synthetic cases: one second-level table, stock index.
uint64_t SyntheticOracle(void* ctx, uint64_t pc) {
  if (ctx != nullptr && *static_cast<uint64_t*>(ctx) == pc) return 0;  // "table not known"
  return kTable + (pc & 0xffffffu) * 8;
}

struct Builder {
  std::vector<uint8_t> b;
  void Raw(std::initializer_list<int> bytes) {
    for (int v : bytes) b.push_back(static_cast<uint8_t>(v));
  }
  void Q(uint64_t v) {
    for (int i = 0; i < 8; ++i) b.push_back(static_cast<uint8_t>(v >> (8 * i)));
  }
  void Anchor(uint64_t pc) {
    Raw({0x48, 0xb8});
    Q(pc);
  }
  void Check(uint64_t literal) {
    Raw({0x80, 0xbd, 0x40, 0x03, 0x00, 0x00, 0x02, 0x75, 0x0e, 0xff, 0x25, 0x00, 0x00, 0x00, 0x00});
    Q(literal);
  }
  size_t Exit(uint64_t slot) {
    const size_t at = b.size();
    Raw({0x48, 0xb9});
    Q(slot);
    Raw({0xff, 0x21});
    return at;
  }
  void Pad(int n) {
    for (int i = 0; i < n; ++i) b.push_back(0x90);
  }
};

ScanParams SyntheticParams(uint64_t* unknown_pc = nullptr) {
  ScanParams p;
  p.text_begin = kText;
  p.text_end = kTextEnd;
  p.expected_slot = &SyntheticOracle;
  p.ctx = unknown_pc;
  return p;
}

}  // namespace

CHAIN_TEST(scan_accepts_both_shapes_and_nothing_else) {
  const uint64_t pc1 = 0x7e98479ad3e8ull, pc2 = 0x7e98479ad2d0ull, pc3 = 0x7e98479ad4d4ull;
  Builder g;
  g.Pad(5);
  // accepted: adjacent
  g.Anchor(pc1);
  const size_t a1 = g.Exit(SyntheticOracle(nullptr, pc1));
  g.Pad(3);
  // accepted: with the pending-signal check in between
  g.Anchor(pc2);
  g.Check(kText + 0x140ec0);
  const size_t a2 = g.Exit(SyntheticOracle(nullptr, pc2));
  // rejected: the byte shape with nothing in front that names a pc
  g.Pad(40);
  g.Exit(SyntheticOracle(nullptr, pc3));
  // rejected: signal check whose literal is not in the translator
  g.Pad(4);
  g.Anchor(pc3);
  g.Check(0x1234);
  g.Exit(SyntheticOracle(nullptr, pc3));
  // rejected: pc 0, pc beyond 48 bits
  g.Pad(4);
  g.Anchor(0);
  g.Exit(kTable);
  g.Anchor(uint64_t{1} << 48);
  g.Exit(kTable);
  // rejected: slot not 8-aligned
  g.Anchor(pc3);
  g.Exit(SyntheticOracle(nullptr, pc3) + 4);
  // rejected: slot is not where the table keeps pc3
  g.Anchor(pc3);
  g.Exit(SyntheticOracle(nullptr, pc3) + 8);
  // rejected: what is in front is not "movabs $pc,%rax" (another register, with
  // and without the signal check), or the check in between is not that check
  g.Raw({0x48, 0xba});
  g.Q(pc3);
  g.Exit(SyntheticOracle(nullptr, pc3));
  g.Raw({0x49, 0xb8});
  g.Q(pc3);
  g.Exit(SyntheticOracle(nullptr, pc3));
  g.Raw({0x48, 0xba});
  g.Q(pc3);
  g.Check(kText + 0x100);
  g.Exit(SyntheticOracle(nullptr, pc3));
  g.Raw({0x49, 0xb8});
  g.Q(pc3);
  g.Check(kText + 0x100);
  g.Exit(SyntheticOracle(nullptr, pc3));
  g.Anchor(pc3);
  g.Raw({0x80, 0xbd, 0x48, 0x03, 0x00, 0x00, 0x02, 0x75, 0x0e, 0xff, 0x25, 0x00, 0x00, 0x00, 0x00});
  g.Q(kText + 0x100);
  g.Exit(SyntheticOracle(nullptr, pc3));
  // accepted again, at the very end of the buffer
  g.Anchor(pc3);
  const size_t a3 = g.Exit(SyntheticOracle(nullptr, pc3));

  ExitSite out[16];
  ScanStats st;
  const size_t n = ScanExits(g.b.data(), g.b.size(), SyntheticParams(), out, 16, &st);
  CHECK_EQ(n, 3);
  CHECK_EQ(out[0].offset, a1);
  CHECK_EQ(out[0].pc, pc1);
  CHECK_EQ(out[0].slot, SyntheticOracle(nullptr, pc1));
  CHECK_EQ(out[0].shape, modavd_chain::kShapeAdjacent);
  CHECK_EQ(out[1].offset, a2);
  CHECK_EQ(out[1].pc, pc2);
  CHECK_EQ(out[1].shape, modavd_chain::kShapeSignalCheck);
  CHECK_EQ(out[2].offset, a3);
  CHECK_EQ(st.pattern, 14);
  CHECK_EQ(st.accepted, 3);
  CHECK_EQ(st.adjacent, 2);
  CHECK_EQ(st.signal_check, 1);
  CHECK_EQ(st.no_anchor, 7);
  CHECK_EQ(st.bad_pc, 2);
  CHECK_EQ(st.bad_slot, 1);
  CHECK_EQ(st.slot_mismatch, 1);
  CHECK_EQ(st.overflow, 0);

  // An oracle that does not know the table for a pc accepts nothing for it.
  uint64_t unknown = pc1;
  ScanStats st2;
  CHECK_EQ(ScanExits(g.b.data(), g.b.size(), SyntheticParams(&unknown), out, 16, &st2), 2);
  CHECK_EQ(st2.slot_mismatch, 2);
}

CHAIN_TEST(scan_handles_short_and_empty_buffers) {
  Builder g;
  g.Anchor(0x7e98479ad3e8ull);
  g.Exit(SyntheticOracle(nullptr, 0x7e98479ad3e8ull));
  ExitSite out[4];
  ScanStats st;
  CHECK_EQ(ScanExits(nullptr, 100, SyntheticParams(), out, 4, &st), 0);
  CHECK_EQ(ScanExits(g.b.data(), 0, SyntheticParams(), out, 4, &st), 0);
  CHECK_EQ(ScanExits(g.b.data(), 11, SyntheticParams(), out, 4, &st), 0);
  // One byte short of the exit: not there. Exactly long enough: there.
  CHECK_EQ(ScanExits(g.b.data(), g.b.size() - 1, SyntheticParams(), out, 4, &st), 0);
  CHECK_EQ(ScanExits(g.b.data(), g.b.size(), SyntheticParams(), out, 4, &st), 1);
  // The exit alone, without room in front for an anchor.
  CHECK_EQ(ScanExits(g.b.data() + 10, 12, SyntheticParams(), out, 4, &st), 0);
}

CHAIN_TEST(scan_in_batches_equals_scan_in_one_go) {
  Rng rng(0x5eed0001);
  Builder g;
  std::vector<uint64_t> pcs;
  for (int i = 0; i < 300; ++i) {
    g.Pad(static_cast<int>(rng.Below(9)));
    const uint64_t pc = 0x7e9847000000ull + 4 * rng.Below(1u << 20);
    g.Anchor(pc);
    if (rng.Below(3) == 0) g.Check(kText + 0x100);
    g.Exit(SyntheticOracle(nullptr, pc));
    pcs.push_back(pc);
  }
  std::vector<ExitSite> all(400);
  ScanStats st_all;
  const size_t n = ScanExits(g.b.data(), g.b.size(), SyntheticParams(), all.data(), all.size(), &st_all);
  CHECK_EQ(n, 300);
  for (size_t cap : {size_t{1}, size_t{7}, size_t{32}, size_t{299}, size_t{300}, size_t{301}}) {
    std::vector<ExitSite> got;
    std::vector<ExitSite> batch(cap);
    ScanStats st;
    size_t cursor = 0;
    int rounds = 0;
    for (;;) {
      const size_t k = ScanExits(g.b.data(), g.b.size(), SyntheticParams(), batch.data(), cap, &st, &cursor);
      got.insert(got.end(), batch.begin(), batch.begin() + k);
      ++rounds;
      if (k < cap || rounds > 1000) break;
    }
    CHECK_EQ(got.size(), 300);
    CHECK_EQ(st.accepted, 300);
    CHECK_EQ(st.overflow, 0);
    CHECK_EQ(st.pattern, st_all.pattern);
    for (size_t i = 0; i < got.size() && i < n; ++i) {
      CHECK_EQ(got[i].offset, all[i].offset);
      CHECK_EQ(got[i].pc, pcs[i]);
      CHECK_EQ(got[i].slot, all[i].slot);
    }
  }
  // Without a cursor, what does not fit is counted, not lost silently.
  ScanStats st_small;
  CHECK_EQ(ScanExits(g.b.data(), g.b.size(), SyntheticParams(), all.data(), 10, &st_small), 10);
  CHECK_EQ(st_small.accepted, 300);
  CHECK_EQ(st_small.overflow, 290);
  // Counting only.
  ScanStats st_count;
  CHECK_EQ(ScanExits(g.b.data(), g.b.size(), SyntheticParams(), nullptr, 0, &st_count), 0);
  CHECK_EQ(st_count.accepted, 300);
  CHECK_EQ(st_count.overflow, 0);
}

CHAIN_TEST(scan_never_returns_overlapping_exits) {
  // Two 12-byte shapes that share bytes, each with a pc in front and a slot the
  // oracle agrees with. Both cannot be rewritten, so only the first may come back.
  //
  //   offset  4  48 B8 | 00 01 00 00 48 B8 00 00     anchor of A; its bytes 4..5 double
  //                                                   as the "48 B8" of B's anchor
  //   offset 14  48 B9 | 00 10 00 00 48 B9 00 00 | FF 21      exit A
  //   offset 20              ^ exit B starts here: 48 B9 | 00 00 FF 21 00 00 00 00 | FF 21
  struct Ctx {
    uint64_t pc_a, slot_a, pc_b, slot_b;
  } ctx;
  ctx.pc_a = 0x0000b84800000100ull;
  ctx.slot_a = 0x0000b94800001000ull;
  std::vector<uint8_t> b(4, 0x90);
  auto q = [&b](uint64_t v) {
    for (int i = 0; i < 8; ++i) b.push_back(static_cast<uint8_t>(v >> (8 * i)));
  };
  b.push_back(0x48);
  b.push_back(0xb8);
  q(ctx.pc_a);
  const size_t off_a = b.size();
  b.push_back(0x48);
  b.push_back(0xb9);
  q(ctx.slot_a);
  b.push_back(0xff);
  b.push_back(0x21);
  const size_t off_b = off_a + 6;
  while (b.size() < off_b + 10) b.push_back(0x00);
  b.push_back(0xff);
  b.push_back(0x21);
  b.resize(b.size() + 8, 0x90);
  CHECK(b[off_b] == 0x48 && b[off_b + 1] == 0xb9 && b[off_b + 10] == 0xff && b[off_b + 11] == 0x21);
  CHECK(b[off_b - 10] == 0x48 && b[off_b - 9] == 0xb8);
  memcpy(&ctx.pc_b, &b[off_b - 8], 8);
  memcpy(&ctx.slot_b, &b[off_b + 2], 8);
  ScanParams p;
  p.text_begin = kText;
  p.text_end = kTextEnd;
  p.ctx = &ctx;
  p.expected_slot = [](void* c, uint64_t pc) -> uint64_t {
    const Ctx* x = static_cast<const Ctx*>(c);
    if (pc == x->pc_a) return x->slot_a;
    if (pc == x->pc_b) return x->slot_b;
    return 0;
  };
  ExitSite out[4];
  // On its own, B is a perfectly acceptable exit ...
  ScanStats st_b;
  size_t cursor = off_a + 1;
  CHECK_EQ(ScanExits(b.data(), b.size(), p, out, 4, &st_b, &cursor), 1);
  CHECK_EQ(out[0].offset, off_b);
  // ... but not once A has been taken.
  ScanStats st;
  CHECK_EQ(ScanExits(b.data(), b.size(), p, out, 4, &st), 1);
  CHECK_EQ(out[0].offset, off_a);
  CHECK_EQ(st.accepted, 1);
}

CHAIN_TEST(second_level_index_styles) {
  using modavd_chain::SlotOffsetInSecondLevel;
  CHECK_EQ(SlotOffsetInSecondLevel(modavd_chain::kIndexStock, 0x7e98479ad3e8ull), 0x9ad3e8ull * 8);
  CHECK_EQ(SlotOffsetInSecondLevel(modavd_chain::kIndexB2, 0x7e98479ad3e8ull), 0x9ad3e8ull * 2);
  // B2 keeps one slot per 4 bytes of guest code: an unaligned pc shares its word's slot.
  CHECK_EQ(SlotOffsetInSecondLevel(modavd_chain::kIndexB2, 0x7e98479ad3ebull), 0x9ad3e8ull * 2);
  CHECK_EQ(SlotOffsetInSecondLevel(modavd_chain::kIndexStock, 0x7e9847ffffffull), 0xffffffull * 8);
}

namespace {

// Every dumped region the offline list knows: the scanner must find exactly the
// exits the list has for it, with the same pc, slot and shape.
void CompareWithOfflineList(const char* tag) {
  const Dump& d = Dump::Get(tag);
  if (!d.loaded) SKIP(d.why.c_str());
  ScanParams p;
  p.text_begin = d.text_begin;
  p.text_end = d.text_end;
  p.expected_slot = &Dump::Oracle;
  p.ctx = const_cast<Dump*>(&d);
  size_t total = 0, expected_total = 0, missing = 0, extra = 0, adjacent = 0, signal = 0;
  ScanStats st;
  std::vector<ExitSite> out(4096);
  for (const DumpRegion& r : d.regions) {
    const size_t n = ScanExits(r.bytes.data(), r.bytes.size(), p, out.data(), out.size(), &st);
    std::set<std::tuple<uint64_t, uint64_t, uint64_t, bool>> got, want;
    for (size_t i = 0; i < n; ++i) {
      got.insert(std::make_tuple(r.start + out[i].offset, out[i].pc, out[i].slot,
                                 out[i].shape == modavd_chain::kShapeSignalCheck));
      (out[i].shape == modavd_chain::kShapeSignalCheck ? signal : adjacent) += 1;
    }
    for (const ListedSite& s : r.sites) {
      if (s.accepted) want.insert(std::make_tuple(s.site, s.pc, s.slot, s.signal_check));
    }
    total += got.size();
    expected_total += want.size();
    for (const auto& w : want) missing += got.count(w) == 0 ? 1 : 0;
    for (const auto& g : got) extra += want.count(g) == 0 ? 1 : 0;
  }
  printf("    %s: %zu dumped regions (%zu known to the list), %zu exits found, %zu listed "
         "(adjacent %zu, signal-check %zu)\n",
         tag, d.dumped_regions, d.regions.size(), total, expected_total, adjacent, signal);
  CHECK(expected_total > 1000);
  CHECK_EQ(total, expected_total);
  CHECK_EQ(missing, 0);
  CHECK_EQ(extra, 0);
  CHECK_EQ(st.overflow, 0);
  CHECK_EQ(st.slot_mismatch, 0);
}

}  // namespace

CHAIN_TEST(dump_pA_exits_match_the_offline_list) { CompareWithOfflineList("pA"); }
CHAIN_TEST(dump_pB_exits_match_the_offline_list) { CompareWithOfflineList("pB"); }

CHAIN_TEST(observe_mode_counts_and_writes_nothing) {
  auto w = std::make_unique<World>();
  CHECK(w->Init(modavd_chain::kModeObserve));
  const std::vector<uint8_t> stubs_before = w->SnapshotStubs();
  // A -> {B, C}; B -> {A}; C has no exits; D lives outside the window.
  const uint64_t A = World::Pc(10), B = World::Pc(20), C = World::Pc(30), D = World::Pc(5000);
  w->Publish(A, {{B, false}, {C, true}});
  CHECK_EQ(w->last_accepted(), 2);
  w->Publish(B, {{A, false}}, true, 16, 1);
  w->Publish(C, {}, true, 16, 2);
  w->Publish(D, {{A, true}, {B, false}, {C, false}}, false, 16, 3);
  const auto& c = w->core.counters();
  CHECK_EQ(c.heavy_regions, 4);
  CHECK_EQ(c.heavy_published, 4);
  CHECK_EQ(c.heavy_outside, 1);
  CHECK_EQ(c.exits, 6);
  CHECK_EQ(c.exits_adjacent, 4);
  CHECK_EQ(c.exits_signal, 2);
  CHECK_EQ(c.exits_max_region, 3);
  CHECK_EQ(c.targets, 4);  // one per heavy pc; exits are only counted in this mode
  CHECK_EQ(w->core.Lookup(A).host, w->regions[0].code);
  // Not one byte of "generated code" or of the stub area changed.
  for (const Region& r : w->regions) {
    CHECK(memcmp(reinterpret_cast<const void*>(r.code), r.emitted.data(), r.size) == 0);
  }
  CHECK(w->SnapshotStubs() == stubs_before);
  w->CheckExitsAgreeWithSlots();
  CHECK_EQ(w->CountVia(World::Via::kSlot), 6);

  // Invalidation: counted, and the heavy pcs it took are noticed.
  w->Invalidate(B, B + 4);
  CHECK_EQ(c.inv_calls, 1);
  CHECK_EQ(c.inv_bytes, 4);
  CHECK_EQ(c.inv_heavy_hit, 1);
  CHECK_EQ(w->core.Lookup(B).host, 0);
  CHECK_EQ(w->core.Lookup(A).host, w->regions[0].code);
  // The range is widened downwards by the largest guest size (16): A at Pc(10) is
  // 40 bytes below B, out of reach; a range starting just above A is not.
  w->Invalidate(A + 8, A + 12);
  CHECK_EQ(c.inv_heavy_hit, 2);
  CHECK_EQ(w->core.Lookup(A).host, 0);
  w->Invalidate(World::Pc(0), World::Pc(World::kNumPcs - 1));
  CHECK_EQ(c.inv_heavy_hit, 4);
  CHECK_EQ(c.inv_full_scans, 1);
  CHECK_EQ(w->core.invalidations_in_flight(), 0);
  // Retranslation after an invalidation is normal: no tripwire.
  w->Publish(A, {{B, false}});
  CHECK_EQ(c.tripwire, 0);
  CHECK(!w->core.disabled());
}

CHAIN_TEST(observe_mode_notices_a_slot_that_left_heavy_without_invalidation) {
  auto w = std::make_unique<World>();
  CHECK(w->Init(modavd_chain::kModeObserve));
  const uint64_t A = World::Pc(100);
  w->Publish(A, {});
  // Something moved A's slot away from its heavy code and nothing told the hooks.
  *w->Slot(A) = w->NotTranslated();
  w->Publish(A, {});
  CHECK_EQ(w->core.counters().tripwire, 1);
}

CHAIN_TEST(init_rejects_bad_configurations) {
  modavd_chain::Chainer c;
  modavd_chain::CoreConfig cfg;
  std::vector<uint64_t> arena(modavd_chain::Chainer::ArenaBytes(64, 64) / 8 + 1);
  cfg.arena = reinterpret_cast<uint8_t*>(arena.data());
  cfg.arena_size = arena.size() * 8;
  cfg.max_targets = 64;
  cfg.max_sites = 64;
  cfg.scan.expected_slot = &SyntheticOracle;
  CHECK(c.Init(cfg));
  cfg.max_targets = 48;  // not a power of two
  CHECK(!c.Init(cfg));
  cfg.max_targets = 128;  // arena too small
  CHECK(!c.Init(cfg));
  cfg.max_targets = 64;
  cfg.scan.expected_slot = nullptr;
  CHECK(!c.Init(cfg));
  cfg.scan.expected_slot = &SyntheticOracle;
  cfg.arena = nullptr;
  CHECK(!c.Init(cfg));
  cfg.arena = reinterpret_cast<uint8_t*>(arena.data());
  CHECK(c.Init(cfg));
  // From the rewrite mode on, the two "not enterable yet" slot values are required.
  std::vector<uint8_t> stubs(64 * 16);
  cfg.mode = modavd_chain::kModeRewrite;
  cfg.stubs = stubs.data();
  cfg.window_begin = 0x10000;
  cfg.window_end = 0x20000;
  CHECK(!c.Init(cfg));
  cfg.slot_translating = 0x100;
  CHECK(!c.Init(cfg));
  cfg.slot_invalidating = 0x200;
  CHECK(c.Init(cfg));
  cfg.arena = nullptr;
  CHECK(!c.Init(cfg));
  // An unusable object ignores every call.
  c.BeforePublish(1, 2, 3, 4, true);
  c.AfterPublish(1, 2, 3, true, 0);
  c.BeforeInvalidate(0, 100, 0);
  c.AfterInvalidate(0, 100, 0);
  CHECK_EQ(c.FastInvalidateBegin(0, 100, 0), modavd_chain::Chainer::kFastRefused);
  CHECK_EQ(c.invalidations_in_flight(), 0);
  c.DisableAll(modavd_chain::kDisabledExternal);
  CHECK(!c.ready());
}

int main() { return RunAll("scan_test"); }
