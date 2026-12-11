/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// The replay plan: jobs, module readiness, who got there first, claiming, the job
// sequence against a fake translator (single-threaded and with game threads racing
// real worker threads), and the fork pause.
#include <string.h>

#include <atomic>
#include <chrono>
#include <map>
#include <memory>
#include <mutex>
#include <random>
#include <thread>
#include <vector>

#include "pt_test.h"
#include "pt_plan.h"

using namespace modavd_pt;

namespace {

int64_t Now() {
  return std::chrono::duration_cast<std::chrono::nanoseconds>(
             std::chrono::steady_clock::now().time_since_epoch())
      .count();
}

struct TestEnv {
  int64_t now_override = -1;
  int64_t NowNs() { return now_override >= 0 ? now_override : Now(); }
  void Lock(int* w) {
    int z = 0;
    while (!__atomic_compare_exchange_n(w, &z, 1, false, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) {
      z = 0;
      std::this_thread::yield();
    }
  }
  void Unlock(int* w) { __atomic_store_n(w, 0, __ATOMIC_RELEASE); }
  void Relax() { std::this_thread::yield(); }
  void WaitGen(uint32_t* word, uint32_t seen) {
    for (int i = 0; i < 2000 && __atomic_load_n(word, __ATOMIC_ACQUIRE) == seen; ++i) {
      std::this_thread::yield();
    }
  }
  void SleepPause() { std::this_thread::yield(); }
  void AfterJob(int) {}
};

ModuleId Id(int i, uint64_t lo, uint64_t hi) {
  ModuleId id = {};
  snprintf(id.path, sizeof(id.path), "/data/app/x/lib/arm64/lib%d.so", i);
  id.path_len = static_cast<uint32_t>(strlen(id.path));
  id.build_id_len = 8;
  id.build_id[0] = static_cast<uint8_t>(i + 1);
  id.exec_lo = lo;
  id.exec_hi = hi;
  return id;
}

Module Now(const ModuleId& id, uint64_t bias) {
  Module m = {};
  m.id = id;
  m.load_bias = bias;
  m.n_exec = 1;
  m.exec_begin[0] = bias + id.exec_lo;
  m.exec_end[0] = bias + id.exec_hi;
  return m;
}

// A manifest: module i has `per` entries at exec_lo + 4*k, every `heavy_every`th heavy.
// Sequence numbers interleave the modules so ordering across them matters.
struct ManifestFx {
  Manifest m = {};
  std::vector<Entry> e;
  ManifestFx(int modules, uint32_t per, uint32_t heavy_every) {
    m.n_modules = static_cast<uint32_t>(modules);
    for (int i = 0; i < modules; ++i) {
      m.modules[i] = Id(i, 0x10000, 0x10000 + 4 * per + 0x1000);
      m.module_first[i] = static_cast<uint32_t>(e.size());
      m.module_count[i] = per;
      for (uint32_t k = 0; k < per; ++k) {
        const uint32_t seq = k * static_cast<uint32_t>(modules) + static_cast<uint32_t>(i);
        const bool heavy = heavy_every != 0 && k % heavy_every == 0;
        e.push_back({0x10000 + 4 * k, seq, heavy ? seq + 100000 - k * 3 : kNoSeq, heavy ? kEntryHeavy : 0});
      }
    }
    m.n_entries = static_cast<uint32_t>(e.size());
    m.entries = e.data();
  }
};

struct PlanFx {
  std::unique_ptr<Plan> plan{new Plan()};
  std::vector<Job> jobs;
  std::vector<uint64_t> keys;
  std::vector<uint32_t> vals;
  PlanFx(const Manifest& m, Plan::Options opt = Plan::Options()) {
    jobs.resize(m.n_entries + 1);
    uint32_t n = 1024;
    while (n / 2 < m.n_entries) n <<= 1;
    keys.assign(n, 0);
    vals.assign(n, 0);
    CHECK(plan->Build(m, opt, jobs.data(), static_cast<uint32_t>(jobs.size()), keys.data(), vals.data(), n));
  }
};

uint64_t Bias(int i) { return 0x7000000000ull + (static_cast<uint64_t>(i) << 32); }
constexpr uint64_t kGameSp = 0x10;  // a "stack address" no worker owns

// ---------------------------------------------------------------------------
// A fake translator with the translation-cache states the real one has, as far as
// the replay can see them: per pc absent / translating / light / heavy / no-exec /
// invalidating, AddAndLock (only an absent pc), LockForGearUp (only a light pc),
// SetTranslatedAndUnlock (dropped if the pc was invalidated meanwhile). Every
// publication goes to the plan's hook first, like the real GOT wrapper.
// ---------------------------------------------------------------------------
enum TState { kAbsent, kTranslating, kLight, kHeavy, kNoExecS, kInvalidating };

struct Pub {
  uint64_t pc;
  uint32_t kind;
  bool worker;
};

thread_local bool tl_worker = false;

struct World {
  Plan* plan;
  std::mutex mu;
  std::map<uint64_t, TState> st;
  std::vector<Pub> pubs;
  std::atomic<int> workers_inside{0};
  std::atomic<int> double_lock{0};
  std::vector<std::pair<uint64_t, uint64_t>> exec;  // executable ranges
  std::atomic<bool> unmapped[8] = {};
  int spin_light = 50, spin_heavy = 400;
  std::atomic<uint64_t> sink{0};

  explicit World(Plan* p) : plan(p) {}
  void Spin(int n) {
    uint64_t x = 0;
    for (int i = 0; i < n; ++i) x += static_cast<uint64_t>(i) * 2654435761u;
    sink.fetch_add(x, std::memory_order_relaxed);
  }
  bool Exec(uint64_t pc, uint64_t size) {
    for (size_t i = 0; i < exec.size(); ++i) {
      if (pc >= exec[i].first && pc + size <= exec[i].second) return !unmapped[i].load();
    }
    return false;
  }
  void Publish(uint64_t pc, uint32_t kind) {
    uint64_t here = 0;
    plan->ObservePublish(pc, kind, tl_worker ? reinterpret_cast<uint64_t>(&here) : kGameSp);
    std::lock_guard<std::mutex> g(mu);
    pubs.push_back({pc, kind, tl_worker});
    TState& s = st[pc];
    if (s == kInvalidating) {
      s = kAbsent;  // the translation is thrown away
    } else {
      if (s != kTranslating) double_lock.fetch_add(1);
      s = kind == kKindLight ? kLight : kind == kKindHeavy ? kHeavy : kNoExecS;
    }
  }
  struct Inside {
    World* w;
    explicit Inside(World* x) : w(x) { if (tl_worker) w->workers_inside.fetch_add(1); }
    ~Inside() { if (tl_worker) w->workers_inside.fetch_sub(1); }
  };
  // --- the Tr interface ---
  bool IsExecutable(uint64_t pc, uint64_t size) {
    Inside in(this);
    return Exec(pc, size);
  }
  void FirstGear(uint64_t pc) {
    Inside in(this);
    {
      std::lock_guard<std::mutex> g(mu);
      TState& s = st[pc];
      if (s != kAbsent) return;
      s = kTranslating;
    }
    if (!Exec(pc, 4)) {
      Publish(pc, kKindNoExec);
      return;
    }
    Spin(spin_light);
    Publish(pc, kKindLight);
  }
  void* LockGearUp(uint64_t pc) {
    Inside in(this);
    std::lock_guard<std::mutex> g(mu);
    auto it = st.find(pc);
    if (it == st.end() || it->second != kLight) return nullptr;
    it->second = kTranslating;
    return &it->second;
  }
  void GearUp(uint64_t pc, void*) {
    Inside in(this);
    if (!Exec(pc, 4)) {
      Publish(pc, kKindNoExec);
      return;
    }
    Spin(spin_heavy);
    Publish(pc, kKindHeavy);
  }
  // --- what the game and the system do ---
  void Invalidate(uint64_t lo, uint64_t hi) {
    std::lock_guard<std::mutex> g(mu);
    for (auto it = st.lower_bound(lo); it != st.end() && it->first < hi; ++it) {
      if (it->second == kTranslating) it->second = kInvalidating;
      else if (it->second != kInvalidating) it->second = kAbsent;
    }
  }
  TState Get(uint64_t pc) {
    std::lock_guard<std::mutex> g(mu);
    auto it = st.find(pc);
    return it == st.end() ? kAbsent : it->second;
  }
};

void RunWorkerThread(Plan* p, World* w, int index, std::atomic<int>* ready) {
  tl_worker = true;
  uint64_t here = 0;
  const uint64_t sp = reinterpret_cast<uint64_t>(&here);
  p->SetWorkerStack(index, sp - (256u << 10), sp + 4096);
  ready->fetch_add(1);
  TestEnv env;
  RunWorker(p, &env, w, index);
}

}  // namespace

PT_TEST(build_makes_one_job_per_entry_in_key_order) {
  ManifestFx mf(2, 9, 3);  // module entries 0,3,6 heavy
  PlanFx f(mf.m);
  Plan& p = *f.plan;
  CHECK_EQ(p.n_jobs(), 18u);
  CHECK_EQ(p.counters().jobs_heavy, 6u);
  CHECK_EQ(p.counters().jobs_light, 12u);
  for (int i = 0; i < 2; ++i) {
    const PlanModule& m = p.module(i);
    CHECK_EQ(m.count, 9u);
    CHECK_EQ(p.module_state(i), kModWaiting);
    for (uint32_t k = 1; k < m.count; ++k) CHECK(p.job(m.first + k - 1).key < p.job(m.first + k).key);
  }
  CHECK_EQ(p.job(0).kind, kJobHeavy);
  CHECK_EQ(p.job(1).kind, kJobLight);
  // light=0: only the heavy ones; heavy=0: only the light ones; heavy_at_gearup reorders.
  Plan::Options o;
  o.light = false;
  PlanFx g(mf.m, o);
  CHECK_EQ(g.plan->n_jobs(), 6u);
  CHECK_EQ(g.plan->counters().jobs_light, 0u);
  o.light = true;
  o.heavy = false;
  PlanFx h(mf.m, o);
  CHECK_EQ(h.plan->n_jobs(), 12u);
  o.heavy = true;
  o.heavy_at_gearup = true;
  PlanFx k(mf.m, o);
  const PlanModule& m0 = k.plan->module(0);
  for (uint32_t i = 1; i < m0.count; ++i) CHECK(k.plan->job(m0.first + i - 1).key < k.plan->job(m0.first + i).key);
  // heavy jobs keyed by heavy_seq (>= 100000) come after every light one
  CHECK_EQ(k.plan->job(m0.first + m0.count - 1).kind, kJobHeavy);
  CHECK_EQ(k.plan->job(m0.first).kind, kJobLight);
  // A module whose entries were all filtered out is never waited for.
  ManifestFx lights(1, 4, 0);
  Plan::Options nol;
  nol.light = false;
  PlanFx z(lights.m, nol);
  CHECK_EQ(z.plan->module_state(0), kModGone);
}

PT_TEST(build_refuses_bad_storage) {
  ManifestFx mf(1, 600, 2);
  Plan p;
  std::vector<Job> jobs(600);
  std::vector<uint64_t> k(1024);
  std::vector<uint32_t> v(1024);
  CHECK(!p.Build(mf.m, Plan::Options(), jobs.data(), 599, k.data(), v.data(), 1024));   // jobs
  CHECK(!p.Build(mf.m, Plan::Options(), jobs.data(), 600, k.data(), v.data(), 1000));   // not 2^n
  CHECK(!p.Build(mf.m, Plan::Options(), jobs.data(), 600, k.data(), v.data(), 512));    // too small
  CHECK(p.Build(mf.m, Plan::Options(), jobs.data(), 600, k.data(), v.data(), 2048));
}

PT_TEST(a_module_is_ready_once_code_in_it_runs) {
  ManifestFx mf(2, 4, 2);
  PlanFx f(mf.m);
  Plan& p = *f.plan;
  CHECK(!p.ObservePublish(Bias(0) + 0x10000, kKindLight, kGameSp));  // not mapped yet: nothing
  CHECK(p.MapModule(0, Now(mf.m.modules[0], Bias(0))));
  CHECK_EQ(p.module_state(0), kModMapped);
  CHECK_EQ(p.job(0).pc, Bias(0) + 0x10000);
  const uint32_t g0 = p.gen();
  CHECK(!p.ObservePublish(Bias(0) + 0x100, kKindLight, kGameSp));     // in the module, not code
  CHECK(!p.ObservePublish(Bias(1) + 0x10000, kKindLight, kGameSp));   // another module
  CHECK(!p.ObservePublish(Bias(0) + 0x10000 + 4 * 4 + 0x1000, kKindLight, kGameSp));  // one past the end
  CHECK_EQ(p.module_state(0), kModMapped);
  CHECK(p.ObservePublish(Bias(0) + 0x10000 + 4 * 4 + 0xffc, kKindLight, kGameSp));
  CHECK_EQ(p.module_state(0), kModReady);
  CHECK(p.gen() != g0);
  CHECK(!p.ObservePublish(Bias(0) + 0x10000, kKindLight, kGameSp));   // only once
  CHECK_EQ(p.counters().modules_ready, 1u);
  CHECK_EQ(p.mapped_waiting(), 0u);
  // A module given up while mapped no longer keeps the hook looking.
  CHECK(p.MapModule(1, Now(mf.m.modules[1], Bias(1))));
  CHECK_EQ(p.mapped_waiting(), 1u);
  p.GiveUp(1, false);
  CHECK_EQ(p.mapped_waiting(), 0u);
  CHECK_EQ(p.module_state(1), kModGone);
  // Mapping twice, or after giving up, does nothing.
  CHECK(!p.MapModule(0, Now(mf.m.modules[0], Bias(0))));
  CHECK(!p.MapModule(1, Now(mf.m.modules[1], Bias(1))));
  CHECK_EQ(p.module_state(1), kModGone);
  CHECK_EQ(p.counters().skipped_gone, 4u);
}

PT_TEST(a_module_whose_extent_changed_is_given_up) {
  ManifestFx mf(1, 4, 2);
  PlanFx f(mf.m);
  ModuleId other = mf.m.modules[0];
  other.exec_hi += 0x1000;
  CHECK(!f.plan->MapModule(0, Now(other, Bias(0))));
  CHECK_EQ(f.plan->module_state(0), kModGone);
  CHECK_EQ(f.plan->counters().modules_mismatch, 1u);
}

PT_TEST(who_got_there_first) {
  ManifestFx mf(1, 6, 2);  // jobs: H L H L H L
  PlanFx f(mf.m);
  Plan& p = *f.plan;
  p.MapModule(0, Now(mf.m.modules[0], Bias(0)));
  const uint64_t b = Bias(0) + 0x10000;
  p.ObservePublish(b, kKindLight, kGameSp);  // ready, and the game lit up job 0 (heavy)
  CHECK_EQ(p.counters().game_light_of_heavy, 1u);
  CHECK_EQ(p.job(0).state, kJobPending);     // a heavy job still has its heavy tier to do
  p.ObservePublish(b + 4, kKindLight, kGameSp);
  CHECK_EQ(p.job(1).state, kJobGame);
  CHECK_EQ(p.counters().game_light, 1u);
  p.ObservePublish(b + 4, kKindLight, kGameSp);  // again (after an invalidation): counted once
  CHECK_EQ(p.counters().game_light, 1u);
  p.ObservePublish(b, kKindHeavy, kGameSp);
  CHECK_EQ(p.job(0).state, kJobGame);
  CHECK_EQ(p.counters().game_heavy, 1u);
  p.ObservePublish(b + 12, kKindHeavy, kGameSp);  // a light job published heavy: not "first"
  CHECK_EQ(p.job(3).state, kJobPending);
  p.ObservePublish(b + 20, kKindNoExec, kGameSp);
  CHECK_EQ(p.job(5).state, kJobPending);
  p.ObservePublish(b + 0x400, kKindLight, kGameSp);  // not in the plan
  // A worker's own publication is never the game's.
  p.SetWorkerStack(1, 0x5000, 0x9000);
  p.ResetPublished(1);
  p.ObservePublish(b + 20, kKindLight, 0x6000);
  CHECK_EQ(p.job(5).state, kJobPending);
  CHECK_EQ(p.Published(1), kKindLight);
  CHECK_EQ(p.WorkerOfStack(0x8fff), 1);
  CHECK_EQ(p.WorkerOfStack(0x9000), -1);
  CHECK_EQ(p.WorkerOfStack(0x4fff), -1);
}

// When a replay ends, its jobs and their hash are emptied (MADV_DONTNEED: zero pages
// from then on) but stay mapped, because a hook that saw g_plan_on just before it was
// cleared may still look. Zeros must read as "nothing here" and change nothing.
PT_TEST(an_emptied_plan_is_nothing_to_the_hook) {
  ManifestFx mf(2, 50, 4);
  PlanFx f(mf.m);
  Plan& p = *f.plan;
  for (int i = 0; i < 2; ++i) CHECK(p.MapModule(i, Now(mf.m.modules[i], Bias(i))));
  CHECK(p.ObservePublish(Bias(0) + 0x10000 + 4, kKindLight, kGameSp));  // both ready
  CHECK(p.ObservePublish(Bias(1) + 0x10000 + 4, kKindLight, kGameSp));
  const PlanCounters before = p.counters();
  CHECK_EQ(before.game_light, 2u);
  memset(f.jobs.data(), 0, f.jobs.size() * sizeof(Job));
  memset(f.keys.data(), 0, f.keys.size() * sizeof(uint64_t));
  memset(f.vals.data(), 0, f.vals.size() * sizeof(uint32_t));
  for (int i = 0; i < 2; ++i) {
    for (uint32_t k = 0; k < 50; ++k) {
      CHECK(!p.ObservePublish(Bias(i) + 0x10000 + 4 * k, kKindLight, kGameSp));
      CHECK(!p.ObservePublish(Bias(i) + 0x10000 + 4 * k, kKindHeavy, kGameSp));
    }
  }
  const PlanCounters after = p.counters();
  CHECK(memcmp(&before, &after, sizeof(before)) == 0);
  for (const Job& j : f.jobs) CHECK_EQ(j.state, 0u);
}

PT_TEST(claim_takes_the_smallest_key_over_ready_modules) {
  ManifestFx mf(3, 4, 0);  // keys: module i entry k -> 3k + i
  PlanFx f(mf.m);
  Plan& p = *f.plan;
  TestEnv env;
  uint32_t j = 0;
  CHECK_EQ(p.Claim(&env, 0, &j), kClaimWait);  // nothing ready, scan open
  for (int i = 0; i < 3; ++i) p.MapModule(i, Now(mf.m.modules[i], Bias(i)));
  CHECK_EQ(p.Claim(&env, 0, &j), kClaimWait);  // mapped is not ready
  p.ObservePublish(Bias(2) + 0x10000, kKindLight, kGameSp);  // module 2 ready; its job 0 done by the game
  p.ObservePublish(Bias(1) + 0x1000c, kKindLight, kGameSp);  // module 1 ready; its job 3 the game's
  std::vector<uint32_t> keys;
  for (int i = 0; i < 6; ++i) {
    CHECK_EQ(p.Claim(&env, 0, &j), kClaimJob);
    keys.push_back(p.job(j).key);
    p.Finish(&env, 0, j, kOutDone);
  }
  // module 1: 1,4,7,(10 game); module 2: (2 game),5,8,11 -> 1,4,5,7,8,11
  const uint32_t want[] = {1, 4, 5, 7, 8, 11};
  for (int i = 0; i < 6; ++i) CHECK_EQ(keys[i], want[i]);
  CHECK_EQ(p.Claim(&env, 0, &j), kClaimWait);   // module 0 may still get ready
  p.CloseScan();
  CHECK_EQ(p.Claim(&env, 0, &j), kClaimWait);   // still mapped: it may still run
  p.GiveUp(0, false);
  CHECK_EQ(p.Claim(&env, 0, &j), kClaimStop);
  CHECK(p.Finished());
  CHECK_EQ(p.counters().done_light, 6u);
  CHECK_EQ(p.counters().game_light, 2u);
}

PT_TEST(stop_and_pause_refuse_new_jobs) {
  ManifestFx mf(1, 8, 0);
  PlanFx f(mf.m);
  Plan& p = *f.plan;
  TestEnv env;
  p.MapModule(0, Now(mf.m.modules[0], Bias(0)));
  p.ObservePublish(Bias(0) + 0x10000, kKindLight, kGameSp);
  uint32_t j = 0;
  p.BeginForkPause();
  CHECK_EQ(p.Claim(&env, 0, &j), kClaimPaused);
  CHECK(!p.AnyBusy());
  p.EndForkPause();
  env.now_override = 1000;
  p.PauseUntil(2000);
  CHECK_EQ(p.Claim(&env, 0, &j), kClaimPaused);
  p.PauseUntil(1500);  // never shortens
  env.now_override = 1999;
  CHECK_EQ(p.Claim(&env, 0, &j), kClaimPaused);
  env.now_override = 2000;
  CHECK_EQ(p.Claim(&env, 0, &j), kClaimJob);
  CHECK(p.AnyBusy());  // inside a job until Finish
  env.now_override = 0;
  CHECK(!p.WaitIdle(&env, -1));  // deadline passed, still busy
  CHECK_EQ(p.counters().pause_timeouts, 1u);
  p.Finish(&env, 0, j, kOutDone);
  CHECK(!p.AnyBusy());
  CHECK(p.WaitIdle(&env, -1));
  p.PauseUntil(1u << 30);
  p.EndTimedPause();
  CHECK_EQ(p.Claim(&env, 1, &j), kClaimJob);
  p.Finish(&env, 1, j, kOutAlready);
  p.Stop();
  CHECK_EQ(p.Claim(&env, 0, &j), kClaimStop);
  CHECK_EQ(p.counters().already_light, 1u);
}

PT_TEST(a_job_that_finds_no_code_gives_the_module_up) {
  ManifestFx mf(2, 5, 0);
  PlanFx f(mf.m);
  Plan& p = *f.plan;
  TestEnv env;
  for (int i = 0; i < 2; ++i) {
    p.MapModule(i, Now(mf.m.modules[i], Bias(i)));
    p.ObservePublish(Bias(i) + 0x10000 + 4 * 4, kKindLight, kGameSp);
  }
  uint32_t j = 0;
  CHECK_EQ(p.Claim(&env, 0, &j), kClaimJob);
  CHECK_EQ(p.job(j).module, 0u);
  p.Finish(&env, 0, j, kOutNotExec);
  CHECK_EQ(p.module_state(0), kModGone);
  CHECK_EQ(p.counters().notexec, 1u);
  CHECK_EQ(p.counters().skipped_gone, 3u);  // 5 jobs: 1 run, 1 game, 3 never
  for (int i = 0; i < 4; ++i) {
    CHECK_EQ(p.Claim(&env, 0, &j), kClaimJob);
    CHECK_EQ(p.job(j).module, 1u);  // module 0 is never touched again
    p.Finish(&env, 0, j, kOutFail);
  }
  CHECK_EQ(p.counters().fail, 4u);
}

PT_TEST(duplicate_pcs_run_once) {
  ManifestFx mf(1, 4, 0);
  mf.e[2].offset = mf.e[1].offset;  // (Parse would refuse this; the plan copes anyway)
  PlanFx f(mf.m);
  f.plan->MapModule(0, Now(mf.m.modules[0], Bias(0)));
  CHECK_EQ(f.plan->counters().dup_pc, 1u);
  CHECK_EQ(f.plan->job(2).state, kJobSkipped);
}

PT_TEST(the_job_sequence_against_the_translator) {
  ManifestFx mf(1, 8, 2);  // H L H L H L H L
  PlanFx f(mf.m);
  Plan& p = *f.plan;
  World w(&p);
  const uint64_t b = Bias(0) + 0x10000;
  w.exec.push_back({Bias(0) + 0x10000, Bias(0) + 0x10000 + 0x2000});
  p.MapModule(0, Now(mf.m.modules[0], Bias(0)));
  p.SetWorkerStack(0, 1, ~0ull);  // everything on this thread is "the worker"
  tl_worker = true;
  TestEnv env;
  // Light job on an absent pc: we translate it.
  CHECK_EQ(ExecuteJob(&p, &env, &w, 0, 1), kOutDone);
  CHECK_EQ(w.Get(b + 4), kLight);
  // Light job on a pc the game has: nothing to do.
  w.st[b + 12] = kLight;
  CHECK_EQ(ExecuteJob(&p, &env, &w, 0, 3), kOutAlready);
  // Light job while the game is translating it.
  w.st[b + 20] = kTranslating;
  CHECK_EQ(ExecuteJob(&p, &env, &w, 0, 5), kOutAlready);
  CHECK_EQ(w.Get(b + 20), kTranslating);
  // Heavy job on an absent pc: light, then heavy.
  CHECK_EQ(ExecuteJob(&p, &env, &w, 0, 0), kOutDone);
  CHECK_EQ(w.Get(b), kHeavy);
  // Heavy job on a light pc (the game's): gear-up only.
  w.st[b + 8] = kLight;
  const size_t before = w.pubs.size();
  CHECK_EQ(ExecuteJob(&p, &env, &w, 0, 2), kOutDone);
  CHECK_EQ(w.pubs.size(), before + 1);
  CHECK_EQ(w.Get(b + 8), kHeavy);
  // A fork pause that starts between the two halves: the gear-up is not started.
  p.PauseUntil(Now() + 60000000000ll);
  CHECK_EQ(ExecuteJob(&p, &env, &w, 0, 6), kOutAlready);
  CHECK_EQ(w.Get(b + 24), kLight);
  p.EndTimedPause();
  CHECK_EQ(ExecuteJob(&p, &env, &w, 0, 6), kOutDone);
  CHECK_EQ(w.Get(b + 24), kHeavy);
  w.st[b + 24] = kAbsent;
  // Heavy job on a heavy pc: nothing.
  CHECK_EQ(ExecuteJob(&p, &env, &w, 0, 2), kOutAlready);
  // Heavy job while the game is translating it light: no gear-up possible yet.
  w.st[b + 16] = kTranslating;
  CHECK_EQ(ExecuteJob(&p, &env, &w, 0, 4), kOutAlready);
  // Not executable any more.
  w.unmapped[0] = true;
  CHECK_EQ(ExecuteJob(&p, &env, &w, 0, 6), kOutNotExec);
  CHECK_EQ(w.Get(b + 24), kAbsent);  // never even asked
  w.unmapped[0] = false;
  CHECK_EQ(w.double_lock.load(), 0);
  tl_worker = false;
  // The light step publishing NoExec counts as not executable.
  World w2(&p);
  w2.exec.push_back({Bias(0) + 0x10000, Bias(0) + 0x10004});  // only the first word is code
  tl_worker = true;
  CHECK_EQ(ExecuteJob(&p, &env, &w2, 0, 7), kOutNotExec);  // b+28 is past it
  tl_worker = false;
}

PT_TEST(workers_and_game_threads_race) {
  // 3 modules x 1500 entries, a third heavy; 2 workers; 3 game threads executing
  // pcs (in and out of the plan) the way the dispatcher would, with gear-up after a
  // threshold and an invalidator. Afterwards every job is accounted for exactly once
  // and every "done" matches a worker's publication at that tier.
  for (int round = 0; round < 4; ++round) {
    ManifestFx mf(3, 1500, 3);
    PlanFx f(mf.m);
    Plan& p = *f.plan;
    World w(&p);
    w.spin_light = 30;
    w.spin_heavy = 200;
    for (int i = 0; i < 3; ++i) w.exec.push_back({Bias(i) + 0x10000, Bias(i) + 0x10000 + 4 * 1500 + 0x1000});
    std::atomic<int> ready{0};
    std::vector<std::thread> workers;
    for (int k = 0; k < 2; ++k) workers.emplace_back(RunWorkerThread, &p, &w, k, &ready);
    while (ready.load() < 2) std::this_thread::yield();
    std::atomic<bool> game_stop{false};
    std::vector<std::thread> game;
    for (int g = 0; g < 3; ++g) {
      game.emplace_back([&, g] {
        std::mt19937_64 rng(1234 + g + round * 17);
        std::map<uint64_t, int> counter;
        while (!game_stop.load()) {
          const int m = static_cast<int>(rng() % 3);
          const uint64_t pc = Bias(m) + 0x10000 + 4 * (rng() % 1700);  // some past the plan
          const TState s = w.Get(pc);
          if (s == kAbsent) {
            w.FirstGear(pc);
          } else if (s == kLight && ++counter[pc] >= 3) {
            if (void* e = w.LockGearUp(pc)) w.GearUp(pc, e);
          }
          if (g == 0 && rng() % 4000 == 0) {
            const uint64_t lo = Bias(m) + 0x10000 + 4 * (rng() % 1500);
            w.Invalidate(lo, lo + 64);
          }
        }
      });
    }
    // The control thread's part: map the modules over time; module 2 only after a while.
    for (int i = 0; i < 3; ++i) {
      if (i == 2) std::this_thread::sleep_for(std::chrono::milliseconds(5));
      p.MapModule(i, Now(mf.m.modules[i], Bias(i)));
    }
    p.CloseScan();
    const int64_t deadline = Now() + 20000000000ll;
    while (!p.Finished() && Now() < deadline) std::this_thread::sleep_for(std::chrono::milliseconds(2));
    CHECK(p.Finished());
    p.Stop();
    for (auto& t : workers) t.join();
    game_stop = true;
    for (auto& t : game) t.join();

    const PlanCounters& c = p.counters();
    const uint64_t accounted = c.done_light + c.done_heavy + c.game_light + c.game_heavy +
                               c.already_light + c.already_heavy + c.notexec + c.fail +
                               c.skipped_gone + c.dup_pc;
    CHECK_EQ(accounted, p.n_jobs());
    CHECK_EQ(c.notexec + c.fail, 0u);
    CHECK_EQ(w.double_lock.load(), 0);
    // Every job's final state agrees with the publications.
    std::map<std::pair<uint64_t, uint32_t>, bool> by_worker, by_game_first;
    std::map<std::pair<uint64_t, uint32_t>, bool> seen;
    for (const Pub& pub : w.pubs) {
      const auto key = std::make_pair(pub.pc, pub.kind);
      if (pub.worker) by_worker[key] = true;
      if (!seen[key] && !pub.worker) by_game_first[key] = true;
      seen[key] = true;
    }
    uint32_t done = 0, game_n = 0;
    for (uint32_t j = 0; j < p.n_jobs(); ++j) {
      const Job& job = p.job(j);
      const uint32_t tier = job.kind == kJobHeavy ? kKindHeavy : kKindLight;
      const auto key = std::make_pair(job.pc, tier);
      if (job.state == kJobDone) {
        ++done;
        CHECK(by_worker[key]);
      } else if (job.state == kJobGame) {
        ++game_n;
        CHECK(by_game_first[key]);
      } else {
        CHECK_EQ(job.state, kJobSkipped);
      }
    }
    CHECK_EQ(done, c.done_light + c.done_heavy);
    CHECK_EQ(game_n, c.game_light + c.game_heavy);
    // Workers really did work, and the game really raced them.
    CHECK(c.done_light > 0);
    CHECK(c.done_heavy > 0);
    if (round == 0) {
      printf("    round0: done=%llu/%llu game=%llu/%llu glh=%llu already=%llu/%llu\n",
             (unsigned long long)c.done_light, (unsigned long long)c.done_heavy,
             (unsigned long long)c.game_light, (unsigned long long)c.game_heavy,
             (unsigned long long)c.game_light_of_heavy, (unsigned long long)c.already_light,
             (unsigned long long)c.already_heavy);
    }
  }
}

PT_TEST(a_fork_pause_finds_every_worker_outside_the_translator) {
  ManifestFx mf(2, 4000, 2);
  PlanFx f(mf.m);
  Plan& p = *f.plan;
  World w(&p);
  w.spin_light = 200;
  w.spin_heavy = 2000;
  for (int i = 0; i < 2; ++i) w.exec.push_back({Bias(i) + 0x10000, Bias(i) + 0x10000 + 4 * 4000 + 0x1000});
  for (int i = 0; i < 2; ++i) {
    p.MapModule(i, Now(mf.m.modules[i], Bias(i)));
    p.ObservePublish(Bias(i) + 0x10000 + 4 * 4000, kKindLight, kGameSp);
  }
  p.CloseScan();
  std::atomic<int> ready{0};
  std::vector<std::thread> workers;
  for (int k = 0; k < 3; ++k) workers.emplace_back(RunWorkerThread, &p, &w, k, &ready);
  while (ready.load() < 3) std::this_thread::yield();
  TestEnv env;
  int pauses = 0, idle = 0, violations = 0;
  while (!p.Finished() && pauses < 3000) {
    ++pauses;
    if (pauses % 2 == 0) {
      p.BeginForkPause();
    } else {
      p.PauseUntil(Now() + 2000000);  // the guard's kind: ends by itself
    }
    if (p.WaitIdle(&env, Now() + 1000000000)) {
      ++idle;
      // "fork": nobody may be inside the translator now, nor enter it.
      for (int i = 0; i < 50; ++i) {
        if (w.workers_inside.load() != 0) ++violations;
        std::this_thread::yield();
      }
    }
    if (pauses % 2 == 0) {
      p.EndForkPause();
    } else {
      p.EndTimedPause();
    }
    std::this_thread::sleep_for(std::chrono::microseconds(100));
  }
  p.Stop();
  for (auto& t : workers) t.join();
  CHECK_EQ(violations, 0);
  CHECK_EQ(idle, pauses);
  CHECK(pauses > 20);
  CHECK(p.counters().done_light + p.counters().done_heavy > 0);
  printf("    pauses=%d done=%llu/%llu\n", pauses, (unsigned long long)p.counters().done_light,
         (unsigned long long)p.counters().done_heavy);
}

int main() { return pt_test::RunAll("plan_test"); }
