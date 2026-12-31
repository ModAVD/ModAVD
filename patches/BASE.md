# ModAVD 补丁

现在用的补丁：

- `engine/`：模拟器引擎，见下面「新一代引擎」一节。0.59 和更早的标签里，这个目录叫 `next/`。
- `window/`：窗口程序 fishtank。编窗口时还用 `gfxstream/0.53.0` 和 `crashpad/module-version22`。

`qemu/0.53.0`、`gfxstream/0.53.0` 和 `crashpad/module-version22` 是经典引擎的补丁，在 AOSP `emu-main-dev` 上改了三个仓库，冻结在 0.53.0，不再改。更早的经典补丁目录在发行标签里，[`v0.59.0` 的 `patches/`](https://github.com/ModAVD/ModAVD/tree/v0.59.0/patches) 有全部各组。

每个目录是该仓库从 AOSP 基准到编译时分支头的完整 `git format-patch` 输出，按文件名顺序用 `git am --keep-cr` 回放。`series.json` 的 `platforms` 按补丁文件名排序，一项对应一个补丁；取值是 `windows`、`macos`、`linux` 或 `all`。目录表的「平台」是这一列的汇总。

经典引擎各版本用的目录：

| 版本 | qemu | gfxstream | Crashpad |
| --- | --- | --- | --- |
| 0.53.0（`Pkg.BuildId=0.53.0`） | qemu/0.53.0 | gfxstream/0.53.0 | crashpad/module-version22 |
| 0.51.0（`Pkg.BuildId=0.51.0`） | qemu/0.51.0 | gfxstream/0.50.0 | crashpad/module-version22 |

0.51.0 这一行不能删：窗口的源码锁（`tools/build/window-source-lock.json`）写着 Crashpad 沿用 0.51.0，检查脚本从这一行查出它的目录。这一行的 `qemu/0.51.0` 和 `gfxstream/0.50.0` 在 `v0.51.0` 标签里。

| 目录 | AOSP 仓库 | 基准（AOSP 公开提交） | 补丁数 | 平台 | 回放后的树 = 编译时分支头 | 许可证 |
| --- | --- | --- | --- | --- | --- | --- |
| `qemu/0.53.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 194 | windows / all | `46d6199d5a37e570ccf12e0ff0f68d35b20ff8ff` | 按所改文件，见下文：100 个 GPL-2.0，48 个 Apache-2.0，46 个两者都有；0055、0120 里的图片另见下文 |
| `gfxstream/0.53.0` | `platform/hardware/google/gfxstream` | `04d0287b04f72d908c621a919fa2ea5c563b1a66` | 117 | windows / all | `0b2a56cca37d7f0d5c397dfe774491e2b9bcd3e7` | Apache-2.0（0107、0112 重新生成的 `Etc2RGB8_2D.inl`、`Etc2RGBA8_2D.inl` 和几个着色器源文件没有文件头，按仓库 `LICENSE` 属 Apache-2.0） |
| `crashpad/module-version22` | `platform/external/crashpad` | `dd7db6790d73210abaef36a04f2a2bd52cf22b89` | 1 | windows | `377d2d398368c38d43f4ecbca084c89a68c10530` | Apache-2.0 |
| `window/qemu/0.64.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 286 | windows / all | `f1fb60ae3dd9e7a75922a0e01895ad86317184f1` | 0.63.0 的 265 份补丁，加按键映射的扩展键位、滚轮、方向技能、循环宏和操作录制共 18 份，adb 断开后仍可触摸 1 份，录制和循环宏的修正 2 份；保留原作者和许可证 |
| `window/qemu/0.63.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 265 | windows / all | `ac418f5606faae138b7eda7c2e9ebfb05ce86561` | 0.62.0 的 262 份补丁，加关窗口不经 adb、按键映射滑到鼠标位置和触摸屏点按共 3 份；保留原作者和许可证 |
| `window/qemu/0.62.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 262 | windows / all | `930c75fd44b0c228dd9573ef6df05025dd26b01f` | 0.60.0 的 251 份补丁，加补帧和超分辨率共 11 份；保留原作者和许可证，新增文件是 Apache-2.0，`fsr-swapchain.cpp`、`fsr-split-presenter.cpp` 是 MIT |
| `window/qemu/0.60.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 251 | windows / all | `f8066786cc3cba1207144af07eea7ac14f465fb1` | 0.59.0 的 247 份补丁，加宏编辑、用显卡显示画面和熄屏照常出画面共 4 份；保留原作者和许可证 |
| `window/qemu/0.59.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 247 | windows / all | `0aba71b44b8d15a803e894630f6d98ebcaded65f` | 0.58.0 的 222 份补丁，加拖放、快捷设置、转屏、滚轮、第二批性能、输入法核对、F11 全屏和关窗收尾共 25 份；保留原作者和许可证 |
| `window/qemu/0.58.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 222 | windows / all | `4afb2ca186ca0a5f4e83e121dc2f8941133ffa3b` | 0.56.0 的 209 份补丁，加按键映射修复 6 份、新标题栏 3 份、窗口性能 4 份；保留原作者和许可证 |
| `window/qemu/0.56.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 209 | windows / all | `18e9acf7eb071c51fc0ef6a37422844adc0d02ca` | 0.55.0 的 208 份补丁加标题栏音量与媒体静音；保留原作者和许可证 |
| `window/qemu/0.55.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 208 | windows / all | `add40401fcce55cd0fe899549ac25807bc77ba61` | 原 194 份加 14 份 Windows 窗口补丁；保留逐件原许可证和作者 |


## 平台判断和待实测

补丁平台按实际改动的文件标注。Windows 专用改动标为 `windows`，明确跨平台的改动标为 `all`；同一系列同时含两类时，目录表汇总为 `windows / all`。

以下判断仍需在对应平台实测后确认，先保留在清单中：
- QEMU 的 0035（气球空闲页上报）：非 Windows 走 QEMU 原有的 madvise 路径，HVF 下内存是否真的还给系统要测。
- QEMU 的 0060（宿主输入法的窗口文字模式）：本地事件过滤要补别的平台的实现。
- QEMU 的 0042、0043（CUDA 媒体解码）：只在有 CUDA 的平台上有意义。
- gfxstream 中涉及 Vulkan、GuestVulkanOnly 或 Vulkan 内存分配的补丁，先按 `all` 记录；mac 上底层是 MoltenVK，留待对应平台回归。

以后的补丁照现有习惯用标题前缀标平台：Windows 专用的用 `whpx:`、`file-win32:` 这类，mac 专用的用 `hvf:`、`macos:`；`incoming/engine/`、`incoming/window/` 下的主题名也带上平台。

- `qemu/0.53.0` 的 0001–0187 是 0.51.0 就有的，各做了什么见补丁文件开头的说明；0188–0194 是 0.53.0 新增的，0188–0193 来自外部贡献者的 `incoming/` 补丁（收录自 `incoming/windows-keymap-sequence-drag`、`windows-socket-inheritance`、`fishtank-exit-on-engine-stop`、`fishtank-rotate-adb-port`、`fishtank-ime-peer-verify`、`windows-fishtank-app-tabs`，保留原作者）：按键映射编辑器里没选中的连续点按只在首个点按位置显示键名，点它选中对应步骤，拖动时预览落点、松开鼠标再写进草稿（ModAVD/ModAVD#483）（0188），Windows 上屏幕方向监听器连续三次准备不了子进程的句柄继承列表就停止监听，不再每 5 秒起一个注定失败的进程，普通的 adb 断开照旧重连，用户按旋转按钮保存方向时每次照常试一次（ModAVD/ModAVD#535）（0189），新引擎的窗口程序 fishtank 按发现文件打开引擎进程句柄，引擎进程一退出就自行干净退出，不再等管理器 10 秒后按 PID 强杀；独立窗口的退出由新的 `DecoupledExitPolicy` 仲裁，非主动退出只认引擎进程确实退出，主动关机保留原有的 gRPC 通道探活兜底（ModAVD/ModAVD#598）（0190），旋转、音量按钮和屏幕方向监听统一按 `-adb-server-port`、`ANDROID_ADB_SERVER_PORT` 解析私有 adb 服务器端口并给 adb 命令带上 `-P`，只给了 `-adb-server-port` 启动的 fishtank 标题栏按钮不再变灰，明确给出不可用的端口或默认的 5037 时不退回环境变量（ModAVD/ModAVD#622）（0191），fishtank 和客体输入法握手时，先经同一个私有 adb 服务器用 root 核对 `@modavd_ime` 抽象套接字的所有者都是 `org.modavd.ime`，核不过、没有 root 或超时就关掉连接，不把宿主输入的文字发给它（ModAVD/ModAVD#600）（0192），Windows 上新引擎的 fishtank 窗口加应用标签：按实例和私有 adb 端口监听 Android 任务（30 秒兜底），用应用的真实图标切换、关闭应用，标题栏仍显示实例名，经典引擎的窗口不变（ModAVD/ModAVD#609）（0193）；0194 由维护者做（收录自 `incoming/windows-adb-unicode-temp`）：Windows 上临时目录和 adb 探测用的临时文件按 UTF-8 / 宽字符路径建，用户名或 TMP、TEMP 含中文时模拟器和窗口程序不再误报找不到 adb（ModAVD/ModAVD#648）。
- `gfxstream/0.53.0` 的 0001–0114 是 0.51.0 就有的，各做了什么见补丁文件开头的说明；0115–0117 是 0.53.0 新增的，来自外部贡献者的补丁（收录自 `incoming/gfxstream-astc-capabilities`、`gfxstream-lazy-buffer`、`gfxstream-display-memory`，保留原作者）：没有 BC3 备选格式的 ASTC 和 ETC2 模拟压缩纹理也走同一组 32 位、64 位格式能力限制，64 位结果保留高位、照旧按支持的扩展筛选（0115），带初值的 GLES 缓冲区宿主副本分配后立即写满，不再先清零，没有初值的照旧推迟分配（0116），共享颜色缓冲新建的图像导入成功、却没法用帧缓冲清零时改成逐行上传零值，不读内容未定义的原图，两种初始化都失败才放弃共享（0117）（ModAVD/ModAVD#555）。
- 0.53.0 的 Crashpad 补丁和已发布的 `crashpad/module-version22` 是同一批提交（基准、分支头都相同），沿用这个目录；0.53.0 清单注释里写的也是这个目录。
- 其余项目的确切提交见源码包里的 `manifest-aosp-base.xml`（全是 AOSP 公开提交）与 `manifest-<版本>.xml`（编译时各项目的 HEAD），本仓库的 `manifests/` 里也有。
- 「回放后的树」一栏是分支头提交的编号。经典各组的这个提交不在公开服务器上；`window/` 各组的就是 [ModAVDQemu](https://github.com/ModAVD/ModAVDQemu) 里 `release/0.<N>` 分支的头。回放后每个提交的树（`git rev-parse HEAD^{tree}`）与原分支逐个相同。
- qemu 补丁里有 CRLF 文件（`whp-dispatch.h` 等），`git am` 必须带 `--keep-cr`。
- 标题以 `MAS local:` / `MAS experiment:` 开头的是只给本项目用的改动（诊断日志、零外连、崩溃转储只留本机等），其余多为通用修复。
- 补丁作者是维护者 `qiyinxi <qiyinxi@foxmail.com>`、外部贡献者的 GitHub noreply 地址，以及从上游 gfxstream 摘过来的提交保留的原作者。

## qemu 补丁的许可证

每个补丁按它所改文件的许可证发布，与上游文件头一致：

- 改 QEMU 本体文件的（`target/`、`hw/`、`util/`、`slirp/`、`block/`、`exec.c`、`cpus.c` 等），按 GPL-2.0，与 QEMU 整体相同。其中几个文件自己带 MIT / BSD 文件头（`util/main-loop.c`、`util/oslib-win32.c`、`os-win32.c`、`cpus.c`、`hw/i386/pc.c`、`block/file-win32.c`、`slirp/*`、`util/coroutine-win32.c`、`migration/ram.c`），`exec.c` 带 LGPL 文件头，这些文件头保留不变。
- 改 `android/`、`android-qemu2-glue/` 下文件的，跟着该文件的文件头：带 GPL-2.0 文件头的按 GPL-2.0（这两个目录里有不少这样的文件），带 Apache-2.0 文件头的按 Apache License 2.0。没有文件头的文件按仓库 `LICENSE` 的说法，是 GPL-2.0 或更新版本。

下表按 `qemu/0.53.0` 的序号写。`window/qemu/` 各组的 0001–0194 是同样的改动，许可证相同。

| 许可证 | 补丁 |
| --- | --- |
| Apache-2.0 | 0002、0003、0008、0012、0036、0038、0042、0043、0050、0051、0052；0061、0064（只改 `android/third_party/ext4_utils/src/` 下的 `make_ext4fs.c`、`indirect.c`）；0068（只改 `ModavdImePipe.h`、`ModavdImePipe.cpp`）；0092–0095（只改 `android/emu/media/src/android/emulation/` 下的 `MediaVpxDecoderGeneric`、`MediaH264Decoder*`、`MediaHevcDecoderDefault`、`MediaTexturePool`、`MediaVpxDecoder`、`MediaSnapshotState`）；0099（只改 `windows-lean-frame.cpp`）；0103（只改 `VideoFrameSharer.cpp`、`VideoFrameSharer.h`）；0107（只改 `adb/interface` 下的 `TestAdbInterface.h`、`AdbInterface.cpp`、`AdbInterface_unittest.cpp`），0108（只改 `lean-title-bar-logic.cpp` 及其单元测试），0110（只改 `lean-title-bar.cpp`、`lean-title-bar.h`）；0111（只改 `windows-lean-frame`、`lean-window-frame` 及其单元测试）；0118（只改 `address_space_graphics.cpp`），0125（只改 `LatestFrameCopier.h`、`VideoFrameSharer.cpp`），0126（只改 `GpuFrameBridge.cpp`）；0139、0144（只改带 Apache-2.0 文件头的 `lean-rotate`、`lean-display-rotation`），0148（只改 `android/emu/crashreport/` 下带 Apache-2.0 文件头的 `CrashReporter`、`HangDetector` 及其单元测试）；0150（只改 `VideoFrameSharer.cpp`、`VideoFrameSharer.h`）；0156（只改带 Apache-2.0 文件头的 `modavd-keymap-editor.cpp`、`modavd-keymap-save.cpp`、`modavd-keymap-save.h`），0158（只改 `modavd-keymap-editor.cpp`），0160（只改 `LatestFrameCopier.h`、`VideoFrameSharer.cpp`、`VideoFrameSharer.h`）；0161（只改带 Apache-2.0 文件头的 `safe-shutdown.cpp` 及其单元测试），0162（只改带 Apache-2.0 文件头的 `modavd-keymap-editor.cpp`、`modavd-keymap.cpp`、`modavd-keymap.h`）；0163（只改带 Apache-2.0 文件头的 `modavd-keymap-editor.cpp`、`modavd-keymap.cpp`、`modavd-keymap.h`）；0166（只改带 Apache-2.0 文件头的 `lean-rotate`、`lean-display-rotation`），0168（只改 `modavd-keymap-editor.cpp`），0169（只改 `address_space_graphics.cpp`、`address_space_shared_slots_host_memory_allocator.cpp`），0171（只改 `AdbInterface.cpp`），0173（只改 `lean-window-frame_unittest.cpp`）；0176（只改带 Apache-2.0 文件头的 `safe-shutdown.cpp` 及其单元测试），0178（只改带 Apache-2.0 文件头的 fishtank `main.cpp`、`FishtankGrpcServer.cpp`），0180（只改 `FishtankGrpcServer.cpp`）；0188（只改带 Apache-2.0 文件头的 `modavd-keymap-editor.cpp`），0189（只改带 Apache-2.0 文件头的 `lean-display-rotation.cpp`），0192（只改带 Apache-2.0 文件头的 fishtank `ime_agent` 及其单元测试） |
| 两者都有，按文件分 | 0005、0014（`EmulatorService.cpp` 为 Apache-2.0，`SharedMemory_win32.cpp` 为 GPL-2.0）；0016（`android-qemu2-glue/netsim/libslirp_driver.cpp` 为 Apache-2.0，`util/main-loop.c` 为 GPL-2.0）；0039（`CrashSytemInit.cpp` 为 Apache-2.0，`CrashUploadTool.cpp`、`CrashUploader.cpp` 为 GPL-2.0）；0058（新文件 `ModavdImePipe.h`、`ModavdImePipe.cpp` 为 Apache-2.0，`qemu-setup.cpp` 为 GPL-2.0，`android/emu/hardware/CMakeLists.txt` 没有文件头），0060（`native-event-filter-factory.cpp` 为 Apache-2.0，`emulator-qt-window`、`emulator-container`、`tool-window`、`shortcut-key-store` 为 GPL-2.0）；0083（`native-event-filter-factory.cpp` 为 Apache-2.0，`emulator-qt-window`、`tool-window` 为 GPL-2.0），0086（新文件 `lean-title-bar`、`windows-lean-frame`、`instance-window-title`、`lean-window-frame` 及其单元测试为 Apache-2.0，`emulator-qt-window`、`emulator-container`、`tool-window`、`windows-native-window`、`winsys-qt.cpp`、`winsys-headless.cpp`、`emulator-window.c`、`skin/window.c`、`skin/winsys.h` 为 GPL-2.0，两个 `CMakeLists.txt` 没有文件头），0088（`emulator-container.cpp` 为 GPL-2.0，`windows-lean-frame`、`lean-window-frame` 及其单元测试为 Apache-2.0）；0100（`emulator-container`、`emulator-qt-window`、`tool-window.cpp` 为 GPL-2.0，`windows-lean-frame`、`lean-window-frame` 及其单元测试为 Apache-2.0），0101（新文件 `emulator-safe-shutdown`、`headless-session-end.cpp`、`safe-shutdown` 及其单元测试为 Apache-2.0，`winsys-headless.cpp`、`emulator-qt-window` 为 GPL-2.0，三个 `CMakeLists.txt` 没有文件头）；0105（`emulator-container`、`tool-window.cpp`、`resources.qrc` 为 GPL-2.0，`lean-title-bar`、`windows-lean-frame`、`lean-window-frame` 及其单元测试为 Apache-2.0，两个新图标 `ic_window_maximize_white_48dp.svg`、`ic_window_restore_white_48dp.svg` 没有文件头）；0106（`emulator-qt-window`、`tool-window.cpp`、`aemu-ui-widgets` 的 `common.cpp`、`resources.qrc` 为 GPL-2.0，`lean-title-bar`、新文件 `lean-volume`、`lean-title-bar-logic` 及其单元测试为 Apache-2.0，两个 `CMakeLists.txt` 和新图标 `ic_volume_off_lean_16px.svg` 没有文件头，图标在 0109 又删掉了），0109（`resources.qrc` 为 GPL-2.0，`lean-title-bar`、`lean-volume`、`lean-title-bar-logic` 及其单元测试为 Apache-2.0，另删掉 0106 加的图标）；0112（`emulator-qt-window`、`tool-window` 为 GPL-2.0，`lean-rotate`（新文件）、`lean-title-bar`、`lean-title-bar-logic`、`lean-window-frame` 及其单元测试为 Apache-2.0，`aemu-ui-qt` 的 `CMakeLists.txt` 没有文件头），0113（`emulator-qt-window`、`tool-window.cpp` 为 GPL-2.0，`lean-rotate`、`lean-title-bar-logic`、`safe-shutdown` 及其单元测试为 Apache-2.0），0114（`tool-window` 为 GPL-2.0，`lean-rotate`、`lean-title-bar-logic` 及其单元测试为 Apache-2.0），0115（`skin/user-config.c` 为 GPL-2.0，新文件 `magic-skin-orientation.h` 和 `lean-title-bar-logic` 的单元测试为 Apache-2.0），0116（`emulator-qt-window.cpp`、`skin/user-config.c`、`skin/user-config.h` 为 GPL-2.0，`lean-rotate`、`lean-title-bar-logic`、`magic-skin-orientation.h` 及单元测试为 Apache-2.0）；0121（`emulator-container.cpp`、`emulator-qt-window` 为 GPL-2.0，`lean-window-frame` 及其单元测试为 Apache-2.0），0124（`main-common-ui.c` 为 GPL-2.0，`GpuFrameBridge.cpp`、`screen-recorder`、`VideoFrameSharer` 和新文件 `LatestFrameCopier.h` 为 Apache-2.0），0129（`include/qemu/osdep.h`、`target/i386/whpx-all.c`、`util/oslib-win32.c` 和没有文件头的新文件 `util/lazy-ram-win32.inc.c` 属 QEMU 本体，按 GPL-2.0，`android-qemu2-glue/qemu-setup.cpp` 为 Apache-2.0），0130（`exec.c`、`include/qemu/osdep.h`、`migration/ram.c`、`util/lazy-ram-win32.inc.c` 属 QEMU 本体，按 GPL-2.0，`android-qemu2-glue/qemu-vm-operations-impl.cpp` 为 Apache-2.0）；0138（`emulator-qt-window`、`tool-window` 为 GPL-2.0，新文件 `lean-display-rotation` 为 Apache-2.0，`aemu-ui-qt` 的 `CMakeLists.txt` 没有文件头），0140（`emulator-container.cpp`、`emulator-qt-window` 为 GPL-2.0，`lean-title-bar`、`native-event-filter-factory.cpp`、新文件 `windows-boot-cover` 为 Apache-2.0，`CMakeLists.txt` 没有文件头），0141（`emulator-container.cpp`、`resources.qrc` 为 GPL-2.0，`lean-title-bar`、`windows-lean-frame`、`lean-title-bar-logic` 及其单元测试为 Apache-2.0，两个浅色图标 `ic_window_maximize_678_48dp.svg`、`ic_window_restore_678_48dp.svg` 没有文件头）；0154（`emulator-qt-window`、`winsys-qt.cpp`、`winsys-headless.cpp`、`winsys.h`、`ui.c`、`event.h`、`generic-event.cpp`、`keyboard.c` 为 GPL-2.0，`android-qemu2-glue/qemu-setup.cpp`、`multitouch-screen.c`、`native-event-filter-factory.cpp` 为 Apache-2.0，新文件 `modavd-keymap.cpp`、`modavd-keymap.h` 和 `aemu-ui-qt` 的 `CMakeLists.txt` 没有文件头，按仓库 `LICENSE` 属 GPL-2.0 或更新版本），0155（`tool-window.cpp` 为 GPL-2.0，`lean-title-bar` 和新文件 `modavd-keymap-capture`、`modavd-keymap-editor`、`modavd-keymap-save` 为 Apache-2.0，`CMakeLists.txt` 没有文件头），0157（`modavd-keymap-editor.cpp` 为 Apache-2.0，没有文件头的 `modavd-keymap.cpp`、`modavd-keymap.h` 按 GPL-2.0 或更新版本），0159（`emulator-qt-window` 为 GPL-2.0，`modavd-keymap-editor.cpp`、`modavd-keymap-save.cpp` 为 Apache-2.0，没有文件头的 `modavd-keymap.cpp`、`modavd-keymap.h` 按 GPL-2.0 或更新版本）；0167（`winsys-headless.cpp`、`winsys-qt.cpp`、`emulator-container.cpp`、`emulator-qt-window`、`winsys.h`、`window.c` 为 GPL-2.0，`lean-display-rotation.cpp`、`lean-title-bar.cpp`、`lean-window-frame` 为 Apache-2.0），0170（`qemu-user-event-agent-impl.c`、`event.h`、`generic-event.cpp`、`emulator-container.cpp`、`emulator-qt-window`、`ui.c` 为 GPL-2.0，`AgentLogger.cpp`、`user_event_agent.h`、`modavd-keymap-editor.cpp`、`modavd-keymap-save`、`modavd-keymap` 为 Apache-2.0，`hw/input/ps2.c`、`ps2-keymap.h` 带 MIT 文件头，`ui/input.c`、`include/ui/input.h` 没有文件头，这四个是 QEMU 本体文件，按 GPL-2.0），0172（`NativeGpuInfo_windows.cpp`、`android/emu/feature/CMakeLists.txt` 为 Apache-2.0，`emu-windows-libs.cmake` 没有文件头，按仓库 `LICENSE` 属 GPL-2.0 或更新版本），0174（`emulator-qt-window.cpp`、`tool-window.cpp` 为 GPL-2.0，`lean-title-bar`、`lean-title-bar-logic` 及其单元测试为 Apache-2.0）；0175（`EmulatorGrcpClient.h`、`EmulatorGrpcClient.cpp` 为 Apache-2.0，`emulator-qt-window` 为 GPL-2.0），0177（`emulator-qt-window.cpp` 为 GPL-2.0，`safe-shutdown` 及其单元测试为 Apache-2.0，没有文件头的 `cmdline-options.h`、`help.c` 按仓库 `LICENSE` 属 GPL-2.0 或更新版本），0179（`emulator-qt-window.cpp` 为 GPL-2.0，`safe-shutdown` 及其单元测试为 Apache-2.0），0181（新文件 `frame-scaler` 及其单元测试为 Apache-2.0，`aemu-ui-qt` 的 `CMakeLists.txt` 没有文件头），0182（`emulator-qt-window`、`multi-display-widget` 为 GPL-2.0，新文件 `guest-screen-image` 为 Apache-2.0，`aemu-ui-qt` 的 `CMakeLists.txt` 没有文件头），0183（`skin/window.c` 为 GPL-2.0，新文件 `initial-window-scale` 及其单元测试为 Apache-2.0，`aemu-ui-window` 的 `CMakeLists.txt` 没有文件头），0185（`emulator-qt-window` 为 GPL-2.0，fishtank `main.cpp`、`SharedMemoryRenderer`、`SharedStreamEmulator` 及其单元测试为 Apache-2.0），0187（`emulator-qt-window` 为 GPL-2.0，fishtank `main.cpp`、新文件 `ime_agent` 及其单元测试、`host-ime-transport.h` 为 Apache-2.0，fishtank 的 `CMakeLists.txt` 没有文件头）；0190（`emulator-container.cpp`、`emulator-qt-window`、`telephony-controller`、`grpc-telephony-controller.cpp`、`telephony-page.cpp` 为 GPL-2.0，fishtank `main.cpp`、`SharedStreamEmulator` 及其单元测试、新文件 `engine_watcher`、`decoupled-exit-policy.h` 及其单元测试为 Apache-2.0，两个 `CMakeLists.txt` 没有文件头），0191（`emulator-qt-window`、`tool-window.cpp` 为 GPL-2.0，`lean-rotate`、`lean-volume`、`lean-title-bar-logic` 及其单元测试为 Apache-2.0），0193（`emulator-container.cpp` 为 GPL-2.0，fishtank `main.cpp`、新目录 `app-tabs/` 下的源码（含 `ModavdAppMetadata.java`、`generate.sh`）、`lean-title-bar`、`windows-lean-frame`、`lean-window-frame` 及其单元测试为 Apache-2.0，fishtank 的 `CMakeLists.txt` 和由 `generate.sh` 生成的 `modavd-app-metadata.inc` 没有文件头），0194（`android/base/system/System.cpp` 为 Apache-2.0，`android/utils/file_io.cpp`、`tempfile.c`、`tempfile.h` 为 GPL-2.0） |
| GPL-2.0 | 其余的 100 个：0001–0055 里有 40 个（含 0055 的代码部分，见下），0056 起有 60 个：0056、0057（只改 `block/file-win32.c`），0059（只改 `console.cpp`），0062（`main-common.c`），0063（`android-qemu2-glue/main.cpp`），0065（`util/aio-win32.c`），0066（`block/file-win32.c`），0067（`android-qemu2-glue/main.cpp`），0069–0080（只改 `android/android-ui/modules/aemu-ui-qt/src/android/skin/qt/` 下带 GPL-2.0 文件头的 `emulator-qt-window`、`emulator-container`、`tool-window`、`windows-native-window`），0081、0082、0084、0087（只改 `skin/qt/` 下带 GPL-2.0 文件头的 `emulator-qt-window`、`emulator-container`），0085（`emulator-window.c`），0089、0090（`android/android-emu/android/opengles.cpp`），0091（`android-qemu2-glue/main.cpp`），0096（只改 `android-qemu2-glue/main.cpp` 和带 GPL-2.0 文件头的 `android/android-emu-base/android/utils/tempfile.c`、`tempfile.h`），0097、0098（只改 `block/file-win32.c`），0102、0104（只改 `android/android-emu/android/console.cpp`），0117（只改带 GPL-2.0 文件头的 `winsys-headless.cpp`、`winsys-qt.cpp`），0119（`util/thread-pool.c`），0120（代码部分，`icons.h`，见下），0122（`emulator-container.cpp`），0123（`util/coroutine-win32.c`），0127、0128、0131–0137（只改 QEMU 本体的 `exec.c`、`include/qemu/osdep.h`、`target/i386/whpx-all.c`、`hw/virtio/virtio-balloon.c`、`util/oslib-win32.c` 和没有文件头的新文件 `util/lazy-ram-win32.inc.c`），0142（`settings-page.cpp`、`emulator-qt-window`，都带 GPL-2.0 文件头），0143（`android/android-emu/android/qemu-setup.cpp`，带 GPL-2.0 文件头），0145（`hw/block/virtio-blk.c`、`include/hw/virtio/virtio-blk.h`、`include/standard-headers/linux/virtio_blk.h` 和 `android-qemu2-glue/main.cpp`），0146（`block/file-win32.c`），0147（`android-qemu2-glue/main.cpp`），0149（只改没有文件头的 `android/emu/crashreport/CMakeLists.txt`，按仓库 `LICENSE` 属 GPL-2.0 或更新版本），0151–0153（只改 QEMU 本体的 `target/i386/whpx-all.c`），0164（只改 QEMU 本体的 `hw/block/virtio-blk.c`），0165（只改带 GPL-2.0 文件头的 `SocketUtils.cpp`、`socket-win32.h`、`sockets.c` 和 QEMU 本体的 `util/oslib-win32.c`），0184、0186（只改带 GPL-2.0 文件头的 `emulator-qt-window.cpp`） |

这张表是按编译时提交上各文件开头的许可证声明逐个归出来的（0001–0054 按 `fac53907`，0055 按 `5aedc708`，0056–0057 按 `bc694d86`，0058–0060 按 `a1e36334`，0061–0065 按 `a46fc099`，0066–0080 按 `3419edeb`，0081–0095 按 `caab5653`，0096–0098 按 `ac8b73bd`，0099–0101 按 `5d99d72b`，0102–0105 按 `60c619f9`，0106–0110 按 `0bb19e59`，0111–0116 按 `30139c40`，0117–0137 按 `209af5ed`，0138–0149 按 `6d2413f6`，0150–0153 按 `6421548c`，0154–0160 按 `46794c87`，0161–0162 按 `f577914e`，0163–0163 按 `9e27e869`，0164–0174 按 `0bb4740b`，0175–0187 按 `9600156d`，0188–0194 按 `46d6199d`）。

**0055（换成 ModAVD 图标）**：改的是顶层 `CMakeLists.txt`（没有文件头，按仓库 `LICENSE` 属 GPL-2.0 或更新版本）和 `android/android-ui/modules/aemu-ui-window/include/android/icons.h`（GPL-2.0 文件头），这些代码改动按 GPL-2.0。补丁里的图片——`android/images/emulator_icon.ico`、`emulator_icon_32/128/256.png`，以及 `icons.h` 里由这些图片转成的数据——是 ModAVD 自己的图标；**这些图片不随 GPL-2.0 或 Apache-2.0 授权**，见 [assets/README.md](../assets/README.md)。

**0120（换成 ModAVD 的角色头像，ModAVD/ModAVD#283）**：改的是 `android/android-ui/modules/aemu-ui-window/include/android/icons.h`（GPL-2.0 文件头），代码改动按 GPL-2.0。补丁里的图片——`android/images/emulator_icon.ico`、`emulator_icon_32/128/256.png`，以及 `icons.h` 里由这些图片转成的数据——是 ModAVD 自己的图标；**这些图片不随 GPL-2.0 或 Apache-2.0 授权**，见 [assets/README.md](../assets/README.md)。

回放示例（以 0.53.0 的 qemu 为例）：

```sh
git clone https://android.googlesource.com/platform/external/qemu
cd qemu
git checkout -b 0.53.0 f0c183f1cc7456ecd6f3607f2f47893768ae4334
git am --keep-cr ../patches/qemu/0.53.0/*.patch
```

## 新一代引擎（`patches/engine/`）

新一代引擎（AOSP `emu-main-next`：goldfish 启动器 + QEMU 11 + gfxstream，ModAVD/ModAVD#299）的补丁放在 `engine/<项目>/<目录>/`，和上面经典引擎的 `qemu/`、`gfxstream/`、`crashpad/` 互不相干：基准不同、各自回放，经典各组的目录和说明不因它变。

| 新引擎版本 | 编成品的版本 | 成品 SHA-256 | goldfish 补丁目录 | QEMU 提交 | gfxstream 提交 |
| --- | --- | --- | --- | --- | --- |
| 0.64.0 | 0.64.0 | 084fbd7f04ca8bdf39594bb3be3b33d9a3ccae2077bed2eb6364dc6abeb96919 | engine/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |
| 0.63.0 | 0.63.0 | 70bd2f7f87891c35b0b3027f0af09bc885c5ad12db53c344cd4c9bc16fd1dddf | engine/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |
| 0.62.0 | 0.62.0 | d8f58ec2f784e933450dbadaddc7770b0747a2306ca7232df8e03eaee7f857de | engine/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |
| 0.61.0 | 0.61.0 | 750899a78bcf7003245036ced4e7d3d6e592db7e2dd2e565cd2e9a9affeb38ee | engine/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |
| 0.60.0 | 0.60.0 | 0fb9d94aedc57b0f941610282f9d127b545a8263259184770ee0646412d87b1d | engine/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |
| 0.59.0 | 0.59.0 | c2e98af47f59e5e17c5f00e7e0e34887f0b04b43980a96d97dc4d762a3cd53bf | engine/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |
| 0.58.0 | 0.58.0 | c373352edc50b152cb33435e8ee0f837d810fc2b511440536a464cf116b77821 | engine/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |
| 0.57.0 | 0.57.0 | ff799f166f60e115823fc46d6d0587cb8b5c0db43204838c03a4217238b1afe6 | engine/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |
| 0.55.0 | 0.55.0 | a51af9de20e505826339ed007325dac4c84f461522b4269c57962a9f61c77ac9 | engine/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |
| 0.54.0 | 0.54.0 | ff15d48a7efcb95ed41f02b0e3c5dcc421f92bda9208d3232cfb250a35ea7eef | engine/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |
| 0.53.0 | 0.53.0 | 584659f2b13aee91d333cc47b10277d58ec735b77e64f3be5113f2fec7ade9a4 | engine/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |
| 0.51.0（`Pkg.BuildId=0.51.0`） | 0.51.0 | a97ed8ce180dd82b5a741b9b950b41e4813a8c3e2948f26b73c1d545008e6262 | engine/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |

各项目都钉在同一个上游快照上（goldfish、QEMU 是 AOSP 构建 17124834 的快照，gfxstream 和 libslirp 是和它搭配的那个提交），目录名就用这个构建号：

| 项目 | AOSP 仓库 | 基准（AOSP 公开提交） | 补丁目录 |
| --- | --- | --- | --- |
| goldfish（启动器） | `platform/hardware/generic/goldfish` | `e5796de409e8e612fa969f313ceabb4a9ea61d93` | 见下表 |
| QEMU | `platform/external/qemu` | `e5999e05bcf002fbb49efe65942849d55b71488a` | 见下表（0.51.0 仍用未打补丁的基准） |
| gfxstream | `platform/hardware/google/gfxstream` | `5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942` | 见下表 |
| libslirp | `trusty/external/qemu-libslirp` | `aca0267c92fed933999178c601435759e69c027e` | 见下表 |

QEMU 用的 libslirp 也有补丁，放在 `engine/libslirp/<目录>/`，源码树路径是 `third_party/libslirp`，AOSP 仓库是 `trusty/external/qemu-libslirp`；它的许可证看各文件的文件头，多数是 BSD-3-Clause，少数是 MIT。

有补丁的目录登记在 `series.json`（`dir` 以 `engine/` 开头），和经典各组一样由 `scripts/checks.py patches` 浅取基准回放、核对补丁数和树：

| 目录（新一代引擎） | AOSP 仓库 | 基准（AOSP 公开提交） | 补丁数 | 平台 | 回放后的树 = 本地分支头 | 许可证 |
| --- | --- | --- | --- | --- | --- | --- |
| `engine/goldfish/17124834` | `platform/hardware/generic/goldfish` | `e5796de409e8e612fa969f313ceabb4a9ea61d93` | 39 | windows / all | `1ff6cc1c014f4c9adb458b0144f29e7b691e1d18` | 原 12 份及新增安卓画面呈现计数、空白数据盘 inode 修复，逐件保留原许可证和作者；新增安全回退受限的 ReBAR 隐藏与环境传递；新增默认 200 微秒的 ASG 唤醒自旋及诊断开关；新增只在显式 2 时透传的 ASTC 安全档和诊断变量；透传两个流内存回收退出开关；透传 Windows 线程栈提交退出开关；透传按需图形内存统计开关；新增 vCPU 定时器生命周期、卡死只报告不结束、Windows 会话结束时同步关机、WHPX 和网络开关传递；窗口画面改用两块共享缓冲区，识别对话框遮罩要兼容的镜像，首次建盘写失败时停下并不留残缺文件；只读回有人要的画面，传递 BC7、x2APIC、按块映射和本机端口隔离的开关；缩小录屏时少留一份画面，暂停后整理堆缓存；把窗口取画面和深度用的私有管道交给图形设备；Windows 会话结束时先经管理器的套接字保存和关机 |
| `engine/qemu/17124834` | `platform/external/qemu` | `e5999e05bcf002fbb49efe65942849d55b71488a` | 23 | windows / all | `32e1eba0ac9f34776fec8699693e5ff01d35c7e4` | 原 3 份及新增 Windows 进程图标、WHPX 客体重启修复，逐件保留原许可证和作者；新增 WHPX 不变 TSC、XSAVE 和暂停计时，主循环网络轮询，磁盘读写和协程栈；标准输入读到结尾就结束线程；HPET 空转、Zen 5 的 SRSO 标志、x2APIC、归还内存和第一次映射更快、内核日志按行写；收到气球请求时回收内存 |
| `engine/gfxstream/17124834` | `platform/hardware/google/gfxstream` | `5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942` | 50 | windows / all | `563399b8c839d651d7f8055b67cbce6135ba90db` | Apache-2.0；新增安全回退受限的 ReBAR 隐藏与环境传递；新增默认 200 微秒的 ASG 唤醒自旋及诊断开关；统一模拟压缩格式 32/64 位用途限制；显式开启 ASG 统计时将启动与汇总写入默认日志，关闭自旋的对照也统计通知；安全档按图像决定是否转 BC3，默认关闭；按当版源码重建两个 ETC2 二维解码着色器；修正 ASTC 汇总档位为对外的 0 / 2；大包后回收读缓冲和流池；连续大包保温；Windows 显式线程栈改为预留，保留原可用大小；按需每分钟记录图形流内存，计入命令流池；新增原生呈现不留回读缓冲、客体进程中途被杀时结束流等待；新增上游的四处修复：空信号量数组、线程退出时先执行完命令、卡住的进程不挡后续清理、编译管线不挡其他线程；新增上游的两处修复：交换链图像的命令缓冲池、读回前转回队列归属；合成时按客体交出的布局接手画面；还原对话框遮罩的透明度，NVIDIA 显卡上推迟分配图像内存、先导入再交还；整幅画面直接读回，空转时长按通道调整，ASTC 可存成 BC7，无效 ASTC 块给错误色，记录显存分配失败，压缩纹理创建失败时收尾，大画面的中转缓冲用到才清零；窗口开启真实深度时，把画面和 3D 深度经共享纹理交给窗口，默认不启用；ASTC 默认存成 BC7，能在 UNORM 和 sRGB 之间换视图的纹理也转；小块的 ASTC UNORM 纹理也存成 BC7，大图分块转码 |
| `engine/libslirp/17124834` | `trusty/external/qemu-libslirp` | `aca0267c92fed933999178c601435759e69c027e` | 6 | windows / all | `9adefb3d1b4a5da6309b2d2f687d4f6b131da6f2` | BSD-3-Clause / MIT，另有一个 Apache-2.0 文件头的 `BUILD.bazel` |

`engine/goldfish/17124834` 收这几类改动：
- 隐私（0001–0004，标题以 `MAS local:` 开头，平台 `all`）：启动器不再下载远端特性开关（0001）、不再检查更新（0002）、不再上传使用统计，也不读 Android Studio 的统计授权（0003，`-metrics-to-console`、`-metrics-to-file` 照旧写本地），不再上传崩溃报告，`crashreport --upload` 直接报错（0004）。
- 数据盘直写（0005，平台 `windows`）：WHPX 下名为 `userdata` 的 qcow2 设备对客体报告为直写盘、不许客体再开写缓存，客体的刷新请求照旧落到 qcow2 文件；别的盘和 KVM、HVF 不变。带单元测试。
- 截图共享内存（0006，平台 `all`）：实现 `-share-vid`，把 0 号显示屏的画面写进和经典引擎同名、同格式的共享内存 `videmulator<控制台端口>`（24 字节头加一个紧排的 BGRA 平面），随包的截图库不用改就能取图。带单元测试；在 Windows 上机验证过（1280×720、1920×1080 的静止画面和 `adb screencap` 逐像素对比 0 不符，模拟器重启后能重连）。
- 控制台触控（0007，平台 `all`）：控制台 `event send` 发来的多点触控事件（`EV_ABS` 的 `ABS_MT_*` 和随后的 `EV_SYN`）按原顺序、原值送到 0 号显示屏的触控设备。以前 `event send` 只处理按键，触控事件回 `OK` 但没有发出去，随包截图库的点击、滑动因此到不了客体（ModAVD/ModAVD#594）。别的事件类型照旧不转发，丢弃时记一条警告；名字表补上 `ABS_MT_*`。带单元测试；在 Windows 上机验证过（随包截图库、MaaFramework、MaaCore 的点击和滑动都落到客体，连点 20 次不丢、不乱序）。
- 数据盘回收（0008，平台 `all`）：名为 `userdata` 的 qcow2 设备把客体的 discard 透传给 qcow2，别的盘不变。带单元测试。Windows（WHPX）上机对照过：手动回收并关机整理后覆盖层约 6.5 GB → 5.5 GB，保留文件重启后哈希不变；其他加速器未实测。
- 数据盘刷盘（0009，平台 `windows`，ModAVD/ModAVD#593）：WHPX 下 `userdata` 仍向客体报告直写，保留 0008 的 `discard=unmap`。qcow2 保持 `cache.no-flush=off`，只给文件子节点加 `file.cache.no-flush=on`。普通写成功返回前，QEMU 11 仍把数据和改过的映射交给 Windows，只是不再等文件刷到盘上。单独强杀进程不会清掉系统缓存；宿主死机或断电仍可能丢失已同步的数据和元数据。带单元测试，未上机验证。
- 数据盘扩容（0010，平台 `all`，ModAVD/ModAVD#576）：建盘时按双重间接块的槽位总数排列 resize inode 的预留项，按实际用到的最高槽计算该 inode 的大小，不改变预留数量。以 16 GiB 数据盘为例，1023 个预留块依次放在槽 1–1023，槽 0 留空。仅重编后的新引擎新建的盘生效，已有盘不变。未上机验证。
- 返回键松开（0011，平台 `all`，ModAVD/ModAVD#576）：Next 的 Virtio 键盘只保留暂停期间未送达的返回键松开，恢复后先送，再接受后续同键按下；即使新写入改走 goldfish-events，旧松开也只回到原键盘路径。输入流持键归属及其他键不变。带自动连发、快照重置与切换输入路径的单元测试。
- Vulkan 叠加层（0012，平台 `windows`，ModAVD/ModAVD#676）：新引擎启动器把六个 Windows 叠加层禁用开关按原值传给 QEMU，未设置或空值不新增；其它环境仍隔离。本改动未上机。
- vCPU 定时器（0022，平台 `all`，ModAVD/ModAVD#821）：给 vCPU 循环排的每一次执行都带着自己的定时器，做完才释放；以前定时器可能先被释放。
- 卡死检测（0023，平台 `all`，ModAVD/ModAVD#821）：线程 30–45 秒没反应时只写日志、留一份转储（每个进程最多一份），继续运行；恢复时再记一条。以前直接结束模拟器，电脑整体卡住半分钟就会丢掉安卓还没写完的数据。退出途中卡住的，从退出算起过一到两分钟仍没反应才结束进程。`ANDROID_EMU_HANG_CRASH=1` 恢复原来的做法，`ANDROID_EMU_HANG_DUMP=0` 不给卡死留转储。带单元测试。
- Windows 会话结束（0024，平台 `windows`，ModAVD/ModAVD#821）：启动器建一个隐藏窗口，Windows 注销、重启或关机时先让客体同步、再让安卓关机，最多等 3 秒。`ANDROID_EMU_SESSION_END=0` 关闭。带单元测试。
- 开关传递（0025，平台 `windows`，ModAVD/ModAVD#821）：把 `ANDROID_EMU_WHPX_INVTSC`、`ANDROID_EMU_WHPX_KEEP_XSAVE`、`ANDROID_EMU_SLIRP_TCP_KEEPALIVE` 按原值传给 QEMU。带单元测试。
- 窗口画面共享内存（0026，平台 `windows`，ModAVD/ModAVD#847）：给支持的窗口留两块缓冲区，窗口读一块时只写另一块，转屏时不会读到下一帧；旧窗口照旧用一块。
- 对话框遮罩（0027，平台 `windows`，ModAVD/ModAVD#846）：按 vbmeta 摘要和只读 vendor 镜像认出合成器把透明度减半的那一版镜像，给宿主打一个标记，配合 `engine/gfxstream/17124834` 的 0022。
- 首次建盘（0028，平台 `all`，ModAVD/ModAVD#867）：写块、跳过空洞、设长度、关闭文件时的错误逐层返回，建盘失败就停下；Windows 上先写同目录的临时文件，成功后再改名，不覆盖已有的盘。
- 画面读回（0029–0031，平台 `all`，ModAVD/ModAVD#906）：共享画面分条换色；监听方可以说明多久要一帧，没人要的帧不再读回，动画的最后一帧由定时器补读。配合 `engine/gfxstream/17124834` 的 0025。
- 开关传递（0032、0034、0035，平台 `windows`，ModAVD/ModAVD#254、ModAVD/ModAVD#932、ModAVD/ModAVD#933）：放行 `ANDROID_EMU_VK_ASTC_BC3=3`、`ANDROID_EMU_WHPX_X2APIC`、`ANDROID_EMU_WHPX_MAP_ON_TOUCH`。
- 本机端口隔离（0033，平台 `all`，ModAVD/ModAVD#835）：把 `ANDROID_EMU_SLIRP_DENY_HOST_PORTS`、`ANDROID_EMU_SLIRP_MANAGER_PORT_DIR` 传给 QEMU，配合 `engine/libslirp/17124834` 的 0006。
- 缩小录屏（0036，平台 `all`，ModAVD/ModAVD#940）：录像比画面小、画面能填满录像时，直接写进录像缓冲区，不再多留一份缩小后的画面。
- 暂停后整理堆（0037，平台 `windows`，ModAVD/ModAVD#940）：实例暂停成功后，请 Windows 收回进程里暂时用不到的堆缓存；没收回也照常算暂停成功。
- 补帧用的管道（0038，平台 `windows`，ModAVD/ModAVD#806）：管理器给出私有管道时，把句柄传给 QEMU 并交给 `virtio-gpu-gfxstream`；没给时不变。配合 `engine/gfxstream/17124834` 的 0038–0047。
- 会话结束不经 adb（0039，平台 `windows`，ModAVD/ModAVD#1043）：管理器用 `MODAVD_CONTROL_SOCKET` 给出套接字时，Windows 注销、重启或关机先经它请求保存和关机，没有应答再走 0024 原来的 adb 流程；没给时不变。带单元测试。

许可证按所改文件的文件头：0001、0002 只改 Apache-2.0 文件头的 `main_lib.cc`；0003 改 Apache-2.0 文件头的 `main_lib.cc`、`configure_metrics_writer.h`，以及没有文件头的 `help.cc`、`cmdline_options.h`（goldfish 仓库根目录没有 `LICENSE`）；0004 改 GPL-2.0 文件头的 `crash_uploader.cc`，Apache-2.0 文件头的 `crashreport.cc`、`main_lib.cc`；0005 改 Apache-2.0 文件头的 `disk_drive.cc`，GPL-2.0 文件头的 `disk_drive_test.cc`；0006 新增和修改的源文件都是 Apache-2.0 文件头，另改四个没有文件头的 `BUILD.bazel`；0007 改的源文件都是 Apache-2.0 文件头，另改一个没有文件头的 `DESIGN.md`；0008、0009 改 Apache-2.0 文件头的 `disk_drive.cc`，GPL-2.0 文件头的 `disk_drive_test.cc`；0010 只改 Apache-2.0 文件头的 `third_party/ext4_utils/indirect.c`；0011 新增和修改的源文件都是 Apache-2.0 文件头，另改一个没有文件头的 `BUILD.bazel`。0012 只改 Apache-2.0 文件头的 `env_passthrough_device.cc` 和 `env_passthrough_device_test.cc`。0022–0025 新增和修改的源文件都是 Apache-2.0 文件头，另改没有文件头的 `BUILD.bazel` 和说明文档。0026–0028 改的源文件都是 Apache-2.0 文件头，另改没有文件头的 `BUILD.bazel`。0029–0035 改的源文件也是，只有 0031 改的 `virtio_gpu_gfxstream.c`、`virtio_gpu_gfxstream_internal.h` 是 `GPL-2.0-or-later`；另改没有文件头的 `BUILD.bazel` 和说明文档。0036、0037 改的源文件都是 Apache-2.0 文件头。0038 改的源文件是 Apache-2.0 文件头，`virtio_gpu_gfxstream.c` 是 `GPL-2.0-or-later`。0039 改的和新增的源文件都是 Apache-2.0 文件头，另改两个没有文件头的 `BUILD.bazel`。

`engine/qemu/17124834` 的 0001（Windows，ModAVD/ModAVD#651）让 x86 WHPX 在缺少可选接口时仍能启动，必要时退回软件 APIC。

0002（Windows，ModAVD/ModAVD#254）只处理气球设备上报的空闲页。QEMU 11 已有上报队列，但 Windows 没有 `madvise`。对自有的私有匿名内存，优先用 `DiscardVirtualMemory`，失败时用 `MEM_RESET` 加 `VirtualUnlock`；协商了零填充值时只移出工作集，非零填充值仍跳过。不解除内存提交，不改变迁移和普通气球充放气的丢页语义。R2 实机测试证实客体已上报空闲页，QEMU 也执行了 discard。客体释放内存后 30 秒内，QEMU 私有工作集下降约 356 MiB，提交量没有下降。更长时间的结果仍在补测。

0002 所改的 `hw/virtio/virtio-balloon.c` 和 `include/hw/virtio/virtio-balloon.h` 是 GPL-2.0-only，`include/qemu/osdep.h` 是 GPL-2.0-or-later，`util/oslib-win32.c` 是 MIT。

0003（Windows，ModAVD/ModAVD#718）在后台处理空闲页回收，不在 QEMU 主锁里逐段回收；回收完成后才归还队列描述符，已在处理的请求会在设备重置、迁移以及 WHPX 解除本批内存块映射前收尾；无关内存变更不等待。按每约 1 GiB 上报在默认模拟器日志汇总回收耗时以及非完成回调的主锁等待。改动的气球设备源文件及 `include/system/memory.h` 为 GPL-2.0-only，`system/physmem.c` 为 LGPL-2.1-or-later。

0006–0014（Windows，ModAVD/ModAVD#821）是经典引擎修过、新引擎还没有的改动：
- WHPX 时钟（0006–0008）：运行中同步寄存器时不再改写客体的 TSC；向客体报告不变 TSC（CPUID 0x80000007），虚拟化层支持但没给分区打开时替它打开。`ANDROID_EMU_WHPX_INVTSC=0` 不报告。日志里有一行 `WHPX: invariant TSC: …` 写明结果。
- XSAVE（0009）：Windows 10 上不再关掉 XSAVE，客体能用 AVX。`ANDROID_EMU_WHPX_KEEP_XSAVE=0` 在 Windows 10 上恢复原来的做法。
- 暂停（0010）：暂停虚拟机时客体的 TSC 和虚拟时钟一起停、一起走。
- 网络轮询（0011）：主循环在 Windows 上用 `WSAPoll()` 查所有 slirp 套接字，不再只查前 64 个；被拒绝的连接能报上来。带单元测试 `main_loop_win32_test`。
- 磁盘（0012、0013）：读失败时返回错误，不再当成读到全零；内存里相邻的片段合成一次调用，不超过 64 KiB 的零碎请求经过一个缓冲区一次写完。
- 协程栈（0014）：1 MiB 的协程栈用到多少提交多少，不再一开始就整块提交。

这几份改的 `target/i386/whpx/whpx-all.c`、`include/system/whpx-internal.h` 和新增的 `google/tests/main_loop_win32_test.c` 是 GPL-2.0-or-later，`util/main-loop.c`、`block/file-win32.c`、`util/coroutine-windows.c` 是 MIT，另改没有文件头的 `BUILD.bazel`、`google/build/BUILD.common`。

0015（Windows，ModAVD/ModAVD#837）：标准输入接的是空设备或文件时，读到结尾就结束读取线程，以前会一直空转、占满一个 CPU 核。移除标准输入设备时，由主线程取消等待并关闭句柄。

0016、0017（平台 `all`，ModAVD/ModAVD#906）：重启时清掉 HPET 留下的中断；安卓开机后不再用的 HPET 定时器不再每秒叫醒主循环 250 次，读寄存器时再算出当前值。带单元测试 `hpet_test`。

0018、0019（Windows，ModAVD/ModAVD#932）：告诉客体 Zen 5 在用户态和内核态之间不受 SRSO 影响，内核不再给每次函数返回加防护，Zen 3、Zen 4 不变；中断控制器改用 x2APIC，叫醒别的核更省，`ANDROID_EMU_WHPX_X2APIC=0` 或虚拟化层不支持时用回 xAPIC。

0020、0021（Windows，ModAVD/ModAVD#933）：归还空闲页改用 `MEM_RESET` 加 `VirtualUnlock`，不再用很慢的 `DiscardVirtualMemory`；客体内存按 2 MiB 一块、第一次用到时映射并一次填好，`ANDROID_EMU_WHPX_MAP_ON_TOUCH=0` 恢复开机时整段映射。0002 里「优先用 `DiscardVirtualMemory`」的说法从这里起不再适用。

0022（Windows，ModAVD/ModAVD#939）：标准输出不是控制台时，串口输出攒到换行再写，没写完的半行最多等 20 毫秒。

0023（Windows，ModAVD/ModAVD#684、ModAVD/ModAVD#940）：客体经气球交还的整页主存，确认请求前先按归还空闲页的办法收回；放气时直接确认，不再为每一页写一条警告。没有请求时什么都不变，管理器目前不发请求。

0016、0017 改的 `hw/timer/hpet.c` 是 LGPL-2.1-or-later，新增的 `google/tests/hpet_test.c` 是 GPL-2.0-or-later；0018–0021 改的 `target/i386/whpx/whpx-apic.c` 是 GPL-2.0-only，`hw/virtio/virtio-balloon.c` 是 GPL-2.0-only，`util/oslib-win32.c` 是 MIT，其余 WHPX 文件是 GPL-2.0-or-later；0022 改的 `chardev/char-win-stdio.c` 是 MIT；0023 只改 `hw/virtio/virtio-balloon.c`。

`engine/gfxstream/17124834` 的 0003（Windows，ModAVD/ModAVD#754）只加诊断日志：开机时在默认模拟器日志里逐行记下宿主 Vulkan 显卡（名称、厂商和设备编号、驱动版本、Vulkan 版本、是否选中）；宿主拼合的图层组合变化时，记下各层和输出图像的格式、尺寸、tiling、用途和导入导出方式，同一组合每分钟只记一次，至少隔 1 秒，每分钟最多 120 行，超出的只计数。不改选卡、特性开关和建图像的方式。改的文件都是 Apache-2.0 文件头。

0013（ModAVD/ModAVD#821）：交换链图像由宿主直接呈现时，不再给每张图像分配读回用的暂存缓冲；要读回的路径不变。0014（ModAVD/ModAVD#821、ModAVD/ModAVD#297）：客体进程在大块传输中途被杀时，读流的线程能看到退出请求并结束等待。以前后台清理线程会一直等它，之后关闭的应用不再释放资源，重启安卓或读快照时主循环也会卡住。两份都带单元测试，改的文件是 Apache-2.0 文件头。

0015–0018 从上游 gfxstream 摘来（ModAVD/ModAVD#41），保留原作者和原说明（0018 只拿了一部分，作者写维护者，说明里留着原作者和上游提交号），和上游不同的地方写在各份的 `[ModAVD backport: …]` 里：
- 0015：应用提交时没带时间线信号量数值数组（规范允许）时，宿主不再访问空指针，不再整个崩溃。
- 0016：应用的一个线程退出时，先让它已经发来的命令执行完（最多 5 秒）再停，同进程的其他线程不会一直等一个被跳过的序号。客体进程已经死掉、或者等的途中死掉的，马上强停，不等满 5 秒；这一处是我们加的，和 0014 配合。
- 0017：清理一个死掉的进程时最多先等 2 秒，等不到就排到队尾重试，最多 11 次，不再挡住后面所有进程的清理。仍不退出的记错误日志、转为待回收：等渲染线程真的退出或关机时补做一次清理，这期间保存和读取快照会报失败，重启安卓照常继续、记一条警告。上游到这一步会直接丢掉清理、却算作完成，这一处是我们改的。
- 0018：宿主编译 Vulkan 管线时，同进程的其他线程不用再排队等。等序号的线程等久了改为短睡；Windows 上最短也要睡约 0.5 毫秒，所以先自旋这么久再睡，这一处是我们加的。

四份都带单元测试，改的文件是 Apache-2.0 文件头。

0019、0020 也从上游 gfxstream 摘来（ModAVD/ModAVD#41；0019 只拿了一部分，作者写维护者，说明里留着原作者和上游提交号），处理交换链图像在客体和宿主之间的交接：
- 0019：交还、取回交换链图像用的命令缓冲改成池，上一次提交没跑完的不再重录。只拿了这一个提交，没有带上游在它前面的设备丢失系列：非 Android 宿主上设备丢失最终仍会结束进程，那个系列对桌面模拟器用处不大，冲突却很多。
- 0020：宿主读回图像前，先把归属从外部队列转回来，读完再交还；没有绑定窗口时，拼合结果照样交还。分配或映射显存失败时，日志记成错误并带上大小和内存类型。

两份都带单元测试，改的文件是 Apache-2.0 文件头。AMD 显卡上单个图层花屏（ModAVD/ModAVD#754、ModAVD/ModAVD#814）在加上这两份以后仍能复现，不是由它们修复的。

0021（ModAVD/ModAVD#754、ModAVD/ModAVD#814）修的就是这种花屏：客体把画面交出来时的图像布局和队列归属，在命令提交时交给宿主，宿主按它接手、用完原样还回。以前宿主不知道布局，从「未定义」转换，AMD 驱动会丢弃画面内容。带单元测试，改的文件是 Apache-2.0 文件头。

0022（Windows，ModAVD/ModAVD#846）：在启动器标记的镜像上，还原对话框背后全屏黑色遮罩的透明度，背景不再过暗。0023、0024（Windows，ModAVD/ModAVD#850）：NVIDIA 显卡上，图像的内存推迟到第一次真正用到时再分配；安卓原生缓冲区第一次导入时，先导入外部内存再等所有权转移。用来减缓进程专用显存读数的异常增长，读数仍会涨。改的文件是 Apache-2.0 文件头。

0025（ModAVD/ModAVD#906）：整幅画面直接读进目标缓冲，不再经 `mLinear` 多拷一次；之后只写一部分时先把 `mLinear` 补齐。带单元测试。

0026–0030（Windows，ModAVD/ModAVD#254）：`ANDROID_EMU_VK_ASTC_BC3=3` 把 ASTC 纹理存成 BC7，默认关闭；同时修正 BC3 档会覆盖应用推送常量、给视图多加用途的两处问题。带单元测试。

0031、0032（Windows，ModAVD/ModAVD#906）：图形通道的消费线程睡前清掉过期的唤醒标记；空档通常很长的通道只空转 50 微秒。`ANDROID_EMU_ASG_AWAKE_SPIN_US` 的含义不变。带单元测试。

0033（平台 `all`，ModAVD/ModAVD#915）：端点位数不够的 ASTC 块按规范显示成错误色，不再越界读。

0034–0036（0035 仅 Windows，ModAVD/ModAVD#904、ModAVD/ModAVD#921）：Vulkan 内存分配失败时记下大小、内存类型和所在的堆，Windows 上再记系统提交量、进程私有内存和显存预算；压缩纹理的任一级创建失败时，清理已建的图像并返回错误。

0037（Windows，ModAVD/ModAVD#940）：1 MiB 以上、只在显卡上用的 RGBA 画面，中转缓冲挂接时只预留，第一次传输时再清零。

0025–0037 改的源文件都是 Apache-2.0 文件头，着色器源文件和重新生成的 `.inl` 没有文件头，按仓库 `LICENSE` 属 Apache-2.0。

0038–0047（Windows，ModAVD/ModAVD#806）：给窗口的 DLSS 补帧提供真实输入。窗口请求时，从游戏的 3D 渲染里取深度，和合成好的画面一起经共享纹理、围栏交给窗口；没有 3D 深度时不送。0038–0043 是呈现记录和校验过的传输，0044 是现在用的 Capture-V4，0045 修正深度的取法，0046 在功能关着时跳过深度钩子、采集器初始化失败后最多重试 3 次，0047 在画面直接读回的路径上也采集。`v4_wire_test` 等独立测试在主题的 `tests/` 里，不在补丁里。新增的源文件都标 `SPDX-License-Identifier: Apache-2.0`，改的源文件是 Apache-2.0 文件头，另改没有文件头的 `BUILD.bazel` 和 `renderControl.in`。

0048、0049（Windows，ModAVD/ModAVD#921）：显卡不支持 ASTC 时默认存成 BC7，显卡缺条件时照旧退回 RGBA8，`modavd.toml` 的 `next_texture_compression = "off"` 可以关掉。格式列表里只有同块大小的 UNORM 和 sRGB 的纹理也转，走 ANGLE 的 OpenGL ES 游戏因此能用上；4x4、5x5 这类小块的 UNORM 纹理当时仍是 RGBA8，由 0050 改掉。改的文件都是 Apache-2.0 文件头。

0050（Windows，ModAVD/ModAVD#1066）：所有块大小的 LDR UNORM 纹理都存成 BC7，尺寸上限从 4096×4096 放宽到 8192×8192；转码拆成 2048×2048 像素一块，每块一次 dispatch，显卡可以在两块之间处理别的任务。着色器没有改，仍用 `next_texture_compression = "off"` 关掉。改的文件都是 Apache-2.0 文件头。

`engine/libslirp/17124834`（ModAVD/ModAVD#821）：非阻塞连接失败时把结果告诉客体，不再等到超时（0001，Windows）；不能用原始 ICMP 时改走 UDP 的 ping 最多留 64 个、10 秒没回就关（0002）；客体发起的 TCP 连接空闲 3 秒后开始探测、每秒一次、5 次没回就断开（宿主转发进来的不动），`ANDROID_EMU_SLIRP_TCP_KEEPALIVE=空闲,间隔,次数` 可以改，`0` 关闭（0003，Windows）；客体的接收缓冲满时遇到连接错误不再去读，直接重置客体的连接，免得主循环空转、断掉的下载看起来像正常结束（0004）；0005 是 Windows 上的套接字测试 `winsocktest`；客体经网关地址连本机回环时，拒绝名单里的端口和管理器正在用的端口，应用代理和用户自己的服务照常能连（0006，平台 `all`，ModAVD/ModAVD#835）。改的源文件是 BSD-3-Clause，`src/slirp.c` 是 MIT，`BUILD.bazel` 是 Apache-2.0。

「回放后的树」一栏是本地分支头的提交编号，它不在公开服务器上；核对时比的是树：回放后的树（`git rev-parse HEAD^{tree}`）和这个提交的树相同。

回放示例：

```sh
git init goldfish && cd goldfish
git fetch --depth 1 https://android.googlesource.com/platform/hardware/generic/goldfish e5796de409e8e612fa969f313ceabb4a9ea61d93
git checkout -b next FETCH_HEAD
git am --keep-cr ../patches/engine/goldfish/17124834/*.patch

cd ..
git init qemu11 && cd qemu11
git fetch --depth 1 https://android.googlesource.com/platform/external/qemu e5999e05bcf002fbb49efe65942849d55b71488a
git checkout -b next FETCH_HEAD
git am --keep-cr ../patches/engine/qemu/17124834/*.patch

cd ..
git init libslirp && cd libslirp
git fetch --depth 1 https://android.googlesource.com/trusty/external/qemu-libslirp aca0267c92fed933999178c601435759e69c027e
git checkout -b next FETCH_HEAD
git am --keep-cr ../patches/engine/libslirp/17124834/*.patch
```

## Windows 0.55.0 独立窗口

独立窗口沿用已核的 0.53.0 gfxstream 和 0.51.0 Crashpad 补丁组，它们的锁定树没有新补丁。Windows 包不消费 Linux 独立窗口主题。

## Windows 0.56.0 独立窗口

窗口源码按 `window/qemu/0.56.0` 回放，共 209 份补丁。gfxstream 和 Crashpad 没有新补丁，仍用 0.53.0 和 0.51.0 的锁定树。Linux 独立窗口不在 Windows 组内。

## Windows 0.58.0 独立窗口

窗口源码按 `window/qemu/0.58.0` 回放，共 222 份补丁：0210–0215 是按键映射面板和宏的修复，0216–0218 重做标题栏、应用标签和面板外观（ModAVD/ModAVD#832），0219–0222 减少输入等待、绘制占用和最小化后的开销（ModAVD/ModAVD#838）。gfxstream 和 Crashpad 没有新补丁，仍用 0.53.0 和 0.51.0 的锁定树。Linux 独立窗口不在 Windows 组内。

## Windows 0.59.0 独立窗口

窗口源码按 `window/qemu/0.59.0` 回放，共 247 份补丁：0223 拖放 APK 走私有 adb 端口、认大写 `.APK`（ModAVD/ModAVD#853），0224 三点菜单里的快捷设置（ModAVD/ModAVD#854），0225 竖屏打开横屏应用时画面和点击一起转正（ModAVD/ModAVD#847），0226 滚轮（ModAVD/ModAVD#862），0227–0243 放大、看不见、启动和拖动时更省 CPU（ModAVD/ModAVD#859），0244 打字前逐个核对输入法连接（ModAVD/ModAVD#836），0245、0246 F11 全屏（ModAVD/ModAVD#854），0247 超时或关窗时结束等待设备的 adb 客户端（ModAVD/ModAVD#876）。gfxstream 和 Crashpad 没有新补丁，仍用 0.53.0 和 0.51.0 的锁定树。Linux 独立窗口不在 Windows 组内。

## Windows 0.60.0 独立窗口

窗口源码按 `window/qemu/0.60.0` 回放，共 251 份补丁：0248 在画面上编辑和预演宏（ModAVD/ModAVD#887），0249 用显卡缩放和显示安卓画面，窗口自己少占 CPU，`MODAVD_WINDOW_GPU=0` 用回原来的画法（ModAVD/ModAVD#936），0250、0251 显示器关着时照常出画面，从虚拟屏或远程控制软件上看不会停住（ModAVD/ModAVD#948；0250 只认虚拟屏，被 0251 取代）。gfxstream 和 Crashpad 没有新补丁，仍用 0.53.0 和 0.51.0 的锁定树。Linux 独立窗口不在 Windows 组内。

## Windows 0.62.0 独立窗口

窗口源码按 `window/qemu/0.62.0` 回放，共 262 份补丁：0252 加原生出画窗口，可选 FSR、XeSS、DLSS 补帧和 FSR1 超分辨率，0253–0262 加 DLSS 超分辨率、引擎送来的真实深度和光流，并修正后端失败、最小化再恢复时的处理（都是 ModAVD/ModAVD#806）。默认全部关闭，关着时画面照旧由显卡显示。编译要带三家的 SDK，见[编窗口程序](../tools/build/README.md#编译)；运行库不随窗口发。gfxstream 和 Crashpad 没有新补丁，仍用 0.53.0 和 0.51.0 的锁定树。Linux 独立窗口不在 Windows 组内。

## Windows 0.63.0 独立窗口

窗口源码按 `window/qemu/0.63.0` 回放，共 265 份补丁：0263 让窗口的安全关机和最后一次保存先经管理器的套接字，没有应答再走 adb（ModAVD/ModAVD#1043）；0264 让按键映射从指定起点滑到按下时的鼠标位置（ModAVD/ModAVD#402）；0265 让触摸屏能直接在窗口里点按（ModAVD/ModAVD#1022）。0263 改的和新增的源文件是 Apache-2.0 文件头，另改没有文件头的 `CMakeLists.txt`；0264、0265 改的 `emulator-qt-window.cpp` 是 GPL-2.0 文件头，其余是 Apache-2.0。独立测试在主题的 `tests/` 里，不在补丁里。gfxstream 和 Crashpad 没有新补丁，仍用 0.53.0 和 0.51.0 的锁定树。Linux 独立窗口不在 Windows 组内。

## Windows 0.64.0 独立窗口

窗口源码按 `window/qemu/0.64.0` 回放，共 286 份补丁：0266–0283 让按键映射支持功能键、小键盘、标点、导航键、鼠标中键和滚轮，加上方向技能、可循环的宏和操作录制（ModAVD/ModAVD#1052、ModAVD/ModAVD#1056）；0284 让窗口在 adb 断开后按最后确认的画面方向继续接受触摸（ModAVD/ModAVD#1081）；0285 让录制在打开标题栏菜单、改变窗口大小时继续，被打断时提示（ModAVD/ModAVD#1103）；0286 在用鼠标离开当前画面时停下循环宏（ModAVD/ModAVD#1104）。改的 `emulator-qt-window.cpp`、`emulator-qt-window.h` 和 `tool-window.cpp` 是 GPL-2.0 文件头，其余和新增的 `modavd-recording.h`、`modavd-recording-dialog.h` 是 Apache-2.0。独立测试在主题的 `tests/` 里，不在补丁里。gfxstream 和 Crashpad 没有新补丁，仍用 0.53.0 和 0.51.0 的锁定树。Linux 独立窗口不在 Windows 组内。
