// Copyright 2026 ModAVD contributors. SPDX-License-Identifier: Apache-2.0
#undef NDEBUG
#include <cassert>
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
}
