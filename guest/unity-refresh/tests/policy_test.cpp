// SPDX-License-Identifier: Apache-2.0
#include <assert.h>
#include "../src/policy.h"
int main() {
  assert(modavd::validPackage("com.example.game"));
  assert(!modavd::validPackage("com.example.game:service"));
  assert(!modavd::validPackage("com..example"));
  assert(!modavd::validPackage("com.example.*"));
  assert(!modavd::validPackage("example"));
  modavd::State s;
  ModavdUnityRates r{};
  int fps = 60;
  auto get = [&] { return fps; };
  auto set = [&](int n) { fps = n; };
  assert(modavd::apply(s, 60, r, get, set) == MODAVD_UNITY_INVALID);
  assert(modavd::apply(s, 501, r, get, set) == MODAVD_UNITY_INVALID);
  assert(modavd::apply(s, 240, r, get, set) == MODAVD_UNITY_OK && fps == 240 && r.before == 60);
  assert(modavd::apply(s, 300, r, get, set) == MODAVD_UNITY_ALREADY_ACTIVE);
  assert(modavd::restore(s, r, get, set) == MODAVD_UNITY_OK && fps == 60);
  assert(modavd::apply(s, 240, r, get, set) == MODAVD_UNITY_OK);
  fps = 120;
  assert(modavd::restore(s, r, get, set) == MODAVD_UNITY_APP_CHANGED && fps == 120);
  fps = 300;
  assert(modavd::apply(s, 240, r, get, set) == MODAVD_UNITY_UNCHANGED && !s.active);
  fps = -1;
  auto reject = [&](int n) { if (n < 0) fps = n; };
  assert(modavd::apply(s, 240, r, get, reject) == MODAVD_UNITY_SET_FAILED && fps == -1 && !s.active);
  fps = 60;
  auto fail = [&](int n) { fps = n == 240 ? 180 : 120; };
  assert(modavd::apply(s, 240, r, get, fail) == MODAVD_UNITY_RESTORE_FAILED && s.active);
  assert(s.applied == 120);
  assert(modavd::restore(s, r, get, set) == MODAVD_UNITY_OK && fps == 60 && !s.active);
  fps = 800;
  assert(modavd::apply(s, 240, r, get, set) == MODAVD_UNITY_UNSUPPORTED);
}
