// Copyright 2026 ModAVD contributors. SPDX-License-Identifier: Apache-2.0
#include <cstdio>
#include <cstdlib>
#include <QApplication>
#include <QComboBox>
#include <QDialog>
#include <QDir>
#include <QElapsedTimer>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QKeyEvent>
#include <QListWidget>
#include <QMenu>
#include <QMessageBox>
#include <QMouseEvent>
#include <QPushButton>
#include <QSpinBox>
#include <QTemporaryDir>
#include <QTimer>

#include "android/skin/qt/emulator-qt-window.h"
#include "android/skin/qt/modavd-keymap-editor.h"

namespace {
[[noreturn]] void fail(int line, const char* message) {
    std::fprintf(stderr, "Line %d: %s\n", line, message);
    std::exit(1);
}
#define CHECK(expr) do { if (!(expr)) fail(__LINE__, #expr); } while (false)

void writeFile(const QString& path, const QByteArray& data) {
    QFile file(path);
    CHECK(file.open(QIODevice::WriteOnly) && file.write(data) == data.size());
}

QJsonObject binding(QString code, QJsonObject action) {
    const QJsonObject trigger{{"type", "button"}, {"device", "keyboard"}, {"code", code}};
    return {{"id", code}, {"trigger", trigger}, {"action", action}};
}

void testDrag(QSize size) {
    QTemporaryDir root;
    const auto avd = root.filePath("avd/mas_3.avd");
    CHECK(QDir().mkpath(avd));
    writeFile(avd + "/config.ini", "avd.ini.encoding=UTF-8\n");
    writeFile(root.filePath("avd/mas_3.ini"), "avd.ini.encoding=UTF-8\n");
    const auto path = avd + "/modavd-keymap.json";
    qputenv("MODAVD_KEYMAP_DOCUMENT", path.toUtf8());
    qputenv("MODAVD_KEYMAP_ROOT", root.path().toUtf8());
    qputenv("MODAVD_KEYMAP_INSTANCE", "3");
    qputenv("MODAVD_KEYMAP_MANAGED_CONTEXT", QJsonDocument(QJsonObject{
            {"root", root.path()}, {"document", path}, {"instance", 3}}).toJson());

    const QPointF first(120, 110), last(470, 370), destination(310, 265), normal(154, 110);
    auto point = [&](QPointF p) {
        return QJsonArray{p.x() / (size.width() - 1), p.y() / (size.height() - 1)};
    };
    auto controls = [&](QPointF start, QPointF end, QPointF single) {
        QJsonArray steps{QJsonObject{{"type", "wait"}, {"durationMs", 20}},
                         QJsonObject{{"type", "tap"}, {"durationMs", 45}, {"point", point(start)}},
                         QJsonObject{{"type", "wait"}, {"durationMs", 30}},
                         QJsonObject{{"type", "tap"}, {"durationMs", 55}, {"point", point(end)}}};
        return QJsonArray{binding("KeyF", {{"type", "sequence"}, {"steps", steps}}),
                          binding("KeyD", {{"type", "hold"}, {"point", point(single)}})};
    };
    auto writeControls = [&](QJsonArray bindings) {
        QJsonObject viewport{{"displayId", 0}, {"rotation", 0},
                             {"width", size.width()}, {"height", size.height()}};
        QJsonObject profile{{"id", "test"}, {"name", "test"}, {"viewport", viewport},
                            {"bindings", bindings}};
        QJsonObject document{{"schemaVersion", 1}, {"revision", 1}, {"enabled", true},
                             {"showHints", true}, {"hintOpacity", 0.75},
                             {"activeProfileId", "test"}, {"profiles", QJsonArray{profile}}};
        writeFile(path, QJsonDocument(document).toJson());
    };
    writeControls(controls(first, last, normal));
    EmulatorContainer window;
    window.resize(size);
    EmulatorQtWindow guest(&window);
    QPushButton entry(&window);
    attachModavdKeymapEditor(&entry, &guest);
    window.show();
    entry.click();
    auto* dialog = window.findChild<QDialog*>();
    auto* canvas = guest.findChild<QWidget*>(QString(), Qt::FindDirectChildrenOnly);
    CHECK(dialog && dialog->isVisible() && canvas && canvas->isVisible() && canvas->size() == size);
    auto* list = dialog->findChild<QListWidget*>();
    QComboBox* steps = nullptr;
    for (auto* combo : dialog->findChildren<QComboBox*>())
        if (!combo->accessibleName().isEmpty()) steps = combo;
    auto button = [&](QString en, QString zh) -> QPushButton* {
        for (auto* b : dialog->findChildren<QPushButton*>())
            if (b->text() == en || b->text() == zh) return b;
        fail(__LINE__, qPrintable(en));
    };
    auto* undo = button("Undo", "撤销");
    auto* save = button("Save", "保存");
    auto mouse = [&](QEvent::Type type, QPointF at, Qt::MouseButtons held) {
        QMouseEvent event(type, at, canvas->mapToGlobal(at),
                          type == QEvent::MouseMove ? Qt::NoButton : Qt::LeftButton,
                          held, Qt::NoModifier);
        QApplication::sendEvent(canvas, &event);
    };
    auto press = [&](QPointF at) { mouse(QEvent::MouseButtonPress, at, Qt::LeftButton); };
    auto move = [&](QPointF at) { mouse(QEvent::MouseMove, at, Qt::LeftButton); };
    auto release = [&](QPointF at) { mouse(QEvent::MouseButtonRelease, at, Qt::NoButton); };
    auto drag = [&](QPointF from, QPointF to) {
        press(from);
        move((from + to) / 2);
        release(to);
    };

    // Only visible labels participate. Moving into the radius after pressing outside is a miss.
    CHECK(steps && list && list->count() == 2);
    auto marked = [&](QPointF point) {
        return canvas->grab().toImage().pixelColor(point.toPoint()).alpha() > 128;
    };
    CHECK(marked(first) && !marked(last) && marked(normal));
    drag(last, first);
    drag(first - QPointF(25, 0), destination);
    CHECK(list->currentRow() == -1 && !undo->isEnabled());
    drag(first + QPointF(19, 0), destination);
    CHECK(list->currentRow() == 1 && undo->isEnabled());
    undo->click();
    const auto near = first + QPointF(15, 0);
    press(near);
    release(near);
    CHECK(list->currentRow() == 0 && steps->currentIndex() == 1);
    CHECK(dialog->findChild<QSpinBox*>()->value() == 45 && !save->isEnabled());
    drag(last, destination);
    CHECK(!undo->isEnabled() && steps->currentIndex() == 1);

    // Losing the button or capture abandons a preview. A late release cannot commit it.
    for (auto cause : {QEvent::MouseMove, QEvent::UngrabMouse, QEvent::WindowDeactivate,
                       QEvent::KeyPress, QEvent::Resize}) {
        list->setCurrentRow(1);
        press(first);
        move(destination);
        CHECK(!marked(first) && marked(destination) && marked(last));
        if (cause == QEvent::MouseMove) {
            mouse(QEvent::MouseMove, destination, Qt::NoButton);
        } else if (cause == QEvent::KeyPress) {
            QKeyEvent escape(cause, Qt::Key_Escape, Qt::NoModifier);
            QApplication::sendEvent(dialog, &escape);
        } else if (cause == QEvent::Resize) {
            guest.resize(size.transposed());
            guest.resize(size);
        } else {
            QEvent lost(cause);
            QApplication::sendEvent(canvas, &lost);
        }
        release(destination);
        CHECK(dialog->isVisible() && !undo->isEnabled() && !save->isEnabled());
        CHECK(marked(first) && !marked(destination));
    }

    // A non-activating canvas may receive no WindowDeactivate when the app loses focus.
    for (const auto start : {first, normal}) {
        list->setCurrentRow(1);
        press(start);
        move(destination);
        CHECK(marked(destination));
        qApp->applicationStateChanged(Qt::ApplicationInactive);
        qApp->applicationStateChanged(Qt::ApplicationActive);
        release(destination);
        CHECK(!undo->isEnabled() && !save->isEnabled());
        CHECK(marked(first) && marked(normal) && !marked(destination));
    }

    // A cancelled drag must not turn the next click with slight motion into an edit.
    const auto offset = first - QPointF(12, 0);
    const auto nearby = offset + QPointF(2, 0);
    list->setCurrentRow(1);
    press(offset);
    move(nearby);
    release(nearby);
    CHECK(list->currentRow() == 0 && !undo->isEnabled() && !save->isEnabled());

    // Once dragging, returning inside the threshold still moves the first tap.
    list->setCurrentRow(1);
    press(offset);
    move(destination);
    move(nearby);
    const auto leftEdge = nearby - QPointF(8, 0);
    CHECK(marked(leftEdge) && !marked(destination));
    release(nearby);
    CHECK(marked(leftEdge) && undo->isEnabled() && save->isEnabled());
    undo->click();
    CHECK(!marked(leftEdge) && !undo->isEnabled() && !save->isEnabled());

    // Keyboard navigation during a drag must not commit to the previous selection.
    for (bool changeBinding : {true, false}) {
        list->setCurrentRow(1);
        press(first);
        move(destination);
        CHECK(list->currentRow() == 0 && marked(destination));
        if (changeBinding) list->setCurrentRow(1);
        else steps->activated(3);
        release(destination);
        CHECK(!undo->isEnabled() && !save->isEnabled());
        CHECK(marked(first) && !marked(destination));
        CHECK(changeBinding ? list->currentRow() == 1 : steps->currentIndex() == 3);
    }

    // A resized canvas still matches the profile when its aspect ratio is unchanged.
    for (const auto start : {first, normal}) {
        list->setCurrentRow(1);
        press(start);
        move(destination);
        guest.resize(size / 2);
        CHECK(canvas->size() == size / 2);
        release(destination);
        CHECK(!undo->isEnabled() && !save->isEnabled());
        guest.resize(size);
        CHECK(marked(first) && marked(normal) && !marked(destination));
    }

    list->setCurrentRow(1);
    press(first);
    move(last);
    move(normal);
    release(destination);
    release(last);
    CHECK(undo->isEnabled() && save->isEnabled());
    CHECK(marked(destination) && !marked(first) && marked(normal));
    undo->click();
    CHECK(!save->isEnabled() && !undo->isEnabled());
    button("Redo", "重做")->click();
    CHECK(save->isEnabled());

    // Numbered steps still use Pick point again.
    steps->activated(3);
    for (auto* item : button("Edit step", "编辑步骤")->menu()->actions())
        if (item->text() == "Pick point again" || item->text() == "重新取点") item->trigger();
    const QPointF picked(520, 500);
    drag(first, picked);
    CHECK(steps->currentIndex() == 3);
    button("Save and enable", "保存并启用")->click();
    QElapsedTimer timer;
    timer.start();
    while (dialog->isVisible() && timer.elapsed() < 18000)
        QApplication::processEvents(QEventLoop::AllEvents, 10);
    CHECK(!dialog->isVisible() && guest.reloadKeymap());
    const auto saved = guest.keymapDocument();
    CHECK(saved["profiles"].toArray().first().toObject()["bindings"] ==
          controls(destination, picked, normal));

    entry.click();
    CHECK(marked(destination) && !marked(first) && !marked(picked));
    drag(destination, first);
    CHECK(save->isEnabled());
    QTimer::singleShot(0, [] {
        auto* box = qobject_cast<QMessageBox*>(QApplication::activeModalWidget());
        CHECK(box);
        for (auto* b : box->buttons())
            if (box->buttonRole(b) == QMessageBox::DestructiveRole) return b->click();
        fail(__LINE__, "Missing discard button");
    });
    button("Cancel", "取消")->click();
    CHECK(!dialog->isVisible() && guest.reloadKeymap() && guest.keymapDocument() == saved);

    writeControls(controls(first, last, first));
    entry.click();
    drag(first, destination);
    CHECK(list->currentRow() == 1); // Do not take an ordinary control at the same position.
    CHECK(marked(first) && marked(destination));
    undo->click();
    auto invalid = controls(first, last, normal);
    invalid[0] = binding("KeyF", {{"type", "sequence"}, {"steps", QJsonArray{
        QJsonObject{{"type", "tap"}, {"point", point(first)}, {"durationMs", 0}}}}});
    writeControls(invalid);
    button("Reload", "重新加载")->click();
    drag(first, destination);
    CHECK(list->currentRow() == -1 && !undo->isEnabled());
    std::printf("PASS %d x %d\n", size.width(), size.height());
}
}  // namespace

int main(int argc, char** argv) {
    qputenv("QT_QPA_PLATFORM", "offscreen");
    QApplication app(argc, argv);
    QApplication::setStartDragDistance(10);
    CHECK(argc == 2 && QFile::exists(QString::fromLocal8Bit(argv[1])));
    qputenv("MODAVD_KEYMAP_CLI", QFileInfo(QString::fromLocal8Bit(argv[1])).absoluteFilePath().toUtf8());
    testDrag({1280, 720});
    testDrag({720, 1280});
}
