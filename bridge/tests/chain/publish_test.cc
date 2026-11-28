/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// The publication hook's first half (chain_publish.h): the scan made ahead of the
// lock, the question that lets a light region skip the lock, and the faster walk
// in chain_scan.cc. Every case compares against the way it was done before: the
// same steps in a world with fast_publish off (everything under the lock), or the
// byte-by-byte scanner kept below.
#include <string.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <memory>
#include <mutex>
#include <thread>
#include <vector>

#include "../../chain/chain_lock.h"
#include "../../chain/chain_publish.h"
#include "../../chain/chain_scan.h"
#include "../../chain/chain_table.h"
#include "chain_test.h"
#include "dump_data.h"
#include "dump_world.h"
#include "fake_world.h"

namespace {

using chain_test::Dump;
using chain_test::DumpWorld;
using chain_test::ExitSpec;
using chain_test::Region;
using chain_test::Rng;
using chain_test::World;
using modavd_chain::Chainer;
using modavd_chain::Counters;
using modavd_chain::ExitSite;
using modavd_chain::PublishScan;
using modavd_chain::ScanParams;
using modavd_chain::ScanStats;

// ---------------------------------------------------------------------------
// The scanner as it was before it learned to skip: every offset is tested.
// ---------------------------------------------------------------------------
const uint8_t kSignalCheck[15] = {0x80, 0xbd, 0x40, 0x03, 0x00, 0x00, 0x02, 0x75,
                                  0x0e, 0xff, 0x25, 0x00, 0x00, 0x00, 0x00};
uint64_t Load64(const uint8_t* p) {
  uint64_t v;
  memcpy(&v, p, sizeof(v));
  return v;
}

size_t ByteWalk(const uint8_t* code, size_t size, const ScanParams& params, ExitSite* out,
                size_t cap, ScanStats* stats, size_t* cursor) {
  ScanStats& st = *stats;
  size_t n = 0;
  size_t p = cursor != nullptr ? *cursor : 0;
  for (; p + modavd_chain::kExitLen <= size; ++p) {
    if (cursor != nullptr && out != nullptr && n == cap) break;
    if (!(code[p] == 0x48 && code[p + 1] == 0xb9 && code[p + 10] == 0xff && code[p + 11] == 0x21)) {
      continue;
    }
    ++st.pattern;
    ExitSite site;
    if (p >= modavd_chain::kAdjacentPrefix && code[p - 10] == 0x48 && code[p - 9] == 0xb8) {
      site.pc = Load64(code + p - 8);
      site.shape = modavd_chain::kShapeAdjacent;
    } else if (p >= modavd_chain::kSignalPrefix && code[p - 33] == 0x48 && code[p - 32] == 0xb8 &&
               memcmp(code + p - 23, kSignalCheck, sizeof(kSignalCheck)) == 0) {
      const uint64_t literal = Load64(code + p - 8);
      if (literal < params.text_begin || literal >= params.text_end) {
        ++st.no_anchor;
        continue;
      }
      site.pc = Load64(code + p - 31);
      site.shape = modavd_chain::kShapeSignalCheck;
    } else {
      ++st.no_anchor;
      continue;
    }
    site.slot = Load64(code + p + 2);
    site.offset = static_cast<uint32_t>(p);
    if (site.pc == 0 || (site.pc >> 48) != 0) {
      ++st.bad_pc;
      continue;
    }
    if ((site.slot & 7) != 0) {
      ++st.bad_slot;
      continue;
    }
    const uint64_t want = params.expected_slot(params.ctx, site.pc);
    if (want == 0 || want != site.slot) {
      ++st.slot_mismatch;
      continue;
    }
    ++st.accepted;
    if (site.shape == modavd_chain::kShapeAdjacent) {
      ++st.adjacent;
    } else {
      ++st.signal_check;
    }
    if (out != nullptr) {
      if (n < cap) {
        out[n++] = site;
      } else {
        ++st.overflow;
      }
    }
    p += modavd_chain::kExitLen - 1;
  }
  if (cursor != nullptr) *cursor = p;
  return n;
}

bool SameStats(const ScanStats& a, const ScanStats& b) {
  return a.pattern == b.pattern && a.no_anchor == b.no_anchor && a.bad_pc == b.bad_pc &&
         a.bad_slot == b.bad_slot && a.slot_mismatch == b.slot_mismatch && a.accepted == b.accepted &&
         a.adjacent == b.adjacent && a.signal_check == b.signal_check && a.overflow == b.overflow;
}
bool SameSite(const ExitSite& a, const ExitSite& b) {
  return a.offset == b.offset && a.shape == b.shape && a.pc == b.pc && a.slot == b.slot;
}

// Both scanners over one buffer, every way a caller uses them: all at once, with
// an output that is too small, and batch by batch with a cursor.
void CompareScanners(const uint8_t* code, size_t size, const ScanParams& params) {
  {
    std::vector<ExitSite> a(1024), b(1024);
    ScanStats sa, sb;
    const size_t na = ByteWalk(code, size, params, a.data(), a.size(), &sa, nullptr);
    const size_t nb = modavd_chain::ScanExits(code, size, params, b.data(), b.size(), &sb, nullptr);
    CHECK_EQ(na, nb);
    CHECK(SameStats(sa, sb));
    for (size_t i = 0; i < na && i < nb; ++i) CHECK(SameSite(a[i], b[i]));
  }
  {
    ExitSite a[2], b[2];
    ScanStats sa, sb;
    CHECK_EQ(ByteWalk(code, size, params, a, 2, &sa, nullptr),
             modavd_chain::ScanExits(code, size, params, b, 2, &sb, nullptr));
    CHECK(SameStats(sa, sb));
    ScanStats ca, cb;
    CHECK_EQ(ByteWalk(code, size, params, nullptr, 0, &ca, nullptr),
             modavd_chain::ScanExits(code, size, params, nullptr, 0, &cb, nullptr));
    CHECK(SameStats(ca, cb));
  }
  for (size_t cap : {size_t{1}, size_t{3}, size_t{32}}) {
    ExitSite a[32], b[32];
    ScanStats sa, sb;
    size_t pa = 0, pb = 0;
    for (int guard = 0; guard < 100000; ++guard) {
      const size_t na = ByteWalk(code, size, params, a, cap, &sa, &pa);
      const size_t nb = modavd_chain::ScanExits(code, size, params, b, cap, &sb, &pb);
      CHECK_EQ(na, nb);
      CHECK_EQ(pa, pb);
      CHECK(SameStats(sa, sb));
      for (size_t i = 0; i < na && i < nb; ++i) CHECK(SameSite(a[i], b[i]));
      if (na < cap || nb < cap) break;
    }
  }
}

constexpr uint64_t kToyBase = 0x7000100000ull;
constexpr uint64_t kToySlots = 0x5000000000ull;
constexpr uint64_t kToyText = 0x7e9900000000ull;
uint64_t ToyOracle(void*, uint64_t pc) {
  if (pc < kToyBase || pc >= kToyBase + 4 * 4096 || (pc & 3) != 0) return 0;
  return kToySlots + (pc - kToyBase) * 2;
}
void Put64(std::vector<uint8_t>* b, uint64_t v) {
  for (int i = 0; i < 8; ++i) b->push_back(static_cast<uint8_t>(v >> (8 * i)));
}

}  // namespace

CHAIN_TEST(the_skipping_scanner_finds_what_the_byte_walk_finds) {
  ScanParams params;
  params.text_begin = kToyText;
  params.text_end = kToyText + 0x200000;
  params.expected_slot = &ToyOracle;
  Rng rng(0x5ca11ab1e5ull);
  // Bytes the shape is made of come up often, so half-shapes are everywhere.
  static const uint8_t kAlphabet[] = {0x48, 0xb9, 0xb8, 0xff, 0x21, 0x00, 0x90, 0x48, 0xb9, 0xc3, 0x25, 0x0f};
  for (int round = 0; round < 6000; ++round) {
    std::vector<uint8_t> b;
    const size_t pieces = rng.Below(9);
    for (size_t k = 0; k <= pieces; ++k) {
      const size_t filler = rng.Below(round % 7 == 0 ? 3 : 40);
      for (size_t i = 0; i < filler; ++i) {
        b.push_back(rng.Below(3) == 0 ? static_cast<uint8_t>(rng.Next())
                                      : kAlphabet[rng.Below(sizeof(kAlphabet))]);
      }
      if (k == pieces) break;
      const uint64_t pc = kToyBase + 4 * rng.Below(4096);
      uint64_t slot = ToyOracle(nullptr, pc);
      uint64_t named = pc;
      const unsigned kind = static_cast<unsigned>(rng.Below(12));
      if (kind == 0) slot += 8;         // R4
      if (kind == 1) slot += 4;         // R3: not 8-aligned
      if (kind == 2) named = 0;         // R3
      if (kind == 3) named |= 1ull << 50;
      const bool prefix = kind != 4;    // R2: nothing names a pc
      const bool signal = rng.Below(3) == 0;
      if (prefix) {
        b.push_back(0x48);
        b.push_back(0xb8);
        Put64(&b, named);
        if (signal) {
          b.insert(b.end(), kSignalCheck, kSignalCheck + (kind == 5 ? 14 : 15));
          if (kind == 5) b.push_back(0x01);  // a check that is not the check
          Put64(&b, kind == 6 ? kToyText - 8 : kToyText + 64 * rng.Below(1000));
        }
      }
      b.push_back(0x48);
      b.push_back(0xb9);
      Put64(&b, slot);
      b.push_back(0xff);
      b.push_back(kind == 7 ? 0x20 : 0x21);
    }
    // Every length, down to nothing: the end of the buffer cuts shapes anywhere.
    const size_t cut = round % 5 == 0 ? rng.Below(b.size() + 1) : b.size();
    CompareScanners(b.data(), cut, params);
  }
}

CHAIN_TEST(the_skipping_scanner_on_real_regions) {
  for (const char* tag : {"pA", "pB"}) {
    const Dump& d = Dump::Get(tag);
    if (!d.loaded) SKIP(d.why.c_str());
    ScanParams params;
    params.text_begin = d.text_begin;
    params.text_end = d.text_end;
    params.expected_slot = &Dump::Oracle;
    params.ctx = const_cast<Dump*>(&d);
    size_t accepted = 0;
    for (const chain_test::DumpRegion& r : d.regions) {
      CompareScanners(r.bytes.data(), r.bytes.size(), params);
      ScanStats st;
      modavd_chain::ScanExits(r.bytes.data(), r.bytes.size(), params, nullptr, 0, &st);
      accepted += st.accepted;
    }
    CHECK(accepted > 1000);
  }
}

namespace {

// Two worlds given the same steps: `off` does every publication under the lock and
// scans there (fast_publish off, as before chain_publish.h); `on` scans ahead of
// the lock and lets light regions skip it.
struct Pair {
  std::unique_ptr<World> off = std::make_unique<World>();
  std::unique_ptr<World> on = std::make_unique<World>();
  size_t pcs = 1500;

  bool Init(int mode, bool self_check, bool poison, bool fast_inv, uint32_t max_targets = 1u << 12,
            uint32_t max_sites = 1u << 16) {
    off->core_fast_publish = false;
    on->core_fast_publish = true;
    off->fast_inv = on->fast_inv = fast_inv;
    return off->Init(mode, max_targets, max_sites, self_check, poison) &&
           on->Init(mode, max_targets, max_sites, self_check, poison);
  }
  template <class F>
  void Both(F f) {
    f(*off);
    f(*on);
  }

  void CheckCounters() {
    const Counters a = off->core.Snapshot(), b = on->core.Snapshot();
    CHECK(memcmp(&a, &b, sizeof(a)) == 0);
    CHECK_EQ(off->core.disable_reason(), on->core.disable_reason());
    CHECK_EQ(off->core.invalidations_in_flight(), on->core.invalidations_in_flight());
  }
  // Every record and every exit, not only the counts.
  void CheckEverything() {
    CheckCounters();
    CHECK_EQ(off->regions.size(), on->regions.size());
    for (size_t i = 0; i < off->regions.size() && i < on->regions.size(); ++i) {
      const Region& ra = off->regions[i];
      const Region& rb = on->regions[i];
      CHECK_EQ(ra.sites.size(), rb.sites.size());
      for (size_t k = 0; k < ra.sites.size() && k < rb.sites.size(); ++k) {
        const World::Landing la = off->Follow(ra.sites[k]);
        const World::Landing lb = on->Follow(rb.sites[k]);
        CHECK(la.via == lb.via);
        CHECK_EQ(la.padded, lb.padded);
        CHECK_EQ(off->IsHeavy(la.host), on->IsHeavy(lb.host));
        // The bytes around the rel32 are the same in both (the layouts are).
        CHECK_EQ(ra.sites[k] - off->window_begin(), rb.sites[k] - on->window_begin());
      }
      on->CheckBytesOutsideExits(rb);
    }
    for (size_t i = 0; i < pcs; ++i) {
      const Chainer::TargetView va = off->core.Lookup(World::Pc(i));
      const Chainer::TargetView vb = on->core.Lookup(World::Pc(i));
      CHECK_EQ(va.found, vb.found);
      CHECK_EQ(va.state, vb.state);
      CHECK_EQ(va.sites, vb.sites);
      CHECK_EQ(va.host != 0, vb.host != 0);
      CHECK_EQ(off->SlotValue(World::Pc(i)) == off->NotTranslated(),
               on->SlotValue(World::Pc(i)) == on->NotTranslated());
    }
  }
};

std::vector<ExitSpec> RandomExits(Rng* rng, size_t pcs, size_t count) {
  std::vector<ExitSpec> exits;
  for (size_t i = 0; i < count; ++i) {
    exits.push_back({World::Pc(rng->Below(pcs)), rng->Below(3) == 0});
  }
  return exits;
}

struct Flight {
  uint64_t start, end;
  int ticket_off, ticket_on;
};

// `tripwire_from`: from that step on, now and then a region is published over heavy
// code no invalidation took (which turns link mode off); before it, never.
void RunPair(uint64_t seed, int mode, bool poison, bool fast_inv, int steps, int tripwire_from) {
  Pair p;
  CHECK(p.Init(mode, /*self_check=*/true, poison, fast_inv));
  Rng rng(seed);
  std::vector<Flight> flights;
  uint64_t skipped_before = 0;
  for (int step = 0; step < steps; ++step) {
    const uint64_t r = rng.Below(100);
    const uint64_t pc = World::Pc(rng.Below(p.pcs));
    const uint64_t slot_now = p.off->SlotValue(pc);
    const bool idle = slot_now == p.off->NotTranslated();
    const bool light_there = p.off->HoldsLight(pc);
    const bool over_code = !idle && !light_there && slot_now != p.off->Translating() &&
                           slot_now != p.off->Invalidating();
    const bool force = over_code && step >= tripwire_from && rng.Below(40) == 0;
    if (r < 45) {
      if (!(idle || light_there || force)) continue;
      size_t count = rng.Below(6);
      const uint64_t big = rng.Below(60);
      if (big == 0) count = 33 + rng.Below(40);
      if (big == 1) count = 97 + rng.Below(40);
      const std::vector<ExitSpec> exits = RandomExits(&rng, p.pcs, count);
      const bool in_window = rng.Below(30) != 0;
      const uint32_t guest_size = 4 + 4 * static_cast<uint32_t>(rng.Below(16));
      const unsigned lead = static_cast<unsigned>(rng.Below(4));
      const bool caught = rng.Below(10) == 0;  // an invalidation while it is being translated
      const uint64_t inv_at = World::Pc(rng.Below(p.pcs));
      p.Both([&](World& w) {
        w.BeginTranslation(pc);
        Region& region = w.Emit(pc, exits, in_window, guest_size, lead, true);
        if (caught) w.Invalidate(inv_at, inv_at + 64);
        w.HookBefore(region);
        w.OrigSetTranslated(region);
        w.HookAfter(region);
      });
      CHECK(p.off->last_locked && p.on->last_locked);  // a heavy region always locks
    } else if (r < 70) {
      if (!(idle || force)) continue;
      const uint32_t guest_size = 4 + 4 * static_cast<uint32_t>(rng.Below(16));
      p.Both([&](World& w) { w.Publish(pc, {}, true, guest_size, 0, /*heavy=*/false); });
      CHECK(p.off->last_locked);
      if (!p.on->last_locked) ++skipped_before;
    } else if (r < 88) {
      const uint64_t len = 4 + 4 * rng.Below(64);
      p.Both([&](World& w) { w.Invalidate(pc, pc + len); });
    } else if (r < 94) {
      if (flights.size() >= 6) continue;
      Flight f;
      f.start = pc;
      f.end = pc + 4 + 4 * rng.Below(64);
      f.ticket_off = p.off->InvBefore(f.start, f.end);
      f.ticket_on = p.on->InvBefore(f.start, f.end);
      p.Both([&](World& w) { w.OrigInvalidate(f.start, f.end); });
      flights.push_back(f);
    } else if (!flights.empty()) {
      const size_t k = rng.Below(flights.size());
      const Flight f = flights[k];
      flights.erase(flights.begin() + static_cast<long long>(k));
      p.off->InvAfter(f.start, f.end, f.ticket_off);
      p.on->InvAfter(f.start, f.end, f.ticket_on);
    }
    p.CheckCounters();
    if (step % 97 == 0) p.CheckEverything();
  }
  for (const Flight& f : flights) {
    p.off->InvAfter(f.start, f.end, f.ticket_off);
    p.on->InvAfter(f.start, f.end, f.ticket_on);
  }
  p.CheckEverything();
  if (!p.on->core.disabled()) p.on->CheckExitsAgreeWithSlots();
  // The run did what it is for: light regions went both ways, and the lock was
  // skipped only in the world that may.
  CHECK(skipped_before > 100);
  CHECK(p.on->publish_locks < p.off->publish_locks);
  const Counters c = p.on->core.Snapshot();
  CHECK(c.heavy_regions > 500);
  CHECK(c.tripwire_benign + c.tripwire > 0);
}

}  // namespace

CHAIN_TEST(two_worlds_counting_only) {
  RunPair(0xa11ce5ull, modavd_chain::kModeObserve, false, true, 9000, 4000);
}
CHAIN_TEST(two_worlds_rewriting) {
  RunPair(0xb0b5ull, modavd_chain::kModeRewrite, false, true, 9000, 4000);
}
CHAIN_TEST(two_worlds_linking) {
  RunPair(0xc0de01ull, modavd_chain::kModeLink, false, true, 9000, 1 << 30);
  RunPair(0xc0de02ull, modavd_chain::kModeLink, false, false, 9000, 1 << 30);
}
CHAIN_TEST(two_worlds_linking_through_rcx_pads) {
  RunPair(0xdead01ull, modavd_chain::kModeLink, true, true, 7000, 1 << 30);
}
CHAIN_TEST(two_worlds_linking_until_the_tripwire_turns_it_off) {
  RunPair(0xe1f01ull, modavd_chain::kModeLink, false, true, 9000, 6000);
}

CHAIN_TEST(a_region_with_more_exits_than_the_scan_holds) {
  for (size_t count : {size_t{31}, size_t{32}, size_t{33}, size_t{64}, size_t{95}, size_t{96},
                       size_t{97}, size_t{130}, size_t{200}}) {
    Pair p;
    CHECK(p.Init(modavd_chain::kModeLink, true, false, true));
    Rng rng(count);
    const std::vector<ExitSpec> exits = RandomExits(&rng, p.pcs, count);
    p.Both([&](World& w) { w.Publish(World::Pc(7), exits, true, 16, static_cast<unsigned>(count % 4)); });
    p.CheckEverything();
    CHECK_EQ(p.on->core.Snapshot().sites, count);
    CHECK_EQ(p.on->last_accepted(), count);
    // Every one was rewritten (an exit back to the region itself is linked by now).
    CHECK_EQ(p.on->CountVia(World::Via::kStub) + p.on->CountVia(World::Via::kDirect), count);
    CHECK_EQ(p.on->CountVia(World::Via::kSlot), 0u);
  }
}

// The walk stops after the batch of 32 in which chaining was turned off, and the
// counts are those of the part walked. A scan made ahead of the lock has seen the
// whole region; the outcome must still be the walk's.
CHAIN_TEST(turned_off_part_way_counts_what_the_walk_counted) {
  for (int nth : {1, 2, 31, 32, 33, 40, 64, 65, 96, 97, 100, 120}) {
    Pair p;
    CHECK(p.Init(modavd_chain::kModeLink, true, false, true));
    Rng rng(static_cast<uint64_t>(nth) * 77);
    const std::vector<ExitSpec> exits = RandomExits(&rng, p.pcs, 120);
    p.Both([&](World& w) {
      w.BeginTranslation(World::Pc(9));
      Region& region = w.Emit(World::Pc(9), exits);
      w.CorruptNthWrite(nth);  // verify mode reads it back, finds it wrong, turns everything off
      w.HookBefore(region);
    });
    p.CheckEverything();
    CHECK_EQ(p.on->core.disable_reason(), modavd_chain::kDisabledSelfCheck);
    const Counters c = p.on->core.Snapshot();
    const uint64_t walked = std::min<uint64_t>(120, (static_cast<uint64_t>(nth - 1) / 32 + 1) * 32);
    CHECK_EQ(c.exits, walked);
    CHECK_EQ(c.sites, static_cast<uint64_t>(nth - 1));
  }
  // A region that could already be entered: link mode turns off before the walk,
  // which then stops after its first batch.
  Pair p;
  CHECK(p.Init(modavd_chain::kModeLink, true, false, true));
  Rng rng(5);
  const std::vector<ExitSpec> exits = RandomExits(&rng, p.pcs, 70);
  p.Both([&](World& w) {
    Region& region = w.Emit(World::Pc(11), exits);  // no BeginTranslation: the slot is not "translating"
    w.HookBefore(region);
  });
  p.CheckEverything();
  CHECK_EQ(p.on->core.disable_reason(), modavd_chain::kDisabledLiveRegion);
  CHECK_EQ(p.on->core.Snapshot().exits, 32u);
  CHECK_EQ(p.on->core.Snapshot().sites, 0u);
}

CHAIN_TEST(a_scan_whose_bytes_changed_is_not_used) {
  // Exit 0 and 2 are adjacent to their movabs $pc, exit 1 has the signal check in
  // between (pc 31 bytes in front of the 48 B9, the literal 8 bytes in front).
  for (int variant = 0; variant < 9; ++variant) {
    Pair p;
    CHECK(p.Init(modavd_chain::kModeRewrite, true, false, true));
    const std::vector<ExitSpec> exits = {{World::Pc(20), false}, {World::Pc(21), true}, {World::Pc(22), false}};
    PublishScan scan;
    uint32_t accepted_off = 0, accepted_on = 0;
    p.Both([&](World& w) {
      w.BeginTranslation(World::Pc(3));
      Region& region = w.Emit(World::Pc(3), exits);
      if (&w == p.on.get()) {
        w.core.ScanForPublish(region.code, region.size, &scan);
        CHECK_EQ(scan.n, 3u);
      }
      // What cannot happen in the process: the region changes after it was scanned.
      const int which = variant == 3 ? 0 : variant == 6 ? 2 : 1;
      uint8_t* site = reinterpret_cast<uint8_t*>(region.sites[which]);
      if (variant == 0) memset(site, 0x90, 12);                  // the exit is gone
      if (variant == 1) {                                         // it names another slot now
        const uint64_t other = w.SlotAddr(World::Pc(40));
        memcpy(site + 2, &other, 8);
      }
      if (variant == 2) site[11] = 0x20;                          // not a jmp *(%rcx) any more
      // The exit's own 12 bytes as they were; what names its pc is not:
      if (variant == 3 || variant == 4) {                         // another pc
        const uint64_t other = World::Pc(41);
        memcpy(site - (variant == 3 ? 8 : 31), &other, 8);
      }
      if (variant == 5) memset(site - 8, 0, 8);                   // a literal outside the text
      if (variant == 6) site[-10] = 0x90;                         // no movabs $pc in front any more
      if (variant == 7) site[-20] = 0x90;                         // not the signal check any more
      if (variant == 8) site[-33] = 0x90;                         // no movabs $pc in front of the check
      uint32_t& accepted = &w == p.on.get() ? accepted_on : accepted_off;
      accepted = w.core.BeforePublish(region.pc, w.SlotAddr(region.pc), region.code, region.size, true,
                                      &w == p.on.get() ? &scan : nullptr);
      // The 12 bytes put there are still there.
      uint8_t now[12];
      memcpy(now, site, 12);
      if (variant == 0) {
        for (uint8_t b : now) CHECK_EQ(b, 0x90);
      }
      if (variant == 2) CHECK_EQ(now[11], 0x20);
      if (variant >= 3) {
        uint64_t imm = 0;
        CHECK(modavd_chain::DecodeExit(now, region.sites[which], &imm) == modavd_chain::ExitForm::kOriginal);
        CHECK_EQ(imm, w.SlotAddr(exits[which].pc));
      }
      CHECK(!w.core.Lookup(World::Pc(41)).found);
    });
    CHECK_EQ(accepted_off, 2u);
    CHECK_EQ(accepted_on, 2u);
    p.CheckCounters();
    CHECK_EQ(p.on->core.Snapshot().sites, 2u);
  }
}

CHAIN_TEST(a_scan_of_something_else_is_not_used) {
  Pair p;
  CHECK(p.Init(modavd_chain::kModeRewrite, true, false, true));
  const std::vector<ExitSpec> two = {{World::Pc(20), false}, {World::Pc(21), false}};
  const std::vector<ExitSpec> three = {{World::Pc(30), true}, {World::Pc(31), false}, {World::Pc(32), false}};
  // Another region's scan.
  p.Both([&](World& w) {
    w.BeginTranslation(World::Pc(1));
    Region& x = w.Emit(World::Pc(1), two);
    const uint64_t x_code = x.code;
    const uint32_t x_size = x.size;
    w.BeginTranslation(World::Pc(2));
    Region& y = w.Emit(World::Pc(2), three);
    PublishScan scan;
    w.core.ScanForPublish(x_code, x_size, &scan);
    const uint32_t accepted =
        w.core.BeforePublish(y.pc, w.SlotAddr(y.pc), y.code, y.size, true, &scan);
    CHECK_EQ(accepted, 3u);
  });
  p.CheckCounters();
  CHECK_EQ(p.on->core.Snapshot().sites, 3u);
  // Another region's scan, of a region laid out exactly like this one (same length,
  // exits at the same offsets, other targets): nothing but the address tells them
  // apart.
  const std::vector<ExitSpec> other = {{World::Pc(60), true}, {World::Pc(61), false}, {World::Pc(62), false}};
  p.Both([&](World& w) {
    w.BeginTranslation(World::Pc(3));
    Region& x = w.Emit(World::Pc(3), other);
    const uint64_t x_code = x.code;
    const uint32_t x_size = x.size;
    w.BeginTranslation(World::Pc(4));
    Region& y = w.Emit(World::Pc(4), three);
    CHECK_EQ(x_size, y.size);
    PublishScan scan;
    w.core.ScanForPublish(x_code, x_size, &scan);
    CHECK_EQ(w.core.BeforePublish(y.pc, w.SlotAddr(y.pc), y.code, y.size, true, &scan), 3u);
    // The exits recorded are this region's: its targets have them, the other's none.
    CHECK_EQ(w.core.Lookup(World::Pc(30)).sites, 2u);
    CHECK_EQ(w.core.Lookup(World::Pc(31)).sites, 2u);
    CHECK(!w.core.Lookup(World::Pc(60)).found);
    CHECK(!w.core.Lookup(World::Pc(61)).found);
  });
  p.CheckCounters();
  CHECK_EQ(p.on->core.Snapshot().sites, 6u);
  // The same region, but only its first part was scanned.
  p.Both([&](World& w) {
    w.BeginTranslation(World::Pc(5));
    Region& z = w.Emit(World::Pc(5), three);
    PublishScan scan;
    w.core.ScanForPublish(z.code, z.size / 2, &scan);
    const uint32_t accepted =
        w.core.BeforePublish(z.pc, w.SlotAddr(z.pc), z.code, z.size, true, &scan);
    CHECK_EQ(accepted, 3u);
  });
  p.CheckCounters();
  CHECK_EQ(p.on->core.Snapshot().sites, 9u);
  // Nothing was scanned (chaining off for good): an empty scan is no scan.
  PublishScan none;
  p.on->core.DisableAll(modavd_chain::kDisabledExternal);
  p.on->core.ScanForPublish(p.on->regions[0].code, p.on->regions[0].size, &none);
  CHECK_EQ(none.batches, 0u);
  CHECK_EQ(none.n, 0u);
}

CHAIN_TEST(a_light_region_takes_the_lock_only_over_heavy_code) {
  World w;
  CHECK(w.Init(modavd_chain::kModeLink));
  // A pc nothing is known about.
  w.Publish(World::Pc(1), {}, true, 16, 0, /*heavy=*/false);
  CHECK(!w.last_locked);
  CHECK_EQ(w.publish_locks, 0u);
  // A pc that is only the target of an exit: it has a record, but no heavy code.
  w.Publish(World::Pc(2), {{World::Pc(3), false}});
  CHECK(w.last_locked);
  CHECK_EQ(w.publish_locks, 1u);
  CHECK(w.core.Lookup(World::Pc(3)).found);
  CHECK(!w.core.PublishNeedsLock(World::Pc(3)));
  w.Publish(World::Pc(3), {}, true, 16, 0, false);
  CHECK(!w.last_locked);
  CHECK_EQ(w.publish_locks, 1u);
  // A pc with heavy code: the question says yes for as long as the record holds it.
  CHECK(w.core.PublishNeedsLock(World::Pc(2)));
  // An invalidation takes it; between its halves another thread translates the pc
  // again, in the light tier. That is the tripwire's business: under the lock.
  const int ticket = w.InvBefore(World::Pc(2), World::Pc(2) + 4);
  w.OrigInvalidate(World::Pc(2), World::Pc(2) + 4);
  CHECK(w.core.PublishNeedsLock(World::Pc(2)));
  w.Publish(World::Pc(2), {}, true, 16, 0, false);
  CHECK(w.last_locked);
  CHECK_EQ(w.publish_locks, 2u);
  CHECK_EQ(w.core.counters().tripwire_benign, 1u);
  CHECK_EQ(w.core.counters().tripwire, 0u);
  CHECK(!w.core.PublishNeedsLock(World::Pc(2)));
  w.InvAfter(World::Pc(2), World::Pc(2) + 4, ticket);
  CHECK(!w.core.disabled());
  // Heavy again, then taken by a whole invalidation: the record is cleared by its
  // second half, and the next light translation has nothing to ask the lock for.
  w.Invalidate(World::Pc(2), World::Pc(2) + 4);
  w.Publish(World::Pc(2), {});
  CHECK(w.core.PublishNeedsLock(World::Pc(2)));
  w.Invalidate(World::Pc(2), World::Pc(2) + 4);
  CHECK(!w.core.PublishNeedsLock(World::Pc(2)));
  const uint64_t locks = w.publish_locks;
  w.Publish(World::Pc(2), {}, true, 16, 0, false);
  CHECK(!w.last_locked);
  CHECK_EQ(w.publish_locks, locks);
  // Heavy code and no invalidation: the light publication must reach the tripwire.
  w.Invalidate(World::Pc(2), World::Pc(2) + 4);
  w.Publish(World::Pc(2), {});
  w.Publish(World::Pc(2), {}, true, 16, 0, false);
  CHECK(w.last_locked);
  CHECK_EQ(w.core.counters().tripwire, 1u);
  CHECK_EQ(w.core.disable_reason(), modavd_chain::kDisabledTripwire);
  // Off for good: BeforePublish() has nothing to do for anybody, no lock.
  CHECK(!w.core.PublishNeedsLock(World::Pc(2)));
  const uint64_t after = w.publish_locks;
  w.Publish(World::Pc(50), {}, true, 16, 0, false);
  CHECK(!w.last_locked);
  CHECK_EQ(w.publish_locks, after);
}

CHAIN_TEST(a_fork_child_and_a_pending_disable_take_the_lock) {
  {
    // A copy of the process that has not taken the state over: only taking the
    // lock makes it do so, so the first publication of any kind must take it.
    World w;
    CHECK(w.Init(modavd_chain::kModeLink));
    w.own_process = false;
    w.Publish(World::Pc(1), {}, true, 16, 0, false);
    CHECK(w.last_locked);
    CHECK_EQ(w.publish_locks, 1u);
    w.own_process = true;
    w.Publish(World::Pc(2), {}, true, 16, 0, false);
    CHECK(!w.last_locked);
  }
  {
    // A hook that may not take the lock asked for a disable: the next publication
    // carries it out, whatever kind it is.
    World w;
    CHECK(w.Init(modavd_chain::kModeLink));
    w.Publish(World::Pc(1), {{World::Pc(2), false}});
    w.Publish(World::Pc(2), {});
    CHECK(w.last_locked && !w.last_disabled);
    CHECK_EQ(w.CountVia(World::Via::kDirect), 1u);
    w.pending_disable = modavd_chain::kDisabledTripwire;
    w.Publish(World::Pc(3), {}, true, 16, 0, false);
    CHECK(w.last_locked);
    CHECK_EQ(w.pending_disable, 0);
    CHECK(w.last_disabled);  // what the runtime decides "compare the emit count" by
    CHECK_EQ(w.core.disable_reason(), modavd_chain::kDisabledTripwire);
    CHECK_EQ(w.CountVia(World::Via::kDirect), 0u);
  }
  {
    // modavd.chain.fastpub=0: everything the old way.
    World w;
    w.core_fast_publish = false;
    CHECK(w.Init(modavd_chain::kModeLink));
    CHECK(w.core.PublishNeedsLock(World::Pc(1)));
    w.Publish(World::Pc(1), {}, true, 16, 0, false);
    CHECK(w.last_locked);
    PublishScan scan;
    Region& region = w.Emit(World::Pc(2), {{World::Pc(3), false}});
    w.core.ScanForPublish(region.code, region.size, &scan);
    CHECK_EQ(scan.batches, 0u);
  }
}

// The max_guest_size_ the invalidation hooks widen by is noted by a publication
// whichever way it goes.
CHAIN_TEST(the_widening_is_noted_with_and_without_the_lock) {
  Pair p;
  CHECK(p.Init(modavd_chain::kModeLink, true, false, true));
  p.Both([&](World& w) {
    w.Publish(World::Pc(1), {}, true, 16, 0, false);
    w.SetMaxGuestSize(4000);
    w.Publish(World::Pc(600), {}, true, 16, 0, false);
  });
  CHECK(!p.on->last_locked);
  CHECK_EQ(p.on->core.Snapshot().max_guest_seen, 4000u);
  p.CheckCounters();
}

// The question is asked while other threads change the table under the lock. It
// must never say "no" about a pc whose heavy code was recorded before it was
// asked, and never say "yes" about a pc that never had any.
CHAIN_TEST(the_question_is_answered_while_another_thread_fills_the_table) {
  auto w = std::make_unique<World>();
  w->num_pcs = 1u << 14;
  CHECK(w->Init(modavd_chain::kModeLink, 1u << 15, 1u << 16, /*self_check=*/false));
  constexpr size_t kHeavy = 6000;
  std::vector<std::atomic<int>> published(kHeavy);
  for (auto& f : published) f.store(0);
  std::atomic<bool> stop{false};
  std::atomic<uint64_t> wrong_no{0}, wrong_yes{0}, asked{0};
  std::thread reader([&] {
    Rng rng(99);
    while (!stop.load(std::memory_order_acquire)) {
      const size_t i = rng.Below(kHeavy);
      const bool before = published[i].load(std::memory_order_acquire) != 0;
      const bool yes = w->core.PublishNeedsLock(World::Pc(2 * i));
      if (before && !yes) wrong_no.fetch_add(1);
      // Odd pcs are only ever exit targets: records without heavy code.
      if (w->core.PublishNeedsLock(World::Pc(2 * rng.Below(kHeavy) + 1))) wrong_yes.fetch_add(1);
      asked.fetch_add(1, std::memory_order_relaxed);
    }
  });
  Rng rng(7);
  for (size_t i = 0; i < kHeavy; ++i) {
    w->Publish(World::Pc(2 * i), {{World::Pc(2 * rng.Below(kHeavy) + 1), false},
                                  {World::Pc(2 * rng.Below(kHeavy) + 1), true}});
    published[i].store(1, std::memory_order_release);
    if (i % 512 == 0) std::this_thread::yield();
  }
  // Let the reader see the finished table too.
  const uint64_t seen = asked.load();
  while (asked.load() < seen + 20000) std::this_thread::yield();
  stop.store(true, std::memory_order_release);
  reader.join();
  CHECK_EQ(wrong_no.load(), 0u);
  CHECK_EQ(wrong_yes.load(), 0u);
  CHECK(asked.load() > 20000);
  for (size_t i = 0; i < kHeavy; ++i) CHECK(w->core.PublishNeedsLock(World::Pc(2 * i)));
}

// Another thread's steps inside AfterPublish() (review-startup-cost.md P2-1, P3-1).
// Thread A has published heavy code for p and, holding the lock, has seen p's slot
// hold it. Before A gives p's record that code (point 0) or right after (point 1),
// the slot leaves it — through an invalidation whose first half ran before A's
// locked section ("hooked"), or behind the hooks' back ("rogue") — and thread B
// translates p again in the light tier. B goes ahead at once only if it may skip
// the lock; otherwise it waits for A, i.e. runs after AfterPublish() returns.
// Whichever way B went, nothing may jump straight to A's code once the slot has
// left it, and both worlds must count the same: a rogue change is a tripwire.
CHAIN_TEST(a_slot_that_changes_inside_after_publish_is_not_linked) {
  for (int mode : {modavd_chain::kModeObserve, modavd_chain::kModeRewrite, modavd_chain::kModeLink}) {
    for (int point : {0, 1}) {
      for (bool rogue : {false, true}) {
        Pair p;
        CHECK(p.Init(mode, true, false, true));
        const uint64_t P = World::Pc(5), Q = World::Pc(6);
        bool went_ahead[2] = {false, false};  // B published inside A's AfterPublish (off, on)
        int ticket[2] = {Chainer::kFastRefused, Chainer::kFastRefused};
        p.Both([&](World& w) {
          const int k = &w == p.on.get() ? 1 : 0;
          w.Publish(Q, {{P, false}});  // Q's exit goes to P
          w.BeginTranslation(P);
          Region& a = w.Emit(P, {});
          w.HookBefore(a);
          w.OrigSetTranslated(a);
          if (!rogue) ticket[k] = w.InvBefore(P, P + 4);
          Region* b = nullptr;
          w.in_after_publish_point = point;
          w.in_after_publish = [&] {
            if (!rogue) w.OrigInvalidate(P, P + 4);
            w.BeginTranslation(P);
            b = &w.Emit(P, {}, true, 16, 0, /*heavy=*/false);
            if (!w.core.PublishNeedsLock(P)) {
              w.HookBefore(*b);
              CHECK(!w.last_locked);
              w.OrigSetTranslated(*b);
              w.HookAfter(*b);
              went_ahead[k] = true;
            }
          };
          w.HookAfter(a);
          CHECK(!w.in_after_publish);  // the steps ran
          CHECK_EQ(w.CountStaleDirect(), 0u);
          if (b != nullptr && !went_ahead[k]) {
            w.HookBefore(*b);
            w.OrigSetTranslated(*b);
            w.HookAfter(*b);
          }
          CHECK_EQ(w.CountStaleDirect(), 0u);
        });
        p.CheckEverything();
        if (!rogue) {
          p.off->InvAfter(P, P + 4, ticket[0]);
          p.on->InvAfter(P, P + 4, ticket[1]);
          p.CheckEverything();
        }
        // Only the world that may skip the lock went ahead, and only while A's
        // record did not have the code yet.
        CHECK(!went_ahead[0]);
        CHECK_EQ(went_ahead[1], point == 0);
        p.Both([&](World& w) {
          const Counters c = w.core.Snapshot();
          CHECK_EQ(c.heavy_published, 1u);  // Q's
          CHECK_EQ(c.heavy_lost, 1u);       // P's: the slot did not keep it
          CHECK_EQ(c.tripwire, rogue ? 1u : 0u);
          CHECK_EQ(c.tripwire_benign, 0u);
          CHECK_EQ(c.inv_late, 0u);
          CHECK_EQ(c.inv_heavy_hit, 0u);
          CHECK_EQ(w.core.disable_reason(), rogue && mode == modavd_chain::kModeLink
                                                ? modavd_chain::kDisabledTripwire
                                                : modavd_chain::kNotDisabled);
          CHECK_EQ(w.core.Lookup(P).host, 0u);
          CHECK(!w.core.PublishNeedsLock(P) || &w == p.off.get());
          CHECK_EQ(w.CountStaleDirect(), 0u);
          if (!w.core.disabled()) w.CheckExitsAgreeWithSlots();
        });
      }
    }
  }
}

// The same race on two real threads, many times over, with nothing in between to
// order the two sides but the two fences (AfterPublish(): store host, fence, look
// at the slot; PublishNeedsLock(): fence after the slot store, read host). The
// outcome that must never happen: B was told "no lock" and A kept the code anyway.
// Without either fence x86 can produce it (store buffering); the one-thread model
// above cannot show that.
CHAIN_TEST(the_two_fences_keep_after_publish_and_a_lock_free_reader_apart) {
  auto w = std::make_unique<World>();
  CHECK(w->Init(modavd_chain::kModeObserve, 1u << 10, 1u << 12, /*self_check=*/false));
  const uint64_t P = World::Pc(9);
  const uint64_t code = w->window_begin() + 64;  // any value: observe mode links nothing
  // P's record, as A's BeforePublish() would have made it.
  w->BeginTranslation(P);
  Region& r = w->Emit(P, {});
  w->HookBefore(r);
  CHECK(w->core.Lookup(P).found);
  uint64_t* slot = w->Slot(P);
  const uint64_t translating = w->Translating();
  constexpr int kRounds = 1000000;
  std::atomic<int> go{-1}, done{-1};
  std::atomic<unsigned> b_delay{0};
  std::atomic<int> b_needs_lock{0};
  std::thread b([&] {
    for (int i = 0; i < kRounds; ++i) {
      while (go.load(std::memory_order_acquire) != i) {
      }
      for (unsigned k = b_delay.load(std::memory_order_relaxed); k != 0; --k) __asm__ volatile("");
      __atomic_store_n(slot, translating, __ATOMIC_RELAXED);  // LockForTranslation
      b_needs_lock.store(w->core.PublishNeedsLock(P) ? 1 : 0, std::memory_order_relaxed);
      done.store(i, std::memory_order_release);
    }
  });
  Rng rng(0x5b5b);
  uint64_t bad = 0, a_kept = 0, b_saw = 0;
  for (int i = 0; i < kRounds; ++i) {
    __atomic_store_n(slot, code, __ATOMIC_RELAXED);  // A's region is published
    const unsigned a_delay = static_cast<unsigned>(rng.Below(512));
    b_delay.store(static_cast<unsigned>(rng.Below(512)), std::memory_order_relaxed);
    go.store(i, std::memory_order_release);
    for (unsigned k = a_delay; k != 0; --k) __asm__ volatile("");
    w->core.AfterPublish(P, w->SlotAddr(P), code, true, 16);
    while (done.load(std::memory_order_acquire) != i) {
    }
    const bool kept = w->core.Lookup(P).host != 0;
    const bool b_locks = b_needs_lock.load(std::memory_order_relaxed) != 0;
    if (kept && !b_locks) ++bad;
    a_kept += kept ? 1 : 0;
    b_saw += b_locks ? 1 : 0;
    // Back to "no heavy code": an invalidation's second half finds the slot moved on.
    if (kept) {
      w->core.BeforeInvalidate(P, P + 4, 16);
      w->core.AfterInvalidate(P, P + 4, 16);
    }
    CHECK_EQ(w->core.Lookup(P).host, 0u);
  }
  b.join();
  printf("    rounds=%d a_kept=%llu b_took_the_lock=%llu both_missed=%llu\n", kRounds,
         static_cast<unsigned long long>(a_kept), static_cast<unsigned long long>(b_saw),
         static_cast<unsigned long long>(bad));
  CHECK_EQ(bad, 0u);
  // The two really raced: each side won some of the time.
  CHECK(a_kept > 0);
  CHECK(a_kept < static_cast<uint64_t>(kRounds));
}

namespace {

struct HostOs {
  static int Tid() { return 1; }
  static int64_t NowNs() { return 0; }
  static void Yield() {}
  static void FutexWait(int*, int) {}
  static void FutexWake(int*) {}
};

// The hook's environment with the real chain lock, uncontended. The two
// rt_sigprocmask calls every locked section makes on the device are NOT in here.
struct TimingEnv {
  modavd_chain::ChainLock<HostOs>* lock;
  uint64_t max_guest_size = 64;
  uint64_t locks = 0;
  bool OwnProcess() { return lock->OwnProcess(); }
  uint64_t MaxGuestSize() { return max_guest_size; }
  bool DisablePending() { return false; }
  int TakePendingDisable() { return 0; }
  template <class F>
  void Locked(F f) {
    ++locks;
    lock->Lock([] {});
    f();
    lock->Unlock();
  }
};

double Since(std::chrono::steady_clock::time_point t0) {
  return std::chrono::duration<double, std::nano>(std::chrono::steady_clock::now() - t0).count();
}

// One light publication's first half, per call, with `targets` records in the table.
double LightNs(bool fast_publish, uint64_t* locks) {
  auto w = std::make_unique<World>();
  w->num_pcs = 1u << 14;
  w->core_fast_publish = fast_publish;
  CHECK(w->Init(modavd_chain::kModeLink, 1u << 15, 1u << 16, false));
  Rng rng(3);
  for (size_t i = 0; i < 3000; ++i) {
    w->Publish(World::Pc(2 * i), {{World::Pc(2 * rng.Below(3000) + 1), false}});
  }
  modavd_chain::ChainLock<HostOs> lock;
  lock.Reset(nullptr);
  TimingEnv env{&lock};
  const uint64_t count = 4000000;
  double best = 1e30;
  for (int rep = 0; rep < 3; ++rep) {
    const auto t0 = std::chrono::steady_clock::now();
    for (uint64_t i = 0; i < count; ++i) {
      // Fresh pcs, as during a start-up: nothing is recorded for them.
      const uint64_t pc = World::Pc(6001 + (i & 8191));
      modavd_chain::PublishBefore(&w->core, &env, pc, w->SlotAddr(pc), 0, 600, false);
    }
    best = std::min(best, Since(t0) / static_cast<double>(count));
  }
  *locks = env.locks;
  return best;
}

}  // namespace

CHAIN_TEST(cost_of_one_publication_on_this_host) {
  uint64_t locks_off = 0, locks_on = 0;
  const double light_off = LightNs(false, &locks_off);
  const double light_on = LightNs(true, &locks_on);
  CHECK(locks_off > 0);
  CHECK_EQ(locks_on, 0u);
  printf("TIMING light_locked_ns=%.1f light_skipped_ns=%.1f (device: add two rt_sigprocmask to the locked one)\n",
         light_off, light_on);

  const Dump& d = Dump::Get("pA");
  if (!d.loaded) {
    printf("    heavy regions not timed: %s\n", d.why.c_str());
    return;
  }
  ScanParams params;
  params.text_begin = d.text_begin;
  params.text_end = d.text_end;
  params.expected_slot = &Dump::Oracle;
  params.ctx = const_cast<Dump*>(&d);
  size_t bytes = 0;
  for (const chain_test::DumpRegion& r : d.regions) bytes += r.bytes.size();
  // The two scanners alone, over every dumped region.
  double walk_ns = 1e30, skip_ns = 1e30;
  uint64_t exits = 0;
  for (int rep = 0; rep < 3; ++rep) {
    ScanStats sa, sb;
    auto t0 = std::chrono::steady_clock::now();
    for (const chain_test::DumpRegion& r : d.regions) {
      ByteWalk(r.bytes.data(), r.bytes.size(), params, nullptr, 0, &sa, nullptr);
    }
    walk_ns = std::min(walk_ns, Since(t0) / static_cast<double>(d.regions.size()));
    t0 = std::chrono::steady_clock::now();
    for (const chain_test::DumpRegion& r : d.regions) {
      modavd_chain::ScanExits(r.bytes.data(), r.bytes.size(), params, nullptr, 0, &sb);
    }
    skip_ns = std::min(skip_ns, Since(t0) / static_cast<double>(d.regions.size()));
    CHECK(SameStats(sa, sb));
    exits = sb.accepted;
  }
  // BeforePublish() for every dumped region, rewriting its exits: all under the
  // lock, and with the scan made ahead of it. Each world is used once (the exits
  // are rewritten).
  double inlock_all = 0, ahead = 0, inlock_rest = 0;
  {
    auto w = std::make_unique<DumpWorld>();
    CHECK(w->Init(d, modavd_chain::kModeRewrite));
    const auto t0 = std::chrono::steady_clock::now();
    for (const DumpWorld::Placed& p : w->placed) {
      w->SetSlot(p.src->guest_pc, DumpWorld::kTranslating);
      w->core.BeforePublish(p.src->guest_pc, w->SlotAddr(p.src->guest_pc), p.code,
                            static_cast<uint32_t>(p.image.size()), true);
    }
    inlock_all = Since(t0) / static_cast<double>(w->placed.size());
  }
  {
    auto w = std::make_unique<DumpWorld>();
    CHECK(w->Init(d, modavd_chain::kModeRewrite));
    std::vector<PublishScan> scans(64);
    double t_ahead = 0, t_lock = 0;
    for (size_t i = 0; i < w->placed.size(); i += scans.size()) {
      const size_t n = std::min(scans.size(), w->placed.size() - i);
      auto t0 = std::chrono::steady_clock::now();
      for (size_t k = 0; k < n; ++k) {
        const DumpWorld::Placed& p = w->placed[i + k];
        w->core.ScanForPublish(p.code, static_cast<uint32_t>(p.image.size()), &scans[k]);
      }
      t_ahead += Since(t0);
      t0 = std::chrono::steady_clock::now();
      for (size_t k = 0; k < n; ++k) {
        const DumpWorld::Placed& p = w->placed[i + k];
        w->SetSlot(p.src->guest_pc, DumpWorld::kTranslating);
        w->core.BeforePublish(p.src->guest_pc, w->SlotAddr(p.src->guest_pc), p.code,
                              static_cast<uint32_t>(p.image.size()), true, &scans[k]);
      }
      t_lock += Since(t0);
    }
    ahead = t_ahead / static_cast<double>(w->placed.size());
    inlock_rest = t_lock / static_cast<double>(w->placed.size());
    CHECK_EQ(w->core.counters().sites, w->total_sites);
  }
  printf("TIMING heavy regions=%zu bytes_per_region=%.0f exits_per_region=%.2f byte_walk_ns=%.0f "
         "skipping_scan_ns=%.0f\n",
         d.regions.size(), static_cast<double>(bytes) / static_cast<double>(d.regions.size()),
         static_cast<double>(exits) / static_cast<double>(d.regions.size()), walk_ns, skip_ns);
  printf("TIMING heavy under_lock_all_ns=%.0f | ahead_of_lock_ns=%.0f under_lock_ns=%.0f\n", inlock_all,
         ahead, inlock_rest);
}

int main() { return chain_test::RunAll("publish_test"); }
