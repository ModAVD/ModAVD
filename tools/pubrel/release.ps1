#requires -Version 7.0
[CmdletBinding()]
param(
    # emulator build: masN up to mas41, then 0.N (0.N.0 also taken), the version the emulator was built for
    # (Pkg.BuildId=0.N.0); release_tools.py refuses 0.N up to 0.41
    [Parameter(Mandatory)][ValidatePattern('^(mas[1-9][0-9]*|(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(\.0)?)$')][string]$Build,
    [string]$Sdk,
    # optional new engine (ModAVD#576): the built sdk-repo-windows-emulator-developer.zip and the
    # build-next-manifest.json next to it. Both or neither; without them the package has no engine-next.
    [string]$NextEngine,
    [string]$NextEngineManifest,
    # Offline source of ksuinit, ksud, kernelsu.ko and, when declared, manager.apk. Otherwise cache by SHA-256 under OutputRoot.
    [string]$KernelsuNextDir,
    [switch]$NoNextBridge,
    [string]$UnityRefreshDir,
    [switch]$NoUnityRefresh,
    [switch]$RequireRebuiltEngine,
    [ValidateRange(0, 999)][int]$Patch = 0,
    # public version X.Y.Z, counted on its own since 0.41 (the build is only recorded next to it); with it -Patch is
    # left out. Without it (ModAVD#341) the tools work it out from the newest ModAVD release tag: the emulator rebuilt (from 0.54 the new engine: -NextEngineManifest marked newer than the last release)
    # or -MinorReason given -> X.(Y+1).0, otherwise -> X.Y.(Z+1) (release_tools.py next-version);
    # give it only to override that. With a masN build and -Patch, 0.<N>.<Patch> as up to 0.40.
    [ValidatePattern('^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$')][string]$Version,
    # Paths not given here come from the local configuration (tools\local.ps1, keys in tools\local.example.psd1);
    # one that is in neither place stops the run. AOSP emulator source tree (EmuSrc).
    [string]$EmuSrc,
    # default <TempRoot>\pubrel
    [string]$OutputRoot,
    [string]$OutputName,
    # source baseline: unchanged source archives are reused after checking their frozen hashes (Baseline)
    [string]$Baseline,
    # Reviewed LICENSES are checked in under package/. An explicit -Package is only for local fixtures.
    [string]$Package,
    [string]$ComponentsDir,
    [string]$ComponentCache,
    [string]$ResolvedComponents,
    [switch]$RefreshComponents, # refresh this saved online selection, never an explicit/offline table
    # ModAVD release checkout: the bundled scripts (package/) are taken from its HEAD,
    # its manifests/manifest-*.xml are synced and the incoming/<topic> folders this release takes in are removed
    # (the patches and the release notes go to the output folder). Default: the checkout these tools are in.
    [string]$Repository,
    [string]$History,
    [switch]$AttachmentRelease,
    # merged incoming\<topic> held for a later release; every other merged topic must be in the new series
    [string[]]$KeepIncoming = @(),
    [switch]$RequirePlannedIncoming, # release-chain has already planned the shared changelog/issues holds
    [string]$Changelog = (Join-Path $PSScriptRoot 'config\changelog.json'),
    [string]$Snapshot,
    # privacy-private-rules.json, kept outside this repository (PrivateRules, else MODAVD_PRIVATE_RULES): the release
    # privacy scan refuses to run without it
    [string]$PrivateRules,
    # step 8 skips files that the last scan found clean and that have not changed since (same SHA-256 at the same path,
    # same scanner and rules, every exception they need still in the allowlist). The cache is local, outside the
    # repository and the output: PrivacyCache in the local configuration, else <OutputRoot>\privacy-cache.json.
    # -NoPrivacyCache scans everything. With -DraftRelease (the run that uploads) step 8 does not read the cache: it
    # scans everything and only writes the cache.
    [string]$PrivacyCache,
    [switch]$NoPrivacyCache,
    # free space required before writing, GiB (MinFreeGB; 120 when neither)
    [int]$MinFreeGB,
    [string]$Python,
    [string]$SevenZip,
    [switch]$Force,
    [switch]$DraftRelease,
    [string]$MinorReason = '',
    [string]$MajorReason = '',
    [string]$WindowArchive, [string]$WindowManifest, [string]$WindowSource,
    # the published ModAVD-<W>-win-x64.zip when the window archive was built for the earlier release W and is
    # reused unchanged (release_tools.py --window-reuse-package checks it against release/<W>.SHA256SUMS.txt at vW)
    [string]$WindowReusePackage,
    [switch]$NextOnly, [string]$NextSharedRuntime, [string]$NextSharedSources
)
$ErrorActionPreference = 'Stop'
[cultureinfo]::CurrentCulture = [cultureinfo]::InvariantCulture
[cultureinfo]::CurrentUICulture = [cultureinfo]::InvariantCulture
$PSNativeCommandUseErrorActionPreference = $false
. (Join-Path $PSScriptRoot '..\local.ps1')
if ($NextOnly -and ($Sdk -or $Snapshot -or $EmuSrc)) {
    throw '-NextOnly does not take -Sdk, -Snapshot or -EmuSrc'
}
if (-not $NextOnly -and -not $Sdk) { throw '-Sdk is required without -NextOnly' }
if (-not $NextOnly -and ($NextSharedRuntime -or $NextSharedSources)) {
    throw '-NextSharedRuntime, -NextSharedSources require -NextOnly'
}
# pwsh -File 把 `-KeepIncoming a,b` 当成一个字符串
$KeepIncoming = @($KeepIncoming | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
# 公开版本号用 -Version 给：模拟器重编（0.54 起是新引擎重编）或给了 -MinorReason 加第二位，只换窗口程序、管理器、组件加第三位；构建号只记在清单和公告机读行的 build 里。
# 构建号到 mas41 是 masN（Pkg.BuildId=mas-N），0.42 起是这次重编对应的版本号 0.N.0（-Build 0.N，Pkg.BuildId=0.N.0）。
# 旧构建不给 -Version 照 0.40 及以前的旧规矩：0.<N>.<P>，N 是构建号的那个数，P 是不重编、只重新打包的次数（RELEASING.md「版本号」）
if ($Build -match '^(\d+)\.(\d+)(\.0)?$') { $Build = "$([int]$Matches[1]).$([int]$Matches[2]).0" }
$number = if ($Build.StartsWith('mas')) { [int]$Build.Substring(3) } else { [int]($Build -split '\.')[1] }
$major = if ($Build.StartsWith('mas')) { 0 } else { [int]($Build -split '\.')[0] }
# PowerShell 的变量名不分大小写：下面的 $version 就是参数 $Version，先把给的值另存
$givenVersion = $Version
$MajorReason = $MajorReason.Trim()
if ($MajorReason -and -not $givenVersion) { throw '给 -MajorReason 时也要给 -Version X.0.0' }
if ($MajorReason -and $MinorReason.Trim()) { throw '不能同时给 -MajorReason 和 -MinorReason' }
if ([bool]$WindowArchive -ne [bool]$WindowManifest) { throw '-WindowArchive and -WindowManifest go together' }
if ($WindowArchive -and (-not $givenVersion -or -not $WindowSource)) {
    throw 'Independent window requires explicit -Version and -WindowSource; see tools/build/README.en.md#rotating-the-lock-for-a-new-release'
}
if ($WindowSource -and -not $WindowArchive) { throw '-WindowSource requires the independent window archive and manifest' }
if ($WindowReusePackage -and -not $WindowArchive) { throw '-WindowReusePackage requires the independent window archive and manifest' }
$minorArgs = @(if ($MinorReason.Trim()) { "--minor-reason=$MinorReason" })
if ($givenVersion -and $Patch) { throw '-Version 已经是完整版本号，不再和 -Patch 一起用' }
if (-not $givenVersion -and -not $Patch -and -not $Build.StartsWith('mas')) {
    # ModAVD#341：版本号由工具按上一版算（模拟器重编——0.54 起是新引擎重编——或给了 -MinorReason 进第二位，否则进第三位），-Version 只用来覆盖
    $nvPython = if ($Python) { $Python } elseif ($env:MODAVD_PYTHON) { $env:MODAVD_PYTHON } else { (Get-Command python.exe -ErrorAction Stop).Source }
    $nvRepo = if ($Repository) { $Repository } else { (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path }
    $givenVersion = (& $nvPython -I -X utf8 (Join-Path $PSScriptRoot 'release_tools.py') next-version --build $Build --repository $nvRepo --changelog $Changelog @minorArgs @(if ($NextEngineManifest) { '--next-engine-manifest', $NextEngineManifest }) | Select-Object -Last 1)
    if ($LASTEXITCODE -or $givenVersion -notmatch '^\d+\.\d+\.\d+$') { throw "算不出这一版的版本号（release_tools.py next-version）：$givenVersion；给 -Version" }
    Write-Host "版本号：$givenVersion（按上一版和 -Build $Build 算的；要别的就给 -Version）"
}
$versionArgs = @(if ($givenVersion) { '--version', $givenVersion })
# 新引擎是可选的：成品 ZIP 和它的清单 JSON 一起给，或者都不给；给了的路径必须存在
if ([bool]$NextEngine -ne [bool]$NextEngineManifest) { throw '-NextEngine 和 -NextEngineManifest 要一起给：成品 ZIP 和它的 build-next-manifest.json' }
foreach ($pair in @(@('NextEngine', $NextEngine), @('NextEngineManifest', $NextEngineManifest))) {
    if ($pair[1] -and -not (Test-Path -LiteralPath $pair[1] -PathType Leaf)) { throw "$($pair[0]) 指的文件不存在：$($pair[1])" }
}
$engineArgs = @(if ($NextEngine) { '--next-engine', $NextEngine, '--next-engine-manifest', $NextEngineManifest })
if ($RequireRebuiltEngine) {
    if (-not $NextEngine) { throw '-RequireRebuiltEngine requires -NextEngine and -NextEngineManifest' }
    $engineArgs += '--require-rebuilt-engine'
}
$windowSourceArgs = @(if ($WindowArchive) { '--window-source', $WindowSource })
if ($WindowArchive) {
    if (-not $NextEngine) { throw '-WindowArchive requires -NextEngine and -NextEngineManifest' }
    foreach ($path in @($WindowArchive, $WindowManifest)) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Window input does not exist: $path" }
    }
    $engineArgs += @('--window-archive', $WindowArchive, '--window-manifest', $WindowManifest) + $windowSourceArgs
    if ($WindowReusePackage) {
        if (-not (Test-Path -LiteralPath $WindowReusePackage -PathType Leaf)) { throw "Window input does not exist: $WindowReusePackage" }
        # preflight and assemble verify the reuse; sources rechecks it from the snapshot without the ZIP
        $engineArgs += @('--window-reuse-package', $WindowReusePackage)
    }
}
if ($NextOnly) {
    if (-not ($NextEngine -and $WindowArchive)) {
        throw '-NextOnly requires both the Next engine and independent window archive pairs'
    }
    foreach ($value in @($NextSharedRuntime, $NextSharedSources)) {
        if (-not $value -or -not (Test-Path -LiteralPath $value -PathType Leaf)) {
            throw '-NextOnly requires existing -NextSharedRuntime and -NextSharedSources files'
        }
    }
    $engineArgs += @('--next-only', '--next-shared-runtime', $NextSharedRuntime,
        '--next-shared-sources', $NextSharedSources)
}
if ($KernelsuNextDir) {
    if (-not $NextEngine) { throw '-KernelsuNextDir 只和 -NextEngine 一起用' }
    $engineArgs += @('--kernelsu-next-dir', $KernelsuNextDir)
}
if ($NoNextBridge) { $engineArgs += '--no-next-bridge' }
if ($UnityRefreshDir -and $NoUnityRefresh) { throw '-UnityRefreshDir and -NoUnityRefresh are mutually exclusive' }
if ($UnityRefreshDir) {
    if (-not $NextEngine -or -not (Test-Path -LiteralPath $UnityRefreshDir -PathType Container)) {
        throw '-UnityRefreshDir requires -NextEngine and an existing ABI payload directory'
    }
    $engineArgs += @('--unity-refresh-dir', $UnityRefreshDir)
}
$version = if ($givenVersion) { $givenVersion } else { "$major.$number.$Patch" }
# 发版分支按公开版本号的前两位：0.41.x 在 release/0.41
$defaultName = if ($givenVersion) { "$Build-v$givenVersion" } elseif ($Patch) { "$Build-p$Patch" } else { $Build }
if (-not $OutputName) { $OutputName = $defaultName }
if ($OutputName -notin @($defaultName, "$defaultName-check")) { throw "OutputName 只能是 $defaultName 或 $defaultName-check" }

if (-not $NextOnly) { $EmuSrc = Use-Local EmuSrc $EmuSrc '-EmuSrc' }
if (-not $OutputRoot) { $OutputRoot = Join-Path (Use-Local TempRoot $null '-OutputRoot') 'pubrel' }
$Baseline = Use-Local Baseline $Baseline '-Baseline'
# 预检按 SDK 快照列这次重编相对上一版的提交；沿用旧构建时才比较本机配置 AospParkBranches 里的停放分支
$parks = Use-Local AospParkBranches $null '' -Optional
$parkArgs = @(if ($parks -and -not $NextOnly) { '--emu-src'; $EmuSrc; foreach ($k in @($parks.Keys)) { '--aosp-park'; "$k=$($parks[$k])" } })
if (-not $Repository) { $Repository = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path }
if (-not $Package) { $Package = Join-Path $Repository 'package' }
if (-not $MinFreeGB) { $MinFreeGB = [int](Use-Local MinFreeGB $null '-MinFreeGB' -Optional) }
if (-not $MinFreeGB) { $MinFreeGB = 120 }
# 私有规则在第 8 步才用，先确认有，免得跑完前七步才停
if (-not $PrivateRules) { $PrivateRules = Use-Local PrivateRules $null '-PrivateRules' -Optional }
if (-not $PrivateRules) { $PrivateRules = $env:MODAVD_PRIVATE_RULES }
if (-not $PrivateRules -or -not (Test-Path -LiteralPath $PrivateRules -PathType Leaf)) {
    throw "找不到私有隐私规则（-PrivateRules、本机配置 PrivateRules 或环境变量 MODAVD_PRIVATE_RULES）：$PrivateRules"
}

$root = [IO.Path]::GetFullPath($OutputRoot).TrimEnd('\', '/')
$out = [IO.Path]::GetFullPath((Join-Path $root $OutputName))
if ((Split-Path $out -Parent) -ne $root) { throw '输出必须是 OutputRoot 的直接子目录' }
if ($WindowArchive) { Assert-WindowOutputInputs $out $WindowArchive $WindowManifest $WindowSource $WindowReusePackage }
if ($UnityRefreshDir -and (Test-Inside $UnityRefreshDir @($out))) { throw "Unity refresh input must not be inside release output" }
# 源码、备份、生产目录（本机配置 ProtectedRoots）和源码树、SDK 里都不许写；发版克隆由 release_tools.py 用同一份清单查
$protect = @(@(Use-Local ProtectedRoots $null '' -Optional) + @($EmuSrc, $Sdk) | Where-Object { $_ })
if ($KernelsuNextDir -and (Test-Inside $KernelsuNextDir @($out))) { throw "KernelSU 输入不能放在发版输出目录里：$KernelsuNextDir" }
$hit = Test-Inside $root ($protect + @($Repository))
if ($hit) { throw "OutputRoot 必须使用独立的临时数据目录，不能在源码、发版克隆或生产目录里：$root 在 $hit 下" }
# Build the Next compatibility component from the exact release checkout HEAD.
# Historical checkouts without this component remain packageable; a current Next build
# must succeed or be explicitly disabled. No third-party runtime is downloaded here.
if ($NextEngine -and -not $UnityRefreshDir -and -not $NoUnityRefresh) {
    & git -C $Repository cat-file -e HEAD:guest/unity-refresh/payload.SHA256SUMS.txt 2>$null
    if ($LASTEXITCODE -eq 0) {
        if (-not $IsWindows) { throw 'Unity refresh native build needs Windows; use -UnityRefreshDir or -NoUnityRefresh' }
        $ndk = Use-Local UnityRefreshNdk $null '' -Optional
        if (-not $ndk) { $ndk = $env:ANDROID_NDK_HOME }
        if (-not $ndk -and $env:ANDROID_HOME) { $ndk = Join-Path $env:ANDROID_HOME 'ndk/28.2.13676358' }
        if (-not $ndk -or -not (Test-Path -LiteralPath (Join-Path $ndk 'source.properties') -PathType Leaf) -or
            -not (Select-String -LiteralPath (Join-Path $ndk 'source.properties') -Pattern '^Pkg.Revision\s*=\s*28\.2\.13676358\s*$' -Quiet)) {
            throw 'Unity refresh requires Android NDK r28c (28.2.13676358); configure UnityRefreshNdk, use -UnityRefreshDir, or explicitly -NoUnityRefresh'
        }
        # This is before Python preflight; reject linked ancestors before creating a build scratch directory.
        for ($dir = [IO.DirectoryInfo]::new($root); $dir; $dir = $dir.Parent) {
            if ($dir.Exists -and ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                throw "Unity refresh build output has a linked ancestor: $dir"
            }
        }
        $scratch = Join-Path $root ('unity-build-' + [guid]::NewGuid().ToString('N'))
        $null = New-Item -ItemType Directory -Path $scratch
        $archive = Join-Path $scratch 'src.zip'
        & git -C $Repository archive --format=zip "--output=$archive" HEAD guest/unity-refresh
        if ($LASTEXITCODE) { throw 'Could not archive Unity refresh source from release HEAD' }
        $source = Join-Path $scratch 'src'
        Expand-Archive -LiteralPath $archive -DestinationPath $source
        & (Join-Path $source 'guest/unity-refresh/build.ps1') -Ndk $ndk -OutDir (Join-Path $scratch 'build')
        $UnityRefreshDir = Join-Path $scratch 'build/libs'
        # release_tools.py preflight and assembly verify both ELF files against HEAD's SHA-256 pins.
        $engineArgs += @('--unity-refresh-dir', $UnityRefreshDir)
    }
}
$protectArgs = @($protect | ForEach-Object { '--protect', $_ })
if ($NoPrivacyCache) { $PrivacyCache = '' }
else {
    if (-not $PrivacyCache) { $PrivacyCache = Use-Local PrivacyCache $null '' -Optional }
    if (-not $PrivacyCache) { $PrivacyCache = Join-Path $root 'privacy-cache.json' }
    if (Test-Inside $PrivacyCache @($out, $Repository)) { throw "隐私扫描缓存不能放在输出目录或发版克隆里：$PrivacyCache" }
}
Write-Host "隐私扫描缓存：$(if (-not $PrivacyCache) { '不用（-NoPrivacyCache），第 8 步全部重扫' } elseif ($DraftRelease) { "$PrivacyCache（-DraftRelease：第 8 步不读，全部重扫，扫完只写）" } else { $PrivacyCache })"

if (-not $Python) { $Python = $env:MODAVD_PYTHON }
if (-not $Python) { $Python = Use-Local Python $null '-Python' -Optional }
if (-not $Python) { $Python = (Get-Command python.exe -ErrorAction SilentlyContinue).Source }
if (-not $Python) { throw '找不到 Python 3.12：给 -Python，或者设 MODAVD_PYTHON、本机配置 Python' }
if (-not $SevenZip) { $SevenZip = Use-Local SevenZip $null '-SevenZip' -Optional }
if (-not $SevenZip) { $SevenZip = (Get-Command 7z.exe -ErrorAction SilentlyContinue).Source }
if (-not $SevenZip -and (Test-Path -LiteralPath "$env:ProgramFiles\7-Zip\7z.exe")) { $SevenZip = "$env:ProgramFiles\7-Zip\7z.exe" }
if (-not $SevenZip) { throw '找不到 7-Zip：给 -SevenZip，或者写进本机配置 SevenZip' }

$helper = Join-Path $PSScriptRoot 'release_tools.py'
function Run-Python([string[]]$Arguments) {
    & $Python -I -X utf8 $helper @Arguments
    if ($LASTEXITCODE -ne 0) { throw "release_tools.py 返回 $LASTEXITCODE" }
}
function Step([int]$StepNumber, [string]$Title, [scriptblock]$Action) {
    Write-Host "[$StepNumber/8] $Title"
    try { & $Action } catch { throw "步骤 $StepNumber（$Title）失败：$($_.Exception.Message)" }
}
# preflight validates the SDK, version, release texts, immutable baseline assets, the license package (AGPL-3.0 full text),
# disk budget and snapshot before any deletion.
$sdkArgs = @(if (-not $NextOnly) {
    if (-not $Snapshot) { $Snapshot = Join-Path $Sdk 'build-info.json' }
    '--sdk', $Sdk, '--snapshot', $Snapshot
})
$texts = $minorArgs + @(if ($MajorReason) { "--major-reason=$MajorReason" }) + @('--patch', $Patch) + $versionArgs + @('--changelog', $Changelog)
if ($ComponentsDir -and $ComponentCache) { throw 'Give either -ComponentsDir or -ComponentCache, not both' }
if (-not ($ComponentsDir -or $ComponentCache)) { $ComponentCache = Join-Path $root 'components' }
if ($ComponentsDir -and (Test-Inside $ComponentsDir @($out))) { throw 'Offline component inputs cannot be inside the release output' }
if ($ComponentCache -and (Test-Inside $ComponentCache ($protect + @($Repository, $out)))) {
    throw 'The component cache cannot be in a protected path, release checkout or owned package output'
}
$componentArgs = @(if ($ComponentsDir) { '--components-dir', $ComponentsDir } else { '--component-cache', $ComponentCache })
if ($RefreshComponents -and ($ResolvedComponents -or $ComponentsDir)) {
    throw '-RefreshComponents requires online resolution and no supplied component table'
}
if (-not $ResolvedComponents) {
    if ($ComponentsDir) { $ResolvedComponents = Join-Path $ComponentsDir 'components.resolved.json' }
    else {
        $ResolvedComponents = Join-Path $root "components-v$version.resolved.json"
        if (Test-Inside $ResolvedComponents @($out)) { throw 'Resolved component table cannot be inside the release output' }
        $selectArgs = @('resolve-components', '--version', $version, '--repository', $Repository, '--output', $ResolvedComponents)
        if ($RefreshComponents) { $selectArgs += '--refresh-components' }
        Run-Python $selectArgs
    }
}
if (Test-Inside $ResolvedComponents @($out)) { throw 'Resolved component table cannot be inside the release output' }
$componentArgs += @('--resolved-components', $ResolvedComponents)
$public = @('--repository', $Repository) + $protectArgs
if ($History) { $public += @('--history', $History) }
Run-Python (@('preflight') + $sdkArgs + @('--build', $Build, '--min-free-gb', $MinFreeGB,
    '--baseline', $Baseline, '--package', $Package, '--output', $out) + $public + $componentArgs + $engineArgs + $parkArgs + $texts)
if (Test-Path -LiteralPath $out) {
    if (-not $Force) { throw "输出已存在：$out（-Force 只清理本脚本创建并标记的同名输出目录）" }
    # Reject junctions/symlinks at every level; validate the ownership marker and exact path before Remove-Item.
    Run-Python @('check-owned', '--output', $out, '--build', $Build)
    Remove-Item -LiteralPath $out -Recurse -Force
}
New-Item -ItemType Directory -Path $out | Out-Null
Run-Python @('own', '--output', $out, '--build', $Build)
$common = @('--output', $out)
Step 1 '组装 release 目录并写清单（管理器取它的 Release 包，随包脚本取 ModAVD 的 package/）' {
    Run-Python (@('assemble') + $common + $texts + $public + $sdkArgs + @('--build', $Build,
        '--package', $Package, '--baseline', $Baseline) + $componentArgs + $engineArgs)
}
# 主包带平台（以后可能有 linux-x64），源码包不带；和 release_tools.py 的 PLATFORM 一致
$name = "ModAVD-$version-win-x64"
$zip = Join-Path $out "$name.zip"
$sourcesZip = Join-Path $out "ModAVD-$version-sources.zip"
Step 2 '打主包 ZIP（没有顶层目录，UTF-8 文件名）' {
    # 包根就是 ModAVD 根目录：Mirror 酱按路径比文件，带版本号的顶层目录会让增量等于全量。
    # 「全部解压缩」/ 7-Zip「解压到 <包名>\」照样会建同名文件夹。
    Push-Location (Join-Path $out "release\$name")
    try {
        & $SevenZip a -tzip -mcu=on -mx=6 -mmt=8 $zip '*'
        if ($LASTEXITCODE -ne 0) { throw "7-Zip 返回 $LASTEXITCODE（主包）" }
    } finally { Pop-Location }
}
Step 3 'verify-zip：内容、条目路径、UTF-8 标志、排除文件、清单' { Run-Python (@('verify-zip', '--repository', $Repository) + $common) }
Step 4 '导出补丁并逐提交回放比对树和作者，核对并移除已收录的 incoming' {
    $classicSourceArgs = @(if (-not $NextOnly) { '--emu-src', $EmuSrc })
    $recordArgs = @(if ($AttachmentRelease) { '--attachment-release' })
    Run-Python (@('patches') + $classicSourceArgs + $common + $recordArgs)
    Run-Python (@('replay') + $classicSourceArgs + $common)
    $keepArgs = @($KeepIncoming | ForEach-Object { '--keep-incoming', $_ })
    $incomingMode = @(if ($NextOnly) { '--next-only' })
    if ($RequirePlannedIncoming) { $incomingMode += '--require-planned-incoming' }
    Run-Python (@('incoming', '--repository', $Repository) + $protectArgs + $common + $incomingMode + $keepArgs)
}
Step 5 '复用源码、打不压缩的源码总包、同步仓库清单' {
    $sourceArgs = if ($NextOnly) { @('--next-shared-sources', $NextSharedSources) } else { @('--emu-src', $EmuSrc) }
    Run-Python (@('sources', '--repository', $Repository, '--baseline', $Baseline, '--min-free-gb', $MinFreeGB) + $sourceArgs + $common + $windowSourceArgs)
    Run-Python (@('bundle', '--sevenzip', $SevenZip, '--repository', $Repository) + $protectArgs + $common)
}
Step 6 '生成两份 SHA256SUMS' { Run-Python (@('sums') + $common) }
Step 7 '从模板生成 Release 说明并校验公告、表格' { Run-Python (@('notes') + $common + $texts) }
Step 8 '隐私扫描（含全部源码包成员，加上仓库外的私有规则；上次扫过干净、没变的文件按缓存跳过）' {
    $cacheArgs = if ($PrivacyCache) { @('--privacy-cache', $PrivacyCache) } else { @() }
    # 真要上传的这一轮不信缓存：照格式写的「干净」记录（手改的，或者缓存逻辑以后出了错）不能决定发出去的东西
    if ($DraftRelease -and $PrivacyCache) { $cacheArgs += '--privacy-cache-write-only' }
    Run-Python (@('privacy-release', '--private-rules', $PrivateRules, '--repository', $Repository) + $cacheArgs + $common)
}
if ($DraftRelease) {
    Write-Host '[9] 创建 GitHub 草稿（不会发布）'
    $upload = @($zip, $sourcesZip, (Join-Path $out 'SHA256SUMS.txt'))
    & gh release create "v$version" --draft --repo ModAVD/ModAVD --target $releaseBranch --title "ModAVD $version" --notes-file (Join-Path $out 'release-notes.md') @upload
    if ($LASTEXITCODE -ne 0) { throw "步骤 9（创建草稿）失败：gh 返回 $LASTEXITCODE；未自动重试，请检查草稿状态" }
}
Write-Host "完成：$out（v$version）"
