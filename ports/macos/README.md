# macOS ARM64 打包

## Next 原生管理器 DMG

Apple Silicon 版使用 [ModAVD-Mac-UI](https://github.com/ModAVD/ModAVD-Mac-UI)。按[磁盘映像发行指南](../../docs/macos/RELEASE.md#mac-ui-disk-image)编译 [NextDisplay](next-display/README.md)，由 Mac-UI 的 `build.py --identity` 将窗口和 Go CLI 装入 `ModAVD.app` 并签名，再用 [dmg.py](dmg.py) 制作 DMG。目标系统为 macOS 13 及以上。

本地预演产物名以 `-preview.dmg` 结尾。正式公证前，把 `MODAVD_PRIVATE_RULES` 指向仓库外的私有的隐私扫描规则文件，显式传入 `--notary-profile` 才会将签名后的 DMG 提交给 Apple。两种模式均要求 Developer ID 发行签名，不接受 `--local-session` 开发包。

将应用拖入“应用程序”，启动后按 ⌘O 选择已有的可写 Next 工作区。DMG 不带 Android 组件。便携测试根里的 `sdk/emulator` 和 `sdk/engine-next` 必须同级，原生工作区从外部绑定这两个程序目录。macOS 上的 `components fetch --engine next` 只能补齐 adb 和 Android 17 ARM64 镜像，SDK 工具和 N11 引擎需另行准备。换版前正常关闭所有工作区的实例，退出全部窗口和管理器，再拖入新版应用并选择替换，保留原工作区。

## 旧版整包与 ZIP 更新

以下步骤适用于旧版管理器及其更新器。管理器来自指定的干净 ModAVDManager 提交，SDK 与核心来自明确选择的本地输入。装配不启动模拟器、不接受许可，也不覆盖已有包。默认本地输入。显式选择独立组件时可复用在线缓存，离线使用 `--components-dir`。构建和复制期间保留至少 20 GiB 可用空间。Python 3.11+、Manager 的 go.mod 所钉工具链和 macOS SDK 用于构建。运行包中的组件、诊断和问题包功能直接使用 Go CLI，不需要 Python。

打包完成后，按[旧版发行指南](../../docs/macos/RELEASE.md#legacy-update-zip)生成更新归档并验证离线更新。

Apple Silicon 上的 Next 无头验证请使用[独立装配入口](../../docs/macos/NextHeadless.md)（[English](../../docs/macos/NextHeadless.en.md)）。这个入口只用经核对并明确接受许可的本机归档，测试包限本机使用，未接入发布流程。另见[路线图](../../docs/macos/ModAVD-macOS-Next-Roadmap.md)、[验收清单](../../docs/macos/ModAVD-macOS-Next-Checks.md)和[目录迁移表](../../docs/macos/ModAVD-macOS-Next-Layout.md)。

新增 macOS 设计、规划、验收清单或发行流程文档请放在 [`docs/macos/`](../../docs/macos/)，文件名不带日期，并从这里或相关文档添加相对链接。配套 README 和组件契约留在工具旁。

旧版整包不包含 NextDisplay，ZIP 更新器无法安装 Mac-UI 的 DMG。

## 选择管理器输入

独立发行的管理器使用冻结的 `components.resolved.json`、平台 `macos-arm64` 和组件自己的版本号。见[独立组件的构建和装配](manager/COMPONENT.md)（[English](manager/COMPONENT.en.md)）。历史本地 schema 3 输入沿用下面的步骤，不能跨整包版本复用。

## 构建旧版管理器

见 [manager/README.md](manager/README.md)。必须固定完整的 Manager 提交 SHA，不能使用旧的整体移植补丁或移动分支名。示例中的包版本和构建号应换成本次实际版本。新版核心使用 `X.Y.Z`，旧版使用整型 `Y`。整包版本和核心构建号可独立变化。

```sh
python3 ports/macos/manager/build.py \
  --source /path/to/clean/ModAVDManager --revision 8502a1ab21f54d62b8475f2f4bd64a70b9311cf0 \
  --version 0.42.1 --build 0.42.0 --output /path/to/new/manager-dist
```

## 记录自编核心

先在外部构建环境完成编译和签名。保留构建时的 `repo manifest -r` 展开清单和构建记录，包含所用补丁、配置和工具链。清单使用 UTF-8 编码，上限为 4 MiB，项目路径必须唯一，每个项目须固定到完整提交，且包含 `external/qemu`。将 `EMULATOR` 指向最终核心目录，`BUILD` 设为此次核心构建号。将两份输入保存在核心目录之外，避免随包分发。为 `CORE_RECEIPT` 选择核心目录之外的新文件。

```sh
python3 -B ports/macos/core.py --emulator "$EMULATOR" --build "$BUILD" \
  --source-manifest "$PINNED_REPO_MANIFEST" --build-record "$BUILD_RECORD" \
  --output "$CORE_RECEIPT"
python3 -B ports/macos/core.py --emulator "$EMULATOR" --build "$BUILD" \
  --source-manifest "$PINNED_REPO_MANIFEST" --build-record "$BUILD_RECORD" \
  --verify "$CORE_RECEIPT"
```

将结果传给装配器的 `--core-receipt`。`core.py` 检查文件签名、构建号、许可清单、无头核心能力标记及两个 QEMU 的 ARM64 虚拟化权限。收据只摘录 `external/qemu` 及清单中存在的 `hardware/google/gfxstream` 和 `external/crashpad` 的提交，另存两份输入的 SHA-256、文件模式与摘要及链接目标。构建记录正文留在本地。重新验收时须提供原始输入。工具不会编译、补签核心或证明二进制可由这些源码复现。

## 准备 SDK 输入

在隔离的 ModAVD 运行根目录，通过对应的 Manager 执行 `tools/modavd --root <runtime-root> components fetch`。该根目录需有可识别的 `sdk/emulator`。组件目录、归档大小、SHA-1、SHA-256、所需文件和许可摘要都由固定 Manager 提交的 macOS SDK 目录定义。组件解压和验收后，Manager 把 `.modavd-sdk-receipt.json` 连同组件目录一起发布。

装配器用同一 Manager 提交的 `macossdk verify` 核对暂存区的 SDK 和完整文件清单。装配需要本机有构建器固定版本的 Go 工具链。准备许可文件和收据时，注意两项要求。

- 清单中的许可原文去掉首尾空白，末尾加一个 LF，以 UTF-8 无 BOM 保存到 `runtime/licenses/<LicenseID>.txt`。装配器原样复制到包内的 `licenses/<LicenseID>.txt`。文件的 SHA-256 必须与收据的 `license.sha256` 和 Manager 组件目录中的固定值一致。`downloads/` 里的同名副本带 BOM 和 CRLF，不能直接复制过来。
- 收据的 `license.acceptedAt` 必须记录用户实际接受许可的时间，不能缺失或为零值。已有组件缺少收据时仍可运行模拟器，但 `components fetch` 会跳过文件齐全的组件。准备装配输入时，请在已放好 `sdk/emulator`、尚未安装这些组件的新隔离根目录中运行 `components fetch`，并明确接受适用条款。

## 装配

```sh
python3 ports/macos/package.py assemble \
  --emulator /path/to/emulator --profile custom --core-receipt /path/core-receipt.json \
  --manager /path/to/manager-dist \
  --manager-source /path/to/clean/ModAVDManager --manager-revision 8502a1ab21f54d62b8475f2f4bd64a70b9311cf0 \
  --runtime-root /path/to/isolated-runtime \
  --version 0.42.1 --build 0.42.0 --output /path/to/new/ModAVD
python3 ports/macos/package.py verify --output /path/to/new/ModAVD
```

`custom` 要求核心自身声明与 `--build` 对应的 `Pkg.BuildId`，并包含自编核心能力标记。示例使用 `Pkg.BuildId=0.42.0`；旧整型构建号 38 对应 `Pkg.BuildId=mas-38`。已完成的旧版整包仍可校验。使用本地 `--manager` 目录重新装配时仍需 schema 3 的 Manager 收据。独立 ZIP 使用 `--manager-component` 和 schema 4 收据。新版 `modavd-macos-core-v1` 收据记录每个普通文件的类型、模式与摘要，以及符号链接的目标和目标文本摘要。装配器仅在旧收据顶层只有 `source`、`files` 时允许省略 `format`。来源必须非空，不能混入新版的清单或构建记录摘要。`files` 须覆盖所有非目录项，普通文件可以只写 SHA-256，链接仍需目标文本和摘要。未知格式、缺少 `format` 的新版收据和重复 JSON 键都会被拒绝。收据不代替可复现构建或发布者签名，不得修改 `source.properties` 冒充另一个构建。

没有自编核心时，可明确使用 `--profile official-validation`，选择未改写的 Google 官方 emulator 37.2.13 / build 16740729。该模式逐项核验 Mach-O 签名；官方 SDK 顶层目录不作为自编包的签名单元验收。`custom` 则额外要求整个 emulator 目录通过严格签名验证，与原生更新协议一致。用于更新归档的核心须使用带文件签名的 bundle 结构（如 `Resources/Info.plist` 和 `_CodeSignature`）。更新归档无法保留目录级签名 xattr。官方验证包可用来进行 SDK 和 Manager 机器验收；它不具备自编核心身份，不能作为生产更新发布。官方输入的签名与内容核对也不等于对全部移植优化完成验收。

宿主输入法和应用列表桌面都是可选组件。用 `--include-ime` 或 `--include-launcher` 时，发版必须用 `--resolved-components` 传入与 Windows 组包相同的解析表；离线可用 `--components-dir` 和其中同一份 `components.resolved.json`。不独立查最新版。省略的组件不下载，清单记录未包含。

桌面使用 [ModAVDLauncher](https://github.com/ModAVD/ModAVDLauncher) 与 Windows 整包相同的签名 APK，连同 MIT 许可放入包内。管理器应支持从整包组件表读取桌面信息；装配器写入 APK 的大小、哈希和版本码。

输出含 `.app`、`tools/modavd`、`tools/modavd-manager`、SDK、许可与来源清单。路径统一使用 `macos-arm64`。应用默认使用系统浏览器；此构建不加入旧 WKWebView 辅助程序、Python 维护命令、QA 工具、游戏、用户 AVD 或凭据。

## 完整性与发布边界

装配核对精确 Manager 源码/构建收据、SDK 逐文件摘要、ARM64 Mach-O、代码签名和包清单。拒绝特殊文件、大小写冲突、越出所属目录单元的链接、输入输出嵌套与已有输出路径。文件优先 APFS clone，失败后检查空间再复制；新目录原子发布。`PACKAGE-MANIFEST.json` schema 3 核对随更新替换的程序文件。装配时显式选中的 APK 也纳入清单。已有本地组件和用户数据可独立维护。SDK 在装配时由 Manager 按组件收据验收。旧版 schema 2 仍可用原有整包范围校验。

代码签名使用输入已有签名和 Manager 本地 ad-hoc 签名，校验的是完整性。Developer ID、公证、下载隔离与远端发布须按[公开发行流程](../../docs/macos/RELEASE.md#public-distribution)单独完成。装配成功不声明这些验收已通过。机器验收结果、截图和日志保存在仓库外并提交对应 issue。

## 打包测试

在仓库根目录使用 Python 3.11 或更高版本运行[收据和组件契约测试](../../tests/macos/)。原生装配和离线更新另见[跨仓冒烟测试](../../docs/macos/RELEASE.md#local-cross-repository-smoke-test)。

```sh
python3 -B -I -m unittest discover -s tests/macos -p 'test_*.py'
```

## 本机验证硬件虚拟化

在支持 Hypervisor.framework 的 Apple Silicon Mac 上安装 Xcode 命令行工具，用下面的命令验证当前宿主能否运行一个虚拟 CPU。需要 Python 3.11 或更高版本。

```sh
python3 -B -I tests/macos/hvf.py
```

脚本在临时目录编译并临时签名一个测试程序。程序只给来宾映射一页只读、可执行内存，执行加一和 HVC 两条指令，核对退出原因和寄存器值。成功时 JSON 中的 `hvf.exit` 为 `hvc`，`hvf.x0` 为 `42`。脚本退出时清理临时文件。

可加 `--core /path/to/emulator` 复用装配器对带窗和无头 QEMU 的 ARM64 切片权限检查，并核验两者的签名。此项只读取核心文件。测试不启动 QEMU 或 Android，也不验证图形加速。托管虚拟机可能不提供嵌套虚拟化，因此保留为手动验收。
