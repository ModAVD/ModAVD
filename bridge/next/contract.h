// Copyright 2026 qiyinxi
// SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)
//
// The Next selection and ABI contract. Shared by the two libraries and the
// host tests; in particular this header cannot depend on the C++ runtime.

#ifndef MODAVD_NEXT_CONTRACT_H_
#define MODAVD_NEXT_CONTRACT_H_

#include <stddef.h>
#include <stdint.h>
#include <string.h>

namespace modavd_next {

constexpr size_t kListBytes = 1024;
constexpr size_t kPackageBytes = 127;  // Manager instsettings.ValidPackage
constexpr char kGames[] = "ro.boot.modavd.bridge.games";

// Require an entire Android package, never a prefix, property name or wildcard.
inline bool Package(const char* p, size_t length) {
  if (!p || !length || length > kPackageBytes) return false;
  bool first = true;
  bool dotted = false;
  for (size_t i = 0; i < length; ++i) {
    const char c = p[i];
    if (c == '.') {
      if (first) return false;
      first = true;
      dotted = true;
      continue;
    }
    const bool letter = ('a' <= c && c <= 'z') || ('A' <= c && c <= 'Z');
    if (!letter && (first || !(('0' <= c && c <= '9') || c == '_'))) return false;
    first = false;
  }
  return dotted && !first;
}

enum class Match { kDisabled, kOther, kTarget };

// The package was selected once in this process at initialize(). Recheck
// the eventual process name against it, not against a newer live list.
inline bool SelectedProcess(const char* package, const char* process) {
  if (!package || !process) return false;
  const size_t n = strnlen(package, kPackageBytes + 1);
  if (!Package(package, n)) return false;
  if (strncmp(process, package, n) != 0) return false;
  const char* tail = process + n;
  if (!*tail || strcmp(tail, "_zygote") == 0) return true;
  if (tail[0] != ':' || !tail[1]) return false;
  for (const char* p = tail + 1; *p; ++p) {
    const char c = *p;
    const bool letter = ('a' <= c && c <= 'z') || ('A' <= c && c <= 'Z');
    if (!letter && !('0' <= c && c <= '9') && c != '_' && c != '.') return false;
  }
  return true;
}

// All fields must be valid, including those after a match. The early caller
// passes a package, not argv[0]: foo.bar_zygote can itself be another package.
// At the later process check, allow only a suffix of the selected package.
inline Match Games(const char* value, const char* package, const char* process = nullptr) {
  if (!value || !*value || strnlen(value, kListBytes + 1) > kListBytes) return Match::kDisabled;
  const size_t n = package ? strnlen(package, kPackageBytes + 1) : 0;
  bool found = false;
  for (const char* p = value;;) {
    const char* comma = strchr(p, ',');
    const size_t size = comma ? static_cast<size_t>(comma - p) : strlen(p);
    if (!Package(p, size)) return Match::kDisabled;  // includes "0" and empty fields
    if (n == size && memcmp(p, package, n) == 0) found = true;
    if (!comma) break;
    p = comma + 1;
  }
  if (!found) return Match::kOther;
  return !process || SelectedProcess(package, process) ? Match::kTarget : Match::kOther;
}

constexpr size_t CallbackBytes(uint32_t version) {
  return version == 6 ? 144 : version == 7 ? 160 : version == 8 ? 168 : 0;
}

// 'size' is the loaded ELF symbol's size, not the size of our local struct.
// Never even fetch the version if the object is too small. The signal-handler
// *function* is required, but a null handler returned by it is normal.
template <class IsCode>
inline size_t CheckedCallbacks(const void* object, size_t size, IsCode is_code) {
  if (!object || size < sizeof(uint32_t)) return 0;
  uint32_t version;
  memcpy(&version, object, sizeof(version));
  if (CallbackBytes(version) != size) return 0;
  for (size_t offset = 8; offset < size; offset += 8) {
    if (offset == 0x58) continue;  // unused_initAnonymousNamespace
    uintptr_t address;
    memcpy(&address, static_cast<const char*>(object) + offset, sizeof(address));
    if (!address || !is_code(address)) return 0;
  }
  return size;
}

constexpr char kTranslator[] = "libndk_translation.so";
constexpr char kCompanion[] = "libmodavd_gate_next.so";
constexpr char kSelect[] = "modavd_gate_select_next";
using SelectFn = int (*)(const char* package, void* translator, const void* callbacks);

// These are the existing Berberis interfaces only. No fallback to a different
// generation, another copy of the DSO, or private offsets.
constexpr const char* kSymbols[] = {
    "_ZN8berberis21WrapGuestFunctionImplEmPKcPFvmPNS_19GuestArgumentBufferEES1_",
    "_ZN8berberis12RunGuestCallEmPNS_19GuestArgumentBufferE",
    "_ZN8berberis14GuestMapShadow11GetInstanceEv",
    "_ZNK8berberis14GuestMapShadow12IsExecutableEmm",
    "_ZN8berberis22MakeTrampolineCallableEmbPFvPKvPNS_11ThreadStateEES1_PKc",
    "_ZN8berberis11GetCPUStateERNS_11ThreadStateE",
    "_ZN8berberis11GetCpuStateEP21NativeBridgeGuestRegsPKNS_8CPUStateE",
    "_ZN8berberis22SetReturnValueRegisterERNS_8CPUStateEm",
};
struct Api {
  void* entry[8] = {};
};
static_assert(sizeof(kSymbols) / sizeof(*kSymbols) == 8);

template <class Lookup, class Owner>
inline bool Resolve(const void* base, Lookup lookup, Owner owner, Api* result) {
  if (!base || !result) return false;
  Api candidate;
  for (size_t i = 0; i < 8; ++i) {
    void* address = lookup(kSymbols[i]);
    if (!address || owner(address, kSymbols[i]) != base) return false;
    candidate.entry[i] = address;
  }
  *result = candidate;  // never publish a partial set
  return true;
}

inline bool CompanionReady(const void* first_owner, const void* selector_owner) {
  return first_owner && first_owner == selector_owner;
}

inline bool UseGate(bool selected, bool installed, const void* shadow) {
  return selected && installed && shadow != nullptr;
}

}  // namespace modavd_next
#endif  // MODAVD_NEXT_CONTRACT_H_
