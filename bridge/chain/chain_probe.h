/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Install-time checks that the mapped translator is laid out the way the hooks
// assume (review-abi P2-1, P3-1). The build-id cannot tell file patches apart
// (HINT and B2 keep it), and the GOT values only prove the 0.2.3 layout, not that
// the functions behind them are unchanged. So the places whose meaning the
// wrappers depend on are compared too: a struct offset read, a kind constant,
// the by-value HostCodePiece, the instance address, the table index.
//
// Only offsets and FNV-1a hashes of a few bytes are recorded here, never the
// translator's bytes. Pure functions; probe_test.cc runs them on real files.
#ifndef MODAVD_BRIDGE_CHAIN_CHAIN_PROBE_H_
#define MODAVD_BRIDGE_CHAIN_CHAIN_PROBE_H_

#include <stddef.h>
#include <stdint.h>

#include "chain_scan.h"

namespace modavd_chain {

inline uint64_t Fnv1a64(const uint8_t* p, size_t n) {
  uint64_t h = 0xcbf29ce484222325ull;
  for (size_t i = 0; i < n; ++i) {
    h ^= p[i];
    h *= 0x100000001b3ull;
  }
  return h;
}

struct LayoutProbe {
  uint32_t vaddr;  // offset from the load base
  uint32_t len;
  uint64_t hash;
  const char* what;
};

// Identical in the stock, HINT and B2 libraries of build-id 553ba82b.
constexpr LayoutProbe kLayoutProbes[] = {
    {0x18aba0, 16, 0x022f90153a4d2fe4ull, "SetTranslatedAndUnlock entry"},
    {0x18abef, 6, 0xebdd1a948004b309ull, "entry+0 is the slot address"},
    {0x18ac05, 26, 0x275a9025d000329eull, "publication asserts Translating slot, kind 5 at entry+0x10"},
    {0x18ac23, 14, 0x2620d59742612bceull, "HostCodePiece by value on the stack, .code into the slot"},
    {0x18ac39, 15, 0x0e4edaa0b45df76bull, ".size, guest size, kind stored at entry+8/+0xc/+0x10"},
    {0x18ad61, 9, 0x34e10f8e9ce84cacull, "max_guest_size_ at TC+0xa0"},
    {0x18a7af, 7, 0x110822045d7bdc05ull, "first-level table at TC+0x80"},
    {0x18cf2c, 17, 0x88e48f27fc1d63b3ull, "heavy tier publishes kind 2"},
    {0x189eb0, 21, 0x0a93076928f8e221ull, "TranslationCache instance at 0x242fb8"},
    {0x20222d, 11, 0xc4c576fded791109ull, "exits index the first level by pc>>24"},
    {0x18b560, 16, 0x019ac91539cf6ccbull, "InvalidateGuestRange entry"},
    {0x2090d0, 16, 0x3484a277948ae5a3ull, "ExecRegionAnonymousFactory::Create entry"},
    {0x2090a0, 16, 0xcd8edb0b2c3523dfull, "ExecRegion::Detach entry"},
    {0x2021c0, 16, 0x05c64a6424722206ull, "EmitDirectDispatch entry"},
    {0x18aa10, 16, 0x9287e13010764890ull, "LockForTranslationUnsafe entry"},
};

struct IndexProbe {
  uint32_t vaddr;
  uint32_t len;
  uint64_t stock;  // (pc & 0xffffff) * 8
  uint64_t b2;     // (pc & 0xfffffc) * 2
  const char* what;
};

// All three must agree: a library patched in only some of them computes slots
// one way when it emits exits and another when it adds entries.
constexpr IndexProbe kIndexProbes[] = {
    {0x20221e, 7, 0x20a3a06d42a9381eull, 0x4bf1a2854cfaa7d1ull, "exit index mask"},
    {0x202238, 4, 0xc61a59e5d56dd6d4ull, 0xc619d9e5d56cfd54ull, "exit index scale"},
    {0x18a80c, 13, 0x088e2b44a7eedce9ull, 0x98ba9802b9dfaab6ull, "entry index mask and scale"},
};

struct ProbeResult {
  IndexStyle style = kIndexUnknown;  // kIndexUnknown: do not install
  const char* failed = nullptr;      // what did not match
  uint32_t failed_vaddr = 0;
};

// `read(vaddr, len)` returns a pointer to len bytes at base+vaddr, or nullptr.
template <class Read>
ProbeResult CheckTranslatorLayout(Read read) {
  ProbeResult r;
  for (const LayoutProbe& p : kLayoutProbes) {
    const uint8_t* b = read(p.vaddr, p.len);
    if (b == nullptr || Fnv1a64(b, p.len) != p.hash) {
      r.failed = p.what;
      r.failed_vaddr = p.vaddr;
      return r;
    }
  }
  int stock = 0, b2 = 0;
  for (const IndexProbe& p : kIndexProbes) {
    const uint8_t* b = read(p.vaddr, p.len);
    const uint64_t h = b != nullptr ? Fnv1a64(b, p.len) : 0;
    if (h == p.stock) {
      ++stock;
    } else if (h == p.b2) {
      ++b2;
    } else {
      r.failed = p.what;
      r.failed_vaddr = p.vaddr;
      return r;
    }
  }
  constexpr int n = static_cast<int>(sizeof(kIndexProbes) / sizeof(kIndexProbes[0]));
  if (stock == n) {
    r.style = kIndexStock;
  } else if (b2 == n) {
    r.style = kIndexB2;
  } else {
    r.failed = "table index patched in some places only";
    r.failed_vaddr = kIndexProbes[0].vaddr;
  }
  return r;
}

}  // namespace modavd_chain

#endif  // MODAVD_BRIDGE_CHAIN_CHAIN_PROBE_H_
