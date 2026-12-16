// Copyright 2026 qiyinxi
// SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)

#ifndef MODAVD_NEXT_BOOT_LIST_H_
#define MODAVD_NEXT_BOOT_LIST_H_

#include <sys/system_properties.h>
#include <unistd.h>

#include "list_snapshot.h"

namespace modavd_next {

// ro.* values can exceed PROP_VALUE_MAX. Copy only a complete value inside
// Bionic's callback. Never treat a denied mutable area as an absent override:
// this check is deliberately specific to the supported r08 property layout.
inline Read ReadProperty(const char* key, char* dst, size_t size) {
  const prop_info* info = __system_property_find(key);
  if (!info) {
    if (strcmp(key, kCurrent) == 0 &&
        access("/dev/__properties__/u:object_r:debug_prop:s0", R_OK) != 0) return Read::kError;
    return Read::kMissing;
  }
  struct Copy {
    char* dst;
    size_t size;
    Read result;
  } copy{dst, size, Read::kError};
  __system_property_read_callback(
      info, [](void* data, const char*, const char* value, uint32_t) {
        auto& c = *static_cast<Copy*>(data);
        if (!value) return;
        const size_t n = strnlen(value, c.size);
        if (n == c.size) return;
        memcpy(c.dst, value, n + 1);
        c.result = Read::kFound;
      }, &copy);
  return copy.result;
}

inline bool ValidBootLists() {
  Membership unused;
  return Baseline(ReadProperty, nullptr, &unused);
}

inline bool GameSelected(const char* package) {
  Membership lists;
  return ReadLists(ReadProperty, package, &lists) && lists.games;
}

}  // namespace modavd_next
#endif  // MODAVD_NEXT_BOOT_LIST_H_
