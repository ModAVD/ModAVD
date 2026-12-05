// Copyright 2026 ModAVD contributors. SPDX-License-Identifier: Apache-2.0
#include "android/emulation/control/AndroidAgentFactory.h"
extern "C" {
#include "android/skin/keyboard.h"
}
#include <cstdio>
#include <cstdlib>
#include <vector>

#include "android/skin/event.h"
#include "android/skin/linux_keycodes.h"
#include "host-common/feature_control.h"

namespace {
bool forwardCodes;
class Agents : public android::emulation::AndroidConsoleFactory {
 public:
  const QAndroidGlobalVarsAgent* android_get_QAndroidGlobalVarsAgent()
      const override {
    static QAndroidGlobalVarsAgent settings{};
    settings.use_keycode_forwarding = [] { return forwardCodes; };
    return &settings;
  }
};
std::vector<int> output;
void record(int* codes, int count, void*) {
  output.insert(output.end(), codes, codes + count);
}
void expect(std::initializer_list<int> expected) {
  if (output != std::vector<int>(expected)) {
    for (int code : output) std::fprintf(stderr, " %x", code);
    std::fputc('\n', stderr);
    std::exit(1);
  }
  output.clear();
}
}  // namespace

extern "C" bool feature_is_enabled(Feature) { return false; }

int main() {
  Agents agents;
  android::emulation::injectConsoleAgents(agents);
  auto* kb = skin_keyboard_create(nullptr, SKIN_ROTATION_0, record, false);
  if (!kb) return 1;
  auto key = [&](int code, bool down) {
    SkinEvent e{};
    e.type = down ? kEventKeymapModifierDown : kEventKeymapModifierUp;
    e.u.key.keycode = code;
    skin_keyboard_process_event(kb, &e, down);
  };
  auto text = [&](int code, int mods, const char* value = "") {
    SkinEvent e{};
    e.type = kEventTextInput;
    e.u.text.keycode = code;
    e.u.text.mod = mods;
    if (*value) e.u.text.text[0] = *value;
    skin_keyboard_process_event(kb, &e, 1);
  };
  constexpr int press = 0x400, l = LINUX_KEY_LEFTCTRL, r = LINUX_KEY_RIGHTCTRL,
                x = LINUX_KEY_X;
  for (bool forward : {false, true}) {
    forwardCodes = forward;
    text(x, kKeyModLCtrl);
    expect({l | press, x | press, x, l});
    key(l, true);
    key(r, true);
    text(x, kKeyModLCtrl | kKeyModRCtrl);
    key(l, false);
    text(x, kKeyModLCtrl);
    key(r, false);
    expect({l | press, r | press, x | press, x, l, x | press, x, r});
    text(x, kKeyModLCtrl);
    expect({l | press, x | press, x, l});
  }
  forwardCodes = false;
  key(LINUX_KEY_RIGHTSHIFT, true);
  text(LINUX_KEY_A, kKeyModLShift, "A");
  key(LINUX_KEY_RIGHTSHIFT, false);
  expect({LINUX_KEY_RIGHTSHIFT | press, LINUX_KEY_A | press, LINUX_KEY_A,
          LINUX_KEY_RIGHTSHIFT});
  skin_keyboard_free(kb);
  std::puts("skin keyboard transport passed");
}
