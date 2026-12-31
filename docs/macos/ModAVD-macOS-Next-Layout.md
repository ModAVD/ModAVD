# 两仓目录重构与 CI 迁移表

2026-12-22 · R4 范围收敛（基于 Core `71cecfa` 同步） · [Next 迁移路线](ModAVD-macOS-Next-Roadmap.md) · [实机与仓库核对表](ModAVD-macOS-Next-Checks.md)

> macOS 范围已收敛为 **Next-only + 原生 Swift/AppKit/Metal 窗口（取消 Qt）**。N0a/N0b 结果已在 [PR #797](https://github.com/ModAVD/ModAVD/pull/797)（`71cecfa`）合入。

**先稳定接口，再分批迁移路径。** 在 Mac 上先固定干净基线，完成 N0a、N0b 的可行性判断，提交 N1 的引擎选择和 R0 的恢复修复，核对 #572 的 Linux 变更，#774 已归档。之后文档、测试和目录搬迁各自独立评审。引擎解耦按功能逐段推进，不依赖整库换目录。Core 的首批迁移见 #796，尚未实施的目标路径按下表分批推进。

## 迁移进度

2027-01-01 核对了 Core `e799600` 和 [Manager `cfd423f`](https://github.com/ModAVD/ModAVDManager/tree/cfd423ff75d29c0f4bd5d32872876723f3618bfc)。第 1 节起保留原评审时的路径、数量和计划顺序。后续批次见 [Issue #795](https://github.com/ModAVD/ModAVD/issues/795)。

| 范围 | 核对时的入口 |
|---|---|
| Core 的 macOS 文档和测试 | [#796](https://github.com/ModAVD/ModAVD/pull/796)（`fbb385c9`）将发行文档和打包测试分别迁入 [docs/macos/](./) 和 [tests/macos/](../../tests/macos/)，并在 [CODEOWNERS](../../.github/CODEOWNERS) 中为 [tests/contracts/](../../tests/contracts/) 指定了审查人。 |
| Core 发布测试 | [#1119](https://github.com/ModAVD/ModAVD/pull/1119) 将 11 份 Python 测试迁入 [tests/pubrel/](../../tests/pubrel/)。两个 PowerShell 测试仍在 [tools/pubrel/](../../tools/pubrel/)。运行命令见 [check.yml](../../.github/workflows/check.yml)。 |
| Manager 设计与协议 | 引擎设计与图标说明见 [docs/architecture/](https://github.com/ModAVD/ModAVDManager/tree/cfd423ff75d29c0f4bd5d32872876723f3618bfc/docs/architecture/)，磁盘整理、回收和按键方案见 [docs/protocols/](https://github.com/ModAVD/ModAVDManager/tree/cfd423ff75d29c0f4bd5d32872876723f3618bfc/docs/protocols/)。[UI API](https://github.com/ModAVD/ModAVDManager/blob/cfd423ff75d29c0f4bd5d32872876723f3618bfc/internal/ui/API.md) 仍在 `internal/ui/`。 |
| Manager 翻译与更新 | [翻译指南](https://github.com/ModAVD/ModAVDManager/blob/cfd423ff75d29c0f4bd5d32872876723f3618bfc/docs/i18n.md#terms)保留了术语表锚点。macOS 更新约定的中英文版都已迁入 [docs/macos/](https://github.com/ModAVD/ModAVDManager/tree/cfd423ff75d29c0f4bd5d32872876723f3618bfc/docs/macos/)。 |
| Manager 测试 | [Manager #741](https://github.com/ModAVD/ModAVDManager/pull/741) 将磁盘整理验证脚本和离线测试迁入 [tests/verify/](https://github.com/ModAVD/ModAVDManager/tree/cfd423ff75d29c0f4bd5d32872876723f3618bfc/tests/verify/)。前端测试、下载与分辨率变异检查、客体测试仍在 [scripts/](https://github.com/ModAVD/ModAVDManager/tree/cfd423ff75d29c0f4bd5d32872876723f3618bfc/scripts/)。 |

## 1　先按将要合入的提交盘点

本次比较的是 [ModAVD 主仓库，下称 Core](https://github.com/ModAVD/ModAVD/tree/109991900a92cc2da9a1585787e51050a3503062) 的 `10999190` 与 [ModAVDManager，下称 Manager](https://github.com/ModAVD/ModAVDManager/tree/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e) 的 `0e458c9b`。两者与旧 P1 快照及 [#572](https://github.com/ModAVD/ModAVDManager/pull/572)、[#774](https://github.com/ModAVD/ModAVD/pull/774) 的分支分别统计。实施前重新列出目标提交的跟踪文件，用 `git grep` 查路径的调用方。以下数目用于核对这次评审，CI 不写死文件总数。

| 核对项 | 当前主线事实 | 处理决定 |
|---|---|---|
| Manager 的 Go 测试 | 全仓 570 个 `*_test.go`。`internal/emu/` 直接子文件共 70 个，含 41 个实现、23 个测试、6 个 Markdown，另有 [29 个功能包的索引](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/emu/README.md) | 保留同包测试与索引。沿已有边界收窄职责 |
| 文档与脚本 | `cmd/` 与 `internal/` 下共 45 个 Markdown，多数是局部导航。`scripts/test_*.mjs` 共 15 个 | 迁移长期规范，保留短入口。15 个前端入口当前都有工作流命令，第 4 节列全 |
| 版本管理与 Swift | [`internal/posix/generation/`](https://github.com/ModAVD/ModAVDManager/tree/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/posix/generation) 有 6 个 Go 文件，其中 2 个测试。当前没有旧快照里的 `internal/generation/`、`cmd/modavd-desktop/tests/`、`classic/Test.swift` 或 Core `ports/macos/GENERATIONS*.md` | 不新建空目录。Manager 的 `scripts/macos_component_screen.swift` 是工具，保留。旧的 generation / baseline / classic 文档仅在对应改动真正进入主线时分类 |
| 测试替身 | [`internal/appproxy/testproxy`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/appproxy/testproxy/testproxy.go) 提供库，[`internal/tools/testproxy`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/tools/testproxy/main.go#L1-L9) 提供可运行入口 | 保留这两个职责。通用测试支撑在 `internal/testutil`，Windows 专用留 `internal/win/wintest`。新替身跟随被测接口 |
| Bridge / Prefetch | 当前源代码在 [ModAVDBridge](https://github.com/ModAVD/ModAVDBridge/tree/a9ecc310000a95bbeba4c77065c404d067e4dd50)，Core 负责组装源码包 | 先维持归档契约。第三仓整理另议，见第 5 节 |

## 2　保持原位的路径

| 范围 | 保留理由与验收 |
|---|---|
| 所有 Go 同包测试、包内 `testdata/`、特定构建标签文件 | 保留 Go 的白盒测试、覆盖率、条件编译与相对样本路径。拆生产包时连同其对应测试迁到新包，禁止集中到仓库顶层。只把独立执行的跨进程黑盒测试放进 `tests/integration/` |
| `internal/ui/web`、`internal/i18n/locales`、`internal/bootscreen/art`、`internal/guest/{scripts,proxyd,regional}`、`internal/report/*.ps1`、`internal/uiwindow/modavd.ico` | [Go embed 规则](https://pkg.go.dev/embed) 按所属包解析，不允许 `..`。保持资源与生成器的相对位置，比较嵌入清单和运行时读取结果。两份被嵌入的说明文件分开处理，见第 3 节 |
| 两仓 `scripts/privacy.py`、各自的隐私白名单、Core `scripts/checks.py` | [shared-scripts](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/.github/workflows/ci.yml#L166-L196) 逐字节对照的是 `privacy.py`，另从 Core 取得 `checks.py` 校验发布片段。当前 Manager 无 `scripts/repo_checks.py` 或 `scripts/test_repo_checks.py`。不凭旧快照增加同步项，不扩大白名单 |
| Core `patches/`、`manifests/`、`release/`、`changelog.d/`、`incoming/`、生产工具与发布配置 | 构建、发布与元数据检查按路径读取。[补丁收件目录规则](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/scripts/checks.py#L79-L87) 允许 `incoming/<topic>/tests/`。#774 已归档，其随补丁测试不再迁移。后来 `patches/` 和 `incoming/` 里各分出 `engine/`、`window/`，见 [patches/README.md](../../patches/README.md) |
| 两仓根部现有的 README、AGENTS、CONTRIBUTING、RELEASING、LICENSE、NOTICE 与语言版本 | 保留外链、工具发现和授权声明。各仓按实际已有文件处理。独立交付的 package、bridge、prefetch 等目录保留简短入口 |

## 3　文档迁移批次

目标名沿用已有大小写，避免大小写不敏感卷上的重命名歧义。表中 `{,.en}` 表示中文和英文两份。首次外链迁移保留原锚点与相对跳转，嵌入目录按下表单独判断。

**规划稿入库。** 三份定稿已经使用无日期的稳定文件名。若正式采纳，建议在 Core 的 `docs/macos/` 放置 `ModAVD-macOS-Next-Roadmap.md`、`ModAVD-macOS-Next-Checks.md`、`ModAVD-macOS-Next-Layout.md`，Manager 用仓库链接引用同一份。三份文档放在同一目录以保留相对链接。版本日期只在正文和 Git 历史中保留，不重复提交带日期的副本。

| 仓库与当前路径 | 建议目标 | 同批处理 |
|---|---|---|
| Manager [`internal/emu/ENGINE-DESIGN.md`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/emu/ENGINE-DESIGN.md) | `docs/architecture/ENGINE-DESIGN.md` | 标注原 B1 设计适用范围，新增的 Next 决策独立写。保留 [`ROOT_FILES.md`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/emu/ROOT_FILES.md#L1-L9) 和模块 README 在源码旁，更新双向链接。若索引日后出现长篇设计，只抽取设计段 |
| Manager `internal/update/MACOS{,.en}.md` | `docs/macos/MACOS{,.en}.md` | 保留更新协议、包名和旧链接。现有 `docs/component-release{,.en}.md` 只更新交叉引用 |
| Manager `internal/ui/API{,.en}.md`、`internal/emu/COMPACT.md`、`internal/emu/TRIM{,.en}.md` | `docs/protocols/` 下保留原文件名 | 校对 API、工具示例、相对资源、仓库内引用和外部锚点 |
| Manager `internal/keymap/README{,.en}.md` | 规范部分到 `docs/protocols/keymap{,.en}.md` | 本地 README 留键位实现入口和新协议链接。不要将窗口认证写入键位协议 |
| Manager [`internal/i18n/README.md`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/i18n/README.md#L30) | 条件迁至 `docs/i18n.md` | 原路径保留独立且精确的标题 `## Terms` 及其跳转，或使用 `<a id="terms"></a>` 锚点。不要替换成双语标题。验证原锚点后，再更新 [Core AGENTS](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/AGENTS.md#L27)、两仓英文副本、Manager 翻译说明和测试引用。新旧 `#terms` 都能到达术语表 |
| Manager [`internal/ui/web/assets/README.md`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/ui/web/assets/README.md) | `docs/architecture/ui-assets.md` | [`//go:embed web`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/ui/static.go#L15-L18) 包含它。图标有独立使用限制，先确保源码与交付物的授权说明仍可见，再移出长文。先按本节的测试核查执行。原路径不留跳转，图标与 URL 不变，嵌入文件差异仅此一项。无法保留声明时原位保留 |
| Manager [`internal/guest/proxyd/README.md`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/guest/proxyd/README.md) | **保留原文件**。新增的长篇协议可放 `docs/protocols/proxyd.md` | 当前这是目录中唯一跟踪文件。[`//go:embed proxyd`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/guest/guest.go#L22-L26) 在未构建 daemon 时也需可匹配文件，[TestProxyDaemon](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/guest/proxyd_test.go#L13-L32) 明确允许该 README。移空会让干净检出无法编译。分别测无 payload、x86_64 和 ARM64 |
| Core `docs/{build,feedback,install,privacy,upgrade}.md` | 原位保留 5 个站点跳转 | `docs/architecture/` 放架构决策，`docs/macos/` 放 Mac 实施与迁移。不得覆盖原跳转 |
| Core [`ports/macos/RELEASE.md`](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/ports/macos/RELEASE.md) | 可迁至 `docs/macos/RELEASE.md` | 先同步打包说明、脚本和工作流引用，旧地址保留跳转。`ports/macos/README.md`、`manager/COMPONENT{,.en}.md` 与 `runtime/README.md` 继续靠近交付物 |

**纯文档与嵌入内容分两个 PR。** [Manager 的 docs_only](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/.github/workflows/ci.yml#L47-L60) 对 `internal/ui/web/*` 和 `internal/guest/proxyd/*` 特判。移出 README 涉及旧路径删除，必须保持完整 CI。若同时有生成物，确认没有非预期二进制、隐私文件或签名输入进入提交。

**嵌入断言核查。** 已按 `0e458c9b` 的 55 个 `internal/ui/*_test.go` 文件核查直接引用和目录遍历。[Windows 的 TestEmbeddedPage](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/ui/http_test.go#L388-L398) 断言 `index.html` 和首页响应。[静态资源样例](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/ui/http_test.go#L287-L312) 用测试文件系统。未发现枚举真实 `web/` 并要求 `assets/README.md` 存在的直接断言。静态核对仍需配合实测。移动前在目标提交重查 `embedded`、`h.s.files`、`ReadDir`、`WalkDir`、`assets/` 与路径快照。Windows 原生跑 `go test -count=1 ./internal/ui`，核对构建前后嵌入路径集合和摘要，逐项确认图标 URL 与许可交付。

## 4　Manager 的测试与门禁

### 4.1　前端 15 个入口一起校验

当前 [Windows 完整任务](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/.github/workflows/ci.yml#L98-L127) 和 [Ubuntu create-cancel](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/.github/workflows/ci.yml#L271-L287) 合计列出了全部 15 个入口。评审点名的 7 个文件在第二组。这里核对的是工作流包含的入口，未执行这些测试，也不代表所有事件都会触发完整作业。

| 当前执行方式 | 源文件，统一从 `scripts/` 移至 `tests/ui/` |
|---|---|
| Windows，Node 24，`node --test`，7 个 | `test_display_tap.mjs`、`test_compact_format.mjs`、`test_card_cfg.mjs`、`test_disk_reclaim.mjs`、`test_theme_ui.mjs`、`test_window_ui.mjs`、`test_engine_ui.mjs` |
| Windows，Node 24，`--experimental-vm-modules --test`，7 个 | `test_bootscreen.mjs`、`test_gles32_ui.mjs`、`test_kernelsu_ui.mjs`、`test_playstore_ui.mjs`、`test_regional_ui.mjs`、`test_topbar_ui.mjs`、`test_update_handoff.mjs` |
| Ubuntu，Node 24，相同 VM 参数，1 个 | `test_create_cancel.mjs` |

1. 同一个 PR 改 [静态 import](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/scripts/test_bootscreen.mjs#L3)、[模块相对 URL](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/scripts/test_create_cancel.mjs#L12)、[CSS 文件读取](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/scripts/test_create_cancel.mjs#L905) 和运行说明。`../internal/ui/web/` 改为 `../../internal/ui/web/`，依据 `import.meta.url` 解析，不依赖当前命令目录。同步更新 `verify_compact.ps1` 调用的 UI 测试路径。
2. 保留 `create-cancel` 的必需检查名称与条件。原分组、Node 版本、VM 开关、超时和失败退出语义保持一致。前后分别确认用例数量、通过、跳过、失败及退出码。Windows 和 Ubuntu 各在干净目录执行。
3. 建议用一份单独的分组清单驱动各作业。CI 独立扫描旧目录与 `tests/ui/test_*.mjs`，要求跟踪文件集合与实际执行清单相等、每项恰好归属一组。用漏列、重复、过期路径和空分组四种反例验证。新旧路径迁完后禁止在旧目录新增前端测试。不要只统计 YAML 里出现的文件名。

### 4.2　其他脚本逐组迁移

| 源文件，均相对 `scripts/` | 目标 | 合并前验证 |
|---|---|---|
| [`test_download_guards.py`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/scripts/test_download_guards.py#L109-L131)、[`test_resolution_guards.py`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/scripts/test_resolution_guards.py#L51-L68) | `tests/guards/` | `Path(__file__).resolve().parents[1]` 改为 `parents[2]` 或按项目根标志定位。用仓库外临时目录放 overlay 和结果。从仓库根、其他工作目录各跑一次 |
| `test_import_labels_guest.py`、`test_regional_guest.py`、`test_resolution_guest.py`、`test_app_keepalive_guest.sh` | `tests/guest/` | 修正项目根、Java 源与脚本查找路径。区分宿主准备工具和客体脚本。后者保持 Android shell、换行与权限，按隔离实例运行，禁止接入默认 ADB。[区域测试](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/scripts/test_regional_guest.py#L13-L24) 的 Windows 专用锁与固定测试端口保留，不套用 Mac 示例值 |
| [`verify_compact.ps1`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/scripts/verify_compact.ps1#L39-L43)、`verify_compact_process.py` | `tests/verify/` | 同步修改 `$PSScriptRoot`、Python 的 `parent.parent`、`tests/ui/test_compact_format.mjs` 和 Python 子命令。保留 Windows 进程验证、报告位置、失败退出与已有 Go 测试选择 |
| `test_component_release.py`、`test_measure_trim.py` | 本轮留原位，可单独评估 `tests/tools/` | [组件发布测试](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/scripts/test_component_release.py#L14-L17) 把自身目录加到 `sys.path`，导入 `component_release` 和 `prepare_component_version`。[测量测试](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/scripts/test_measure_trim.py#L9-L11) 同样导入邻近的 `measure_trim`。只搬测试会破坏 `-I` 下的模块定位。先保留 [隐私与 Python 测试步骤](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/.github/workflows/ci.yml#L80-L84)，后续同改导入、样本和文档，覆盖 `-I` 隔离执行 |
| `ci-gotest.ps1`、重试白名单、`measure_trim.py`、版本准备和组件工具 | 留在 `scripts/` | 测试运行器、诊断和构建工具属于可执行入口。路径移动不得改变测试重跑规则、产物或发布输入 |
| 未来的 Swift / HVF 跨进程用例 | 有真实调用方时才添加 `tests/desktop/` 或 `tests/integration/` | 包内 Go 测试继续随包。依赖交互桌面、HVF 或真实设备时使用显式选择开关，在无设备环境报告未执行 |

### 4.3　变异测试的路径也属于接口

- 下载与隐私检查的目标位于 `internal/` 下的 `download/download.go`、`components/{install,fetch,download}.go`、`hostproxy/hostproxy.go`、`cli/commands.go`、`emu/precheck/types.go`、`report/{collect,config,adbproto,host_windows}.go`、`update/source.go`。
- 分辨率检查命中 `internal/avd/avd.go`、`internal/cli/commands.go`、`internal/mcp/tools.go`、`internal/ui/{handlers,device}.go`。每次抽包都要核对源文件、替换位置、目标包和测试名。保留需要 Windows 的测试环境，不把宿主限制导致的编译失败记为发现回归。
- 先运行未修改的目标测试。每个变异需命中预定位置，明确目标函数与期望命中次数。零命中或多于预期立即失败。只有指定测试按预期失败才算拦截成功。超时、无测试、编译失败、单纯非零退出均不算。将变异检查纳入 CI 属于独立增强，先测时长与稳定性，不能把未启用的工作流记成已有覆盖。

**已发现的独立改进。** [两个 CLI 变异](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/scripts/test_resolution_guards.py#L32-L35) 当前共用替换文本，[替换逻辑](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/scripts/test_resolution_guards.py#L51-L65) 对全文生效。[创建](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/cli/commands.go#L811) 与[更新](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/cli/commands.go#L873) 两处都会被改到。目录 PR 先保持基线。后续测试 PR 按目标函数分别定位，各替换一处并证明另一处未变。不能直接把判断换成“全文只能出现一次”，否则现有用例会在执行前失败。

## 5　Core 的测试和第三仓依赖

### 5.1　分开迁移发布测试与 Mac 测试

| 当前文件 | 建议位置与必改项 |
|---|---|
| `tools/pubrel/{test_release,test_release_ci,test_component_pins}.py` | 同名迁至 `tests/pubrel/`。区分测试目录、仓库根、`tools/pubrel/` 和 `scripts/`。逐项复核 [HERE 与导入](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/tools/pubrel/test_release.py#L22-L24)、fixture、临时发布树与工具路径，保留 `-I`，不能靠开发机 PYTHONPATH 通过 |
| [`tools/pubrel/test-release-chain.ps1`](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/tools/pubrel/test-release-chain.ps1#L16-L70) | 第一批原位保留。其 `$PSScriptRoot` 同时定位发布脚本、工具和冻结样例，独立移动需先分离工具根与测试根。新旧两种布局都保留 Windows 发布链检查 |
| `ports/macos/tests/{smoke,component_smoke}.py` | 同名迁至 `tests/macos/`。把 `PORT` 固定为仓库根下的 `ports/macos`，测试目录独立定位。[隔离副本构造](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/ports/macos/tests/smoke.py#L100-L124) 需同时处理资源、LICENSE、pubrel、组件工具与测试样例，核对临时目录也可运行 |
| `ports/macos/tests/{test_core_receipt,test_manager_component,fixture_prepare_version}.py` | 同批迁至 `tests/macos/`。修复导入、[快照复制](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/ports/macos/tests/test_manager_component.py#L172-L190) 与 Manager `scripts/macos-builder.sha` 的固定关系。不得跳过收据、摘要、离线缓存或版本拒绝用例 |
| `ports/macos/tests/hvf.py` 和 `testdata/hvf_guest.c` | 整组迁至 `tests/macos/`，保留 [相对 C 源路径](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/ports/macos/tests/hvf.py#L28)，修正 Core 工具导入。空机和 Classic `--core` 两种探测分开跑。Next 需独立规则 |

- **发布检查。** 同改 [check.yml 的 Linux 入口](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/.github/workflows/check.yml#L22-L28) 和 [Windows 指定单测](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/.github/workflows/check.yml#L51-L59)，核对 PowerShell、工具说明、命令行帮助及临时测试树。`scripts/checks.py` 继续按真实发布结构校验，不能为了迁移降低严格度。
- **Mac 打包。** [#476](https://github.com/ModAVD/ModAVD/pull/476) 已将组件验证接入工作流。修改 [paths 过滤](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/.github/workflows/macos-p0-smoke.yml#L4-L9)，保留 `ports/macos/**` 并加入 `tests/macos/**` 与 `tests/contracts/**`。同时改[组件模式](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/.github/workflows/macos-p0-smoke.yml#L105) 与[另一冒烟入口](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/.github/workflows/macos-p0-smoke.yml#L130) 的调用、README、RELEASE 文档以及本核对表的 B0/E 命令。用“只改测试”和“只改窗口契约”的 PR 分别验证仍能触发。[PR 默认 Manager 提交](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/.github/workflows/macos-p0-smoke.yml#L39-L47) 是 `11c2c6ee` 开头的固定版本，不能把它当作最新主线。兼容性升级另测最新候选，并保留旧固定组合。
- **验收。** 对比迁移前后的 Python 用例 ID、发布链结果和 ZIP 文件清单。在非仓库工作目录下按绝对入口调用，检查是否误从系统路径导入了同名模块。对照一次仅改新目录下用例的 CI 结果，避免触发条件遗漏。

**共享契约应在首次引入时同批设防，不等待后续目录搬迁。**

| 位置 | 必改项 | 可复核结果 |
|---|---|---|
| Core `tests/contracts/window/v1/` | [macOS 工作流](../../.github/workflows/macos-p0-smoke.yml)已覆盖 `tests/contracts/**` 和原生回放。给 [`check.yml`](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/.github/workflows/check.yml) 补充可移植的契约解析与回放 | 单独变更 JSON 也会触发检查。当前使用原生窗口的帧判定、投影和时钟，控制连接由夹具模拟 |
| Core `.github/CODEOWNERS` | 保护 `/tests/contracts/`，覆盖样例、预期、描述符和清单。另保留 `/tests/pubrel/` 的发布检查所有权 | 按现有风险路径使用同一有效负责人。验证路径匹配、规则顺序和负责人请求，检查合并规则是否实际要求审批 |
| Manager `internal/emu/window/testdata/protocol/` | 增加同等 CODEOWNERS 保护。将本地协议夹具路径置于 `docs_only` 通用 Markdown 分支之前，确保夹具改动触发回放。沿用现有 CI 的事件和最小权限 | 一次只改样例，核对测试确实读取改动后的文件。单独改协议说明也不得绕过清单校验 |

### 5.2　Bridge 放到最后

Core 的[源码包说明](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/tools/pubrel/release_tools.py#L219-L225) 和[测试断言](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/tools/pubrel/test_release.py#L3242-L3244) 依赖 `ModAVDBridge/bridge/` 与 `ModAVDBridge/prefetch/`。首选保留当前主机测试随源码分发，避免源包缺少复测入口。本轮不动第三仓。

如第三仓维护者决定统一层级，先核对当时的发布提交。以本次读取的 `a9ecc310` 为例，`bridge/nbshim/test/flag_edit_test.cc` 和 `bridge/companion/test/gate_list_test.cc` 可分别迁入 `bridge/tests/nbshim/`、`bridge/tests/companion/`。保留 `bridge/tests/{chain,guest_fork}/` 和 `prefetch/tests/`。同步第三仓 [CI](https://github.com/ModAVD/ModAVDBridge/blob/a9ecc310000a95bbeba4c77065c404d067e4dd50/.github/workflows/ci.yml#L21-L33)、头文件路径、主机运行脚本、[发布回归](https://github.com/ModAVD/ModAVDBridge/blob/a9ecc310000a95bbeba4c77065c404d067e4dd50/scripts/test_release.py) 与说明。Core 更新固定引用时另验 `check.yml`、`test_release.py`、`modavd-src.tar.xz` 的目录、授权与复建结果，比较允许的路径差异。源包策略如需改变应单独评审。

## 6　随 N1–N5 增量解耦

### 6.1　职责和禁止方向

| 开始阶段 | 接口归属 | 首批检查位置和验收 |
|---|---|---|
| N1 | `internal/engine` 管引擎策略与规格，`internal/root` 管路径与布局。由 `internal/emu` 组合 | macOS 收敛为 **Next-only**（与 Linux 一致，不新增 Mac 双引擎或 Classic 兼容分支），保持 Windows 默认 Next / Classic 与 Linux 仅 Next。平台事实由参数传入，`root` 不导入 `engine`，暂不改 `ci.yml`（避开 #572）。 |
| N2 | `root` 提供已绑定快照，`components` 负责来源和验包，[`emu/precheck`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/emu/precheck/README.md) 报告缺口 | 避免在 CLI、UI、MCP 单独拼 SDK 路径或推算是否支持。三端对未知引擎、缺许可、缺工具、缺窗口返回相同原因 |
| N3 | `emu/start.go`、`launch.go` 与 `process_lifecycle.go` 保留跨包事务。[`hostlaunch`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/emu/hostlaunch/README.md) 构造参数和环境，`boot` 与 `adb` 验证启动、就绪和身份 | 从一份运行快照读程序、端口和代际。生命周期层持有租约，宿主层上报可核实的进程事实。禁止子包反向导入父包。取消和崩溃按验收表 D1 验证 |
| N4 | [`emu/window`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/emu/window/README.md) 延伸现有 ProcService，`windowrec` 记录身份，macOS 独立原生 Swift/AppKit + Metal `.app`（取消 Qt）承接显示端 | 原型期先通核心可玩闭环；R1 加固期补短路径控制套接字、双向 `LOCAL_PEERTOKEN` 与 `SCM_RIGHTS` 心跳。错误不能触发重新开机。窗口不解析游戏策略 |
| N5 | `emu` 编排 `play`，#572 的 `emu/game` 处理观察和等待。CLI、UI、MCP 只发用例请求 | 不让 `game` 持有全局 Manager、启动窗口或直接管理回收。用模拟时钟、Guest、窗口适配器分别测取消、过期回调和只计一次真实开机 |
| R0 / R1 | `posix/generation` 保留选择、恢复和状态锁，安装器组织试启与不可变组合 | 状态机测试同包保留，真实启动验证放到单独的实机入口。禁止把回退选择写进各个前端或显示端 |

[`emu/contract`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/emu/contract/README.md#L1-L9) 只收确有多个使用方的轻量类型、协议常量和纯校验。依赖接口放在使用方附近，系统调用、全局状态与 GUI 类型不进入共享格式。先扩展现有 `emu.Manager` 的用例，不新建一套平行管理层。

<a id="manager-archcheck"></a>

### 6.2　自动检查和反例

在 Manager 仓库根运行 `go test -count=1 ./scripts/archcheck` 可独立验证夹具。在原生 Apple Silicon Mac 上执行 `CGO_ENABLED=1 go test -tags=archcheck -count=1 -v ./scripts/archcheck`，同时生成三平台生产图，按 `pkg.Module != nil && pkg.Module.Main` 筛选原始源码。标签只启用测试入口。反例、符号检查和例外表见 Manager 的 `scripts/archcheck/README.md`。

[Manager #593](https://github.com/ModAVD/ModAVDManager/pull/593) 拆分托管任务。Ubuntu 在 PR 和合并队列中检查 Linux 与 Windows 生产图，并编译 Darwin 无 cgo 的全部测试包。macos-15 只检查原生 Darwin cgo 图。交叉 vet 单独保留。

1. **导入图。** N1 在 Windows amd64、Linux amd64 和 Darwin arm64 分别采集生产依赖图。以 `ImportPath / Imports` 的直接边定位违规，再检查传递可达性，防止经第三包绕回。测试导入另列。Darwin 以 6.2.1 的原生作业为准。
2. **方向。** 对新业务代码限定 `cli/ui/mcp → emu 用例`，禁止入口绕过用例直达启动、进程、窗口、磁盘变更与版本选择。禁止 `root → engine`、`engine → emu`、`emu/<功能包> → emu`、`contract → 业务执行包`。检查类型与方法调用时用 `go/types` 识别真正引用，保留必要的只读展示类型。
3. **宿主假设。** 用 `go/parser` 与 `go/ast` 检查业务包中的 `runtime.GOOS`、`runtime.GOARCH`、`root.CurrentPlatform()` 和直接读取预览环境变量。覆盖别名、点导入、包级初始化与函数值转交。宿主探测只允许在明确列出的装配与系统适配入口。纯策略测试用注入值覆盖三平台、两引擎、显式与缺省、旧实例与未知值、实验开关和缺组件，避免修改真实全局环境。
4. **渐进收紧。** 首次建立现有例外表，记录调用方、目标符号、理由、移除阶段及允许的出现次数。禁止新例外悄悄沿用旧计数。已迁完的包清零。把反例放在隔离夹具中，注入反向导入、宿主判断、改名导入和前端绕过，要求检查能指出文件、符号与违规方向。正常跨平台适配器应通过。
5. **跨仓协议。** Core 已在 `tests/contracts/window/v1/` 保存[公开样例](../../tests/contracts/window/v1/replay.json)和[摘要清单](../../tests/contracts/window/v1/manifest.json)。Manager 拟在 `internal/emu/window/testdata/protocol/v1/` 固定相同副本。清单记录协议版本、引擎构建、样例 SHA-256、原 proto 摘要与描述符摘要。源提交号由消费仓记录，不把文件自身的提交号写入被摘要的内容。双方 CI 离线运行验收表 B3 的同一组行为断言。更新时从固定提交独立校验字节，任一摘要或预期改变必须评审。共享样例不含 token、设备标识与真实路径。兼容顺序为接收端兼读、发送端切换、旧版退出。

#### 6.2.1　Darwin 原生依赖图的通过条件

[Go 的 cgo 规则](https://pkg.go.dev/cmd/cgo) 说明，交叉编译默认关闭 cgo。Linux / Windows 上的 `GOOS=darwin GOARCH=arm64` 只作交叉兼容补充。**Darwin 完整图必须由 GitHub 托管的 `macos-15` 原生 ARM64 作业产出**。沿用 [portable-macos](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/.github/workflows/ci.yml#L241-L269) 的工具链与权限，明确设置 `CGO_ENABLED=1`，使用可用的 Xcode SDK 与 C 编译器。拒绝用设置 GOOS 伪装原生运行。

| 层次 | 必须同时满足 |
|---|---|
| 宿主 | `uname -m` 是 `arm64`，`go env GOHOSTOS GOHOSTARCH GOOS GOARCH CGO_ENABLED` 依次为 `darwin arm64 darwin arm64 1`，记录实际构建标签、工具链和 SDK。环境不符直接失败 |
| 采集 | `go list -deps -export -json ./...` 成功。按连续 JSON 对象解析，禁止忽略错误。检查 `Error`、`DepsErrors`、`Incomplete`，缺任一必需包、结果为空或不完整即失败。只用 `-deps` 做生产图。测试与覆盖另跑 |
| `modavd/internal/macos` | [`generation_darwin.go`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/macos/generation_darwin.go#L1-L10) 与 [`types_darwin.go`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/macos/types_darwin.go#L1-L4) 在 `GoFiles`，而 [`proc_darwin.go`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/macos/proc_darwin.go#L1-L38) 必须在 `CgoFiles`。该包的两组文件均非空 |
| `modavd/internal/posix/generation` | `GoFiles` 至少包含 `launcher.go`、`recovery.go`、`schema.go`、`store.go`。当前是 [`darwin` 或 `linux`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/posix/generation/store.go#L1-L3)，不要求此包有 `CgoFiles`。同时确认 `modavd/internal/posix` 纳入 `sync_darwin.go` |
| `modavd/internal/adb` | [`readonly_darwin.go`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/adb/readonly_darwin.go#L1-L13) 带 cgo 构建条件，文件本身未导入 C，必须进入 `GoFiles`。这些必需文件均不能只出现在 `IgnoredGoFiles` |
| 扫描 | 按 [Go 列表字段定义](https://pkg.go.dev/cmd/go#hdr-List_packages_or_modules) 对 `GoFiles ∪ CgoFiles` 的原始文件做 AST 检查；因 `go list -deps` 包含标准库与第三方模块，AST 扫描须限定 `pkg.Module != nil && pkg.Module.Main`，排除 stdlib 与模块缓存。不要只处理生成的 cgo 中间文件。再跑对应原生 `go vet` 和 `go test`。生产入口的导入闭包不可新增窗口专用 Go gRPC 或 protobuf 依赖 |

增加缺 cgo、缺包、丢失 `proc_darwin.go`、必需文件转入忽略列表、图截断五个负例。已知文件改名时，在同一 PR 更新断言并给出等价覆盖证据。保留 `merge_group` 跳过稀缺 Mac 作业的现行规则。依赖变更必须能追溯到同一候选提交或对应 PR 最新头的原生检查结果。缺结果标“尚未覆盖”，用托管作业补跑，不能将交叉 vet 或跳过记作通过。

#### 6.2.2　跨仓协议的验证分工

- Core 的客户端测试调用实际 C++ 解码、几何与会话逻辑。探针和两种前端共用同一协议适配器。将固定 proto 来源、许可证、生成参数、版本和依赖摘要写入构建清单。测试对照描述符与 [B3 样例](ModAVD-macOS-Next-Checks.md)，验证消息上限、坏帧和输入释放。生成的 stub 只存在于构建目录。
- Manager 在离线 Go 测试中解析相同 JSON，检查版本、字段、期望行为、客户端退出、过期撤销和协议错误。渲染用例按测试夹具核对输入输出，不把像素转换、生成 stub 或 gRPC 客户端复制进生产代码。对 `go.mod` 以及三个平台的生产入口依赖图做前后比对。
- 每次改动用“仅改一个 JSON 样例”的 PR 验证工作流路径和负责人，再用临时反例改动预期结果，断言对应测试会失败。两个仓库分别固定样例的同一字节摘要，禁止从浮动 main 静默取新预期。

## 7　建议 PR 顺序与完成定义

| 次序 | 独立改动 | 可以进入下一步的条件 |
|---|---|---|
| 0 | 固定两仓主线，分别验证 N0a / N0b、N1、R0，核对 #572 的差异 | 记录验证结果，明确哪些路径仍在变动。优先避开活跃冲突文件。协议失败只阻塞窗口路径 |
| 1 | 文档分类与链接。另开一个仅处理嵌入说明的 PR | 原锚点、新相对链接、授权内容、干净构建通过。保持 proxyd 的匹配文件 |
| 2 | Manager 先 `tests/ui`，再 guards、guest、verify。每组一个 PR | 保持任务名、环境、入口与结果集。每组单独回退。测试增强另提，后续再评估桌面测试 |
| 3 | Core 先 `tests/pubrel`，再 `tests/macos` | 原发布链、组件和独立打包均可复验，新路径单独修改能触发工作流 |
| 4 | 可选的第三仓测试归类 | 通过归档契约和复建检查后才升级引用。没有明确收益就保留原位 |

**各批次的共同检查**

- [ ] 以 `git mv` 为主，附必要的路径、导入、工作流、权限、测试和文档修复。功能行为与迁移分开。用 `git diff --find-renames --summary` 检查重命名，再分别检索旧目录、文件名、反斜杠路径、命令帮助和跨仓链接，跳转或历史记录单列。
- [ ] 对照 [Manager CODEOWNERS](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/.github/CODEOWNERS) 与 [Core CODEOWNERS](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/.github/CODEOWNERS)。例如移出 `/tools/pubrel/` 的发布测试要同时保护 `/tests/pubrel/`，移出 `/internal/update/` 的规范按原审查范围映射。同批核对第 5.1 节的 `/tests/contracts/` 与 Manager 协议夹具保护。原风险路径不减保护。对工作流、目录过滤、缓存键和检出权限做前后比较。
- [ ] 遵守 [Core 项目约定](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/AGENTS.md#L14-L27) 和 [Manager 项目约定](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/AGENTS.md#L18-L27)。涉及指定工具、桥接和脚本前先核对项目要求的讨论记录。变更 AGENTS 或已成对的文档时中英文同步。纯重构、文档、测试和 CI 不写发布片段，用户可见变化按仓库规则另附双语片段。
- [ ] 在新检出按验收表 E 留下前后结果。若发现漏测、路径失效、嵌入变化超出预期或源码归档缺件，整批回退路径和调用方，保留独立的功能提交。目录改动不得要求用户迁移 SDK、实例或工作区。
- [ ] Mac 外层目录的历史快照、其他 worktree 和散落文档不属于仓库重构。P1 收尾后可另行盘点归档，本计划不移动或删除。
