# 新引擎窗口标题栏的测试

三个 gtest 文件，不用开模拟器：

- `next-title-bar-logic_unittest.cpp`：尺寸、按钮收进菜单的顺序、标签等宽、颜色对比度。放进 `android-ui/modules/aemu-ui-window/test/android/`，在该模块的 `aemu-ui-lean-window_unittests` 里加一行就能编。
- `next-title-bar.cpp`：真的建一个标题栏，在 200～1300 宽、横竖屏、0～8 个应用下查有没有重叠，再查点击、弹层、键盘、开机状态。要能显示窗口的 Windows 桌面。加 `--shots <文件夹>` 会输出各状态的图。
- `app-task-model.cpp`：切换和关闭应用的命令、点下去先显示什么。

后两个编成一个程序，在 `aemu-ui-qt/CMakeLists.txt` 末尾临时加（`<tests>` 换成这个目录）：

```cmake
android_add_executable(
  TARGET next_title_bar_test NODISTRIBUTE
  SRC <tests>/next-title-bar.cpp <tests>/app-task-model.cpp
      ../../apps/fishtank/app-tabs/modavd-app-task-model.cpp
      src/android/skin/qt/lean-display-rotation.cpp
      src/android/skin/qt/lean-title-bar.cpp src/android/skin/qt/lean-title-bar.h
      src/android/skin/qt/next-panel.cpp
      src/android/skin/qt/next-title-bar.cpp src/android/skin/qt/next-title-bar.h
      src/android/skin/qt/next-volume.cpp src/android/skin/qt/next-volume.h)
set_target_properties(next_title_bar_test PROPERTIES AUTOMOC ON)
target_include_directories(next_title_bar_test PRIVATE src ../../apps/fishtank)
target_link_libraries(next_title_bar_test PRIVATE aemu-ui-lean-window gmock
                      Qt6::Core Qt6::Gui Qt6::Widgets Qt6::Svg)
```

运行时把 `QT_QPA_PLATFORM_PLUGIN_PATH` 指到窗口程序目录下的 `lib64/qt/plugins/platforms`，并把窗口程序目录加进 `PATH`。
