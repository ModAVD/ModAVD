#requires -Version 7.0
# 把上一版以后各仓库 changelog.d 里新加的说明文件汇总成 config\changelog.json 最前面本版那一条（公告的「更新内容」和分隔行以下的英文 What's new）。
# 组件按本版解析表和上一版发版记录对比，和组包复用组件源码缓存。
[CmdletBinding()]
param(
    # emulator build, as release.ps1 -Build: masN up to mas41, then 0.N (Pkg.BuildId=0.N.0)
    [Parameter(Mandatory)][ValidatePattern('^(mas[1-9][0-9]*|(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(\.0)?)$')][string]$Build,
    # this release's version; without it worked out from the newest ModAVD release tag (release_tools.py next-version:
    # the emulator rebuilt (from 0.54 the new engine, -EngineRebuilt) or -MinorReason given -> X.(Y+1).0, otherwise
    # -> X.Y.(Z+1)); give it only to override that
    [ValidatePattern('^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$')][string]$Version,
    # ModAVD release checkout (default: the checkout these tools are in); read at its HEAD
    [string]$Repository,
    [string]$History,
    [string]$ComponentsDir,
    [string]$ComponentCache,
    [string]$ResolvedComponents,
    [string]$Changelog = (Join-Path $PSScriptRoot 'config\changelog.json'),
    # hand-written 说明 items: what the user has to do for this version
    [string[]]$Note = @(),
    # the English of each -Note, in the same order (What's new below the separator)
    [string[]]$NoteEn = @(),
    # the AUTO-MAS version this release needs ('none' = no requirement); default: the previous version's
    [string]$MinAutoMas,
    # Only for this collection: minimum installed ModAVD version and whether classic instances block the update
    [ValidateNotNullOrEmpty()][string]$MinUpdater,
    [switch]$NextOnly,
    # changelog.d files this release holds back, <repository>:<file name> (ModAVDManager:262-installer.feat.md), several
    # as an array or comma-separated (pwsh -File passes `-Hold a,b` as one string); written to config\changelog-held.json
    # for this version, kept on a rerun without -Hold; 'none' holds nothing, not even what carries over (ModAVD#354).
    # Files the previous release held by hand and still has not announced stay held without being named again.
    [string[]]$Hold = @(),
    # files the previous release held (carried over by default) that this release announces after all, <repository>:<file
    # name>, array or comma-separated; remembered for this version, so a rerun without -Unhold keeps announcing them
    [string[]]$Unhold = @(),
    [switch]$NoNextBridge, # hold the unshipped new-engine bridge fragment through the normal Hold mechanism
    [string]$Platforms, # the platforms this release has packages for (win-x64,linux-x64): hold the notes that are only for others, likewise
    [string]$Python,
    [string]$MinorReason = '',
    # the new engine is rebuilt for this release: the minor version advances
    [switch]$EngineRebuilt,
    [string[]]$KeepIncoming = @(),
    [string[]]$EngineHold = @()
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
. (Join-Path $PSScriptRoot '..\local.ps1')
if (-not $Repository) { $Repository = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path }
if (-not $Python) { $Python = $env:MODAVD_PYTHON }
if (-not $Python) { $Python = Use-Local Python $null '-Python' -Optional }
if (-not $Python) { $Python = (Get-Command python.exe -ErrorAction SilentlyContinue).Source }
if (-not $Python) { throw '找不到 Python 3.12：给 -Python，或者设 MODAVD_PYTHON、本机配置 Python' }
if (-not $Version) {
    $Version = & $Python -I -X utf8 (Join-Path $PSScriptRoot 'release_tools.py') next-version --build $Build --repository $Repository --changelog $Changelog "--minor-reason=$MinorReason" @(if ($EngineRebuilt) { '--engine-rebuilt' }) | Select-Object -Last 1
    if ($LASTEXITCODE -or $Version -notmatch '^\d+\.\d+\.\d+$') { throw "算不出这一版的版本号（release_tools.py next-version）：$Version；给 -Version" }
    Write-Host "版本号：$Version（按上一版和 -Build $Build 算的）"
}

$arguments = @('changelog-collect', '--build', $Build, '--version', $Version, '--changelog', $Changelog,
    '--repository', $Repository)
if ($History) { $arguments += @('--history', $History) }
if ($ComponentsDir) { $arguments += @('--components-dir', $ComponentsDir) }
else { $arguments += '--credit-authors' } # 英文条目写上 PR 作者，要联网查；-ComponentsDir 是离线准备，不查
if ($ComponentCache) { $arguments += @('--component-cache', $ComponentCache) }
if ($ResolvedComponents) { $arguments += @('--resolved-components', $ResolvedComponents) }
if (-not ($ComponentsDir -or $ComponentCache)) {
    $arguments += @('--component-cache', (Join-Path (Use-Local TempRoot $null '-ComponentCache') 'pubrel/components'))
}
foreach ($item in $Note) { $arguments += @('--note', $item) }
foreach ($item in $NoteEn) { $arguments += @('--note-en', $item) }
if ($MinAutoMas) { $arguments += @('--min-automas', $MinAutoMas) }
if ($MinUpdater) { $arguments += @('--min-updater', $MinUpdater) }
if ($NextOnly) { $arguments += '--next-only' }
if ($NoNextBridge) { $arguments += '--no-next-bridge' }
if ($Platforms) { $arguments += @('--platforms', $Platforms) }
foreach ($item in @($Hold | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })) { $arguments += @('--hold', $item) }
foreach ($item in @($Unhold | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })) { $arguments += @('--unhold', $item) }
foreach ($topic in ($KeepIncoming -split ',')) {
    if ($topic.Trim()) { $arguments += @('--keep-incoming', $topic.Trim()) }
}
foreach ($file in ($EngineHold -split ',')) {
    if ($file.Trim()) { $arguments += @('--engine-hold', $file.Trim()) }
}
& $Python -I -X utf8 (Join-Path $PSScriptRoot 'release_tools.py') @arguments
if ($LASTEXITCODE -ne 0) { throw "release_tools.py 返回 $LASTEXITCODE" }
