/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
#include "chain_table.h"

#include <string.h>

// The lock-free front of the invalidation hooks (FastInvalidateBegin / End) is
// argued for under the x86-64 memory model (NOTES.md 7.1, F6): the translator's
// slot stores are its own locked instructions, not atomics of ours. On a weaker
// model the argument needs at least a full fence before FastInvalidateEnd() reads
// the filter again and a check that InvalidateGuestRange and SetTranslatedAndUnlock
// serialise on the same translator lock; until somebody has done both, do not build.
#if !defined(__x86_64__)
#error "chain_table.cc: the lock-free invalidation front is only argued for x86-64"
#endif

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

constexpr size_t kScanBatch = PublishScan::kBatch;  // exits handled per pass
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

constexpr size_t kFilterBitsPerTarget = 16;

// 16 filter bits per possible target: with every target on a page of its own one
// lookup in sixteen would still be a false "something is here" (which only costs
// the locked path), and real code has many targets per page.
inline size_t FilterBits(uint32_t max_targets) {
  const size_t bits = static_cast<size_t>(max_targets) * kFilterBitsPerTarget;
  return bits < 64 ? 64 : bits;
}

// Which filter bit a guest page gets. Guest code and the ranges a guest flushes
// are both long runs of consecutive pages; a multiplicative hash maps two such
// runs onto two copies of the same lattice, which either never meet or meet along
// their whole length. A full mix makes a clash a matter of how full the filter is.
inline uint32_t FilterHash(uint64_t page) {
  uint64_t x = page;
  x ^= x >> 33;
  x *= 0xff51afd7ed558ccdull;
  x ^= x >> 33;
  x *= 0xc4ceb9fe1a85ec53ull;
  x ^= x >> 33;
  return static_cast<uint32_t>(x);
}

// Start of the probe for a free ticket: threads have different stacks, so each
// tends to come back to the slot (and cache line) it used last time. No TLS.
inline unsigned TicketHint() {
  const uintptr_t here = reinterpret_cast<uintptr_t>(__builtin_frame_address(0));
  return static_cast<unsigned>((here >> 14) * 0x9e3779b1u >> 16);
}

}  // namespace

size_t Chainer::ArenaBytes(uint32_t max_targets, uint32_t max_sites) {
  size_t n = static_cast<size_t>(max_targets) * 2 * sizeof(uint32_t) * 2;  // two hash tables
  n += static_cast<size_t>(max_targets) * sizeof(Target);
  n += static_cast<size_t>(max_sites) * sizeof(Site);
  n += FilterBits(max_targets) / 8;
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
  p += static_cast<size_t>(config.max_sites) * sizeof(Site);
  page_filter_ = reinterpret_cast<uint64_t*>(p);
  filter_mask_ = static_cast<uint32_t>(FilterBits(config.max_targets) - 1);
  n_sites_ = 0;
  bucket_mask_ = static_cast<uint32_t>(nb - 1);
  n_targets_ = 0;
  inflight_ = 0;
  n_ranges_ = 0;
  untracked_ = 0;
  max_guest_seen_ = 0;
  for (FastSlot& s : fast_) s = FastSlot();
  fast_off_ = 0;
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
  SetHost(t, 0);
  t->first_site = 0;
  t->n_sites = 0;
  t->state = kUnlinked;
  t->pad_ready = 0;
  // Before anything else can find this target, let alone give it host code or link
  // it: the lock-free front of the invalidation hooks reads this bit to decide
  // that a page has nothing for it to do (FastInvalidateBegin / End).
  MarkPage(pc >> kPageShift);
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
  // PublishNeedsLock() walks this table without the lock: one store, after the
  // record it leads to is whole.
  __atomic_store_n(&buckets_[h], index + 1, __ATOMIC_RELEASE);
  c_.targets = n_targets_;
  return t;
}

// The one field of a record that is read without the lock (PublishNeedsLock()).
void Chainer::SetHost(Target* t, uint64_t host) {
  __atomic_store_n(&t->host, host, __ATOMIC_RELEASE);
}

// --- what a publication does without the lock (NOTES.md 7.3) ----------------------
bool Chainer::PublishNeedsLock(uint64_t pc) const {
  if (!ready_) return false;  // BeforePublish() would return at once
  if (!cfg_.fast_publish) return true;
  // Off for good: BeforePublish() returns at once as well.
  if (__atomic_load_n(&fast_off_, __ATOMIC_SEQ_CST) != 0) return false;
  // The caller's translator has just stored "translating" into pc's slot
  // (LockForTranslation). That store goes before the reads below: it pairs with the
  // fence AfterPublish() puts between giving a record its heavy code and looking at
  // the slot again, so that at least one side sees the other (NOTES.md 7.3). On
  // x86-64 the full fence orders the translator's own store too, whatever
  // instruction made it.
  __atomic_thread_fence(__ATOMIC_SEQ_CST);
  // Records are only ever added, never moved, and a bucket is written once, after
  // its record is complete: this walk sees the table as it was at some moment
  // during the call.
  for (uint32_t h = HashOf(pc) & bucket_mask_;; h = (h + 1) & bucket_mask_) {
    const uint32_t v = __atomic_load_n(&buckets_[h], __ATOMIC_ACQUIRE);
    if (v == 0) return false;  // no record: nothing the tripwire could be about
    const Target* t = &targets_[v - 1];
    if (t->pc == pc) return __atomic_load_n(&t->host, __ATOMIC_ACQUIRE) != 0;
  }
}

void Chainer::ScanForPublish(uint64_t code, uint32_t size, PublishScan* out) const {
  out->code = 0;
  out->size = 0;
  out->n = 0;
  out->batches = 0;
  if (!ready_ || !cfg_.fast_publish || code == 0 ||
      __atomic_load_n(&fast_off_, __ATOMIC_SEQ_CST) != 0) {
    return;
  }
  // In the batches BeforePublish() walks a region in, with the running counts
  // after each: it stops after the batch in which chaining was turned off, and the
  // counts must then be those of the part walked.
  ScanStats st;
  size_t cursor = 0;
  for (uint32_t b = 0; b < PublishScan::kBatches; ++b) {
    const size_t n = ScanExits(reinterpret_cast<const uint8_t*>(code), size, cfg_.scan,
                               out->sites + b * PublishScan::kBatch, PublishScan::kBatch, &st,
                               &cursor);
    out->n += static_cast<uint32_t>(n);
    out->stats_after[b] = st;
    out->cursor_after[b] = cursor;
    out->batches = b + 1;
    if (n < PublishScan::kBatch) break;
  }
  out->code = code;
  out->size = size;
  // The buckets BeforePublish() will look these up in, on their way into the
  // cache while the caller takes its lock. No effect on what it finds.
  for (uint32_t i = 0; i < out->n; ++i) {
    __builtin_prefetch(&buckets_[HashOf(out->sites[i].pc) & bucket_mask_]);
  }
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
  const uint64_t widening = __atomic_load_n(&max_guest_seen_, __ATOMIC_RELAXED);
  if (inflight_ != 0) {
    if (untracked_ != 0) return true;
    for (unsigned i = 0; i < n_ranges_; ++i) {
      if (pc >= Widen(ranges_[i].start, widening) && pc < ranges_[i].end) return true;
    }
  }
  // Invalidations that went through the lock-free front: their tickets.
  for (const FastSlot& s : fast_) {
    const uint64_t word = __atomic_load_n(&s.range, __ATOMIC_SEQ_CST);
    if (word == 0) continue;
    const uint64_t start = word >> 16;
    if (pc >= Widen(start, widening) && pc < start + (word & kFastMaxBytes)) return true;
  }
  return false;
}

unsigned Chainer::invalidations_in_flight() const {
  unsigned n = inflight_;
  for (const FastSlot& s : fast_) n += __atomic_load_n(&s.range, __ATOMIC_SEQ_CST) != 0 ? 1 : 0;
  return n;
}

Counters Chainer::Snapshot() const {
  Counters c = c_;
  for (const FastSlot& s : fast_) {
    const uint64_t calls = __atomic_load_n(&s.calls, __ATOMIC_RELAXED);
    const uint64_t max_bytes = __atomic_load_n(&s.max_bytes, __ATOMIC_RELAXED);
    c.inv_fast += calls;
    c.inv_calls += calls;
    c.inv_bytes += __atomic_load_n(&s.bytes, __ATOMIC_RELAXED);
    if (max_bytes > c.inv_max_bytes) c.inv_max_bytes = max_bytes;
  }
  c.max_guest_seen = __atomic_load_n(&max_guest_seen_, __ATOMIC_RELAXED);
  return c;
}

void Chainer::MarkPage(uint64_t page) {
  const uint32_t bit = FilterHash(page) & filter_mask_;
  const uint64_t mask = uint64_t{1} << (bit & 63);
  uint64_t* word = &page_filter_[bit >> 6];
  // The common case (the page already has a target) stays a plain load.
  if ((__atomic_load_n(word, __ATOMIC_RELAXED) & mask) == 0) {
    __atomic_fetch_or(word, mask, __ATOMIC_SEQ_CST);
  }
}

bool Chainer::AnyTargetPage(uint64_t first_page, uint64_t last_page) const {
  for (uint64_t page = first_page;; ++page) {
    const uint32_t bit = FilterHash(page) & filter_mask_;
    if ((__atomic_load_n(&page_filter_[bit >> 6], __ATOMIC_SEQ_CST) >> (bit & 63)) & 1) return true;
    if (page == last_page) return false;
  }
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

// Every exit a scan made ahead of the lock found is still the 12 bytes it saw, and
// the bytes in front of it still name the same guest pc (R2). By construction they
// always are (the region is not published and belongs to the caller, G4); if they
// ever are not, the scan is dropped and the region scanned again under the lock.
// So everything that is written (the exit) or recorded (its target, by pc and
// slot) agrees with the region's bytes as they are now. What this does not cover
// is the rest of the region: a shape that appeared or went away elsewhere would
// change only the counters of a scan that is used anyway (NOTES.md 7.3).
bool Chainer::ScanStillHolds(const PublishScan& scan) const {
  const uint8_t* code = reinterpret_cast<const uint8_t*>(scan.code);
  for (uint32_t i = 0; i < scan.n; ++i) {
    const ExitSite& site = scan.sites[i];
    uint64_t imm = 0;
    if (DecodeExit(code + site.offset, scan.code + site.offset, &imm) != ExitForm::kOriginal ||
        imm != site.slot || !AnchorStillNames(code, scan.size, cfg_.scan, site)) {
      return false;
    }
  }
  return true;
}

uint32_t Chainer::BeforePublish(uint64_t pc, uint64_t slot, uint64_t code, uint32_t size,
                                bool heavy, const PublishScan* scan) {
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
    SetHost(self, 0);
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
  ScanStats st;
  size_t cursor = 0;
  bool walked = false;
  // The walk is batch by batch, and it stops after the batch in which chaining was
  // turned off. With a scan made ahead of the lock the batches are the ones
  // ScanForPublish() cut, with the counts it noted after each, so the outcome is
  // the walk's in every case.
  if (scan != nullptr && scan->code == code && scan->size == size && scan->batches != 0 &&
      ScanStillHolds(*scan)) {
    for (uint32_t b = 0; b < scan->batches; ++b) {
      const uint32_t first = b * static_cast<uint32_t>(kScanBatch);
      const uint32_t n = scan->n - first < kScanBatch ? scan->n - first
                                                       : static_cast<uint32_t>(kScanBatch);
      if (rewrite) {
        for (uint32_t i = 0; i < n && !disabled(); ++i) RewriteExit(code, scan->sites[first + i]);
      }
      st = scan->stats_after[b];
      cursor = scan->cursor_after[b];
      if (n < kScanBatch || disabled()) {
        walked = true;
        break;
      }
    }
  }
  // Without one, or past its last batch (a region with more exits than it holds).
  ExitSite batch[kScanBatch];
  while (!walked) {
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

void Chainer::AfterPublish(uint64_t pc, uint64_t slot, uint64_t code, bool heavy,
                           uint64_t max_guest_size) {
  if (!ready_ || disabled() || !heavy) return;
  // Before the Link() below: the lock-free front of the invalidation hooks widens
  // by max_guest_seen_ and must reach back at least as far as this region is long.
  NoteMaxGuestSize(max_guest_size);
  // "Published" means the slot holds exactly this code now. If the translation
  // was invalidated while it was being made, the translator dropped it and the
  // slot says something else; so does a slot that was invalidated again already.
  if (!SlotHolds(slot, code)) {
    ++c_.heavy_lost;
    return;
  }
  Target* t = Find(pc);
  if (t == nullptr || t->slot != slot) {
    ++c_.heavy_published;
    return;
  }
  if (cfg_.test_in_after_publish != nullptr) cfg_.test_in_after_publish(cfg_.test_ctx, 0);
  SetHost(t, code);
  if (cfg_.test_in_after_publish != nullptr) cfg_.test_in_after_publish(cfg_.test_ctx, 1);
  // The look at the slot above and the store just made are not one step: a light
  // publication of this pc does not take the lock when it finds no heavy code in
  // the record (PublishNeedsLock()), so its whole run can fall between them — the
  // slot left this code, and that publication did not see the store. Hence: store,
  // full fence, look again. The other side does "slot store (LockForTranslation),
  // full fence, read host", so at least one of the two sees the other: either it
  // sees this record's code and takes the lock (then it waits for us, and finds
  // what we leave), or we see the slot has moved on. NOTES.md 7.3.
  __atomic_thread_fence(__ATOMIC_SEQ_CST);
  if (!SlotHolds(slot, code)) {
    SetHost(t, 0);
    ++c_.heavy_lost;
    // Taken by an invalidation whose first half ran before this locked section:
    // nothing more to do. Without one, the slot left heavy code behind the hooks'
    // back, which is what the tripwire is there to report. Report it here: the
    // light publication that would have tripped it may have skipped the lock.
    if (!InFlight(pc)) {
      ++c_.tripwire;
      if (cfg_.mode >= kModeLink) DisableAll(kDisabledTripwire);
    }
    return;
  }
  ++c_.heavy_published;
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

// The second half of an invalidation, on either path. The translator has rewritten
// the slots. Whatever still has its heavy code was only swept in by the widened
// range. A target that is linked here was linked by another thread between our two
// halves (its region was published in that gap): if the invalidation took its
// slot, the link goes now, before the caller is told the range is invalid.
void Chainer::SettleRange(uint64_t start, uint64_t end, uint64_t max_guest_size) {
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
    SetHost(t, 0);
    t->state = kUnlinked;
  });
}

void Chainer::AfterInvalidate(uint64_t start, uint64_t end, uint64_t max_guest_size) {
  if (!ready_ || disabled()) return;
  NoteMaxGuestSize(max_guest_size);
  SettleRange(start, end, max_guest_size);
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

// --- the lock-free front of the invalidation hooks -------------------------------
// What the locked first half exists for, and why none of it is needed when no
// target was ever recorded on the pages of the widened range:
//   - it sends every *linked* target in the range back to its stub before the
//     translator touches the slots: a linked target has a record, a record sets
//     its page's filter bit before it can be found (FindOrCreate), so with every
//     bit clear nothing in the range is linked;
//   - it publishes the range as "in flight" so that a slot the translator is
//     about to take is not mistaken for one that changed behind our back: the
//     ticket does that, one word, readable by InFlight() under the caller's lock;
//   - it counts the call: the ticket's holder counts it in the ticket's slot.
// A target recorded (and possibly linked) after the bits were read is the race the
// locked path has between its halves as well; FastInvalidateEnd() reads the bits
// again after the translator is done and hands such a range to the locked second
// half. A target recorded after that second read can only be linked by a check of
// its slot that runs after the translator finished, so it is linked to code this
// invalidation did not take.
int Chainer::FastInvalidateBegin(uint64_t start, uint64_t end, uint64_t max_guest_size,
                                 int* why) {
  int unused_why;
  if (why == nullptr) why = &unused_why;
  *why = kWhyNone;
  if (!ready_ || !cfg_.fast_invalidate) {
    *why = kWhyOff;
    return kFastRefused;
  }
  if (__atomic_load_n(&fast_off_, __ATOMIC_SEQ_CST) != 0) return kFastOff;
  // A ticket describes [start, start + len) with a 48-bit start and a 16-bit len.
  if (end <= start || end - start > kFastMaxBytes || (start >> 48) != 0) {
    *why = kWhyRange;
    return kFastRefused;
  }
  NoteMaxGuestSize(max_guest_size);
  // At least the size of every heavy region that is linked right now: AfterPublish
  // links only after the caller noted the region's size (see NoteMaxGuestSize()).
  const uint64_t widening = __atomic_load_n(&max_guest_seen_, __ATOMIC_SEQ_CST);
  const uint64_t first = Widen(start, widening) >> kPageShift;
  const uint64_t last = (end - 1) >> kPageShift;
  if (last - first >= kFastMaxPages) {
    *why = kWhyPages;
    return kFastRefused;
  }
  if (AnyTargetPage(first, last)) {
    *why = kWhyBit;
    return kFastRefused;
  }
  const uint64_t word = (start << 16) | (end - start);
  for (unsigned n = 0, i = TicketHint() % kFastSlots; n < kFastSlots; ++n, i = (i + 1) % kFastSlots) {
    FastSlot* s = &fast_[i];
    uint64_t expected = 0;
    if (__atomic_load_n(&s->range, __ATOMIC_RELAXED) != 0 ||
        !__atomic_compare_exchange_n(&s->range, &expected, word, false, __ATOMIC_SEQ_CST,
                                     __ATOMIC_RELAXED)) {
      continue;
    }
    // Ours until it is released: plain updates, atomic only for the reader.
    const uint64_t bytes = end - start;
    __atomic_store_n(&s->calls, __atomic_load_n(&s->calls, __ATOMIC_RELAXED) + 1, __ATOMIC_RELAXED);
    __atomic_store_n(&s->bytes, __atomic_load_n(&s->bytes, __ATOMIC_RELAXED) + bytes, __ATOMIC_RELAXED);
    if (bytes > __atomic_load_n(&s->max_bytes, __ATOMIC_RELAXED)) {
      __atomic_store_n(&s->max_bytes, bytes, __ATOMIC_RELAXED);
    }
    return static_cast<int>(i);
  }
  *why = kWhyTickets;
  return kFastRefused;  // more invalidations at once than there are tickets
}

void Chainer::CountFastRefusal(int why) {
  if (!ready_ || disabled()) return;
  switch (why) {
    case kWhyRange: ++c_.inv_refused_range; break;
    case kWhyPages: ++c_.inv_refused_pages; break;
    case kWhyBit: ++c_.inv_refused_bit; break;
    case kWhyTickets: ++c_.inv_refused_tickets; break;
    case kWhyUnadopted: ++c_.inv_refused_unadopted; break;
    default: break;  // kWhyOff: the switch is off, every call is refused
  }
}

bool Chainer::FastInvalidateEnd(int ticket, uint64_t start, uint64_t end, uint64_t max_guest_size) {
  // The translator widened by the max_guest_size_ it saw under its own lock, which
  // is no larger than what the caller read after it returned.
  NoteMaxGuestSize(max_guest_size);
  const uint64_t widening = __atomic_load_n(&max_guest_seen_, __ATOMIC_SEQ_CST);
  const uint64_t first = Widen(start, widening) >> kPageShift;
  const uint64_t last = (end - 1) >> kPageShift;
  // The ticket must still be out when this answers false: until the caller's
  // FastInvalidateFinish() has settled the range under the lock, a lock holder that
  // finds a target of this range with its slot taken tells the tripwire apart from
  // this invalidation only by the ticket (Q1; invalidate_test
  // a_lock_holder_between_end_and_finish_still_sees_the_ticket).
  if (last - first >= kFastMaxPages || AnyTargetPage(first, last)) return false;
  // A plain store: a reader that still sees the ticket for a moment only treats
  // this range as in flight a moment longer.
  __atomic_store_n(&fast_[ticket].range, 0, __ATOMIC_RELEASE);
  return true;
}

void Chainer::FastInvalidateFinish(int ticket, uint64_t start, uint64_t end,
                                   uint64_t max_guest_size) {
  // Like the locked halves: once chaining is off nothing is counted.
  if (ready_ && !disabled()) {
    ++c_.inv_fast_escalated;
    NoteMaxGuestSize(max_guest_size);
    SettleRange(start, end, max_guest_size);
  }
  // Released under the caller's lock: whoever asks InFlight() about a target of
  // this range either ran before the settling above (and sees the ticket) or after
  // it (and finds the target without host code).
  __atomic_store_n(&fast_[ticket].range, 0, __ATOMIC_SEQ_CST);
}

void Chainer::DisableAll(int reason) {
  // Done means the walk below has finished, not that a reason is set: a fork child
  // that copied this walk half done (no fork handler held the lock: a guest clone in
  // a process without the companion's guard, a prepare that gave up) finds the
  // reason set and the rest of the exits still linked, and comes here to adopt.
  if (!ready_ || __atomic_load_n(&fast_off_, __ATOMIC_SEQ_CST) != 0) return;
  if (disable_reason_ == kNotDisabled) {
    disable_reason_ = reason != kNotDisabled ? reason : kDisabledExternal;
  }
  // By index, not through the hash: correct even on tables inherited half-updated
  // by a fork child.
  for (uint32_t i = 0; i < n_targets_; ++i) {
    if (cfg_.test_in_disable != nullptr) cfg_.test_in_disable(cfg_.test_ctx, i);
    Target* t = &targets_[i];
    if (cfg_.mode >= kModeLink && t->first_site != 0) {
      if (t->state == kLinked) c_.disable_unlinked += t->n_sites;
      PointSitesAt(t, StubOf(t), t->state == kLinked);
    }
    t->state = kUnlinked;
    SetHost(t, 0);
  }
  c_.linked_targets = 0;
  c_.linked_sites = 0;
  // Only now. The lock-free front forwards an invalidation without the lock once it
  // sees this; seen before the walk was through, such a call could return while an
  // exit into its range still jumped straight to code it took. Until then the front
  // goes on as if chaining were on: what it refuses waits for this lock (and then
  // finds chaining off), what it lets through is a range no target was ever on.
  __atomic_store_n(&fast_off_, 1, __ATOMIC_SEQ_CST);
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
    SetHost(t, 0);
    t->state = kUnlinked;
  }
  inflight_ = 0;
  n_ranges_ = 0;
  untracked_ = 0;
  // Tickets held by threads that do not exist in this process.
  for (FastSlot& s : fast_) __atomic_store_n(&s.range, 0, __ATOMIC_SEQ_CST);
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
