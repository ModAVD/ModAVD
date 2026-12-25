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

引擎和窗口在本机编好后，传到 [ModAVDPrebuilts](https://github.com/ModAVD/ModAVDPrebuilts) 的 Release，再在 [`config/package-inputs.json`](config/package-inputs.json) 登记 tag 和每个文件的 SHA-256。之后拼 Windows 整包不需要本机源码树：

- **GitHub Actions**：手动触发 [`package-windows.yml`](../../.github/workflows/package-windows.yml)，填整包版本和发版分支上的提交（更新内容要已经汇总好）。它只有读权限，不建 Release；整包、源码包和记录放在这次运行的 artifact 里，留 7 天，下载后照常回归。
- **本机**：`package-from-releases.ps1 -Version <版本> -Content <提交> -WorkRoot <空目录>`，做的事相同。重拼已发布的版本来比对时加 `-Rebuild`，工作流里是勾选 `compare`。

各样输入从哪来：

| 输入 | 来源 |
|---|---|
| 组件 | 各组件的 Release。发版提交里有 `release/<版本>.components.json` 就按它取，没有就取最新 |
| 新引擎、窗口 | ModAVDPrebuilts 的 Release |
| `qemu-img.exe` 等共享文件 | v0.53.0 的整包和源码包 |
| 源码基线 | 从已发布的两个源码包里取，逐个对 `mas30.SHA256SUMS.txt` 和 `next-source-lock.json` 里的哈希；标着 `git-archive` 的从登记的公开提交生成 |
| 窗口源码的核对 | 按 `window-source-lock.json` 只拉锁定的提交，约 1 MB，不检出源码 |

隐私扫描只用公开规则，`logs/privacy.json` 里记着 `"rules": "public"`。私有规则不进 GitHub，**发布前要在本机用私有规则把成品扫一遍**。

PR 改了这几个脚本或登记表时，工作流会把登记的版本重拼一遍，和已发布的整包逐个文件比：程序文件必须全部相同，`modavd-src.tar.xz` 里的源码也逐个文件比；许可和源码说明由工具生成，有差异只列出来；发布后才登记进 `next-source-lock.json` 的源码文件也只列出来。0.59.0 及以前只有一个带社区界面的包，拿它和重拼的 full 包比：清单不再登记社区界面、多一份 `LICENSES/ModAVD-community-NOTICE.txt` 是预期的，社区界面的文件照样逐个比。`content` 填那一版组包时用的发版提交；还没发布的版本先不写 `content`，PR 上就不拼。

只有走发版 PR 的版本能这样拼。发版记录挂在 Release 附件上的版本没有一个提交带着汇总好的更新内容和组件表，`content` 没有可填的：不登记它，登记表留着上一个能重拼的版本。

## 组装和核验

- 发版只组仅新引擎的包：`release.ps1 -Build 0.53 -Version <整包版本> -NextOnly`，再给 `-NextEngine` 与 `-NextEngineManifest`，独立窗口的 `-WindowArchive`、`-WindowManifest`、`-WindowSource`，以及 `-NextSharedRuntime`、`-NextSharedSources`；原样沿用较早版本发布的窗口时再加 `-WindowReusePackage <该版正式整包 ZIP>`（见 [编译说明](../build/README.md#沿用已发布的窗口不换锁)）。带 `-Sdk` 的双引擎组包不再用于发版。
- 每版 Windows 出两个包，列在 `snapshot.json` 的 `packages` 里（`release_records.py` 的 `release_packages`），校验表、公告和发布核对都按这份列表：
  - `ModAVD-<版本>-win-x64.zip`：标准包，只带官方管理器，给 Mirror 酱、更新器和 GitHub。
  - `ModAVD-<版本>-win-x64-full.zip`：标准包原样加上社区界面，只在 GitHub。两个包的 `modavd-manifest.json` 逐字节相同，不登记社区界面。
- full 包在核对过的标准包副本上追加文件做成。追加的文件在输出目录的 `release/ModAVD-<版本>-win-x64-full/`，只有登记过的那几样和 `LICENSES/ModAVD-community-NOTICE.txt`。`verify-zip` 核对：标准包里没有社区界面的任何痕迹，full 包去掉这些文件后和标准包逐文件相同，这些文件的哈希等于选定的 Release。
- 加一款社区界面：在 [`component_pins.py`](component_pins.py) 的 `COMMUNITY` 加一项，在 [`config/components.json`](config/components.json) 加上仓库，写一份 `config/notice-community-<名字>.txt`（许可证和源码位置）。它的 Release 要有 `<仓库名>-<版本>-win-x64.zip`，里面带 NOTICE 和 AGPL-3.0 全文的 LICENSE。
- `collect-changelog.ps1` 比较前后两版整包的组件版本。公告将变化的组件及其 changelog 条目统一放在末尾的「组件更新」，机读注释仍包含全部条目。手动扣下的说明会继承，需带出时明确传 `-Unhold <仓库>:<文件>`。
- 只有 InstallerX 或社区仓库引用的 issue 不会自动关闭。补上能证明修复随包发出的自有 PR 或提交引用；修复只在外部仓库时，人工核实后关闭。
- `release-chain.ps1 -Until package` 先解析、汇总再组装，可按 `replay`、`issues`、`release-commit`、`pr` 继续生成发版文件与 PR。改了本轮组件解析结果或其他组包输入须重新组装。
- `-DryRun` 无远端写操作，并不阻止查官方版本、下载已发布附件或只读查询工单。离线准备使用 `-NoFetch -ComponentsDir ... -Until package`，仅 Next 对正式过渡版的现有只读验证仍然执行。
- 源码包从所选组件 tag 的确切提交归档，InstallerX 用同 Release 的对应源码。`modavd-manifest.json.components` 记录标准包里各组件的仓库、版本、APK 版本码（仅 APK）和实际文件 `size`/`sha256`。发布计划与 issue 清单保留实际 tag。

### 沿用已发的新引擎成品

同版成品仍必须与当前补丁登记一致。小版本如果不重编，可传原来的新引擎 ZIP 和构建清单：组包仍核 ZIP 大小、SHA-256、内部标记与每个文件。当补丁登记已前移时，从成品版本起按版本号升序选第一个摘要、补丁基线、数量和树全部匹配的正式发行标签。源码包附旧标签的准确补丁和登记，发版链只核组织源码仓库的旧标签，不回放或再发它们。没有可核登记就停。未发生补丁漂移时走原流程；再次重编会从实际发布的旧源码头接着打。

这一版未带的补丁、相关更新说明和 issue 会留到重编；说明不能自动对应时，要先核对，再用 `-Hold ModAVD:<文件名>`。日志、发版 PR 和公告会说明沿用的版本。要强制重编时，给 `release-chain.ps1` 或 `release.ps1` 加 `-RequireRebuiltEngine`。
