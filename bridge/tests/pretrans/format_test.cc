/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// The manifest file: round trip, every corruption rejected, Serialize refuses what
// Parse would reject, module identity rules.
#include <string.h>

#include <vector>

#include "pt_test.h"
#include "pt_format.h"

using namespace modavd_pt;

namespace {

const uint8_t kTr[16] = {0x55, 0x3b, 0xa8, 0x2b, 0x76, 0xbb, 0x5a, 0x11,
                         0xfd, 0x1d, 0x67, 0xb2, 0xc7, 0xe0, 0x1b, 0x75};

ModuleId Mod(const char* path, uint64_t off, int bid_len, uint64_t lo, uint64_t hi) {
  ModuleId id = {};
  id.path_len = static_cast<uint32_t>(strlen(path));
  memcpy(id.path, path, id.path_len);
  id.file_offset = off;
  id.build_id_len = static_cast<uint32_t>(bid_len);
  for (int i = 0; i < bid_len; ++i) id.build_id[i] = static_cast<uint8_t>(0xa0 + i);
  id.file_size = 123456;
  id.mtime_ns = 1700000000123456789ll;
  id.exec_lo = lo;
  id.exec_hi = hi;
  return id;
}

struct Fixture {
  Manifest m = {};
  std::vector<Entry> e;
  Fixture() {
    memcpy(m.translator_id, kTr, 16);
    m.created_ms = 1765450000000ull;
    m.modules[0] = Mod("/data/app/~~x/com.example/lib/arm64/libil2cpp.so", 0, 20, 0x100000, 0x5000000);
    m.modules[1] = Mod("/data/app/~~x/com.example/base.apk", 0x3c000, 0, 0x2000, 0x90000);
    m.n_modules = 2;
    uint32_t seq = 3;
    for (uint32_t i = 0; i < 40; ++i, seq += 7) {
      const bool heavy = i % 3 == 0;
      e.push_back({0x100000u + i * 0x40u, seq, heavy ? seq + 1000 + i : kNoSeq, heavy ? kEntryHeavy : 0});
    }
    m.module_first[0] = 0;
    m.module_count[0] = 40;
    for (uint32_t i = 0; i < 9; ++i, seq += 5) {
      e.push_back({0x2000u + i * 8u, seq, kNoSeq, 0});
    }
    e[45].flags = kEntryHeavy;
    e[45].heavy_seq = e[45].first_seq;  // first seen heavy: allowed
    m.module_first[1] = 40;
    m.module_count[1] = 9;
    m.n_entries = static_cast<uint32_t>(e.size());
    m.entries = e.data();
  }
  std::vector<uint8_t> Bytes() const {
    std::vector<uint8_t> out(SerializedSize(m));
    size_t w = 0;
    CHECK(Serialize(m, out.data(), out.size(), &w));
    CHECK_EQ(w, out.size());
    return out;
  }
};

// Recomputes the checksum so a field change is judged on its own merits.
void Reseal(std::vector<uint8_t>* b) {
  if (b->size() < kHeaderBytes) return;
  uint8_t* d = b->data();
  memset(d + 48, 0, 8);
  const uint64_t h = Fnv1a64(d, b->size());
  memcpy(d + 48, &h, 8);
}

ParseError P(const std::vector<uint8_t>& b, uint32_t cap = kMaxEntries) {
  static std::vector<Entry> buf(kMaxEntries);
  static Manifest out;
  return Parse(b.data(), b.size(), kTr, &out, buf.data(), cap);
}

void Put32(std::vector<uint8_t>* b, size_t at, uint32_t v) { memcpy(b->data() + at, &v, 4); }
size_t ModAt(int i) { return kHeaderBytes + static_cast<size_t>(i) * kModuleBytes; }
size_t EntAt(const Fixture& f, uint32_t i) { return kHeaderBytes + f.m.n_modules * kModuleBytes + i * kEntryBytes; }

}  // namespace

PT_TEST(round_trip_is_exact) {
  Fixture f;
  const std::vector<uint8_t> b = f.Bytes();
  CHECK_EQ(b.size(), 64u + 2 * 336u + 49 * 16u);
  std::vector<Entry> buf(100);
  Manifest out;
  CHECK_EQ(Parse(b.data(), b.size(), kTr, &out, buf.data(), 100), kParseOk);
  CHECK_EQ(out.n_modules, 2u);
  CHECK_EQ(out.n_entries, 49u);
  CHECK_EQ(out.created_ms, f.m.created_ms);
  CHECK(ModuleIdentityMatches(f.m.modules[0], out.modules[0]));
  CHECK(ModuleIdentityMatches(f.m.modules[1], out.modules[1]));
  CHECK_EQ(out.modules[1].file_offset, 0x3c000u);
  CHECK_EQ(out.modules[0].exec_hi, 0x5000000u);
  for (uint32_t i = 0; i < 49; ++i) {
    CHECK_EQ(out.entries[i].offset, f.e[i].offset);
    CHECK_EQ(out.entries[i].first_seq, f.e[i].first_seq);
    CHECK_EQ(out.entries[i].heavy_seq, f.e[i].heavy_seq);
    CHECK_EQ(out.entries[i].flags, f.e[i].flags);
  }
  // And the parsed manifest writes the same bytes again.
  std::vector<uint8_t> again(SerializedSize(out));
  CHECK(Serialize(out, again.data(), again.size(), nullptr));
  CHECK(again == b);
}

PT_TEST(every_single_bit_flip_is_rejected) {
  Fixture f;
  const std::vector<uint8_t> b = f.Bytes();
  int accepted = 0;
  for (size_t i = 0; i < b.size(); ++i) {
    for (int bit = 0; bit < 8; ++bit) {
      std::vector<uint8_t> c = b;
      c[i] ^= static_cast<uint8_t>(1u << bit);
      if (P(c) == kParseOk) ++accepted;
    }
  }
  CHECK_EQ(accepted, 0);
}

PT_TEST(every_truncation_and_extension_is_rejected) {
  Fixture f;
  const std::vector<uint8_t> b = f.Bytes();
  for (size_t n = 0; n < b.size(); ++n) {
    std::vector<uint8_t> c(b.begin(), b.begin() + static_cast<long>(n));
    CHECK(P(c) != kParseOk);
  }
  std::vector<uint8_t> c = b;
  c.push_back(0);
  CHECK_EQ(P(c), kParseBadSizes);
}

PT_TEST(header_checks) {
  Fixture f;
  std::vector<uint8_t> b = f.Bytes();
  {
    std::vector<uint8_t> c = b;
    c[0] = 'X';
    CHECK_EQ(P(c), kParseBadMagic);
  }
  {
    std::vector<uint8_t> c = b;
    Put32(&c, 8, 2);
    Reseal(&c);
    CHECK_EQ(P(c), kParseBadVersion);
  }
  {
    std::vector<uint8_t> c = b;
    c[16] ^= 1;  // another translator build
    Reseal(&c);
    CHECK_EQ(P(c), kParseWrongTranslator);
  }
  {
    std::vector<uint8_t> c = b;
    Put32(&c, 36, 48);  // entry count off by one
    Reseal(&c);
    CHECK_EQ(P(c), kParseBadSizes);
  }
  {
    std::vector<uint8_t> c = b;
    Put32(&c, 32, kMaxModules + 1);
    Reseal(&c);
    CHECK_EQ(P(c), kParseBadSizes);
  }
  CHECK_EQ(P(b, 48), kParseNoRoom);
  CHECK_EQ(P(b, 49), kParseOk);
  std::vector<uint8_t> empty;
  CHECK_EQ(P(empty), kParseTooShort);
}

PT_TEST(module_record_checks) {
  Fixture f;
  const std::vector<uint8_t> b = f.Bytes();
  auto bad = [&](size_t at, const void* v, size_t n) {
    std::vector<uint8_t> c = b;
    memcpy(c.data() + at, v, n);
    Reseal(&c);
    return P(c);
  };
  const uint16_t zero16 = 0, long16 = 256;
  CHECK_EQ(bad(ModAt(0), &zero16, 2), kParseBadModule);          // empty path
  CHECK_EQ(bad(ModAt(0), &long16, 2), kParseBadModule);          // path too long
  const uint8_t big = kMaxBuildId + 1, pad = 1, rel = 'd';
  CHECK_EQ(bad(ModAt(0) + 2, &big, 1), kParseBadModule);         // build-id too long
  CHECK_EQ(bad(ModAt(0) + 3, &pad, 1), kParseBadModule);         // padding not zero
  CHECK_EQ(bad(ModAt(0) + 80, &rel, 1), kParseBadModule);        // path not absolute
  CHECK_EQ(bad(ModAt(1) + 48 + 3, &pad, 1), kParseBadModule);    // junk past the build-id
  CHECK_EQ(bad(ModAt(0) + 80 + 200, &pad, 1), kParseBadModule);  // junk past the path
  const uint8_t nul = 0;
  CHECK_EQ(bad(ModAt(0) + 80 + 5, &nul, 1), kParseBadModule);    // NUL inside the path
  const uint64_t lo = 0x5000000;
  CHECK_EQ(bad(ModAt(0) + 32, &lo, 8), kParseBadModule);         // empty extent
  const uint64_t huge = 0x100000000ull;
  CHECK_EQ(bad(ModAt(0) + 40, &huge, 8), kParseBadModule);       // past 4 GiB
  const uint32_t zero = 0, more = 41;
  CHECK_EQ(bad(ModAt(1) + 4, &zero, 4), kParseBadModule);        // a module without entries
  CHECK_EQ(bad(ModAt(0) + 4, &more, 4), kParseBadModule);        // counts do not add up
}

PT_TEST(entry_checks) {
  Fixture f;
  const std::vector<uint8_t> b = f.Bytes();
  auto bad = [&](uint32_t i, size_t field, uint32_t v) {
    std::vector<uint8_t> c = b;
    Put32(&c, EntAt(f, i) + field, v);
    Reseal(&c);
    return P(c);
  };
  CHECK_EQ(bad(3, 0, f.e[3].offset + 2), kParseBadEntry);   // not 4-aligned
  CHECK_EQ(bad(3, 0, 0x5000000), kParseBadEntry);           // past the extent
  CHECK_EQ(bad(41, 0, 0x1ffc), kParseBadEntry);             // below the extent
  CHECK_EQ(bad(4, 12, 2), kParseBadEntry);                  // unknown flag
  CHECK_EQ(bad(4, 12, kEntryHeavy), kParseBadEntry);        // heavy without heavy_seq
  CHECK_EQ(bad(3, 8, kNoSeq), kParseBadEntry);              // heavy_seq missing
  CHECK_EQ(bad(4, 8, 5000), kParseBadEntry);                // heavy_seq without the flag
  CHECK_EQ(bad(3, 8, f.e[3].first_seq - 1), kParseBadEntry);  // geared up before it appeared
  CHECK_EQ(bad(5, 4, f.e[4].first_seq), kParseBadEntry);    // order not strictly increasing
  CHECK_EQ(bad(0, 4, kNoSeq), kParseBadEntry);              // no first_seq
  // The second module's order starts over: its first entry may be below the
  // first module's last.
  CHECK_EQ(bad(40, 4, 1), kParseOk);
}

PT_TEST(serialize_refuses_what_parse_would_reject) {
  Fixture base;
  std::vector<uint8_t> out(1 << 16);
  auto ok = [&](const Fixture& f) { return Serialize(f.m, out.data(), out.size(), nullptr); };
  CHECK(ok(base));
  { Fixture f; f.e[3].offset += 1; CHECK(!ok(f)); }
  { Fixture f; f.e[3].flags = 0; CHECK(!ok(f)); }
  { Fixture f; f.e[6].first_seq = f.e[5].first_seq; CHECK(!ok(f)); }
  { Fixture f; f.m.modules[0].path[0] = 'x'; CHECK(!ok(f)); }
  { Fixture f; f.m.module_count[1] = 8; CHECK(!ok(f)); }
  { Fixture f; f.m.module_first[1] = 39; CHECK(!ok(f)); }
  { Fixture f; f.m.modules[1].exec_hi = f.m.modules[1].exec_lo; CHECK(!ok(f)); }
  { Fixture f; f.m.n_modules = kMaxModules + 1; CHECK(!ok(f)); }
  { Fixture f; f.m.modules[2] = f.m.modules[1]; f.m.module_first[2] = 49; f.m.module_count[2] = 0; f.m.n_modules = 3; CHECK(!ok(f)); }
  CHECK(!Serialize(base.m, out.data(), SerializedSize(base.m) - 1, nullptr));
}

PT_TEST(identity_rules) {
  const ModuleId a = Mod("/system/lib64/arm64/libc.so", 0, 16, 0x1000, 0x2000);
  ModuleId b = a;
  CHECK(ModuleIdentityMatches(a, b));
  b.mtime_ns += 1;  // with a build-id, the timestamps do not matter
  b.file_size += 1;
  CHECK(ModuleIdentityMatches(a, b));
  b = a; b.build_id[7] ^= 1; CHECK(!ModuleIdentityMatches(a, b));
  b = a; b.build_id_len = 15; CHECK(!ModuleIdentityMatches(a, b));
  b = a; b.file_offset = 0x1000; CHECK(!ModuleIdentityMatches(a, b));
  b = a; b.path[5] = 'X'; CHECK(!ModuleIdentityMatches(a, b));
  b = a; b.path_len -= 1; b.path[b.path_len] = '\0'; CHECK(!ModuleIdentityMatches(a, b));
  const ModuleId n = Mod("/data/app/x/base.apk", 0x3c000, 0, 0x1000, 0x2000);
  ModuleId m = n;
  CHECK(ModuleIdentityMatches(n, m));
  m.mtime_ns += 1;  // without one, they do
  CHECK(!ModuleIdentityMatches(n, m));
  m = n; m.file_size += 1; CHECK(!ModuleIdentityMatches(n, m));
}

int main() { return pt_test::RunAll("format_test"); }
