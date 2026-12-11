/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Byte forms of a direct exit, before and after the chainer has rewritten it.
// Pure functions, shared by the companion library and the host tests.
//
//   original (12 bytes at S)   48 B9 <slot:8> FF 21
//   rewritten                  <k nop bytes> E9 <rel32> CC ... (12 bytes in all)
//                              k = (3 - S) mod 4, so the rel32 field starts at a
//                              multiple of 4 and never straddles a cache line
//   stub (16 bytes, one per    48 B9 <slot:8> FF 21 CC CC CC CC
//   target, in the window)     i.e. the original exit, byte for byte
//
// A rewritten exit jumps either to its target's stub (which reads the slot, exactly
// what the original did) or straight to the target's heavy code. Going from one to
// the other only changes the four rel32 bytes.
#ifndef MODAVD_BRIDGE_CHAIN_CHAIN_PATCH_H_
#define MODAVD_BRIDGE_CHAIN_CHAIN_PATCH_H_

#include <stddef.h>
#include <stdint.h>

#include "chain_scan.h"

namespace modavd_chain {

constexpr size_t kStubLen = 16;

// Number of nop bytes in front of the E9 of a rewritten exit at `site`.
inline unsigned ExitPad(uint64_t site) { return static_cast<unsigned>((3u - (site & 3u)) & 3u); }
// Address of the rel32 field of a rewritten exit at `site`; always 4-aligned.
inline uint64_t ExitRelAddr(uint64_t site) { return site + ExitPad(site) + 1; }

// rel32 value that makes the jump whose displacement field is at `rel_addr` land on
// `dest`. False when dest is out of reach.
bool Rel32For(uint64_t rel_addr, uint64_t dest, uint32_t* value);
inline uint64_t Rel32Dest(uint64_t rel_addr, uint32_t value) {
  return rel_addr + 4 + static_cast<uint64_t>(static_cast<int64_t>(static_cast<int32_t>(value)));
}

// Writes the 12 rewritten bytes for an exit at `site` jumping to `dest`.
bool EncodeExit(uint8_t out[kExitLen], uint64_t site, uint64_t dest);
// The 12 bytes the translator writes: movabs $slot,%rcx; jmpq *(%rcx).
void EncodeOriginalExit(uint8_t out[kExitLen], uint64_t slot);

enum class ExitForm { kOriginal, kRewritten, kOther };
// Classifies 12 bytes read at `site`. kOriginal: *value = slot immediate.
// kRewritten: *value = jump destination; the nop/fill bytes are checked too.
ExitForm DecodeExit(const uint8_t bytes[kExitLen], uint64_t site, uint64_t* value);

void EncodeStub(uint8_t out[kStubLen], uint64_t slot);
bool DecodeStub(const uint8_t bytes[kStubLen], uint64_t* slot);

// Verify mode only (review-abi P2-3, premises.md 2.7): a linked exit goes through a
// per-target pad that loads a non-canonical value into rcx before jumping to the
// target, so a target that did read rcx (the slot address the original exit left
// there) faults at once instead of computing with a wrong value.
//   pad (16 bytes, 16-aligned)   48 B9 <poison:8> 90 E9 <rel32>
// The rel32 field is at pad+12, 4-aligned: retargeting a pad is one aligned store.
constexpr size_t kPadLen = 16;
constexpr size_t kPadRelOffset = 12;
constexpr uint64_t kRcxPoison = 0xdead00000000c0deull;  // not canonical: any use as an address faults
bool EncodePad(uint8_t out[kPadLen], uint64_t pad, uint64_t poison, uint64_t dest);
bool DecodePad(const uint8_t bytes[kPadLen], uint64_t pad, uint64_t* poison, uint64_t* dest);

}  // namespace modavd_chain

#endif  // MODAVD_BRIDGE_CHAIN_CHAIN_PATCH_H_
