/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// /proc/self/maps lines, arm64 ELF headers read from (fake) files, and the module
// table: which mappings count as a loaded module and which do not. The maps text is
// shaped the way the device shows it: guest code is mapped r--p on the host (the
// translator keeps PROT_EXEC to itself), and only the translator's exec bitmap (a
// fake here) says it is code.
#include <stdlib.h>
#include <string.h>

#include <map>
#include <memory>
#include <string>
#include <vector>

#include "pt_test.h"
#include "pt_modules.h"

using namespace modavd_pt;

namespace {

// Files by path: regions of bytes at file offsets.
struct FakeFiles {
  std::map<std::string, std::map<uint64_t, std::vector<uint8_t>>> files;
  std::map<std::string, std::pair<uint64_t, int64_t>> stats;
  int reads = 0;
  void Put(const std::string& path, uint64_t offset, const std::vector<uint8_t>& bytes) {
    files[path][offset] = bytes;
  }
  static bool Read(void* ctx, const char* path, uint64_t offset, void* buf, size_t len) {
    auto* f = static_cast<FakeFiles*>(ctx);
    ++f->reads;
    auto it = f->files.find(path);
    if (it == f->files.end()) return false;
    for (auto& r : it->second) {
      if (offset >= r.first && offset + len <= r.first + r.second.size()) {
        memcpy(buf, r.second.data() + (offset - r.first), len);
        return true;
      }
    }
    return false;
  }
  static bool Stat(void* ctx, const char* path, uint64_t* size, int64_t* mtime) {
    auto* f = static_cast<FakeFiles*>(ctx);
    auto it = f->stats.find(path);
    if (it == f->stats.end()) return false;
    *size = it->second.first;
    *mtime = it->second.second;
    return true;
  }
};

// The translator's exec bitmap: page granular, every page of the range must be set.
struct FakeShadow {
  std::vector<std::pair<uint64_t, uint64_t>> exec;  // [lo, hi)
  int calls = 0;
  void Set(uint64_t lo, uint64_t hi) { exec.push_back({lo, hi}); }
  bool PageExec(uint64_t page) const {
    for (auto& r : exec) {
      if (page >= (r.first & ~0xfffull) && page < r.second) return true;
    }
    return false;
  }
  static bool Exec(void* ctx, uint64_t addr, uint64_t len) {
    auto* s = static_cast<FakeShadow*>(ctx);
    ++s->calls;
    const uint64_t end = (addr + len + 0xfff) & ~0xfffull;
    for (uint64_t p = addr & ~0xfffull; p < end; p += 0x1000) {
      if (!s->PageExec(p)) return false;
    }
    return true;
  }
};

struct ScratchDeleter {
  void operator()(ScanScratch* s) const { free(s); }
};

struct Device {
  FakeFiles files;
  FakeShadow shadow;
  // Zeroed, no constructor: how the runtime gets it (mmap).
  std::unique_ptr<ScanScratch, ScratchDeleter> scratch{
      static_cast<ScanScratch*>(calloc(1, sizeof(ScanScratch)))};
  std::unique_ptr<ModuleTable> Scan(const std::string& maps) {
    std::unique_ptr<ModuleTable> t(new ModuleTable());
    const ScanEnv env = {&FakeFiles::Read, &files, &FakeFiles::Stat, &files, &FakeShadow::Exec, &shadow};
    ScanModules(maps.data(), maps.size(), env, scratch.get(), t.get());
    return t;
  }
};

void W16(std::vector<uint8_t>& b, size_t at, uint16_t v) { memcpy(&b[at], &v, 2); }
void W32(std::vector<uint8_t>& b, size_t at, uint32_t v) { memcpy(&b[at], &v, 4); }
void W64(std::vector<uint8_t>& b, size_t at, uint64_t v) { memcpy(&b[at], &v, 8); }

struct Phdr {
  uint32_t type, flags;
  uint64_t offset, vaddr, filesz, memsz;
};

// The first 0x2000 bytes of a shared object: ELF header, program headers, a GNU
// build-id note at file offset 0x200.
std::vector<uint8_t> HeaderPage(uint16_t machine, uint16_t type, const std::vector<Phdr>& ph,
                                int build_id_len = 20, uint16_t phentsize = 56) {
  std::vector<uint8_t> b(0x2000, 0);
  b[0] = 0x7f; b[1] = 'E'; b[2] = 'L'; b[3] = 'F'; b[4] = 2; b[5] = 1; b[6] = 1;
  W16(b, 16, type);
  W16(b, 18, machine);
  W64(b, 32, 64);  // e_phoff
  W16(b, 54, phentsize);
  W16(b, 56, static_cast<uint16_t>(ph.size()));
  for (size_t i = 0; i < ph.size(); ++i) {
    const size_t at = 64 + i * 56;
    W32(b, at, ph[i].type);
    W32(b, at + 4, ph[i].flags);
    W64(b, at + 8, ph[i].offset);
    W64(b, at + 16, ph[i].vaddr);
    W64(b, at + 32, ph[i].filesz);
    W64(b, at + 40, ph[i].memsz);
  }
  if (build_id_len > 0) {
    W32(b, 0x200, 4);
    W32(b, 0x204, static_cast<uint32_t>(build_id_len));
    W32(b, 0x208, 3);
    memcpy(&b[0x20c], "GNU", 4);
    for (int i = 0; i < build_id_len; ++i) b[0x210 + i] = static_cast<uint8_t>(0x30 + i);
  }
  return b;
}

uint64_t NoteSize(int build_id_len) { return build_id_len > 0 ? 12 + 4 + static_cast<uint64_t>(build_id_len) : 0; }

// Spread out: text at vaddr 0x12000 from file offset 0x2000.
std::vector<Phdr> SoPhdrs(int build_id_len = 20) {
  return {
      {1, 4, 0, 0, 0x2000, 0x2000},              // R: headers
      {1, 5, 0x2000, 0x12000, 0x5000, 0x5000},   // R+X: text
      {1, 6, 0x7000, 0x27000, 0x1000, 0x3000},   // RW
      {4, 4, 0x200, 0x200, NoteSize(build_id_len), 0},
  };
}

// Packed: vaddr = file offset, so headers and text are one run of the file (what
// libil2cpp looks like on the device: one r--p line from the ELF header through the text).
std::vector<Phdr> PackedPhdrs() {
  return {
      {1, 4, 0, 0, 0x2000, 0x2000},
      {1, 5, 0x2000, 0x2000, 0x5000, 0x5000},
      {1, 6, 0x7000, 0x8000, 0x1000, 0x3000},
      {4, 4, 0x200, 0x200, NoteSize(20), 0},
  };
}

std::string Line(uint64_t a, uint64_t b, const char* perms, uint64_t off, const char* path,
                 uint64_t inode = 4242) {
  char buf[512];
  snprintf(buf, sizeof(buf), "%llx-%llx %s %08llx fd:05 %llu   %s\n", (unsigned long long)a,
           (unsigned long long)b, perms, (unsigned long long)off, (unsigned long long)inode, path);
  return buf;
}

// A spread-out library in a file at file offset F (0 for a .so, the entry's offset in an APK).
void PutSoFile(Device* d, const char* path, uint64_t F = 0, uint16_t machine = 183,
               int build_id_len = 20) {
  d->files.Put(path, F, HeaderPage(machine, 3, SoPhdrs(build_id_len), build_id_len));
  d->files.Put(path, F + 0x2000, std::vector<uint8_t>(0x5000, 0xd5));
}

// It loaded at bias B the way the guest linker maps it, as the host's maps shows it
// (text r--p unless told otherwise), and the translator knows its text is code.
std::string LoadSo(Device* d, uint64_t B, const char* path, uint64_t F = 0, const char* text = "r--p",
                   bool exec = true, uint64_t inode = 4242) {
  if (exec) d->shadow.Set(B + 0x12000, B + 0x17000);
  return Line(B, B + 0x2000, "r--p", F, path, inode) +
         Line(B + 0x12000, B + 0x17000, text, F + 0x2000, path, inode) +
         Line(B + 0x27000, B + 0x28000, "rw-p", F + 0x7000, path, inode) +
         Line(B + 0x28000, B + 0x2a000, "rw-p", 0, "[anon:.bss]", 0);
}

void PutPackedFile(Device* d, const char* path) {
  std::vector<uint8_t> f = HeaderPage(183, 3, PackedPhdrs(), 20);
  f.resize(0x8000, 0xd5);
  d->files.Put(path, 0, f);
}

// Reads an image from a byte vector (ParseArm64Elf on its own).
struct Bytes {
  std::vector<uint8_t> b;
  static bool Read(void* ctx, uint64_t off, void* buf, size_t len) {
    auto* x = static_cast<Bytes*>(ctx);
    if (off > x->b.size() || len > x->b.size() - off) return false;
    memcpy(buf, x->b.data() + off, len);
    return true;
  }
};

ElfVerdict Parse(const std::vector<uint8_t>& b, ElfImage* e) {
  Bytes x{b};
  return ParseArm64Elf(&Bytes::Read, &x, e);
}

}  // namespace

PT_TEST(maps_lines) {
  MapsLine l;
  const char* a = "7f12340000-7f12345000 r-xp 0001c000 fd:05 123456   /system/lib64/arm64/libc.so";
  CHECK(ParseMapsLine(a, strlen(a), &l));
  CHECK_EQ(l.start, 0x7f12340000ull);
  CHECK_EQ(l.end, 0x7f12345000ull);
  CHECK_EQ(l.offset, 0x1c000u);
  CHECK_EQ(l.dev, (0xfdull << 32) | 5);
  CHECK_EQ(l.inode, 123456u);
  CHECK(l.r && !l.w && l.x);
  CHECK(std::string(l.path, l.path_len) == "/system/lib64/arm64/libc.so");
  // A line from the device: guest code, r--p on the host.
  const char* dev =
      "7066df00c000-7066eb6d3000 r--p 00000000 fe:28 895082                     "
      "/data/app/~~6jkv==/com.hypergryph.arknights-Wjyy==/lib/arm64/libil2cpp.so";
  CHECK(ParseMapsLine(dev, strlen(dev), &l));
  CHECK(l.r && !l.x);
  CHECK_EQ(l.dev, (0xfeull << 32) | 0x28);
  CHECK_EQ(l.inode, 895082u);
  const char* b = "1000-2000 rw-s 00000000 00:00 0 ";
  CHECK(ParseMapsLine(b, strlen(b), &l));
  CHECK_EQ(l.path_len, 0u);
  CHECK_EQ(l.inode, 0u);
  CHECK(l.r && l.w && !l.x);
  const char* c = "1000-2000 r--p 00000000 fd:05 77 /data/user/0/a b/x.so\r";
  CHECK(ParseMapsLine(c, strlen(c), &l));
  CHECK(std::string(l.path, l.path_len) == "/data/user/0/a b/x.so");
  const char* bad[] = {
      "1000 r--p 00000000 fd:05 77 /x.so",          // no end
      "2000-1000 r--p 00000000 fd:05 77 /x.so",     // end before start
      "1000-2000 rq-p 00000000 fd:05 77 /x.so",     // perms
      "1000-2000 r--x 00000000 fd:05 77 /x.so",     // share flag
      "1000-2000 r--p zz 00000000 fd:05 77 /x.so",  // offset
      "1000-2000 r--p 00000000 fd05 77 /x.so",      // device
      "1000-2000 r--p 00000000 fd:05 /x.so",        // inode
      "1000-2000 r--p 00000000 100000000:05 7 /x.so",  // device major past 32 bits
      "1000-2000 r--p 00000000 fd:05 123456789012345678901 /x.so",  // inode past 20 digits
      "",
      "11111111111111111-2000 r--p 0 0:0 0",        // more than 64 bits
  };
  for (const char* x : bad) CHECK(!ParseMapsLine(x, strlen(x), &l));
}

PT_TEST(arm64_elf_header) {
  ElfImage e;
  CHECK_EQ(Parse(HeaderPage(183, 3, SoPhdrs()), &e), kElfArm64);
  CHECK_EQ(e.first_vaddr, 0u);
  CHECK_EQ(e.n_exec, 1);
  CHECK_EQ(e.exec[0].vaddr, 0x12000u);
  CHECK_EQ(e.exec[0].offset, 0x2000u);
  CHECK_EQ(e.exec[0].filesz, 0x5000u);
  CHECK_EQ(e.exec_lo, 0x12000u);
  CHECK_EQ(e.exec_hi, 0x17000u);
  CHECK_EQ(e.build_id_len, 20u);
  CHECK_EQ(e.build_id[0], 0x30u);
  CHECK_EQ(e.build_id[19], 0x30u + 19);
  // No note: no build-id, still a module.
  CHECK_EQ(Parse(HeaderPage(183, 3, SoPhdrs(0), 0), &e), kElfArm64);
  CHECK_EQ(e.build_id_len, 0u);
  // The note is read at its file offset, whatever its vaddr says.
  std::vector<Phdr> ph = SoPhdrs();
  ph[3].vaddr = 0x5200;
  CHECK_EQ(Parse(HeaderPage(183, 3, ph), &e), kElfArm64);
  CHECK_EQ(e.build_id_len, 20u);
  // Not ours.
  CHECK_EQ(Parse(HeaderPage(62, 3, SoPhdrs()), &e), kElfNotArm64);   // x86-64
  CHECK_EQ(Parse(HeaderPage(183, 2, SoPhdrs()), &e), kElfNotArm64);  // ET_EXEC
  CHECK_EQ(Parse(HeaderPage(183, 3, SoPhdrs(), 20, 64), &e), kElfNotArm64);  // phentsize
  CHECK_EQ(Parse(std::vector<uint8_t>(0x2000, 0x41), &e), kElfNotElf);
  CHECK_EQ(Parse(std::vector<uint8_t>(), &e), kElfUnreadable);
  CHECK_EQ(Parse(std::vector<uint8_t>(63, 0x7f), &e), kElfUnreadable);  // shorter than a header
  // The header is not at file offset 0 of any PT_LOAD.
  ph = SoPhdrs();
  ph[0].offset = 0x1000;
  CHECK_EQ(Parse(HeaderPage(183, 3, ph), &e), kElfNotArm64);
  // A first PT_LOAD at a non-zero vaddr: the bias will follow it.
  ph = SoPhdrs();
  ph[0].vaddr = 0x400000;
  ph[1].vaddr = 0x412000;
  CHECK_EQ(Parse(HeaderPage(183, 3, ph), &e), kElfArm64);
  CHECK_EQ(e.first_vaddr, 0x400000u);
  CHECK_EQ(e.exec_lo, 0x412000u);
  // ... but not at a vaddr inside a page.
  ph[0].vaddr = 0x400010;
  CHECK_EQ(Parse(HeaderPage(183, 3, ph), &e), kElfNotArm64);
  // Text whose vaddr and file offset disagree within the page: no mapping can hold it.
  ph = SoPhdrs();
  ph[1].vaddr = 0x12010;
  CHECK_EQ(Parse(HeaderPage(183, 3, ph), &e), kElfNotArm64);
  // Code beyond 4 GiB of vaddr: the entries could not hold its offsets.
  ph = SoPhdrs();
  ph[1].vaddr = 0xfffff000;
  CHECK_EQ(Parse(HeaderPage(183, 3, ph), &e), kElfNotArm64);
  // More executable segments than we keep.
  ph = SoPhdrs();
  for (int i = 0; i < 4; ++i) ph.push_back({1, 5, 0x9000u + i * 0x1000u, 0x40000u + i * 0x9000u, 0x1000, 0x1000});
  CHECK_EQ(Parse(HeaderPage(183, 3, ph), &e), kElfNotArm64);
  // Program headers past what is there.
  std::vector<uint8_t> tiny = HeaderPage(183, 3, SoPhdrs());
  tiny.resize(100);
  CHECK_EQ(Parse(tiny, &e), kElfNotArm64);
}

PT_TEST(a_loaded_module_is_found_and_only_its_code_resolves) {
  Device d;
  const uint64_t B = 0x7000000000ull;
  const char* path = "/data/app/~~q/com.example/lib/arm64/libil2cpp.so";
  PutSoFile(&d, path);
  d.files.stats[path] = {0x9000, 77};
  const auto t = d.Scan(Line(0x1000, 0x2000, "rw-p", 0, "[anon:x]", 0) + LoadSo(&d, B, path));
  CHECK_EQ(t->n, 1);
  const Module& m = t->m[0];
  CHECK(std::string(m.id.path) == path);
  CHECK_EQ(m.id.file_offset, 0u);
  CHECK_EQ(m.id.build_id_len, 20u);
  CHECK_EQ(m.id.file_size, 0x9000u);
  CHECK_EQ(m.id.mtime_ns, 77);
  CHECK_EQ(m.load_bias, B);
  CHECK_EQ(m.exec_begin[0], B + 0x12000);
  CHECK_EQ(m.exec_end[0], B + 0x17000);
  CHECK(t->Find(B + 0x12000) == &t->m[0]);
  CHECK(t->Find(B + 0x16ffc) == &t->m[0]);
  CHECK(t->Find(B + 0x17000) == nullptr);
  CHECK(t->Find(B + 0x100) == nullptr);   // headers: not code
  CHECK(t->Find(0x1500) == nullptr);      // anonymous
  CHECK(t->FindIdentity(m.id) == &t->m[0]);
  ModuleId other = m.id;
  other.build_id[0] ^= 1;
  CHECK(t->FindIdentity(other) == nullptr);
  CHECK_EQ(t->candidates, 1);
  CHECK(d.shadow.calls >= 1);
}

// What the merged run on the device hit (every rec: line kept=0 mods=0/0): guest
// code is r--p in the host's maps. Host permissions do not decide; the translator's
// exec bitmap does, both ways.
PT_TEST(guest_code_is_found_by_the_translators_bitmap_not_by_host_permissions) {
  const uint64_t B = 0x7000000000ull;
  const char* path = "/data/app/x/lib/arm64/libunity.so";
  for (const char* text : {"r--p", "r-xp"}) {
    for (bool exec : {true, false}) {
      Device d;
      PutSoFile(&d, path);
      d.files.stats[path] = {1, 1};
      const auto t = d.Scan(LoadSo(&d, B, path, 0, text, exec));
      CHECK_EQ(t->n, exec ? 1 : 0);
      CHECK_EQ(t->not_guest_exec, exec ? 0 : 1);
      CHECK_EQ(t->unmapped_exec, 0);
    }
  }
  // Packed like libil2cpp on the device: one r--p line from the header through the text.
  Device d;
  const char* il2cpp = "/data/app/x/lib/arm64/libil2cpp.so";
  PutPackedFile(&d, il2cpp);
  d.files.stats[il2cpp] = {0x8000, 5};
  d.shadow.Set(B + 0x2000, B + 0x7000);
  const auto t = d.Scan(Line(B, B + 0x7000, "r--p", 0, il2cpp) + Line(B + 0x8000, B + 0x9000, "rw-p", 0x7000, il2cpp));
  CHECK_EQ(t->n, 1);
  CHECK_EQ(t->m[0].load_bias, B);
  CHECK(t->Find(B + 0x2000) == &t->m[0]);
  // Only part of the text is executable to the translator: not (yet) a module.
  Device half;
  PutPackedFile(&half, il2cpp);
  half.files.stats[il2cpp] = {0x8000, 5};
  half.shadow.Set(B + 0x2000, B + 0x5000);
  CHECK_EQ(half.Scan(Line(B, B + 0x7000, "r--p", 0, il2cpp))->n, 0);
}

// The same file mapped read-only somewhere else as a whole (seen on the device next
// to the real libil2cpp): file offsets line up there too, but it is not guest code.
PT_TEST(a_whole_file_mapping_elsewhere_is_not_a_module) {
  Device d;
  const uint64_t B = 0x7066df00c000ull, W = 0x7065b2a00000ull;
  const char* path = "/data/app/x/lib/arm64/libil2cpp.so";
  PutPackedFile(&d, path);
  d.files.stats[path] = {0x8000, 5};
  d.shadow.Set(B + 0x2000, B + 0x7000);
  const auto t = d.Scan(Line(W, W + 0x8000, "r--p", 0, path) + Line(B, B + 0x7000, "r--p", 0, path) +
                        Line(B + 0x8000, B + 0x9000, "rw-p", 0x7000, path));
  CHECK_EQ(t->candidates, 2);
  CHECK_EQ(t->n, 1);
  CHECK_EQ(t->m[0].load_bias, B);
  CHECK_EQ(t->not_guest_exec, 1);
  CHECK_EQ(t->header_reads, 1);  // one file, read once
}

PT_TEST(the_text_must_come_from_the_file_offsets_the_header_gives) {
  Device d;
  const uint64_t B = 0x7000000000ull;
  const char* path = "/data/app/x/lib/arm64/libmain.so";
  PutSoFile(&d, path);
  d.files.stats[path] = {1, 1};
  d.shadow.Set(B + 0x12000, B + 0x17000);
  // The whole file mapped in one piece from B: at B + 0x12000 sits file offset
  // 0x12000, not the text's 0x2000.
  CHECK_EQ(d.Scan(Line(B, B + 0x20000, "r--p", 0, path))->unmapped_exec, 1);
  // The text from the right file but the wrong offset.
  CHECK_EQ(d.Scan(Line(B, B + 0x2000, "r--p", 0, path) + Line(B + 0x12000, B + 0x17000, "r--p", 0x3000, path))->n, 0);
  // Right: found.
  CHECK_EQ(d.Scan(Line(B, B + 0x2000, "r--p", 0, path) + Line(B + 0x12000, B + 0x17000, "r--p", 0x2000, path))->n, 1);
}

PT_TEST(what_is_not_a_module) {
  Device d;
  const uint64_t B = 0x7000000000ull, T = 0x7100000000ull;
  const char* path = "/data/app/x/lib/arm64/libunity.so";
  PutSoFile(&d, path);
  d.files.stats[path] = {1, 1};
  std::string maps = LoadSo(&d, B, path);
  // The linker's temporary header mapping of the same file, elsewhere: its segments
  // are not mapped where it implies.
  maps += Line(T, T + 0x1000, "r--p", 0, path);
  // x86-64 library, a non-ELF .so, a deleted one, one whose file is gone, one that
  // cannot be read at all.
  const uint64_t X = 0x7200000000ull, N = 0x7300000000ull, D = 0x7400000000ull, G = 0x7500000000ull,
                 U = 0x7600000000ull;
  PutSoFile(&d, "/system/lib64/libc.so", 0, 62);
  d.files.stats["/system/lib64/libc.so"] = {1, 1};
  maps += LoadSo(&d, X, "/system/lib64/libc.so");
  d.files.Put("/data/app/x/lib/arm64/libdata.so", 0, std::vector<uint8_t>(0x2000, 0x41));
  maps += Line(N, N + 0x2000, "r--p", 0, "/data/app/x/lib/arm64/libdata.so");
  PutSoFile(&d, "/data/app/x/lib/arm64/libold.so");
  maps += LoadSo(&d, D, "/data/app/x/lib/arm64/libold.so (deleted)");
  PutSoFile(&d, "/data/app/x/lib/arm64/libgone.so");
  maps += LoadSo(&d, G, "/data/app/x/lib/arm64/libgone.so");
  maps += LoadSo(&d, U, "/vendor/lib64/arm64/libsecret.so");
  // Not even a candidate: a font, a .so mapped from the middle, an unreadable mapping.
  maps += Line(0x7700000000ull, 0x7700001000ull, "r--p", 0, "/system/fonts/Roboto.ttf");
  maps += Line(0x7700002000ull, 0x7700003000ull, "r--p", 0x2000, "/data/app/x/lib/arm64/libmid.so");
  maps += Line(0x7700004000ull, 0x7700005000ull, "---p", 0, "/data/app/x/lib/arm64/libnone.so");
  const auto t = d.Scan(maps);
  CHECK_EQ(t->n, 1);
  CHECK(std::string(t->m[0].id.path) == path);
  CHECK_EQ(t->m[0].load_bias, B);
  CHECK_EQ(t->unmapped_exec, 1);
  CHECK_EQ(t->not_arm64, 1);
  CHECK_EQ(t->not_elf, 1);
  CHECK_EQ(t->stat_failed, 1);
  CHECK_EQ(t->unreadable, 1);
  CHECK_EQ(t->candidates, 6);  // libunity, temp header, libc, libdata, libgone, libsecret
  CHECK_EQ(t->candidates, t->n + t->unreadable + t->not_elf + t->not_arm64 + t->unmapped_exec +
                              t->not_guest_exec + t->stat_failed + t->duplicates + t->overflow);
}

PT_TEST(executable_segments_must_be_mapped_from_the_same_file) {
  Device d;
  const uint64_t B = 0x7000000000ull;
  const char* path = "/data/app/x/lib/arm64/libmain.so";
  PutSoFile(&d, path);
  d.files.stats[path] = {1, 1};
  d.shadow.Set(B + 0x12000, B + 0x17000);
  // Text mapped only partly.
  CHECK_EQ(d.Scan(Line(B, B + 0x2000, "r--p", 0, path) + Line(B + 0x12000, B + 0x16000, "r--p", 0x2000, path))->n, 0);
  // Not readable on the host.
  CHECK_EQ(d.Scan(Line(B, B + 0x2000, "r--p", 0, path) + Line(B + 0x12000, B + 0x17000, "---p", 0x2000, path))->n, 0);
  // Another file.
  CHECK_EQ(d.Scan(Line(B, B + 0x2000, "r--p", 0, path) +
                  Line(B + 0x12000, B + 0x17000, "r--p", 0x2000, "/data/app/x/lib/arm64/libother.so"))->n, 0);
  // A hole in the middle.
  CHECK_EQ(d.Scan(Line(B, B + 0x2000, "r--p", 0, path) + Line(B + 0x12000, B + 0x14000, "r--p", 0x2000, path) +
                  Line(B + 0x15000, B + 0x17000, "r--p", 0x5000, path))->n, 0);
  // Right after a mapping of something else that ends where the text starts: fine.
  CHECK_EQ(d.Scan(Line(B, B + 0x2000, "r--p", 0, path) + Line(B + 0x10000, B + 0x12000, "rw-p", 0, "[anon:x]", 0) +
                  Line(B + 0x12000, B + 0x17000, "r--p", 0x2000, path))->n, 1);
  // Split over two adjacent lines of the same file (different permissions): fine.
  CHECK_EQ(d.Scan(Line(B, B + 0x2000, "r--p", 0, path) + Line(B + 0x12000, B + 0x14000, "r--p", 0x2000, path) +
                  Line(B + 0x14000, B + 0x17000, "rw-p", 0x4000, path))->n, 1);
}

PT_TEST(a_library_inside_an_apk_and_duplicates) {
  Device d;
  const uint64_t B = 0x7000000000ull, C = 0x7100000000ull, E = 0x7200000000ull;
  const char* apk = "/data/app/~~q/com.example/base.apk";
  d.files.stats[apk] = {50000000, 99};
  PutSoFile(&d, apk, 0x3c000);
  PutSoFile(&d, apk, 0x200000, 183, 0);
  // Two libraries from the same APK at different offsets; the first one loaded twice.
  const std::string maps = LoadSo(&d, B, apk, 0x3c000) + LoadSo(&d, C, apk, 0x3c000) + LoadSo(&d, E, apk, 0x200000);
  const auto t = d.Scan(maps);
  CHECK_EQ(t->n, 2);
  CHECK_EQ(t->duplicates, 1);
  CHECK_EQ(t->m[0].id.file_offset, 0x3c000u);
  CHECK_EQ(t->m[0].load_bias, B);
  CHECK_EQ(t->m[1].id.file_offset, 0x200000u);
  CHECK_EQ(t->m[1].id.build_id_len, 0u);
  CHECK_EQ(t->m[1].id.mtime_ns, 99);
  CHECK(t->Find(E + 0x12004) == &t->m[1]);
  CHECK(t->Find(C + 0x12004) == nullptr);  // the second copy is not tracked
}

PT_TEST(headers_are_read_once_per_file) {
  Device d;
  const uint64_t B = 0x7000000000ull;
  const char* path = "/data/app/x/lib/arm64/libil2cpp.so";
  PutSoFile(&d, path);
  d.files.stats[path] = {1, 1};
  d.files.Put("/system/lib64/libm.so", 0, HeaderPage(62, 3, SoPhdrs()));
  const std::string maps = LoadSo(&d, B, path) + Line(0x7100000000ull, 0x7100002000ull, "r--p", 0, "/system/lib64/libm.so", 99) +
                           Line(0x7200000000ull, 0x7200001000ull, "r--p", 0, "/system/lib64/libgone.so", 98);
  const auto first = d.Scan(maps);
  CHECK_EQ(first->n, 1);
  CHECK_EQ(first->header_reads, 3);
  CHECK_EQ(first->unreadable, 1);
  const int reads = d.files.reads;
  // Again: only the unreadable one is tried again.
  const auto second = d.Scan(maps);
  CHECK_EQ(second->n, 1);
  CHECK_EQ(second->not_arm64, 1);
  CHECK_EQ(second->header_reads, 1);
  CHECK_EQ(d.files.reads, reads + 1);
  // The file replaced (another inode under the same path): read again.
  const auto third = d.Scan(LoadSo(&d, B, path, 0, "r--p", true, 5555));
  CHECK_EQ(third->n, 1);
  CHECK_EQ(third->header_reads, 1);
  // Many files: the cache stops filling at 3/4, the rest are read every time.
  std::string many;
  for (int i = 0; i < 900; ++i) {
    char p[64];
    snprintf(p, sizeof(p), "/system/lib64/lib%03d.so", i);
    d.files.Put(p, 0, std::vector<uint8_t>(64, 0x41));
    many += Line(0x7300000000ull + static_cast<uint64_t>(i) * 0x2000, 0x7300001000ull + static_cast<uint64_t>(i) * 0x2000,
                 "r--p", 0, p, 10000 + static_cast<uint64_t>(i));
  }
  Device fresh;
  fresh.files = d.files;
  const auto m1 = fresh.Scan(many);
  CHECK_EQ(m1->not_elf, 900);
  CHECK_EQ(m1->header_reads, 900);
  const auto m2 = fresh.Scan(many);
  CHECK_EQ(m2->not_elf, 900);
  CHECK_EQ(m2->header_reads, 900 - ScanScratch::kCacheFill);
}

PT_TEST(lines_out_of_order_are_put_in_order) {
  Device d;
  const uint64_t B = 0x7000000000ull;
  const char* path = "/data/app/x/lib/arm64/libmain.so";
  PutSoFile(&d, path);
  d.files.stats[path] = {1, 1};
  d.shadow.Set(B + 0x12000, B + 0x17000);
  const auto t = d.Scan(Line(B + 0x14000, B + 0x17000, "r--p", 0x4000, path) + Line(B, B + 0x2000, "r--p", 0, path) +
                        Line(B + 0x12000, B + 0x14000, "r--p", 0x2000, path));
  CHECK_EQ(t->n, 1);
  CHECK_EQ(t->m[0].load_bias, B);
}

PT_TEST(a_real_arm64_library) {
  const char* path = getenv("MODAVD_PT_ARM_ELF");
  if (path == nullptr || path[0] == '\0') SKIP("MODAVD_PT_ARM_ELF not set");
  FILE* f = fopen(path, "rb");
  if (f == nullptr) SKIP("MODAVD_PT_ARM_ELF not readable");
  std::vector<uint8_t> file;
  uint8_t buf[65536];
  size_t n;
  while ((n = fread(buf, 1, sizeof(buf), f)) > 0) file.insert(file.end(), buf, buf + n);
  fclose(f);
  ElfImage e;
  CHECK_EQ(Parse(file, &e), kElfArm64);
  CHECK(e.n_exec >= 1);
  CHECK(e.exec_lo < e.exec_hi);
  printf("    real: %s exec=[0x%llx,0x%llx) build_id_len=%u\n", path, (unsigned long long)e.exec_lo,
         (unsigned long long)e.exec_hi, e.build_id_len);
  // Map its PT_LOADs the way the guest linker would (all r--p on the host), mark the
  // executable ones in the bitmap, and scan.
  const char* dev_path = "/system/lib64/arm64/libm.so";
  Device d;
  d.files.Put(dev_path, 0, file);
  d.files.stats[dev_path] = {file.size(), 1};
  const uint64_t B = 0x7000000000ull;
  uint64_t phoff;
  uint16_t phnum;
  memcpy(&phoff, &file[32], 8);
  memcpy(&phnum, &file[56], 2);
  std::string maps;
  uint64_t last_end = 0;
  for (int i = 0; i < phnum; ++i) {
    uint32_t type, flags;
    uint64_t off, va, fsz;
    memcpy(&type, &file[phoff + i * 56], 4);
    memcpy(&flags, &file[phoff + i * 56 + 4], 4);
    memcpy(&off, &file[phoff + i * 56 + 8], 8);
    memcpy(&va, &file[phoff + i * 56 + 16], 8);
    memcpy(&fsz, &file[phoff + i * 56 + 32], 8);
    if (type != 1 || fsz == 0) continue;
    const uint64_t lo = B + (va & ~0xfffull), hi = B + ((va + fsz + 0xfff) & ~0xfffull);
    CHECK(lo >= last_end);  // the layout this test assumes: segments on pages of their own
    last_end = hi;
    maps += Line(lo, hi, (flags & 2) != 0 ? "rw-p" : "r--p", off & ~0xfffull, dev_path);
    if ((flags & 1) != 0) d.shadow.Set(B + va, B + va + fsz);
  }
  const auto t = d.Scan(maps);
  CHECK_EQ(t->n, 1);
  if (t->n == 1) {
    CHECK_EQ(t->m[0].load_bias, B);
    CHECK_EQ(t->m[0].id.exec_lo, e.exec_lo);
    CHECK_EQ(t->m[0].id.build_id_len, e.build_id_len);
  }
}

int main() { return pt_test::RunAll("modules_test"); }
