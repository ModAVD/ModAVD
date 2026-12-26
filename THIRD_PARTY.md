# 第三方组件

这里是摘要。逐个文件的声明和许可证全文在主包的 `LICENSES\NOTICE.txt`，`LICENSES\NOTICE.csv` 是同样内容的表格。新引擎的组件另见 `sdk\emulator\engine-next\notice.md` 和 `sbom.spdx.json`，窗口程序的另见 `sdk\emulator\window\LICENSES\`。

下面「新引擎」「窗口程序」「磁盘工具」三节的路径从 `sdk\emulator\` 算起，「随包组件」一节从包的根目录算起。

## 我们改过的

补丁在 [`patches/`](patches/)，每个补丁按它所改文件的许可证发布。基准提交、补丁目录和逐个补丁的许可证见 [`patches/BASE.md`](patches/BASE.md)。

| 用在哪里 | 组件 | 补丁的许可证 | 打完补丁的源码 |
|---|---|---|---|
| 新引擎 | goldfish（AOSP `platform/hardware/generic/goldfish`） | Apache-2.0，少数文件 GPL-2.0 | [ModAVDGoldfish](https://github.com/ModAVD/ModAVDGoldfish) |
| 新引擎 | QEMU 11（AOSP `platform/external/qemu`） | GPL-2.0、LGPL-2.1-or-later 或 MIT | [ModAVDQemu](https://github.com/ModAVD/ModAVDQemu) 的 `next/release/*` 分支 |
| 新引擎 | gfxstream（AOSP `platform/hardware/google/gfxstream`） | Apache-2.0 | [ModAVDGfxstream](https://github.com/ModAVD/ModAVDGfxstream) 的 `next/release/*` 分支 |
| 新引擎 | libslirp（AOSP `trusty/external/qemu-libslirp`） | BSD-3-Clause 或 MIT，一个构建文件 Apache-2.0 | [ModAVDLibslirp](https://github.com/ModAVD/ModAVDLibslirp) |
| 窗口程序、磁盘工具 | QEMU / Android Emulator（AOSP `platform/external/qemu`） | GPL-2.0 或 Apache-2.0 | ModAVDQemu 的 `release/*` 分支 |
| 窗口程序 | gfxstream、Crashpad（AOSP `platform/external/crashpad`） | Apache-2.0 | ModAVDGfxstream 的 `release/*` 分支、[ModAVDCrashpad](https://github.com/ModAVD/ModAVDCrashpad) |
| ARM64 转译 | Digitalis | Apache-2.0 | [ModAVDDigitalis](https://github.com/ModAVD/ModAVDDigitalis) |
| KernelSU | 内核模块 `kernelsu.ko` | GPL-2.0-only | [ModAVDKernelSU](https://github.com/ModAVD/ModAVDKernelSU) |

## 新引擎

目录 `engine-next\`。

| 组件 | 许可证 | 怎么用 | 在哪些文件里 |
|---|---|---|---|
| QEMU 11 | GPL-2.0-only，部分文件 MIT、BSD、SoftFloat-2a 等 | 编进程序 | `bin\qemu-system-x86_64.exe` |
| FFmpeg 8.0，启用了 GPL 部分和 libx264 | GPL-2.0-or-later，部分文件 MIT、BSD-2-Clause、IJG | 静态链接 | `lib\qemu\goldfish.dll` |
| x264（API 148） | GPL-2.0-or-later | 静态链接，来自 AOSP 的预编译库 | `lib\qemu\goldfish.dll` |
| GLib 2.82.2 | LGPL-2.1-or-later | 静态链接 | `bin\qemu-system-x86_64.exe` |
| libslirp | BSD-3-Clause，部分文件 MIT | 静态链接 | `bin\qemu-system-x86_64.exe` |
| 7-Zip 24.09（不含 Rar 部分） | LGPL-2.1-or-later、BSD | 只在编译时用来打包调试符号 | 不在包里 |
| SeaBIOS、SeaVGABIOS 1.17.0 | LGPL-3.0 | 固件 | `share\qemu\bios*.bin`、`vgabios-*.bin` |
| iPXE | GPL-2.0，部分文件另有 UBDL 等条款 | 固件 | `share\qemu\efi-*.rom` |
| QEMU 选项 ROM、键盘映射 | 同 QEMU | 固件和数据 | `share\qemu\` 里的其他文件 |
| gfxstream | Apache-2.0，部分文件 BSD-3-Clause、ISC、MIT | 动态库 | `lib\qemu\gfxstream_backend.dll` |
| Crashpad | Apache-2.0 | 独立程序和静态链接 | `bin\crashpad_handler.exe`、`emulator.exe` 等 |
| netsim | Apache-2.0，`netsimd.exe` 静态链接了 GLib（LGPL-2.1-or-later） | Google 的预编译件，原样随附 | `bin\netsimd.exe`、`bin\netsim.exe` |
| ANGLE | BSD-3-Clause，另含 SPIRV-Tools、zlib 等 Apache-2.0、MIT、Zlib 代码 | 动态库 | `lib64\libEGL.dll`、`libGLESv2.dll`、`libshadertranslator.dll` |
| Mesa lavapipe，静态链接了 LLVM | MIT，部分文件 BSD-2-Clause、BSD-3-Clause、BSL-1.0 等；LLVM 是 Apache-2.0 WITH LLVM-exception | 动态库 | `lib64\libvulkan_lvp.dll`、`lib64\vulkan\libvulkan_lvp.dll` |
| Vulkan 加载器 | Apache-2.0，部分文件 MIT、HPND-Kevlin-Henney | 动态库 | `lib64\vulkan-1.dll`、`lib64\vulkan\vulkan-1.dll` |

其余宽松许可证的库都列在 `notice.md` 里。protobuf、BoringSSL、libvpx、dav1d、AOM、libpng、zlib 等由 AOSP 的构建写进去，版本见 `sbom.spdx.json`；gRPC、WebRTC、libslirp、Mesa、LLVM 等没有在 AOSP 里声明许可证的库，ANGLE、netsim 这些预编译文件，以及上面各组件里许可证不同的个别文件，由打包工具按 [`next-engine-libraries.json`](tools/pubrel/config/next-engine-libraries.json) 补上，附许可证全文。

FFmpeg、x264、GLib、7-Zip、SeaBIOS、iPXE 和 netsim 的确切版本、来源和 SHA-256 登记在 [`next-source-lock.json`](tools/pubrel/config/next-source-lock.json)，怎么取得见[新引擎的第三方源码](tools/pubrel/NEXT-SOURCE-OFFER.md)。

## 窗口程序

目录 `window\`，从 AOSP `emu-main-dev` 源码树单独编出。

| 组件 | 许可证 | 怎么用 | 在哪些文件里 |
|---|---|---|---|
| Android Emulator 的界面代码 | GPL-2.0 和 Apache-2.0，按各文件的文件头 | 编进程序 | `fishtank.exe`、`libandroid-emu-*.dll`、`libemugl_common.dll` |
| Qt 6.5.3（含 Qt WebEngine） | LGPL-3.0-only | 动态库 | `Qt6*AndroidEmu.dll`、`lib64\qt\` |
| Chromium（在 Qt WebEngine 里） | BSD-3-Clause 和它自带组件的许可证 | 同上 | `Qt6WebEngineCoreAndroidEmu.dll`、`lib64\qt\` |
| FFmpeg 4.4.2，启用了 GPL 部分，不含 x264 | GPL-2.0-or-later | 静态链接 | `fishtank.exe` |
| GLib | LGPL-2.1-or-later | 动态库 | `libglib2_windows_msvc-x86_64.dll` |
| gfxstream、Crashpad、gRPC、BoringSSL、Tink | Apache-2.0 | 静态链接 | `fishtank.exe` |
| RE2、libvpx 1.12.0 | BSD-3-Clause | 静态链接 | `fishtank.exe` |
| Abseil | Apache-2.0 | 动态库 | `libabseil_dll.dll` |
| protobuf | BSD-3-Clause | 动态库 | `liblibprotobuf.dll` |
| ANGLE 着色器转换器 | BSD-3-Clause | 动态库 | `libshadertranslator.dll` |
| SwiftShader | Apache-2.0 | 动态库 | `lib64\gles_swiftshader\` |
| curl | curl 许可证 | 动态库 | `libandroid-emu-curl.dll` |
| Mozilla 根证书 | MPL-2.0 | 数据 | `lib\ca-bundle.pem` |

其余静态链接的库见 `NOTICE.txt` 第 1、2 部分。全部源码仓库和提交列在 [`window-source-lock.json`](tools/build/window-source-lock.json)。Qt 的预编译文件来自 AOSP，Google 没有记录对应的确切提交，源码包里放的是 Qt 6.5.3 官方源码。

## 磁盘工具

`qemu-img.exe` 和它旁边的 DLL 取自 ModAVD 0.53.0 的经典引擎，不重编。

| 组件 | 许可证 | 在哪些文件里 |
|---|---|---|
| QEMU（Android 版，基于 2.12） | GPL-2.0-only | `qemu-img.exe`、`libandroid-emu-base-logging.dll` |
| GLib | LGPL-2.1-or-later | `libglib2_windows_msvc-x86_64.dll` |
| Abseil | Apache-2.0 | `libabseil_dll.dll` |

## 随包组件

各组件的版本见包里的 `modavd-manifest.json`（社区版管理器不在里面，见 `<版本>.components.json`），源码仓库和提交见 [`release/`](release/) 下每版的 `<版本>.components.json`。

| 文件 | 许可证 |
|---|---|
| `ModAVD.exe`（管理器）、`tools\modavd.exe`（命令行、MCP） | AGPL-3.0-or-later；静态链接的 Go 运行时和标准库是 BSD-3-Clause。源码在 [ModAVDManager](https://github.com/ModAVD/ModAVDManager) |
| `sdk\emulator\engine-next\digitalis\`（ARM64 转译层） | Apache-2.0，其中的 Android 源码按各自条款（bionic 多为 BSD），见目录里的 `LICENSE`、`NOTICE` 和 `SOURCES.json`。源码在 [ModAVDDigitalis](https://github.com/ModAVD/ModAVDDigitalis) |
| `sdk\emulator\engine-next\kernelsu\` | `kernelsu.ko` 是 GPL-2.0-only；`ksud`、`ksuinit` 和管理应用是 KernelSU 的上游原件，GPL-3.0-or-later。模块源码在 [ModAVDKernelSU](https://github.com/ModAVD/ModAVDKernelSU) |
| `components\modavd-ime.apk`（宿主输入法） | AGPL-3.0-or-later。源码在 [ModAVDHostIME](https://github.com/ModAVD/ModAVDHostIME) |
| `components\com.modavd.applist_<版本码>.apk`（应用列表桌面） | MIT，基于 [android-app-list](https://github.com/alexeygrigorev/android-app-list)，只用 Android SDK。源码在 [ModAVDLauncher](https://github.com/ModAVD/ModAVDLauncher) |
| `components\installerx-revived.apk`（InstallerX Revived） | GPL-3.0-only，上游原包。上游仓库是 [wxxsfxyzm/InstallerX-Revived](https://github.com/wxxsfxyzm/InstallerX-Revived)，对应源码归档在同一个 Release 的源码包里 |
| `extras\modavd_extras.dll`（截图库）、`mumu-shim\shell\sdk\external_renderer_ipc.dll`（MuMu 兼容外壳） | LGPL-3.0-or-later；静态链接 Microsoft 的 C 运行库。源码在 [ModAVDExtras](https://github.com/ModAVD/ModAVDExtras) |
| `sdk\emulator\resources\modavd\modavd-prefetch`（启动预读）、`sdk\emulator\engine-next\bridge-next\`、`tools\modavd-bridge.ps1`（[执行桥](https://modavd.github.io/archive/bridge)，已停止开发） | AGPL-3.0-or-later；执行桥的库静态链接 Android NDK 的 libc++（Apache-2.0 WITH LLVM-exception）。源码在 [ModAVDBridge](https://github.com/ModAVD/ModAVDBridge)，脚本在 [`package/`](package/) |
| `ModAVD-NuxtUI(beta).exe`、`ModAVD-FlutterUI(beta).exe`、`ui\flutter\`（社区版管理器，只在 full 包里） | 见 `LICENSES\ModAVD-community-NOTICE.txt`、`LICENSES\ModAVD-NuxtUI-NOTICE.txt`、`LICENSES\ModAVD-FlutterUI-NOTICE.txt` |

ModAVD 自己的程序、Digitalis 和 KernelSU 模块仓库的源码归档都在源码包的 `modavd-src.tar.xz` 里。本仓库各部分的许可证见 README 的[许可证与源码](README.md#许可证与源码)。

## 微软的再分发文件

按微软的再分发条款原样随附，不是开源软件：

- Microsoft Visual C++ 2022 运行库：`msvcp140*.dll`、`vcruntime140*.dll`、`concrt140.dll`、`vccorlib140.dll`，在 `sdk\emulator\`、`engine-next\` 和 `window\` 下。
- `engine-next\lib64\d3dcompiler_47.dll`：Direct3D 着色器编译器。依据是 Windows SDK 许可条款第 2.a 节「Distributable Code」和它所指的 [REDIST.TXT 清单](http://go.microsoft.com/fwlink/?LinkId=524842)。

## 程序图标

`ModAVD.exe`、窗口程序和 `qemu-system-x86_64.exe` 的图标是 ModAVD 自己的，**不随包里的任何许可证授权**。见 `NOTICE.txt` 第 2 部分的程序图标条目。

## 不在包里的

adb 和安卓系统镜像是 Google 的软件，受《Android 软件开发套件许可协议》约束。管理器的「下载组件」或 `tools\modavd.exe components fetch` 在你同意协议后从官方渠道下载。

## 许可证全文

在主包的 `LICENSES\` 下。前七份也附在 `NOTICE.txt` 第 3 部分，那里记了来源和 SHA-256。

| 文件 | 取自 |
|---|---|
| `Apache-2.0.txt` | AOSP `external/tink` 的 LICENSE，和本仓库的 [LICENSE](LICENSE) 相同 |
| `GPL-2.0.txt` | https://www.gnu.org/licenses/old-licenses/gpl-2.0.txt |
| `LGPL-2.1.txt` | https://www.gnu.org/licenses/old-licenses/lgpl-2.1.txt |
| `GPL-3.0.txt` | https://www.gnu.org/licenses/gpl-3.0.txt |
| `LGPL-3.0.txt` | https://www.gnu.org/licenses/lgpl-3.0.txt |
| `MPL-2.0.txt` | https://www.mozilla.org/media/MPL/2.0/index.txt |
| `AGPL-3.0.txt` | 和本仓库的 [package/LICENSE](package/LICENSE) 相同 |
| `app-list-LICENSE.txt` | ModAVDLauncher 的 LICENSE |
| `GPL-2.0-only.txt` | ModAVDKernelSU 的 `LICENSES/` |
| `FFmpeg-x264-GPL-2.0.txt` | 新引擎所用 FFmpeg 源码的 `COPYING.GPLv2` |
| `SeaBIOS-LGPL-3.0.txt`、`SeaBIOS-GPL-3.0.txt` | 新引擎所用 SeaBIOS 源码 |
| `iPXE-GPL-2.0.txt`、`iPXE-UBDL.txt` | 新引擎所用 iPXE 源码 |
