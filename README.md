# ModAVD

**简体中文** | [English](README.en.md)
<!-- README.md 和 README.en.md 逐节对应：改了其中一份，请在同一个 PR 里把另一份也改了。 -->

![ModAVD](assets/banner.png)

[![最新版本](https://img.shields.io/github/v/release/ModAVD/ModAVD?label=%E6%9C%80%E6%96%B0%E7%89%88%E6%9C%AC)](https://github.com/ModAVD/ModAVD/releases/latest) [![下载量](https://img.shields.io/github/downloads/ModAVD/ModAVD/total?label=%E4%B8%8B%E8%BD%BD%E9%87%8F)](https://github.com/ModAVD/ModAVD/releases) [![Stars](https://img.shields.io/github/stars/ModAVD/ModAVD?style=flat)](https://github.com/ModAVD/ModAVD/stargazers)
[![QQ 用户群](https://img.shields.io/badge/QQ%E7%94%A8%E6%88%B7%E7%BE%A4-1075218579-12B7F5?logo=qq&logoColor=white)](https://modavd.github.io/guide/feedback#qq) [![Discord](https://img.shields.io/badge/Discord-%E5%8A%A0%E5%85%A5-5865F2?logo=discord&logoColor=white)](https://discord.gg/jauZQgGBH2) [![Discussions](https://img.shields.io/github/discussions/ModAVD/ModAVD?label=Discussions)](https://github.com/ModAVD/ModAVD/discussions)

ModAVD 是开源的安卓模拟器，在 Windows 上运行 Android 17 应用和游戏，基于 Google 开源的 Android Emulator。macOS 和 Linux [正在支持中，欢迎参与开发](https://github.com/ModAVD/ModAVD/issues/27)。

~~bug滞销，帮帮我们~~

[下载](https://github.com/ModAVD/ModAVD/releases/latest) | [文档站](https://modavd.github.io/) | [参与开发](CONTRIBUTING.md) | [交流](#反馈隐私和交流) | [B 站官号](https://space.bilibili.com/3747596036213428)

[![15 秒介绍动图：主持人举着一块屏幕；明日方舟按空格暂停；不开窗口，游戏在后台接着跑](assets/readme/intro.webp)](https://modavd.github.io/)

## 能做什么

- 新建 Android 17 实例，自带 Google Play 商店。可以多开、复制，也可以从 MuMu 和雷电导入游戏。
- 运行只有 ARM64 版本的应用，由随包的 Digitalis 转译。
- 开窗口使用，或者不开窗口在后台跑脚本。
- 接入 MAA、AUTO-MAS 等自动化工具，也可以用命令行和 MCP 控制。

![管理器主页：两台实例的卡片，一台已关机、一台在运行](assets/readme/manager-home.png)

## 怎么组成的

```mermaid
flowchart LR
  tools["自动化工具<br/>MAA、AUTO-MAS、脚本"] -->|开关实例| manager["管理器和命令行"]
  tools -->|截图、点击| extras["截图库"]
  manager -->|启动| window["窗口程序 fishtank"]
  manager -->|启动| engine["模拟器引擎<br/>goldfish、QEMU、gfxstream、libslirp"]
  window -->|画面、输入| engine
  extras -->|共享内存、控制台| engine
  engine -->|运行| guest["Android 17 实例<br/>Digitalis、KernelSU、宿主输入法、应用列表桌面"]
```

组件在各自的仓库里开发和发版，本仓库把它们和引擎组装成整包。细节见[整体架构](https://modavd.github.io/develop/architecture)。

## 从哪里开始

| 你想 | 看这里 |
|---|---|
| 安装和使用 | [安装](https://modavd.github.io/guide/install)、[升级](https://modavd.github.io/guide/upgrade)、<a id="已实测的游戏"></a>[已实测的游戏](https://modavd.github.io/develop/testing#tested-games)、[和官方模拟器有什么不同](https://modavd.github.io/guide/changes) |
| 接自动化工具、写脚本 | [接入自动化工具](https://modavd.github.io/guide/automation)、[命令行](https://modavd.github.io/reference/cli)、[MCP](https://modavd.github.io/reference/mcp) |
| 改代码、改文档、帮忙测试 | [CONTRIBUTING.md](CONTRIBUTING.md)、[参与开发](https://modavd.github.io/develop/)、[从源码构建](https://modavd.github.io/develop/build) |
| 报问题、提建议 | 本仓库的 [Issues](https://github.com/ModAVD/ModAVD/issues)，所有组件都在这里提。先看[反馈问题](https://modavd.github.io/guide/feedback) |
| <a id="classic-instances"></a>继续用安卓 14 实例 | [归档：安卓 14 老实例](https://modavd.github.io/archive/) |

## 仓库一览

| 分类 | 仓库 | 内容 | 状态 |
|---|---|---|---|
| 主仓 | ModAVD（这里） | 引擎和窗口的补丁、整包组装和发版、macOS 打包工具、所有组件的 issue | 维护中 |
| 文档 | [modavd.github.io](https://github.com/ModAVD/modavd.github.io) | 文档站 | 维护中 |
| 随包组件 | [ModAVDManager](https://github.com/ModAVD/ModAVDManager) | 管理器 `ModAVD.exe`、命令行 `modavd.exe` 和 MCP 服务 | 维护中 |
| | [ModAVDDigitalis](https://github.com/ModAVD/ModAVDDigitalis) | ARM64 转译层 | 维护中 |
| | [ModAVDExtras](https://github.com/ModAVD/ModAVDExtras) | 给自动化工具用的截图库，附 MuMu 兼容外壳 | 维护中 |
| | [ModAVDHostIME](https://github.com/ModAVD/ModAVDHostIME) | 宿主输入法：电脑上打的字直接送进安卓 | 维护中 |
| | [ModAVDLauncher](https://github.com/ModAVD/ModAVDLauncher) | 应用列表桌面 | 维护中 |
| | [ModAVDKernelSU](https://github.com/ModAVD/ModAVDKernelSU) | 按系统镜像的内核编的 KernelSU 模块 | 维护中 |
| 可选组件 | [ModAVDRemote](https://github.com/ModAVD/ModAVDRemote) | 手机和电脑不在同一网络时查看画面 | 维护中，只有源码，自己构建 |
| 引擎源码（带补丁） | [ModAVDGoldfish](https://github.com/ModAVD/ModAVDGoldfish) | 启动器和安卓设备层 | 看编号最大的 [`release/0.<N>`](https://github.com/ModAVD/ModAVDGoldfish/branches/all?query=release%2F) 分支 |
| | [ModAVDQemu](https://github.com/ModAVD/ModAVDQemu) | 虚拟机 QEMU 11；窗口程序 fishtank | QEMU 看编号最大的 [`next/release/0.<N>`](https://github.com/ModAVD/ModAVDQemu/branches/all?query=next%2Frelease%2F) 分支，窗口程序看 [`manifests/window.xml`](manifests/window.xml) 里锁定的提交 |
| | [ModAVDGfxstream](https://github.com/ModAVD/ModAVDGfxstream)、[ModAVDLibslirp](https://github.com/ModAVD/ModAVDLibslirp) | 图形；用户态网络 | 看编号最大的 `next/release/0.<N>` 分支（[图形](https://github.com/ModAVD/ModAVDGfxstream/branches/all?query=next%2Frelease%2F)、[网络](https://github.com/ModAVD/ModAVDLibslirp/branches/all?query=next%2Frelease%2F)） |
| | [ModAVDCrashpad](https://github.com/ModAVD/ModAVDCrashpad) | 崩溃处理，编窗口程序时用 | 不再更新 |
| 第三方镜像和源码 | [ModAVDInstallerX](https://github.com/ModAVD/ModAVDInstallerX)、[ModAVDFFmpeg](https://github.com/ModAVD/ModAVDFFmpeg)、[ModAVDx264](https://github.com/ModAVD/ModAVDx264)、[ModAVD7Zip](https://github.com/ModAVD/ModAVD7Zip)、[ModAVDQt](https://github.com/ModAVD/ModAVDQt) | 随包安装器 InstallerX-Revived 的原样镜像；整包所用第三方库的对应源码 | 只存放，不改动 |
| 社区界面 | [ModAVD-FlutterUI](https://github.com/ModAVD/ModAVD-FlutterUI)、[ModAVD-NuxtUI](https://github.com/ModAVD/ModAVD-NuxtUI)、[ModAVD-MilkFrogUI](https://github.com/ModAVD/ModAVD-MilkFrogUI)、[ModAVD-Mac-UI](https://github.com/ModAVD/ModAVD-Mac-UI) | 管理器的其他界面。前两个的测试版，0.59.0 及以前就在整包里，之后的版本在 `-win-x64-full.zip` 包里。Mac-UI 用于 Apple Silicon | 社区维护，非官方 |
| 已停止 | [ModAVDBridge](https://github.com/ModAVD/ModAVDBridge) | 旧的 ARM64 执行桥和启动预读 | 已归档 |

## 平台

| 平台 | 状态 |
|---|---|
| Windows 10 / 11 x64 | [正式发布](https://github.com/ModAVD/ModAVD/releases/latest) |
| macOS（Apple Silicon） | 正在支持中，欢迎参与开发。还没有整包，见[打包说明](ports/macos/README.md)、[#27](https://github.com/ModAVD/ModAVD/issues/27) |
| Linux x64 | 实验性。0.61.0 起有整包，在 [Releases](https://github.com/ModAVD/ModAVD/releases) 下载；引擎和系统镜像要自己准备，步骤见包里的 `README.md`。欢迎参与开发，见 [#27](https://github.com/ModAVD/ModAVD/issues/27) |

## 许可证与源码

- 本仓库的文档和工具用 [Apache-2.0](LICENSE)，`package/` 用 [AGPL-3.0-or-later](package/LICENSE)，补丁跟随所改文件的许可证（见 [patches/BASE.md](patches/BASE.md)）。文件头另写了许可证的按文件头。
- `assets/` 里的图片和程序图标不在这些许可证的授权范围内，见 [assets/README.md](assets/README.md)。Android 是 Google LLC 的商标。
- 每个 Release 都附源码包，打好补丁的引擎源码在上表的仓库里，每版一个 tag。第三方组件见 [THIRD_PARTY.md](THIRD_PARTY.md)，完整说明见文档站的[许可证与源码](https://modavd.github.io/guide/license)。

## 反馈、隐私和交流

- 问题包里的 `crash` 文件夹含本机路径和 Windows 用户名，不要贴到公开的 issue。带崩溃转储的完整问题包请发邮件到 qiyinxi@foxmail.com。
- 模拟器不向 Google 上传使用统计和崩溃报告。管理器默认发送匿名使用统计，可以在「设置 → 通用」里关掉。详见[隐私](https://modavd.github.io/guide/privacy)。
- 交流：QQ 用户群 1075218579、开发群 333980661、[Discord](https://discord.gg/jauZQgGBH2)、[Discussions](https://github.com/ModAVD/ModAVD/discussions)。赞赏：[爱发电](https://ifdian.net/a/qiyinxi)。

## 致谢

ModAVD 是在这些开源项目的基础上做出来的，感谢它们的作者：

- 引擎和窗口：Google 的 [Android Emulator](https://android.googlesource.com/platform/external/qemu) 和 [gfxstream](https://github.com/google/gfxstream)，以及 [QEMU](https://www.qemu.org/)、[libslirp](https://gitlab.freedesktop.org/slirp/libslirp)。
- 随包组件：[Digitalis](https://github.com/DigitalisX64)（ARM64 转译）、[KernelSU](https://github.com/tiann/KernelSU)、[InstallerX-Revived](https://github.com/wxxsfxyzm/InstallerX-Revived)、[android-app-list](https://github.com/alexeygrigorev/android-app-list)（应用列表桌面由它改来）。

用到的其他项目见 [THIRD_PARTY.md](THIRD_PARTY.md)。

也感谢每一位参与的人：

- 提交代码和文档的各位，名单见 GitHub 的贡献者页面：[主仓库](https://github.com/ModAVD/ModAVD/graphs/contributors)、[管理器](https://github.com/ModAVD/ModAVDManager/graphs/contributors)、[Digitalis](https://github.com/ModAVD/ModAVDDigitalis/graphs/contributors)、[文档站](https://github.com/ModAVD/modavd.github.io/graphs/contributors)。
- 社区界面的作者：[wess09](https://github.com/wess09) 和 [3265204](https://github.com/3265204)（FlutterUI）、[ClozyA](https://github.com/ClozyA)（NuxtUI）、[TrivialHe](https://github.com/TrivialHe)（Mac-UI）。
- 审查 PR 的 [jinghero](https://github.com/jinghero)。
- 报问题、发问题包、帮忙测试和赞赏的各位。
