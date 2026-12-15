#pragma once
#include "android/skin/qt/emulator-container.h"
#include "android/skin/qt/modavd-keymap.h"

// Supply a guest viewport to the real Qt editor without starting a VM.
class EmulatorQtWindow : public QWidget {
    Q_OBJECT
public:
    explicit EmulatorQtWindow(EmulatorContainer* parent)
        : QWidget(parent), runtime(qEnvironmentVariable("MODAVD_KEYMAP_DOCUMENT"),
              {[](ModavdKeymap::Touch, int, QPointF) {}, [](int, bool) {},
               [this] { emit keymapStatusChanged(); }}) {
        resize(parent->size());
        runtime.viewportChanged(keymapGuestSize(), 0);
    }
    ModavdKeymap runtime;
    QRect keymapContentRect() const { return rect(); }
    QSize keymapGuestSize() const { return size(); }
    int keymapGuestRotation() const { return 0; }
    bool keymapHintsVisible() const { return runtime.hintsVisible(); }
    QString keymapStatus() const { return runtime.status(false); }
    const QJsonObject& keymapDocument() const { return runtime.document(); }
    void setKeymapEditing(bool value) { runtime.setEditing(value); }
    void setKeymapPaused(bool value) { runtime.setPaused(value); }
    bool reloadKeymap() { return runtime.reload(); }
    EmulatorContainer* containerWindow() const { return parentWidget(); }
    void returnToGameControls() {}
    bool safeShutdownInProgress() const { return false; }
signals:
    void keymapStatusChanged();
};
