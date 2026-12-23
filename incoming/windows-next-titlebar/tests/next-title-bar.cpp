// Copyright 2026 qiyinxi
// SPDX-License-Identifier: Apache-2.0
//
// Drives NextTitleBar without an emulator: the layout at every width, clicks,
// panels and keys. See README.md for how to build it. With --shots <folder> it
// also writes pictures of the states that are hard to get at by hand.
#include <QAccessible>
#include <QApplication>
#include <QCoreApplication>
#include <QDir>
#include <QEvent>
#include <QKeyEvent>
#include <QMouseEvent>
#include <QPainter>
#include <QPixmap>
#include <QPushButton>
#include <QScrollArea>
#include <QScrollBar>
#include <QSet>
#include <QTimer>
#include <QWheelEvent>

#include <gtest/gtest.h>

#include <algorithm>

#include "android/next-title-bar-logic.h"
#include "android/skin/qt/next-panel.h"
#include "android/skin/qt/next-title-bar.h"
#include "android/skin/qt/next-volume.h"

namespace nb = android::next_title_bar;

// The key mapping editor is not part of this program.
QString modavdKeymapEditorTitle() { return QStringLiteral("Key mapping"); }
QString modavdKeymapStopTitle(bool) { return QStringLiteral("Stop mapping"); }

namespace {

QString shots;

QIcon tile(const QColor& color) {
    QPixmap picture(48, 48);
    picture.fill(color);
    return QIcon(picture);
}

// QWidget::render() draws hidden children too.
void draw(QPainter& painter, QWidget* widget, QPoint at) {
    widget->render(&painter, at, QRegion(), {});
    for (auto* child : widget->children()) {
        auto* visible = qobject_cast<QWidget*>(child);
        if (visible && !visible->isHidden() && !visible->isWindow()) {
            draw(painter, visible, at + visible->pos());
        }
    }
}

class Window final : public QWidget {
public:
    explicit Window(QSize size, bool volume = true, bool keymap = true)
        : bar(this, volume, keymap) {
        setWindowTitle(QStringLiteral("emu-1"));
        setWindowIcon(tile(QColor(0xb0, 0x60, 0x40)));
        bar.enableAppTabs();
        QObject::connect(&bar, &LeanTitleBar::appTabActivated, this,
                         [this](const QString& id) { activated << id; });
        QObject::connect(&bar, &LeanTitleBar::appTabClosed, this,
                         [this](const QString& id) { closed << id; });
        bar.setRotateAvailable(true, {});
        take(size);
        show();
        settle();
    }

    void take(QSize size) {
        resize(size);
        bar.setGeometry(0, 0, size.width(), NextTitleBar::kHeight);
        settle();
    }

    static QString name(int app) {
        static const QStringList names = {"明日方舟", "设置", "浏览器", "文件", "相机",
                                          "A rather long name of an app", "日历", "时钟"};
        return names[app % names.size()];
    }

    void apps(int count, const QString& active, bool waiting = false) {
        QList<LeanTitleBar::AppTab> tabs;
        for (int i = 0; i < count; ++i) {
            tabs.append({QStringLiteral("app%1").arg(i), name(i),
                         tile(QColor::fromHsv(i * 45 % 360, 150, 160)), true});
        }
        bar.setAppTabs(tabs, active, waiting);
        bar.setAppTabsEnabled(true);
        settle();
    }

    static void settle() {
        QCoreApplication::sendPostedEvents();
        QCoreApplication::processEvents();
        QCoreApplication::sendPostedEvents(nullptr, QEvent::DeferredDelete);
        QCoreApplication::processEvents();
    }

    QPushButton* find(const char* name) const {
        for (auto* button : bar.findChildren<QPushButton*>()) {
            if (button->isVisibleTo(&bar) &&
                (button->accessibleName() == QString::fromUtf8(name) ||
                 button->objectName() == QLatin1String(name))) {
                return button;
            }
        }
        return nullptr;
    }

    static next_ui::Panel* panel() {
        return dynamic_cast<next_ui::Panel*>(QApplication::activePopupWidget());
    }

    static QPushButton* row(const char* name) {
        for (auto* button : panel()->findChildren<QPushButton*>()) {
            if (!button->isHidden() && button->accessibleName() == QString::fromUtf8(name)) {
                return button;
            }
        }
        return nullptr;
    }

    // Presses at |at| on the screen the way Qt hands a press to an open panel.
    static void pressPanel(const QPoint& at) {
        auto* to = panel();
        const QPointF local = to->mapFromGlobal(at);
        QMouseEvent press(QEvent::MouseButtonPress, local, at, Qt::LeftButton,
                          Qt::LeftButton, Qt::NoModifier);
        QCoreApplication::sendEvent(to, &press);
        settle();
    }

    static void key(int key) {
        // As Qt does it: to the row with the focus, if there is one.
        QWidget* to = panel()->focusWidget() ? panel()->focusWidget() : panel();
        QKeyEvent press(QEvent::KeyPress, key, Qt::NoModifier);
        QApplication::sendEvent(to, &press);
        settle();
    }

    void picture(const char* name) {
        if (shots.isEmpty()) {
            return;
        }
        settle();
        const qreal ratio = 2;
        QPixmap all(QSize(width(), std::min(height(), 330)) * ratio);
        all.setDevicePixelRatio(ratio);
        all.fill(QColor(0x1b, 0x21, 0x40));
        QPainter painter(&all);
        draw(painter, &bar, {});
        for (auto* child : findChildren<QWidget*>(Qt::FindDirectChildrenOnly)) {
            if (dynamic_cast<next_ui::Notice*>(child)) {
                draw(painter, child, child->pos());
            }
        }
        if (auto* open = panel()) {
            draw(painter, open, open->pos() - mapToGlobal(QPoint()));
        }
        painter.end();
        all.save(QDir(shots).filePath(QLatin1String(name) + QStringLiteral(".png")));
    }

    NextTitleBar bar;
    QStringList activated;
    QStringList closed;
    int pressed = 0;

protected:
    void mousePressEvent(QMouseEvent*) override { ++pressed; }
};

// Every visible control of the title bar, tabs without what is on them.
QList<QPushButton*> controls(const NextTitleBar& bar) {
    QList<QPushButton*> found;
    for (auto* button : bar.findChildren<QPushButton*>(Qt::FindDirectChildrenOnly)) {
        if (button->isVisibleTo(&bar)) {
            found << button;
        }
    }
    std::sort(found.begin(), found.end(),
              [](auto* a, auto* b) { return a->x() < b->x(); });
    return found;
}

QPoint middle(QWidget* widget) {
    return widget->mapToGlobal(widget->rect().center());
}

}  // namespace

TEST(NextTitleBar, NothingOverlapsAtAnyWidth) {
    Window window({1280, 764});
    for (bool stop : {false, true}) {
        window.bar.setKeymapStopState(stop, false);
        for (int apps : {0, 1, 2, 3, 8}) {
            for (const QString& active : {QString(), QStringLiteral("app%1").arg(apps - 1)}) {
                window.apps(apps, apps ? active : QString());
                for (bool portrait : {false, true}) {
                    for (int width = 200; width <= 1300; width += 7) {
                        window.take({width, portrait ? width * 2 : NextTitleBar::kHeight + width / 2});
                        const auto all = controls(window.bar);
                        // Windows are not made taller than the screen.
                        const bool upright = window.height() - NextTitleBar::kHeight > width;
                        SCOPED_TRACE(testing::Message() << width << (portrait ? " portrait " : " landscape ")
                                                        << apps << " apps, active " << active.toStdString()
                                                        << (stop ? ", stop" : ""));
                        int right = 0, tabsRight = 0;
                        for (auto* button : all) {
                            ASSERT_GE(button->x(), right) << button->accessibleName().toStdString();
                            right = button->x() + button->width();
                            if (button->x() < window.bar.buttonsLeft()) {
                                tabsRight = right;
                            }
                        }
                        ASSERT_EQ(right, width);
                        ASSERT_TRUE(std::any_of(all.begin(), all.end(), [&](auto* button) {
                            return button->x() == window.bar.buttonsLeft();
                        }));
                        if (tabsRight) {
                            ASSERT_GE(window.bar.buttonsLeft() - tabsRight,
                                      stop ? nb::kDragRoomBesideStop : nb::kDragRoom);
                            ASSERT_EQ(window.bar.appTabClientRect().right() + 1, tabsRight);
                        } else {
                            ASSERT_LT(width, 270);
                            ASSERT_TRUE(window.bar.appTabClientRect().isEmpty());
                        }
                        ASSERT_TRUE(window.find("leanMore"));
                        ASSERT_TRUE(window.find("leanClose"));
                        ASSERT_EQ(stop, window.find("modavdKeymapStopButton") != nullptr);
                        QStringList tabs;
                        QSet<int> widths;
                        for (auto* button : all) {
                            if (button->objectName() == QLatin1String("leanAppTab")) {
                                tabs << button->accessibleName();
                                widths << button->width();
                            }
                        }
                        if (upright || !apps) {
                            ASSERT_TRUE(tabs.isEmpty());
                        } else if (!tabs.isEmpty()) {
                            // All as wide as the instance's own, and the app
                            // in front is one of them.
                            widths << window.find("leanDesktopTab")->width();
                            ASSERT_EQ(widths.size(), 1);
                            ASSERT_GE(*widths.begin(), nb::kTabMin);
                            if (!active.isEmpty()) {
                                ASSERT_TRUE(tabs.contains(Window::name(apps - 1)));
                            }
                        }
                    }
                }
            }
        }
    }
}

TEST(NextTitleBar, TabsAndCrosses) {
    Window window({1280, 764});
    window.apps(3, "app1");
    window.find("设置")->click();
    window.find("浏览器")->click();
    window.find("leanDesktopTab")->click();
    EXPECT_EQ(window.activated, QStringList({"app1", "app2", ""}));
    auto* tab = window.find("设置");
    auto* cross = tab->findChild<QPushButton*>();
    ASSERT_TRUE(cross && cross->isVisibleTo(tab));
    window.activated.clear();
    // The click itself takes the tab away.
    QObject::connect(&window.bar, &LeanTitleBar::appTabClosed, &window,
                     [&window] { window.apps(1, "app0"); });
    cross->click();
    Window::settle();
    EXPECT_EQ(window.closed, QStringList("app1"));
    EXPECT_TRUE(window.activated.isEmpty());
    EXPECT_FALSE(window.find("设置"));
}

TEST(NextTitleBar, DraggingATabIsNoClick) {
    Window window({1280, 764});
    window.apps(2, "app0");
    auto* tab = window.find("设置");
    const auto send = [tab](QEvent::Type type, QPointF at, Qt::MouseButtons held) {
        QMouseEvent event(type, at, tab->mapToGlobal(at),
                          type == QEvent::MouseMove ? Qt::NoButton : Qt::LeftButton,
                          held, Qt::NoModifier);
        QCoreApplication::sendEvent(tab, &event);
    };
    send(QEvent::MouseButtonPress, {40, 20}, Qt::LeftButton);
    send(QEvent::MouseMove, {90, 24}, Qt::LeftButton);
    send(QEvent::MouseMove, {60, 20}, Qt::LeftButton);
    send(QEvent::MouseButtonRelease, {60, 20}, Qt::NoButton);
    EXPECT_TRUE(window.activated.isEmpty());
    // A shaky click still is one.
    send(QEvent::MouseButtonPress, {40, 20}, Qt::LeftButton);
    send(QEvent::MouseMove, {42, 21}, Qt::LeftButton);
    send(QEvent::MouseButtonRelease, {42, 21}, Qt::NoButton);
    EXPECT_EQ(window.activated, QStringList("app1"));
}

TEST(NextTitleBar, APressBesideAPanelIsAClickOnTheButtonThere) {
    Window window({1280, 764});
    window.apps(2, "app0");
    int backs = 0;
    QObject::connect(window.bar.backButton(), &QPushButton::clicked, &window, [&] { ++backs; });
    auto* more = window.find("leanMore");

    more->click();
    ASSERT_TRUE(Window::panel());
    Window::pressPanel(middle(window.bar.backButton()));
    EXPECT_FALSE(Window::panel());
    EXPECT_EQ(backs, 1);

    // On the button it belongs to it only closes the panel.
    more->click();
    ASSERT_TRUE(Window::panel());
    Window::pressPanel(middle(more));
    EXPECT_FALSE(Window::panel());

    // The picture must not see it.
    more->click();
    Window::pressPanel(window.mapToGlobal(QPoint(20, 600)));
    EXPECT_FALSE(Window::panel());
    EXPECT_EQ(window.pressed, 0);
    EXPECT_EQ(backs, 1);

    // A tab, through the edge of the panel's shadow too.
    more->click();
    Window::pressPanel(middle(window.find("设置")));
    EXPECT_EQ(window.activated, QStringList("app1"));
}

TEST(NextTitleBar, TheMenu) {
    Window window({1280, 764});
    window.apps(0, "");
    int rotations = 0, pictures = 0, editors = 0;
    QObject::connect(window.bar.rotateButton(), &QPushButton::clicked, &window, [&] { ++rotations; });
    QObject::connect(window.bar.keymapButton(), &QPushButton::clicked, &window, [&] { ++editors; });
    QObject::connect(&window.bar, &NextTitleBar::screenshotRequested, &window, [&] { ++pictures; });
    window.bar.setRotateNote([] { return QStringLiteral("转为竖屏"); });
    auto* more = window.find("leanMore");

    more->click();
    ASSERT_TRUE(Window::row("旋转屏幕"));
    Window::row("旋转屏幕")->click();
    Window::settle();
    EXPECT_FALSE(Window::panel());
    EXPECT_EQ(rotations, 1);

    // With the keyboard: down to the third row, and round.
    more->click();
    Window::key(Qt::Key_Down);
    Window::key(Qt::Key_Down);
    Window::key(Qt::Key_Down);
    Window::key(Qt::Key_Return);
    EXPECT_FALSE(Window::panel());
    EXPECT_EQ(pictures, 1);
    more->click();
    Window::key(Qt::Key_Escape);
    EXPECT_FALSE(Window::panel());

    // It follows what happens while it is open.
    more->click();
    window.bar.setRotating(true);
    Window::settle();
    ASSERT_TRUE(Window::row("正在旋转…"));
    EXPECT_FALSE(Window::row("正在旋转…")->isEnabled());
    window.bar.setRotating(false);
    window.bar.setRotateAvailable(false, QStringLiteral("没找到 adb"));
    Window::settle();
    EXPECT_FALSE(Window::row("旋转屏幕")->isEnabled());
    EXPECT_EQ(Window::row("旋转屏幕")->accessibleDescription(), QStringLiteral("没找到 adb"));
    Window::key(Qt::Key_Escape);

    // What has no room on the title bar is in the menu.
    window.take({300, 640});
    EXPECT_FALSE(window.bar.backButton()->isVisible());
    more->click();
    EXPECT_TRUE(Window::row("返回"));
    EXPECT_TRUE(Window::row("桌面"));
    window.take({301, 640});
    EXPECT_FALSE(Window::panel()) << "a panel must not stay where the window was";
}

TEST(NextTitleBar, OneTabListsTheApps) {
    Window window({360, 684});
    window.apps(3, "app1");
    window.find("leanDesktopTab")->click();
    ASSERT_TRUE(Window::panel());
    EXPECT_TRUE(window.activated.isEmpty());
    for (const char* name : {"桌面", "明日方舟", "设置", "浏览器", "关闭 设置"}) {
        EXPECT_TRUE(Window::row(name)) << name;
    }
    // Several can be closed one after the other.
    QObject::connect(&window.bar, &LeanTitleBar::appTabClosed, &window,
                     [&window] { window.apps(2 - static_cast<int>(window.closed.size()) + 1, "app0"); });
    Window::row("关闭 浏览器")->click();
    Window::settle();
    ASSERT_TRUE(Window::panel());
    EXPECT_FALSE(Window::row("浏览器"));
    Window::row("设置")->click();
    Window::settle();
    EXPECT_FALSE(Window::panel());
    EXPECT_EQ(window.activated, QStringList("app1"));
    // Without an app it is the home screen's.
    window.apps(0, "");
    window.find("leanDesktopTab")->click();
    EXPECT_FALSE(Window::panel());
    EXPECT_EQ(window.activated.back(), QString());
}

TEST(NextTitleBar, TheArrowListsTheRest) {
    Window window({760, 471});
    window.apps(8, "app7");
    ASSERT_TRUE(window.find("时钟")) << "the app in front keeps its tab";
    window.find("leanAppTabsOverflow")->click();
    ASSERT_TRUE(Window::panel());
    EXPECT_FALSE(Window::row("时钟"));
    EXPECT_FALSE(Window::row("桌面"));
    EXPECT_TRUE(Window::row("日历"));
    // Once all fit again there is no list to show.
    window.apps(1, "app0");
    EXPECT_FALSE(Window::panel());
}

TEST(NextTitleBar, WhileAndroidStarts) {
    Window window({1280, 764});
    window.bar.setAppTabsEnabled(false);
    window.bar.setBootCovered(true);
    Window::settle();
    EXPECT_TRUE(window.bar.appTabClientRect().isEmpty()) << "the name is there to drag";
    EXPECT_FALSE(window.bar.backButton()->isEnabled());
    EXPECT_TRUE(window.bar.closeButton()->isEnabled());
    window.find("leanMore")->click();
    for (const char* name : {"按键映射", "旋转屏幕", "截图"}) {
        EXPECT_FALSE(Window::row(name)->isEnabled()) << name;
        EXPECT_EQ(Window::row(name)->accessibleDescription(), QStringLiteral("等安卓开机完成"));
    }
    Window::key(Qt::Key_Escape);
    window.bar.setBootCovered(false);
    window.apps(1, "app0");
    EXPECT_TRUE(window.bar.backButton()->isEnabled());
    EXPECT_FALSE(window.bar.appTabClientRect().isEmpty());
    window.bar.setButtonsEnabled(false);
    for (auto* button : controls(window.bar)) {
        EXPECT_FALSE(button->isEnabled()) << button->accessibleName().toStdString();
    }
}

TEST(NextTitleBar, NamesKeepTheirNumber) {
    Window window({360, 684});
    window.setWindowTitle(QStringLiteral("一个很长很长的实例名字 12"));
    window.apps(1, "app0");
    auto* tab = window.find("leanDesktopTab");
    EXPECT_LE(tab->x() + tab->width(), 360 - 228 - nb::kDragRoom);
    EXPECT_EQ(tab->toolTip(), QStringLiteral("<qt>一个很长很长的实例名字 12</qt>"));
    window.picture("long-name");
}

TEST(NextTitleBar, TheStopButtonDoesNotFoldTheTabs) {
    // 1280 x 720 on a 200 % screen, and where the volume button would cost them.
    for (const auto& [width, stop] : std::initializer_list<std::pair<int, bool>>{
                 {640, false}, {640, true}, {575, true}, {565, false}}) {
        {
            Window window({width, width * 9 / 16 + nb::kHeight});
            window.bar.setKeymapStopState(stop, false);
            window.apps(2, "app1");
            EXPECT_TRUE(window.find("设置")) << width << (stop ? " with stop" : "");
            window.find("leanMore")->click();
            // The volume is in one of the two places.
            const bool button = window.bar.volumeButton()->isVisible();
            EXPECT_EQ(Window::row("音量") != nullptr, !button);
            Window::key(Qt::Key_Escape);
        }
    }
}

// The list of apps can be higher than the room below the title bar, above it, or
// both. No row may end up where it cannot be seen.
TEST(NextTitleBar, LongListsStayOnTheScreen) {
    Window window({360, 640});
    const QRect area = window.screen()->availableGeometry();
    const auto open = [&](int y, int rows) {
        window.move(area.left() + 40, y);
        window.apps(rows - 1, "app0");
        window.find("emu-1")->click();
        Window::settle();
    };
    const auto sheet = [] {
        return Window::panel()->geometry().adjusted(20, 20, -20, -20);
    };
    const auto onScreen = [](QWidget* row) {
        const QRect at(row->mapToGlobal(QPoint()), row->size());
        auto* view = Window::panel()->findChild<QScrollArea*>()->viewport();
        return QRect(view->mapToGlobal(QPoint()), view->size()).contains(at);
    };
    const auto scrolls = [] {
        return Window::panel()->findChild<QScrollArea*>()->verticalScrollBar()->maximum() > 0;
    };
    const auto bar = [&] {
        return QRect(window.mapToGlobal(QPoint()), QSize(window.width(), nb::kHeight));
    };
    const auto close = [] {
        Window::key(Qt::Key_Escape);
        ASSERT_FALSE(Window::panel());
    };

    open(area.top(), 5);
    EXPECT_GT(sheet().top(), bar().bottom());
    EXPECT_FALSE(scrolls());
    close();

    open(area.bottom() - 60, 5);
    EXPECT_LT(sheet().bottom(), bar().top());
    EXPECT_GE(sheet().top(), area.top());
    close();

    // Three quarters of the screen, from its middle: neither below nor above.
    open(area.center().y(), (area.height() * 3 / 4 - 12) / 36);
    EXPECT_TRUE(area.contains(sheet())) << sheet().top() << " to " << sheet().bottom();
    EXPECT_FALSE(scrolls());
    for (auto* row : Window::panel()->rows()) {
        EXPECT_TRUE(onScreen(row)) << row->accessibleName().toStdString();
    }
    close();

    const int many = area.height() / 36 + 8;
    open(area.center().y(), many);
    EXPECT_TRUE(area.contains(sheet())) << sheet().top() << " to " << sheet().bottom();
    EXPECT_TRUE(scrolls());
    const auto rows = Window::panel()->rows();
    ASSERT_EQ(rows.size(), many);
    EXPECT_TRUE(onScreen(rows.first()));
    EXPECT_FALSE(onScreen(rows.last()));
    window.picture("long-list");

    // The wheel moves the rows under the mouse, which stays on what it is over.
    auto* view = Window::panel()->findChild<QScrollArea*>()->viewport();
    const QPoint spot(30, 50);
    const QPoint there = view->mapToGlobal(spot);
    for (int i = 0; i < 4; ++i) {
        QWheelEvent wheel(spot, there, {}, {0, -120}, Qt::NoButton, Qt::NoModifier,
                          Qt::NoScrollPhase, false);
        QCoreApplication::sendEvent(view, &wheel);
        Window::settle();
    }
    EXPECT_FALSE(onScreen(rows.first()));
    ASSERT_TRUE(Window::panel()->current());
    const auto* under = Window::panel()->current();
    EXPECT_TRUE(QRect(under->mapToGlobal(QPoint()), under->size()).contains(there));
    // A press between or beside the rows, but inside the panel, keeps it open.
    QMouseEvent press(QEvent::MouseButtonPress, spot, there, Qt::LeftButton, Qt::LeftButton,
                      Qt::NoModifier);
    QCoreApplication::sendEvent(view, &press);
    Window::settle();
    ASSERT_TRUE(Window::panel());
    close();
    open(area.center().y(), many);
    const auto again = Window::panel()->rows();
    Window::key(Qt::Key_Up);
    Window::key(Qt::Key_Up);
    EXPECT_TRUE(onScreen(again[many - 1]) || onScreen(again[many - 2]));
    // An app that closes meanwhile does not take the keyboard elsewhere.
    window.apps(many - 2, "app0");
    ASSERT_TRUE(Window::panel());
    EXPECT_TRUE(onScreen(Window::panel()->current()));
    Window::key(Qt::Key_Down);
    EXPECT_TRUE(onScreen(Window::panel()->current()));
    Window::panel()->current()->click();
    Window::settle();
    EXPECT_FALSE(Window::panel());
    EXPECT_EQ(window.activated.size(), 1);

    // It opens at the app in front.
    window.activated.clear();
    window.apps(many, QStringLiteral("app%1").arg(many - 1));
    window.find("emu-1")->click();
    Window::settle();
    EXPECT_TRUE(onScreen(Window::panel()->rows().last()));
    close();
}

TEST(NextTitleBar, OnlyTheLeftButtonClicksBesideAPanel) {
    Window window({1280, 764});
    window.apps(1, "app0");
    int closings = 0;
    QObject::connect(window.bar.closeButton(), &QPushButton::clicked, &window, [&] { ++closings; });
    window.find("leanMore")->click();
    auto* to = Window::panel();
    const QPoint at = middle(window.bar.closeButton());
    QMouseEvent press(QEvent::MouseButtonPress, to->mapFromGlobal(QPointF(at)), at,
                      Qt::RightButton, Qt::RightButton, Qt::NoModifier);
    QApplication::sendEvent(to, &press);
    Window::settle();
    EXPECT_FALSE(Window::panel());
    EXPECT_EQ(closings, 0);
}

TEST(NextTitleBar, VolumeKeysBeforeTheVolumeIsKnown) {
    Window window({360, 684});
    window.apps(0, "");
    // An adb that is not there: the level is never known.
    MediaVolume volume(QStringLiteral("no-such-adb"), QStringLiteral("1"),
                       QStringLiteral("x"), [] {}, &window);
    window.bar.setMediaVolume(&volume);
    window.find("leanMore")->click();
    ASSERT_TRUE(Window::panel());
    Window::key(Qt::Key_Left);
    Window::key(Qt::Key_Down);
    Window::key(Qt::Key_Right);
    EXPECT_TRUE(Window::panel());
    Window::key(Qt::Key_Escape);
}

TEST(NextTitleBar, AnAppIsClosedFromTheListWithTheKeyboard) {
    Window window({360, 684});
    window.apps(2, "app0");
    window.find("leanDesktopTab")->click();
    const int height = Window::panel()->height();
    QObject::connect(&window.bar, &LeanTitleBar::appTabClosed, &window,
                     [&window] { window.apps(1, "app0"); });
    for (int i = 0; i < 3; ++i) Window::key(Qt::Key_Down);
    Window::key(Qt::Key_Delete);
    EXPECT_EQ(window.closed, QStringList("app1"));
    ASSERT_TRUE(Window::panel());
    EXPECT_EQ(Window::panel()->height(), height - 36) << "it is measured with its new rows";
    // The rows that are left keep their crosses, and the keyboard its place.
    auto* cross = Window::row("关闭 明日方舟");
    ASSERT_TRUE(cross);
    EXPECT_TRUE(cross->isVisible());
    EXPECT_GT(cross->x(), 100);
    Window::key(Qt::Key_Delete);
    EXPECT_EQ(window.closed, QStringList({"app1", "app0"}));
    // Screen readers hear which one is in front.
    EXPECT_TRUE(Window::row("明日方舟")->isChecked());
    EXPECT_FALSE(Window::row("桌面")->isChecked());
    Window::key(Qt::Key_Escape);
}

TEST(NextTitleBar, TheKeyboardGoesBackToTheGame) {
    Window window({1280, 764});
    window.apps(2, "app0");
    auto* tab = window.find("设置");
    tab->setFocus();
    QKeyEvent enter(QEvent::KeyPress, Qt::Key_Return, Qt::NoModifier);
    QApplication::sendEvent(tab, &enter);
    EXPECT_EQ(window.activated, QStringList("app1"));
    EXPECT_FALSE(tab->hasFocus());
    auto* more = window.find("leanMore");
    more->setFocus();
    QKeyEvent again(QEvent::KeyPress, Qt::Key_Return, Qt::NoModifier);
    QApplication::sendEvent(more, &again);
    ASSERT_TRUE(Window::panel());
    EXPECT_FALSE(more->hasFocus());
    Window::key(Qt::Key_Escape);
}

TEST(NextTitleBar, WithoutAHomeButtonTheTabsStillWork) {
    Window window({1280, 764});
    window.bar.setNavigationShown(false, false);
    window.apps(2, "app0");
    EXPECT_FALSE(window.bar.appTabClientRect().isEmpty());
}

TEST(NextTitleBar, TheNameStaysBesideTheStopButton) {
    // A portrait window on a 200 % screen.
    Window window({360, 684});
    window.apps(2, "app0");
    window.bar.setKeymapStopState(true, false);
    Window::settle();
    EXPECT_TRUE(window.find("leanDesktopTab")->toolTip().isEmpty()) << "the name is cut";
}

TEST(NextTitleBar, Pictures) {
    if (shots.isEmpty()) {
        GTEST_SKIP() << "--shots <folder>";
    }
    for (const char* theme : {"light", "dark"}) {
        qputenv("MODAVD_THEME", theme);
        const auto name = [theme](const char* state) {
            return QByteArray(theme) + '-' + state;
        };
        Window wide({960, 584});
        wide.apps(3, "app0");
        wide.bar.setKeymapStopState(true, false);
        wide.picture(name("stop"));
        wide.bar.setKeymapStopState(true, true);
        wide.picture(name("stopped"));
        wide.bar.setKeymapStopState(false, false);
        wide.apps(8, "app6");
        wide.picture(name("many"));
        wide.apps(3, "app1", true);
        QTimer::singleShot(260, qApp, &QCoreApplication::quit);
        qApp->exec();
        wide.picture(name("waiting"));
        wide.bar.showNotice(QStringLiteral("没有转过来，画面保持原样"));
        wide.bar.setBootCovered(true);
        wide.picture(name("boot"));
        Window tall({360, 684});
        tall.apps(3, "app0");
        tall.bar.setKeymapStopState(true, false);
        tall.picture(name("portrait-stop"));
        tall.apps(3, "app1", true);
        QTimer::singleShot(260, qApp, &QCoreApplication::quit);
        qApp->exec();
        tall.picture(name("portrait-stop-waiting"));
        tall.apps(3, "app0");
        tall.find("leanDesktopTab")->click();
        tall.picture(name("portrait-list"));
        Window::key(Qt::Key_Escape);
        Window small({640, 404});
        small.apps(2, "app0");
        small.picture(name("640"));
        small.apps(5, "app4");
        small.find("leanAppTabsOverflow")->click();
        small.picture(name("640-list"));
        Window::key(Qt::Key_Escape);
    }
}

int main(int argc, char** argv) {
    testing::InitGoogleTest(&argc, argv);
    qputenv("MODAVD_LANG", "zh");
    qputenv("MODAVD_THEME", "light");
    if (argc > 2 && !qstrcmp(argv[1], "--shots")) {
        shots = QString::fromLocal8Bit(argv[2]);
    }
    QApplication app(argc, argv);
    return RUN_ALL_TESTS();
}
