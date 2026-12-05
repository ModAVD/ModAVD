// Copyright 2026 ModAVD contributors. SPDX-License-Identifier: Apache-2.0
#undef NDEBUG
#include <QCoreApplication>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QSaveFile>
#include <QTemporaryDir>
#include <QTimer>
#include <QThread>
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdio>
#include <initializer_list>
#ifdef _WIN32
#include <windows.h>
#endif

#include "android/skin/linux_keycodes.h"
#include "android/skin/qt/modavd-keymap.h"

namespace {
qint64 simulatedNow;

void testWheelSampling(const QString& path) {
  using T = ModavdKeymap::Touch;
  struct Sample { T phase; QPointF pos; qint64 time; };
  QVector<Sample> samples;
  ModavdKeymap map(path,
      {[&](T t, int, QPointF p) { samples.append({t, p, simulatedNow}); },
       [](int, bool) {}, [] {}}, [] { return simulatedNow; });
  assert(map.reload());
  map.viewportChanged({1280, 720}, 0);
  auto key = [&](int scan, bool down) {
    assert(map.input(scan, modavdKeymapCodeForScan(scan), 0, down, false, true, false));
  };
  // An unmapped release dispatches overdue timer work before reading the
  // key, just as an input event queued ahead of a late Qt timer would.
  auto poll = [&] { map.input(0x12, "KeyE", 0, false, false, true, false); };
  const int W = 0x11, S = 0x1f;
  qint64 base = 8000;
  for (int phase = 0; phase < 8; ++phase) {
    const int first = 8 - phase;
    for (int duration : {2, 5, 8, 24}) {
      base += 1024;
      samples.clear();
      for (int t = 0; t <= 160; ++t) {
        simulatedNow = base + phase + t;
        poll();
        if (t == 0) key(W, true);
        if (t == duration) key(W, false);
      }
      assert(samples.isEmpty() == (duration < first));
      if (!samples.isEmpty()) {
        assert(samples.first().phase == T::Down && samples.last().phase == T::Up);
        assert(samples.first().time == base + phase + first);
        assert(samples.last().time - samples.first().time == 112);
      }
    }
    struct Edge { int time, scan; bool down; };
    auto restart = [&](std::initializer_list<Edge> edges, bool secondContact) {
      base += 1024;
      samples.clear();
      auto edge = edges.begin();
      for (int t = 0; t <= 640; ++t) {
        simulatedNow = base + phase + t;
        poll();
        if (edge != edges.end() && edge->time == t) {
          key(edge->scan, edge->down);
          ++edge;
        }
      }
      QVector<qint64> down, up;
      for (const auto& sample : samples) {
        if (sample.phase == T::Down) down.append(sample.time);
        if (sample.phase == T::Up) up.append(sample.time);
      }
      assert(down.size() == (secondContact ? 2 : 1) && up.size() == down.size());
      if (secondContact) assert(down[1] - up[0] == 48);
    };
    restart({{0, W, true}, {25, W, false}, {121, W, true}, {416, W, false}}, true);
    restart({{0, W, true}, {25, W, false}, {131, S, true}, {146, S, false}}, false);
    restart({{0, W, true}, {260, W, false}, {300, S, true}, {540, S, false}}, true);
    const int D = 0x20;
    restart({{0, W, true}, {85, D, true}, {207, W, false}, {295, D, false},
             {315, S, true}, {540, S, false}}, true);
    for (int release : {50, 53}) {
      base += 1024;
      samples.clear();
      for (int t = 0; t <= 340; ++t) {
        simulatedNow = base + phase + t;
        poll();
        if (t == 0) key(W, true);
        if (t == 25) key(S, true);
        if (t == release) key(S, false);
        if (t == 260) key(W, false);
      }
      // Once the lead-in finishes, only a direction still held at that
      // sample is visible. Different phases of the same tap can disagree.
      assert(samples.first().phase == T::Down && samples.last().phase == T::Up);
      const bool reversed = std::any_of(samples.cbegin(), samples.cend(),
          [&](const Sample& sample) { return sample.pos.y() > samples.first().pos.y(); });
      assert(reversed == (first + 48 <= release));
    }
  }
}
}  // namespace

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
#ifdef _WIN32
  // A full set of held contacts survives a successful retry of the same document.
  {
    QJsonArray holds;
    for (int digit = 1; digit <= 9; ++digit) {
      auto code = QStringLiteral("Digit%1").arg(digit);
      holds.append(QJsonObject{{"id", code},
          {"trigger", QJsonObject{{"type", "button"}, {"device", "keyboard"}, {"code", code}}},
          {"action", QJsonObject{{"type", "hold"}, {"point", QJsonArray{0.5, 0.5}}}}});
    }
    auto profile = profiles.first().toObject();
    profile["bindings"] = holds;
    auto crowded = doc;
    crowded["profiles"] = QJsonArray{profile};
    assert(file.open(QIODevice::WriteOnly | QIODevice::Truncate));
    file.write(QJsonDocument(crowded).toJson());
    file.close();
    assert(map.reload());
    for (int digit = 1; digit <= 9; ++digit) assert(key(digit + 1, 0, true));
    assert(touches.size() == 8 && map.status(false) == "No free touch point");
    auto lock = CreateFileW(reinterpret_cast<LPCWSTR>(path.utf16()), GENERIC_READ,
                            0, nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    assert(lock != INVALID_HANDLE_VALUE && !map.reload());
    CloseHandle(lock);
    QEventLoop wait;
    QTimer::singleShot(400, &wait, &QEventLoop::quit);
    wait.exec();
    assert(touches.size() == 8 && map.status(false) == "No free touch point");
    for (int digit = 1; digit <= 9; ++digit) assert(key(digit + 1, 0, false));
    assert(touches.size() == 16);
    touches.clear();
    assert(file.open(QIODevice::WriteOnly | QIODevice::Truncate));
    file.write(QJsonDocument(doc).toJson());
    file.close();
    assert(map.reload());
  }
  for (bool keepLocked : {false, true}) {
    assert(key(W, 0, true) && key(C, 2, true));
    assert(!key(0x2d, 2, true) && !key(0x2d, 2, false));
    assert(keys.size() == 1 && keys.first() == std::make_pair((int)LINUX_KEY_LEFTCTRL, true));
    auto exclusive = CreateFileW(reinterpret_cast<LPCWSTR>(path.utf16()), GENERIC_READ,
                                 0, nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    assert(exclusive != INVALID_HANDLE_VALUE);
    assert(!map.reload() && map.document() == doc);
    assert(touches.size() == 2 && touches.last().phase == T::Move && keys.size() == 1);
    assert(key(S, 2, true) && key(S, 2, false));  // Mapped input still runs during the retry.
    if (!keepLocked) CloseHandle(exclusive);

    QEventLoop retryLoop;
    QTimer notifications;
    QObject::connect(&notifications, &QTimer::timeout, [&] {
      if (!map.document().isEmpty()) assert(!map.reload());
    });
    if (keepLocked) notifications.start(25);  // Repeated notifications must not postpone the retry.
    QTimer::singleShot(400, &retryLoop, &QEventLoop::quit);
    retryLoop.exec();
    if (keepLocked) {
      CloseHandle(exclusive);
      assert(map.document().isEmpty() && touches.size() == 5 && touches.last().phase == T::Up);
      assert(keys.size() == 2 && keys.last() == std::make_pair((int)LINUX_KEY_LEFTCTRL, false));
    } else {
      assert(map.document() == doc && touches.size() == 4 && keys.size() == 1);
    }
    assert(key(W, 2, false) && key(C, 0, false));
    assert(touches.size() == 5 && keys.size() == 2);
    assert(map.reload());
    touches.clear();
    keys.clear();
  }
#endif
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
  // The imported LDPlayer wheel keeps a short tap alive through its travel.
  auto wheel = rules[0].toObject();
  auto wheelAction = wheel["action"].toObject();
  wheelAction["type"] = "ldPlayerJoystick";
  wheel["action"] = wheelAction;
  rules[0] = wheel;
  p["bindings"] = rules;
  doc["profiles"] = QJsonArray{p};
  auto publish = [&] {
    doc["revision"] = doc["revision"].toInt() + 1;
    assert(save.open(QIODevice::WriteOnly));
    assert(save.write(QJsonDocument(doc).toJson()) > 0);
    assert(save.commit());
    assert(map.reload());
  };
  auto wait = [&](int ms) {
    QTimer::singleShot(ms, &app, &QCoreApplication::quit);
    app.exec();
  };
  publish();
  touches.clear();
  assert(key(W, 0, true));
  assert(touches.isEmpty());
  wait(24);
  assert(key(W, 0, false));
  wait(180);
  assert(touches.size() >= 5 && touches.first().phase == T::Down && touches.last().phase == T::Up);
  const QPointF edge = touches.last().pos;
  assert(edge.y() < touches[1].pos.y() && touches[1].pos.y() < touches[0].pos.y());
  for (const auto& touch : touches) assert(touch.id == touches.first().id);
  touches.clear();
  assert(key(W, 0, true));
  assert(key(W, 0, false));
  assert(key(W, 0, true));
  wait(180);
  assert(touches.last().phase == T::Move && touches.last().pos == edge);
  for (int i = 1; i < touches.size(); ++i) assert(touches[i].phase == T::Move);
  n = touches.size();
  wait(40);
  assert(touches.size() == n);
  assert(key(S, 0, true));
  wait(100);
  assert(touches.size() >= n + 2 && touches.last().pos.y() > touches.first().pos.y());
  assert(key(S, 0, false));
  wait(100);
  assert(qAbs(touches.last().pos.y() - edge.y()) < 1e-10);
  assert(key(W, 0, false));
  wait(40);
  assert(touches.last().phase == T::Up);

  testWheelSampling(path);

  // Starting up-right, adding down switches diagonals. Adding left
  // instead cancels both horizontal keys and leaves up held.
  for (int opposite : {S, 0x1e}) {
    assert(key(W, 0, true));
    assert(key(0x20, 0, true));  // D
    wait(180);
    n = touches.size();
    assert(key(opposite, 0, true));
    wait(100);
    assert(touches.size() >= n + 2 && touches.size() <= n + 4);
    const auto old = touches[n - 1].pos;
    const auto turned = touches.last().pos;
    const auto approach = turned - touches[n].pos;
    assert(std::hypot(approach.x()*1280, approach.y()*720) <= 2.01);
    assert(opposite == S ? turned.x() == old.x() && turned.y() > old.y()
                         : qAbs(turned.y() - edge.y()) < 1e-10 && turned.x() < old.x());
    map.cancel();
    assert(key(opposite, 0, false));
    assert(key(0x20, 0, false));
    assert(key(W, 0, false));
  }

  assert(key(W, 0, true));
  wait(24);
  assert(key(W, 0, false));
  QThread::msleep(160);  // Stall the event loop beyond the pending UP.
  assert(key(W, 0, true));
  assert(touches.last().phase == T::Up);
  wait(75);  // A stalled UP still precedes the next contact.
  assert(touches.last().phase != T::Up);
  map.cancel();
  assert(key(W, 0, false));

  n = touches.size();
  assert(key(W, 0, true));
  map.inputLost();
  assert(key(W, 0, false));
  wait(40);
  assert(touches.size() == n);  // Cancel before the first polling sample.

  // Interrupt a pending release, then wait beyond the original deadline.
  for (int interrupt = 0; interrupt < 5; ++interrupt) {
    assert(key(W, 0, true));
    wait(20);
    assert(key(W, 0, false));
    switch (interrupt) {
    case 0: map.inputLost(); break;
    case 1: map.setPaused(true); map.setPaused(false); break;
    case 2: publish(); break;
    case 3: map.guestState(true, true); break;
    case 4:
      assert(button(-8, "MouseForward", 0, true));
      assert(button(-8, "MouseForward", 0, false));
      break;
    }
    assert(touches.last().phase == T::Up);
    n = touches.size();
    wait(160);
    assert(touches.size() == n);
  }
  assert(save.open(QIODevice::WriteOnly));
  save.write("{");
  assert(save.commit());
  assert(!map.reload());
  assert(!key(W, 0, true));
  puts("runtime state tests passed");
}
