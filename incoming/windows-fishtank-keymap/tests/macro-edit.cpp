// Copyright 2026 Ji Mao Cai
// SPDX-License-Identifier: Apache-2.0

// C++17 and Qt Core. The editor works on a draft until the user saves.
#include "android/skin/qt/modavd-keymap-macro-edit.h"
#include <QJsonDocument>
#include <cstdio>

#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "Line %d: %s\n", __LINE__, #x); return 1; } } while (0)

int main() {
    using namespace modavd::keymap;
    const auto original = QJsonDocument::fromJson(R"({
        "profiles":[{"id":"a","viewport":{"width":800,"height":600,"rotation":0,"displayId":0},
          "bindings":[{"id":"f","action":{"type":"macroRef","macroId":"m"}},
                      {"id":"g","action":{"type":"macroRef","macroId":"m"}}]},
                    {"id":"b","bindings":[{"action":{"type":"macroRef","macroId":"m"}}]}],
        "macros":[{"id":"m","name":"Pair","viewport":{"width":800,"height":600,"rotation":0,"displayId":0},
          "onPress":[{"op":"touchDown","slot":0,"point":[0.25,0.5]},
                     {"op":"wait","durationMs":40},{"op":"touchMove","slot":0,"point":[0.5,0.75]}],
          "onRelease":[{"op":"swipe","slot":1,"from":[0.125,0.25],"to":[0.75,0.5],"durationMs":120}]}]
    })").object();
    auto doc = original;
    auto profile = doc["profiles"].toArray().first().toObject();
    auto macro = [&](int n) { return doc["macros"].toArray().at(n).toObject(); };
    auto action = [&](int n) {
        return profile["bindings"].toArray().at(n).toObject()["action"].toObject();
    };
    const auto source = macro(0);
    const auto landscape = profile["viewport"].toObject();
    auto portrait = landscape;
    portrait.insert("width", 600);
    portrait.insert("height", 800);
    portrait.insert("rotation", 90);

    CHECK(editMacros(doc, profile, portrait) == MacroEdit::Ok);
    CHECK(macro(0) == source && doc["macros"].toArray().size() == 2);
    CHECK(macro(1)["name"] == "Pair (2)" && macro(1)["viewport"] == portrait);
    CHECK(action(0) == action(1) && action(0)["macroId"] == macro(1)["id"]);
    CHECK(macroAnchor(macro(1)) == QJsonArray({0.5, 0.25}));
    CHECK(macro(1)["onPress"].toArray()[2].toObject()["point"] == QJsonArray({0.25, 0.5}));
    const auto swipe = macro(1)["onRelease"].toArray().first().toObject();
    CHECK(swipe["from"] == QJsonArray({0.75, 0.125}) && swipe["to"] == QJsonArray({0.5, 0.75}));
    CHECK(swipe["durationMs"] == 120 && swipe["slot"] == 1);
    for (int pass = 0; pass < 3; ++pass) {
        CHECK(editMacros(doc, profile, landscape) == MacroEdit::Ok);
        CHECK(macro(1)["onPress"] == source["onPress"] && macro(1)["onRelease"] == source["onRelease"]);
        CHECK(editMacros(doc, profile, portrait) == MacroEdit::Ok);
    }
    CHECK(doc["macros"].toArray().size() == 2);
    CHECK(editMacros(doc, profile, landscape) == MacroEdit::Ok);

    // Both phases constrain the drag. Splitting just F must leave G alone.
    const auto delta = boundedMacroOffset(macro(1), {-1, 1});
    CHECK(delta == QPointF(-0.125, 0.25));
    const auto prior = macro(1);
    CHECK(editMacros(doc, profile, landscape, 0, delta) == MacroEdit::Ok);
    CHECK(action(0)["macroId"] == macro(2)["id"] && action(1)["macroId"] == prior["id"]);
    CHECK(macro(0) == source && macro(1) == prior && !action(0).contains("point"));
    CHECK(macroAnchor(macro(2)) == QJsonArray({0.125, 0.75}));
    CHECK(macro(2)["onRelease"].toArray()[0].toObject()["from"] == QJsonArray({0, 0.5}));
    CHECK(editMacros(doc, profile, landscape, 0, -delta) == MacroEdit::Ok);
    CHECK(doc["macros"].toArray().size() == 3 && macro(2)["onRelease"] == source["onRelease"]);

    // A full library still permits editing a private definition.
    auto full = doc["macros"].toArray();
    while (full.size() < 128) full.append(QJsonObject{{"id", QString::number(full.size())}});
    doc.insert("macros", full);
    CHECK(editMacros(doc, profile, portrait) == MacroEdit::Ok);
    profile = original["profiles"].toArray().first().toObject();
    const auto before = profile;
    const auto beforeDoc = doc;
    CHECK(editMacros(doc, profile, portrait) == MacroEdit::Full);
    CHECK(profile == before && doc == beforeDoc);
    doc.insert("macros", QJsonArray{});
    CHECK(editMacros(doc, profile, portrait) == MacroEdit::Missing);
    CHECK(profile == before && doc["macros"].toArray().isEmpty());
    std::puts("OK: rotation, shared bindings, bounded translation, missing and full libraries");
}
