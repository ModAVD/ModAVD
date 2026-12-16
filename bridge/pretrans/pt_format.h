/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// The pretranslation manifest: which guest code of which module was translated the
// last time a process started, in the order it first appeared, and whether it was
// later raised to the heavy tier. Positions are ELF virtual addresses inside the
// module (pc - load bias), so the file does not depend on where the module was
// loaded. Nothing translated is stored.
//
// File layout, little-endian, all fields naturally aligned:
//   Header   64 bytes   magic "MODAVDPT", version, sizes, translator build-id,
//                       counts, creation time, FNV-1a 64 checksum of the whole file
//                       taken with the checksum field zero
//   Module   336 bytes  each: identity (path, file offset of the ELF header, build-id,
//                       file size and mtime) and the exec extent, entry count
//   Entry    16 bytes   each: offset, first_seq, heavy_seq, flags; grouped by module
//                       in module order, within a module in first_seq order
//
// Pure functions: no system calls; format_test.cc covers them.
#ifndef MODAVD_BRIDGE_PRETRANS_PT_FORMAT_H_
#define MODAVD_BRIDGE_PRETRANS_PT_FORMAT_H_

#include <stddef.h>
#include <stdint.h>

namespace modavd_pt {

constexpr uint32_t kFormatVersion = 1;
constexpr uint32_t kHeaderBytes = 64;
constexpr uint32_t kModuleBytes = 336;
constexpr uint32_t kEntryBytes = 16;
constexpr uint32_t kMaxModules = 64;
constexpr uint32_t kMaxEntries = 1u << 20;
constexpr uint32_t kMaxPath = 255;
constexpr uint32_t kMaxBuildId = 32;
constexpr uint32_t kNoSeq = 0xffffffffu;
constexpr uint32_t kEntryHeavy = 1u;  // the region reached the heavy tier
constexpr uint32_t kKnownEntryFlags = kEntryHeavy;

// Who a module is. Two modules are the same when the path, the file offset of the
// ELF header and the build-id agree and, if the module has no build-id, the file's
// size and mtime agree too (ModuleIdentityMatches).
struct ModuleId {
  char path[kMaxPath + 1];
  uint32_t path_len;
  uint64_t file_offset;  // of the ELF header in the file (non-zero: inside an APK)
  uint8_t build_id[kMaxBuildId];
  uint32_t build_id_len;
  uint64_t file_size;
  int64_t mtime_ns;
  // Lowest and one-past-highest ELF vaddr of the executable PT_LOADs.
  uint64_t exec_lo;
  uint64_t exec_hi;
};

struct Entry {
  uint32_t offset;     // ELF vaddr of the region's entry pc
  uint32_t first_seq;  // order of first publication (any tier) in the recording
  uint32_t heavy_seq;  // order of the first heavy publication, kNoSeq if never heavy
  uint32_t flags;      // kEntryHeavy
};

struct Manifest {
  uint8_t translator_id[16];
  uint64_t created_ms;
  uint32_t n_modules;
  ModuleId modules[kMaxModules];
  uint32_t module_first[kMaxModules];  // index into entries
  uint32_t module_count[kMaxModules];
  const Entry* entries;  // n_entries, grouped per module (not owned)
  uint32_t n_entries;
};

enum ParseError {
  kParseOk = 0,
  kParseTooShort,
  kParseBadMagic,
  kParseBadVersion,
  kParseBadSizes,
  kParseBadChecksum,
  kParseWrongTranslator,
  kParseBadModule,
  kParseBadEntry,
  kParseNoRoom,
};
const char* ParseErrorText(ParseError e);

size_t SerializedSize(const Manifest& m);
// Writes the file image. False when m breaks a rule Parse would reject (so a
// recording can never write a file the replay refuses) or cap is too small.
bool Serialize(const Manifest& m, uint8_t* out, size_t cap, size_t* written);
// Validates everything (sizes, checksum, translator, every module and entry) before
// filling *out. The entries are copied into entry_buf (entry_cap of them).
ParseError Parse(const uint8_t* data, size_t len, const uint8_t translator_id[16], Manifest* out,
                 Entry* entry_buf, uint32_t entry_cap);

// The rule both directions share: is this module record well formed.
bool ModuleWellFormed(const ModuleId& id);
// And is this run of entries a valid list for that module.
bool EntriesWellFormed(const ModuleId& id, const Entry* e, uint32_t n);

bool ModuleIdentityMatches(const ModuleId& recorded, const ModuleId& now);

uint64_t Fnv1a64(const uint8_t* p, size_t n, uint64_t h = 0xcbf29ce484222325ull);

}  // namespace modavd_pt

#endif  // MODAVD_BRIDGE_PRETRANS_PT_FORMAT_H_
