/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
#include "pt_record.h"

#include <string.h>

namespace modavd_pt {

namespace {

// Consecutive rows are mostly in the same module: look there first.
const Module* FindCached(const ModuleTable& table, uint64_t pc, const Module** last) {
  if (*last != nullptr) {
    for (int k = 0; k < (*last)->n_exec; ++k) {
      if (pc >= (*last)->exec_begin[k] && pc < (*last)->exec_end[k]) return *last;
    }
  }
  const Module* m = table.Find(pc);
  if (m != nullptr) *last = m;
  return m;
}

inline uint32_t HashPc(uint64_t pc) {
  uint64_t h = (pc >> 2) * 0x9e3779b97f4a7c15ull;
  return static_cast<uint32_t>(h >> 32);
}

}  // namespace

bool Book::Init(BookRow* rows, uint32_t capacity, uint32_t* slots, uint32_t n_slots) {
  if (rows == nullptr || slots == nullptr || n_slots == 0 || (n_slots & (n_slots - 1)) != 0 ||
      n_slots / 2 < capacity) {
    return false;
  }
  rows_ = rows;
  cap_ = capacity;
  slots_ = slots;
  mask_ = n_slots - 1;
  n_ = heavy_ = 0;
  ignored_kind_ = bad_pc_ = full_ = 0;
  return true;
}

bool Book::Add(uint64_t pc, uint32_t kind, uint32_t seq) {
  if (kind != kKindLight && kind != kKindHeavy) {
    ++ignored_kind_;
    return false;
  }
  // arm64 code is 4-byte aligned; nothing past the 48-bit user space.
  if (pc == 0 || (pc & 3u) != 0 || (pc >> 48) != 0) {
    ++bad_pc_;
    return false;
  }
  uint32_t at = HashPc(pc) & mask_;
  for (;;) {
    const uint32_t s = slots_[at];
    if (s == 0) break;
    BookRow& r = rows_[s - 1];
    if (r.pc == pc) {
      if (kind == kKindHeavy && r.heavy_seq == kNoSeq) {
        r.heavy_seq = seq;
        ++heavy_;
        return true;
      }
      return false;
    }
    at = (at + 1) & mask_;
  }
  if (n_ >= cap_) {
    ++full_;
    return false;
  }
  BookRow& r = rows_[n_];
  r.pc = pc;
  r.first_seq = seq;
  r.heavy_seq = kind == kKindHeavy ? seq : kNoSeq;
  if (kind == kKindHeavy) ++heavy_;
  slots_[at] = ++n_;
  return true;
}

void BuildManifest(const Book& book, const ModuleTable& table, const uint8_t translator_id[16],
                   uint64_t created_ms, Manifest* m, Entry* entries, uint32_t capacity,
                   BuildStats* stats) {
  BuildStats st = {};
  memset(m, 0, sizeof(*m));
  memcpy(m->translator_id, translator_id, 16);
  m->created_ms = created_ms;
  m->entries = entries;
  // table index -> manifest module index, -1 not yet, -2 no room
  int slot_of[kMaxTableModules];
  for (int i = 0; i < kMaxTableModules; ++i) slot_of[i] = -1;
  const uint32_t n = book.size();
  st.rows = n;
  // Pass 1: count per module.
  const Module* last = nullptr;
  for (uint32_t i = 0; i < n; ++i) {
    const Module* mod = FindCached(table, book.row(i).pc, &last);
    if (mod == nullptr) {
      ++st.anonymous;
      continue;
    }
    const int t = static_cast<int>(mod - table.m);
    if (slot_of[t] == -1) {
      if (m->n_modules < kMaxModules) {
        slot_of[t] = static_cast<int>(m->n_modules);
        m->modules[m->n_modules++] = mod->id;
      } else {
        slot_of[t] = -2;
      }
    }
    if (slot_of[t] == -2) {
      ++st.too_many_modules;
      continue;
    }
    ++m->module_count[slot_of[t]];
  }
  uint32_t total = 0;
  for (uint32_t k = 0; k < m->n_modules; ++k) {
    m->module_first[k] = total;
    total += m->module_count[k];
  }
  if (total > capacity) {
    // Cannot happen with capacity >= book.size(); refuse rather than overrun.
    m->n_modules = 0;
    m->n_entries = 0;
    *stats = st;
    return;
  }
  // Pass 2: fill, keeping book order (= first_seq order) within each module.
  uint32_t fill[kMaxModules];
  for (uint32_t k = 0; k < m->n_modules; ++k) fill[k] = m->module_first[k];
  for (uint32_t i = 0; i < n; ++i) {
    const BookRow& r = book.row(i);
    const Module* mod = FindCached(table, r.pc, &last);
    if (mod == nullptr) continue;
    const int s = slot_of[mod - table.m];
    if (s < 0) continue;
    Entry& e = entries[fill[s]++];
    e.offset = static_cast<uint32_t>(r.pc - mod->load_bias);
    e.first_seq = r.first_seq;
    e.heavy_seq = r.heavy_seq;
    e.flags = r.heavy_seq != kNoSeq ? kEntryHeavy : 0;
    if (e.flags != 0) ++st.heavy;
  }
  m->n_entries = total;
  st.kept = total;
  st.modules = m->n_modules;
  *stats = st;
}

}  // namespace modavd_pt
