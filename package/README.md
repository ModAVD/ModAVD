# 随包脚本和许可证

**简体中文** | [English](README.en.md)

<!-- README.md 和 README.en.md 逐节对应：改了其中一份，请在同一个 PR 里把另一份也改了。 -->

Release 主包里自带的脚本和许可证文本。包里的 `modavd-bridge.ps1` 就是这个目录里的文件，逐字节相同。

| 文件 | 做什么 |
| --- | --- |
| `modavd-bridge.ps1` | 给安卓 14 老实例装上、卸掉或核对 arm64 执行桥，在包的 `tools\` 里。用法见文件开头的说明。执行桥已停止开发，源码在 [ModAVDBridge](https://github.com/ModAVD/ModAVDBridge)，说明见文档站[归档](https://modavd.github.io/archive/bridge) |
| `LICENSES/` | 第三方许可证全文，以及 `NOTICE.txt`、`NOTICE.csv` 的底稿。组包时 [`release_tools.py`](../tools/pubrel/release_tools.py) 换上版本号、补上各组件的条目，再放进包的 `LICENSES\`。社区界面的说明不进 `NOTICE`，单独放在 full 包的 `LICENSES\ModAVD-community-NOTICE.txt`。它按原文查找要替换的段落，改 `NOTICE.txt` 前先看 `extend_texts` 和 `ICON_NOTICE_EDITS`。摘要见 [THIRD_PARTY.md](../THIRD_PARTY.md) |
| `LICENSE` | AGPL-3.0 全文，本目录脚本的许可证 |
| `tests/` | `modavd-bridge.ps1` 的离线测试，不随包发出：`pwsh -NoProfile -File package/tests/test-bridge-sync.ps1` |

补全组件、收集问题信息、复制配置信息在管理器 `ModAVD.exe` 和命令行 `tools\modavd.exe` 里，源码在 [ModAVDManager](https://github.com/ModAVD/ModAVDManager)，要改就到那边提：

| 要做的事 | 管理器里 | 命令行 |
| --- | --- | --- |
| 补全组件：先选下载源、显示 Google《Android 软件开发套件许可协议》，同意后下载 adb 和系统镜像，校验后装进 `sdk\`；能断点续传 | 缺组件时，顶栏「组件」页里的「下载组件」 | `tools\modavd.exe components fetch` |
| 收集问题信息：在桌面生成问题包。哪些能公开贴见文档站的[反馈问题](https://modavd.github.io/guide/feedback) | 顶栏「问题反馈」→「导出日志」 | `tools\modavd.exe collect-info` |
| 复制配置信息：把电脑配置和各实例装的游戏包整理成一段文字，复制到剪贴板，在 [Issues](https://github.com/ModAVD/ModAVD/issues) 新开 issue 时贴到「配置信息」一栏 | 顶栏「问题反馈」→「复制配置信息」 | `tools\modavd.exe report-config` |

## 写法上的规矩

- `.ps1` 要在 Windows 自带的 PowerShell 5.1 上也能跑，存成 UTF-8 带 BOM。`.gitattributes` 让这个目录原样保存，不做换行转换，提 PR 时也请保持文件原来的换行和 BOM。
- 不硬编码本机路径；adb 只走 ModAVD 根目录 `mas-avd.json` 里的私有端口，不碰 5037。
- 重启、关机前先 `adb shell sync`，再结束模拟器。

## 改这些文件

直接提 PR。合进来以后随下一版 Release 发出，发版说明里会写。脚本的许可证是 GNU Affero General Public License 第 3 版或更新版本（AGPL-3.0-or-later），全文见本目录的 [LICENSE](LICENSE)。
