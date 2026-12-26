{{MACHINE}}
ModAVD 模拟器 {{VERSION}}

安装、升级和反馈见[文档站](https://modavd.github.io/)。{{PRODUCT_CHANGES}}{{COMPONENT_UPDATES}}

<!-- modavd:github-only -->

ModAVD Emulator {{VERSION}}

Installation, updates and feedback: see the [documentation](https://modavd.github.io/en/).{{CHANGES_EN}}{{COMPONENT_UPDATES_EN}}

## 下载

| 文件 | 大小 | SHA-256 |
| --- | --- | --- |
{{PACKAGE_ROWS}}

不用社区界面就下标准包 `ModAVD-{{VERSION}}-win-x64.zip`。`ModAVD-{{VERSION}}-win-x64-full.zip` 是标准包加上社区维护的管理器界面，只在 GitHub 提供。管理器里的更新和 Mirror 酱用的都是标准包：从 0.56.0 及以后的版本更新，已有的社区界面原样留着；从更早的版本更新会被移除。要更新或找回它们，关掉管理器，从同一版本的 full 包里把两个 `ModAVD-…UI(beta).exe` 和 `ui` 文件夹复制到安装目录，不要用整个包覆盖。

标准包包含新引擎和窗口程序（`sdk/emulator/`）、管理器和命令行、Digitalis 转译层、KernelSU、宿主输入法、应用列表桌面、应用安装器、截图库和第三方许可证。
两个包里都没有外层文件夹：请用右键「全部解压缩」或 7-Zip「解压到 <包名>\」，会自动建一个同名文件夹。
包的根目录有 `modavd-manifest.json`，列出标准包里每个文件的大小和 SHA-256。full 包里的清单和标准包相同，多出的文件见 `LICENSES/ModAVD-community-NOTICE.txt`。
adb 与 Android 系统镜像由管理器的「下载组件」或 `tools\modavd.exe components fetch` 在用户同意许可后下载。
{{PLATFORM_NOTES}}
## 源码

源码包只打包不压缩，内含 {{SOURCE_COUNT}} 个源码文件、清单和来源说明，合计 {{SOURCE_BYTES}} 字节。
每个源码文件的 SHA-256 见包内的 `SHA256SUMS.txt`，来源说明见 `SOURCES.txt`。
新引擎打好补丁的源码在 [ModAVDGoldfish](https://github.com/ModAVD/ModAVDGoldfish)、[ModAVDQemu](https://github.com/ModAVD/ModAVDQemu)、[ModAVDGfxstream](https://github.com/ModAVD/ModAVDGfxstream) 和 [ModAVDLibslirp](https://github.com/ModAVD/ModAVDLibslirp)，这一版的分支和标签见 `SOURCES.txt`；窗口程序的源码仓库和提交见 `window-source-lock.json`。补丁及许可证见 [`patches/BASE.md`](https://github.com/ModAVD/ModAVD/blob/v{{VERSION}}/patches/BASE.md)。

## 校验与许可证

`SHA256SUMS.txt` 记录上述全部附件的 SHA-256。请核对后再安装。
ModAVD 自己的程序和随包脚本按 AGPL-3.0-or-later 发布，源码在 [ModAVDManager](https://github.com/ModAVD/ModAVDManager)（管理器、命令行）、[ModAVDHostIME](https://github.com/ModAVD/ModAVDHostIME)（宿主输入法）、[ModAVDBridge](https://github.com/ModAVD/ModAVDBridge)（启动预读和执行桥）和本仓库的 [package/](https://github.com/ModAVD/ModAVD/tree/main/package)（随包脚本）；截图库按 LGPL-3.0-or-later 发布，源码在 [ModAVDExtras](https://github.com/ModAVD/ModAVDExtras)。这些程序这一版的源码也在源码包的 `modavd-src.tar.xz` 里。
模拟器、补丁和其他第三方组件按各自的许可证发布，文档按 Apache-2.0，见包内 `LICENSES/`。
程序图标是 ModAVD 自己的图标，不在上述许可证范围内。

[已有 Mirror酱 CDK？前往 Mirror酱 高速下载](https://mirrorchyan.com/zh/projects?rid=ModAVD&source=modavdgh-release)
