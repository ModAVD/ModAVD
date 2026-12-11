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

  if (g_failures != 0) {
    printf("%d failure(s)\n", g_failures);
    return 1;
  }
  printf("flag_edit: all passed\n");
  return 0;
}
