// Copyright 2026 qiyinxi
// SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)
//
// Host test of bridge/nbshim/jni/flag_edit.h (ModAVD/ModAVD#488).  No framework: any
// C++17 compiler, exit code 0 when every case passes.
//
//   g++ -std=c++17 -Wall -Wextra -Werror -I bridge/nbshim/jni bridge/nbshim/test/flag_edit_test.cc -o flag_edit_test
//   ./flag_edit_test

#include <stdio.h>
#include <string.h>

#include <initializer_list>

#include "flag_edit.h"

namespace {

int g_failures = 0;

void ExpectDrop(const char* flags, bool want_dropped, const char* want_out, size_t cap = 256) {
  char out[256];
  memset(out, 'x', sizeof(out));
  const bool dropped = modavd_nb::DropFlag(flags, "accurate-sigsegv", out, cap);
  if (dropped != want_dropped || strcmp(out, want_out) != 0) {
    printf("FAIL DropFlag(\"%s\", cap %zu) = %d \"%s\", want %d \"%s\"\n", flags != nullptr ? flags : "(null)",
           cap, dropped ? 1 : 0, out, want_dropped ? 1 : 0, want_out);
    ++g_failures;
  }
}

void ExpectName(const char* pkg, size_t cap, bool want_ok, const char* want) {
  char out[64];
  const bool ok = modavd_nb::PropertyNameFor("modavd.ndk.nosigsegv.", pkg, out, cap);
  if (ok != want_ok || strcmp(out, want) != 0) {
    printf("FAIL PropertyNameFor(\"%s\", cap %zu) = %d \"%s\", want %d \"%s\"\n", pkg != nullptr ? pkg : "(null)", cap,
           ok ? 1 : 0, out, want_ok ? 1 : 0, want);
    ++g_failures;
  }
}

// PackageFromPrivateDir into the shim's own buffer size.
void ExpectPkg(const char* dir, bool want_ok, const char* want) {
  char out[modavd_nb::kPackageCap];
  memset(out, 'x', sizeof(out));
  const bool ok = modavd_nb::PackageFromPrivateDir(dir, out, sizeof(out));
  if (ok != want_ok || strcmp(out, want) != 0) {
    printf("FAIL PackageFromPrivateDir(\"%.60s...\") = %d \"%.60s...\", want %d \"%.60s...\"\n",
           dir != nullptr ? dir : "(null)", ok ? 1 : 0, out, want_ok ? 1 : 0, want);
    ++g_failures;
  }
}

}  // namespace

int main() {
  // the image's value: nothing left, which the translator reads as "no flags"
  ExpectDrop("accurate-sigsegv", true, "");
  // the other flags stay, in their order
  ExpectDrop("accurate-sigsegv,top-byte-ignore", true, "top-byte-ignore");
  ExpectDrop("top-byte-ignore,accurate-sigsegv", true, "top-byte-ignore");
  ExpectDrop("disable-reg-map,accurate-sigsegv,top-byte-ignore", true, "disable-reg-map,top-byte-ignore");
  // twice, empty tokens: all of it gone, no stray commas
  ExpectDrop("accurate-sigsegv,,accurate-sigsegv", true, "");
  ExpectDrop(",accurate-sigsegv,top-byte-ignore,", true, "top-byte-ignore");
  // not there: false, the caller leaves the translator's own value alone
  ExpectDrop("", false, "");
  ExpectDrop("top-byte-ignore", false, "");
  ExpectDrop("enable-disjoint-regions-translation", false, "");
  ExpectDrop(nullptr, false, "");
  // whole tokens only, as written: no prefix, suffix or padded match
  ExpectDrop("accurate-sigsegv2", false, "");
  ExpectDrop("xaccurate-sigsegv", false, "");
  ExpectDrop("accurate-sigsegv ", false, "");
  ExpectDrop("accurate", false, "");
  // the result must fit: "top-byte-ignore" is 15 bytes, 16 with its NUL
  ExpectDrop("accurate-sigsegv,top-byte-ignore", true, "top-byte-ignore", 16);
  ExpectDrop("accurate-sigsegv,top-byte-ignore", false, "", 15);
  ExpectDrop("accurate-sigsegv", true, "", 1);
  {
    char out[4] = "abc";
    if (modavd_nb::DropFlag("accurate-sigsegv", "accurate-sigsegv", out, 0) || strcmp(out, "abc") != 0) {
      printf("FAIL DropFlag with cap 0 wrote or returned true\n");
      ++g_failures;
    }
    if (modavd_nb::DropFlag("accurate-sigsegv", "", out, sizeof(out)) || out[0] != '\0') {
      printf("FAIL DropFlag with an empty flag\n");
      ++g_failures;
    }
  }

  ExpectName("com.hypergryph.arknights", 64, true, "modavd.ndk.nosigsegv.com.hypergryph.arknights");
  // 21 bytes of prefix + 3 + NUL
  ExpectName("a.b", 25, true, "modavd.ndk.nosigsegv.a.b");
  ExpectName("a.b", 24, false, "");
  ExpectName("", 64, false, "");
  ExpectName(nullptr, 64, false, "");

  // ---- the package out of initialize()'s private_dir (ModAVD/ModAVD#515) ----------
  ExpectPkg("/data/user/0/com.hypergryph.arknights/code_cache", true, "com.hypergryph.arknights");
  ExpectPkg("/data/user/10/com.a.b/code_cache//", true, "com.a.b");
  ExpectPkg("/data/user/0/com.a.b/cache", false, "");
  ExpectPkg("/data/user/0/nodot/code_cache", false, "");
  ExpectPkg("/data/user/0/com.a-b/code_cache", false, "");
  ExpectPkg("/data/user/0//code_cache", false, "");
  ExpectPkg("/code_cache", false, "");
  ExpectPkg(nullptr, false, "");
  // long packages: 121 (the manager's longest), 223 (Android's), 255 (the gate's) fit
  // the shim's buffer; 128 bytes used to drop the 128-character one and longer
  for (size_t len : {static_cast<size_t>(121), static_cast<size_t>(127), static_cast<size_t>(128),
                     static_cast<size_t>(223), modavd_nb::kPackageCap - 1}) {
    char pkg[300];
    memset(pkg, 'p', len);
    pkg[0] = 'c';
    pkg[1] = '.';
    pkg[len] = '\0';
    char dir[400];
    snprintf(dir, sizeof(dir), "/data/user/0/%s/code_cache", pkg);
    ExpectPkg(dir, true, pkg);
    // and the per-package property name built from it fits too
    char name[sizeof("modavd.ndk.nosigsegv.") + modavd_nb::kPackageCap];
    if (!modavd_nb::PropertyNameFor("modavd.ndk.nosigsegv.", pkg, name, sizeof(name))) {
      printf("FAIL PropertyNameFor for a %zu-character package\n", len);
      ++g_failures;
    }
  }
  // one past the buffer: refused whole (no cut-off name), the caller keeps today's path
  {
    char pkg[300];
    memset(pkg, 'p', modavd_nb::kPackageCap);
    pkg[0] = 'c';
    pkg[1] = '.';
    pkg[modavd_nb::kPackageCap] = '\0';
    char dir[400];
    snprintf(dir, sizeof(dir), "/data/user/0/%s/code_cache", pkg);
    ExpectPkg(dir, false, "");
  }

  if (g_failures != 0) {
    printf("%d failure(s)\n", g_failures);
    return 1;
  }
  printf("flag_edit: all passed\n");
  return 0;
}
