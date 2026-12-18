# ModAVD 发版检查清单

**简体中文** | [English](RELEASING.en.md)

<!-- RELEASING.md 和 RELEASING.en.md 逐节对应：改了其中一份，请在同一个 PR 里把另一份也改了。 -->

构建和包装入口在本仓库的 [`tools/`](tools/README.md)：`tools/build/build-sdk.ps1`、`tools/pubrel/release.ps1`（说明见 [tools/pubrel/README.md](tools/pubrel/README.md)）；发版前回归在 [ModAVDE2E](https://github.com/ModAVD/ModAVDE2E)。
本机路径（源码树、临时目录、外部输入）用参数或本机配置给，见 [tools/README.md](tools/README.md)「本机配置」；外部构建方法见文档站的[从源码构建](https://modavd.github.io/develop/build)。

## 版本号

版本号 `<X>.<Y>.<Z>` 由工具自己算，不用手填（[#341](https://github.com/ModAVD/ModAVD/issues/341)）：0 表示内测阶段；按上一版的 tag 和它记在 `changelog.json` 的构建号，模拟器本体重新编译了（`-Build` 和上一版不同）就是 `X.(Y+1).0`，没重编（只换管理器、截图库、输入法、KernelSU 模块等，或只重新打包）就是 `X.Y.(Z+1)`。没重编、但有需要区分开的大改动时，也可以给 `-MinorReason <理由>` 让版本号中间那位加一。理由非空时，预检只接受 `X.(Y+1).0`，即使手动给了 `-Version` 也一样；没给理由或理由为空时，仍按上面的默认规则算。理由写进本机打包输出目录里的 `snapshot.json`（不在用户下载的整包里）；例如 0.52.0：新引擎实例换成了 Google Play 正式版系统镜像，模拟器本身没有重编（[#621](https://github.com/ModAVD/ModAVD/pull/621)）。`release.ps1`、`collect-changelog.ps1`、`chain-components.ps1` 不给 `-Version` 时都这样算（`release_tools.py next-version`），`-Version` 只用来覆盖；预检对不上这条规矩、或者 `v<版本>` 已经有了就停。

进主版本时，给 release-chain.ps1 或 release.ps1 同时传 -Version X.0.0 和 -MajorReason。主版本只允许加一；不要同时给 -MinorReason。理由只写进本机快照。
管理器、截图库、输入法、KernelSU 模块跟整包走（[#216](https://github.com/ModAVD/ModAVD/issues/216)、[#341](https://github.com/ModAVD/ModAVD/issues/341)）：上次发布以后 main 有新提交的，这一版重新发，版本号取这一版的版本号；没有新提交的沿用上一版，不动。比如 0.42.3 只有管理器有新提交，管理器就是 0.42.3，截图库还是 0.42.0。输入法的 `versionCode` 是 `M*10000+N*100+P`，其中次版本和修订号都小于 100（如 1.0.0 是 10000）。冻结时由 `tools/pubrel/chain-components.ps1` 判断、改版本号（见下面「发版分支」）。
应用列表桌面（[ModAVDLauncher](https://github.com/ModAVD/ModAVDLauncher)，MIT）不跟整包走，用自己的编号（现在 1.1.0，版本码 2）：不进 `chain-components.ps1` 的链，`publish-release.ps1` 也不为它打 tag、发 Release；每版沿用 `tools/pubrel/config/launcher.json` 钉的提交和 `components.SHA256SUMS.txt` 钉的签名 APK，换桌面见下面「换桌面」。
模拟器构建号从 0.42.0 起写成这次重编对应的版本号 `0.N.0`（`source.properties` 的 `Pkg.BuildId=0.42.0`，`modavd-manifest.json`、公告机读行和 `changelog.json` 的 `build` 写同样的字符串 `"0.42.0"`）；口头和命令行参数叫 `0.N`（`-Build 0.42`），盘上一律写三段，只随模拟器重编变，重新打包的 0.42.3 还是 `0.42.0`（[#219](https://github.com/ModAVD/ModAVD/issues/219)）。公告、标题和 PR 里不写构建号。
0.40.0 带的管理器 0.8.0 装包时还要求版本中间那位等于构建号，所以 0.40.0 之后先发 0.40.1（mas-40，带不再要这个对应的管理器 0.9.0）；装了 0.40.1 以后的根目录才能用「更新」装上版本号和构建号对不上的包。
tag 是 `v<X>.<Y>.<Z>`，标题是 `ModAVD <X>.<Y>.<Z>`；Release 说明第一句写明基于的 Google AOSP Android Emulator 版本和包里各组件的版本。
0.32.1 到 0.40 是旧规矩：N 就是构建号，P 是不重编、只重新打包的次数，标题 `ModAVD mas-<N>（0.<N>.<P>）`。
mas30、mas32 是旧写法 `v37.2.10-masN`，保持不变，算作 `0.N.0`；`0.32.1` 是 mas32 原样重新打包成新格式。

## 发版分支

下面的 `release/<X>.<Y>` 按版本号取（0.41.x 在 `release/0.41`），不按构建号。

发版在单独的分支上做，和 main 上的开发分开（[#175](https://github.com/ModAVD/ModAVD/issues/175)）：

- 冻结时，本仓库从 main 切出 `release/<X>.<Y>`（和三个源码仓库的叫法一样）；组件由 `pwsh -NoProfile -File tools/pubrel/chain-components.ps1 -Build 0.<N>` 处理：先不加 `-Apply` 看它打印的表（每个组件上次发布的 tag、main 上之后的提交、这一版重发还是沿用），再加 `-Apply` 照做。上次发布以后 main 有新提交的组件（ModAVDManager、ModAVDExtras、ModAVDHostIME），在 main 头上建或快进它的 `release/<X>.<Y>`，把版本号改成这一版，推到 fork、开 PR 进那条分支；ModAVDKernelSU 只有 main，`targets.json` 钉了新模块（上机验证过）才重发，tag 由发布脚本打在 main 头上，管理器这一版的发版分支上 `internal/kernelsu/profile.go` 的钉值一起改（所以管理器也跟着重发）。main 照常合 PR。
- 要进这一版的修复先合进 main，再开 PR 挑到 `release/<X>.<Y>`。
- 组件的发版准备提交（版本号、`release/<版本>.md`、`release/<版本>.SHA256SUMS.txt`）落在组件自己的 `release/<X>.<Y>` 上；组件各用各的版本号和 tag。
- 本仓库的钉版本（`tools/pubrel/config/components.SHA256SUMS.txt`，钉第三方的 APK 和自家桌面的签名 APK）、补丁系列、清单、`release/<版本>.*` 落在本仓库的 `release/<X>.<Y>` 上，tag 打在这条分支的头上。
- 打包和回归不用等组件发版：`release.ps1` 取组件发版分支头上的提交（KernelSU 模块取管理器钉的 tag，还没打就取 ModAVDKernelSU 的 main 头）。预检打一张组件版本表：模拟器构建和停放分支（本机配置 `AospParkBranches`）比上一版多的提交、每个组件这一版带的 tag、仓库最新发布、main 上包里没有的提交和 `changelog.d`；表只给人看，版本号不合规才停。回归通过的那个输出就是发出去的包。
- 发布（维护者跑本机的发布脚本）：组件按 ModAVDKernelSU → ModAVDExtras → ModAVDHostIME → ModAVDManager 的顺序先把 tag 打在包里记的那个提交上、出**草稿**（管理器、截图库、KernelSU 由各自的 `release` workflow 出；输入法用本机签好的那份 APK 建草稿，再跑它的 `verify-release.yml` 核），核过附件；再推三个源码仓库、建本仓库的草稿，停一次给维护者过目（列出所有组件草稿）。维护者说「发」以后不再停：组件草稿依次转正式、核附件没变，最后发本仓库。这一声「发」就覆盖这一版带出的所有组件 Release。没变的组件沿用旧 tag。
- 补丁版 `<X>.<Y>.<Z>` 接着在 `release/<X>.<Y>` 上做。
- 发完以后，每个仓库开 PR 把 `release/<X>.<Y>` 并回 main。

## 发版链（一条命令）

从改组件版本号到开好本仓库的发版 PR，由一条命令做（[#354](https://github.com/ModAVD/ModAVD/issues/354)）：

```powershell
pwsh -NoProfile -File tools/pubrel/release-chain.ps1 -Build 0.<N> [-Note <说明> -NoteEn <英文>] [-Hold <仓库>:<changelog.d 文件名>]
```

它依次做：`chain-components.ps1 -Apply` 改组件版本号、开 PR；等检查过了用合并提交合；给这一版重发的组件出产物（管理器本机 `build.ps1` + `mkzip`；截图库取发版分支头那个提交的 CI，要的任务没成功先重跑一次，还不行就停下说明；输入法本机正式签名），开 PR 写组件的 `release/<版本>.SHA256SUMS.txt` 和 `release/<版本>.md`、合掉；在本仓库的 `release-prep/<版本>` 上汇总更新内容、把输入法的哈希钉进 `components.SHA256SUMS.txt`；`release.ps1` 打包（输入记成指纹，任何一项变了才重打，比如组件发版分支上改了更新说明）；在本机回放源码仓库（经典三个；带新引擎时还有 goldfish 和 QEMU 11）的 `release/<X>.<Y>` 和 tag；按 issue 时间线找修它的 PR、写发布清单；拼两个发版提交；推 fork、开发版 PR。停下以后照提示处理再跑同一条命令，做过的跳过。

只在这几处停下：输入法签名密钥没配、检查没过或合并被拦；`BASE.md` 有「发布前填写」（读新补丁，写上许可证和做了什么）、有 issue 找不到修它的 PR（写进 `-IssuesFile`），这两种由跑这条链的人或代理补上再跑，不用等维护者。开 PR 时不写 `Reviewed-Head`：回归过了，加 `-ReviewedHead <发版 PR 的头>` 再跑一次才写进清单和正文（头变过就不认，要按新包重新回归），然后合发版 PR，再由维护者跑发布脚本。阶段、参数和试跑见 [tools/pubrel/README.md](tools/pubrel/README.md)「发版链」。下面「发版前」「生成和核对」里组件、汇总、打包、发版提交那几步就是它内部做的，单独跑时照那里。

带新引擎时（`-NextEngine`、`-NextEngineManifest`），回放阶段还在 `SrcRoot` 下的 `goldfish\`、`qemu11\` 两个没有 remote 的完整克隆里建分支和标签：goldfish 用 `release/<X>.<Y>`、`v<版本>`，QEMU 11 在 ModAVDQemu 里用 `next/release/<X>.<Y>`、`next-v<版本>`（默认分支不动）。构建时的源码树从本机配置 `NextSrc` 读（goldfish 在 `hardware\generic\goldfish`）。小版本不重编新引擎时沿用上一次的成品：标记里的版本小于整包版本，`BASE.md` 新引擎版本表的「编成品的版本」「成品 SHA-256」两列要对上；补丁系列变了要重编。发布清单多出 `NextEngine`、`Window` 和 `Sources` 里的 `New`、`Upstream`、`Branch`、`Tag`、`PrevBranch`，详见 [tools/pubrel/README.md](tools/pubrel/README.md)「带新引擎时」。

新引擎执行桥另选：同时传 `-NextBridgeSo` 和 `-NextGateSo`，或在本机配置里同时设置 `NextBridgeSo` 和 `NextGateSo`。只接受新引擎构建的 `libmodavd_bridge.so` 和 `libmodavd_gate_next.so`。工具核对发版源码和管理器中记录的哈希，装入 `sdk/emulator/engine-next/bridge-next/`。参数和本机配置都不指定就不带，也不借经典库。临时跳过配置里的双库，用 `-NoNextBridge`；发版链自动把相应更新片段暂缓。带上文件不会自动给实例安装。

这组可选双库要求管理器包含 [ModAVDManager#478](https://github.com/ModAVD/ModAVDManager/pull/478)；已核对的配套提交为 `55eea5d6e8e54414bf253f97e5c837295403f350`。

## 换桌面

桌面平时不动，只有桌面本身有新版时才做（[#385](https://github.com/ModAVD/ModAVD/issues/385)）：

1. 先在 ModAVDLauncher 独立仓签名、保留这份 APK，把源码和 `release/<版本>.SHA256SUMS.txt` 一起提交。
2. 再同时改这几处：`tools/pubrel/config/launcher.json`（提交、版本、版本码）、`tools/pubrel/config/components.SHA256SUMS.txt`（新 APK 的文件名和哈希）、`THIRD_PARTY.md`、`ports/macos/components.lock.json`，以及管理器 `internal/root/root.go`（包名、文件名、字节数、版本名、版本码）。
3. 桌面的更新说明放主仓 `changelog.d/`。
4. 许可证包（`LicensePackage`）保持 µLauncher 的旧模板原样，不要手改；桌面的许可和公告由打包在输出里替换，见 [tools/pubrel/README.md](tools/pubrel/README.md)「核对应用列表桌面」。

新建的实例默认装新桌面；已有实例由管理器在下一次冷启动模拟器时迁移（只迁移默认主页仍是 µLauncher 或 Pixel 桌面的；用户选了第三方主页的保持原状，运行中接管的进程不迁移）。回归里由 ModAVDE2E 的 upgrade 项核迁移（[E2E#35](https://github.com/ModAVD/ModAVDE2E/issues/35)）。

## 发版前

- [ ] 确定构建号、已提交的待编译源码、对应 manifest、补丁基准及第三方组件来源。更新许可证声明。
- [ ] 先预览构建命令，再另行安排实际构建：`pwsh -NoProfile -File tools/build/build-sdk.ps1 -Build 0.42 -WhatIf`。实际构建去掉 `-WhatIf`，并行度最多 16；目标 SDK 已存在时停止。
- [ ] 确认 SDK 中 `source.properties` 的 `Pkg.BuildId=0.42.0`（产物目录 `sdk-0.42.0`），并保留构建入口生成的 `build-info.json`。
- [ ] **在测试机上跑回归**：启动/关机、WHPX、GLES/GuestAngle、MAA/MaaFW 共享内存截图与点击、已有游戏及相关修复；记录结果。运行器和套件在 [ModAVDE2E](https://github.com/ModAVD/ModAVDE2E)，改了什么跑什么（`-Scope`），先 `-DryRun` 看会跑哪些项；结果表 `results.md` 自己留着，不进 Release 说明。计划内关闭实例先执行 `adb -P <独立端口> -s emulator-<实例端口> shell sync`，再 `emu kill`。
- [ ] **回归做完后，把这一版的回归结果（性能为主）整理成文档站「[测试结果](https://modavd.github.io/develop/test-results)」页的一节**：开 [modavd.github.io](https://github.com/ModAVD/modavd.github.io) 的 PR（页面是该仓库的 `docs/develop/test-results.md` 和英文的 `docs/en/develop/test-results.md`，在最前面加这一版的一节，写法照已有的几节），写好、核对过就合，不用等发布。
- [ ] 「更新内容」和英文的「What's new」不手写，从各 PR 带的说明文件（两行：先中文、再英文）汇总：`pwsh -NoProfile -File tools/pubrel/collect-changelog.ps1 -Build 0.42 -Version <版本>` 把四个仓库 `changelog.d` 里上一版以后新加的文件每个写成一条中文、一条英文，进 `tools/pubrel/config/changelog.json` 最前面本版那一条。它同时列出没带说明文件的提交，过一眼有没有漏的；漏了就补一个文件再跑。用法见 [tools/pubrel/README.md](tools/pubrel/README.md)「发版」。
- [ ] 跑 `tools/pubrel/release-chain.ps1`（见「发版链」）：组件改版本号和合 PR、组件产物和校验表、更新内容汇总、打包、发版提交、发版 PR 都由它做。不用它时：`tools/pubrel/chain-components.ps1`（见「发版分支」）改版本号，合掉它开的 PR，再给每个重发的组件补 `release/<版本>.SHA256SUMS.txt` 和 `release_tools.py component-notes` 生成的 `release/<版本>.md`（管理器本机 `build.ps1 mkzip`，截图库取 CI 产物，输入法本机签名）。
- [ ] 汇总完看长度：`python -I tools/pubrel/release_tools.py notes-budget --build 0.42 [--sdk <SDK根目录>]` 报出机读行（限 8000 字，从本版往前带 `changelog.json` 的改动，最多 10 版，放不下的旧版自动不带）和分隔行以上的公告（限 4000 字）各多长，超了就报错，过了 90% 会提醒。`release.ps1` 的预检也查这一项，不用等到第 7 步。
- [ ] 怎么更新、已知问题不写进 Release 说明：新发现的问题建 issue、打上 `bug`；这一版有要用户动手的事（比如更新前要先关实例），用 `collect-changelog.ps1 -Note` 写成一条「说明」，英文用 `-NoteEn` 一起给。

## 生成和核对

默认只在本地执行到隐私扫描。SDK 和管理器包通过参数指定，源码树、源码基准、说明和许可证目录等外部输入用参数或本机配置给（见 [tools/pubrel/README.md](tools/pubrel/README.md)「外部输入」）：

```powershell
pwsh -NoProfile -File tools/pubrel/release.ps1 -Build 0.42 -Version <版本> -Sdk <SDK根目录> -Manager <含 InstallerX 部署支持的 ModAVDManager-版本-win-x64.zip> -ImeApk <modavd-ime.apk> -Apk <com.modavd.applist_3.apk> -LauncherRepo <ModAVDLauncher 克隆> -InstallerApk <InstallerX-Revived-online-26.09.apk> -InstallerRepo <InstallerX-Revived 源码克隆> -ExtrasDll <modavd_extras.dll> -MumuShim <external_renderer_ipc.dll> -CommunityManager latest
```

`-ImeApk`、`-Apk`（桌面）加 `-LauncherRepo`、`-InstallerApk`（配 `-InstallerRepo`）、`-ExtrasDll`、`-MumuShim` 打包时都必须给：宿主输入法、桌面和应用安装器 APK 的哈希钉在 `tools/pubrel/config/components.SHA256SUMS.txt` 里，钉了没给就停（`-Apk`、`-LauncherRepo` 对应本机配置的 `LauncherApk`、`LauncherRepo`，`release-chain.ps1` 里叫 `-LauncherApk`、`-LauncherRepo`，打包先跑 `launcher-check`；`-InstallerApk` 和 `-InstallerRepo` 也可写进本机配置，`-InstallerRepo` 用于把固定提交的 GPL-3.0 对应源码打进源码总包）；截图库和 MuMu 兼容外壳每个包都带，没给就停。

`-CommunityManager latest` 把社区版管理器 `ModAVD-NuxtUI(beta).exe` 放进包根（ModAVD/ModAVD-NuxtUI，社区维护，不是官方的；[#388](https://github.com/ModAVD/ModAVD/issues/388)）：取它当时最新的 Release（含预发布），不对 tag、不管能不能用；ZIP 和 exe 按它 Release 里的 `SHA256SUMS.txt` 核，tag 和 exe 的 SHA-256 记进打包输出的 `snapshot.json`（`own.community`）和预检的组件表。只取 exe 和它的 NOTICE（`LICENSES\ModAVD-NuxtUI-NOTICE.txt`），它包里的 `tools\modavd.exe`、`modavd-manager.json`、LICENSE 不取。没有 Release、下载失败或核不过只警告，包里不带，照常打包。也可以直接给 ZIP 的路径（同目录要有它的 `SHA256SUMS.txt`），这时核不过就停。

`-CommunityFlutter latest` 独立选取 [ModAVD-FlutterUI](https://github.com/ModAVD/ModAVD-FlutterUI/releases) 最新的非草稿 Release（含预发布，社区维护，非官方；[#635](https://github.com/ModAVD/ModAVD/issues/635)），不要求和整包同版，不运行或保证兼容。也可以给本地 `ModAVD-FlutterUI-<版本>-win-x64.zip`。如果有 `SHA256SUMS.txt` 必须核过（本地放在 ZIP 旁）；没有则自行计算。预检组件表和 `snapshot.json` 的 `own.community_flutter` 记录 tag、ZIP 和每个随包文件的 SHA-256。仅把 `ModAVD.exe` 改名为包根的 `ModAVD-FlutterUI(beta).exe`，原样保留 `ui/flutter/` 和 `LICENSES/ModAVD-FlutterUI-NOTICE.txt`，不取社区版 CLI。不管能不能用：不查字体许可和主程序名，ZIP 里只要有 `ModAVD.exe`、`NOTICE` 和 `ui/flutter/` 就带上。取不到、下载失败或核不过就警告并略过整个 FlutterUI，不影响 NuxtUI。`release-chain.ps1` 从 0.53.0 起默认取 `latest`，传 `-CommunityFlutter ''` 可关闭；直接跑 `release.ps1` 要显式指定。发版前核对组件表，没带就用 `-Hold` 暂缓相应的更新说明。

0.39.0 起包里有 ModAVDExtras 的截图库 `extras\modavd_extras.dll`（LGPL-3.0-or-later）：`-ExtrasDll` 给它 Release 里的附件（还没发版时给发版分支头上 CI 编出的那份）。本仓库不钉它的版本和哈希，和管理器一样发版时自动取：版本取 ModAVDExtras `release/<X>.<Y>` 头上 `CMakeLists.txt` 写的那一版（打了 tag 就认 tag），DLL 要和那个提交的 `release/<版本>.SHA256SUMS.txt` 对上，对不上就停。截图库发新版不用再改本仓库。同一版 ModAVDExtras 的 MuMu 兼容外壳 `external_renderer_ipc.dll` 放成 `mumu-shim\shell\sdk\external_renderer_ipc.dll`（`-MumuShim`），给单独装的 MAA 用：在 MAA 里把 MuMu 路径填成 `<ModAVD 根目录>\mumu-shim`；它和截图库要出自 ModAVDExtras 同一个提交的校验表，两个要一起给。管理器、截图库还没打 tag 时，取它们发版分支头上的提交（见上面「发版分支」和 [tools/pubrel/README.md](tools/pubrel/README.md)「组件还没打 tag 时」）。

1. **组包**：依据已审核的文件政策复制 SDK、桌面 APK、随包脚本 `modavd-bridge.ps1`、说明与许可证，最后写 `modavd-manifest.json`（版本、构建号、上游版本、平台、最低 AUTO-MAS 版本，以及其余每个文件的大小和 SHA-256）。SDK 文件集改变时先复核政策；不在原 SDK 上删除文件。
2. **主包 ZIP**：`ModAVD-0.34.0-win-x64.zip`，**没有外层文件夹**，包根就是 ModAVD 根目录（Mirror 酱按路径比文件，外层文件夹带版本号会让增量等于全量）。文件名带平台，以后可能有 `linux-x64`。条目使用 `/`，7-Zip `-mcu=on`，中文文件名带 UTF-8 标志。完成后不再替换 ZIP 内的单个文件；任何改动都重新走完整流程。
3. **验证主包**：逐文件 SHA-256 与组包目录一致，排除文件不在包内，条目直接从包根开始（带外层文件夹就报错），路径和编码全部通过，清单与包里的文件一一对应。
4. **补丁**：从构建快照记录的提交导出，提交说明无联合作者尾注。外部贡献者的补丁保留本人署名（GitHub noreply 地址）；从上游 `git cherry-pick -x` 来的提交（说明里有 `(cherry picked from commit <40 位>)`，作者不是在本地提交它的人）保留上游原作者；其余作者为 `qiyinxi <qiyinxi@foxmail.com>`。`scripts/checks.py` 只认这三种，上游作者只在带 cherry-pick 那一行的提交上算数。在独立临时仓库用 `git am --keep-cr` 回放，每个提交的源码树和作者与原提交相同。已合并的 `incoming/<主题>/*.patch` 必须都在新系列里（patch-id 相同；收录时 rebase 过的，按作者和标题对上），核对后从仓库删掉（按发版克隆自己的换行设置 `git rm`，`core.autocrlf=true` 的检出也行）、进发版提交；留到以后再发的主题用 `-KeepIncoming <主题>` 指明。
   输出的 `patches/series.json`、`patches/BASE.md` 是发版克隆里那两份加上这一版：和已发布的系列基准、分支头都相同的，沿用已发布的目录（导出放到 `work/patches-reused/`，不进 `patches/`）；其余的是新目录，在 `series.json` 最前面加一条，`BASE.md` 的版本表、目录表各加一行、目录表下面加一句说明。新补丁的许可证、做了什么要读补丁和所改文件的文件头来写，打包不自动写，留成「发布前填写」，`checks.py metadata` 见到就失败。`logs/patch-dirs.json` 记每个仓库用哪个目录、是不是新的。
5. **源码总包与清单**：没变的源码文件逐个验哈希后复用，只给变化的源项目重新归档。用 `7z a -tzip -mx0 -mcu=on` 生成和平台无关的 `ModAVD-0.34.0-sources.zip`，外层文件夹同名；包括对应源码、`SOURCES.txt`、两份 manifest 和包内的 `SHA256SUMS.txt`。清单同时同步到本仓库 `manifests/`，不再分别上传附件。
6. **两层校验表**：包内那份只列逐个源码文件，排除自身；外层 `SHA256SUMS.txt` **只列主包和源码总包这两行**。
7. **Release 说明**：第一行是机读注释（版本、构建号、上游版本、最低 AUTO-MAS 版本、`changelog.json` 从本版往前、放得下的最多 10 版的改动摘要）；接着是更新公告（一行各组件的版本，和从各 PR 的说明文件汇总的更新内容）；然后一行 `<!-- modavd:github-only -->`；以下先是英文的「What's new」（同样的开头一行和英文的更新内容），再是两个 ZIP 的字节数和 SHA-256、源码包的文件数和总大小。逐个源码文件的 SHA-256 不进说明，见源码包内和本仓库 `release/` 的 `<版本>.sources.SHA256SUMS.txt`。分隔行以上只有中文，会同步到 Mirror 酱、在 AUTO-MAS 里显示，限 4000 字，不放哈希；英文在分隔行以下，只在 GitHub 上显示，不算进 4000 字。
8. **隐私**：主包、补丁、全部源码成员及发布元数据均须通过，用 `scripts/privacy.py` 的通用规则加上维护者仓库外的私有规则（`-PrivateRules`，没加载到就停）；通用规则也在仓库 CI 中运行。新命中要核对来源，白名单固定具体文件/内容，不按姓氏全局放行。报告必须是 0 失败。上次扫过干净、内容没变的文件按本机缓存跳过（扫描器或规则一变就全部重扫，`-NoPrivacyCache` 强制全扫）；带 `-DraftRelease` 真要上传的那一轮不读缓存、全部重扫，扫完照样写缓存。见 [tools/pubrel/README.md](tools/pubrel/README.md)「共享校验与隐私规则」。

- [ ] 把输出 `patches/` 下的新目录和 `BASE.md`、`series.json`（直接覆盖仓库里的，它们就是在仓库那两份上加的）、manifest，以及生成的 Release 说明纳入待审核的发版提交；填完 `BASE.md` 里的「发布前填写」（新补丁按所改文件归许可证、写清新增了什么）；核对 `series.json` 中的基准、数量和树。
- [ ] 在 `release/` 一起保存 `<版本>.md`、`<版本>.SHA256SUMS.txt`（外层）、`<版本>.sources.SHA256SUMS.txt`（包内）和 `<版本>.assets.json`（字节数与摘要），`<版本>` 不带 `v`，例如 `0.34.0.md`。后者来自包装输出的 `release-assets.json`，不要从旧版手工抄数字。
- [ ] `checks.py`、`privacy.py`、白名单只有 `scripts/` 这一份，CI 和发版工具共用。`privacy-private-rules.json`（带真名、私人邮箱、主机名、本机目录的规则）只放在维护者本机、仓库外面，绝不提交。
- [ ] 发版 PR 一起带上 `release/<版本>.issues.json`（这一版要关、要补评论的 issue，带 `0-pending-release` 的都写上），用 `tools/pubrel/release-pr.ps1 -PlanFile <清单>` 从发版清单生成；审过以后在 PR 正文写上一行 `Reviewed-Head: <审过的头，40 位>`（同一个脚本加 `-BodyFile` 生成）。格式见 [tools/pubrel/README.md](tools/pubrel/README.md)「发版 PR 和 GitHub 上的两个 workflow」。
- [ ] CI 补丁回放、一致性与隐私检查全部通过。需要本地复验时，使用下一节的同一组命令。

### 新引擎执行桥发版验收（下一版起）

仅在整包选择带新引擎执行桥时验这一节。先确认 [管理器 #478](https://github.com/ModAVD/ModAVDManager/pull/478) 和 [组包 #640](https://github.com/ModAVD/ModAVD/pull/640) 都进入候选版本。组包后核清单里新引擎的两件库均存在且哈希正确；不能只打包一件，也不能混入经典引擎的库。

在发版测试台用同一候选整包做 B4 回归，记录包版本、新引擎实例、双库校验和管理器状态。默认兼容名单仅明日方舟官服（`com.hypergryph.arknights`），随已启用实例的启动传入，不把开机后手工补装当作通过。按 ModAVDE2E 的组包后检查，验证官服走执行桥并进入主界面；另记重返未来：1999 的 Play 版进入主界面的结果，它是 x86_64 原生对照，不验证 ARM 转译。未测、未到主界面或结果不明不算通过。不测阴阳师；不替代无桥启动回归。

## 草稿与发布

组件的 tag 和草稿、本仓库的草稿、「发」以后的转正式都由维护者本机的发布脚本按「发版分支」的顺序做（tag 打在包里记的那个提交上，预检的输出里有，也记在输出目录 `snapshot.json` 的 `own` 里）。下面的 `-DraftRelease` 是不经发布脚本、组件都已发布时的老办法。

然后显式添加 `-DraftRelease` 重新生成并创建草稿：它只收组件都打了 tag 的包，隐私扫描不读缓存、全部重扫，草稿的 tag 指向 `release/<X>.<Y>`。已有本地输出时可以使用 `-Force`，它只重建有匹配所有权标记的本次输出目录；失败时保留现场。

```powershell
pwsh -NoProfile -File tools/pubrel/release.ps1 -Build 0.42 -Version <版本> -Sdk <SDK根目录> -Force -DraftRelease
```

- [ ] 草稿附件**恰好三个**：主包 ZIP、源码总包 ZIP、外层 `SHA256SUMS.txt`。
- [ ] 草稿建好后触发 `gh workflow run verify-release.yml --repo ModAVD/ModAVD -f version=<版本>`（[#134](https://github.com/ModAVD/ModAVD/issues/134)）：它在 GitHub 上下载附件，和 `release/<X>.<Y>` 上发版提交的 `release/<版本>.SHA256SUMS.txt`、`release/<版本>.md` 核对，再核发版 PR 正文写的审过的头和合并提交的树相同。没过不发布。
- [ ] **人工过目草稿后再发布**：目标标签/提交、版本号、两层校验表、附件字节数与摘要、源码对应关系、许可证、隐私报告、issue 链接、升级说明和分隔行以上的公告均正确。
- [ ] 经维护者确认后通过 GitHub 页面发布；自动脚本只创建草稿，不发布、不改仓库设置。
- [ ] 发布时 `close-released-issues.yml` 自动跑：按 tag 所在提交上的 `release/<版本>.issues.json` 逐条核修它的 PR 进了这一版，过了的关掉（或补评论）、附发布链接、去掉 `0-pending-release`；核不过的留着标签，列在 job summary 里。看一眼 summary；失败了修好以后 `gh workflow run close-released-issues.yml --repo ModAVD/ModAVD -f version=<版本>` 重跑，只补还没做的。`release: published` 用的是 tag 所在提交上的 workflow 文件，所以发版分支上要有 `close-released-issues.yml`（发布脚本第 1 步会核）；没有就只能发布后手动跑上面那条。
- [ ] 三个源码仓库的 `release/<X>.<Y>` 和 tag、默认分支暂时还在本机推（要能跨仓库写的凭据，没上 CI）。
- [ ] 发布后要改公告（例如补一条已知问题）就直接编辑 Release；分隔行和第一行机读注释不要删。

## 本地运行与 CI 相同的检查

在本仓库根目录执行，需要 Python 3.12、Git、到 AOSP 的网络连接。`<全新临时目录>` 必须尚不存在。

```powershell
python scripts/checks.py patches --work <全新临时目录>
python scripts/checks.py metadata
python scripts/privacy.py .
python -I tools/pubrel/test_release.py --work <全新临时目录>
python -I tools/pubrel/test_release_ci.py
```

最后两条是发版工具的失败路径单测和两个发版 workflow（核草稿、关 issue）的核对逻辑单测，CI 里也跑；改了 `tools/pubrel/` 或 `scripts/` 先在本地跑一遍。
维护者另用 `python scripts/privacy.py . --private-rules <仓库外的私有规则>` 加上私有规则扫一遍。

补丁检查会从 `android.googlesource.com` 按 `BASE.md` / `series.json` 浅取公开基准，不依赖维护者的对象库。
检查用的 CI 使用只读仓库权限、固定提交的 checkout action，无需配置 secret。两个发版 workflow 也只用 `GITHUB_TOKEN`：`verify-release.yml` 下载草稿的那个 job 要 `contents: write`（草稿只有能写的令牌看得见），不检出、不跑仓库里的代码，核对的 job 只读；`close-released-issues.yml` 只有 `issues: write`，其余只读。
