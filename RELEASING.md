# 发布 ModAVD Windows 整包

**简体中文** | [English](RELEASING.en.md)

整包只组装，不编译、签名或发布组件。管理器单独发布，但版本号必须与整包一致：先用 `release-component.ps1 -Repo ModAVDManager -Version <X.Y.Z>` 发管理器。截图库、输入法、KernelSU 模块、桌面和执行桥仍独立编号。组件有新增或移除进第二位，只有修复或变更进第三位，第一位只在维护者要求时调整。各仓库核过自己的 CI 再从 main 触发其 `release.yml`，与整包发版分开。

## 准备组件和构建输入

1. 确认组件已有可用的正式 Release。桌面、输入法核正式签名，InstallerX 镜像要有对应源码。链首选择最新 Release；要暂缓某个组件，在 [组件配置](tools/pubrel/config/components.json) 给它写 `tag`。不以分支头或本机重编件代替附件。
2. 核对经典 SDK、新引擎和独立窗口的成品、源码锁与本版选中的补丁组。仅新引擎包须用正式双引擎整包作为 `-MinUpdater`，并给出共享运行库和源码的正式供体。沿用经典引擎时记录钉住的旧源码 tag，不再重打经典 tag。
3. 配置源码基准、构建源码、回放副本、输出目录、Python、7-Zip 和本机隐私规则。组件和许可证不再需要本机私有目录；许可证文本在 `package/LICENSES/`。参考[组包工具说明](tools/pubrel/README.md)。

## 准备候选包

在发版工作树用 `tools/pubrel/release-chain.ps1 -Build 0.53 -Version <X.Y.Z>`。按需要加入新引擎成品、窗口归档或 `-NextOnly` 的参数。主仓仍用 `release/<X>.<Y>` 接收发版 PR；组件没有这个步骤。

| 阶段 | 做什么 |
| --- | --- |
| `changelog` | 写入或复用工作目录的 `components.resolved.json`，按两次实际选版汇总组件更新。核 `-Hold`、`-Unhold`、`-KeepIncoming`。 |
| `package` | 拉取本轮解析结果指定的附件，校验组装清单、来源、许可证、ZIP 及隐私。 |
| `replay` | 回放本版重编的源码，与构建逐提交对照。沿用的经典源码只核旧 tag。 |
| `issues` | 修复 PR 的合并提交须是本版选中组件 tag 的祖先。未进包的修复保留 pending。 |
| `release-commit` | 写发版文件、源码清单和 `release/<版本>.components.json`，补完 BASE.md 里的待填内容。 |
| `pr` | 推 fork、开主仓发版 PR，输出维护者发布计划。 |

`-Until` 停在指定阶段。改好错误后原样续跑；组件选择默认不变；用 `-RefreshComponents` 才重新选版，改变的组包输入须重打并回归。离线试组装用 `-ComponentsDir`；`-DryRun` 不写远端，但不是自动断网，详见工具说明。

## 合并、回归和发布

- 回归用实际候选 ZIP。至少核 Android 17 新建、独立窗口、按键映射、登录后的游戏主流程，以及版本要求的升级路径；用当版验收清单决定是否需要经典实例。输入法版本码应升级，桌面和执行桥应使用该包内的版本和文件，预读应正常运行。
- 确认主包和源码包、摘要和发版说明完全对应。给跑过回归的准确 PR 头标 `-ReviewedHead`；换头或重打包后重新回归。只由维护者合并并发布。
- 查询预检、明确上机结果和隐私扫描通过后，再走维护者发布工具。只有本版重编的源码才推进新分支/tag。检查目标 issue 后按计划发布，组件不在这一步重发。
- 切换到本流程前先发出 ModAVDBridge v1.0.0，并让首轮组件 Release、镜像和新格式的维护者发布工具就绪。旧发版分支不迁移，继续按其检出的旧步骤。
