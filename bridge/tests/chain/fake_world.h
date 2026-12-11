/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// A model of what the chainer's hooks see, for the host tests: guest pcs with
// dispatch slots, memory that plays the code pool, and the translator's side of
// each hooked call split into the same steps the real one has, so a test can
// interleave two "threads" by calling the steps in the order it wants.
//
// Nothing here is the real translator; the model follows design.md sections 1 and 2
// (publication order, what an invalidation does to slots and entries).
#ifndef MODAVD_BRIDGE_TESTS_CHAIN_FAKE_WORLD_H_
#define MODAVD_BRIDGE_TESTS_CHAIN_FAKE_WORLD_H_

#include <stdint.h>
#include <string.h>

#include <functional>
#include <map>
#include <set>
#include <vector>

#include "../../chain/chain_publish.h"
#include "../../chain/chain_table.h"
#include "chain_test.h"

namespace chain_test {

struct ExitSpec {
  uint64_t pc;
  bool signal_check = false;
};

struct Region {
  uint64_t pc = 0;
  uint64_t code = 0;
  uint32_t size = 0;
  uint32_t guest_size = 0;
  bool in_window = true;
  bool heavy = true;               // false: light-tier code, never scanned or rewritten
  bool hooked = false;             // BeforePublish has run
  std::vector<uint64_t> sites;     // address of each direct exit (the 48 B9)
  std::vector<uint64_t> site_pcs;  // its target
  std::vector<uint8_t> emitted;    // bytes as the "translator" wrote them
  std::vector<uint8_t> after_hook; // each exit's 12 bytes right after BeforePublish
};

class World {
 public:
  static constexpr uint64_t kGuestBase = 0x7000100000ull;
  static constexpr size_t kNumPcs = 1u << 14;
  static constexpr size_t kWindowBytes = 8u << 20;
  static constexpr size_t kOutsideBytes = 1u << 20;
  static constexpr uint64_t kPage = 4096;

  modavd_chain::Chainer core;
  std::vector<Region> regions;
  // Set before Init(): how many guest pcs (4 bytes apart) have a dispatch slot.
  size_t num_pcs = kNumPcs;
  // Set before Init(): false is modavd.chain.fastinv=0 (the core refuses every range).
  bool core_fast_invalidate = true;
  // Set before Init(): false is modavd.chain.fastpub=0 (every publication takes the
  // lock and is scanned under it).
  bool core_fast_publish = true;
  // What the publication hook's environment says and counts (chain_publish.h).
  bool own_process = true;
  int pending_disable = 0;
  uint64_t publish_locks = 0;
  bool last_locked = false;
  bool last_disabled = false;
  // Another "thread"'s steps, run once inside the next AfterPublish() that reaches
  // `in_after_publish_point` (chain_table.h, test_in_after_publish), then cleared.
  std::function<void()> in_after_publish;
  int in_after_publish_point = 0;
  // Called inside DisableAll() before each target of its walk, with the number of
  // targets walked so far (chain_table.h, test_in_disable); stays set until cleared.
  std::function<void(uint32_t)> in_disable;

  // mode: a modavd_chain::Mode value.
  // poison: verify mode's rcx pads (link mode only).
  bool Init(int mode, uint32_t max_targets = 1u << 12, uint32_t max_sites = 1u << 14,
            bool self_check = true, bool poison = false) {
    slots_.assign(num_pcs, NotTranslated());
    max_targets_ = max_targets;
    const size_t stub_bytes = ((static_cast<size_t>(max_targets) * 16) + kPage - 1) & ~(kPage - 1);
    const size_t pad_bytes = poison ? stub_bytes : 0;
    backing_.assign(kWindowBytes + stub_bytes + pad_bytes + kOutsideBytes + 2 * kPage, 0xcc);
    window_ = (reinterpret_cast<uint64_t>(backing_.data()) + kPage - 1) & ~(kPage - 1);
    stubs_ = window_ + kWindowBytes;
    pads_ = stubs_ + stub_bytes;
    outside_ = pads_ + pad_bytes;
    next_in_ = window_;
    next_out_ = outside_;
    arena_.assign(modavd_chain::Chainer::ArenaBytes(max_targets, max_sites) / 8 + 1, 0);
    modavd_chain::CoreConfig cfg;
    cfg.mode = mode;
    cfg.arena = reinterpret_cast<uint8_t*>(arena_.data());
    cfg.arena_size = arena_.size() * 8;
    cfg.max_targets = max_targets;
    cfg.max_sites = max_sites;
    cfg.window_begin = window_;
    cfg.window_end = stubs_;
    cfg.stubs = reinterpret_cast<uint8_t*>(stubs_);
    cfg.pads = poison ? reinterpret_cast<uint8_t*>(pads_) : nullptr;
    cfg.self_check = self_check;
    cfg.fast_invalidate = core_fast_invalidate;
    cfg.fast_publish = core_fast_publish;
    cfg.slot_translating = Translating();
    cfg.slot_invalidating = Invalidating();
    cfg.test_after_write = &World::AfterWrite;
    cfg.test_in_after_publish = &World::InAfterPublish;
    cfg.test_in_disable = &World::InDisable;
    cfg.test_ctx = this;
    in_after_publish = nullptr;
    in_disable = nullptr;
    corrupt_write_ = 0;
    writes_ = 0;
    cfg.scan.text_begin = reinterpret_cast<uint64_t>(text_);
    cfg.scan.text_end = cfg.scan.text_begin + sizeof(text_);
    cfg.scan.expected_slot = &World::Oracle;
    cfg.scan.ctx = this;
    regions.clear();
    regions.reserve(1u << 16);
    entries_.clear();
    translating_.clear();
    heavy_.clear();
    max_guest_size_ = 0;
    return core.Init(cfg);
  }

  // --- the guest side -----------------------------------------------------
  static uint64_t Pc(size_t index) { return kGuestBase + 4 * index; }
  uint64_t* Slot(uint64_t pc) { return &slots_[(pc - kGuestBase) / 4]; }
  uint64_t SlotAddr(uint64_t pc) { return reinterpret_cast<uint64_t>(Slot(pc)); }
  uint64_t SlotValue(uint64_t pc) { return *Slot(pc); }
  uint64_t NotTranslated() const { return reinterpret_cast<uint64_t>(text_) + 16; }
  uint64_t Translating() const { return reinterpret_cast<uint64_t>(text_) + 32; }
  uint64_t Invalidating() const { return reinterpret_cast<uint64_t>(text_) + 48; }
  uint64_t max_guest_size() const { return __atomic_load_n(&max_guest_size_, __ATOMIC_ACQUIRE); }
  uint64_t window_begin() const { return window_; }
  uint64_t window_end() const { return stubs_; }
  uint64_t stubs_begin() const { return stubs_; }
  uint64_t stubs_end() const { return pads_; }
  uint64_t pads_begin() const { return pads_; }
  uint64_t pads_end() const { return outside_; }
  unsigned Audit(unsigned budget) {
    core.NoteMaxGuestSize(max_guest_size_);  // as the runtime's Tick() does
    return core.Audit(budget);
  }
  bool IsHeavy(uint64_t value) const { return value >= window_ && value < outside_ + kOutsideBytes &&
                                              !(value >= stubs_ && value < outside_); }

  static uint64_t Oracle(void* ctx, uint64_t pc) {
    World* w = static_cast<World*>(ctx);
    if (pc < kGuestBase || pc >= kGuestBase + 4 * w->num_pcs || (pc & 3) != 0) return 0;
    return w->SlotAddr(pc);
  }

  // --- the translator's side, step by step --------------------------------
  // LockForTranslation: the slot says "translating" until the region is published.
  void BeginTranslation(uint64_t pc) {
    *Slot(pc) = Translating();
    translating_.insert(pc);
  }

  // CodePool::Add: the bytes of a heavy region with the given direct exits, in the
  // window or (as after the window ran out) outside it. `lead` filler bytes shift
  // the exits so that all four alignments come up.
  Region& Emit(uint64_t pc, const std::vector<ExitSpec>& exits, bool in_window = true,
               uint32_t guest_size = 16, unsigned lead = 0, bool heavy = true) {
    Region r;
    r.pc = pc;
    r.heavy = heavy;
    r.guest_size = guest_size;
    r.in_window = in_window;
    std::vector<uint8_t> b(lead + 7, 0x90);
    std::vector<size_t> offsets;
    for (const ExitSpec& e : exits) {
      b.push_back(0x48);
      b.push_back(0xb8);
      Append64(&b, e.pc);
      if (e.signal_check) {
        static const uint8_t check[15] = {0x80, 0xbd, 0x40, 0x03, 0x00, 0x00, 0x02, 0x75,
                                          0x0e, 0xff, 0x25, 0x00, 0x00, 0x00, 0x00};
        b.insert(b.end(), check, check + 15);
        Append64(&b, reinterpret_cast<uint64_t>(text_) + 64);
      }
      offsets.push_back(b.size());
      b.push_back(0x48);
      b.push_back(0xb9);
      Append64(&b, SlotAddr(e.pc));
      b.push_back(0xff);
      b.push_back(0x21);
      b.push_back(0xc3);  // something that is not part of the exit
      r.site_pcs.push_back(e.pc);
    }
    b.push_back(0xc3);
    uint64_t& next = in_window ? next_in_ : next_out_;
    next = (next + 15) & ~uint64_t{15};  // the pool aligns to 16
    r.code = next;
    r.size = static_cast<uint32_t>(b.size());
    memcpy(reinterpret_cast<void*>(r.code), b.data(), b.size());
    next += b.size();
    for (size_t off : offsets) r.sites.push_back(r.code + off);
    r.emitted = b;
    regions.push_back(r);
    return regions.back();
  }

  // The publication hook's first half, the code the runtime runs (chain_publish.h).
  struct PublishEnv {
    World* w;
    bool OwnProcess() { return w->own_process; }
    uint64_t MaxGuestSize() { return w->max_guest_size_; }
    bool DisablePending() { return w->pending_disable != 0; }
    int TakePendingDisable() {
      const int reason = w->pending_disable;
      w->pending_disable = 0;
      return reason;
    }
    template <class F>
    void Locked(F f) {
      ++w->publish_locks;
      f();
    }
  };
  void HookBefore(Region& r) {
    PublishEnv env{this};
    const modavd_chain::PublishFront front =
        modavd_chain::PublishBefore(&core, &env, r.pc, SlotAddr(r.pc), r.code, r.size, r.heavy);
    last_accepted_ = front.accepted;
    last_locked = front.locked;
    last_disabled = front.disabled;
    r.hooked = true;
    r.after_hook.clear();
    for (uint64_t site : r.sites) {
      const uint8_t* b = reinterpret_cast<const uint8_t*>(site);
      r.after_hook.insert(r.after_hook.end(), b, b + 12);
    }
  }
  uint32_t last_accepted() const { return last_accepted_; }

  // SetTranslatedAndUnlock: publish, unless the translation was invalidated while
  // it was being made; then the slot goes back to "not translated" and the code is
  // simply never used.
  void OrigSetTranslated(const Region& r) {
    translating_.erase(r.pc);
    if (*Slot(r.pc) == Invalidating()) {
      *Slot(r.pc) = NotTranslated();
      entries_.erase(r.pc);  // an upgrade's entry goes with it
      heavy_.erase(r.pc);
      return;
    }
    CHECK_EQ(*Slot(r.pc), Translating());
    *Slot(r.pc) = r.code;
    entries_[r.pc] = r.guest_size;
    heavy_[r.pc] = r.heavy;
    if (r.guest_size > max_guest_size_) __atomic_store_n(&max_guest_size_, uint64_t{r.guest_size}, __ATOMIC_RELEASE);
  }

  void HookAfter(const Region& r) {
    // As the runtime: the translator's max_guest_size_ now, or this region's size.
    core.AfterPublish(r.pc, SlotAddr(r.pc), r.code, r.heavy,
                      max_guest_size_ > r.guest_size ? max_guest_size_ : r.guest_size);
  }

  // The whole sequence on one "thread".
  Region& Publish(uint64_t pc, const std::vector<ExitSpec>& exits, bool in_window = true,
                  uint32_t guest_size = 16, unsigned lead = 0, bool heavy = true) {
    BeginTranslation(pc);
    Region& r = Emit(pc, exits, in_window, guest_size, lead, heavy);
    HookBefore(r);
    OrigSetTranslated(r);
    HookAfter(r);
    return r;
  }

  // The first half of the invalidation hook, as chain_invalidate.h orders it. With
  // fast_inv the lock-free front is asked first; the ticket it returns goes to
  // InvAfter(). kFastRefused: the locked first half has run.
  bool fast_inv = false;
  int InvBefore(uint64_t start, uint64_t end) {
    if (fast_inv) {
      const int ticket = core.FastInvalidateBegin(start, end, max_guest_size_);
      if (ticket != modavd_chain::Chainer::kFastRefused) return ticket;
    }
    core.BeforeInvalidate(start, end, max_guest_size_);
    return modavd_chain::Chainer::kFastRefused;
  }

  // TranslationCache::InvalidateGuestRange: every translation in progress is marked,
  // every entry overlapping [start, end) loses its slot and its entry.
  void OrigInvalidate(uint64_t start, uint64_t end) {
    for (uint64_t pc : translating_) {
      if (*Slot(pc) == Translating()) *Slot(pc) = Invalidating();
    }
    // Like the translator: nothing that starts more than max_guest_size_ below the
    // range can reach into it.
    const uint64_t from = start > max_guest_size_ ? start - max_guest_size_ : 0;
    for (auto it = entries_.lower_bound(from); it != entries_.end() && it->first < end;) {
      const uint64_t pc = it->first;
      // An entry being translated (an upgrade from the light tier) only got marked.
      if (pc < end && pc + it->second > start && translating_.count(pc) == 0) {
        *Slot(pc) = NotTranslated();
        heavy_.erase(pc);
        it = entries_.erase(it);
      } else {
        ++it;
      }
    }
  }

  void InvAfter(uint64_t start, uint64_t end, int ticket = modavd_chain::Chainer::kFastRefused) {
    if (ticket == modavd_chain::Chainer::kFastOff) return;
    if (ticket >= 0) {
      if (!core.FastInvalidateEnd(ticket, start, end, max_guest_size_)) {
        core.FastInvalidateFinish(ticket, start, end, max_guest_size_);
      }
      return;
    }
    core.AfterInvalidate(start, end, max_guest_size_);
  }

  void Invalidate(uint64_t start, uint64_t end) {
    const int ticket = InvBefore(start, end);
    OrigInvalidate(start, end);
    InvAfter(start, end, ticket);
  }
  // Tests of the widening: what the translator's max_guest_size_ is taken to be.
  void SetMaxGuestSize(uint64_t v) { max_guest_size_ = v; }

  // --- what a thread taking an exit would do --------------------------------
  enum class Via { kSlot, kStub, kDirect, kBroken };
  struct Landing {
    Via via = Via::kBroken;
    uint64_t host = 0;  // where execution continues
    bool padded = false;  // through an rcx pad
  };

  Landing Follow(uint64_t site) const {
    Landing l;
    const uint8_t* b = reinterpret_cast<const uint8_t*>(site);
    uint64_t value = 0;
    switch (modavd_chain::DecodeExit(b, site, &value)) {
      case modavd_chain::ExitForm::kOriginal:
        l.via = Via::kSlot;
        l.host = *reinterpret_cast<const uint64_t*>(value);
        break;
      case modavd_chain::ExitForm::kRewritten:
        if (value >= pads_ && value < outside_) {
          // verify mode: the rcx pad, then the target
          uint64_t poison = 0, dest = 0;
          if ((value - pads_) % modavd_chain::kPadLen == 0 &&
              modavd_chain::DecodePad(reinterpret_cast<const uint8_t*>(value), value, &poison, &dest) &&
              poison == modavd_chain::kRcxPoison) {
            l.via = Via::kDirect;
            l.host = dest;
            l.padded = true;
          }
        } else if (value >= stubs_ && value < pads_) {
          uint64_t slot = 0;
          if ((value - stubs_) % modavd_chain::kStubLen == 0 &&
              modavd_chain::DecodeStub(reinterpret_cast<const uint8_t*>(value), &slot)) {
            l.via = Via::kStub;
            l.host = *reinterpret_cast<const uint64_t*>(slot);
          }
        } else {
          l.via = Via::kDirect;
          l.host = value;
        }
        break;
      default:
        break;
    }
    return l;
  }

  // The property the whole design is about: wherever an exit lands, it is where
  // the target's dispatch slot says the target is right now. (While an
  // invalidation is between its halves on another "thread" this may not hold for
  // the targets it covers; tests call this at points where none is.)
  void CheckExitsAgreeWithSlots() {
    for (const Region& r : regions) {
      for (size_t i = 0; i < r.sites.size(); ++i) {
        const Landing l = Follow(r.sites[i]);
        CHECK(l.via != Via::kBroken);
        CHECK_EQ(l.host, SlotValue(r.site_pcs[i]));
      }
    }
  }

  // Exits that jump straight to code their target's slot does not hold (any more).
  size_t CountStaleDirect() const {
    size_t n = 0;
    for (const Region& r : regions) {
      for (size_t i = 0; i < r.sites.size(); ++i) {
        const Landing l = Follow(r.sites[i]);
        if (l.via == Via::kDirect && l.host != slots_[(r.site_pcs[i] - kGuestBase) / 4]) ++n;
      }
    }
    return n;
  }

  size_t CountVia(Via via) const {
    size_t n = 0;
    for (const Region& r : regions) {
      for (uint64_t site : r.sites) n += Follow(site).via == via ? 1 : 0;
    }
    return n;
  }

  // Bytes of everything that plays generated code (window and the part outside).
  std::vector<uint8_t> SnapshotCode() const {
    const uint8_t* w = reinterpret_cast<const uint8_t*>(window_);
    std::vector<uint8_t> s(w, w + kWindowBytes);
    const uint8_t* o = reinterpret_cast<const uint8_t*>(outside_);
    s.insert(s.end(), o, o + kOutsideBytes);
    return s;
  }
  // Extents of what has been emitted so far.
  uint64_t in_used_end() const { return next_in_; }
  uint64_t out_begin() const { return outside_; }
  uint64_t out_used_end() const { return next_out_; }

  // Outside its direct exits a region is, and stays, what the translator wrote.
  void CheckBytesOutsideExits(const Region& r) const {
    const uint8_t* now = reinterpret_cast<const uint8_t*>(r.code);
    size_t at = 0;
    for (uint64_t site : r.sites) {
      const size_t off = static_cast<size_t>(site - r.code);
      CHECK(memcmp(now + at, r.emitted.data() + at, off - at) == 0);
      at = off + 12;
    }
    CHECK(memcmp(now + at, r.emitted.data() + at, r.size - at) == 0);
    if (!r.in_window) CHECK(memcmp(now, r.emitted.data(), r.size) == 0);
  }

  // After the hook, an exit's bytes may only change in its rel32 field, and only
  // if it was rewritten (review-conc C4.4); outside the window not at all.
  void CheckExitShapes(const Region& r) const {
    if (!r.hooked) return;
    for (size_t i = 0; i < r.sites.size(); ++i) {
      const uint64_t site = r.sites[i];
      const uint8_t* now = reinterpret_cast<const uint8_t*>(site);
      const uint8_t* then = &r.after_hook[12 * i];
      uint64_t ignored = 0;
      const bool rewritten = modavd_chain::DecodeExit(then, site, &ignored) == modavd_chain::ExitForm::kRewritten;
      const size_t rel = static_cast<size_t>(modavd_chain::ExitRelAddr(site) - site);
      for (size_t k = 0; k < 12; ++k) {
        if (rewritten && k >= rel && k < rel + 4) continue;
        CHECK_EQ(now[k], then[k]);
      }
    }
  }

  // Makes the n-th exit write (1-based) come back wrong, as a concurrent writer or
  // a bad store would; 0 = never.
  void CorruptNthWrite(int n) {
    corrupt_write_ = n;
    writes_ = 0;
  }
  int writes() const { return writes_; }
  // The slot holds published light-tier code (an upgrade to heavy may start).
  bool HoldsLight(uint64_t pc) const {
    auto it = heavy_.find(pc);
    const uint64_t v = slots_[(pc - kGuestBase) / 4];
    return it != heavy_.end() && !it->second && v != NotTranslated() && v != Translating() &&
           v != Invalidating();
  }

  // fork(): the child gets a copy of all of this memory as it is at that moment, at
  // the same addresses, with only the forking thread. Capture() takes the copy (at
  // any point, also from inside a hook); Restore() turns this world into that child
  // once the steps the parent was in the middle of have run.
  struct Image {
    modavd_chain::Chainer core;
    std::vector<uint64_t> slots, arena;
    std::vector<uint8_t> backing;
    std::map<uint64_t, uint32_t> entries;
    std::set<uint64_t> translating;
    std::map<uint64_t, bool> heavy;
    uint64_t max_guest_size = 0;
  };
  void Capture(Image* img) const {
    img->core = core;
    img->slots = slots_;
    img->arena = arena_;
    img->backing = backing_;
    img->entries = entries_;
    img->translating = translating_;
    img->heavy = heavy_;
    img->max_guest_size = max_guest_size_;
  }
  void Restore(const Image& img) {
    // In place: the code, the slots and the tables stay where the core points.
    CHECK(img.slots.size() == slots_.size() && img.arena.size() == arena_.size() &&
          img.backing.size() == backing_.size());
    core = img.core;
    memcpy(slots_.data(), img.slots.data(), slots_.size() * sizeof(slots_[0]));
    memcpy(arena_.data(), img.arena.data(), arena_.size() * sizeof(arena_[0]));
    memcpy(backing_.data(), img.backing.data(), backing_.size());
    entries_ = img.entries;
    translating_ = img.translating;
    heavy_ = img.heavy;
    max_guest_size_ = img.max_guest_size;
  }

  std::vector<uint8_t> SnapshotStubs() const {
    const uint8_t* s = reinterpret_cast<const uint8_t*>(stubs_);
    return std::vector<uint8_t>(s, s + (outside_ - stubs_));
  }

 private:
  static void AfterWrite(void* ctx, uint64_t site) {
    World* w = static_cast<World*>(ctx);
    if (++w->writes_ == w->corrupt_write_) reinterpret_cast<uint8_t*>(site)[11] ^= 0x01;
  }
  static void InAfterPublish(void* ctx, int point) {
    World* w = static_cast<World*>(ctx);
    if (!w->in_after_publish || point != w->in_after_publish_point) return;
    std::function<void()> steps = std::move(w->in_after_publish);
    w->in_after_publish = nullptr;
    steps();
  }
  static void InDisable(void* ctx, uint32_t walked) {
    World* w = static_cast<World*>(ctx);
    if (w->in_disable) w->in_disable(walked);
  }
  static void Append64(std::vector<uint8_t>* b, uint64_t v) {
    for (int i = 0; i < 8; ++i) b->push_back(static_cast<uint8_t>(v >> (8 * i)));
  }

  uint8_t text_[4096] = {};
  std::vector<uint64_t> slots_;
  std::vector<uint8_t> backing_;
  std::vector<uint64_t> arena_;
  uint64_t window_ = 0, stubs_ = 0, pads_ = 0, outside_ = 0, next_in_ = 0, next_out_ = 0;
  uint32_t max_targets_ = 0;
  std::map<uint64_t, uint32_t> entries_;  // the translator's map: pc -> guest size
  std::set<uint64_t> translating_;
  std::map<uint64_t, bool> heavy_;       // pc -> its slot holds heavy (true) or light code
  int corrupt_write_ = 0, writes_ = 0;
  uint64_t max_guest_size_ = 0;
  uint32_t last_accepted_ = 0;
};

// Deterministic pseudo-random numbers for the stress cases.
struct Rng {
  uint64_t s;
  explicit Rng(uint64_t seed) : s(seed) {}
  uint64_t Next() {
    s ^= s << 13;
    s ^= s >> 7;
    s ^= s << 17;
    return s;
  }
  uint64_t Below(uint64_t n) { return Next() % n; }
};

}  // namespace chain_test

#endif  // MODAVD_BRIDGE_TESTS_CHAIN_FAKE_WORLD_H_
