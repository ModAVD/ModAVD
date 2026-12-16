// Copyright 2026 qiyinxi
// SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)
//
// Bionic dladdr does not supply st_size. Check the *loaded* ELF while under
// dl_iterate_phdr, not a file on disk that may no longer be the mapped one.
// This is a conservative check of the Android ELF64 layout, not a general
// linker or a fallback symbol resolver.

#ifndef MODAVD_NEXT_LOADED_TABLE_H_
#define MODAVD_NEXT_LOADED_TABLE_H_

#include <dlfcn.h>
#include <elf.h>
#include <link.h>

#include "contract.h"

namespace modavd_next {

inline const void* Owner(const void* ptr, const char* symbol) {
  Dl_info info{};
  if (!ptr || !dladdr(ptr, &info) || ptr != info.dli_saddr ||
      !info.dli_sname || strcmp(info.dli_sname, symbol)) return nullptr;
  return info.dli_fbase;
}

struct Image {
  const dl_phdr_info& info;

  bool Contains(uintptr_t va, size_t bytes, unsigned flags) const {
    if (!bytes || va > UINTPTR_MAX - info.dlpi_addr ||
        bytes > UINTPTR_MAX - info.dlpi_addr - va) return false;
    for (size_t i = 0; i < info.dlpi_phnum; ++i) {
      const auto& p = info.dlpi_phdr[i];
      if (p.p_type == PT_LOAD && (p.p_flags & flags) == flags &&
          va >= p.p_vaddr && bytes <= p.p_memsz &&
          va - p.p_vaddr <= p.p_memsz - bytes) return true;
    }
    return false;
  }

  size_t TableSize(const void* object) const {
    const uintptr_t base = info.dlpi_addr;
    const uintptr_t addr = reinterpret_cast<uintptr_t>(object);
    if (!base || addr < base || addr % alignof(uintptr_t)) return 0;
    uintptr_t sym = 0, versym = 0, str = 0, hash = 0;
    size_t entry = 0, strings = 0;
    bool ended = false;
    for (size_t i = 0; i < info.dlpi_phnum; ++i) {
      const auto& p = info.dlpi_phdr[i];
      if (p.p_type != PT_DYNAMIC) continue;
      if (!Contains(p.p_vaddr, p.p_memsz, PF_R) || p.p_vaddr % alignof(Elf64_Dyn)) return 0;
      const auto* dyn = reinterpret_cast<const Elf64_Dyn*>(base + p.p_vaddr);
      for (size_t j = 0; j < p.p_memsz / sizeof(*dyn); ++j) {
        const auto& d = dyn[j];
        if (d.d_tag == DT_NULL) {
          ended = true;
          break;
        }
        if (d.d_tag == DT_SYMTAB) sym = d.d_un.d_ptr;
        if (d.d_tag == DT_SYMENT) entry = d.d_un.d_val;
        if (d.d_tag == DT_VERSYM) versym = d.d_un.d_ptr;
        if (d.d_tag == DT_STRTAB) str = d.d_un.d_ptr;
        if (d.d_tag == DT_STRSZ) strings = d.d_un.d_val;
        if (d.d_tag == DT_GNU_HASH) hash = d.d_un.d_ptr;
      }
      break;
    }
    // On the audited image .gnu.version immediately follows .dynsym. Stop
    // earlier if a different dynamic table comes first. dladdr already checked
    // the symbol name and start; require exactly one object at that address.
    if (!ended || !sym || sym % alignof(Elf64_Sym) || entry != sizeof(Elf64_Sym) ||
        !str || !Contains(str, strings, PF_R)) return 0;
    uintptr_t end = UINTPTR_MAX;
    const uintptr_t bounds[] = {versym, str, hash};
    for (uintptr_t v : bounds) {
      if (v > sym && v < end) end = v;
    }
    if (end == UINTPTR_MAX || end - sym > 16 * 1024 * 1024 ||
        !Contains(sym, end - sym, PF_R)) return 0;
    const auto* symbols = reinterpret_cast<const Elf64_Sym*>(base + sym);
    size_t bytes = 0;
    for (size_t i = 0; i < (end - sym) / entry; ++i) {
      const auto& s = symbols[i];
      if (s.st_value != addr - base || s.st_shndx == SHN_UNDEF ||
          s.st_info != ELF64_ST_INFO(STB_GLOBAL, STT_OBJECT) ||
          (s.st_other & 3) != STV_DEFAULT) continue;
      constexpr char kName[] = "NativeBridgeItf";
      if (s.st_name >= strings || sizeof(kName) > strings - s.st_name ||
          memcmp(reinterpret_cast<const char*>(base + str + s.st_name), kName, sizeof(kName)) ||
          bytes || !Contains(s.st_value, s.st_size, PF_R)) return 0;
      bytes = s.st_size;
    }
    return CheckedCallbacks(object, bytes, [&](uintptr_t pc) {
      return pc >= base && Contains(pc - base, 1, PF_X);
    });
  }
};

inline size_t LoadedTable(const void* object, const Api* api = nullptr) {
  const void* base = Owner(object, "NativeBridgeItf");
  if (!base) return 0;
  struct Query {
    const void* base;
    const void* object;
    const Api* api;
    size_t count;
    size_t size;
  } query{base, object, api, 0, 0};
  dl_iterate_phdr([](dl_phdr_info* info, size_t, void* data) {
    auto& q = *static_cast<Query*>(data);
    const char* name = info->dlpi_name;
    if (!name || !strstr(name, kTranslator)) return 0;
    ++q.count;  // reject ambiguous copies (including similarly named DSOs)
    const char* slash = strrchr(name, '/');
    if (!strcmp(slash ? slash + 1 : name, kTranslator) &&
        info->dlpi_addr == reinterpret_cast<uintptr_t>(q.base)) {
      const Image image{*info};
      if (q.api) {
        for (const void* entry : q.api->entry) {
          const uintptr_t pc = reinterpret_cast<uintptr_t>(entry);
          if (pc < info->dlpi_addr || !image.Contains(pc - info->dlpi_addr, 1, PF_X)) return 0;
        }
      }
      q.size = image.TableSize(q.object);
    }
    return 0;
  }, &query);
  return query.count == 1 ? query.size : 0;
}

}  // namespace modavd_next
#endif  // MODAVD_NEXT_LOADED_TABLE_H_
