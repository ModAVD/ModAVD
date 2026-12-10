// Copyright 2026 ModAVD contributors. SPDX-License-Identifier: Apache-2.0
#undef NDEBUG
#include <cassert>
#include <limits>
#include <QApplication>
#include <QComboBox>
#include <QDialog>
#include <QDir>
#include <QElapsedTimer>
#include <QFile>
#include <QInputDialog>
#include <QJsonArray>
#include <QJsonDocument>
#include <QKeyEvent>
#include <QLabel>
#include <QListWidget>
#include <QMessageBox>
#include <QMenu>
#include <QMouseEvent>
#include <QPushButton>
#include <QSpinBox>
#include <QTemporaryDir>
#include <QTimer>

#include "android/skin/qt/emulator-qt-window.h"
#include "android/skin/qt/modavd-keymap-editor.h"

namespace {
QPushButton* button(QWidget* parent, QString english, QString chinese) {
    for (auto* button : parent->findChildren<QPushButton*>()) {
        if (button->text() == english || button->text() == chinese) return button;
    }
    qFatal("Missing button %s", qPrintable(english));
    return nullptr;
}

QAction* action(QMenu* menu, QString english, QString chinese) {
    for (auto* action : menu->actions()) {
        if (action->text() == english || action->text() == chinese) return action;
    }
    qFatal("Missing action %s", qPrintable(english));
    return nullptr;
}

void clickPoint(QWidget* canvas, QPointF p) {
    for (const auto type : {QEvent::MouseButtonPress, QEvent::MouseButtonRelease}) {
        QMouseEvent event(type, p, canvas->mapToGlobal(p), Qt::LeftButton,
                          type == QEvent::MouseButtonPress ? Qt::LeftButton : Qt::NoButton,
                          Qt::NoModifier);
        QApplication::sendEvent(canvas, &event);
    }
}
void writeFile(const QString& path, const QByteArray& data) {
    QFile f(path);
    assert(f.open(QIODevice::WriteOnly) && f.write(data) == data.size());
}
QJsonObject readMap(const QString& path) {
    QFile f(path);
    assert(f.open(QIODevice::ReadOnly));
    return QJsonDocument::fromJson(f.readAll()).object();
}
}

int main(int argc, char** argv) {
    assert(argc == 2 && QFile::exists(QString::fromLocal8Bit(argv[1])));
    qputenv("QT_QPA_PLATFORM", "offscreen");
    QApplication app(argc, argv);
    QTemporaryDir root;
    auto avd = root.filePath("avd/mas_3.avd");
    assert(QDir().mkpath(avd));
    writeFile(avd + "/config.ini", "avd.ini.encoding=UTF-8\n");
    writeFile(root.filePath("avd/mas_3.ini"), "avd.ini.encoding=UTF-8\n");
    const auto path = avd + "/modavd-keymap.json";
    qputenv("MODAVD_KEYMAP_DOCUMENT", path.toUtf8());
    qputenv("MODAVD_KEYMAP_CLI", QFileInfo(QString::fromLocal8Bit(argv[1])).absoluteFilePath().toUtf8());
    qputenv("MODAVD_KEYMAP_ROOT", root.path().toUtf8());
    qputenv("MODAVD_KEYMAP_INSTANCE", "3");
    qputenv("MODAVD_KEYMAP_MANAGED_CONTEXT", QJsonDocument(QJsonObject{
            {"root", root.path()}, {"document", path}, {"instance", 3}}).toJson());

    EmulatorContainer window;
    window.resize(640, 360);
    EmulatorQtWindow guest(&window);
    QPushButton entry(&window);
    attachModavdKeymapEditor(&entry, &guest);
    window.show();
    entry.click();
    auto* dialog = window.findChild<QDialog*>();
    assert(dialog && dialog->isVisible());
    QTimer::singleShot(0, [&] {
        auto* prompt = dialog->findChild<QInputDialog*>();
        assert(prompt);
        prompt->setTextValue("Sequence test");
        prompt->accept();
    });
    button(dialog, "New", "新建")->click();
    action(button(dialog, "Add control", "添加控件")->menu(), "Tap sequence", "连续点按")->trigger();
    auto* canvas = guest.findChild<QWidget*>(QString(), Qt::FindDirectChildrenOnly);
    assert(canvas && canvas->isVisible());
    clickPoint(canvas, {0, 0});
    QTimer::singleShot(0, [] {
        auto* modal = QApplication::activeModalWidget();
        assert(modal);
        for (const auto type : {QEvent::KeyPress, QEvent::KeyRelease}) {
            QKeyEvent event(type, Qt::Key_Space, Qt::NoModifier, 0x39, 0x20, 0);
            QApplication::sendEvent(modal, &event);
        }
    });
    button(dialog, "Record binding", "录入按键")->click();
    auto* menu = button(dialog, "Edit step", "编辑步骤")->menu();
    auto* spin = dialog->findChild<QSpinBox*>();
    QComboBox* steps = nullptr;
    for (auto* combo : dialog->findChildren<QComboBox*>())
        if (!combo->accessibleName().isEmpty()) steps = combo;
    assert(steps && spin && steps->count() == 1);
    auto* remove = action(menu, "Remove step", "移除步骤");
    auto* wait = action(menu, "Insert wait", "插入等待");
    auto* tap = action(menu, "Insert tap", "插入点按");
    auto* pick = action(menu, "Pick point again", "重新取点");
    assert(!remove->isEnabled());
    wait->trigger();
    spin->setValue(163);
    assert(!pick->isEnabled());
    tap->trigger();
    clickPoint(canvas, {639, 359});
    spin->setValue(17);
    pick->trigger();
    clickPoint(canvas, {639, 0});
    action(menu, "Move up", "上移")->trigger();
    remove->trigger();
    assert(steps->count() == 2);
    button(dialog, "Undo", "撤销")->click();
    assert(steps->count() == 3);
    button(dialog, "Redo", "重做")->click();
    assert(steps->count() == 2);
    button(dialog, "Undo", "撤销")->click();
    button(dialog, "Save and enable", "保存并启用")->click();
    QElapsedTimer timer;
    timer.start();
    while (dialog->isVisible() && timer.elapsed() < 18000) app.processEvents(QEventLoop::AllEvents, 10);
    assert(!dialog->isVisible() && guest.runtime.document()["enabled"].toBool());

    auto document = readMap(path);
    auto profiles = document["profiles"].toArray();
    auto profile = profiles.first().toObject();
    auto bindings = profile["bindings"].toArray();
    auto binding = bindings.first().toObject();
    auto sequence = binding["action"].toObject();
    auto result = sequence["steps"].toArray();
    assert(result.size() == 3);
    assert((result[0].toObject()["point"] == QJsonArray{0, 0}));
    assert((result[1].toObject()["point"] == QJsonArray{1, 0}));
    assert(result[1].toObject()["durationMs"] == 17 && result[2].toObject()["type"] == "wait");
    assert(result[2].toObject()["durationMs"] == 163);
    assert(binding["trigger"].toObject()["code"] == "Space");
    entry.click();
    auto* list = dialog->findChild<QListWidget*>();
    list->setCurrentRow(0);
    assert(steps->count() == 3);
    auto reloadSteps = [&](QJsonArray next) {
        sequence["steps"] = next;
        binding["action"] = sequence;
        profile["bindings"] = QJsonArray{binding};
        document["profiles"] = QJsonArray{profile};
        writeFile(path, QJsonDocument(document).toJson());
        button(dialog, "Reload", "重新加载")->click();
        list->setCurrentRow(0);
        assert(steps->count() == next.size());
    };
    QJsonArray many;
    for (int i = 0; i < 64; ++i) many.append(result[0]);
    reloadSteps(many);
    assert(!tap->isEnabled() && !wait->isEnabled());
    action(menu, "Move down", "下移")->trigger();
    assert(steps->currentIndex() == 1);
    QJsonArray slow;
    auto longTap = result[0].toObject();
    longTap["durationMs"] = 10000;
    for (int i = 0; i < 6; ++i) slow.append(longTap);
    reloadSteps(slow);
    assert(!tap->isEnabled() && !wait->isEnabled());
    spin->setValue(9999);
    wait->trigger();
    assert(steps->count() == 7 && spin->value() == 1 && spin->maximum() == 1);
    const auto beforeCancel = readMap(path);
    QTimer::singleShot(0, [] {
        auto* prompt = qobject_cast<QMessageBox*>(QApplication::activeModalWidget());
        assert(prompt);
        for (auto* button : prompt->buttons()) {
            if (prompt->buttonRole(button) == QMessageBox::DestructiveRole) {
                button->click();
                return;
            }
        }
        qFatal("Missing discard action");
    });
    button(dialog, "Cancel", "取消")->click();
    assert(!dialog->isVisible() && readMap(path) == beforeCancel);
    qunsetenv("MODAVD_KEYMAP_MANAGED_CONTEXT");
    EmulatorContainer snapshotWindow;
    EmulatorQtWindow snapshotGuest(&snapshotWindow);
    QPushButton snapshotEntry(&snapshotWindow);
    attachModavdKeymapEditor(&snapshotEntry, &snapshotGuest);
    snapshotWindow.show();
    snapshotEntry.click();
    auto* snapshot = snapshotWindow.findChild<QDialog*>();
    auto* snapshotList = snapshot->findChild<QListWidget*>();
    auto* snapshotCanvas = snapshotGuest.findChild<QWidget*>(QString(), Qt::FindDirectChildrenOnly);
    auto rejectsSequence = [&](QJsonObject bad) {
        auto badBinding = binding;
        badBinding["action"] = bad;
        profile["bindings"] = QJsonArray{badBinding};
        document["profiles"] = QJsonArray{profile};
        const auto original = QJsonDocument(document).toJson();
        writeFile(path, original);
        button(snapshot, "Reload", "重新加载")->click();
        snapshotList->setCurrentRow(0);
        snapshotCanvas->repaint();
        auto* menu = button(snapshot, "Edit step", "编辑步骤");
        assert(!menu->isVisible() && !snapshot->findChild<QSpinBox*>()->isVisible());
        for (auto* combo : snapshot->findChildren<QComboBox*>()) {
            if (!combo->accessibleName().isEmpty()) assert(combo->count() == 0);
        }
        bool visibleError = false;
        for (auto* label : snapshot->findChildren<QLabel*>()) {
            if (label->isVisible() && (label->text().contains("Invalid tap sequence") ||
                label->text().contains("连续点按无效"))) visibleError = true;
        }
        assert(visibleError && !button(snapshot, "Record binding", "录入按键")->isEnabled());
        action(menu->menu(), "Insert wait", "插入等待")->trigger();
        clickPoint(snapshotCanvas, {50, 50});
        assert(!button(snapshot, "Undo", "撤销")->isEnabled());
        button(snapshot, "Remove control", "移除控件")->click();
        assert(snapshotList->count() == 0);
        button(snapshot, "Undo", "撤销")->click();
        snapshotList->setCurrentRow(0);
        assert(snapshotList->count() == 1 && !menu->isVisible());
        assert(readMap(path) == document && !snapshotGuest.reloadKeymap());
    };
    auto invalidSteps = [&](QJsonArray values) {
        rejectsSequence({{"type", "sequence"}, {"steps", values}});
    };
    many.append(longTap);
    invalidSteps(many);  // 65 steps
    while (many.size() < 1024) many.append(longTap);
    invalidSteps(many);
    slow.append(result[0]); // over one minute, all step durations individually valid
    invalidSteps(slow);
    for (double value : {double(std::numeric_limits<int>::max()), 1e100, -1e100, 0.5}) {
        longTap["durationMs"] = value;
        invalidSteps({longTap, longTap, longTap});
    }
    invalidSteps({result[2]}); // waits only
    auto outside = result[0].toObject();
    outside["point"] = QJsonArray{-0.1, 1};
    invalidSteps({outside});
    rejectsSequence({{"type", "sequence"}, {"steps", QJsonArray{result[0]}},
                     {"point", QJsonArray{0.1, 0.1}}});
}
