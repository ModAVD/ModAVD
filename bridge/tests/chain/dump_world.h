/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Real heavy regions (dump_data.h) laid out in memory the chainer can work on.
//
// The dumped bytes are used as they are except for one thing: each exit's slot
// immediate is repointed at a slot in this process (the dumped addresses belong to
// a process that no longer exists). Everything else — instruction bytes, spacing,
// the two exit shapes, how many exits a region has — is what the translator made.
// Regions keep their dumped address modulo 64, so every exit sits at the same place
// in its cache line as it did in the real process.
#ifndef MODAVD_BRIDGE_TESTS_CHAIN_DUMP_WORLD_H_
#define MODAVD_BRIDGE_TESTS_CHAIN_DUMP_WORLD_H_

#include <stdint.h>
#include <string.h>

#include <unordered_map>
#include <vector>

#include "../../chain/chain_table.h"
#include "chain_test.h"
#include "dump_data.h"

namespace chain_test {

class DumpWorld {
 public:
  struct Placed {
    const DumpRegion* src = nullptr;
    uint64_t code = 0;
    std::vector<uint8_t> image;  // bytes after relocation, before the chainer saw them
    std::vector<uint64_t> sites;
    std::vector<uint64_t> site_pcs;
  };

  modavd_chain::Chainer core;
  std::vector<Placed> placed;
  size_t total_sites = 0;

  bool Init(const Dump& dump, int mode) {
    dump_ = &dump;
    // One slot per guest pc that is a region or an exit target.
    for (const DumpRegion& r : dump.regions) {
      SlotIndex(r.guest_pc);
      for (const ListedSite& s : r.sites) {
        if (s.accepted) SlotIndex(s.pc);
      }
    }
    slots_.assign(index_.size(), kNotTranslated);
    uint32_t max_targets = 1;
    while (max_targets < index_.size() * 2) max_targets <<= 1;
    size_t code_bytes = 0;
    for (const DumpRegion& r : dump.regions) {
      code_bytes += r.bytes.size() + 128;
      for (const ListedSite& s : r.sites) total_sites += s.accepted ? 1 : 0;
    }
    code_bytes = (code_bytes + 4095) & ~size_t{4095};
    const size_t stub_bytes = static_cast<size_t>(max_targets) * modavd_chain::kStubLen;
    backing_.assign(code_bytes + stub_bytes + 8192, 0xcc);
    window_ = (reinterpret_cast<uint64_t>(backing_.data()) + 4095) & ~uint64_t{4095};
    stubs_ = window_ + code_bytes;
    stub_bytes_ = stub_bytes;
    arena_.assign(modavd_chain::Chainer::ArenaBytes(max_targets, static_cast<uint32_t>(total_sites + 16)) / 8 + 1, 0);

    uint64_t next = window_;
    placed.reserve(dump.regions.size());
    for (const DumpRegion& r : dump.regions) {
      next = (next + 63) & ~uint64_t{63};
      next += r.start & 63;  // same offset within a cache line as in the real process
      Placed p;
      p.src = &r;
      p.code = next;
      p.image = r.bytes;
      for (const ListedSite& s : r.sites) {
        if (!s.accepted) continue;
        const size_t off = static_cast<size_t>(s.site - r.start);
        const uint64_t slot = SlotAddr(s.pc);
        memcpy(&p.image[off + 2], &slot, 8);
        p.sites.push_back(p.code + off);
        p.site_pcs.push_back(s.pc);
      }
      memcpy(reinterpret_cast<void*>(p.code), p.image.data(), p.image.size());
      next += r.bytes.size();
      placed.push_back(std::move(p));
    }

    modavd_chain::CoreConfig cfg;
    cfg.mode = mode;
    cfg.arena = reinterpret_cast<uint8_t*>(arena_.data());
    cfg.arena_size = arena_.size() * 8;
    cfg.max_targets = max_targets;
    cfg.max_sites = static_cast<uint32_t>(total_sites + 16);
    cfg.window_begin = window_;
    cfg.window_end = stubs_;
    cfg.stubs = reinterpret_cast<uint8_t*>(stubs_);
    cfg.self_check = true;
    cfg.slot_translating = kTranslating;
    cfg.slot_invalidating = kInvalidating;
    cfg.scan.text_begin = dump.text_begin;
    cfg.scan.text_end = dump.text_end;
    cfg.scan.expected_slot = &DumpWorld::Oracle;
    cfg.scan.ctx = this;
    return core.Init(cfg);
  }

  static constexpr uint64_t kNotTranslated = 0x1000;
  static constexpr uint64_t kTranslating = 0x2000;
  static constexpr uint64_t kInvalidating = 0x3000;

  uint64_t SlotAddr(uint64_t pc) { return reinterpret_cast<uint64_t>(&slots_[index_.at(pc)]); }
  uint64_t SlotValue(uint64_t pc) { return slots_[index_.at(pc)]; }
  void SetSlot(uint64_t pc, uint64_t value) { slots_[index_.at(pc)] = value; }
  uint64_t stubs_begin() const { return stubs_; }
  uint64_t stubs_end() const { return stubs_ + stub_bytes_; }
  bool InStubs(uint64_t a) const { return a >= stubs_ && a < stubs_end(); }

  static uint64_t Oracle(void* ctx, uint64_t pc) {
    DumpWorld* w = static_cast<DumpWorld*>(ctx);
    auto it = w->index_.find(pc);
    return it == w->index_.end() ? 0 : reinterpret_cast<uint64_t>(&w->slots_[it->second]);
  }

  // The translator's publication sequence for one dumped region.
  uint32_t Publish(const Placed& p) {
    const uint64_t pc = p.src->guest_pc;
    SetSlot(pc, kTranslating);
    const uint32_t accepted = core.BeforePublish(pc, SlotAddr(pc), p.code,
                                                 static_cast<uint32_t>(p.image.size()), true);
    SetSlot(pc, p.code);
    core.AfterPublish(pc, SlotAddr(pc), p.code, true, 0);
    return accepted;
  }

  // An invalidation that takes exactly this pc, with the hooks around it.
  void Invalidate(uint64_t pc) {
    core.BeforeInvalidate(pc, pc + 4, 0);
    SetSlot(pc, kNotTranslated);
    core.AfterInvalidate(pc, pc + 4, 0);
  }

  // Where a thread taking the exit at `site` continues, and by which route.
  enum class Via { kSlot, kStub, kDirect, kBroken };
  Via Follow(uint64_t site, uint64_t* host) const {
    uint64_t value = 0;
    const uint8_t* b = reinterpret_cast<const uint8_t*>(site);
    switch (modavd_chain::DecodeExit(b, site, &value)) {
      case modavd_chain::ExitForm::kOriginal:
        *host = *reinterpret_cast<const uint64_t*>(value);
        return Via::kSlot;
      case modavd_chain::ExitForm::kRewritten:
        if (InStubs(value)) {
          uint64_t slot = 0;
          if (!modavd_chain::DecodeStub(reinterpret_cast<const uint8_t*>(value), &slot)) {
            return Via::kBroken;
          }
          *host = *reinterpret_cast<const uint64_t*>(slot);
          return Via::kStub;
        }
        *host = value;
        return Via::kDirect;
      default:
        return Via::kBroken;
    }
  }

 private:
  size_t SlotIndex(uint64_t pc) {
    auto it = index_.find(pc);
    if (it != index_.end()) return it->second;
    const size_t i = index_.size();
    index_.emplace(pc, i);
    return i;
  }

  const Dump* dump_ = nullptr;
  std::unordered_map<uint64_t, size_t> index_;
  std::vector<uint64_t> slots_;
  std::vector<uint8_t> backing_;
  std::vector<uint64_t> arena_;
  uint64_t window_ = 0, stubs_ = 0, stub_bytes_ = 0;
};

}  // namespace chain_test

#endif  // MODAVD_BRIDGE_TESTS_CHAIN_DUMP_WORLD_H_
