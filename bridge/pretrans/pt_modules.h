/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Which arm64 ELF modules are mapped in this process, and where their code is:
// /proc/self/maps parsing and ELF header parsing, both pure. The guest runs in the
// same address space as the translator, so a guest module's headers are read
// straight from memory; the caller supplies a `read` that cannot fault (on the
// device: process_vm_readv on our own pid) because the guest linker maps and
// unmaps temporary header pages while it loads.
//
// A module is accepted only when every executable PT_LOAD it declares is actually
// mapped executable from the same file at the address the header implies. That
// rejects the linker's temporary header mappings and half-loaded modules.
#ifndef MODAVD_BRIDGE_PRETRANS_PT_MODULES_H_
#define MODAVD_BRIDGE_PRETRANS_PT_MODULES_H_

#include <stddef.h>
#include <stdint.h>

#include "pt_format.h"

namespace modavd_pt {

struct MapsLine {
  uint64_t start, end, offset;
  bool r, w, x;
  const char* path;  // points into the parsed text, not NUL-terminated
  size_t path_len;
};

// One line of /proc/<pid>/maps (without the newline). False for malformed lines.
bool ParseMapsLine(const char* line, size_t len, MapsLine* out);

constexpr int kMaxExecSegs = 4;

struct ElfInfo {
  uint64_t load_bias;   // runtime address = load_bias + ELF vaddr
  int n_exec;
  struct Seg {
    uint64_t vaddr, filesz, memsz;
  } exec[kMaxExecSegs];
  uint64_t exec_lo, exec_hi;  // ELF vaddrs: lowest and one past the highest exec byte
  uint8_t build_id[kMaxBuildId];
  uint32_t build_id_len;
};

// read(addr, buf, len): true and the bytes, or false (never faults).
using ReadFn = bool (*)(void* ctx, uint64_t addr, void* buf, size_t len);

// Parses the arm64 ET_DYN ELF whose header is mapped at header_addr. False for
// anything else (host x86-64 libraries included), or when a read fails.
bool ReadArm64Elf(ReadFn read, void* ctx, uint64_t header_addr, ElfInfo* out);

struct Module {
  ModuleId id;
  uint64_t load_bias;
  int n_exec;
  uint64_t exec_begin[kMaxExecSegs];  // absolute
  uint64_t exec_end[kMaxExecSegs];
};

// stat(path) -> size and mtime; false when the file is gone.
using StatFn = bool (*)(void* ctx, const char* path, uint64_t* size, int64_t* mtime_ns);

constexpr int kMaxTableModules = 512;

struct ModuleTable {
  int n;
  Module m[kMaxTableModules];
  // Counters of what was looked at, for the log line.
  int candidates, not_elf, not_arm64, unmapped_exec, stat_failed, duplicates, overflow;

  // The module whose executable segments contain pc, or nullptr.
  const Module* Find(uint64_t pc) const;
  // The module with this identity, or nullptr.
  const Module* FindIdentity(const ModuleId& id) const;
};

// Builds the table from the whole maps text. `table` is reset first.
void ScanModules(const char* maps, size_t len, ReadFn read, void* read_ctx, StatFn stat,
                 void* stat_ctx, ModuleTable* table);

}  // namespace modavd_pt

#endif  // MODAVD_BRIDGE_PRETRANS_PT_MODULES_H_
