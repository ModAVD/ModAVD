# 编新引擎

**简体中文** | [English](README.en.md)

Windows 整包里的新引擎由这里编出。`build-next.ps1` 从 `emu-main-next` 源码树回放 [`patches/engine/`](../../../patches/engine/) 的补丁，用 Bazel 编译、跑单测、出包，产物是成品 ZIP 和 `build-next-manifest.json`，一起传到 [ModAVDPrebuilts](https://github.com/ModAVD/ModAVDPrebuilts)、[登记](../../pubrel/README.md#只用已发布的成品拼包)以后，发版链从那里取。源码树单独检出，不和[编窗口程序](../README.md)的那份共用。

第一次编按这个顺序：[准备独立源码树](#准备独立源码树)，[一条命令编出来](#一条命令编出来)。出错先看[常见问题](#常见问题)。

## 磁盘

源码约 11.6 GiB，Bazel 编译缓存约 15 GiB，从头编一次共约 27 GiB（源码、缓存加一个成品包）。每多一个构建目录（不同的 `-OutputRoot`）再加约 6.5 GiB。

`-MinFreeGB`（默认 60 GiB）是脚本要求输出盘一直留着的余量：开编前查一次，Bazel 各阶段和测试开始前、运行中也查，低于就停。源码和输出在同一个盘、从零开始时，准备约 90 GiB 空闲。空间不够可以把 `-MinFreeGB` 调低。

## 准备独立源码树

用支持 [extend-project 的 linkfile 和 base-rev](https://gerrit.googlesource.com/git-repo/+/HEAD/docs/manifest-format.md) 的 repo 和能创建符号链接的 Git。
第一次检出就要保留 Git 原始字节和符号链接。Windows 上确认本次检出生效的配置为
`core.autocrlf=false`、`core.symlinks=true`、`core.longpaths=true`。不需要改全局配置。

在 PowerShell 7.2 以上，先把 `$next` 设成这个工具目录的绝对路径。在**全新的空目录**里初始化。
本地清单补上上游缺的四个链接，并把 Windows 检出的全部项目钉到补丁对应的版本：上游的分支一直在往前走，补丁只套得上这一组。原因见[为什么需要本地清单](#为什么需要本地清单)；上游补齐以后就不要再原样复制。已有的源码树要先核对链接目标，避免 repo 同步时替换自己的文件。

```powershell
repo init -u https://android.googlesource.com/platform/manifest -b emu-main-next --platform=windows
New-Item -ItemType Directory -Path .repo/local_manifests -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $next 'emu-main-next.xml') -Destination .repo/local_manifests/
repo sync -c -j4
& (Join-Path $next 'check-layout.ps1') -SourceRoot $PWD.Path
```

[检查脚本](check-layout.ps1) 只读，不联网。它检查链接的实际目标和五份协议文件是否齐全，再按本地 Bazel 注册表各份
`source.json` 核对 `patches` 和 `overlay` 文件的 SHA-256。2026-12-12 的上游清单对应的输出是 Bazel 9.3.3、8 个链接、
32 个补丁和 181 个覆盖文件。若摘要不符，先检查换行和符号链接，不要改注册表里的摘要。
脚本不检查工具链是否安装，也不验证外部下载。

## 给本次构建准备 netsim 协议

`build-next.ps1` 每次编译前会自动做这一步，手工分步编时才要自己运行。

只切换 `tools/netsim` 的版本仍会报缺少 `mutable_cellular_properties`，因为 Bazel 默认从预编译目录读取协议。
[stage-netsim.ps1](stage-netsim.ps1) 先核对新旧两份文件的 SHA-256，再在源码树外的临时目录建一组链接，
只有 `netsim/proto/netsim/startup.proto` 改指向本地清单钉住的源码版本。不要通过链接写文件。
`$temp` 是临时目录的绝对路径，省略 `-TempRoot` 时读取[本机配置](../../README.md)。

```powershell
$commonRepo = & (Join-Path $next 'stage-netsim.ps1') -SourceRoot $PWD.Path -TempRoot $temp
```

此步骤不更换 netsim 程序。

## 一条命令编出来

[build-next.ps1](build-next.ps1) 把「检查源码树 → 回放补丁 → 编 → 跑上游单测 → 出包 → 写清单」连成一条命令。
它要求 PowerShell 7.2 以上，只在本进程里设环境变量，不改系统环境。

| 参数 | 说明 |
| --- | --- |
| `-SourceRoot` | `emu-main-next` 源码树的根（`repo` 检出的目录） |
| `-Bazel` | `.bazelversion` 对应的 Bazel 可执行文件，从 [Bazel 的 Release](https://github.com/bazelbuild/bazel/releases) 下载；版本不同脚本会停。源码树 `prebuilts` 里自带的可能是别的版本 |
| `-OutputRoot` | 输出根：Bazel 的用户根、输出、临时目录、日志、成品都在它下面。路径要短 |
| `-Dism` | 可选。DISM 开发文件所在的覆盖仓库目录；不给就不加 `dism_adk` 覆盖（ADK 装在上游默认位置时） |
| `-BashPath` | 可选。Git 自带的 `bash.exe`；不给就从 `git.exe` 的位置推，不用 PATH 里可能是 WSL 的 bash |
| `-Jobs` | 并行度，同时给 `--jobs` 和 `--local_resources=cpu`；默认是核数的一半 |
| `-MinFreeGB` | 输出盘至少留多少 GB，默认 60 |
| `-Version` | 可选。写进成品里 `modavd-engine.json` 的版本；默认 `dev` |
| `-StockOnly` | 只编原版，不回放补丁；要求每个有补丁的仓库都在基准提交上 |
| `-SkipTests` | 不跑单测。目标列表见脚本里的 `$UpstreamTests` 和 `$SeriesTests`；`-StockOnly` 时只跑 `$UpstreamTests` |
| `-DryRun` | 只打印每一步要执行的命令；不检查源码树，不执行 |

例（路径换成你自己的）：

```powershell
& "$next\build-next.ps1" -SourceRoot D:\src\emu-main-next -Bazel D:\tools\bazel.exe `
    -OutputRoot D:\out -Dism D:\adk-dism -Jobs 12
```

演练在没有源码树的机器上也能跑：

```powershell
& "$next\build-next.ps1" -DryRun -OutputRoot D:\out -Jobs 12
```

成品在 `<OutputRoot>\dist\sdk-repo-windows-emulator-developer.zip`，上游的 `emulator\bin\android.exe`
（Device Hub 入口，会联网下载东西）已经去掉，并在 `emulator.exe` 所在目录加了自编标记文件
`modavd-engine.json`（版本、goldfish 上游基线提交、`emulator.exe` 和 `bin/qemu-system-x86_64.exe` 的 SHA-256，
键是相对标记文件所在目录的路径）。
成品路径由 `bazel cquery --output=files` 给出，不写死配置目录名；编译日志里的 `up-to-date:` 行用来核对。
同目录的 `build-next-manifest.json`（`schema` 2）记着基准提交、每组补丁的目录、仓库、基准、实际构建用的提交（`head`）、补丁数和回放后的树，以及公开上游基准（`upstream`，每项 `{name, path, commit}`：QEMU 在源码树的 `third_party/qemu`（AOSP 项目名是 `platform/external/qemu`，不是同一个东西）、gfxstream 在 `hardware/google/gfxstream`；目录不存在或取不到提交就停下并点名是哪一项）、成品文件名、
大小和 SHA-256、标记文件的 SHA-256、版本和逐文件哈希、各段用时、Bazel 版本号。
`linkedLibraries` 记着每个程序的链接命令里有哪些第三方仓库，打包时据此核对许可证声明（见[新引擎的第三方源码](../../pubrel/NEXT-SOURCE-OFFER.md#引擎里多了库或程序)）。

`upstream` 中的 QEMU 提交取 `engine/qemu/` 组的 `base`，不用打过补丁的本机提交。

按 `patches\series.json` 里的 `engine/` 组回放：`engine/goldfish/` 对应 `hardware/generic/goldfish`，`engine/qemu/` 对应 `third_party/qemu`。未知组、仓库不符或同仓库多组都会报错。
仓库在基准提交上时新开一个 `modavd-next-` 开头的分支再 `git am --keep-cr`；已经在回放后的树上时，核过基准是祖先且提交数一致才沿用。工作区不干净或停在别的提交上
都直接停下，不动你的改动。

可选的 `engine/gfxstream/<目录>` 对应 `hardware/google/gfxstream`。声明该组时，构建清单在 `upstream` 记公开基线，在 `groups` 记实际回放的 HEAD 和树；没有该组时照旧。

可选的 `engine/libslirp/<目录>` 对应 `third_party/libslirp`（AOSP 项目名是 `trusty/external/qemu-libslirp`）。只有声明了该组，构建清单才在 `upstream` 记它的公开基线、在 `groups` 记实际回放的 HEAD 和树；没有该组时清单里不出现 libslirp。

## 常见问题

- **Bazel 把缓存写到系统盘。** 一定要带 `--output_user_root`。脚本把它指到 `<OutputRoot>\bazel-user-root`，
  输出在 `<OutputRoot>\output-base`；不指的话首次编译会在 `%USERPROFILE%` 下占几个 GB。
- **Bazel 用到了 WSL 的 bash。** 脚本只在自己的进程里把 `BAZEL_SH` 设成 Git 自带的 `bash.exe`
  （`-BashPath` 可指定），不改系统环境变量。
- **路径太长，Bazel 生成的 Python 程序找不到解释器。** 把 `-OutputRoot` 放在盘的根附近，路径尽量短
  （比如 `D:\out`）；超过 60 个字符时脚本会提醒。
- **缺少 `dismapi.h` / `dismapi.lib`。** Windows ADK 的部署工具里有；按许可把它们放到一个专用目录，
  照「分步验证」准备好覆盖仓库，再用 `-Dism` 传进去。已按上游默认位置装好 ADK 时可以不给。
- **netsim 协议版本不对。** 脚本每次编译前都会调用 `stage-netsim.ps1`，把临时仓库通过
  `--override_repository=goldfish_prebuilts_common+=...` 传进去，不用手工准备。
- **编译占满所有核。** `-Jobs` 同时给 `--jobs` 和 `--local_resources=cpu`；默认只占一半的核。
- **成品里带 `emulator\bin\android.exe`。** 那是上游的 Device Hub 入口，会联网下载东西；脚本出包时删掉它，
  核对 ZIP 里其余条目一个不少，并确认整个 ZIP 里不再有 `android.exe`。
- **磁盘被编满。** 编译和单测期间，脚本每 60 秒看一次 `-OutputRoot` 所在盘；低于 `-MinFreeGB`
  时先在内存里记下原因（阶段、剩余、阈值、时间），立刻结束正在跑的那条 Bazel 客户端命令
  （连同子进程；用的是起进程时拿到的进程对象和启动时间），之后才尽力写本轮自己的
  `<OutputRoot>\logs\DISK-LOW.<轮标识>.txt`：写不进去只记一句，不影响停止、报错信息和非零退出。
  几秒后服务端还在，就只在能证明它是本轮服务端时才强停：可执行文件要在
  `<OutputRoot>\bazel-user-root` 下面，启动时间要和 `output-base\server\server.starttime` 一致；
  任何一条读不到或对不上都不碰那个进程，只说明没能确认身份。
  每个阶段开始前都会检查内存里的停止状态，有就再不起后面的阶段，直接失败并说明当时剩多少、阈值多少。
  标记按轮区分：上一轮留下的日志和标记都保留，但不影响这一轮。正常结束后单独做一次
  `bazel shutdown`；如果这一轮已经被看门狗取消、服务端也确认结束了，就跳过它，免得等同一把命令锁。

## 分步验证

下面这些手工步骤就是 `build-next.ps1` 按顺序做的事；分成几步是为了单独排查。
在源码树根目录使用 `.bazelversion` 指定的 Bazel。将 `$bazel` 设为其可执行文件路径，`$out` 设为
工作区内独立、尽量短的临时输出目录的绝对路径。Windows 上路径过长会让 Bazel 生成的 Python 程序找不到解释器或
`encodings`。目录联接可能被还原成长路径。下面用 [AOSP 配置](https://android.googlesource.com/platform/build/bazel/+/3085c55124eb9bcf544c56032d154a1c7b3bdbf6/base.bazelrc)
和本机的 Visual Studio C++ Build Tools、Windows SDK。保留上游锁文件和下载校验。
实测可用的是 MSVC 14.44.35207 和 Windows SDK 10.0.26100.0。
[Breakpad](https://android.googlesource.com/platform/external/google-breakpad/+/9d85e9d9d70ce17afe0f5581d62b737030e1777b/src/common/BUILD.bazel)
还会用到 DIA SDK 和 x64 的 ATL。只装 C++ 编译器可能编到 `dia_util.cc` 才报缺少 `atlbase.h`。

```powershell
$startup = @('--nosystem_rc', '--nohome_rc', "--output_base=$out")
$common = @('--config=aosp', '--lockfile_mode=error', '--symlink_prefix=/',
            "--override_repository=goldfish_prebuilts_common+=$($commonRepo.Replace('\', '/'))")
$target = '@goldfish//emulator:release'
& $bazel @startup build @common --nobuild $target
```

`--nobuild` 只分析目标，仍可能下载依赖。实际编译还需要 [Windows ADK](https://learn.microsoft.com/windows-hardware/get-started/adk-install)
的部署工具提供 `Include/dismapi.h` 和 `Lib/amd64/dismapi.lib`。
[上游工具链](https://android.googlesource.com/platform/build/bazel/+/3085c55124eb9bcf544c56032d154a1c7b3bdbf6/extensions/toolchain.bzl)
允许这个目录缺失，分析通过后编译 `emulator-check` 才会报错。

若已按上游默认位置安装 ADK，跳过下面的可选步骤。若依许可在独立临时目录中准备了这两个文件，
保留上述相对路径，把 `$dism` 设成该目录的绝对路径。仅限专用目录，不要往已安装的 ADK 中写文件。
此处的 Bazel 仓库名对应上面的快照。

```powershell
Copy-Item -LiteralPath 'build/bazel/toolchains/cc/windows_clang/dism_adk.BUILD' -Destination (Join-Path $dism 'BUILD.bazel')
New-Item -ItemType File -Path (Join-Path $dism 'REPO.bazel') | Out-Null
$common += "--override_repository=goldfish_build++toolchain+dism_adk=$dism"
```

先验证 Python 生成器和 WHPX 检查库，再编完整目标。每步检查退出码。

```powershell
& $bazel @startup build @common --config=release '@goldfish//emulator/libs/hardware_config:hw-config-gen' '@mesa3d//:generate_lvp_icd'
& $bazel @startup build @common --config=release '@goldfish//emulator/launcher/emulator-check:whpx'
& $bazel @startup build @common --config=release $target
```

再跑上游的单测：

```powershell
$tests = @(
    '@goldfish//emulator/libs/hardware_config:memory_config_test'
    '@goldfish//emulator/launcher/launch_qemu:memory_device_test'
    '@goldfish//emulator/launcher/launch_qemu:disk_drive_test'
    '@goldfish//emulator/launcher:gpu_selection_test'
    '@goldfish//emulator/libs/discovery:emulator_advertisement_test'
    '@goldfish//emulator/plugin/netsim/grpc_transport:startup_chip_test'
)
& $bazel @startup test @common --config=release --test_output=errors @tests
```

补丁的基准是 [goldfish e5796de](https://android.googlesource.com/platform/hardware/generic/goldfish/+/e5796de409e8e612fa969f313ceabb4a9ea61d93/)
搭配 [QEMU e5999e0](https://android.googlesource.com/platform/external/qemu/+/e5999e05bcf002fbb49efe65942849d55b71488a/)
和 [gfxstream 5c1c8f9](https://android.googlesource.com/platform/hardware/google/gfxstream/+/5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942/)。

## 离线复测这几个工具

把 `$work` 设成当前工作区内、AOSP 检出以外的一个新目录路径。脚本会保留样本供检查。
可以先省略 `-SourceRoot`，只测清单链接、缺失输入、摘要和越界路径。传入上述源码树时，还会复制两份
`startup.proto` 到样本中，检查协议替换、重复运行以及经符号链接指回源码树的路径。无需运行 Bazel。

```powershell
& (Join-Path $next 'test-next.ps1') -Work $work -SourceRoot $PWD.Path
```

[build-next.ps1](build-next.ps1) 另有一组离线测试，同样不跑 Bazel、不需要源码树：在全新目录里造小 git 仓库、
小 `series.json`、ZIP 和假 Bazel，测补丁回放的四种情况、回放后的树对不上、去掉 `emulator\bin\android.exe` 后其余条目不变、
成品在带 `-ST-<哈希>` 后缀的目录里也能找到、标记文件的内容和核对，每组记下的分支头、上游项目提交的读取和
缺目录或取不到时的报错，以及演练打印的命令里有构建必需的参数。
假 Bazel 和真的一样，`info`、`cquery`、`build`、`test` 在工作区目录外会失败；假成品是只读的，布局和真实成品一样，
根是 `emulator\`，qemu 主程序在 `emulator\bin\`。磁盘看门狗也测：假 Bazel 可以挂住不退，剩余空间由脚本块注入、
检查间隔调短，核对挂住的客户端和服务端都被结束、后面的阶段一个都没起、上一轮的旧标记不影响这一轮、
没触发时每个阶段照常跑；标记文件写失败时客户端照样被结束、脚本入口非零退出且报错里有磁盘原因；
服务端记录指向身份不符的进程时不结束它，身份相符时才结束。

```powershell
& (Join-Path $next 'test-build-next.ps1') -Work $buildWork
```

## 为什么需要本地清单

2026-12-12 核对的 [AOSP 清单 120d664](https://android.googlesource.com/platform/manifest/+/120d664b6ff51738f70cefbed7fb87550183f758/default.xml)
只把 `MODULE.bazel`、锁文件、`.bazelrc` 和 `.bazelversion` 链到根目录。
[build/bazel 3085c55](https://android.googlesource.com/platform/build/bazel/+/3085c55124eb9bcf544c56032d154a1c7b3bdbf6/toplevel.MODULE.bazel)
还引用了 `//build/bzlmod:toolchain.MODULE.bazel` 和 `//:vendor.MODULE.bazel`。
缺前者时连 `bazel query` 都会失败。

[本地清单](emu-main-next.xml) 给同一项目补四个链接。根目录的 `BUILD.bazel` 和 `REPO.bazel`
分别用上游对应的 `toplevel.*`，`build/bzlmod` 指向上游目录，`vendor.MODULE.bazel`
采用[公开构建入口](https://android.googlesource.com/platform/build/bazel/+/3085c55124eb9bcf544c56032d154a1c7b3bdbf6/bzlmod/aosp.MODULE.bazel)。

还有两处版本错配。清单给 `tools/analytics-library` 指定的 `studio-main` 停在
[aaf1c00](https://android.googlesource.com/platform/tools/analytics-library/+/aaf1c002a05ed837069eb494db62aaf86d1accba/protos/src/main/proto/)，
缺少 [goldfish 构建规则](https://android.googlesource.com/platform/hardware/generic/goldfish/+/e5796de409e8e612fa969f313ceabb4a9ea61d93/studio_stats.BUILD)
要求的 `analytics_settings.proto`、`android_cli_stats.proto` 和 `model_registry.proto`。
本地清单把这个项目钉到和 goldfish 同属构建 17124834 的
[29b3bf3](https://android.googlesource.com/platform/tools/analytics-library/+/29b3bf3920daf6c5574b3bf4a7c9001e8aecadde/)。

[启动器的 netsim 客户端](https://android.googlesource.com/platform/hardware/generic/goldfish/+/e5796de409e8e612fa969f313ceabb4a9ea61d93/emulator/plugin/netsim/grpc_transport/startup_chip.cc#54)
要用 `Chip.cellular_properties`，[随预编译文件提供的 startup.proto](https://android.googlesource.com/platform/prebuilts/android-emulator-build/common/+/9a1433b8f1217e4f50f0c8c423dbbc3b167fd230/netsim/proto/netsim/startup.proto) 没有这个字段。
本地清单把 `tools/netsim` 钉到 [80f683d](https://android.googlesource.com/platform/tools/netsim/+/80f683d1787dc543c0a43483fd5e650fea2cd172/proto/netsim/startup.proto)，
取其保留旧字段编号的协议文件。只有这两个项目换成了和上游清单不同的分支，其余项目钉的是构建 17124834 前后各自分支上的提交。换上游基线时，清单里的提交和补丁一起换。`base-rev` 让 repo 在上游改了原分支时停下来，届时重新核对版本和链接。

早期和经典引擎同机对比的数据见[同机对照](RESULTS.md)。
