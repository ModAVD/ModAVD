#requires -Version 7.0
[CmdletBinding(SupportsShouldProcess)]
param(
    # 构建号：0.42 起写这次重编对应的版本号 0.N（也收 0.N.0），产物 sdk-0.N.0、Pkg.BuildId=0.N.0；
    # 旧写法 masN（sdk-masN、Pkg.BuildId=mas-N）只留给重编 mas41 及更早的历史构建。
    # -WindowOnly 时可以不给：取底子 SDK 的构建号（给了就要和它一样）。
    [ValidatePattern('^(mas[1-9][0-9]*|(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(\.0)?)$')][string]$Build,
    # 没给的路径从本机配置取（tools\local.ps1，键名见 tools\local.example.psd1），配置里也没有就报错。
    # AOSP 模拟器源码树（EmuSrc）；产物装到它下面的 sdk-<Build>
    [string]$EmuSrc,
    [ValidateRange(1,16)][int]$Jobs = 12,
    # 默认取环境变量 MODAVD_PYTHON、本机配置 Python，都没有就是 PATH 里的 python
    [string]$Python,
    # 默认 <TempRoot>\build-sdk
    [string]$LogRoot,
    # 编之前要求源码树所在的盘至少空出多少 GiB（MinFreeGB；都没有就是 120，-WindowOnly 是 30）
    [int]$MinFreeGB,
    # arm64 执行桥的三个载荷文件（tools\gate\）：一个已冻结的目录，里面就是那三个文件（启动预读的 modavd-prefetch
    # 在里面就一起用，不在就按 stage-payload.ps1 的 -Prefetch 规矩找）。
    # 不给就用 stage-payload.ps1 的默认产物位置。它们不是 AOSP 构建产物，所以编完单独放进 SDK 树。
    [string]$GatePayload,
    # 只编窗口程序（ModAVD#576，0.54 起）：经典引擎本体不重编，沿用 -BaseSdk 的，只配置、只编只装 fishtank 一个目标，
    # 复制 -BaseSdk 成 sdk-<构建号>-w<Version>，换上新的 fishtank.exe（Pkg.BuildId 不变），它导入的 DLL 要和底子的是同一份代码（除链接时间戳外逐字节相同）。
    [switch]$WindowOnly,
    # -WindowOnly 的底子 SDK（要有 emulator\ 和 build-info.json）；默认本机配置 WindowBaseSdk，再是 <EmuSrc>\sdk-0.53.0
    [string]$BaseSdk,
    # -WindowOnly 必给：窗口程序这次是为哪个版本编的（X.Y.Z，发版的整包版本）
    [ValidatePattern('^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$')][string]$Version
)
$ErrorActionPreference = 'Stop'
[cultureinfo]::CurrentCulture = [cultureinfo]::InvariantCulture
[cultureinfo]::CurrentUICulture = [cultureinfo]::InvariantCulture
$PSNativeCommandUseErrorActionPreference = $false
. (Join-Path $PSScriptRoot '..\local.ps1')
$EmuSrc = Use-Local EmuSrc $EmuSrc '-EmuSrc'
if (-not $LogRoot) { $LogRoot = Join-Path (Use-Local TempRoot $null '-LogRoot') 'build-sdk' }
if (-not $Python) { $Python = $env:MODAVD_PYTHON }
if (-not $Python) { $Python = Use-Local Python $null '-Python' -Optional }
if (-not $Python) { $Python = 'python' }
if (-not $MinFreeGB) { $MinFreeGB = [int](Use-Local MinFreeGB $null '-MinFreeGB' -Optional) }
if (-not $MinFreeGB) { $MinFreeGB = if ($WindowOnly) { 30 } else { 120 } }
$sourceRoot = [IO.Path]::GetFullPath($EmuSrc)
$helper = Join-Path $PSScriptRoot '..\pubrel\release_tools.py'
$fishtank = Join-Path $PSScriptRoot 'fishtank.py'
if ($WindowOnly) {
    if (-not $Version) { throw '-WindowOnly 要给 -Version（窗口程序为哪个版本编的） / -WindowOnly needs -Version' }
    if (-not $BaseSdk) { $BaseSdk = Use-Local WindowBaseSdk $null '-BaseSdk' -Optional }
    if (-not $BaseSdk) { $BaseSdk = Join-Path $sourceRoot 'sdk-0.53.0' }
    $BaseSdk = [IO.Path]::GetFullPath($BaseSdk)
    $baseInfo = Join-Path $BaseSdk 'build-info.json'
    foreach ($need in @((Join-Path $BaseSdk 'emulator\source.properties'), $baseInfo)) {
        if (-not (Test-Path -LiteralPath $need -PathType Leaf)) { throw "底子 SDK 缺 / the base SDK lacks $need（-BaseSdk）" }
    }
    $baseBuild = [string](Get-Content -LiteralPath $baseInfo -Raw -Encoding utf8 | ConvertFrom-Json).build
    if (-not $Build) { $Build = $baseBuild }
} elseif ($Version -or $BaseSdk) { throw '-Version、-BaseSdk 只和 -WindowOnly 一起用 / -Version and -BaseSdk go with -WindowOnly' }
if (-not $Build) { throw '要给 -Build / -Build is required' }
# 0.42 / 0.42.0 是同一个构建：一律写成三段，和 release_tools.py 的 normalize_build 一致（新写法从 0.42 起）
if ($Build -match '^(\d+)\.(\d+)(\.0)?$') {
    $Build = "$([int]$Matches[1]).$([int]$Matches[2]).0"
    if ([int]$Matches[1] -eq 0 -and [int]$Matches[2] -le 41) { throw "0.41 及以前的构建号写 masN / Builds up to 0.41 are written masN: $Build" }
} elseif ([int]$Build.Substring(3) -gt 41) { throw "mas41 以后的构建号写 0.N（比如 -Build 0.42） / Builds after mas41 are written 0.N (for example -Build 0.42): $Build" }
if ($WindowOnly -and $Build -ne $baseBuild) { throw "-Build $Build 和底子 SDK 的构建号 $baseBuild 不同：只编窗口时经典引擎沿用底子的 / -Build differs from the base SDK's build" }
$buildId = if ($Build.StartsWith('mas')) { "mas-$($Build.Substring(3))" } else { $Build }
$target = Join-Path $sourceRoot $(if ($WindowOnly) { "sdk-$Build-w$Version" } else { "sdk-$Build" })
if (Test-Path -LiteralPath $target) { throw "目标已存在，拒绝覆盖 / Target already exists, refusing to overwrite: $target" }
$qemu = Join-Path $sourceRoot 'external\qemu'
$distribution = Join-Path $sourceRoot 'objs\distribution\emulator'
$logDir = Join-Path $LogRoot ("$(if ($WindowOnly) { "w$Version" } else { $Build })-" + (Get-Date -Format 'yyyyMMdd-HHmmss'))
$snapshot = Join-Path $logDir 'build-info.json'
$disabled = @('clean', 'removeleftover', 'prebuilts', 'ctest', 'emugentest', 'genentriestest',
    'coveragereport', 'packagesamples', 'zipintegrationtests', 'integrationtest')
# 只编窗口：cmake.py 只做配置，编译和打 dist 的任务也关掉，编、装 fishtank 由 fishtank.py build 做
if ($WindowOnly) { $disabled += @('compile', 'distribution') }
$buildArgs = @('android\build\python\cmake.py', '--out', (Join-Path $sourceRoot 'objs'), '--dist', (Join-Path $sourceRoot 'dist'))
foreach ($task in $disabled) { $buildArgs += @('--task-disable', $task) }
$stageGate = Join-Path $PSScriptRoot '..\gate\stage-payload.ps1'
# 用哈希表展开：数组展开时 '-Payload' 只是一个普通字符串，会按位置绑到 -Sdk 或 -Payload 上
$gateArgs = if ($GatePayload) { @{ Payload = $GatePayload } } else { @{} }
Write-Host "并行上限：$Jobs；工作目录：$qemu"
if ($WindowOnly) {
    Write-Host "只编窗口程序 $Version：经典引擎沿用 $BaseSdk（构建 $Build）"
    Write-Host "$Python -I -X utf8 $helper window-snapshot --base-snapshot $baseInfo --emu-src $sourceRoot --version $Version --snapshot $logDir\window-before.json"
    Write-Host "CMAKE_BUILD_PARALLEL_LEVEL=$Jobs"
    Write-Host "$Python $($buildArgs -join ' ')（只配置）"
    Write-Host "$Python -I -X utf8 $fishtank build --aosp $sourceRoot --objs $(Join-Path $sourceRoot 'objs')（只编、只装 fishtank）"
    Write-Host "robocopy $BaseSdk\emulator $target\emulator /E /COPY:DAT /DCOPY:DAT /R:1 /W:1 /XJ"
    Write-Host "$Python -I -X utf8 $fishtank install --objs $(Join-Path $sourceRoot 'objs') --engine $(Join-Path $target 'emulator') --require-same-dlls（换 fishtank.exe，导入的 DLL 要和底子的是同一份代码）"
    Write-Host "Pkg.BuildId 保持 $buildId；记录 $target\build-info.json（底子的经典记录 + window_build）"
} else {
    Write-Host "$Python -I -X utf8 $helper snapshot --build $Build --emu-src $sourceRoot --snapshot $snapshot"
    Write-Host "CMAKE_BUILD_PARALLEL_LEVEL=$Jobs"
    Write-Host "$Python $($buildArgs -join ' ')"
    Write-Host "robocopy $distribution $target\emulator /E /COPY:DAT /DCOPY:DAT /R:1 /W:1 /XJ"
    Write-Host "$Python -I -X utf8 $fishtank install --objs $(Join-Path $sourceRoot 'objs') --engine $(Join-Path $target 'emulator')（放窗口程序 fishtank.exe 并检查依赖）"
    Write-Host "写 $target\emulator\source.properties：Pkg.BuildId=$buildId"
}
Write-Host "放 arm64 执行桥载荷：$stageGate -Sdk $target$(if ($GatePayload) { " -Payload $GatePayload" })"
Write-Host "保存源码提交快照：$target\build-info.json；日志：$logDir"
# 载荷核对只读，放在 ShouldProcess 之前：-WhatIf 也要验一遍，免得编一个多小时之后才发现
# 载荷没编或哈希没重新固定。对不上就直接 throw（见 tools\gate\README.md）。
& $stageGate -CheckOnly @gateArgs
if (-not $PSCmdlet.ShouldProcess($target, $(if ($WindowOnly) { '只编窗口程序并在底子 SDK 的副本上换上它' } else { '增量编译并安装独立 SDK' }))) { return }
# 源码树可能是目录联接：看它真正所在的那个盘
$real = (Get-Item -LiteralPath $sourceRoot).ResolveLinkTarget($true)
$drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($(if ($real) { $real.FullName } else { $sourceRoot })))
if ($drive.AvailableFreeSpace -lt $MinFreeGB * 1GB) { throw "$($drive.Name) 至少需 $MinFreeGB GiB 可用空间（-MinFreeGB），现在 $([int]($drive.AvailableFreeSpace / 1GB)) GiB / $($drive.Name) needs at least $MinFreeGB GiB free (-MinFreeGB), now $([int]($drive.AvailableFreeSpace / 1GB)) GiB" }
New-Item -ItemType Directory -Path $logDir | Out-Null
$windowArgs = @('window-snapshot', '--base-snapshot', $baseInfo, '--emu-src', $sourceRoot, '--version', $Version)
if ($WindowOnly) {
    & $Python -I -X utf8 $helper @windowArgs --snapshot (Join-Path $logDir 'window-before.json')
    if ($LASTEXITCODE) { throw '读取窗口程序的源码提交快照失败 / Failed to read the window source snapshot' }
} else {
    & $Python -I -X utf8 $helper snapshot --build $Build --emu-src $sourceRoot --snapshot $snapshot
    if ($LASTEXITCODE) { throw '读取源码提交快照失败 / Failed to read the source commit snapshot' }
}
$oldUtf8 = $env:PYTHONUTF8
$oldParallel = $env:CMAKE_BUILD_PARALLEL_LEVEL
$oldPath = $env:PATH
$oldNinja = $env:NINJA_STATUS
try {
    $env:PYTHONUTF8 = '1'
    $env:CMAKE_BUILD_PARALLEL_LEVEL = [string]$Jobs
    $env:PATH = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer;$env:PATH"
    $env:NINJA_STATUS = '[%f/%t] '
    Push-Location $qemu
    try {
        & $Python @buildArgs *>&1 | Tee-Object -FilePath (Join-Path $logDir 'build.log')
        if ($LASTEXITCODE) { throw "编译失败，退出码 $LASTEXITCODE；见 $logDir\build.log / Build failed, exit code $LASTEXITCODE; see $logDir\build.log" }
        if ($WindowOnly) {
            & $Python -I -X utf8 $fishtank build --aosp $sourceRoot --objs (Join-Path $sourceRoot 'objs') *>&1 | Tee-Object -FilePath (Join-Path $logDir 'fishtank.log')
            if ($LASTEXITCODE) { throw "编 fishtank 失败，退出码 $LASTEXITCODE；见 $logDir\fishtank.log / Building fishtank failed; see $logDir\fishtank.log" }
        }
    } finally { Pop-Location }
    if ($WindowOnly) {
        # 编译期间源码不能变：再取一次，和编之前的比（fishtank 的记录还没加）
        & $Python -I -X utf8 $helper @windowArgs --compare (Join-Path $logDir 'window-before.json') --snapshot (Join-Path $logDir 'window-after.json')
        if ($LASTEXITCODE) { throw '编译期间源码改变；拒绝标记 SDK / The source changed during the build; refusing to mark the SDK' }
        if (Test-Path -LiteralPath $target) { throw "编译期间目标已被创建 / The target was created during the build: $target" }
        New-Item -ItemType Directory -Path $target | Out-Null
        & robocopy (Join-Path $BaseSdk 'emulator') (Join-Path $target 'emulator') /E /COPY:DAT /DCOPY:DAT /R:1 /W:1 /XJ /NP /NFL /NDL
        if ($LASTEXITCODE -ge 8) { throw "robocopy 失败，退出码 $LASTEXITCODE；保留目标以便排查 / robocopy failed, exit code $LASTEXITCODE; the target is kept for inspection" }
        # 只换 fishtank.exe：它导入的每个非系统 DLL 都要和底子引擎里的是同一份代码（除链接时间戳外逐字节相同；新 exe 是对着这些 DLL 编的），不同就停
        & $Python -I -X utf8 $fishtank install --objs (Join-Path $sourceRoot 'objs') --engine (Join-Path $target 'emulator') --require-same-dlls
        if ($LASTEXITCODE) { throw "换窗口程序 fishtank.exe 或 DLL 一致性检查失败；保留目标以便排查 / Failed to install fishtank.exe or the DLL identity check failed; the target is kept for inspection" }
        & $Python -I -X utf8 $helper @windowArgs --compare (Join-Path $logDir 'window-before.json') --fishtank (Join-Path $target 'emulator\fishtank.exe') --snapshot (Join-Path $target 'build-info.json')
        if ($LASTEXITCODE) { throw '写窗口程序的源码记录失败 / Failed to record the window build' }
        & $stageGate -Sdk $target @gateArgs
        Write-Host "SDK 完成（只换了窗口程序，经典引擎沿用 $Build）：$target"
        return
    }
    if (-not (Test-Path -LiteralPath (Join-Path $distribution 'emulator.exe'))) { throw "缺少构建产物 / Build output is missing: $distribution" }
    # Capture again to detect changed commits/files during the long build, before labeling any binary.
    $after = Join-Path $logDir 'build-info-after.json'
    & $Python -I -X utf8 $helper snapshot --build $Build --emu-src $sourceRoot --snapshot $after
    if ($LASTEXITCODE -or (Get-FileHash $snapshot).Hash -ne (Get-FileHash $after).Hash) { throw '编译期间源码改变；拒绝标记 SDK / The source changed during the build; refusing to mark the SDK' }
    if (Test-Path -LiteralPath $target) { throw "编译期间目标已被创建 / The target was created during the build: $target" }
    New-Item -ItemType Directory -Path $target | Out-Null
    & robocopy $distribution (Join-Path $target 'emulator') /E /COPY:DAT /DCOPY:DAT /R:1 /W:1 /XJ /NP /NFL /NDL
    if ($LASTEXITCODE -ge 8) { throw "robocopy 失败，退出码 $LASTEXITCODE；保留目标以便排查 / robocopy failed, exit code $LASTEXITCODE; the target is kept for inspection" }
    # 经典引擎的窗口程序：只放 fishtank.exe，Qt 和运行时库用引擎目录里已有的那一份。放完读导入表，
    # 非系统库要在 emulator 根、lib64、lib64\qt\lib 里找得到（见 fishtank.py）。
    & $Python -I -X utf8 $fishtank install --objs (Join-Path $sourceRoot 'objs') --engine (Join-Path $target 'emulator')
    if ($LASTEXITCODE) { throw "放置窗口程序 fishtank.exe 或依赖检查失败；保留目标以便排查 / Failed to install fishtank.exe or check its dependencies; the target is kept for inspection" }
    $props = Join-Path $target 'emulator\source.properties'
    $text = [IO.File]::ReadAllText($props)
    $id = "Pkg.BuildId=$buildId"
    if ($text -match '(?m)^Pkg\.BuildId=.*$') { $text = [regex]::Replace($text, '(?m)^Pkg\.BuildId=[^\r\n]*', $id) }
    else { $text = $text.TrimEnd() + "`r`n$id`r`n" }
    [IO.File]::WriteAllText($props, $text, [Text.UTF8Encoding]::new($false))
    # arm64 执行桥的三个载荷文件和启动预读的客体程序（emulator\resources\modavd\）。不是 AOSP 产物，所以在这里单独放进去。
    # 发版 assemble 对 config\sdk-inventory.csv 是全等判定，少一个就停，所以漏了不会静默发出去。
    & $stageGate -Sdk $target @gateArgs
    Copy-Item -LiteralPath $snapshot -Destination (Join-Path $target 'build-info.json')
    Write-Host "SDK 完成：$target"
} finally {
    $env:PYTHONUTF8 = $oldUtf8
    $env:CMAKE_BUILD_PARALLEL_LEVEL = $oldParallel
    $env:PATH = $oldPath
    $env:NINJA_STATUS = $oldNinja
}
