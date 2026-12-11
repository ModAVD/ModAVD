/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
#include "pt_modules.h"

#include <string.h>

namespace modavd_pt {

namespace {

constexpr uint64_t kPage = 0x1000;
constexpr uint32_t kPtLoad = 1, kPtNote = 4;
constexpr uint32_t kPfX = 1;
constexpr uint16_t kEmAarch64 = 183;
constexpr uint16_t kEtDyn = 3;
constexpr uint32_t kNtGnuBuildId = 3;
constexpr int kMaxPhdrs = 64;

bool Hex(const char*& p, const char* end, uint64_t* v) {
  uint64_t r = 0;
  int digits = 0;
  while (p < end) {
    const char c = *p;
    int d;
    if (c >= '0' && c <= '9') d = c - '0';
    else if (c >= 'a' && c <= 'f') d = c - 'a' + 10;
    else if (c >= 'A' && c <= 'F') d = c - 'A' + 10;
    else break;
    if (digits >= 16) return false;
    r = (r << 4) | static_cast<uint64_t>(d);
    ++digits;
    ++p;
  }
  *v = r;
  return digits > 0;
}

bool Skip(const char*& p, const char* end, char c) {
  if (p >= end || *p != c) return false;
  ++p;
  return true;
}

void Spaces(const char*& p, const char* end) {
  while (p < end && *p == ' ') ++p;
}

template <class T>
bool ReadT(ReadFn read, void* ctx, uint64_t addr, T* out) {
  return read(ctx, addr, out, sizeof(T));
}

uint16_t U16(const uint8_t* p) { uint16_t v; memcpy(&v, p, 2); return v; }
uint32_t U32(const uint8_t* p) { uint32_t v; memcpy(&v, p, 4); return v; }
uint64_t U64(const uint8_t* p) { uint64_t v; memcpy(&v, p, 8); return v; }

bool EndsWith(const char* s, size_t n, const char* suffix) {
  const size_t k = strlen(suffix);
  return n >= k && memcmp(s + n - k, suffix, k) == 0;
}

bool Contains(const char* s, size_t n, const char* needle) {
  const size_t k = strlen(needle);
  for (size_t i = 0; i + k <= n; ++i) {
    if (memcmp(s + i, needle, k) == 0) return true;
  }
  return false;
}

}  // namespace

bool ParseMapsLine(const char* line, size_t len, MapsLine* out) {
  const char* p = line;
  const char* end = line + len;
  MapsLine m = {};
  uint64_t dev_major = 0, dev_minor = 0, inode = 0;
  if (!Hex(p, end, &m.start) || !Skip(p, end, '-') || !Hex(p, end, &m.end)) return false;
  if (m.end <= m.start || !Skip(p, end, ' ')) return false;
  if (end - p < 5) return false;
  if ((p[0] != 'r' && p[0] != '-') || (p[1] != 'w' && p[1] != '-') ||
      (p[2] != 'x' && p[2] != '-') || (p[3] != 'p' && p[3] != 's')) {
    return false;
  }
  m.r = p[0] == 'r';
  m.w = p[1] == 'w';
  m.x = p[2] == 'x';
  p += 4;
  if (!Skip(p, end, ' ') || !Hex(p, end, &m.offset) || !Skip(p, end, ' ')) return false;
  if (!Hex(p, end, &dev_major) || !Skip(p, end, ':') || !Hex(p, end, &dev_minor)) return false;
  if (!Skip(p, end, ' ')) return false;
  // The inode is decimal.
  int digits = 0;
  while (p < end && *p >= '0' && *p <= '9') {
    inode = inode * 10 + static_cast<uint64_t>(*p - '0');
    ++p;
    ++digits;
  }
  if (digits == 0) return false;
  Spaces(p, end);
  m.path = p;
  m.path_len = static_cast<size_t>(end - p);
  while (m.path_len > 0 && (m.path[m.path_len - 1] == '\r' || m.path[m.path_len - 1] == ' ')) {
    --m.path_len;
  }
  (void)inode;
  *out = m;
  return true;
}

bool ReadArm64Elf(ReadFn read, void* ctx, uint64_t header_addr, ElfInfo* out) {
  uint8_t eh[64];
  if (!read(ctx, header_addr, eh, sizeof(eh))) return false;
  if (eh[0] != 0x7f || eh[1] != 'E' || eh[2] != 'L' || eh[3] != 'F') return false;
  if (eh[4] != 2 || eh[5] != 1) return false;  // ELFCLASS64, little-endian
  if (U16(eh + 16) != kEtDyn || U16(eh + 18) != kEmAarch64) return false;
  const uint64_t phoff = U64(eh + 32);
  const uint16_t phentsize = U16(eh + 54);
  const uint16_t phnum = U16(eh + 56);
  if (phentsize != 56 || phnum == 0 || phnum > kMaxPhdrs || phoff > 0x10000) return false;
  uint8_t ph[kMaxPhdrs * 56];
  if (!read(ctx, header_addr + phoff, ph, static_cast<size_t>(phnum) * 56)) return false;

  ElfInfo info = {};
  bool have_first = false;
  uint64_t first_vaddr = 0;
  uint64_t note_vaddr = 0, note_size = 0;
  info.exec_lo = ~uint64_t{0};
  for (int i = 0; i < phnum; ++i) {
    const uint8_t* q = ph + i * 56;
    const uint32_t type = U32(q), flags = U32(q + 4);
    const uint64_t offset = U64(q + 8), vaddr = U64(q + 16), filesz = U64(q + 32),
                   memsz = U64(q + 40);
    if (type == kPtLoad) {
      if (offset == 0 && !have_first) {
        have_first = true;
        first_vaddr = vaddr;
      }
      if ((flags & kPfX) != 0) {
        if (info.n_exec >= kMaxExecSegs || memsz == 0 || filesz > memsz) return false;
        info.exec[info.n_exec++] = {vaddr, filesz, memsz};
        if (vaddr < info.exec_lo) info.exec_lo = vaddr;
        if (vaddr + memsz > info.exec_hi) info.exec_hi = vaddr + memsz;
      }
    } else if (type == kPtNote && note_size == 0) {
      note_vaddr = vaddr;
      note_size = filesz;
    }
  }
  // The header must sit at file offset 0 of a PT_LOAD, page-aligned in memory.
  if (!have_first || info.n_exec == 0 || (first_vaddr & (kPage - 1)) != 0) return false;
  if ((header_addr & (kPage - 1)) != 0 || header_addr < first_vaddr) return false;
  info.load_bias = header_addr - first_vaddr;
  if (info.exec_hi > 0xffffffffull) return false;  // entries store 32-bit offsets

  if (note_size >= 16 && note_size <= 4096) {
    uint8_t notes[4096];
    if (read(ctx, info.load_bias + note_vaddr, notes, note_size)) {
      size_t at = 0;
      while (at + 12 <= note_size) {
        const uint32_t namesz = U32(notes + at), descsz = U32(notes + at + 4),
                       type = U32(notes + at + 8);
        const size_t name_at = at + 12;
        const size_t desc_at = name_at + ((namesz + 3u) & ~3u);
        const size_t next = desc_at + ((descsz + 3u) & ~3u);
        if (namesz > 4096 || descsz > 4096 || next > note_size) break;
        if (type == kNtGnuBuildId && namesz == 4 && memcmp(notes + name_at, "GNU", 4) == 0 &&
            descsz > 0 && descsz <= kMaxBuildId) {
          memcpy(info.build_id, notes + desc_at, descsz);
          info.build_id_len = descsz;
          break;
        }
        at = next;
      }
    }
  }
  *out = info;
  return true;
}

const Module* ModuleTable::Find(uint64_t pc) const {
  for (int i = 0; i < n; ++i) {
    const Module& mod = m[i];
    for (int k = 0; k < mod.n_exec; ++k) {
      if (pc >= mod.exec_begin[k] && pc < mod.exec_end[k]) return &mod;
    }
  }
  return nullptr;
}

const Module* ModuleTable::FindIdentity(const ModuleId& id) const {
  for (int i = 0; i < n; ++i) {
    if (ModuleIdentityMatches(id, m[i].id)) return &m[i];
  }
  return nullptr;
}

namespace {

struct Lines {
  static constexpr int kMax = 16384;
  MapsLine l[kMax];
  int n;
};

// Is [begin, end) covered by executable mappings of this path?
bool CoveredExec(const Lines& lines, const char* path, size_t path_len, uint64_t begin,
                 uint64_t end) {
  uint64_t at = begin;
  // maps is sorted by address; walk forward from the line containing `at`.
  for (int i = 0; i < lines.n && at < end; ++i) {
    const MapsLine& l = lines.l[i];
    if (l.end <= at || l.start > at) continue;
    if (!l.x || !l.r || l.path_len != path_len || memcmp(l.path, path, path_len) != 0) {
      return false;
    }
    at = l.end;
  }
  return at >= end;
}

}  // namespace

void ScanModules(const char* maps, size_t len, ReadFn read, void* read_ctx, StatFn stat,
                 void* stat_ctx, ModuleTable* table) {
  // Big: kept off the (small) thread stack. One caller at a time.
  static Lines lines;
  lines.n = 0;
  table->n = 0;
  table->candidates = table->not_elf = table->not_arm64 = table->unmapped_exec = 0;
  table->stat_failed = table->duplicates = table->overflow = 0;
  for (size_t at = 0; at < len;) {
    const char* nl = static_cast<const char*>(memchr(maps + at, '\n', len - at));
    const size_t line_len = nl != nullptr ? static_cast<size_t>(nl - (maps + at)) : len - at;
    MapsLine l;
    if (lines.n < Lines::kMax && ParseMapsLine(maps + at, line_len, &l)) lines.l[lines.n++] = l;
    at += line_len + 1;
  }
  for (int i = 0; i < lines.n; ++i) {
    const MapsLine& l = lines.l[i];
    if (!l.r || l.path_len == 0 || l.path[0] != '/' || l.path_len > kMaxPath) continue;
    // Shared objects, and the libraries an APK carries uncompressed.
    if (!EndsWith(l.path, l.path_len, ".so") && !EndsWith(l.path, l.path_len, ".apk")) continue;
    // A .so file's ELF header is at file offset 0; inside an APK it can be at any
    // page, but not where the line before is this file continuing seamlessly.
    const bool apk = EndsWith(l.path, l.path_len, ".apk");
    if (!apk && l.offset != 0) continue;
    if (apk && i > 0) {
      const MapsLine& prev = lines.l[i - 1];
      if (prev.end == l.start && prev.path_len == l.path_len &&
          memcmp(prev.path, l.path, l.path_len) == 0 &&
          prev.offset + (prev.end - prev.start) == l.offset) {
        continue;
      }
    }
    if (Contains(l.path, l.path_len, " (deleted)")) continue;
    uint8_t magic[4];
    ++table->candidates;
    if (!read(read_ctx, l.start, magic, 4) || magic[0] != 0x7f || magic[1] != 'E' ||
        magic[2] != 'L' || magic[3] != 'F') {
      ++table->not_elf;
      continue;
    }
    ElfInfo info;
    if (!ReadArm64Elf(read, read_ctx, l.start, &info)) {
      ++table->not_arm64;
      continue;
    }
    Module mod = {};
    bool ok = true;
    for (int k = 0; k < info.n_exec; ++k) {
      const uint64_t begin = info.load_bias + info.exec[k].vaddr;
      const uint64_t file_end = begin + info.exec[k].filesz;
      mod.exec_begin[k] = begin;
      mod.exec_end[k] = info.load_bias + info.exec[k].vaddr + info.exec[k].memsz;
      if (!CoveredExec(lines, l.path, l.path_len, begin & ~(kPage - 1), file_end)) ok = false;
    }
    if (!ok) {
      ++table->unmapped_exec;
      continue;
    }
    mod.n_exec = info.n_exec;
    mod.load_bias = info.load_bias;
    memcpy(mod.id.path, l.path, l.path_len);
    mod.id.path[l.path_len] = '\0';
    mod.id.path_len = static_cast<uint32_t>(l.path_len);
    mod.id.file_offset = l.offset;
    memcpy(mod.id.build_id, info.build_id, info.build_id_len);
    mod.id.build_id_len = info.build_id_len;
    mod.id.exec_lo = info.exec_lo;
    mod.id.exec_hi = info.exec_hi;
    if (!stat(stat_ctx, mod.id.path, &mod.id.file_size, &mod.id.mtime_ns)) {
      ++table->stat_failed;
      continue;
    }
    bool dup = false;
    for (int k = 0; k < table->n; ++k) {
      if (ModuleIdentityMatches(table->m[k].id, mod.id)) dup = true;
    }
    if (dup) {
      ++table->duplicates;
      continue;
    }
    if (table->n >= kMaxTableModules) {
      ++table->overflow;
      continue;
    }
    table->m[table->n++] = mod;
  }
}

}  // namespace modavd_pt
