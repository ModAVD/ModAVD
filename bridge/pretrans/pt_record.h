/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Recording: the publication hook appends (pc, tier) to a lock-free log; the
// recorder thread folds the log into a book (one row per pc, in order of first
// appearance, with the first heavy appearance) and turns the book into a manifest
// against the module table of the moment. Pure; record_test.cc covers it.
#ifndef MODAVD_BRIDGE_PRETRANS_PT_RECORD_H_
#define MODAVD_BRIDGE_PRETRANS_PT_RECORD_H_

#include <stddef.h>
#include <stdint.h>

#include "pt_format.h"
#include "pt_modules.h"

namespace modavd_pt {

// The translator's GuestCodeEntry::Kind values that are recorded.
constexpr uint32_t kKindLight = 1;
constexpr uint32_t kKindHeavy = 2;

struct Event {
  uint64_t pc;    // written last (release); 0 = this slot is not complete yet
  uint32_t kind;
  uint32_t pad;
};

// Many writers (any thread that publishes a translation), one reader.
class EventLog {
 public:
  void Init(Event* storage, uint32_t capacity) {
    ev_ = storage;
    cap_ = capacity;
    next_ = 0;
    overflow_ = 0;
  }
  // From the publication hook: no lock, no system call.
  void Append(uint64_t pc, uint32_t kind) {
    if (pc == 0) return;
    const uint32_t i = __atomic_fetch_add(&next_, 1u, __ATOMIC_RELAXED);
    if (i >= cap_) {
      // Keep next_ from wrapping around after four billion more.
      __atomic_store_n(&next_, cap_, __ATOMIC_RELAXED);
      __atomic_fetch_add(&overflow_, 1u, __ATOMIC_RELAXED);
      return;
    }
    ev_[i].kind = kind;
    __atomic_store_n(&ev_[i].pc, pc, __ATOMIC_RELEASE);
  }
  // The reader: hands out complete events from *cursor on, in log order, stopping
  // at the first slot a writer has claimed but not finished (it is picked up on a
  // later call). Returns how many were handed out.
  template <class F>
  uint32_t Drain(uint32_t* cursor, F f) const {
    uint32_t n = 0;
    while (*cursor < cap_) {
      const uint64_t pc = __atomic_load_n(&ev_[*cursor].pc, __ATOMIC_ACQUIRE);
      if (pc == 0) break;
      f(pc, ev_[*cursor].kind, *cursor);
      ++*cursor;
      ++n;
    }
    return n;
  }
  uint32_t claimed() const {
    const uint32_t n = __atomic_load_n(&next_, __ATOMIC_RELAXED);
    return n < cap_ ? n : cap_;
  }
  uint32_t overflow() const { return __atomic_load_n(&overflow_, __ATOMIC_RELAXED); }

 private:
  Event* ev_ = nullptr;
  uint32_t cap_ = 0;
  uint32_t next_ = 0;
  uint32_t overflow_ = 0;
};

struct BookRow {
  uint64_t pc;
  uint32_t first_seq;
  uint32_t heavy_seq;  // kNoSeq if never heavy
};

// Single-threaded (the recorder thread).
class Book {
 public:
  // rows: capacity rows; slots: a power of two >= 2 * capacity, zeroed.
  bool Init(BookRow* rows, uint32_t capacity, uint32_t* slots, uint32_t n_slots);
  // One event. Returns true when it changed the book.
  bool Add(uint64_t pc, uint32_t kind, uint32_t seq);
  uint32_t size() const { return n_; }
  const BookRow& row(uint32_t i) const { return rows_[i]; }
  uint32_t heavy_rows() const { return heavy_; }
  uint64_t ignored_kind() const { return ignored_kind_; }
  uint64_t bad_pc() const { return bad_pc_; }
  uint64_t full() const { return full_; }

 private:
  BookRow* rows_ = nullptr;
  uint32_t cap_ = 0;
  uint32_t* slots_ = nullptr;  // row index + 1, 0 = empty
  uint32_t mask_ = 0;
  uint32_t n_ = 0, heavy_ = 0;
  uint64_t ignored_kind_ = 0, bad_pc_ = 0, full_ = 0;
};

struct BuildStats {
  uint32_t rows;        // book rows looked at
  uint32_t kept;        // entries written
  uint32_t anonymous;   // pc in no module's executable segment
  uint32_t too_many_modules;  // in a module past kMaxModules
  uint32_t modules;
  uint32_t heavy;
};

// Fills m (modules and their entries) from the book: modules in order of their
// first entry, entries within a module in first_seq order. entries: scratch of
// capacity >= book.size(); m->entries points into it.
void BuildManifest(const Book& book, const ModuleTable& table, const uint8_t translator_id[16],
                   uint64_t created_ms, Manifest* m, Entry* entries, uint32_t capacity,
                   BuildStats* stats);

}  // namespace modavd_pt

#endif  // MODAVD_BRIDGE_PRETRANS_PT_RECORD_H_
