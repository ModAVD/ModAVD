/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// The modavd.pt.* properties as pure functions (config_test.cc). pt_runtime.cc
// reads the properties; the rules for what a value means live here.
#ifndef MODAVD_BRIDGE_PRETRANS_PT_CONFIG_H_
#define MODAVD_BRIDGE_PRETRANS_PT_CONFIG_H_

#include <stddef.h>
#include <stdint.h>
#include <string.h>

namespace modavd_pt {

enum Mode { kModeOff = 0, kModeRecord = 1, kModeReplay = 2, kModeAuto = 3 };

// modavd.pt: off (unset, "", "0", "off"), record, replay, auto. Anything else is
// off, and *bad says the caller should log it.
inline Mode ModeFromProperty(const char* v, bool* bad) {
  *bad = false;
  if (v == nullptr || v[0] == '\0' || strcmp(v, "0") == 0 || strcmp(v, "off") == 0) return kModeOff;
  if (strcmp(v, "record") == 0) return kModeRecord;
  if (strcmp(v, "replay") == 0) return kModeReplay;
  if (strcmp(v, "auto") == 0) return kModeAuto;
  *bad = true;
  return kModeOff;
}

inline const char* ModeName(Mode m) {
  switch (m) {
    case kModeRecord: return "record";
    case kModeReplay: return "replay";
    case kModeAuto: return "auto";
    default: return "off";
  }
}

// A plain decimal number, nothing else.
inline bool ParseDecimal(const char* value, int* out) {
  if (value == nullptr || *value < '0' || *value > '9') return false;
  int v = 0;
  for (const char* p = value; *p != '\0'; ++p) {
    if (*p < '0' || *p > '9' || v > 100000) return false;
    v = v * 10 + (*p - '0');
  }
  *out = v;
  return true;
}

// Unset or unparsable: fallback. Out of range: clamped.
inline int IntFromProperty(const char* value, int fallback, int lo, int hi) {
  int v = 0;
  if (value == nullptr || !ParseDecimal(value, &v)) return fallback;
  return v < lo ? lo : (v > hi ? hi : v);
}

// On unless exactly "0".
inline bool IsNotZero(const char* value) {
  return !(value != nullptr && value[0] == '0' && value[1] == '\0');
}

// Exact match against one entry of a comma-separated list.
inline bool OnList(const char* list, const char* name) {
  if (list == nullptr || name == nullptr) return false;
  const size_t want = strlen(name);
  if (want == 0) return false;
  for (const char* p = list; *p != '\0';) {
    const char* comma = strchr(p, ',');
    const size_t len = comma != nullptr ? static_cast<size_t>(comma - p) : strlen(p);
    if (len == want && strncmp(p, name, len) == 0) return true;
    p = comma != nullptr ? comma + 1 : p + len;
  }
  return false;
}

constexpr int kMaxThreads = 4;
// Workers by default: one on a 2- or 3-core instance (the game's main thread must
// keep a core), two from four cores up.
inline int DefaultThreads(int online_cpus) { return online_cpus >= 4 ? 2 : 1; }

// The manifest's file name: the process name with anything but [A-Za-z0-9._-]
// turned into '_' (":remote" processes of the same package get their own file).
// False when the name is empty or does not fit.
inline bool ManifestName(const char* process, char* out, size_t cap) {
  if (process == nullptr || process[0] == '\0') return false;
  const char* suffix = ".ptm";
  const size_t n = strlen(process);
  if (n + strlen(suffix) + 1 > cap || n > 200) return false;
  for (size_t i = 0; i < n; ++i) {
    const char c = process[i];
    const bool ok = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
                    c == '.' || c == '_' || c == '-';
    out[i] = ok ? c : '_';
  }
  // Never "." or "..".
  if (out[0] == '.') out[0] = '_';
  memcpy(out + n, suffix, strlen(suffix) + 1);
  return true;
}

// The recording stops growing the file at this many entries.
constexpr uint32_t kDefaultMaxRecord = 1u << 19;

}  // namespace modavd_pt

#endif  // MODAVD_BRIDGE_PRETRANS_PT_CONFIG_H_
