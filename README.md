# ModAVD

**简体中文** | [English](README.en.md)

<!-- README.md 和 README.en.md 逐节对应：改了其中一份，请在同一个 PR 里把另一份也改了。 -->

![ModAVD](assets/banner.png)

[![最新版本](https://img.shields.io/github/v/release/ModAVD/ModAVD?label=%E6%9C%80%E6%96%B0%E7%89%88%E6%9C%AC)](https://github.com/ModAVD/ModAVD/releases/latest)
[![下载量](https://img.shields.io/github/downloads/ModAVD/ModAVD/total?label=%E4%B8%8B%E8%BD%BD%E9%87%8F)](https://github.com/ModAVD/ModAVD/releases)
[![Stars](https://img.shields.io/github/stars/ModAVD/ModAVD?style=flat)](https://github.com/ModAVD/ModAVD/stargazers)
[![QQ 群](https://img.shields.io/badge/QQ%E7%BE%A4-1121101737-12B7F5?logo=qq&logoColor=white)](https://qm.qq.com/q/LhFTP5ii4w)
[![Discord](https://img.shields.io/badge/Discord-%E5%8A%A0%E5%85%A5-5865F2?logo=discord&logoColor=white)](https://discord.gg/jauZQgGBH2)
[![Discussions](https://img.shields.io/github/discussions/ModAVD/ModAVD?label=Discussions)](https://github.com/ModAVD/ModAVD/discussions)

ModAVD 是一款安卓模拟器，目前支持 Windows，计划支持更多平台。

~~bug滞销，帮帮我们~~

**文档站：<https://modavd.github.io/>**（安装、升级、反馈、隐私、各组件和参与开发的说明都在那里）

> `main` 上的文档可能介绍尚未随整包发布的改动。安装和升级时，请以所用版本的发布说明为准。

- [这是什么](#这是什么)
- [已实测的游戏](#已实测的游戏)
- [适用环境](#适用环境)
- [安装](#安装)
- [升级](#升级)
- [许可证与源码](#许可证与源码)
- [反馈](#反馈)
- [交流](#交流)
- [隐私](#隐私)
- [赞赏](#赞赏)
- [免责声明](#免责声明)
- [图标与美术](#图标与美术)

## 这是什么

- 用管理器带窗口启动，或用命令行无窗口运行。
- 复制出来的实例也带着原来的游戏、登录状态和设置。
- 每台实例都可以单独选择分辨率和横竖屏方向。
- 在模拟器窗口里，可以直接用 Windows 输入法打字。
- 更新 ModAVD 时会保留已有的实例、游戏和登录状态。
- ModAVD 可以接入 AUTO-MAS、MAA 等自动化工具。

<!-- 管理器实例列表截图待补。 -->

| 实例设置 | 模拟器窗口 |
| --- | --- |
| ![管理器里的分辨率、DPI 和横竖屏设置](assets/readme/manager-settings.png) | ![打开安卓系统设置的模拟器窗口，标题栏上有截图、旋转、最大化和音量按钮](assets/readme/instance-window.png) |

和官方模拟器相比，已发布的 0.43.0 不再向 Google 上传使用统计和崩溃报告，也不向 Google 检查更新、下载特性开关；write-through 降低强行结束时 qcow2 元数据损坏的风险，但仍应先执行 `sync`；安卓释放的内存还给 Windows；数据盘默认 256 GB、电脑上只按实际写入占空间，也可以改成指定大小；明日方舟、终末地下资源走单独的下载盘，不再被频繁落盘拖慢；带窗口时标题栏有最大化、截图、旋转按钮，开了声音的实例还有音量按钮；修了一批图形、网络和 WHPX 的问题；0.36.0 起带 arm64 执行桥，让一部分只有 arm64 版本的游戏也能跑，其他只有 arm64 的游戏仍需逐个验证。实测过哪些游戏见[已实测的游戏](#已实测的游戏)。逐项说明见文档站的[和官方模拟器有什么不同](https://modavd.github.io/guide/changes)，逐个补丁见 `patches/`。

版本号写成 `0.<Y>.<Z>`，0 表示还在内测。中间那位只在模拟器重新编译时加，只换管理器、截图库这些组件时加最后一位。0.42.0 起模拟器构建号就写成那次重编的版本号（如 `0.42.0`）；0.41 及以前的构建号是 mas-N，中间那位就是 N。

这个仓库放的是模拟器补丁、arm64 执行桥（[bridge/](bridge/)）和随包脚本（[package/](package/)）。管理器和命令行在 [ModAVDManager](https://github.com/ModAVD/ModAVDManager)，宿主输入法在 [ModAVDHostIME](https://github.com/ModAVD/ModAVDHostIME)，截图库在 [ModAVDExtras](https://github.com/ModAVD/ModAVDExtras)。

## 已实测的游戏

下面是维护者在发版回归里实际跑过的游戏，都在同一台 Windows 11、AMD CPU、NVIDIA 独显的电脑上测。「最近一次」是最近一次实测用的 ModAVD 版本，括号里是游戏版本。没列出的游戏不代表不能跑，只是还没测过；欢迎按[游戏实测和兼容性报告](https://modavd.github.io/develop/testing)报给我们。

| 游戏 | 最近一次 | 测了什么和帧率 | 实例（内存 / 核） | 占用（中位 / 最高） | 要注意的 |
|---|---|---|---|---|---|
| 《明日方舟》日常 | 0.44.0 | MAA 跑日常约 12 分钟（开始唤醒、绿票商店、理智作战、基建、信用、领奖励），没有闪退；性能等级「中等画质」、抗锯齿关、游戏内帧率设 60；帧率中位数约 61（理智战斗约 54，基建等菜单约 61）；0.39.0 时从零下完 12.8 GB 资源 | 4 GB / 4 核 | qemu 1.0 / 1.8 核；私有提交 6.0 / 6.2 GB；宿主显卡 3D 1.5 %；客体可用内存最低 722 MB | 偶尔启动时资源初始化失败、整包重下（[#89](https://github.com/ModAVD/ModAVD/issues/89)） |
| 《明日方舟》集成战略 | 0.44.0 | MAA 跑集成战略（黑流树海）15 分钟，打完 3 场战斗，没有闪退；画质设置同上；帧率中位数约 61（战斗约 61） | 4 GB / 4 核 | qemu 1.4 / 2.6 核；私有提交 6.3 / 6.7 GB；宿主显卡 3D 4.0 %（战斗中 8.0 %）；客体可用内存最低 411 MB（战斗中） | — |
| 《重返未来：1999》 | 0.44.0 | M9A 跑日常约 8 分钟（收荒原、购物、刷材料、领奖励等），没有闪退；画质「中」（游戏推荐）、游戏内帧率设 60，帧率中位数约 57（收荒原约 56，刷材料约 57，醒梦、领奖励约 60） | 4 GB / 4 核 | qemu 1.1 / 2.0 核；私有提交 6.7 / 7.1 GB；宿主显卡 3D 3.3 %；客体可用内存最低 1234 MB | — |
| 《崩坏：星穹铁道》 | 0.44.0 | StarRailCopilot 跑日常和模拟宇宙 15 分钟，没有闪退；画质「高」、游戏内帧率设 60，日常中帧率中位数约 54（站着 60，进副本加载约 34，战斗中 48–54），模拟宇宙中约 54（站着 60，打局时 47–56） | 6 GB / 6 核 | 模拟宇宙：qemu 2.6 / 3.0 核；私有提交 10.1 / 10.8 GB；宿主显卡 3D 13.3 %；客体可用内存最低 1379 MB。日常：qemu 2.0 / 3.0 核；私有提交 8.0 / 10.6 GB；显卡 3D 12.9 %；客体可用内存最低 1513 MB | 冷启动约 3 分钟（[#42](https://github.com/ModAVD/ModAVD/issues/42)） |
| 《明日方舟：终末地》 | 0.44.0 | MaaEnd 跑日常 14 项（含协议空间战斗约 26 分钟），没有闪退；画质「中」、游戏内帧率设 60，帧率中位数约 43（大世界 41–50，协议空间战斗约 40） | 6 GB / 6 核 | qemu 3.5 / 4.3 核；私有提交 9.8 / 9.9 GB；宿主显卡 3D 6.6 %；客体可用内存最低 1035 MB | 冷启动到标题要 1 分钟以上（[#42](https://github.com/ModAVD/ModAVD/issues/42)） |
| 《阴阳师》官服 | 0.44.0 | 装 arm64 执行桥；MaaYYs 进庭院、打 3 场御魂，没有闪退；画质「精细」、游戏内帧率设 60，庭院约 60 fps、战斗约 59 fps | 4 GB / 4 核 | qemu 1.7 / 2.0 核；私有提交 6.5 / 6.7 GB；宿主显卡 3D 4.0 %（最高 7.7 %）；客体可用内存最低 — | 冷启动偶尔卡在「正在获取音频列表...」，关掉重开即可（[#36](https://github.com/ModAVD/ModAVD/issues/36)）；其他渠道包在执行桥的名单里，没逐个测 |
| 《如鸢》国服 | 0.37.0 | 装 arm64 执行桥；连续冷启动 20 次都正常，MaaYuan 日常能跑 | — | — | 配合 MaaYuan 跑时宿主内存会涨（[#156](https://github.com/ModAVD/ModAVD/issues/156)） |
| 《崩坏3》 | 0.41.0 | 只测了冷启动到「下载资源」确认框，没进游戏 | — | — | — |
| World of Airports | 0.41.0 | 装 arm64 执行桥和 Google Play 商店，开「报告 GLES 3.2」；带窗口进机场，30 fps（游戏锁 30）；0.39.0 时在机场玩了 13 分钟 | — | — | 设置步骤见 [0.39.0 的发布说明](https://github.com/ModAVD/ModAVD/releases/tag/v0.39.0)（[#131](https://github.com/ModAVD/ModAVD/issues/131)） |

上面几行是 0.44.0 的实测：实例都是 1280×720、60 Hz，游戏内帧率设 60；帧率是自动化工具跑任务时每 30 秒取一次的中位数，按任务分开写，没有这些数据的行（沿用旧版结果）占用栏写「—」。星穹铁道、终末地用 6 GB / 6 核的实例（单台跑），其余用 4 GB / 4 核的实例，两种配置不同，占用不能横着比。qemu 是模拟器进程，「qemu 核」是它平均用了几个 CPU 核；「私有提交」是它私有的已提交内存；显卡 3D 是宿主显卡的 3D 引擎占用；客体可用内存是安卓里 MemAvailable 的最低值。

## 适用环境

| 项目 | 要求 |
|---|---|
| 系统 | Windows 10 / 11，64 位 |
| CPU | x86_64（Intel / AMD），BIOS 里开着虚拟化（Intel VT-x / AMD SVM） |
| Windows 功能 | 「Windows 虚拟机监控程序平台」（WHPX） |
| 显卡 | 支持 Vulkan 的独立显卡或较新的集成显卡 |
| 内存 | 每台实例默认 6 GB（可选 3、4、5、6、8 GB），开机时电脑要再空出约 1.5 GB |
| 硬盘 | 放在 NTFS 盘。补全组件时要约 6.5 GB 可用；每台实例第一次开机要 10 GB 以上可用，之后随游戏数据增长，一个游戏通常几十 GB |
| 路径 | 只含英文、数字的路径，例如 `D:\ModAVD` |
| AUTO-MAS（可选） | 用 AUTO-MAS 管理实例时，请查看所用 ModAVD 版本的发布说明，确认兼容的 AUTO-MAS 版本 |

## 安装

1. 从[最新发布页](../../releases/latest)下载 Windows x64 整包 `ModAVD-<版本>-win-x64.zip`。
2. 右键「全部解压缩」（压缩包里没有外层文件夹，不要用「解压到当前文件夹」），把得到的文件夹放到一个只含英文、数字的路径，例如 `D:\ModAVD`。
3. 双击文件夹里的 `ModAVD.exe`（管理器），点上方提示里的「补全组件」，选好下载源、同意 Google 的许可协议后，它下载 adb 和 Android 14 系统镜像（约 1.5 GB）。也可以在这个文件夹里运行 `tools\modavd.exe components fetch`。
4. 用管理器 `ModAVD.exe` 或命令行 `tools\modavd.exe` 新建并启动实例。如果用 AUTO-MAS，在它的模拟器管理里添加 ModAVD，选择解压后的文件夹。

详细步骤、开启虚拟化和常见问题见文档站的[安装](https://modavd.github.io/guide/install)。

## 升级

0.39.1 起可以在管理器的「设置」里点「更新」：它下载、核对新版，正常关掉开着的实例后换包，换好自动重新打开管理器。更新源可以选 GitHub 或 Mirror 酱（要 CDK）。命令行是 `tools\modavd.exe update install`，要先关掉所有实例和管理器。

也可以手动换：关掉所有实例，稍等半分钟，把新包整个解压到旧的根目录、覆盖同名文件。

两种办法都不动 `avd\`，实例、游戏和登录状态都在里面。退回 0.36.0 以前的版本之前，要先卸掉每台实例上的 arm64 执行桥。逐项说明见文档站的[升级](https://modavd.github.io/guide/upgrade)。

## 许可证与源码

- **除 `package/`、`bridge/`、`prefetch/`、`assets/` 和 `patches/` 下的 `.patch` 补丁以外，本仓库的内容**（README 等文档、`docs/`、`scripts/`、发版和编译工具 `tools/`、`.github/` 等）：Apache License 2.0，见根目录的 [LICENSE](LICENSE)。Copyright 2026 qiyinxi。文件头另写了许可证的按文件头（`tools/gate/stage-payload.ps1` 是 AGPL-3.0-or-later）。`package/`、`bridge/` 和 `prefetch/` 按 AGPL-3.0-or-later（见下一条），补丁按各自所改文件的许可证（见「补丁」一条），`assets/` 下的图片和程序图标见[图标与美术](#图标与美术)。
- **ModAVD 自己的程序**：0.36.0 起都是 GNU Affero General Public License 第 3 版或更新版本（AGPL-3.0-or-later）。
  - 包里装执行桥的脚本 `tools\modavd-bridge.ps1`：本仓库的 [package/](package/)，许可证全文见 [package/LICENSE](package/LICENSE)。补全组件、收集问题信息、复制配置信息在管理器和命令行里（见下面 ModAVDManager 一条）；0.38.1 及更早的包里做这三件事的 `.bat` 和脚本也是从 `package/` 发出的。0.35.0 及更早的包里的脚本按 Apache License 2.0 发布。
  - arm64 执行桥（`sdk\emulator\resources\modavd\`，0.36.0 起）：本仓库的 [bridge/](bridge/)，许可证全文见 [bridge/LICENSE](bridge/LICENSE)；也在同一个 Release 的源码包里（见下面「源码」一条）。
  - 启动预读的客体程序 `sdk\emulator\resources\modavd\modavd-prefetch`：本仓库的 [prefetch/](prefetch/)，许可证全文见 [prefetch/LICENSE](prefetch/LICENSE)；也在同一个 Release 的源码包里。
  - 管理器 `ModAVD.exe` 和命令行 `tools\modavd.exe`（0.36.0 起）：在 [ModAVD/ModAVDManager](https://github.com/ModAVD/ModAVDManager) 仓库。
  - 宿主输入法 `components\modavd-ime.apk`（0.36.0 起）：在 [ModAVD/ModAVDHostIME](https://github.com/ModAVD/ModAVDHostIME) 仓库。
- **截图库** `extras\modavd_extras.dll`（0.39.0 起）和 MuMu 兼容外壳 `mumu-shim\`（0.40.1 起）：ModAVD 自己写的，但不是 AGPL，按 GNU Lesser General Public License 第 3 版或更新版本（LGPL-3.0-or-later）发布。源码在 [ModAVD/ModAVDExtras](https://github.com/ModAVD/ModAVDExtras) 仓库，也在同一个 Release 的源码包里。
- **补丁**：每个补丁按它所改文件的许可证发布，与上游文件头一致：
  - QEMU 仓库（`platform/external/qemu`）里，改 QEMU 本体文件的、改带 GPL-2.0 文件头的文件的，按 GPL-2.0；改带 Apache-2.0 文件头的文件的（`android/`、`android-qemu2-glue/` 下的一部分），按 Apache License 2.0。逐个补丁的许可证见 [patches/BASE.md](patches/BASE.md)。
  - gfxstream 和 Crashpad 的补丁按 Apache License 2.0 发布，与它们本身相同。
- **Release 里的程序**：含有 QEMU（GPL-2.0）、FFmpeg（GPL-2.0 或更新版本，静态链接）、Qt 6.5.3（LGPL-3.0）、GLib 和 libusb（LGPL-2.1）等第三方组件。`qemu-system` 等程序整体按 GPL-2.0 发布。每个组件的许可证见包里的 `LICENSES\NOTICE.txt`，摘要见 [THIRD_PARTY.md](THIRD_PARTY.md)。
- **源码**：同一个 Release 的源码包（`ModAVD-<版本>-sources.zip`）里有完整的对应源码：编进程序的 24 个仓库在编译时的确切版本（每个仓库一个 `.tar.xz`，QEMU 仓库里含构建脚本）、FFmpeg / libvpx / libxml2 / pixman 的源码包、SeaBIOS 和 iPXE 源码、Qt 6.5.3 源码、`netsimd.exe` 静态链接的 GLib 2.82.2 及其构建模块和 netsim 源码、两份仓库清单（本仓库的 [manifests/](manifests/) 里也有）；0.36.0 起还有 `modavd-src.tar.xz`（0.36.0 时叫 `modavd-src-<提交>.tar.xz`），是 ModAVD 自己的程序（管理器和命令行、arm64 执行桥、宿主输入法，0.39.0 起还有截图库，以及启动预读的客体程序）的源码，按 AGPL-3.0-or-later 发布（截图库是 LGPL-3.0-or-later），`LICENSE` 和 `NOTICE` 在归档里；以及逐个说明这些文件的 `SOURCES.txt`。补丁在本仓库的 [patches/](patches/)，自己编译见文档站的[从源码构建](https://modavd.github.io/develop/build)。打好补丁的源码也放在 [ModAVDQemu](https://github.com/ModAVD/ModAVDQemu)、[ModAVDGfxstream](https://github.com/ModAVD/ModAVDGfxstream)、[ModAVDCrashpad](https://github.com/ModAVD/ModAVDCrashpad) 三个仓库：AOSP 的历史加上 ModAVD 的补丁，每一版一个 `release/0.<N>` 分支和 `v0.<N>.<P>` tag（0.36.0 是 `release/0.36`、`v0.36.0`），源码树和用 `patches/` 回放出来的相同。
- **Google 的组件**：adb 和系统镜像不在 Release 里，由管理器的「补全组件」或 `tools\modavd.exe components fetch` 从官方渠道下载，受《Android 软件开发套件许可协议》约束，下载前要你同意。

## 反馈

在本仓库的 [Issues](../../issues) 里提，管理器、宿主输入法、文档站的问题也在这里提。出问题后先别关模拟器，在管理器的「设置」→「组件与问题反馈」里点「收集问题信息」（或运行 `tools\modavd.exe collect-info`），它会在桌面生成一个问题包 zip。

Issues 是公开的，谁都能下载附件。问题包里有日志、截图，模拟器崩溃过的话还有崩溃转储（`crash` 文件夹，含本机路径和 Windows 用户名）：

- 公开 Issue 里只贴不含 `crash` 文件夹的部分；
- 带崩溃转储的完整问题包请发邮件到 qiyinxi@foxmail.com，邮件里写上 Issue 编号。

上传前请先看文档站的[反馈问题](https://modavd.github.io/guide/feedback)。想帮忙测试、改文档或提补丁，见 [CONTRIBUTING.md](CONTRIBUTING.md) 和文档站的[参与开发](https://modavd.github.io/develop/)。

## 交流

- QQ 群：[1121101737](https://qm.qq.com/q/LhFTP5ii4w)，用法交流、新版本消息和测试版招募。
- [Discord](https://discord.gg/jauZQgGBH2)：同上，中英文都可以。
- [GitHub Discussions](https://github.com/ModAVD/ModAVD/discussions)：使用问题、想法和经验分享。

确认是 bug 的，请照上面「反馈」一节在 Issues 里提，群里的消息不会被跟踪。

如果 ModAVD 对你有用，欢迎点个 Star。

<a href="https://www.star-history.com/#ModAVD/ModAVD&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=ModAVD/ModAVD&type=Date&theme=dark" />
    <img alt="Star History" src="https://api.star-history.com/svg?repos=ModAVD/ModAVD&type=Date" width="600" />
  </picture>
</a>

## 隐私

- 当前发布包中的模拟器程序不主动向 Google 上传使用统计和崩溃报告，不向 Google 检查更新，也不从 Google 下载特性开关。例外：带窗口运行时，如果打开扩展控制里的「位置」页，地图会访问 Google 地图服务。
- 安卓系统和里面的应用（游戏、Google Play 服务等）照常联网，这是它们自己的流量。
- 当前版本的崩溃转储留在本机，模拟器不会把它上传给 Google。
- 「补全组件」只在你点了它（或运行 `components fetch`）以后访问下载镜像；「收集问题信息」只在本机打包，不上传。
- 管理器和命令行的显式更新检查或下载属于用户触发的组件行为，不等同于模拟器自身的联网行为。

详见文档站的[隐私](https://modavd.github.io/guide/privacy)。

## 赞赏

ModAVD 免费、开源，赞赏不换任何额外功能，也不换优先支持。如果它帮到了你，也想表示一点心意，可以在爱发电（支持微信和支付宝）赞赏，用来抵开发的开销：<https://ifdian.net/a/qiyinxi>

<img src="assets/afdian-qiyinxi.png" alt="https://ifdian.net/a/qiyinxi 的二维码" width="200">

## 免责声明

- Android 是 Google LLC 的商标。
- 软件按「现状」提供，不提供任何担保，详见各许可证。
- 用模拟器和脚本运行游戏是否符合游戏的用户协议，请自行判断。

## 图标与美术

- `assets/` 下的图片（横幅、头像、社交预览图），以及编进程序里的图标（`emulator.exe`、`emulator-check.exe`、`qemu-system-x86_64*.exe` 的程序图标和窗口图标），是 ModAVD 自己的图标和美术，**不在本仓库的 Apache-2.0 许可范围内**，也不随本项目的任何其他许可证授权。
- 如有版权问题，请通过 [Issues](https://github.com/ModAVD/ModAVD/issues) 或邮件 qiyinxi@foxmail.com 联系，我们会立即处理。
