/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Recording: the event log (many writers, one reader), the book, and the manifest
// built from it against a module table.
#include <string.h>

#include <atomic>
#include <memory>
#include <thread>
#include <vector>

#include "pt_test.h"
#include "pt_record.h"

using namespace modavd_pt;

namespace {

const uint8_t kTr[16] = {0x55, 0x3b, 0xa8, 0x2b, 0x76, 0xbb, 0x5a, 0x11,
                         0xfd, 0x1d, 0x67, 0xb2, 0xc7, 0xe0, 0x1b, 0x75};

struct BookFx {
  std::vector<BookRow> rows;
  std::vector<uint32_t> slots;
  Book book;
  explicit BookFx(uint32_t cap) : rows(cap), slots(1024) {
    uint32_t n = 1024;
    while (n / 2 < cap) n <<= 1;
    slots.assign(n, 0);
    CHECK(book.Init(rows.data(), cap, slots.data(), n));
  }
};

Module Mod(int i, uint64_t bias, uint64_t lo, uint64_t hi) {
  Module m = {};
  snprintf(m.id.path, sizeof(m.id.path), "/data/app/x/lib/arm64/lib%d.so", i);
  m.id.path_len = static_cast<uint32_t>(strlen(m.id.path));
  m.id.build_id_len = 4;
  m.id.build_id[0] = static_cast<uint8_t>(i);
  m.id.exec_lo = lo;
  m.id.exec_hi = hi;
  m.load_bias = bias;
  m.n_exec = 1;
  m.exec_begin[0] = bias + lo;
  m.exec_end[0] = bias + hi;
  return m;
}

}  // namespace

PT_TEST(log_keeps_order_and_counts_overflow) {
  std::vector<Event> ev(8);
  EventLog log;
  log.Init(ev.data(), 8);
  for (uint64_t i = 1; i <= 10; ++i) log.Append(i * 4, i % 2 == 0 ? kKindHeavy : kKindLight);
  log.Append(0, kKindLight);  // never recorded
  CHECK_EQ(log.claimed(), 8u);
  CHECK_EQ(log.overflow(), 2u);
  uint32_t cursor = 0;
  std::vector<uint64_t> seen;
  CHECK_EQ(log.Drain(&cursor, [&](uint64_t pc, uint32_t kind, uint32_t seq) {
    CHECK_EQ(pc, (seq + 1) * 4);
    CHECK_EQ(kind, (seq + 1) % 2 == 0 ? kKindHeavy : kKindLight);
    seen.push_back(pc);
  }), 8u);
  CHECK_EQ(seen.size(), 8u);
  CHECK_EQ(log.Drain(&cursor, [](uint64_t, uint32_t, uint32_t) {}), 0u);
}

PT_TEST(drain_stops_at_a_slot_still_being_written) {
  std::vector<Event> ev(8);
  EventLog log;
  log.Init(ev.data(), 8);
  log.Append(0x1000, kKindLight);
  log.Append(0x2000, kKindLight);
  log.Append(0x3000, kKindLight);
  // A writer that claimed slot 1 but has not stored the pc yet.
  ev[1].pc = 0;
  uint32_t cursor = 0;
  CHECK_EQ(log.Drain(&cursor, [](uint64_t, uint32_t, uint32_t) {}), 1u);
  CHECK_EQ(cursor, 1u);
  ev[1].pc = 0x2000;  // it finishes
  CHECK_EQ(log.Drain(&cursor, [](uint64_t, uint32_t, uint32_t) {}), 2u);
  CHECK_EQ(cursor, 3u);
}

PT_TEST(log_with_four_writers_and_a_reader) {
  constexpr int kWriters = 4;
  constexpr uint32_t kEach = 150000;
  std::vector<Event> ev(kWriters * kEach);
  EventLog log;
  log.Init(ev.data(), kWriters * kEach);
  std::atomic<int> done{0};
  std::vector<std::thread> ts;
  for (int w = 0; w < kWriters; ++w) {
    ts.emplace_back([&, w] {
      for (uint32_t i = 0; i < kEach; ++i) {
        log.Append((static_cast<uint64_t>(w + 1) << 40) | (static_cast<uint64_t>(i + 1) << 2),
                   kKindLight);
      }
      done.fetch_add(1);
    });
  }
  std::vector<uint32_t> next(kWriters, 1);
  uint32_t cursor = 0, total = 0;
  bool order_ok = true;
  auto take = [&](uint64_t pc, uint32_t, uint32_t) {
    const int w = static_cast<int>(pc >> 40) - 1;
    const uint32_t i = static_cast<uint32_t>((pc & ((1ull << 40) - 1)) >> 2);
    if (w < 0 || w >= kWriters || i != next[w]) order_ok = false;
    else ++next[w];
    ++total;
  };
  while (done.load() < kWriters) log.Drain(&cursor, take);
  for (auto& t : ts) t.join();
  log.Drain(&cursor, take);
  CHECK(order_ok);  // each writer's events in its own order, none twice, none lost
  CHECK_EQ(total, kWriters * kEach);
  for (int w = 0; w < kWriters; ++w) CHECK_EQ(next[w], kEach + 1);
}

PT_TEST(book_rows) {
  BookFx f(4);
  Book& b = f.book;
  CHECK(b.Add(0x1000, kKindLight, 0));
  CHECK(!b.Add(0x1000, kKindLight, 1));          // seen
  CHECK(b.Add(0x2000, kKindHeavy, 2));           // first seen heavy
  CHECK(b.Add(0x1000, kKindHeavy, 3));           // geared up
  CHECK(!b.Add(0x1000, kKindHeavy, 4));          // only the first heavy counts
  CHECK(!b.Add(0x3000, 0, 5));                   // interpreted
  CHECK(!b.Add(0x3000, 6, 6));                   // NoExec
  CHECK(!b.Add(0x3002, kKindLight, 7));          // misaligned
  CHECK(!b.Add(1ull << 48, kKindLight, 8));      // not a user address
  CHECK(!b.Add(0, kKindLight, 9));
  CHECK(b.Add(0x4000, kKindLight, 10));
  CHECK(b.Add(0x5000, kKindLight, 11));
  CHECK(!b.Add(0x6000, kKindLight, 12));         // full
  CHECK_EQ(b.size(), 4u);
  CHECK_EQ(b.heavy_rows(), 2u);
  CHECK_EQ(b.ignored_kind(), 2u);
  CHECK_EQ(b.bad_pc(), 3u);
  CHECK_EQ(b.full(), 1u);
  CHECK_EQ(b.row(0).pc, 0x1000u);
  CHECK_EQ(b.row(0).first_seq, 0u);
  CHECK_EQ(b.row(0).heavy_seq, 3u);
  CHECK_EQ(b.row(1).first_seq, 2u);
  CHECK_EQ(b.row(1).heavy_seq, 2u);
  CHECK_EQ(b.row(2).heavy_seq, kNoSeq);
  CHECK(!b.Add(0x5000, kKindLight, 13));         // a full book still knows its rows
  CHECK(b.Add(0x5000, kKindHeavy, 14));
  // Init refuses a table that is not a power of two or too small.
  std::vector<BookRow> r(8);
  std::vector<uint32_t> s(12);
  Book x;
  CHECK(!x.Init(r.data(), 8, s.data(), 12));
  CHECK(!x.Init(r.data(), 8, s.data(), 8));
  CHECK(x.Init(r.data(), 8, s.data(), 16));
}

PT_TEST(manifest_from_the_book) {
  BookFx f(64);
  std::unique_ptr<ModuleTable> t(new ModuleTable());
  t->n = 3;
  // Biases with low bits set: an offset that forgot the bias would show.
  t->m[0] = Mod(0, 0x7000123000ull, 0x10000, 0x20000);
  t->m[1] = Mod(1, 0x7100456000ull, 0x4000, 0x8000);
  t->m[2] = Mod(2, 0x7200000000ull, 0x1000, 0x2000);  // nothing ran in it
  uint32_t seq = 0;
  const uint64_t A = 0x7000123000ull, B = 0x7100456000ull;
  f.book.Add(B + 0x4000, kKindLight, seq++);   // module 1 first
  f.book.Add(A + 0x10000, kKindLight, seq++);
  f.book.Add(0x12345000, kKindLight, seq++);   // anonymous (JIT, trampolines)
  f.book.Add(A + 0x10040, kKindLight, seq++);
  f.book.Add(A + 0x10000, kKindHeavy, seq++);
  f.book.Add(B + 0x7ffc, kKindHeavy, seq++);
  f.book.Add(A + 0x20000, kKindLight, seq++);  // one past module 0's code: anonymous
  f.book.Add(A + 0x1fffc, kKindLight, seq++);
  std::vector<Entry> e(64);
  Manifest m;
  BuildStats st;
  BuildManifest(f.book, *t, kTr, 42, &m, e.data(), 64, &st);
  CHECK_EQ(st.rows, 7u);  // the heavy event of A+0x10000 is not a row of its own
  CHECK_EQ(st.kept, 5u);
  CHECK_EQ(st.anonymous, 2u);
  CHECK_EQ(st.modules, 2u);
  CHECK_EQ(st.heavy, 2u);
  CHECK_EQ(m.n_modules, 2u);
  CHECK(strcmp(m.modules[0].path, t->m[1].id.path) == 0);  // in order of first entry
  CHECK(strcmp(m.modules[1].path, t->m[0].id.path) == 0);
  CHECK_EQ(m.module_count[0], 2u);
  CHECK_EQ(m.module_count[1], 3u);
  CHECK_EQ(m.entries[0].offset, 0x4000u);
  CHECK_EQ(m.entries[0].flags, 0u);
  CHECK_EQ(m.entries[1].offset, 0x7ffcu);
  CHECK_EQ(m.entries[1].flags, kEntryHeavy);
  CHECK_EQ(m.entries[1].heavy_seq, m.entries[1].first_seq);
  CHECK_EQ(m.entries[2].offset, 0x10000u);
  CHECK_EQ(m.entries[2].flags, kEntryHeavy);
  CHECK_EQ(m.entries[2].first_seq, 1u);
  CHECK_EQ(m.entries[2].heavy_seq, 4u);
  CHECK_EQ(m.entries[3].offset, 0x10040u);
  CHECK_EQ(m.entries[4].offset, 0x1fffcu);
  CHECK_EQ(m.created_ms, 42u);
  // What the recorder writes, the replay reads back.
  std::vector<uint8_t> file(SerializedSize(m));
  CHECK(Serialize(m, file.data(), file.size(), nullptr));
  std::vector<Entry> back(64);
  Manifest out;
  CHECK_EQ(Parse(file.data(), file.size(), kTr, &out, back.data(), 64), kParseOk);
  CHECK_EQ(out.n_entries, 5u);
}

PT_TEST(more_modules_than_a_manifest_holds) {
  BookFx f(200);
  std::unique_ptr<ModuleTable> t(new ModuleTable());
  t->n = static_cast<int>(kMaxModules) + 3;
  for (int i = 0; i < t->n; ++i) t->m[i] = Mod(i, 0x7000000000ull + (static_cast<uint64_t>(i) << 32), 0x1000, 0x2000);
  uint32_t seq = 0;
  for (int i = 0; i < t->n; ++i) f.book.Add(t->m[i].exec_begin[0], kKindLight, seq++);
  for (int i = 0; i < t->n; ++i) f.book.Add(t->m[i].exec_begin[0] + 4, kKindLight, seq++);
  std::vector<Entry> e(200);
  Manifest m;
  BuildStats st;
  BuildManifest(f.book, *t, kTr, 0, &m, e.data(), 200, &st);
  CHECK_EQ(m.n_modules, kMaxModules);
  CHECK_EQ(st.too_many_modules, 6u);
  CHECK_EQ(st.kept, 2 * kMaxModules);
  std::vector<uint8_t> file(SerializedSize(m));
  CHECK(Serialize(m, file.data(), file.size(), nullptr));
}

PT_TEST(a_book_of_only_anonymous_code_makes_an_empty_manifest) {
  BookFx f(8);
  std::unique_ptr<ModuleTable> t(new ModuleTable());
  t->n = 0;
  f.book.Add(0x1000, kKindLight, 0);
  std::vector<Entry> e(8);
  Manifest m;
  BuildStats st;
  BuildManifest(f.book, *t, kTr, 0, &m, e.data(), 8, &st);
  CHECK_EQ(m.n_entries, 0u);
  CHECK_EQ(m.n_modules, 0u);
  CHECK_EQ(st.anonymous, 1u);
}

int main() { return pt_test::RunAll("record_test"); }
