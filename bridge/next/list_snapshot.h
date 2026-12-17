// Copyright 2026 qiyinxi
// SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)

#ifndef MODAVD_NEXT_LIST_SNAPSHOT_H_
#define MODAVD_NEXT_LIST_SNAPSHOT_H_

#include <stdio.h>

#include "contract.h"

namespace modavd_next {

// A complete, immutable boot request is required even when an override is
// present. "0" is a valid empty list; a missing property is not. Only games
// selects the basic bridge. The other two memberships never change flags.
enum class Read { kFound, kMissing, kError };
struct Membership {
  bool games = false;
  bool nosigsegv = false;
  bool chain = false;
};

constexpr char kCurrent[] = "debug.modavd.bridge.current";
constexpr size_t kChunkBytes = 90;
constexpr size_t kMarkerBytes = 27;
constexpr const char* kBootKeys[] = {kGames, "ro.boot.modavd.bridge.nosigsegv",
                                    "ro.boot.modavd.bridge.chain"};
constexpr const char* kLists[] = {"games", "nosigsegv", "chain"};

inline bool MembershipOf(const char* value, const char* package, bool* member) {
  if (strcmp(value, "0") == 0) {
    *member = false;
    return true;
  }
  const Match result = Games(value, package);
  *member = result == Match::kTarget;
  return result != Match::kDisabled;
}

template <class Reader>
inline bool Baseline(Reader read, const char* package, Membership* out) {
  bool hit[3];
  char value[kListBytes + 1];
  for (size_t i = 0; i < 3; ++i) {
    if (read(kBootKeys[i], value, sizeof(value)) != Read::kFound ||
        !MembershipOf(value, package, &hit[i])) return false;
  }
  *out = {hit[0], hit[1], hit[2]};
  return true;
}

inline bool HexField(const char* src, size_t n, uint64_t* out) {
  uint64_t value = 0;
  for (size_t i = 0; i < n; ++i) {
    const char c = src[i];
    if (c >= '0' && c <= '9') value = value * 16 + (c - '0');
    else if (c >= 'a' && c <= 'f') value = value * 16 + (c - 'a' + 10);
    else return false;
  }
  *out = value;
  return true;
}

// v1: "1", bank a/b, three lengths (3 hex digits each), FNV-1a-64
// (16 hex digits) over the three NUL-terminated lists. The check catches
// torn/reused banks; Android property permissions, not the hash, control writes.
template <class Reader>
inline bool Override(Reader read, const char* marker, const char* package, Membership* out) {
  if (strlen(marker) != kMarkerBytes || marker[0] != '1' ||
      (marker[1] != 'a' && marker[1] != 'b')) return false;
  uint64_t expected;
  if (!HexField(marker + 11, 16, &expected)) return false;
  uint64_t hash = UINT64_C(14695981039346656037);
  bool hit[3];
  char value[kListBytes + 1];
  for (size_t i = 0; i < 3; ++i) {
    uint64_t length;
    if (!HexField(marker + 2 + i * 3, 3, &length) || !length || length > kListBytes) return false;
    for (size_t at = 0; at < length; at += kChunkBytes) {
      char key[48];
      const int n = snprintf(key, sizeof(key), "debug.modavd.bridge.%c.%s.%zu",
                             marker[1], kLists[i], at / kChunkBytes);
      const size_t bytes = length - at < kChunkBytes ? length - at : kChunkBytes;
      if (n <= 0 || static_cast<size_t>(n) >= sizeof(key) ||
          read(key, value + at, bytes + 1) != Read::kFound ||
          strlen(value + at) != bytes) return false;
    }
    if (!MembershipOf(value, package, &hit[i])) return false;
    for (size_t j = 0; j <= length; ++j) {
      hash = (hash ^ static_cast<unsigned char>(value[j])) * UINT64_C(1099511628211);
    }
  }
  if (hash != expected) return false;
  *out = {hit[0], hit[1], hit[2]};
  return true;
}

// Read once at app initialization, never in a signal handler. A bad live
// snapshot must not resurrect a package removed from the boot list.
template <class Reader>
inline bool ReadLists(Reader read, const char* package, Membership* out) {
  *out = {};
  Membership result;
  if (!Baseline(read, package, &result)) return false;
  char before[kMarkerBytes + 1], after[kMarkerBytes + 1];
  const Read state = read(kCurrent, before, sizeof(before));
  if (state == Read::kError ||
      (state == Read::kFound && !Override(read, before, package, &result)) ||
      read(kCurrent, after, sizeof(after)) != state ||
      (state == Read::kFound && strcmp(before, after) != 0)) return false;
  *out = result;
  return true;
}

}  // namespace modavd_next
#endif  // MODAVD_NEXT_LIST_SNAPSHOT_H_
