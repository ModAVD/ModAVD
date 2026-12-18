# Windows 整包工具

**简体中文** | [English](README.en.md)

发版全过程见 [RELEASING.md](../../RELEASING.md)。本目录的脚本组装、核验并准备发版 PR，不发布任何组件。

## 组件附件

[`config/components.json`](config/components.json) 只钉组织仓库和已发布的 tag。管理器的 tag 必须和整包版本一致，其他组件仍独立编号。单独检查组件输入：

```powershell
python -I tools/pubrel/release_tools.py fetch-components --output <缓存父目录> [--next-engine <Next ZIP>]
```

附件放 `<缓存父目录>/components/<名字>/<tag>/`，同一 tag 的完整缓存复用。许可证文本在 `package/LICENSES`；组件的 `SHA256SUMS.txt` 供下载者对照，不用作主仓的第二张钉值表。包清单仍按实际放入的文件计算大小和 SHA-256。KernelSU 另按选中的管理器版本读取 profile.go，核对已有运行时的文件哈希与大小。上游 KernelSU 输入取组织镜像的 `upstream-v*` 附件，不读取运行中用户实例。

`release.ps1`、`release-chain.ps1` 可传 `-ComponentCache` 复用已有目录；测试用 `-ComponentsDir` 只从已备好的目录取组件。该目录下用相同的 `<名字>/<tag>/` 布局，`.sources/<名字>/<tag>/` 放含实际 tag 的 Git 仓库；跨版说明用得到的旧 tag 也要存在于该组件的当前源码缓存。Next 的 KernelSU 离线输入放 `kernelsu-profile/<profile 中的 tag>/<附件名>`，或者显式传 `-KernelsuNextDir`。InstallerX 镜像需同时有 APK 和 `InstallerX-Revived-<version>-<commit12>.tar.gz`，钉值未定时明确停止，不去上游猜。 用 `--next-engine` 预取时会写入运行时 KernelSU 缓存，同一缓存可直接交给 `-ComponentsDir` 离线使用。

桥与预读附件来自 ModAVDBridge；经典文件落在 `sdk/emulator/resources/modavd/`，Next 双库落在 `sdk/emulator/engine-next/bridge-next/`。两种包都会带预读；明确指定 `-NoNextBridge` 才不放入 Next 双库，相关更新说明也保留到下次。SDK 编译不再暂存这些组件。

## 组装和核验

- `release.ps1 -Build <经典构建> -Version <整包版本> -Sdk <SDK>` 使用完整的经典 SDK。加 `-NextEngine` 与 `-NextEngineManifest`，或再带独立窗口的 `-WindowArchive`、`-WindowManifest`、`-WindowSource`。仅 Next 的方式不带 `-Sdk`，要给这两组和 `-NextSharedRuntime`、`-NextSharedSources`。
- `collect-changelog.ps1` 要求管理器已发出与整包同版的 tag，汇总当前主仓和两次整包钉值之间的自有组件说明。NuxtUI、FlutterUI 和 InstallerX 不计入更新说明和关 issue 的修复依据。只引用这些仓库的 issue 不会自动关闭；有对应的自有修复就补上 PR 或提交引用，修复只在外部仓库则人工核实后关闭。第一版切换遇到旧包没有表时，自有组件以各自最高的历史 `v0.N.P` tag 为基准。手动扣下的说明会继承，需带出时明确传 `-Unhold <仓库>:<文件>`。
- `release-chain.ps1 -Until package` 先汇总再组装，继续可按 `replay`、`issues`、`release-commit`、`pr` 生成发版文件与 PR。允许续跑；变了钉值、许可证、构建输入或包选项须重新组装。
- `-DryRun` 无远端写操作，并不阻止查官方版本、下载已发布附件或只读查询工单。离线准备使用 `-NoFetch -ComponentsDir ... -Until package`，仅 Next 对正式过渡版的现有只读验证仍然执行。
- 源码包从所选组件 tag 的确切提交归档，InstallerX 用同 Release 的对应源码。主包 `modavd-manifest.json.components` 记录仓库、版本、APK 版本码（仅 APK）和实际文件 `size`/`sha256`。发布计划与 issue 清单保留实际 tag。

钉值跟进 workflow 每天找比现值更新的发布并提单条变更 PR；不合并、不触发组件发布。需要组织为 GitHub Actions 打开创建 PR 的能力。CI 的合成夹具不触发该 workflow，也不把本地发行物直接发布。
