# Mac 首轮核对表与 Next 补丁清单

2026-12-22 · R3 定稿（含实施补充） · [迁移路线](ModAVD-macOS-Next-Roadmap.md) · [目录与 CI 迁移表](ModAVD-macOS-Next-Layout.md) · 勾选项均待执行

**首日目标**　N0a 先验证 Apple Silicon 上由 Preview 启动 Android 17，确认实际使用 Next 和 HVF，以私有 ADB 打开系统设置，关机重开仍有数据。N0b 用独立探针验证带认证的画面与输入、吞吐和资源开销。无头通过就可以接 Manager，图形验证与之并行。此轮无需自编 Classic、购买证书或接入更新器。

## A　输入清单

下列为 2026-12-22 读取的 [Google SDK 目录](https://dl.google.com/android/repository/repository2-3.xml)、[Play 镜像目录](https://dl.google.com/android/repository/sys-img/google_apis_playstore/sys-img2-3.xml) 和 [Google APIs 镜像目录](https://dl.google.com/android/repository/sys-img/google_apis/sys-img2-3.xml)。下载时重新核对清单。Google 的普通 Emulator 和 Preview 分属不同包名和版本线。

| 位置 | 用途 | Google 包和归档 | 大小 / 字节 |
|---|---|---|---:|
| SDK | 工具依赖与 Classic 新对照 | `emulator` 37.3.10，`emulator-darwin_aarch64-16970787.zip` | 420629851 |
| N11 | 首个对照，和 [Linux 当前配置](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/root/engine_components.go#L36-L52) 同版本 | `emulators;17204250` 37.1.11，`emulator_darwin_aarch64-17204250.zip` | 243356000 |
| N12 | 新一版 Canary 候选 | `emulators;17269585` 37.1.12，`emulator_darwin_aarch64-17269585.zip` | 243354197 |
| P37 | 首选镜像 | `system-images;android-37.0;google_apis_playstore;arm64-v8a`，`sys-img/google_apis_playstore/arm64-v8a-37.0_r08.zip` | 2166618231 |
| G37 | 对照镜像，定位 Play 或 API 行为差异 | `system-images;android-37.0;google_apis;arm64-v8a`，`sys-img/google_apis/arm64-v8a-37.0_r08.zip` | 2104098168 |
| G35 | 现有 Mac Classic 对照 | `system-images;android-35;google_apis;arm64-v8a`，rev 9。平台工具沿用 [Darwin 固定表](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/root/components.go#L180-L216) 的 37.0.1 | 1778933980 |

### A1　已经从上游包核实的事实

- 两份 Preview 都声明 `Pkg.Path=emulators;<对应构建号>`，依赖普通 `emulator#36.6.11`。两种 37.0 镜像声明依赖普通 `emulator#37.2.11`。用 37.3.10 满足两者的版本下限，Preview 的 37.1.x 单独对比。不能用 37.1.12 和普通 SDK 的 37.2.11 直接比较来拒绝组合。
- 两份 Preview 的 `emulator`、`bin/qemu-system-aarch64`、`lib/qemu/libgoldfish.dylib`、`lib/qemu/libgfxstream_backend.dylib` 的 Mach-O 头均为 ARM64。N12 的 QEMU 权限声明包含 `com.apple.security.hypervisor=true`。两包另有 `emulator-check`。目录内未见 Fishtank、Classic 的双 QEMU 布局或 `qemu-img`，普通 37.3.10 包内有 `qemu-img`。文件和声明只能证明存在，签名、动态链接、图形及实际 HVF 仍须在 Mac 验证。
- P37、G37 均含 `kernel-ranchu`、`ramdisk.img`、`system.img`、`vendor.img`、`encryptionkey.img`。`build.prop` 显示 SDK 37、Android 17 和 arm64-v8a。P37 的 build ID 为 `CE2A.260420.051.A2`，G37 为 `CE2A.260420.051.A3`。
- **两种镜像的目录版本是 8，压缩包内的 `Pkg.Revision` 是 7。** [现行 MetadataMatches](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/root/components.go#L276-L292) 要求唯一 revision 和 `Version` 相等。为这两个包分开记录目录版本、包内版本、API 37.0、ExtensionLevel 22、标签、ABI、依赖、归档大小、可信摘要与来源。安装前先对完整归档做校验，并复核 SDK 工具安装后的实际元数据。仅为已复核的精确组合建测试，未知组合和重复属性仍拒绝。禁止改写 Google 文件或全局关闭严格检查。
- 此处使用 HTTP 范围读取了 ZIP 文件表、选定文件和二进制头。没有对全部归档做完整下载、SHA-256 校验、Apple 签名验证或执行。接入正式下载器前需独立冻结完整摘要、许可摘要和所需文件清单。Preview 的许可标识为 `android-sdk-preview-license`，镜像为 `android-sdk-arm-dbt-license`。按原有流程由用户接受相应条款。

### A2　为什么必须核对实际子进程

[Goldfish 17204250 启动器](https://android.googlesource.com/platform/hardware/generic/goldfish/+/3614968952096ce601e4e421bf5ced98c25a8535/emulator/launcher/ARCHITECTURE.md) 会根据 AVD 决定是否转交旧引擎。[trampoline.cc](https://android.googlesource.com/platform/hardware/generic/goldfish/+/3614968952096ce601e4e421bf5ced98c25a8535/emulator/launcher/trampoline.cc#44) 包含 AVD 解析失败、明确强制旧版、非手机类型和 API 下限等条件。[此版本常量](https://android.googlesource.com/platform/hardware/generic/goldfish/+/3614968952096ce601e4e421bf5ced98c25a8535/emulator/launcher/include/android/goldfish/constants.h#23) 是 24。Google 推荐的 Next 预览入门配置为 [Phone / API 37.0 以上](https://developer.android.com/studio/releases/emulator)。后者用于本次产品验证。不要用 SDK 版本、AVD 名字或 UI 标签反推实际进程。

### A3　许可与安装后元数据

目前 [许可说明](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/ports/macos/runtime/README.md) 对应的[目录](https://github.com/ModAVD/ModAVD/tree/109991900a92cc2da9a1585787e51050a3503062/ports/macos/runtime/licenses) 只有 `android-sdk-license.txt` 与 `android-sdk-arm-dbt-license.txt`。N2 要增加从对应 Google 仓库清单取得的 `android-sdk-preview-license.txt`。本次规划没有复制条款、下载完整归档或代替用户接受许可。

- [ ] 把每项收据绑定包路径、来源、构建、完整归档摘要、license ID、按现有规则规范化后的许可文本 SHA-256、用户明确同意时间与适用范围。相同 ID 的文本变化必须重新展示。拒绝或取消时不安装、不写同意记录。个人收据不进入更新 ZIP。既有 SDK 的使用和新组件安装分别处理，不凭“目录存在”推断许可。
- [ ] 对 P37 与 G37 分别保存原始 ZIP 文件表和安装后采样。解析 `package.xml` 的 `localPackage.path` 与结构化 revision，对照 `source.properties` 的 `Pkg.Revision`、标签、ABI 和 API。核对前固定 [SDK 工具版本](https://developer.android.com/tools/sdkmanager) 和输入来源，避免混用两种安装模式。
- [ ] 获取、校验、`components status`、`fetch` 和 `macossdk verify` 用同一份比对规则。状态页读取已核验的本地收据与元数据，不用轮询触发下载。连续两次状态查询和两次补全均不重下完整组件。

| 安装来源 | 对账策略 | 结果 |
|---|---|---|
| 当前 r08 原始归档 | 目录 revision 8 与压缩包内 revision 7 分列。必须精确匹配包路径、API 37.0、标签、ABI 与冻结摘要 | 该差异限于已验证的 P37 或 G37 组合，禁止全局接受相差 1 |
| 项目控制的原样解压 | 可无 `package.xml`，但应存在项目的完整校验收据、原始元数据和文件证据。若存在 XML，纳入核验 | 已确认的镜像可复用。缺本机收据提示复核来源，不自动重装已有 SDK |
| SDK Manager 管理的安装 | XML 应能唯一定位安装项。把 XML revision、安装后属性和原 ZIP 分开取样。把 `8 / 8 / 7`（目录 / XML / 安装后属性）列为待核实样例 | 只有真实安装后确认的精确组合才进入例外表。若工具改写属性，单独建立来源和版本限定的样例 |
| 不匹配或缺少证据 | 重复字段、包路径冲突、属性损坏、未确认的摘要或版本组合均拒绝自动发布 | 给出“需要核对”原因，保留原件。禁止改写 XML、属性文件或循环重下 |

### A4　进程签名与系统权限矩阵

依据 Apple 的 [Hardened Runtime](https://developer.apple.com/documentation/Security/hardened-runtime)、[库验证](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.security.cs.disable-library-validation)、[JIT](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.security.cs.allow-jit) 和[代码签名说明](https://developer.apple.com/library/archive/technotes/tn2206/)。默认不新增 `com.apple.security.cs.disable-library-validation` 或 `com.apple.security.cs.allow-jit`。先核实谁实际加载代码、谁申请系统权限。Google 原包只校验和记录其现有声明，表内最小权限建议用于项目自编产物。

| 进程 | 归属与默认权限 | 需要验证 |
|---|---|---|
| `ModAVD.app` / CLI | 管理、工作区、Keychain、启动和双向身份验证与短连接控制。无虚拟化、JIT、库验证例外或麦克风需求 | GUI、CLI 和升级前后 Keychain 可读性。Manager 不加载外部 Google 渲染库 |
| Preview / 自编 launcher | 参数、启动与交接。仅作为启动器时不申请虚拟化例外 | 签名、实际路径、动态依赖与派生进程都对应同一来源。直接用普通 SDK 或转交 Classic 必须可识别 |
| Next QEMU / Classic 两份 QEMU | 实际创建虚拟机者核对 `com.apple.security.hypervisor=true`。音频输出归引擎。硬件虚拟化本身不构成开放 JIT 的依据 | 逐 ARM64 切片核签名与权限。验证 Goldfish、gfxstream、ANGLE、MoltenVK 或所选 ICD 的真实加载路径、签名与架构 |
| `Fishtank.app` 或原生显示端 | 随窗口监听私有控制端点，拥有 Dock、菜单、窗口、输入法、前台剪贴板。通过已认证画面流工作，无虚拟化需求 | Qt 插件、依赖、主程序和嵌套代码的签名、激活、IME 和多实例都需验证。麦克风默认关闭。确需采集时由实际进程单独说明并请求 |
| qemu-img、ADB、探测器、其他 helper | 各自按最小用途验证。独立的 HVF 试验程序单独核对权限 | 开机、验包、升级后均能找到固定程序，不解析开发机私有库路径 |

**分发分两条路线。** 当前按 [#30](https://github.com/ModAVD/ModAVD/issues/30) 的 ad-hoc 路线验收并标注未公证。若选 Developer ID，再启用 Hardened Runtime，按内层到外层签名并完成[公证验证](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution)。优先把自有依赖以同一团队签名，官方 SDK 保留原签名并在独立进程使用。遇到库验证错误先定位载入者与签名链。只有可复现实证和逐进程评审后才评估例外，不能把权限扩散到所有进程。

**隔离属性。** 从实际浏览器下载件开始，记录 ZIP、解压目录、暂存、最终应用和嵌套程序的 `com.apple.quarantine` 存在性。保留系统与解压工具给出的隔离标记，复制和替换过程不主动剥离。传播缺失或异常时记录所用工具、来源和原因，先停止分发验收。禁止把移除隔离或关闭 [Gatekeeper](https://support.apple.com/guide/security/gatekeeper-and-runtime-protection-sec5599b66df/web) 作为正常安装步骤。在另一台未使用过此制品的 Mac 上核验首次启动和升级。

### A5　官方 Preview 的网络行为

以下结论限于 [N11 对应的 Goldfish 源码](https://android.googlesource.com/platform/hardware/generic/goldfish/+/3614968952096ce601e4e421bf5ced98c25a8535/emulator/launcher/main_lib.cc#192)。N11 与 N12 的官方 Mac 二进制均需单独实测。以下开关只注入对应的 Preview 子进程，不修改系统环境或用户 Android Studio 设置。

| 行为 | 建议默认值与证据 | 验收 |
|---|---|---|
| 用量统计 | 显式传 `-no-metrics`，拒绝同时拼入 `-metrics-collection`、`-metrics-to-file`、`-metrics-to-console` 和调试统计参数。源码在选择禁用写入器前可能已经读取或生成用户 ID | 检查实际生效参数、统计写入和外发。日志与报告不保存该 ID |
| 崩溃处理 | 为官方 Preview 实验显式设置 `ANDROID_EMU_ENABLE_CRASH_REPORTING=0`。[系统开关](https://android.googlesource.com/platform/hardware/generic/goldfish/+/3614968952096ce601e4e421bf5ced98c25a8535/emulator/libs/system/system.cc#789) 默认开启且支持 0。[启动器](https://android.googlesource.com/platform/hardware/generic/goldfish/+/3614968952096ce601e4e421bf5ced98c25a8535/emulator/launcher/main_lib.cc#494) 根据用量上传同意设置崩溃上传策略，`AEMU_UPLOAD_CONSENT` 由其计算。不能照搬 Windows 自编环境 | 分别确认 launcher、QEMU、crashpad_handler 是否启动、是否写本地转储和是否尝试上传。以隔离夹具或可控故障测试，不触碰真实游戏数据 |
| 更新检查与特性下载 | [启动器另有后台检查](https://android.googlesource.com/platform/hardware/generic/goldfish/+/3614968952096ce601e4e421bf5ced98c25a8535/emulator/launcher/main_lib.cc#719)，更新配置包含 user ID。尚未确认通用的关闭参数。不能用 `-no-metrics` 推断这些请求也被关闭 | 新配置首次冷启、重复启动、离线、恢复联网、正常退出分别观察。只记进程、目的服务类别、时间和成功与否。一次未观测到流量不能证明永远无请求 |
| Manager 与客体流量 | Manager 自身版本检查和启动统计、Android 系统和游戏联网分别归类 | 按原用户选择处理。验收样例不发送生产统计。不抓取或保留用户通信内容 |

建议给实验入口的隐私提示为“此模式使用 Google 官方预览引擎。启动时会请求关闭用量统计和崩溃报告。引擎仍可能访问 Google 的更新或功能配置服务。需要严格离线时，请使用已验证的离线方案。”若项目交付要求无后台外发，未确认的官方组合不得进入默认发布。另行评估自编 Goldfish 0001–0004 并重复验证。

**宿主隔离与开关透传。** 先在隔离安装中创建工作区专属的私有测试主目录 `H`。仅为本轮 SDK 工具、launcher、QEMU、两个 ADB 服务和相关客户端配置 [Android 用户目录变量](https://developer.android.com/tools/variables)。设 `HOME=H`，`ANDROID_USER_HOME=H/.android`，`ANDROID_EMULATOR_HOME=H/.android`，`ANDROID_AVD_HOME` 明确指向本根的 AVD 目录。若兼容工具读取 `ANDROID_SDK_HOME`，将它指向 `H` 而非其下的 `.android`。`ANDROID_HOME` 与 `ANDROID_SDK_ROOT` 仍指向已验证 SDK。不得全局修改用户环境、复制真实 `~/.android` 或混用另一工作区的账号与密钥。

- [ ] 记录隔离根与宿主原目录中 `userid`、`emu-update-last-check.ini`、`emu-last-feature-flags.protobuf` 和 ADB 密钥的存在性及变更情况。避免后台 Studio 等干扰。A、B 各冷启两次，验证写入仅在自己的隔离根内。若出现 ID，只在本机比对根间是否共用，不记录原值。用户主目录有意外变化或两个根共享标识时先排查实际解析路径。
- [ ] 同一工作区的服务共用一套新生成的测试 `adbkey` 和公钥。先串行完成初始化，目录 `0700`、私钥 `0600`，两端使用同一受控 HOME，不继承外部 `ADB_VENDOR_KEYS`。确需指定时两端都只指向该根的同一个私钥文件。上游 [ADB 客户端](https://android.googlesource.com/platform/packages/modules/adb/+/HEAD/client/auth.cpp#210) 还有默认用户键路径，不能只设附加密钥变量。核实真实读取路径、两端公钥指纹相同且跨根不同，只记录比较结论。不得把私钥复制给窗口或打入诊断包。
- [ ] 在实际 `emulator → trampoline → bin/qemu-system-aarch64` 链路逐段验证 `ANDROID_EMU_ENABLE_CRASH_REPORTING=0`。只读取白名单变量并记录存在性与是否等于 0，检查真实后继是否创建 Crashpad 子进程、写转储或请求上传。启动器收到变量、后继继承变量、功能实际关闭三项分别取证。无法验证或变量被过滤时记未通过，不公开承诺关闭。

## B　首日执行单

### B0　准备和验证环境

- [ ] 使用独立测试根和全新 AVD，每组用自己的可写数据盘。保留原用户根、默认 ADB、已有 SDK 和旧程序。记录 Mac 型号、内存、系统版本、显示器、刷新率、电源、可用磁盘、APFS 和 API 页大小。准备无私人账号的测试游戏和脱敏日志目录。先按 A5 建立隔离用户目录，再运行 SDK 工具或 Preview。记录所有者与实际使用的目录代号。
- [ ] 在两个干净检出分别记录 `git rev-parse HEAD` 和 `git status --short --branch`。核对 #572、#774 和 #378 是否变化，记录使用的精确提交。正式 Manager 1.1.0 与含 #572 的开发构建分开存放。
- [ ] 在 ModAVD 根目录做基础探测。macOS 测试从 `tests/macos/` 运行，打包工具仍在 `ports/macos/`。另在 Manager 根重跑 `go version` 并核对 `go env GOTOOLCHAIN` 和 [go.mod](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/go.mod) 的 `toolchain go1.26.5`。Node 基准为 CI 使用的 24。检查工具可用性和目录授权，不把环境输出直接上传。

```sh
uname -m
sw_vers
xcodebuild -version
xcrun --sdk macosx --show-sdk-version
python3 --version
swift --version
go version
node --version
df -h .
python3 -B -I tests/macos/hvf.py
```

期望 Apple Silicon 原生终端、适配的 Xcode 和 Python 3.11+。HVF 用例输出 `hvf.exit=hvc`、`hvf.x0=42`。[脚本说明](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/ports/macos/README.md#L71-L81) 的 `--core` 按 Classic 两份 QEMU 校验，只对 Classic 使用。若不通过，先查宿主虚拟化、权限与工具链。托管虚拟机的结果不能替代实体 Mac。

- [ ] 通过官方 SDK 管理工具按版本安装需要的包。将 `SDK_EMULATOR` 指向普通包的 `emulator/`，`NEXT` 指向指定 Preview 解压后实际含启动器和 `bin/` 的目录，`ADB` 指向隔离目录的 adb。避免两个同名归档根互相覆盖。在本机确认以下路径与签名。

```sh
df -h "$NEXT" "$SDK_EMULATOR"
(
  if attrs=$(xattr -r "$NEXT")
  then
    case "$attrs" in
      *com.apple.quarantine*) printf '%s\n' 'quarantine present' ;;
      *) printf '%s\n' 'quarantine absent' ;;
    esac
  else
    rc=$?
    printf '%s\n' 'xattr failed' >&2
    exit "$rc"
  fi
)
file "$NEXT/emulator" "$NEXT/bin/qemu-system-aarch64" "$SDK_EMULATOR/qemu-img"
codesign --verify --strict --verbose=2 "$NEXT/emulator"
codesign --verify --strict --verbose=2 "$NEXT/bin/qemu-system-aarch64"
codesign -d --entitlements :- "$NEXT/bin/qemu-system-aarch64"
otool -L "$NEXT/bin/qemu-system-aarch64"
"$NEXT/emulator-check" accel
```

`emulator-check accel` 是仓库现有 Next 探测形式，先核对本包帮助、返回码及实际输出。若入口不同，记录差异并适配。检查动态库搜索路径无开发机私有绝对路径。实际启动后再确认没有落到软件 CPU 模拟。另查原 ZIP 与最终应用的隔离属性。这里只查询属性名，缺少隔离标记正常返回，`xattr` 调用失败保留非零状态并停止这一步。使用 `set -e` 与 `pipefail` 时也能区分两者。分别测有标记、无标记和不可读路径。只保存属性存在性，不上传原始路径或完整属性值。

### B1　每次只改变一个因素

| 编号 | 引擎与镜像 | 用途 | 停止条件 |
|---|---|---|---|
| ① | 37.2.13 官方 + G35 | 复核已知 Mac 基线及现有工具 | 基线本身异常时先记录，本机用户数据不参与实验 |
| ② | 37.3.10 官方 + G35 | C0。只变普通引擎 | 旧版仍可复现，新版问题独立归因 |
| ③ | N11 + P37 + 37.3.10 工具 | N0a。第一条 Next 无头路径 | 发现转交 Classic、HVF 不可用、端口归属不明时暂停接管 |
| ④ | N12 + P37 + 同一工具 | 在相同条件下只变 Preview | 新版有回归时保留 N11 可选，不自动跟随 Canary |
| ⑤ | 同一已通过的 Next + G37 | 只变镜像，按需排查 Play 差异 | 不把两种镜像的结果合并成统一结论 |
| ⑥ | 选定 Next + P37 + 独立窗口 | N0b / N4。只加窗口和输入。后续再接游戏会话 | 无头通过、窗口失败时只排查显示与认证链路 |

①② 与 ③ 之间同时变更镜像和引擎，只比较整体体验。N0 分两步。上游对照可先用 Android Studio 的新 Phone AVD 验证设备支持。随后必须在隔离环境中由指定 Preview 直接启动，确认脱离 Studio 的运行条件。测试期间关闭快照，不复用任何跨版本 Quick Boot 数据。

### B2　开机、身份和关机

- [ ] 记录启动器及子进程的路径、内核级进程创建时间、意向租约与交接状态、哪个进程持锁、实际发现目录和运行记录、端口、GPU 后端、真正的 QEMU 版本。对照 [Goldfish 进程发现](https://android.googlesource.com/platform/hardware/generic/goldfish/+/3614968952096ce601e4e421bf5ced98c25a8535/emulator/libs/discovery/ARCHITECTURE.md) 和 [Manager 的 POSIX 认领规则](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/adb/identity_posix.go#L167-L213)。手动 N0a 先采集进程证据，N3 再同租约对账。只保存必要字段，不复制含 token 的运行记录。
- [ ] 按路线 4.1 为每个测试工作区分别配置 Manager 内部 ADB 服务、脚本 ADB 服务和实例端口段。核实监听者与归属。查看 Preview 帮助后，从 `-avd`、无快照、无窗口、显式内存、端口、认证 gRPC 等最小参数开始。便携测试根显式关闭 `shareDefaultAdbServer`。按 A5 单独注入统计与崩溃开关。Linux 的 `-no-qt`、`-share-vid` 以及图形相关参数逐个加入。首轮留存脱敏后的生效参数与拒绝原因。
- [ ] 仅在本次启动环境设 `ANDROID_ADB_SERVER_PORT=本工作区的内部端口`，移除继承的 `ADB_SERVER_SOCKET` 和 `ANDROID_ADB_SERVER_ADDRESS`，设置 `ADB_LOCAL_TRANSPORT_MAX_PORT=5554`。按路线 4.1 确认脚本端的注册。直接启动 Preview 时也要先验证内部服务再单独建立脚本服务的映射，不能假定两个服务天然都能看到同一 serial。
- [ ] `ADB_PORT` 取当前测试根 `mas-avd.json` 的 `scriptAdbServerPort`，`SERIAL` 取本轮验证过的实例。N0a 手动运行也要先给隔离测试根准备该文件并固定端口计划。执行前先确认脚本服务已就绪并认领此实例。不能推断为 Manager 的 `adbServerPort`、客体 ADB 端口或 5037。以下只读命令检查目标。先在同一隔离根验证内部与脚本服务的实际密钥来源、注册、设备授权和本轮 `boot_id` 一致。内部端口检查由受控程序执行。手工命令仅用脚本端口。出现 `unauthorized` 时保留现场，先查 A5 的用户目录与密钥，不要重置宿主密钥。

```sh
"$ADB" -P "$ADB_PORT" -s "$SERIAL" shell getprop sys.boot_completed
"$ADB" -P "$ADB_PORT" -s "$SERIAL" shell getprop ro.build.version.sdk
"$ADB" -P "$ADB_PORT" -s "$SERIAL" shell getprop ro.product.cpu.abilist
"$ADB" -P "$ADB_PORT" -s "$SERIAL" shell getconf PAGE_SIZE
"$ADB" -P "$ADB_PORT" -s "$SERIAL" shell cat /proc/sys/kernel/random/boot_id
"$ADB" -P "$ADB_PORT" -s "$SERIAL" shell pm path com.android.settings
```

- [ ] N0b / N4 独立检查。打开设置，验证认证画面流连续更新，并用目标窗口输入改变页面。另用 ADB 截图比对。“ADB 能截图”“gRPC 连续出画”“窗口实际显示”和“窗口输入可用”各记一项。关闭连接后能再次连接。若只有 Android Studio 内嵌显示正常，独立窗口仍待验，继续进行下一项无头检查。完成 B3.1 的持续动态画面负载记录。没有窗口时先用独立探针，窗口呈现项记未覆盖。
- [ ] N0a 必测。在新数据盘中创建无敏感内容的测试标记，再次校验本轮身份与脚本端口，按[项目关机约定](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/AGENTS.md#L39-L45)先执行 `"$ADB" -P "$ADB_PORT" -s "$SERIAL" shell sync`，确认成功且目标未改变后才执行同一目标的 `emu kill`。同步失败或身份不明时停止。确认锁、运行记录和端口释放。再次冷启应出现新 `boot_id`、旧标记保留且磁盘链一致。禁止直接强杀宿主进程来代替本流程。

### B3　N0b / N4 跨仓验收样例

**建议冻结为 v1。** [上游 17204250 的 EmulatorController 原文件](https://android.googlesource.com/platform/hardware/google/aemu/+/27a4a3332899ccdacf3f0bfa4d2d618572cb5c6b/protos/services/emulator-controller/emulator_controller.proto) 在 AEMU 提交 `27a4a3332899ccdacf3f0bfa4d2d618572cb5c6b`，本次对 Gitiles 返回的原始文件字节计算 SHA-256，得到 `976605f326083d7a561b00a5ec6b82a53a623ef09654c626b57aec5755f8b56c`。该值只标识这个 proto 文件。正式样例还要记录导入的 `google/protobuf/empty.proto`、生成器版本以及包含依赖的 descriptor set 摘要。N12 的配套版本与实际接口仍待核实。源码或描述符变更先审兼容性与实测，不能用“进程已启动”代替。按路线 4.2.2 在 Core 构建期生成 C++ stub，记录 `protoc 35.1`、C++ runtime `7.35.1`、`grpc_cpp_plugin` 与 gRPC C++ `1.86.1` 的实际制品摘要。这个建议组合仍待编译验证。

| 协议面 | 必测输入 | 期望行为 |
|---|---|---|
| Manager ↔ 窗口 | `window_protocol`、引擎构建、会话三元组、能力、挂接与退出原因 | 每次连接双方先验证审计令牌、动态代码、角色和协议主版本。未知可选字段可忽略。主版本不兼容则返回 `protocol_mismatch`，不交付凭据 |
| 认证与连接 | 回环目标、有效 / 缺失 / 错误凭据、伪造发现文件、对端身份变化 | 核实所需 RPC 的访问控制和实际授权结果。未授权控制不能成功。失败返回 `auth_failed` 或 `owner_unverified`，保留客体，拒绝降级重试 |
| 必需 RPC | `android.emulation.control.EmulatorController` 的 `getStatus`、`streamScreenshot`、`sendTouch`、`sendKey` | 必须通过真实端点完成状态、取帧、按下和释放。只声明但返回未实现也记 `missing_rpc` |
| 帧与方向 | display 0、实际返回尺寸、RGBA8888、0° / 90° / 180° / 270°、首帧 0、跳号、重复、乱序、断流重连 | 校验像素大小与行序、上下方向和裁剪。按[流内序号规则](https://android.googlesource.com/platform/hardware/google/aemu/+/27a4a3332899ccdacf3f0bfa4d2d618572cb5c6b/protos/services/emulator-controller/emulator_controller.proto#1724)接受跳号，丢弃旧帧和旧流回调。新流可从 0 开始，方向变化后重算坐标，不复用旧投影 |
| 输入与可选能力 | 按键和触摸在旋转、失焦、休眠、会话被替换时中断。另测主动旋转、剪贴板、共享内存 | 先释放旧触点与按键。主动旋转按实测的 `setPhysicalModel` 或受支持的等价途径协商。共享内存缺失或失败时回退已认证的普通帧流。未验证的剪贴板和主动旋转入口保持关闭 |
| 旧会话与无帧 | 旧窗口迟到的帧、输入、退出回调，新窗口连接后没有有效帧 | `stale_session` 不改变当前输入和窗口记录。`frame_timeout` 与客体的 `game.window=timeout` 分开报告，不谎报画面已呈现 |

#### B3.1　帧格式、带宽与触摸坐标

**v1 原始帧请求。** N11 [`ImageFormat` 定义](https://android.googlesource.com/platform/hardware/google/aemu/+/27a4a3332899ccdacf3f0bfa4d2d618572cb5c6b/protos/services/emulator-controller/emulator_controller.proto#1658) 的 `format` 缺省是 `PNG=0`。首轮显式请求 `format=RGBA8888`、`display=0`、`width=0`、`height=0`、`transport.channel=TRANSPORT_CHANNEL_UNSPECIFIED`，即原分辨率、gRPC 消息内传输。`rotation` 仅从返回值读取。使用响应的 `Image.format.width / height / rotation`，不用废弃的顶层宽高，也不把请求尺寸当作返回值。N12 重新验证。

- 按 [Image 字节顺序](https://android.googlesource.com/platform/hardware/google/aemu/+/27a4a3332899ccdacf3f0bfa4d2d618572cb5c6b/protos/services/emulator-controller/emulator_controller.proto#1718) 从左到右、自下向上解读，每像素 4 字节。协议未提供行跨度字段。v1 仅接受通过实测的紧密排列，`rowBytes = width × 4`，`image.size = rowBytes × height`。先检查整数溢出、像素上限和消息大小再分配。传给 Metal 的对齐缓冲区可另有 stride，不能读成线上的 padding。用四角不同色块验证 RGBA、上下方向及是否重复翻转。
- [屏幕不活动时允许零尺寸帧](https://android.googlesource.com/platform/hardware/google/aemu/+/27a4a3332899ccdacf3f0bfa4d2d618572cb5c6b/protos/services/emulator-controller/emulator_controller.proto#435)。它只更新显示状态，不记首帧或格式错误；目标仍可信时同步释放当前活跃触点，避免亮屏后卡触点。未协商的像素格式、单边零尺寸、越界和长度不符均丢弃，返回 `invalid_frame`，不推进有效帧序号。`MMAP` 协商成功时 `image` 为空属正常，需按 [ImageTransport](https://android.googlesource.com/platform/hardware/google/aemu/+/27a4a3332899ccdacf3f0bfa4d2d618572cb5c6b/protos/services/emulator-controller/emulator_controller.proto#1625) 复核共享区句柄、容量、所有者、生命周期与帧一致性。撕裂或映射异常即关闭该能力，重开有认证的普通流。
- gRPC C++ 1.86.1 的[默认接收上限是 4 MiB](https://github.com/grpc/grpc/blob/v1.86.1/include/grpc/impl/grpc_types.h#L167)。1080p 单帧已超过该值。探针与窗口在独立画面 channel 上用 [`SetMaxReceiveMessageSize`](https://github.com/grpc/grpc/blob/v1.86.1/include/grpcpp/support/channel_arguments.h#L76) 显式设 **12 MiB**，另限原始画面像素不超过 2,073,600、长边不超过 1920，超出时重新协商缩放或报错。控制消息另设小上限，禁止全局不限长。验证 4 MiB 默认失败、调整后 1080p 通过和超限拒绝三种情况。

| RGBA / 60 fps | 每行字节 | 每帧字节 | 纯像素字节 / 秒 | 十进制 MB/s |
|---|---:|---:|---:|---:|
| 1280 × 720 | 5,120 | 3,686,400 | 221,184,000 | 221.18 |
| 1920 × 1080 | 7,680 | 8,294,400 | 497,664,000 | 497.66 |

这是连续每秒 60 张完整帧的单程估算，未含序列化、内存拷贝、合成与缩放。[上游流](https://android.googlesource.com/platform/hardware/google/aemu/+/27a4a3332899ccdacf3f0bfa4d2d618572cb5c6b/protos/services/emulator-controller/emulator_controller.proto#437) 按内容或传感器变化发帧。N0b 先用持续运动的受控场景，分开记录只接收、拷贝、上传与呈现。采集源帧数、收到与有效帧数、实际载荷字节 / 秒、队列深度、丢帧、CPU、内存和 P95。探针没有呈现就留空。分别标注 N11 / N12、720p / 1080p，保持相同宿主与场景。

- [ ] 先用有界的最新帧队列，至多 2 帧待处理。若持续 60 fps 的测试源在 720p 下连只接收都无法稳定达到 57 fps，或探针平均 CPU 已超过单核 50%，在决定窗口框架前先比较 MMAP。两种传输按相同条件复测。若只有 1080p 超限，首版收窄到 720p，不影响无头。N4 的呈现与进程预算见路线 4.2.2。
- [ ] `MMAP` 是协议的可选通道。`-share-vid` 需验证其实际实现与同步约定。`IOSurface` 仅作为有明确生产端支持时的原生共享候选。三者不可直接互换。不要仅因普通帧流带宽高就切前端。

**坐标约定。** [`sendTouch`](https://android.googlesource.com/platform/hardware/google/aemu/+/27a4a3332899ccdacf3f0bfa4d2d618572cb5c6b/protos/services/emulator-controller/emulator_controller.proto#252) 接收**未旋转物理面板的自然像素坐标**，原点在左上。它返回成功仅表示事件已排队。N11 也将该接口标记为已弃用，先锁定现有兼容性，后续对 `streamInputEvent` 或 v2 另作迁移，不能静默切换。按 [Touch 定义](https://android.googlesource.com/platform/hardware/google/aemu/+/27a4a3332899ccdacf3f0bfa4d2d618572cb5c6b/protos/services/emulator-controller/emulator_controller.proto#1122) 跟踪 identifier，接触用正 pressure，释放必须发 `pressure=0`。同一个面板的触点槽位跨流共享。

1. 将 AppKit 点换成 backing 像素，统一左上原点。排除黑边、裁剪和工具栏，在可见内容矩形内换算到旋转后的全尺寸画面。原始帧的行翻转只做一次。先通过角标校准上游旋转枚举与可见画面，禁止假设枚举数值等于顺时针角度。
2. 令自然面板为 `W × H`，`r` 是自然画面到可见画面的**顺时针**转角。可见全尺寸 `Dw × Dh` 在 90° / 270° 时为 `H × W`，其他为 `W × H`。去掉边框后的整数像素 `(u,v)` 在 `w × h` 的内容区，令 `x=floor((u+0.5)×Dw/w)`、`y=floor((v+0.5)×Dh/h)`。面板值按有效像素索引收敛，不将黑边点击夹到游戏边缘。
3. **先量化到整数像素，再按下表逆旋转。** 缩放时可用整数式 `floor((2u+1)×Dw/(2w))`，纵轴同理，乘法先检查溢出。例如 360×640 的点 `(50,150)` 先变为 `(101,301)`，逆转 90° 得 `(301,618)`。先逆转连续坐标再取整会差 1 像素。方向或尺寸变化先向仍受信的原目标释放全部旧触点，清空旧变换并增加 `geometry_epoch`，再启用新尺寸。丢弃上一轮排队输入。每个方向在 1×、2× 和带黑边的窗口实测四角、中心和拖动轨迹。

| `r` | 发送的自然面板坐标 | `W=1280, H=720` 时用可见点 `(100,300)` 验算 |
|---|---|---|
| 0° | `(x, y)` | `(100,300)` |
| 90° | `(y, H−1−x)` | `(300,619)` |
| 180° | `(W−1−x, H−1−y)` | `(1179,419)` |
| 270° | `(W−1−y, x)` | `(979,100)` |

#### B3.2　跨仓回放样例与结束条件

以下是两仓待落库的合成样例，不含真实标识或传输载荷。`active` 为初始授权，省略的 session 继承 W2。设备自然面板固定。`size` 是本次有效帧与测试内容区的宽高，`cw` 是校准后的顺时针角度。省略时沿用上一次有效几何，正常帧默认紧密排列，格式和字节数覆盖仅对当前事件生效。`down` 的预期为面板坐标。`release` 列出须在旧几何下释放的触点。`client_eof` 仅结束控制连接。`boot_changed` 撤销原授权，不能认领新一轮。

本地受信的 `open_stream` 才能推进流轮次，迟到回调无权切流。`advance_ms` 使用假时钟。对已确认亮屏并等待首个有效帧的流，在 2,000 ms 到期时只报告一次 `frame_timeout`。这是夹具参数。静止画面、确认熄屏和游戏首帧等待单独计时。超时不得杀 QEMU 或误关其他会话。

```json
{
  "window_protocol": 1,
  "engine_build": "17204250",
  "required_rpc": ["getStatus", "streamScreenshot", "sendTouch", "sendKey"],
  "active": {"launch_id":"L2","boot_id":"B2","window_session_id":"W2"},
  "panel": [1280,720],
  "initial": {"stream":2,"geometry":1,"cw":0,"size":[1280,720],"format":"RGBA8888"},
  "first_frame_timeout_ms": 2000,
  "events": [
    {"op":"frame","stream":2,"seq":0,"expect":"accept"},
    {"op":"frame","stream":2,"seq":3,"expect":"accept"},
    {"op":"frame","stream":2,"seq":3,"expect":"drop_duplicate"},
    {"op":"frame","stream":2,"seq":1,"expect":"drop_old"},
    {"op":"open_stream","stream":3,"expect":"reset_seq"},
    {"op":"frame","stream":3,"seq":0,"expect":"accept"},
    {"op":"frame","stream":2,"seq":99,"expect":"drop_stream"},
    {"op":"down","id":0,"at":[100,300],"expect":[100,300]},
    {"op":"frame","stream":3,"seq":1,"cw":90,"size":[720,1280],"expect":"reproject","release":[0],"geometry":2},
    {"op":"down","id":1,"at":[100,300],"expect":[300,619]},
    {"op":"frame","stream":3,"seq":2,"cw":90,"size":[360,640],"expect":"reproject","release":[1],"geometry":3},
    {"op":"down","id":2,"at":[50,150],"expect":[301,618]},
    {"op":"frame","stream":3,"seq":3,"cw":180,"size":[1280,720],"expect":"reproject","release":[2],"geometry":4},
    {"op":"down","id":3,"at":[100,300],"expect":[1179,419]},
    {"op":"frame","stream":3,"seq":4,"cw":270,"size":[720,1280],"expect":"reproject","release":[3],"geometry":5},
    {"op":"down","id":4,"at":[100,300],"expect":[979,100]},
    {"op":"up","id":4,"pressure":0,"expect":"released"},
    {"op":"client_eof","expect":"input_enabled"},
    {"op":"input","session":"W1","expect":"stale_session"},
    {"op":"detach","session":"W1","expect":"stale_session"},
    {"op":"frame","stream":3,"seq":5,"format":"PNG","expect":"invalid_frame"},
    {"op":"frame","stream":3,"seq":5,"bytes":7,"expect":"invalid_frame"},
    {"op":"frame","stream":3,"seq":5,"expect":"accept"},
    {"op":"down","id":5,"at":[100,300],"expect":[979,100]},
    {"op":"frame","stream":3,"seq":6,"size":[0,0],"bytes":0,"expect":"inactive","release":[5]},
    {"op":"open_stream","stream":4,"display_active":true,"expect":"reset_seq"},
    {"op":"advance_ms","ms":1999,"expect":"waiting"},
    {"op":"advance_ms","ms":1,"expect":"frame_timeout"},
    {"op":"open_stream","stream":5,"display_active":true,"expect":"reset_seq"},
    {"op":"frame","stream":5,"seq":0,"expect":"accept"},
    {"op":"boot_changed","boot_id":"B3","expect":"revoke_input"}
  ],
  "expected": {"input_owner":null,"contacts":[],"stream":5,"last_accepted_seq":0,"timeouts":1}
}
```

**断言顺序。** 先验证会话与流，再校验格式、尺寸和长度，再接受递增序号。重复、乱序、旧流、坏帧不能改变有效画面或当前输入权。重新挂接后另测旧窗口回调不可删除新记录。输入授权变更与显示丢帧分别计数。

- [ ] Core 保存版本化样例、描述符清单、错误语义和兼容表。Manager 固定已评审提交并离线读取同一份内容。相关路径见[迁移表](ModAVD-macOS-Next-Layout.md)。Core 校验真实显示适配器和字节摘要，Manager 在测试中校验相同样例、控制行为和错误映射，不引入生产 gRPC 依赖，变更先让接收方兼读旧版，再更新生产方，最后才移除旧样例。
- [ ] 至少测试当前 Manager × 当前 / 上一窗口、上一 Manager × 当前窗口，以及不支持此协议的旧 Manager。后者要明确拒绝或继续使用原 Classic 路径，不能通过旧方式泄露凭据。每格注明 N11 / N12、实机或夹具及支持范围。
- [ ] 协议 1 个工程日，Qt 最多 3 个工程日。若转 AppKit / Metal，再给最多 4 个工程日。记录两次干净构建、窗口新增压缩和解压体积、必要 Qt 模块、签名与公证差异、两档 Retina、中文组合输入、重连和一次升级演练。按路线 4.2.2 使用同一套 720p / 60 fps 条件和资源预算，验收两条路线。

## C　Next 自编路线和现有 23 个补丁

**触发条件。** 只有原版 Preview 的功能缺口得到复现、需要自定义发布行为，或自编路线被确定为交付方式，才把完整自编放上关键路径。先验证原版未加补丁的 Next 能启动，再用同一镜像逐组比较。项目自编源码快照 17124834、Linux 参照 17204250 和 Mac 候选 17269585 是三项独立输入。

### C1　构建路径

1. 阅读 [ModAVD Next 构建调查](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/tools/build/next/README.md) 和 [AOSP emu-main-next 清单](https://android.googlesource.com/platform/manifest/+/refs/heads/emu-main-next/default.xml)。使用全新源码树。Next 在 `hardware/generic/goldfish`，QEMU 在 `third_party/qemu`，源仓为 `platform/external/qemu`，清单指定 `emu-main-next-v11.0`。与 Classic 的 `external/qemu`、`android/rebuild.sh` 和旧 Qt 构建分离。
2. 对齐 [本地清单](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/tools/build/next/emu-main-next.xml)、Bazel 根链接、analytics 协议、netsim `startup.proto` 及锁文件。记录 `repo manifest -r` 和实际树。先对照现有 17124834 的 Goldfish `e5796de4`、QEMU `e5999e05`、gfxstream `5c1c8f9a`，按 [series.json](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/patches/series.json) 里的完整提交核准。升级快照时重新验证这些依赖，不将 Windows PowerShell 脚本直接搬到 Mac。
3. 上游 [Goldfish 架构](https://android.googlesource.com/platform/hardware/generic/goldfish/+/3614968952096ce601e4e421bf5ced98c25a8535/emulator/ARCHITECTURE.md) 和 [Bazel 规则](https://android.googlesource.com/platform/hardware/generic/goldfish/+/3614968952096ce601e4e421bf5ced98c25a8535/emulator/BUILD.bazel#143) 已列出 macOS 对应的 `qemu-system-aarch64_signed`、ANGLE、Vulkan ICD 和 netsim。用固定快照验证 `@goldfish//emulator:release` 目标的分析、构建、打包。若 17124834 与 17204250 不同，先记录差异再决定移植。分别核对 launcher、QEMU、动态库、权限和 rpath。某个 Bazel 目标存在只说明上游有该构建分支。
4. 为 Mac 新增可复核的 Next 制品描述。记录发行来源、全部上游版本、补丁目录与回放后树、宿主架构、最低部署版本、每个二进制摘要、依赖、签名、许可、窗口协议、已测能力和可搭配的 Manager。对外部官方包仅记录验证结果。不能填造自编标记或篡改 `source.properties`。

### C2　补丁逐项处置建议

下面按 [Goldfish 15 个](https://github.com/ModAVD/ModAVD/tree/109991900a92cc2da9a1585787e51050a3503062/patches/next/goldfish/17124834)、[QEMU 5 个](https://github.com/ModAVD/ModAVD/tree/109991900a92cc2da9a1585787e51050a3503062/patches/next/qemu/17124834)、[gfxstream 3 个](https://github.com/ModAVD/ModAVD/tree/109991900a92cc2da9a1585787e51050a3503062/patches/next/gfxstream/17124834) 分组。`all` 表示原清单的适用范围，`windows` 表示原项目归类。建议决定的是 Mac 验证优先级，正式共享系列仍按原依赖审查。

| 组与编号 | 标签 | Mac 计划 | 验收重点 |
|---|---|---|---|
| Goldfish 0001、0002 | all | 自编时优先核对特性远端配置和内置更新 | 离线可启动，更新交由已选程序管理流程负责 |
| Goldfish 0003、0004 | all | 优先核对用量统计和崩溃上报策略 | 区分本地诊断与外发，确认未经授权不会上传。不能假设官方 Preview 天然带有项目策略 |
| Goldfish 0005、0009 | windows | 保留在 WHPX 路径。Mac 先用原生磁盘同步语义 | HVF 下写入、同步、关机、重开一致，避免套用跳过 flush 的优化 |
| Goldfish 0006 | all | `-share-vid` 兼容旧采集客户端，按 MAA 需求验证 | 校验帧内容、尺寸、步长、独占归属、跨实例和退出清理。独立窗口的认证 gRPC 可先打通 |
| Goldfish 0007 | all | 仅在需要 console 多点触控兼容时纳入 | 按下、移动、释放、失焦、旋转后坐标均正确。避免 gRPC 与另一输入路径重复发送 |
| Goldfish 0008 | all | 数据盘稳定后再验证 discard 贯通 | 同时量客体释放、qcow2 分配量和 APFS 实占，核对重开数据 |
| Goldfish 0010 | all | 先审 ext4 扩容保留块位置。验证前不开放增长 | 新盘、扩容、重启、只读文件系统检查与数据一致 |
| Goldfish 0011 | all | 纳入窗口输入回归，按复现结果移植 | 暂停、恢复、失焦后 Escape 不残留按下态 |
| Goldfish 0012、0013 | windows | 暂不移植 Windows Vulkan 覆盖层处理及呈现计数 | 窗口帧序号、主机实际呈现和游戏自身 FPS 分开报告 |
| Goldfish 0014、0015 | windows | 尽管平台标签是 Windows，仍检查 `ext4_utils` 通用文件对 Darwin 的实际影响 | 新盘 inode 位图与预算、首次挂载、磁盘增长。禁止对既有盘原地套用 |
| QEMU 0001、0005 | windows | WHPX 兼容与重启修复不移植 | 独立测 HVF 重启和多核可用性 |
| QEMU 0002、0003 | windows | Windows 内存回收路径不移植 | 记录 Mac 空闲、退后台、压力与退出后内存，不对回收效果作先验承诺 |
| QEMU 0004 | windows | Windows 任务管理器图标不移植 | Mac 窗口、Dock 和应用归属由窗口适配器处理 |
| gfxstream 0001、0002 | windows | 先作 Vulkan staging 内存风险审查 | 纹理加载、分配失败、长时运行和帧间隔。必要时按 Mac 证据独立提修复 |
| gfxstream 0003 | windows | Windows 图形诊断留在原路径 | Mac 记录真实 ICD、GPU、合成方式、错误与降级 |

## D　窗口、游戏、数据与版本回归

| 待测场景 | 通过条件 | 首查模块 |
|---|---|---|
| □ 旧 Classic、未知引擎、显式 Next、未选引擎 | 旧实例不变，未知值拒绝。预览期未选仍为 Classic，只有明确选择才走 Next。切默认后仅新建变化 | `engine`、`avd`、CLI / UI / MCP |
| □ 不同根同编号、PID 复用、旧运行文件、权限不足 | 不认领其他实例，不把对方端口、窗口或 ADB 当成本轮目标 | `adb/identity_posix.go`、`emu/boot`、`windowrec` |
| □ 先无头，后开窗，再关闭、重连、重复点击 | 同一 QEMU 不重启，同一轮至多一个受管窗口，关闭后自动化仍能继续 | `emu/window`、`emu/start.go` |
| □ 窗口缺失、启动即退、认证失败、外部程序占端口 | `play` 明确报错，不调用游戏或进入等待。已运行的 Android 继续存活。Linux/XWayland 同测 | #572 与 `window/proc.go` |
| □ 全屏、最小化、跨屏、Retina、切回、鼠标拖动、多点、中文输入、音频切换 | 显示比例与输入坐标一致，松键不丢，系统拒绝激活时给手动切回提示 | Darwin 窗口、AppKit、CoreAudio |
| □ 应用冷启、热启、登录跳转、权限框、游戏进程短暂消失 | 先确认本轮身份。旧会话不跨越新 boot_id。保持 #572 的前台后 5 秒绘制等待、离开前台且主进程持续消失 12 秒的退出判断 | `emu/game`、`game_posix.go` |
| □ 取消等待、ADB 掉线、Android 重启、窗口崩溃、QEMU 退出 | 单独报告各自原因。观察取消不误关游戏。Android 活着可恢复窗口，旧窗口收尾不误伤新一轮 | 会话、生命周期、端口与锁 |
| □ 旧 Manager / 会话分支 × Classic 无门控 / 有 #774 | 旧组合可启动。只有具备双方能力时才延迟。Manager 退出、超时仅补显已请求的窗口一次，提前关闭不再补显 | #774、遮罩、工具栏、跨进程焦点 |
| □ API 35 与 37.0 并装，镜像缺文件或被替换 | 只提示对应组件。错误 ABI、摘要、API、包内版本或重复属性都被拦截。正常 Finder 元数据不引起重复下载 | `root/components`、`components`、`macossdk` |
| □ A 健康、B 已坏、登记回退 A 后取消，再选择 C | 本次新登记或预留被正确撤回，C 可进入。旧登记、B 的故障记录和早先已用恢复预算保留 | `posix/generation` |
| □ 开机中更新、Manager 崩溃、试启超时、磁盘已满、签名损坏 | 活跃程序未回收。可恢复上一相容组合。权限、取消和超时不会永久标坏。用户盘及其密钥完整 | 程序租约、APFS、更新器 |
| □ 离线、真实下载首次打开、第二台 Mac、更换 Manager 版本 | 提示准确，签名可核，敏感值不出现在日志，旧实例仍可打开 | `ports/macos`、Keychain、更新器 |

### D1　开机、挂窗和回退故障注入

仅用隔离根、临时盘和可控测试进程。在每个提交点分别模拟请求取消、进程突退和重新启动。断电持久性需另做受控 APFS 实验，单纯故障模拟不能证明掉电安全。终止 Manager 与突然掉电的证据分别记录。

| 编号与故障点 | 恢复时必须观察到的结果 |
|---|---|
| L1　意向记录或父目录同步失败，尚未 spawn | 不执行启动回调，未确认的提交先复读。回收器不能越过仍存在的占位 |
| L2　spawn 已执行，启动器 PID 未写入 | 从意向和实际进程补全。未探明的 helper、孤儿 QEMU 或不可读目录都能阻止 GC。另测启动者已死且现场确认为空后释放 |
| L3　启动器已登记，QEMU 尚未发布。随后转交 Classic | 隔离新旧身份。若 QEMU 与所选引擎不符则拒绝接管，保留占用并报告。不能把 launcher PID 当作真实 QEMU |
| L4　已绑定后 PID 复用、客体重启或主机校时 | 按内核微秒时间、路径、AVD 与端口重验。旧 boot_id 的操作失效，外层租约在仍有进程时保持 |
| L5　新旧代际切换与 GC 同时发生 | 挂接前后各停一次。旧实例仍活着就不能回收旧程序。观察取消不等于停止。最后一个引用退出后才可回收 |
| G1　写 `marked` 后及重命名前退出 | 未完成 GC 与健康记录分离。模拟该版本变为唯一可信回退，重启能取消标记并再次选用。原 GC 仍在执行时不能重复认领 |
| G2　移动到同卷暂存后、日志同步前退出 | 实地比对源与暂存身份。必要时恢复完整回退并复验，同名冲突保持不动，禁止误判为坏版本 |
| G3　首次删除前、部分删除后、仅剩完成日志时退出 | 重复运行恢复不会删除新制品、重复扣预算或重新激活半份程序。保留可运行的兼容组合 |
| W1　伪造发现记录、同 UID 错误应用、错误签名、PID 复用、旧审计身份和重放 | 分别换掉客户端和窗口，以真实对端凭据测试双向拒绝。无 `LOCAL_PEERTOKEN` 或验证失败时不回退到 PID。本地 ad-hoc 重编任一端后须同步更新测试清单 CDHash / 代码摘要，防止把预期拒绝误诊为故障。检查 argv、环境、交接文件、日志和测试输出不含 gRPC 凭据 |
| W2　`Ready` 前、`Commit` 前、提交后丢回执、旧窗口延迟退出、重复双击 | 未获授权不发输入。未知结果按同一记录复查，只有一个活跃持有者。锁仍在时不另授。旧会话不能发输入或关闭新窗口 |
| W3　工作区使用超过 104 字节的中文与空格路径，另构造实际地址 102 / 103 / 104 字节 | 长工作区可创建、连接和重挂。先 `realpath` 规范化系统临时根（兼容 `/var -> /private/var`），长度按规范化后的实际路径（多 8 字节）校验；102 字节通过，103 / 104 先短名重试，仍超限则受控拒绝。测非 ASCII 字节、异主目录、临时根之下子路径符号链接、旧节点和握手超时，不能截短或误清理 |
| W4　`play` 返回后关终端，关闭 GUI、退出 Manager、取消等待及强制终止测试控制端 | 每次已授权会话继续游玩、心跳和送键。重开 GUI 或 CLI 能查询、激活和撤销。窗口不依赖发起方保活。确认心跳流绑定 `host:transport-id:<id>`、接收端立即设 `FD_CLOEXEC` 与 `SO_NOSIGPIPE`，关闭 FD 后客体心跳 shell 在下一个周期退出无残留。再模拟客体身份流 EOF、心跳超时、屏幕休眠或 `boot_id` 改变，验证停发和重验行为 |
| W5　两根同编号实例同时开窗，强制模拟 Launch Services 重用另一 PID | 正常得到不同的窗口 PID、锁和套接字。复用错误进程时拒绝交付凭据。分别检验激活、中文 IME、剪贴板与关闭不串窗，最后关闭时不残留监听者 |

| P1　工作区 A、B 都有实例 0，A 的脚本端口被第三方抢先占用 | 按路线 4.1 的两套非默认段检查。B 不受影响。A 首装重选整段，已配置则清楚报错。未触碰 5037 和原生产服务 |
| P2　便携根设置共享关闭、原生根误设共享开启、环境含重定向、脚本服务中途重启 | 用隔离测试替身证明没有向默认服务建立连接或注册，不对生产端口主动发探测。脚本服务重启后先重新验明身份再登记本工作区实例，对方的序列号不可见 |
| P3　A 根 21050 / 21049、B 根 21150 / 21149，交换启动顺序并单独重启其中一个测试服务 | 根内密钥相同、根间不同。两个服务均能访问同一根的已授权客体。换错密钥的隔离反例应准确诊断或记录客体未启用认证。宿主 `~/.android` 无意外变化，根间不共享 `userid` |
| C1　新建在 JSON 写入、AVD 发布、覆盖盘生成、首次启动和完成回包各阶段中止 | 发布前只撤本次资源。发布后可恢复，`create --resume` 不重置磁盘与密钥。缺键旧 Classic 正常，显式引擎与磁盘不一致、未知 `disk_layout_version` 均拒启 |
| C2　9 个可用槽位中 8 个正常、1 个创建失败 | 第 10 次新建提示已满与失败原因。恢复使用原编号，仍占一个槽位。另用独立夹具覆盖已获授权的删除，完成后只释放这一格。不能挪用编号 5 |
| R1　A 旧稳定、B 已坏、恢复时新建回退 A | 登记后取消、预留后回调前取消两种情况都能直接选 C。接手别人的记录时取消不能误撤销。保留 B 的证据、原有尝试预算、`ErrStale` 和 `ErrUnconfirmed` 的处理 |
| R2　首装时安装根与多级上级均不存在 | 按新建路径逐级注入并发创建、链接替换、权限错误、目录同步失败与 `F_FULLFSYNC` 不支持。核对 [当前实现](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/internal/posix/generation/store.go#L92-L163) 实际创建的根、control 和锁。失败后不存在“已成功”却缺目录项的状态。检查原有祖先的同步结果。旧根缺锁不得盲目重建 |

### D2　合盖、存储和镜像兼容性

- [ ] **休眠唤醒。** 在开机交接中、游戏运行中、双实例后台各完成一次睡眠与唤醒。唤醒后暂停旧输入，复核 HVF / 客体时钟、进程创建时间、boot_id、私有 ADB、gRPC 心跳、画面流、按键释放、CoreAudio 和输出设备。重新验证后再恢复。长采样间隔不计入游戏退出或失联判定。记录唤醒至首个新帧耗时和是否需手工重连。
- [ ] **容量预检。** 按目标卷和阶段估算新增峰值，计入剩余下载、同一时刻存在的解包或暂存副本、数据盘初始分配、qcow2 写入、升级备份、失败回退及保留余量。已在磁盘中的数据不重复从空闲量扣除。分别在下载前、解包前、新建盘前和更新切换前复查。空间不足先停止写入，保留旧版本和可恢复事务。
- [ ] **APFS。** 同时记录逻辑长度、`st_blocks × 512` 的文件分配估计、卷的可用字节和操作前后卷用量变化。[APFS clone 共享数据块](https://developer.apple.com/documentation/xcode/reducing-your-app-s-disk-usage)，逐文件相加不能代表独占物理空间。可清理空间只列为参考，不能加到保证可用量。按可能退回完整复制的峰值预算。验证跨卷复制、稀疏盘写入增长、配额与 ENOSPC。打包流程保留的 20 GiB 与运行时预算分别核对。
- [ ] **客体页大小。** 按 `getconf PAGE_SIZE` 实测 4096 或 16384 归组，不从 Mac 宿主页大小推断。每种可得目标组合各用系统应用、已知兼容的 ARM64 应用和一款含旧原生库的游戏对照。若只有 16 KiB 失败，先核对 [Android 原生库兼容要求](https://developer.android.com/guide/practices/page-sizes)、ABI、加载器记录和兼容模式。只读排查，不修改游戏或保护机制。无对应镜像时记未覆盖，不宣传已兼容。

### D3　每个阶段交付什么证据

| 阶段 | 可自动检查 | 只有实体 Mac 才能验收的项目 |
|---|---|---|
| N0a / N1 | 选择策略、未知引擎、双端口配置、候选元数据和原生 cgo 文件图 | 真实 Next 子进程与 HVF、私有 ADB、客体页大小、写入后重开 |
| N2 / N3 / R0 | 许可变更、版本三方对账、虚拟进程表、启动与恢复注入、租约竞争 | 本地 APFS 多级目录、真实锁与端口、进程归属、系统休眠与空间不足恢复 |
| N0b / N4 / N5 | 认证失败、旧事件、帧流回放、状态机和回调幂等 | 窗口真实呈现、焦点、Retina、输入法、剪贴板、音频和游戏场景 |
| R1 / N6 | 兼容表、验包负例、升级及回退夹具、旧格式可读性 | 第二台 Mac 的真实下载隔离、首次启动、跨程序 Keychain 和整组升级回退 |

## E　实现时的仓库检查

下面按当前路径分组。先核对当时主线的项目要求，未合并分支专属测试只在含相应变更的检出运行。下列任务属于实施期验证，本次未在 Mac 或 CI 运行。

- **托管 CI。** Manager [Windows 完整工作流](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/.github/workflows/ci.yml#L98-L127) 列出 14 项 Node 测试，另有 [Ubuntu create-cancel](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/.github/workflows/ci.yml#L271-L287) 1 项。主线已覆盖 15/15 个入口。Linux 有 Darwin ARM64 交叉 vet。[macos-15](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/.github/workflows/ci.yml#L226-L269) 按条件执行原生 Go vet / test，跳过 `merge_group` 和纯文档变更。Darwin 导入图要求原生 arm64 + `CGO_ENABLED=1` 和文件级断言，交叉检查或跳过作业不得代签。把策略、协议、回放和故障注入的可移植部分放到可持续运行的托管任务。遵循仓库规定，不新增自托管 runner。
- **Core。** [#476](https://github.com/ModAVD/ModAVD/pull/476) 的 [组件与打包冒烟](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/.github/workflows/macos-p0-smoke.yml) 保留。将新 Next 验包、协议和不兼容制品负例接到对应任务。目录迁移和测试发现的联动见[迁移表](ModAVD-macOS-Next-Layout.md)。同批加入 `tests/contracts/**` 路径触发和责任人规则。仅修改 JSON 样例也必须有实际解析与回放结果。
- **实体 Mac。** HVF、真实 Android、Apple Silicon 进程链、下载隔离、Keychain、APFS、睡眠、音频和 GUI 单独留证。未执行项写“未覆盖”，托管任务通过不能抵扣 D3 的实机项目。

**Manager。** 使用 [go.mod](https://github.com/ModAVD/ModAVDManager/blob/0e458c9b6d4435fb02f60e1ad55fdfa2b42d9b3e/go.mod) 指定的工具链。当前为 Go 1.26.0、toolchain go1.26.5。原生 Darwin ARM64 + cgo 验证，交叉 vet 另列。下列 Go 命令在 Mac 运行，使用原生 ARM64 工具链，核对 `go env` 实际结果依次为 `darwin`、`arm64`、`1`。在私有临时目录定义唯一输出文件 `DARWIN_GRAPH`，成功后按迁移表 6.2 检查 JSON 对象流及必含文件，空图不通过。

```sh
export CGO_ENABLED=1
go env GOOS GOARCH CGO_ENABLED
go list -deps -json ./... > "${DARWIN_GRAPH:?set a fresh private output path}"
gofmt -l .
go vet ./...
go test ./...
go test -race -count=1 ./internal/posix/generation ./internal/engine ./internal/root ./internal/adb ./internal/emu/...
```

**Node 24。** 与迁移表 4.1 保持 7 + 7 + 1 分组，显式给出全部文件名。以下三条逐条运行并分别检查退出码，适用于 macOS 终端和 Windows PowerShell。CI 继续保留原有作业与参数。完成路径迁移后统一改为 `tests/ui/`。

```text
node --test scripts/test_display_tap.mjs scripts/test_compact_format.mjs scripts/test_card_cfg.mjs scripts/test_disk_reclaim.mjs scripts/test_theme_ui.mjs scripts/test_window_ui.mjs scripts/test_engine_ui.mjs
node --experimental-vm-modules --test scripts/test_bootscreen.mjs scripts/test_gles32_ui.mjs scripts/test_kernelsu_ui.mjs scripts/test_playstore_ui.mjs scripts/test_regional_ui.mjs scripts/test_topbar_ui.mjs scripts/test_update_handoff.mjs
node --experimental-vm-modules --test scripts/test_create_cancel.mjs
```

带 #572 的检出可补 `MODAVD_TEST_GAME_WINDOW=1 go test -count=1 -run TestActivateGameWindowFromWorker ./internal/macos`，需要当前用户的图形桌面。观察窗口是否真的获得焦点，记录系统拒绝的情况。游戏命令参考 [#572 的会话说明](https://github.com/ModAVD/ModAVDManager/blob/892735e31c3a246ac5055e13ad0cd88a2dd5b1c0/docs/posix-game-sessions.md#L1-L21)。`create --engine next` 和 `play` 是完成相应阶段后验证的目标能力，不能拿现行 macOS Manager 1.1.0 直接验收。

**Core。** `MANAGER_SOURCE` 指向独立的干净 Manager 检出。在仓库根运行以下命令。冒烟测试需要预先[下载并验证 Go 模块](RELEASE.md#local-cross-repository-smoke-test)，并将 `GOMODCACHE` 设为该缓存的绝对路径。下列检查覆盖现有打包与组件契约。Next 新的正反例还要随实现补齐。

```sh
python3 -B scripts/checks.py metadata
python3 -B scripts/privacy.py .
python3 -B -I -m unittest discover -s tests/macos -p 'test_*.py'
python3 -B -I tests/macos/smoke.py --manager-source "$MANAGER_SOURCE" --gomodcache "$GOMODCACHE" --component
```

改补丁另跑 `python3 -B scripts/checks.py patches --work "$NEW_PATCH_WORK"`，工作目录必须是新路径。正式组件与开发构建分别验收，见 [独立组件协议](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/ports/macos/manager/COMPONENT.md)。正式装配使用冻结的 `components.resolved.json` 和对应 tag，开发提交不得冒充正式版本。

**Classic 专项。** #774 的检出可运行 `bash incoming/macos-game-window/tests/compile-classic.sh "$NEW_CLASSIC_WORK"`，参数为尚不存在的目录。该脚本构建局部对象与测试窗口。完整自编核心仍需按 [Core 构建收据说明](https://github.com/ModAVD/ModAVD/blob/109991900a92cc2da9a1585787e51050a3503062/ports/macos/README.md#L19-L32) 生成和复核收据，再执行 `python3 -B -I tests/macos/hvf.py --core "$CLASSIC_EMULATOR"` 和真实开机。检查 Xcode SDK 是否满足[所选源码脚本](https://android.googlesource.com/platform/external/qemu/+/538bcdea5479b3857cd8885cbb9306bfec9c7247/android/scripts/unix/gen-android-sdk-toolchain.sh#785)，部分宿主构建工具可能需要 Rosetta 2。

### #774 的静态依赖核对

读取 [#774 补丁](https://github.com/ModAVD/ModAVD/blob/4eb6388d29a11c549ba9f2610c470ffd6f1c4d8c/incoming/macos-game-window/0001-macos-delay-first-game-window.patch)，对 7 个既有文件的 21 个差异块提取修改前的原始行序列，包括空行。在三棵树中作逐块文本匹配。两个新增头文件不参与计数。

| 既有文件 | 差异块 | [ModAVD 0.53.0 对应树](https://github.com/ModAVD/ModAVDQemu/tree/60c5ff63766a552b507545c9d2fd7dc3918144b5) | [原始旧版](https://android.googlesource.com/platform/external/qemu/+/f0c183f1cc7456ecd6f3607f2f47893768ae4334) | [原始 37.3.10](https://android.googlesource.com/platform/external/qemu/+/538bcdea5479b3857cd8885cbb9306bfec9c7247) |
|---|---:|---:|---:|---:|
| `main.cpp` | 2 | 2 | 2 | 2 |
| `init-qt.h` | 1 | 1 | 1 | 1 |
| `emulator-container.cpp` | 1 | 1 | 1 | 1 |
| `emulator-container.h` | 1 | 1 | 0 | 0 |
| `emulator-qt-window.cpp` | 8 | 8 | 3 | 3 |
| `emulator-qt-window.h` | 5 | 5 | 1 | 1 |
| `tool-window.cpp` | 3 | 3 | 0 | 0 |
| 合计 | 21 | 21 | 8 | 8 |

两份原始树匹配的是同一批 8 个差异块。优先检查容器、`leanToolbar`、`inWindowNav`、标题栏、遮罩与安全关机等既有变化，再单独移植 #774。该比对只说明文本前提，不能代替回放、编译、链接或窗口联调，也不能据此断言只需 13 个前置补丁。

## F　每组保存一份结果

| 项目 | 待填内容 |
|---|---|
| 实验组合 | 测试日期、机器代号、macOS、芯片、内存、屏幕、工具链、两仓提交、候选 ID、工作区代号、验证场地和执行人 |
| 制品与镜像 | 来源、包名、构建、完整摘要、许可 ID 与文本摘要、目录 / XML / 包内与安装后版本、API、ABI、客体页大小、`disk_layout_version`、脱敏参数 |
| 引擎与界面 | 实际 QEMU 路径后缀与版本、加速器、渲染后端、窗口实现与协议、proto 和描述符摘要、工具链、双向验证结果、签名、隔离标记、首帧证据 |
| 运行归属 | 代际、提交与开机轮次的测试别名、交接阶段、两类 ADB 服务与实例段、窗口会话别名、流轮次、故障注入点及最终引用数 |
| 时间序列 | 请求、QEMU 启动、ADB 在线、系统就绪、应用前台、客体绘制、窗口收到帧、首次呈现、退出与端口释放 |
| 运行质量 | 尝试次数、失败次数、首帧时间中位数及 P95、帧间隔 P95、CPU、内存压力、异常退出和残留进程 |
| 画面压力与回放 | 实际尺寸、方向、传输、有效帧数、吞吐、丢帧、CPU、窗口与辅助进程合计 phys_footprint 峰值、角标误差、超时与协议样例结果 |
| 宿主与隐私 | 各卷容量估算、实测峰值、休眠恢复与心跳、音频切换、页大小对照、根内外密钥比对结论、崩溃开关透传、预览版各类请求观测结果与未证实项 |
| 结论 | 通过 / 有条件通过 / 未通过 / 未执行，最短复现、退回组合和下一项验证 |

保留本地脱敏日志和必要截图，避免记录账号、密钥、gRPC 认证字段、真实设备标识或含隐私的屏幕。对照历史 [#28 API 35 图形实测](https://github.com/ModAVD/ModAVD/issues/28#issuecomment-6656851751) 与 [Linux 窗口验证](https://github.com/ModAVD/ModAVD/pull/767) 时，单独注明系统、引擎和镜像差异。
