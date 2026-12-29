# 编窗口程序

**简体中文** | [English](README.en.md)

<!-- README.md 和 README.en.md 逐节对应：改了其中一份，请在同一个 PR 里把另一份也改了。 -->

新引擎的窗口程序 `fishtank.exe` 从 AOSP 模拟器的 `emu-main-dev` 源码树编出，和新引擎本体分开。这里的脚本检出精简源码、编出窗口、打成独立归档，发版时把归档和新引擎一起组进整包。新引擎本体的构建在 [`next/`](next/README.md)。

| 文件 | 做什么 |
| --- | --- |
| `window-sparse.ps1` | 精简检出：Qt、common、clang 三个预编译项目只检出 Windows 要的部分 |
| `fishtank.py` | `build` 子命令只编、只装 `fishtank` 一个目标；`install` 子命令把 `fishtank.exe` 放进一份 SDK 并检查它导入的 DLL |
| `framegen.py`、`framegen-sdk.json` | 补帧和超分用的三家 SDK：下载、核对、只取头文件；编完检查三个后端都在 |
| `package-window.py` | 把编好的窗口打成独立归档，核对源码锁、文件清单和许可证 |
| `window-source-lock.json` | 这一版窗口用的全部源码仓库和提交 |
| `window-runtime-files.txt` | 归档里必须有的文件 |
| `build-sdk.ps1` | 经典引擎的旧构建脚本，[已停用](#经典引擎已停用) |
| `test_fishtank.py`、`test_framegen.py`、`test_package_window.py` | 离线测试（CI 跑） |

发版时怎么用归档见 [tools/pubrel/README.md](../pubrel/README.md)「组装和核验」。整包版本号怎么定见 [RELEASING.md](../../RELEASING.md)「整包版本号」。

## 要装的东西

- Visual Studio 2022 Build Tools（`toolchains.json` 要求 17 以上）：「使用 C++ 的桌面开发」，含 MSVC v143、C++ ATL（链接要 `atls.lib`）；DIA SDK 随 Build Tools 带。
- Windows SDK 10.0.26100。
- Python 3.12（`cmake.py` 和 CMake 用 PATH 里的）。
- [Git 2.31 以上](https://git-scm.com/docs/git-config/2.31.0#Documentation/git-config.txt-GITCONFIGCOUNT)、repo、[PowerShell 7.2 以上](https://learn.microsoft.com/en-us/powershell/scripting/whats-new/what-s-new-in-powershell-72)。用 `git --version` 和 `$PSVersionTable.PSVersion` 查看。
- 编译器 clang、CMake、ninja 都在源码树的 `prebuilts\` 里，不用另装。

## 精简源码检出

精简清单 [`manifests/window.xml`](../../manifests/window.xml) 只留编窗口和 CMake 配置要读的项目。打好补丁的源码直接取自组织仓库，不用自己回放：[ModAVDQemu](https://github.com/ModAVD/ModAVDQemu) 钉在本版窗口的提交，[ModAVDGfxstream](https://github.com/ModAVD/ModAVDGfxstream) 和 [ModAVDCrashpad](https://github.com/ModAVD/ModAVDCrashpad) 用 `release/0.53` 分支。

一次从零编译的用量和用时（2026-12-18，Windows x64 Release，同步 4 个 worker，构建 4 个 jobs）：

| 阶段 | 只编窗口的实测 |
| --- | ---: |
| 新检出保留的 Git 对象包 | 8.38 GiB |
| 源码工作树（不含 `.repo`、`objs`） | 稀疏前 32.88 GiB，稀疏后 7.17 GiB |
| 单独 CMake 配置 | 44.30 秒 |
| 冷编 Fishtank 并安装组件 | 22 分 13.48 秒 |
| 只改一个 C++ 编译单元的单行注释后热编、重链并安装 | 11.16 秒 |
| 冷编 `objs`（含下行的安装目录） | 3.93 GiB |
| Fishtank 安装目录 | 170 个文件，共 335.51 MiB |

稀疏检出在同步之后做，先准备约 33 GiB 放源码工作树，`.repo` 另占约 8.5 GiB。

在开启了开发人员模式（普通进程能创建 NTFS 符号链接）的 Windows 上，从包含 `ModAVD` 克隆的上一级目录运行，路径要短。`core.symlinks=false` 时 Git 会把 `clang-cl.exe` 等别名写成文本，配置会失败；下面的脚本只给子 PowerShell 和它启动的 Git 打开这个设置。首次用 `$mode = 'new'`，新建 `window-src`。同步中断后把 `$mode` 改成 `'resume'`，从同一个上级目录重跑，脚本会接着同步，不删源码。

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

脚本同步完先核对 53 个项目的 HEAD：`gfxstream`、`crashpad` 比本次取到的 `release/0.53`，其余比清单里的提交。全部匹配才做稀疏检出；有项目同步失败时不要跳过。

`window-sparse.ps1` 只改这三个项目自己的稀疏检出设置（git 非 cone 模式），`repo sync` 之后还在：

- Qt：根目录的文件、`deps\`、`windows_msvc-x86_64\`（约 3.2 GB，完整约 16.8 GB）；
- common：去掉各库下的 `linux*`、`darwin*` 子目录（约 0.8 GB，完整约 9.1 GB）；
- clang：根目录的文件、`toolchain-prebuilts\` 和 `external/qemu/android/build/toolchains.json` 指定的版本（约 0.9 GB，完整约 4.8 GB）。

## 编译

在上面检出成功的 PowerShell 会话里继续，使用同一份 `$src` 和 `$modavd`。必须关闭 `clean` 和 `removeleftover`；`clean` 默认会删掉整个 `--out`（这里是增量构建缓存）。

```powershell
$objs = Join-Path $src 'objs'
Set-Location -LiteralPath (Join-Path $src 'external/qemu')
$framegen = @(python "$modavd/tools/build/framegen.py" prepare --out (Join-Path (Split-Path $src) 'framegen-sdk') --gfxstream '<引擎的 gfxstream 仓库>')
if ($LASTEXITCODE -ne 0) { throw 'Frame generation SDKs are not ready' }
$framegen = @($framegen | ForEach-Object { '--cmake_option'; $_ })
python android/build/python/cmake.py --out $objs --task-disable clean --task-disable removeleftover --task-disable compile --task-disable distribution --task-disable prebuilts --task-disable ctest --task-disable emugentest --task-disable genentriestest --task-disable coveragereport --task-disable packagesamples --task-disable zipintegrationtests --task-disable integrationtest @framegen
if ($LASTEXITCODE -ne 0) { throw 'Fishtank configure failed' }
python "$modavd/tools/build/fishtank.py" build --aosp $src --objs $objs
if ($LASTEXITCODE -ne 0) { throw 'Fishtank build failed' }
python "$modavd/tools/build/framegen.py" check --install (Join-Path $objs 'distribution-fishtank/fishtank')
if ($LASTEXITCODE -ne 0) { throw 'Fishtank lacks a frame generation backend' }
```

`framegen.py prepare` 取补帧和超分要用的三家 SDK（FSR、XeSS、DLSS），版本和 SHA-256 钉在 `framegen-sdk.json`，再从引擎的 gfxstream 里取出两边共用的 `capture-v4-wire.h`，然后打印四个 CMake 参数。下载的东西留在 `--out` 下的 `dl\`，删了会重新下。取不到或核对不过就停。

- `--gfxstream` 是有本版引擎 gfxstream 提交的 Git 仓库：编引擎的 `hardware/google/gfxstream`，或 [ModAVDGfxstream](https://github.com/ModAVD/ModAVDGfxstream) 的克隆。默认用 `patches/series.json` 里 `engine/gfxstream` 登记的提交；引擎补丁还没登记时，用 `--gfxstream-commit` 指定。
- 配置前把 Windows SDK 的 `bin\10.0.26100.0\x64` 加进 PATH，编着色器要里面的 `dxc.exe`。
- 少了 SDK，CMake 不报错，只是不编那个后端，所以编完要跑 `framegen.py check`。它在 `fishtank.exe` 里找每个后端加载运行库的代码；`.mdpr` 段只说明有 DLSS 的 SDK，不能当依据。
- 三家的运行库不随窗口发，由管理器从官方下载。`check` 看到安装目录里有就停。
- 窗口源码是 0.60.0 或更早的没有这些后端，跳过这几步。自己改别的地方时也可以不带 SDK 编，但这样的窗口打不了包。

组件装到 `$objs\distribution-fishtank\fishtank\`。自己改着试时，可以在装好的 `sdk\emulator` 的**副本**上运行 `fishtank.py install --objs $objs --engine <副本路径> --require-same-dlls`，它检查 DLL 并覆盖目标的 `fishtank.exe`。不要对正在用的 SDK 跑。

## 独立 Fishtank 归档

发版用的窗口归档要从锁定的源码编。[`window-source-lock.json`](window-source-lock.json) 记着公开的 ModAVD 清单提交（`manifest_commit`）和 53 个项目的提交。按那个清单提交新建一份精简检出，照上一节配置和编译，不要复用别的 SDK 或旧的 `objs`，也不要改清单、换提交。编完打包：

```powershell
python -I tools/build/package-window.py --source <精简根> --install <精简根>/objs/distribution-fishtank/fishtank --licenses <窗口许可目录> --output <新输出目录> --version <登记的发版版本> --toolchain "<实际工具链>" --protocol "<已核实协议>"
```

`package-window.py` 核对：

- 生效的清单和同步过的项目与锁完全一致，每个项目都没有本地改动，HEAD 是锁定的提交；
- 窗口 EXE 直接导入的 DLL 都在，安装目录和 `window-runtime-files.txt` 一个不多、一个不少，包括 Qt WebEngine 的两处资源；
- 窗口源码里有补帧后端时，三个后端都编进去了，目录里没有厂商的运行库（和 `framegen.py check` 相同）；
- 许可目录里有窗口专用的 `NOTICE.txt`、`NOTICE.csv`，Qt 的 `LGPL-3.0.txt`、`GPL-3.0.txt` 全文，`GPL-2.0.txt`（和锁定 QEMU 检出里的 `external/qemu/COPYING` 相同），以及适用的第三方许可文本。`NOTICE.csv` 的「Binaries using the license」列要逐个列出 Qt DLL 和 `lib64/qt/` 下的文件。依赖没变时，用 [ModAVDPrebuilts](https://github.com/ModAVD/ModAVDPrebuilts) 里上一版窗口 ZIP 的 `LICENSES` 目录，去掉里面的 `window-source-lock.json`，再把 `NOTICE.txt`、`NOTICE.csv` 里 ModAVDQemu 的提交和窗口版本改成本版的，不管原来写的是哪一版（提交看 `window-source-lock.json` 的 `external/qemu`）。打包脚本不核这两处，漏改了源码链接就是旧的。第一次带补帧后端的版本，还要把 `framegen.py prepare` 取出的 `fsr\Kits\FidelityFX\docs\license.md` 和 `streamline\license.txt` 放进许可目录，并在两份 NOTICE 里加上：这两家有代码编进了 `fishtank.exe`。

有一项不对就停。产出是 ZIP 和一份清单 JSON，清单记着 ZIP 和逐个文件的大小、SHA-256；ZIP 里带一份源码锁。

保留这份精简检出：发版时用 `-WindowSource` 指向它，发版工具离线核对里面的 Git 对象。发版还要求源码基准目录里有 0.53.0 发过的八份 Qt 6.5.3 官方源码包，并把源码锁和 `SOURCES.txt` 的窗口段落放进源码 ZIP。

### 新版本换锁

1. 由维护者把本版窗口补丁从公开基准回放到 ModAVDQemu 的 `release/<版本>` 分支，并推送可公开取得的提交。若 gfxstream 或 Crashpad 本版也有改动，同样回放到各自的公开源码仓库。
2. 在 `patches/series.json`、`patches/BASE.md` 和补丁目录登记 `window/qemu/<版本>`；本版改动过的 gfxstream、Crashpad 分别登记 `window/gfxstream/<版本>`、`window/crashpad/<版本>`。
3. 更新 `window-source-lock.json` 的 `release_version`、各项目的 `commit`、`tree`、`patch_group`，以及确有变化时的公开 `manifest_commit`、`manifest_sha256` 和 `qemu_copying_sha256`。若 gfxstream 或 Crashpad 本版无新补丁，保留以前已登记的组和树，显式填写 `"reuse": {"from_release": "0.53.0", "no_new_patches": true}`（版本填实际沿用值）。工具核来源版本比本版早、补丁组属于该版本、登记树等于锁定提交的树。同仓库从来源版本之后到本版有新组，就不能标记沿用。
4. 按锁重新检出一个精简树，以 `repo init -m manifests/window.xml` 选清单，确保本机有全部锁定的 Git 对象。不要复用带 `local_manifests` 的 AOSP 工作树或旧 `objs`。用这次检出重新编，再用 `package-window.py --source <精简根> --version <版本>` 及上述其余参数出归档。遇到缺对象按提示重取明确的锁定提交，不另选修订、不关闭检查。
5. 发版时同时给本版的归档和清单、`-Version`，以及指向这份检出的 `-WindowSource`。旧版归档不能只改版本号；原样沿用见下一节。

### 沿用已发布的窗口（不换锁）

窗口没有任何改动时，可以不重编、不换锁，把版本 W 已发布的窗口原样放进更新的版本 V：[`package-inputs.json`](../pubrel/config/package-inputs.json) 里留着 W 的窗口就行，发版链自己取 W 正式发布的整包来核对。单独跑 `release.ps1` 时，给同一份 W 的归档、清单和 `-WindowSource`，再加 `-WindowReusePackage <本机的 ModAVD-W-win-x64.zip>`。工具核对：归档是为比 V 早的 W 编的；`vW` 是已发布的 tag，这个 ZIP 的 SHA-256 等于该 tag 下 `release/W.SHA256SUMS.txt` 记的值，ZIP 里 `modavd-manifest.json` 的窗口项和 `sdk/emulator/window/` 各文件与这份归档逐个一致；`window-source-lock.json`（`release_version` 仍是 W）、`manifests/window.xml`、`window-runtime-files.txt`、全部 `window/` 补丁组和锁里点名的补丁组（含 `series.json` 条目）与 `vW` 完全相同；W 之后、V 之前发布的版本没有换过窗口锁，`BASE.md` 也没有更新的窗口行。任何一条不满足，或者给了 `-RequireRebuiltEngine`，都要按上一节换锁重编。沿用不新增补丁组、`BASE.md` 行、窗口源码分支或 tag；整包 `modavd-manifest.json` 的 `window` 项多一个 `reuse` 标记，源码包 `SOURCES.txt` 写明窗口沿用自 `vW`。

## 经典引擎（已停用）

经典引擎固定在 0.53.0，不再重编，见文档站[归档](https://modavd.github.io/archive/classic-engine)。`build-sdk.ps1` 只留给需要复现旧构建的人：它要完整的 AOSP 检出（下载约 32 GB，展开约 64 GB，`objs` 和 `dist` 再加 50 GB 以上），参数见脚本开头的说明。

```powershell
pwsh -NoProfile -File tools/build/build-sdk.ps1 -Build 0.53 -WhatIf
```

它的 `-WindowOnly` 也已停用：这样编出的 SDK 不能和独立窗口归档一起组包，发版工具会报错。
