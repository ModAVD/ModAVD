/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
#include "pt_modules.h"

#include <string.h>

#include <algorithm>

namespace modavd_pt {

namespace {

constexpr uint64_t kPage = 0x1000;
constexpr uint32_t kPtLoad = 1, kPtDynamic = 2, kPtNote = 4;
constexpr uint32_t kPfX = 1;
constexpr uint16_t kEmAarch64 = 183;
constexpr uint16_t kEtDyn = 3;
constexpr uint32_t kNtGnuBuildId = 3;
constexpr int kMaxPhdrs = 64;
constexpr uint64_t kDtNull = 0, kDtStrtab = 5, kDtStrsz = 10, kDtSoname = 14;
constexpr size_t kMaxDynamic = 4096;  // bytes of PT_DYNAMIC looked at (256 entries)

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

bool ModuleNameListed(const char* list, const char* name, size_t len) {
  if (list == nullptr) return true;
  if (name == nullptr || len == 0) return false;
  for (const char* p = list; *p != '\0';) {
    const char* comma = strchr(p, ',');
    const size_t n = comma != nullptr ? static_cast<size_t>(comma - p) : strlen(p);
    if (n == len && memcmp(p, name, len) == 0) return true;
    p = comma != nullptr ? comma + 1 : p + n;
  }
  return false;
}

const char* PathBase(const char* path, size_t len, size_t* base_len) {
  size_t at = len;
  while (at > 0 && path[at - 1] != '/') --at;
  *base_len = len - at;
  return path + at;
}

bool ModuleIdMayBeListed(const char* list, const ModuleId& id) {
  if (list == nullptr) return true;
  if (id.file_offset != 0 || !EndsWith(id.path, id.path_len, ".so")) return true;  // inside an APK
  size_t n = 0;
  const char* base = PathBase(id.path, id.path_len, &n);
  return ModuleNameListed(list, base, n);
}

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
  if (dev_major > 0xffffffffull || dev_minor > 0xffffffffull) return false;
  if (!Skip(p, end, ' ')) return false;
  // The inode is decimal.
  int digits = 0;
  while (p < end && *p >= '0' && *p <= '9') {
    if (digits >= 20) return false;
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
  m.dev = (dev_major << 32) | dev_minor;
  m.inode = inode;
  *out = m;
  return true;
}

namespace {

// The DT_SONAME of an image whose program headers are `ph` (phnum of them): the
// dynamic section is read at its file offset, the string table found through the
// PT_LOAD that holds its vaddr. Leaves img->soname empty when anything is missing.
void ReadSoname(ImageReadFn read, void* ctx, const uint8_t* ph, int phnum, ElfImage* img) {
  uint64_t dyn_off = 0, dyn_size = 0;
  for (int i = 0; i < phnum; ++i) {
    const uint8_t* q = ph + i * 56;
    if (U32(q) == kPtDynamic) {
      dyn_off = U64(q + 8);
      dyn_size = U64(q + 32);
      break;
    }
  }
  if (dyn_size < 16) return;
  const size_t want = static_cast<size_t>(dyn_size < kMaxDynamic ? dyn_size : kMaxDynamic) & ~size_t{15};
  uint8_t dyn[kMaxDynamic];
  if (!read(ctx, dyn_off, dyn, want)) return;
  uint64_t strtab = 0, strsz = 0, soname = 0;
  bool have_strtab = false, have_soname = false;
  for (size_t at = 0; at + 16 <= want; at += 16) {
    const uint64_t tag = U64(dyn + at), val = U64(dyn + at + 8);
    if (tag == kDtNull) break;
    if (tag == kDtStrtab) {
      strtab = val;
      have_strtab = true;
    } else if (tag == kDtStrsz) {
      strsz = val;
    } else if (tag == kDtSoname) {
      soname = val;
      have_soname = true;
    }
  }
  if (!have_strtab || !have_soname || soname >= strsz) return;
  // The string table's vaddr, as a file offset.
  uint64_t str_off = 0;
  bool found = false;
  for (int i = 0; i < phnum && !found; ++i) {
    const uint8_t* q = ph + i * 56;
    const uint64_t offset = U64(q + 8), vaddr = U64(q + 16), filesz = U64(q + 32);
    if (U32(q) == kPtLoad && strtab >= vaddr && strtab - vaddr < filesz) {
      str_off = offset + (strtab - vaddr);
      found = true;
    }
  }
  if (!found || str_off > ~uint64_t{0} - soname) return;
  const uint64_t left = strsz - soname;
  const size_t len = static_cast<size_t>(left < kMaxSoname ? left : kMaxSoname);
  char name[kMaxSoname];
  if (!read(ctx, str_off + soname, name, len)) return;
  const void* nul = memchr(name, '\0', len);
  if (nul == nullptr) return;  // longer than we keep, or not a string
  const size_t n = static_cast<size_t>(static_cast<const char*>(nul) - name);
  if (n == 0) return;
  memcpy(img->soname, name, n + 1);
  img->soname_len = static_cast<uint32_t>(n);
}

}  // namespace

ElfVerdict ParseArm64Elf(ImageReadFn read, void* ctx, ElfImage* out, bool want_soname) {
  uint8_t eh[64];
  if (!read(ctx, 0, eh, sizeof(eh))) return kElfUnreadable;
  if (eh[0] != 0x7f || eh[1] != 'E' || eh[2] != 'L' || eh[3] != 'F') return kElfNotElf;
  if (eh[4] != 2 || eh[5] != 1) return kElfNotArm64;  // ELFCLASS64, little-endian
  if (U16(eh + 16) != kEtDyn || U16(eh + 18) != kEmAarch64) return kElfNotArm64;
  const uint64_t phoff = U64(eh + 32);
  const uint16_t phentsize = U16(eh + 54);
  const uint16_t phnum = U16(eh + 56);
  if (phentsize != 56 || phnum == 0 || phnum > kMaxPhdrs || phoff > 0x10000) return kElfNotArm64;
  uint8_t ph[kMaxPhdrs * 56];
  if (!read(ctx, phoff, ph, static_cast<size_t>(phnum) * 56)) return kElfNotArm64;

  ElfImage img = {};
  bool have_first = false;
  uint64_t note_offset = 0, note_size = 0;
  img.exec_lo = ~uint64_t{0};
  for (int i = 0; i < phnum; ++i) {
    const uint8_t* q = ph + i * 56;
    const uint32_t type = U32(q), flags = U32(q + 4);
    const uint64_t offset = U64(q + 8), vaddr = U64(q + 16), filesz = U64(q + 32),
                   memsz = U64(q + 40);
    if (type == kPtLoad) {
      if (offset == 0 && !have_first) {
        have_first = true;
        img.first_vaddr = vaddr;
      }
      if ((flags & kPfX) != 0) {
        if (img.n_exec >= kMaxExecSegs || memsz == 0 || filesz > memsz) return kElfNotArm64;
        // A segment is mapped page by page: its address and file offset must agree
        // within the page, or no mapping of the file can hold it.
        if (((vaddr ^ offset) & (kPage - 1)) != 0) return kElfNotArm64;
        img.exec[img.n_exec++] = {vaddr, offset, filesz, memsz};
        if (vaddr < img.exec_lo) img.exec_lo = vaddr;
        if (vaddr + memsz > img.exec_hi) img.exec_hi = vaddr + memsz;
      }
    } else if (type == kPtNote && note_size == 0) {
      note_offset = offset;
      note_size = filesz;
    }
  }
  // The header must sit at file offset 0 of a page-aligned PT_LOAD.
  if (!have_first || img.n_exec == 0 || (img.first_vaddr & (kPage - 1)) != 0) return kElfNotArm64;
  if (img.exec_hi > 0xffffffffull) return kElfNotArm64;  // entries store 32-bit offsets

  if (note_size >= 16 && note_size <= 4096) {
    uint8_t notes[4096];
    if (read(ctx, note_offset, notes, note_size)) {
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
          memcpy(img.build_id, notes + desc_at, descsz);
          img.build_id_len = descsz;
          break;
        }
        at = next;
      }
    }
  }
  if (want_soname) ReadSoname(read, ctx, ph, phnum, &img);
  *out = img;
  return kElfArm64;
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

// The ELF image of an open file: reads relative to the file offset of its header.
struct FileImage {
  const ScanEnv* env;
  int handle;
  uint64_t base;
};

bool ReadFileImage(void* ctx, uint64_t offset, void* buf, size_t len) {
  const auto* f = static_cast<const FileImage*>(ctx);
  if (offset > ~uint64_t{0} - f->base) return false;
  return f->env->pread(f->env->file_ctx, f->handle, f->base + offset, buf, len);
}

uint32_t CacheSlot(uint64_t dev, uint64_t inode, uint64_t offset, uint64_t path_hash) {
  uint64_t h = path_hash;
  h = (h ^ dev) * 0x9e3779b97f4a7c15ull;
  h = (h ^ inode) * 0x9e3779b97f4a7c15ull;
  h = (h ^ offset) * 0x9e3779b97f4a7c15ull;
  return static_cast<uint32_t>(h >> 40) & (ScanScratch::kCacheSlots - 1);
}

// What the file behind this candidate line says, from the cache or read now (one
// open for all of it). A file that cannot be read is tried again on later scans,
// kMaxHeaderTries times in all, then taken as unreadable for good.
ElfVerdict Header(ScanScratch* s, const ScanEnv& env, const MapsLine& l, const char* path,
                  bool want_soname, ModuleTable* table, ElfImage* out) {
  const uint64_t path_hash = Fnv1a64(reinterpret_cast<const uint8_t*>(path), l.path_len);
  const bool cacheable = l.inode != 0;
  ScanScratch::CachedHeader* slot = nullptr;  // where the answer goes (or already is)
  if (cacheable) {
    uint32_t at = CacheSlot(l.dev, l.inode, l.offset, path_hash);
    for (int probe = 0; probe < ScanScratch::kCacheSlots; ++probe) {
      ScanScratch::CachedHeader& c = s->cache[at];
      if (c.verdict == 0) {
        if (s->cache_used < ScanScratch::kCacheFill) slot = &c;
        break;
      }
      if (c.dev == l.dev && c.inode == l.inode && c.offset == l.offset && c.path_hash == path_hash) {
        const ElfVerdict v = static_cast<ElfVerdict>(c.verdict - 1);
        if (v != kElfUnreadable || c.tries >= static_cast<uint32_t>(kMaxHeaderTries)) {
          if (v == kElfArm64) *out = c.image;
          return v;
        }
        slot = &c;  // unreadable so far: try again
        break;
      }
      at = (at + 1) & (ScanScratch::kCacheSlots - 1);
    }
  }
  ++table->header_reads;
  ElfImage image;
  ElfVerdict v = kElfUnreadable;
  const int handle = env.open(env.file_ctx, path);
  if (handle >= 0) {
    FileImage file = {&env, handle, l.offset};
    v = ParseArm64Elf(&ReadFileImage, &file, &image, want_soname);
    env.close(env.file_ctx, handle);
  }
  if (slot != nullptr) {
    if (slot->verdict == 0) {
      ++s->cache_used;
      slot->dev = l.dev;
      slot->inode = l.inode;
      slot->offset = l.offset;
      slot->path_hash = path_hash;
      slot->tries = 0;
    }
    if (v == kElfUnreadable) ++slot->tries;
    if (v == kElfArm64) slot->image = image;
    slot->verdict = static_cast<uint32_t>(v) + 1;
  }
  if (v == kElfArm64) *out = image;
  return v;
}

// Is [begin, end) mapped, readable, from this file, with `file_offset` at `begin`
// and the file offsets running on with the addresses?
bool Covered(const ScanScratch& s, const char* path, size_t path_len, uint64_t begin, uint64_t end,
             uint64_t file_offset) {
  // The first line that ends past `begin` (the lines are sorted by address).
  int lo = 0, hi = s.n_lines;
  while (lo < hi) {
    const int mid = lo + (hi - lo) / 2;
    if (s.lines[mid].end <= begin) lo = mid + 1;
    else hi = mid;
  }
  uint64_t at = begin;
  for (int i = lo; i < s.n_lines && at < end; ++i) {
    const MapsLine& l = s.lines[i];
    if (l.start > at) return false;  // a hole
    if (!l.r || l.path_len != path_len || memcmp(l.path, path, path_len) != 0) return false;
    if (l.offset + (at - l.start) != file_offset + (at - begin)) return false;
    at = l.end;
  }
  return at >= end;
}

}  // namespace

void ScanModules(const char* maps, size_t len, const ScanEnv& env, ScanScratch* s,
                 ModuleTable* table) {
  s->n_lines = 0;
  table->n = 0;
  table->candidates = table->unlisted = table->unreadable = table->not_elf = table->not_arm64 = 0;
  table->unmapped_exec = table->not_guest_exec = table->stat_failed = 0;
  table->duplicates = table->overflow = table->header_reads = 0;
  bool sorted = true;
  uint64_t prev_end = 0;
  for (size_t at = 0; at < len;) {
    const char* nl = static_cast<const char*>(memchr(maps + at, '\n', len - at));
    const size_t line_len = nl != nullptr ? static_cast<size_t>(nl - (maps + at)) : len - at;
    MapsLine l;
    if (s->n_lines < ScanScratch::kMaxLines && ParseMapsLine(maps + at, line_len, &l)) {
      if (l.start < prev_end) sorted = false;
      prev_end = l.end;
      s->lines[s->n_lines++] = l;
    }
    at += line_len + 1;
  }
  // The kernel lists maps in address order; anything else is put in order.
  if (!sorted) {
    std::sort(s->lines, s->lines + s->n_lines,
              [](const MapsLine& a, const MapsLine& b) { return a.start < b.start; });
  }
  for (int i = 0; i < s->n_lines; ++i) {
    const MapsLine& l = s->lines[i];
    if (!l.r || l.path_len == 0 || l.path[0] != '/' || l.path_len > kMaxPath) continue;
    // Shared objects, and the libraries an APK carries uncompressed.
    if (!EndsWith(l.path, l.path_len, ".so") && !EndsWith(l.path, l.path_len, ".apk")) continue;
    // A .so file's ELF header is at file offset 0; inside an APK it can be at any
    // page, but not where the line before is this file continuing seamlessly.
    const bool apk = EndsWith(l.path, l.path_len, ".apk");
    if (!apk && l.offset != 0) continue;
    if (apk && i > 0) {
      const MapsLine& prev = s->lines[i - 1];
      if (prev.end == l.start && prev.path_len == l.path_len &&
          memcmp(prev.path, l.path, l.path_len) == 0 &&
          prev.offset + (prev.end - prev.start) == l.offset) {
        continue;
      }
    }
    if (Contains(l.path, l.path_len, " (deleted)")) continue;
    ++table->candidates;
    // A .so file that is not listed is not even opened.
    if (!apk) {
      size_t base_len = 0;
      const char* base = PathBase(l.path, l.path_len, &base_len);
      if (!ModuleNameListed(env.modules, base, base_len)) {
        ++table->unlisted;
        continue;
      }
    }
    char path[kMaxPath + 1];
    memcpy(path, l.path, l.path_len);
    path[l.path_len] = '\0';
    ElfImage img = {};
    switch (Header(s, env, l, path, apk, table, &img)) {
      case kElfArm64:
        // A library inside an APK goes by its DT_SONAME.
        if (apk && !ModuleNameListed(env.modules, img.soname, img.soname_len)) {
          ++table->unlisted;
          continue;
        }
        break;
      case kElfUnreadable:
        ++table->unreadable;
        continue;
      case kElfNotElf:
        ++table->not_elf;
        continue;
      case kElfNotArm64:
        ++table->not_arm64;
        continue;
    }
    // This line holds the ELF header: the PT_LOAD at file offset 0 starts here.
    if ((l.start & (kPage - 1)) != 0 || l.start < img.first_vaddr) {
      ++table->unmapped_exec;
      continue;
    }
    const uint64_t bias = l.start - img.first_vaddr;
    Module mod = {};
    bool covered = true;
    for (int k = 0; k < img.n_exec; ++k) {
      const ElfImage::Seg& seg = img.exec[k];
      const uint64_t begin = bias + seg.vaddr;
      const uint64_t page = begin & ~(kPage - 1);
      mod.exec_begin[k] = begin;
      mod.exec_end[k] = begin + seg.memsz;
      // From the page the segment starts in to the end of its file contents, at the
      // file offsets the header gives (ELF header at l.offset in the file).
      if (!Covered(*s, l.path, l.path_len, page, begin + seg.filesz, l.offset + seg.offset - (begin - page))) {
        covered = false;
      }
    }
    if (!covered) {
      ++table->unmapped_exec;
      continue;
    }
    bool guest_exec = true;
    for (int k = 0; k < img.n_exec; ++k) {
      if (img.exec[k].filesz != 0 && !env.exec(env.exec_ctx, bias + img.exec[k].vaddr, img.exec[k].filesz)) {
        guest_exec = false;
      }
    }
    if (!guest_exec) {
      ++table->not_guest_exec;
      continue;
    }
    mod.n_exec = img.n_exec;
    mod.load_bias = bias;
    memcpy(mod.id.path, path, l.path_len + 1);
    mod.id.path_len = static_cast<uint32_t>(l.path_len);
    mod.id.file_offset = l.offset;
    memcpy(mod.id.build_id, img.build_id, img.build_id_len);
    mod.id.build_id_len = img.build_id_len;
    mod.id.exec_lo = img.exec_lo;
    mod.id.exec_hi = img.exec_hi;
    if (!env.stat(env.stat_ctx, mod.id.path, &mod.id.file_size, &mod.id.mtime_ns)) {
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
