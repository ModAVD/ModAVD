# ModAVD 发版框架

**简体中文** | [English](README.en.md)

<!-- README.md 和 README.en.md 逐节对应：改了其中一份，请在同一个 PR 里把另一份也改了。 -->

入口以 PowerShell 7 运行，辅助代码只用 Python 3.12 标准库；需要 Git、7-Zip，创建草稿时另需已登录的 `gh`。
发版检查清单见仓库根目录的 [RELEASING.md](../../RELEASING.md)，这里是工具本身的说明。

和本机有关的路径（源码树、临时目录、外部输入）一律是参数；没给的从本机配置取，见 [tools/README.md](../README.md)
和 [tools/local.example.psd1](../local.example.psd1)。两处都没有就报错，不猜默认值。

带 Windows 新引擎的版本，先按 [Next 对应源码登记](NEXT-SOURCE-OFFER.md) 准备发版基准内的 `next-sources\`：从钉表的官方原址或同哈希的补充镜像取原件，不解包、不重新压缩。预检按 AOSP 基准和固件字节核，不按新 ZIP 的整包摘要登记对应源码。

## 版本号

公开版本号 `X.Y.Z` 不用手填（[#341](https://github.com/ModAVD/ModAVD/issues/341)）。不给 `-Version` 时，`release-chain.ps1`、`chain-components.ps1`、`collect-changelog.ps1` 和 `release.ps1` 按发版克隆里最大的 `vX.Y.Z` tag 和 `changelog.json` 里对应的构建号算（`python -I tools/pubrel/release_tools.py next-version --build 0.45`）。模拟器重编了进第二位，版本为 `X.(Y+1).0`：0.54 起经典引擎本体固定在 0.53.0、不再重编，「模拟器重编」指新引擎这一版重编了（带 `-NextEngineManifest` 时按成品标记的版本比上一版新来判断，成品要按这一版的版本号编；还没编时 `chain-components.ps1`、`collect-changelog.ps1` 给 `-EngineRebuilt`），经典引擎真重编了（`-Build` 和上一版不同）也算。只换窗口程序（`build-sdk.ps1 -WindowOnly`）、管理器或其他组件时只进第三位，版本为 `X.Y.(Z+1)`。预检按同样的规矩核：新引擎这一版重编了，版本号就要进第二位、第三位归零。手填 `-Version` 仍要过预检，版本号不合规或 ModAVD 已有这个 tag 就停。

没重编时，如果有需要区分的大改动，也可以用 `-MinorReason` 写明理由，次版本号正好加一，修订号归零；即使手动给了 `-Version`，预检也只接受这个版本号。例如上一版是 0.51.1，给 `-Build 0.51 -MinorReason "新引擎实例从调试版系统镜像换成 Google Play 正式版系统镜像"` 得到 0.52.0，不给理由得到 0.51.2。

构建号从 0.42 起是这次重编对应的版本号，参数写 `-Build 0.42`（`0.42.0` 也收），盘上一律三段：`sdk-0.42.0`、`Pkg.BuildId=0.42.0`、补丁目录 `qemu/0.42.0`、`manifest-0.42.0.xml`；`modavd-manifest.json`、公告机读行和 `changelog.json` 每条的 `build` 写字符串 `"0.42.0"`（[#219](https://github.com/ModAVD/ModAVD/issues/219)）。0.41 及以前是 mas-N（`sdk-masN`、`Pkg.BuildId=mas-N`、补丁目录 `qemu/masN`，`build` 写整数 N）：已发的目录、清单和条目都不改名，校验两种都认，`-Build masN` 只留给重编这些历史构建。新写法从 0.42 起，`-Build 0.41` 及以前会被拒。
tag 是 `v<版本>`，标题 `ModAVD 0.41.0`；上游版本（`Pkg.Revision`，如 37.2.10）写进公告第一句「ModAVD 0.40.2，基于 Google AOSP Android Emulator 37.2.10 构建」；构建号只记在清单和公告机读行的 `build` 里，公告正文不写。

0.40 及以前是旧规矩：版本 `0.<N>.<P>` 的 N 就是构建号，P 是只重新打包的次数；不给 `-Version` 时 `release.ps1` 还照这个算（mas30、mas32 的旧名 `v37.2.10-masN` 算作 `0.N.0`，只能带 `-Patch 1` 以上重新打包）。校验照旧认这些旧条目。

## 构建

```powershell
pwsh -NoProfile -File tools/build/build-sdk.ps1 -Build 0.42 -WhatIf
```

去掉 `-WhatIf` 才会实际编译。`-EmuSrc`（本机配置 `EmuSrc`）是 AOSP 模拟器源码树，`-Jobs` 默认 12、范围 1–16；
`-Python` 默认取 `MODAVD_PYTHON`、本机配置 `Python`，再是 PATH 里的 `python`；`-LogRoot` 默认 `<TempRoot>\build-sdk`；
`-MinFreeGB` 默认 120（源码树真正所在的盘，目录联接会跟过去）。
目标 `<EmuSrc>\sdk-0.42.0` 已存在时拒绝执行；不用 clean / removeleftover，不执行删除命令。源码必须提交，编译前后提交快照一致才安装产物。
产物复制到 `sdk-0.42.0/emulator`，`Pkg.BuildId` 写成 `0.42.0`（`-Build mas34` 这种旧写法是 `sdk-mas34`、`mas-34`），旁边保存 `build-info.json` 供发版入口确定对应源码。
经典引擎编出的窗口程序 `fishtank.exe`（源码树 `objs\distribution-fishtank\fishtank\`）也在这时放到 `sdk-0.42.0\emulator` 的根上，和 `emulator.exe` 并排：不带第二份 Qt，运行时库的查找由管理器启动它时设环境变量解决。放好以后读它的 PE 导入表（`tools\build\fishtank.py`）：除了 Windows 自带的系统库，每个导入的 DLL 都要在 `emulator` 根上、`lib64\` 或 `lib64\qt\lib\` 找得到，缺一个就停并列出缺的；源目录或 `fishtank.exe` 不存在也直接停，不跳过。

0.54 起经典引擎本体不再重编，每版只重编窗口程序：`build-sdk.ps1 -WindowOnly -Version <这一版>` 只配置、只编只装 `fishtank` 一个目标，把底子 SDK（`-BaseSdk`，默认本机配置 `WindowBaseSdk`，再是 `<EmuSrc>\sdk-0.53.0`）复制成 `sdk-0.53.0-w<版本>`、换上新的 `fishtank.exe`，`Pkg.BuildId` 不变；`fishtank.exe` 导入的每个非系统 DLL 都要和底子 SDK 里的是同一份代码（除链接时间戳外逐字节相同），不同就停。`build-info.json` 是底子的经典记录加 `window_build`（版本、精简检出的清单、`window/` 补丁组、`fishtank.exe` 的哈希）。精简源码检出和编译要装的东西见 [tools/build/README.md](../build/README.md)。发版时仍给 `-Build 0.53`，`release-chain.ps1` 不给 `-Sdk` 时用 `sdk-0.53.0-w<版本>`；没有这一版的、却有别的 `sdk-0.53.0-w*` 时停下要求给 `-Sdk`，一个都没有才用 `sdk-0.53.0`。

arm64 执行桥的三个载荷文件（`emulator/resources/modavd/`）不是 AOSP 构建产物，由 `tools/gate/stage-payload.ps1` 单独放进 SDK 树：
`build-sdk.ps1` 在 `ShouldProcess` 之前先跑一次只读的 `-CheckOnly`（`-WhatIf` 也验），编完 robocopy、写完 `source.properties` 之后再真正放进去。
`-GatePayload <已冻结目录>` 指定载荷来源，不给就按 `stage-payload.ps1` 的顺序找。
载荷哈希固定在 `tools/gate/payload.SHA256SUMS.txt`，重编过载荷要先 `stage-payload.ps1 -UpdateSums` 重新固定，否则打包直接停。机制见 [tools/gate/README.md](../gate/README.md)。

## 外部输入

这些不在仓库里，发版前要备好（括号里是本机配置的键名）：

| 输入 | 是什么、从哪来 |
| --- | --- |
| SDK（`-Sdk`） | `build-sdk.ps1` 编出的 `sdk-0.N.0`（旧构建是 `sdk-masN`），带 `build-info.json` |
| 新引擎的 KernelSU（`-KernelsuNextDir`） | 带新引擎时包里要有 `ksuinit`、`ksud`、`kernelsu.ko`，管理器清单列出 `manager.apk` 时还要有它。不给这个参数时工具自己取（见下面「带 `-NextEngine` 时」那几条）；要离线打包就给一个直接放着清单所列文件的目录 |
| 新引擎（`-NextEngine` / `-NextEngineManifest`） | 可选，两个一起给：新引擎的成品 `sdk-repo-windows-emulator-developer.zip` 和旁边的 `build-next-manifest.json`。ZIP 的大小和 SHA-256 要和清单一致；清单要是 `schema` 2（现在的 `build-next.ps1` 写的，旧的 schema 1 会被拒、要重新出一份），`upstream` 里要有 QEMU 和 gfxstream 的 40 位提交号；清单不能是对照构建（`stockOnly`），每一组都要回放过（`replayed`），补丁系列（目录、仓库、基线提交、补丁数、回放后的树）要和本仓库 `patches/series.json` 的 `next/` 组逐项一致；`emulator/` 这一层解到 `sdk\emulator\engine-next\`。标记文件 `modavd-engine.json` 的版本等于整包版本时是这一版新编的；小于整包版本时是沿用上一次的成品，`BASE.md` 新引擎版本表里要有那一行（编成品的版本和成品 SHA-256 都对得上），补丁系列变了不能沿用（要重编）；大于整包版本会被拒。发过新引擎以后每一版都要带（见下面），预检按上一版的 `BASE.md` 核对 |
| 源码树（`EmuSrc`） | 编这个 SDK 的 AOSP 模拟器源码树。补丁从 `build-info.json` 记的提交导出，变了的源项目从这里 `git archive` |
| 源码基准（`Baseline`） | 没变的源码归档直接复用，逐个核对 `config/mas30.SHA256SUMS.txt` 里冻结的哈希。可以用 mas30 Release 的源码包做：`ModAVD-37.2.10-mas30-sources.zip` 里那个文件夹的内容放进 `<Baseline>\source\`，仓库里的 `release/37.2.10-mas30.sources.SHA256SUMS.txt` 复制成 `<Baseline>\SHA256SUMS-sources.txt`（这个做法按代码推出，还没照着从头做过一遍） |
| 说明和许可证（`LicensePackage`） | 已审核的 `LICENSES\`（`NOTICE.txt`、`NOTICE.csv`、各许可证全文）。预检要求 `LICENSES\AGPL-3.0.txt` 在，且换行统一成 LF 后的 SHA-256 是 `release_tools.py` 的 `AGPL_SHA256`（就是 `package/LICENSE`），否则停。目前只在维护者本机 |
| 应用列表桌面（`LauncherApk`、`LauncherRepo`） | 正式签名的 APK 和 [ModAVDLauncher](https://github.com/ModAVD/ModAVDLauncher) 的本机克隆。文件名和 SHA-256 见 `config/components.SHA256SUMS.txt`，源码提交和版本见 `config/launcher.json` |
| 应用安装器 APK（`InstallerApk` / `-InstallerApk`） | 上游 [InstallerX-Revived](https://github.com/wxxsfxyzm/InstallerX-Revived) Release 附件 `InstallerX-Revived-online-26.09.apk`，放成 `components\installerx-revived.apk`，SHA-256 固定在 `config/components.SHA256SUMS.txt` |
| InstallerX-Revived 源码克隆（`InstallerRepo` / `-InstallerRepo`） | 上游仓库克隆，只读固定 tag（`26.09`，提交 `816ea54141c4`），用于把对应 GPL-3.0 源码打进源码总包；带 `-InstallerApk` 时必填 |
| 管理器（`-Manager`） | ModAVDManager 的 Release 附件 `ModAVDManager-<版本>-win-x64.zip` |
| 宿主输入法（`-ImeApk`） | ModAVDHostIME 的 Release 附件 `modavd-ime.apk`；不给就不带 |
| 截图库（`-ExtrasDll`） | ModAVDExtras 的 Release 附件 `modavd_extras.dll`，放成 `extras\modavd_extras.dll`；每个包都带，必须给 |
| MuMu 兼容外壳（`-MumuShim`） | 同一版 ModAVDExtras 的 Release 附件 `external_renderer_ipc.dll`，放成 `mumu-shim\shell\sdk\external_renderer_ipc.dll`；和 `-ExtrasDll` 一起，必须给 |
| 三个公开仓库的克隆（`ManagerRepo`、`ImeRepo`、`ExtrasRepo`） | 只读 tag，不管当前检出哪个分支：先 `git fetch upstream --tags` |
| 私有隐私规则（`PrivateRules`） | 维护者自己的 `privacy-private-rules.json`，放在仓库外，绝不提交（见下面「隐私规则」） |

### 核对应用列表桌面

桌面独立编号。更新桌面时先在独立仓签名，保留这份 APK，把源码和 `release/<版本>.SHA256SUMS.txt` 一起提交。主仓更新上表两份配置、`THIRD_PARTY.md` 和 macOS 的可选组件清单。管理器的 `internal/root/root.go` 要同步包名、文件名、字节数、版本名和版本码。桌面的更新说明放在主仓 `changelog.d/`。

在主仓根目录运行以下命令，两个路径分别指向正式 APK 和含固定提交的源码克隆。

```powershell
python -I tools/pubrel/release_tools.py launcher-check --apk <正式 APK> --launcher-repo <ModAVDLauncher 克隆>
```

此检查读取固定提交的安卓清单和校验表，核对主仓里的 SHA-256。首次接收或更换 APK 时，另按独立仓 README 从该提交运行 `scripts/verify_release_apk.py`，核对签名证书并用开发密钥重编比对。整包沿用已核对的正式文件，不给桌面改号或重新签名。

`release-chain.ps1` 接受 `-LauncherApk` 和 `-LauncherRepo`。每次一开头（阶段之前、fetch 之前，`-DryRun` 也跑）就用同一个 `launcher-check` 预检桌面：两个键缺了、文件不存在或和固定的提交、校验和不符，都停在「preflight」并写明要补什么，不等做完前四个阶段才在打包停下。打包阶段再核对一遍，再按源码提交、文件名和文件哈希判断能否复用上次的包。`release.ps1` 预检及组包时还核对管理器，并从桌面提交取 MIT 许可。旧授权模板中经审核的 µLauncher 条目会在输出中替换，原模板保持不变。遇到未知或混合条目时停止。

## 发版

公告的「更新内容」和英文的「What's new」都不手写。用户看得见的改动，各自的 PR 里带一个说明文件（`changelog.d/<名字>.<feat|fix|change|remove>.md`，两行：先中文、再英文，写法见 [changelog.d/README.md](../../changelog.d/README.md)）；发版时把上一版以后新加的文件汇总进 `config/changelog.json`（[#216](https://github.com/ModAVD/ModAVD/issues/216)、[#261](https://github.com/ModAVD/ModAVD/issues/261)）：

```powershell
pwsh -NoProfile -File tools/pubrel/collect-changelog.ps1 -Build 0.42 -Version 0.42.0 [-Note "更新前先把实例都关机" -NoteEn "Shut down the instances before updating"] [-MinAutoMas 5.9.0-beta.1] [-MinUpdater 0.41.0] [-NextOnly]
```

- 读五个仓库的 `changelog.d`：ModAVD 的发版克隆读 HEAD；管理器、截图库、输入法读各自 `upstream` 的 `release/<X>.<Y>` 头（路径取 `-ManagerRepo`、`-ExtrasRepo`、`-ImeRepo` 或本机配置，先 `git fetch upstream --tags`）；ModAVDKernelSU（`-KernelsuRepo`）只有 main，管理器 `upstream` 的 `release/<X>.<Y>` 头上 `internal/kernelsu/profile.go` 有任一模块钉的是这一版的 tag 时才算重发，读 tag `v<版本>`（还没打就读 `upstream/main` 头）。没有这条发版分支的组件算这一版没重新打包，不出条目；管理器、截图库、宿主输入法在分支头上写的版本号（分别见 `internal/buildinfo/buildinfo.go`、`CMakeLists.txt`、`ime/AndroidManifest.xml`）与这一版不符时，也不出条目。
- 「新加的」指这个提交有、上一版没有的文件。上一版按版本号找，不按提交的先后关系（[#277](https://github.com/ModAVD/ModAVD/issues/277)）：只认正好是 `vX.Y.Z` 的 tag（ModAVD 早期的 `v37.2.10-mas32` 这类、带后缀的都不算），取比这一版小的最大那个；输入法不知道版本号，取不在这个提交上的最大那个。发版提交只在 `release/<X>.<Y>` 上，只用 squash 合并时回不到 main，下一版从 main 切的分支走不到它的 tag，所以不能往回找最近的 tag。比选中的上一版大、又不在这个提交上的 tag（这一版已经从别的提交发过，或者已经有更新的版本）会报错停下，不会拿错的上一版去比。已经发过的文件改了中文那一行会报错：以后的改动另起一个文件；只补或改英文那一行可以（0.43 及以前发的文件只有中文，后来补了英文）。
- 文件名里的类型就是分类：`feat` 新增，`fix` 修复，`change` 变更，`remove` 移除。中文条目是文件第一行，末尾补上加这个文件的 PR（合并提交标题末尾的编号），写成 `(#N)` 或 `(ModAVD/ModAVDManager#N)`；那一行自己以 issue 或 PR 编号结尾的就不补。英文条目是第二行，没写编号的补上和中文同一个编号。
- 文件不合格（名字不对、不是正好两行、第一行没有中文或超过 60 字、第二行有中文或超过 120 个字符、有 `--`）会一次全报出来，回去改文件再跑。ModAVD 自己的 `changelog.d` 在 CI 的 `checks.py metadata` 里也查。
- 每个仓库还会列出上一版以后没带说明文件的提交，过一眼有没有漏掉用户看得见的改动。
- 某个说明文件这一版先不发（比如回归测出来没修好）：`-Hold <仓库>:<文件名>`（仓库是 ModAVD、ModAVDManager、ModAVDExtras、ModAVDHostIME、ModAVDKernelSU，可以给多个），汇总时跳过它，记进 `config/changelog.json` 旁边的 `changelog-held.json`。多个可以用数组，也可以逗号连成一个（`pwsh -File` 只认一个实参）。手填扣下、还没发的文件，下一版汇总时默认接着扣（日志里打「still held from v<上一版>」，写进下一版的名单），不用再写一遍；要在下一版发它，加 `-Unhold <仓库>:<文件名>`（同样可以多个），本版记下 `_unheld`，同版重跑不用再给。只是自动保留的（`-KeepIncoming`、`-NoNextBridge`）不接着扣，每版按本轮参数重算。同版重跑不给 `-Hold` 就沿用手填名单；自动保留的文件另标在本版的 `_auto_modavd` 里，每次按本轮 `-KeepIncoming` 重算。收窄或撤掉它，已进包的说明就恢复，手填项不动。`-Hold none` 清掉本版名单（上一版接过来的也不扣），本轮也不自动保留。
- 「说明」类用 `-Note` 手写，只写这一版要用户动手的事，每条 `-Note` 配一条英文 `-NoteEn`（顺序一样）；重新汇总时留着。`-MinAutoMas` 不给就沿用上一版的，`none` 表示没有要求；它只进第一行机读注释，公告正文不写。构建号是 `0.N.0` 的版本，`min_automas` 至少要 `5.9.0-beta.1`：AUTO-MAS 5.8.0 及以前开机前按 `Pkg.BuildId=mas-N` 查内测包版本，认不出 `0.N.0` 就拦住开机，低了汇总和预检都会停。
- 换包布局时，用 `-MinUpdater v0.53.0` 指定能安装新包的最低 ModAVD 版本（可省略 `v`）。低于这个版本的用户要先升到指定版本。`-MinUpdater none` 表示不设下限。发只带新引擎的 Windows 整包时，加 `-NextOnly`；此时 `-MinUpdater` 必须指向已经正式发布（非预发布）的双引擎 Windows 整包。两项分别写入 `changelog.json` 本版条目和首行机读注释的顶层字段 `min_updater`、`next_only`。每次汇总只写本次指定的限制，没给的或设为 `none` 的就省略，重跑也不保留。
- 写出来的是 `changelog.json` 最前面本版那一条，`{"version": "v0.42.0", "build": "0.42.0", "min_automas": "5.9.0-beta.1", "changes": {"修复": ["…"]}, "changes_en": {"Fixed": ["…"]}}`（0.41 及以前的条目是 `"build": 41` 这样的整数，照旧留着；0.43 及以前的条目没有 `changes_en`，也照旧留着，只有要发的这一版必须有），重跑会整条换掉。英文分类是 New、Changed、Fixed、Removed、Notes，和中文一一对应、条数一样。`changes_en` 不进机读注释。第一行机读注释从本版往前带 `changelog.json` 的条目，给 AUTO-MAS 跳版本时合并显示：最多 10 版，整行不超过 8000 字，放不下的旧版自动不带；只有本版一条就超过 8000 字时预检才停。

公告里除了「更新内容」只有开头一行：基于的上游版本、各组件的版本（本版重新打包的会标出来）和文档站的链接。分隔行以下、下载表之前是英文的「What's new」：同样意思的开头一行和同样分类的英文条目。它只在 GitHub 的发布页上，不同步到 Mirror 酱，也不算进 4000 字。怎么更新、已知问题、回归怎么测的都不写进公告；这一版有要用户动手的事，用 `-Note` 写成一条「说明」。

管理器、截图库、输入法、KernelSU 模块这一版重新发了（上次发布以后 main 有新提交），版本号就取这一版 ModAVD 的版本号，没新提交的不动；还没打 tag 的组件版本号对不上，预检就停。冻结时由 `chain-components.ps1` 改版本号（见下面「冻结：组件版本」）。管理器、截图库、输入法自己仓库的 Release 说明也不手写，在组件的发版分支上生成：

```powershell
python -I tools/pubrel/release_tools.py component-notes --component manager --version 0.41.1 --sums release/0.41.1.SHA256SUMS.txt --notes-output release/0.41.1.md
```

`--component` 是 `manager`、`extras` 或 `ime`；生成的是中英各一句「随 ModAVD 0.41.1 发布」加校验表。

汇总完先看公告长度，不用 SDK、不打包：

```powershell
python -I tools/pubrel/release_tools.py notes-budget --build 0.42 --version 0.42.0 [--sdk <SDK 根目录>]
```

报出机读行（限 8000 字，从本版往前带 `changelog.json` 的改动，最多 10 版，放不下的旧版自动不带）和分隔行以上的公告（限 4000 字）各多长；超了就报错并说该删哪里，过了 90% 会提醒。没给 `--sdk` 时上游版本按 `99.99.99` 估，比真的多一两个字。`release.ps1` 的预检用同一个算法再查一遍，超了在打包之前就停。

再检查本次 NOTICE、组件来源和许可证；在测试机上跑发版前回归（[ModAVDE2E](https://github.com/ModAVD/ModAVDE2E)），结果自己留着，不进公告。

```powershell
pwsh -NoProfile -File tools/pubrel/release.ps1 -Build 0.42 -Version 0.42.0 -Sdk <SDK 根目录> -Manager <含 InstallerX 部署支持的 ModAVDManager-<版本>-win-x64.zip> -ImeApk <下载的 modavd-ime.apk> -InstallerApk <下载的 InstallerX-Revived-online-26.09.apk> -InstallerRepo <InstallerX-Revived 源码克隆> -ExtrasDll <下载的 modavd_extras.dll> -MumuShim <下载的 external_renderer_ipc.dll> -CommunityManager latest
```

从 0.53.0 起，`release-chain.ps1` 默认另取 `-CommunityFlutter latest`；`release.ps1` 单独运行时要显式加这个参数。它与 `-CommunityManager latest` 可同时给，互不依赖。`latest` 用 `gh` 取 [ModAVD-FlutterUI](https://github.com/ModAVD/ModAVD-FlutterUI/releases) 最新的非草稿 Release（含预发布），不和整包对版本、不运行；也可给本地 `ModAVD-FlutterUI-<版本>-win-x64.zip`（本地按 `v<版本>` 记源码 tag），空串关闭。发布了 `SHA256SUMS.txt` 就必须同时取到和核过，没发布则自算 SHA-256。本地输入把校验表放在 ZIP 旁。实际 tag、ZIP、校验表和逐文件哈希进入复用指纹；预检和 `snapshot.json` 的 `own.community_flutter` 列出实取内容，组包和 `verify-zip` 复核。

仅收 `ModAVD-FlutterUI(beta).exe`（原 `ModAVD.exe`）、`ui/flutter/` 和 `LICENSES/ModAVD-FlutterUI-NOTICE.txt`，不替换官方程序和 CLI。不管能不能用：不查字体许可、不查主程序名，也不核对运行文件的内容，ZIP 里只要有 `ModAVD.exe`、`NOTICE` 和 `ui/flutter/` 就整份带上，它自己的许可文本随 `ui/flutter/` 保留。只拒绝不安全的路径、大小写冲突和链接。取不到或核不过只警告，整项不带；已确定来源的文件若随后变化则须重新选取，不能沿用旧指纹。

默认只生成本地产物和隐私报告，输出 `<TempRoot>\pubrel\0.42.0-v0.42.0`。

管理器、输入法、截图库、执行桥源码和随包脚本都取公开仓库：管理器、输入法和截图库用各自 Release 的附件（管理器、截图库还没打 tag 时见下面一节），
随包脚本、执行桥源码和启动预读源码取发版克隆（`-Repository`，默认就是这份工具所在的克隆）当前提交的 `package/`、`bridge/`、`prefetch/`。
发版前先把发版克隆更新到 ModAVD 的发版分支 `release/<X>.<Y>`（版本号的前两位，比如 0.41.x 是 `release/0.41`；见 [RELEASING.md](../../RELEASING.md)「发版分支」），`ManagerRepo`、`ImeRepo`、`ExtrasRepo` 三个克隆 `git fetch upstream --tags`。

### 发版链（release-chain.ps1）

从改组件版本号到开好 ModAVD 的发版 PR 是一条命令（[#354](https://github.com/ModAVD/ModAVD/issues/354)）：

```powershell
pwsh -NoProfile -File tools/pubrel/release-chain.ps1 -Build 0.47 [-Version 0.47.0] [-Sdk <SDK 根目录>] [-Note … -NoteEn …] [-Hold <仓库>:<文件名>,…] [-Unhold <仓库>:<文件名>,…] [-IssuesFile <清单片段.psd1>] [-KeepIncoming <主题,…>] [-Until <阶段>] [-WaitCi] [-DryRun]
```

`-KeepIncoming` 原样传给 `release.ps1`：`incoming/` 里已经合进来、但这一版没收进补丁系列的主题（它改的那套引擎这次不重编），留在 `incoming/` 等下次重编。不给时组包遇到这种主题会停下。给了就先检查已有的发版 worktree；还没建时，取回上游更新后再检查准备从它建树的提交（`-NoFetch` 直接用本地记录），旧分支的工具不支持就停在预检，先同步 `tools/pubrel/` 的配套脚本再跑。

第 4 步核对本包实际带入的补丁组：双引擎包包括已导出的经典和 WindowOnly 组，以及随包的新引擎快照和独立窗口源码锁所选组；仅新引擎包只认后两种。窗口锁明确沿用的旧组也算，同一已登记组只核一次。作者加标题的兜底命中另列在 `logs/incoming-author-subject.json`。无法对上时，第 4 步会按补丁路径提示可能的当版登记组；没有足够证据就请人工看路径。对仅新引擎包，只有整个主题都能在未随包的经典组里按标题和补丁 ID 对上、且随包组没有匹配时才自动保留；无法确认归属、只收了一部分或重复匹配仍会停下。发版链在汇总前按本包输入核对这份清单；关联更新说明或 Refs 工单的主题，必须显式加 `-KeepIncoming` 再跑。其它自动保留项和手填项一同传给公告、组包和关单计划。直接组包时，关联说明的经典主题也须在汇总和组包时使用同一份 `-KeepIncoming`。原片段消失且 Git 无法追溯改名时，两条路线都会停下，要求显式保留主题；请核对重写后的说明，对仍描述未发修复的片段在汇总时另用 `-Hold ModAVD:<文件名>`。

只改了这些主题（可以带更新说明、文档和不进包的测试）的 PR，更新说明即使后来改过文件名也自动留到下一版。PR 正文用 `Refs ModAVD/ModAVD#编号` 指明的工单（也认行内的 `Refs` 和用逗号、顿号分开的多个完整编号）记成 `hold`，即使别的修复已经发了也不评论、不关，留着 `0-pending-release`，下一版再核。时间线上顺手提到的不算；要例外用 `-IssuesFile` 明确指定。

按阶段做，前一步没过就停；照提示处理以后再跑同一条命令，做过的认出来跳过（状态在 `<WorkRoot>\chain-state.json`，默认 `<TempRoot>\rel-<版本>`；每一步都按 GitHub 和磁盘上的实际情况再核一遍）。`-Until <阶段>` 做完那一阶段就停。

| 阶段 | 做什么 |
| --- | --- |
| `components` | `chain-components.ps1 -Apply -Yes`（下一节）：改版本号、照 ModAVD main 同步共享脚本、开 PR；再跑时接着用上次的提交、不重开 PR |
| `merge-prep` | 合并提交合这些 PR（`gh pr merge --merge --match-head-commit`）。发版链自己开的 PR 默认不等检查、开了就合（每个 PR 等 Windows CI 要 10–15 分钟）；加 `-WaitCi` 才等检查都过了再合，有没过的就停，等的时候有人已经合了就不再等。被权限或规则拦下就停，把命令交给人 |
| `artifacts` | 每个这一版重发的组件出产物：管理器在发版分支头上本机 `build.ps1` + `mkzip`；截图库取那个提交的 `ci.yml`（`windows-libs` 产物，Linux、macOS 库的哈希从 posix 两个任务的日志取），要的任务没成功就 `gh run rerun --failed` 一次，还不行停下说是哪个任务（macOS 排不到编译机时可以 `-SkipExtrasAsset libmodavd_extras.dylib`，这一版不带它，清单写进 `SkipAssets`）；输入法用本机配置 `ImeKeyStore`、`ImeKeyAlias`、`ImeKeyPassFile` 调 `release-local.ps1 -SignOnly` 正式签名，没配就停。发版分支头上的 `release/<版本>.SHA256SUMS.txt` 和这次的产物不一样（或还没有）就在发版分支头上开 `release-files/<版本>` 写校验表和 `component-notes` 的说明、同步共享脚本，开 PR、合（同 `merge-prep`，`-WaitCi` 才等检查）。之后只改了 `release/` 的提交，产物沿用 |
| `changelog` | 在 `<WorkRoot>\ModAVD`（ModAVD 的 worktree，分支 `release-prep/<版本>`，从 upstream 的 `release/<X>.<Y>`，没有就从 main 头）跑 `collect-changelog.ps1`；输入法重签了就把哈希钉进 `config/components.SHA256SUMS.txt`；提交 |
| `package` | 先核对桌面源码提交、APK 文件名和哈希；带新引擎、没给 `-KernelsuNextDir`、管理器钉的模块又还没公开发布时，取齐管理器清单所列的 KernelSU 文件（见「带 `-NextEngine` 时」）；再用这个 worktree 的 `release.ps1` 打包，输出 `<WorkRoot>\package\<构建>-v<版本>`。输入（worktree 里 `package/`、`bridge/`、`prefetch/`、`scripts/`、`tools/pubrel/` 的树、组件发版分支头和 tag、各产物、SDK 的 `build-info.json` 和 `emulator/` 下所有文件的哈希、私有隐私规则文件的哈希、带没带新引擎和它成品 ZIP 与清单 JSON 的 SHA-256、给了或取到本地的清单内 KernelSU 文件的哈希、`patches/series.json` 的 `next/` 组（目录、仓库、基线提交、补丁数、回放后的树）、经典引擎成品里有没有窗口程序 `fishtank.exe` 和它的实际 SHA-256、许可证包 `LICENSES\` 下所有文件的内容、源码基准的 `SHA256SUMS-sources.txt`、社区版管理器）记成指纹：没变就不重打，任何一项变了（比如组件发版分支上改了更新说明，或者换了新引擎的成品、改了它的补丁计划）就重打，后面跟着重拼。续跑会核对本轮组包或发版提交留下的文件和 Git 状态，停下填占位符时允许编辑 `patches/BASE.md`。其他未提交改动会阻止沿用和重打。打包后补说明时，先核对本轮产物，再核对汇总提交；即使先停在 `-Until changelog`，续跑也会按新说明重打。真要沿用旧包时，带新引擎的还会拿成品清单和当前 `patches/series.json` 的 `next/` 组再对一遍（和打包时同一个校验），对不上就不沿用、重打并说明原因。`-NextEngine` 和 `-NextEngineManifest` 只给一个、或给了的路径不在，在这里之前就停 |
| `replay` | 本机配置 `SrcRoot` 下没有 remote 的源码仓库：经典三个（`qemu`、`gfxstream`、`crashpad`）新补丁目录从基准 `git am`，沿用的指上一版分支头；打 `v<版本>`；逐提交核树（对 `EmuSrc` 里编译时的提交）、最后的树、`Co-authored-by`、超过 100 MB 的文件。回放仓库里检出和 `git am` 一律带 `-c core.autocrlf=false`，检出后换行和索引不一致的文件按 HEAD 重写，不受这台机器的 `core.autocrlf` 影响。带新引擎时，按 `patches/series.json` 的 `next/` 组分别回放 goldfish、QEMU 11 及已声明的 gfxstream。补丁取自发版 worktree 的 `patches/next/`（组包只导出经典三组）。每组都核补丁数、逐提交的树和最终树。QEMU 11 通过核对后才更新分支和标签（见下文） |
| `issues` | 带 `0-pending-release` 的 issue 逐个从时间线找修它的、已合的 PR（ModAVD 和四个组件仓库，按来源和目标分支排除合到对应版本线的 `release-prep/<版本>`、`release-files/<版本>` 及后者的编号重试，也认旧版 `rel/<版本>`，不看标题），找不到就在新补丁目录的提交说明里找 `ModAVD/ModAVD#N`（`patches/next/*` 也扫，目录上一版就有时只扫新增的补丁）；都找不到就停，写进 `-IssuesFile`（`@{ Issues = @( @{ Issue = 431; Prs = @(); Kind = 'keep'; Note = '…' } ) }`）再跑。写发布清单 `<WorkRoot>\publish-<版本>.psd1` |
| `release-commit` | 打包带出的改动（`manifests/`、收录的 `incoming/`）一个提交；补丁系列、`BASE.md`、`release/<版本>.*`（含 `release-pr.ps1` 生成的 `issues.json`）一个提交。`BASE.md` 里有「发布前填写」就停：在 worktree 里写好（不用提交）再跑，写过的不会被盖掉 |
| `pr` | 推 `release-prep/<版本>` 到 fork（只快进），开 PR 进 `release/<X>.<Y>`（标签 `enhancement`），正文私有规则扫过才发；PR 号写进清单。开 PR 时不写 `Reviewed-Head`：回归过了加 `-ReviewedHead <PR 的头>` 再跑一次，它等于现在的头才写进清单（`ReviewedHead`）和正文；之后头变了（重打包、改了提交），再跑时旧的标记作废、正文里那一行换成一句作废说明，要按新包重新回归再标。PR 开着再跑只动这一行，正文里人写的不动。发版 PR 已经先合了、合的头就是 `-ReviewedHead`：只把它写进清单，照常做完。upstream 的 `release/<X>.<Y>` 按全名单独取（临时检出的 fetch 规则可能只取 `main`），确实没有才在 main 头上建 |

同一版还没发布、经典引擎用不同提交重编时，更新 SDK（含 `build-info.json`）再跑原命令。发版链认出这一版旧的补丁目录，只撤回上一次候选实际写入的补丁和 `BASE.md`、`series.json` 差异，追加一个提交后按原发版分支的补丁记录重新导出。其他合入的改动、旧的已发目录和历史都不动；遇到同处手改、工作树不干净或已发布的构建就停，不能用这条路覆盖。新生成的补丁说明和许可证仍要核对、填好。

不发 Release、不打 tag、不推 upstream；之后是回归、回归过了加 `-ReviewedHead` 再跑一次、合发版 PR、维护者跑发布脚本（`-PlanFile <WorkRoot>\publish-<版本>.psd1`）。

试跑：`-DryRun` 什么都不离开本机（不推、不开 PR、不合、不改 GitHub，要做的打出来），产物照样本机编、签名、下载 CI 产物来核对，worktree、打包、源码仓库回放照做。拿已经发过的版本试，要给本机副本：仓库副本去掉那一版的 tag（`-Repository` 和各 `-…Repo` 指过去，`-NoFetch` 不让 upstream 的 tag 回来），`-SrcRoot` 指去掉了那一版分支的源码仓库副本，`-ModavdBase` 给发版 worktree 的起点，`-IssueNumbers` 给要核的 issue。

#### 带新引擎时（`-NextEngine`、`-NextEngineManifest`）

- `release.ps1` 和 `release-chain.ps1` 可用 `-NextBridgeSo`、`-NextGateSo` 传入新引擎的 `libmodavd_bridge.so` 和 `libmodavd_gate_next.so`。只与 `-NextEngine` 一起用，两个已有文件要作为一对提供；不传两个参数时，带新引擎的包会读本机配置中的 `NextBridgeSo` 和 `NextGateSo`。参数和配置都没有这对文件时不带桥，也不借经典桥的库。临时不带双库用 `-NoNextBridge`（忽略本机配置，不和显式双库参数同用）。发版链会自动 Hold 相应更新片段；直接跑 `release.ps1` 前先跑 `collect-changelog.ps1 -NoNextBridge`，以免发布说明和包不一致。
- 组包按[新引擎双库的哈希清单](../gate/README.md#新引擎双库的哈希清单)核对发版源码和配套管理器提交中的记录，再放进 `sdk/emulator/engine-next/bridge-next/`。文件随包不代表任何实例已启用执行桥。

- `SrcRoot` 下的 `goldfish` 和 `qemu11` 都要是没有 remote 的完整克隆，事先备好公开基线提交。`NextSrc` 是构建时的源码树，只在带新引擎时需要。每个仓库最多一组，未知组、仓库路径不符或同仓库多组都会报错。
- `next/goldfish/<目录>` 对应 `NextSrc/hardware/generic/goldfish`。首次或换目录时从 `base` 打整组；沿用目录时从上一版分支头接着打新增的补丁（跨次版本也一样）。分支 `release/<X>.<Y>`，标签 `v<版本>`。
- `next/qemu/<目录>` 对应 `NextSrc/third_party/qemu`。QEMU 11 从 `base` 打整组，在 `ModAVDQemu` 用 `next/release/<X>.<Y>` 和 `next-v<版本>`，不改默认分支。没有这一组的旧版仍直接指向上游提交。未声明 gfxstream 组时只记其上游提交，不建回放仓库。

仅在声明 `next/gfxstream/<目录>` 时，发版链才要求 `SrcRoot/gfxstream-next` 是含公开基线、没有 remote 的完整克隆；逐提交核对构建树后，在 `ModAVD/ModAVDGfxstream` 使用独立于 Classic 的 `next/release/<X>.<Y>` 和 `next-v<版本>`。
- 构建清单的 `upstream` 和 `BASE.md` 新引擎版本表的 QEMU 列都记公开基线。各组实际构建用的 `head` 和 `tree` 记在 `groups`；发版回放产生的提交号可以不同，所以按构建清单的 `head` 在 `NextSrc` 逐提交比树。
- 新引擎单独记版本。只重编新引擎时，`-Build` 仍给经典引擎的构建号，`build-next.ps1 -Version` 给这一版的整包版本。`BASE.md` 新引擎版本表按「编成品的版本」查找，新编时在表头下加一行。沿用旧成品时，标记版本和成品 SHA-256 要和原行一致，历史行保持原样。补丁系列变了就得重编。
- 发布清单（`Write-Plan`）里，`Sources` 首次发布的仓库记 `New`（`Prev` 为空）。QEMU 11 单列 `Branch`、`Tag`，有上一版时记 `PrevBranch` 和 `Prev`；有补丁时 `Dir` 是补丁目录，`Head` 是发版回放头，只有旧版无补丁时才记 `Upstream = true`、`Dir` 为空。其他键：`NextEngine = @{ Version; Sha256 }`（版本是标记里的，可能是沿用的旧版本）；`Window = @{ Sha256 }`（包里带 `fishtank.exe` 时）。

#### 只编窗口时（`build-sdk.ps1 -WindowOnly`）

- SDK 快照的 `window_build` 记窗口程序为哪个版本编的、精简检出的清单（`omitted` 列出精简检出里没有的项目），以及每个比经典构建头前进了的源码仓库一组 `window/<qemu|gfxstream|crashpad>/<版本>`：基准和经典组相同，补丁是经典那一批加上窗口新加的；新头必须建在经典构建头之上。没动的仓库沿用经典目录。
- 预检核对：经典记录不能来自精简检出（经典引擎只能在完整检出里编，完整构建的快照在精简检出里第一步就停）；发版克隆的 `BASE.md` 已经有「窗口程序」一节（发过单独编的窗口程序）以后，没有 `window_build` 的 SDK 一律拒绝，免得把经典 SDK 自带的旧 `fishtank.exe` 打进包；沿用以前编的窗口 SDK（`window_build` 的版本早于这一版）时，它的 `fishtank.exe` 要和最近发出去的窗口程序（「窗口程序」表的第一行）是同一个，用 `-Sdk` 选了更旧的那份会停；`window_build` 的版本不晚于整包版本；`window/` 组的目录、基准和精简清单里的头对得上；SDK 里的 `fishtank.exe` 就是记录的那个。
- 导出补丁时 `window/` 组和经典组一样进 `patches/` 和 `series.json`（`logs/patch-dirs.json` 的键是 `window:<仓库>`），`BASE.md` 的目录表和说明各加一行（说明写出前面多少个和哪个目录是同一批），并在「窗口程序」一节的版本表里加一行（窗口版本、各仓库的目录、`fishtank.exe` 的 SHA-256）；经典版本表里 0.53.0 那一行记上「0.N.P 相同」。源码清单 `manifest-<构建>.xml` 只描述经典引擎。
- 回放在同一个 `SrcRoot` 回放仓库里建 `window/release/<X>.<Y>`、打 `window-v<版本>`：新目录从基准打整组，上一版发过的目录指上一版 `window/release` 的头，逐提交比树。发布清单的 `Sources` 多一条 `<仓库>-window`，带 `Branch`、`Tag`，首次 `New`，以后 `PrevBranch` 和 `Prev`。找 issue 时只看窗口组里经典组和以前的窗口组都没有的补丁（按 `git patch-id` 比，重排、rebase 过也不漏）。

离线回放只验证补丁和发版工具，不能代替正式发布前的预检。用实际的 Windows 构建产物组包后，把这一版的发布清单交给维护者的发布脚本跑 `-CheckOnly`。另用同一份候选包核对管理器和引擎的配合，见[新引擎的内存测量](../build/next/README.md#做同机对照前)。

### 冻结：组件版本（chain-components.ps1）

```powershell
pwsh -NoProfile -File tools/pubrel/chain-components.ps1 -Build 0.45          # 只打印：每个组件上次发布的 tag、main 上之后的提交（最多 10 条标题）、这一版重发还是沿用、要做的改动
pwsh -NoProfile -File tools/pubrel/chain-components.ps1 -Build 0.45 -Apply   # 照做（先确认一次，-Yes 不停）
```

- 表的最后多一行只读的应用列表桌面：`config/launcher.json` 固定的版本和提交，以及 `-LauncherRepo`（或本机配置 `LauncherRepo`）里 `origin/main` 比固定提交多几个提交（不 fetch；没有克隆、读不到就照实写）。它有自己的版本序列、不在这里改，也不挡这一步。
- 版本号按上面「版本号」一节算，`-Version` 可以覆盖。组件克隆取 `-ManagerRepo`、`-ExtrasRepo`、`-ImeRepo`、`-KernelsuRepo` 或本机配置，先 `git fetch upstream --tags`（`-NoFetch` 不取）。
- 上次发布（组件仓库最大的 `vX.Y.Z` tag；KernelSU 取管理器 main 钉的 ModAVDKernelSU 标签里最新的一个）以后 `upstream/main` 有新提交（合并提交不算）的就重发，没有就沿用。只改文档、CI 的提交也算：维护者要的就是「main 有新提交就跟着发」，表里列着标题，看一眼。
- 管理器、截图库、输入法：`release/<X>.<Y>` 没有就在 main 头上建（`gh api`）；落后 main 时不快进（组织仓库的 `release/*` 规则只许经 PR 改），由改版本号的 PR 从 main 头开、带上 main 的新提交，这个 PR 用合并提交合（`gh pr merge --merge`），别 squash；在 `<WorkRoot>\<仓库>`（默认 `<TempRoot>\chain-<版本>`）开 worktree，分支 `release-prep/<版本>` 从 main 头，改版本号（`internal/buildinfo/buildinfo.go`、`CMakeLists.txt`、`ime/AndroidManifest.xml` 的 `versionName` 和 `versionCode = M*10000+N*100+P`），提交，推到 fork（`origin`），开 PR 进 `release/<X>.<Y>`（标签 `enhancement`，正文 `Refs ModAVD/ModAVD#341`）。发版分支已经是这一版版本号的跳过；分支上有 main 没有的提交、版本号又不对的停下，人工处理。
- ModAVDKernelSU 的 main 有新提交时，分别看 `targets.json` 的两个目标。哪一个同时钉了 `lkm_size` 和 `lkm_sha256`，就在管理器的准备提交里改它在 `internal/kernelsu/profile.go` 的大小、SHA-256 和发布地址。经典目标改 `OfficialLKM*` 常量，`a17-api37-6.12` 只改 `WindowsX64API37Profile` 的 `kernelsu.ko`。没钉的目标保留原值。新引擎目标钉了值，但 KernelSU 版本或 KMI 和管理器不符时会停。任一目标更新，管理器就跟着重发，发布脚本在 ModAVDKernelSU 的 main 头打 `v<版本>`，由它的 `release.yml` 编译、核对已钉的模块并出草稿。
- 改完版本号以后的合 PR、组件产物和校验表、汇总、打包、发版 PR 由 `release-chain.ps1` 接着做（上一节），它第一步就跑这个脚本。组件 PR 照 ModAVD main 带上共享脚本（`scripts/privacy.py`，`release_tools.py chain-sync`），组件 CI 的「Shared scripts are ModAVD's」不会因为它们挂。再跑一次时，上次留下的 `release-prep/<版本>` 提交接着用，已经开着的 PR 不重开。
- 判断逻辑在 `release_tools.py` 的 `chain-plan`（JSON）、改文件在 `chain-edit`，单测在 `test_release.py` 的 `ChainRelease`。

预检（`release.ps1` 第一步）另外打一张组件版本表，给人看一眼：模拟器这一版的构建和上一版的、经典引擎各仓库比上一版构建清单多出的提交（重编看 SDK 快照里的实际提交；沿用时才看本机配置 `AospParkBranches` 的停放分支，提醒是否有改动值得重编）；每个组件这一版带的 tag、仓库最新的发布、`upstream/main` 上包里没有的提交和 `changelog.d`（有新提交却沿用旧版本的标出来）。只有版本号不合规才停：第二位的规矩、ModAVD 的 `v<版本>` 已经有了、组件带的比它仓库最新发布的旧、要新打的组件 tag 已经有了。

### 组件还没打 tag 时

管理器和截图库不用先发版。它们的发版准备提交（版本号、`release/<版本>.md`、`release/<版本>.SHA256SUMS.txt`）合进各自仓库的
`release/<X>.<Y>`（这一版 ModAVD 版本号的前两位）以后就能打包：

- `v<版本>` 的 tag 在，就按 tag 核对，和以前一样。
- tag 不在，取那个仓库 `upstream` 的 `release/<X>.<Y>` 的头（先 `git fetch upstream`）：那个提交的版本号要是这一版
  （管理器看 `internal/buildinfo/buildinfo.go`，截图库看 `CMakeLists.txt`），给进来的文件要和那个提交上的
  `release/<版本>.SHA256SUMS.txt` 对上。预检和组包的输出里写着「NOT TAGGED YET」和取的提交。
- `-Manager` 给本机从那个提交编的包（ModAVDManager 的 `build.ps1` 加 `mkzip`，同一份源码编出的字节相同）；
  `-ExtrasDll`、`-MumuShim` 给那个提交的 CI 产物 `windows-libs` 里的两个 DLL（换一个 MSVC 编出的字节就不同，本机编的对不上）。
- 包里记的是版本号和提交，`SOURCES.txt` 和 `modavd-src.tar.xz` 打没打 tag 都一样。回归用的就是这个输出；
  发布时先把 tag 打在记下的提交上，不重新打包。
- `-DraftRelease` 只收组件都打了 tag 的包。

输入法要本机正式签名：签好的 APK 和发版分支上的 `release/<版本>.SHA256SUMS.txt` 对上就能打包，tag 和草稿由发布脚本在「发」之前做（用同一份 APK 建草稿、跑它的 `verify-release.yml`），不用先单独公开发布。

经典引擎仍在启用 KernelSU 时在线下载可选模块。整包只在 `snapshot.json` 的 `own.kernelsu` 记录这个模块的钉值和源码提交。

带 `-NextEngine` 时，每个整包都把 `ksuinit`、`ksud`、`kernelsu.ko` 放进 `sdk\emulator\engine-next\kernelsu\<版本>\<KMI>\`（目前是 `3.3.2\android16-6.12`）。管理器在开机前校验这三个文件。只有管理器清单还列了 `manager.apk` 时，整包才在同一目录附带官方 KernelSU 管理应用。该应用只在用户打开「允许给应用 root」时校验并装进实例，不联网下载。

- 预检和组包按管理器 ZIP 对应的提交，用 `git show` 读 `WindowsX64API37Profile`。只解析字面量和 `nextURL + "…"` 这类表达式，无需执行检出里的代码，也不用另存一份哈希。只接受上述三件（如管理器 v0.52.0）或加上 `manager.apk` 的四件清单；未知项、重复项或角色不符就停。先更新发版工具，再更新管理器，旧工具不认识第四件。
- 两个 PowerShell 入口都收 `-KernelsuNextDir`，目录下直接放清单里的同名文件，给了就不联网取。发版链先检查三件共用文件；选定管理器 ZIP 后，按对应清单核齐。清单没列的 APK 即使在目录里，也不计入指纹、不打进包。不给目录时，`release.ps1` 按各自的 `DownloadURL` 把缺的文件下载到 `<OutputRoot>\kernelsu-next-cache\<SHA-256>\`。每次使用都核大小和 SHA-256，本地文件或缓存不对就停，缓存损坏时先移走出错的文件再试。
- 管理器钉的模块是这一版才发的 ModAVDKernelSU tag 时，它的 Release 要到「发」才公开，打包时那个地址还取不到。`release-chain.ps1` 在 `package` 这一步自己取齐清单内的文件，放进 `<WorkRoot>\artifacts\kernelsu-next-<模块哈希前 12 位>\`，当成 `-KernelsuNextDir` 用：这个 tag 已经有草稿就取草稿的附件；没有就取 ModAVDKernelSU main 上那个提交手动触发的 `build-ksu-lkm.yml`（产物 `verified-ksu-lkm-a17-api37-6.12`，`targets.json` 钉了的目标才出），没有带这个产物的运行就触发一次、等它跑完（试跑不触发，停下说明）；`ksuinit`、`ksud` 和清单列出时的 `manager.apk` 取上游的 Release。清单内所有文件的大小和 SHA-256 都和管理器的清单一致才用，对不上就停。模块已经公开发布、或者管理器用的还是上游模块时不走这一段。直接跑 `release.ps1` 遇到这种情况，要自己用 `-KernelsuNextDir` 给：模块的附件名是 `a17-api37-6.12_kernelsu-v3.3.2_kernelsu.ko`，改名成 `kernelsu.ko`，和上游两个程序放在一起；仅在清单列出时，把官方管理应用改名为 `manager.apk` 放在同一目录。
- `own.kernelsu_next` 记 `version`、`kmi`、`directory` 和按包内文件名索引的 `files`。每个文件都记 `name`、`size`、`sha256`、`repo`、`tag`、`asset`、`url`，本地提供时也记清单里的出处。自编模块另记 `own.kernelsu_next_module`。两个 ModAVDKernelSU 模块各按自己的 tag 核对 `-KernelsuRepo` 的提交和钉值，整包版本的标签还没打时取 `upstream/main` 头的 `targets.json`。发布清单的 `Components.kernelsu` 只能写一个版本，取两个 ModAVDKernelSU 版本里较新的一个。
- 组包把 `config/notice-kernelsu-next.*` 加进两份 NOTICE。只有清单包含 APK 时，才追加 `config/notice-kernelsu-manager.*`。`SOURCES.txt` 也只列随包文件的出处。[KernelSU v3.3.2](https://github.com/tiann/KernelSU/blob/v3.3.2/docs/README.md#license) 的模块用 GPL-2.0-only，两个程序和官方管理应用用 GPL-3.0-or-later。`LICENSES/GPL-3.0.txt` 沿用审核过的许可证包，里面缺 `LICENSES/GPL-2.0-only.txt` 时从记下的 ModAVDKernelSU 提交取（模块仍用上游版时按经典钉值找提交）。两份全文都按 LF 换行核 SHA-256。出处列上游标签，自编模块另列 ModAVDKernelSU 标签和 `patches/`。组包和 `verify-zip` 都按管理器提交复核包内文件，检查两份 NOTICE 和许可证全文，ZIP 再和组包目录逐文件核对。发版链沿用带新引擎的旧包时也会重跑 `verify-zip`。

| 参数 | 用途 |
| --- | --- |
| `-Build` / `-Sdk` | 必填，构建号 `0.N`（0.42 起；旧构建 `masNN`，mas32 及更早的只能重新打包）、SDK 根目录；检查 `Pkg.BuildId`（`0.N.0` 或 `mas-NN`），`Pkg.Revision` 记为上游版本 |
| `-NextEngine` / `-NextEngineManifest` | 可选的新引擎成品 ZIP 和它的构建清单 JSON（`build-next-manifest.json`），两个一起给或者都不给，给了的路径必须存在。给了就核对大小、SHA-256、清单是 `schema` 2、`upstream` 里 QEMU 和 gfxstream 的提交号、没有 `android.exe`、不是对照构建（`stockOnly`）、每组都回放过（`replayed`）、补丁系列和本仓库 `patches/series.json` 的 `next/` 组一致、标记文件的版本和哈希（版本等于整包版本是新编的；小于整包版本是沿用，要能在 `BASE.md` 新引擎版本表里找到编成品的版本和成品 SHA-256，补丁系列变了不能沿用；大于整包版本被拒），放进 `sdk\emulator\engine-next\`，并在清单里记下版本、基线提交、上游提交和补丁系列。发过新引擎以后每一版都要带：预检看到上一版 `BASE.md` 的新引擎版本表里有行、这一版却没给，就报错停下（增量更新按文件清单走，不带会删掉用户电脑上的新引擎），没有跳过的开关 |
| `-Version` | 公开版本号 `X.Y.Z`，要比 `changelog.json` 里已有的都新；不给就按上一版算（见「版本号」）。输出目录 `<构建号>-v<版本>`（`0.42.0-v0.42.0`、`mas40-v0.41.0`）。给了就不再用 `-Patch` |
| `-MinorReason` | 可选，提升次版本号的理由（Python 用 `--minor-reason`）。只含空白视为没给。打包时打印理由并写进 `snapshot.json` 的 `minor_reason`，发布说明不变。发版链重跑时沿用相同的理由，改了理由会重新打包 |
| `-KernelsuNextDir` | 带 `-NextEngine` 时可给，目录下直接放 `ksuinit`、`ksud`、`kernelsu.ko` 和清单列出时的 `manager.apk`，供离线组包 |
| `-KernelsuRepo` | ModAVDKernelSU 的克隆（`KernelsuRepo`）；管理器带 KernelSU 钉值时要有，先 `git fetch upstream --tags` |
| `-MajorReason` | 主版本只进一位、次和修归零时的非空理由，须同时给 `-Version X.0.0`，不与 `-MinorReason` 一起用。记录在本机快照；修改理由会重打包。 |
| `-Patch` | 只给 `masN` 的旧构建用（0.40 及以前的旧规矩）：默认 0，只重新打包时加一，版本变成 `0.<N>.<P>`，输出目录 `<构建号>-pP` |
| `-Changelog` | 默认 `config/changelog.json`；试运行时指向临时副本 |
| `-Snapshot` | 默认读 SDK 的 `build-info.json` |
| `-EmuSrc` | 源码树（`EmuSrc`） |
| `-Baseline` | 源码基准（`Baseline`），见「外部输入」 |
| `-Package` / `-Apk` / `-LauncherRepo` | 已审核的说明和许可证目录（`LicensePackage`）、正式桌面 APK（`LauncherApk`）、桌面源码克隆（`LauncherRepo`） |
| `-ImeApk` | 宿主输入法 APK，放成 `components\modavd-ime.apk`；默认空，即不带。包里每个 APK 都要在 `config/components.SHA256SUMS.txt` 固定 SHA-256：没固定的被拒，固定过的漏带或内容不同也被拒（漏带会让增量更新删掉用户机器上的文件）。预检还查 NOTICE.txt 里有它的条目。固定文件每行 `<小写 sha256>  components/<文件名>`（两个空格，不分大小写也不能重名；`Get-FileHash` 的输出要先转小写）。固定是全局的：IME 一旦写进去，重新打包 mas35 以前的构建要临时改回。另外要在 `-ImeRepo` 某个 tag 的 `release/<版本>.SHA256SUMS.txt` 里找得到这个 APK（列成 `modavd-ime.apk`），源码包放的就是那个 tag |
| `-InstallerApk` / `-InstallerRepo` | 应用安装器 APK（`InstallerApk`，上游附件 `InstallerX-Revived-online-26.09.apk`），放成 `components\installerx-revived.apk`，SHA-256 固定在 `config/components.SHA256SUMS.txt`（固定了就必须带）；`-InstallerRepo`（本机配置 `InstallerRepo`）是 InstallerX-Revived 源码克隆，带 `-InstallerApk` 时必填。预检核对 tag `26.09` 指向固定提交 `816ea54141c4`、`LICENSES\GPL-3.0.txt` 全文、NOTICE 条目，以及所带 ModAVDManager 提交里包含 `internal/emu/installerx.go`；源码步骤把对应源码归档成 `InstallerX-Revived-26.09-816ea54141c4.tar.xz` 放进源码总包并记入 `SOURCES.txt` 第 7 节 |
| `-ExtrasDll` | ModAVDExtras 的截图库，放成 `extras\modavd_extras.dll`（0.39.0 起；MAA 这类工具从 ModAVD 根目录的 `extras\` 载入它，路径不变）；每个包都带（已发过的文件下一版不能没有，否则增量更新会删掉用户的文件），命令行没给就停。本仓库不钉它，和管理器一样：版本是 `-ExtrasRepo` 的 `upstream/release/<X>.<Y>` 头上 `CMakeLists.txt` 写的（打了 tag `v<版本>` 就认 tag；没取到这个分支时，找校验表列着这个 DLL 的那个 tag），那个提交的 `release/<版本>.SHA256SUMS.txt` 要把这个 DLL 列成 `modavd_extras.dll`，源码包放的就是那个提交。发版分支在时，旧一版的 DLL 对不上就停。DLL 是 LGPL-3.0-or-later：NOTICE 条目在 `config/notice-additions.*`，预检还查许可证包里有 `LICENSES\LGPL-3.0.txt`、`LICENSES\GPL-3.0.txt`（换行统一成 LF 后的 SHA-256 是 `LGPL_TEXTS`）。截图库发新版，本仓库什么都不用改 |
| `-MumuShim` | ModAVDExtras 的 MuMu 兼容外壳，放成 `mumu-shim\shell\sdk\external_renderer_ipc.dll`（单独装的 MAA 只认 MuMu 的截图接口，会到 MuMu 路径下载入 `shell\sdk\external_renderer_ipc.dll`；用户在 MAA 里把 MuMu 路径填成 `<ModAVD 根目录>\mumu-shim`）；和 `-ExtrasDll` 一起，必须给。和截图库同一版：`-ExtrasRepo` 同一个提交的 `release/<版本>.SHA256SUMS.txt` 要把它列成 `external_renderer_ipc.dll`。NOTICE 条目、许可证全文的检查和截图库相同。这是 MAA、MaaFramework 原生支持 ModAVD 以前的过渡办法；以后从包里拿掉时要记得，增量更新会把用户根目录里的这个文件删掉（AUTO-MAS 往同一路径拷的那份也一样） |
| `-ExtrasRepo` | ModAVDExtras 的克隆（`ExtrasRepo`；不带截图库时可以不给）；只读 tag 和 `upstream` 的发版分支，都没取下来就停 |
| `-Manager` | 必填，`ModAVDManager-<版本>-win-x64.zip`：ModAVDManager 的 Release 附件，或者还没打 tag 时从发版分支编的。包和里面的 `ModAVD.exe`、`tools/modavd.exe` 都要和 `-ManagerRepo` 里 tag `v<版本>`（没有 tag 时是发版分支头）的 `release/<版本>.SHA256SUMS.txt` 一致，包里的两个 exe 就取自它；NOTICE 里的 Go 版本取那个提交的 go.mod |
| `-ManagerRepo` / `-ImeRepo` | 两个公开仓库的克隆（`ManagerRepo`、`ImeRepo`；不带输入法时 `-ImeRepo` 可以不给）；管理器读 tag 和 `upstream` 的发版分支，输入法只读 tag，没取下来就停 |
| `-Repository` | ModAVD 的发版克隆，默认是这份工具所在的克隆。随包脚本（`package/`）、执行桥源码（`bridge/`）和启动预读源码（`prefetch/`）取它当前提交，这几处有没提交的改动就停；清单、补丁、Release 说明同步进它 |
| `-OutputRoot` / `-OutputName` | 默认 `<TempRoot>\pubrel`；名称只允许默认名或 `<默认名>-check`。输出根目录和发版克隆都不能在源码树、SDK、本机配置 `ProtectedRoots` 列的目录里，输出根目录也不能在发版克隆里 |
| `-PrivateRules` | 仓库外的私有隐私规则（`PrivateRules`，或环境变量 `MODAVD_PRIVATE_RULES`）；开跑前就查，没有就停 |
| `-PrivacyCache` / `-NoPrivacyCache` | 第 8 步的扫描缓存（`PrivacyCache`；都没给就是 `<OutputRoot>\privacy-cache.json`），只在本机，不能在输出目录和发版克隆里；`-NoPrivacyCache` 全部重扫；带 `-DraftRelease` 的那一轮不读缓存、全部重扫，扫完照样写。见「共享校验与隐私规则」 |
| `-MinFreeGB` | 写之前要求的磁盘空闲，默认 120（`MinFreeGB`） |
| `-Force` | 只重建同名、有匹配所有权标记、没有链接的本脚本输出目录；不会清理别的目录 |
| `-Python` / `-SevenZip` | 指定可执行文件；Python 也可由 `MODAVD_PYTHON` 指定，再是本机配置 `Python`、PATH 里的 `python.exe`；7-Zip 再是本机配置 `SevenZip`、PATH 里的 `7z.exe`、`Program Files\7-Zip` |
| `-DraftRelease` | 全部校验通过后创建 GitHub 草稿（标题 `ModAVD <版本>`，tag 指向 `release/<X>.<Y>`）；上传主包、源码总包、外层校验表这三个附件。有组件还没打 tag 时预检就停 |

### 发版 PR 和 GitHub 上的两个 workflow

打包、私有规则全扫、发布前回归、建草稿传附件照旧在本机；核草稿、关 issue 由 GitHub Actions 做（[#134](https://github.com/ModAVD/ModAVD/issues/134)）。为此发版 PR 要带两样机读的东西，都由 `release-pr.ps1` 从发版清单（维护者本机的 `.psd1`，里面有 `Version`、`Manager`、`Issues`、`ReviewedHead`）生成：

```powershell
# 写 release/<版本>.issues.json，和发版提交一起进发版 PR
pwsh -NoProfile -File tools/pubrel/release-pr.ps1 -PlanFile <清单.psd1> [-Repository <发版克隆>]
# 审过以后把 ReviewedHead 填进清单，给 PR 正文文件写上 Reviewed-Head 那一行，再 gh pr edit <号> --body-file <文件>
pwsh -NoProfile -File tools/pubrel/release-pr.ps1 -PlanFile <清单.psd1> -BodyFile <PR 正文.md>
```

- `release/<版本>.issues.json`：`{"version": "0.42.0", "manager": "0.42.0", "components": {"extras": "0.42.0", "ime": "1.0.0", "kernelsu": "0.42.0"}, "issues": [{"issue": 103, "prs": ["ModAVDManager#54"], "kind": "close", "note": ""}]}`。`components` 来自清单的 `Components = @{ extras = '…'; ime = '…'; kernelsu = '…' }`：这一版带的其它组件的版本（沿用的也写旧版本），修 ModAVDExtras、ModAVDHostIME、ModAVDKernelSU 的 issue 要靠它核。
  `prs` 写「仓库#号」或「仓库@提交」，模拟器源码补丁没有 PR 就留空、在 `note` 写是哪个补丁；`kind` 是 `close`（关掉、附发布链接）、`comment`（已经关了，补一条「已随发布」）、`keep`（评论、不关、去掉待发标签）、`hold`（不评论、不关、保留待发标签）。带 `0-pending-release` 的 issue 都要写进来。格式由 `release_ci.py` 的 `load_issues` 核对，写错了生成时就报。
- PR 正文里单独一行 `Reviewed-Head: <40 位提交>`，正好一行，写审过的那个头。审过以后 PR 又进了提交，就重新审、重新写这一行。

两个 workflow（核对逻辑都在 `release_ci.py`，单测 `test_release_ci.py` 在 `check.yml` 里跑）：

- `verify-release.yml`：建好草稿以后手动触发 `gh workflow run verify-release.yml --repo ModAVD/ModAVD -f version=<版本>`。在 GitHub 的机器上下载草稿的附件、算 SHA-256，核：附件正好是两个 zip 和 `SHA256SUMS.txt`，和发版提交（草稿的目标，要在 `release/<X>.<Y>` 上；tag 已在的要指向它）上的 `release/<版本>.SHA256SUMS.txt` 对上，GitHub 记的摘要也一样；Release 标题和说明（`release/<版本>.md`）对上；合并成这个提交、合进 `release/<X>.<Y>` 的发版 PR 正好一个，正文的 `Reviewed-Head` 是这个 PR 的提交、树和合并提交相同。过了才发布。草稿只有能写仓库内容的令牌看得见，所以下载那个 job 是 `contents: write`，它不检出、不跑仓库里的代码，只用 `gh` 和 `sha256sum`，把哈希交给只读的核对 job。
- `close-released-issues.yml`：网页上点发布（`release: published`）时自动跑，也可以 `gh workflow run close-released-issues.yml --repo ModAVD/ModAVD -f version=<版本>` 重跑。只用 `GITHUB_TOKEN`（`issues: write`，其余只读）。读 tag 所在提交上的 `release/<版本>.issues.json`，逐条核修它的 PR：ModAVDManager 的 PR 合并提交要在 `v<manager>` 这个 tag 里，ModAVDExtras、ModAVDHostIME、ModAVDKernelSU 的要在 `v<components 里它的版本>` 里（这一版沿用旧 tag 的组件，修复不在旧 tag 里就核不过，留到下一版；`components` 没写它就跳过）；ModAVD 的要是发版提交的祖先（GitHub 记的合并提交因为 main 改写过不在 main 上时，改按 main 上标题以「 (#号)」结尾、树相同的那一个提交，不是正好一个就跳过）；ModAVDE2E 合了就算；「仓库@提交」直接核这个提交。都过了的按 `kind` 关掉或评论（评论附发布页链接），去掉 `0-pending-release`；核不过的不动、留着标签，列在 job summary 里，下一版再核。重跑只做还没做的：评论里已经有发布链接的不再评论，关或评论失败的不去标签。发布时触发的是 tag 所在提交上的这个文件：发版分支在它合进 main 以前切的，发布时不会跑，要手动触发。

推三个源码仓库（ModAVDQemu、ModAVDGfxstream、ModAVDCrashpad）的 `release/<X>.<Y>` 和 tag、换默认分支要能跨仓库写的凭据，还没上 CI，照旧在本机做。

产物（以 `0.33.0` 为例）：

- 主包 `ModAVD-0.33.0-win-x64.zip`，**没有外层文件夹**，包根就是 ModAVD 根目录：Mirror 酱按路径比文件，带版本号的外层文件夹会让增量等于全量（不再另出 `-update.zip`）。用户用「全部解压缩」或 7-Zip「解压到 <包名>\」会得到同名文件夹。文件名带平台，以后可能有 `linux-x64`；平台写在 `release_tools.py` 的 `PLATFORM` 和 `release.ps1` 里。
- 主包根目录有 `modavd-manifest.json`：版本、构建号、上游版本、平台、最低 AUTO-MAS 版本，和包里其余每个文件的大小、SHA-256。`verify-zip` 核对主包与组包目录逐文件一致（带外层文件夹就报错）、清单与文件一一对应。
- 源码总包 `ModAVD-0.33.0-sources.zip`（和平台无关，不带平台），用 7-Zip `-tzip -mx0 -mcu=on`，外层文件夹同名。内部源码归档保持原文件名和字节；另附内部 `SHA256SUMS.txt`。
- 外层 `SHA256SUMS.txt` 只列主包和源码总包两个 ZIP。
- `release-notes.md`：第一行机读注释，然后是更新公告（一行各组件的版本，和更新内容），再是分隔行 `<!-- modavd:github-only -->`，以下是英文的「What's new」（同样的开头一行和更新内容）、下载表、源码说明。分隔行以上只有中文，同步到 Mirror 酱、在 AUTO-MAS 里显示，限 4000 字，不能有哈希。
- `release-assets.json` 记录供仓库 CI 使用的大小与哈希。
- `patches/`：要进发版提交的补丁。`series.json`、`BASE.md` 是发版克隆（`-Repository`）里那两份加上这一版，直接覆盖仓库里的：
  - 和已发布的某个系列仓库、基准、分支头都相同的，沿用那个目录（比如 Crashpad 一直是 `crashpad/module-version22`），不加新目录；它的导出放在 `work/patches-reused/` 给回放和 incoming 核对用，不在 `patches/` 里。
  - 其余的是新目录（`patches/<仓库>/<构建号>/`，0.42 起如 `qemu/0.42.0`，以前是 `qemu/masN`）：`series.json` 最前面加一条；`BASE.md` 版本表加一行（同一构建再发一个版本，比如重新打包，按构建号找到那一行，只补「；<版本> 相同」），目录表在同一仓库的旧行上面加一行，目录表下面的说明加一句（和上一个目录前几个补丁相同、从第几个起是新增的，按 patch-id 算）。
  - 新补丁的许可证、新增的补丁做了什么要读补丁和所改文件的文件头来写，打包不自动写，留成「发布前填写」：填完再提交，`checks.py metadata` 见到它就失败。版本表下面的许可证表、回放示例也按需要手改。
  - 发版克隆里已经是加过这一版的（重跑一遍），不会重复加。`logs/patch-dirs.json` 记每个仓库这一版用哪个目录、是不是新的。

`config/sdk-inventory.csv` 是审核过的包装政策：目前 SDK 文件集固定，移除 103 个文件。新 SDK 增减文件会停止，需先审核并更新政策。
`config/sdk-inventory-optional.csv` 是可选组的清单：基础清单不变，每个组要么全有要么全没有，半套会停止。其中 `window` 组只指经典 SDK 根目录的 `fishtank.exe`；`standalone-window` 是成对独立归档的必需文件下限，不属于经典 SDK 输入。新引擎从它自己的 ZIP 解出来，文件列表以成品的 `build-next-manifest.json` 和标记文件为准，不在这份清单里；清单里的补丁系列要和 `patches/series.json` 的 `next/` 组一致，对照构建（`stockOnly`）和没回放的组都不收。
其中 `resources/modavd/` 三行是我们自研的 arm64 执行桥载荷（AGPL-3.0-or-later），由 `tools/gate/stage-payload.ps1` 放进 SDK 树；
它们在 `sdk/emulator` 下面，所以内测「只发 `sdk\emulator`」那条规矩不用改。包里的 `tools/modavd-bridge.ps1`（装 / 卸 / 核对执行桥）
按提交从发版克隆的 `package/` 取原字节（那边 `package/** -text`，存的就是包里的字节）。0.38.1 及更早的包里还有三个 .bat 和
`fetch-components.ps1`、`collect-info.ps1`、`report-config.ps1`，0.38.2 起这些事由管理器和命令行做，包里不再有（ModAVD/ModAVD#45）；
用 `modavd update` 升级时，旧清单里有、新包里没有的包根文件会被删掉。

0.36.0 起包里还有 `ModAVD.exe`（管理器）和 `tools/modavd.exe`（命令行、MCP），取自 `-Manager` 那个 Release 包（ModAVDManager 自己的发版流程可复现编译并核对过）。

P3 审核过的 NOTICE 之后新发的、不再发的东西，由 assemble 按锚点改进去：程序图标条目去掉「同人」的说法、改名「ModAVD program icon」（`ICON_NOTICE_EDITS`）、已有条目里拿掉不再发的文件（`NOTICE_GONE_FILES`；0.40.1 起包里不再带 `说明.txt`，用法看管理器和文档站，整包更新会按旧清单把它删掉）、
加上新发的文件（`NOTICE_MORE_FILES`）、Part 2 末尾加 `config/notice-additions.txt` / `.csv` 的条目（执行桥载荷、modavd 两个 exe、Go 运行时的 BSD-3 声明，Go 版本取自管理器 tag 的 go.mod；0.39.0 起还有截图库的 LGPL-3.0-or-later 声明）、
锚点或原文找不到、不止一处就停。
补完两个方向都核对：包根以下（`sdk/` 除外）每个文件、`sdk/emulator/resources/modavd/` 和 `sdk/emulator/engine-next/kernelsu/` 每个文件都要在 NOTICE.txt 里有条目，许可证全文除外；
NOTICE.txt 里每个 `(package root)` 文件都要在包里。以后往包里加文件不补条目，或拿掉文件不改条目，打包都会停。

源码总包多一个 `modavd-src.tar.xz`（0.36.0 时叫 `modavd-src-<提交>.tar.xz`）：各公开仓库的原样 `git archive`，
`ModAVDManager/` 是 `-Manager` 那个 tag，`ModAVDHostIME/` 是 `-ImeApk` 对上的 tag，`ModAVDExtras/` 是 `-ExtrasDll` 对上的那个 tag（管理器、截图库还没打 tag 时是发版分支头上的那个提交），`ModAVD/bridge/`、`ModAVD/prefetch/` 是发版克隆当前提交的 `bridge/`、`prefetch/`。
归档根目录另有本仓库 HEAD 的 `LICENSE`（`package/LICENSE`，AGPL-3.0 全文，核对 `AGPL_SHA256`）和 `NOTICE`（`config/own-sources-NOTICE.txt`：哪些是自研的、例外和第三方部分、各部分的公开位置）（`OWN_SOURCES_ROOT`）；
时间戳、属主沿用 `git archive`，根目录两个文件取各仓库提交时间的最大值。`ModAVDLauncher/` 按固定提交归档，采用 MIT 许可。`SOURCES.txt` 第 6 节列出各部分的版本和提交。
`LICENSE`、`NOTICE` 有没提交的改动时预检就停。随包脚本本身就是源码，随主包原样发出，不进这个归档。
带 `-InstallerApk` 时，源码总包另附第三方应用组件 InstallerX-Revived 26.09（GPL-3.0-only）的 `git archive` 归档 `InstallerX-Revived-26.09-816ea54141c4.tar.xz`，记入 `SOURCES.txt` 第 7 节。
带新引擎时，`SOURCES.txt` 第 8 节记下它的版本、基线提交、QEMU 和 gfxstream 的公开基线、各补丁组的目录、构建提交和树，以及公开源码仓库（[ModAVDGoldfish](https://github.com/ModAVD/ModAVDGoldfish) 的 `release/<X>.<Y>` 分支；QEMU 11 在 [ModAVDQemu](https://github.com/ModAVD/ModAVDQemu) 的 `next/release/<X>.<Y>` 分支、标签 `next-v<版本>`）、补丁系列和成品哈希。gfxstream 记录上游项目名和提交，声明补丁组时还记 ModAVDGfxstream 的 Next 分支和标签；新引擎的源码归档不在随包的源码里（上面那些公开仓库就是源码）。

自研部分（管理器和命令行、执行桥、宿主输入法、随包脚本）按 AGPL-3.0-or-later 发布，公开位置：
管理器 https://github.com/ModAVD/ModAVDManager，输入法 https://github.com/ModAVD/ModAVDHostIME，随包脚本（装执行桥的 `modavd-bridge.ps1`）https://github.com/ModAVD/ModAVD/tree/main/package，
执行桥 https://github.com/ModAVD/ModAVD/tree/main/bridge。
截图库（`extras\modavd_extras.dll`）按 LGPL-3.0-or-later 发布，源码在 https://github.com/ModAVD/ModAVDExtras，`modavd-src` 的 NOTICE 写明这个例外。
补丁按所改文件的许可证；ModAVD 仓库根目录的 LICENSE 仍是 Apache-2.0；图标不在任何许可证范围内。
24 个源项目发生变化时重新 `git archive`；其他 manifest 项目（尤其 prebuilts）发生变化会停止，需重新审核对应源码及 NOTICE。
P3 审核过的说明和 NOTICE 里写的是 `37.2.10-mas30`，组包时换成新版本号，`mas-30` / `mas30` 换成本次构建号（0.42 起两处都是 `0.42.0`，清单文件 `manifest-0.42.0.xml`）。
清单模板是仓库里审核过的 `manifests/manifest-mas30.xml`。

## 共享校验与隐私规则

`checks.py`、`privacy.py` 和白名单 `privacy-allowlist.json` 只有一份，就是仓库的 `scripts/`：公开 CI 和发版入口用的是同一份。

- `checks.py metadata --root <公开仓库>` 校验 Release 表格、两层校验表、大小记录与 `.gitattributes`，0.33.0 起的说明另查机读行、分隔行和公告长度；
  `patches --root <公开仓库> --work <全新临时目录>` 直接从 AOSP 浅取基准，回放三条系列并比对最终源码树。
- `privacy.py <公开仓库>` 扫描 Git 跟踪文件；发版入口用同一模块扫描主包、补丁、源码包全部成员和元数据。
- 仓库里只有通用规则（`PUBLIC_RULES`）。点名私人信息的规则（真名、私人邮箱、主机名、本机目录）在维护者自己的
  `privacy-private-rules.json` 里，**放在仓库外，绝不提交**：用环境变量 `MODAVD_PRIVATE_RULES`、`privacy.py --private-rules <文件>`
  或 `privacy.use_rules(<文件>)` 加载，指了却不存在就报错。公开 CI 不带它跑；发版的第 8 步没加载到就停。

发版第 8 步按文件哈希缓存扫过干净的结果（`release_tools.py` 的 `cached_privacy_scan`，`privacy.py` 本身不变）：

- 和上次扫过的文件内容（SHA-256）相同、位置相同（去掉主包外层的 `ModAVD-<版本>-<平台>/`，所以上一版没变的文件也算）的，不再扫；源码归档按整个文件的哈希算，没变的归档连解压都不用。
- 扫描器的代码、规则（公开的和私有的）、Python 的大版本和 Unicode 版本（哪些字符串算可打印、要查，取决于 Unicode 库）一变，整个缓存作废。白名单不在里面：每条缓存记着它用到的例外，命中时逐条在现在的白名单里再查一遍，撤掉的例外会让用到它的文件重扫、照常报失败。
- 只缓存干净的；有失败的文件每次都扫。报告（`logs/privacy.json`）和不用缓存时一样，多一个 `cache` 记命中、重扫了多少。
- 缓存每次只留这一轮用到的条目，跟着最新一版走；文件坏了就整个丢掉重来，某一条的格式不对就只丢那一条、那个文件重扫。
- 缓存是本机的输入，照格式写一条「干净」的记录就能让一个文件不被扫。所以**真要上传的那一轮（`release.ps1 -DraftRelease`）第 8 步不读缓存**，全部重扫（0.38.0 约 7 分钟），扫完照样写缓存；其余各轮照用。
- 上面每一条 `test_release.py` 都有测试（没变的跳过且报告不变、改了内容 / 换了位置 / 撤了例外 / 换了规则、扫描器、Python 或 Unicode 版本就重扫、有失败的不缓存、格式不对的条目丢掉重扫、上传那一轮不信伪造的「干净」记录、缓存不能放进输出和仓库）。

白名单只允许已核查的第三方作者/词表/测试数据/示例路径、上游预编译件的构建路径及二进制巧合。
每条例外固定「规则 + 完整可打印字符串 SHA-256」，并固定具体源文件路径或整个文件 SHA-256；不按姓氏全局豁免。记录的理由不复制私人字符串进仓库。
新命中要核对来源后人工更新白名单；禁止直接把新扫描报告全部加入白名单。

## 失败路径测试

```powershell
python -I tools/pubrel/test_release.py --work <全新临时目录>
python -I tools/pubrel/test_release_ci.py
pwsh -NoProfile -File tools/pubrel/test-release-chain.ps1
```

前两条都在 CI（`check.yml`）里跑。第三条不跑整条发版链，只从脚本里取出能单测的函数（上一版带没带新引擎、goldfish / QEMU 11 的回放——含首次双引擎发版、跨次版本，补丁取自发版 worktree——、新引擎补丁里的 issue 扫描、发布清单），用临时目录里现建的小 git 仓库当回放仓库和源码树，不碰真实仓库、不联网。第二条是两个发版 workflow 的核对逻辑（`release_ci.py`），用假的 GitHub，不连网：关 issue 的各种核不过（PR 没合、合并提交不在这一版或管理器 tag 里、main 改写后找不到或找到不止一个、不认识的仓库、还开着的 `comment`）、没有 `0-pending-release` 的不去标签、跳过的不动、重跑不重复评论、关或评论失败时留着标签再跑接着做、Release 没发布或没有 `issues.json` 就不动、`issues.json` 读 tag 所在提交上的那份、`issues.json` 的格式；核草稿的附件哈希、GitHub 摘要、附件多了少了、`SHA256SUMS.txt` 的内容、标题和说明、发版提交不在发版分支上、tag 指向别处、发版 PR 找不到、`Reviewed-Head` 没有或不止一行、不是 PR 的提交、树不同；分页的下一页链接不能离开 API。

不需要维护者的私有规则：涉及私有规则的几项用测试里自造的规则。
覆盖输出所有权、路径越界、incoming 在 `core.autocrlf=true` 的检出里也删得掉、补丁记录在已发布的 `series.json` / `BASE.md` 上追加（沿用目录、重跑不重复、重新打包）、公告长度在打包前就算出来、发版克隆不许落在受保护目录、ASCII / UTF-16 / UTF-8 / tar 隐私拦截、私有规则从仓库外加载（指了不存在就报错、没加载到发版扫描就停）、白名单边界、表格哈希/大小/重复/缺项、ZIP 原始反斜杠/内容错误、主包带了外层文件夹、清单缺漏或内容不符、版本号、公告的机读行/分隔行/长度/哈希、「更新内容」从各仓库 `changelog.d` 汇总（只取上一版以后新加的、上一版按版本号找（发版 tag 不在 main 的历史上、早期的 `v37.2.10-masNN` 和带后缀的 tag 不算、比上一版新的 tag 不在这个提交上就停）、版本号不是这一版的组件不出条目、中英两行都要有、英文只在分隔行以下也不算进 4000 字、补上加文件的 PR 编号、没有发版分支的组件不出条目、发过的文件改了或文件不合格一次报全、重跑留着手写的「说明」、版本号放不进去时不动文件）、公告里的组件版本行、组件仓库的 Release 短页、重新打包的组件版本号要等于这一版、changelog.json 的顺序和构建号（构建号和版本号可以不同）、许可证包缺 AGPL-3.0 全文或内容不对、带截图库时缺 LGPL-3.0 / GPL-3.0 全文或内容不对、固定的组件（APK 没固定的被拒、固定了没给或文件不在、内容不同；`components/` 以外一律不许钉，截图库和外壳也不钉；截图库和外壳要一起给、真打包时必须给）、公开来源的核对（管理器包或其中的 exe 和 tag 上的校验表不符、tag 不在、输入法 APK 没有 tag 列着、截图库的版本按发版分支头的 `CMakeLists.txt` 取、旧一版的 DLL 被拒、没有发版分支时按列着它的 tag 找、和那里的校验表不符或 tag / 校验表不在、发版克隆的 `package/` 有改动）、还没打 tag 的组件（取发版分支头、文件和那里的校验表不符或版本号不是这一版就停、打了 tag 以后认 tag、建草稿的那一轮不收）、随包脚本按原字节取出、`modavd-src` 的布局（根目录 LICENSE / NOTICE，各仓库各占一个文件夹，ModAVD 只有 `bridge/`）和可复现（`package/LICENSE` / `config/own-sources-NOTICE.txt` 有没提交的改动时这一项跳过）。

### 独立窗口运行时（E33 第 1 步）

在 PowerShell 入口 release.ps1 或 release-chain.ps1 同时传 -WindowArchive、-WindowManifest、
明确的 -Version 和本轮保留的精简检出 -WindowSource，并仍传现有的
-NextEngine/-NextEngineManifest 和完整经典 SDK。
不传窗口参数时沿用旧路径；不能同时使用 -WindowOnly 的 SDK 快照。组包后的双引擎都留在
sdk/emulator，独立窗口在 window/，不再额外放一份旧的根目录 fishtank.exe。随包管理器必须含 #491。
传独立归档时发布链默认挑完整经典 SDK，不挑 -w SDK。第 0 步先核启动脚本所在检出，再用真正组包的发版 worktree 核锁，之后才改组件；旧工具、不匹配的锁或未同步的 worktree 都停止。三个窗口输入必须放在发版输出之外，精简源码和输出不能互相包含。预检和组包用已有发版基准核源码登记：
八份 Qt 6.5.3 官方模块源码需对上 0.53.0 公开校验和及冻结的基准校验和；归档内的
LICENSES/window-source-lock.json 及 QEMU 提交须对上仓库钉好的项目清单和登记的补丁树（patches/BASE.md）。
发版离线从该检出核锁定提交的 Git 树，重算 window.xml 哈希，核归档中的 GPL-2.0 全文与 QEMU COPYING 钉值。
锁及 QEMU、gfxstream、Crashpad 补丁组对应 -Version；gfxstream 或 Crashpad 若无新补丁，必须显式登记实际沿用的早期版本。不能把旧锁或归档改名为新版，完整步骤见[新版本换锁](../build/README.md#新版本换锁)。
源码 ZIP 带锁表和 SOURCES.txt 的独立窗口段落，附 [ModAVD 官方 Qt 源码镜像和校验表](https://github.com/ModAVD/ModAVDQt/releases/tag/v6.5.3)及 Qt Project 上游地址。
沿用 0.53.0 源码包做法，不声称还原 Google 当时 CI 的
确切输入。缺项或内容改变就停止；实际发放前仍需核升级路线。

生产者输入 ZIP 的根就是窗口运行时，不能带顶级目录前缀或目录条目。配套 JSON 的 schema=1、
kind=standalone-window、platform=win-x64，version 必须等于目标发版版本（无 v 前缀）。
archive 和 files 每条都写 size（字节）与小写 sha256，files 的键为 ZIP 内相对文件路径。
source 记 repo（HTTPS 源码仓库）、commit（完整提交）、toolchain 和 protocol。
发版核 tools/build/window-runtime-files.txt 的完整运行闭包，使用约定的 Windows 大小写；不只是
sdk-inventory-optional.csv 的管理器下限。只允许在 LICENSES/ 里另加许可文本和登记的锁表；须提供窗口专用
NOTICE.txt、NOTICE.csv、LGPL-3.0 / GPL-3.0 和 QEMU GPL-2.0 全文。
归档不带其他引擎、旧窗口 EXE 或顶层以外的 fishtank；用 tools/build/README.md 的独立生产者，不用经典 SDK 文件代替。

组包以整包哈希、逐文件大小和原始 SHA 反查，暂存通过后才移到目标目录。
外层 schema 1 的 window.file、size、sha256 仍仅标识 EXE，输入归档的出处保留于窗口目录的
runtime-manifest.json；release-chain 将归档、清单 SHA 和源码登记涉及的仓库文件计入缓存指纹。独立窗口可用于双引擎包；
不带经典 SDK 的组包用下文路径。两者都不代替真实窗口运行验收。

#### upstream 发版分支往前走了怎么办

用独立窗口归档时，发版链会停下，不会自动合并。请在报错给出的 **ModAVD 发版 worktree**
（本轮 WorkRoot 下的 ModAVD 目录）操作，不是在启动脚本的检出或 WindowSource 里做。
下面的 PowerShell 示例用本地 **release-prep/1.0.0** 和官方 **release/1.0**，
实际以报错里的路径和分支名为准。

```powershell
$wt = 'C:\release-work\ModAVD'
git -C $wt status --short --branch
git -C $wt remote get-url upstream
```

确认工作区干净、当前是报错指定的 release-prep 分支、upstream 指向官方 ModAVD/ModAVD 仓库后，再执行：

```powershell
git -C $wt fetch --no-tags upstream 'refs/heads/release/1.0:refs/remotes/upstream/release/1.0'
```

确认上一步 fetch 成功，再执行合并：

```powershell
git -C $wt merge --no-ff --no-edit 'refs/remotes/upstream/release/1.0'
```

用 merge，不用 rebase。保留合并提交，续跑才能识别两个父提交。fetch 失败就先停；
有冲突先解决并完成合并。工作区干净后，用原命令、原参数和原 WorkRoot 重跑。
发版链还会核验窗口源码锁；若锁变了，仍须使用与它相符的窗口输入。

### Windows 仅新引擎整包

给 `release-chain.ps1` 或 `release.ps1` 显式加 `-NextOnly`，才使用仅新引擎的组包路径。不传仍用已核过的经典 SDK 和源码快照照常组双引擎包。仅新引擎路径不接收 `-Sdk`、`-Snapshot`，也不读经典编译树。除原有的发版输入外，还需要：

- `-NextEngine` 和 `-NextEngineManifest`：新引擎 ZIP 和构建清单，继续核新引擎补丁及来源。
- `-WindowArchive` 和 `-WindowManifest`：独立编译的窗口和运行清单，也需传明确的 -Version 和保留的精简检出 -WindowSource；仍须通过窗口源码登记和管理器兼容检查；未登记的窗口拒收。
- `-NextSharedRuntime` 和 `-NextSharedSources`：已发布的 ModAVD 0.53.0 win-x64 ZIP 和源码 ZIP，两份都按发版校验表核 SHA-256。只从二进制 ZIP 取 `qemu-img.exe` 和它用的 Windows 共用运行库（同目录的 Android 模拟器日志库、Abseil、GLib、MSVCP140 和 VCRUNTIME140/140_1；不借窗口或 lib64 内的 DLL）。SDK 许可声明照旧来自审核过的许可证包；源码包保留对应的已核源码和单独的来源记录，不拿经典 SDK 或它的 launcher、QEMU 运行目录替代。
- `-Prefetch`：`tools/gate/payload.SHA256SUMS.txt` 钉住的 ModAVD 预读组件。

走发版链还要填 `-MinUpdater <版本>`；直接组包时，先用 `-NextOnly -MinUpdater <版本>` 汇总这一版的更新说明。整包清单和更新说明都注明包类型、最低更新器版本；应填已经正式发布（非预发布）的双引擎 Windows 整包，必须严格高于 0.53.0、低于这一整包版本。发版链第 0 步、组包预检和组包会核 github.com/ModAVD/ModAVD 对应正式发布、已上传的完整 Windows ZIP 和机读公告；预发布、只带新引擎、取不到或核不清的过渡版本会拦住发版。管理器会指导旧版用户从该过渡包恢复模拟器目录；在调整这段建议前，不要放开只带新引擎的过渡包。0.53.0 及更老的更新器不认这两个字段，不能把仅新引擎包设为它们的直接更新目标。双引擎的更新说明条目和 SDK 快照不能带 `next_only`。组件仍针对安卓 17；ZIP 不含安卓 14 镜像，也不分发 Google 的安卓 17 系统镜像。候选包先做离线检查，不代替发版上机回归。

**首次正式出包前做一次实料干跑。** 准备候选的新引擎和窗口归档、已检好的组件成品、许可证包、预读载荷和共享供体，用已经汇总的发版说明。在可丢的独立发版检出里指定 `-Repository`，`-OutputRoot` 放在源码和安装根以外的全新目录，带上述参数运行 `release.ps1 -NextOnly`，**不加** `-DraftRelease`；不走会准备远端分支的整条发版链。它会用真实文件复制组件、核双库、组装并校验二进制／源码 ZIP、生成说明、私扫。核实际文件清单和源码日志符合预期再丢弃试跑目录。这不是发布，也不上机。
