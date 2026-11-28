/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
#include "chain_table.h"

#include <string.h>

namespace modavd_chain {

// One record per guest pc that either has heavy code or is the target of a
// rewritten exit. Records are never moved or freed.
struct Chainer::Target {
  uint64_t pc;
  uint64_t slot;          // address of pc's dispatch slot
  uint64_t host;          // heavy host entry the slot held when last checked; 0 = none
  uint32_t first_site;    // index + 1 into sites_; 0 = none
  uint32_t n_sites;
  uint32_t next_in_page;  // index + 1 of the next target on the same guest 4 KiB page
  uint8_t state;          // kUnlinked / kLinked / kSuspended
  uint8_t pad_ready;      // verify mode: its rcx pad has been written whole once
  uint8_t unused[2];
};

// One record per rewritten exit. Kept for good, also after the region it sits in
// has been invalidated: a thread may still be running that code.
struct Chainer::Site {
  uint64_t rel;   // address of the 4-aligned rel32 field
  uint32_t next;  // index + 1
  uint32_t pad;
};

namespace {

constexpr size_t kScanBatch = 32;  // exits handled per pass; keeps the stack frame small
constexpr uint64_t kPageShift = 12;

inline uint32_t HashOf(uint64_t key) {
  return static_cast<uint32_t>((key * 0x9e3779b97f4a7c15ull) >> 32);
}

// --- the three assumptions the links rest on, in one place ---------------------
// (design.md section 5 and 11; verify.md section 3). Each has exactly one home so
// that a different answer changes one function.

// (1) "Slot writers are a closed set": a slot that held heavy code can only leave
// that state through TranslationCache::InvalidateGuestRange, which the hooks
// bracket. Every decision to link, relink or keep a link is this comparison.
inline uint64_t LoadSlot(uint64_t slot) {
  return __atomic_load_n(reinterpret_cast<const uint64_t*>(slot), __ATOMIC_ACQUIRE);
}
inline bool SlotHolds(uint64_t slot, uint64_t host) { return host != 0 && LoadSlot(slot) == host; }

// (2) "An aligned rel32 rewrite is seen whole by other cores": the only write the
// chainer ever makes to code another thread may be executing. One aligned 4-byte
// store; the instruction boundary does not move. To go through an int3 transition
// instead (write CC over the E9, sync cores, write rel32, sync, restore E9), this
// is the function to change — callers pass every live retarget through it.
inline void PublishRel32(uint64_t rel_addr, uint32_t value) {
  __atomic_store_n(reinterpret_cast<uint32_t*>(rel_addr), value, __ATOMIC_RELEASE);
}

// (3) "rcx is dead on entry to a heavy region" (premises.md 2: no counterexample in
// 84,032 regions): a linked exit jumps straight to the target's first instruction
// without loading rcx. Chainer::LinkDest() is the one place that decides where a
// linked exit lands; in verify mode it is the target's rcx pad, which loads a
// non-canonical value first, so a reader of rcx faults instead of going wrong.

}  // namespace

size_t Chainer::ArenaBytes(uint32_t max_targets, uint32_t max_sites) {
  size_t n = static_cast<size_t>(max_targets) * 2 * sizeof(uint32_t) * 2;  // two hash tables
  n += static_cast<size_t>(max_targets) * sizeof(Target);
  n += static_cast<size_t>(max_sites) * sizeof(Site);
  return n;
}

bool Chainer::Init(const CoreConfig& config) {
  ready_ = false;
  if (config.arena == nullptr || config.max_targets == 0 ||
      (config.max_targets & (config.max_targets - 1)) != 0 ||
      config.arena_size < ArenaBytes(config.max_targets, config.max_sites) ||
      (reinterpret_cast<uintptr_t>(config.arena) & 7) != 0 ||
      config.scan.expected_slot == nullptr) {
    return false;
  }
  if (config.mode >= kModeRewrite &&
      (config.stubs == nullptr || config.max_sites == 0 ||
       config.window_begin >= config.window_end || config.slot_translating == 0 ||
       config.slot_invalidating == 0)) {
    return false;
  }
  if (config.pads != nullptr &&
      (config.mode < kModeLink || (reinterpret_cast<uintptr_t>(config.pads) & 15) != 0)) {
    return false;
  }
  cfg_ = config;
  const size_t nb = static_cast<size_t>(config.max_targets) * 2;
  uint8_t* p = config.arena;
  buckets_ = reinterpret_cast<uint32_t*>(p);
  p += nb * sizeof(uint32_t);
  page_buckets_ = reinterpret_cast<uint32_t*>(p);
  p += nb * sizeof(uint32_t);
  targets_ = reinterpret_cast<Target*>(p);
  p += static_cast<size_t>(config.max_targets) * sizeof(Target);
  sites_ = reinterpret_cast<Site*>(p);
  n_sites_ = 0;
  bucket_mask_ = static_cast<uint32_t>(nb - 1);
  n_targets_ = 0;
  inflight_ = 0;
  n_ranges_ = 0;
  untracked_ = 0;
  max_guest_seen_ = 0;
  disable_reason_ = kNotDisabled;
  c_ = Counters();
  ready_ = true;
  return true;
}

Chainer::Target* Chainer::Find(uint64_t pc) const {
  for (uint32_t h = HashOf(pc) & bucket_mask_;; h = (h + 1) & bucket_mask_) {
    const uint32_t v = buckets_[h];
    if (v == 0) return nullptr;
    if (targets_[v - 1].pc == pc) return &targets_[v - 1];
  }
}

Chainer::Target* Chainer::FindOrCreate(uint64_t pc, uint64_t slot) {
  uint32_t h = HashOf(pc) & bucket_mask_;
  for (;; h = (h + 1) & bucket_mask_) {
    const uint32_t v = buckets_[h];
    if (v == 0) break;
    if (targets_[v - 1].pc == pc) return &targets_[v - 1];
  }
  if (n_targets_ >= cfg_.max_targets) {
    ++c_.table_full;
    return nullptr;
  }
  const uint32_t index = n_targets_;
  Target* t = &targets_[index];
  t->pc = pc;
  t->slot = slot;
  t->host = 0;
  t->first_site = 0;
  t->n_sites = 0;
  t->state = kUnlinked;
  t->pad_ready = 0;
  // Stage 2 and up only: in the counting mode nothing outside the arena is written.
  if (cfg_.mode >= kModeRewrite && cfg_.stubs != nullptr) {
    EncodeStub(cfg_.stubs + static_cast<size_t>(index) * kStubLen, slot);
  }
  // Chain it into its guest page. The bucket holds the newest target of the page.
  const uint64_t page = pc >> kPageShift;
  uint32_t ph = HashOf(page ^ 0x5bd1e995u) & bucket_mask_;
  for (;; ph = (ph + 1) & bucket_mask_) {
    const uint32_t v = page_buckets_[ph];
    if (v == 0 || (targets_[v - 1].pc >> kPageShift) == page) break;
  }
  t->next_in_page = page_buckets_[ph];
  // The record is complete before anything points at it: a fork child that
  // inherits a half-done insert sees either none of it or all of it.
  page_buckets_[ph] = index + 1;
  n_targets_ = index + 1;
  buckets_[h] = index + 1;
  c_.targets = n_targets_;
  return t;
}

template <typename Fn>
void Chainer::ForEachTargetInRange(uint64_t lo, uint64_t hi, Fn fn) {
  if (hi <= lo || n_targets_ == 0) return;
  const uint64_t first = lo >> kPageShift;
  const uint64_t last = (hi - 1) >> kPageShift;
  if (last - first >= n_targets_) {
    // Wider than the table is long: walking every target is cheaper.
    ++c_.inv_full_scans;
    for (uint32_t i = 0; i < n_targets_; ++i) {
      Target* t = &targets_[i];
      if (t->pc >= lo && t->pc < hi) fn(t);
    }
    return;
  }
  for (uint64_t page = first;; ++page) {
    uint32_t ph = HashOf(page ^ 0x5bd1e995u) & bucket_mask_;
    uint32_t v;
    for (;; ph = (ph + 1) & bucket_mask_) {
      v = page_buckets_[ph];
      if (v == 0 || (targets_[v - 1].pc >> kPageShift) == page) break;
    }
    while (v != 0) {
      Target* t = &targets_[v - 1];
      v = t->next_in_page;
      if (t->pc >= lo && t->pc < hi) fn(t);
    }
    if (page == last) break;
  }
}

uint64_t Chainer::StubOf(const Target* t) const {
  return reinterpret_cast<uint64_t>(cfg_.stubs) +
         static_cast<uint64_t>(t - targets_) * kStubLen;
}

uint64_t Chainer::PadOf(const Target* t) const {
  return reinterpret_cast<uint64_t>(cfg_.pads) + static_cast<uint64_t>(t - targets_) * kPadLen;
}

uint64_t Chainer::LinkDest(const Target* t) const {
  return cfg_.pads != nullptr ? PadOf(t) : t->host;
}

// Points the target's pad at its current host code before any exit is pointed at
// the pad. The first time the whole pad is written (nothing can reach it yet);
// afterwards only its rel32, with the one store live code is ever written with: a
// thread still inside the pad from an earlier link then continues at the new code,
// which is what its slot says now.
bool Chainer::PreparePad(Target* t) {
  const uint64_t pad = PadOf(t);
  uint8_t bytes[kPadLen];
  if (!EncodePad(bytes, pad, cfg_.rcx_poison, t->host)) return false;
  if (t->pad_ready == 0) {
    memcpy(reinterpret_cast<void*>(pad), bytes, kPadLen);
    t->pad_ready = 1;
  } else {
    uint32_t rel;
    memcpy(&rel, bytes + kPadRelOffset, sizeof(rel));
    PublishRel32(pad + kPadRelOffset, rel);
    ++c_.pad_writes;
  }
  return true;
}

bool Chainer::InFlight(uint64_t pc) const {
  if (inflight_ == 0) return false;
  if (untracked_ != 0) return true;
  for (unsigned i = 0; i < n_ranges_; ++i) {
    if (pc >= Widen(ranges_[i].start, max_guest_seen_) && pc < ranges_[i].end) return true;
  }
  return false;
}

// Rewrites one exit of a region nobody can execute yet (its slot still says
// "translating"), so plain writes are fine here.
void Chainer::RewriteExit(uint64_t code, const ExitSite& exit) {
  Target* t = FindOrCreate(exit.pc, exit.slot);
  if (t == nullptr) return;  // table full: the exit stays as the translator wrote it
  if (t->slot != exit.slot) {
    // R4 makes the slot a function of the pc, so this cannot happen while the
    // table is what we think it is.
    ++c_.slot_conflict;
    DisableAll(kDisabledSlotConflict);
    return;
  }
  if (n_sites_ >= cfg_.max_sites) {
    ++c_.table_full;
    return;
  }
  const uint64_t site = code + exit.offset;
  uint64_t dest = StubOf(t);
  bool linked = false;
  if (cfg_.mode >= kModeLink && t->state == kLinked) {
    if (SlotHolds(t->slot, t->host)) {
      dest = LinkDest(t);  // the pad, if any, was pointed at t->host by Link()
      linked = true;
    } else if (!InFlight(t->pc)) {
      // Linked, the slot says otherwise, and no invalidation is under way.
      ++c_.tripwire;
      DisableAll(kDisabledTripwire);
      return;
    }
    // else: an invalidation on another thread has taken the slot and unlinks the
    // target in its second half; this exit starts out at the stub.
  }
  uint8_t bytes[kExitLen];
  if (!EncodeExit(bytes, site, dest)) {
    ++c_.left_unreachable;
    return;
  }
  memcpy(reinterpret_cast<void*>(site), bytes, kExitLen);
  if (cfg_.test_after_write != nullptr) cfg_.test_after_write(cfg_.test_ctx, site);
  if (cfg_.self_check) {
    uint64_t back = 0;
    uint8_t now[kExitLen];
    memcpy(now, reinterpret_cast<const void*>(site), kExitLen);
    if (DecodeExit(now, site, &back) != ExitForm::kRewritten || back != dest) {
      // Not recorded as a site, so a disable could never send it back: put the
      // translator's bytes back first. Still allowed, nobody can enter the region
      // yet (review-conc C2).
      uint8_t original[kExitLen];
      EncodeOriginalExit(original, exit.slot);
      memcpy(reinterpret_cast<void*>(site), original, kExitLen);
      ++c_.self_check_fail;
      DisableAll(kDisabledSelfCheck);
      return;
    }
  }
  const uint32_t index = n_sites_;
  Site* s = &sites_[index];
  s->rel = ExitRelAddr(site);
  s->next = t->first_site;
  n_sites_ = index + 1;
  t->first_site = index + 1;
  ++t->n_sites;
  c_.sites = n_sites_;
  if (t->state == kLinked) ++c_.linked_sites;  // counted with its target
  if (linked) ++c_.linked_inplace;
}

void Chainer::PointSitesAt(Target* t, uint64_t dest, bool off_heavy) {
  for (uint32_t v = t->first_site; v != 0;) {
    const Site* s = &sites_[v - 1];
    v = s->next;
    uint32_t rel;
    // Both the stub and any heavy code we link to are inside the window, so this
    // always fits; an exit that somehow would not is left where it points.
    if (!Rel32For(s->rel, dest, &rel)) continue;
    PublishRel32(s->rel, rel);
    // A move off heavy code: the caller makes other cores drop what they may
    // already have fetched (membarrier SYNC_CORE) before it returns.
    if (off_heavy) ++c_.unlink_writes;
  }
}

void Chainer::Unlink(Target* t) {
  const bool was_linked = t->state == kLinked;
  if (was_linked) {
    --c_.linked_targets;
    c_.linked_sites -= t->n_sites;
  }
  if (t->first_site != 0) PointSitesAt(t, StubOf(t), was_linked);
  t->state = kUnlinked;
}

void Chainer::Link(Target* t) {
  if (cfg_.pads != nullptr && !PreparePad(t)) {
    ++c_.left_unreachable;  // cannot happen inside the window; never link without the pad
    return;
  }
  if (t->state != kLinked) {
    ++c_.linked_targets;
    c_.linked_sites += t->n_sites;
  }
  t->state = kLinked;
  if (t->first_site != 0) PointSitesAt(t, LinkDest(t), false);
}

uint32_t Chainer::BeforePublish(uint64_t pc, uint64_t slot, uint64_t code, uint32_t size,
                                bool heavy) {
  if (!ready_ || disabled()) return 0;

  // Tripwire. A pc whose heavy code we know about is being published again. That
  // is fine right after an invalidation that is still between its two halves on
  // another thread; otherwise a slot left the heavy state behind our back.
  Target* self = Find(pc);
  if (self != nullptr && self->host != 0) {
    if (!InFlight(pc)) {
      ++c_.tripwire;
      if (cfg_.mode >= kModeLink) {
        DisableAll(kDisabledTripwire);
        return 0;
      }
    } else {
      ++c_.tripwire_benign;
      if (cfg_.mode >= kModeLink) Unlink(self);
    }
    self->host = 0;
    self->state = kUnlinked;
  }
  if (!heavy) return 0;

  ++c_.heavy_regions;
  c_.heavy_bytes += size;
  const bool in_window = InWindow(code, size);
  if (!in_window) ++c_.heavy_outside;

  if (self == nullptr) {
    if (cfg_.scan.expected_slot(cfg_.scan.ctx, pc) != slot) {
      ++c_.self_slot_mismatch;  // never becomes a link target
    } else {
      self = FindOrCreate(pc, slot);
    }
  }

  // Only code nobody can enter yet is rewritten with plain stores: its slot must
  // still say "translating" (or "invalidating", if an invalidation caught it). The
  // translator's own SetTranslatedAndUnlock asserts the same before it publishes,
  // so on 0.2.3 this never fires; it guards a library that publishes differently
  // (review-conc C3).
  bool rewrite = cfg_.mode >= kModeRewrite && in_window;
  if (rewrite) {
    const uint64_t now = LoadSlot(slot);
    if (now != cfg_.slot_translating && now != cfg_.slot_invalidating) {
      ++c_.published_live;
      rewrite = false;
      if (cfg_.mode >= kModeLink) DisableAll(kDisabledLiveRegion);
    }
  }

  const uint8_t* bytes = reinterpret_cast<const uint8_t*>(code);
  ExitSite batch[kScanBatch];
  ScanStats st;
  size_t cursor = 0;
  for (;;) {
    const size_t n = ScanExits(bytes, size, cfg_.scan, batch, kScanBatch, &st, &cursor);
    if (rewrite) {
      for (size_t i = 0; i < n && !disabled(); ++i) RewriteExit(code, batch[i]);
    }
    if (n < kScanBatch || disabled()) break;
  }
  c_.exits += st.accepted;
  c_.exits_adjacent += st.adjacent;
  c_.exits_signal += st.signal_check;
  if (st.accepted > c_.exits_max_region) c_.exits_max_region = st.accepted;
  c_.shape_unknown += st.no_anchor + st.bad_pc + st.bad_slot;
  c_.slot_mismatch += st.slot_mismatch;
  c_.scan_overflow += st.overflow;
  return st.accepted;
}

void Chainer::AfterPublish(uint64_t pc, uint64_t slot, uint64_t code, bool heavy) {
  if (!ready_ || disabled() || !heavy) return;
  // "Published" means the slot holds exactly this code now. If the translation
  // was invalidated while it was being made, the translator dropped it and the
  // slot says something else; so does a slot that was invalidated again already.
  if (!SlotHolds(slot, code)) {
    ++c_.heavy_lost;
    return;
  }
  ++c_.heavy_published;
  Target* t = Find(pc);
  if (t == nullptr || t->slot != slot) return;
  t->host = code;
  if (cfg_.mode < kModeLink) return;
  if (!InWindow(code, 1)) {
    ++c_.target_outside;
    return;
  }
  if (t->n_sites != 0) {
    ++c_.backfill_targets;
    c_.backfilled += t->n_sites;
  }
  Link(t);
}

void Chainer::BeforeInvalidate(uint64_t start, uint64_t end, uint64_t max_guest_size) {
  if (!ready_ || disabled()) return;
  NoteMaxGuestSize(max_guest_size);
  ++inflight_;
  if (n_ranges_ < kMaxRanges) {
    ranges_[n_ranges_++] = {start, end};
  } else {
    ++untracked_;
    ++c_.inv_untracked;
  }
  ++c_.inv_calls;
  const uint64_t bytes = end > start ? end - start : 0;
  c_.inv_bytes += bytes;
  if (bytes > c_.inv_max_bytes) c_.inv_max_bytes = bytes;
  if (cfg_.mode < kModeLink) return;
  // Every linked exit into the range goes back to reading its slot before the
  // translator touches the slots. The slots still hold the old code, so nothing
  // changes for a running thread yet.
  ForEachTargetInRange(Widen(start, max_guest_size), end, [this](Target* t) {
    if (t->state != kLinked) return;
    Unlink(t);
    t->state = kSuspended;
    ++c_.inv_suspended;
  });
}

void Chainer::AfterInvalidate(uint64_t start, uint64_t end, uint64_t max_guest_size) {
  if (!ready_ || disabled()) return;
  NoteMaxGuestSize(max_guest_size);
  // The translator has rewritten the slots. Whatever still has its heavy code was
  // only swept in by the widened range. A target that is linked here was linked by
  // another thread between our two halves (its region was published in that gap):
  // if the invalidation took its slot, the link goes now, before the caller is
  // told the range is invalid.
  ForEachTargetInRange(Widen(start, max_guest_size), end, [this](Target* t) {
    if (t->host == 0) return;
    if (SlotHolds(t->slot, t->host)) {
      if (t->state == kSuspended) {
        Link(t);
        ++c_.inv_relinked;
      }
      return;
    }
    ++c_.inv_heavy_hit;
    if (t->state == kLinked) {
      ++c_.inv_late;
      Unlink(t);
    }
    t->host = 0;
    t->state = kUnlinked;
  });
  if (inflight_ != 0) --inflight_;
  bool found = false;
  for (unsigned i = 0; i < n_ranges_; ++i) {
    if (ranges_[i].start == start && ranges_[i].end == end) {
      ranges_[i] = ranges_[--n_ranges_];
      found = true;
      break;
    }
  }
  if (!found && untracked_ != 0) --untracked_;
}

void Chainer::DisableAll(int reason) {
  if (!ready_ || disabled()) return;
  disable_reason_ = reason != kNotDisabled ? reason : kDisabledExternal;
  // By index, not through the hash: correct even on tables inherited half-updated
  // by a fork child.
  for (uint32_t i = 0; i < n_targets_; ++i) {
    Target* t = &targets_[i];
    if (cfg_.mode >= kModeLink && t->first_site != 0) {
      if (t->state == kLinked) c_.disable_unlinked += t->n_sites;
      PointSitesAt(t, StubOf(t), t->state == kLinked);
    }
    t->state = kUnlinked;
    t->host = 0;
  }
  c_.linked_targets = 0;
  c_.linked_sites = 0;
}

void Chainer::ReconcileAfterFork() {
  if (!ready_ || disabled()) return;
  for (uint32_t i = 0; i < n_targets_; ++i) {
    Target* t = &targets_[i];
    if (t->host == 0) continue;
    if (SlotHolds(t->slot, t->host)) {
      if (cfg_.mode >= kModeLink && t->state == kSuspended) Link(t);
      continue;
    }
    if (t->state == kLinked) Unlink(t);
    t->host = 0;
    t->state = kUnlinked;
  }
  inflight_ = 0;
  n_ranges_ = 0;
  untracked_ = 0;
}

unsigned Chainer::Audit(unsigned budget) {
  if (!ready_ || disabled() || cfg_.mode < kModeLink || n_targets_ == 0) return 0;
  unsigned done = 0;
  for (; done < budget && done < n_targets_; ++done) {
    if (audit_cursor_ >= n_targets_) audit_cursor_ = 0;
    const Target* t = &targets_[audit_cursor_++];
    ++c_.audit_checked;
    bool ok = true;
    uint64_t want = StubOf(t);
    if (t->state == kLinked) {
      // While an invalidation is between its halves a linked target may
      // legitimately have lost its slot; AfterInvalidate deals with it.
      if (!SlotHolds(t->slot, t->host)) {
        if (InFlight(t->pc)) continue;
        ok = false;
      }
      want = LinkDest(t);
      if (cfg_.pads != nullptr) {
        uint64_t poison = 0, dest = 0;
        if (!DecodePad(reinterpret_cast<const uint8_t*>(PadOf(t)), PadOf(t), &poison, &dest) ||
            poison != cfg_.rcx_poison || dest != t->host) {
          ok = false;
        }
      }
    }
    for (uint32_t v = t->first_site; ok && v != 0;) {
      const Site* s = &sites_[v - 1];
      v = s->next;
      const uint32_t rel = __atomic_load_n(reinterpret_cast<const uint32_t*>(s->rel),
                                           __ATOMIC_ACQUIRE);
      const uint8_t opcode = *reinterpret_cast<const uint8_t*>(s->rel - 1);
      if (opcode != 0xe9 || Rel32Dest(s->rel, rel) != want) ok = false;
    }
    uint64_t stub_slot = 0;
    if (ok && (!DecodeStub(reinterpret_cast<const uint8_t*>(StubOf(t)), &stub_slot) ||
               stub_slot != t->slot)) {
      ok = false;
    }
    if (!ok) {
      ++c_.audit_fail;
      DisableAll(kDisabledAudit);
      break;
    }
  }
  return done;
}

Chainer::TargetView Chainer::Lookup(uint64_t pc) const {
  TargetView v;
  if (!ready_) return v;
  const Target* t = Find(pc);
  if (t == nullptr) return v;
  v.found = true;
  v.slot = t->slot;
  v.host = t->host;
  v.state = t->state;
  v.sites = t->n_sites;
  if (cfg_.stubs != nullptr) v.stub = StubOf(t);
  if (cfg_.pads != nullptr) v.pad = PadOf(t);
  return v;
}

}  // namespace modavd_chain
