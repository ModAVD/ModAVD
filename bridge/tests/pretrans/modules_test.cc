/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// /proc/self/maps lines, arm64 ELF headers read from (fake) memory, and the module
// table: which mappings count as a loaded module and which do not.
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

struct FakeMem {
  std::map<uint64_t, std::vector<uint8_t>> regions;
  int reads = 0;
  void Put(uint64_t addr, const std::vector<uint8_t>& bytes) { regions[addr] = bytes; }
  static bool Read(void* ctx, uint64_t addr, void* buf, size_t len) {
    auto* m = static_cast<FakeMem*>(ctx);
    ++m->reads;
    for (auto& r : m->regions) {
      if (addr >= r.first && addr + len <= r.first + r.second.size()) {
        memcpy(buf, r.second.data() + (addr - r.first), len);
        return true;
      }
    }
    return false;
  }
};

struct FakeFs {
  std::map<std::string, std::pair<uint64_t, int64_t>> files;
  static bool Stat(void* ctx, const char* path, uint64_t* size, int64_t* mtime) {
    auto* fs = static_cast<FakeFs*>(ctx);
    auto it = fs->files.find(path);
    if (it == fs->files.end()) return false;
    *size = it->second.first;
    *mtime = it->second.second;
    return true;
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
// build-id note at 0x200.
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

std::vector<Phdr> SoPhdrs(int build_id_len = 20) {
  return {
      {1, 4, 0, 0, 0x2000, 0x2000},              // R: headers
      {1, 5, 0x2000, 0x12000, 0x5000, 0x5000},   // R+X: text
      {1, 6, 0x7000, 0x27000, 0x1000, 0x3000},   // RW
      {4, 4, 0x200, 0x200, static_cast<uint64_t>(build_id_len > 0 ? 12 + 4 + build_id_len : 0), 0},
  };
}

std::string Line(uint64_t a, uint64_t b, const char* perms, uint64_t off, const char* path) {
  char buf[512];
  snprintf(buf, sizeof(buf), "%llx-%llx %s %08llx fd:05 4242   %s\n", (unsigned long long)a,
           (unsigned long long)b, perms, (unsigned long long)off, path);
  return buf;
}

// One module at bias B: header page, text, data, as the linker maps them.
std::string SoLines(uint64_t B, const char* path, uint64_t file_off = 0) {
  return Line(B, B + 0x2000, "r--p", file_off, path) +
         Line(B + 0x12000, B + 0x17000, "r-xp", file_off + 0x2000, path) +
         Line(B + 0x27000, B + 0x28000, "rw-p", file_off + 0x7000, path) +
         Line(B + 0x28000, B + 0x2a000, "rw-p", 0, "[anon:.bss]");
}

void PutSo(FakeMem* mem, uint64_t B, uint16_t machine = 183, int build_id_len = 20) {
  mem->Put(B, HeaderPage(machine, 3, SoPhdrs(build_id_len), build_id_len));
  mem->Put(B + 0x12000, std::vector<uint8_t>(0x5000, 0xd5));
}

std::unique_ptr<ModuleTable> Scan(const std::string& maps, FakeMem* mem, FakeFs* fs) {
  std::unique_ptr<ModuleTable> t(new ModuleTable());
  ScanModules(maps.data(), maps.size(), &FakeMem::Read, mem, &FakeFs::Stat, fs, t.get());
  return t;
}

}  // namespace

PT_TEST(maps_lines) {
  MapsLine l;
  const char* a = "7f12340000-7f12345000 r-xp 0001c000 fd:05 123456   /system/lib64/arm64/libc.so";
  CHECK(ParseMapsLine(a, strlen(a), &l));
  CHECK_EQ(l.start, 0x7f12340000ull);
  CHECK_EQ(l.end, 0x7f12345000ull);
  CHECK_EQ(l.offset, 0x1c000u);
  CHECK(l.r && !l.w && l.x);
  CHECK(std::string(l.path, l.path_len) == "/system/lib64/arm64/libc.so");
  const char* b = "1000-2000 rw-s 00000000 00:00 0 ";
  CHECK(ParseMapsLine(b, strlen(b), &l));
  CHECK_EQ(l.path_len, 0u);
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
      "",
      "11111111111111111-2000 r--p 0 0:0 0",        // more than 64 bits
  };
  for (const char* x : bad) CHECK(!ParseMapsLine(x, strlen(x), &l));
}

PT_TEST(arm64_elf_header) {
  FakeMem mem;
  const uint64_t B = 0x7000000000ull;
  PutSo(&mem, B);
  ElfInfo e;
  CHECK(ReadArm64Elf(&FakeMem::Read, &mem, B, &e));
  CHECK_EQ(e.load_bias, B);
  CHECK_EQ(e.n_exec, 1);
  CHECK_EQ(e.exec_lo, 0x12000u);
  CHECK_EQ(e.exec_hi, 0x17000u);
  CHECK_EQ(e.build_id_len, 20u);
  CHECK_EQ(e.build_id[0], 0x30u);
  CHECK_EQ(e.build_id[19], 0x30u + 19);
  // No note: no build-id, still a module.
  FakeMem m2;
  PutSo(&m2, B, 183, 0);
  CHECK(ReadArm64Elf(&FakeMem::Read, &m2, B, &e));
  CHECK_EQ(e.build_id_len, 0u);
  // Not ours.
  FakeMem m3;
  PutSo(&m3, B, 62);  // x86-64
  CHECK(!ReadArm64Elf(&FakeMem::Read, &m3, B, &e));
  FakeMem m4;
  m4.Put(B, HeaderPage(183, 2, SoPhdrs()));  // ET_EXEC
  CHECK(!ReadArm64Elf(&FakeMem::Read, &m4, B, &e));
  FakeMem m5;
  m5.Put(B, HeaderPage(183, 3, SoPhdrs(), 20, 64));  // phentsize
  CHECK(!ReadArm64Elf(&FakeMem::Read, &m5, B, &e));
  // The header is not at file offset 0 of any PT_LOAD.
  std::vector<Phdr> ph = SoPhdrs();
  ph[0].offset = 0x1000;
  FakeMem m6;
  m6.Put(B, HeaderPage(183, 3, ph));
  CHECK(!ReadArm64Elf(&FakeMem::Read, &m6, B, &e));
  // A first PT_LOAD at a non-zero vaddr: the bias follows it.
  ph = SoPhdrs();
  ph[0].vaddr = 0x400000;
  ph[1].vaddr = 0x412000;
  FakeMem m7;
  m7.Put(B, HeaderPage(183, 3, ph));
  CHECK(ReadArm64Elf(&FakeMem::Read, &m7, B, &e));
  CHECK_EQ(e.load_bias, B - 0x400000);
  CHECK_EQ(e.exec_lo, 0x412000u);
  // Misaligned header address.
  FakeMem m8;
  m8.Put(B + 0x10, HeaderPage(183, 3, SoPhdrs()));
  CHECK(!ReadArm64Elf(&FakeMem::Read, &m8, B + 0x10, &e));
  // Code beyond 4 GiB of vaddr: the entries could not hold its offsets.
  ph = SoPhdrs();
  ph[1].vaddr = 0xfffff000;
  FakeMem m9;
  m9.Put(B, HeaderPage(183, 3, ph));
  CHECK(!ReadArm64Elf(&FakeMem::Read, &m9, B, &e));
  // More executable segments than we keep.
  ph = SoPhdrs();
  for (int i = 0; i < 4; ++i) ph.push_back({1, 5, 0x9000u + i * 0x1000u, 0x40000u + i * 0x1000u, 0x1000, 0x1000});
  FakeMem m10;
  m10.Put(B, HeaderPage(183, 3, ph));
  CHECK(!ReadArm64Elf(&FakeMem::Read, &m10, B, &e));
  // Unreadable.
  FakeMem none;
  CHECK(!ReadArm64Elf(&FakeMem::Read, &none, B, &e));
  // Program headers past what is mapped.
  FakeMem m11;
  std::vector<uint8_t> tiny = HeaderPage(183, 3, SoPhdrs());
  tiny.resize(100);
  m11.Put(B, tiny);
  CHECK(!ReadArm64Elf(&FakeMem::Read, &m11, B, &e));
}

PT_TEST(a_loaded_module_is_found_and_only_its_code_resolves) {
  FakeMem mem;
  FakeFs fs;
  const uint64_t B = 0x7000000000ull;
  const char* path = "/data/app/~~q/com.example/lib/arm64/libil2cpp.so";
  PutSo(&mem, B);
  fs.files[path] = {0x9000, 77};
  const auto t = Scan(Line(0x1000, 0x2000, "rw-p", 0, "[anon:x]") + SoLines(B, path), &mem, &fs);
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
}

PT_TEST(what_is_not_a_module) {
  FakeMem mem;
  FakeFs fs;
  const uint64_t B = 0x7000000000ull, T = 0x7100000000ull;
  const char* path = "/data/app/x/lib/arm64/libunity.so";
  PutSo(&mem, B);
  fs.files[path] = {1, 1};
  // The linker's temporary header mapping of the same file, elsewhere: its
  // segments are not mapped where it implies.
  mem.Put(T, HeaderPage(183, 3, SoPhdrs()));
  std::string maps = Line(T, T + 0x1000, "r--p", 0, path) + SoLines(B, path);
  // x86-64 library, a non-ELF .so, a deleted one, one whose file is gone.
  const uint64_t X = 0x7200000000ull, N = 0x7300000000ull, D = 0x7400000000ull, G = 0x7500000000ull;
  PutSo(&mem, X, 62);
  maps += SoLines(X, "/system/lib64/libc.so");
  fs.files["/system/lib64/libc.so"] = {1, 1};
  mem.Put(N, std::vector<uint8_t>(0x2000, 0x41));
  maps += Line(N, N + 0x2000, "r--p", 0, "/data/app/x/lib/arm64/libdata.so");
  PutSo(&mem, D);
  maps += SoLines(D, "/data/app/x/lib/arm64/libold.so (deleted)");
  PutSo(&mem, G);
  maps += SoLines(G, "/data/app/x/lib/arm64/libgone.so");
  // Not even a candidate: a font, a jar.
  maps += Line(0x7600000000ull, 0x7600001000ull, "r--p", 0, "/system/fonts/Roboto.ttf");
  const auto t = Scan(maps, &mem, &fs);
  CHECK_EQ(t->n, 1);
  CHECK(std::string(t->m[0].id.path) == path);
  CHECK_EQ(t->m[0].load_bias, B);
  CHECK_EQ(t->unmapped_exec, 1);
  CHECK_EQ(t->not_arm64, 1);
  CHECK_EQ(t->not_elf, 1);
  CHECK_EQ(t->stat_failed, 1);
  CHECK_EQ(t->candidates, 5);  // temp header, libunity, libc, libdata, libgone
}

PT_TEST(executable_segments_must_be_mapped_executable_from_the_same_file) {
  FakeMem mem;
  FakeFs fs;
  const uint64_t B = 0x7000000000ull;
  const char* path = "/data/app/x/lib/arm64/libmain.so";
  PutSo(&mem, B);
  fs.files[path] = {1, 1};
  // Text mapped only partly.
  std::string partial = Line(B, B + 0x2000, "r--p", 0, path) +
                        Line(B + 0x12000, B + 0x16000, "r-xp", 0x2000, path);
  CHECK_EQ(Scan(partial, &mem, &fs)->n, 0);
  // Mapped, but not executable (still being set up).
  std::string rw = Line(B, B + 0x2000, "r--p", 0, path) +
                   Line(B + 0x12000, B + 0x17000, "rw-p", 0x2000, path);
  CHECK_EQ(Scan(rw, &mem, &fs)->n, 0);
  // Executable, but another file.
  std::string other = Line(B, B + 0x2000, "r--p", 0, path) +
                      Line(B + 0x12000, B + 0x17000, "r-xp", 0x2000, "/data/app/x/lib/arm64/libother.so");
  CHECK_EQ(Scan(other, &mem, &fs)->n, 0);
  // Split over two adjacent executable lines of the same file: fine.
  std::string split = Line(B, B + 0x2000, "r--p", 0, path) +
                      Line(B + 0x12000, B + 0x14000, "r-xp", 0x2000, path) +
                      Line(B + 0x14000, B + 0x17000, "r-xp", 0x4000, path);
  CHECK_EQ(Scan(split, &mem, &fs)->n, 1);
}

PT_TEST(a_library_inside_an_apk_and_duplicates) {
  FakeMem mem;
  FakeFs fs;
  const uint64_t B = 0x7000000000ull, C = 0x7100000000ull, E = 0x7200000000ull;
  const char* apk = "/data/app/~~q/com.example/base.apk";
  fs.files[apk] = {50000000, 99};
  PutSo(&mem, B);
  PutSo(&mem, C);
  PutSo(&mem, E, 183, 0);
  // Two libraries from the same APK at different offsets; the first one mapped twice.
  const std::string maps = SoLines(B, apk, 0x3c000) + SoLines(C, apk, 0x3c000) + SoLines(E, apk, 0x200000);
  const auto t = Scan(maps, &mem, &fs);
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
  // Lay the PT_LOADs out in memory the way a linker would.
  const uint64_t B = 0x7000000000ull;
  uint64_t phoff;
  uint16_t phnum;
  memcpy(&phoff, &file[32], 8);
  memcpy(&phnum, &file[56], 2);
  FakeMem mem;
  for (int i = 0; i < phnum; ++i) {
    uint32_t type;
    uint64_t off, va, fsz;
    memcpy(&type, &file[phoff + i * 56], 4);
    memcpy(&off, &file[phoff + i * 56 + 8], 8);
    memcpy(&va, &file[phoff + i * 56 + 16], 8);
    memcpy(&fsz, &file[phoff + i * 56 + 32], 8);
    if (type != 1) continue;
    mem.Put(B + va, std::vector<uint8_t>(file.begin() + static_cast<long>(off),
                                         file.begin() + static_cast<long>(off + fsz)));
  }
  ElfInfo e;
  CHECK(ReadArm64Elf(&FakeMem::Read, &mem, B, &e));
  CHECK(e.n_exec >= 1);
  CHECK(e.exec_lo < e.exec_hi);
  printf("    real: %s exec=[0x%llx,0x%llx) build_id_len=%u\n", path, (unsigned long long)e.exec_lo,
         (unsigned long long)e.exec_hi, e.build_id_len);
}

int main() { return pt_test::RunAll("modules_test"); }
