/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
#include "pt_plan.h"

#include <string.h>

#include <algorithm>

namespace modavd_pt {

namespace {

inline uint32_t HashPc(uint64_t pc) {
  return static_cast<uint32_t>(((pc >> 2) * 0x9e3779b97f4a7c15ull) >> 32);
}

}  // namespace

bool Plan::Build(const Manifest& m, const Options& opt, Job* jobs, uint32_t job_cap,
                 uint64_t* hash_keys, uint32_t* hash_vals, uint32_t n_slots) {
  if (m.n_modules > kMaxModules || m.n_entries > job_cap || jobs == nullptr ||
      hash_keys == nullptr || hash_vals == nullptr || n_slots == 0 ||
      (n_slots & (n_slots - 1)) != 0 || n_slots / 2 < m.n_entries) {
    return false;
  }
  jobs_ = jobs;
  hkey_ = hash_keys;
  hval_ = hash_vals;
  hmask_ = n_slots - 1;
  n_modules_ = static_cast<int>(m.n_modules);
  n_jobs_ = 0;
  for (uint32_t i = 0; i < m.n_modules; ++i) {
    PlanModule& pm = mod_[i];
    memset(&pm, 0, sizeof(pm));
    pm.id = m.modules[i];
    pm.first = n_jobs_;
    if (!ModuleIdMayBeListed(opt.modules, pm.id)) {
      // Not on modavd.pt.modules (recorded with another list): no jobs, never waited for.
      pm.unlisted = 1;
      pm.state = kModGone;
      Inc(&c_.modules_unlisted);
      continue;
    }
    for (uint32_t k = 0; k < m.module_count[i]; ++k) {
      const Entry& e = m.entries[m.module_first[i] + k];
      const bool heavy = (e.flags & kEntryHeavy) != 0;
      if (heavy ? !opt.heavy : !opt.light) continue;
      Job& j = jobs_[n_jobs_++];
      j.pc = 0;
      j.offset = e.offset;
      j.key = heavy && opt.heavy_at_gearup ? e.heavy_seq : e.first_seq;
      j.kind = heavy ? kJobHeavy : kJobLight;
      j.state = kJobPending;
      j.module = static_cast<uint16_t>(i);
      Inc(heavy ? &c_.jobs_heavy : &c_.jobs_light);
    }
    pm.count = n_jobs_ - pm.first;
    std::sort(jobs_ + pm.first, jobs_ + pm.first + pm.count, [](const Job& a, const Job& b) {
      return a.key != b.key ? a.key < b.key : a.offset < b.offset;
    });
    // Nothing to do in it: never waited for.
    pm.state = pm.count == 0 ? kModGone : kModWaiting;
  }
  return true;
}

int64_t Plan::FindJob(uint64_t pc) const {
  if (hkey_ == nullptr || pc == 0) return -1;
  uint32_t at = HashPc(pc) & hmask_;
  for (uint32_t probes = 0; probes <= hmask_; ++probes) {
    const uint64_t k = __atomic_load_n(&hkey_[at], __ATOMIC_ACQUIRE);
    if (k == 0) return -1;
    if (k == pc) return hval_[at];
    at = (at + 1) & hmask_;
  }
  return -1;
}

// Control thread only. The value is written before the key (release): a reader
// that sees the key sees the value.
bool Plan::InsertJob(uint64_t pc, uint32_t index) {
  uint32_t at = HashPc(pc) & hmask_;
  for (uint32_t probes = 0; probes <= hmask_; ++probes) {
    const uint64_t k = hkey_[at];
    if (k == pc) return false;
    if (k == 0) {
      hval_[at] = index;
      __atomic_store_n(&hkey_[at], pc, __ATOMIC_RELEASE);
      return true;
    }
    at = (at + 1) & hmask_;
  }
  return false;
}

bool Plan::MapModule(int i, const Module& now) {
  PlanModule& pm = mod_[i];
  if (__atomic_load_n(&pm.state, __ATOMIC_ACQUIRE) != kModWaiting) return false;
  if (now.id.exec_lo != pm.id.exec_lo || now.id.exec_hi != pm.id.exec_hi || now.n_exec <= 0) {
    GiveUp(i, true);
    return false;
  }
  pm.load_bias = now.load_bias;
  pm.n_exec = now.n_exec;
  for (int k = 0; k < now.n_exec; ++k) {
    pm.exec_begin[k] = now.exec_begin[k];
    pm.exec_end[k] = now.exec_end[k];
  }
  for (uint32_t k = 0; k < pm.count; ++k) {
    Job& j = jobs_[pm.first + k];
    j.pc = now.load_bias + j.offset;
    if (!InsertJob(j.pc, pm.first + k)) {
      j.state = kJobSkipped;
      Inc(&c_.dup_pc);
    }
  }
  __atomic_fetch_add(&mapped_waiting_, 1u, __ATOMIC_SEQ_CST);
  __atomic_store_n(&pm.state, static_cast<uint32_t>(kModMapped), __ATOMIC_RELEASE);
  Inc(&c_.modules_mapped);
  BumpGen();
  return true;
}

void Plan::GiveUp(int i, bool mismatch) {
  PlanModule& pm = mod_[i];
  uint32_t st = __atomic_load_n(&pm.state, __ATOMIC_ACQUIRE);
  while (st == kModWaiting || st == kModMapped) {
    if (__atomic_compare_exchange_n(&pm.state, &st, static_cast<uint32_t>(kModGone), false,
                                    __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
      if (st == kModMapped) __atomic_fetch_sub(&mapped_waiting_, 1u, __ATOMIC_SEQ_CST);
      Inc(mismatch ? &c_.modules_mismatch : &c_.modules_gone);
      // No worker claims from it any more (it is not ready); the cursor is untouched.
      SkipRest(&pm, 0);
      BumpGen();
      return;
    }
  }
}

bool Plan::ObservePublish(uint64_t pc, uint32_t kind, uint64_t sp) {
  bool ready = false;
  if (__atomic_load_n(&mapped_waiting_, __ATOMIC_ACQUIRE) != 0) {
    for (int i = 0; i < n_modules_; ++i) {
      PlanModule& pm = mod_[i];
      uint32_t st = __atomic_load_n(&pm.state, __ATOMIC_ACQUIRE);
      if (st != kModMapped) continue;
      bool inside = false;
      for (int k = 0; k < pm.n_exec; ++k) {
        if (pc >= pm.exec_begin[k] && pc < pm.exec_end[k]) inside = true;
      }
      if (!inside) continue;
      if (__atomic_compare_exchange_n(&pm.state, &st, static_cast<uint32_t>(kModReady), false,
                                      __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        __atomic_fetch_sub(&mapped_waiting_, 1u, __ATOMIC_SEQ_CST);
        Inc(&c_.modules_ready);
        BumpGen();
        ready = true;
      }
    }
  }
  const int w = WorkerOfStack(sp);
  if (w >= 0) {
    last_kind_[w] = kind;  // read back by the same thread in ExecuteJob
    return ready;
  }
  if (kind != kKindLight && kind != kKindHeavy) return ready;
  const int64_t found = FindJob(pc);
  if (found < 0) return ready;
  const uint32_t j = static_cast<uint32_t>(found);
  const uint8_t job_kind = jobs_[j].kind;
  if (job_kind == kJobLight && kind == kKindLight) {
    if (CasJob(j, kJobPending, kJobGame)) Inc(&c_.game_light);
  } else if (job_kind == kJobHeavy && kind == kKindHeavy) {
    if (CasJob(j, kJobPending, kJobGame)) Inc(&c_.game_heavy);
  } else if (job_kind == kJobHeavy && kind == kKindLight) {
    if (__atomic_load_n(&jobs_[j].state, __ATOMIC_ACQUIRE) == kJobPending) {
      Inc(&c_.game_light_of_heavy);
    }
  }
  return ready;
}

bool Plan::Finished() const {
  if (AnyBusy()) return false;
  for (int i = 0; i < n_modules_; ++i) {
    const uint32_t st = module_state(i);
    if (st == kModGone) continue;
    if (st != kModReady) return false;
    for (uint32_t k = 0; k < mod_[i].count; ++k) {
      const uint8_t s = __atomic_load_n(&jobs_[mod_[i].first + k].state, __ATOMIC_ACQUIRE);
      if (s == kJobPending || s == kJobClaimed) return false;
    }
  }
  return true;
}

}  // namespace modavd_pt
