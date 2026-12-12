/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Direct-exit scanner for ndk_translation 0.2.3 heavy-tier generated code.
//
// Pure functions: no OS calls, no allocation, no globals. Built into the
// companion library and, unchanged, into the host tests (bridge/tests/chain).
//
// A direct exit is the 12-byte tail the translator emits for "continue at guest
// pc X":
//     48 B9 <slot:8>   movabs $slot, %rcx     slot = address of X's dispatch slot
//     FF 21            jmpq   *(%rcx)
// It is only accepted when what precedes it names X as well (rule R2) and the slot
// is the one the translation table really uses for X (rule R4):
//   R2  either  48 B8 <pc:8> directly in front (10 bytes), or
//       48 B8 <pc:8> + the 15-byte pending-signal check
//       80 BD 40 03 00 00 02 75 0E FF 25 00 00 00 00 + an 8-byte literal that
//       points into the translator's executable segment (33 bytes in front).
//   R3  0 < pc < 2^48 and the slot is 8-byte aligned.
//   R4  slot == expected_slot(pc); the caller supplies the lookup (in the process:
//       first-level table entry + index; in tests: a model of it).
// Anything else is left alone and only counted.
#ifndef MODAVD_BRIDGE_CHAIN_CHAIN_SCAN_H_
#define MODAVD_BRIDGE_CHAIN_CHAIN_SCAN_H_

#include <stddef.h>
#include <stdint.h>

namespace modavd_chain {

constexpr size_t kExitLen = 12;         // movabs (10) + jmp *(%rcx) (2)
constexpr size_t kAdjacentPrefix = 10;  // movabs $pc,%rax
constexpr size_t kSignalPrefix = 33;    // movabs $pc,%rax + check (15) + literal (8)

enum ExitShape : uint8_t { kShapeAdjacent = 0, kShapeSignalCheck = 1 };

struct ExitSite {
  uint32_t offset;  // of the 48 B9 within the scanned buffer
  uint8_t shape;    // ExitShape
  uint64_t pc;      // guest address the exit continues at
  uint64_t slot;    // the movabs immediate
};

// Second-level index of a guest pc. The stock library uses (pc & 0xffffff) * 8;
// the "B2" table patch uses (pc & 0xfffffc) * 2. Which one a mapped library has is
// read from the byte at kIndexStyleProbe (see chain_runtime.cc).
enum IndexStyle : int { kIndexUnknown = 0, kIndexStock = 1, kIndexB2 = 2 };

inline uint64_t SlotOffsetInSecondLevel(IndexStyle style, uint64_t pc) {
  return style == kIndexB2 ? (pc & 0xfffffcu) * 2 : (pc & 0xffffffu) * 8;
}

struct ScanParams {
  uint64_t text_begin = 0;  // translator executable segment, for the R2 literal
  uint64_t text_end = 0;
  // R4. Returns the slot address the table uses for pc, or 0 when it cannot tell
  // (then the exit is not accepted).
  uint64_t (*expected_slot)(void* ctx, uint64_t pc) = nullptr;
  void* ctx = nullptr;
};

struct ScanStats {
  uint32_t pattern = 0;        // 48 B9 .. FF 21 byte shapes seen
  uint32_t no_anchor = 0;      // R2: nothing in front names a pc
  uint32_t bad_pc = 0;         // R3
  uint32_t bad_slot = 0;       // R3: slot not 8-aligned
  uint32_t slot_mismatch = 0;  // R4
  uint32_t accepted = 0;
  uint32_t adjacent = 0;       // accepted, by shape
  uint32_t signal_check = 0;
  uint32_t overflow = 0;       // accepted but `out` was full
};

// Scans [code, code + size). Writes up to `cap` accepted exits to `out` in address
// order and returns how many it wrote; with out == nullptr it only counts.
// `stats` is added to, never reset. Accepted exits never overlap: the scan resumes
// after the 12 bytes of an accepted one.
//
// With `cursor` the scan starts at offset *cursor, stops as soon as `out` is full
// and leaves the offset to continue from in *cursor, so a caller can walk a region
// in small batches. Without it, exits that do not fit are counted in
// stats->overflow.
size_t ScanExits(const uint8_t* code, size_t size, const ScanParams& params, ExitSite* out,
                 size_t cap, ScanStats* stats, size_t* cursor = nullptr);

// For an exit ScanExits() accepted from [code, code + size) earlier: whether the
// bytes in front of it still name site.pc the way they did (R2 for site.shape,
// including the literal of the signal-check shape). The 12 bytes of the exit
// itself are not looked at here, and neither is R4 (it depends on the translation
// table, not on these bytes).
bool AnchorStillNames(const uint8_t* code, size_t size, const ScanParams& params,
                      const ExitSite& site);

}  // namespace modavd_chain

#endif  // MODAVD_BRIDGE_CHAIN_CHAIN_SCAN_H_
