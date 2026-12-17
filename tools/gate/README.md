# gate：把 arm64 执行桥的载荷放进 SDK

**简体中文** | [English](README.en.md)

<!-- README.md 和 README.en.md 逐节对应：改了其中一份，请在同一个 PR 里把另一份也改了。 -->

执行桥是什么、为什么要它、怎么装进实例，见 [bridge/README.md](../../bridge/README.md)。这里只管发版时的一步：
把桥的三个载荷文件放进 SDK 树，让它们随 `sdk\emulator` 一起进包。

| 文件 | 来源 | 装到实例的 | SELinux 标签 |
| --- | --- | --- | --- |
| `libmodavd_bridge.so` | `bridge\nbshim\`，`bridge\scripts\build-nbshim.ps1` 编 | `/system/lib64/` | `u:object_r:system_lib_file:s0` |
| `libmodavd_gate.so` | `bridge\companion\`，`bridge\scripts\build-companion.ps1` 编 | `/system/lib64/` | `u:object_r:system_lib_file:s0` |
| `modavd_bridge.rc` | `bridge\nbshim\modavd_bridge.rc` 原文件 | `/system/etc/init/` | `u:object_r:system_file:s0` |

另外往 `/vendor/build.prop` 追加一行 `ro.dalvik.vm.native.bridge=libmodavd_bridge.so`。三个文件都是 `chmod 644`。

同一个目录里还有启动预读的客体程序 `modavd-prefetch`（`prefetch\`，`prefetch\scripts\build-prefetch.ps1` 编，见
[prefetch/README.md](../../prefetch/README.md)）。它不装进 system：管理器开机后按哈希推到实例的 `/data/local/tmp/`。
和桥的三个文件一起放、一起固定哈希。

## 包里在哪里

```
<ModAVD 根>\sdk\emulator\resources\modavd\libmodavd_bridge.so
<ModAVD 根>\sdk\emulator\resources\modavd\libmodavd_gate.so
<ModAVD 根>\sdk\emulator\resources\modavd\modavd_bridge.rc
<ModAVD 根>\sdk\emulator\resources\modavd\modavd-prefetch       启动预读的客体程序（管理器推进实例）
<ModAVD 根>\tools\modavd-bridge.ps1                            装 / 卸 / 核对（源码在 package\）
```

放在 `sdk\emulator` 下面：内测阶段「只换 `sdk\emulator` 文件夹」的升级方式会自动带上它们，更新器也已经整个托管
`sdk/emulator/**`，增量更新不用加规则；载荷和模拟器锁在同一个构建号上，不会出现「新模拟器 + 旧伴生库」。

> 没放进 `components\`（宿主输入法的位置）：那里的规则只认 `*.apk`，要改更新器、`release_tools.py` 的 `component_apks()`、
> `release.ps1` 的参数和单测，而且两个文件分开更新会错配。

## 怎么进包

1. **编载荷，固定哈希。** 载荷不进 git（源码在仓库里，产物不进）。要 Android NDK r27c：

   ```powershell
   $env:ANDROID_NDK_ROOT = '<NDK r27c 的目录>'
   pwsh -File bridge\scripts\build-nbshim.ps1 [-OutDir <目录>]
   pwsh -File bridge\scripts\build-companion.ps1 [-OutDir <目录>]
   pwsh -File prefetch\scripts\build-prefetch.ps1 [-OutDir <目录>]
   ```

   `stage-payload.ps1` 按这个顺序找载荷：`-Payload <已冻结的目录>`；`-Bridge` / `-Gate`；本机配置的 `GatePayload`，
   再是 `BridgeSo` / `GateSo`（`tools\local.example.psd1`）；最后是上面两个脚本不带 `-OutDir` 时的输出位置。
   `.rc` 默认取本仓库的 `bridge\nbshim\modavd_bridge.rc`。`modavd-prefetch` 在 `-Payload` 目录里就用它，否则依次是
   `-Prefetch`、本机配置的 `PrefetchBin`、`build-prefetch.ps1` 不带 `-OutDir` 时的输出位置。
   同一份源码放在不同目录编，产物只有 `.note.gnu.build-id` 不同，所以哈希跟着编译目录走：换了目录或重编过，
   就跑一次 `-UpdateSums` 重新固定，这次换二进制会出现在 git diff 里。
2. **放进 SDK 树。** `tools\build\build-sdk.ps1` 编完会自动做；也可以对一棵已有的 SDK 树单独跑。

```powershell
# 只核对载荷（不需要 SDK 树）
pwsh -NoProfile -File tools\gate\stage-payload.ps1 -CheckOnly

# 重编过载荷：重新固定哈希
pwsh -NoProfile -File tools\gate\stage-payload.ps1 -UpdateSums

# 放进 SDK 树（build-sdk.ps1 自动调用；-Payload 可以指一个已冻结的目录）
pwsh -NoProfile -File tools\gate\stage-payload.ps1 -Sdk <SDK 根目录>
```

- 哈希固定在 `payload.SHA256SUMS.txt`，格式和 `tools\pubrel\config\components.SHA256SUMS.txt` 一样
  （`<小写 sha256><两个空格><resources/modavd/文件名>`，可以直接 `sha256sum -c`）。**哈希对不上就不放、不打包。**
- `build-sdk.ps1` 在 `ShouldProcess` **之前**就跑一次 `-CheckOnly`（只读），`-WhatIf` 也会验：
  免得编一个多小时之后才发现载荷没编或没重新固定。
- 发版 `assemble` 对 `tools\pubrel\config\sdk-inventory.csv` 是**全等判定**：少一个文件就 `SDK inventory changed`
  直接停，所以漏放载荷不会静默发出去，但 CSV 里那四行也必须在。

## 新引擎双库的哈希清单

`next-payload.SHA256SUMS.txt` 只记录新引擎的 `libmodavd_bridge.so` 和 `libmodavd_gate_next.so`。每行是小写 SHA-256、两个空格和库文件名，不用经典引擎的 `payload.SHA256SUMS.txt` 来核对它们。

维护发版双库的人更换任一个产物时，要在对应的 ModAVD 提交更新这份清单，同时在配套 ModAVDManager 提交更新 `internal/emu/kernelsu_next_bridge.go` 里的 `nextBridgeProfile`（文件大小和 SHA-256）。两个提交必须引用同一对实际产物；只更新其中一处，或只提供一个库，组包都会拒绝。参数见[发版工具：带新引擎时](../pubrel/README.md)。

## 诊断

日志 tag：shim 是 `ModAvdNB`，伴生库是 `ModAvdGate`。冷启动后从零抓最准：

```powershell
adb -P <私有 adb 端口> -s emulator-<端口> logcat -b all -d -s ModAvdNB:V ModAvdGate:V
```

shim 的关键行：

- `shim-ctor OK version=<6|8> wrapped=...`：转发已就绪（`modavd-bridge.ps1 verify` 就看这一行）。
- `shim-ctor real itf=... version=<n> copy_bytes=<144|160|168>`：找到真结构体，版本 n。
- `shim-ctor companion libmodavd_gate.so loaded handle=...`：伴生库也起来了。
- `shim-ctor companion dlopen(...) failed -> ... (bridge still up, gate absent)`：伴生库不在。桥的入口在、执行桥不工作，
  游戏照旧崩，但 arm64 还是好的。
- `shim-ctor FAILED` / `shim-ctor INERT`：真翻译层没打开。这时 `version` 保持 0，`libnativebridge` 在 ART 调 `initialize`
  之前干净地放弃：设备正常开机、x86_64 全好，只是没有 arm64。
- `cb=initialize pkg=<包名> nosigsegv: NDK_TRANSLATION_FLAGS="…" (was "…" from …)`：这个应用进程按名单去掉了转译层的
  `accurate-sigsegv`（见下面的属性）；不管 `modavd.nb.log` 开没开都打。

可选属性（都不设也能跑，都不持久）：

| 属性 | 默认 | 作用 |
| --- | --- | --- |
| `modavd.nb.log` | 开 | 设 `0` / `false` / `off` 关掉 shim 的逐调用日志；构造函数的日志永远打 |
| `modavd.nb.real` | `libndk_translation.so` | 真翻译层的库名或路径 |
| `modavd.nb.companion` | `libmodavd_gate.so` | 设 `0` / `off` 不加载伴生库（只留转发） |
| `modavd.ndk.nosigsegv.<包名>` | 不设 | 设 `1`：这个包的进程启动时去掉转译层的 `accurate-sigsegv`。管理器每次开机按实例 `modavd.toml` 的 `ndk_fast_sigsegv` 设，见 [bridge/README.md](../../bridge/README.md) |
| `modavd.gate.target` | 不设 | 设了就整体替换名单，压过下一行和编进伴生库的名单；`none` 等于关掉。排障用 |
| `modavd.gate.managed` / `modavd.gate.on.<包名>` | 不设 | `managed` 为 `1` 时，名单就是 `on.<包名>` 为 `1` 的那些包。管理器每次开机按实例 `modavd.toml` 的 `bridge_games` 设；都不设就用编进伴生库的名单，见 [bridge/README.md](../../bridge/README.md) |
| `modavd.gate.slotstrict` | `0` | 槽校验改成强制。只作诊断，别当修法 |
| `modavd.gate.logsig` / `probe` / `revprobe` | `0` | 信号路径逐点日志 / 只观察不桥接 |
