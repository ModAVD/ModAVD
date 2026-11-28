/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Host tests, stage 2: the byte forms of a rewritten exit, and the tables rewriting
// the exits of unpublished regions to stubs (synthetic regions and real dumped
// ones). At this stage nothing is ever linked.
#include <algorithm>
#include <memory>
#include <set>

#include "../../chain/chain_patch.h"
#include "../../chain/chain_table.h"
#include "chain_test.h"
#include "dump_data.h"
#include "dump_world.h"
#include "fake_world.h"

using namespace chain_test;
using modavd_chain::DecodeExit;
using modavd_chain::DecodeStub;
using modavd_chain::EncodeExit;
using modavd_chain::EncodeStub;
using modavd_chain::ExitForm;
using modavd_chain::ExitPad;
using modavd_chain::ExitRelAddr;
using modavd_chain::kExitLen;
using modavd_chain::kStubLen;
using modavd_chain::Rel32Dest;
using modavd_chain::Rel32For;

namespace {

void Original(uint8_t out[kExitLen], uint64_t slot) {
  out[0] = 0x48;
  out[1] = 0xb9;
  memcpy(out + 2, &slot, 8);
  out[10] = 0xff;
  out[11] = 0x21;
}

// Checks everything the design asks of one rewritten exit and returns its rel32
// field address.
uint64_t CheckRewrittenForm(const uint8_t b[kExitLen], uint64_t site, uint64_t dest) {
  const unsigned k = ExitPad(site);
  const uint64_t rel = site + k + 1;
  CHECK(k <= 3);
  CHECK_EQ(rel, ExitRelAddr(site));
  CHECK_EQ(rel & 3, 0);                    // aligned: one atomic 4-byte store
  CHECK_EQ(rel >> 6, (rel + 3) >> 6);      // inside one cache line
  CHECK(k + 5 <= 8);                       // the jump fits well inside the 12 bytes
  // k nop bytes that form ONE instruction, so no boundary falls inside the pad.
  static const uint8_t kNops[4][3] = {{0, 0, 0}, {0x90, 0, 0}, {0x66, 0x90, 0}, {0x0f, 0x1f, 0x00}};
  CHECK(memcmp(b, kNops[k], k) == 0);
  CHECK_EQ(b[k], 0xe9);
  for (size_t i = k + 5; i < kExitLen; ++i) CHECK_EQ(b[i], 0xcc);
  uint32_t value;
  memcpy(&value, b + k + 1, 4);
  CHECK_EQ(Rel32Dest(rel, value), dest);
  uint64_t decoded = 0;
  CHECK(DecodeExit(b, site, &decoded) == ExitForm::kRewritten);
  CHECK_EQ(decoded, dest);
  return rel;
}

}  // namespace

CHAIN_TEST(encode_aligns_rel32_at_every_address) {
  size_t by_pad[4] = {};
  for (uint64_t site = 0x7e96c46c3a00ull; site < 0x7e96c46c3a00ull + 4096 + 64; ++site) {
    uint8_t b[kExitLen];
    for (uint64_t dest : {site + 0x100, site - 0x4000, site + 0x7ffffff0ull, site - 0x7ffffff0ull}) {
      CHECK(EncodeExit(b, site, dest));
      CheckRewrittenForm(b, site, dest);
    }
    ++by_pad[ExitPad(site)];
  }
  CHECK_EQ(ExitPad(0x1000), 3);
  CHECK_EQ(ExitPad(0x1001), 2);
  CHECK_EQ(ExitPad(0x1002), 1);
  CHECK_EQ(ExitPad(0x1003), 0);
  for (size_t n : by_pad) CHECK_EQ(n, (4096 + 64) / 4);
}

CHAIN_TEST(rel32_reach_is_exact) {
  const uint64_t rel = 0x7e9000001000ull;
  uint32_t v = 0;
  CHECK(Rel32For(rel, rel + 4 + 0x7fffffffull, &v));
  CHECK_EQ(v, 0x7fffffffu);
  CHECK(!Rel32For(rel, rel + 4 + 0x80000000ull, &v));
  CHECK(Rel32For(rel, rel + 4 - 0x80000000ull, &v));
  CHECK_EQ(v, 0x80000000u);
  CHECK(!Rel32For(rel, rel + 4 - 0x80000001ull, &v));
  CHECK(Rel32For(rel, rel + 4, &v));
  CHECK_EQ(v, 0);
  uint8_t b[kExitLen];
  memset(b, 0xab, sizeof(b));
  CHECK(!EncodeExit(b, 0x1000, 0x1000 + (uint64_t{3} << 30)));
  for (uint8_t x : b) CHECK_EQ(x, 0xab);  // a refused encode writes nothing
}

CHAIN_TEST(decode_tells_the_three_byte_forms_apart) {
  const uint64_t site = 0x7e96c46c3ac1ull, slot = 0x7e9061e0ef40ull;
  uint8_t orig[kExitLen];
  Original(orig, slot);
  uint64_t v = 0;
  CHECK(DecodeExit(orig, site, &v) == ExitForm::kOriginal);
  CHECK_EQ(v, slot);
  for (uint64_t s = site; s < site + 4; ++s) {
    uint8_t b[kExitLen];
    CHECK(EncodeExit(b, s, s + 0x12345));
    CHECK(DecodeExit(b, s, &v) == ExitForm::kRewritten);
    // Any single damaged byte outside the rel32 field is noticed.
    const unsigned k = ExitPad(s);
    for (size_t i = 0; i < kExitLen; ++i) {
      if (i > k && i < k + 5) continue;  // the displacement itself
      uint8_t bad[kExitLen];
      memcpy(bad, b, kExitLen);
      bad[i] ^= 0x55;
      CHECK(DecodeExit(bad, s, &v) != ExitForm::kRewritten);
    }
    // The same bytes read at an address with a different alignment are not ours.
    if (k != ExitPad(s + 1)) CHECK(DecodeExit(b, s + 1, &v) != ExitForm::kRewritten);
  }
  uint8_t junk[kExitLen] = {0x4c, 0x8b, 0x95, 0x98, 0, 0, 0, 0x4c, 0x8b, 0x9d, 0xa0, 0};
  CHECK(DecodeExit(junk, site, &v) == ExitForm::kOther);
}

CHAIN_TEST(stub_is_the_original_exit_byte_for_byte) {
  const uint64_t slot = 0x7e9061e0ef40ull;
  uint8_t orig[kExitLen], stub[kStubLen];
  Original(orig, slot);
  EncodeStub(stub, slot);
  CHECK(memcmp(stub, orig, kExitLen) == 0);
  for (size_t i = kExitLen; i < kStubLen; ++i) CHECK_EQ(stub[i], 0xcc);
  uint64_t v = 0;
  CHECK(DecodeStub(stub, &v));
  CHECK_EQ(v, slot);
  stub[13] = 0x90;
  CHECK(!DecodeStub(stub, &v));
  stub[13] = 0xcc;
  stub[10] = 0xe9;
  CHECK(!DecodeStub(stub, &v));
}

CHAIN_TEST(three_states_round_trip_changes_only_the_rel32) {
  // original -> pointing at the stub -> pointing at the target -> back at the stub.
  Rng rng(0x5eed0002);
  for (int i = 0; i < 20000; ++i) {
    const uint64_t site = 0x7e9000000000ull + rng.Below(1u << 30);
    const uint64_t stub = 0x7e9000000000ull + (1u << 30) + 16 * rng.Below(1u << 16);
    const uint64_t target = 0x7e9000000000ull + (rng.Below(1u << 26) << 4);
    const uint64_t slot = 0x7e9061000000ull + 8 * rng.Below(1u << 20);
    uint8_t mem[kExitLen];
    Original(mem, slot);
    // original -> stub (whole exit rewritten; only ever done before publication)
    uint8_t at_stub[kExitLen];
    CHECK(EncodeExit(at_stub, site, stub));
    memcpy(mem, at_stub, kExitLen);
    const uint64_t rel = CheckRewrittenForm(mem, site, stub);
    const size_t rel_off = static_cast<size_t>(rel - site);
    // stub -> target: one 4-byte store at the aligned field
    uint32_t v;
    CHECK(Rel32For(rel, target, &v));
    memcpy(mem + rel_off, &v, 4);
    CheckRewrittenForm(mem, site, target);
    for (size_t j = 0; j < kExitLen; ++j) {
      if (j < rel_off || j >= rel_off + 4) CHECK_EQ(mem[j], at_stub[j]);
    }
    // original -> target directly (a region published after its target) is the same bytes
    uint8_t direct[kExitLen];
    CHECK(EncodeExit(direct, site, target));
    CHECK(memcmp(direct, mem, kExitLen) == 0);
    // target -> stub: identical to the first rewritten form, byte for byte
    CHECK(Rel32For(rel, stub, &v));
    memcpy(mem + rel_off, &v, 4);
    CHECK(memcmp(mem, at_stub, kExitLen) == 0);
  }
}

namespace {

void DumpSitesPure(const char* tag) {
  const Dump& d = Dump::Get(tag);
  if (!d.loaded) SKIP(d.why.c_str());
  size_t sites = 0, cross_line = 0, by_pad[4] = {}, max_len = 0, linkable = 0;
  for (const DumpRegion& r : d.regions) {
    for (const ListedSite& s : r.sites) {
      if (!s.accepted) continue;
      ++sites;
      const size_t off = static_cast<size_t>(s.site - r.start);
      uint64_t slot = 0;
      CHECK(DecodeExit(&r.bytes[off], s.site, &slot) == ExitForm::kOriginal);
      CHECK_EQ(slot, s.slot);
      // At its real address, towards a stub somewhere within reach.
      const uint64_t stub = (s.site & ~uint64_t{0xfff}) + (64u << 20) + 16 * (sites & 0xffff);
      uint8_t b[kExitLen];
      CHECK(EncodeExit(b, s.site, stub));
      const uint64_t rel = CheckRewrittenForm(b, s.site, stub);
      cross_line += (rel >> 6) != ((rel + 3) >> 6) ? 1 : 0;
      ++by_pad[ExitPad(s.site)];
      max_len = std::max<size_t>(max_len, ExitPad(s.site) + 5);
      // Where the real process had heavy code for the target and rel32 reached it,
      // link there and come back.
      uint32_t v = 0;
      if (s.heavy_target && Rel32For(rel, s.host, &v)) {
        ++linkable;
        uint8_t linked[kExitLen];
        memcpy(linked, b, kExitLen);
        memcpy(linked + (rel - s.site), &v, 4);
        CheckRewrittenForm(linked, s.site, s.host);
        CHECK(Rel32For(rel, stub, &v));
        memcpy(linked + (rel - s.site), &v, 4);
        CHECK(memcmp(linked, b, kExitLen) == 0);
      }
    }
  }
  printf("    %s: %zu exits rewritten at their real addresses; pad 0/1/2/3 = %zu/%zu/%zu/%zu; "
         "longest %zu bytes; rel32 across a cache line: %zu; linked and restored: %zu\n",
         tag, sites, by_pad[0], by_pad[1], by_pad[2], by_pad[3], max_len, cross_line, linkable);
  CHECK(sites > 1000);
  CHECK_EQ(cross_line, 0);
  CHECK(max_len <= 8);
}

}  // namespace

CHAIN_TEST(dump_pA_sites_rewrite_decode_and_restore) { DumpSitesPure("pA"); }
CHAIN_TEST(dump_pB_sites_rewrite_decode_and_restore) { DumpSitesPure("pB"); }

CHAIN_TEST(rewrite_mode_sends_every_exit_to_its_targets_stub) {
  auto w = std::make_unique<World>();
  CHECK(w->Init(modavd_chain::kModeRewrite));
  const uint64_t A = World::Pc(10), B = World::Pc(20), C = World::Pc(30), D = World::Pc(40);
  // All four alignments of the exits: `lead` shifts the region's exits.
  for (unsigned lead = 0; lead < 4; ++lead) {
    const uint64_t pc = World::Pc(100 + lead);
    Region& r = w->Publish(pc, {{B, false}, {C, true}, {B, true}, {D, false}}, true, 16, lead);
    CHECK_EQ(w->last_accepted(), 4);
    // Outside the four 12-byte exits the region is untouched.
    std::vector<bool> in_exit(r.size, false);
    for (uint64_t site : r.sites) {
      for (size_t i = 0; i < kExitLen; ++i) in_exit[site - r.code + i] = true;
    }
    const uint8_t* now = reinterpret_cast<const uint8_t*>(r.code);
    for (uint32_t i = 0; i < r.size; ++i) {
      if (!in_exit[i]) CHECK_EQ(now[i], r.emitted[i]);
    }
    for (size_t i = 0; i < r.sites.size(); ++i) {
      const auto t = w->core.Lookup(r.site_pcs[i]);
      CHECK(t.found);
      if (!t.found || t.stub == 0) continue;
      CHECK_EQ(t.slot, w->SlotAddr(r.site_pcs[i]));
      CHECK(t.stub >= w->stubs_begin() && t.stub < w->stubs_end());
      CheckRewrittenForm(reinterpret_cast<const uint8_t*>(r.sites[i]), r.sites[i], t.stub);
      // The stub is the 12 bytes the translator had written at the exit.
      CHECK(memcmp(reinterpret_cast<const void*>(t.stub), &r.emitted[r.sites[i] - r.code], kExitLen) == 0);
    }
    // Same target, same stub.
    CHECK_EQ(w->Follow(r.sites[0]).via == World::Via::kStub, true);
    uint64_t d0 = 0, d2 = 0;
    DecodeExit(reinterpret_cast<const uint8_t*>(r.sites[0]), r.sites[0], &d0);
    DecodeExit(reinterpret_cast<const uint8_t*>(r.sites[2]), r.sites[2], &d2);
    CHECK_EQ(d0, d2);
  }
  CHECK_EQ(w->core.counters().sites, 16);
  CHECK_EQ(w->CountVia(World::Via::kStub), 16);
  w->CheckExitsAgreeWithSlots();

  // Stage 2 never links: publishing the targets, invalidating them and publishing
  // them again does not change one byte of the regions already published.
  const std::vector<uint8_t> before = w->SnapshotCode();
  const size_t regions_before = w->regions.size();
  const uint64_t used_end = w->regions.back().code + w->regions.back().size;
  w->Publish(B, {{A, false}});
  w->Publish(C, {});
  w->Invalidate(B, B + 4);
  w->Publish(B, {{C, true}});
  w->Invalidate(World::Pc(0), World::Pc(World::kNumPcs - 1));
  const std::vector<uint8_t> after = w->SnapshotCode();
  CHECK(memcmp(before.data(), after.data(), static_cast<size_t>(used_end - w->window_begin())) == 0);
  CHECK(w->regions.size() > regions_before);
  CHECK_EQ(w->CountVia(World::Via::kDirect), 0);
  CHECK_EQ(w->CountVia(World::Via::kBroken), 0);
  w->CheckExitsAgreeWithSlots();
  CHECK(!w->core.disabled());
  CHECK_EQ(w->core.counters().self_check_fail, 0);
}

CHAIN_TEST(regions_outside_the_window_are_never_rewritten) {
  auto w = std::make_unique<World>();
  CHECK(w->Init(modavd_chain::kModeRewrite));
  const uint64_t A = World::Pc(1), B = World::Pc(2);
  Region& out = w->Publish(A, {{B, false}, {B, true}}, /*in_window=*/false);
  CHECK(memcmp(reinterpret_cast<const void*>(out.code), out.emitted.data(), out.size) == 0);
  CHECK_EQ(w->core.counters().heavy_outside, 1);
  CHECK_EQ(w->core.counters().sites, 0);
  CHECK_EQ(w->core.counters().exits, 2);  // seen and counted all the same
  CHECK_EQ(w->CountVia(World::Via::kSlot), 2);
  // A region in the window whose target lives outside it is rewritten like any other.
  Region& in = w->Publish(B, {{A, false}});
  CHECK(w->Follow(in.sites[0]).via == World::Via::kStub);
  w->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(full_tables_leave_exits_as_the_translator_wrote_them) {
  auto w = std::make_unique<World>();
  // Room for 8 targets and 6 rewritten exits only.
  CHECK(w->Init(modavd_chain::kModeRewrite, 8, 6));
  std::vector<ExitSpec> exits;
  for (int i = 0; i < 12; ++i) exits.push_back({World::Pc(200 + i), (i & 1) != 0});
  Region& r = w->Publish(World::Pc(1), exits);
  size_t rewritten = 0, original = 0;
  for (size_t i = 0; i < r.sites.size(); ++i) {
    const auto l = w->Follow(r.sites[i]);
    CHECK(l.via == World::Via::kStub || l.via == World::Via::kSlot);
    rewritten += l.via == World::Via::kStub ? 1 : 0;
    if (l.via == World::Via::kSlot) {
      ++original;
      CHECK(memcmp(reinterpret_cast<const void*>(r.sites[i]), &r.emitted[r.sites[i] - r.code], kExitLen) == 0);
    }
  }
  CHECK_EQ(rewritten, 6);
  CHECK_EQ(original, 6);
  CHECK(w->core.counters().table_full > 0);
  CHECK(!w->core.disabled());  // running out of table is not an error (design 8.5)
  // More regions than the target table holds: still nothing breaks.
  for (int i = 0; i < 20; ++i) w->Publish(World::Pc(300 + i), {{World::Pc(1), false}});
  CHECK_EQ(w->core.counters().targets, 8);
  w->CheckExitsAgreeWithSlots();
  w->Invalidate(World::Pc(0), World::Pc(World::kNumPcs - 1));
  w->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(disable_stops_rewriting) {
  auto w = std::make_unique<World>();
  CHECK(w->Init(modavd_chain::kModeRewrite));
  Region& a = w->Publish(World::Pc(1), {{World::Pc(2), false}});
  CHECK(w->Follow(a.sites[0]).via == World::Via::kStub);
  w->core.DisableAll(modavd_chain::kDisabledExternal);
  CHECK(w->core.disabled());
  CHECK_EQ(w->core.disable_reason(), modavd_chain::kDisabledExternal);
  Region& b = w->Publish(World::Pc(3), {{World::Pc(2), true}});
  CHECK(memcmp(reinterpret_cast<const void*>(b.code), b.emitted.data(), b.size) == 0);
  CHECK(w->Follow(a.sites[0]).via == World::Via::kStub);  // what was rewritten stays a jump to its stub
  w->core.DisableAll(modavd_chain::kDisabledTripwire);    // idempotent, first reason kept
  CHECK_EQ(w->core.disable_reason(), modavd_chain::kDisabledExternal);
  w->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(a_write_that_reads_back_wrong_is_undone_before_the_disable) {
  // review-conc C2. The second exit of A reads back wrong. It was never recorded
  // as a site, so the disable alone could not send it anywhere: in the link mode it
  // would stay a direct jump into B for good. It has to be the translator's own
  // bytes again.
  for (int mode : {static_cast<int>(modavd_chain::kModeRewrite),
                   static_cast<int>(modavd_chain::kModeLink)}) {
    auto w = std::make_unique<World>();
    CHECK(w->Init(mode));
    const uint64_t A = World::Pc(10), B = World::Pc(20), C = World::Pc(30);
    w->Publish(B, {});  // heavy: in the link mode an exit to B is linked as it is written
    w->CorruptNthWrite(2);
    Region& a = w->Publish(A, {{C, false}, {B, true}, {C, true}});
    CHECK_EQ(w->writes(), 2);
    CHECK(w->core.disabled());
    CHECK_EQ(w->core.disable_reason(), modavd_chain::kDisabledSelfCheck);
    CHECK_EQ(w->core.counters().self_check_fail, 1);
    CHECK(w->Follow(a.sites[0]).via == World::Via::kStub);  // recorded; the disable kept it at its stub
    for (size_t i : {size_t{1}, size_t{2}}) {
      CHECK(memcmp(reinterpret_cast<const void*>(a.sites[i]), &a.emitted[a.sites[i] - a.code],
                   kExitLen) == 0);
      CHECK(w->Follow(a.sites[i]).via == World::Via::kSlot);
    }
    CHECK_EQ(w->CountVia(World::Via::kDirect), 0);
    w->CheckExitsAgreeWithSlots();
    // B goes away and comes back: nothing may still lead into its old code.
    w->Invalidate(B, B + 4);
    w->CheckExitsAgreeWithSlots();
    w->Publish(B, {{A, false}});
    w->CheckExitsAgreeWithSlots();
    CHECK_EQ(w->CountVia(World::Via::kDirect), 0);
  }
}

CHAIN_TEST(a_region_that_can_already_be_entered_is_not_rewritten) {
  // review-conc C3. Plain stores are only fine while the slot still says
  // "translating" or "invalidating".
  for (int mode : {static_cast<int>(modavd_chain::kModeRewrite),
                   static_cast<int>(modavd_chain::kModeLink)}) {
    auto w = std::make_unique<World>();
    CHECK(w->Init(mode));
    const uint64_t A = World::Pc(10), B = World::Pc(20);
    Region& r = w->Emit(A, {{B, false}, {B, true}});
    *w->Slot(A) = r.code;  // a library that publishes before telling us
    w->HookBefore(r);
    CHECK(memcmp(reinterpret_cast<const void*>(r.code), r.emitted.data(), r.size) == 0);
    CHECK_EQ(w->core.counters().published_live, 1);
    CHECK_EQ(w->core.counters().exits, 2);  // still scanned and counted
    CHECK_EQ(w->core.counters().sites, 0);
    if (mode == modavd_chain::kModeLink) {
      CHECK(w->core.disabled());
      CHECK_EQ(w->core.disable_reason(), modavd_chain::kDisabledLiveRegion);
    } else {
      CHECK(!w->core.disabled());
    }
    w->CheckExitsAgreeWithSlots();
  }
  // A region an invalidation caught while it was being made cannot be entered
  // either ("invalidating"): rewritten as usual, then dropped by the translator.
  auto w = std::make_unique<World>();
  CHECK(w->Init(modavd_chain::kModeRewrite));
  const uint64_t C = World::Pc(30), B = World::Pc(20);
  w->BeginTranslation(C);
  Region& c = w->Emit(C, {{B, false}});
  w->OrigInvalidate(C, C + 4);
  CHECK_EQ(w->SlotValue(C), w->Invalidating());
  w->HookBefore(c);
  CHECK(w->Follow(c.sites[0]).via == World::Via::kStub);
  CHECK_EQ(w->core.counters().published_live, 0);
  w->OrigSetTranslated(c);
  w->HookAfter(c);
  CHECK_EQ(w->core.counters().heavy_lost, 1);
  CHECK(!w->core.disabled());
}

CHAIN_TEST(light_regions_are_never_scanned_or_rewritten) {
  auto w = std::make_unique<World>();
  CHECK(w->Init(modavd_chain::kModeRewrite));
  const uint64_t A = World::Pc(10), B = World::Pc(20);
  Region& l = w->Publish(A, {{B, false}, {B, true}}, true, 16, 0, /*heavy=*/false);
  CHECK(memcmp(reinterpret_cast<const void*>(l.code), l.emitted.data(), l.size) == 0);
  CHECK_EQ(w->core.counters().heavy_regions, 0);
  CHECK_EQ(w->core.counters().exits, 0);
  CHECK_EQ(w->CountVia(World::Via::kSlot), 2);
  // The same pc upgraded to heavy later is rewritten.
  Region& h = w->Publish(A, {{B, false}});
  CHECK(w->Follow(h.sites[0]).via == World::Via::kStub);
  w->CheckExitsAgreeWithSlots();
  CHECK(!w->core.disabled());
}

namespace {

void DumpThroughChainer(const char* tag) {
  const Dump& d = Dump::Get(tag);
  if (!d.loaded) SKIP(d.why.c_str());
  auto w = std::make_unique<DumpWorld>();
  CHECK(w->Init(d, modavd_chain::kModeRewrite));
  std::set<uint64_t> seen;
  size_t published = 0, exits = 0, via_stub = 0, untouched_bytes = 0;
  for (const DumpWorld::Placed& p : w->placed) {
    if (!seen.insert(p.src->guest_pc).second) continue;  // a second translation of the same pc
    const uint32_t accepted = w->Publish(p);
    ++published;
    // The scanner inside the hook path finds the listed exits, no more, no fewer.
    CHECK_EQ(accepted, p.sites.size());
    exits += p.sites.size();
    std::vector<bool> in_exit(p.image.size(), false);
    for (size_t i = 0; i < p.sites.size(); ++i) {
      const uint64_t site = p.sites[i];
      for (size_t j = 0; j < kExitLen; ++j) in_exit[site - p.code + j] = true;
      const auto t = w->core.Lookup(p.site_pcs[i]);
      CHECK(t.found);
      if (!t.found || t.stub == 0) continue;
      CheckRewrittenForm(reinterpret_cast<const uint8_t*>(site), site, t.stub);
      CHECK(memcmp(reinterpret_cast<const void*>(t.stub), &p.image[site - p.code], kExitLen) == 0);
      uint64_t host = 0;
      if (w->Follow(site, &host) == DumpWorld::Via::kStub) ++via_stub;
      CHECK_EQ(host, w->SlotValue(p.site_pcs[i]));
    }
    const uint8_t* now = reinterpret_cast<const uint8_t*>(p.code);
    for (size_t i = 0; i < p.image.size(); ++i) {
      if (in_exit[i]) continue;
      ++untouched_bytes;
      if (now[i] != p.image[i]) {
        CHECK_EQ(now[i], p.image[i]);
        break;
      }
    }
  }
  const auto& c = w->core.counters();
  printf("    %s: %zu regions through BeforePublish, %zu exits rewritten to %llu stubs, "
         "%zu other bytes verified unchanged\n",
         tag, published, exits, static_cast<unsigned long long>(c.targets), untouched_bytes);
  CHECK_EQ(c.sites, exits);
  CHECK_EQ(via_stub, exits);
  CHECK_EQ(c.shape_unknown + c.slot_mismatch, 0);
  CHECK_EQ(c.table_full, 0);
  CHECK_EQ(c.self_check_fail, 0);
  CHECK_EQ(c.tripwire, 0);
  CHECK(!w->core.disabled());
}

}  // namespace

CHAIN_TEST(dump_pA_regions_rewritten_by_the_tables) { DumpThroughChainer("pA"); }
CHAIN_TEST(dump_pB_regions_rewritten_by_the_tables) { DumpThroughChainer("pB"); }

int main() { return RunAll("rewrite_test"); }
