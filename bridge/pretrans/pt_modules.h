/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Which arm64 ELF modules are mapped in this process, and where their code is:
// /proc/self/maps parsing and ELF header parsing, both pure.
//
// The headers are read from the mapped FILE (the path and file offset maps gives),
// not from memory: the guest linker maps and unmaps temporary header pages while it
// loads, and the file does not change under us. The caller supplies the reads (on the
// device: open + pread, which cannot fault); a file is opened once for all the reads
// one header takes. What a file says is cached per (device, inode, path, file offset)
// in the scan scratch, so a scan only opens files it has not looked at before; one
// that cannot be read is tried again on the next scans, kMaxHeaderTries times in all.
//
// Only listed libraries are looked at (ScanEnv::modules, from modavd.pt.modules): a
// .so file by its file name, before anything is read; a library inside an APK by its
// DT_SONAME.
//
// A module is accepted only when
//   - it is listed,
//   - every executable PT_LOAD it declares is mapped, readable, from the same file
//     at the address AND the file offset the header implies, and
//   - the translator treats that code as executable guest code (`exec`: on the
//     device GuestMapShadow::IsExecutable).
// ndk_translation maps guest code without PROT_EXEC on the host (maps shows it
// r--p), so the host permission says nothing about it; the translator's own bitmap
// does. Together this rejects the linker's temporary header mappings, other
// read-only mappings of the same file and half-loaded modules.
#ifndef MODAVD_BRIDGE_PRETRANS_PT_MODULES_H_
#define MODAVD_BRIDGE_PRETRANS_PT_MODULES_H_

#include <stddef.h>
#include <stdint.h>

#include "pt_format.h"

namespace modavd_pt {

struct MapsLine {
  uint64_t start, end, offset;
  uint64_t dev;    // major << 32 | minor
  uint64_t inode;
  bool r, w, x;
  const char* path;  // points into the parsed text, not NUL-terminated
  size_t path_len;
};

// One line of /proc/<pid>/maps (without the newline). False for malformed lines.
bool ParseMapsLine(const char* line, size_t len, MapsLine* out);

constexpr int kMaxExecSegs = 4;
constexpr uint32_t kMaxSoname = 64;  // longer DT_SONAMEs are not kept (the module is unnamed)
constexpr int kMaxHeaderTries = 3;   // a file that cannot be read is given up after this many

// What an arm64 shared object's headers say, wherever it is mapped.
struct ElfImage {
  uint64_t first_vaddr;  // vaddr of the PT_LOAD at file offset 0 (it holds the ELF header)
  int n_exec;
  struct Seg {
    uint64_t vaddr, offset, filesz, memsz;  // offset: in the file, from the ELF header
  } exec[kMaxExecSegs];
  uint64_t exec_lo, exec_hi;  // ELF vaddrs: lowest and one past the highest exec byte
  uint8_t build_id[kMaxBuildId];
  uint32_t build_id_len;
  char soname[kMaxSoname];  // DT_SONAME, NUL-terminated; only when asked for (want_soname)
  uint32_t soname_len;      // 0: none, not asked for, or unreadable
};

// Is `name` (len bytes, e.g. "libil2cpp.so") an entry of the comma-separated list?
// nullptr lists everything; entries match exactly; an empty name is never listed.
bool ModuleNameListed(const char* list, const char* name, size_t len);
// The part of a path after its last '/'.
const char* PathBase(const char* path, size_t len, size_t* base_len);
// Can a manifest module be listed: a .so file by its file name. A library inside an
// APK (file_offset != 0 or an .apk path) needs its DT_SONAME, which only the scan
// reads: true here, and the scan's table (listed modules only) decides.
bool ModuleIdMayBeListed(const char* list, const ModuleId& id);

enum ElfVerdict {
  kElfArm64 = 0,    // an arm64 ET_DYN we can use
  kElfUnreadable,   // the first 64 bytes could not be read
  kElfNotElf,       // no ELF magic
  kElfNotArm64,     // an ELF, but not ours (x86-64, ET_EXEC, malformed, unreadable headers)
};

// read(ctx, offset, buf, len): len bytes at `offset` bytes past the ELF header;
// false when they are not all there. Never faults.
using ImageReadFn = bool (*)(void* ctx, uint64_t offset, void* buf, size_t len);

// Parses the ELF read through `read`; *out only for kElfArm64. want_soname: also
// read the DT_SONAME (from PT_DYNAMIC; a missing or unreadable one leaves it empty).
ElfVerdict ParseArm64Elf(ImageReadFn read, void* ctx, ElfImage* out, bool want_soname = false);

// What a scan needs from the device.
//   open(path): the mapped file `path` (NUL-terminated, as maps names it); a handle
//     >= 0, or < 0 when it cannot be opened.
//   pread(handle, offset, buf, len): len bytes at file offset `offset`; false when
//     they cannot all be read. Never faults.
//   close(handle).
//   stat(path): size and mtime; false when the file is gone.
//   exec(addr, len): does the translator treat every page of [addr, addr + len) as
//     executable guest code.
using FileOpenFn = int (*)(void* ctx, const char* path);
using FilePreadFn = bool (*)(void* ctx, int handle, uint64_t offset, void* buf, size_t len);
using FileCloseFn = void (*)(void* ctx, int handle);
using StatFn = bool (*)(void* ctx, const char* path, uint64_t* size, int64_t* mtime_ns);
using ExecFn = bool (*)(void* ctx, uint64_t addr, uint64_t len);

struct ScanEnv {
  FileOpenFn open;
  FilePreadFn pread;
  FileCloseFn close;
  void* file_ctx;
  StatFn stat;
  void* stat_ctx;
  ExecFn exec;
  void* exec_ctx;
  const char* modules;  // ModuleNameListed's list; nullptr: every arm64 module
};

struct Module {
  ModuleId id;
  uint64_t load_bias;
  int n_exec;
  uint64_t exec_begin[kMaxExecSegs];  // absolute
  uint64_t exec_end[kMaxExecSegs];
};

constexpr int kMaxTableModules = 512;

struct ModuleTable {
  int n;
  Module m[kMaxTableModules];
  // What the last scan looked at, for the log line. Each candidate (a readable .so
  // mapping at file offset 0, or an APK mapping that does not continue the one
  // before) lands in exactly one of: a module, unlisted, unreadable, not_elf,
  // not_arm64, unmapped_exec, not_guest_exec, stat_failed, duplicates, overflow.
  int candidates, unlisted, unreadable, not_elf, not_arm64, unmapped_exec, not_guest_exec,
      stat_failed, duplicates, overflow;
  int header_reads;  // files opened for a header in this scan (not cached, or a retry)

  // The module whose executable segments contain pc, or nullptr.
  const Module* Find(uint64_t pc) const;
  // The module with this identity, or nullptr.
  const Module* FindIdentity(const ModuleId& id) const;
};

// What a scan keeps between calls: the parsed maps lines and the header cache.
// Large: the caller allocates it zeroed (no constructor runs) and passes the same
// one to every scan; one scanning thread at a time.
struct ScanScratch {
  static constexpr int kMaxLines = 16384;
  static constexpr int kCacheSlots = 1024;  // a power of two
  static constexpr int kCacheFill = kCacheSlots * 3 / 4;
  struct CachedHeader {
    uint64_t dev, inode, offset, path_hash;
    uint32_t verdict;  // ElfVerdict + 1; 0 = empty slot
    uint32_t tries;    // kElfUnreadable: reads tried so far (given up at kMaxHeaderTries)
    ElfImage image;    // for kElfArm64
  };
  MapsLine lines[kMaxLines];
  int n_lines;
  int cache_used;
  CachedHeader cache[kCacheSlots];
};

// Builds the table from the whole maps text. `table` is reset first.
void ScanModules(const char* maps, size_t len, const ScanEnv& env, ScanScratch* scratch,
                 ModuleTable* table);

}  // namespace modavd_pt

#endif  // MODAVD_BRIDGE_PRETRANS_PT_MODULES_H_
