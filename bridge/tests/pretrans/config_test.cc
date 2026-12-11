/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Property values, the manifest file name, and the install probes against the real
// translator files (MODAVD_PT_TRANSLATORS='a.so;b.so;...').
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <string>
#include <vector>

#include "pt_test.h"
#include "pt_config.h"
#include "pt_probe.h"

using namespace modavd_pt;

PT_TEST(mode) {
  bool bad = false;
  CHECK_EQ(ModeFromProperty(nullptr, &bad), kModeOff);
  CHECK(!bad);
  CHECK_EQ(ModeFromProperty("", &bad), kModeOff);
  CHECK_EQ(ModeFromProperty("0", &bad), kModeOff);
  CHECK_EQ(ModeFromProperty("off", &bad), kModeOff);
  CHECK(!bad);
  CHECK_EQ(ModeFromProperty("record", &bad), kModeRecord);
  CHECK_EQ(ModeFromProperty("replay", &bad), kModeReplay);
  CHECK_EQ(ModeFromProperty("auto", &bad), kModeAuto);
  CHECK(!bad);
  for (const char* v : {"1", "Record", "replay ", "rec", "autoo", "on"}) {
    CHECK_EQ(ModeFromProperty(v, &bad), kModeOff);
    CHECK(bad);
  }
  CHECK(strcmp(ModeName(kModeReplay), "replay") == 0);
}

PT_TEST(numbers_and_switches) {
  CHECK_EQ(IntFromProperty(nullptr, 5, 0, 19), 5);
  CHECK_EQ(IntFromProperty("", 5, 0, 19), 5);
  CHECK_EQ(IntFromProperty("-1", 5, 0, 19), 5);
  CHECK_EQ(IntFromProperty("7x", 5, 0, 19), 5);
  CHECK_EQ(IntFromProperty("25", 5, 0, 19), 19);
  CHECK_EQ(IntFromProperty("0", 2, 1, 4), 1);
  CHECK_EQ(IntFromProperty("3", 2, 1, 4), 3);
  CHECK_EQ(IntFromProperty("99999999999", 2, 1, 4), 2);
  CHECK(IsNotZero(nullptr));
  CHECK(IsNotZero(""));
  CHECK(IsNotZero("1"));
  CHECK(IsNotZero("00"));
  CHECK(!IsNotZero("0"));
  CHECK_EQ(DefaultThreads(2), 1);
  CHECK_EQ(DefaultThreads(3), 1);
  CHECK_EQ(DefaultThreads(4), 2);
  CHECK_EQ(DefaultThreads(16), 2);
  CHECK_EQ(DefaultThreads(-1), 1);
}

PT_TEST(package_list) {
  CHECK(OnList("com.hypergryph.arknights", "com.hypergryph.arknights"));
  CHECK(OnList("a.b,com.hypergryph.arknights,c.d", "com.hypergryph.arknights"));
  CHECK(!OnList("com.hypergryph.arknights.bilibili", "com.hypergryph.arknights"));
  CHECK(!OnList("com.hypergryph.arknights", "com.hypergryph"));
  CHECK(!OnList("", "a.b"));
  CHECK(!OnList("a.b", ""));
  CHECK(!OnList(nullptr, "a.b"));
  CHECK(OnList("a.b,", "a.b"));
}

PT_TEST(manifest_name) {
  char out[64];
  CHECK(ManifestName("com.hypergryph.arknights", out, sizeof(out)));
  CHECK(strcmp(out, "com.hypergryph.arknights.ptm") == 0);
  CHECK(ManifestName("com.example:remote", out, sizeof(out)));
  CHECK(strcmp(out, "com.example_remote.ptm") == 0);
  CHECK(ManifestName("../../etc", out, sizeof(out)));
  CHECK(strchr(out, '/') == nullptr);
  CHECK(out[0] != '.');
  CHECK(ManifestName("..", out, sizeof(out)));
  CHECK(strcmp(out, "_..ptm") == 0);
  CHECK(!ManifestName("", out, sizeof(out)));
  CHECK(!ManifestName(nullptr, out, sizeof(out)));
  CHECK(!ManifestName("0123456789012345678901234567890123456789012345678901234567890", out, sizeof(out)));
}

// The merged run on the device: the control thread started 28 ms after initialize(),
// while cmdline still said "zygote64", and every process of the package (main,
// :GP7Service, :GP7Worker, :pushcore) would have written zygote64.ptm.
PT_TEST(process_name) {
  const char* pkg = "com.hypergryph.arknights";
  char out[224];
  // Still zygote's, or ART's placeholder: not yet.
  for (const char* early : {"zygote64", "zygote", "usap64", "<pre-initialized>", "", "app_process64"}) {
    CHECK(NotNamedYet(early, "zygote64"));
    CHECK(!ProcessNameFor(pkg, early, "zygote64", out, sizeof(out)));
  }
  CHECK(NotNamedYet("main_zygote", "main_zygote"));  // whatever zygote itself was called
  CHECK(!NotNamedYet("main_zygote", "zygote64"));
  CHECK(NotNamedYet(nullptr, nullptr));
  CHECK(!NotNamedYet(pkg, nullptr));
  // Named: the package from initialize() is the base.
  CHECK(ProcessNameFor(pkg, pkg, "zygote64", out, sizeof(out)));
  CHECK(strcmp(out, pkg) == 0);
  CHECK(ProcessNameFor(pkg, "com.hypergryph.arknights:GP7Service", "zygote64", out, sizeof(out)));
  CHECK(strcmp(out, "com.hypergryph.arknights:GP7Service") == 0);
  CHECK(ProcessNameFor(pkg, "com.other.app", "", out, sizeof(out)));
  CHECK(strcmp(out, "com.hypergryph.arknights:com.other.app") == 0);
  CHECK(ProcessNameFor(pkg, "com.hypergryph.arknights.remote", "", out, sizeof(out)));
  CHECK(strcmp(out, "com.hypergryph.arknights:com.hypergryph.arknights.remote") == 0);
  // Does not fit, or no package.
  char small[25];
  CHECK(ProcessNameFor(pkg, pkg, "", small, sizeof(small)));
  CHECK(!ProcessNameFor(pkg, "com.hypergryph.arknights:x", "", small, sizeof(small)));
  CHECK(!ProcessNameFor(pkg, "other", "", small, sizeof(small)));
  CHECK(!ProcessNameFor("", pkg, "", out, sizeof(out)));
  CHECK(!ProcessNameFor(nullptr, pkg, "", out, sizeof(out)));
  // Every process of the package gets a file of its own, none is zygote's.
  std::vector<std::string> files;
  for (const char* p : {"com.hypergryph.arknights", "com.hypergryph.arknights:GP7Service",
                        "com.hypergryph.arknights:GP7Worker", "com.hypergryph.arknights:pushcore"}) {
    char file[224];
    CHECK(ProcessNameFor(pkg, p, "zygote64", out, sizeof(out)));
    CHECK(ManifestName(out, file, sizeof(file)));
    CHECK(strncmp(file, pkg, strlen(pkg)) == 0);
    for (const std::string& f : files) CHECK(f != file);
    files.push_back(file);
  }
  CHECK(files[0] == "com.hypergryph.arknights.ptm");
  CHECK(files[1] == "com.hypergryph.arknights_GP7Service.ptm");
}

namespace {

std::vector<uint8_t> ReadFile(const std::string& path) {
  std::vector<uint8_t> b;
  FILE* f = fopen(path.c_str(), "rb");
  if (f == nullptr) return b;
  uint8_t buf[65536];
  size_t n;
  while ((n = fread(buf, 1, sizeof(buf), f)) > 0) b.insert(b.end(), buf, buf + n);
  fclose(f);
  return b;
}

// vaddr -> bytes through the file's PT_LOADs (as the loaded image would have them).
const uint8_t* At(const std::vector<uint8_t>& file, uint32_t vaddr, uint32_t len) {
  uint64_t phoff;
  uint16_t phnum;
  memcpy(&phoff, &file[32], 8);
  memcpy(&phnum, &file[56], 2);
  for (int i = 0; i < phnum; ++i) {
    uint32_t type;
    uint64_t off, va, fsz;
    memcpy(&type, &file[phoff + i * 56], 4);
    memcpy(&off, &file[phoff + i * 56 + 8], 8);
    memcpy(&va, &file[phoff + i * 56 + 16], 8);
    memcpy(&fsz, &file[phoff + i * 56 + 32], 8);
    if (type == 1 && vaddr >= va && vaddr + len <= va + fsz) return &file[off + (vaddr - va)];
  }
  return nullptr;
}

}  // namespace

PT_TEST(probes_on_the_real_translators) {
  const char* list = getenv("MODAVD_PT_TRANSLATORS");
  if (list == nullptr || list[0] == '\0') SKIP("MODAVD_PT_TRANSLATORS not set");
  std::string s(list);
  int files = 0;
  for (size_t at = 0; at <= s.size();) {
    size_t semi = s.find(';', at);
    if (semi == std::string::npos) semi = s.size();
    std::string path = s.substr(at, semi - at);
    at = semi + 1;
    if (path.empty()) continue;
    const size_t eq = path.find('=');
    if (eq != std::string::npos) path = path.substr(eq + 1);
    std::vector<uint8_t> file = ReadFile(path);
    CHECK(!file.empty());
    if (file.empty()) continue;
    ++files;
    uint32_t failed_at = 0;
    const char* failed = CheckPtLayout([&](uint32_t v, uint32_t n) { return At(file, v, n); }, &failed_at);
    CHECK(failed == nullptr);
    if (failed != nullptr) printf("    %s: %s at 0x%x\n", path.c_str(), failed, failed_at);
    // Any one byte changed in any probed range is caught.
    for (const PtProbe& p : kPtProbes) {
      std::vector<uint8_t> copy = file;
      uint8_t* b = const_cast<uint8_t*>(At(copy, p.vaddr, p.len));
      b[p.len / 2] ^= 0x01;
      uint32_t where = 0;
      const char* what = CheckPtLayout([&](uint32_t v, uint32_t n) { return At(copy, v, n); }, &where);
      CHECK(what != nullptr && where == p.vaddr);
    }
  }
  CHECK(files > 0);
  printf("    %d translator files checked\n", files);
}

int main() { return pt_test::RunAll("config_test"); }
