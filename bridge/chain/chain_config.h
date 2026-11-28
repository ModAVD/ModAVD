/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// What a process gets from the modavd.chain.* properties, as pure functions:
// parsing a value, matching the package list, and the stage a process really runs
// at once the resources it asked for are known. chain_runtime.cc reads the
// properties and asks the system; the host tests (config_test.cc) check the rules.
#ifndef MODAVD_BRIDGE_CHAIN_CHAIN_CONFIG_H_
#define MODAVD_BRIDGE_CHAIN_CHAIN_CONFIG_H_

#include <stddef.h>
#include <string.h>

namespace modavd_chain {

constexpr int kMaxStage = 3;
constexpr int kDefaultWindowMb = 1024;
// With verify=1 the top of the window holds 16 MiB of stubs and rcx pads; at least
// as much again stays for code.
constexpr int kMinWindowMb = 32;
constexpr int kMaxWindowMb = 2040;
constexpr int kMaxStatsSec = 3600;

// A plain decimal number, nothing else. False for empty, signs, spaces, junk.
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

// modavd.chain.stage. Anything but 0..kMaxStage means 0 (review-conc C8: a typo
// such as "4" or "10" must not land in the linking stage). Unset is 0 as well.
// *bad tells the caller to say so in the log.
inline int StageFromProperty(const char* value, bool* bad) {
  *bad = false;
  if (value == nullptr || *value == '\0') return 0;
  int v = 0;
  if (!ParseDecimal(value, &v) || v > kMaxStage) {
    *bad = true;
    return 0;
  }
  return v;
}

// Sizes: unset or unparsable is the default, out of range is clamped.
inline int IntFromProperty(const char* value, int fallback, int lo, int hi) {
  int v = 0;
  if (value == nullptr || !ParseDecimal(value, &v)) return fallback;
  return v < lo ? lo : (v > hi ? hi : v);
}

inline bool IsOne(const char* value) {
  return value != nullptr && value[0] == '1' && value[1] == '\0';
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

// Why a process runs lower than asked. Several can apply; each is logged.
enum Downgrade : unsigned {
  kDownNoWindow = 1u << 0,      // window could not be reserved: stage 0
  kDownStubsNotExec = 1u << 1,  // stub area could not be made executable: stage <= 1
  kDownNoTables = 1u << 2,      // table memory unavailable: counting only, stage <= 1
  kDownNoForkMark = 1u << 3,    // no MADV_WIPEONFORK: no tables, stage <= 1 (review-abi P1-1)
  kDownNoEntryValues = 1u << 4, // "translating"/"invalidating" values unknown: stage <= 1 (review-conc C3)
  kDownNoSyncCore = 1u << 5,    // no membarrier SYNC_CORE on a CPU without AMD's rule: stage <= 2 (review-abi P2-2)
};

struct StageInputs {
  int requested = 0;
  bool window = false;       // reserved (only asked for at stage >= 1)
  bool stubs = false;        // stub area executable (only asked for at stage >= 2)
  bool tables = false;       // table arena mapped
  bool fork_mark = false;    // MADV_WIPEONFORK page
  bool entry_values = false; // the translator's "translating" / "invalidating" slot values
  bool sync_core = false;    // membarrier(PRIVATE_EXPEDITED_SYNC_CORE) registered
  bool vendor_amd = false;   // AMD: an aligned single store to code needs no sync (premises.md 3.1)
};

struct StageDecision {
  int stage = 0;
  bool tables = false;    // the table core (and with it the chain lock) is used
  unsigned downgrades = 0;
};

inline StageDecision DecideStage(const StageInputs& in) {
  StageDecision d;
  int stage = in.requested < 0 ? 0 : (in.requested > kMaxStage ? 0 : in.requested);
  if (stage >= 1 && !in.window) {
    stage = 0;
    d.downgrades |= kDownNoWindow;
  }
  if (stage >= 2 && !in.stubs) {
    stage = 1;
    d.downgrades |= kDownStubsNotExec;
  }
  // Without a way to tell fork children from vfork children the lock cannot be
  // made fork-safe; nothing that needs it runs.
  const bool tables = in.tables && in.fork_mark;
  if (!in.fork_mark) d.downgrades |= kDownNoForkMark;
  if (in.fork_mark && !in.tables) d.downgrades |= kDownNoTables;
  if (!tables && stage > 1) stage = 1;
  if (stage >= 2 && !in.entry_values) {
    stage = 1;
    d.downgrades |= kDownNoEntryValues;
  }
  // Linking writes live code. On AMD the manual allows it without serialising the
  // other cores; elsewhere only with membarrier SYNC_CORE after every move off
  // heavy code.
  if (stage >= 3 && !in.sync_core && !in.vendor_amd) {
    stage = 2;
    d.downgrades |= kDownNoSyncCore;
  }
  d.stage = stage;
  d.tables = tables;
  return d;
}

}  // namespace modavd_chain

#endif  // MODAVD_BRIDGE_CHAIN_CHAIN_CONFIG_H_
