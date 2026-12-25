# 发布 ModAVD Windows 整包

**简体中文** | [English](RELEASING.en.md)

整包只组装，不编译、签名或发布组件。管理器独立编号：整包 B 可以重复使用同一管理器 M。无需为了发整包而先发布管理器，选已经发布的正式组件，用冻结记录核对仓库、tag、提交与附件。管理器首个独立 tag 只能在三端预演及主仓和本机检查通过后由维护者创建。截图库、输入法、KernelSU 模块、桌面、执行桥和 Digitalis 转译层仍独立编号。组件有新增或移除进第二位，只有修复或变更进第三位，第一位只在维护者要求时调整。各仓库核过自己的 CI 再从 main 触发其 `release.yml`，与整包发版分开。

## 可选桌面附件

在各自平台打包并验收 [Linux FlutterUI 桌面包](ports/linux/README.md)和
[Mac-UI 磁盘映像](docs/macos/RELEASE.md#mac-ui-disk-image)。运行 release-chain.ps1 或
release.ps1 时加 `-DesktopAssets <目录>`。用单独的平铺目录，只放本版的一组或两组附件。
省略参数时沿用 Windows 发版流程。

- `ModAVD-X.Y.Z-linux-x64.tar.gz` 和 `ModAVD-X.Y.Z-linux-x64-sources.tar.gz`
- `ModAVD-X.Y.Z-macos-arm64.dmg` 和 `ModAVD-X.Y.Z-macos-arm64-sources.tar.gz`

逐一核对源码包与实际使用的组件、依赖和构建脚本。macOS 应用签名后、制作磁盘映像前先做隐私扫描。
发版工具检查附件配对和摘要，纳入发布说明和 SHA256SUMS.txt。发布草稿前确认仓库外的发布脚本
上传了清单里全部附件，并逐一核对 GitHub 记录的摘要。

## 准备组件和构建输入

1. 确认组件已有可用的正式 Release。桌面、输入法核正式签名，InstallerX 镜像要有对应源码。发版开始时取最新正式 Release，要暂缓就在[组件配置](tools/pubrel/config/components.json)里写 `tag`。不以分支头或本机重编件代替附件。Windows 新引擎必带 ModAVDDigitalis，组件发布前就要测好。在线打包时，ZIP 和 `SHA256SUMS.txt` 都要匹配 GitHub 公布的 SHA-256，缓存也一样。预检还会核对[管理器要求的大小上限和必备文件](tools/pubrel/README.md)。若选中的管理器提交仍声明 `DigitalisDigest`，内层 `SHA256SUMS` 的摘要必须与它一致。
2. 核对经典 SDK、新引擎和独立窗口的成品、源码锁与本版选中的补丁组。仅新引擎包须用正式双引擎整包作为 `-MinUpdater`，并给出共享运行库和源码的正式供体。沿用经典引擎时记录钉住的旧源码 tag，不再重打经典 tag。独立窗口没有任何改动时，可以用 `-WindowReusePackage <已发布的 ModAVD-W-win-x64.zip>` 原样沿用版本 W 发过的窗口，不换锁、不重编、不建窗口源码分支或 tag；条件和核对项见[编译说明](tools/build/README.md#沿用已发布的窗口不换锁)。
3. 配置源码基准、构建源码、回放副本、输出目录、Python、7-Zip 和本机隐私规则。组件和许可证不再需要本机私有目录；许可证文本在 `package/LICENSES/`。参考[组包工具说明](tools/pubrel/README.md)。

## 准备候选包

从最新的 `main` 检出运行 `tools/pubrel/release-chain.ps1 -Build 0.53 -Version <X.Y.Z>`，按需要加入新引擎、窗口或 `-NextOnly` 的参数。发版工具和组件配置跟随调用方，进包文件取自 `release/<X>.<Y>`。不用为更新工具把 main 并进发版线。

先用 `-DryRun -Until plan` 查看选择。新发版线、进包内容变化或 SDK 窗口按本版重编时，照常走发版提交、PR 和发布后并回。同一发版线从上一版 tag 到分支头进包内容未变时，使用分离 HEAD，跳过建分支、提交、发版 PR 和并回。发版记录作为 GitHub Release 附件上传，tag 指向核过的发版分支头。

| 阶段 | 做什么 |
| --- | --- |
| `changelog` | 写入或复用工作目录的 `components.resolved.json`，按两次实际选版汇总组件更新。核 `-Hold`、`-Unhold`、`-KeepIncoming`。 |
| `package` | 拉取本轮解析结果指定的附件，校验组装清单、来源、许可证、ZIP 及隐私。 |
| `replay` | 回放本版重编的源码，与构建逐提交对照。沿用的经典源码只核旧 tag。 |
| `issues` | 修复 PR 的合并提交须是本版选中组件 tag 的祖先。未进包的修复保留 pending。 |
| `release-commit` | 两条路径共用记录生成步骤。走 PR 时提交记录并补完 BASE.md，走附件时记录写到工作目录的 `release/`，发布清单生成后结束。 |
| `pr` | 仅走 PR 时推 fork、开主仓发版 PR，输出维护者发布计划。 |

`-Until` 停在指定阶段。改好错误后原样续跑；组件选择默认不变；用 `-RefreshComponents` 才重新选版，改变的组包输入须重打并回归。离线试组装用 `-ComponentsDir`；`-DryRun` 不写远端，但不是自动断网，详见工具说明。

## 合并、回归和发布

- 回归用实际候选 ZIP。至少核 Android 17 新建、独立窗口、按键映射、登录后的游戏主流程，以及版本要求的升级路径；用当版验收清单决定是否需要经典实例。输入法版本码应升级，桌面和执行桥应使用该包内的版本和文件，预读应正常运行。
- 确认主包和源码包、摘要和发版说明完全对应。回归后用 `-ReviewedHead` 指定 PR 头或附件路径的发版分支头重跑。换头或重打包后重新回归。只由维护者合并并发布。
- 查询预检、明确上机结果和隐私扫描通过后，再走维护者发布工具。只有本版重编的源码才推进新分支/tag。检查目标 issue 后按计划发布，组件不在这一步重发。
- 切换到本流程前先发出 ModAVDBridge v1.0.0，并让首轮组件 Release、镜像和新格式的维护者发布工具就绪。没有 PR 时，发布工具会复核上一版、进包差异、回归头和每份附件的摘要。
