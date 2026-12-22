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

struct State {
  bool active = false;
  int before = 0;
  int applied = 0;
};
template <typename Get, typename Set>
int apply(State& s, int target, ModavdUnityRates& r, Get get, Set set) {
  if (!validTarget(target)) return MODAVD_UNITY_INVALID;
  if (s.active) return MODAVD_UNITY_ALREADY_ACTIVE;
  const int before = get();
  r = {before, before};
  if (!validCurrent(before)) return MODAVD_UNITY_UNSUPPORTED;
  if (before >= target) return MODAVD_UNITY_UNCHANGED;
  s = {true, before, target};
  set(target);
  r.after = get();
  if (r.after == target) return MODAVD_UNITY_OK;
  // A setter that does not round-trip is unsupported. Restore immediately and
  // report a separate failure if that cannot be confirmed.
  set(before);
  r.after = get();
  if (r.after == before) {
    s = {};
    return MODAVD_UNITY_SET_FAILED;
  }
  s.applied = r.after;  // only restore if this failed-set value has not changed again
  return MODAVD_UNITY_RESTORE_FAILED;
}
template <typename Get, typename Set>
int restore(State& s, ModavdUnityRates& r, Get get, Set set) {
  const int current = get();
  r = {current, current};
  if (!s.active) return MODAVD_UNITY_UNCHANGED;
  // Do not overwrite a newer value selected by the application itself.
  if (current != s.applied) {
    s = {};
    return MODAVD_UNITY_APP_CHANGED;
  }
  set(s.before);
  r.after = get();
  if (r.after != s.before) return MODAVD_UNITY_RESTORE_FAILED;
  s = {};
  return MODAVD_UNITY_OK;
}
}  // namespace modavd
