// Copyright 2026 ModAVD contributors. SPDX-License-Identifier: Apache-2.0
#undef NDEBUG
#include <QCoreApplication>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QSaveFile>
#include <QTemporaryDir>
#include <QTimer>
#include <cassert>
#include <cstdio>

#include "android/skin/linux_keycodes.h"
#include "android/skin/qt/modavd-keymap.h"

int main(int argc, char** argv) {
  QCoreApplication app(argc, argv);
  assert(argc == 2);
  QTemporaryDir dir;
  auto path = dir.filePath("profile.json");
  QFile input(argv[1]);
  assert(input.open(QIODevice::ReadOnly));
  auto doc = QJsonDocument::fromJson(input.readAll()).object();
  auto profiles = doc["profiles"].toArray();
  doc.remove("format");
  doc["enabled"] = true;
  doc["revision"] = 5;
  doc["activeProfileId"] = profiles.first().toObject()["id"];
  QFile file(path);
  assert(file.open(QIODevice::WriteOnly));
  file.write(QJsonDocument(doc).toJson());
  file.close();
  using T = ModavdKeymap::Touch;
  struct Touch {
    T phase;
    int id;
    QPointF pos;
  };
  QVector<Touch> touches;
  QVector<int> nativeUps;
  int penUps = 0;
  QVector<std::pair<int, bool>> keys;
  ModavdKeymap map(
      path, {[&](T t, int id, QPointF p) { touches.append({t, id, p}); },
             [&](int key, bool down) { keys.append({key, down}); }, [] {},
             [&](int id, QPointF) { nativeUps.append(id); },
             [&] { ++penUps; }});
  assert(map.reload());
  map.viewportChanged({1280, 720}, 0);
  auto button = [&](int id, QString code, int mods, bool down,
                    bool repeat = false) {
    return map.input(id, code, mods, down, repeat, true, false);
  };
  auto key = [&](int id, int mods, bool down, bool repeat = false) {
    return button(id, modavdKeymapCodeForScan(id), mods, down, repeat);
  };
  const int W = 0x11, Q = 0x10, S = 0x1f, C = 0x1d, LShift = 0x2a,
            RShift = 0x36;
  assert(key(W, 0, true));
  assert(touches.size() == 2);
  int walk = touches[0].id;
  assert(touches[1].pos.y() < touches[0].pos.y());
  assert(key(S, 0, true));
  assert(touches.last().pos.y() > touches[0].pos.y());
  assert(key(S, 0, false));
  assert(touches.last().pos == touches[1].pos);
  assert(key(C, 2, true));
  assert(key(Q, 2, true));
  assert(touches.last().phase == T::Down && touches.last().id != walk);
  auto count = touches.size();
  assert(key(Q, 2, true, true));
  assert(touches.size() == count);
  assert(key(Q, 2, false));
  assert(key(C, 0, false));
  QTimer::singleShot(90, &app, &QCoreApplication::quit);
  app.exec();
  assert(touches.last().phase == T::Up && touches.last().id != walk);
  assert(key(W, 0, false));
  assert(touches.last().id == walk && touches.last().phase == T::Up);
  assert(keys.isEmpty());
  assert(key(C, 2, true));
  assert(!key(0x2d, 2, true));
  assert(keys.size() == 1);
  assert(keys.last() == std::make_pair((int)LINUX_KEY_LEFTCTRL, true));
  assert(!key(0x2d, 2, false));
  assert(key(C, 0, false));
  assert(keys.last() == std::make_pair((int)LINUX_KEY_LEFTCTRL, false));
  assert(key(C, 2, true));
  assert(key(C, 0, false));
  assert(keys.size() == 4);
  assert(keys.last() == std::make_pair((int)LINUX_KEY_BACK, false));
  const int X = 0x2d;
  const auto ctrlDown = std::make_pair((int)LINUX_KEY_LEFTCTRL, true);
  const auto ctrlUp = std::make_pair((int)LINUX_KEY_LEFTCTRL, false);
  keys.clear();
  assert(key(0x11d, 2, true));
  assert(key(0x11d, 2, false));  // Left Ctrl went down before the window acquired focus.
  assert(!key(C, 0, false));
  assert(keys.isEmpty());
  assert(key(C, 2, true));
  assert(key(0x11d, 2, true, true));
  assert(!key(X, 2, true));
  assert(keys.size() == 2 && keys.contains(ctrlDown) &&
         keys.contains(std::make_pair((int)LINUX_KEY_RIGHTCTRL, true)));
  assert(key(C, 2, false));
  assert(keys.last() == ctrlUp);
  assert(!key(X, 2, true, true));
  assert(!key(X, 2, false));
  assert(key(0x11d, 0, false));
  assert(keys.size() == 4 && keys.last() == std::make_pair((int)LINUX_KEY_RIGHTCTRL, false));
  keys.clear();
  assert(key(C, 2, true));
  const auto first = map.nativeTouch(1, 0, T::Down, {50, 90});
  assert(first && *first != 0 && *first != 1);
  assert(keys.size() == 1 && keys.first() == ctrlDown);
  assert(map.nativeTouch(1, 0, T::Move, {55, 90}) == first);
  assert(map.nativeTouch(1, 0, T::Up, {55, 90}) == first);
  assert(key(C, 0, false));
  assert(keys.size() == 2 && keys.last() == ctrlUp);
  keys.clear();
  assert(map.nativeTouch(1, 0, T::Down, {30, 50}) == first);
  const auto second = map.nativeTouch(2, 0, T::Down, {20, 30});
  assert(second && second != first);
  map.setPaused(true);
  map.setPaused(false);
  assert(map.nativeTouch(1, 0, T::Up, {30, 50}) == first);
  assert(key(C, 2, true));
  assert(keys.size() == 1 && keys.first() == ctrlDown);
  map.cancelNativeTouches(2);
  assert(nativeUps == QVector<int>{*second});
  assert(!map.nativeTouch(2, 0, T::Up, {20, 30}));
  assert(key(C, 0, false));
  assert(keys.size() == 2 && keys.last() == ctrlUp);
  keys.clear();
  assert(key(C, 2, true));
  assert(keys.isEmpty());
  assert(key(C, 0, false));
  assert(keys.size() == 2 && keys.last() == std::make_pair((int)LINUX_KEY_BACK, false));
  keys.clear();
  assert(map.nativeTouch(1, 9, T::Down, {50, 80}) == first);
  map.setEditing(true);
  assert(!map.nativeTouch(1, 10, T::Down, {60, 80}));
  assert(!map.nativeTouch(1, 9, T::Move, {70, 80}));
  assert(map.nativeTouch(1, 9, T::Up, {70, 80}) == first);
  map.setEditing(false);
  assert(!map.nativeTouch(1, 10, T::Move, {60, 80}));
  assert(!map.nativeTouch(1, 10, T::Up, {60, 80}));
  assert(map.nativeTouch(1, 0, T::Down, {30, 50}) == first);
  map.inputLost();
  assert(nativeUps.last() == *first);
  assert(!map.nativeTouch(1, 0, T::Up, {30, 50}));
  assert(map.nativeTouch(1, 0, T::Down, {30, 50}) == first);
  nativeUps.clear();
  map.guestState(false, false);
  assert(nativeUps.isEmpty());
  map.guestState(true, false);
  assert(nativeUps == QVector<int>{*first});
  assert(key(C, 2, true));
  assert(map.nativePen(T::Move, false));
  assert(keys.isEmpty());
  assert(map.nativePen(T::Down, true));
  assert(keys.size() == 1 && keys.last() == ctrlDown);
  assert(map.nativePen(T::Move, true));
  assert(map.nativePen(T::Up, false));
  assert(key(C, 0, false));
  assert(keys.size() == 2 && keys.last() == ctrlUp);
  keys.clear();
  assert(map.nativePen(T::Down, true));
  assert(key(C, 2, true));
  assert(keys.size() == 1 && keys.last() == ctrlDown);
  map.setEditing(true);
  assert(!map.nativePen(T::Move, true));
  assert(map.nativePen(T::Up, false));
  assert(!map.nativePen(T::Down, true));
  map.setEditing(false);
  assert(key(C, 0, false));
  assert(map.nativePen(T::Down, true));
  map.inputLost();
  assert(penUps == 1 && !map.nativePen(T::Up, false));
  keys.clear();
  assert(!key(X, 0, true));
  assert(key(C, 2, true));
  assert(keys.size() == 1 && keys.first() == ctrlDown);
  assert(!key(X, 2, true, true));
  assert(key(C, 0, false));
  assert(!key(X, 0, false));
  assert(keys.size() == 2 && keys.last() == ctrlUp);

  keys.clear();
  assert(!key(X, 0, true));
  assert(key(LShift, 1, true));
  assert(touches.last().phase == T::Down);
  map.prepareNativeInput();  // A wheel while sprinting cannot forward Shift.
  assert(!key(X, 1, false));
  assert(key(LShift, 0, false));
  assert(touches.last().phase == T::Up && keys.isEmpty());

  assert(key(C, 2, true));
  map.prepareNativeInput();
  map.prepareNativeInput();
  assert(keys.size() == 1 && keys.first() == ctrlDown);
  assert(key(C, 0, false));
  assert(keys.size() == 2 && keys.last() == ctrlUp);
  keys.clear();
  assert(key(C, 2, true));
  map.cancel();  // Wheel delivery after focus loss cannot revive the candidate.
  map.prepareNativeInput();
  assert(key(C, 0, false));
  map.setTextMode(true);
  assert(!key(C, 2, true));
  map.prepareNativeInput();
  assert(!key(C, 0, false));
  assert(keys.isEmpty());
  map.setTextMode(false);
  assert(key(LShift, 1, true));
  auto n = touches.size();
  assert(key(RShift, 1, true));
  assert(touches.size() == n);
  assert(key(LShift, 1, false));
  assert(touches.size() == n);
  assert(key(RShift, 0, false));
  assert(touches.last().phase == T::Up);
  assert(key(W, 0, true));
  map.cancel();
  assert(touches.last().phase == T::Up);
  n = touches.size();
  assert(key(W, 0, true, true));
  assert(key(W, 0, false));
  assert(touches.size() == n);
  assert(key(W, 0, true));
  map.setTextMode(true);
  assert(touches.last().phase == T::Up);
  assert(key(W, 0, false));
  assert(!key(W, 0, true));
  assert(!key(W, 0, false));
  assert(!button(-4, "MouseBack", 0, true));
  assert(!button(-4, "MouseBack", 0, false));
  assert(button(-8, "MouseForward", 0, true));
  assert(keys.last() == std::make_pair((int)LINUX_KEY_HOME, false));
  map.setTextMode(false);
  assert(button(-8, "MouseForward", 0, false));
  map.viewportChanged({720, 1280}, 90);
  assert(!key(W, 0, true));
  assert(modavdKeymapViewportMatches(
      profiles.first().toObject()["viewport"].toObject(), {1920, 1080}, 0));
  // Turn the fixture's Ctrl+Q into a hold and publish via atomic replacement.
  auto p = profiles.first().toObject();
  auto rules = p["bindings"].toArray();
  for (int i = 0; i < rules.size(); ++i) {
    auto r = rules[i].toObject();
    if (r["id"] != "open") continue;
    r["action"] = QJsonObject{{"type", "hold"}, {"point", QJsonArray{.8, .5}}};
    rules[i] = r;
  }
  p["bindings"] = rules;
  doc["profiles"] = QJsonArray{p};
  doc["revision"] = 6;
  QSaveFile save(path);
  assert(save.open(QIODevice::WriteOnly));
  assert(save.write(QJsonDocument(doc).toJson()) > 0);
  assert(save.commit());
  QTimer::singleShot(400, &app, &QCoreApplication::quit);
  app.exec();
  assert(map.document()["revision"].toInt() == 6);
  map.viewportChanged({1280, 720}, 0);
  // Ctrl was pressed in another window. Its release still ends the hold.
  assert(key(Q, 2, true));
  assert(touches.last().phase == T::Down);
  assert(!key(C, 0, false));
  assert(touches.last().phase == T::Up);
  n = touches.size();
  assert(key(Q, 0, true, true));
  assert(key(Q, 0, false));
  assert(touches.size() == n);
  // A held modifier canceled by a pause cannot start a new chord.
  assert(key(C, 2, true));
  map.setPaused(true);
  map.setPaused(false);
  assert(key(Q, 2, true));
  assert(touches.size() == n);
  assert(key(C, 0, false));
  assert(key(Q, 0, false));
  assert(touches.size() == n);
  assert(key(C, 2, true));
  assert(key(Q, 2, true));
  assert(touches.last().phase == T::Down);
  assert(key(C, 0, false));
  assert(touches.last().phase == T::Up);
  assert(key(Q, 0, false));
  assert(key(W, 0, true));
  assert(key(C, 2, true));
  assert(!key(0x2d, 2, true));
  auto keyCount = keys.size();
  n = touches.size();
  map.guestState(false, false);
  assert(touches.size() == n && keys.size() == keyCount);
  assert(key(W, 0, true, true));
  assert(key(C, 0, false));
  assert(!key(Q, 0, true));
  map.guestState(true, false);
  assert(touches.size() == n + 1 && touches.last().phase == T::Up);
  assert(keys.size() == keyCount + 1 &&
         keys.last() == std::make_pair((int)LINUX_KEY_LEFTCTRL, false));
  assert(key(W, 0, false));
  assert(key(W, 0, true));
  n = touches.size();
  map.guestState(true, true);
  assert(touches.size() == n + 1 && touches.last().phase == T::Up);
  assert(key(W, 0, true, true));
  assert(key(W, 0, false));
  assert(save.open(QIODevice::WriteOnly));
  save.write("{");
  assert(save.commit());
  assert(!map.reload());
  assert(!key(W, 0, true));
  puts("runtime state tests passed");
}
