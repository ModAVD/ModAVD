/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Host tests, stage 1: the code-pool window's arithmetic, including what happens
// when it runs out, and that stage 1 still writes nothing into generated code.
#include <algorithm>
#include <memory>
#include <thread>

#include "../../chain/chain_config.h"
#include "../../chain/chain_patch.h"
#include "../../chain/chain_window.h"
#include "chain_test.h"
#include "fake_world.h"

using namespace chain_test;
using modavd_chain::kWindowMaxBytes;
using modavd_chain::kWindowPage;
using modavd_chain::Window;

CHAIN_TEST(window_layout_is_validated) {
  Window w;
  const uint64_t base = 0x7e9000000000ull;
  CHECK(!w.valid());
  CHECK_EQ(w.Take(4096, nullptr), 0);
  CHECK(w.Init(base, 1024ull << 20, 8ull << 20));
  CHECK(w.valid());
  CHECK_EQ(w.begin, base);
  CHECK_EQ(w.end, base + (1024ull << 20));
  CHECK_EQ(w.code_end, w.end - (8ull << 20));
  CHECK_EQ(w.capacity(), (1024ull - 8) << 20);
  CHECK_EQ(w.used(), 0);
  // rel32 has to reach from anywhere in the window to anywhere in it.
  CHECK(w.end - w.begin <= 0x7fffffffull);
  // The limit itself: a jump at one end must reach the other end with a signed 32-bit
  // displacement.
  CHECK(kWindowMaxBytes < (uint64_t{1} << 31));
  CHECK(!w.Init(base, uint64_t{1} << 31, kWindowPage));
  CHECK(w.Init(base, kWindowMaxBytes, kWindowPage));
  CHECK(!w.Init(base, kWindowMaxBytes + kWindowPage, kWindowPage));  // too long for rel32
  CHECK(!w.valid());
  CHECK(!w.Init(base + 1, 64ull << 20, 0));           // base not page aligned
  CHECK(!w.Init(base, (64ull << 20) + 1, 0));          // size not page aligned
  CHECK(!w.Init(base, 64ull << 20, 100));              // stub area not page aligned
  CHECK(!w.Init(base, 64ull << 20, 64ull << 20));      // nothing left for code
  CHECK(!w.Init(0, 64ull << 20, 0));
  CHECK(!w.Init(~uint64_t{0} - (32ull << 20) + 1, 64ull << 20, 0));  // wraps
  CHECK(w.Init(base, 64ull << 20, 0));                 // stage 1: no stub area
  CHECK_EQ(w.code_end, w.end);
}

CHAIN_TEST(window_hands_out_blocks_in_request_order) {
  Window w;
  const uint64_t base = 0x7e9000000000ull;
  CHECK(w.Init(base, 16ull << 20, 4ull << 20));  // 12 MiB of code
  uint64_t rounded = 0;
  // The translator asks for max(code size, 4 MiB), already page-sized or not.
  CHECK_EQ(w.Take(4ull << 20, &rounded), base);
  CHECK_EQ(rounded, 4ull << 20);
  CHECK_EQ(w.Take((4ull << 20) + 1, &rounded), base + (4ull << 20));
  CHECK_EQ(rounded, (4ull << 20) + kWindowPage);
  CHECK_EQ(w.used(), (8ull << 20) + kWindowPage);
  CHECK(w.ContainsCode(base));
  CHECK(w.ContainsCode(w.code_end - 1));
  CHECK(!w.ContainsCode(w.code_end));  // the stub area is not a code block
  CHECK(!w.ContainsCode(base - 1));
  CHECK(!w.ContainsCode(w.end));
}

CHAIN_TEST(window_exhaustion_falls_back_without_losing_what_is_left) {
  Window w;
  const uint64_t base = 0x7e9000000000ull;
  CHECK(w.Init(base, 16ull << 20, 4ull << 20));  // 12 MiB of code
  CHECK(w.Take(4ull << 20, nullptr) != 0);
  CHECK(w.Take(4ull << 20, nullptr) != 0);
  // 4 MiB left. A request that does not fit is refused (the caller then uses the
  // translator's own allocator, and regions in such a block are never rewritten) ...
  CHECK_EQ(w.Take((4ull << 20) + kWindowPage, nullptr), 0);
  CHECK_EQ(w.Take(64ull << 20, nullptr), 0);
  CHECK_EQ(w.used(), 8ull << 20);
  // ... and takes nothing, so one that fits still gets the rest.
  CHECK_EQ(w.Take(4ull << 20, nullptr), base + (8ull << 20));
  CHECK_EQ(w.used(), w.capacity());
  CHECK_EQ(w.Take(kWindowPage, nullptr), 0);
  CHECK_EQ(w.Take(1, nullptr), 0);
  CHECK_EQ(w.Take(0, nullptr), 0);
}

CHAIN_TEST(window_take_is_safe_from_several_threads) {
  Window w;
  const uint64_t base = 0x7e9000000000ull;
  constexpr uint64_t kBlock = 16 * kWindowPage;
  constexpr int kThreads = 4, kPerThread = 500;
  CHECK(w.Init(base, kBlock * kThreads * kPerThread, 0));
  std::vector<std::vector<uint64_t>> got(kThreads);
  std::vector<std::thread> threads;
  for (int t = 0; t < kThreads; ++t) {
    threads.emplace_back([&w, &got, t] {
      for (int i = 0; i < kPerThread; ++i) got[t].push_back(w.Take(kBlock - 1, nullptr));
    });
  }
  for (auto& th : threads) th.join();
  std::vector<uint64_t> all;
  for (auto& g : got) all.insert(all.end(), g.begin(), g.end());
  std::sort(all.begin(), all.end());
  CHECK_EQ(all.size(), static_cast<size_t>(kThreads * kPerThread));
  for (size_t i = 0; i < all.size(); ++i) CHECK_EQ(all[i], base + i * kBlock);  // no gap, no overlap
  CHECK_EQ(w.Take(1, nullptr), 0);
}

CHAIN_TEST(stage1_tables_count_regions_outside_the_window_and_write_nothing) {
  auto w = std::make_unique<World>();
  CHECK(w->Init(modavd_chain::kModeObserve));
  const uint64_t A = World::Pc(1), B = World::Pc(2), C = World::Pc(3);
  w->Publish(A, {{B, false}, {C, true}}, /*in_window=*/true);
  w->Publish(B, {{A, false}}, /*in_window=*/false);  // as after the window ran out
  w->Publish(C, {{A, true}}, /*in_window=*/true);
  const auto& c = w->core.counters();
  CHECK_EQ(c.heavy_regions, 3);
  CHECK_EQ(c.heavy_outside, 1);
  CHECK_EQ(c.exits, 4);
  for (const Region& r : w->regions) {
    CHECK(memcmp(reinterpret_cast<const void*>(r.code), r.emitted.data(), r.size) == 0);
  }
  w->CheckExitsAgreeWithSlots();
}

CHAIN_TEST(every_window_size_the_property_allows_keeps_everything_in_reach) {
  // modavd.chain.window_mb can be any whole number of MiB from 32 to 2040. For each
  // one, at every stage and in verify mode: the layout is accepted, and the
  // longest jumps the chainer can ever write still fit a rel32 — from the first
  // byte of code to the last stub and the last rcx pad, and from the last exit and
  // the last pad back to the first byte of code.
  constexpr uint32_t kTargets = 1u << 19;
  const uint64_t base = 0x7e9000000000ull;
  int sizes = 0;
  for (int mb = modavd_chain::kMinWindowMb; mb <= modavd_chain::kMaxWindowMb; ++mb) {
    ++sizes;
    for (int stage = 1; stage <= modavd_chain::kMaxStage; ++stage) {
      for (bool verify : {false, true}) {
        const modavd_chain::WindowPlan p = modavd_chain::PlanWindow(mb, stage, verify, kTargets);
        Window w;
        if (!w.Init(base, p.total_bytes, p.stub_bytes + p.pad_bytes)) {
          CHECK(false);
          continue;
        }
        CHECK_EQ(w.end - w.begin, static_cast<uint64_t>(mb) << 20);
        CHECK_EQ(w.code_end, w.end - p.stub_bytes - p.pad_bytes);
        CHECK(w.capacity() >= uint64_t{16} << 20);
        if (stage < 2) continue;
        const uint64_t first_exit = w.begin;                         // an exit in the first code byte
        const uint64_t last_exit = w.code_end - modavd_chain::kExitLen;
        const uint64_t last_stub = w.code_end + p.stub_bytes - modavd_chain::kStubLen;
        uint8_t exit_bytes[modavd_chain::kExitLen];
        CHECK(modavd_chain::EncodeExit(exit_bytes, first_exit, last_stub));
        CHECK(modavd_chain::EncodeExit(exit_bytes, last_exit, w.code_end));   // to the first stub
        CHECK(modavd_chain::EncodeExit(exit_bytes, last_exit, w.begin));      // linked to the first region
        CHECK(modavd_chain::EncodeExit(exit_bytes, first_exit, last_exit));   // linked to the last one
        if (p.pad_bytes != 0) {
          const uint64_t last_pad = w.end - modavd_chain::kPadLen;
          uint8_t pad_bytes[modavd_chain::kPadLen];
          CHECK(modavd_chain::EncodeExit(exit_bytes, first_exit, last_pad));
          CHECK(modavd_chain::EncodePad(pad_bytes, last_pad, modavd_chain::kRcxPoison, w.begin));
          CHECK(modavd_chain::EncodePad(pad_bytes, w.code_end + p.stub_bytes,
                                        modavd_chain::kRcxPoison, last_exit));
        }
      }
    }
  }
  CHECK_EQ(sizes, 2009);
  // One page more than the limit of the window arithmetic is refused outright.
  Window too_long;
  CHECK(!too_long.Init(base, kWindowMaxBytes + kWindowPage, 8ull << 20));
}

int main() { return RunAll("window_test"); }
