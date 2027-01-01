# 发布 ModAVD 整包

**简体中文** | [English](RELEASING.en.md)

整包只组装，不编译、签名或发布组件。管理器独立编号：整包 B 可以重复使用同一管理器 M。无需为了发整包而先发布管理器，选已经发布的正式组件，用冻结记录核对仓库、tag、提交与附件。截图库、输入法、KernelSU 模块、桌面和 Digitalis 转译层也独立编号。组件有新增或移除进第二位，只有修复或变更进第三位，第一位只在维护者要求时调整。各组件核过自己的 CI 后，在组件仓库已合入 main 的提交上推 `vX.Y.Z` tag 发版，与整包发版分开。

<a id="在-github-上发没重编引擎的版本"></a>

## 在 GitHub 上发

只换了管理器、别的组件或随包脚本的版本这样发，不用谁的电脑，也不上机回归：引擎和窗口就是上一版回归过的那份。要 `maintainers` 组里的人批准。重编了引擎或窗口的版本也在这里发，中间多一次上机回归，见[换了引擎或窗口的版本](#换了引擎或窗口的版本)。

1. 要带的组件先发好 Release，要带的随包改动先进 `release/<X>.<Y>`。不想随这一版关的 issue，先去掉它的 `0-pending-release`。
2. 打开 [Release 工作流](https://github.com/ModAVD/ModAVD/actions/workflows/release.yml)，点 Run workflow，分支留 `main`。版本号留空就是下一版：登记表里有为下一个 Y 编的引擎，就是第二位加一；没有就是第三位加一。
3. 打开刚出来的那次运行，等第一个任务跑完（十分钟左右），**把下面的摘要读一遍**：版本号、每个组件从哪版到哪版、带哪些 Linux 和 macOS 包、发版分支上的提交、改了的随包文件、中英更新内容、扣下的说明、会关的 issue。
4. 没问题就点 Review deployments，勾 `release`，点 Approve and deploy。只要批准这一次。批准等于放行摘要里的内容，也放行这次运行那个提交上的发版代码。批准前又有组件出了新版、分支又进了提交，它会停下，要重新点一次、看新的内容。issue 名单在开发版 PR 时再定一次，可能和摘要里的不同。
5. 等它跑完，一般一个多小时。摘要写着发了哪些文件、关了哪些 issue。

没把握就先勾「试跑」：不用批准，在 GitHub 上从头拼一遍，再列出会开的发版 PR，什么都不推、不发。它验不到取令牌、推分支、触发别的工作流、合并、建 tag、公开和并回。

批准以后它依次做：推 `release-prep/<版本>`，拼包，开发版 PR，等 CI 全绿后合，建草稿，对着发版分支上的记录核一遍，建 tag、公开，并回 `main`，等关 issue 和 Mirror 酱跑完。

看不到批准按钮，多半是第一个任务还没跑完，或者前面还有一次没批准、没跑完：同一时间只跑一次，不要的那次取消掉。

**停在半路**：摘要里写着停在哪一步、怎么办。处理完，**用同一个版本号**重新点一次 Run workflow，再批准一次，做过的会核对后跳过。不要点这次运行的 Re-run，那会用旧的工具。

- 发版 PR 不要自己合。已经合了也能接着做，前提是它的 CI 全绿。
- 组件在推了 `release-prep/<版本>` 以后就定了，issue 名单在开了发版 PR 以后定，再点还是那一份；组件之后出了新版的会在摘要里标出来。要换，就关掉发版 PR、删掉 `release-prep/<版本>`，再点一次。
- 发版 PR 已经合了、还没建 tag 的，要换组件或者 CI 真修不好：把拼包的那次运行（Package for Windows）整个删掉，再点一次，会重新选组件、重新做；已经建了草稿的，先把草稿也删掉。要修的先在 `release/<X>.<Y>` 上修好。
- 说 `release-prep/<版本>` 接不上了：推过以后，发版分支或 `main` 上的发版工具（登记表也算）变了。关掉发版 PR、删掉那条分支，再点一次。
- 拼包的那次运行（Package for Windows）不要点 Re-run：重拼出来的 ZIP 哈希不一样。CI 或 Mirror 酱偶发失败的，可以在它们自己的运行里点 Re-run failed jobs。
- 说 `release-prep/<版本>` 上有别的提交：看一眼是谁推的。没用就关掉它的 PR、删掉那条分支，再点一次。
- 说草稿不对：删掉草稿，再点一次。tag 已经建了、拼包的文件又没了的，先找管理员删掉这个还没公开的 tag，再删拼包的运行。
- tag 建了还没公开就停了：尽快接着点完，这时有 Write 的人能在网页上把草稿公开。
- **已经公开的 Release 不删，附件不改**，发错了就发下一版。只改说明的文字没关系。
- 并回 `main` 有冲突：从 `main` 开新分支，把 `release/<X>.<Y>` 合进去解决，开 PR，由管理员用合并提交合（不是 squash，不走合并队列），再点一次。

它会停下、要改走后面本机流程的：要动第一位版本号，没重编引擎却要动第二位，引擎补丁换了基线或第一次带某个补丁组，不带 Windows 的版本。和上一版比没有任何变化也会停。

**这两种它看不出来，要自己判断**：有要用户动手的事得手写说明（`-Note`），这个要走本机流程；某条说明不该在这一版公布，比如组件里只和 macOS 有关的，先开 PR 写进 `tools/pubrel/config/changelog-held.json` 的 `v<这一版>`，合了再点。发版分支还没建的写在 `main` 上，建了的写在 `release/<X>.<Y>` 上。扣下的以后自动接着扣。摘要里读到不对的就别批准。

<a id="换了窗口的版本"></a>

### 换了引擎或窗口的版本

点两次、批准两次，中间上机回归。工作流这样认：第三位是 0，就是重编了引擎；发版分支上窗口源码锁的 `release_version` 是这一版，就是重编了窗口。有一样就要回归。

1. 先把引擎、窗口[传到 ModAVDPrebuilts](tools/pubrel/README.md#只用已发布的成品拼包)，在 `main` 登记。都要是为这一版编的。
   - 重编了引擎：引擎补丁先合进 `main`。`release/<X>.<Y>` 不用自己建，批准以后工作流从批准时看到的 `main` 建。窗口一起重编的，它的补丁组、源码锁和运行时文件清单也先合进 `main`。
   - 只重编了窗口：窗口的补丁组、源码锁和运行时文件清单合进 `release/<X>.<Y>`。
   - 用户看得见的改动要在主仓的 `changelog.d/` 有说明，管理器那边写了不算。公告里没有本体的「更新内容」时，摘要会提醒，补上再点。
2. 照上面点 Run workflow、读摘要、批准。这次只做到发版 PR，CI 过了就停，不合并、不发布。
3. 照这次运行最后的摘要下载标准包、核对 SHA-256、上机回归。拼好的包只留 30 天。
4. 过了，把结果写成发版 PR 里的一条评论，再把 PR 正文里 `Regression: pending head=… run=… attempt=…` 的 `pending` 换成这条评论的链接，后面的不动。只认 `https://github.com/ModAVD/` 下的链接。
5. 用同一个版本号再点一次 Run workflow。摘要里有回归结果的链接和要发的几个文件的哈希，核对后批准。它合并、建草稿、公开，用的就是回归过的包，不重新拼；重编了引擎的，合并以后先把[引擎源码](tools/pubrel/README.md#推引擎源码)推到四个源码仓库；这中间 `main` 上的发版工具变了也不影响。

没写结果就点，第一个任务会停下，写明该怎么补。回归结果只对应这次的 PR 头和拼包运行。回归没过，或发版 PR 做好后有人在拼包运行上点了 Re-run，关掉发版 PR、删掉 `release-prep/<版本>`，处理好后从头做并重新回归。不要把 `attempt` 改成重跑的次数。没等回归就合了 PR 的，补上那一行才能接着发。批准后换了回归链接，或等着合并时 PR 被别人合了，都需要重新核对和批准。已经公开的版本并回 `main` 时不再要求这一行。

合并前会核对拼包运行的记录和发版 PR 中的文件哈希。登记时[没写版本号](tools/pubrel/README.md#不写版本号)的 Linux、macOS 包也在拼包运行里，一起核对，不再看登记。写了版本号的，核对 `main` 上 `tools/pubrel/config/package-inputs.json` 里相应的包和源码。如果等回归或建草稿时登记变了，先核对并恢复原登记，用同一个版本号重试。保留 Windows 拼包运行。

`core-contributors` 点得了 Run workflow，但批准不了，没批准就只有第一个任务，它只能读。

### 预览版

换了窗口或引擎的版本，包拼好以后、回归之前或回归期间，可以先发 `X.Y.Z-beta.K` 给愿意先试的人。用户在管理器「设置」的「更新通道」选「预览版」才收得到。

预览版不另外拼包：它就是等着回归的那份 X.Y.Z，只改了清单里的版本号和文件名，工具逐个文件核过。所以试下来没问题，接着发的正式版就是同一份包。

1. 先有拼好的 X.Y.Z：按上一节点到发版 PR 做好为止。在电脑上发的，按[准备候选包](#准备候选包)跑到触发 `package-windows.yml`，等它跑完。
2. 打开 [Preview 工作流](https://github.com/ModAVD/ModAVD/actions/workflows/preview.yml)点 Run workflow，填 `X.Y.Z-beta.K`，K 从 1 起。拼包运行的编号，发版 PR 是工作流开的就留空，在电脑上发的要填。
3. 第一个任务做好草稿后，读摘要和草稿里的说明，再点 Review deployments 批准。批准的就是摘要里那几个哈希的文件。

发出来的是 GitHub 的 pre-release，不标 Latest；Mirror 酱按 tag 里的 `beta` 放进测试通道。预览版不关 issue，不并回 `main`，更新说明留给正式版。停在半路，在那次运行里点 Re-run failed jobs。

- **包里的管理器要支持更新通道**，否则停。发布时跑的是 tag 上的工作流，`close-released-issues.yml` 跳过预览版的那一行也要先在发版分支上，没有的话那次运行会报红，但不会关 issue。
- 在电脑上发的版本，拼包用的提交常常只在 fork 上。工具会停下并给出命令，由管理员把它推成主仓的 `release-prep/X.Y.Z-beta.K`。编引擎用的补丁要已经在这个提交的 `patches/engine/` 里，基线提交要在对应的源码仓库里。
- 发出去的预览版不能改、不能重发。有问题就修好，关掉发版 PR、删掉 `release-prep/X.Y.Z`，重新拼包，发 `beta.K+1`。同一个版本要重编窗口或引擎，上传时加 `-Rebuild 2`，见[在哪台电脑上编、怎么上传](tools/pubrel/README.md#在哪台电脑上编怎么上传)。

**转正**有两种：

- **原样转正**：照常把回归结果写进发版 PR（在电脑上发的用 `-ReviewedHead`），接着发 X.Y.Z。拼包运行的文件只留 30 天，要在这之前发。在预览版上做的回归算数，两者只差清单里的版本号；结果里写明测的是哪个预览版。
- **带小修转正**：重新拼 X.Y.Z，按新的包回归，再发。可以不再发一个预览版。

用户从预览版更新到同号的正式版，只下载变了的文件。

### 发布用的身份

工作流用 GitHub App `modavd-release` 的一小时令牌写仓库，每一步各取各的、只带那一步要的权限。令牌只限本仓库；推引擎源码的那个只限 ModAVDGoldfish、ModAVDQemu、ModAVDGfxstream、ModAVDLibslirp，应用也要装在这四个仓库上，没装的话在推任何东西之前就停。编号和私钥在环境 `release` 里（变量 `RELEASE_APP_ID`、密钥 `RELEASE_APP_PRIVATE_KEY`），这个环境只许 `main`，要 `maintainers` 组批准。取令牌只在 [`release-token`](.github/actions/release-token/action.yml) 一处，换身份只改它。

| 应用的权限 | 用在 |
| --- | --- |
| Contents 读写 | 建 `release/<X>.<Y>`，推 `release-prep/<版本>`，合两个 PR，看草稿，建 tag，公开 Release；在四个源码仓库里建分支和 tag |
| Pull requests 读写 | 开发版 PR、并回 main 的 PR |
| Workflows 读写 | 推分支、合并、建 tag、公开：发版分支上的工作流文件可能和 `main` 不同 |

规则集：

| 管什么 | 给应用放行 |
| --- | --- |
| 建 `v*` tag | 是 |
| 改、删 `v*` tag | 否 |
| `main` | 只在 PR 上：并回要用合并提交，不进合并队列 |
| 建、推 `release-prep/*` | 是。别人除了管理员都推不了，所以上面的提交就是工作流做的 |

`release/*` 不用放行，它要求走 PR、批准数 0，不拦新建。四个源码仓库的规则集只拦删除、强推和 `v*` tag，不拦这里新建的分支和 `next-v*` tag；ModAVDGoldfish 用 `v*` tag，不要给它加限制新建的规则。

## 准备组件和构建输入

从这里往下是在维护者的电脑上发：上面列的那些工作流会停下的情况。第 1、2 步在 GitHub 上发时也要做。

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

这一版带不带 Linux、macOS，看登记表里 `linux-x64`、`macos-arm64` 两节，预检会逐个写明。[没写版本号](tools/pubrel/README.md#不写版本号)的包没带过就带，由 GitHub 上的拼包运行盖上版本，在本机打包的版本带不了。不带的平台，只和它有关的更新说明自动扣下，留给下一个带它的版本。带的时候，发版链看不出那个平台的包里有没有某个修复，issue 的修复 PR 都只改 Linux 或 macOS 时会在 `issues` 阶段停下：核对后写进 `-IssuesFile`，写明 `Note`、不写 `Prs`。由谁打包、怎么登记见 [Linux 和 macOS 整包](tools/pubrel/README.md#linux-和-macos-整包)。

issue 仅标注 `platform:linux` / `platform:macos`、且本版没有任何对应平台成品时，自动生成 `hold` 并保留 `0-pending-release`；显式 `-IssuesFile` 仍优先。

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

- 登记表里要写着这一版的 `version`。没写版本号的包要靠拼 Windows 包的那次运行盖上，这样的版本没有，预检会停下。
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
