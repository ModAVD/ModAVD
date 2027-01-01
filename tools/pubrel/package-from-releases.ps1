<#
package-from-releases.ps1：只用已发布的 Release 和公开的 Git 提交拼一份候选整包，不需要本机源码树。
GitHub Actions 的 package-windows.yml 跑它，本机也能跑。不发布、不推送，不写任何远端。用 PowerShell 7。

  -Version  整包版本。config\package-inputs.json 里登记的可以是更早的版本：没重编就沿用旧成品
  -Content  发版分支上的提交，更新内容（changelog.json）已经汇总好。推到自己的 fork 就行，不用先开 PR
  -WorkRoot 新的空目录。成品在 <WorkRoot>\package\<构建>-v<版本>
  -Rebuild  重拼一个已经发布的版本，用来和发布的包比对。只在工作目录的克隆里去掉这一版和以后的 tag，
            让组包工具看到发版前的样子；不给它，已经发过的版本照旧拒绝
  -CheckHome 在自己的电脑上拼时给：隐私扫描再查这台电脑的用户目录
  -MinorReason、-MajorReason 同 release.ps1：没重编引擎却要进第二位，或者进第一位时写明原因

隐私扫描只用公开规则：包是用已经公开的 Release 和提交拼的。release-chain.ps1 -PackageRun 接收在 GitHub 上拼的包，
它靠 logs\built-from.json 知道这份包是哪个提交、哪份工具拼的。

登记表里没写版本、以前没带过的 Linux、macOS 包，在这里盖上 -Version，文件放在成品旁边，记录是 platforms\<平台>.json。
两次盖出来的压缩包哈希可能不同：一版只盖这一次，发版记录、草稿和公开都用这几个文件。-Rebuild 时不盖。
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$')][string]$Version,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{40}$')][string]$Content,
    [Parameter(Mandatory)][string]$WorkRoot,
    [switch]$Rebuild,
    [switch]$CheckHome,
    [string]$MinorReason = '',
    [string]$MajorReason = '',
    [string]$Python = (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source,
    [ValidateRange(5, 500)][int]$MinFreeGB = 15
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$Repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Tool = Join-Path $PSScriptRoot 'release_tools.py'
. (Join-Path $PSScriptRoot '..\local.ps1')
$WorkRoot = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($WorkRoot)
if (Test-Path -LiteralPath $WorkRoot) {
    if (Get-ChildItem -LiteralPath $WorkRoot -Force | Select-Object -First 1) { throw "-WorkRoot 要是空目录：$WorkRoot" }
} else { New-Item -ItemType Directory -Force $WorkRoot | Out-Null }

function Invoke-Checked([string]$What, [scriptblock]$Command) {
    Write-Host "== $What"
    & $Command
    if ($LASTEXITCODE) { throw "$What 失败，退出码 $LASTEXITCODE" }
}

$pins = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'config\package-inputs.json') -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
$checkout = Join-Path $WorkRoot 'content'
$inputs = Join-Path $WorkRoot 'inputs'
$history = Join-Path $WorkRoot 'history'
# 单独的克隆，不是 worktree：组包会改里面的文件，-Rebuild 还要删 tag，都不能动到原来的仓库
Invoke-Checked "检出 $Content" {
    git clone -q --shared --no-checkout $Repo $checkout
    # 只在 fork 上的提交，从主仓的地址也取得到
    if (-not $LASTEXITCODE -and -not (git -C $checkout rev-parse --verify --quiet "$Content^{commit}")) {
        git -C $checkout fetch -q --no-tags https://github.com/ModAVD/ModAVD.git $Content
    }
    if (-not $LASTEXITCODE) { git -C $checkout checkout -q --detach $Content }
}
if ($Rebuild) {
    $later = @(git -C $checkout tag --list 'v*' | Where-Object { $_ -cmatch '^v\d+\.\d+\.\d+$' -and [version]$_.Substring(1) -ge [version]$Version })
    if (-not $later) { throw "v$Version 还没发布，不用 -Rebuild" }
    # 重拼时不用再说当初的理由，它不进包：进第一位的，和没重编引擎却进第二位的
    if (-not $MinorReason -and -not $MajorReason) {
        if ($Version -cmatch '^[1-9]\d*\.0\.0$') { $MajorReason = '重拼来比对' }
        elseif ($Version.EndsWith('.0') -and $pins['win-x64'].engine.tag -cnotmatch "^engine-win-x64-v$([regex]::Escape($Version))(-r[0-9]+)?$") { $MinorReason = '重拼来比对' }
    }
    Invoke-Checked "在克隆里去掉 $($later -join '、')" { git -C $checkout tag -d @later | Out-Null }
}
Invoke-Checked '取成品和源码' {
    & $Python -B -I -X utf8 (Join-Path $PSScriptRoot 'package_inputs.py') --version $Version --content $checkout --output $inputs
}
Invoke-Checked '取上一版的记录' { & $Python -B -I -X utf8 $Tool prepare-history --version $Version --repository $checkout --output $history }

$options = @{
    Build = $pins.build; Version = $Version; NextOnly = $true; PublicRulesOnly = $true; NoPrivacyCache = $true
    Repository = $checkout; History = $history; Baseline = Join-Path $inputs 'baseline'
    Changelog = Join-Path $checkout 'tools\pubrel\config\changelog.json'
    OutputRoot = Join-Path $WorkRoot 'package'; MinFreeGB = $MinFreeGB; Python = $Python
    KeepIncoming = @($pins.keep_incoming); RequirePlannedIncoming = $true; CheckHome = $CheckHome
    MinorReason = $MinorReason; MajorReason = $MajorReason
} + (Get-PackageInputPaths $inputs)
# 发版提交里已经冻结了组件表就用它；没有就取各组件最新的正式 Release
$frozen = Join-Path $checkout "release\$Version.components.json"
if (Test-Path -LiteralPath $frozen) {
    # 发版链记的是 LF 字节的哈希，Windows 上检出可能是 CRLF
    $options.ResolvedComponents = Join-Path $WorkRoot 'components.resolved.json'
    [IO.File]::WriteAllText($options.ResolvedComponents, [IO.File]::ReadAllText($frozen).Replace("`r`n", "`n"))
}
New-Item -ItemType Directory -Force $options.OutputRoot | Out-Null
Write-Host '== 组包'
& (Join-Path $PSScriptRoot 'release.ps1') @options
$built = @(Get-ChildItem -LiteralPath $options.OutputRoot -Directory | Where-Object Name -Like "*-v$Version")
if ($built.Count -ne 1) { throw "组包没有留下 $Version 的输出" }
$from = [ordered]@{
    version = $Version; content = $Content; tools = "$(git -C $Repo rev-parse HEAD)".Trim()
    run_id = "$env:GITHUB_RUN_ID"; run_attempt = "$env:GITHUB_RUN_ATTEMPT"
}
[IO.File]::WriteAllText((Join-Path $built[0].FullName 'logs\built-from.json'), ($from | ConvertTo-Json))
if (-not $Rebuild) {
    Invoke-Checked '给登记时没写版本的平台包盖上版本' {
        & $Python -B -I -X utf8 (Join-Path $PSScriptRoot 'platform_packages.py') stamp --version $Version --output $built[0].FullName
    }
}
