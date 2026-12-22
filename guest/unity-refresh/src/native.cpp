// SPDX-License-Identifier: Apache-2.0
#include <dlfcn.h>
#include <fcntl.h>
#include <link.h>
#include <pthread.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>
#include "policy.h"

namespace {
const char* basenameOf(const char* p) {
  if (!p) return "";
  const char* last = strrchr(p, '/');
  return last ? last + 1 : p;
}
bool protectionModule(const char* name) {
  // Known security components are stop conditions, never targets for instrumentation.
  // This is not an exhaustive detector: the caller must also have authorization and
  // stop on any unexpected restriction or app security warning.
  const char* markers[] = {"anogs", "tersafe", "anticheat", "anti-cheat", "tss_sdk"};
  const char* base = basenameOf(name);
  for (auto marker : markers) {
    if (strcasestr(base, marker)) return true;
  }
  return false;
}
int protectedModule(dl_phdr_info* info, size_t, void* found) {
  if (protectionModule(info->dlpi_name)) {
    *static_cast<bool*>(found) = true;
    return 1;
  }
  return 0;
}
int checkContext(const char* package) {
  if (!modavd::validPackage(package)) return MODAVD_UNITY_INVALID;
  char cmdline[129] = {};
  int fd = open("/proc/self/cmdline", O_RDONLY | O_CLOEXEC);
  if (fd < 0) return MODAVD_UNITY_WRONG_PROCESS;
  const ssize_t len = read(fd, cmdline, sizeof(cmdline));
  close(fd);
  if (len <= 0 || memchr(cmdline, 0, static_cast<size_t>(len)) == nullptr ||
      strcmp(package, cmdline) != 0) return MODAVD_UNITY_WRONG_PROCESS;
  char thread[16] = {};
  if (pthread_getname_np(pthread_self(), thread, sizeof(thread)) != 0 ||
      strcmp(thread, "UnityMain") != 0) return MODAVD_UNITY_WRONG_PROCESS;
  bool protected_loaded = false;
  dl_iterate_phdr(protectedModule, &protected_loaded);
  return protected_loaded ? MODAVD_UNITY_PROTECTED : MODAVD_UNITY_OK;
}
struct CodeAddress {
  uintptr_t address;
  const char* owner;
  uintptr_t base = 0;
  bool found = false;
};
int codeSegment(dl_phdr_info* info, size_t, void* data) {
  auto& needle = *static_cast<CodeAddress*>(data);
  if (strcmp(basenameOf(info->dlpi_name), needle.owner) != 0) return 0;
  for (size_t i = 0; i < info->dlpi_phnum; ++i) {
    const auto& h = info->dlpi_phdr[i];
    if (h.p_type != PT_LOAD || !(h.p_flags & PF_X)) continue;
    const uintptr_t start = info->dlpi_addr + h.p_vaddr;
    if (needle.address >= start && needle.address - start < h.p_memsz) {
      needle.base = info->dlpi_addr;
      needle.found = true;
      return 1;
    }
  }
  return 0;
}
bool codeIn(void* address, const char* owner, uintptr_t& base) {
  if (!address) return false;
  Dl_info symbol = {};
  if (!dladdr(address, &symbol) || strcmp(basenameOf(symbol.dli_fname), owner) != 0)
    return false;
  CodeAddress needle{reinterpret_cast<uintptr_t>(address), owner};
  dl_iterate_phdr(codeSegment, &needle);
  base = needle.base;
  return needle.found;
}
bool validResolver(void* resolver) {
  uintptr_t base = 0;
  if (!codeIn(resolver, "libil2cpp.so", base)) return false;
  Dl_info info = {};
  return dladdr(resolver, &info) && info.dli_sname &&
      strcmp(info.dli_sname, "il2cpp_resolve_icall") == 0 && info.dli_saddr == resolver;
}
}  // namespace

extern "C" int modavd_unity_adjust_natural_v1(const char* package, int requested,
                                             unsigned approved_mask, int target, void* resolver,
                                             void* setter, int* adjusted) {
  if (!adjusted) return MODAVD_UNITY_INVALID;
  *adjusted = requested;
  const int status = checkContext(package);
  if (status != MODAVD_UNITY_OK) return status;
  uintptr_t base = 0;
  if (!validResolver(resolver) || !codeIn(setter, "libunity.so", base))
    return MODAVD_UNITY_UNSUPPORTED;
  return modavd::adjust(requested, approved_mask, target, *adjusted);
}
