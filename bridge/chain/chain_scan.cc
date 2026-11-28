/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
#include "chain_scan.h"

#include <string.h>

namespace modavd_chain {
namespace {

// cmpb $2, 0x340(%rbp) ; jne +14 ; jmpq *0(%rip)   — the pending-signal check the
// translator puts in front of some exits. The 8-byte literal that follows is the
// address of its exit-generated-code stub.
constexpr uint8_t kSignalCheck[15] = {0x80, 0xbd, 0x40, 0x03, 0x00, 0x00, 0x02, 0x75,
                                      0x0e, 0xff, 0x25, 0x00, 0x00, 0x00, 0x00};

inline uint64_t Load64(const uint8_t* p) {
  uint64_t v;
  memcpy(&v, p, sizeof(v));
  return v;
}

}  // namespace

size_t ScanExits(const uint8_t* code, size_t size, const ScanParams& params, ExitSite* out,
                 size_t cap, ScanStats* stats, size_t* cursor) {
  ScanStats local;
  ScanStats& st = stats != nullptr ? *stats : local;
  size_t n = 0;
  size_t p = cursor != nullptr ? *cursor : 0;
  if (code == nullptr) size = 0;
  for (; p + kExitLen <= size; ++p) {
    if (cursor != nullptr && out != nullptr && n == cap) break;  // batch full: resume here
    if (code[p + 1] != 0xb9) {
      // No shape starts before the byte in front of the next B9: go there in one
      // step (memchr), instead of testing every offset. The offsets skipped are
      // exactly those the test below would have rejected.
      const size_t last = size - kExitLen;  // the last offset a shape can start at
      const void* hit = p < last ? memchr(code + p + 2, 0xb9, last - p) : nullptr;
      if (hit == nullptr) {
        p = last + 1;  // where the byte-by-byte walk would have stopped
        break;
      }
      p = static_cast<size_t>(static_cast<const uint8_t*>(hit) - code) - 1;
    }
    if (!(code[p] == 0x48 && code[p + 10] == 0xff && code[p + 11] == 0x21)) continue;
    ++st.pattern;
    ExitSite site;
    if (p >= kAdjacentPrefix && code[p - 10] == 0x48 && code[p - 9] == 0xb8) {
      site.pc = Load64(code + p - 8);
      site.shape = kShapeAdjacent;
    } else if (p >= kSignalPrefix && code[p - 33] == 0x48 && code[p - 32] == 0xb8 &&
               memcmp(code + p - 23, kSignalCheck, sizeof(kSignalCheck)) == 0) {
      const uint64_t literal = Load64(code + p - 8);
      if (literal < params.text_begin || literal >= params.text_end) {
        ++st.no_anchor;
        continue;
      }
      site.pc = Load64(code + p - 31);
      site.shape = kShapeSignalCheck;
    } else {
      ++st.no_anchor;
      continue;
    }
    site.slot = Load64(code + p + 2);
    site.offset = static_cast<uint32_t>(p);
    if (site.pc == 0 || (site.pc >> 48) != 0) {
      ++st.bad_pc;
      continue;
    }
    if ((site.slot & 7) != 0) {
      ++st.bad_slot;
      continue;
    }
    const uint64_t want =
        params.expected_slot != nullptr ? params.expected_slot(params.ctx, site.pc) : 0;
    if (want == 0 || want != site.slot) {
      ++st.slot_mismatch;
      continue;
    }
    ++st.accepted;
    if (site.shape == kShapeAdjacent) {
      ++st.adjacent;
    } else {
      ++st.signal_check;
    }
    if (out != nullptr) {
      if (n < cap) {
        out[n++] = site;
      } else {
        ++st.overflow;
      }
    }
    p += kExitLen - 1;  // accepted exits never overlap
  }
  if (cursor != nullptr) *cursor = p;
  return n;
}

bool AnchorStillNames(const uint8_t* code, size_t size, const ScanParams& params,
                      const ExitSite& site) {
  const size_t p = site.offset;
  if (code == nullptr || p + kExitLen > size) return false;
  if (site.shape == kShapeAdjacent) {
    return p >= kAdjacentPrefix && code[p - 10] == 0x48 && code[p - 9] == 0xb8 &&
           Load64(code + p - 8) == site.pc;
  }
  // The scanner tries the adjacent shape first; with the check's last two bytes
  // (00 00) right in front of the literal it cannot match here.
  if (site.shape != kShapeSignalCheck || p < kSignalPrefix || code[p - 33] != 0x48 ||
      code[p - 32] != 0xb8 || memcmp(code + p - 23, kSignalCheck, sizeof(kSignalCheck)) != 0) {
    return false;
  }
  const uint64_t literal = Load64(code + p - 8);
  return literal >= params.text_begin && literal < params.text_end &&
         Load64(code + p - 31) == site.pc;
}

}  // namespace modavd_chain
