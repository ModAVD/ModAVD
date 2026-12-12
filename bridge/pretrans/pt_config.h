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

// Is this still the command line the process inherited from zygote? ART renames an
// app process only after the native bridge's initialize(): /proc/self/cmdline says
// what zygote's said ("zygote64") until the nice name is set, then
// "<pre-initialized>" for a moment in ActivityThread.main, then the process name.
// zygote_cmdline: what it said in zygote itself (empty when unknown).
inline bool NotNamedYet(const char* cmdline, const char* zygote_cmdline) {
  if (cmdline == nullptr || cmdline[0] == '\0' || cmdline[0] == '<') return true;
  if (zygote_cmdline != nullptr && zygote_cmdline[0] != '\0' && strcmp(cmdline, zygote_cmdline) == 0) {
    return true;
  }
  static const char* const kInherited[] = {
      "zygote", "zygote64", "zygote32", "usap32", "usap64", "app_process", "app_process32",
      "app_process64", "/system/bin/app_process", "/system/bin/app_process32",
      "/system/bin/app_process64",
  };
  for (const char* k : kInherited) {
    if (strcmp(cmdline, k) == 0) return true;
  }
  return false;
}

// The process name a manifest is kept under, from the package initialize() was given
// (never from zygote's name): the package itself for the main process,
// "<package>:<service>" for a service process of it, and "<package>:<name>" when ART
// named the process something that does not start with the package. False while
// cmdline is still the inherited one (NotNamedYet) or when the name does not fit.
inline bool ProcessNameFor(const char* package, const char* cmdline, const char* zygote_cmdline,
                           char* out, size_t cap) {
  if (package == nullptr || package[0] == '\0' || out == nullptr || cap == 0) return false;
  if (NotNamedYet(cmdline, zygote_cmdline)) return false;
  const size_t p = strlen(package);
  const size_t c = strlen(cmdline);
  size_t need;
  if (strcmp(cmdline, package) == 0) {
    need = p;
    if (need + 1 > cap) return false;
    memcpy(out, package, p + 1);
  } else if (c > p + 1 && strncmp(cmdline, package, p) == 0 && cmdline[p] == ':') {
    need = c;
    if (need + 1 > cap) return false;
    memcpy(out, cmdline, c + 1);
  } else {
    need = p + 1 + c;
    if (need + 1 > cap) return false;
    memcpy(out, package, p);
    out[p] = ':';
    memcpy(out + p + 1, cmdline, c + 1);
  }
  return true;
}

// ART puts the new name over argv in place, so a read can catch it half written, and
// "<pre-initialized>" comes and goes. A name is taken once two reads in a row (the
// caller reads every 50 ms) give the same one.
class ProcessNamer {
 public:
  static constexpr size_t kCap = 224;
  // One read of /proc/self/cmdline. True once the name has settled; name() has it.
  bool Feed(const char* package, const char* cmdline, const char* zygote_cmdline) {
    char now[kCap];
    if (!ProcessNameFor(package, cmdline, zygote_cmdline, now, sizeof(now))) {
      have_ = false;
      return false;
    }
    if (have_ && strcmp(now, last_) == 0) return true;
    memcpy(last_, now, strlen(now) + 1);
    have_ = true;
    return false;
  }
  const char* name() const { return last_; }

 private:
  char last_[kCap] = {};
  bool have_ = false;
};

// modavd.pt.modules: which libraries are recorded and replayed, by file name (a .so
// file's name; for a library inside an APK, its DT_SONAME). Unset or empty: the Unity
// game code, not the protection / anti-cheat libraries next to it, nor the system's.
// "*": every arm64 module.
constexpr char kDefaultModules[] = "libil2cpp.so,libunity.so,libmain.so";
// The list ScanModules / Plan take: nullptr for "*".
inline const char* ModulesFromProperty(const char* value) {
  if (value == nullptr || value[0] == '\0') return kDefaultModules;
  if (strcmp(value, "*") == 0) return nullptr;
  return value;
}

// What the translator's SetTranslatedAndUnlock GOT slot holds when we come to wrap it.
enum GotSlot {
  kSlotOriginal = 0,  // the translator's own function
  kSlotOurLibrary,    // another wrapper in this library: the chainer's stand-in
  kSlotOurs,          // our own wrapper already (wrapping it again would loop)
  kSlotForeign,       // someone we do not know
};
inline GotSlot ClassifyGotSlot(uintptr_t now, uintptr_t original, uintptr_t our_wrapper,
                               bool now_in_our_library) {
  if (now == original) return kSlotOriginal;
  if (now == our_wrapper) return kSlotOurs;
  if (now != 0 && now_in_our_library) return kSlotOurLibrary;
  return kSlotForeign;
}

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
