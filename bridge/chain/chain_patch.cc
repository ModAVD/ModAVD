/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
#include "chain_patch.h"

#include <string.h>

namespace modavd_chain {
namespace {

// Recommended multi-byte nops, one instruction each.
constexpr uint8_t kNop1[] = {0x90};
constexpr uint8_t kNop2[] = {0x66, 0x90};
constexpr uint8_t kNop3[] = {0x0f, 0x1f, 0x00};
const uint8_t* const kNops[] = {nullptr, kNop1, kNop2, kNop3};

}  // namespace

bool Rel32For(uint64_t rel_addr, uint64_t dest, uint32_t* value) {
  const int64_t delta = static_cast<int64_t>(dest - (rel_addr + 4));
  if (delta < INT32_MIN || delta > INT32_MAX) return false;
  *value = static_cast<uint32_t>(static_cast<int32_t>(delta));
  return true;
}

bool EncodeExit(uint8_t out[kExitLen], uint64_t site, uint64_t dest) {
  const unsigned k = ExitPad(site);
  uint32_t rel;
  if (!Rel32For(site + k + 1, dest, &rel)) return false;
  if (k != 0) memcpy(out, kNops[k], k);
  out[k] = 0xe9;
  memcpy(out + k + 1, &rel, sizeof(rel));
  memset(out + k + 5, 0xcc, kExitLen - (k + 5));
  return true;
}

void EncodeOriginalExit(uint8_t out[kExitLen], uint64_t slot) {
  out[0] = 0x48;
  out[1] = 0xb9;
  memcpy(out + 2, &slot, sizeof(slot));
  out[10] = 0xff;
  out[11] = 0x21;
}

ExitForm DecodeExit(const uint8_t bytes[kExitLen], uint64_t site, uint64_t* value) {
  if (bytes[0] == 0x48 && bytes[1] == 0xb9 && bytes[10] == 0xff && bytes[11] == 0x21) {
    uint64_t slot;
    memcpy(&slot, bytes + 2, sizeof(slot));
    if (value != nullptr) *value = slot;
    return ExitForm::kOriginal;
  }
  const unsigned k = ExitPad(site);
  if (k != 0 && memcmp(bytes, kNops[k], k) != 0) return ExitForm::kOther;
  if (bytes[k] != 0xe9) return ExitForm::kOther;
  for (size_t i = k + 5; i < kExitLen; ++i) {
    if (bytes[i] != 0xcc) return ExitForm::kOther;
  }
  uint32_t rel;
  memcpy(&rel, bytes + k + 1, sizeof(rel));
  if (value != nullptr) *value = Rel32Dest(site + k + 1, rel);
  return ExitForm::kRewritten;
}

void EncodeStub(uint8_t out[kStubLen], uint64_t slot) {
  out[0] = 0x48;
  out[1] = 0xb9;
  memcpy(out + 2, &slot, sizeof(slot));
  out[10] = 0xff;
  out[11] = 0x21;
  memset(out + 12, 0xcc, kStubLen - 12);
}

bool EncodePad(uint8_t out[kPadLen], uint64_t pad, uint64_t poison, uint64_t dest) {
  uint32_t rel;
  if ((pad & 15) != 0 || !Rel32For(pad + kPadRelOffset, dest, &rel)) return false;
  out[0] = 0x48;
  out[1] = 0xb9;
  memcpy(out + 2, &poison, sizeof(poison));
  out[10] = 0x90;
  out[11] = 0xe9;
  memcpy(out + kPadRelOffset, &rel, sizeof(rel));
  return true;
}

bool DecodePad(const uint8_t bytes[kPadLen], uint64_t pad, uint64_t* poison, uint64_t* dest) {
  if (!(bytes[0] == 0x48 && bytes[1] == 0xb9 && bytes[10] == 0x90 && bytes[11] == 0xe9)) return false;
  if (poison != nullptr) memcpy(poison, bytes + 2, sizeof(*poison));
  uint32_t rel;
  memcpy(&rel, bytes + kPadRelOffset, sizeof(rel));
  if (dest != nullptr) *dest = Rel32Dest(pad + kPadRelOffset, rel);
  return true;
}

bool DecodeStub(const uint8_t bytes[kStubLen], uint64_t* slot) {
  if (!(bytes[0] == 0x48 && bytes[1] == 0xb9 && bytes[10] == 0xff && bytes[11] == 0x21)) {
    return false;
  }
  for (size_t i = 12; i < kStubLen; ++i) {
    if (bytes[i] != 0xcc) return false;
  }
  if (slot != nullptr) memcpy(slot, bytes + 2, sizeof(*slot));
  return true;
}

}  // namespace modavd_chain
