// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <string.h>
#include "modavd_unity_refresh.h"

namespace modavd {
inline bool validPackage(const char* p) {
  if (!p) return false;
  const size_t len = strnlen(p, 128);
  if (!len || len >= 128) return false;
  bool first = true, dotted = false;
  for (size_t i = 0; i < len; ++i) {
    const char c = p[i];
    if (c == '.') {
      if (first) return false;
      first = true;
      dotted = true;
      continue;
    }
    const bool letter = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z');
    if (!letter && (first || !((c >= '0' && c <= '9') || c == '_'))) return false;
    first = false;
  }
  return dotted && !first;
}
inline bool validTarget(int target) { return target > 60 && target <= 500; }
inline bool validCurrent(int target) { return target >= -1 && target <= 500; }

inline unsigned rateBit(int rate) {
  return rate == -1 ? 1u : rate == 30 ? 2u : rate == 60 ? 4u : 0u;
}
inline int adjust(int requested, unsigned approved_mask, int target, int& adjusted) {
  adjusted = requested;
  if (!validTarget(target) || !validCurrent(requested) || !approved_mask || (approved_mask & ~7u))
    return MODAVD_UNITY_INVALID;
  if (!(rateBit(requested) & approved_mask) || target <= requested) return MODAVD_UNITY_UNCHANGED;
  adjusted = target;
  return MODAVD_UNITY_OK;
}
}  // namespace modavd
