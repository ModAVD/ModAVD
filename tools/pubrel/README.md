# Windows 整包工具

**简体中文** | [English](README.en.md)

发版全过程见 [RELEASING.md](../../RELEASING.md)。本目录的脚本组装、核验并准备发版 PR，不发布任何组件。

## 工具与发版记录

在 main 检出运行发版链。PowerShell、Python、扫描器、组件配置、模板来自调用方。预检要求调用方的 `tools/` 和 `scripts/` 干净，正式发版还要求 HEAD 等于 `upstream/main`。发版工作树提供 `package/`（含 LICENSE 和 LICENSES）、`patches/`（含 BASE.md 和 series.json）、`incoming/`、`changelog.d/`、`manifests/`、窗口源码锁和运行时文件清单。同一发版线用 `git diff --quiet <上一版 tag> <发版分支头> -- package patches incoming changelog.d manifests tools/build/window-source-lock.json tools/build/window-runtime-files.txt` 决定是否需要 PR。用 `-DryRun -Until plan` 可在创建工作树前查看结果。

有变化或 SDK 的窗口按本版重编时，走 PR 并把记录提交到发版工作树的 `release/`。附件路径若在组包时产生新登记、清单改动或 incoming 删除，发版链会停止。换新工作目录加 `-RequireReleasePr` 重跑。没有变化时，发布工具从工作目录的 `release/` 上传以下附件，文件名前缀均为 `<版本>.`，另有标准包、full 包、源码包三个 ZIP 和原来的 `SHA256SUMS.txt`。

- `md`、`SHA256SUMS.txt`、`sources.SHA256SUMS.txt`、`assets.json`、`components.json`、`issues.json`，以及沿用登记存在时的 `engine-sources.json`。
- `assets.json` 同时是这一版的包列表：每个包有平台和是否 full，发布后按它核附件。0.59.0 及以前只有一个包，没有这两项。
- `changelog.json` 和 `changelog-held.json` 保存版本历史与暂缓说明。回归头相同但记录变了也要重测。

下一版按版本号选前一个 tag，即使多个 tag 指向同一提交。发版链将上一版需要的附件放在 `history/v<版本>/`，上一版有组件附件时，更新历史和暂缓说明也必须取自附件。读取时优先用 `ModAVD-<版本>-release-record.zip`，其次用带版本前缀的散件（当前仍按散件上传）；记录包损坏会报错，不回退。没有记录附件时，只有 tag 上存在本版的 `release/<版本>.md` 才读该提交的配置。查询或下载失败会停下。离线用 `-NoFetch` 时先把上一版带版本前缀的记录放到该目录。单独运行汇总和组包脚本时传同一份 `-Repository`、`-History` 和 `-Changelog`。

## 组件附件

发版链第 1 步从各组件已经公开的 Release 中按版本选最新（不取草稿，只有两款社区界面接受预发布），并在发版工作目录保存 `components.resolved.json`：每个组件的仓库、tag 和 tag 指向的提交。KernelSU 的 `upstream-*` 和 `ksu-src-*` 不是组件版本；InstallerX 沿用镜像自己的标签。管理器按组件自己的正式 tag 选择和冻结，不要求与整包同号。Windows 只下载对应的 ZIP 和 `SHA256SUMS.txt`；Mac 按同一提交取单独的 ARM64 ZIP，缺包就跳过该平台，不换版本。Linux x64 是独立管理器，不是整包。整包公告开头只报整包号，组件更新按上一个整包实际使用的 tag 计算。

如需暂缓某个组件，在 [`config/components.json`](config/components.json) 的组件条目下加 `"tag": "vX.Y.Z"`（InstallerX、社区界面使用各自标签）。没有 `tag` 就取最新；有则校验指定的 Release，同时记录「固定在 X，最新是 Y」。整包发版不回写这份配置。

没有 `tag` 的社区界面，选的是放得进 full 包的最新一版：先下载最新那版，按拼包时的要求核一遍，少了文件、换了格式或附件改了名，就往前找上一个能用的。批准页写明用的是哪一版、最新那版为什么放不进去，解析表里记在 `unusable`。下载失败不算放不进去，照样停下。所有版本都放不进去也停下。

```powershell
python -I tools/pubrel/release_tools.py resolve-components --version <整包版本> --output <工作目录>/components.resolved.json
python -I tools/pubrel/release_tools.py fetch-components --resolved-components <工作目录>/components.resolved.json --component-cache <缓存目录> [--next-engine <Next ZIP>]
```

同一轮发版的公告、组包、issue 核对和发版 PR 都用该文件。续跑默认复用；显式传入的表与已保存的不一致会报错。发版链和单独运行的 `release.ps1` 都只在确认要在线换组件时给 `-RefreshComponents`，并重打包和回归。发版记录包含 `<整包版本>.components.json`；`issues.json` 仍保留兼容 tag 清单。两处都缺少精确组件记录时停止。

如指定必须带的管理器改动，在线预检可以给 `-RequiredManagerPr <PR号>`；未合入所选 tag 或离线无法核验时停止，不会改写冻结表。

附件放 `<缓存目录>/<名字>/<tag>/`，`.sources/<名字>/<tag>/` 保存对应 Git 提交，跨版说明用得到的旧 tag 也要存在于当前源码缓存。许可证文本在 `package/LICENSES`，包清单按实际文件记录大小和 SHA-256。KernelSU 另按选中的管理器版本读取 profile.go，核对运行时附件的哈希和大小。InstallerX 镜像必须同时有 APK 和对应源码归档。

离线用 `-ComponentsDir` 与其中的 `components.resolved.json`，或再用 `-ResolvedComponents` 指定解析表；不会重新查询最新版本。Next 运行时 KernelSU 附件由 `fetch-components --next-engine` 一并准备，或给 `-KernelsuNextDir`。

桥与预读附件来自 ModAVDBridge；经典文件落在 `sdk/emulator/resources/modavd/`，Next 双库落在 `sdk/emulator/engine-next/bridge-next/`。两种包都会带预读；明确指定 `-NoNextBridge` 才不放入 Next 双库，相关更新说明也保留到下次。SDK 编译不再暂存这些组件。

Windows 新引擎默认取 `ModAVD/ModAVDDigitalis` 最新正式 Release，要暂缓就写 `tag`。组件发布前就要测好。在线时，ZIP 和 `SHA256SUMS.txt` 无论来自缓存还是刚下载，都必须匹配 GitHub Release API 各自的 `digest`。预检用 `SHA256SUMS.txt` 核对 `modavd-digitalis-<版本>.zip`，再核对内层 `SHA256SUMS`、文件集合和元数据。内层清单不得超过 16 KiB，`system/` 文件解压后合计不得超过 32 MiB，且必须包含 `system/lib64/libberberis_arm64.so` 和 `system/bin/berberis_program_runner_binfmt_misc_arm64`。若选中的管理器提交仍声明 `DigitalisDigest`，内层清单的摘要还必须与它一致。组件原样解到 `sdk/emulator/engine-next/digitalis/`，这是保留目录，引擎 ZIP 不得自带。源码包收组件 tag 的源码，`SOURCES.json` 记录上游提交，不归档整棵 AOSP。macOS 和 Linux 不装这个组件。

## 只用已发布的成品拼包

引擎和窗口编好后，用 [`publish-prebuilt.ps1`](#在哪台电脑上编怎么上传) 传到 [ModAVDPrebuilts](https://github.com/ModAVD/ModAVDPrebuilts) 的 Release，再在 [`config/package-inputs.json`](config/package-inputs.json) 登记 tag 和每个文件的 SHA-256。没重编的不用重新登记，后面的版本接着用旧 tag。之后拼 Windows 整包不需要本机源码树，发版链也按这份登记表取引擎、窗口和共享文件，不用给路径：

- **GitHub Actions**：手动触发 [`package-windows.yml`](../../.github/workflows/package-windows.yml)，填整包版本和发版分支上的提交（更新内容要已经汇总好）。它只有读权限，不建 Release；标准包、full 包、源码包和记录各是一个 artifact，留 30 天。登记时[没写版本号](#不写版本号)的 Linux、macOS 包也在这次运行里盖上版本，每个文件一个 artifact。发版链用 `-PackageRun` [接收记录](#接着用-github-上拼好的包)。
- **本机**：`package-from-releases.ps1 -Version <版本> -Content <提交> -WorkRoot <空目录>`，做的事相同。重拼已发布的版本来比对时加 `-Rebuild`，工作流里是勾选 `compare`。

各样输入从哪来：

| 输入 | 来源 |
|---|---|
| 组件 | 各组件的 Release。发版提交里有 `release/<版本>.components.json` 就按它取，没有就取最新 |
| 新引擎、窗口 | ModAVDPrebuilts 的 Release |
| `qemu-img.exe` 等共享文件 | v0.53.0 的整包和源码包 |
| 源码基线 | 从已发布的两个源码包里取，逐个对 `mas30.SHA256SUMS.txt` 和 `next-source-lock.json` 里的哈希；标着 `git-archive` 的从登记的公开提交生成 |
| 窗口源码的核对 | 按 `window-source-lock.json` 只拉锁定的提交，约 1 MB，不检出源码。窗口清单里的版本比这一版早，就是沿用，再取那一版发布的整包来比 |

隐私扫描只用公开规则，`logs/privacy.json` 里记着 `"rules": "public"`。私有规则不进 GitHub，也不用在本机补扫：包是用已经公开的 Release 和提交拼的，更新说明合 PR 时扫过。只有手写的 `-Note`、`-NoteEn` 和 `-MinorReason`、`-MajorReason` 是新的，发版链在提交之前用私有规则扫。

`release-chain.ps1` 的 `-NextEngine`、`-WindowArchive` 这些路径参数留给离线测试和试包。正式发版时给了路径，文件的哈希必须和登记的一致。

PR 改了这几个脚本或登记表时，工作流会把登记的版本重拼一遍，和已发布的整包逐个文件比：程序文件必须全部相同，`modavd-src.tar.xz` 里的源码也逐个文件比；许可和源码说明由工具生成，有差异只列出来；发布后才登记进 `next-source-lock.json` 的源码文件也只列出来。0.59.0 及以前只有一个带社区界面的包，拿它和重拼的 full 包比：清单不再登记社区界面、多一份 `LICENSES/ModAVD-community-NOTICE.txt` 是预期的，社区界面的文件照样逐个比。`content` 填那一版组包时用的发版提交；还没发布的版本先不写 `content`，PR 上就不拼。

只有走发版 PR 的版本能这样拼。发版记录挂在 Release 附件上的版本没有一个提交带着汇总好的更新内容和组件表，`content` 没有可填的：不登记它，登记表留着上一个能重拼的版本。

## 在哪台电脑上编、怎么上传

引擎和窗口在哪台 Windows 电脑上编都行。除了两份编译说明里要装的工具，那台电脑只要主仓的公开检出、PowerShell 7.3、Python 3.12 和 `gh`，不用本机配置，也不用私有规则；要在那里拼整包试，再装 7-Zip。

1. 登记补丁、窗口锁的 PR 先合进 main，那台电脑检出这个公开提交，照[编新引擎](../build/next/README.md)、[编窗口程序](../build/README.md)编。编新引擎要带 `-Version <这一版的版本号>`，不带就是 `dev`，传不上去。
2. 成品的两个文件放进一个目录，上传。先加 `-CheckOnly` 看一遍，再去掉它：

   ```powershell
   pwsh -NoProfile -File tools/pubrel/publish-prebuilt.ps1 -Kind engine -Version <版本> -Artifacts <目录> -PublicRulesOnly -CheckOnly
   ```

   脚本把 ZIP 和清单复制到临时目录，记下 SHA-256，用同一份副本核对补丁组、窗口锁、许可证说明和公开的源码提交，扫描后上传。`-Kind window` 传窗口。没有源码基线时它自己从已发布的源码包取，要多下约 1.8 GB。脚本结束前别在原目录重编，文件有变动就会停。

   上传中断后先核对 ModAVDPrebuilts 上这个 tag 的草稿。重跑时，只有草稿的标题、说明和三个附件都与本次相符才会接着发布。确认草稿不完整或不符，手动删除这份草稿后重跑。已经发布的不可更改。传错了，或者上机没过、同一个版本重编了，加 `-Rebuild 2`（再有下一次就是 3）另传一份：tag 多 `-r2`，成品里的版本不变，登记表改用新的这份。
3. 登记：同一条命令把核过的哈希写进那份检出的 `package-inputs.json`。那台电脑的令牌只能写 ModAVDPrebuilts、开不了主仓的 PR 时，在平时开 PR 的电脑上只写登记表：

   ```powershell
   pwsh -NoProfile -File tools/pubrel/publish-prebuilt.ps1 -Kind engine -Version <版本> -FromRelease
   ```

   `-FromRelease` 要求版本已发布且不可变。它只下载清单和 `SHA256SUMS.txt`，用 GitHub 给的大小和摘要核对，再核清单里的版本、ZIP 的大小和哈希，以及校验文件里的两条记录。加 `-CheckOnly` 可只核对、不写登记表。

4. 整包照旧[在 GitHub 上拼](#接着用-github-上拼好的包)。要在那台电脑上拼一份试，用 `package-from-releases.ps1`，加 `-CheckHome`。

令牌用只给 ModAVDPrebuilts 一个仓库 Contents 读写权限的细粒度令牌，放在 `GH_TOKEN` 里；读别的公开仓库不用另外给权限。

**用哪种规则扫**：默认一定要有私有规则，没有就停。`-PublicRulesOnly` 给没有私有规则的电脑用，要明确给；配了私有规则的电脑不收它。它用公开规则扫，再加一条：这台电脑自己的用户目录，不管斜杠怎么写、有没有盘符、是不是 8.3 短名都算。给别的规则登记的例外对它不算数，要按文件哈希单独登记；现在只有 Qt 源码包里本来就写着 Administrator 的两个上游文件。`package-from-releases.ps1` 的 `-CheckHome` 查的是同一条，`logs/privacy.json` 里记着 `"own_home": true`。

引擎不在本机编时，发版链找不到编译用的提交，回放源码只核提交数和最后的树，都要和登记的一致；在本机编的照旧逐个提交比。

## 接着用 GitHub 上拼好的包

发版链可以不在本机打包，接着 `package-windows.yml` 拼好的往下走。只下载记录（不到 1 MB），整包留在 GitHub 上。一版跑一次工作流：

1. 跑发版链，加 `-Until changelog`。它把汇总好的更新内容和选定的组件表提交到发版分支上，再打印两条命令。给了 `-Note`、`-NoteEn` 或版本理由时，先用私有规则扫这几段。
2. 跑这两条命令：把提交推到自己的 fork，再触发工作流。GitHub 从主仓的地址取得到 fork 上的提交，不用先开 PR。
3. 工作流跑完，用第 1 步的命令去掉 `-Until changelog`，加 `-PackageRun <运行号>` 接着往下。续跑不用再给；要改回本机打包，就换一个 `-WorkRoot`。

拼包时在工作流里核对：

- 解包以后的内容：标准包、full 包和各自的目录逐个文件相同，full 包去掉社区界面就是标准包，清单逐字节相同（`verify-zip`，`release.ps1` 第 3 步）。校验表和公告在第 6、7 步生成，第 8 步用公开规则扫全部文件。
- 上传之前（`ci_package.py record`）：三个 ZIP 的大小和 SHA-256 再对一遍校验表，两份 `modavd-manifest.json` 从 ZIP 里取出来放进记录，记录之间互相核对。

接收时核对这些，任何一项不对就停：

- **来源**：GitHub 记录的是主仓的 `package-windows.yml`、在 main 上手动触发、成功跑完；记录的 SHA-256 和 GitHub 给的相同；用的工具和现在 main 上的相同。
- **做包的输入**：版本、内容提交、新引擎、窗口、组件表和扣下的补丁都是这一版选定的。组件在本机从各自的 Release 重新核一遍。
- **记录**：校验表、`release-assets.json`、公告、两份清单和 `snapshot.json` 说的是同一份包；公告用本机的更新内容重做一遍，要逐字节相同。续跑时再核一次。

记录里的哈希和 GitHub 上的真实文件，在[建草稿](#在-github-上建草稿)时核。要在本机用哪个包，照发版链打印的命令单独下，它会对着记录核哈希：

```powershell
python -B -I tools/pubrel/ci_package.py package --version <版本> --run <运行号> --output <打包输出> --folder <放哪里> [--which full]
```

接收以后不再重打。发版分支上再提交补丁登记和发版文件，包也不变，所以回归测的和最后发布的是同一份 ZIP。发版分支上进了别的改动，就要用新的提交再跑一次工作流。下载的记录留在 `<WorkRoot>/ci/`，GitHub 上过期以后也能重新接收。

**拼包的运行不要点 Re-run**：每拼一次，ZIP 的哈希都不一样。已经接收过的，按记录的哈希还找得到第一次的文件，直到它过期；还没接收的，接收到的会是新的那份。artifact 过期了（30 天）或被删了，就用同一个内容提交重新触发一次工作流，换成新的运行号用 `-PackageRun` 重新接收，再重新提交发版记录。

进包内容没变、发版记录挂附件的版本，和给了 `-KernelsuNextDir`、`-NoNextBridge` 的版本，GitHub 上拼不了，在本机打包。前一种加 `-RequireReleasePr` 走发版 PR 就可以。`-MinorReason`、`-MajorReason` 照发版链打印的命令一起交给工作流（会公开，打印之前先用私有规则扫），接收时核对两边写的相同。

### 从头到尾都在 GitHub 上

多数版本由 [`release.yml`](../../.github/workflows/release.yml) 发，怎么点、哪些版本发不了见 [RELEASING.md](../../RELEASING.md#在-github-上发)。它跑的是同一个 `release-chain.ps1`，加 `-Unattended`：不读本机配置，源码基准从已发布的源码包取，一律走发版 PR，发版 PR 的头直接写成 `Reviewed-Head`；引擎、窗口或它们的补丁变了却不是为这一版编的，或者什么都没变，就停。工作流分两个任务：`plan` 只能读，把要发的内容写进摘要，试跑也在里面；`release` 要批准，重新做一遍，做出来的提交和摘要里的不同就停。其余步骤（推送、触发拼包、等 CI、合并、核草稿、公开、并回）在 `release_on_github.py`，每个子命令对应工作流里的一步。

预览版（`X.Y.Z-beta.K`）由 [`preview.yml`](../../.github/workflows/preview.yml) 发，怎么点见 [RELEASING.md](../../RELEASING.md#预览版)。`preview_release.py` 不拼包：它取一次跑完的 `package-windows.yml` 的包，把 `modavd-manifest.json` 里的版本号换成预览版的，别的文件有一个不同就停。这里别的工具都不收带后缀的版本号，预览版的 tag 也不算一版。

换了引擎或窗口的版本要跑两次。`start` 看版本号第三位是不是 0（重编了引擎）和发版分支上的窗口源码锁，输出 `gate`：`make` 是这次只做到发版 PR，`hand-over` 写出要回归的包就结束；`ready` 是发版 PR 已经做好、正文里的 `Regression` 那一行对得上它的头和拼包运行，由 `tested` 核对它和批准时看到的一样，直接往下合并，不再跑发版链。那一行由发版链写成 `pending`，重写正文时对得上的留下，对不上的作废。

它不存状态，每一步先看 GitHub 上这一版已经有什么。发版提交用固定的作者和时间，同样的输入做出同一个提交号，所以续跑时推上去还是那条分支，混进了别的提交就推不上。组件表和 issue 名单以推上去的为准，不重选；推上去的接不上这次做的，在批准前就停。

合并收不回来，所以公开要用的都在合并前核：记录、组件的 Release、后续的工作流、那次拼包的文件。合并以后 `release/<X>.<Y>` 又进了提交没关系，归下一版。只有三种合了不算、同一个版本号重新做，都只在还没有 tag 时：发版记录不是这个 PR 带进来的，说明不是工作流做完的；合并的那一刻分支正好前进，记录说的不是合进去的内容；拼包的文件没了。最后一种也是退路：合了以后有别的问题过不去，把拼包的运行整个删掉就重新做。

### 推引擎源码

重编了引擎的版本，四个源码仓库各得一个新分支和 tag：ModAVDGoldfish 是 `release/<X>.<Y>`、`v<版本>`，ModAVDQemu、ModAVDGfxstream、ModAVDLibslirp 是 `next/release/<X>.<Y>`、`next-v<版本>`。`engine_sources.py` 从上一个引擎版本的 tag 开始，打上 `patches/engine/` 里新增的补丁：

- 开发版 PR 之前做一遍，只核对，不推；合并以后用合进去的提交再做一遍，然后推。提交者固定、日期用补丁自己的，两遍得到同样的提交。
- 核对：上一版的 tag 和它的 `patches/series.json` 对得上，带过的补丁一个字节没变、新的都加在后面，最后的树和补丁数等于登记的。换了基线、第一次带的补丁组，接不上就停。
- 只新建，不改、不强推。先看完四个仓库再动第一个：名字已经被别的提交占了就停；是同一个提交就跳过，所以推到一半停下的可以接着做。
- 没有新补丁的仓库也建，指向原来的提交。

`release-chain.ps1` 在维护者的电脑上用它自己的回放，不走这里。

### 在 GitHub 上建草稿

发版 PR 合进 `release/<X>.<Y>` 以后，手动触发 [`release-draft.yml`](../../.github/workflows/release-draft.yml)，填版本、发版提交（发版 PR 的合并提交）和 `package-windows.yml` 的运行号。它从那次运行取 Windows 的包和源码包，从登记表里的 Release 取 Linux、macOS 的（登记时没写版本号的也在那次运行里），建一份草稿，不用谁先下载再传回去。[release.yml](../../RELEASING.md#在-github-上发) 和维护者的发布脚本会替你触发、等它跑完。

- 放哪些文件、每个多大、哈希和发布说明，都以发版提交上的 `release/<版本>.*` 为准；取来的文件有一个对不上就不建。这个提交必须在受保护的发版分支的历史里。
- 版本已经有草稿或 Release 就停，不改已有的。建到一半失败的，把草稿删掉再跑。
- 它不发布、不建 tag、不运行包里的任何东西。建完由发布脚本照同一份记录再核一遍，在发版提交上建好 tag，然后才公开。不要在网页上直接点发布，那样 tag 会落在 main 上。
- 三个 Windows 文件各在一个 artifact 里，逐个下载核对。拼包的运行被点过 Re-run 时，几次的 artifact 都在，取哈希对得上的那份。本机打的包、发版记录挂附件的版本用不了它，从本机上传。artifact 过期了从本机也补不出同一份，要[重新拼、重新接收](#接着用-github-上拼好的包)。

## Linux 和 macOS 整包

Linux x64 的包由 `ports/linux/` 打好，macOS arm64 的由 `ports/macos/` 打好，发版工具只接收：放进同一份草稿、校验表、公告和发布后的核对。发版链不下载它们，只记大小、哈希和从哪个 Release 取。每版带不带，看 [`config/package-inputs.json`](config/package-inputs.json) 里各平台自己的一节（`linux-x64`、`macos-arm64`）：登记了 `package`、[没写 `version`](#不写版本号)的，没带过就带；写了的，`version` 等于这一版才带。这一版不带，其余平台照常发。两个平台互不影响，可以只带一个。发版链的预检会逐个写明带不带、从哪里取。改登记表自己那一节就够，不用改这里的脚本。

做包的人从头到尾要做的：[取输入](#取输入)、写好公告片段、打包、[自查](#自查)、[发到 Release 并登记](#出包和登记)。一般不写版本号，做好就登记，下一个在 GitHub 上拼 Windows 包的版本会自动带上。写了 `version` 又没赶上的，要按下一版重新打包。

### 交什么

目录里正好两个文件，一个平台一个目录：

| 平台 | 整包 | 源码 | 公告片段 |
|---|---|---|---|
| `linux-x64` | `ModAVD-X.Y.Z-linux-x64.tar.gz` | `ModAVD-X.Y.Z-linux-x64-sources.tar.gz` | `ports/linux/RELEASE-NOTES.md` |
| `macos-arm64` | `ModAVD-X.Y.Z-macos-arm64.zip` | `ModAVD-X.Y.Z-macos-arm64-sources.tar.gz` | `ports/macos/RELEASE-NOTES.md` |

- **Linux 整包**：所有文件都在 `ModAVD-X.Y.Z-linux-x64/` 下，里面有 `modavd-manifest.json`，`version` 是 `X.Y.Z`（不带 v），`platform` 是 `linux-x64`。
- **macOS 整包**：就是 [`ports/macos/release.py`](../../ports/macos/release.py) 生成的更新归档，管理器按这个文件名找更新（见 [macOS 发行指南](../../docs/macos/RELEASE.md)）。文件直接放在 ZIP 根目录，带 Unix 权限。根目录的 `modavd-update-manifest.json` 里 `format` 是 `modavd-macos-update-v1`，`platform` 是 `macos-arm64`，`version` 是 `X.Y.Z`（不带 v），`files` 逐个列出包里的文件，`units` 列出更新时整个替换的目录和文件，至少有 `sdk/emulator`、`ModAVD.app`、`tools`、`modavd-manifest.json`；包里的 `modavd-manifest.json` 写同样的版本和平台。用 ad-hoc 签名就可以交，不要求 Developer ID 和公证（见 ModAVD/ModAVD#30）：`release.py` 不加 `--distribution`，第一次打开怎么放行写进公告片段。
- **源码包**：对应的源码，两个平台都是 tar.gz。
- **公告片段**：公告里这个平台那一段，写怎么安装、要另外准备什么。中文在前，英文在后，不超过 2000 字，标题只用四级和以下，不写 HTML 注释和哈希。先合进 main，发版时原样放进公告。

### 不写版本号

包做好就登记，下一个在 GitHub 上拼 Windows 包的版本会自动带上，不用猜它是几。和写版本号的只差这几处：

- 登记表那一节不写 `version`。Linux 的两个文件叫 `ModAVD-linux-x64.tar.gz`、`ModAVD-linux-x64-sources.tar.gz`，macOS 的叫 `ModAVD-macos-arm64.zip`、`ModAVD-macos-arm64-sources.tar.gz`。
- 包里该写整包版本的地方写 `0.0.0`，只能在这些地方：Linux 的最外层目录 `ModAVD-0.0.0-linux-x64/`、`README.md`、`README.en.md`、`modavd-manifest.json`；macOS 的 `README.zh-CN.txt`、`modavd-manifest.json`、`PACKAGE-MANIFEST.json`、`modavd-update-manifest.json`。打包脚本照常跑，版本号给 `0.0.0`，最后给两个文件改名。自查会找出写在别处的；程序里的不查，不要把整包版本编进程序。
- 签过名的文件改不了。macOS 包要用官方管理器组件打（`ports/macos/package.py --manager-component`），`Info.plist` 里是管理器自己的版本。从源码编管理器的包把整包版本写进了 `Info.plist`，登记时就会被拒。
- `modavd-manifest.json` 的 `components` 里要有管理器的版本（`manager` 的 `version`），带 Digitalis 的也写上（`digitalis` 的 `version`）。发版工具把它们写进公告，因为可能比 Windows 包里的旧。
- 下面自查、取输入的命令里，`--version` 给 `0.0.0`。
- 公告片段里不写整包版本号。源码包发版时只改文件名，里面也不要写。

发版时怎么做：

- 拼 Windows 包的那次运行（`package-windows.yml`）下载登记的包，把 `0.0.0` 换成这一版，重算清单里变了的条目，重新打包，再按这一版自查一遍。两次打出来的压缩包哈希可能不同，所以一版只盖这一次，发版记录、校验表、草稿和公开后的核对用的都是这几个文件。
- 同一个包只发一次。`release/<版本>.assets.json` 的 `registered` 记着那一版的包是用哪两个登记的文件做的。最近一个带这个平台的版本用的就是现在登记的这两个，就不再带，预检写明是哪一版带过。重新打了包、换了登记，下一版又会带上。
- 只有在 GitHub 上拼 Windows 包的版本盖得上。在本机打包的、发版记录挂附件的和[不带 Windows 的版本](../../RELEASING.md#不带-windows-的版本)都不带它，预检写明原因。要带，就按那一版重新打包，写上 `version` 登记。
- 等回归的版本，发版 PR 做好以后再换登记不影响它，新包归下一版。

想先看看盖出来是什么样，在本机跑：

```sh
python3 -I tools/pubrel/platform_packages.py stamp --version X.Y.Z --assets <目录> --output <已有的目录>
```

### 自查

```sh
python3 -I tools/pubrel/desktop_package.py --version X.Y.Z --assets <目录>
```

只要 Python 3.12 和这个仓库，Linux、macOS、Windows 都能跑，按文件名认是哪个平台。登记的时候 GitHub 用同一段代码再核一遍，通过就能收。它打印两个文件的 SHA-256。核对这些：

- 文件名、普通文件、不为空、小于 2 GiB，两个文件都能完整读到底；
- 成员路径安全，没有重复；整包里只有目录、普通文件和指向包内的相对链接；
- 清单里的版本和平台，macOS 还有格式。Linux 清单的其他字段和两个平台的包里还有哪些文件都不看，由 `ports/` 自己核；
- 只对 macOS，下面这些更新器也会核，不对就拒收：
  - 每个文件都有 Unix 权限，没有 setuid 这类特殊位；权限、大小、内容、链接目标和清单里写的一样，不多不少；
  - 必需的 `units` 都在，没有更新器不认识的；每个文件都属于其中一个，每个都不为空；清单里有模拟器的 `build`；
  - 路径只用英文字符，没有只差大小写的文件或目录；
  - `.app` 里的相对链接照常可以用，会顺着链接一步步核：不能指向不存在的文件，也不能绕出它所在的那个单元；
- 签名和程序的架构这里核不了，由 `ports/macos/release.py` 在 Mac 上打包时核：默认只核签名完整、程序是 arm64，加 `--distribution` 才核 Developer ID 和公证；
- 上面那段公告；
- 公开规则的隐私扫描。源码包里的 `.tar`、`.tar.gz`、`.tar.xz`、`.tar.bz2` 会再展开一层扫；
- 主目录路径。Linux 整包里不能有 `/home/<名字>/`，`runner` 和上游 FFmpeg 带的 `user`、`usr` 除外；macOS 整包里不能有 `/Users/<名字>/`，`runner` 和管理器提示里举例的 `you` 除外。源码包里上游文件本来就有很多人名，只查运行这条命令的用户自己的主目录，所以**在自己机器上编的，就在那台机器上自查**。

发版时不再扫。私有规则只有维护者有，也不认识打包的人，认不出他的主目录，要靠这里查。登记之前由维护者决定要不要另外用私有规则扫，默认不扫；要扫就设好 `MODAVD_PRIVATE_RULES` 再跑同一条自查命令。上游自带、确认能留的，在 [`privacy-allowlist.json`](../../scripts/privacy-allowlist.json) 加一条：`path` 是包里的路径（Linux 的不带最外层目录），`rule` 和 `string_sha256` 照报错里写的填。

### 取输入

打包要用的成品也登记在同一节，名字自己定。macOS 的写在 `macos-arm64` 一节，写法相同：

```json
"linux-x64": {
  "version": "X.Y.Z",
  "flutterui": {"repo": "ModAVD/ModAVD-FlutterUI", "tag": "<tag>", "files": {"<文件名>": "<SHA-256>"}},
  "window": {"repo": "ModAVD/ModAVDPrebuilts", "tag": "window-linux-x64-vX.Y.Z", "files": {"<文件名>": "<SHA-256>"}}
}
```

```sh
python3 -I tools/pubrel/package_inputs.py --version X.Y.Z --platform <linux-x64 或 macos-arm64> --output <目录>
```

每一项下载并核对到 `<目录>/<名字>/`，打包脚本直接从那里读。没有要登记的输入，这一步就跳过。GitHub 的机器编不了的成品，不管哪个平台，一律放 [ModAVDPrebuilts](https://github.com/ModAVD/ModAVDPrebuilts)；编得了的，在 ModAVD 的哪个公开仓库出由做的人定。

### 出包和登记

从哪里出包由打包的人定，两条路都从自查开始、到登记结束。下面的 `<平台>` 是 `linux-x64` 或 `macos-arm64`：

- **GitHub Actions 能打**：工作流放在主仓或自己那个组件的仓库，在主仓就叫 `.github/workflows/package-linux.yml`、`package-macos.yml`：手动触发，输入 `version`，只有读权限，先跑上面两条命令取输入、自查，再传 artifact `ModAVD-X.Y.Z-<平台>`，里面就是那两个文件。下载下来，发到那个仓库的 Release。
- **只能在自己的机器上打**：打好、自查，发到 ModAVDPrebuilts 的 Release，说明里写清系统、工具链版本和完整命令。

然后：

1. Release 的 tag 用 `package-<平台>-vX.Y.Z`。先建草稿，两个文件传齐、核过哈希再发布，不标 Latest。放在主仓时标成 Pre-release，免得应用内更新提前看到它。
2. 在自己那一节加上 `package`，开 PR。介绍这个包的 `changelog.d` 说明也放进来。[不写版本号](#不写版本号)的，tag 里的版本换成日期这类自己分得清的编号：

   ```json
   "linux-x64": {
     "package": {"repo": "ModAVD/ModAVD-PrismUI", "tag": "package-linux-x64-20270102", "files": {
       "ModAVD-linux-x64.tar.gz": "<SHA-256>", "ModAVD-linux-x64-sources.tar.gz": "<SHA-256>"}}
   }
   ```

   只给某一版的，`version` 写那个整包版本：

   ```json
   "macos-arm64": {
     "version": "X.Y.Z",
     "package": {"repo": "ModAVD/ModAVDPrebuilts", "tag": "package-macos-arm64-vX.Y.Z", "files": {
       "ModAVD-X.Y.Z-macos-arm64.zip": "<SHA-256>", "ModAVD-X.Y.Z-macos-arm64-sources.tar.gz": "<SHA-256>"}}
   }
   ```

3. PR 上和合进 main 以后，[`desktop-package.yml`](../../.github/workflows/desktop-package.yml) 各跑一次：下载登记的两个文件，核哈希，跑自查。发版链只收在 main 上通过的，没通过就停；要再核一遍，在 main 上手动触发它。
4. 发这一版时就会带上。大小和摘要取自 GitHub 的 Release 接口，要和登记的一样。重打了包就换 tag 重新登记；登记的 Release 不能再改附件。文件名里有整包版本的，改跟下一版发时要按新版本重打。

某一版不带某个平台时，只和它有关的改动（`ports/linux/`、`tests/linux/` 或 `ports/macos/`、`tests/macos/`，以及登记表里它那一节；同一个改动里的文档、`.github/` 和 `tests/contracts/` 不影响判断）的更新说明会自动扣下，留给下一个带它的版本。这是按加入说明的那个提交改了哪些文件判断的，所以说明要和它讲的改动放在同一个 PR，也别和其他平台的改动混在一起：两个平台都改了的，只要带其中一个就会公布。

发版链的 `-DesktopAssets <目录>` 不看登记表，在本机自查并使用目录里的两个文件，只能和 `-DryRun` 一起用来试。两个平台一起试就给两个目录，用逗号隔开。

## 组装和核验

- 发版只组仅新引擎的包：`release.ps1 -Build 0.53 -Version <整包版本> -NextOnly`，再给 `-NextEngine` 与 `-NextEngineManifest`，独立窗口的 `-WindowArchive`、`-WindowManifest`、`-WindowSource`，以及 `-NextSharedRuntime`、`-NextSharedSources`；原样沿用较早版本发布的窗口时再加 `-WindowReusePackage <该版正式整包 ZIP>`（见 [编译说明](../build/README.md#沿用已发布的窗口不换锁)）。带 `-Sdk` 的双引擎组包不再用于发版。
- 每版有哪些包列在 `snapshot.json` 的 `packages` 里，校验表、公告和发布核对都按这份列表。规则在 `release_records.py`：带 Windows 就必须是下面两个，别的平台各一个，可以缺，但不能一个平台都没有。包名和扩展名在那里的 `EXTENSIONS`；再加平台时，`desktop_package.py` 里的核对和维护者的发布工具要一起改。Windows 的两个包：
  - `ModAVD-<版本>-win-x64.zip`：标准包，只带官方管理器，给 Mirror 酱、更新器和 GitHub。
  - `ModAVD-<版本>-win-x64-full.zip`：标准包原样加上社区界面，只在 GitHub。两个包的 `modavd-manifest.json` 逐字节相同，不登记社区界面。
- full 包在核对过的标准包副本上追加文件做成。追加的文件在输出目录的 `release/ModAVD-<版本>-win-x64-full/`，只有登记过的那几样和 `LICENSES/ModAVD-community-NOTICE.txt`。`verify-zip` 核对：标准包里没有社区界面的任何痕迹，full 包去掉这些文件后和标准包逐文件相同，这些文件的哈希等于选定的 Release。
- 加一款社区界面：在 [`component_pins.py`](component_pins.py) 的 `COMMUNITY` 加一项，在 [`config/components.json`](config/components.json) 加上仓库，写一份 `config/notice-community-<名字>.txt`（许可证和源码位置）。它的 Release 要有 `<仓库名>-<版本>-win-x64.zip`，里面带 NOTICE 和 AGPL-3.0 全文的 LICENSE。
- `collect-changelog.ps1` 比较前后两版整包的组件版本。公告将变化的组件及其 changelog 条目统一放在末尾的「组件更新」，机读注释仍包含全部条目。英文条目的行尾写上 PR 作者的 GitHub 用户名，联网查；查不到只警告、不写，带 `-ComponentsDir` 离线准备时不查。手动扣下的说明会继承，需带出时明确传 `-Unhold <仓库>:<文件>`。
- 只有 InstallerX 或社区仓库引用的 issue 不会自动关闭。补上能证明修复随包发出的自有 PR 或提交引用；修复只在外部仓库时，人工核实后关闭。
- `release-chain.ps1 -Until package` 先解析、汇总再组装，可按 `replay`、`issues`、`release-commit`、`pr` 继续生成发版文件与 PR。改了本轮组件解析结果或其他组包输入须重新组装。
- `-DryRun` 无远端写操作，并不阻止查官方版本、下载已发布附件或只读查询工单。离线准备使用 `-NoFetch -ComponentsDir ... -Until package`，还要给齐引擎、窗口和共享文件的路径，不给就会联网下载登记的成品（约 1.7 GB，下过的不重下）。仅 Next 对正式过渡版的现有只读验证仍然执行。
- 源码包从所选组件 tag 的确切提交归档，InstallerX 用同 Release 的对应源码。`modavd-manifest.json.components` 记录标准包里各组件的仓库、版本、APK 版本码（仅 APK）和实际文件 `size`/`sha256`。发布计划与 issue 清单保留实际 tag。

### 沿用已发的新引擎成品

同版成品仍必须与当前补丁登记一致。小版本如果不重编，可传原来的新引擎 ZIP 和构建清单：组包仍核 ZIP 大小、SHA-256、内部标记与每个文件。成品是更早的版本编的，就从那个版本起按版本号升序选第一个摘要、补丁基线、数量和树全部匹配的正式发行标签，不管补丁登记后来动没动。源码包附旧标签的准确补丁和登记，发版链只问 GitHub 核组织源码仓库的旧标签，不回放或再发它们，也不要本机的源码克隆。没有可核登记就停。再次重编会从实际发布的旧源码头接着打。

这一版未带的补丁、相关更新说明和 issue 会留到重编；说明不能自动对应时，要先核对，再用 `-Hold ModAVD:<文件名>`。日志、发版 PR 和公告会说明沿用的版本。要强制重编时，给 `release-chain.ps1` 或 `release.ps1` 加 `-RequireRebuiltEngine`。
