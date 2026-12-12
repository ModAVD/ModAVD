/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// What the pretranslator calls in ndk_translation 0.2.3 (build-id 553ba82b...) and
// the install-time checks that the mapped library is laid out that way. Offsets
// and FNV-1a hashes only; the hashes are the same in the stock, HINT and B2
// libraries (tests/pretrans/probe_hash.py prints them; config_test.cc checks the
// real files when given).
//
// Every function below is reached directly (base + offset), except
// SetTranslatedAndUnlock, which is always called through its GOT slot so our own
// publication wrapper (and any other wrapper in that slot) sees the publications we
// cause.
//
//   TranslateRegionAtFirstGear(pc)             0x18d070  exported; whole body hashed
//   (gear-up, not exported)                    0x18d370  never called: we run the same
//                                              sequence from the exported pieces below and
//                                              hash its body so the sequence is still the one
//                                              the translator uses (two-gear mode asserted,
//                                              LockForGearUp -> IsExecutable(pc,4) ->
//                                              HeavyOptimizeRegion(pc) -> IsExecutable(pc,size)
//                                              -> SetTranslatedAndUnlock(kind, or 6 = NoExec))
//   HeavyOptimizeRegion(pc)                    0x18ce20  returns {code, u32 size, u64 guest
//                                              size, u32 kind} through a hidden pointer
//   TranslationCache::LockForGearUpTranslation 0x18aaf0  entry of a light region, locked, or 0
//   TranslationCache::GetInstance              0x189eb0
//   GuestMapShadow::GetInstance                0x189fa0
//   GuestMapShadow::IsExecutable(pc, size)     0x1858b0  lock-free bitmap lookup
//   TranslationCache::SetTranslatedAndUnlock   GOT 0x240140 (original 0x18aba0)
//   translation mode (int, 3 = two-gear)       0x241b80
//   kEntryNoExec (GOT -> variable -> stub)     GOT 0x23cd18, stub 0x208f00
#ifndef MODAVD_BRIDGE_PRETRANS_PT_PROBE_H_
#define MODAVD_BRIDGE_PRETRANS_PT_PROBE_H_

#include <stddef.h>
#include <stdint.h>

#include "pt_format.h"

namespace modavd_pt {

constexpr unsigned char kTranslatorBuildId[16] = {0x55, 0x3b, 0xa8, 0x2b, 0x76, 0xbb, 0x5a, 0x11,
                                                  0xfd, 0x1d, 0x67, 0xb2, 0xc7, 0xe0, 0x1b, 0x75};

constexpr uintptr_t kOffFirstGear = 0x18d070;
constexpr uintptr_t kOffGearUpReference = 0x18d370;
constexpr uintptr_t kOffHeavyOptimize = 0x18ce20;
constexpr uintptr_t kOffLockGearUp = 0x18aaf0;
constexpr uintptr_t kOffTcGetInstance = 0x189eb0;
constexpr uintptr_t kOffShadowGetInstance = 0x189fa0;
constexpr uintptr_t kOffIsExecutable = 0x1858b0;
constexpr uintptr_t kGotSetTranslated = 0x240140;
constexpr uintptr_t kOffSetTranslated = 0x18aba0;
constexpr uintptr_t kOffModeVar = 0x241b80;
constexpr int kModeTwoGear = 3;
constexpr uintptr_t kGotNoExecVar = 0x23cd18;
constexpr uintptr_t kOffNoExecStub = 0x208f00;

struct PtProbe {
  uint32_t vaddr;
  uint32_t len;
  uint64_t hash;
  const char* what;
};

constexpr PtProbe kPtProbes[] = {
    {0x18d070, 0x2f5, 0x589c3154adf93590ull, "TranslateRegionAtFirstGear body"},
    {0x18d370, 0x2c3, 0xbef91242ae61fa28ull, "gear-up sequence the replay mirrors"},
    {0x18ce20, 0x245, 0x3c235e69eb47b1a5ull, "HeavyOptimizeRegion(pc) and its result layout"},
    {0x18aaf0, 0x70, 0xbb5bd4075a2939b3ull, "LockForGearUpTranslation body"},
    {0x189fa0, 0x10, 0xd4cf8592cc5ed560ull, "GuestMapShadow::GetInstance entry"},
    {0x1858b0, 0x10, 0xcc1df5b53b9675e9ull, "GuestMapShadow::IsExecutable entry"},
    {0x189eb0, 0x15, 0x0a93076928f8e221ull, "TranslationCache::GetInstance"},
    {0x18aba0, 0x10, 0x022f90153a4d2fe4ull, "SetTranslatedAndUnlock entry"},
    {0x208f00, 0x24, 0x6130c50f8724992full, "NoExec entry stub"},
};

// `read(vaddr, len)` returns a pointer to len bytes at base+vaddr, or nullptr.
// Returns nullptr when all match, else what did not.
template <class Read>
const char* CheckPtLayout(Read read, uint32_t* failed_vaddr) {
  for (const PtProbe& p : kPtProbes) {
    const uint8_t* b = read(p.vaddr, p.len);
    if (b == nullptr || Fnv1a64(b, p.len) != p.hash) {
      if (failed_vaddr != nullptr) *failed_vaddr = p.vaddr;
      return p.what;
    }
  }
  return nullptr;
}

}  // namespace modavd_pt

#endif  // MODAVD_BRIDGE_PRETRANS_PT_PROBE_H_
