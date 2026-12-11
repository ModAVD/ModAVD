/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Host tests for the property rules and the stage a process really runs at
// (chain_config.h): review-conc C8 (an out-of-range stage), review-abi P1-1 (no
// fork mark, no tables), and the fallbacks of the enable path (review-conc C4.1).
#include "../../chain/chain_config.h"
#include "chain_test.h"

using namespace modavd_chain;

CHAIN_TEST(stage_property_out_of_range_means_stage_zero) {
  bool bad = false;
  CHECK_EQ(StageFromProperty(nullptr, &bad), 0);
  CHECK(!bad);
  CHECK_EQ(StageFromProperty("", &bad), 0);
  CHECK(!bad);
  for (int s = 0; s <= kMaxStage; ++s) {
    const char v[2] = {static_cast<char>('0' + s), '\0'};
    CHECK_EQ(StageFromProperty(v, &bad), s);
    CHECK(!bad);
  }
  for (const char* v : {"4", "10", "33", "-1", "3 ", " 3", "3x", "x", "999999999", "+3"}) {
    CHECK_EQ(StageFromProperty(v, &bad), 0);
    CHECK(bad);
  }
}

CHAIN_TEST(sizes_default_when_unparsable_and_clamp_when_out_of_range) {
  CHECK_EQ(IntFromProperty(nullptr, 1024, 32, 2040), 1024);
  CHECK_EQ(IntFromProperty("", 1024, 32, 2040), 1024);
  CHECK_EQ(IntFromProperty("abc", 1024, 32, 2040), 1024);
  CHECK_EQ(IntFromProperty("12k", 1024, 32, 2040), 1024);
  CHECK_EQ(IntFromProperty("8", 1024, 32, 2040), 32);
  CHECK_EQ(IntFromProperty("4096", 1024, 32, 2040), 2040);
  CHECK_EQ(IntFromProperty("512", 1024, 32, 2040), 512);
  CHECK_EQ(IntFromProperty("0", 0, 0, 3600), 0);
  CHECK(IsOne("1"));
  CHECK(!IsOne("10"));
  CHECK(!IsOne("true"));
  CHECK(!IsOne(""));
  CHECK(!IsOne(nullptr));
}

CHAIN_TEST(package_list_matches_whole_entries_only) {
  CHECK(OnList("com.a,com.b", "com.a"));
  CHECK(OnList("com.a,com.b", "com.b"));
  CHECK(!OnList("com.a,com.b", "com"));
  CHECK(!OnList("com.ab", "com.a"));
  CHECK(!OnList("com.a", "com.ab"));
  CHECK(!OnList("", "com.a"));
  CHECK(!OnList("com.a", ""));
  CHECK(OnList(",com.a,", "com.a"));
  CHECK(!OnList(nullptr, "com.a"));
}

CHAIN_TEST(stage_decision_follows_what_could_be_set_up) {
  StageInputs all;
  all.window = all.stubs = all.tables = all.fork_mark = all.entry_values = all.sync_core = true;
  for (int s = 0; s <= kMaxStage; ++s) {
    StageInputs in = all;
    in.requested = s;
    const StageDecision d = DecideStage(in);
    CHECK_EQ(d.stage, s);
    CHECK(d.tables);
    CHECK_EQ(d.downgrades, 0);
  }
  StageInputs in = all;
  in.requested = 3;
  in.window = false;
  StageDecision d = DecideStage(in);
  CHECK_EQ(d.stage, 0);
  CHECK(d.tables);
  CHECK((d.downgrades & kDownNoWindow) != 0);

  in = all;
  in.requested = 3;
  in.stubs = false;
  d = DecideStage(in);
  CHECK_EQ(d.stage, 1);
  CHECK((d.downgrades & kDownStubsNotExec) != 0);

  in = all;
  in.requested = 3;
  in.tables = false;
  d = DecideStage(in);
  CHECK_EQ(d.stage, 1);
  CHECK(!d.tables);
  CHECK_EQ(d.downgrades, kDownNoTables);
}

CHAIN_TEST(without_a_fork_mark_no_tables_and_at_most_stage_one) {
  // review-abi P1-1: no MADV_WIPEONFORK -> the lock cannot be made fork-safe, so
  // nothing that uses it runs; the window (stage 1) needs no lock and stays.
  for (int s = 0; s <= kMaxStage; ++s) {
    StageInputs in;
    in.requested = s;
    in.window = in.stubs = true;
    in.tables = false;  // the runtime does not even map the arena then
    in.fork_mark = false;
    const StageDecision d = DecideStage(in);
    CHECK(!d.tables);
    CHECK_EQ(d.stage, s < 1 ? s : 1);
    CHECK_EQ(d.downgrades, kDownNoForkMark);
  }
  StageInputs in;
  in.requested = 3;
  in.window = in.stubs = in.tables = true;
  in.fork_mark = false;
  const StageDecision d = DecideStage(in);
  CHECK(!d.tables);
  CHECK_EQ(d.stage, 1);
}

CHAIN_TEST(without_the_translators_slot_values_nothing_is_rewritten) {
  // review-conc C3: the rewrite needs to know what "not enterable yet" looks like.
  StageInputs in;
  in.window = in.stubs = in.tables = in.fork_mark = true;
  in.entry_values = false;
  for (int s = 0; s <= kMaxStage; ++s) {
    in.requested = s;
    const StageDecision d = DecideStage(in);
    CHECK_EQ(d.stage, s < 2 ? s : 1);
    CHECK(d.tables);
    CHECK_EQ(d.downgrades, s < 2 ? 0u : static_cast<unsigned>(kDownNoEntryValues));
  }
}

CHAIN_TEST(linking_needs_membarrier_sync_core_unless_the_cpu_is_amd) {
  // review-abi P2-2 / premises.md 3: AMD documents unsynchronised aligned stores to
  // code; Intel does not, so there stage 3 needs SYNC_CORE after moves off heavy code.
  StageInputs in;
  in.window = in.stubs = in.tables = in.fork_mark = in.entry_values = true;
  in.requested = 3;
  in.sync_core = false;
  in.vendor_amd = false;
  StageDecision d = DecideStage(in);
  CHECK_EQ(d.stage, 2);
  CHECK_EQ(d.downgrades, kDownNoSyncCore);
  in.vendor_amd = true;
  d = DecideStage(in);
  CHECK_EQ(d.stage, 3);
  CHECK_EQ(d.downgrades, 0);
  in.vendor_amd = false;
  in.sync_core = true;
  CHECK_EQ(DecideStage(in).stage, 3);
  in.requested = 2;
  in.sync_core = false;
  CHECK_EQ(DecideStage(in).stage, 2);  // stage 2 writes no live code
  CHECK_EQ(DecideStage(in).downgrades, 0);
}

CHAIN_TEST(an_impossible_request_runs_at_stage_zero) {
  StageInputs in;
  in.window = in.stubs = in.tables = in.fork_mark = true;
  in.requested = 7;
  CHECK_EQ(DecideStage(in).stage, 0);
  in.requested = -2;
  CHECK_EQ(DecideStage(in).stage, 0);
}

CHAIN_TEST(the_fast_invalidation_switch_is_on_unless_the_property_says_zero) {
  CHECK(IsNotZero(nullptr));  // unset
  CHECK(IsNotZero(""));
  CHECK(IsNotZero("1"));
  CHECK(IsNotZero("00"));
  CHECK(IsNotZero("off"));
  CHECK(!IsNotZero("0"));
}

CHAIN_TEST(summary_lines_come_early_and_thin_out_to_the_configured_gap) {
  // stats_sec=60: 0.25 s after enable, then 0.25, 0.5, 1, 2, ... 32, 60, 60 s apart.
  int64_t gap = 0, at = NextStatsGapMs(0, 250, 60000);
  CHECK_EQ(at, 250);
  const int64_t want[] = {250, 500, 1000, 2000, 4000, 8000, 16000, 32000, 60000, 60000, 60000};
  for (int64_t w : want) {
    gap = NextStatsGapMs(gap, 250, 60000);
    CHECK_EQ(gap, w);
  }
  // stats_sec=1 and a first gap that is already longer than the full one.
  CHECK_EQ(NextStatsGapMs(0, 250, 1000), 250);
  CHECK_EQ(NextStatsGapMs(250, 250, 1000), 500);
  CHECK_EQ(NextStatsGapMs(500, 250, 1000), 1000);
  CHECK_EQ(NextStatsGapMs(1000, 250, 1000), 1000);
  CHECK_EQ(NextStatsGapMs(0, 250, 100), 100);
  // Stats off (or a nonsense value): no gap at all.
  CHECK_EQ(NextStatsGapMs(0, 250, 0), 0);
  CHECK_EQ(NextStatsGapMs(500, 250, 0), 0);
  CHECK_EQ(NextStatsGapMs(0, 250, -1), 0);
  CHECK_EQ(NextStatsGapMs(500, 250, -60000), 0);
}

CHAIN_TEST(window_plan_follows_the_property_stage_and_verify_mode) {
  constexpr uint32_t kTargets = 1u << 19;  // chain_runtime.cc's kMaxTargets
  // Out of range is clamped, as IntFromProperty does before it gets here.
  CHECK_EQ(PlanWindow(1, 1, false, kTargets).total_bytes, uint64_t{kMinWindowMb} << 20);
  CHECK_EQ(PlanWindow(99999, 1, false, kTargets).total_bytes, uint64_t{kMaxWindowMb} << 20);
  for (int mb : {kMinWindowMb, 33, 100, 777, kDefaultWindowMb, 2039, kMaxWindowMb}) {
    for (int stage = 0; stage <= kMaxStage; ++stage) {
      for (bool verify : {false, true}) {
        const WindowPlan p = PlanWindow(mb, stage, verify, kTargets);
        CHECK_EQ(p.total_bytes, static_cast<uint64_t>(mb) << 20);
        CHECK_EQ(p.stub_bytes, stage >= 2 ? uint64_t{8} << 20 : 0);
        CHECK_EQ(p.pad_bytes, stage >= 3 && verify ? uint64_t{8} << 20 : 0);
        // At least as much room for code as for stubs and pads, also at the minimum.
        CHECK(p.total_bytes - p.stub_bytes - p.pad_bytes >= p.stub_bytes + p.pad_bytes);
        CHECK(p.total_bytes - p.stub_bytes - p.pad_bytes >= uint64_t{16} << 20);
      }
    }
  }
  // A target count that is not a whole number of pages of stubs is rounded up.
  CHECK_EQ(PlanWindow(64, 3, true, 1000).stub_bytes, 16384);
  CHECK_EQ(PlanWindow(64, 3, true, 1000).pad_bytes, 16384);
}

int main() { return chain_test::RunAll("config_test"); }
