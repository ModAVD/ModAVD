// Copyright 2026 qiyinxi
// SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)
//
// Host test of bridge/companion/jni/gate_list.h: the execution bridge's built-in
// package list, how a process name is matched against a list, and which of the three
// sources (modavd.gate.target, the manager's modavd.gate.on.<package>, the built-in
// list) decides, with a fake property getter. No framework: any C++17 compiler, exit
// code 0 when every case passes.
//
//   g++ -std=c++17 -Wall -Wextra -Werror -I bridge/companion/jni bridge/companion/test/gate_list_test.cc -o gate_list_test
//   ./gate_list_test

#include <stdio.h>
#include <string.h>

#include <initializer_list>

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

// --- a fake __system_property_get -------------------------------------------------

struct FakeProp {
  char name[512];
  char value[128];
};
FakeProp g_props[16];
int g_prop_count = 0;
// Every name the code under test asked for, in order, for the cases that check which
// properties a decision looks at.
char g_asked[16][512];
int g_asked_count = 0;

void ClearProps() {
  g_prop_count = 0;
  g_asked_count = 0;
}

void SetProp(const char* name, const char* value) {
  if (g_prop_count >= 16 || strlen(name) >= sizeof(g_props[0].name) ||
      strlen(value) >= sizeof(g_props[0].value)) {
    printf("FAIL test setup: SetProp(%s)\n", name);
    ++g_failures;
    return;
  }
  strcpy(g_props[g_prop_count].name, name);
  strcpy(g_props[g_prop_count].value, value);
  ++g_prop_count;
}

// Same contract as Bionic's: at most PROP_VALUE_MAX bytes including the NUL (a longer
// value is cut), the length as the return value, 0 and "" when not set.
int FakeGet(const char* name, char* value) {
  if (g_asked_count < 16) {
    snprintf(g_asked[g_asked_count], sizeof(g_asked[0]), "%s", name);
    ++g_asked_count;
  }
  for (int i = 0; i < g_prop_count; ++i) {
    if (strcmp(g_props[i].name, name) == 0) {
      const size_t n = strnlen(g_props[i].value, modavd_gate::kPropValueMax - 1);
      memcpy(value, g_props[i].value, n);
      value[n] = '\0';
      return static_cast<int>(n);
    }
  }
  value[0] = '\0';
  return 0;
}

bool Asked(const char* name) {
  for (int i = 0; i < g_asked_count; ++i) {
    if (strcmp(g_asked[i], name) == 0) return true;
  }
  return false;
}

void ExpectDecision(const char* name, bool want, modavd_gate::GateSource want_source,
                    int line) {
  const modavd_gate::GateDecision d = modavd_gate::DecideGate(&FakeGet, name);
  if (d.match != want || d.source != want_source) {
    printf("FAIL line %d: DecideGate(\"%s\") = %d/%s, want %d/%s\n", line,
           name != nullptr ? name : "(null)", d.match ? 1 : 0, modavd_gate::GateSourceName(d.source),
           want ? 1 : 0, modavd_gate::GateSourceName(want_source));
    ++g_failures;
  }
}
#define EXPECT_DECISION(name, want, source) \
  ExpectDecision(name, want, modavd_gate::GateSource::source, __LINE__)

void CheckLine(bool ok, const char* what, int line) {
  if (!ok) {
    printf("FAIL line %d: %s\n", line, what);
    ++g_failures;
  }
}
#define CHECK(ok) CheckLine(ok, #ok, __LINE__)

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
  // It is longer than any property value could be — and than the 256-byte buffer it was
  // once copied into — and is matched in place, so it has no length cap.
  Check(sizeof(modavd_gate::kDefaultGateTargets) > 256, "built-in list expected to exceed the old 256 bytes");
  Check(strlen(modavd_gate::kDefaultGateTargets) + 1 == sizeof(modavd_gate::kDefaultGateTargets),
        "built-in list has an embedded NUL");

  // Every package, each of its sub-processes and its app-zygote. The last entry
  // matters most: it is the one a cut-short list would lose first.
  for (const char* pkg : kAll) {
    char name[128];
    ExpectDefault(pkg, true);
    snprintf(name, sizeof(name), "%s:remote", pkg);
    ExpectDefault(name, true);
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

  // ---- which source decides (DecideGate) -------------------------------------------
  using modavd_gate::GateDecision;
  using modavd_gate::DecideGate;
  const char kArk[] = "com.hypergryph.arknights";
  const char kOnArk[] = "modavd.gate.on.com.hypergryph.arknights";

  // 3. Nothing set (not booted by the manager): the built-in list.
  ClearProps();
  EXPECT_DECISION(kArk, true, kBuiltIn);
  EXPECT_DECISION("com.hypergryph.arknights:pushservice", true, kBuiltIn);
  EXPECT_DECISION("com.hypergryph.arknights_zygote", true, kBuiltIn);
  EXPECT_DECISION("com.hypergryph.arknights.bilibili", true, kBuiltIn);
  EXPECT_DECISION("com.netease.onmyoji.vivo", true, kBuiltIn);
  EXPECT_DECISION("com.android.systemui", false, kBuiltIn);
  EXPECT_DECISION("", false, kBuiltIn);
  // The built-in source never looks at a per-package property.
  ClearProps();
  (void)DecideGate(&FakeGet, kArk);
  CHECK(!Asked(kOnArk));
  // The per-package properties alone do nothing without modavd.gate.managed=1.
  ClearProps();
  SetProp(kOnArk, "0");
  SetProp("modavd.gate.on.com.example.app", "1");
  EXPECT_DECISION(kArk, true, kBuiltIn);
  EXPECT_DECISION("com.example.app", false, kBuiltIn);
  // Only "1" turns the managed source on.
  for (const char* v : {"0", "true", "11", "1 ", " 1", "yes"}) {
    ClearProps();
    SetProp("modavd.gate.managed", v);
    SetProp("modavd.gate.on.com.example.app", "1");
    EXPECT_DECISION("com.example.app", false, kBuiltIn);
    EXPECT_DECISION(kArk, true, kBuiltIn);
  }
  // An empty modavd.gate.target counts as unset.
  ClearProps();
  SetProp("modavd.gate.target", "");
  EXPECT_DECISION(kArk, true, kBuiltIn);

  // 2. Managed: exactly the packages whose modavd.gate.on.<package> is "1".
  ClearProps();
  SetProp("modavd.gate.managed", "1");
  // nothing on: not even what the built-in list has
  EXPECT_DECISION(kArk, false, kManaged);
  EXPECT_DECISION("com.netease.onmyoji", false, kManaged);
  SetProp(kOnArk, "1");
  SetProp("modavd.gate.on.com.example.app", "1");
  // main process, sub-process, app zygote — each looked up as the package
  EXPECT_DECISION(kArk, true, kManaged);
  EXPECT_DECISION("com.hypergryph.arknights:pushservice", true, kManaged);
  EXPECT_DECISION("com.hypergryph.arknights:a:b", true, kManaged);
  EXPECT_DECISION("com.hypergryph.arknights_zygote", true, kManaged);
  EXPECT_DECISION("com.example.app", true, kManaged);  // not on the built-in list
  EXPECT_DECISION("com.example.app:remote", true, kManaged);
  // packages that merely start the same way, or are a prefix of a listed one
  EXPECT_DECISION("com.hypergryph.arknights.bilibili", false, kManaged);
  EXPECT_DECISION("com.hypergryph.arknights.bilibili:remote", false, kManaged);
  EXPECT_DECISION("com.hypergryph.arknights.bilibili_zygote", false, kManaged);
  EXPECT_DECISION("com.hypergryph.arknightsx", false, kManaged);
  EXPECT_DECISION("com.hypergryph.arknight", false, kManaged);
  EXPECT_DECISION("com.hypergryph", false, kManaged);
  EXPECT_DECISION("com.example.ap", false, kManaged);
  EXPECT_DECISION("com.example.app2", false, kManaged);
  EXPECT_DECISION("com.hypergryph.arknights_zygote2", false, kManaged);
  EXPECT_DECISION("com.hypergryph.arknights_zygote:sub", false, kManaged);
  EXPECT_DECISION("com.hypergryph.arknights_zygote_zygote", false, kManaged);
  // no package to look up
  EXPECT_DECISION("", false, kManaged);
  EXPECT_DECISION(":sub", false, kManaged);
  EXPECT_DECISION("_zygote", false, kManaged);
  // the sub-process is looked up as its package, not as the whole name
  ClearProps();
  SetProp("modavd.gate.managed", "1");
  SetProp(kOnArk, "1");
  {
    const GateDecision d = DecideGate(&FakeGet, "com.hypergryph.arknights:pushservice");
    CHECK(d.match);
    CHECK(strcmp(d.prop, kOnArk) == 0);
    CHECK(strcmp(d.value, "1") == 0);
    CHECK(!Asked("modavd.gate.on.com.hypergryph.arknights:pushservice"));
  }
  {
    const GateDecision d = DecideGate(&FakeGet, "com.hypergryph.arknights_zygote");
    CHECK(d.match);
    CHECK(strcmp(d.prop, kOnArk) == 0);
  }
  {
    const GateDecision d = DecideGate(&FakeGet, "com.example.other");
    CHECK(!d.match);
    CHECK(strcmp(d.prop, "modavd.gate.on.com.example.other") == 0);
    CHECK(d.value[0] == '\0');
  }
  // any value but "1" is off
  for (const char* v : {"0", "true", "11", "1 ", " 1", "on"}) {
    ClearProps();
    SetProp("modavd.gate.managed", "1");
    SetProp(kOnArk, v);
    EXPECT_DECISION(kArk, false, kManaged);
    EXPECT_DECISION("com.hypergryph.arknights:pushservice", false, kManaged);
  }
  // official on, bilibili off, and the other way round
  ClearProps();
  SetProp("modavd.gate.managed", "1");
  SetProp("modavd.gate.on.com.hypergryph.arknights.bilibili", "1");
  EXPECT_DECISION("com.hypergryph.arknights.bilibili", true, kManaged);
  EXPECT_DECISION("com.hypergryph.arknights.bilibili_zygote", true, kManaged);
  EXPECT_DECISION(kArk, false, kManaged);
  EXPECT_DECISION("com.hypergryph.arknights_zygote", false, kManaged);
  // a package whose own name ends in "_zygote": its main process and its app zygote
  ClearProps();
  SetProp("modavd.gate.managed", "1");
  SetProp("modavd.gate.on.com.x_zygote", "1");
  EXPECT_DECISION("com.x_zygote", true, kManaged);
  EXPECT_DECISION("com.x_zygote:sub", true, kManaged);
  EXPECT_DECISION("com.x_zygote_zygote", true, kManaged);
  EXPECT_DECISION("com.x", false, kManaged);
  // ... and the other way round: com.x on says nothing about package com.x_zygote's
  // sub-processes (a list entry "com.x" does not match them either)
  ClearProps();
  SetProp("modavd.gate.managed", "1");
  SetProp("modavd.gate.on.com.x", "1");
  EXPECT_DECISION("com.x_zygote", true, kManaged);
  EXPECT_DECISION("com.x_zygote:sub", false, kManaged);
  Expect("com.x", "com.x_zygote:sub", false);
  // package names well past the 91 bytes a property VALUE holds: the name has no such cap
  {
    char pkg[201];
    memset(pkg, 'a', 200);
    pkg[0] = 'c';
    pkg[1] = '.';
    pkg[200] = '\0';
    char prop[256];
    snprintf(prop, sizeof(prop), "modavd.gate.on.%s", pkg);
    ClearProps();
    SetProp("modavd.gate.managed", "1");
    SetProp(prop, "1");
    EXPECT_DECISION(pkg, true, kManaged);
    char sub[256];
    snprintf(sub, sizeof(sub), "%s:remote", pkg);
    EXPECT_DECISION(sub, true, kManaged);
    snprintf(sub, sizeof(sub), "%s_zygote", pkg);
    EXPECT_DECISION(sub, true, kManaged);
    pkg[199] = '\0';  // one shorter: a different package
    EXPECT_DECISION(pkg, false, kManaged);
  }
  // longer than kMaxPackageLen: off, and nothing past the buffer is written
  {
    char pkg[modavd_gate::kMaxPackageLen + 2];
    memset(pkg, 'b', sizeof(pkg) - 1);
    pkg[sizeof(pkg) - 1] = '\0';
    ClearProps();
    SetProp("modavd.gate.managed", "1");
    const GateDecision d = DecideGate(&FakeGet, pkg);
    CHECK(!d.match);
    CHECK(d.prop[0] == '\0');
    pkg[modavd_gate::kMaxPackageLen] = '\0';  // exactly the longest: looked up
    const GateDecision e = DecideGate(&FakeGet, pkg);
    CHECK(!e.match);
    CHECK(strlen(e.prop) == sizeof(modavd_gate::kGateOnPrefix) - 1 + modavd_gate::kMaxPackageLen);
  }

  // 1. modavd.gate.target set: replaces both of the others.
  ClearProps();
  SetProp("modavd.gate.target", "com.example.app");
  EXPECT_DECISION("com.example.app", true, kOverride);
  EXPECT_DECISION("com.example.app:remote", true, kOverride);
  EXPECT_DECISION("com.example.app_zygote", true, kOverride);
  EXPECT_DECISION(kArk, false, kOverride);  // on the built-in list, not on the override
  ClearProps();
  SetProp("modavd.gate.target", "none");
  EXPECT_DECISION(kArk, false, kOverride);
  EXPECT_DECISION("com.netease.onmyoji", false, kOverride);
  // ... the managed source included: the kill switch beats the manager
  ClearProps();
  SetProp("modavd.gate.target", "none");
  SetProp("modavd.gate.managed", "1");
  SetProp(kOnArk, "1");
  EXPECT_DECISION(kArk, false, kOverride);
  CHECK(!Asked(kOnArk));
  ClearProps();
  SetProp("modavd.gate.target", "com.example.app,com.hypergryph.arknights.bilibili");
  SetProp("modavd.gate.managed", "1");
  SetProp(kOnArk, "1");
  EXPECT_DECISION(kArk, false, kOverride);
  EXPECT_DECISION("com.hypergryph.arknights.bilibili", true, kOverride);
  {
    const GateDecision d = DecideGate(&FakeGet, kArk);
    CHECK(strcmp(d.list, "com.example.app,com.hypergryph.arknights.bilibili") == 0);
  }
  // a value longer than 91 characters is cut where Bionic cuts it
  ClearProps();
  SetProp("modavd.gate.target",
          "com.example.aaaaaaa,com.example.bbbbbbb,com.example.ccccccc,com.example.ddddddd,com.lastone,com.cutoff");
  EXPECT_DECISION("com.lastone", true, kOverride);
  EXPECT_DECISION("com.cutoff", false, kOverride);

  // A null getter or name is "not on the list".
  ClearProps();
  CHECK(!DecideGate(nullptr, kArk).match);
  CHECK(!DecideGate(&FakeGet, nullptr).match);

  if (g_failures != 0) {
    printf("%d failure(s)\n", g_failures);
    return 1;
  }
  printf("gate_list: all passed\n");
  return 0;
}
