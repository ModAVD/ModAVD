# 编经典引擎和窗口程序

**简体中文** | [English](README.en.md)

<!-- README.md 和 README.en.md 逐节对应：改了其中一份，请在同一个 PR 里把另一份也改了。 -->

这里是从 AOSP 模拟器源码树编 ModAVD 的经典引擎 SDK 和窗口程序 `fishtank.exe` 的脚本。新一代引擎的构建在 [`next/`](next/README.md)。

| 文件 | 做什么 |
| --- | --- |
| `build-sdk.ps1` | 增量编出 `sdk-0.N.0`；`-WindowOnly` 只编窗口程序，见下面 |
| `fishtank.py` | 把 `fishtank.exe` 放进 SDK 并检查它导入的 DLL；`build` 子命令只编、只装 `fishtank` 一个目标 |
| `window-sparse.ps1` | 精简检出：Qt、common、clang 三个预编译项目只检出 Windows 要的部分 |
| `test_fishtank.py` | `fishtank.py` 的离线测试（CI 跑） |

发版流程里怎么用这些产物见 [tools/pubrel/README.md](../pubrel/README.md)「构建」。

## 0.54 起：经典引擎不再重编，只编窗口程序

新建实例只用新引擎以后，经典引擎（安卓 14）本体固定在 0.53.0，不再重编；新引擎的窗口程序 `fishtank.exe` 仍从经典源码树编。所以：

- 每版只重编 `fishtank.exe`：`build-sdk.ps1 -WindowOnly -Version <这一版>`。它只跑 CMake 配置、只编只装 `fishtank` 一个目标（全编的约 4 成命令），把底子 SDK（默认 `<EmuSrc>\sdk-0.53.0`）复制成 `sdk-0.53.0-w<版本>`，换上新的 `fishtank.exe`，`Pkg.BuildId` 保持 0.53.0。
- `fishtank.exe` 运行时用的是底子 SDK 里的 Qt、`libandroid-emu-*`、protobuf、abseil 等 DLL。所以新编出来的 exe 导入的每个非系统 DLL 都要和底子里的是同一份代码（除了链接时间戳逐字节相同：同样的代码重新链接只差这几处），`fishtank.py install --require-same-dlls` 会逐个比，不同就停：说明这次改动动到了共享库，只换 exe 会和旁边的 DLL 对不上。
- 版本号：新引擎重编进第二位；只换窗口、管理器、组件进第三位（[ModAVD#667](https://github.com/ModAVD/ModAVD/pull/667)）。
- 源码树只要编窗口要的部分，用精简清单 [`manifests/window.xml`](../../manifests/window.xml) 加 `window-sparse.ps1`。

## 精简源码检出

历史参考：完整的 AOSP 模拟器检出（`emu-main-dev`，depth=1）约下载 32 GB、展开 64 GB，`objs` 和 `dist` 再加 50 GB 以上；其中带调试信息的经典引擎一次构建约 45 GB。下表是另一条路径，只编窗口。发版才会另外复制约 1.1 GiB 的底子 SDK `sdk-0.53.0`，不计入下表。

**一次从零编译的实测（2026-12-18）**：Windows x64 Release，全新检出公开清单的 53 个项目，不用旧 SDK、旧 `objs` 或全局 Qt。同步用 4 个 worker，构建用 4 个 jobs；Visual Studio 2022 Build Tools 17.14.37710、Python 3.12，CMake 4.1.2 和 Ninja 取自源码树。

| 阶段 | 只编窗口的实测 |
| --- | ---: |
| 新检出保留的 Git 对象包 | 8.38 GiB |
| 源码工作树（不含 `.repo`、`objs`） | 稀疏前 32.88 GiB，稀疏后 7.17 GiB |
| 单独 CMake 配置 | 44.30 秒 |
| 冷编 Fishtank 并安装组件 | 22 分 13.48 秒 |
| 只改一个 C++ 编译单元的单行注释后热编、重链并安装 | 11.16 秒 |
| 冷编 `objs`（含下行的安装目录） | 3.93 GiB |
| Fishtank 安装目录 | 170 个文件，共 335.51 MiB |

8.38 GiB 是保留下来的 Git pack，不是网卡流量；不含协议/TLS 开销及未计入的散对象。实测 `.repo` 为 8.51 GiB，已经包含这些 pack，不能再加一遍。稀疏是同步之后做，新检出会先占用稀疏前的空间；上表不是总磁盘峰值或耗时保证。

安装目录包含 `fishtank.exe` 直接导入的全部 20 个非系统 DLL。这只证明公开精简树能编成窗口组件，并作了静态导入检查；没有启动窗口或模拟器、核实动态加载或 Windows 兼容性，也没有与旧 SDK 比对。冷／热其余 169 个文件相同，EXE 即使规范化时间戳和校验字段也不同；不据此声称字节可重现。没有验证另一个独立构建系统或发版的 `-WindowOnly` 产物。

`window.xml` 从 `manifest-0.53.0.xml` 来，去掉了经典引擎本体才用的 jdk、deqp、adt-infra、archive、mesa3d、mesa、mesa-deps、tools/emulator、system-images；`external/qemu` 的 CMake 配置要整棵树，配置阶段读到的小项目都留着。qemu、gfxstream、crashpad 直接取组织源码仓库 [ModAVDQemu](https://github.com/ModAVD/ModAVDQemu)、[ModAVDGfxstream](https://github.com/ModAVD/ModAVDGfxstream)、[ModAVDCrashpad](https://github.com/ModAVD/ModAVDCrashpad) 的 `release/0.53`，已经按 `patches/` 回放好，不用自己回放。

先确认 [Git ≥ 2.31](https://git-scm.com/docs/git-config/2.31.0#Documentation/git-config.txt-GITCONFIGCOUNT) 和 [PowerShell ≥ 7.2](https://learn.microsoft.com/en-us/powershell/scripting/whats-new/what-s-new-in-powershell-72)：`git --version` 和 `$PSVersionTable.PSVersion` 可查看。脚本也会在开始下载前检查两者。前者提供 `GIT_CONFIG_COUNT`，后者内置带 `ResolveLinkTarget()` 的 .NET 6。

在已经允许普通进程创建 NTFS 符号链接的 Windows 开发人员模式环境下，从包含 `ModAVD` 克隆的上一级短路径目录执行。Git 在 `core.symlinks=false` 时会把 `clang-cl.exe` 等别名写成文本，配置会失败；以下设置只作用于子 PowerShell 和它启动的 Git 进程。首次使用 `$mode = 'new'`，这会新建 `window-src`。如果同一 `window-src` 已初始化但同步没跑完，把 `$mode` 改成 `'resume'` 后从同一上级目录重跑。脚本跳过初始化，`repo sync` 更新所跟随的清单并继续同步；不删源码。这里需要 ModAVD `main` 中修正后的 `window.xml`，其中官方 `main` 只是提示，`repohooks` 仍锁定到[原提交](https://android.googlesource.com/platform/tools/repohooks/+/ee593394dd36395f0f9433b738abf1859e92193d)。

```powershell
$mode = 'new'
$modavd = (Resolve-Path -LiteralPath '.\ModAVD' -ErrorAction Stop).Path
$src = Join-Path $PWD.Path 'window-src'

pwsh -NoProfile -Command {
    param([string]$src, [string]$modavd, [ValidateSet('new','resume')][string]$mode)
    $ErrorActionPreference = 'Stop'
    if ($PSVersionTable.PSVersion -lt [version]'7.2') {
        throw 'PowerShell 7.2 or newer is required'
    }
    $gitOutput = git --version
    $gitVersion = [regex]::Match([string]$gitOutput, '^git version (\d+\.\d+(?:\.\d+)?)')
    if ($LASTEXITCODE -ne 0 -or -not $gitVersion.Success -or
        [version]$gitVersion.Groups[1].Value -lt [version]'2.31') {
        throw 'Git 2.31 or newer is required'
    }

    $n = [int]$env:GIT_CONFIG_COUNT
    Set-Item "Env:GIT_CONFIG_KEY_$n" 'core.symlinks'
    Set-Item "Env:GIT_CONFIG_VALUE_$n" 'true'
    $env:GIT_CONFIG_COUNT = ($n + 1).ToString()

    if ($mode -eq 'new') { New-Item -ItemType Directory -Path $src | Out-Null }
    Set-Location -LiteralPath $src
    if ($mode -eq 'new') {
        repo init -u https://github.com/ModAVD/ModAVD -b main -m manifests/window.xml --depth=1
        if ($LASTEXITCODE -ne 0) { throw 'repo init failed' }
    }
    if (-not (Test-Path -LiteralPath '.repo/manifest.xml' -PathType Leaf)) {
        throw 'Resume requires the same initialized window checkout'
    }

    repo sync -c -j4 --no-tags --no-clone-bundle
    if ($LASTEXITCODE -ne 0) { throw 'repo sync failed; keep the directory and inspect the failing project' }

    [xml]$manifest = Get-Content -LiteralPath '.repo/manifests/manifests/window.xml' -Raw
    $projects = @($manifest.SelectNodes('/manifest/project'))
    if ($projects.Count -ne 53) { throw 'Unexpected project count in the window manifest' }
    foreach ($p in $projects) {
        $path = $p.GetAttribute('path')
        if (-not $path) { $path = $p.GetAttribute('name') }
        if (-not (Test-Path -LiteralPath (Join-Path $path '.git'))) { throw "Missing checkout: $path" }
        $rev = $p.GetAttribute('revision')
        if ($rev -match '^[0-9a-f]{40}$') {
            $expected = $rev
        } elseif ($p.GetAttribute('remote') -eq 'modavd' -and $rev -eq 'release/0.53') {
            $expected = git -C $path rev-parse --verify "refs/remotes/modavd/$rev^{commit}"
            if ($LASTEXITCODE -ne 0) { throw "Missing fetched release ref: $path" }
        } else {
            throw "Unexpected manifest revision: $path"
        }
        $head = git -C $path rev-parse --verify HEAD
        if ($LASTEXITCODE -ne 0 -or $head -ne $expected) { throw "HEAD mismatch: $path" }
    }
    Write-Host "Verified $($projects.Count) project HEADs"
    & "$modavd/tools/build/window-sparse.ps1" -Root $src

    $clang = (Get-Content 'external/qemu/android/build/toolchains.json' -Raw | ConvertFrom-Json).clang
    $bin = (Resolve-Path -LiteralPath "prebuilts/clang/host/windows-x86/$clang/bin").Path
    foreach ($exe in 'clang-cl.exe', 'lld-link.exe', 'llvm-lib.exe') {
        $link = Get-Item -LiteralPath (Join-Path $bin $exe) -Force
        if ($link.LinkType -ne 'SymbolicLink' -or -not $link.ResolveLinkTarget($true).Exists) {
            throw "$exe is not a native symlink to an existing tool"
        }
    }
} -args @($src, $modavd, $mode)
if ($LASTEXITCODE -ne 0) { throw 'Window checkout failed; stop before configuring' }
```

同步完成后核对 53 个工作区的 HEAD（逐项比清单 SHA，三个组织项目比本次同步取到的 `release/0.53` 引用），包含 Windows 专用的五项。全部匹配才会稀疏检出；别的项目同步失败不要跳过。

`window-sparse.ps1` 只改这三个项目自己的稀疏检出设置（git 非 cone 模式），`repo sync` 之后还在：

- Qt：根目录的文件、`deps\`、`windows_msvc-x86_64\`（约 3.2 GB，完整约 16.8 GB）；
- common：去掉各库下的 `linux*`、`darwin*` 子目录（约 0.8 GB，完整约 9.1 GB）；
- clang：根目录的文件、`toolchain-prebuilts\` 和 `external/qemu/android/build/toolchains.json` 指定的版本（约 0.9 GB，完整约 4.8 GB）。

已有的完整检出也可以原地变成精简检出：在 `.repo\local_manifests\` 里用 `<remove-project>` 去掉上面那几个项目（`repo sync` 就不会拉回来），删掉它们的工作区和 `.repo\projects`、`.repo\project-objects` 里对应的目录，再跑 `window-sparse.ps1`。精简检出只能编窗口：`-WindowOnly` 的源码快照把没有的项目记成 `omitted`，不会给它们编一个提交号；完整构建（不带 `-WindowOnly`）的快照在精简检出里第一步就停，不会白编一个多小时的经典引擎。

**按 `window.xml` 新拉的检出只给开发者自己编着试，发版用的 `-WindowOnly` 在它上面跑不通。** qemu、gfxstream、crashpad 取的是组织仓库回放出来的 `release/0.53`（`depth=1`），提交号和 `sdk-0.53.0` 的 `build-info.json` 里记的原始 `mas/*` 头不同，`window-snapshot` 要求新头建在经典构建头之上，这一步就会停；导出补丁也拿不到基准提交。发版要在保留 `mas/*` 历史的维护者源码树上原地精简（上一段）。

## 要装的东西

- Visual Studio 2022 Build Tools（`toolchains.json` 要求 17 以上）：「使用 C++ 的桌面开发」，含 MSVC v143（0.53.0 用的是 14.44）、C++ ATL（链接要 `atls.lib`）；DIA SDK 随 Build Tools 带。
- Windows SDK 10.0.26100。
- Python 3.12（`cmake.py` 和 CMake 用 PATH 里的；`build-sdk.ps1` 按 `-Python`、`MODAVD_PYTHON`、本机配置 `Python` 找）。
- Git 2.31 以上、repo、PowerShell 7.2 以上。
- 编译器 clang（`clang-r596125`）、CMake、ninja 都在源码树的 `prebuilts\` 里，不用另装。
- 底子 SDK：维护者用 `<EmuSrc>\sdk-0.53.0`（带 `build-info.json`）。只想自己编来试的开发者，用装好的 ModAVD 0.53.0 及以后版本根目录下的 `sdk\emulator` 做运行环境（见下）。

## 只编窗口

发版用（维护者）：

```powershell
pwsh -NoProfile -File tools/build/build-sdk.ps1 -WindowOnly -Version 0.54.0 -WhatIf
```

去掉 `-WhatIf` 才会实际编。`-Build` 不用给，取底子 SDK 的构建号（给了就要一样）；`-BaseSdk` 默认本机配置 `WindowBaseSdk`，再是 `<EmuSrc>\sdk-0.53.0`；`-MinFreeGB` 默认 30。步骤：

1. `release_tools.py window-snapshot` 取源码快照：底子 SDK 的 `build-info.json` 原样（它描述沿用的经典引擎），加上 `window_build`（版本、精简检出的清单、比经典构建头前进了的仓库各一组 `window/<仓库>/<版本>` 补丁）。新头要建在经典构建头之上，否则停。
2. `cmake.py` 只配置（编译、打包等任务都关掉），`fishtank.py build` 用源码树自己的编译环境跑 `cmake --build objs --target fishtank` 和 `cmake --install objs --component fishtank`。
3. 再取一次快照，和编之前的比，源码变了就停。
4. 复制底子 SDK 的 `emulator\` 到 `sdk-0.53.0-w<版本>\emulator\`，`fishtank.py install --require-same-dlls` 换上新 exe 并比 DLL。
5. 写 `build-info.json`（带 `fishtank.exe` 的哈希），放执行桥载荷（同普通构建）。

开发者自己编来试（不发版、不要快照）：在上面检出成功的 PowerShell 会话里继续，使用同一份 `$src` 和 `$modavd`。必须关闭 `clean` 和 `removeleftover`；`clean` 默认会删掉整个 `--out`（这里是增量构建缓存）。

```powershell
$objs = Join-Path $src 'objs'
Set-Location -LiteralPath (Join-Path $src 'external/qemu')
python android/build/python/cmake.py --out $objs --task-disable clean --task-disable removeleftover --task-disable compile --task-disable distribution --task-disable prebuilts --task-disable ctest --task-disable emugentest --task-disable genentriestest --task-disable coveragereport --task-disable packagesamples --task-disable zipintegrationtests --task-disable integrationtest
if ($LASTEXITCODE -ne 0) { throw 'Fishtank configure failed' }
python "$modavd/tools/build/fishtank.py" build --aosp $src --objs $objs
if ($LASTEXITCODE -ne 0) { throw 'Fishtank build failed' }
```

组件装到 `$objs\distribution-fishtank\fishtank\`。如需另测能否换用已经安装的 SDK，可在 `sdk\emulator` **副本**上运行 `fishtank.py install --objs $objs --engine <副本路径> --require-same-dlls`；它会检查 DLL 并覆盖目标的 `fishtank.exe`。不要对正在用的 SDK 跑。上面的干净构建实测止于组件安装，没有做这一步。

## 完整构建（经典引擎本体）

```powershell
pwsh -NoProfile -File tools/build/build-sdk.ps1 -Build 0.42 -WhatIf
```

要完整检出。参数和步骤见 [tools/pubrel/README.md](../pubrel/README.md)「构建」。0.54 起正常不再走这条。

## 独立 Fishtank 归档（E33）

出独立 Windows 窗口包时，用 [`window-source-lock.json`](window-source-lock.json) 记录的确切公开 ModAVD 清单提交，
新建短路径检出；不要复制经典 SDK 或现成的 `objs`。按上文精简构建只做配置并运行 `fishtank.py build`，
不运行把 EXE 复制到经典 SDK 的 `install`。Windows 上要让 Git 取出真正的工具别名符号链接（仅对检出进程设
`core.symlinks=true`，配置前核实），并纳入锁定的 Windows 项目。按锁定清单的 repohooks 分支提示取仓库，不改清单、不换提交。

```powershell
python -I tools/build/package-window.py --source <精简根> --install <精简根>/objs/distribution-fishtank/fishtank --licenses <窗口许可目录> --output <新输出目录> --version <登记的发版版本> --toolchain "<实际工具链>" --protocol "<已核实协议>"
```

出包脚本核清单和锁中每个干净的公开项目头（包含原来指向组织分支的三个头），检查窗口 EXE 的直接 DLL，
并检查**完整**的安装文件集，含 Qt WebEngine 的两处资源。ZIP 使用发版校验要求的 Windows 文件名。许可目录
要有窗口专用的 `NOTICE.txt`、`NOTICE.csv`，Qt 对应的 `LGPL-3.0.txt`、`GPL-3.0.txt` 全文，及锁定 QEMU
检出 `external/qemu/COPYING` 的全文（作 `GPL-2.0.txt`），以及适用的第三方许可文本。附 QEMU 的 GPL-2.0
不改变 Fishtank 自有 Apache-2.0 源文件的许可。产出 ZIP 和 schema 1 清单，记 ZIP 和逐文件的大小、SHA-256；ZIP 另含
**构建输入**锁表。多件、漏件或路径不安全都会停止。出包器核生效清单和 Repo 同步项目清单，只允许锁定的
项目集合。NOTICE.csv 的「Binaries using the license」列须逐个列出 Qt DLL 和 lib64/qt/ 的文件，
而不是只在其他列提到。保留本轮精简检出供发版离线核 Git 对象。

发版预检另核配套源码：八份 Qt 6.5.3 官方 tarball 必须和 0.53.0 的公开校验和一致，归档锁必须对上
登记过的公开源码。源码 ZIP 会附项目锁表及 `SOURCES.txt` 的独立窗口段落。这是沿用已有的源码包做法，
不声称还原 Qt 的 Windows CI 输入。发版工具离线核本机基准文件，镜像链接用于取得源码、不是联网校验。正式包
使用审核过的窗口专用许可。经典引擎和更新器不变。

### 新版本换锁

1. 由维护者把本版窗口补丁从公开基准回放到 ModAVDQemu 的 `release/<版本>` 分支，并推送可公开取得的提交。若 gfxstream 或 Crashpad 本版也有改动，同样回放到各自的公开源码仓库。
2. 在 `patches/series.json`、`patches/BASE.md` 和补丁目录登记 `window/qemu/<版本>`；本版改动过的 gfxstream、Crashpad 分别登记 `window/gfxstream/<版本>`、`window/crashpad/<版本>`。
3. 更新 `window-source-lock.json` 的 `release_version`、各项目的 `commit`、`tree`、`patch_group`，以及确有变化时的公开 `manifest_commit`、`manifest_sha256` 和 `qemu_copying_sha256`。若 gfxstream 或 Crashpad 本版无新补丁，保留以前已登记的组和树，显式填写 `"reuse": {"from_release": "0.53.0", "no_new_patches": true}`（版本填实际沿用值）。工具核来源版本比本版早、补丁组属于该版本、登记树等于锁定提交的树。同仓库从来源版本之后到本版有新组，就不能标记沿用。
4. 按锁重新检出一个精简树，以 `repo init -m manifests/window.xml` 选清单，确保本机有全部锁定的 Git 对象。不要复用带 `local_manifests` 的 AOSP 工作树或旧 `objs`。用这次检出重新编，再用 `package-window.py --source <精简根> --version <版本>` 及上述其余参数出归档。遇到缺对象按提示重取明确的锁定提交，不另选修订、不关闭检查。
5. 发版同时带本版归档和清单、明确的 `-Version` 及指向这次保留检出的 `-WindowSource`。不可给旧版归档只改标签；原样沿用见下一节。

### 沿用已发布的窗口（不换锁）

窗口没有任何改动时，可以不重编、不换锁，把版本 W 已发布的窗口原样放进更新的版本 V：给发版链或 `release.ps1` 同一份 W 的归档、清单和 `-WindowSource`，再加 `-WindowReusePackage <本机的 ModAVD-W-win-x64.zip>`（W 正式发布的整包）。工具核对：归档是为比 V 早的 W 编的；`vW` 是已发布的 tag，这个 ZIP 的 SHA-256 等于该 tag 下 `release/W.SHA256SUMS.txt` 记的值，ZIP 里 `modavd-manifest.json` 的窗口项和 `sdk/emulator/window/` 各文件与这份归档逐个一致；`window-source-lock.json`（`release_version` 仍是 W）、`manifests/window.xml`、`window-runtime-files.txt`、全部 `window/` 补丁组和锁里点名的补丁组（含 `series.json` 条目）与 `vW` 完全相同；W 之后、V 之前发布的版本没有换过窗口锁，`BASE.md` 也没有更新的窗口行。任何一条不满足，或者给了 `-RequireRebuiltEngine`，都要按上一节换锁重编。沿用不新增补丁组、`BASE.md` 行、窗口源码分支或 tag；整包 `modavd-manifest.json` 的 `window` 项多一个 `reuse` 标记，源码包 `SOURCES.txt` 写明窗口沿用自 `vW`。
