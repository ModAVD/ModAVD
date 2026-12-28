// SPDX-License-Identifier: AGPL-3.0-or-later
#include "volume-control.h"
#include <QApplication>
#include <QDir>
#include <QFile>
#include <QTemporaryDir>
#include <QVector>

#define CHECK(condition) do { if (!(condition)) qFatal("Failed at %d: %s", __LINE__, #condition); } while (0)

using modavd::linux_ui::VolumeControl;
using modavd::linux_ui::hasAudioOutput;

int main(int argc, char** argv) {
    QApplication app(argc, argv);
    QTemporaryDir tmp;
    CHECK(tmp.isValid());
    const auto dir = tmp.filePath("avd/mas_12.avd");
    CHECK(QDir().mkpath(dir));
    auto write = [&](QString name, QByteArray data) {
        QFile f(dir + "/" + name);
        CHECK(f.open(QIODevice::WriteOnly | QIODevice::Truncate));
        CHECK(f.write(data) == data.size());
    };
    write("config.ini", "hw.audioOutput=yes\n");
    CHECK(!hasAudioOutput(tmp.path(), "12"));
    write("hardware-qemu.ini", "hw.audioOutput = false\navd.name = mas_12\n");
    CHECK(!hasAudioOutput(tmp.path(), "12"));
    write("hardware-qemu.ini", "hw.audioOutput = true\navd.name = mas_4\n");
    CHECK(!hasAudioOutput(tmp.path(), "12"));
    write("config.ini", "hw.audioOutput=no\n");
    write("hardware-qemu.ini", "hw.audioOutput = true\r\navd.name = mas_12\r\n");
    CHECK(hasAudioOutput(tmp.path(), "12"));
    CHECK(!hasAudioOutput(tmp.path(), "1"));

    QWidget host;
    QHBoxLayout row(&host);
    QPushButton volume, back, home, minimize;
    for (auto* b : {&volume, &back, &home, &minimize}) row.addWidget(b);
    static QVector<int> keys;
    new VolumeControl(&volume, &home, [](int key, bool down) { keys << (down ? key : -key); });
    CHECK(row.indexOf(&volume) == row.indexOf(&home) + 1);
    CHECK(row.indexOf(&volume) < row.indexOf(&minimize));
    CHECK(volume.focusPolicy() == Qt::NoFocus && !volume.accessibleName().isEmpty());
    const QStringList panel{"am", "start", "--activity-single-top", "-a",
                            "android.settings.panel.action.VOLUME", "-p", "com.android.settings"};
    CHECK(VolumeControl::panelCommand() == panel);
    auto wheel = [&](int pixels, int angle, Qt::ScrollPhase phase = Qt::NoScrollPhase) {
        QWheelEvent e({}, {}, {0, pixels}, {0, angle}, Qt::NoButton, Qt::NoModifier, phase, false);
        e.ignore();
        QApplication::sendEvent(&volume, &e);
        CHECK(e.isAccepted());
    };
    wheel(0, 60);
    CHECK(keys.empty());
    wheel(0, 60);
    wheel(0, -240);
    const QVector<int> notches{KEY_VOLUMEUP, -KEY_VOLUMEUP,
                              KEY_VOLUMEDOWN, -KEY_VOLUMEDOWN, KEY_VOLUMEDOWN, -KEY_VOLUMEDOWN};
    CHECK(keys == notches);
    keys.clear();
    wheel(0, 80);
    QEvent leave(QEvent::Leave);
    QApplication::sendEvent(&volume, &leave);
    wheel(0, 60);
    wheel(0, -70);
    wheel(16, 0, Qt::ScrollBegin);
    wheel(100, 0, Qt::ScrollMomentum);
    CHECK(keys.empty());
    wheel(16, 0, Qt::ScrollUpdate);
    wheel(0, 0, Qt::ScrollEnd);
    CHECK(keys == QVector<int>({KEY_VOLUMEUP, -KEY_VOLUMEUP}));
    keys.clear();
    wheel(-1000, 0);
    CHECK(keys.size() == 8);
    for (int i = 0; i < keys.size(); ++i)
        CHECK(keys[i] == (i % 2 ? -KEY_VOLUMEDOWN : KEY_VOLUMEDOWN));
    return 0;
}
