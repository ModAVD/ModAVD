#include <QApplication>
#include <QCheckBox>
#include <QElapsedTimer>
#include <QFileDialog>
#include <QInputDialog>
#include <QJsonDocument>
#include <QPushButton>
#include <QTemporaryDir>
#include <QTimer>
#include <cstdio>
#include <cstdlib>

#include "android/skin/qt/emulator-qt-window.h"
#include "android/skin/qt/lean-title-bar.h"
#include "android/skin/qt/modavd-keymap-editor.h"

[[noreturn]] void fail(const char* message) {
    std::fprintf(stderr, "%s\n", message);
    std::exit(1);
}

template<class T>
T* control(QDialog* editor, const char* en, const char* zh) {
    for (auto* widget : editor->findChildren<T*>()) {
        if (widget->text() == en || widget->text() == QString::fromUtf8(zh)) return widget;
    }
    std::fprintf(stderr, "Missing editor control: %s\n", en);
    std::exit(1);
}

int main(int argc, char** argv) {
    QApplication::setAttribute(Qt::AA_DontUseNativeDialogs);
    QApplication app(argc, argv);
    if (argc != 2 || !QFileInfo::exists(argv[1])) fail("Pass the ModAVD CLI path");
    QTemporaryDir dir;
    if (!dir.isValid()) fail("Could not create test directory");
    const auto source = dir.filePath("source.snapshot.json");
    qputenv("MODAVD_KEYMAP_DOCUMENT", source.toUtf8());
    qputenv("MODAVD_KEYMAP_CLI", QFileInfo(argv[1]).absoluteFilePath().toUtf8());
    qunsetenv("MODAVD_KEYMAP_ROOT");
    qunsetenv("MODAVD_KEYMAP_INSTANCE");

    EmulatorContainer container;
    EmulatorQtWindow window(&container);
    LeanTitleBar title(&container, false, true);
    auto* entry = title.keymapButton();
    if (!entry || entry->focusPolicy() != Qt::NoFocus) fail("Title button took keyboard focus");
    attachModavdKeymapEditor(entry, &window);
    if (!entry->toolTip().isEmpty() || entry->accessibleName() != modavdKeymapEditorTitle())
        fail("Title button lost its accessible name or gained a hover tooltip");
    entry->click();
    auto* editor = container.findChild<QDialog*>();
    if (!editor) fail("Editor did not open");
    auto* enabled = control<QCheckBox>(editor, "Enable mapping in copy", "在副本中启用映射");
    if (!enabled->isVisible() || enabled->isEnabled()) fail("Empty document allowed enabling");
    QString firstName;
    for (int n = 1; n <= 2; ++n) {
        QTimer::singleShot(0, [&, n] {
            auto* name = qobject_cast<QInputDialog*>(QApplication::activeModalWidget());
            if (!name) fail("Expected a profile name dialog");
            if (n == 1) firstName = name->textValue();
            else if (name->textValue() != firstName + " 2") fail("Duplicate default profile name");
            name->accept();
        });
        control<QPushButton>(editor, "New", "新建")->click();
    }

    for (bool on : {true, false}) {
        const auto target = dir.filePath(on ? "on.snapshot.json" : "off.snapshot.json");
        enabled->click();
        if (enabled->isChecked() != on) fail("Could not change the copy setting");
        QTimer::singleShot(0, [target] {
            auto* picker = qobject_cast<QFileDialog*>(QApplication::activeModalWidget());
            if (!picker) fail("Expected a destination picker");
            picker->selectFile(target);
            static_cast<QDialog*>(picker)->accept();
        });
        control<QPushButton>(editor, "Save a copy…", "另存副本…")->click();
        QElapsedTimer time;
        time.start();
        while (!enabled->isEnabled() && time.elapsed() < 5000) {
            QApplication::processEvents(QEventLoop::WaitForMoreEvents, 50);
        }
        QFile saved(target);
        if (!saved.open(QIODevice::ReadOnly)) fail("Snapshot was not saved");
        const auto copy = QJsonDocument::fromJson(saved.readAll()).object();
        if (copy.value("enabled") != on || copy.value("activeProfileId").toString().isEmpty() ||
            QFile::exists(source)) fail("Saved copy or original has the wrong state");
    }
}
