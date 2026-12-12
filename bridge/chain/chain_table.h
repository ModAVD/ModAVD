/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// The chainer's bookkeeping: which guest pcs have heavy code, which rewritten exits
// jump to which target, and the four operations the hooks drive it with.
//
// No OS calls, no allocation (the caller hands in zero-filled memory), no locking:
// the caller serialises every call (chain_runtime.cc holds its chain lock; the
// host tests are single-threaded and replay interleavings step by step). The one
// exception is the lock-free front of the invalidation hooks, FastInvalidateBegin()
// and FastInvalidateEnd(), the two things a publication does without the lock,
// ScanForPublish() and PublishNeedsLock(), and NoteMaxGuestSize(): any thread, any
// time.
//
// Memory it touches besides its own arena:
//   - dispatch slots: read only, one atomic load at a time;
//   - generated code of a region that is not published yet: its direct exits are
//     rewritten (chain_patch.h) — only inside [window_begin, window_end);
//   - the stub area: one 16-byte stub per target, and in verify mode one 16-byte
//     rcx pad per target (written whole before anything points at it, retargeted
//     through PublishRel32() afterwards);
//   - the rel32 field of exits rewritten earlier, through PublishRel32() only.
#ifndef MODAVD_BRIDGE_CHAIN_CHAIN_TABLE_H_
#define MODAVD_BRIDGE_CHAIN_CHAIN_TABLE_H_

#include <stddef.h>
#include <stdint.h>

#include "chain_patch.h"
#include "chain_scan.h"

namespace modavd_chain {

// What the hooks are allowed to do; follows modavd.chain.stage.
enum Mode : int {
  kModeObserve = 0,  // stages 0 and 1: scan and count, write nothing outside the arena
  kModeRewrite = 2,  // stage 2: rewrite exits of unpublished regions to stubs
  kModeLink = 3,     // stage 3: link, backfill, unlink around invalidation
};

enum DisableReason : int {
  kNotDisabled = 0,
  kDisabledTripwire = 1,     // a linked target was being re-translated without an invalidation
  kDisabledAudit = 2,        // verify mode found a link that does not match its slot
  kDisabledSelfCheck = 3,    // verify mode: bytes just written do not decode
  kDisabledExternal = 4,     // modavd.chain.disable
  kDisabledPreZygoteFork = 5,
  kDisabledUnknownFork = 6,  // a fork child that did not go through the fork guard
  kDisabledSlotConflict = 7, // one guest pc with two slot addresses
  kDisabledLiveRegion = 8,   // stage 3: a heavy region could already be entered when it was to be rewritten
};

struct Counters {
  // translation
  uint64_t heavy_regions = 0;    // heavy regions seen before publication
  uint64_t heavy_bytes = 0;
  uint64_t heavy_outside = 0;    // ... whose code is not inside the window
  uint64_t heavy_published = 0;  // ... that really reached their slot
  uint64_t heavy_lost = 0;       // ... dropped by the translator (invalidated meanwhile)
  uint64_t exits = 0;            // direct exits accepted by the scanner
  uint64_t exits_adjacent = 0;
  uint64_t exits_signal = 0;
  uint64_t exits_max_region = 0;
  uint64_t shape_unknown = 0;    // 48 B9..FF 21 shapes rejected by R2/R3
  uint64_t slot_mismatch = 0;    // rejected by R4
  uint64_t scan_overflow = 0;    // accepted but beyond the per-region buffer
  // tables
  uint64_t targets = 0;
  uint64_t table_full = 0;       // exits or regions not recorded: tables full
  uint64_t slot_conflict = 0;
  uint64_t sites = 0;            // rewritten exits
  uint64_t left_unreachable = 0; // not rewritten: stub out of rel32 reach
  uint64_t published_live = 0;   // heavy regions whose slot was not "translating": not rewritten
  // linking
  uint64_t linked_inplace = 0;   // exits that pointed at heavy code when first written
  uint64_t backfilled = 0;       // exits repointed to a target that became heavy later
  uint64_t backfill_targets = 0;
  uint64_t target_outside = 0;   // heavy targets outside the window: never linked
  uint64_t linked_targets = 0;   // gauge: targets currently linked
  uint64_t linked_sites = 0;     // gauge: exits currently pointing at heavy code
  // invalidation
  uint64_t inv_calls = 0;
  uint64_t inv_bytes = 0;        // sum of (end - start)
  uint64_t inv_max_bytes = 0;
  uint64_t inv_heavy_hit = 0;    // heavy targets that lost their slot to an invalidation
  uint64_t inv_suspended = 0;    // targets unlinked ahead of the translator's invalidation
  uint64_t inv_relinked = 0;     // ... and linked again because their slot did not change
  uint64_t inv_late = 0;         // targets found linked only after the invalidation
  uint64_t inv_full_scans = 0;   // ranges wide enough to walk every target
  // anomalies
  uint64_t tripwire = 0;         // heavy pc re-translated (or its slot found moved on by
                                 // AfterPublish) without an invalidation in flight
  uint64_t tripwire_benign = 0;  // same, but an invalidation was in flight
  uint64_t self_slot_mismatch = 0;
  uint64_t self_check_fail = 0;
  uint64_t audit_checked = 0;
  uint64_t audit_fail = 0;
  uint64_t disable_unlinked = 0; // exits pointed back at their stub by DisableAll
  // live code
  uint64_t unlink_writes = 0;    // rel32 stores that moved an exit off heavy code (to its stub)
  uint64_t pad_writes = 0;       // verify mode: rel32 stores retargeting an rcx pad
  uint64_t inv_untracked = 0;    // invalidations in flight beyond the range table (then any pc counts)
  // the lock-free front (filled in by Snapshot(); inv_calls / inv_bytes / inv_max_bytes
  // there include these calls)
  uint64_t inv_fast = 0;           // invalidations that skipped the locked first half
  uint64_t inv_fast_escalated = 0; // ... whose second half had to take the lock after all
  uint64_t max_guest_seen = 0;     // widest widening seen so far (Snapshot() only)
  // Invalidations the front sent down the locked path, by the reason it gave
  // (Chainer::kWhy*; counted under the caller's lock by CountFastRefusal). The
  // switch being off is not counted: then every call is refused.
  uint64_t inv_refused_range = 0;     // a range one ticket cannot describe
  uint64_t inv_refused_pages = 0;     // more than kFastMaxPages pages once widened
  uint64_t inv_refused_bit = 0;       // a page whose filter bit is set (a target, or a hash collision)
  uint64_t inv_refused_tickets = 0;   // all tickets out
  uint64_t inv_refused_unadopted = 0; // a fork child that has not taken the state over yet
};

struct CoreConfig {
  int mode = kModeObserve;
  // Zero-filled, writable, at least Chainer::ArenaBytes(max_targets, max_sites).
  uint8_t* arena = nullptr;
  size_t arena_size = 0;
  uint32_t max_targets = 0;  // power of two
  uint32_t max_sites = 0;
  // Only regions that lie completely inside [window_begin, window_end) are
  // rewritten, and only targets inside it are linked to.
  uint64_t window_begin = 0;
  uint64_t window_end = 0;
  // max_targets * kStubLen bytes, writable and executable, within rel32 reach of
  // every address in the window.
  uint8_t* stubs = nullptr;
  // Verify mode, link mode: max_targets * kPadLen bytes like the stubs. When set,
  // linked exits go through a per-target pad that loads rcx_poison into rcx
  // (chain_patch.h) instead of jumping straight to the target.
  uint8_t* pads = nullptr;
  uint64_t rcx_poison = kRcxPoison;
  bool self_check = false;  // verify mode: decode everything right after writing it
  // The two values a slot holds while nobody can enter its region yet (the
  // translator's kEntryTranslating / kEntryInvalidating). Required from the rewrite
  // mode on: a region is rewritten only while its slot holds one of them.
  uint64_t slot_translating = 0;
  uint64_t slot_invalidating = 0;
  // False: FastInvalidateBegin() refuses every range, so every invalidation takes
  // the caller's lock twice, as before the lock-free front existed.
  bool fast_invalidate = true;
  // False: PublishNeedsLock() says yes for every pc and ScanForPublish() scans
  // nothing, so every publication takes the caller's lock and scans under it, as
  // before those two existed.
  bool fast_publish = true;
  // Tests only: called right after an exit has been written, before verify mode
  // reads it back.
  void (*test_after_write)(void* ctx, uint64_t site) = nullptr;
  // Tests only: called inside AfterPublish(), where another thread's steps can fall
  // between its own: point 0 once the slot has been seen to hold the code, before
  // the record is given it; point 1 right after, before the slot is looked at again.
  void (*test_in_after_publish)(void* ctx, int point) = nullptr;
  // Tests only: called inside DisableAll() before each target of its walk, with the
  // number of targets already sent back to their stubs; where a fork can copy the
  // walk half done, or another thread can ask the lock-free front something.
  void (*test_in_disable)(void* ctx, uint32_t walked) = nullptr;
  void* test_ctx = nullptr;
  ScanParams scan;
};

// The direct exits of one heavy region, found before the caller takes its lock
// (Chainer::ScanForPublish). Lives on the publishing thread's stack.
struct PublishScan {
  static constexpr size_t kBatch = 32;    // exits BeforePublish() handles per pass
  static constexpr size_t kBatches = 3;   // 96 exits; the most seen in one region so far: 65
  uint64_t code = 0;     // what was scanned; 0 = nothing
  uint32_t size = 0;
  uint32_t n = 0;        // exits in sites[]
  uint32_t batches = 0;  // passes made; the last one came back short unless all kBatches are full
  ScanStats stats_after[kBatches];  // the running counts after each pass
  size_t cursor_after[kBatches];    // ... and where it stopped
  ExitSite sites[kBatch * kBatches];
};

class Chainer {
 public:
  static size_t ArenaBytes(uint32_t max_targets, uint32_t max_sites);

  // False (and the object stays unusable) when the configuration is inconsistent.
  bool Init(const CoreConfig& config);
  bool ready() const { return ready_; }

  // The translator is about to publish host code [code, code+size) for guest pc.
  // `slot` is the address of pc's dispatch slot, taken from the translator's own
  // entry. heavy == false covers every other kind of entry (light code, no-exec):
  // those are only looked at for the tripwire. Returns the number of direct exits the
  // scanner accepted in the region.
  // `scan`: what ScanForPublish() found in this very region, or nullptr. It only
  // saves the scan under the lock: the result, every counter included, is the same
  // with and without it. It is used only if every exit in it still has the bytes
  // the scan saw; otherwise the region is scanned again here.
  uint32_t BeforePublish(uint64_t pc, uint64_t slot, uint64_t code, uint32_t size, bool heavy,
                         const PublishScan* scan = nullptr);

  // --- what a publication can do before, or instead of, taking the caller's lock --
  // Both: any thread, no lock (NOTES.md section 7.3 has the argument).
  //
  // A heavy region that is not published yet belongs to the thread publishing it:
  // nobody else reads or writes its bytes. So its exits can be looked for before
  // the lock is taken; BeforePublish() then only records and rewrites them.
  void ScanForPublish(uint64_t code, uint32_t size, PublishScan* out) const;
  // For a publication that is not heavy, BeforePublish() does something only when
  // pc has a record that holds heavy code (the tripwire). False: none that this
  // thread sees after a full fence, which comes after its translator stored
  // "translating" into the slot. A record that is given heavy code meanwhile is not
  // kept, let alone linked: AfterPublish() looks at the slot again after a fence of
  // its own, finds it moved on, and drops the code. So the caller may skip the lock
  // and BeforePublish() altogether. Not "cannot get one while this publication is
  // under way": AfterPublish() may have checked the slot before the translator took
  // it and store the code after this answer (NOTES.md 7.3).
  bool PublishNeedsLock(uint64_t pc) const;
  // The translator's SetTranslatedAndUnlock has returned. Gives pc's record the code
  // and links it only if the slot still holds it after that store and a full fence;
  // otherwise counts the region lost (and a tripwire when no invalidation of pc is
  // in flight). max_guest_size: the
  // translator's max_guest_size_ as the caller sees it now, or the region's own
  // guest size if that is larger; it is noted before anything is linked to the
  // region (see NoteMaxGuestSize).
  void AfterPublish(uint64_t pc, uint64_t slot, uint64_t code, bool heavy, uint64_t max_guest_size);

  // Around the translator's TranslationCache::InvalidateGuestRange(start, end).
  // max_guest_size is the translator's own widening of the range, read by the
  // caller just before each call.
  void BeforeInvalidate(uint64_t start, uint64_t end, uint64_t max_guest_size);
  void AfterInvalidate(uint64_t start, uint64_t end, uint64_t max_guest_size);

  // --- the lock-free front of the two calls above -----------------------------
  // Most invalidations cover guest pages no target was ever recorded on (a guest
  // flushing its instruction cache line by line over code that has not run yet).
  // For those the two halves above would find nothing to do, and these two calls
  // establish exactly that without the caller's lock (chain_invalidate.h has the
  // call order, NOTES.md section 7 the argument):
  //
  //   ticket = FastInvalidateBegin(start, end, max_guest_size)   any thread, no lock
  //     kFastOff      chaining is off for good: just call the translator;
  //     kFastRefused  take the locked path (BeforeInvalidate / AfterInvalidate);
  //     >= 0          no target was ever recorded on the pages of the widened range,
  //                   and the range is now published as "in flight";
  //   ... the translator's InvalidateGuestRange ...
  //   FastInvalidateEnd(ticket, ...)                             same thread, no lock
  //     true          still none: done, the ticket is released;
  //     false         a target was recorded there meanwhile: the caller takes its
  //                   lock and calls FastInvalidateFinish(ticket, ...), which does
  //                   what AfterInvalidate does and releases the ticket.
  static constexpr int kFastSlots = 16;             // tickets that can be out at once
  static constexpr uint64_t kFastMaxBytes = 0xffff; // longest range a ticket describes
  static constexpr uint64_t kFastMaxPages = 32;     // most pages a ticket is checked for
  enum : int { kFastRefused = -1, kFastOff = -2 };
  // Why FastInvalidateBegin() refused (through `why`, when given); kWhyUnadopted is
  // the caller's own reason for not asking. Only for the counters.
  enum : int {
    kWhyNone = 0, kWhyOff, kWhyRange, kWhyPages, kWhyBit, kWhyTickets, kWhyUnadopted
  };
  int FastInvalidateBegin(uint64_t start, uint64_t end, uint64_t max_guest_size,
                          int* why = nullptr);
  // Counts a refusal by its reason. Caller holds its lock; nothing is counted once
  // chaining is off (like the locked halves).
  void CountFastRefusal(int why);
  bool FastInvalidateEnd(int ticket, uint64_t start, uint64_t end, uint64_t max_guest_size);
  void FastInvalidateFinish(int ticket, uint64_t start, uint64_t end, uint64_t max_guest_size);

  // The translator's max_guest_size_ as the caller sees it now (it only grows);
  // read before BeforePublish and Audit so that "is pc inside an invalidation in
  // flight" uses at least the widening the translator used, and after the
  // translator has published a heavy region, before AfterPublish links it, so that
  // the lock-free front widens by at least the size of anything that is linked.
  // Any thread, with or without the caller's lock.
  void NoteMaxGuestSize(uint64_t max_guest_size) {
    uint64_t seen = __atomic_load_n(&max_guest_seen_, __ATOMIC_RELAXED);
    while (max_guest_size > seen &&
           !__atomic_compare_exchange_n(&max_guest_seen_, &seen, max_guest_size, true,
                                        __ATOMIC_SEQ_CST, __ATOMIC_RELAXED)) {
    }
  }

  // Stops everything for good: every exit goes back to its stub, nothing is
  // rewritten or linked afterwards. Idempotent; the first reason stays.
  // Two states, in this order: disabled() (set first: nothing new is linked) and
  // done (every exit is back at its stub; only then does the lock-free front of the
  // invalidation hooks answer kFastOff). Under the caller's lock nobody sees one
  // without the other; a fork child that did not come through a fork handler
  // holding the lock can copy a walk half done, and the DisableAll() it calls when
  // it adopts the state finishes that walk instead of returning on disabled().
  void DisableAll(int reason);
  bool disabled() const { return disable_reason_ != kNotDisabled; }
  int disable_reason() const { return disable_reason_; }

  // In a fork child: an invalidation that was between its two halves in the parent
  // has nobody left to finish it. Re-derives every target's state from its slot.
  void ReconcileAfterFork();

  // Verify mode. Checks up to `budget` targets (continuing where the last call
  // stopped): a linked target's slot still holds its host code and each of its
  // exits decodes to that; an unlinked one's exits decode to its stub. A mismatch
  // disables everything. Returns the number of targets looked at.
  unsigned Audit(unsigned budget);

  // What the locked calls counted. The invalidations that went through the
  // lock-free front are not in here; Snapshot() adds them.
  const Counters& counters() const { return c_; }
  // counters() plus the lock-free front's share of inv_calls / inv_bytes /
  // inv_max_bytes, inv_fast and max_guest_seen. Caller holds its lock.
  Counters Snapshot() const;
  int mode() const { return cfg_.mode; }
  // Invalidations between their two halves, on either path.
  unsigned invalidations_in_flight() const;
  uint64_t unlink_writes() const { return c_.unlink_writes; }

  // --- introspection for tests ---------------------------------------------
  struct TargetView {
    bool found = false;
    uint64_t slot = 0;
    uint64_t host = 0;
    uint64_t stub = 0;
    uint64_t pad = 0;   // verify mode: the target's rcx pad
    int state = 0;  // 0 unlinked, 1 linked, 2 suspended
    uint32_t sites = 0;
  };
  TargetView Lookup(uint64_t pc) const;

 private:
  struct Target;
  struct Site;
  enum : uint8_t { kUnlinked = 0, kLinked = 1, kSuspended = 2 };

  Target* Find(uint64_t pc) const;
  Target* FindOrCreate(uint64_t pc, uint64_t slot);
  static void SetHost(Target* t, uint64_t host);
  bool ScanStillHolds(const PublishScan& scan) const;
  template <typename Fn>
  void ForEachTargetInRange(uint64_t lo, uint64_t hi, Fn fn);
  bool InWindow(uint64_t begin, uint64_t size) const {
    return begin >= cfg_.window_begin && begin + size <= cfg_.window_end && begin + size >= begin;
  }
  uint64_t Widen(uint64_t start, uint64_t max_guest_size) const {
    return start > max_guest_size ? start - max_guest_size : 0;
  }
  uint64_t StubOf(const Target* t) const;
  uint64_t PadOf(const Target* t) const;
  uint64_t LinkDest(const Target* t) const;
  bool PreparePad(Target* t);
  bool InFlight(uint64_t pc) const;
  void SettleRange(uint64_t start, uint64_t end, uint64_t max_guest_size);
  void MarkPage(uint64_t page);
  bool AnyTargetPage(uint64_t first_page, uint64_t last_page) const;
  void RewriteExit(uint64_t code, const ExitSite& exit);
  void PointSitesAt(Target* t, uint64_t dest, bool off_heavy);
  void Unlink(Target* t);
  void Link(Target* t);

  CoreConfig cfg_;
  bool ready_ = false;
  int disable_reason_ = kNotDisabled;
  unsigned inflight_ = 0;  // invalidations between BeforeInvalidate and AfterInvalidate
  // Their ranges, so that one invalidation does not excuse a slot change anywhere
  // else (review-conc C7). More at once than fit: "untracked", then any pc counts.
  static constexpr unsigned kMaxRanges = 16;
  struct Range {
    uint64_t start, end;
  };
  Range ranges_[kMaxRanges] = {};
  unsigned n_ranges_ = 0;
  unsigned untracked_ = 0;
  uint64_t max_guest_seen_ = 0;  // atomic, see NoteMaxGuestSize()

  // The lock-free front. A ticket is one word: 0 = free, otherwise
  // (start << 16) | (end - start), written whole by one compare-and-swap and read
  // whole by InFlight(), so a reader never sees half a range. The three counters
  // are written only by the thread holding the ticket.
  struct alignas(64) FastSlot {
    uint64_t range;
    uint64_t calls;
    uint64_t bytes;
    uint64_t max_bytes;
  };
  FastSlot fast_[kFastSlots] = {};
  // Atomic; set by DisableAll() once every exit is back at its stub (its "done"):
  // FastInvalidateBegin() answers kFastOff, PublishNeedsLock() no, ScanForPublish()
  // scans nothing.
  int fast_off_ = 0;
  // One bit per guest page hash, set (never cleared) before the first target on
  // that page becomes visible anywhere else. A clear bit therefore means: no
  // target on this page has ever been created, linked or given host code.
  uint64_t* page_filter_ = nullptr;
  uint32_t filter_mask_ = 0;

  uint32_t* buckets_ = nullptr;       // pc hash -> target index + 1
  uint32_t* page_buckets_ = nullptr;  // guest page hash -> first target index + 1
  Target* targets_ = nullptr;
  uint32_t n_targets_ = 0;
  uint32_t bucket_mask_ = 0;
  Site* sites_ = nullptr;
  uint32_t n_sites_ = 0;
  uint32_t audit_cursor_ = 0;
  Counters c_;
};

}  // namespace modavd_chain

#endif  // MODAVD_BRIDGE_CHAIN_CHAIN_TABLE_H_
