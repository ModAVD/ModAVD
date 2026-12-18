#include "android/skin/qt/fishtank-game-fps.h"
#include <QApplication>
#include <QElapsedTimer>
#include <QEventLoop>
#include <QImage>
#include <QProcess>
#include <cstdio>

using namespace fishtank_game_fps;
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "failed at %d: %s\n", __LINE__, #x); std::exit(1); } } while (0)
static void wait(int ms) { QEventLoop loop; QTimer::singleShot(ms, &loop, &QEventLoop::quit); loop.exec(); }

static QString hist(int fps, int start, int n) {
    QString s = "16666666\n";
    for (int i = 0; i < n; ++i) {
        const auto stamp = 1000000000LL + qRound64((start+i)*(1e9/fps));
        s += QString("0\t%1\t%2\n").arg(stamp + i * i * 91).arg(stamp);
    }
    return s;
}
static void unitTest() {
    const QString first = "topResumedActivity=ActivityRecord{a6ee9 u0 qa.game/.Main t21}";
    const QString other = "topResumedActivity=ActivityRecord{b6ee9 u0 qa.other/.Main t22}";
    const QString activity = focusedActivity(first);
    CHECK(activity == "qa.game/.Main");
    CHECK(focusedActivity(first + "\n" + other).isEmpty());
    const QString target = "af12 SurfaceView[qa.game/qa.game.Main](BLAST)#42";
    const QString listing = "RequestedLayerState{" + target + " parentId=12}\n";
    CHECK(bufferLayer(listing + "RequestedLayerState{0211 SurfaceView[qa.game2/qa.game.Main](BLAST)#69 parentId=13}", activity) == target);
    CHECK(bufferLayer(listing + "RequestedLayerState{af13 SurfaceView[qa.game/qa.game.Main](BLAST)#43 parentId=12}", activity).isEmpty());
    CHECK(bufferLayer("RequestedLayerState{af12 SurfaceView[qa.game/qa.game.Main]#42 parentId=12}", activity).isEmpty());
    CHECK(frameReadyTimes("16666666\n").empty());
    CHECK(frameReadyTimes("16666666\n0 10 9223372036854775807\n0 30 11\n0 40 11\n").size() == 1);
    Sample sampler;
    CHECK(sampler.rate(target, hist(24,0,36)) == -1);
    CHECK(sampler.rate(target, hist(24,20,40)) == 24);
    CHECK(sampler.rate(target, hist(24,20,40)) == -1);
    CHECK(sampler.rate("different", hist(48,0,64)) == -1);
    CHECK(sampler.rate("different", hist(48,63,64)) == 48);
    CHECK(sampler.rate("different", hist(48,127,64)) == 48);
    CHECK(sampler.rate("different", hist(48,0,64)) == -1);
    CHECK(sampler.rate("different", "16666666\n") == -1);
    CHECK(badgeText(155) == "155FPS");
}

class ProbeWidget : public QWidget {
public:
    FishtankGameFps fps{this,[this](const QString& cmd, FishtankGameFps::Reply cb) {
        ++requests;
        if (cmd.contains("--list")) {
            cb("topResumedActivity=ActivityRecord{a6ee9 u0 qa.game/.Main t21}\n"
               "MODAVD_LAYER_LIST\nRequestedLayerState{af12 SurfaceView[qa.game/qa.game.Main](BLAST)#42 parentId=12}");
        } else if (cmd.startsWith("cmd game")) {
            cb("qa.game current mode: standard, available game modes: [standard,custom]");
        } else if (cmd.contains("--latency")) {
            if (frames) start+=24;
            cb(hist(24,start,40)+"\nMODAVD_FPS_FOCUS\n"
              + (foreground ? "topResumedActivity=ActivityRecord{a6ee9 u0 qa.game/.Main t21}"
                             : "topResumedActivity=ActivityRecord{b6ee9 u0 qa.other/.Main t22}"));
        } else { CHECK(false); }
    }};
    int requests=0, start=0;
    bool frames=true, foreground=true;
    void paintEvent(QPaintEvent* e) override {
        QPainter p(this);
        p.fillRect(rect(),Qt::white);
        fps.paint(p,rect(),devicePixelRatioF(),*e);
    }
    bool badgeVisible() {
        const auto im=grab().toImage();
        return im.pixelColor(qRound(12*devicePixelRatioF()),qRound(14*devicePixelRatioF())) != QColor(Qt::white);
    }
};
int main(int argc, char** argv) {
    QApplication app(argc,argv);
    unitTest();
    qunsetenv("MODAVD_SHOW_FPS");
    ProbeWidget w;
    w.resize(480,200); w.show();
    wait(90);
    CHECK(w.requests==0 && !w.badgeVisible());
    w.findChild<QShortcut*>()->activated();
    wait(1150);
    CHECK(w.requests>=5 && w.badgeVisible());
    w.frames=false;
    wait(1100);
    CHECK(!w.badgeVisible());
    w.frames=true;
    wait(1100);
    CHECK(w.badgeVisible());
    w.foreground=false;
    wait(1100);
    CHECK(!w.badgeVisible());
    w.foreground=true;
    wait(2200);
    CHECK(w.badgeVisible());
    w.hide();
    const int before=w.requests;
    wait(1100);
    CHECK(w.requests==before);
    std::puts("game FPS: guest third column, unique layer, stale/switch/hide, default-off and badge format OK");
}
