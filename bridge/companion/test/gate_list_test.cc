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

// --- a fake /proc/self/cmdline for ReadProcName ------------------------------------

struct FakeCmdline {
  const char* data;
  size_t len;
  size_t pos;
  size_t chunk;  // at most this many bytes per read, like a short read; 0 = no limit
  bool fail;     // read() returns -1
};

long FakeRead(void* ctx, char* buf, size_t n) {
  FakeCmdline* f = static_cast<FakeCmdline*>(ctx);
  if (f->fail) return -1;
  size_t k = f->len - f->pos;
  if (k > n) k = n;
  if (f->chunk != 0 && k > f->chunk) k = f->chunk;
  memcpy(buf, f->data + f->pos, k);
  f->pos += k;
  return static_cast<long>(k);
}

// Reads `len` bytes of cmdline through ReadProcName into a kProcNameCap buffer (the
// companion's), `chunk` bytes per read.
modavd_gate::ProcNameRead ReadName(const char* data, size_t len, size_t chunk, char* out,
                                   size_t cap = modavd_gate::kProcNameCap) {
  FakeCmdline f = {data, len, 0, chunk, false};
  return modavd_gate::ReadProcName(&FakeRead, &f, out, cap);
}

// argv[0] = `name` (plus the NUL and a second argument, as a real cmdline has), read
// the way the companion reads it, then decided: what IsTargetProcess does with a
// readable name. A cut-off name (kTruncated) is not matched at all, so "not a target".
bool TargetFromCmdline(const char* name, size_t chunk, modavd_gate::ProcNameRead* how) {
  char data[1024];
  const size_t n = strlen(name);
  memcpy(data, name, n + 1);
  memcpy(data + n + 1, "arg", 4);
  char proc[modavd_gate::kProcNameCap];
  memset(proc, 'x', sizeof(proc));
  const modavd_gate::ProcNameRead r = ReadName(data, n + 5, chunk, proc);
  if (how != nullptr) *how = r;
  if (r != modavd_gate::ProcNameRead::kOk) return false;
  return modavd_gate::DecideGate(&FakeGet, proc).match;
}

void MakePkg(char* out, size_t len, char fill) {
  // "c." then `fill`: a valid-looking package of exactly `len` characters
  memset(out, fill, len);
  out[0] = 'c';
  out[1] = '.';
  out[len] = '\0';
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
  };

  // The list is exactly these eight entries, in this order, with no empty one.
  {
    char joined[1024] = "";
    for (const char* pkg : kAll) {
      if (joined[0] != '\0') strcat(joined, ",");
      strcat(joined, pkg);
    }
    Check(strcmp(joined, modavd_gate::kDefaultGateTargets) == 0, "built-in list is not the eight expected packages");
  }
  // It is longer than any property value could be, and is matched in place: no copy, so
  // no buffer it has to fit.
  Check(sizeof(modavd_gate::kDefaultGateTargets) > modavd_gate::kPropValueMax,
        "built-in list expected to exceed a property value");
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

  // 《明日方舟》 is not on the built-in list (12-11); the manager's list can add it.
  ExpectDefault("com.hypergryph.arknights", false);
  ExpectDefault("com.hypergryph.arknights.bilibili", false);
  ExpectDefault("com.hypergryph.arknights:pushservice", false);
  // a package matches only its own entry, not one that merely starts the same way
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
  const char kYys[] = "com.netease.onmyoji";  // on the built-in list; Arknights is not

  // 3. Nothing set (not booted by the manager): the built-in list.
  ClearProps();
  EXPECT_DECISION(kYys, true, kBuiltIn);
  EXPECT_DECISION("com.netease.onmyoji:PushService", true, kBuiltIn);
  EXPECT_DECISION("com.netease.onmyoji_zygote", true, kBuiltIn);
  EXPECT_DECISION("com.lingxigames.yuan.cn", true, kBuiltIn);
  EXPECT_DECISION(kArk, false, kBuiltIn);
  EXPECT_DECISION("com.hypergryph.arknights.bilibili", false, kBuiltIn);
  EXPECT_DECISION("com.netease.onmyoji.vivo", true, kBuiltIn);
  EXPECT_DECISION("com.android.systemui", false, kBuiltIn);
  EXPECT_DECISION("", false, kBuiltIn);
  // The built-in source never looks at a per-package property.
  ClearProps();
  (void)DecideGate(&FakeGet, kArk);
  CHECK(!Asked(kOnArk));
  // The per-package properties alone do nothing without modavd.gate.managed=1.
  ClearProps();
  SetProp("modavd.gate.on.com.netease.onmyoji", "0");
  SetProp(kOnArk, "1");
  SetProp("modavd.gate.on.com.example.app", "1");
  EXPECT_DECISION(kYys, true, kBuiltIn);
  EXPECT_DECISION(kArk, false, kBuiltIn);
  EXPECT_DECISION("com.example.app", false, kBuiltIn);
  // Only "1" turns the managed source on.
  for (const char* v : {"0", "true", "11", "1 ", " 1", "yes"}) {
    ClearProps();
    SetProp("modavd.gate.managed", v);
    SetProp("modavd.gate.on.com.example.app", "1");
    EXPECT_DECISION("com.example.app", false, kBuiltIn);
    EXPECT_DECISION(kYys, true, kBuiltIn);
  }
  // An empty modavd.gate.target counts as unset.
  ClearProps();
  SetProp("modavd.gate.target", "");
  EXPECT_DECISION(kYys, true, kBuiltIn);

  // 2. Managed: exactly the packages whose modavd.gate.on.<package> is "1".
  ClearProps();
  SetProp("modavd.gate.managed", "1");
  // nothing on: not even what the built-in list has
  EXPECT_DECISION(kArk, false, kManaged);
  EXPECT_DECISION("com.lingxigames.yuan.cn", false, kManaged);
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
  EXPECT_DECISION(kYys, false, kOverride);  // on the built-in list, not on the override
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

  // ---- the process name as the companion reads it (ModAVD/ModAVD#515) --------------
  // From /proc/self/cmdline into the companion's buffer, then decided. Before the fix
  // the buffer was 128 bytes and a 121-byte package's "_zygote" was cut off.
  using modavd_gate::ProcNameRead;
  using modavd_gate::kProcNameCap;
  using modavd_gate::kMaxPackageLen;
  CHECK(kProcNameCap == kMaxPackageLen + 7 + 1);
  for (size_t chunk : {static_cast<size_t>(0), static_cast<size_t>(1), static_cast<size_t>(7),
                       static_cast<size_t>(100)}) {
    ProcNameRead how = ProcNameRead::kEmpty;
    // 121 bytes, the longest the manager takes (the reviewer's example), and 223, the
    // longest Android takes, and 255, the longest the gate looks up: each with its
    // main process, a sub-process with a long name, and its app-zygote.
    for (size_t len : {static_cast<size_t>(121), static_cast<size_t>(223), kMaxPackageLen}) {
      char pkg[300];
      MakePkg(pkg, len, 'p');
      char prop[400];
      snprintf(prop, sizeof(prop), "modavd.gate.on.%s", pkg);
      char name[700];
      ClearProps();
      SetProp("modavd.gate.managed", "1");
      SetProp(prop, "1");
      CHECK(TargetFromCmdline(pkg, chunk, &how) && how == ProcNameRead::kOk);
      snprintf(name, sizeof(name), "%s_zygote", pkg);
      CHECK(TargetFromCmdline(name, chunk, &how) && how == ProcNameRead::kOk);
      snprintf(name, sizeof(name), "%s:remote", pkg);
      CHECK(TargetFromCmdline(name, chunk, &how) && how == ProcNameRead::kOk);
      // a sub-process name long enough to be cut off: the package part is whole
      char sub[400];
      memset(sub, 's', 399);
      sub[399] = '\0';
      snprintf(name, sizeof(name), "%s:%s", pkg, sub);
      CHECK(TargetFromCmdline(name, chunk, &how) && how == ProcNameRead::kOk);
      // the package one shorter is a different package, also when read
      pkg[len - 1] = '\0';
      snprintf(name, sizeof(name), "%s_zygote", pkg);
      CHECK(!TargetFromCmdline(name, chunk, &how) && how == ProcNameRead::kOk);
      // the same through a list (override / built-in matching)
      MakePkg(pkg, len, 'p');
      snprintf(name, sizeof(name), "%s_zygote", pkg);
      char proc[kProcNameCap];
      CHECK(ReadName(name, strlen(name) + 1, chunk, proc) == ProcNameRead::kOk);
      CHECK(strcmp(proc, name) == 0);
      Expect(pkg, proc, true);
    }
    // Exactly at the edge: kProcNameCap - 1 characters fit, with or without the NUL the
    // file normally ends in.
    {
      char pkg[300];
      MakePkg(pkg, kMaxPackageLen, 'e');
      char name[400];
      snprintf(name, sizeof(name), "%s_zygote", pkg);
      CHECK(strlen(name) == kProcNameCap - 1);
      char proc[kProcNameCap];
      CHECK(ReadName(name, strlen(name) + 1, chunk, proc) == ProcNameRead::kOk);
      CHECK(strcmp(proc, name) == 0);
      CHECK(ReadName(name, strlen(name), chunk, proc) == ProcNameRead::kOk);  // no NUL, EOF
      CHECK(strcmp(proc, name) == 0);
      // one character more: cut off, so unknown, even though its start is listed
      char longer[500];
      snprintf(longer, sizeof(longer), "%sx", name);
      CHECK(ReadName(longer, strlen(longer) + 1, chunk, proc) == ProcNameRead::kTruncated);
      CHECK(strlen(proc) == kProcNameCap - 1);
      CHECK(ReadName(longer, strlen(longer), chunk, proc) == ProcNameRead::kTruncated);
      ClearProps();
      SetProp("modavd.gate.managed", "1");
      char prop[400];
      snprintf(prop, sizeof(prop), "modavd.gate.on.%s", pkg);
      SetProp(prop, "1");
      CHECK(TargetFromCmdline(name, chunk, &how) && how == ProcNameRead::kOk);
      CHECK(!TargetFromCmdline(longer, chunk, &how) && how == ProcNameRead::kTruncated);
      // a list entry equal to the cut-off start would have matched it: why it is refused
      Expect(name, proc, true);
    }
    // ':' exactly in the last byte that fits: the package part is whole
    {
      char pkg[300];
      MakePkg(pkg, kProcNameCap - 2, 'q');
      char name[400];
      snprintf(name, sizeof(name), "%s:remoteremote", pkg);
      char proc[kProcNameCap];
      CHECK(ReadName(name, strlen(name) + 1, chunk, proc) == ProcNameRead::kOk);
      Expect(pkg, proc, true);
      // and one later: no ':' in the buffer, cut off
      MakePkg(pkg, kProcNameCap - 1, 'q');
      snprintf(name, sizeof(name), "%s:remote", pkg);
      CHECK(ReadName(name, strlen(name) + 1, chunk, proc) == ProcNameRead::kTruncated);
    }
  }
  // The old 128-byte buffer: "<121-byte pkg>_zygote" does not fit, and is now reported
  // as cut off instead of being matched as "<pkg>_zygo".
  {
    char pkg[200];
    MakePkg(pkg, 121, 'p');
    char name[300];
    snprintf(name, sizeof(name), "%s_zygote", pkg);
    char proc[128];
    CHECK(ReadName(name, strlen(name) + 1, 0, proc, sizeof(proc)) == ProcNameRead::kTruncated);
  }
  // Only argv[0], not the arguments after it; nothing readable is kEmpty.
  {
    char proc[kProcNameCap];
    const char two[] = "com.a.b\0--arg";
    CHECK(ReadName(two, sizeof(two), 3, proc) == ProcNameRead::kOk && strcmp(proc, "com.a.b") == 0);
    CHECK(ReadName("", 0, 0, proc) == ProcNameRead::kEmpty && proc[0] == '\0');
    CHECK(ReadName("\0x", 2, 0, proc) == ProcNameRead::kEmpty);
    FakeCmdline bad = {"com.a.b", 7, 0, 0, true};
    CHECK(modavd_gate::ReadProcName(&FakeRead, &bad, proc, sizeof(proc)) == ProcNameRead::kEmpty &&
          proc[0] == '\0');
    CHECK(modavd_gate::ReadProcName(nullptr, &bad, proc, sizeof(proc)) == ProcNameRead::kEmpty);
    CHECK(modavd_gate::ReadProcName(&FakeRead, &bad, nullptr, 10) == ProcNameRead::kEmpty);
  }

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
