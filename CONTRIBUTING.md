# 参与 ModAVD

**简体中文** | [English](CONTRIBUTING.en.md)

<!-- CONTRIBUTING.md 和 CONTRIBUTING.en.md 逐节对应：改了其中一份，请在同一个 PR 里把另一份也改了。 -->

完整的参与说明在文档站：**[参与开发](https://modavd.github.io/develop/)**。各部分要什么环境和硬件、怎么验证，见[分区一览和通用要求](https://modavd.github.io/develop/overview)；想让一个游戏跑起来，见[适配新游戏](https://modavd.github.io/develop/adapt-game)。

issue、PR、评论和提交说明用中文或英文都可以。

不知道从哪下手：文档站的[按你会的找入口](https://modavd.github.io/develop/#按你会的找入口)按会玩游戏、写文档、Go、Java、PowerShell / Python、C / C++、macOS / Linux 分了类，写了各要什么环境、从哪些 issue 开始；第一次来先看标了 [good first issue](https://github.com/ModAVD/ModAVD/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22) 的。

下面是提 issue、PR 前最要紧的几条。

## 先说一声

- ModAVD 只有一个维护者，回复可能要几天。大一点的改动请先开 issue 商量，没商量过的大 PR 可能不合。
- 动手前在 issue 里说一声；issue 已经指派给谁，就是有人在做。
- 最需要的是在你的电脑上试：装好跑一轮日常，在 [Issues](https://github.com/ModAVD/ModAVD/issues) 新开 issue，并附上「复制配置信息」的输出（管理器「问题反馈」，或 `tools\modavd.exe report-config`）。见[游戏实测和兼容性报告](https://modavd.github.io/develop/testing)。

## 报问题

- 各组件的问题都在本仓库的 [Issues](https://github.com/ModAVD/ModAVD/issues) 提：模拟器本体，也包括管理器和命令行、宿主输入法、文档站、发版前回归。开 issue 时选上是哪个组件。
- 附「收集问题信息」生成的问题包（管理器「问题反馈」，或 `tools\modavd.exe collect-info`）。哪些能公开贴、崩溃转储怎么私下发，见[反馈问题](https://modavd.github.io/guide/feedback)。
- AUTO-MAS 的界面、任务、调度问题，请到 [AUTO-MAS](https://github.com/AUTO-MAS-Project/AUTO-MAS/issues) 提。
- 安全问题不要公开发，请发邮件到 qiyinxi@foxmail.com。

## 这个仓库里改什么

- 文档：使用说明和开发说明都在文档站的仓库 [modavd.github.io](https://github.com/ModAVD/modavd.github.io)，每页底部有「在 GitHub 上改这一页」。本仓库的 README 写错了直接提 PR。
- 中英两版：README、这份说明和 AGENTS 都有中文（`README.md`、`CONTRIBUTING.md`、`AGENTS.md`）和英文（`README.en.md`、`CONTRIBUTING.en.md`、`AGENTS.en.md`）两份，逐节对应，中文是主语言。改了一份，就在同一个 PR 里把另一份也改了；只会写一种语言的，在 PR 里说一声，由维护者补上。文档站的英文页也是这样，见[文档和本站](https://modavd.github.io/develop/docs)。
- 随包脚本 `package/`：可以提 PR，合进来后随下一版发出。写法见 [package/README.md](package/README.md)。补全组件、收集问题信息、复制配置信息在 [ModAVDManager](https://github.com/ModAVD/ModAVDManager) 里改。
- arm64 执行桥 `bridge/`：改动先开 issue 商量。它直接影响游戏能不能启动，每一版都要在装了桥的实例上实跑游戏回归。
- 模拟器补丁：先开 issue，再按[模拟器本体](https://modavd.github.io/develop/emulator)导出 `.patch`，附在 issue 里或开一个只加 `incoming/<主题>/*.patch` 的 PR。补丁直接就是要收的样子：测试脚本别放进补丁本身（写在 PR 说明里，或放 `incoming/<主题>/tests/`）。审过就合并，合并即收录，原样随下一版发出，署名保留。不要求你会编译或跑回归。只对某个平台有效的补丁，标题用平台前缀（Windows 的 `whpx:`、`file-win32:`，mac 的 `hvf:`、`macos:`），`incoming/` 的主题名也带上平台。
- `patches/`、`manifests/`、`release/` 是发版工具（`tools/pubrel/`）导出的：PR 不直接改这些，有问题先开 issue。例外是窗口程序的精简源码清单 `manifests/window.xml`，它是手写的（见 [tools/build/README.md](tools/build/README.md)）。
- 发版和编译工具 `tools/`，以及 CI 检查 `scripts/`（发版工具也用这一份）：改动先开 issue 商量。本机路径不写进仓库，用参数或本机配置，见 [tools/README.md](tools/README.md)；改了 `tools/pubrel/` 或 `scripts/` 要在本地跑 `python -I tools/pubrel/test_release.py --work <全新临时目录>`。
- `scripts/privacy.py` 在 ModAVD、ModAVDManager、ModAVDHostIME、modavd.github.io、ModAVDExtras 里是逐字节相同的一份（ModAVDE2E 的 CI 直接用 ModAVD 的这一份）。各仓库的 CI 会拿它和这里的 main 比。要改先改这里，再原样复制到其余仓库。
- 管理器和命令行在 [ModAVDManager](https://github.com/ModAVD/ModAVDManager)，宿主输入法在 [ModAVDHostIME](https://github.com/ModAVD/ModAVDHostIME)，发版前回归（端到端测试）在 [ModAVDE2E](https://github.com/ModAVD/ModAVDE2E)：PR 提到那边，issue 还是在本仓库提。
- 新加或修改 workflow：第三方 action 钉到 40 位提交 SHA，不用 `pull_request_target`，不用自托管 runner。`mirrorchyan_*.yml` 由 Mirror 酱官方维护，照原样保留。
- CI 绿灯只表示该仓库已经声明的静态、构建或协议检查通过，不代表完成了完整编译、Windows 实机启动、GPU 或游戏兼容性验证，也不代表 AUTO-MAS 全流程已经验证。
- 跨仓库的协议、版本或整包集成改动，要在相关仓库分别说明基线、依赖和实际验证范围；一个仓库的 CI 结果不能代替另一个仓库的验证。
- 不收编译 CI：源码加编译产物，经典引擎上百 GB、新引擎也要约 27 GB，GitHub 的免费机器跑不了；自托管 runner 又会让外部 PR 在那台机器上执行任意命令（见 #5）。

## PR 怎么审、怎么合

完整的写在文档站：[PR 怎么审、怎么合](https://modavd.github.io/develop/#review-and-merge)。要点：

- 从自己的 fork 开 PR。新注册的 GitHub 账号第一次提 PR 时，CI 要维护者批准后才会跑。
- PR 正文写改了什么、实际跑过哪些检查。对应的 issue 单独写一行 `Refs ModAVD/ModAVD#<编号>`，不写 `Fixes`、`Closes`：issue 在带着这个修复的版本发布时才关。
- 用过 AI 的 PR，正文必须按任务写明实际模型名称、版本和推理强度。规划、执行和审查分别列出，只提供开关就写开或关，自动选择且查不到的项写「自动（未显示）」。见[最低推理强度和填写示例](https://modavd.github.io/develop/ai#ai-pr)。
- 用户看得见的改动，在同一个 PR 里加一个说明文件 `changelog.d/<名字>.<feat|fix|change|remove>.md`，写两行给用户看的话，先中文、再英文；发版公告的「更新内容」（中文）和「What's new」（英文）就是从这些文件汇总的。写法见 [changelog.d/README.md](changelog.d/README.md)。管理器、截图库、宿主输入法的仓库里也是这样。
- CI 全绿才能合。动了 [.github/CODEOWNERS](.github/CODEOWNERS) 里那些高风险路径的 PR，GitHub 会自动请负责人审查，审过再合；其余的不要求审批。
- 审查里提出的问题按 P0–P3 分：P0、P1、P2 合并前修完，P3 不挡合并，合并后挂 issue。
- 合并走合并队列：点「Merge when ready」，队列在最新的 `main` 上再跑一遍检查，过了自动 squash 合并，分支不用自己追 `main`。
- 发版回归只测维护者自己的改动和固定的回归套件，不会专门测你的改动，所以你的 PR 要在合并前测完整：写实际跑过的命令和结果；会在实例上表现出来的改动，再写上机测试（Windows 版本和显卡、ModAVD 版本、实例配置、场景、结果，附日志或截图）。没写清楚的不合。动了数据盘、整包更新、模拟器补丁、开关机主路径的，维护者合并前还会自己上机再测一遍。详见文档站。

## 署名与许可

- 署你自己的名字或化名，邮箱建议用 GitHub 的 noreply 地址（`<编号>+<登录名>@users.noreply.github.com`）；不写 `Co-authored-by`。收进来后保留你的署名，发版说明里会致谢。
- 你的改动按所改文件的许可证进来，见 README 的[许可证与源码](README.md#许可证与源码)；新文件的版权行写你的名字或化名。不用签 CLA，`Signed-off-by` 可加可不加。
- 可以用 AI 工具，但提交者仍要对改动负责；能编译、能开实例的代码改动应尽可能实际验证，在 PR 里写明实际运行过的检查和已知限制。给 AI 工具看的规矩在仓库根目录的 [AGENTS.md](AGENTS.md)（英文版 [AGENTS.en.md](AGENTS.en.md)），Codex、Claude Code 等会自己读 `AGENTS.md`。
- 通用的修复以后可能投到 Google 上游（AOSP、google/gfxstream），上游要求作者本人签 Google CLA。到时会先问你，不愿意就只留在 ModAVD。
- 图片、图标类改动先开 issue，写明来源和许可证；同人图和来源说不清的图不收。

## 自己测试时

- 关实例尽量在 AUTO-MAS 或管理器里关。自己写脚本时，先 `adb -s <设备> shell sync`，再 `adb -s <设备> emu kill`：不先 sync，游戏刚写的文件可能变成 0 字节。
- 强杀测试用新建的实例和测试账号，不用登着主力账号的实例。
- 不要用默认 5037 端口上的 adb；端口看 `mas-avd.json` 里的 `scriptAdbServerPort`（默认 20049）。

想帮着整理 issue（复现、合并重复、打标签），可以找维护者要 Triage 权限。
