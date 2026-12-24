// SPDX-License-Identifier: Apache-2.0
// Build with the two patched directories and Qt Core/Gui on the include path.
#include "fishtank-presentation.h"
#include "display_slots.h"

#include <QCoreApplication>
#include <QPainter>

#include <cassert>
#include <cstdio>

using android::emulation::control::DisplaySlots;
using namespace fishtank;

struct Screen {
    QImage owned;
    void setFrame(const QImage& view) { owned = view.copy(); }
};

// A non-square odd width exercises packed RGB rows and both sets of axes.
static QImage pattern() {
    QImage image(7, 5, QImage::Format_RGB32);
    for (int y = 0; y < image.height(); ++y) {
        for (int x = 0; x < image.width(); ++x) {
            image.setPixel(x, y, qRgb(3 * x, 5 * y, 7 * x + y));
        }
    }
    return image;
}

static std::string packed(const QImage& image) {
    const auto rgb = image.convertToFormat(QImage::Format_RGB888);
    std::string bytes;
    for (int y = 0; y < rgb.height(); ++y) {
        bytes.append(reinterpret_cast<const char*>(rgb.constScanLine(y)), rgb.width() * 3);
    }
    return bytes;
}

static void orientations() {
    const QImage source = pattern();
    LatestFrame pending;
    LatestFrame::Frame frame;
    for (int raw = 0; raw < 4; ++raw) {
        auto input = source.transformed(QTransform().rotate(-90 * raw));
        auto bytes = packed(input);
        assert(pending.push(input.width(), input.height(), raw, 42, &bytes, {}));
        bytes.assign(input.sizeInBytes(), 'x'); // the next gRPC read
        assert(pending.take(&frame));
        Screen screen;
        assert(frame.install(screen));
        for (int android = 0; android < 4; ++android) {
            const int turns = correction(android, frame.rotation);
            const QRect dst(QPoint(3, 7), turned(input.size(), turns));
            QImage canvas(20, 20, QImage::Format_RGB32);
            canvas.fill(Qt::magenta);
            QPainter painter(&canvas);
            painter.setWorldTransform(toDisplay(dst, turns));
            painter.drawImage(QPoint(), screen.owned);
            painter.end();
            const auto wanted = source.transformed(QTransform().rotate(-90 * android));
            assert(canvas.copy(dst) == wanted);
            assert(canvas.pixelColor(2, 7) == QColor(Qt::magenta));
        }
    }
}

static void ownership() {
    constexpr int bytes = 7 * 5 * 3;
    alignas(8) unsigned char mem[DisplaySlots::kHeader + bytes * 2] = {};
    DisplaySlots writer(mem, bytes);
    auto region = std::make_shared<RgbSlots>(mem, bytes);
    LatestFrame pending;
    LatestFrame::Frame frame;
    auto send = [&](int n) {
        auto* slot = writer.Reserve(bytes);
        assert(slot);
        std::memset(slot, n, bytes);
        const int64_t tag = writer.Publish();
        std::string payload(reinterpret_cast<const char*>(&tag), sizeof(tag));
        return pending.push(n % 2 ? 7 : 5, n % 2 ? 5 : 7, n % 4,
                            100 + n, &payload, region);
    };
    assert(send(1));
    assert(pending.take(&frame));
    assert(send(2));
    assert(!send(3)); // one UI wakeup for two notifications
    Screen screen;
    assert(!frame.install(screen)); // slot 1 was already replaced
    assert(screen.owned.isNull());
    assert(pending.take(&frame));
    assert(frame.captured == 103 && frame.rotation == 3);
    assert(frame.install(screen));
    assert(screen.owned.pixel(6, 4) == qRgb(3, 3, 3));
    assert(!pending.take(&frame));
    assert(send(4));
    pending.disconnect();
    assert(!pending.take(&frame));
    assert(frame.stream != pending.stream());
    assert(screen.owned.pixel(6, 4) == qRgb(3, 3, 3));
    std::string bad(bytes + 1, 'x');
    assert(!pending.push(7, 5, 0, 1, &bad, {}));
    bad.resize(bytes);
    assert(!pending.push(-7, 5, 0, 1, &bad, {}));
    assert(!pending.push(7, 5, 4, 1, &bad, {}));
    assert(pending.push(7, 5, 0, 1, &bad, {}));
    assert(pending.take(&frame) && frame.stream == pending.stream());
    assert(frame.install(screen));
}

static void interaction() {
    FishtankView v;
    const QRect target(15, 8, 900, 480);
    assert(!v.ready());
    v.current.stream = v.pending.stream();
    assert(!v.accepts(100));
    v.display = 0;
    v.invalidate();
    const auto first = v.revision;
    v.after = 100;
    assert(!v.accepts(99));
    assert(v.accepts(100));
    assert(!v.ready()); // no paint
    v.fresh = true;
    assert(v.hitArea(target, target, 2).isEmpty()); // half turn
    assert(v.hitArea(target.adjusted(30, 0, -30, 0), target, 0).isEmpty());
    v.content = v.hitArea(target.adjusted(1, 0, 0, -1), target, 0);
    assert(v.ready());
    assert(!v.contains(target.topLeft()));
    assert(v.contains(target.center()));
    v.display = 3;
    v.invalidate();
    v.display = 0;
    v.invalidate();
    assert(v.revision != first && !v.ready() && !v.accepts(101));
    v.after = 200;
    assert(!v.accepts(199));
    v.fresh = true;
    v.content = v.hitArea(target, target, 0);
    assert(v.ready());
    v.pending.disconnect(); // even before the queued UI reset
    assert(!v.ready() && !v.accepts(201));
    assert(!v.contains(target.center()));
    v.paused = true;
    v.current.stream = v.pending.stream();
    assert(!v.ready());
    assert(!v.contains(target.center()));
}

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    orientations();
    ownership();
    interaction();
    std::puts("16 rotations, packed RGB, ownership, viewport and reconnect passed");
}
