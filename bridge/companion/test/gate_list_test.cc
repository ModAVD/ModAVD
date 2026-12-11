// Copyright 2026 qiyinxi
// SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)
//
// Host test of bridge/companion/jni/gate_list.h: the execution bridge's built-in
// package list and how a process name is matched against a list. No framework: any
// C++17 compiler, exit code 0 when every case passes.
//
//   g++ -std=c++17 -Wall -Wextra -Werror -I bridge/companion/jni bridge/companion/test/gate_list_test.cc -o gate_list_test
//   ./gate_list_test

#include <stdio.h>
#include <string.h>

#include "gate_list.h"

namespace {

int g_failures = 0;

void Expect(const char* list, const char* name, bool want) {
  const bool got = modavd_gate::GateListMatches(list, name);
  if (got != want) {
    printf("FAIL GateListMatches(\"%s\", \"%s\") = %d, want %d\n", list != nullptr ? list : "(null)",
           name != nullptr ? name : "(null)", got ? 1 : 0, want ? 1 : 0);
    ++g_failures;
  }
}

void ExpectDefault(const char* name, bool want) { Expect(modavd_gate::kDefaultGateTargets, name, want); }

void Check(bool ok, const char* what) {
  if (!ok) {
    printf("FAIL %s\n", what);
    ++g_failures;
  }
}

// The built-in list as the companion uses it: copied whole into a kGateListCap
// buffer that a property read could have dirtied first (OnGateList).
void ExpectFromBuffer(const char* name, bool want) {
  char target[modavd_gate::kGateListCap];
  memset(target, 'x', sizeof(target));
  memcpy(target, modavd_gate::kDefaultGateTargets, sizeof(modavd_gate::kDefaultGateTargets));
  Expect(target, name, want);
}

}  // namespace

int main() {
  const char* const kAll[] = {
      "com.netease.onmyoji",
      "com.netease.onmyoji.wyzymnqsd_cps",
      "com.netease.onmyoji.bili",
      "com.netease.onmyoji.huawei",
      "com.netease.onmyoji.nearme.gamecenter",
      "com.netease.onmyoji.vivo",
      "com.tencent.tmgp.yys.zqb",
      "com.lingxigames.yuan.cn",
      "com.hypergryph.arknights",
      "com.hypergryph.arknights.bilibili",
  };

  // The list is exactly these ten entries, in this order, with no empty one.
  {
    char joined[1024] = "";
    for (const char* pkg : kAll) {
      if (joined[0] != '\0') strcat(joined, ",");
      strcat(joined, pkg);
    }
    Check(strcmp(joined, modavd_gate::kDefaultGateTargets) == 0, "built-in list is not the ten expected packages");
  }
  // It no longer fits the old 256-byte buffers (the reason they grew), it fits the new
  // ones, and so does any property value.
  Check(sizeof(modavd_gate::kDefaultGateTargets) > 256, "built-in list expected to exceed the old 256 bytes");
  Check(sizeof(modavd_gate::kDefaultGateTargets) <= modavd_gate::kGateListCap, "built-in list does not fit");
  Check(modavd_gate::kPropValueMax <= modavd_gate::kGateListCap, "a property value does not fit");
  Check(strlen(modavd_gate::kDefaultGateTargets) + 1 == sizeof(modavd_gate::kDefaultGateTargets),
        "built-in list has an embedded NUL");

  // Every package, each of its sub-processes and its app-zygote: from the constant and
  // from a buffer. The last entry matters most: a truncated copy loses it first.
  for (const char* pkg : kAll) {
    char name[128];
    ExpectDefault(pkg, true);
    ExpectFromBuffer(pkg, true);
    snprintf(name, sizeof(name), "%s:remote", pkg);
    ExpectDefault(name, true);
    ExpectFromBuffer(name, true);
    snprintf(name, sizeof(name), "%s_zygote", pkg);
    ExpectDefault(name, true);
    // Neither a longer name nor a shorter one.
    snprintf(name, sizeof(name), "%sx", pkg);
    ExpectDefault(name, false);
    snprintf(name, sizeof(name), "%s_zygote2", pkg);
    ExpectDefault(name, false);
    snprintf(name, sizeof(name), "%.*s", static_cast<int>(strlen(pkg) - 1), pkg);
    ExpectDefault(name, false);
  }
  ExpectDefault("com.netease.onmyoji:PushService", true);
  ExpectDefault("com.hypergryph.arknights:pushservice", true);
  ExpectDefault("com.hypergryph.arknights.bilibili:remote", true);

  // Arknights: official and bilibili are separate entries; nothing else of the
  // publisher's, and not another channel's package that merely starts the same way.
  ExpectDefault("com.hypergryph.arknights.bilibili2", false);
  ExpectDefault("com.hypergryph.arknights.huawei", false);
  ExpectDefault("com.hypergryph.arknight", false);
  ExpectDefault("com.hypergryph", false);
  ExpectDefault("com.hypergryph.endfield", false);
  // only the bilibili entry makes the bilibili package match
  Expect("com.hypergryph.arknights", "com.hypergryph.arknights.bilibili", false);
  Expect("com.hypergryph.arknights.bilibili", "com.hypergryph.arknights", false);

  // Not on the list: other apps, the zygotes, nothing.
  ExpectDefault("com.netease.onmyoji.foo", false);
  ExpectDefault("com.android.systemui", false);
  ExpectDefault("zygote64", false);
  ExpectDefault("", false);
  ExpectDefault(nullptr, false);

  // modavd.gate.target replaces the list: "none" is the kill switch.
  Expect("none", "com.hypergryph.arknights", false);
  Expect("none", "com.netease.onmyoji", false);
  Expect("com.hypergryph.arknights", "com.hypergryph.arknights", true);
  Expect("com.hypergryph.arknights", "com.netease.onmyoji", false);
  // empty entries are skipped, nothing is trimmed
  Expect(",,com.a.b,,", "com.a.b", true);
  Expect(",", "com.a.b", false);
  // an empty entry is not a package named "": it matches no name at all
  Expect(",com.a.b", "", false);
  Expect("com.a.b,,", "_zygote", false);
  Expect(",", ":sub", false);
  Expect("", "com.a.b", false);
  Expect(" com.a.b", "com.a.b", false);
  Expect(nullptr, "com.a.b", false);
  // a property value at its longest (91 characters): its last entry still matches
  {
    char prop[modavd_gate::kPropValueMax];
    memset(prop, 0, sizeof(prop));
    // 4 * 20 + 11 = 91 characters
    strcpy(prop, "com.example.aaaaaaa,com.example.bbbbbbb,com.example.ccccccc,com.example.ddddddd,com.lastone");
    Check(strlen(prop) == modavd_gate::kPropValueMax - 1, "test property is not 91 characters");
    Expect(prop, "com.lastone", true);
    Expect(prop, "com.example.ccccccc:sub", true);
    Expect(prop, "com.hypergryph.arknights", false);
  }

  if (g_failures != 0) {
    printf("%d failure(s)\n", g_failures);
    return 1;
  }
  printf("gate_list: all passed\n");
  return 0;
}
