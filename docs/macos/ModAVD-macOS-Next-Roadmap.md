# ModAVD 在 Apple Silicon 上的 Next 迁移路线

2026-12-22 · R4 范围收敛（基于 Core `71cecfa` 同步） · Mac 仅 Next + 原生 AppKit/Metal，N0a 和 Manager N1–N3 已通过本机无头验证，N0b 探针有条件通过

> **2026-12-22 范围收敛决定**：① macOS 不再适配旧 Classic（当前 Mac 无存量用户，像 Linux 一样仅走 Next；**Windows Classic / API 34 与 Linux Next 保持不变**）；② macOS 窗口直接做原生 **Swift / AppKit + Metal（`CAMetalLayer`）`.app`**，复用 N0b 已验证的 C++ gRPC 客户端（薄 C ABI），**取消 `qtbase 6.12.1` 下载、3 天 Qt Fishtank 原型与自编 Classic（C1/C2）**；③ 先轻装打通“开机 → 出画 → 触控/中文输入 → 玩通一款真游戏”，双向 `LOCAL_PEERTOKEN`、`SCM_RIGHTS` 心跳流、两阶段 GC 恢复和双机签发/公证等发行级加固延后到正式分发阶段。

**把 Next 定为 macOS 唯一目标引擎。在独立目录使用 Google 的 ARM64 Next Preview + `37.3.10` 的 `qemu-img`，搭配轻量原生 Swift/AppKit + Metal 窗口。**

同一台 Apple Silicon Mac 上，[N0a 无头主验](ModAVD-macOS-Next-Checks.md#n0a-无头冷启)通过，[N0b 认证画面与输入](ModAVD-macOS-Next-Checks.md#n0b-显示与输入)有条件通过。两版 Preview 都可用私有 ADB 启动并重开 Android 17，独立探针的原始帧已达标。窗口实际呈现和游戏体验仍待验证。

配套文件包括[实机验收与 23 个 Next 补丁清单](ModAVD-macOS-Next-Checks.md)、[仓库目录与 CI 迁移表](ModAVD-macOS-Next-Layout.md)。复制三份文件到 Mac 上的同一目录即可交接。

**下一步。** 直接推进两条主线：① **N4 原生窗口最小闭环**（Swift/AppKit + `CAMetalLayer` + 薄 C ABI 包装 N0b C++ gRPC 客户端，仅需 CLT，无需完整 Xcode 或 Qt）；② **Manager N1–N3 收敛为 Darwin Next-only**（避开活跃 PR 重叠段）。发行级安全加固与目录迁移（Core #796 已合入；Manager 批次继续等活跃 PR 收敛）另行排期。

### 阶段划分：先可玩闭环，再发行加固

- **当前阶段（原型与可玩闭环）**：跑通 token 认证画面流、鼠标/触控/键盘、四方向旋转、Retina 坐标、中文 IME（`NSTextInputClient`）、重连、距边缘 `101 px` RGB 差异核查、干净关机和真实 ARM64 游戏。N4 窗口监听先用简单本地原型连接，不阻塞验证真实上屏。
- **后续阶段（对外发行加固，真游戏跑通后补齐）**：
  - `NextDisplay.app` 随窗口持有监听与输入权，`play` 返回或 Manager 退出不冻结游玩。按 4.2.1 的握手和独立客体观察验证。
  - 监听使用 Darwin 用户临时目录和短名，路径不依赖工作区。先 `realpath` 规范化系统临时根（兼容 `/var -> /private/var`），仅对其下新建目录与节点禁符号链接；按规范化后的实际 UTF-8 地址最多 102 字节。按验收表 D1 的 W3 验边界。
  - 窗口用 `NSWorkspace` 新实例配置启动。每次连接双方都核对 `LOCAL_PEERTOKEN`、动态代码、角色和会话。未匹配就不交付凭据。
- **持续生效的工程约束**：Darwin 依赖图由 `macos-15` 的原生 ARM64、`CGO_ENABLED=1` 作业出具，以文件级断言防止漏扫。详见目录迁移表 6.2。

### 设计与验收索引

| 要作的决定 | 设计位置 | 验证位置 |
|---|---|---|
| 启动中崩溃、进程交接、创建失败能否恢复 | 3.3、5.1、5.2、6 | 验收表 D1 的 L1–L5、G1–G3、C1–C2、R1–R2 |
| 谁拿凭据、谁能发输入、窗口和外设归谁 | 4.2.1 | 验收表 A4、B3、D1 的 W1–W5 |
| 两种窗口何时停止投入，跨仓如何验兼容 | 4.2.2 | 验收表 B3、目录迁移表 5.1、6.2 |
| 官方引擎的许可、签名、外发和版本差异 | 4.1、6 | 验收表 A3–A5、B0 |
| 两个工作区如何分配私有 ADB，怎样避免串实例 | 4.1 | 验收表 B2、D1 的 P1–P3 |
| 阻止宿主假设和反向依赖回流 | 3.4 | 目录迁移表 6.1–6.2 |
| 睡眠、空间、页大小、实机与 CI 的边界 | 8 | 验收表 B0、D2–D3、E |
| 哪些文件能移、要改哪些工作流、何时回退 | 9 | 目录迁移表 1–5、7 |

## 1　先定范围

| 决定 | 实施边界 |
|---|---|
| Next 主线（macOS 唯一引擎） | Apple Silicon + HVF + Android 17 Phone / API 37.0 / Google Play / arm64-v8a。首轮采用原版镜像，关闭快照，建议 4 vCPU、4096 MiB、1280×720。所有新参数需以本机实际生效值为准。 |
| Classic 兼容线 | **仅限 Windows API 34**（#577）。macOS 当前无存量用户，**不再适配旧 Classic、API 35 或自编 Classic（C1/C2）**；仅借用普通 SDK `37.3.10` 中的 `qemu-img`（已验签通过）。 |
| 窗口 | **macOS 原生 Swift / AppKit + Metal（`CAMetalLayer`）独立 `.app`**，经极薄 C ABI 复用 N0b 的 C++ gRPC 客户端（`gRPC 1.86.1` / `protobuf 35.1`）。**取消 Qt 6.12.1 下载与 Fishtank Qt 原型**，仅需 CLT，无需完整 Xcode 或离线 `metal` 编译器。详见 4.2.2。 |
| 用户体验 | 借鉴 TapTap 的游戏入口、实例复用、首帧后展示、故障定位。CLI、自动化、MAA 和 GUI 共享实例。关窗口、停止观察、停止实例为三个操作。 |
| 首轮暂缓 | 双向 `LOCAL_PEERTOKEN` 动态签名校验、`SCM_RIGHTS` 心跳流、两阶段 GC 恢复、双机分发/公证、旧盘转换、跨引擎快照、ART 模板、复杂键位、Root / KernelSU、Windows 执行桥、内存气球调优和自建常驻服务。等原生窗口跑通真实游戏后，再按发行阶段补齐安全与恢复加固。 |

Google 的 [Next 说明](https://developer.android.com/studio/releases/emulator)将引擎升级到 QEMU 11+ 并把界面拆成独立进程，推荐新建 API 37.0 以上的 Phone AVD。自 Preview 37.1.11 起，官方独立界面迁到 Android Device Hub。ModAVD 的 macOS 原生显示窗口使用自己的连接和生命周期管理；Linux / Windows 仍保持各自现有窗口实现。

## 2　从已合入状态继续

调研固定在 [ModAVD 10999190](https://github.com/ModAVD/ModAVD/commit/109991900a92cc2da9a1585787e51050a3503062) 与 [Manager 0e458c9b](https://github.com/ModAVD/ModAVDManager/commit/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e)。本轮实机基线为 [Core fbb385c9](https://github.com/ModAVD/ModAVD/commit/fbb385c9aba1f6d9717b03ca8bbeeba1798084cd) 和上述 Manager 提交。后续更新主线或 PR 时，只重做变化影响到的检查。

| 已有基础 | 现在可以复用 | 后面还要补 |
|---|---|---|
| [整包 0.56.0](https://github.com/ModAVD/ModAVD/releases/tag/v0.56.0) 和 [Manager 1.1.0](https://github.com/ModAVD/ModAVDManager/releases/tag/v1.1.0) | [组件冻结表](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/release/0.56.0.components.json)已将两者版本分开。Manager 已有 macOS ARM64 附件 | 当前整包的运行附件为 Windows。Manager 单独下载后仍缺 Mac 可用的引擎、镜像和独立窗口。 |
| [Core #545](https://github.com/ModAVD/ModAVD/pull/545)、[#546](https://github.com/ModAVD/ModAVD/pull/546)、[#772](https://github.com/ModAVD/ModAVD/pull/772) | 自编核心收据、最小 HVF 探测、独立组件装配 | 收据验证已有制品。单页 ARM64 来宾退出只能证明宿主基础虚拟化，完整引擎与画面协议的实测见第 4 节，窗口呈现仍待验。 |
| [Manager #374](https://github.com/ModAVD/ModAVDManager/pull/374)、[#377](https://github.com/ModAVD/ModAVDManager/pull/377) | 共享实例界面、MCP stdio 传输分离 | 保留同一实例列表和命令模型。能力、错误与取消从同一用例返回，避免前端各自做引擎判断。 |
| [Manager #376](https://github.com/ModAVD/ModAVDManager/pull/376)、[#375](https://github.com/ModAVD/ModAVDManager/pull/375) | 工作区绑定、程序版本选择和试启状态机 | 生产启动入口、真实候选子进程、运行中制品租约和安装器还需接线。当前不宜让实验安装器接管用户根目录。 |
| [Manager #561](https://github.com/ModAVD/ModAVDManager/pull/561)、[Core #767](https://github.com/ModAVD/ModAVD/pull/767) | Linux 使用官方 Next Preview + 独立 Fishtank，提供最接近的参考 | Linux 的 x86_64、KVM、进程发现和窗口实现保留在 Linux。Mac 重做 ARM64 / HVF、Cocoa、身份验证和制品适配。 |
| [Manager #572](https://github.com/ModAVD/ModAVDManager/pull/572) 与 [Core #774](https://github.com/ModAVD/ModAVD/pull/774) | 调研时均在审。前者含游戏会话，后者含 Classic 首次显示控制 | 先对齐最新主线、修窗口失败语义。Next 复用会话，独立实现窗口就绪。#774 已关闭，Windows 不使用该补丁。 |
| [Manager #378](https://github.com/ModAVD/ModAVDManager/pull/378) | 草稿，现有实验面向 API 35、独立 raw ext4 | 等 API 37 的数据盘、标签、加密、身份隔离和真实收益验证完成，再决定是否推进。 |

[项目跨平台约定 #27](https://github.com/ModAVD/ModAVD/issues/27)要求共享版本及补丁系列。[#577](https://github.com/ModAVD/ModAVD/issues/577) 的 Classic 冻结明确限于 Windows API 34。[#719](https://github.com/ModAVD/ModAVD/issues/719) 的 Windows 1.0 收尾也没有替 Mac 决定切换时间。Mac 迁移保持对现有 Windows 和 Linux 行为的回归保护。

## 3　目标架构和代码所有权

```text
GUI  /  CLI  /  MCP
        │  只传工作区、实例、意图、游戏目标和取消信号
        ▼
Manager   Create / Start / Play / Attach / Stop / Status
        │
        ├─ 选引擎与检查能力 ─────── 已保存实例、平台、用户选择、已验证组件
        ├─ 绑定运行环境 ─────────── 程序代际与租约、SDK、AVD、端口和镜像
        ├─ 管理实例 ─────────────── 启动或接管、身份确认、开机、同步关机
        │   └─ Next (macOS/Linux) → Goldfish 启动器 → QEMU 11+ / HVF(或 KVM) / gfxstream
        ├─ 管理窗口 ─────────────── macOS 原生 AppKit/Metal `.app`  |  Linux Fishtank  |  Windows Classic Qt
        └─ 游戏会话 ─────────────── 私有 ADB、boot_id、前台、绘制、等待退出

Next 数据路径    Android → 虚拟 GPU / gfxstream → KosmicKrisp / Metal
                 引擎 → 已认证 gRPC 画面流 → 原生 Swift/AppKit + CAMetalLayer 显示
                 原生窗口 → 输入事件 / 中文 IME → 绑定的引擎与 Android
```

Manager 管理生命周期和权限，只传控制信号与结果。大帧数据直接在引擎和窗口之间流动。保留 Go 的现有业务层，先用进程内调用。若以后有多个前端长期争用工作区，再把同一组用例移到本机服务边界。 独立窗口在自身生命周期内提供控制入口。成功挂窗后的交互不要求 Manager 保持运行。

### 3.1　先拆开四个会改变行为的判断

| 判断 | 现有耦合位置 | 建议改造与回归条件 |
|---|---|---|
| 宿主能否运行、允许新建、默认选谁、已有实例是什么 | [engine.go](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/engine/engine.go#L70-L100)、[definitionFor](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/engine/engine.go#L290-L345)、[avd.go](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/avd/avd.go#L987-L1041) | **macOS 收敛为 Next-only**（与 Linux 一致，不新增双引擎共存与 Classic 兼容分支）；仍保持 Windows 默认 Next、Linux 仅 Next。未知引擎值拒绝。 |
| 引擎类型、安装来源、客体规格 | [platform.go](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/root/platform.go#L57-L105)、[engine.Spec](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/engine/engine.go#L346-L450) | Darwin 规格直接指向 Next + API 37.0 + `arm64-v8a` + HVF + `P37`（`8/8/7/7`），工具仅取 `37.3.10` 的 `qemu-img`。不再保留 Mac Classic / API 35 规格。 |
| 引擎程序、普通 SDK 工具、实例数据在哪 | [WithProgram](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/root/workspace_darwin.go#L48-L81)、[launcherExe](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/emu/engine.go#L214-L242)、[EngineEmulatorDir](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/root/engine_components.go#L321-L325) | 新增一次解析的运行路径快照。启动、预检、身份核对、窗口、诊断和更新都读取这份快照。原生工作区继续拒绝 `sdk/emulator`。便携布局由单独适配器保留。 |
| 引擎在跑、窗口在跑、游戏已绘制、主机已呈现 | [启动流程](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/emu/start.go)、[窗口进程](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/emu/window/proc.go#L371-L429)、[游戏会话草案](https://github.com/ModAVD/ModAVDManager/blob/892735e31c3a246ac5055e13ad0cd88a2dd5b1c0/internal/emu/game_posix.go#L22-L99) | 拆开进程身份与窗口身份。`play` 要有可用窗口，普通无头启动允许独立成功。显示状态不能从 PID、ADB 在线或客体绘制状态推算。 |

### 3.2　最小代码边界

以下名称是拟议接口。优先扩展仓库已有对象，等两个调用方都确定后再抽新包。

| 责任 | 应该放在哪里 | 向其他模块提供什么 |
|---|---|---|
| 规格与选择策略 | Manager `internal/engine`，接住 `avd.NewInstanceSpec` 及各入口的默认策略 | 纯数据 `Spec / Runtime`、显式选择、可创建与默认原因。由上层把平台和已装组件传入，避免 `root ↔ engine` 循环依赖。 |
| 运行路径 | `internal/root` 保持底层路径与工作区校验，`internal/emu` 将规格与已绑定根合成 `ResolvedRuntime` | 明确的 launcher、QEMU、probe、qemu-img、ADB、镜像、窗口、发现目录和版本标识。一次操作固定一个快照，子步骤不重读默认。 |
| 组件和预检 | `internal/root/components.go`、`components`、`emu/precheck`、`internal/tools/macossdk` | 以平台、引擎、来源、镜像为索引的清单和验证结果。按需补齐，缺镜像不能误报缺引擎，缺窗口不妨碍无头模式。 |
| 运行时实现 | 续用 `emu.engineOps`、`hostlaunch`、`emu/boot` 和 `internal/adb` | 负责参数、环境、发现并证明本轮引擎身份。`BootHandle` 在真实 QEMU 绑定后发布，客体就绪后补充 boot_id。完整提交契约见 3.3。 |
| 独立窗口 | `emu/window`、`windowrec`、`root/window_layout.go`、`internal/macos`，渲染代码归 Core 的窗口补丁 | `Attach / Reveal / Activate / Detach` 绑定 `BootHandle`，返回窗口 PID 和创建时间、所有者、连接及首帧状态。拒绝绑定到旧开机。 |
| 游戏意图 | #572 的 `emu/game` 和 `game_posix.go` | 通过已绑定的 Guest 执行启动和前台观察。窗口只收展示请求，无需解析包名或管理版本。 |
| 构建与更新 | Core `ports/macos` 管构建、装配和静态验包，Manager `posix/generation` 管程序选择，`update` 保持旧契约 | 窗口与引擎可以独立编译，升级以已验证的兼容组合发布和回退。运行时代码不负责构建或修改下载包。 |

**能力按交集算。** 引擎声明 ∩ 已校验制品 ∩ 宿主能力 ∩ 镜像能力 ∩ 实例策略。`check`、CLI、GUI 和 MCP 使用同一结果，执行前再校验。先开放新建、启动、状态、应用启动、停止和经验证的窗口。克隆、扩容、磁盘整理、共享内存、游戏键位、Root 和 Play 导入逐项放行。Google Play 镜像内置商店与向 Google APIs 镜像导入商店分开判断。

### 3.3　开机身份与租约的提交点

这里规定**拟新增的持久化契约**。沿用 [实例操作锁](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/emu/operation_locks.go#L13-L59)、[开机轮次和启动标记](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/emu/start.go#L453-L497)。当前调用 `startEmulator` 后才写 setup marker。新增的意向租约必须早于 [hostlaunch.Spawn 的实际启动](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/emu/hostlaunch/spawn.go#L72-L89) 和任何可能继续代为启动的 helper。setup marker 继续负责开机进度，程序回收只认下面的租约与复核结果。

| 记录 | 身份和内容 | 何时更换 |
|---|---|---|
| `ResolvedRuntime` | 工作区 ID、实例 ID、实际引擎、程序代际 ID 与提交 ID、镜像摘要、磁盘格式版本、已校验程序路径、端口快照 | 每次开始操作时生成。接管存量进程时使用该进程所属组合，禁止从新默认值重新推算 |
| 启动意向租约 | `lease_id + launch_id + record_revision`，绑定运行快照、实例目录身份、启动者身份、预期 launcher / QEMU 和端口。`launch_id` 可复用满足唯一性要求的开机轮次 | 每次实际拉起新建。重试、取消、回收必须核对原记录版本，过期回调无权更新 |
| `BootHandle` | `launch_id`、launcher 观测状态与已核验身份、最终 QEMU 的必需身份、各自持锁或监听的角色、运行记录与端口。Android 可查询后附加 `boot_id` | 最终 QEMU 绑定后才发布。客体重启保留外层进程租约，替换客体身份并终止上一轮游戏与输入会话 |
| `WindowBinding` | `launch_id + boot_id + window_session_id`、窗口进程身份、会合短名、协议与能力、授权修订号、输入所有权状态 | 每次新挂接分配独立 ID。复用同一已核实窗口时不重复创建。不能用 `KeymapSession` 代替 |

Darwin 的进程身份沿用 [proc_pidinfo 读取微秒级创建时间](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/macos/proc_darwin.go#L70-L85) 和 [proc_pidpath](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/macos/proc_darwin.go#L234-L249)。将 PID、`pbi_start_tvsec × 10⁶ + pbi_start_tvusec`、真实可执行文件及制品身份，与 AVD 规范路径、实例 ID 和当前端口所有者一起核对。采样前后重查创建身份。`ps lstart` 只供人查看。系统校时、休眠和文件 mtime 均不能单独证明进程已换代。超时用相对时钟，唤醒后重新取证。

| 持久状态 | 提交条件 | 中断或崩溃后的处理 |
|---|---|---|
| ① 已占位 `intent` | 取得实例操作权，与 GC 共用短暂的制品引用互斥。复核选中的代际仍可用，先持久化租约、程序引用和端口预留，再放行 spawn。交接期间保护启动器可能使用的整组已验证制品，包括受管的回退核心。写入或同步失败立即返回 | 管理器可能在子进程启动后、PID 回写前退出。租约继续阻止回收。不得因为记录没有 PID 就判空 |
| ② 交接中 `launching` | 立即记录启动器 PID、创建时间、路径和启动轮次。能观测到中间 helper 时也登记。此时不能把启动器当成 QEMU | 启动器已退出也要查后继。若仅捕获到可信的子进程证据，单独标记启动器已退出或未观测，禁止伪造其 PID。复核发现记录、持锁者与监听者。无法确定是否仍有在途 helper 时保留占位 |
| ③ 已绑定 `bound` | 目标 QEMU 路径、创建身份、AVD、运行记录及端口相符。分别记录 launcher 持锁与 QEMU 承载服务的证据。以同一租约原子提交 `BootHandle`，不先删除意向记录 | 预期 Next 却转交 Classic、出现多个候选或证据冲突时阻止接管和写操作，保留占用并提示复核。不能凭父子 PID 或端口单项认领 |
| ④ 已就绪 `ready` | 用本轮私有 ADB 核对目标、Android 启动状态、包管理器与 `boot_id`。通过后才允许发起游戏会话 | 同一 QEMU 内 Android 重启时撤销旧输入，重做就绪检查。旧窗口或等待者不能跟到新客体 |
| ⑤ 退出中 `draining` → 可释放 | 先停止本轮输入和窗口，执行正常关机。确认相关进程、锁、注册和端口均已释放，再结束租约。共享服务有独立引用 | 取消观察、启动超时、GUI 退出均不自动释放仍在使用的制品。无法确认时标为待核对，阻塞回收，不杀未知进程 |

**恢复与回收执行同一套对账。** Manager 启动、显式恢复和 GC 前，合并意向、运行记录、进程清单、锁与端口证据。唯一匹配则补全，确认启动者及可能的后继都已结束且无占用才撤销。证据不完整就保留并显示原因。租约过期只触发复核。已登记的占位不得因超时直接删除。阶段 N3 的隔离试验先关闭自动 GC，R1 通过故障注入后才开放。

写记录采用私有目录、同卷临时文件、内容同步、原子替换、父目录同步和版本比对。替换已发生但落盘状态未确认时重新读取和核对，禁止当作没有提交。GC 在引用互斥下复核活跃、待试、回退、开机及窗口引用，先将候选标记为不可新增引用，移出前再次检查。耗时进程探测与试启不占用 `state.lock`。任何不一致都取消回收。

#### 3.3.1　GC 被中断如何恢复

GC 状态与程序健康记录分开存储。`gc_id + generation_id + commit_id + revision` 标识一次操作。每次启动、选择回退与新一轮 GC 前先恢复未完成操作。候选进入回收前，必须证明没有活跃、待试、回退、开机意向和窗口引用，并且仍保留当前可运行组合与必要的兼容回退。只有一个可用回退时，它必须保留。

| 持久状态 | 重启时的处理 |
|---|---|
| `marked`，原目录仍在 | 该标记只禁止发放新引用。取得回收互斥并确认原操作已停止，重新读引用、版本、内容身份和兼容性。现在需要保留的完好版本按原修订号撤销标记并恢复可选。仍符合回收条件才接续操作 |
| `quarantined`，已同卷移入私有暂存区 | 重新核对同一操作的源、目标和目录身份。若原路径已空、暂存完整且该组合变成必要回退，在锁内恢复原位、同步目录、复验后清标记。双份、残缺或归属不明时保留现场并报告，不覆盖其他版本 |
| `deleting` 或仅剩日志 | 首次不可逆删除前再核验无引用及替代组合，持久化授权状态。中断后只处理对应回收操作的剩余内容。目录已删则核实原址与暂存区后补记完成。部分删除的版本不得恢复为可用 |

重命名与日志更新之间也会崩溃，按实际目录和日志双向核对。任何阶段都不能因 GC 遗留标记写入“版本已坏”、扣试启次数或无限期跳过唯一健康回退。证据不足时阻塞该次回收，并给出复核或重新获取制品的路径。验收见 D1 的 G1–G3。

### 3.4　依赖方向要能由 CI 检查

目标依赖为 `cli / ui / mcp → 应用用例 → engine、root、运行时适配器`。`engine` 的纯策略只接收显式宿主事实、镜像和策略输入。`root` 保留路径与快照，不反向调用策略。`emu` 负责组合。现有 [engine.go](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/engine/engine.go#L8-L16) 仍引用 `root`，先保留单向过渡适配，再迁出宿主查询与环境读取，禁止新增反向边。

N1 随测试建立 `go list` 导入边与 Go AST 检查。新业务代码禁止直接调用 `runtime.GOOS`、`CurrentPlatform()` 或读取全局预览开关。平台探测限于显式装配点和系统适配文件。既有调用逐项登记并随 N1–N5 收紧，已迁出的调用不能回流。Darwin 结论只接受原生 ARM64 且启用 cgo 的完整文件图。详见[目录与 CI 迁移表](ModAVD-macOS-Next-Layout.md)。

## 4　执行顺序与拆分建议

每行是一项可验收的工作。涉及两个仓库时分别提小 PR，以协议版本、样例和互操作记录连接，避免必须同一天合并。表中 N、C、R 编号仅用于这份计划。

| 顺序 | 交付范围 | 完成判据与退路 |
|---|---|---|
| N0a · 无头主验通过 | 普通 SDK 37.3.10 + Preview 37.1.11 对齐 Linux，再测 37.1.12。固定 Android 17 ARM64 Play。独立测试目录，保留旧 Classic 对照 | 使用私有 ADB 验证两次冷启、写入标记、正常关机和重开。核实实际进程路径、HVF、Android 版本和端口归属。未通过时先排查上游和环境。 |
| N0b · 显示协议有条件通过 | 复用 N0a 的隔离工作区，用独立 C++ 探针验证认证画面和输入 | 设置页面随触摸更新，重连和吞吐通过。N4 按 4.2.2 适配行序、流轮次和尺寸上限。 |
| N1 · Manager 选择策略 | 拆分支持、显式新建、缺省新建和存量解释。跨平台表驱动测试配合生产依赖和 AST 检查 | Windows 默认 Next 并可运行原有实例。Linux 与 Apple Silicon Mac 只支持 Next。开关不影响默认值。[本地检查入口](ModAVD-macOS-Next-Layout.md#manager-archcheck)已验证。 |
| N2 · Manager 路径和组件 | 绑定便携和工作区程序目录，按许可、摘要和版本核对本机归档，校验 P37 特例 | 预检、启动和身份判定使用同一程序。分开校验 SDK 工具、N11、adb 和镜像。逐项缺失时在写入实例前拒绝创建。 |
| N3 · Manager 无头运行 | 启动前持久化租约，分开核验启动器与 QEMU，隔离两套私有 ADB | [实机验收](ModAVD-macOS-Next-Checks.md#manager-headless)覆盖省略和显式创建、冷启、超时接管、同编号跨根并发、同步关机与重开。证据不完整时保留现场。 |
| N4 · macOS 原生窗口（取消 Qt） | **直接做 Swift / AppKit + Metal（`CAMetalLayer`）最小 `.app`**（薄 C ABI 包装 N0b C++ gRPC 客户端，仅用 CLT）；取消 `qtbase 6.12.1` 下载与 3 天 Qt 原型 | **原型期先完成可玩闭环**：gRPC 鉴权画面、触控/键盘/4 方向旋转、Retina 坐标、中文 IME、重连、`101 px` 边缘 RGB 核查、真实 `presentedTime` 性能与真游戏测试。**发行加固期再补** 4.2.1 的双向 `LOCAL_PEERTOKEN`、`SCM_RIGHTS` 心跳与多机签发。 |
| N5 · Manager 窗口与游戏会话 | 汇合 N3、N4 和 #572 的冲突修复。把挂窗结果、焦点目标和首帧信号接入 `play` | 冷启、复用、无头转挂窗和窗口崩溃可恢复。应用启动、客体绘制和主机显示各有证据。旧 `start`、`launch` 和 JSON 契约通过。 |
| R0 · 版本状态机补强 | 可独立并行，修已合入 #375 的回退取消和首次安装持久性（`internal/posix/generation/` 与全部 21 个开放 PR 零重叠） | 取消不遗留本次的占位。进程崩溃恢复和并发升级后，始终能识别最近已验证组合或返回明确的阻塞原因。 |
| R1 · 发行加固、装配与回退 | 真游戏闭环通过后执行：补齐双向 `LOCAL_PEERTOKEN`、`SCM_RIGHTS` 心跳、短路径套接字、GC 恢复、工作区绑定、签名/隔离传播与更新诊断 | 在第二台干净 Mac 上完成首次安装、升级、失败回退、旧实例重开。程序更新无权覆盖用户数据。 |
| N6 · 预览到默认发布 | 根据第 8 节实机表决定是否对外默认发布 Next | 达到第 8 节标准才开放。 |
| C0–C2 · Classic 升级（Mac 已移出范围） | **Mac 不再需要**；仅保留 `37.3.10` 中 `qemu-img` 作为普通工具依赖。Windows Classic（API 34）独立维护。#774 仅针对 macOS Classic，已归档，无活跃目标平台。 | — |

**后续阶段。** 无头路径已经完成本机闭环。窗口和游戏体验仍须独立验收，R0 独立推进，R1 负责安装、更新和回退。目录调整单独排期。

### 4.1　N0 到 N3 的具体改造

**N0a 已验证的范围。** A 组 N11（37.1.11）与 B 组 N12（37.1.12）分别使用独立数据盘，固定 P37 和普通 SDK 37.3.10 工具。两组各两次主验冷启均进入 `bin/qemu-system-aarch64` 11.0.2，使用 HVF、gfxstream 和 KosmicKrisp，未转交 Classic。Android 17 / API 37，arm64-v8a，客体页 4096 B，宿主页 16384 B。按脚本服务同步关机后重开，开机身份更新、标记保留、磁盘链一致。保留 N11 为基准，N12 为对照。N0a 未覆盖的 Manager 接管和多工作区并发见[验收表 G](ModAVD-macOS-Next-Checks.md#manager-headless)。

1. **验证真正的引擎。** 从 `emulators;17204250` 与 `emulators;17269585` 各自的启动器出发，记录实际子进程、程序目录和版本。Next 的 QEMU 在 `bin/qemu-system-aarch64`。Classic 在 `qemu/darwin-aarch64/`。[上游启动器](https://android.googlesource.com/platform/hardware/generic/goldfish/+/3614968952096ce601e4e421bf5ced98c25a8535/emulator/launcher/trampoline.cc#44) 在特定条件下会转交旧引擎。只看到 Android 17 或名为 `emulator` 的进程无法判定引擎。先验证无窗口启动，再验证 gRPC，最后加游戏。
2. **抽出规格、安装来源和镜像。** [DarwinComponents](https://github.com/ModAVD/ModAVDManager/blob/3ff30a33506937ee17f4fb1c626d34df96f56cca/internal/root/components.go) 已指向平台工具与 P37。API 37.0 单独校验 `SystemImage.Abi`、标签、API、包内 revision、镜像摘要及 `encryptionkey.img`。同步修改 [Darwin 预检](https://github.com/ModAVD/ModAVDManager/blob/3ff30a33506937ee17f4fb1c626d34df96f56cca/internal/emu/precheck/check_darwin.go)、[组件判定](https://github.com/ModAVD/ModAVDManager/blob/3ff30a33506937ee17f4fb1c626d34df96f56cca/internal/emu/precheck/check.go)、`components status / fetch` 和验包工具。复用 Linux 的 Stock 思路，勿继承其硬编码的 `x86_64`。P37 的目录 / 安装 XML / 包内属性 / 安装后属性实测为 `8 / 8 / 7 / 7`。这是两种安装方式的对账结果。原始 ZIP 没有 XML，装配时通过 ZIP 摘要间接确认包内属性，直接核对安装后属性，XML 存在时才校验。只按验收表 A3 的来源与完整摘要核对该精确组合，不外推 G37。
3. **分离路径。** 便携根将工具放在 `sdk/emulator`，将 N11 放在同级 `sdk/engine-next`。不能把 N11 嵌入 SDK 的签名资源树。原生工作区只在 `sdk` 里放 platform-tools 与系统镜像，两份程序从工作区外绑定。用 `ditto -x -k` 保留资源签名扩展属性，分别严格验签。
4. **整理启动参数。** 复用 [NextArgs](https://github.com/ModAVD/ModAVDManager/blob/3ff30a33506937ee17f4fb1c626d34df96f56cca/internal/emu/hostlaunch/args.go) 里经过验证的参数。两版均使用 `-no-window`、`-no-snapshot`、`-accel on`、`-gpu host`、认证 gRPC 和 `-no-metrics`，崩溃开关设为 `ANDROID_EMU_ENABLE_CRASH_REPORTING=0`。两版都拒绝 `-no-qt`。加 `-share-vid` 虽能开机，未观察到预期的命名共享内存。两项均从基线排除，不强制 Windows 的 `trampoline.force_version=10`。完整组合见验收表 B1，端口按本节下表分配。
5. **用明确的能力选进程模型。** [environment.go](https://github.com/ModAVD/ModAVDManager/blob/3ff30a33506937ee17f4fb1c626d34df96f56cca/internal/emu/hostlaunch/environment.go)、[discoveryDirFor](https://github.com/ModAVD/ModAVDManager/blob/3ff30a33506937ee17f4fb1c626d34df96f56cca/internal/emu/engine.go) 按进程模型区分宿主。实测启动器持有 `hardware-qemu.ini.lock`、监听 console，QEMU 监听客体 ADB 和 gRPC，在隔离 HOME 下的 `Library/Caches/TemporaryItems/avd/running` 写入记录。Classic 的 [Darwin 目录规则](https://github.com/ModAVD/ModAVDManager/blob/3ff30a33506937ee17f4fb1c626d34df96f56cca/internal/adb/discovery_darwin.go) 只作线索。
6. **确认身份后再操作。** [NextRuntimeOf](https://github.com/ModAVD/ModAVDManager/blob/3ff30a33506937ee17f4fb1c626d34df96f56cca/internal/adb/identity_posix.go) 的 Darwin 分支核对 PID、创建时间、实际可执行路径、当前运行记录、工作区的 AVD 路径与稳定的 `avd.id`（`avd.name` 可为自定义标题）、端口归属。开机后附加 `boot_id`。遇到 PID 复用、过期记录、权限不足或指向其他根，停止认领，不允许盲目结束进程。按同一规则覆盖状态、接管、停止、窗口、错误报告，避免各写一套。
7. **逐步解除宿主判断。** 首次切入点是 `engine.definitionFor` 和 `engineOps`，之后逐个迁移预检、参数、进程、窗口和磁盘。宿主系统调用留在 Darwin 文件，业务代码只按能力和策略分派。保留跨平台表驱动测试和旧接口适配层，调用方迁完再移除重复字段。

**N3 交接。** 两版 QEMU 均保留隔离 `HOME`、归一化的临时目录、内部 ADB 端口和崩溃开关。未保留 `ANDROID_USER_HOME`、`ANDROID_AVD_HOME`、`ANDROID_SDK_ROOT` 和 `ADB_LOCAL_TRANSPORT_MAX_PORT` 等。启动器与 ADB 服务仍须逐项验证环境。对真实后继，结合父子关系、内核创建时间、可执行路径、工作区、当前记录、锁及各端口监听者复核。不能只靠继承环境认领，也不能因字段缺失跳过身份检查。

**N3 退出。** 按验收表 B2 核对身份后先 `sync`，成功再对同一目标 `emu kill`。分别确认 QEMU、启动器、记录、运行锁和端口释放。N11 严格离线补测中，QEMU 已退出且五个计划端口均空闲，启动器仍持锁超过 5 分钟。经单独授权仅向已无客体的启动器发送一次 `SIGTERM`，下一次常规冷启自行回收失效锁，随后自然退出。N3 遇到滞留须保留占用并报告，禁止自动照搬该次人工处置或手删锁。根因未证实，N12 未重复该严格条件。

#### 每工作区独立 ADB，不共享服务

沿用 [端口规划](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/root/root.go#L47-L125) 与 [运行快照](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/root/runtime_snapshot.go#L55-L106)。一个工作区独占一对服务端口和一个实例端口段。`adbServerPort` 是 Manager 内部服务，`scriptAdbServerPort` 是 MAA 与脚本服务。按[项目约定](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/AGENTS.md#L39-L45)，手工命令和验收脚本从当前根的 `mas-avd.json` 读取后者，带 `-P` 及经验证的 `-s`，不碰 5037。

| 配置示例 | portBase | Manager 服务 | 脚本服务 | 同为实例 0 的 console / ADB / gRPC |
|---|---:|---:|---:|---|
| 原默认根，实验不使用 | 20000 | 20050 | 20049 | 20000 / 20001 / 20002 |
| 独立测试工作区 A | 21000 | 21050 | 21049 | 21000 / 21001 / 21002 |
| 独立测试工作区 B | 21100 | 21150 | 21149 | 21100 / 21101 / 21102 |

- 示例值须先通过 `CheckPorts`、端口有效性与实际占用检查。实例 i 的 console 为 `base + 10 × i`，另两端口依次加 1 和 2。每段按 100 个端口分配，实例编号 0–9，保留索引 5 不供实例使用。测试根不接入按默认端口识别实例的 AUTO-MAS。
- 新根在同一用户的分配锁下选择互不重叠的整段，连同两项服务端口按一个配置提交。先保留再绑定，绑定后复查 PID、创建时间、程序路径、`ANDROID_AVD_HOME`、`ANDROID_SDK_ROOT`、监听者和序列号。复用 [serverBelongsTo](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/adb/server_identity_posix.go#L41-L73)，仅允许接管本工作区的服务。
- [原生工作区已关闭默认服务共享](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/root/root.go#L797-L812)。便携 Darwin 测试根显式写 `"shareDefaultAdbServer": false`，因为该模式省略此项时可能向正在运行的默认服务注册。原生根即使收到 `true` 也保持隔离。沿用 [Client.Env](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/adb/adb.go#L155-L178)，只在本轮子进程环境覆盖 `ANDROID_ADB_SERVER_PORT`，移除 [继承的 socket 和地址重定向](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/adb/server_identity_posix.go#L26-L39)。保留禁扫本机其他模拟器和原生工作区的 USB / mDNS 限制。
- 引擎先注册到 Manager 内部端口。脚本需要接入时，在同一工作区用 [EnsureScriptServer](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/adb/adb.go#L380-L394) 确认服务，再用 [ShareWithScriptServer](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/adb/default_server.go#L31-L42) 仅注册已核验的目标。重复注册、服务重启和身份变化都要复验。脚本端口尚未就绪时，禁止切到默认服务。
- 真实监听成功前仍可能被外部进程抢占。首次分配失败时撤回本次未生效的预留，重新选择整段。已配置根的冲突应报错并建议停机后整体改配，不能静默改端口、借用其他根服务或杀占用者。实例退出只释放本轮占用。工作区保留映射，停用或改配时须核对服务、客户端及活跃实例均已离开再释放整段。

**工作区持有独立的宿主配置与密钥。** 为相应 SDK 工具、启动器和两个 ADB 服务构造隔离的 `HOME` 与 `ANDROID_USER_HOME`，沿用 `ANDROID_AVD_HOME` 和 `ANDROID_SDK_ROOT` 的既有绑定。另核实 QEMU 实际保留的 `HOME` 和所用 AVD。两个服务共用该工作区的授权密钥。不同工作区不得共享本地标识或私钥。禁止日志或上报包含整个进程环境。按验收表 A5、B2、P3 验证。

### 4.2　N4 与 N5 的窗口协议

| 场景 | Classic | Next |
|---|---|---|
| 冷启动 | #774 原型已归档 | 先启动无头引擎，确认真实引擎和认证端点，再接独立窗口。第一版允许显示启动状态，收到有效帧后显示画面。 |
| 已有实例 | 恢复本身已有的窗口。已运行的无头 Classic 不承诺热挂窗 | 先复用已验证属于本轮的窗口。没有窗口才创建。对独立窗口 PID 激活，避免把焦点请求发给无头 QEMU。 |
| 画面与输入 | QEMU 自有 Qt，首帧和遮罩走 Classic 路径 | 首轮优先验证认证 gRPC `streamScreenshot` 与输入。需要时再测共享内存。帧队列设上限，丢弃过时帧，触摸的按下、移动、释放有序传递。 |
| 关闭与故障 | 明确区分正常关机和核心异常退出 | `Detach` 释放输入和窗口连接，默认保留共享实例。窗口崩溃可重新接入。QEMU 退出则清理该轮窗口，不能碰新开机。 |

优先阅读 [Linux Fishtank 补丁](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/incoming/linux-next-fishtank/0001-linux-next-fishtank.patch) 和[画面序号采样](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/incoming/linux-next-fishtank/0006-linux-display-stream-fps.patch)。窗口源码来自 Classic 相关 Qt 树，运行时连接独立 Next。把共享窗口行为、Darwin 原生交互、引擎通信分开。先验证最小窗口对接，避免把整个 Classic GUI 重新绑定进 Next。

**避免循环等待。** 挂窗要先证明窗口进程与该轮引擎完成连接，能接收画面。此时允许调用 `OpenApp`，不能预先等待尚未启动的游戏画面。随后观察目标应用前台、客体绘制和新的主机帧，再决定何时显示。独立窗口首次显示应有自己的超时上限。超时仍可交互时展示当前页面并提示，认证失败则停止挂接。

**显示状态分三级。** `app.ok` 表示应用启动结果，#572 的 `game.window=drawn|timeout|unavailable` 保存客体目标窗口信息。主机状态另作可选字段或内部事件，区分已连接、收到帧、已呈现、激活被拒。只有提交到显示端并有相应证据，才记录已呈现。目标绘制后应观察更新的画面序号，仍不能单凭序号断言内容一定属于目标游戏。登录页、权限弹窗或超时应允许用户看见并操作。

**修复要排在游戏接入之前。** [#572 审查](https://github.com/ModAVD/ModAVDManager/pull/572#issuecomment-7920861467) 指出 Linux 已有窗口和冷启动分支会忽略挂窗失败。`play` 在 `OpenApp` 前确认可用窗口，失败时报告原因，保留已在运行的 Android，跳过 `--wait`。普通无头启动仍允许。热启分支当前的 `requestGameActivation(q)` 要改为激活绑定窗口。焦点被系统拒绝时提示手动切回。取消等待仅释放观察者。

**复用 #572 时再处理一处主线差异。** [当前 Start](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/emu/start.go#L64-L80) 在启动完成处调用计数。#572 将 `play` 分派到单独路径。合并时保留共同的开机结果处理，按用户设置仅处理一次真实开机，接管、试启、等待结束不重复计数。[现有映射](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/emu/boot_count.go#L32-L44) 将 Classic 固定算成 Android 14，Mac API 35 实为 Android 15。按镜像核实版本，[接收范围](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/bootcount/bootcount.go#L164-L180) 未覆盖的版本先跳过，测试与试启禁用外发。

#### 4.2.1　窗口自己监听，控制端按需连接

**一个已挂载窗口对应一个 `Fishtank.app` 进程。** 该进程拥有输入独占锁、控制套接字和引擎连接。Manager、CLI、MCP 是短连接客户端。窗口退出时监听随之结束。用户可以在 `play` 返回后关终端、关 Manager 窗口或退出整个 Manager，游戏与输入继续工作。`--wait` 只增加观察者。首版不引入必须依附 Manager 存活的会话模式。

```text
CLI / ModAVD.app ── 连接、验对端、授权一次、收到 Active ──► Fishtank.app
CLI / ModAVD.app ── 正常退出                                │
                                                            ├─ 已认证的帧流和输入 ⇄ 绑定的 QEMU
后来的 CLI / GUI ── 重新验对端，查询、激活或撤销 ───────────► │
                                                            └─ 独立核对客体 boot_id
```

**启动和寻址**

1. 复用 [windowrec.Record](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/windowrec/windowrec.go#L25-L40) 记录会话。实例窗口锁内先核对 `launch_id + boot_id` 与现有持有者。已验证且兼容则激活它。仅新挂接才持久化新的 `window_session_id`、短随机目录名、记录版本和 `pending`，保留程序引用。耗时握手在释放短锁后进行，提交时按原版本复核。
2. 新开一律由 Darwin 适配器通过 `NSWorkspace.openApplication(at:configuration:completionHandler:)` 启动固定制品的 bundle，设置 [`createsNewApplicationInstance = true`](https://developer.apple.com/documentation/appkit/nsworkspace/openconfiguration/createsnewapplicationinstance)，初始 `activates = false`。`Info.plist` 省略 [`LSMultipleInstancesProhibited`](https://developer.apple.com/library/archive/documentation/General/Reference/InfoPlistKeyReference/Articles/LaunchServicesKeys.html) 或设为 false。CLI 也走同一入口并等异步回调，记录返回的 `NSRunningApplication` 身份。验证另一个实例得到不同 PID。系统复用错误窗口、无图形登录会话或启动超时均停止本次挂接，不向旧实例送凭据。禁用 `open -n` 和直接执行 bundle 内二进制的隐式重试。
3. Manager 从 [`confstr(_CS_DARWIN_USER_TEMP_DIR)`](https://developer.apple.com/library/archive/documentation/Security/Conceptual/SecureCodingGuide/Articles/RaceConditions.html) 取用户临时根。窗口独立解析并校验同一根。macOS 上 `/var` 是指向 `/private/var` 的系统符号链接；双方先对系统临时根做 `realpath` 规范化并核对预期前缀与属主，再只对规范化临时根**以下**新建的短目录与节点严格禁符号链接。用安全随机名独占创建 `0700` 目录，例如 `mv.<16位随机十六进制>/w` 中的父目录。只把非敏感会合标识交给 Launch Services。工作区路径、用户名、凭据和原始实例名不拼入地址。临时根不可用、所有者异常、目录被替换或子路径出现符号链接时拒绝挂接，禁止盲信环境中的 `TMPDIR` 或退回公共固定文件名。
4. [Darwin 的 `sun_path[104]`](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/un.h#L72-L89) 包含终止空间。双方对实际传给 `bind` / `connect` 的**规范化**完整文件系统路径（如 `/private/var/...`，比 `/var/...` 多 8 字节）按 UTF-8 字节计数，拒绝嵌入 NUL，检查 `n + 1 ≤ sizeof(sun_path)`。本计划再留 1 字节，统一采用 `n < 103`，即最多 102 字节。先用短名，超限重选更短且仍然随机的名字，仍不满足则返回 `socket_path_too_long`，维持无头实例。禁止截断。`0700` 是目录权限，窗口在其中独占绑定 `AF_UNIX / SOCK_STREAM`，套接字节点限 `0600`。控制端连接前后核验目录与节点类型、UID 和文件身份。只清理自身记录对应且已确认无持有者的节点。

**双方身份与凭据**

- **核对发现记录。** 只从当前运行快照的可信目录打开记录。逐级核对目录与所有者，最终文件使用 `O_NOFOLLOW`，再对同一 FD 做 `fstat`，要求当前 UID、普通文件、单硬链接、有限大小以及无组或其他用户访问权限。对受管文件使用目录 0700、文件 0600。拒绝重复关键字段、越界路径、过期记录及非本机回环端点。交叉核对 QEMU 身份、AVD、端口和监听者。发现文件只提供线索，同 UID 也不能单独证明归属。
- 每次连接都在各自已连接的 FD 上读取 [`getsockopt(SOL_LOCAL, LOCAL_PEERTOKEN)`](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/uipc_usrreq.c#L859-L893)。检查得到完整的 `audit_token_t`，封装成 CFData，通过 [`kSecGuestAttributeAudit` 和 `SecCodeCopyGuestWithAttributes`](https://github.com/apple-oss-distributions/Security/blob/main/OSX/libsecurity_codesigning/lib/SecCode.cpp#L148-L199) 取得动态代码对象，再用 [`SecCodeCheckValidity`](https://github.com/apple-oss-distributions/Security/blob/main/OSX/libsecurity_codesigning/lib/SecCode.h#L192-L222) 验证预期的代码要求。校验有效 UID、登录会话、进程代次、预期 app / CLI 身份、已验证制品及协议。首次挂接还要匹配 Launch Services 返回的进程，后续控制端须在兼容清单内。单独的 `LOCAL_PEERPID`、进程路径或相同 UID 均不足以授权。
- Manager 校验窗口，窗口也校验 GUI 或 CLI。独立可信的发布清单限定双方角色。Developer ID 路径核对指定团队与标识，ad-hoc 路径按预先验证、固定的制品与代码摘要逐项匹配，不能信任对端自报的摘要或任意有效签名。本地 ad-hoc 开发每次重编 CLI、`ModAVD.app` 或 `Fishtank.app` 后须同步更新测试清单中的 CDHash / 代码摘要，避免将预期的鉴权拒绝误诊为故障。无可信绑定时只运行隔离实验。控制 FD 禁止继承或转交。互换一次性随机挑战，绑定会话三元组、请求 ID、协议与命令。在交付凭据和敏感操作前复核对端身份。校验不支持、取证失败、连接换人或重放均拒绝，不能退回只查 PID。
- 首次获准的 `Attach` 通过该连接交付一次 gRPC 凭据。后续 `Status / Reveal / Activate / Revoke / Detach` 复用同一监听地址，每次重新鉴权，不能取回原凭据。严禁凭据进入 argv、环境、发现文件副本、控制记录、日志和错误。上游的运行发现记录单独按前述规则保护。拒绝无认证 gRPC 降级。

**输入权的提交边界**

| 状态或事件 | 唯一允许的处理 |
|---|---|
| 尚未授权 | 窗口取得本轮输入独占锁，核验 QEMU、客体和首个有效帧，返回 `Ready`。此时不能发输入。发起方复核原记录并持久化 `granted` 后发送 `Commit`。窗口按本轮 ID 复核并启用，回送 `Active`。`play` 收到或查询到同一 `Active` 才能继续启动应用 |
| 初次连接断开 | `Commit` 前未激活的窗口有界等待，超时撤销自身待挂接资源。`Commit` 或回执结果未知时先查同一会话，不能发第二份凭据、重复开窗或误撤已生效的输入权 |
| 已激活，控制客户端离开 | 普通 EOF、CLI 返回、取消等待、Manager 正常退出或崩溃只移除观察者。窗口继续监听和游玩。后来者重连后按会话查询。监听节点意外丢失时，保留现有锁与程序引用，只允许原持有者安全恢复监听，禁止新建第二窗口冒领 |
| 失焦、休眠、传输中断或身份不明 | 暂停新输入，目标仍可信时释放按键和触点。失焦恢复、唤醒和重连先重验。若 QEMU 换代或 `boot_id` 改变则废止旧授权，禁止向新客体补发释放事件。无证据时保持暂停并显示原因 |
| 显式撤销或关闭 | 验证会话三元组和请求 ID，停止输入、在原连接安全释放、关闭引擎通道、确认撤销并退出。控制端需核实旧进程及锁都已释放才可另授。回执丢失按原请求重查。上游静态 token 不能靠换 ID 失效。过期命令返回 `stale_session`，不得影响新会话 |

**Manager 退出后如何核验客体。** [`getStatus`](https://android.googlesource.com/platform/hardware/google/aemu/+/27a4a3332899ccdacf3f0bfa4d2d618572cb5c6b/protos/services/emulator-controller/emulator_controller.proto#1792) 的 `booted` 与 `uptime` 无法证明 `boot_id`。首版计划由 Manager 在挂窗时对[已验证且在监听的本工作区私有 ADB](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/adb/readonly_darwin.go#L10-L20) 建立固定目标、只读的客体身份观察流，使用 `host:transport-id:<id>`（而非按 serial 匹配的 `host:transport:<serial>`）绑定当前 transport 和实际 QEMU，避免重连期间撞 serial。只执行固定的 `/proc/sys/kernel/random/boot_id` 读取与心跳。仅将已绑定固定命令的**独立数据流 FD** 通过已鉴权的本机连接以 `SCM_RIGHTS` 交付。macOS 没有 Linux 的 `MSG_CMSG_CLOEXEC`：窗口侧 `recvmsg` 拿到 FD 后须立即显式执行 `fcntl(fd, F_SETFD, FD_CLOEXEC)`，并对套接字设置 `SO_NOSIGPIPE`。窗口核对接收的 FD 类型、唯一性和会话，确认持续读到本轮心跳后发起方关闭自己的副本。该流不接受任意命令，不交付 ADB 私钥、服务控制连接或控制套接字 FD。窗口独立观察进程退出、连接中断与客体代次。旧流 EOF、心跳超时、QEMU 退出或身份矛盾立即暂停，不能只按 serial 重连。建议先测每秒一次心跳、连续 3 秒无有效消息暂停。睡眠恢复和感知断流不等待超时。重新启用由已核实的控制端重新提供同一客体的证明。N4 必测发起进程退出后该流仍活跃，并确认窗口关闭该 FD 后客体侧循环读 `boot_id` 的 shell 进程在下一个心跳周期退出、不留残留。若当前 ADB 传输不能脱离 Manager 存活，窗口验收阻塞，无头路径继续。

**职责归属。** 默认 CoreAudio 输出归引擎音频进程，窗口关闭自身音频，Manager 只管策略与诊断。输入录音默认关，有明确需求才由实际采集的进程申请麦克风授权。剪贴板由前台窗口独占，默认仅用户触发，失焦或换实例即停止同步。中文 IME 的预编辑、候选窗和坐标归窗口，提交文本只走一条已验证客体通道，避免同时注入物理按键和已提交文本。窗口和 QEMU 分别验证设备热切换及失焦行为。

#### 4.2.2　跨仓协议与窗口选型（已拍板原生 AppKit / Metal）

> **选型更新（2026-12-22）**：因窗口仅用于 macOS，**已取消 `qtbase 6.12.1` 下载和 Fishtank Qt 3 天原型**（免除 Qt LGPL 打包、Universal `lipo` 裁剪与 Classic Qt 树维护成本）。直接使用 **Swift / AppKit + Metal（`CAMetalLayer`）独立 `.app`**，通过极薄 C ABI 包装 N0b 已验证的 C++ gRPC 客户端（`gRPC 1.86.1` / `protobuf 35.1`）；首轮用 CLT（`clang++` + `swiftc` + CMake/Ninja）与 `MTLBlitCommandEncoder` 或运行时 `makeLibrary(source:)`，无需完整 Xcode 或离线 `metal` 命令行编译器。Linux / Windows 仍保留各自现有窗口实现。

分开管理两层版本。`window_protocol=1` 约束 Manager 与 helper 的握手、挂接、会话撤销、前台激活与退出。Engine ↔ Window 记录上游 proto 原文件 SHA-256、依赖描述符摘要、引擎构建号、已验证 RPC 与可选能力。不能要求 Google 的运行时主动回报项目定义的协议号或摘要。

**依赖边界。** N3 无头启动、接管和停止通过现有进程、锁、运行记录与私有 ADB 完成。Mac 的这条路径中 Manager 不发 gRPC 请求，[现有 go.mod](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/go.mod) 不为此新增 `google.golang.org/grpc` 或 protobuf，不引入生成的 Go stub。Manager ↔ 窗口只传有界的本机控制消息。Engine ↔ 窗口的 gRPC / protobuf 仅进入 macOS 原生显示客户端（及其 C ABI 动态/静态层）与 N0b 探针。Linux / Windows 不随此次迁移新增链接依赖。

**构建基线。** N0b 实测使用 [gRPC C++ 与 grpc_cpp_plugin 1.86.1](https://github.com/grpc/grpc/releases/tag/v1.86.1)，配套 [模块清单中的 protobuf 35.1](https://github.com/grpc/grpc/blob/v1.86.1/MODULE.bazel#L62) 和 [protoc 35.1 / C++ runtime 7.35.1](https://github.com/protocolbuffers/protobuf/blob/v35.1/version.json)。两次归一化干净构建的 11 项制品逐字节一致。原文、导入、描述符和制品 SHA-256 见[验收表 B3](ModAVD-macOS-Next-Checks.md)。N11 与 N12 的启动器及 Goldfish 库内嵌描述符一致。客户端集合去除 204 个经核实的隐式默认 `json_name` 后与之吻合。未取得可独立核对的 N12 原始文本。Core 固定上游 proto、依赖、生成器、版本、摘要与生成参数，按需从校验过的源码缓存**构建时生成** `*.pb.{h,cc}` 和 `*.grpc.pb.{h,cc}`。生成物不提交到源码仓。按 [Protobuf C++ 匹配要求](https://protobuf.dev/support/cross-version-runtime-guarantee/) 保持生成代码与运行库一致。两次干净构建校验描述符和生成物摘要。Qt 已有依赖冲突时只允许同一进程装载一套一致的库，无法统一就计入 Qt 退出条件。

- 对照 [N11 的 EmulatorController 定义](https://android.googlesource.com/platform/hardware/google/aemu/+/27a4a3332899ccdacf3f0bfa4d2d618572cb5c6b/protos/services/emulator-controller/emulator_controller.proto) 与 [Goldfish 服务实现](https://android.googlesource.com/platform/hardware/generic/goldfish/+/3614968952096ce601e4e421bf5ced98c25a8535/emulator/plugin/grpc/services/emulator_controller.cc#260)。首版必须支持认证后的 `getStatus`、`streamScreenshot`、`sendTouch`、`sendKey`。主显示 0 的宽高、像素格式、方向和每条流的 `Image.seq` 决定绘制与输入换算。换流递增本地 `stream_epoch`，允许序号跳跃，丢弃旧流回调。按 [sendTouch 的未旋转面板坐标](https://android.googlesource.com/platform/hardware/google/aemu/+/27a4a3332899ccdacf3f0bfa4d2d618572cb5c6b/protos/services/emulator-controller/emulator_controller.proto#252) 逆变换。旋转前先释放旧触点，按新几何重算，见验收表 B3。主动旋转、剪贴板和共享内存按能力协商。
- Core 维护协议样例和错误语义，Manager 按固定提交、摘要和本地副本消费。两仓 CI 同跑成功、超时、版本不兼容、认证失败、旧会话、变更方向和错误帧样例。协议主版本不合或必需 RPC 缺失只关闭窗口能力，保留已验证的无头路径。后续引擎升级仍须独立留证。
- N11、N12 已分别验证四项必需 RPC，缺失或错误凭据均被拒绝。若后续版本的认证、帧流或触摸本身不通，回到 N0b 定位或换已验证的 Preview。更换窗口框架不能弥补缺失的引擎接口。

**N4 须沿用的实测约束。**

- 显示 0 显式请求原分辨率、消息内传输的 `RGBA8888`。两版首行在上，左上原点无需翻转。每行 `width × 4` 字节。四方向与 ADB 对照时，距最近边缘 101 px 内有 RGB 差异，原因待查。自然面板到可见画面的顺时针 0°、90°、180°、270° 分别对应返回枚举 0、3、2、1。结合角标和尺寸校准，先量化再逆旋转。
- 两版共 64/64 条重连流都出画，首个 `Image.seq` 均非零。仅受信重开可递增 `stream_epoch` 并重置本地序号基线，接受 0 或非零首序号，拒绝旧流回调。实机熄屏未见零尺寸帧，不能等待 `0×0` 才释放输入。保留验收表 B3.2 对 0 和不活动帧的合成回放。
- 1080p 下默认 4 MiB 接收上限失败。独立画面通道设 12 MiB，控制消息另限长。仍须限制长边 1920、总像素 2,073,600。原面板 1080 × 2400 超限，先选支持的尺寸或协商缩放。

**原始帧达标，当前无需 MMAP。** [N0b 实测](ModAVD-macOS-Next-Checks.md#n0b-显示与输入)显示，两版在 720p 持续运动源下各测 3 轮，均约 60 fps。N11 / N12 探针 CPU 分别为单核 6.78% / 6.23%，收帧间隔最差一轮 P95 为 17.55 / 17.50 ms。1080p 压力对照也通过。未验证 MMAP、上传、窗口呈现和辅助进程合计预算。N4 先复用原始流和同一 C++ 客户端。

**原型与性能预算。** N0b 的协议验证已完成，必需接口可用。N4 原生 **AppKit / Metal 路线**以 **4 个工程日**为预算上限（原型先跑通可玩闭环，发行加固留到 R1）：① 接同一 C++ 客户端和 `CAMetalLayer` 呈现（取真实 `MTLDrawable.presentedTime`）；② 输入、四方向旋转、Retina 坐标、中文预编辑（`NSTextInputClient`）与 `101 px` 边缘 RGB 差异排查；③ 去 Homebrew 路径依赖（核实 `c-ares` / `OpenSSL` 静态或私有部署及 `minos`）、多开与重连；④ 真实 ARM64 游戏验证与第二台 Mac 复核。

| 验收维度 | 原生 AppKit / Metal 过线条件 |
|---|---|
| 依赖与体积 | 独立构建脚本在干净环境连续成功 2 次。运行时无需 Classic、Qt 或 Homebrew 私有路径。新增窗口与私有依赖压缩后建议 ≤ 120 MiB，解压后 ≤ 350 MiB |
| 分发（R1 加固） | 现行 ad-hoc 路线下 ARM64 签名、依赖解析、另一台 Mac 首次打开通过。另列 Developer ID 路线的例外清单和公证阻塞原因，未选择该路线时无需为实验购买证书 |
| 交互 | 1× 与 2× 坐标网格各 20 点，误差 ≤ 1 个客体像素。连续 20 次中文组合、取消、提交无丢字或双写。20 次关窗重接无双输入、无残留窗口 |
| 维护 | 单次 Preview 更新预计适配 ≤ 1 个工程日，且无需修改 Next 引擎本身 |

若原生客户端仍未过线，则维持无头预览，保留 Linux / Windows 既有窗口。

**统一性能预算，均为建议值。** 使用同一 Apple Silicon 机器、720p 持续变化的 60 fps 测试源，预热 30 秒后采样 120 秒，独立运行 3 轮。要求确认源帧率足够，窗口平均呈现 ≥ 57 fps，渲染间隔 P95 ≤ 25 ms。按一个逻辑核 100% 计，窗口及私有辅助进程合计平均 CPU ≤ 50%，合计 `phys_footprint` 峰值 ≤ 256 MiB。记录宿主版本、显示器、温度与内存压力。另列 QEMU 和系统合成器增量，不能把成本转移后当作优化。1080p 先做压力对照。源帧率不足列未判定，静态内容不作为掉帧依据。实测超出预算先区分协议复制与前端绘制，再决定共享内存或换框架。

### 4.3　把 TapTap 的体验落实到游戏入口

首版只增加轻量的游戏快捷方式。记录包名、可选 Activity、首选实例与显示偏好。启动前由 Manager 重新解析实例、引擎能力与应用安装状态。快捷方式中不存文件系统绝对路径、进程号、认证信息或可执行参数。实例不存在时提示重新选择，杜绝无提示新建或换盘。

游戏独立配置排在 N5 之后。优先做分辨率、方向、帧率目标、输入方案和兼容提示，区分可即时应用与下次冷启生效的设置。游戏偏好只能覆盖允许的字段，不能改引擎类型和存储格式。用户切出游戏时保留实例。若以后增加退出游戏后自动关机，只对专属新建实例、显式开启且没有其他调用者时生效。

## 5　实例、版本和用户数据的隔离

### 5.1　实例策略（macOS 无存量 Classic 用户）

- **macOS 仅新建 Next。** 当前 Mac 没有存量用户，**不再要求兼容或迁移旧 Classic / API 35 实例**（旧本机 `ModAVD-Local` / `ModAVD-MVP` 仅作历史存档，不纳入兼容保证）。Windows Classic / API 34 仍按原线保留。
- **新建 Next。** 单独生成实例 ID，使用所属工作区端口计划。把 `engine=next`、磁盘格式及实际镜像标识写入实例元数据。以全新数据盘开机，验证 `userdata.img`、`userdata.img.qcow2`、`encryptionkey.img.qcow2` 的实机布局与 backing 关系。当前 [Next 规格](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/engine/engine.go#L427-L449) 只能作为检验起点。
- **失败后的去向。** 新建失败只影响新实例。Next 启动失败引导修复该 Next 组合。需要回退程序版本时先检查其对当前实例格式的读取与写入兼容性。
- **后续优化。** 先做配额、独占使用检查、正常关机、重开校验和备份恢复演练。#378 若重启，需重新验证 API 37 的文件系统格式、SELinux 标签、加密、身份隔离、缓存失效和真实启动收益，仅对新实例开放。

#### 创建事务与磁盘格式

[`instances.<i>.engine`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/root/root.go#L81-L85) 是实例选择的持久化来源。当前 [AVD 创建代码](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/avd/avd.go#L1243-L1272) 将引擎键写入 `mas-avd.json`，AVD 的 `config.ini` 提供目标、镜像、ABI 等实物证据。不要为对账再向 `config.ini` 添加第二份可写引擎键。已有显式引擎值、镜像标签、目标、ABI、磁盘格式或其他引擎声明相互矛盾时，禁止启动、接管和修改。列出冲突项，保留只读诊断和显式修复入口。旧根缺引擎键仍按 Classic 解释，若实物指向 Next 也拒绝自动转换。

建议新实例在元数据中持久化 `disk_layout_version`。它描述给定引擎下的文件名、格式、覆盖链、加密与 backing 约束，与程序版本独立。首个经实机确认的 Next 布局记为 1。旧 Classic 缺字段沿用既有识别规则，不在读取时回写。未知格式或降级不兼容时保持只读，新格式升级另作停机迁移。

| 提交点 | 应做的事 | 失败或重启 |
|---|---|---|
| 预留前 | 按工作区锁定空闲实例编号，核对端口计划、空间、许可、镜像与格式。记录操作 ID 和预期资源 | 无副作用失败，不修改来源实例、默认配置或既有记录 |
| 准备中 | 在本次私有暂存区准备配置、密钥覆盖层和可写盘。登记每项所有权。先同步文件与目录，再发布创建中记录。多文件写入保留可重放日志 | 未对外发布且无活动进程时只撤回本操作的临时资源和端口预留。共享 `encryptionkey.img`、镜像、已存在的盘和他人的 JSON 项始终保留 |
| 已发布为创建中 | 沿用 [`creationState=creating` 与创建锁](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/emu/createinit.go#L21-L35)，对外可查状态，普通启动被阻止。内部初始化走第 3.3 节的租约和正常关机 | 已启动、文件已公开或提交状态不明时先对账。确认失败则保留 `creationState=failed` 和脱敏原因，支持 `create --resume`，不能把写到一半的实例当作全新空位 |
| 完成 | 校验最终 AVD、JSON、磁盘链、正常关机和端口释放，再以原操作 ID 和记录版本条件提交，清除创建中标记 | 成功写入但响应丢失时重读并返回既有实例。重试不重复创建、不重置密钥、不重复占端口。只有用户明确删除时才移除已发布的失败实例 |

**失败也占用槽位。** 每工作区共 9 个可用实例编号，0–4、6–9。`creationState=failed` 占用实例编号和关联端口规划，不表示仍有监听进程。列表与创建错误同时显示失败实例、原因、占用数和剩余数。文案建议“实例 3 创建失败，已占用 1 个槽位。恢复可继续使用该实例，确认删除后可释放槽位。”恢复成功仍使用原编号，不额外释放槽位。实际删除前确认用户授权、无存活进程、锁和引用，完成后再刷新可用数。

### 5.2　程序代际和工作区

建议首版把 Next、Classic 兼容核心、普通工具及窗口的**引用和兼容关系**放在一份不可变的运行时清单中。复用 [generation.Ref](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/posix/generation/schema.go#L134-L150) 的 `ManagerID + CoreID` 两段结构。若 `CoreID` 现有定义是单目录摘要，就保留旧定义，新增明确版本的组合清单并由校验器绑定。不能用同一标识指向变化的内容。官方 SDK 依赖可以由用户本地安装并校验，清单引用不代表可再分发。

1. 解析已选组合并取得租约。校验制品摘要、目录边界、架构、签名及协议兼容，生成只读快照。使用 `OpenWorkspaceDir → WithProgram` 绑定已经验证的目录。先获得保护引用再使用路径。尚未启动时，代际变化则撤回本次占位并重选。已可能启动则按 3.3 对账，不能在异常清理中无条件释放。
2. 启动前校验 SDK 归属和空间。工作区可包含正常空格与中文路径。按 [#376 评审](https://github.com/ModAVD/ModAVDManager/pull/376#pullrequestreview-6443788681) 检查 `WindowProgramLayout`、Play 导入、KernelSU 以及 `EmulatorLauncherPresent` 的旧路径依赖。受限能力提前返回明确原因。处理 Finder 的 `.DS_Store` 时只忽略已限定位置的普通无害元数据，其他增改、链接、越界仍拒绝，避免重复下载。
3. 一次开机固定程序和磁盘组合。租约要覆盖实际存活的启动器、QEMU 与独立窗口。GUI 退出或 Manager 崩溃后可通过已验证的运行记录重建占用。旧版本有活跃实例、待试启或回退引用时不回收。不能判断归属时暂停回收。
4. 保持[旧更新包协议](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/update/MACOS.md)只写便携根，原生工作区由新安装器管理。用根类型在写入前分流，禁止两套更新器同时管理同一根。已有目录导入采用新工作区、只读勘察、停机、独立拷贝、校验再切换。导入中断可以继续，来源不删除。

## 6　#375 后续与发布门槛

| 需要补的行为 | 设计和必测故障 |
|---|---|
| 取消刚登记的回退 | [评审记录](https://github.com/ModAVD/ModAVDManager/pull/375#issuecomment-7657718060)、[rollback](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/posix/generation/recovery.go#L44-L59)、[advance](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/posix/generation/launcher.go#L417-L463)。B 已确认坏，恢复登记回退 A 后取消，下一次选择健康 C 可能仍忙。将本轮新登记的回退身份传回循环，复用 `sameAttempt` 校验操作、候选、类型、次数和尝试 ID。仅撤销本轮安全可撤的登记或预留，保留 B 的故障证据、旧预算和别人的记录。分别在登记后、预留后、回调前取消，C 可立即进入。遇到 `ErrUnconfirmed` 或 `ErrStale` 不盲清。 |
| 首装持久性 | [store.initialize](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/posix/generation/store.go#L92-L163) 已用 `Lstat` 向上寻找存在的祖先，随后仍调用 `MkdirAll`，只显式同步 `control` 与安装根。保留[本地 APFS 限制](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/macos/generation_darwin.go)。改动要覆盖新建祖先目录项、并发创建和不确定提交，见下文与 D1 的 R2。 |
| 真正的程序试启 | `ResolveDefault` 保持只读。由明确的 `Activate / Recover` 执行校验、子进程握手、复验与提交。沿用短状态锁和试启锁。现有 15 秒预算只适合独立程序握手，Android 冷启与游戏验证安排在隔离工作区的单独发布检查中。 |
| 错误归因 | 只对已确认的签名、内容、执行、动态装载、握手前崩溃和内部协议故障记录程序失败。按 `generation ID + commit ID` 核对当前选择。用户取消、暂时超时、授权失败、外部 SDK 缺失、工作区版本不匹配、游戏崩溃均单独诊断。 |
| 发布与用户信任 | 优先按 [#30](https://github.com/ModAVD/ModAVD/issues/30) 验证 ad-hoc 路线，另测真实下载隔离、另一台 Mac 首开、[Keychain 与跨程序读取 #169](https://github.com/ModAVD/ModAVD/issues/169)。保留签名与完整性检查，按项目口径披露公证状态。禁止在日志中放账号、CDK、token、私钥或原始用户路径。 |

**R0 的目录落盘顺序。** 先用 `os.Lstat` 定位最深的已存在祖先，从可信根逐分量验证，避免中间链接、错误所有者或跨卷跳转。用目录 FD 相对操作及不跟随符号链接的方式逐级创建、重开和复核设备、inode、预期属主及私有权限。祖先按各自信任规则校验，不能要求系统目录也归当前用户。遇到 `EEXIST` 重新验证，不能把并发方创建的路径当成本次可回滚对象。记录本次新建和需要同步的父目录。保留已初始化根的锁文件修复条件。先保证文件内容已同步，再从 `control`、安装根逐层向上同步到原有祖先，使每个新增目录项所在的父目录都被覆盖。

[`syncDirectory`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/posix/generation/store.go#L46) 已委托 [Darwin `posix.SyncFile`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/posix/sync_darwin.go)，当前通过 `F_FULLFSYNC` 并重试 `EINTR`。这能确认所用调用及其错误路径。目标系统是否支持对相应目录 FD 执行该调用、是否返回错误、断电后元数据如何恢复，都要另验。不得吞错或静默退化成成功。同步未确认时复读并阻止提交成功。R0 的基本承诺限于进程崩溃恢复。只有受控 APFS 掉电试验完成且记录卷、系统和证据后才能声明相应场景。
**本地验证与可发行制品分开。** 允许用上游 Preview 验证开发机运行链路。若采取用户自备 SDK，项目只分发自身有权分发的程序和清单，逐项验证依赖并由用户接受相应许可。若自编发布 Next，则需要独立的构建记录、依赖及许可清单、签名、收据与发布验证。现行 [package.py](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/ports/macos/package.py#L389-L405)、[release.py](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/ports/macos/release.py#L46-L62) 和 [Manager 更新器](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/update/pkg.go#L618-L660) 都有 Classic 布局假设。按制品类型新增校验分支与负例，保留旧包验证强度。

**N2 与 R1 的验收分工。** N2 先补 `android-sdk-preview-license`、逐包同意摘要和 37.0 镜像的三方版本核对。R1 按[验收表](ModAVD-macOS-Next-Checks.md) A3–A5 复核进程权限、隔离属性和外发。官方 Preview 的 `-no-metrics` 与崩溃开关不覆盖更新检查和特性下载。未证明符合项目隐私约定前只做已知情的隔离实验，不能把这套官方二进制设为无提示默认。

## 7　Classic 升级（已移出 macOS 范围）

> **2026-12-22 范围变更**：macOS 当前无存量用户，**已取消 macOS 上的 C0–C2 Classic 兼容线与自编 Classic 构建**。普通 SDK `37.3.10`（16970787）仅保留 `qemu-img` 作为 Next 的工具依赖；Windows Classic（API 34）独立维护。#774 仅针对 macOS Classic，已归档，无活跃目标平台。以下历史规划仅留作参考，不再执行。

| 阶段 | 做什么 | 验收后才推进 |
|---|---|---|
| C0 · 官方 SDK 工具和对照包 | 保留 37.2.13 / 16740729，增加精确的 37.3.10 / 16970787 普通 SDK 组合，先支持 N0 的工具依赖。联动 [`OfficialEmulatorVersionSupported`](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/root/root.go#L1063-L1075)、预检提示、`ports/macos/package.py` 的 `official-validation`、验包、说明文字与测试夹具。 | 新旧合法元组均通过。交叉配对、错误架构、签名损坏和伪造版本被拒。相同 API 35 镜像对照冷启、恢复、图形、音频、休眠、正常关机和数据保留。官方验证包继续禁止当作自编更新包。 |
| C1 · 恢复旧版可比较构建 | [Classic 0.53.0](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/patches/BASE.md#L1-L12) 基于 37.2.10。用[公开基线](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/manifests/manifest-aosp-base.xml)、[补丁顺序](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/patches/series.json)和 [#774 固定树](https://github.com/ModAVD/ModAVD/blob/4eb6388d29a11c549ba9f2610c470ffd6f1c4d8c/incoming/macos-game-window/tests/compile-classic.sh#L16-L26) 复现。窗口系列 0.56.0 和整包 0.56.0 各有独立含义。 | 完整链接 ARM64 launcher、带窗与无头 QEMU、qemu-img、Qt 和动态依赖。两份 QEMU 签名与 HVF 权限均通过。隔离环境能由 Manager 拉起 API 35，旧实例副本正常重开。局部对象编译不足以通过本阶段。 |
| C2 · 自编升级候选 | 以 [AOSP 构建 16970787 的 QEMU 快照](https://android.googlesource.com/platform/external/qemu/+/538bcdea5479b3857cd8885cbb9306bfec9c7247) 和 [mac.source.properties](https://android.googlesource.com/platform/external/qemu/+/538bcdea5479b3857cd8885cbb9306bfec9c7247/mac.source.properties) 为锚。先编通纯上游，再核对并移植项目补丁，最后单独叠加 #774。 | 锁定完整依赖和树摘要，复跑 C1 及新旧窗口交叉验证。按项目约定分配独立构建号。没有完整依赖证据时只标记“基于已固定源码的候选”，旧自编版保留默认。 |

**选源限制。** 调研时 `emu-main-dev` 已写 37.4.4。公开历史可见的相邻 [AEMU](https://android.googlesource.com/platform/hardware/google/aemu/+/36815ef31763c79dfc42b461e6ce35264ead08c4) 和 [gfxstream](https://android.googlesource.com/platform/hardware/google/gfxstream/+/501867e6a3b1a3be7b935cc977d291150846edab) 为 16863232 快照，供定位使用。单个 QEMU 提交无法证明整套依赖与 Google 二进制一致。固定工具链、Qt、gfxstream、AEMU、Crashpad、预编译库与各仓提交，留存 `repo manifest -r`、补丁决策、构建参数和最终收据。参见 [AOSP Mac 构建说明](https://android.googlesource.com/platform/external/qemu/+/538bcdea5479b3857cd8885cbb9306bfec9c7247/android/docs/DARWIN-DEV.md)。

**补丁处理。** [0.53.0 平台说明](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/patches/BASE.md#L66-L80) 对应 194 个 QEMU、117 个 gfxstream、1 个 Crashpad 补丁。先建依赖与上游替代清单，再在每组内按原始序号回放，不能只筛 `all`。优先关注 0035 空闲页标记、0060 输入法、精简工具栏、关机、旋转、图形压缩格式和 Vulkan 内存。标记存在、功能已启用、HVF 真正释放内存要分别验证。#774 只控制 Classic 窗口，其 30 秒计时从首次请求显示起算。#572 客体等待的 5 秒从前台确认起算。两者独立。

## 8　什么情况下改默认

以下是建议验收线。N0b 只有探针数据，尚无 Mac 实际窗口与游戏对照。以相同 Mac、内存、分辨率、电源和同一游戏版本做比较，保留失败样本。不同 Android 版本间的差异只能说明用户体验差异。判断引擎改动收益时固定镜像与运行配置。

- **恢复与系统门槛。** 按验收表 D1–D3 在每个高风险写入点模拟退出，覆盖 GC 中间态、窗口控制端离开和槽位耗尽。至少完成 3 轮运行中合盖或系统睡眠、唤醒、重新验证身份及恢复输入的实机测试。验证工作区并发、APFS 空间不足、4 KiB / 16 KiB 客体页与旧应用兼容性。缺少某种页大小的目标镜像时收窄声明范围，记录未测组合。
- **只开放实验。** N0a 与 N1–N3 通过，手动选择 Next 可创建、冷启、接管和停止。两份工作区同编号实例零误认。缺窗时只开放无头能力。
- **开放游戏预览。** N4–N5 通过。至少一款真实 ARM64 游戏覆盖资源加载、登录跳转、战斗或场景切换、音画、退出与重进。再选一个不同图形路径的游戏交叉验证。游戏登录由用户控制。MAA 或同类只读截图链路单列结果。
- **切换新建默认。** 至少两种 Apple Silicon 配置，覆盖目标最低系统和常用系统。建议每台候选组合做 20 次冷启、20 次热接入、10 次停机重开、一次 60 分钟游戏、两实例并发与三轮升级回退。要求零数据损坏、零串实例、零错误认领和可重复恢复。逐项记录成功率、失败原因、中位数与 P95。出现可复现黑屏、丢输入、死锁或存档损坏则暂停切换。样本少时以原始记录为准。
- **性能判断。** 从请求到 ADB、开机完成、应用前台、客体绘制、主机首帧分别计时。记录帧间隔、引擎与窗口各自 CPU 和内存、系统压力、关机后回收。若关键游戏的首帧或帧间隔 P95 比稳定对照劣化超过建议值 10%，先复测和定位，继续显式预览。
- **撤销默认。** 先关闭新建默认策略，保留显式入口及已装兼容程序。程序回退只切换通过验证的兼容组合，用户盘与 SDK 收据不跟随回退。遇到新磁盘格式无法降级时停止并保留最后可读版本。

## 9　交接给 Mac 上的实现者

N0a 和 N0b 的脱敏结果见[验收表 F](ModAVD-macOS-Next-Checks.md#n0a-无头冷启)。N1–N3 本机记录见[验收表 G](ModAVD-macOS-Next-Checks.md#manager-headless)。N4 原生窗口原型见 [Core #804](https://github.com/ModAVD/ModAVD/pull/804)，N5 仍需联调。R0 可随时独立修 `#375`。发行级加固（`LOCAL_PEERTOKEN`、`SCM_RIGHTS` 心跳、短路径套接字、GC 中间态恢复、第二台 Mac 签名/公证）在真游戏跑通后进入 R1 补齐。目录变更按[独立迁移表](ModAVD-macOS-Next-Layout.md)分批完成（Core #796 已合入；Manager 批次继续等活跃 PR 收敛）。

提交组织沿用 [Core 贡献约定](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/CONTRIBUTING.md) 和 [Manager 项目要求](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/AGENTS.md)。底层贡献放 `incoming/<主题>/`，测试夹具放补丁外。正式补丁系列、版本清单和发布交由对应流程处理。用户可见变化附双语发行条目，成对文档同步。Mac 范围可跟踪 [#68](https://github.com/ModAVD/ModAVD/issues/68)。本文未涉及正式发布，N1–N3 的本机结果不代表发行验收。
