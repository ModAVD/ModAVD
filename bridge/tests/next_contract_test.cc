// Copyright 2026 qiyinxi
// SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)
//
// Host-only: exercises the same policy the two libraries compile. No device,
// translator, game, loader manipulation or real signal delivery.

#include "../next/contract.h"

#include <stdio.h>
#include <stdlib.h>

#include <string>

namespace {
using namespace modavd_next;
int checks = 0;

void Check(bool ok, int line) {
  ++checks;
  if (ok) return;
  fprintf(stderr, "Next check failed at line %d\n", line);
  exit(1);
}
#define CHECK(x) Check((x), __LINE__)

void Lists() {
  constexpr char kPkg[] = "org.example";
  constexpr char kList[] = "other.app,org.example,third.app";
  CHECK(Games(nullptr, kPkg) == Match::kDisabled);
  for (const char* off : {"", "0", "none", "*", ",org.example", "org.example,",
                          "org.example,,a.b", "org.example,0", "org.example,not a package",
                          "org.example,a..b", "org.example,x.8", "org.example,.a", "org.example,x.",
                          "org.example,a._z", "org.example,a.b:c", "org.example,a.\xc3\xa9"}) {
    CHECK(Games(off, kPkg) == Match::kDisabled);
  }
  CHECK(Games(kList, nullptr) == Match::kOther);
  CHECK(Games(kList, "") == Match::kOther);
  CHECK(Games(kList, kPkg) == Match::kTarget);
  CHECK(Games(kList, "org.example_zygote") == Match::kOther);
  CHECK(Games(kList, "org.example:worker") == Match::kOther);
  CHECK(Games(kList, "org.example.plus") == Match::kOther);
  CHECK(Games("org.example_zygote", "org.example_zygote") == Match::kTarget);
  CHECK(Games("com.Ex_1", "com.Ex_1") == Match::kTarget);
  for (const char* target : {kPkg, "org.example:worker_1", "org.example_zygote"}) {
    CHECK(Games(kList, kPkg, target) == Match::kTarget);
  }
  for (const char* other : {"", "zygote64", "org.exampleX", "org.example.more", "org.example:",
                            "org.example:bad:value", "org.example:bad value", "org.example_zygotex",
                            "org.example_zygote:child", "other.app"}) {
    CHECK(Games(kList, kPkg, other) == Match::kOther);
  }
  const std::string longest = "o." + std::string(125, 'a');
  CHECK(Games(longest.c_str(), longest.c_str(), (longest + "_zygote").c_str()) == Match::kTarget);
  CHECK(Games((longest + "x").c_str(), longest.c_str()) == Match::kDisabled);
  std::string boundary;
  for (char c = 'a'; c <= 'g'; ++c) boundary += c + longest.substr(1) + ",";
  boundary += longest.substr(0, 122) + ",org.a";
  CHECK(boundary.size() == 1024);
  CHECK(Games(boundary.c_str(), "org.a", "org.a:worker") == Match::kTarget);
  CHECK(Games((boundary + "b").c_str(), "org.ab") == Match::kDisabled);
  CHECK(Games((boundary + "b").c_str(), ("a" + longest.substr(1)).c_str()) == Match::kDisabled);
}

using Handler = bool (*)(int, void*, void*);
Handler NoHandler(int) { return nullptr; }  // valid getSignalHandler function, null return

void Callbacks() {
  static_assert(sizeof(uintptr_t) == 8);
  const uintptr_t code = reinterpret_cast<uintptr_t>(&NoHandler);
  const auto is_code = [code](uintptr_t address) { return address == code; };
  uintptr_t slots[22] = {};
  for (size_t i = 1; i < 22; ++i) slots[i] = code;
  slots[0x58 / 8] = 0;  // reserved
  for (unsigned v : {6u, 7u, 8u}) {
    slots[0] = v;
    const size_t size = v == 6 ? 144 : v == 7 ? 160 : 168;
    CHECK(CheckedCallbacks(slots, size, is_code) == size);
    CHECK(CheckedCallbacks(slots, size - 1, is_code) == 0);
    CHECK(CheckedCallbacks(slots, size + 8, is_code) == 0);
    CHECK(CheckedCallbacks(slots, 3, is_code) == 0);
  }
  CHECK(reinterpret_cast<decltype(&NoHandler)>(slots[0x38 / 8])(11) == nullptr);
  for (size_t i = 1; i <= 20; ++i) {
    if (i == 0x58 / 8) continue;
    slots[i] = 0;
    CHECK(!CheckedCallbacks(slots, 168, is_code));
    slots[i] = code + 1;
    CHECK(!CheckedCallbacks(slots, 168, is_code));
    slots[i] = code;
  }
  for (unsigned v : {0u, 5u, 9u, 0xffffffffu}) {
    slots[0] = v;
    CHECK(!CheckedCallbacks(slots, 168, is_code));
  }
  CHECK(!CheckedCallbacks(nullptr, 168, is_code));
}

void Capabilities() {
  int real = 0, wrong = 0, addresses[8] = {};
  int missing = -1, wrong_owner = -1, old_generation = -1;
  bool forward_only = false;
  auto lookup = [&](const char* symbol) -> void* {
    for (int i = 0; i < 8; ++i) {
      if (strcmp(symbol, kSymbols[i])) continue;
      if (i == missing || (i >= 4 && forward_only)) return nullptr;
      return &addresses[i];
    }
    return nullptr;
  };
  auto owner = [&](void* address, const char* symbol) -> const void* {
    const auto i = static_cast<int*>(address) - addresses;
    if (i == old_generation || strcmp(symbol, kSymbols[i])) return nullptr;
    return i == wrong_owner ? &wrong : &real;
  };
  Api api;
  CHECK(!Resolve(nullptr, lookup, owner, &api));
  for (int i = 0; i < 8; ++i) {
    missing = i;
    CHECK(!Resolve(&real, lookup, owner, &api));
    missing = -1;
    wrong_owner = i;
    CHECK(!Resolve(&real, lookup, owner, &api));
    wrong_owner = -1;
    old_generation = i;
    CHECK(!Resolve(&real, lookup, owner, &api));
    old_generation = -1;
    for (void* address : api.entry) CHECK(!address);
  }
  forward_only = true;
  CHECK(!Resolve(&real, lookup, owner, &api));
  forward_only = false;
  CHECK(Resolve(&real, lookup, owner, &api));
  for (int i = 0; i < 8; ++i) CHECK(api.entry[i] == &addresses[i]);
  CHECK(!CompanionReady(nullptr, nullptr));
  CHECK(!CompanionReady(&real, nullptr));
  CHECK(!CompanionReady(nullptr, &real));
  CHECK(!CompanionReady(&real, &wrong));
  CHECK(CompanionReady(&real, &real));
  CHECK(!UseGate(false, true, &real));
  CHECK(!UseGate(true, false, &real));
  CHECK(!UseGate(true, true, nullptr));
  CHECK(UseGate(true, true, &real));
}
}  // namespace

int main() {
  Lists();
  Callbacks();
  Capabilities();
  printf("Next contract: %d checks passed\n", checks);
}
