# 参与 ModAVD

**简体中文** | [English](CONTRIBUTING.en.md)

<!-- CONTRIBUTING.md 和 CONTRIBUTING.en.md 逐节对应：改了其中一份，请在同一个 PR 里把另一份也改了。 -->

完整的规则在文档站：**[参与开发](https://modavd.github.io/develop/)**。这里写的是在本仓库提 issue 和 PR 要知道的事。

- 各部分要什么环境和硬件、怎么验证：[分区一览和通用要求](https://modavd.github.io/develop/overview)。
- 让一个游戏跑起来：[适配新游戏](https://modavd.github.io/develop/adapt-game)。
- 改管理器、转译层、输入法等组件：到对应的仓库提 PR，见 README 的[仓库一览](README.md#仓库一览)。

issue、PR、评论和提交说明用中文或英文都可以。

## 先说一声

- ModAVD 只有一个维护者，回复可能要几天。大一点的改动请先开 issue 商量，没商量过的大 PR 可能不合。
- 动手前在 issue 里说一声；issue 已经指派给谁，就是有人在做。
- 最需要的是在你的电脑上试，尤其是 Intel CPU、AMD 或 Intel 显卡、Windows 10、16 GB 内存的电脑。装好跑一轮日常，用「[游戏和应用兼容性](https://github.com/ModAVD/ModAVD/issues/new?template=02-compat.yml)」模板新开 issue，把「复制配置信息」的输出（管理器「问题反馈」，或 `tools\modavd.exe report-config`）贴到「配置信息」一栏。见[游戏实测和兼容性报告](https://modavd.github.io/develop/testing)。

## 报问题

- 所有组件的问题都在本仓库的 [Issues](https://github.com/ModAVD/ModAVD/issues) 提，开 issue 时选上是哪个组件。
- 附「导出日志」生成的问题包（管理器「问题反馈」，或 `tools\modavd.exe collect-info`）。哪些能公开贴、崩溃转储怎么私下发，见[反馈问题](https://modavd.github.io/guide/feedback)。
- AUTO-MAS 的界面、任务、调度问题，请到 [AUTO-MAS](https://github.com/AUTO-MAS-Project/AUTO-MAS/issues) 提。
- 安全问题不要公开发，请发邮件到 qiyinxi@foxmail.com。

## 这个仓库里改什么

以新引擎的游戏窗口为例，先看要改的是哪个程序。

- Windows 和 Linux 的窗口程序 Fishtank 从模拟器源码编译，改动按 [incoming/README.md](incoming/README.md) 提交补丁。
- 改 macOS 的 [NextDisplay 原生窗口原型](ports/macos/next-display/README.md)，直接在本仓库的 `ports/macos/next-display/` 下改源码。改动涉及窗口和管理器之间的通信时，同时核对[窗口协议和回放样例](tests/contracts/window/v1/README.md)。
- 改管理器如何启动和连接窗口，见 [ModAVDManager 的窗口代码](https://github.com/ModAVD/ModAVDManager/tree/main/internal/emu/window)，到该仓库提 PR。

| 目录 | 内容 | 来源 | 怎么改 |
|---|---|---|---|
| 根目录的 `*.md` | 项目总览、参与和发版说明、第三方组件 | 手写 | 直接提 PR |
| `docs/` | `docs/macos/` 是 macOS 的设计、规划、验收和发行文档；几个平台共用的设计文档放 `docs/architecture/`。使用和开发文档在[文档站的仓库](https://github.com/ModAVD/modavd.github.io) | 手写 | 直接提 PR |
| `incoming/` | PR 合并了、还没收录的补丁：`engine/` 是引擎，`window/` 是窗口程序 | `git format-patch` 导出 | 先开 issue，再提 PR，见 [incoming/README.md](incoming/README.md) |
| `patches/` | 已收录的补丁：`engine/` 是引擎，`window/` 是窗口程序，其余是经典引擎，见 [patches/README.md](patches/README.md) | 维护者收录，同时更新 `series.json` 和 `BASE.md` | 新补丁放 `incoming/`；经典引擎固定在 0.53.0，不再改 |
| `package/` | 随包脚本和许可证 | 手写 | 直接提 PR，写法见 [package/README.md](package/README.md) |
| `changelog.d/` | 给用户看的更新说明 | 手写 | 和改动放在同一个 PR，见 [changelog.d/README.md](changelog.d/README.md) |
| `manifests/` | 源码清单 | 发版工具导出，只有 `window.xml` 手写 | 先开 issue；`window.xml` 见 [tools/build/README.md](tools/build/README.md) |
| `release/` | 各版本的公告、校验和和组件记录 | 发版工具写 | 不手改。这里没有的版本，记录在对应 Release 的附件里 |
| `tools/` | 编译和发版工具 | 手写 | 先开 issue，见 [tools/README.md](tools/README.md) |
| `scripts/` | CI 检查和隐私扫描，发版工具也用 | 手写 | 先开 issue |
| `ports/` | 各平台的打包工具。`ports/macos/` 是 macOS 的，还有 NextDisplay 原生窗口原型；Linux 的放 `ports/linux/` | 手写 | macOS 的先读 [ports/macos/README.md](ports/macos/README.md) |
| `tests/` | `tests/pubrel/` 放发布工具的 Python 测试，`tests/macos/` 放 macOS 测试，`tests/contracts/` 放窗口协议样例。Linux 测试放在 `tests/linux/`，其他测试放在被测工具旁边 | 手写 | 和被测的改动放在同一个 PR |
| `assets/` | 图标、横幅和截图 | 手写 | 先开 issue，见 [assets/README.md](assets/README.md) |
| `bridge/` | 指向 ModAVDBridge 的跳转页 | 手写 | 执行桥已停止开发，不收改动 |

- **中英两版**：`README`、`CONTRIBUTING`、`AGENTS`、`RELEASING` 都有中文（`X.md`）和英文（`X.en.md`），逐节对应，中文是主语言。改了一份，就在同一个 PR 里把另一份也改了。只会写一种语言的，在 PR 里说一声，由维护者补上。
- **引擎和窗口的补丁**：先开 issue，再按[模拟器本体](https://modavd.github.io/develop/emulator)导出 `.patch`，附在 issue 里，或开一个只在 `incoming/` 里加补丁的 PR：引擎的放 `incoming/engine/<主题>/`，窗口程序的放 `incoming/window/<主题>/`，两样都改的各放各的。只收新引擎和窗口程序的补丁。不要求你会编译或跑回归。
  - 补丁直接就是要收的样子。测试脚本不放进补丁，写在 PR 说明里或放主题目录的 `tests/` 里。
  - 只对某个平台有效的补丁，标题用平台前缀（Windows 的 `whpx:`、`file-win32:`，macOS 的 `hvf:`、`macos:`），主题名也带上平台。
  - 审过就合并，署名保留。Windows 的补丁随下一版发出；Linux、macOS 的留在 `incoming/`，等对应平台出包时收录。
- **提交前自己跑**：至少跑 `python scripts/checks.py metadata` 和 `python scripts/privacy.py .`。改了 `tools/pubrel/`、`tests/pubrel/` 或 `scripts/`，再跑 `python -I tests/pubrel/test_release.py --work <全新临时目录>`。`metadata` 不试着套用 `incoming/` 的补丁，提交前自己在对应的源码分支上套一遍。CI 的检查在 [.github/workflows/](.github/workflows/)：`check.yml` 每个 PR 都跑，macOS 打包和 Windows 组包按改动的路径触发。
- **本机路径**不写进仓库，用参数或本机配置，见 [tools/README.md](tools/README.md)。
- **`scripts/privacy.py`** 在 ModAVD、ModAVDManager、ModAVDHostIME、ModAVDExtras、modavd.github.io 里是逐字节相同的一份，各仓库的 CI 会和这里的 `main` 比。先改这里，再原样复制过去。
- **workflow**：第三方 action 钉到 40 位提交 SHA，不用自托管 runner，不用 `pull_request_target`。例外是 `auto_labels.yml`：它要给 fork 来的 PR 加标签，不检出、不运行 PR 里的代码。`mirrorchyan_*.yml` 由 Mirror 酱官方维护，照原样保留。
- **一次改动涉及几个仓库**：每个仓库各开一个 PR，正文里互相链接，写明合并顺序、能否搭配旧版以及是否需要同时发布。

## PR 怎么审、怎么合

完整的写在文档站：[PR 怎么审、怎么合](https://modavd.github.io/develop/#review-and-merge)。要点：

- 从自己的 fork 开 PR。新注册的 GitHub 账号第一次提 PR 时，CI 要维护者批准后才会跑。
- 用[PR 模板](.github/pull_request_template.md)写清改了什么、为什么。小修复一两句话就够了。涉及旧版本、已有数据或默认设置时，在「需要注意的地方」说明影响和恢复办法。没有特别要说明的可删掉这一节。
- 先写结果和没测的部分，命令和脱敏证据可以折叠。只改文档、CI 或测试时，写相应检查结果即可。影响实例行为的改动要在实例上测过再合，按[实机测试说明](https://modavd.github.io/develop/#review-and-merge)记录环境和结果。
- 引擎或窗口补丁注明源码仓库、分支和基准提交。性能优化在相同条件下交替对比几轮。涉及数据盘、升级或开关机时，报告正常操作和中断恢复的结果。
- 对应的 issue 单独写一行 `Refs ModAVD/ModAVD#<编号>`，不写 `Fixes`、`Closes`：issue 在带着这个修复的版本发布时才关。
- 用过 AI 的 PR，正文按任务写明实际模型名称、版本和推理强度。见[最低推理强度和填写示例](https://modavd.github.io/develop/ai#ai-pr)。
- 用户可见改动请按[更新说明格式](changelog.d/README.md)添加碎片，正好两行（第一行中文，第二行英文，中间不空行）。
- CI 全绿才能合。动了 [.github/CODEOWNERS](.github/CODEOWNERS) 里那些路径的 PR，GitHub 会自动请负责人审查，审过再合。
- 合并走合并队列，自动 squash，分支不用自己追 `main`。

## 署名与许可

- 署你自己的名字或化名，邮箱用 GitHub 的 noreply 地址（`<编号>+<登录名>@users.noreply.github.com`）；不写 `Co-authored-by`。收进来后保留你的署名，发版说明里会致谢。
- 你的改动按所改文件的许可证进来，见 README 的[许可证与源码](README.md#许可证与源码)；新文件的版权行写你的名字或化名。不用签 CLA，`Signed-off-by` 可加可不加。
- 可以用 AI 工具，你为提交的改动负责。给 AI 工具看的规矩在 [AGENTS.md](AGENTS.md)，Codex、Claude Code 等会自己读。
- 通用的修复以后可能投到 Google 上游（AOSP、google/gfxstream），上游要求作者本人签 Google CLA。到时会先问你，不愿意就只留在 ModAVD。
- 图片、图标类改动先开 issue，写明来源和许可证；同人图和来源说不清的图不收。

## 自己测试时

- 关实例尽量在 AUTO-MAS 或管理器里关。自己写脚本时用 `tools\modavd.exe stop <编号>`；要直接用 adb，就先 `adb -P <端口> -s <设备> shell sync`，再 `adb -P <端口> -s <设备> emu kill`：不先 sync，游戏刚写的文件可能变成 0 字节。
- 强杀测试用新建的实例和测试账号，不用登着主力账号的实例。
- 不要用默认 5037 端口上的 adb；端口看 `mas-avd.json` 里的 `scriptAdbServerPort`（默认 20049）。

想帮着整理 issue（复现、合并重复、打标签），可以找维护者要 Triage 权限。
