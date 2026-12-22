// SPDX-License-Identifier: Apache-2.0
#include <assert.h>
#include "../src/policy.h"
int main() {
  assert(modavd::validPackage("com.example.game"));
  assert(!modavd::validPackage("com.example.game:service"));
  assert(!modavd::validPackage("com..example"));
  assert(!modavd::validPackage("com.example.*"));
  assert(!modavd::validPackage("example"));
  int out = 0;
  assert(modavd::adjust(60,4,240,out) == MODAVD_UNITY_OK && out == 240);
  assert(modavd::adjust(60,4,300,out) == MODAVD_UNITY_OK && out == 300);
  assert(modavd::adjust(60,4,500,out) == MODAVD_UNITY_OK && out == 500);
  assert(modavd::adjust(-1,1,240,out) == MODAVD_UNITY_OK && out == 240);
  assert(modavd::adjust(30,4,240,out) == MODAVD_UNITY_UNCHANGED && out == 30);
  assert(modavd::adjust(300,7,240,out) == MODAVD_UNITY_UNCHANGED && out == 300);
  assert(modavd::adjust(60,4,60,out) == MODAVD_UNITY_INVALID && out == 60);
  assert(modavd::adjust(60,4,501,out) == MODAVD_UNITY_INVALID && out == 60);
  assert(modavd::adjust(800,7,240,out) == MODAVD_UNITY_INVALID && out == 800);
  assert(modavd::adjust(-2,7,240,out) == MODAVD_UNITY_INVALID && out == -2);
  assert(modavd::adjust(90,7,240,out) == MODAVD_UNITY_UNCHANGED && out == 90);
  assert(modavd::adjust(60,8,240,out) == MODAVD_UNITY_INVALID && out == 60);
}
