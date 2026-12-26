// SPDX-License-Identifier: AGPL-3.0-or-later
#include "focus.h"
#include "input.h"
#include "modavd-keymap.h"
#include "profile-selection.h"
#include "stream-fps.h"
#include <QCoreApplication>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QTemporaryDir>
#include <QDebug>

#define CHECK(condition) do { if (!(condition)) qFatal("Failed at %d: %s", __LINE__, #condition); } while (0)

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    CHECK(argc == 2);
    StreamFps fps;
    CHECK(fps.sample(-1, 0) == -1);         // no stream
    CHECK(fps.sample(100, 1000) == -1);    // baseline
    CHECK(fps.sample(160, 2000) == 60);
    CHECK(fps.sample(340, 3500) == 120);   // late timer, coalesced messages
    CHECK(fps.sample(340, 4500) == 0);     // idle display
    CHECK(fps.sample(1, 5500) == -1);      // sequence reset
    CHECK(fps.sample(31, 6500) == 30);
    CHECK(fps.sample(35, 6500) == -1);
    CHECK(fps.sample(60, 11000) == -1);    // paused clock
    CHECK(fps.sample(-1, 12000) == -1);
    CHECK(fps.sample(400, 13000) == -1);
    const auto hold = holdAction({.25, .24});
    CHECK(hold["type"] == "hold");
    CHECK(hold["point"].toArray() == QJsonArray({.25, .24}));
    CHECK(!hold.contains("durationMs"));
    CHECK(primaryRotation("Display: mDisplayId=1\n mRotation=3\nDisplay: mDisplayId=0\n mRotation=1 mDeferredRotationPauseCount=0") == 1);
    CHECK(primaryRotation("Display: mDisplayId=1\n mRotation=2") == -1);
    CHECK(primaryRotation("Display: mDisplayId=0\n mRotation=4") == -1);
    CHECK(focusedPackage("Display: mDisplayId=0 (organized)\n"
                         "  mCurrentFocus=Window{7df1 u0 com.example.game/.Main}") == "com.example.game");
    CHECK(focusedPackage("Display: mDisplayId=0\n  mCurrentFocus=null\n"
                         "Display: mDisplayId=1\n mCurrentFocus=Window{012 u0 com.other/.Main}").isEmpty());
    CHECK(focusedPackage("Display: mDisplayId=0\n mCurrentFocus=Window{123 u0 NotificationShade}").isEmpty());
    CHECK(panelPoint({0,0}, {720,1280}, 0) == QPoint(0,0));
    CHECK(panelPoint({1,1}, {1280,720}, 1) == QPoint(0,1279));
    CHECK(panelPoint({1,1}, {720,1280}, 2) == QPoint(0,0));
    CHECK(panelPoint({1,1}, {1280,720}, 3) == QPoint(719,0));
    CHECK(modavdKeymapCodeForScan(profileScan(KEY_UP)) == "ArrowUp");
    CHECK(modavdKeymapCodeForScan(profileScan(KEY_F)) == "KeyF");

    QTemporaryDir dir;
    CHECK(dir.isValid());
    QFile file(dir.filePath("keymap.json"));
    QFile example(QString::fromUtf8(argv[1]));
    CHECK(example.open(QIODevice::ReadOnly));
    auto bytes = example.readAll();
    auto save = [&](QByteArray json) {
        CHECK(file.open(QIODevice::WriteOnly | QIODevice::Truncate));
        CHECK(file.write(json) == json.size());
        file.close();
    };
    save(bytes);
    using Touch = ModavdKeymap::Touch;
    QList<QPair<Touch,QPointF>> events;
    ModavdKeymap::Output out;
    out.touch = [&](Touch phase, int, QPointF p) { events.append({phase,p}); };
    out.changed = [] {};
    ModavdKeymap map(file.fileName(), out);
    map.viewportChanged({1280,720}, 0);
    auto key = [&](bool down, bool repeat = false) {
        return map.input(KEY_F,"KeyF",0,down,repeat,true,false);
    };
    map.setPackage("com.android.settings");
    CHECK(key(true));
    CHECK(events.size() == 1 && events.last().second == QPointF(.25,.24));
    // Qt can auto-repeat with synthetic release/press pairs. Only the final
    // physical release ends the hold, even after several such pairs.
    for (int i = 0; i < 3; ++i) {
        CHECK(key(false, true));
        CHECK(key(true, true));
    }
    CHECK(events.size() == 1 && events.first().first == Touch::Down);
    CHECK(key(false));
    CHECK(events.size() == 2 && events.last().first == Touch::Up);
    events.clear();
    CHECK(key(true));
    map.setPackage("com.google.android.documentsui");
    CHECK(events.size() == 2 && events.last().first == Touch::Up);
    CHECK(key(false, true));
    CHECK(key(true, true));
    CHECK(events.size() == 2);
    CHECK(key(false));
    CHECK(key(true));
    CHECK(events.last().second == QPointF(.75,.6));
    map.inputLost();
    CHECK(events.size() == 4 && events.last().first == Touch::Up);
    key(false);
    map.setPackage("com.android.settings.extra");
    CHECK(!key(true));
    CHECK(!key(false, true));
    CHECK(!key(true, true));
    CHECK(!key(false));
    map.setPackage("com.android.settings");
    map.viewportChanged({720,1280}, 90);
    CHECK(!key(true));
    map.viewportChanged({1280,720}, 0);
    CHECK(key(true));
    map.setPackage({});
    CHECK(events.size() == 6 && events.last().first == Touch::Up);
    key(false);
    // Mapping stays suspended while editing across guest rotations and app changes.
    // The editor owns the draft, the runtime only changes its view of the file.
    map.setPackage("com.android.settings");
    map.setEditing(true);
    map.viewportChanged({720,1280}, 90);
    map.setPackage({});
    map.setPackage("com.google.android.documentsui");
    map.viewportChanged({1280,720}, 0);
    CHECK(map.editing() && !map.hintsVisible());
    CHECK(!key(true));
    CHECK(!key(false));
    CHECK(events.size() == 6);
    map.setEditing(false);
    CHECK(map.document()["enabled"].toBool() && map.document()["activeProfileId"] == "files");
    CHECK(file.open(QIODevice::ReadOnly));
    CHECK(file.readAll() == bytes);
    file.close();
    auto doc = QJsonDocument::fromJson(bytes).object();
    auto profiles = doc["profiles"].toArray();
    auto another = profiles.first().toObject();
    another["id"] = "alternate";
    profiles.append(another);
    doc["profiles"] = profiles;
    doc["activeProfileId"] = "files";
    save(QJsonDocument(doc).toJson());
    map.setPackage("com.android.settings");
    CHECK(!key(true));  // No tie-breaker for this app.
    doc["activeProfileId"] = "alternate";
    save(QJsonDocument(doc).toJson());
    CHECK(map.reload());
    CHECK(key(true));
    CHECK(map.document()["activeProfileId"] == "alternate");
    key(false);

    // A has two profiles and A2 ("alternate") is active. A regular save in B
    // changes its binding, but must not replace A's only tie-breaker.
    using namespace modavd::keymap;
    const auto filesPackage = QStringLiteral("com.google.android.documentsui");
    map.setPackage(filesPackage);
    map.setEditing(true);
    auto draft = editorDraft(doc, filesPackage);
    CHECK(draft["activeProfileId"] == "files");
    CHECK(doc["activeProfileId"] == "alternate");
    auto changed = draft["profiles"].toArray();
    auto files = changed.at(1).toObject();
    auto binding = files["bindings"].toArray().first().toObject();
    auto trigger = binding["trigger"].toObject();
    trigger["code"] = "KeyG";
    binding["trigger"] = trigger;
    files["bindings"] = QJsonArray{binding};
    changed[1] = files;
    draft["profiles"] = changed;
    auto request = saveRequest(draft, doc, SaveAction::Save);
    CHECK(request["enabled"].toBool() && request["activeProfileId"] == "alternate");
    CHECK(request["revision"] == doc["revision"]);
    request["revision"] = doc["revision"].toInteger() + 1;
    save(QJsonDocument(request).toJson());
    CHECK(map.reload());
    map.setEditing(false);
    CHECK(!key(true) && !key(false));
    CHECK(map.input(KEY_G, "KeyG", 0, true, false, true, false));
    CHECK(events.last().second == QPointF(.75,.6));
    CHECK(map.input(KEY_G, "KeyG", 0, false, false, true, false));
    map.setPackage("com.android.settings");
    CHECK(map.document()["activeProfileId"] == "alternate");
    CHECK(key(true) && key(false));

    // The editor remains pinned to B on a second save. Explicit activation
    // changes the selection; ordinary saves also preserve a paused instance.
    const auto again = editorDraft(request, filesPackage, "files");
    CHECK(again["activeProfileId"] == "files");
    CHECK(saveRequest(again, request, SaveAction::Save) == request);
    request["enabled"] = false;
    CHECK(saveRequest(again, request, SaveAction::Save) == request);
    const auto enabled = saveRequest(again, request, SaveAction::SaveAndEnable);
    CHECK(enabled["enabled"].toBool() && enabled["activeProfileId"] == "files");
    CHECK(editorDraft(enabled, "com.android.settings")["activeProfileId"] == "");
    const auto settings = editorDraft(request, "com.android.settings", "settings");
    CHECK(settings["activeProfileId"] == "settings");
    CHECK(saveRequest(settings, request, SaveAction::Save) == request);
    auto removed = again;
    changed.removeLast();
    removed["profiles"] = changed;
    CHECK(saveRequest(removed, request, SaveAction::Save)["activeProfileId"] == "files");
    removed["profiles"] = QJsonArray{};
    removed["activeProfileId"] = "";
    const auto empty = saveRequest(removed, doc, SaveAction::Save);
    CHECK(!empty["enabled"].toBool() && empty["activeProfileId"] == "");

    doc["enabled"] = false;
    save(QJsonDocument(doc).toJson());
    CHECK(map.reload());
    CHECK(!key(true));
    save("invalid");
    CHECK(!map.reload());
    CHECK(!key(true));
    save(bytes);
    CHECK(map.reload());
    CHECK(key(true));
    map.inputLost();
    return 0;
}
