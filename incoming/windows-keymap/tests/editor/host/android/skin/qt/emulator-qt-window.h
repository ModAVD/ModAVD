#pragma once

#include "android/skin/qt/emulator-container.h"
#include <QJsonObject>

// The editor needs a display and a parent window. This test never runs a guest.
class EmulatorQtWindow : public QWidget {
    Q_OBJECT
public:
    using QWidget::QWidget;
    EmulatorContainer* containerWindow() const { return parentWidget(); }
    QSize keymapGuestSize() const { return {1280, 720}; }
    int keymapGuestRotation() const { return 0; }
    QRect keymapContentRect() const { return rect(); }
    QJsonObject keymapDocument() const { return {}; }
    bool keymapHintsVisible() const { return false; }
    QString keymapStatus() const { return {}; }
    bool safeShutdownInProgress() const { return false; }
    bool reloadKeymap() { return false; }
    void setKeymapEditing(bool) {}
    void setKeymapPaused(bool) {}
    void returnToGameControls() {}
signals:
    void keymapStatusChanged();
};
