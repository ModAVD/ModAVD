#include "android/skin/qt/fishtank-game-fps.h"
#include <QApplication>
#include <QEventLoop>
#include <QImage>
#include <cstdio>
#include <cstdlib>
using namespace fishtank_game_fps;
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr,"failed %d: %s\n",__LINE__,#x); std::exit(1); } } while (0)
static void wait(int ms) { QEventLoop l; QTimer::singleShot(ms,&l,&QEventLoop::quit); l.exec(); }
static const auto focus=QStringLiteral("topResumedActivity=ActivityRecord{a6ee9 u0 qa.demo/.Main t21}");
static const auto ownership=QStringLiteral(
    "RequestedLayerState{ActivityRecord{a6ee9 u0 qa.demo/.Main t21}#10 parentId=2}\n"
    "RequestedLayerState{VRI-qa.demo/qa.demo.Main#12 parentId=10}\n"
    "RequestedLayerState{anonymous-buffer#13 parentId=12}\n"
    "RequestedLayerState{colored-overlay#14 parentId=12}\n"
    "RequestedLayerState{full-size-but-unrelated#99 parentId=8}\n");
static const auto mainLayer=QStringLiteral("  Layer [12] VRI-qa.demo/qa.demo.Main#12\n"
    "    visible reason= buffer=3 frame=4\n    bounds={0,0,1280,720}\n");
static const auto mainName=QStringLiteral("VRI-qa.demo/qa.demo.Main#12");
static QString extra(int id,int w,int h,bool visible=true) {
    return QString("  Layer [%1] generic\n    %2\n    bounds={0,0,%3,%4}\n").arg(id)
        .arg(visible ? "visible reason= buffer=2 frame=121 contentDirty" : "invisible reason=hidden by parent")
        .arg(w).arg(h);
}
static QString history(int fps,int start,int n) {
    QString s="16666666\n";
    for(int i=0;i<n;++i) {
        const auto stamp=1000000000LL+qRound64((start+i)*(1e9/fps));
        s+=QString("0 %1 %2\n").arg(stamp+(i+1)).arg(stamp);
    }
    return s;
}
static void test() {
    const auto activity=focusedActivity(focus);
    CHECK(activity=="qa.demo/.Main");
    CHECK(bufferLayer(ownership,mainLayer,activity,focus)==mainName);
    CHECK(bufferLayer(ownership,mainLayer+extra(13,1280,720)+extra(14,100,100),activity,focus)=="anonymous-buffer#13");
    CHECK(bufferLayer(ownership,mainLayer+extra(13,500,500)+extra(14,100,100),activity,focus)==mainName);
    CHECK(bufferLayer(ownership,mainLayer+extra(13,1280,720)+extra(14,1280,720),activity,focus).isEmpty());
    CHECK(bufferLayer(ownership,mainLayer+extra(13,1280,720,false)+extra(99,1280,720),activity,focus)==mainName);
    CHECK(bufferLayer(ownership,extra(13,1280,720),activity,focus)=="anonymous-buffer#13");
    CHECK(bufferLayer(ownership,extra(99,1280,720),activity,focus).isEmpty());
    CHECK(bufferLayer(ownership,mainLayer,activity,"topResumedActivity=ActivityRecord{b6ee9 u0 qa.demo/.Main t22}").isEmpty());
    CHECK(frameReadyTimes("16666666\n0 9 9223372036854775807\n0 30 11\n0 40 11\n").size()==1);
    Sample sample;
    CHECK(sample.rate(mainName,history(24,0,60))==-1);
    CHECK(sample.rate(mainName,history(24,24,60))==24);
    CHECK(sample.rate(mainName,history(24,24,60))==-1);
    CHECK(sample.rate("another",history(48,0,60))==-1);
    CHECK(sample.rate("another",history(48,48,60))==48);
    CHECK(badgeText(155)=="155FPS");
    CHECK(badgeText(0)=="--FPS" && badgeText(-1)=="--FPS");
}
class ProbeWidget : public QWidget {
public:
    FishtankGameFps fps{this,[this](const QString& cmd,FishtankGameFps::Reply cb) {
        ++requests;
        if(cmd.contains("--list")) {
            cb(focus+"\nMODAVD_LAYER_LIST\n"+ownership+"\nMODAVD_LAYER_FRONTEND\n"+mainLayer);
        } else if(cmd.contains("--latency")) {
            if(fresh) start+=24;
            cb(history(24,start,60)+"\nMODAVD_FPS_FOCUS\n"+(focused?focus:"topResumedActivity=ActivityRecord{beef u0 qa.other/.Other t22}"));
        } else CHECK(false);
    }};
    int requests=0,start=0;
    bool fresh=true,focused=true;
    void paintEvent(QPaintEvent* e) override { QPainter p(this); p.fillRect(rect(),Qt::white); fps.paint(p,rect(),devicePixelRatioF(),*e); }
    bool visibleBadge() { return grab().toImage().pixelColor(12,14)!=QColor(Qt::white); }
    QImage badge() { return grab(QRect(8,8,75,28)).toImage(); }
};
int main(int argc,char** argv) {
    QApplication app(argc,argv);
    test();
    qunsetenv("MODAVD_SHOW_FPS");
    ProbeWidget w;
    w.resize(480,200); w.show(); wait(80);
    CHECK(w.requests==0 && !w.visibleBadge());
    w.findChild<QShortcut*>()->activated(); wait(50);
    CHECK(w.visibleBadge());
    wait(1400);
    CHECK(w.requests>=4 && w.visibleBadge());
    w.fresh=false; wait(1100);
    CHECK(w.visibleBadge());
    w.fresh=true; wait(1100);
    CHECK(w.visibleBadge());
    w.focused=false; wait(1100);
    CHECK(w.visibleBadge());
    w.findChild<QShortcut*>()->activated(); wait(30);
    CHECK(!w.visibleBadge());
    w.findChild<QShortcut*>()->activated(); wait(50); w.hide();
    const int before=w.requests; wait(1100);
    CHECK(w.requests==before);
    std::puts("foreground FPS: main/generic dominant buffers, hidden/ambiguous rejection, fresh timestamps and persistent placeholder OK");
}



