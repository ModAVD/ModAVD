/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// The code-pool window: one contiguous range of addresses shorter than 2 GiB that
// the translator's code-pool blocks are carved from, in request order, so that any
// two places in generated code are within rel32 of each other.
//
//   [begin ........................ code_end)[code_end ........ end)
//    blocks handed to the code pool           stubs (one per target)
//
// This header only does the arithmetic; reserving the range and changing page
// protections is the caller's business (chain_runtime.cc), which keeps it testable
// on any host. Take() may be called by several threads at once.
#ifndef MODAVD_BRIDGE_CHAIN_CHAIN_WINDOW_H_
#define MODAVD_BRIDGE_CHAIN_CHAIN_WINDOW_H_

#include <stddef.h>
#include <stdint.h>

namespace modavd_chain {

constexpr uint64_t kWindowPage = 4096;
// rel32 reaches +-2 GiB from the end of the jump; one page of slack.
constexpr uint64_t kWindowMaxBytes = (uint64_t{1} << 31) - kWindowPage;

struct Window {
  uint64_t begin = 0;
  uint64_t code_end = 0;
  uint64_t end = 0;
  uint64_t next = 0;  // first address not handed out yet; atomic

  // False when the layout is impossible (too long for rel32, stub area does not
  // fit, not page aligned).
  bool Init(uint64_t base, uint64_t total_bytes, uint64_t stub_bytes) {
    begin = code_end = end = next = 0;
    if (base == 0 || (base & (kWindowPage - 1)) != 0 || (total_bytes & (kWindowPage - 1)) != 0 ||
        (stub_bytes & (kWindowPage - 1)) != 0 || total_bytes > kWindowMaxBytes ||
        stub_bytes >= total_bytes || base + total_bytes < base) {
      return false;
    }
    begin = base;
    end = base + total_bytes;
    code_end = end - stub_bytes;
    next = begin;
    return true;
  }

  bool valid() const { return end != 0; }
  bool ContainsCode(uint64_t addr) const { return addr >= begin && addr < code_end; }
  uint64_t used() const { return __atomic_load_n(&next, __ATOMIC_RELAXED) - begin; }
  uint64_t capacity() const { return code_end - begin; }

  // Hands out `bytes` (rounded up to whole pages) or returns 0 when what is left
  // is too small. A refused request takes nothing, so a later smaller one can
  // still succeed.
  uint64_t Take(uint64_t bytes, uint64_t* rounded) {
    if (!valid() || bytes == 0 || bytes > capacity()) return 0;
    const uint64_t size = (bytes + kWindowPage - 1) & ~(kWindowPage - 1);
    uint64_t cur = __atomic_load_n(&next, __ATOMIC_RELAXED);
    for (;;) {
      if (size > code_end - cur) return 0;
      if (__atomic_compare_exchange_n(&next, &cur, cur + size, true, __ATOMIC_ACQ_REL,
                                      __ATOMIC_RELAXED)) {
        if (rounded != nullptr) *rounded = size;
        return cur;
      }
    }
  }
};

}  // namespace modavd_chain

#endif  // MODAVD_BRIDGE_CHAIN_CHAIN_WINDOW_H_
