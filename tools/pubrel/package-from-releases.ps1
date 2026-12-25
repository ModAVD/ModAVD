<#
package-from-releases.ps1：只用已发布的 Release 和公开的 Git 提交拼一份候选整包，不需要本机源码树。
GitHub Actions 的 package-windows.yml 跑它，本机也能跑。不发布、不推送，不写任何远端。用 PowerShell 7。

  -Version  整包版本，要和 config\package-inputs.json 里登记的一致
  -Content  发版分支上的提交，更新内容（changelog.json）已经汇总好
  -WorkRoot 新的空目录。成品在 <WorkRoot>\package\<构建>-v<版本>
  -Rebuild  重拼一个已经发布的版本，用来和发布的包比对。只在工作目录的克隆里去掉这一版和以后的 tag，
            让组包工具看到发版前的样子；不给它，已经发过的版本照旧拒绝

隐私扫描只用公开规则，发布前要另外用私有规则扫一遍。
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$')][string]$Version,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{40}$')][string]$Content,
    [Parameter(Mandatory)][string]$WorkRoot,
    [switch]$Rebuild,
    [string]$Python = (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source,
    [ValidateRange(5, 500)][int]$MinFreeGB = 15
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$Repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Tool = Join-Path $PSScriptRoot 'release_tools.py'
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
    if (-not $LASTEXITCODE) { git -C $checkout checkout -q --detach $Content }
}
if ($Rebuild) {
    $later = @(git -C $checkout tag --list 'v*' | Where-Object { $_ -cmatch '^v\d+\.\d+\.\d+$' -and [version]$_.Substring(1) -ge [version]$Version })
    if (-not $later) { throw "v$Version 还没发布，不用 -Rebuild" }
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
    NextEngine = Join-Path $inputs 'engine\sdk-repo-windows-emulator-developer.zip'
    NextEngineManifest = Join-Path $inputs 'engine\build-next-manifest.json'
    WindowArchive = Join-Path $inputs 'window\window-win-x64.zip'
    WindowManifest = Join-Path $inputs 'window\window-runtime-manifest.json'
    WindowSource = Join-Path $inputs 'window-source'
    NextSharedRuntime = Join-Path $inputs 'shared\ModAVD-0.53.0-win-x64.zip'
    NextSharedSources = Join-Path $inputs 'shared\ModAVD-0.53.0-sources.zip'
    KeepIncoming = @($pins.keep_incoming); RequirePlannedIncoming = $true
}
# 发版提交里已经冻结了组件表就用它；没有就取各组件最新的正式 Release
$frozen = Join-Path $checkout "release\$Version.components.json"
if (Test-Path -LiteralPath $frozen) { $options.ResolvedComponents = $frozen }
New-Item -ItemType Directory -Force $options.OutputRoot | Out-Null
Write-Host '== 组包'
& (Join-Path $PSScriptRoot 'release.ps1') @options
