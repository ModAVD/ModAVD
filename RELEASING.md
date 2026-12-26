# 发布 ModAVD 整包

**简体中文** | [English](RELEASING.en.md)

整包只组装，不编译、签名或发布组件。管理器独立编号：整包 B 可以重复使用同一管理器 M。无需为了发整包而先发布管理器，选已经发布的正式组件，用冻结记录核对仓库、tag、提交与附件。截图库、输入法、KernelSU 模块、桌面和 Digitalis 转译层也独立编号。组件有新增或移除进第二位，只有修复或变更进第三位，第一位只在维护者要求时调整。各组件核过自己的 CI 后，在组件仓库已合入 main 的提交上推 `vX.Y.Z` tag 发版，与整包发版分开。

## 在 GitHub 上发（没重编引擎和窗口的版本）

只换了管理器、别的组件或随包脚本的版本都这样发，不用谁的电脑，也不上机回归：引擎和窗口就是上一版回归过的那份。要 `maintainers` 组里的人批准。

1. 要带的组件先发好 Release，要带的随包改动先进 `release/<X>.<Y>`。
2. 打开 [Release 工作流](https://github.com/ModAVD/ModAVD/actions/workflows/release.yml)，点 Run workflow，分支留 `main`。版本号留空就是上一版第三位加一。没把握就先勾「试跑」：在 GitHub 上从头拼一遍，列出要换什么、要关哪些 issue，什么都不推、不发。
3. 打开刚出来的那次运行，点 Review deployments，勾 `release`，点 Approve and deploy。只要批准这一次。
4. 等它跑完，一般一个多小时。运行页下面的摘要写着这一版换了哪些组件、发了哪些文件、关了哪些 issue。

它依次做：选各组件最新的正式 Release，汇总更新内容，推 `release-prep/<版本>`，拼包，开发版 PR，等 CI 全绿后合，建草稿，对着发版分支上的记录核一遍，建 tag、公开，等关 issue 和 Mirror 酱跑完，并回 `main`。

**停在半路**：摘要里写着停在哪一步、怎么办。处理完，**用同一个版本号**再点一次 Run workflow（会再要一次批准）。做过的会核对后跳过。

- 拼包的那次运行（Package for Windows）不要点 Re-run：重拼出来的 ZIP 哈希不一样，和已经提交的记录对不上。CI 或 Mirror 酱偶发失败的，可以在它们自己的运行里点 Re-run failed jobs。
- 说 `release-prep/<版本>` 上有别的提交：看一眼是谁推的。没用就关掉它的 PR、删掉那条分支，再点一次。
- 说草稿不对：删掉草稿，再点一次。**已经公开的 Release 不改、不删**，发错了就发下一版。
- 找不到修复 PR 的 issue 不会关，标签留着，摘要里列出来，由人核对。

下面这些情况它会停下，改走后面的本机流程：引擎、窗口、补丁和上一版不一样；要动第一、二位版本号；要手写说明（`-Note`）、扣下某条说明（`-Hold`）；新发版线的第一版；不带 Windows 的版本。和上一版比没有任何变化也会停。

`core-contributors` 点得了 Run workflow，但批准不了，没批准就什么都不做。

### 发布用的身份

工作流用 GitHub App `modavd-release` 的一小时令牌写仓库，令牌只限本仓库，每一步各取各的、只带那一步要的权限。编号和私钥在环境 `release` 里（变量 `RELEASE_APP_ID`、密钥 `RELEASE_APP_PRIVATE_KEY`），这个环境只许 `main`，要 `maintainers` 组批准。取令牌只在 [`release-token`](.github/actions/release-token/action.yml) 一处，换身份只改它。

| 应用的权限 | 用在 |
| --- | --- |
| Contents 读写 | 推 `release-prep/<版本>`，合两个 PR，看草稿，建 tag，公开 Release |
| Pull requests 读写 | 开发版 PR、并回 main 的 PR |
| Workflows 读写 | 推分支、建 tag、公开：发版分支上的工作流文件和 `main` 不同时，GitHub 要这个权限 |

规则集里要给它放行：「版本 tag」的建，「main 保护」只在 PR 上放行（并回 main 要用合并提交，不进合并队列）。

## 准备组件和构建输入

从这里往下是在维护者的电脑上发：重编了引擎或窗口的版本，和上面列的那些情况。

1. 确认组件已有可用的正式 Release。桌面、输入法核正式签名，InstallerX 镜像要有对应源码。发版开始时取最新正式 Release，要暂缓就在[组件配置](tools/pubrel/config/components.json)里写 `tag`。不以分支头或本机重编件代替附件。Windows 新引擎必带 ModAVDDigitalis，组件发布前就要测好。在线打包时，ZIP 和 `SHA256SUMS.txt` 都要匹配 GitHub 公布的 SHA-256，缓存也一样。预检还会核对[管理器要求的大小上限和必备文件](tools/pubrel/README.md)。若选中的管理器提交仍声明 `DigitalisDigest`，内层 `SHA256SUMS` 的摘要必须与它一致。
2. 核对[新引擎](tools/build/next/README.md)和[独立窗口](tools/build/README.md)的成品、源码锁与本版选中的补丁组。重编的要先传到 [ModAVDPrebuilts](https://github.com/ModAVD/ModAVDPrebuilts) 的 Release，再开 PR 登记进 [`package-inputs.json`](tools/pubrel/config/package-inputs.json)，`keep_incoming` 写上这一版留在 `incoming/` 的主题（连上层目录写，如 `window/linux-next-fishtank`）；没重编的不用动。发版链只按这份登记表取引擎、窗口，以及 0.53.0 的整包和源码包（`qemu-img.exe` 等共享文件和它们的源码从里面取）。补丁的上游基准提交变了，或者改了新的上游项目，同时更新 [NOTICE.txt](package/LICENSES/NOTICE.txt) 的「MODIFIED SOFTWARE」。独立窗口没有任何改动时，登记表留着版本 W 的窗口，就是原样沿用：不换锁、不重编、不建窗口源码分支或 tag，发版链自己取版本 W 发布的整包来核对；条件和核对项见[编译说明](tools/build/README.md#沿用已发布的窗口不换锁)。
3. 配置源码基准、构建源码、回放副本、输出目录、Python、7-Zip 和本机隐私规则。组件和许可证不再需要本机私有目录；许可证文本在 `package/LICENSES/`。参考[组包工具说明](tools/pubrel/README.md)。

## 整包版本号

整包版本号写成 `X.Y.Z`，用 `-Version` 给，发版工具对照上一版核对：

- 重编了新引擎：Y 加一，Z 归零。
- 只换窗口程序、管理器或其他组件：Z 加一。
- 没有重编新引擎，但改动大到需要区分：也可以 Y 加一、Z 归零，加 `-MinorReason <原因>`。
- X 只在维护者决定时加一，加 `-MajorReason <原因>`。

## 准备候选包

从最新的 `main` 检出运行：

```powershell
pwsh -NoProfile -File tools/pubrel/release-chain.ps1 -Build 0.53 -Version <X.Y.Z> `
  -NextOnly -MinUpdater 0.54.0
```

走发版 PR 的版本可以在 GitHub 上打包，本机不再打一次：先加 `-Until changelog` 跑，照打印的两条命令推提交、触发 `package-windows.yml`，跑完去掉它、加 `-PackageRun <运行号>` 接着往下。本机只下载记录，回归要测的标准包照它打印的命令单独下。核对什么、哪些版本走不了，见[接着用 GitHub 上拼好的包](tools/pubrel/README.md#接着用-github-上拼好的包)。

这一版带不带 Linux、macOS，看登记表里 `linux-x64`、`macos-arm64` 两节，预检会逐个写明。不带的平台，只和它有关的更新说明自动扣下，留给下一个带它的版本。带的时候，发版链看不出那个平台的包里有没有某个修复，issue 的修复 PR 都只改 Linux 或 macOS 时会在 `issues` 阶段停下：核对后写进 `-IssuesFile`，写明 `Note`、不写 `Prs`。由谁打包、怎么登记见 [Linux 和 macOS 整包](tools/pubrel/README.md#linux-和-macos-整包)。

`-Build` 是共享文件所属的经典引擎构建号，固定写 0.53。`-MinUpdater` 是能直接升级到本版的最低版本，要填已经正式发布、带两个引擎的整包，现在是 0.54.0。发版工具和组件配置跟随调用方，进包文件取自 `release/<X>.<Y>`。不用为更新工具把 main 并进发版线。

先用 `-DryRun -Until plan` 查看选择。新发版线、进包内容变化或独立窗口按本版重编时，照常走发版提交、PR 和发布后并回。同一发版线从上一版 tag 到分支头进包内容未变时，使用分离 HEAD，跳过建分支、提交、发版 PR 和并回。发版记录作为 GitHub Release 附件上传，tag 指向核过的发版分支头。

工具取自 main，更新说明只取自发版分支。改了包本身的工具改动会随下一个版本生效，哪怕它走的是已有的发版线，而那条分支上没有它的说明文件。这时用 `-Note` 和 `-NoteEn` 写上那两行；以后从 main 切新发版线时，用 `-Hold ModAVD:<文件名>` 扣下那份说明，免得再公布一次。拆成标准包和 full 包就是这样：第一个双包版本如果是 0.59.x，要带上 `781-windows-two-packages.change.md` 里的两行。

| 阶段 | 做什么 |
| --- | --- |
| `changelog` | 写入或复用工作目录的 `components.resolved.json`，按两次实际选版汇总组件更新。核 `-Hold`、`-Unhold`、`-KeepIncoming`。走 PR 时把更新内容和组件表一起提交。 |
| `package` | 拉取本轮解析结果指定的附件，校验组装清单、来源、许可证、ZIP 及隐私；给了 `-PackageRun` 就只接收 GitHub 上拼好的包的记录，内容在 GitHub 上核过。最后记进 Linux、macOS 的包，不下载它们。 |
| `replay` | 回放本版重编的源码，与构建逐提交对照。沿用的源码只核旧 tag。 |
| `issues` | 修复 PR 的合并提交须是本版选中组件 tag 的祖先。未进包的修复保留 pending。 |
| `release-commit` | 两条路径共用记录生成步骤。走 PR 时提交记录并补完 BASE.md，走附件时记录写到工作目录的 `release/`，发布清单生成后结束。 |
| `pr` | 仅走 PR 时推 fork、开主仓发版 PR，输出维护者发布计划。 |

`-Until` 停在指定阶段。改好错误后原样续跑；组件选择默认不变；用 `-RefreshComponents` 才重新选版，改变的组包输入须重打并回归。离线试组装用 `-ComponentsDir`；`-DryRun` 不写远端，但不是自动断网，详见工具说明。

## 不带 Windows 的版本

各平台共用版本号。只有 Linux、macOS 有东西要发时，可以发一个不带 Windows 的版本，带其中一个或两个都带：

```powershell
pwsh -NoProfile -File tools/pubrel/release-chain.ps1 -Build 0.53 -Version <X.Y.Z> -WithoutWindows `
  -Note <这一版带来什么> -NoteEn <英文> [-IssuesFile <要关的 issue>]
```

- 版本号只能加第三位，发版分支从上一版到现在不能有进包改动。还没发的 Windows 修复和它们的更新说明因此不会被这一版用掉。
- 发版记录挂在 Release 附件上，tag 打在发版分支原来的提交上，组件表照抄上一版。
- 发布时不标 Latest：旧管理器只看 Latest，会查不到更新包。Mirror 酱的两个工作流会跳过它。发布时跑的是 tag 上的工作流，所以从 0.59 及以前的发版线上不能这样发，发版链会停。
- issue 只关 `-IssuesFile` 里列的，每条写明 `Note`、不写 `Prs`。带着修复 PR 的 issue 等下一个带 Windows 的版本。反过来，修复只在 Linux 或 macOS 包里的 issue，在不带那个平台的版本里也会留着；还有修复随 Windows 包发出的照常关。
- 更新内容是 `-Note` 手写的，`main` 上对应的说明文件没有用掉。以后发带这些平台的 Windows 版时，用 `-Hold ModAVD:<文件名>` 扣下已经公布过的。

## 合并、回归和发布

- 带 Windows 的版本有两个 Windows 包：标准包 `ModAVD-<版本>-win-x64.zip` 给 Mirror 酱、更新器和 GitHub，`-win-x64-full.zip` 是标准包原样加上社区界面，只在 GitHub。回归用实际候选的标准包，full 包另外解压一次，确认两款社区界面都能打开。至少核 Android 17 新建、独立窗口、按键映射、登录后的游戏主流程，以及版本要求的升级路径。输入法版本码应升级，桌面应是包里的版本，预读应正常运行。
- 确认标准包、full 包和源码包、摘要和发版说明完全对应。回归后用 `-ReviewedHead` 指定 PR 头或附件路径的发版分支头重跑。换头或重打包后重新回归。只由维护者合并并发布。
- 查询预检、明确上机结果通过后，再走维护者发布工具；本机打的包还要隐私扫描通过。只有本版重编的源码才推进新分支/tag。检查目标 issue 后按计划发布，组件不在这一步重发。没有 PR 时，发布工具会复核上一版、进包差异、回归头和每份附件的摘要。
- 发布后在[文档站仓库](https://github.com/ModAVD/modavd.github.io)开一个 PR，中英文一起更新 `docs/develop/` 下的测试结果（`test-results.md`）、已实测的游戏（`testing.md`）、包内容（`architecture.md`）和各平台状态（`platforms.md`）。补丁条数和组件版本不写数字，链接到 [`patches/series.json`](patches/series.json) 和 `release/<版本>.components.json`。

带经典 SDK 的双引擎组包（`-Sdk`）不再用于发版。
