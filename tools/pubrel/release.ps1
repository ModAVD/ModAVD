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
    [string]$NextBridgeSo, [string]$NextGateSo, [switch]$NoNextBridge,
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
    # reviewed LICENSES\ (LicensePackage); preflight refuses a package without LICENSES\AGPL-3.0.txt or
    # with another text in it (SHA-256 after CRLF -> LF, release_tools.py AGPL_SHA256)
    [string]$Package,
    # ModAVD release checkout: the bundled scripts (package/) and the bridge and prefetch sources (bridge/, prefetch/) are taken from its HEAD,
    # its manifests/manifest-*.xml are synced and the incoming/<topic> folders this release takes in are removed
    # (the patches and the release notes go to the output folder). Default: the checkout these tools are in.
    [string]$Repository,
    # ModAVDManager-<version>-win-x64.zip: ModAVD.exe and tools\modavd.exe come from it. From the manager's GitHub
    # Release, or before that release exists built from its release branch (build.ps1 and mkzip there; same bytes).
    [Parameter(Mandatory)][string]$Manager,
    # checkouts of the public repositories, fetched from upstream with tags: the manager ZIP and the IME APK are checked
    # against the release checksums at their tags, and the source bundle archives those commits (ManagerRepo / ImeRepo;
    # ExtrasRepo below). A manager or extras version that has no tag yet is taken at the head of upstream's
    # release/<X>.<Y> (X.Y of this ModAVD version), which already carries its release/<version>.SHA256SUMS.txt: the package can be
    # built and tested before the components are tagged, and the serial release tags exactly those commits.
    # -DraftRelease refuses a package with untagged components.
    [string]$ManagerRepo,
    [string]$ImeRepo,
    # merged incoming\<topic> held for a later release; every other merged topic must be in the new series
    [string[]]$KeepIncoming = @(),
    [switch]$RequirePlannedIncoming, # release-chain has already planned the shared changelog/issues holds
    # Signed desktop APK, shipped as components\<file name>, and the checkout with the pinned sources.
    [string]$Apk,
    [string]$LauncherRepo,
    # host input method APK, shipped as components\modavd-ime.apk; '' = not shipped. Every APK in the package is pinned
    # in config\components.SHA256SUMS.txt: an unpinned one is refused, a pinned one that is missing fails the release.
    [string]$ImeApk = '',
    # guest package installer APK (InstallerX-Revived), shipped as components\installerx-revived.apk (InstallerApk),
    # and a checkout of its upstream repository at the pinned tag/commit for the GPL-3.0 source bundle (InstallerRepo)
    [string]$InstallerApk = '',
    [string]$InstallerRepo,
    # ModAVDExtras' capture library modavd_extras.dll, shipped as extras\modavd_extras.dll. Required: every package carries
    # it. Nothing in ModAVD pins it: its version is the one in CMakeLists.txt at the head of release/<X>.<Y> of -ExtrasRepo
    # (local configuration ExtrasRepo; once tagged, the tag v<version>), and release/<version>.SHA256SUMS.txt at that commit
    # must list it; the source bundle archives that commit. The DLL is the one its CI built: another MSVC gives other bytes.
    [string]$ExtrasDll = '',
    # ModAVDExtras' MuMu compatibility shell external_renderer_ipc.dll, shipped as mumu-shim\shell\sdk\external_renderer_ipc.dll
    # (MAA's MuMu path set to <root>\mumu-shim finds it there). Required with -ExtrasDll, from the same ModAVDExtras commit:
    # the same release/<version>.SHA256SUMS.txt must list both.
    [string]$MumuShim = '',
    [string]$ExtrasRepo,
    # ModAVDKernelSU checkout (KernelsuRepo): the module the manager pins in internal/kernelsu/profile.go is recorded in
    # the snapshot at its tag, or before a v0.N.P tag exists at the head of upstream/main (targets.json must pin the same)
    [string]$KernelsuRepo,
    # optional: the community manager's ModAVD-NuxtUI-<version>-win-x64.zip from the newest GitHub Release of
    # ModAVD/ModAVD-NuxtUI (maintained by the community, not by ModAVD), with that release's SHA256SUMS.txt next to it.
    # Only ModAVD-NuxtUI(beta).exe (package root) and its NOTICE (LICENSES\ModAVD-NuxtUI-NOTICE.txt) are shipped.
    # 'latest': download the newest release there (prereleases included) with gh into a new folder under OutputRoot
    # and use it; when there is none, the download fails or the check fails, warn and build without it.
    # Not given: the package has no community manager, as before.
    [string]$CommunityManager = '',
    # Independent of NuxtUI: latest, a local FlutterUI ZIP with optional SHA256SUMS.txt, or '' to omit.
    [string]$CommunityFlutter = '',
    # Internal: release-chain.ps1 has already resolved and fingerprinted this exact input.
    [string]$FlutterPin = '',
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
    [switch]$NextOnly, [string]$NextSharedRuntime, [string]$NextSharedSources, [string]$Prefetch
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
if (-not $NextOnly -and ($NextSharedRuntime -or $NextSharedSources -or $Prefetch)) {
    throw '-NextSharedRuntime, -NextSharedSources and -Prefetch require -NextOnly'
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
$windowSourceArgs = @(if ($WindowArchive) { '--window-source', $WindowSource })
if ($WindowArchive) {
    if (-not $NextEngine) { throw '-WindowArchive requires -NextEngine and -NextEngineManifest' }
    foreach ($path in @($WindowArchive, $WindowManifest)) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Window input does not exist: $path" }
    }
    $engineArgs += @('--window-archive', $WindowArchive, '--window-manifest', $WindowManifest) + $windowSourceArgs
}
if ($NextOnly) {
    if (-not ($NextEngine -and $WindowArchive)) {
        throw '-NextOnly requires both the Next engine and independent window archive pairs'
    }
    foreach ($value in @($NextSharedRuntime, $NextSharedSources, $Prefetch)) {
        if (-not $value -or -not (Test-Path -LiteralPath $value -PathType Leaf)) {
            throw '-NextOnly requires existing -NextSharedRuntime, -NextSharedSources and -Prefetch files'
        }
    }
    $engineArgs += @('--next-only', '--next-shared-runtime', $NextSharedRuntime,
        '--next-shared-sources', $NextSharedSources, '--prefetch', $Prefetch)
}
if ($KernelsuNextDir) {
    if (-not $NextEngine) { throw '-KernelsuNextDir 只和 -NextEngine 一起用' }
    $engineArgs += @('--kernelsu-next-dir', $KernelsuNextDir)
}
$bridgePair = @(Resolve-NextBridgePair $NextEngine $NextBridgeSo $NextGateSo -NoNextBridge:$NoNextBridge)
if ($NoNextBridge) { $engineArgs += '--no-next-bridge' }
if ($bridgePair.Count) {
    $engineArgs += @('--next-bridge-so', $bridgePair[0], '--next-gate-so', $bridgePair[1])
}
$version = if ($givenVersion) { $givenVersion } else { "$major.$number.$Patch" }
# 发版分支按公开版本号的前两位：0.41.x 在 release/0.41
$releaseBranch = 'release/' + (($version -split '\.')[0..1] -join '.')
$defaultName = if ($givenVersion) { "$Build-v$givenVersion" } elseif ($Patch) { "$Build-p$Patch" } else { $Build }
if (-not $OutputName) { $OutputName = $defaultName }
if ($OutputName -notin @($defaultName, "$defaultName-check")) { throw "OutputName 只能是 $defaultName 或 $defaultName-check" }

if (-not $NextOnly) { $EmuSrc = Use-Local EmuSrc $EmuSrc '-EmuSrc' }
if (-not $OutputRoot) { $OutputRoot = Join-Path (Use-Local TempRoot $null '-OutputRoot') 'pubrel' }
$Baseline = Use-Local Baseline $Baseline '-Baseline'
$Package = Use-Local LicensePackage $Package '-Package'
$Apk = Use-Local LauncherApk $Apk '-Apk'
$LauncherRepo = Use-Local LauncherRepo $LauncherRepo '-LauncherRepo'
$InstallerApk = Use-Local InstallerApk $InstallerApk '-InstallerApk' -Optional
$InstallerRepo = Use-Local InstallerRepo $InstallerRepo '-InstallerRepo' -Optional:(-not $InstallerApk)
$ManagerRepo = Use-Local ManagerRepo $ManagerRepo '-ManagerRepo'
$ImeRepo = Use-Local ImeRepo $ImeRepo '-ImeRepo' -Optional:(-not $ImeApk)
$ExtrasRepo = Use-Local ExtrasRepo $ExtrasRepo '-ExtrasRepo' -Optional:(-not $ExtrasDll)
$KernelsuRepo = Use-Local KernelsuRepo $KernelsuRepo '-KernelsuRepo' -Optional
# 预检按 SDK 快照列这次重编相对上一版的提交；沿用旧构建时才比较本机配置 AospParkBranches 里的停放分支
$parks = Use-Local AospParkBranches $null '' -Optional
$parkArgs = @(if ($parks -and -not $NextOnly) { '--emu-src'; $EmuSrc; foreach ($k in @($parks.Keys)) { '--aosp-park'; "$k=$($parks[$k])" } })
if (-not $Repository) { $Repository = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path }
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
if ($WindowArchive) { Assert-WindowOutputInputs $out $WindowArchive $WindowManifest $WindowSource }
# 源码、备份、生产目录（本机配置 ProtectedRoots）和源码树、SDK 里都不许写；发版克隆由 release_tools.py 用同一份清单查
$protect = @(@(Use-Local ProtectedRoots $null '' -Optional) + @($EmuSrc, $Sdk, $LauncherRepo) | Where-Object { $_ })
foreach ($file in $bridgePair) {
    if (Test-Inside $file @($out)) { throw "新引擎执行桥输入不能放在发版输出目录里：$file" }
}
if ($KernelsuNextDir -and (Test-Inside $KernelsuNextDir @($out))) { throw "KernelSU 输入不能放在发版输出目录里：$KernelsuNextDir" }
if (Test-Inside $LauncherRepo @($out)) { throw "桌面源码不能放在发版输出目录里：$LauncherRepo" }
if (Test-Inside $Apk @($out)) { throw "桌面 APK 不能放在发版输出目录里：$Apk" }
$hit = Test-Inside $root ($protect + @($Repository))
if ($hit) { throw "OutputRoot 必须使用独立的临时数据目录，不能在源码、发版克隆或生产目录里：$root 在 $hit 下" }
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
# -CommunityManager latest：取 ModAVD/ModAVD-NuxtUI 最新的 Release（含预发布，不含草稿），把它的 win-x64 ZIP 和 SHA256SUMS.txt
# 下载到 <OutputRoot>\community-manager\<时间> 这个新建的空目录，用 release_tools.py community-check 核过再用。社区维护的，
# 不跟它对 tag、不管它能不能用；取不到、核不过只警告，返回 ''（包里不带），照常打包。
function Get-LatestCommunityManager {
    $repo = 'ModAVD/ModAVD-NuxtUI'
    $previous = [Console]::OutputEncoding
    [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
    try {
        $tag = (& gh release list --repo $repo --exclude-drafts --limit 1 --json tagName --jq '.[0].tagName' 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -ne 0 -or -not $tag) { Write-Warning "社区版管理器：$repo 没有 Release 或查不到（gh：$tag），包里不带"; return '' }
        $dir = Join-Path $root ('community-manager\' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
        if (Test-Path -LiteralPath $dir) { Write-Warning "社区版管理器：下载目录已存在：$dir，包里不带"; return '' }
        New-Item -ItemType Directory -Path $dir | Out-Null
        $got = (& gh release download $tag --repo $repo --dir $dir --pattern 'ModAVD-NuxtUI-*-win-x64.zip' --pattern 'SHA256SUMS.txt' 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -ne 0) { Write-Warning "社区版管理器：下载 $repo $tag 失败（gh：$got），包里不带"; return '' }
        $zips = @(Get-ChildItem -LiteralPath $dir -File -Filter 'ModAVD-NuxtUI-*-win-x64.zip')
        if ($zips.Count -ne 1) { Write-Warning "社区版管理器：$repo $tag 的 win-x64 ZIP 不是正好一个（$($zips.Count) 个），包里不带"; return '' }
        $zipPath = $zips[0].FullName
        $checked = (& $Python -I -X utf8 $helper community-check --community-manager $zipPath 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -ne 0) { Write-Warning "社区版管理器：$repo $tag 核不过（$checked），包里不带"; return '' }
        $info = ($checked -split "`n" | Select-Object -Last 1) | ConvertFrom-Json
        # NOTICE 按文件名里的版本写 tag v<版本>：和 Release 的 tag 对不上就不带，免得 NOTICE 指错源码
        if ($info.tag -cne $tag) { Write-Warning "社区版管理器：Release 的 tag 是 $tag，ZIP 名里的版本是 $($info.tag)，对不上，包里不带"; return '' }
        Write-Host "社区版管理器：$repo $tag，$($info.file) SHA-256 $($info.sha256)（$zipPath）"
        return $zipPath
    } catch {
        Write-Warning "社区版管理器：取最新 Release 出错（$($_.Exception.Message)），包里不带"
        return ''
    } finally {
        [Console]::OutputEncoding = $previous
    }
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
$componentArgs = @(if ($ImeApk) { '--ime-apk', $ImeApk, '--ime-repo', $ImeRepo })
$componentArgs += @('--launcher-repo', $LauncherRepo)
if ($InstallerApk) { $componentArgs += @('--installer-apk', $InstallerApk, '--installer-repo', $InstallerRepo) }
if ($ExtrasDll) { $componentArgs += @('--extras-dll', $ExtrasDll, '--extras-repo', $ExtrasRepo) }
if ($MumuShim) { $componentArgs += @('--mumu-shim', $MumuShim) }
if ($KernelsuRepo) { $componentArgs += @('--kernelsu-repo', $KernelsuRepo) }
# 社区版管理器（可选）：preflight 和 assemble 都经 public_sources 核它；latest = 现取它最新的 Release，取不到只警告
if ($CommunityManager -eq 'latest') { $CommunityManager = Get-LatestCommunityManager }
if ($CommunityManager) { $componentArgs += @('--community-manager', $CommunityManager) }
if ($CommunityFlutter -and -not $FlutterPin) {
    $selected = & (Join-Path $PSScriptRoot 'select-flutter.ps1') -Source $CommunityFlutter -Python $Python -Root $root
    if ($selected) { $CommunityFlutter = $selected.path; $FlutterPin = $selected.pin }
    else { $CommunityFlutter = '' }
}
if ($CommunityFlutter) { $componentArgs += @('--community-flutter', $CommunityFlutter, '--flutter-pin', $FlutterPin) }
# 还没打 tag 的管理器、截图库取各自仓库 upstream 的发版分支头（release_tools.py 的 component_ref）
$public = @('--repository', $Repository, '--manager', $Manager, '--manager-repo', $ManagerRepo,
    '--release-branch', $releaseBranch) + $protectArgs
# 建草稿的那一轮只收已经打了 tag 的组件
$tagArgs = @(if ($DraftRelease) { '--require-tags' })
Run-Python (@('preflight') + $tagArgs + $sdkArgs + @('--build', $Build, '--min-free-gb', $MinFreeGB,
    '--baseline', $Baseline, '--package', $Package, '--apk', $Apk, '--output', $out) + $public + $componentArgs + $engineArgs + $parkArgs + $texts)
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
    Run-Python (@('assemble') + $tagArgs + $common + $texts + $public + $sdkArgs + @('--build', $Build,
        '--package', $Package, '--apk', $Apk, '--baseline', $Baseline) + $componentArgs + $engineArgs)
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
Step 3 'verify-zip：内容、条目路径、UTF-8 标志、排除文件、清单' { Run-Python (@('verify-zip') + $common) }
Step 4 '导出补丁并逐提交回放比对树和作者，核对并移除已收录的 incoming' {
    $classicSourceArgs = @(if (-not $NextOnly) { '--emu-src', $EmuSrc })
    Run-Python (@('patches') + $classicSourceArgs + $common)
    Run-Python (@('replay') + $classicSourceArgs + $common)
    $keepArgs = @($KeepIncoming | ForEach-Object { '--keep-incoming', $_ })
    $incomingMode = @(if ($NextOnly) { '--next-only' })
    if ($RequirePlannedIncoming) { $incomingMode += '--require-planned-incoming' }
    Run-Python (@('incoming', '--repository', $Repository) + $protectArgs + $common + $incomingMode + $keepArgs)
}
Step 5 '复用源码、打不压缩的源码总包、同步仓库清单' {
    $sourceArgs = if ($NextOnly) { @('--next-shared-sources', $NextSharedSources) } else { @('--emu-src', $EmuSrc) }
    Run-Python (@('sources', '--baseline', $Baseline, '--min-free-gb', $MinFreeGB) + $sourceArgs + $common + $windowSourceArgs)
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
