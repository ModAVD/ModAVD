/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Host tests for the install probes (chain_probe.h) on the real translator files:
// the stock, HINT and B2 libraries of build-id 553ba82b must be recognised with
// the right table index, and a library changed in any one probed place, or with
// the table index patched in only some places, must be refused (review-abi P2-1,
// P3-1). The files come from MODAVD_CHAIN_TRANSLATORS="stock=<path>;hint=<path>;
// b2=<path>" (run-host-tests.ps1 -Translators); without it the cases are skipped.
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <string>
#include <vector>

#include "../../chain/chain_probe.h"
#include "chain_test.h"

using namespace modavd_chain;

namespace {

struct Elf {
  std::vector<uint8_t> bytes;
  struct Seg {
    uint64_t vaddr, offset, filesz;
  };
  std::vector<Seg> loads;

  bool Load(const std::string& path) {
    FILE* f = fopen(path.c_str(), "rb");
    if (f == nullptr) return false;
    fseek(f, 0, SEEK_END);
    const long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    bytes.resize(n > 0 ? static_cast<size_t>(n) : 0);
    const size_t got = fread(bytes.data(), 1, bytes.size(), f);
    fclose(f);
    if (got != bytes.size() || bytes.size() < 64 || memcmp(bytes.data(), "\x7f" "ELF", 4) != 0) {
      return false;
    }
    uint64_t phoff;
    uint16_t phentsize, phnum;
    memcpy(&phoff, &bytes[0x20], 8);
    memcpy(&phentsize, &bytes[0x36], 2);
    memcpy(&phnum, &bytes[0x38], 2);
    for (uint16_t i = 0; i < phnum; ++i) {
      const uint8_t* ph = &bytes[phoff + static_cast<uint64_t>(i) * phentsize];
      uint32_t type;
      memcpy(&type, ph, 4);
      if (type != 1) continue;  // PT_LOAD
      Seg s;
      memcpy(&s.offset, ph + 8, 8);
      memcpy(&s.vaddr, ph + 16, 8);
      memcpy(&s.filesz, ph + 32, 8);
      loads.push_back(s);
    }
    return !loads.empty();
  }
  uint8_t* At(uint64_t vaddr, uint64_t len) {
    for (const Seg& s : loads) {
      if (vaddr >= s.vaddr && vaddr + len <= s.vaddr + s.filesz) {
        return &bytes[s.offset + (vaddr - s.vaddr)];
      }
    }
    return nullptr;
  }
  ProbeResult Check() {
    return CheckTranslatorLayout(
        [this](uint32_t vaddr, uint32_t len) -> const uint8_t* { return At(vaddr, len); });
  }
};

std::string PathFor(const char* kind) {
  const char* env = getenv("MODAVD_CHAIN_TRANSLATORS");
  if (env == nullptr) return "";
  const std::string all = env, key = std::string(kind) + "=";
  size_t at = 0;
  while (at < all.size()) {
    size_t end = all.find(';', at);
    if (end == std::string::npos) end = all.size();
    const std::string item = all.substr(at, end - at);
    if (item.compare(0, key.size(), key) == 0) return item.substr(key.size());
    at = end + 1;
  }
  return "";
}

bool LoadKind(const char* kind, Elf* e) {
  const std::string path = PathFor(kind);
  return !path.empty() && e->Load(path);
}

}  // namespace

CHAIN_TEST(fnv1a_matches_the_reference_values) {
  CHECK_EQ(Fnv1a64(nullptr, 0), 0xcbf29ce484222325ull);
  const uint8_t a = 'a';
  CHECK_EQ(Fnv1a64(&a, 1), 0xaf63dc4c8601ec8cull);
}

CHAIN_TEST(stock_hint_and_b2_are_recognised) {
  Elf stock, hint, b2;
  if (!LoadKind("stock", &stock) || !LoadKind("hint", &hint) || !LoadKind("b2", &b2)) {
    SKIP("MODAVD_CHAIN_TRANSLATORS does not name readable stock, hint and b2 files");
  }
  ProbeResult r = stock.Check();
  CHECK_EQ(r.style, kIndexStock);
  CHECK(r.failed == nullptr);
  r = hint.Check();
  CHECK_EQ(r.style, kIndexStock);
  r = b2.Check();
  CHECK_EQ(r.style, kIndexB2);
  CHECK(r.failed == nullptr);
}

CHAIN_TEST(one_changed_byte_in_any_probe_is_refused) {
  Elf stock, b2;
  if (!LoadKind("stock", &stock) || !LoadKind("b2", &b2)) {
    SKIP("MODAVD_CHAIN_TRANSLATORS does not name readable stock and b2 files");
  }
  for (Elf* lib : {&stock, &b2}) {
    for (const LayoutProbe& p : kLayoutProbes) {
      for (uint32_t k : {0u, p.len / 2, p.len - 1}) {
        uint8_t* b = lib->At(p.vaddr + k, 1);
        CHECK(b != nullptr);
        if (b == nullptr) continue;
        const uint8_t was = *b;
        *b ^= 0x01;
        const ProbeResult r = lib->Check();
        CHECK_EQ(r.style, kIndexUnknown);
        CHECK_EQ(r.failed_vaddr, p.vaddr);
        *b = was;
      }
    }
    for (const IndexProbe& p : kIndexProbes) {
      uint8_t* b = lib->At(p.vaddr, 1);
      CHECK(b != nullptr);
      if (b == nullptr) continue;
      const uint8_t was = *b;
      *b ^= 0x80;
      CHECK_EQ(lib->Check().style, kIndexUnknown);
      *b = was;
    }
    CHECK(lib->Check().style != kIndexUnknown);
  }
}

CHAIN_TEST(a_table_index_patched_in_some_places_only_is_refused) {
  Elf stock, b2;
  if (!LoadKind("stock", &stock) || !LoadKind("b2", &b2)) {
    SKIP("MODAVD_CHAIN_TRANSLATORS does not name readable stock and b2 files");
  }
  constexpr size_t n = sizeof(kIndexProbes) / sizeof(kIndexProbes[0]);
  // Every non-trivial mix of the three places: stock bytes in some, B2 in the rest.
  for (unsigned mask = 1; mask + 1 < (1u << n); ++mask) {
    Elf mixed = stock;
    for (size_t i = 0; i < n; ++i) {
      if ((mask & (1u << i)) == 0) continue;
      const IndexProbe& p = kIndexProbes[i];
      memcpy(mixed.At(p.vaddr, p.len), b2.At(p.vaddr, p.len), p.len);
    }
    const ProbeResult r = mixed.Check();
    CHECK_EQ(r.style, kIndexUnknown);
    CHECK(r.failed != nullptr);
  }
}

int main() { return chain_test::RunAll("probe_test"); }
