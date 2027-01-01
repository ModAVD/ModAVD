#requires -Version 7.3
<#
release-chain.ps1：按本轮解析出的组件 Release 组装整包，准备 ModAVD 发版 PR；不发 Release。

  -Until plan / changelog / package / replay / issues / release-commit / pr。
  -ComponentsDir 使用已准备的离线组件附件和源码。-DryRun 不写远端；要全程离线，
  同时给 -NoFetch、-ComponentsDir 和本地回放仓库副本。Next-only 仍核官方过渡版。
  续跑时复用本轮组件解析结果，并校验工具、构建输入和候选包；不会编译组件、改组件版本或发组件。

  引擎、窗口和共享文件按 config\package-inputs.json 登记的 Release 下载，不用给路径。Linux、macOS 的包也看这份登记表：
  每个平台一节，登记的版本和这一版相同就带，否则不带。没写版本的，上次没带过就带，由拼包的那次运行盖上这一版的版本号，
  所以只有在 GitHub 上拼包的版本带得了。

  不在本机打包，用 GitHub 上拼好的：先跑到 -Until changelog，照最后打印的两条命令推分支、触发 package-windows.yml，
  跑完用同一条命令加 -PackageRun <运行号> 接着往下。只下载那次运行的记录，整包留在 GitHub 上；回归要测的包照打印的命令单独下。

  多数版本不用在本机跑：.github/workflows/release.yml 用 -Unattended 跑这同一个脚本，重编了引擎的也行。
#>
[CmdletBinding()]
param(
    # this release's emulator build, as release.ps1 -Build (0.N)
    [Parameter(Mandatory)][string]$Build,
    [ValidatePattern('^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$')][string]$Version,
    # SDK root; default <EmuSrc>\sdk-<Build>.0
    [string]$Sdk,
    # everything this script writes; default <TempRoot>\rel-<version>
    [string]$WorkRoot,
    # the ModAVD checkout the release worktree is made from (its origin is the fork); default this checkout
    [string]$Repository,
    [string]$ComponentsDir,
    [string]$ComponentCache,
    [string]$ResolvedComponents, # an existing resolution to import into this version's work directory
    [switch]$RefreshComponents, # deliberate opt-in to fetching a new set of online component versions
    # local replay of the three source repositories (local config SrcRoot)
    [string]$SrcRoot,
    # the new engine's build source tree (local config NextSrc): goldfish under hardware\generic\goldfish, QEMU 11 under third_party\qemu;
    # with -NextEngine the goldfish\ and qemu11\ replay repositories are under SrcRoot (gfxstream-next\ and libslirp\ only for a declared
    # engine/gfxstream or engine/libslirp series)
    [string]$NextSrc,
    # collect-changelog.ps1; -Hold and -Unhold take several <repository>:<file name> (an array or comma-separated) and are
    # handed over as one comma-joined argument (pwsh -File binds only the first of separate ones)
    [string[]]$Note = @(), [string[]]$NoteEn = @(), [string]$MinAutoMas,
    [ValidateNotNullOrEmpty()][string]$MinUpdater, [switch]$NextOnly, [string[]]$Hold = @(), [string[]]$Unhold = @(),
    # release.ps1 -NextEngine/-NextEngineManifest: the optional new engine's built ZIP and its build manifest
    [string]$NextEngine, [string]$NextEngineManifest, [string]$KernelsuNextDir,
    [switch]$NoNextBridge,
    [switch]$RequireRebuiltEngine,
    # .psd1 with Issues = @( @{ Issue = 1; Prs = @(); Kind = 'keep'; Note = '…' } ): replaces the found entries of those issues
    [string]$IssuesFile,
    # the issues to look at instead of the open ones labelled 0-pending-release (a dry run of a published release)
    [string[]]$IssueNumbers = @(),
    # Optional merged manager PR numbers that must already be in the selected release.
    [int[]]$RequiredManagerPr = @(),
    [ValidateSet('plan', 'changelog', 'package', 'replay', 'issues', 'release-commit', 'pr')][string]$Until,
    # after the regression passed: the release PR head the regressed package was made from (40 hex); written to the plan
    # and the PR body only when it is the current head
    [ValidatePattern('^([0-9a-f]{40})?$')][string]$ReviewedHead,
    [switch]$DryRun,
    [switch]$RequireReleasePr,
    # don't fetch upstream (a dry run against local copies whose upstream must not come back)
    [switch]$NoFetch,
    [string]$ModavdBase,
    [string]$Python,
    [string]$MinorReason = '',
    [string]$MajorReason = '',
    # release.ps1 -KeepIncoming: incoming/ topics already merged but not in this release's patch series (the engine they
    # patch is not rebuilt this time); they stay in incoming/ for the next rebuild
    [string[]]$KeepIncoming = @(),
    [string]$WindowArchive, [string]$WindowManifest, [string]$WindowSource,
    # the published ModAVD-<W>-win-x64.zip of release W: ships the window archive built for that earlier release
    # unchanged (verified reuse, release_tools.py --window-reuse-package); never for a window rebuilt for -Version
    [string]$WindowReusePackage,
    # With -NextOnly these, the engine and the window come from config\package-inputs.json. Paths are for offline tests
    # and trial packages; a real release takes only files with the registered hashes.
    [string]$NextSharedRuntime, [string]$NextSharedSources,
    # number of a package-windows.yml run whose package is taken instead of assembling one here (kept for reruns); only
    # its records are downloaded. With -DryRun also the path of records that are already here, ZIP or folder
    [string]$PackageRun,
    # with -DryRun: folders with a Linux or macOS package and its sources that are not registered yet, one for each platform
    [string[]]$DesktopAssets = @(),
    # a release without Windows packages: the release branch must be as the previous release left it
    [switch]$WithoutWindows,
    # release.yml on GitHub: no local configuration, no source trees, nobody to ask. Only for a version that keeps the
    # engine of the previous one. With the same window it is not tested on a device again, so the head of its PR counts as
    # reviewed; with a new one release_on_github.py waits for the Regression line in the PR as well
    [switch]$Unattended
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Text.UTF8Encoding]::new($false)
. (Join-Path $PSScriptRoot '..\local.ps1')
$Utf8 = [Text.UTF8Encoding]::new($false)
# pwsh -File 把 `-IssueNumbers 1,2` 当成一个字符串
$IssueNumbers = @($IssueNumbers | ForEach-Object { $_ -split ',' } | Where-Object { $_.Trim() } | ForEach-Object { [int]$_ })
$Hold = @($Hold | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$Unhold = @($Unhold | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$DesktopAssets = @($DesktopAssets | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })

function Stop-Chain([string]$m) { throw "停在「$script:CurrentStage」：$m`n处理完再跑同一条命令，做过的会跳过。" }
# 第 0 步只读校验独立窗口归档、已检出的 Git 对象和源码基准。不推算版本、不创建工作目录、不修改远端；Next-only 会查询官方过渡版。
$script:CurrentStage = 'preflight'
$ToolRoot = $PSScriptRoot
$Tool = Join-Path $ToolRoot 'release_tools.py'
function Resolve-ReleasePython([string]$configured) {
    if (-not $configured) { $configured = $env:MODAVD_PYTHON }
    if (-not $configured) { $configured = Use-Local Python $null '-Python' -Optional }
    if (-not $configured) { $configured = (Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source }
    if (-not $configured) { throw '找不到 Python 3.12：给 -Python，或者设 MODAVD_PYTHON、本机配置 Python' }
    $configured
}
function Confirm-WindowRegistration([string]$ContentRoot) {
    $command = if ($NextOnly) { 'next-only-input-check' } else { 'window-source-check' }
    $expected = if ($NextOnly) { 'verified' } else { 'registered' }
    $sourceArgs = @($command, '--window-archive', $WindowArchive, '--window-manifest', $WindowManifest,
        '--window-source', $WindowSource, '--version', $Version)
    if ($NextOnly) {
        $sourceArgs += @('--next-engine', $NextEngine, '--next-engine-manifest', $NextEngineManifest,
            '--next-shared-runtime', $NextSharedRuntime, '--next-shared-sources', $NextSharedSources)
    }
    if ($WindowBaseline) { $sourceArgs += @('--baseline', $WindowBaseline) }
    if ($WindowReusePackage) { $sourceArgs += @('--window-reuse-package', $WindowReusePackage) }
    if ($RequireRebuiltEngine) { $sourceArgs += '--require-rebuilt-engine' }
    $sourceArgs += @('--repository', $ContentRoot, '--output', $Output)
    $registration = (& $Python -B -I -X utf8 $Tool @sourceArgs 2>&1) -join [Environment]::NewLine
    if ($LASTEXITCODE -or $registration.Trim() -cne $expected) {
        Stop-Chain "独立窗口源码未在 $Tool 核验：$registration"
    }
}
if ($DesktopAssets -and -not $DryRun) {
    Stop-Chain '-DesktopAssets 只用来试包（-DryRun）：正式发版的包要先发到 ModAVD 仓库的 Release，再登记进 config\package-inputs.json'
}
if ($WithoutWindows) {
    foreach ($name in 'NextOnly', 'MinUpdater', 'PackageRun', 'Sdk', 'NextEngine', 'NextEngineManifest', 'WindowArchive', 'WindowManifest',
        'WindowSource', 'WindowReusePackage', 'NextSharedRuntime', 'NextSharedSources', 'KernelsuNextDir', 'NoNextBridge', 'KeepIncoming',
        'RequireRebuiltEngine', 'RequireReleasePr', 'MinorReason', 'MajorReason', 'ResolvedComponents', 'RefreshComponents', 'RequiredManagerPr') {
        if ($PSBoundParameters.ContainsKey($name)) { Stop-Chain "-WithoutWindows 不和 -$name 一起用：不带 Windows 的版本不换引擎、窗口和组件，只加第三位" }
    }
    if (-not $Version -or -not $Note.Count -or $Note.Count -ne $NoteEn.Count) {
        Stop-Chain '-WithoutWindows 要给 -Version，并用 -Note、-NoteEn 写明这一版带来什么：发版分支上没有新的更新说明'
    }
}
if ($Unattended) {
    foreach ($name in 'WithoutWindows', 'Note', 'NoteEn', 'Hold', 'Unhold', 'KeepIncoming', 'MinorReason', 'MajorReason', 'IssuesFile', 'ReviewedHead', 'ModavdBase',
        'SrcRoot', 'NextSrc', 'NextEngine', 'NextEngineManifest', 'WindowArchive', 'WindowManifest', 'WindowSource', 'WindowReusePackage',
        'NextSharedRuntime', 'NextSharedSources', 'RequireRebuiltEngine', 'DesktopAssets', 'NoFetch') {
        if ($PSBoundParameters.ContainsKey($name)) { Stop-Chain "-Unattended 不和 -$name 一起用：要用它的版本在维护者的电脑上发，见 RELEASING.md" }
    }
    if (-not $NextOnly -or -not $WorkRoot -or -not $Version) { Stop-Chain '-Unattended 要和 -NextOnly、-Version、-WorkRoot 一起给' }
    $RequireReleasePr = $true
}
if ($NextOnly) {
    if ($Sdk) { Stop-Chain '-NextOnly does not use a Classic -Sdk' }
    if ($MinUpdater -cnotmatch '^v?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$') {
        Stop-Chain '-NextOnly requires -MinUpdater <version>'
    }
    $updaterVersion = [version]$MinUpdater.TrimStart('v')
    if ($updaterVersion -le [version]'0.53.0') { Stop-Chain '-MinUpdater must be newer than 0.53.0 for -NextOnly' }
    if ($Version -and $updaterVersion -ge [version]$Version) {
        Stop-Chain '-MinUpdater must be strictly older than the Next-only package'
    }
    $inputFiles = @($WindowArchive, $WindowManifest, $NextEngine, $NextEngineManifest, $NextSharedRuntime, $NextSharedSources)
    # 一个路径都没给，就按登记表取（第 0 步下载）；给了就要给全
    $RegisteredInputs = -not ($inputFiles + $WindowSource + $WindowReusePackage | Where-Object { $_ })
    foreach ($value in $inputFiles) {
        if (-not $RegisteredInputs -and (-not $value -or -not (Test-Path -LiteralPath $value -PathType Leaf))) {
            Stop-Chain '-NextOnly requires Next engine and window archive pairs, -NextSharedRuntime, -NextSharedSources (or none of the paths, to take the registered files)'
        }
    }
    if (-not $Version -or -not ($WindowSource -or $RegisteredInputs)) {
        Stop-Chain 'Independent window requires explicit -Version and -WindowSource; see tools/build/README.en.md#rotating-the-lock-for-a-new-release'
    }
    try { $Python = Resolve-ReleasePython $Python; $WindowBaseline = if ($Unattended) { Join-Path $WorkRoot 'inputs/baseline' } else { Use-Local Baseline $null '-Baseline' } }
    catch { Stop-Chain $_.Exception.Message }
    # This gate runs once at startup, before any git/release stages; assembly rechecks it.
    $minimumArgs = @('next-only-min-updater-check', '--version', $Version, '--min-updater', $MinUpdater)
    # Only stdout carries the policy result; leave Python diagnostics on stderr.
    $minimumPolicy = (& $Python -B -I -X utf8 $Tool @minimumArgs) -join [Environment]::NewLine
    if ($LASTEXITCODE) {
        Stop-Chain "最低更新器预检失败 / minimum updater preflight failed (exit $LASTEXITCODE; see stderr above)"
    }
    if ($minimumPolicy.Trim() -cne 'verified') {
        Stop-Chain "最低更新器预检失败 / minimum updater preflight failed: unexpected stdout: $minimumPolicy"
    }
} elseif ($NextSharedRuntime -or $NextSharedSources) {
    Stop-Chain '-NextSharedRuntime, -NextSharedSources require -NextOnly'
} elseif ($PSBoundParameters.ContainsKey('WindowArchive') -or $PSBoundParameters.ContainsKey('WindowManifest') -or
    $PSBoundParameters.ContainsKey('WindowSource') -or $PSBoundParameters.ContainsKey('WindowReusePackage')) {
    try { $Python = Resolve-ReleasePython $Python }
    catch { Stop-Chain $_.Exception.Message }
    if (-not $WindowArchive -or -not $WindowManifest) { Stop-Chain '-WindowArchive and -WindowManifest go together' }
    if (-not $Version -or -not $WindowSource) { Stop-Chain 'Independent window requires explicit -Version and -WindowSource; see tools/build/README.en.md#rotating-the-lock-for-a-new-release' }
    try { $WindowBaseline = Use-Local Baseline $null '-Baseline' -Optional }
    catch { Stop-Chain $_.Exception.Message }
}
if ($WindowReusePackage -and -not (Test-Path -LiteralPath $WindowReusePackage -PathType Leaf)) {
    Stop-Chain "-WindowReusePackage does not exist: $WindowReusePackage (the published ModAVD-<version>-win-x64.zip of the release the window was built for)"
}

# ---- 参数和本机配置
if (-not $Repository) { $Repository = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path }
$SrcRoot = Use-Local SrcRoot $SrcRoot '-SrcRoot' -Optional:$Unattended
# 桌面的 APK 和源码克隆：缺了在下面的预检（Get-LauncherPin）里走 Stop-Chain 报，不在这里未包装地 throw
# 打包指纹要读的两个外部输入（release.ps1 也从本机配置取同样的键）
$Baseline = Use-Local Baseline $null '-Baseline' -Optional
$EmuSrc = if (-not $NextOnly -and -not $WithoutWindows) { Use-Local EmuSrc $null '-EmuSrc' }
$Python = Resolve-ReleasePython $Python
# 外部程序：变量名、函数名都不和 git、gh 撞（PowerShell 不分大小写）
$GitExe = (Get-Command git -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$GhExe = (Get-Command gh -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$PwshExe = (Get-Command pwsh -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
# 版本无关的小工具（chain-sync、component-notes、next-version）用这份；随版本发的（汇总、打包、issues.json）用发版 worktree 里的
$Org = 'ModAVD'

# 只用 $args：声明了参数的话 git 的 -d、-D 会被 PowerShell 当成它的缩写吃掉；单独的 -- 要写成 '--'
function Invoke-Git { $dir = $args[0]; $rest = @($args | Select-Object -Skip 1); $o = & $GitExe -C $dir @rest; if ($LASTEXITCODE) { throw "git -C $dir $($rest -join ' ') 返回 $LASTEXITCODE" }; $o }
function Try-Git { $dir = $args[0]; $rest = @($args | Select-Object -Skip 1); $o = & $GitExe -C $dir @rest 2>$null; if ($LASTEXITCODE) { return $null }; $o }
function Invoke-Tool { $o = & $Python -I -X utf8 $Tool @args; if ($LASTEXITCODE) { throw "release_tools.py $($args[0]) 返回 $LASTEXITCODE" }; $o }
# 读 gh 的输出（只查询）
function Invoke-GhRead { $o = & $GhExe @args; if ($LASTEXITCODE) { throw "gh $($args -join ' ') 返回 $LASTEXITCODE" }; $o }
function Get-GhJson { (Invoke-GhRead @args) -join "`n" | ConvertFrom-Json }
# release.yml 给了 RELEASE_TOKEN 时，只有推送和改 GitHub 的命令用它；其余一律用只读的 GH_TOKEN
function Invoke-WithReleaseToken([scriptblock]$command) {
    if (-not $env:RELEASE_TOKEN) { return & $command }
    $reading = $env:GH_TOKEN
    try { $env:GH_TOKEN = $env:RELEASE_TOKEN; & $command } finally { $env:GH_TOKEN = $reading }
}
# 换了引擎或窗口的版本，发版 PR 里等着填回归结果的那一行（release_on_github.py 的 RESULT 认它）。正文每次整份重写：已经填好、对的还是这个头和
# 这次拼包的，原样留下；对别的头或别的包的作废
function Get-RegressionText([string]$engineBefore, [string]$windowBefore, [string]$old, [string]$head, $ci) {
    $mark = "head=$head run=$($ci.run) attempt=$($ci.attempt)"
    $line = "Regression: pending $mark"; $void = @()
    $found = @([regex]::Matches($old, '(?m)^Regression:[ \t]*(https://github\.com/ModAVD/[A-Za-z0-9._/#?=&-]+) (head=([0-9a-f]{40}) run=([1-9][0-9]*) attempt=[1-9][0-9]*)[ \t]*\r?$'))
    if ($found.Count -eq 1) {
        $was = $found[0].Groups
        if ($was[2].Value -ceq $mark) { $line = "Regression: $($was[1].Value) $mark" }
        else { $void = @('', "以前的回归结果是 $($was[3].Value.Substring(0, 12))、拼包运行 $($was[4].Value) 的，包变过，作废了：按现在的包重新回归。") }
    }
    $what = @($(if ($engineBefore) { "引擎从 $engineBefore 换到 $Version" } else { "引擎沿用 $prevTag" }),
        $(if ($windowBefore) { "窗口从 $windowBefore 换到 $Version" } else { "窗口沿用 $prevTag" })) -join '，'
    @("$what，要上机回归这次拼的包。过了，把下面一行的 pending 换成回归结果的链接（在 https://github.com/ModAVD/ 下面，比如这个 PR 里的一条评论），后面的不动，再点一次 Release 工作流，版本号填 $Version。") +
        $void + @('', $line)
}
# 改 GitHub 的命令都走这里：-DryRun 只打出来
function Invoke-GhChange {
    if ($DryRun) { Write-Host "   （试跑，不执行）gh $($args -join ' ')" -ForegroundColor DarkYellow; return $null }
    $change = $args
    $o = Invoke-WithReleaseToken { & $GhExe @change }; if ($LASTEXITCODE) { throw "gh $($args -join ' ') 返回 $LASTEXITCODE" }; $o
}
function Step([string]$m) { Write-Host "== $m" -ForegroundColor Cyan }
function Ok([string]$m) { Write-Host "   ok  $m" -ForegroundColor Green }
function Note([string]$m) { Write-Host "   $m" }
function Warn([string]$m) { Write-Host "   注意：$m" -ForegroundColor Yellow }
function Sha([string]$f) { (Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash.ToLowerInvariant() }
function Write-Lf([string]$path, [string]$text) { [IO.File]::WriteAllText($path, $text, $Utf8) }
# release/<版本>.SHA256SUMS.txt 的写法：按文件名逐字节排序，每行「哈希  名字」，LF，末尾一个换行
function Sums-Text($map) { $keys = [string[]]@($map.Keys); [Array]::Sort($keys, [StringComparer]::Ordinal); (@($keys | ForEach-Object { "$($map[$_])  $_" }) -join "`n") + "`n" }
function Test-Ancestor([string]$repo, [string]$a, [string]$b) { & $GitExe -C $repo merge-base --is-ancestor $a $b 2>$null; $LASTEXITCODE -eq 0 }
function Parse-Sums([string]$text) {
    $m = [ordered]@{}
    foreach ($line in ($text -split "`n")) { if ($line -match '^([0-9a-f]{64})  (\S.*?)\s*$') { $m[$Matches[2]] = $Matches[1] } }
    $m
}

# 新 worktree 和预检选同一个内容基线。
function Get-ReleaseBase {
    if ($ModavdBase) { return $ModavdBase }
    $ref = "refs/remotes/upstream/$ReleaseBranch"
    if (Try-Git $Repository rev-parse --verify --quiet "${ref}^{commit}") { return $ref }
    'refs/remotes/upstream/main'
}
# $commit 和工具检出之间改过的发版工具。测试和说明不影响做出来的包和记录，不算（release_on_github.py 的 TOOLS 是同一份）
function Get-ToolChanges([string]$root, [string]$commit) {
    Invoke-Git $root diff --name-only $commit HEAD '--' scripts tools/pubrel tools/local.ps1 .github/workflows/package-windows.yml `
        ':(exclude,glob)**/test[_-]*' ':(exclude)tools/pubrel/fixtures' ':(exclude)tools/pubrel/README*.md'
}
function Assert-ReleaseTools {
    $root = (Resolve-Path (Join-Path $ToolRoot '../..')).Path
    if (Invoke-Git $root status --porcelain --untracked-files=all '--' tools scripts) {
        Stop-Chain '调用方 tools/ 或 scripts/ 有未提交改动，先核对并提交或还原'
    }
    if ($DryRun) { return }
    if ($Unattended) {
        # 一次要跑一两个小时，中间 main 会前进：工具没变就接着用这一份
        if (-not (Test-Ancestor $root 'HEAD' 'refs/remotes/upstream/main')) { Stop-Chain '发版工具的提交不在 main 上' }
        # 包已经拼好了：main 上的工具再变也不影响它。包和这里的工具一不一样由 Assert-CiTools 核
        if ($PackageRun) { return }
        if (Get-ToolChanges $root 'refs/remotes/upstream/main') {
            Stop-Chain 'main 上的发版工具在这次运行开始以后变了：重新点一次 Run workflow，会用新的工具重新做'
        }
        return
    }
    if ((Invoke-Git $root rev-parse HEAD) -cne (Invoke-Git $root rev-parse --verify refs/remotes/upstream/main)) {
        Stop-Chain '发版工具检出的 HEAD 必须等于 upstream/main'
    }
}

# release-prep/<版本> 现在的头，没有就是空的。问 GitHub 要准确的名字：在 Windows 上，只差大小写的分支取下来是同一个引用
function Get-PushedHead {
    $said = & $GhExe api "repos/$Org/ModAVD/git/ref/heads/$RelBranch" 2>&1
    if ($LASTEXITCODE) {
        if ("$said" -match 'HTTP 404') { return '' }
        Stop-Chain "查不到 $RelBranch：$said"
    }
    $found = ($said -join "`n") | ConvertFrom-Json
    if ($found.ref -cne "refs/heads/$RelBranch" -or $found.object.sha -cnotmatch '^[0-9a-f]{40}$') { Stop-Chain "$RelBranch 的回答认不出：$($found.ref) $($found.object.sha)" }
    $found.object.sha
}
# 在 GitHub 上没人看着跑的那条路：接着上一次的，和不能走这条路的版本
function Initialize-Unattended {
    # 重编了引擎的是新发版线的第一版：从 main 开始，分支由 release_on_github.py 的 push 建
    if ($Version -cnotmatch '\.0$' -and -not (Try-Git $Repository rev-parse --verify --quiet "refs/remotes/upstream/$ReleaseBranch^{commit}")) {
        Stop-Chain "还没有 $ReleaseBranch：新发版线的第一版要重编引擎，版本号第三位是 0"
    }
    # 同样的输入要做出同一个提交：续跑时推上去才是同一条分支，别人的提交混不进来
    $date = "$(Invoke-Git $Repository show -s --format=%cI $Route.Head)".Trim()
    foreach ($who in 'AUTHOR', 'COMMITTER') {
        Set-Item "env:GIT_${who}_NAME" 'github-actions[bot]'
        Set-Item "env:GIT_${who}_EMAIL" '41898282+github-actions[bot]@users.noreply.github.com'
        Set-Item "env:GIT_${who}_DATE" $date
    }
    # 组件和 issue 只定一次：上一次已经推上去的接着用，不然做出来的提交就和分支上的不同。后来才有的归下一版
    $script:PushedIssues = $null
    $pushed = Get-PushedHead
    if (-not $pushed) { return }
    if (-not (Try-Git $Repository rev-parse --verify --quiet "$pushed^{commit}")) { Invoke-Git $Repository fetch -q upstream $pushed | Out-Null }
    # 已经合进发版分支的那次没算数（release_on_github.py 的 merged_pull），全部重新来
    if (Test-Ancestor $Repository $pushed $Route.Head) { return }
    $table = Try-Git $Repository show "${pushed}:release/$Version.components.json"
    if ($table -and -not (Test-Path -LiteralPath $ComponentSelection)) {
        $script:ResolvedComponents = Join-Path $WorkRoot 'components.pushed.json'
        Write-Lf $script:ResolvedComponents (($table -join "`n") + "`n")
        Note "$RelBranch 已经推过：组件沿用上面选定的"
    }
    # 没算数的那次把它的记录留在了发版分支里：包的哈希和那里的不同，才是这一次定的名单（release_on_github.py 的 issues_settled 一样）
    $sums = foreach ($at in $pushed, $Route.Head) { (Try-Git $Repository show "${at}:release/$Version.SHA256SUMS.txt") -join "`n" }
    $listed = Try-Git $Repository show "${pushed}:release/$Version.issues.json"
    if ($listed -and $sums[0] -and $sums[0] -cne $sums[1]) {
        $script:PushedIssues = @((($listed -join "`n") | ConvertFrom-Json).issues | ForEach-Object {
                @{ Issue = [int]$_.issue; Prs = @($_.prs); Kind = [string]$_.kind; Note = [string]$_.note } })
    }
}
function Assert-UnattendedInputs {
    & $Python -B -I -X utf8 (Join-Path $ToolRoot 'release_on_github.py') inputs --version $Version --repository $Repository --base $Route.Head --previous $prevTag `
        --history $History --engine-manifest $NextEngineManifest --window-manifest $WindowManifest --components $ComponentSelection `
        --platforms (@($PlatformAssets.Keys) -join ',') --output (Join-Path $WorkRoot 'inputs.json') | Out-Host
    if ($LASTEXITCODE) { Stop-Chain '这一版不能在 GitHub 上发（原因见上面）' }
}

function Get-ReleaseRoute {
    $branchRef = "refs/remotes/upstream/$ReleaseBranch"
    $base = Get-ReleaseBase
    $head = Invoke-Git $Repository rev-parse --verify "$base^{commit}"
    $unchanged = $false
    if (-not $RequireReleasePr -and $PrevBranch -ceq $ReleaseBranch -and (Try-Git $Repository rev-parse --verify --quiet "$branchRef^{commit}") -ceq $head) {
        & $GitExe -C $Repository diff --quiet $prevTag $head -- package patches incoming changelog.d manifests tools/build/window-source-lock.json tools/build/window-runtime-files.txt
        if ($LASTEXITCODE -notin 0, 1) { Stop-Chain '比较进包内容失败' }
        $unchanged = $LASTEXITCODE -eq 0
        if ($unchanged -and -not $NextOnly -and -not $WithoutWindows) {
            $buildInfo = Get-Content -Raw -LiteralPath (Join-Path $Sdk 'build-info.json') | ConvertFrom-Json
            if ($buildInfo.window_build.version -ceq $Version) { $unchanged = $false }
        }
        # An independent window built for this version is new content (its lock rotates too); one reused from an
        # earlier release (-WindowReusePackage) is not.
        if ($unchanged -and $WindowArchive -and $WindowManifest) {
            $windowBuilt = (Get-Content -Raw -LiteralPath $WindowManifest -Encoding utf8 | ConvertFrom-Json).version
            if ($windowBuilt -ceq $Version) { $unchanged = $false }
        }
    }
    @{ Head = $head; Attachments = $unchanged }
}

function New-ReleaseWorktree([string]$Path, [string]$Base) {
    Invoke-Git $Repository worktree prune | Out-Null
    if ($Route.Attachments) {
        Invoke-Git $Repository worktree add -q --detach $Path $Route.Head | Out-Null
    } else {
        if (Try-Git $Repository rev-parse --verify --quiet "refs/heads/$RelBranch") {
            Stop-Chain "$Repository 已经有本地分支 $RelBranch（不在 $Path）：先核对，不能挪用它"
        }
        Invoke-Git $Repository worktree add -q -b $RelBranch $Path $Base | Out-Null
    }
}

function Confirm-WindowReleaseWorktree([string]$VerifiedHead) {
    $wtPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Wt)
    $parent = $wtPath
    while ($parent) {
        $item = Get-Item -LiteralPath $parent -Force -ErrorAction SilentlyContinue
        if ($item -and ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            Stop-Chain "独立窗口发版 worktree 不能经过链接：$parent"
        }
        $nextParent = Split-Path $parent -Parent
        if ($nextParent -eq $parent) { break }
        $parent = $nextParent
    }
    if (-not (Test-Path -LiteralPath $wtPath)) {
        if ($VerifiedHead) { Stop-Chain '已经核验的发版 worktree 不存在；重新预检，不能改用别的工具' }
        $base = "$(Try-Git $Repository rev-parse --verify --quiet "$(Get-ReleaseBase)^{commit}")".Trim()
        if ($base -notmatch '^[a-f0-9]{40}$') { Stop-Chain '不能确定独立窗口发版 worktree 的基线提交' }
        New-ReleaseWorktree $wtPath $base
    }

    $top = "$(Try-Git $wtPath rev-parse --show-toplevel)".Trim()
    $common = "$(Try-Git $wtPath rev-parse --path-format=absolute --git-common-dir)".Trim()
    $repoCommon = "$(Try-Git $Repository rev-parse --path-format=absolute --git-common-dir)".Trim()
    if (-not $top -or [IO.Path]::GetFullPath($top) -ne [IO.Path]::GetFullPath($wtPath) -or
            -not $common -or -not $repoCommon -or [IO.Path]::GetFullPath($common) -ne [IO.Path]::GetFullPath($repoCommon) -or
            "$(Try-Git $wtPath branch --show-current)" -cne $RelBranch -or (Try-Git $wtPath rev-parse --verify --quiet MERGE_HEAD)) {
        Stop-Chain "$Wt 不是此仓库的干净发版分支 $RelBranch；先核对，不会借用或合并其他 worktree"
    }
    $head = "$(Invoke-Git $wtPath rev-parse HEAD)".Trim()
    if (($VerifiedHead -and $head -cne $VerifiedHead) -or ($Route.Attachments -and $head -cne $Route.Head)) {
        Stop-Chain "$Wt 自独立窗口预检后变更了提交；重新预检，不能沿用旧核验"
    }
    $upRef = "refs/remotes/upstream/$ReleaseBranch"
    $up = Try-Git $Repository rev-parse --verify --quiet "$upRef^{commit}"
    if ($Unattended -and $up -and -not (Test-Ancestor $wtPath $up $head)) {
        Stop-Chain "$ReleaseBranch 在做这一版的时候进了提交：关掉发版 PR（有的话）、删掉 $RelBranch，再点一次 Run workflow，版本号填 $Version，会重新做"
    }
    if ($up -and -not $ModavdBase -and -not (Test-Ancestor $wtPath $up $head)) {
        $worktreeArg = "'" + $wtPath.Replace("'", "''") + "'"
        $fetchRef = "refs/heads/$($ReleaseBranch):$upRef"
        Stop-Chain (@(
            "$Wt 未同步 $ReleaseBranch；独立窗口发版链不会自动合并。请在 PowerShell 核对："
            "  git -C $worktreeArg status --short --branch"
            "  git -C $worktreeArg remote get-url upstream"
            "工作区干净、当前是 $RelBranch、upstream 确认是官方 ModAVD 仓库后，手动并入发版分支（不用 rebase）："
            "  git -C $worktreeArg fetch --no-tags upstream '$fetchRef'"
            "  git -C $worktreeArg merge --no-ff --no-edit '$upRef'"
            "fetch 失败就先停；若有冲突，先解决并完成合并。工作区干净后，按原参数和 -WorkRoot 重跑；仍会重新核验窗口源码锁。"
        ) -join [Environment]::NewLine)
    }
    if (Invoke-Git $wtPath --no-optional-locks -c core.fsmonitor=false status --porcelain --untracked-files=all '--' manifests/window.xml patches tools/build/window-source-lock.json tools/build/window-runtime-files.txt) {
        Stop-Chain "$Wt 的独立窗口登记有未提交改动"
    }
    if ($RegisteredInputs -and -not $script:WindowProofTaken) {
        # 核对窗口来源要的公开提交按发版 worktree 里的锁取；窗口沿用更早版本的，再取那一版发布的整包
        # 没有本机的源码基准时，连它一起取（不给 --parts 就是全部）
        $parts = @(if (-not $Unattended -or (Test-Path -LiteralPath (Join-Path $WindowBaseline 'SHA256SUMS-sources.txt'))) { '--parts', 'window-source' })
        Get-RegisteredFiles ($parts + @('--content', $wtPath)) $InputRoot
        Set-RegisteredPaths
        $script:WindowProofTaken = $true
    }
    Confirm-WindowRegistration $wtPath
    if ((Invoke-Git $wtPath rev-parse HEAD) -cne $head) { Stop-Chain "$Wt 在独立窗口核验期间变更了提交" }
    return $head
}

# ---- 登记表 config\package-inputs.json：Windows 的引擎、窗口、共享文件，和别的平台打好的包
$InputTable = Join-Path $ToolRoot 'config\package-inputs.json'
function Read-InputTable { Get-Content -LiteralPath $InputTable -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable }
function Get-RegisteredFiles([string[]]$options, [string]$folder) {
    & $Python -B -I -X utf8 (Join-Path $ToolRoot 'package_inputs.py') --version $Version @options --output $folder | Out-Host
    if ($LASTEXITCODE) { Stop-Chain '按 config\package-inputs.json 取成品没成（原因见上面）' }
}
function Set-RegisteredPaths {
    foreach ($entry in (Get-PackageInputPaths $InputRoot).GetEnumerator()) { Set-Variable -Scope Script -Name $entry.Key -Value $entry.Value }
}
# 正式发版给了路径时，文件要和登记的是同一份
function Assert-RegisteredInputs {
    $table = Read-InputTable
    $groups = @{ NextEngine = 'engine'; NextEngineManifest = 'engine'; WindowArchive = 'window'; WindowManifest = 'window'
        NextSharedRuntime = 'shared'; NextSharedSources = 'shared' }
    foreach ($name in $groups.Keys) {
        $file = Get-Variable -Scope Script -Name $name -ValueOnly
        if ((Sha $file) -cnotin @($table['win-x64'][$groups[$name]].files.Values)) {
            Stop-Chain "-$name 不是登记的成品：先传到 ModAVDPrebuilts，再在 config\package-inputs.json 登记；不给路径就按登记的取"
        }
    }
}
# 登记时没写版本的包，以前哪一版带过同一份；没带过是空的
function Get-CarriedTag([string]$platform) {
    $tag = & $Python -B -I -X utf8 (Join-Path $ToolRoot 'platform_packages.py') carried --version $Version --platform $platform --repository $Repository
    if ($LASTEXITCODE) { Stop-Chain "查不出 $platform 登记的包以前带过没有（原因见上面）" }
    "$tag".Trim()
}
# Windows 以外的平台，这一版带哪些：登记表里每个平台一行，写明带不带、从哪里取。给了目录就只看目录
function Get-PlatformPlan {
    if ($DesktopAssets) {
        foreach ($folder in $DesktopAssets) {
            $folder = (Resolve-Path -LiteralPath $folder).Path
            $found = @(Get-ChildItem -LiteralPath $folder -Name | Where-Object { $_ -cmatch "^ModAVD-$([regex]::Escape($Version))-(.+)-sources\.tar\.gz`$" } | ForEach-Object { $Matches[1] })
            if ($found.Count -ne 1) { Stop-Chain "$folder 里要正好有一个平台 $Version 版的包和它的源码包" }
            [pscustomobject]@{ Platform = $found[0]; Folder = $folder; Included = $true; Text = "带，取自目录 $folder（没有登记，只能试包）" }
        }
        return
    }
    $table = Read-InputTable
    foreach ($platform in @($table.Keys | Where-Object { $_ -cne 'win-x64' -and $table[$_] -is [Collections.IDictionary] } | Sort-Object)) {
        $entry = $table[$platform]
        if ($entry.package -and -not $entry.Contains('version')) {
            # 版本号只在拼包的那次运行里盖一次，草稿也从那里取
            $before = Get-CarriedTag $platform
            $included = -not $before -and $OnGitHub -and -not $WithoutWindows -and -not $Route.Attachments
            $text = if ($included) { "带，取自 $($entry.package.repo) $($entry.package.tag)，登记时没写版本，拼包时盖上 $Version" }
                elseif ($before) { "不带（登记的包 $before 已经带过，没有换过）" }
                else { '不带（登记时没写版本，只有在 GitHub 上拼 Windows 包的版本盖得上；这一版要带，就按它重新打包，写上 version 登记）' }
        } else {
            $included = $entry.version -ceq $Version -and [bool]$entry.package
            $text = if ($included) { "带，取自 $($entry.package.repo) $($entry.package.tag)" }
                elseif ($entry.Contains('version') -and $entry.version -cne $Version) { "不带（登记表里是 $($entry.version)）" } else { '不带（还没有登记打好的包）' }
        }
        [pscustomobject]@{ Platform = $platform; Folder = ''; Included = $included; Text = $text }
    }
}
# 别的平台的包不下载：大小和哈希由 GitHub 说，内容在登记时由 desktop-package.yml 核过。返回：平台 -> 它的记录。
# 登记时没写版本的，这里只记登记，盖好版本的文件在拼包的那次运行里，记录跟着它的别的记录来（platforms\<平台>.json）
function Get-PlatformAssets([object[]]$plan) {
    $assets = [ordered]@{}
    foreach ($p in $plan | Where-Object Included) {
        if ($assets.Contains($p.Platform)) { Stop-Chain "$($p.Platform) 给了两个目录" }
        $record = Join-Path $WorkRoot "platforms\$($p.Platform).json"
        $from = if ($p.Folder) { '--assets', $p.Folder } else { '--platform', $p.Platform }
        & $Python -B -I -X utf8 (Join-Path $ToolRoot 'platform_packages.py') record --version $Version @from --output $record | Out-Host
        if ($LASTEXITCODE) { Stop-Chain "$($p.Platform) 的包没过核对（原因见上面）" }
        $assets[$p.Platform] = $record
    }
    $assets
}

# Validate both user-supplied versions and versions from tags before deriving a branch.
function Get-ReleaseVersionLine([string]$version) {
    $parts = [regex]::Match($version, '\A(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\z')
    if (-not $parts.Success) { throw "版本号不是 X.Y.Z：$version" }
    "$($parts.Groups[1].Value).$($parts.Groups[2].Value)"
}

# ---- 版本、目录、状态
$MinorReason = $MinorReason.Trim()
$MajorReason = $MajorReason.Trim()
if ($MajorReason -and -not $Version) { throw '给 -MajorReason 时也要给 -Version X.0.0' }
if ($MajorReason -and $MinorReason) { throw '不能同时给 -MajorReason 和 -MinorReason' }
# pwsh -File 把 `-KeepIncoming a,b` 当成一个字符串（同 release.ps1）
$KeepIncoming = @($KeepIncoming | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ } | Sort-Object -Unique)
function Initialize-History {
    $opts = @(if ($NoFetch) { '--offline-components' })
    $script:prevTag = Invoke-Tool prepare-history --repository $Repository --output $History @opts
    $script:PreviousDir = Join-Path $History $prevTag
}
$History = Join-Path $(if ($WorkRoot) { $WorkRoot } else { Use-Local TempRoot $null '-WorkRoot' }) 'history'
if (-not $Version) {
    if (-not $NoFetch) { Invoke-Git $Repository fetch -q upstream --tags --prune | Out-Null }
    Initialize-History
    # 新引擎重编进第二位（0.54 起）：带了 -NextEngineManifest 就按成品标记的版本判断是不是这一版重编的
    $nvArgs = @(if ($NextEngineManifest) { '--next-engine-manifest', $NextEngineManifest })
    $Version = Invoke-Tool next-version --changelog (Join-Path $PreviousDir "changelog.json") --build $Build --repository $Repository "--minor-reason=$MinorReason" @nvArgs | Select-Object -Last 1
    if ($Version -cnotmatch '\A(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\z') {
        throw "算不出版本号：$Version；请给 -Version X.Y.Z"
    }
}
if ($NextOnly -and $updaterVersion -ge [version]$Version) {
    Stop-Chain '-MinUpdater must be strictly older than the Next-only package'
}
$ReleaseVersionLine = Get-ReleaseVersionLine $Version
$BuildFull = if ($Build -match '^\d+\.\d+$') { "$Build.0" } else { $Build }
$ReleaseBranch = "release/$ReleaseVersionLine"
$RelBranch = "release-prep/$Version"
# 新引擎在 ModAVDQemu 里的分支和标签（next/release/<X>.<Y>、next-v<版本>）；goldfish 沿用 release/<X>.<Y>、v<版本>
$NextReleaseBranch = "next/release/$ReleaseVersionLine"
$NextTag = "next-v$Version"
# 只编窗口时窗口自己的补丁组（window/<仓库>/<版本>）回放进三个源码仓库的 window/release/<X>.<Y>、window-v<版本>
$WindowReleaseBranch = "window/release/$ReleaseVersionLine"
$WindowTag = "window-v$Version"
# 不给 -Sdk 时的默认 SDK。只换了窗口程序的 SDK（build-sdk.ps1 -WindowOnly）叫 sdk-<构建号>-w<版本>：有这一版的就用它。
# 没有这一版的、却有别的 sdk-<构建号>-w*（窗口编给了别的版本号，或这一版忘了编）时停下要求给 -Sdk：退回 sdk-<构建号>
# 会把那份构建自带的旧 fishtank.exe 打进包（ModAVD#667 审查 P2-1）。一个 -w 都没有才是经典 SDK 本身。
function Get-DefaultSdk([string]$emuSrc, [string]$buildFull, [string]$version, [bool]$standaloneWindow = $false) {
    # A paired independent window replaces the root executable itself; it needs the plain classic SDK.
    if ($standaloneWindow) {
        $classic = Join-Path $emuSrc "sdk-$buildFull"
        if (-not (Test-Path -LiteralPath $classic -PathType Container)) {
            throw "独立窗口归档需要经典基础 SDK：缺少 $classic；请用 -Sdk 指定完整经典 SDK，不要使用 -w SDK"
        }
        return $classic
    }
    $windowSdk = Join-Path $emuSrc "sdk-$buildFull-w$version"
    if (Test-Path -LiteralPath $windowSdk -PathType Container) { return $windowSdk }
    $others = @(Get-ChildItem -LiteralPath $emuSrc -Directory -Filter "sdk-$buildFull-w*" -ErrorAction SilentlyContinue | ForEach-Object Name | Sort-Object)
    if ($others) {
        throw "没有这一版的窗口 SDK sdk-$buildFull-w$version，却有 $($others -join '、')：用 build-sdk.ps1 -WindowOnly -Version $version 编这一版的，或者确认要沿用哪一份后用 -Sdk 指定 / no window SDK for $version but $($others -join ', ') exist: build one or pass -Sdk"
    }
    Join-Path $emuSrc "sdk-$buildFull"
}
if (-not $NextOnly -and -not $WithoutWindows -and -not $Sdk) { $Sdk = Get-DefaultSdk $EmuSrc $BuildFull $Version ([bool]$WindowArchive) }
if (-not $WorkRoot) { $WorkRoot = Join-Path (Use-Local TempRoot $null '-WorkRoot') "rel-$Version" }
$Wt = Join-Path $WorkRoot 'ModAVD'
New-Item -ItemType Directory -Force $WorkRoot, (Join-Path $WorkRoot 'logs') | Out-Null
$StatePath = Join-Path $WorkRoot 'chain-state.json'
$State = if (Test-Path -LiteralPath $StatePath) { Get-Content -LiteralPath $StatePath -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable } else { @{} }
if ($State.version -and $State.version -ne $Version) { throw "$StatePath 是 $($State.version) 的；这一版用另一个 -WorkRoot" }
$State.version = $Version; $State.build = $BuildFull; $State.minor_reason = $MinorReason
if ($MajorReason) { $State.major_reason = $MajorReason } else { $State.Remove('major_reason') | Out-Null }
if (-not $State.stages) { $State.stages = @{} }
function Save-State { Write-Lf $StatePath ($State | ConvertTo-Json -Depth 8) }
function Done([string]$stage, $data = $null) { $State.stages[$stage] = @{ at = (Get-Date).ToString('s'); data = $data }; Save-State }
$PlanPath = Join-Path $WorkRoot "publish-$Version.psd1"
$OutputRoot = Join-Path $WorkRoot 'package'
$Output = Join-Path $OutputRoot "$BuildFull-v$Version"
$InputRoot = Join-Path $WorkRoot 'inputs'
# 接了 GitHub 拼的包以后续跑不用再给；要改回本机打包就换新工作目录
if (-not $PackageRun) { $PackageRun = [string]$State.packageRun }
if ($PackageRun) {
    if (-not $NextOnly) { Stop-Chain '-PackageRun 只和 -NextOnly 一起用' }
    if ($PackageRun -notmatch '^[1-9][0-9]*$' -and -not ($DryRun -and (Test-Path -LiteralPath $PackageRun))) {
        Stop-Chain '-PackageRun 要给 package-windows.yml 的运行号；本机的记录说不清来历，只能在 -DryRun 下用'
    }
    foreach ($name in 'ComponentsDir', 'KernelsuNextDir', 'NoNextBridge') {
        if (Get-Variable -Name $name -ValueOnly) { Stop-Chain "-PackageRun 不和 -$name 一起用：GitHub 上拼包时没有这一项，改在本机打包" }
    }
}
# 在 GitHub 上拼的包本机不用私有规则扫：用的是已经公开的 Release，更新说明合 PR 时扫过。拼之前先跑到 changelog 的也算。
# 只有手写的 -Note、-NoteEn 和版本理由（交给工作流就公开了）是新的，给了才要规则
$OnGitHub = [bool]$PackageRun -or $Until -cin 'plan', 'changelog'
function Get-ByHand { @(@($Note) + @($NoteEn) + $MinorReason + $MajorReason | Where-Object { $_ }) }
$PrivateRules = ''
if (-not $OnGitHub -or (Get-ByHand)) {
    $PrivateRules = if ($env:MODAVD_PRIVATE_RULES) { $env:MODAVD_PRIVATE_RULES } else { Use-Local PrivateRules $null '-PrivateRules' }
    $PrivateRules = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($PrivateRules)
}
if ($ComponentsDir -and $ComponentCache) { Stop-Chain 'Give -ComponentsDir or -ComponentCache, not both' }
if (-not ($ComponentsDir -or $ComponentCache)) { $ComponentCache = Join-Path $OutputRoot 'components' }
if ($ComponentsDir -and (Test-Inside $ComponentsDir @($Output))) {
    Stop-Chain 'Offline component inputs cannot be inside the release output'
}
if ($ComponentCache -and (Test-Inside $ComponentCache @($Repository, $Wt, $Output))) {
    Stop-Chain 'The component cache cannot be in a release checkout or owned package output'
}
$ComponentSelection = Join-Path $WorkRoot 'components.resolved.json'
if ($RefreshComponents -and ($ResolvedComponents -or $ComponentsDir -or $NoFetch)) {
    Stop-Chain '-RefreshComponents requires online resolution and no supplied component table'
}
$componentOptions = @(if ($ComponentsDir) { '-ComponentsDir', $ComponentsDir } else { '-ComponentCache', $ComponentCache })
$componentOptions += @('-ResolvedComponents', $ComponentSelection)
$log = Join-Path $WorkRoot "logs\chain-$(Get-Date -Format 'yyyyMMdd-HHmmss').log"
Start-Transcript -LiteralPath $log -UseMinimalHeader | Out-Null
Write-Host "ModAVD $Version（构建 $BuildFull，发版分支 $ReleaseBranch）；工作目录 $WorkRoot$(if ($DryRun) { '；试跑：什么都不离开本机' })"

function Initialize-ReleaseComponents {
    $selectArgs = @('resolve-components', '--version', $Version, '--repository', $Wt, '--output', $ComponentSelection)
    foreach ($number in $RequiredManagerPr) { $selectArgs += @('--required-manager-pr', "$number") }
    if ($ResolvedComponents) { $selectArgs += @('--resolved-components', $ResolvedComponents) }
    if ($ComponentsDir) { $selectArgs += @('--components-dir', $ComponentsDir) }
    if ($NoFetch) { $selectArgs += '--offline-components' }
    if ($RefreshComponents) {
        if ($State.pr.number -or $State.remoteWriteStarted -or $ReviewedHead) {
            Stop-Chain '组件刷新不能与既有远端写入或 ReviewedHead 混用；保留原候选，核实远端后使用新的工作目录'
        }
        $selectArgs += '--refresh-components'
    }
    & $Python -I -X utf8 $Tool @selectArgs
    if ($LASTEXITCODE) { Stop-Chain '无法解析本版组件 Release；现有解析表不会被失败的刷新替换' }
}
function Read-ReleaseComponents {
    if ($ComponentSelectionSha -and (Sha $ComponentSelection) -cne $ComponentSelectionSha) {
        Stop-Chain '本轮组件解析表在发版链运行期间被改动；核对后重跑'
    }
    Get-Content -LiteralPath $ComponentSelection -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
}

function Get-Fork([string]$repo) {
    if ($Unattended) { return $Org }   # origin 就是主仓，release-prep/ 分支推在主仓里
    $origin = Invoke-Git $repo remote get-url origin
    if ("$origin" -notmatch 'github\.com[:/]([^/]+)/') { throw "$repo 的 origin 不是 GitHub 上的 fork：$origin" }
    if ($Matches[1] -eq $Org) { throw "$repo 的 origin 是组织仓库，不往那里推：改成你的 fork" }
    $Matches[1]
}
# upstream 的发版分支按全名单独取：临时检出的 fetch 规则可能只写了 main（0.54.1 的 125-054），普通 fetch 取不到 release/<X>.<Y>，
# 后面就当它不存在、去 main 头上重建（gh api 失败）。upstream 确实没有这条分支（ls-remote 退出码 2）就不取，留下的旧远端引用删掉。
function Fetch-ReleaseBranch([string]$repo) {
    if ($NoFetch) { return }
    $ref = "refs/heads/$ReleaseBranch"
    $tracking = "refs/remotes/upstream/$ReleaseBranch"
    & $GitExe -C $repo ls-remote --exit-code upstream $ref *> $null
    $rc = $LASTEXITCODE
    if ($rc -eq 2) {
        if (Try-Git $repo rev-parse --verify --quiet $tracking) { Invoke-Git $repo update-ref -d $tracking | Out-Null }
        return
    }
    if ($rc) { throw "git -C $repo ls-remote upstream $ref 返回 $rc" }
    Invoke-Git $repo fetch -q upstream "+${ref}:$tracking" | Out-Null
}
function Fetch-Upstream([string]$repo, [switch]$WithReleaseBranch) {
    Invoke-Git $repo fetch -q upstream --tags --prune | Out-Null
    if ($WithReleaseBranch) { Fetch-ReleaseBranch $repo }
}

# fork 上某个分支开进 base 的 PR（开着的或已经合了的）
function Find-Pr([string]$full, [string]$head, [string]$base, [string]$owner) {
    @(Get-GhJson pr list --repo $full --head $head --base $base --state all --json 'number,state,headRepositoryOwner,url' |
        Where-Object { $_.headRepositoryOwner.login -eq $owner -and $_.state -ne 'CLOSED' }) | Select-Object -First 1
}
# 要发出去的文字（PR 正文、要先推上去的更新内容）：私有规则扫过 0 失败才用
$Scanner = Join-Path $PSScriptRoot '..\..\scripts'
function Test-Privacy([string[]]$files) {
    $code = "import os, sys; os.environ['MODAVD_PRIVATE_RULES'] = sys.argv[1]; sys.path.insert(0, sys.argv[2]); import privacy as p; assert p.PRIVATE_RULES_LOADED; r = p.scan_files([(f, f) for f in sys.argv[3:]], p.Path(p.__file__).with_name('privacy-allowlist.json')); print(len(r['failures']), 'failures'); [print(x['file'], x['rule']) for x in r['failures']]; sys.exit(1 if r['failures'] else 0)"
    $o = & $Python -I -X utf8 -c $code $PrivateRules (Resolve-Path $Scanner).Path @files
    if ($LASTEXITCODE) { Stop-Chain "要发出去的文字没过私有规则扫描：$($o -join '；')" }
}
# 组件 PR 的正文
function New-BodyFile([string]$name, [string]$text) {
    $f = Join-Path $WorkRoot "pr-$name.md"; Write-Lf $f $text; Test-Privacy @($f); $f
}
# PowerShell 把弯引号也当引号，要用它自己的转义
function Q([string]$s) { "'" + [Management.Automation.Language.CodeGeneration]::EscapeSingleQuotedStringContent($s) + "'" }
$Placeholder = '发布前填写'
$GoExe = if ($env:MODAVD_GO) { $env:MODAVD_GO } else { (Get-Command go -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source }

# ModAVD 的发版 worktree：分支 release-prep/<版本>，从 upstream 的 release/<X>.<Y>（没有就从 main 头）；那条分支前进了就并进来
# 上游发版分支并进来以后 HEAD 变了：组包摘要要是记在合并前的 HEAD 上（同一份工作树改动），就按新 HEAD 重算摘要、
# 作废打包；别的变化仍然停下，并说清怎么恢复。
function Sync-PackageAfterMerge([string]$before, [string]$upstream, [switch]$Manual) {
    $pk = $State.stages.package
    if (-not $pk -or -not $pk.data -or -not $pk.data.worktree) { return }
    $head = "$(Invoke-Git $Wt rev-parse HEAD)".Trim()
    if ($head -ceq $before) { return }
    $recover = "核对 $Wt 的改动（git status）；确认只是这次自动合并、没有别的改动，就 git -C $Wt reset --merge $before 退回合并前的 HEAD 再跑"
    $parents = @("$(Invoke-Git $Wt rev-list --parents -n 1 $head)".Trim() -split ' ')
    if ($Manual) {
        # 上次照提示手动解了冲突：只认双亲合并，第二父必须是上游头。解冲突期间上游又前进了，
        # 则只认当时确实冲突过、仍在这条上游历史里的提交。第一父和剩余改动一起核对旧摘要。
        if ($parents.Count -ne 3) { return }
        if ($parents[2] -cne $upstream -and
            ($parents[2] -cne $pk.data.conflictedUpstream -or -not (Test-Ancestor $Wt $parents[2] $upstream))) { return }
        $before = $parents[1]
    } elseif ($head -cne $upstream) {
        # 合并提交：第一父是合并前的 HEAD，第二父是并进来的上游分支头；快进时 HEAD 直接就是上游分支头。
        if ($parents.Count -ne 3 -or $parents[1] -cne $before -or $parents[2] -cne $upstream) {
            Stop-Chain "$Wt 的 HEAD 从 $($before.Substring(0, 12)) 变成了 $($head.Substring(0, 12))，不是这次并上游 $ReleaseBranch（$($upstream.Substring(0, 12))）的结果：$recover"
        }
    }
    $key = Get-PackageWorktreeKey ([bool]$pk.data.filling) $head $before $pk.data.worktree
    if (-not $key) {
        # 试认手动合并时也可能是已记过的 HEAD 或有额外改动；交给后面的常规检查，不能改写摘要。
        if ($Manual) { return }
        Stop-Chain "$Wt 的 HEAD 从 $($before.Substring(0, 12)) 变成 $($head.Substring(0, 12))（并入了上游 $ReleaseBranch），工作树改动和记下的摘要对不上：$recover"
    }
    $pk.data.worktree = $key
    $pk.data.repack = $true
    $pk.data.Remove('conflictedUpstream')
    Save-State
    Ok "HEAD 并入上游 $ReleaseBranch 后变了：工作树摘要按 $($head.Substring(0, 12)) 重算，打包作废重打"
}
function Open-ReleaseWorktree {
    $up = "$(Try-Git $Repository rev-parse --verify --quiet "refs/remotes/upstream/$ReleaseBranch^{commit}")".Trim()
    if (-not (Test-Path -LiteralPath $Wt)) {
        $base = Get-ReleaseBase
        if (-not $up -and -not $ModavdBase) { Warn "upstream 还没有 $ReleaseBranch：从 main 头开，开发版 PR 前在 main 头上建它" }
        New-ReleaseWorktree $Wt $base
        Ok "$Wt（$(if ($Route.Attachments) { '分离 HEAD' } else { $RelBranch })，从 $base）"
        return
    }
    $branch = "$(Invoke-Git $Wt branch --show-current)".Trim()
    if ($branch -ne $RelBranch) { Stop-Chain "$Wt 不在 $RelBranch 上（在 $branch）" }
    if ($Route.Attachments) {
        if ((Invoke-Git $Wt rev-parse HEAD) -cne $Route.Head) { Stop-Chain '发版分支头已变，换新工作目录重新组包' }
        return
    }
    if ($up -and -not $ModavdBase) { Sync-PackageAfterMerge -upstream $up -Manual }
    if ($up -and -not $ModavdBase -and -not (Test-Ancestor $Wt $up 'HEAD')) {
        Note "upstream 的 $ReleaseBranch 前进了，并进 $RelBranch"
        # 先在旧 HEAD 上处理 manifests/、incoming/：它们只能对着合并前的摘要认出来，合并以后再核就对不上、回退合并也绕回来；
        # 暂存的 incoming/ 删除还会让 git merge 直接拒绝。包做完了（摘要对得上）就撤回这两处产物、记下要重打；
        # 没做完（摘要对不上，或者第一次组包就失败、还没有摘要）就按中途产物核对后还原。还核不上就在合并前停下。
        $pk = $State.stages.package
        $saved = $pk -and $pk.data -and $pk.data.worktree
        if (@(Invoke-Git $Wt status --porcelain --untracked-files=all '--' manifests incoming)) {
            if ($saved -and (Test-PackageWorktree $pk)) { Undo-PackageDirs $pk }
            else { Restore-PackageDirs $pk | Out-Null }
        }
        if ($saved -and -not (Test-PackageWorktree $pk)) {
            Stop-Chain "$Wt 有记下的工作树摘要以外的改动，没有并上游 $ReleaseBranch：核对后再跑；如果只是 release.ps1 留下的 manifests/、incoming/ 中途产物，确认后 git checkout HEAD -- manifests incoming 加 git clean -fd -- manifests incoming 还原"
        }
        $before = "$(Invoke-Git $Wt rev-parse HEAD)".Trim()
        & $GitExe -C $Wt merge -q --no-edit "refs/remotes/upstream/$ReleaseBranch"
        if ($LASTEXITCODE) {
            # 合并没开始（比如工作区、暂存区的改动挡住了）就没有 MERGE_HEAD，不用 --abort
            $mergeHead = Try-Git $Wt rev-parse -q --verify MERGE_HEAD
            if ($mergeHead) {
                & $GitExe -C $Wt merge --abort
                if ($saved -and $mergeHead -ceq $up) {
                    $pk.data.conflictedUpstream = $up
                    Save-State
                }
            }
            Stop-Chain "把 upstream 的 $ReleaseBranch 并进 $RelBranch 没成：可能有冲突，也可能是工作区或暂存区里还有改动（git -C $Wt status）；在 $Wt 里自己并好再跑"
        }
        Sync-PackageAfterMerge $before $up
    }
    Ok "$Wt（$RelBranch，$(Invoke-Git $Wt rev-parse --short=12 HEAD)）"
}

# 组件上最新的发布 tag（不高于这一版）
# 应用列表桌面：APK、源码克隆和固定的提交（config/launcher.json）、校验和对得上才往下走。开头预检和 package 阶段用这同一个函数，
# $toolPath 是 release_tools.py（预检在发版 worktree 还没有时用本检出的，package 用 worktree 里的）。缺键、不符都走 Stop-Chain 给出怎么办
# 打包要的组件文件：这一版重发的用上面出的产物；沿用的从它上一版的 GitHub Release 下载，按那个 tag 的校验表核
# 目录下所有文件的「相对路径=哈希」，相对路径（用 /）逐字节排序、用 ; 连起来；没有这个目录就是空串
function Get-TreeHash([string]$dir) {
    if (-not $dir -or -not (Test-Path -LiteralPath $dir -PathType Container)) { return '' }
    $root = (Resolve-Path -LiteralPath $dir).Path
    $byRel = [Collections.Generic.Dictionary[string, string]]::new([StringComparer]::Ordinal)
    foreach ($f in Get-ChildItem -LiteralPath $root -File -Recurse -Force) { $byRel[[IO.Path]::GetRelativePath($root, $f.FullName).Replace('\', '/')] = $f.FullName }
    $keys = [string[]]@($byRel.Keys); [Array]::Sort($keys, [StringComparer]::Ordinal)
    @($keys | ForEach-Object { "$_=$(Sha $byRel[$_])" }) -join ';'
}
# patches/series.json 里 engine/ 各组（目录、仓库、基线提交、补丁数、回放后的树）：新引擎照这些组编，计划变了就不能沿用旧包。
# 读不出来时给一个正常值里不会出现的标记；真正的错误由打包时的 release_tools.py 报。
function Get-NextSeriesKey([string]$path) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return 'missing' }
    try { $rows = @(Get-Content -LiteralPath $path -Raw -Encoding utf8 | ConvertFrom-Json) } catch { return 'invalid' }
    $keys = [string[]]@($rows | Where-Object { "$($_.dir)" -cmatch '^(engine|next)/' } |
        ForEach-Object { "$($_.dir)|$($_.repo)|$($_.base)|$($_.count)|$($_.tree)" })
    if (-not $keys.Count) { return 'none' }
    [Array]::Sort($keys, [StringComparer]::Ordinal)
    $keys -join ';'
}
# 上一版的发版里有没有带新引擎：读它 tag 上 patches/BASE.md「新一代引擎」的版本表，有行就是带过
# （和 release_tools.py 里 check_next_engine_carried 的护栏同一个判断）。读不到（tag 没取、文件不在）当作没有上一版。
function Test-NextEngineShipped {
    $text = try { (Invoke-Git $Repository show "${prevTag}:patches/BASE.md") -join "`n" } catch { return $false }
    $lines = @(($text -replace "`r`n", "`n") -split "`n")
    $start = -1
    for ($i = 0; $i -lt $lines.Count; $i++) { if ($lines[$i].StartsWith('## 新一代引擎')) { $start = $i; break } }
    if ($start -lt 0) { return $false }
    $end = $lines.Count
    for ($i = $start + 1; $i -lt $lines.Count; $i++) { if ($lines[$i].StartsWith('## ')) { $end = $i; break } }
    $header = -1
    for ($i = $start; $i -lt $end; $i++) {
        if (-not $lines[$i].StartsWith('|')) { continue }
        $cell = ($lines[$i].Trim().Trim('|') -split '\|')[0].Trim()
        if ($cell -in '版本', '新引擎版本') { $header = $i; break }
    }
    if ($header -lt 0 -or $header + 1 -ge $end -or -not $lines[$header + 1].StartsWith('| --- ')) { return $false }
    if ($header + 2 -ge $end) { return $false }
    [bool](@($lines[($header + 2)..($end - 1)] | Where-Object { $_.StartsWith('|') }).Count)
}
# 打包输入的指纹：任何一项变了就重打
function Get-PackageFingerprint {
    $in = [ordered]@{ version = "$BuildFull $Version"; minor_reason = $MinorReason }
    if ($NextOnly) {
        $in['next-only'] = $true
        $in['min-updater'] = $MinUpdater
        $in['file:NextSharedRuntime'] = Sha $NextSharedRuntime
        $in['file:NextSharedSources'] = Sha $NextSharedSources
    } else {
        $in['sdk'] = Sha (Join-Path $Sdk 'build-info.json')
    }
    # 留在 incoming/ 的主题决定组包时收录哪些、发版提交删哪些
    if ($MajorReason) { $in['major_reason'] = $MajorReason }
    $in['keep-incoming'] = $KeepIncoming -join ','
    $in['modavd:package'] = "$(Try-Git $Wt rev-parse HEAD:package)".Trim()
    # GitHub 上拼好的包按运行和 artifact 认，不随工具和发版提交变：导入时已经和它们对过，提交记录以后不用重来
    if ($CiPackage) { $in['ci-package'] = @($CiPackage.run, $CiPackage.attempt, $CiPackage.digest, $CiPackage.content) -join ' ' }
    foreach ($p in 'scripts', 'tools/pubrel', 'tools/local.ps1') {
        if (-not $CiPackage) { $in["modavd:$p"] = "$(Try-Git $ToolRoot rev-parse "HEAD:$p")".Trim() }
    }
    $in['changelog'] = Sha $Changelog
    if ($Route.Attachments) { $in['release-head'] = $Route.Head }
    # 每次读完整棵树，免得同名、等长、保留时间戳的替换漏掉。状态里只存汇总哈希。
    if (-not $NextOnly) {
        $tree = Get-TreeHash (Join-Path $Sdk 'emulator')
        $in['emulator'] = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($Utf8.GetBytes($tree)))
    }
    if (-not $CiPackage) { $in['private-rules'] = Sha $PrivateRules }
    $in['component-resolution'] = Sha $ComponentSelection
    # Offline fixture inputs are not immutable Release objects. Reuse must also bind their bytes.
    if ($ComponentsDir) { $in['offline-components'] = Get-TreeHash $ComponentsDir }
    $in['no-next-bridge'] = [bool]$NoNextBridge
    # 新引擎是可选的：带没带，以及成品和清单各自的哈希，都进指纹（路径在预检里核过，不会把「没给」和「给了一个不存在的」算成一样）
    $in['next-engine'] = [bool]$NextEngine
    if ($RequireRebuiltEngine) { $in['require-rebuilt-engine'] = $true }
    if ($script:EngineReusePlan.version) { $in['engine-reuse'] = $script:EngineReusePlan | ConvertTo-Json -Compress -Depth 12 }
    $in['file:NextEngine'] = if ($NextEngine) { Sha $NextEngine } else { '' }
    $in['file:NextEngineManifest'] = if ($NextEngineManifest) { Sha $NextEngineManifest } else { '' }
    if ($WindowArchive) {
        $in['file:WindowArchive'] = Sha $WindowArchive
        $in['file:WindowManifest'] = Sha $WindowManifest
        # Only a reused window has this key, so a rebuilt window's fingerprint stays as before.
        if ($WindowReusePackage) { $in['file:WindowReusePackage'] = Sha $WindowReusePackage }
        foreach ($p in 'tools/build/window-source-lock.json', 'tools/build/window-runtime-files.txt',
            'manifests/window.xml', 'patches/series.json', 'patches/BASE.md') {
            if ($CiPackage -and $p.StartsWith('patches/')) { continue }
            $in["modavd:$p"] = "$(Try-Git $Wt rev-parse "HEAD:$p")".Trim()
        }
    }
    if ($KernelsuNextDir) { $in['kernelsu-next'] = Get-TreeHash $KernelsuNextDir }
    # 新引擎的补丁计划（patches/series.json 的 engine/ 组）：成品照这些组编，只改了计划、旧 ZIP 和清单不动时也不能沿用旧包
    $in['patch-next'] = if ($NextEngine) { Get-NextSeriesKey (Join-Path $Wt 'patches\series.json') } else { '' }
    # 经典引擎成品里的窗口程序：有没有、实际是哪个文件都进指纹（同一份源码下 fishtank.exe 可能增、换）
    if (-not $NextOnly) {
        $window = Join-Path $Sdk 'emulator\fishtank.exe'
        $in['window:fishtank'] = [bool](Test-Path -LiteralPath $window -PathType Leaf)
        $in['file:fishtank.exe'] = if (Test-Path -LiteralPath $window -PathType Leaf) { Sha $window } else { '' }
    }
    # 许可证包的 LICENSES\ 和源码基准的校验表是 release.ps1 的外部输入：修了许可证（或换了基准）以后不能静默沿用旧包
    $in['license-package'] = Get-TreeHash (Join-Path $Wt 'package/LICENSES')
    $sourcesSums = if ($Baseline) { Join-Path $Baseline 'SHA256SUMS-sources.txt' } else { '' }
    if (-not $CiPackage) { $in['baseline-sources'] = if ($sourcesSums -and (Test-Path -LiteralPath $sourcesSums -PathType Leaf)) { Sha $sourcesSums } else { '' } }
    $json = $in | ConvertTo-Json -Compress
    @{ hash = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($Utf8.GetBytes($json))).ToLowerInvariant(); inputs = $in }
}
# 空串表示干净，$null 表示有其他改动。指定了 HEAD 时，干净树也记摘要，免得中断后误认别的提交。
# 禁用重命名合并，逐个列出未跟踪文件，避免目录名或重命名的另一端掩盖额外改动。
function Get-PackageWorktreeKey([bool]$filling, [string]$head, [string]$oldHead, [string]$oldKey, [switch]$WithoutPackage) {
    $dirty = @(Invoke-Git $Wt -c core.quotepath=false status --porcelain --no-renames --untracked-files=all)
    if (-not $dirty -and -not $head) { return '' }
    # 填占位符期间换了 SDK 或规则也要能重打，这时两步的产物可能同时在工作树里。
    $allowed = if ($filling) { '^(manifests|patches|release)/' } else { '^manifests/' }
    $rows = foreach ($line in $dirty) {
        $path = $line.Substring(3)
        # 只在已经核过整份摘要后，预先算出撤回或提交组包产物后应留下的改动。
        if ($WithoutPackage -and $path -cmatch '^(manifests|incoming)/') { continue }
        $status = $line.Substring(0, 2)
        if ($status -ceq 'D ' -and $path -cmatch '^incoming/') { $line; continue }
        if ($status -cnotin ' M', '??' -or $path -cnotmatch $allowed) { return $null }
        # 只有提示过要填的 BASE.md 可以在同一轮续跑时编辑。
        if ($filling -and $path -ceq 'patches/BASE.md') { $line; continue }
        $file = Join-Path $Wt $path
        if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { return $null }
        "$line=$(Sha $file)"
    }
    # 汇总提交后用同一份文件摘要核旧 HEAD、算新 HEAD，不把途中多出来或改过的文件认作本轮产物。
    $suffix = "`n" + ($rows -join "`n")
    $keyAt = { param($commit) [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($Utf8.GetBytes($commit + $suffix))) }
    if ($oldHead -and (& $keyAt $oldHead) -cne $oldKey) { return $null }
    if (-not $head) { $head = Invoke-Git $Wt rev-parse HEAD }
    & $keyAt $head
}
function Test-PackageWorktree($pk) {
    $head = if ($pk.data.worktree) { Invoke-Git $Wt rev-parse HEAD }
    $key = Get-PackageWorktreeKey ([bool]$pk.data.filling) $head
    $null -ne $key -and $key -ceq [string]$pk.data.worktree
}
# 撤回时 HEAD 不动；提交时只能多一个父提交和整棵树都符合预期的提交。剩余文件必须和操作前一致。
function Save-PackageTransition($pk, [string]$before, [string]$remaining, [string]$expectedTree = '') {
    $head = Invoke-Git $Wt rev-parse HEAD
    if ($expectedTree) {
        if ((Invoke-Git $Wt rev-list --parents -n 1 $head) -cne "$head $before" -or
                (Invoke-Git $Wt rev-parse "$head^{tree}") -cne $expectedTree) {
            Stop-Chain "$Wt 的打包提交和预期不符，核对后再跑"
        }
    } elseif ($head -cne $before) { Stop-Chain "$Wt 在撤回组包产物时换了提交，核对后再跑" }
    $key = Get-PackageWorktreeKey ([bool]$pk.data.filling) $head $before $remaining
    if (-not $key) { Stop-Chain "$Wt 在处理组包产物时还有其他改动，核对后再跑" }
    $pk.data.worktree = $key
    # 撤回后即使旧包还在、输入也改回去了，仍得重打。组包成功时 Done 'package' 才会替换这份记录。
    $pk.data.repack = -not $expectedTree
    Save-State
}
# 撤回做完了的包留在工作树里的产物（同步的清单、暂存的 incoming/ 删除），摘要改记撤回后的工作树、要求重打。
# 调用处先核过摘要。repack 只表示旧包不能沿用；产物撤没撤回看 manifests/、incoming/ 本身，不看 repack。
function Undo-PackageDirs($pk) {
    $before = Invoke-Git $Wt rev-parse HEAD
    $remaining = Get-PackageWorktreeKey ([bool]$pk.data.filling) $before -WithoutPackage
    $had = @(Invoke-Git $Wt status --porcelain --untracked-files=all '--' manifests incoming)
    foreach ($p in 'manifests', 'incoming') {
        if (Try-Git $Wt ls-tree -d HEAD $p) { Invoke-Git $Wt checkout -q HEAD '--' $p | Out-Null }
        if (Test-Path -LiteralPath (Join-Path $Wt $p)) { Invoke-Git $Wt clean -fdq '--' $p | Out-Null }
    }
    Save-PackageTransition $pk $before $remaining
    if ($had) { Ok '撤回了上一次组包留在工作树里的 manifests/、incoming/ 改动，打包重打' }
}
# release.ps1 自己留下的中途产物：manifests/ 里同步的清单、已经收掉的 incoming/ 主题。续跑时看这两处：
# 只有它们有改动、其余仍和记下的工作树摘要一致（没有摘要时其余必须干净）、而且改动和记下的打包输出对得上
# （manifests/ 的文件等于输出 source/ 里的同名文件，incoming/ 删掉的主题在输出的 incoming.json 里），
# 才还原它们、把打包作废。返回 $true 表示还原过；摘要本来就对得上时返回 $false，交给调用处原来的处理。
function Restore-PackageDirs($pk) {
    $dirty = @(Invoke-Git $Wt -c core.quotepath=false status --porcelain --no-renames --untracked-files=all)
    $left = @($dirty | Where-Object { $_.Substring(3).Trim('"') -cmatch '^(manifests|incoming)/' })
    if (-not $left) { return $false }
    $other = @($dirty | Where-Object { $_.Substring(3).Trim('"') -cnotmatch '^(manifests|incoming)/' })
    $head = "$(Invoke-Git $Wt rev-parse HEAD)".Trim()
    $filling = [bool]($pk -and $pk.data.filling)
    $saved = if ($pk -and $pk.data) { [string]$pk.data.worktree } else { '' }
    # 摘要和现在的工作树一致：组包完成以后这两处改动是要提交的发版内容，不是要还原的中途产物。
    if ($saved -and (Test-PackageWorktree $pk)) { return $false }
    if ($saved) {
        # 只在其余改动还是记下的那份时，才把这两处当成组包的中途产物。
        $remaining = Get-PackageWorktreeKey $filling $head $head $saved -WithoutPackage
        if ($null -eq $remaining) { return $false }
    } else {
        # 旧状态没有摘要：和主线一样，这两处以外有改动就先停下。
        if ($other) { Stop-Chain "$Wt 有没提交的改动，要重打包先提交或还原：$($other -join '；')" }
        $remaining = ''
    }
    $out = if ($pk -and $pk.data -and $pk.data.output) { [string]$pk.data.output } else { $Output }
    $topics = @{}
    $bad = $false
    $log = Join-Path $out 'logs/incoming.json'
    if (Test-Path -LiteralPath $log -PathType Leaf) {
        foreach ($e in @(Get-Content -LiteralPath $log -Raw -Encoding utf8 | ConvertFrom-Json)) {
            if (-not $e.kept) { $topics[[string]$e.topic] = $true }
        }
    }
    foreach ($line in $left) {
        $status = $line.Substring(0, 2); $path = $line.Substring(3).Trim('"')
        if ($path -cmatch '^incoming/') {
            # 分 engine\、window\ 以前的发版分支，主题直接在 incoming\ 下
            $parts = $path -split '/'
            $topic = if ($parts[1] -cin 'engine', 'window') { $parts[1..2] -join '/' } else { $parts[1] }
            if ($status -cne 'D ' -or -not $topics.ContainsKey($topic)) { $bad = $true; break }
            continue
        }
        $file = Join-Path $Wt $path
        $src = Join-Path $out ('source/' + (Split-Path $path -Leaf))
        if ($status -cnotin ' M', '??' -or -not (Test-Path -LiteralPath $src -PathType Leaf) -or
                -not (Test-Path -LiteralPath $file -PathType Leaf) -or (Sha $file) -ne (Sha $src)) { $bad = $true; break }
    }
    if ($bad) {
        # 有摘要时交给调用处原来的提示；没有摘要时只能在这里说清楚。
        if ($saved) { return $false }
        Stop-Chain "$Wt 的 manifests/、incoming/ 改动和记下的打包输出对不上，判断不了是不是 release.ps1 留下的：核对后再跑；确认是就 git checkout HEAD -- manifests incoming 加 git clean -fd -- manifests incoming 还原"
    }
    foreach ($p in 'manifests', 'incoming') {
        if (Try-Git $Wt ls-tree -d HEAD $p) { Invoke-Git $Wt checkout -q HEAD '--' $p | Out-Null }
        if (Test-Path -LiteralPath (Join-Path $Wt $p)) { Invoke-Git $Wt clean -fdq '--' $p | Out-Null }
    }
    if ($saved) { Save-PackageTransition $pk $head $remaining }
    elseif ($pk -and $pk.data) { $pk.data.repack = $true; Save-State }
    Ok '还原了 release.ps1 留下的 manifests/、incoming/ 中途产物，打包作废重打'
    $true
}
function Stop-PackageHeadMismatch {
    $head = Invoke-Git $Wt rev-parse HEAD
    Stop-Chain "$Wt 工作树干净，但 HEAD $head 和记录的打包状态不符。上次可能已提交补丁撤回、尚未保存状态；请先核对 git log 和本轮状态文件，不要把这个提交当成未提交改动清理。"
}
# ---- 用 GitHub 上拼好的包（-PackageRun）
# 运行是哪一次、artifact 是哪一份由 GitHub 说，内容提交和工具提交由那次运行里 main 上的工具写在 logs\built-from.json 里
function Get-CiPackage {
    if ($Route.Attachments) { Stop-Chain '进包内容没变的版本没有带汇总更新内容的提交，GitHub 上拼不了：加 -RequireReleasePr 走发版 PR，或者在本机打包' }
    $found = & $Python -B -I -X utf8 (Join-Path $ToolRoot 'ci_package.py') fetch --version $Version --run $PackageRun --folder (Join-Path $WorkRoot 'ci')
    if ($LASTEXITCODE) { Stop-Chain "取不到或核不过运行 $PackageRun 的记录（原因见上面）" }
    $found | Select-Object -Last 1 | ConvertFrom-Json -AsHashtable
}
# 只在第一次接收时核：之后 main 上的工具再变，包还是那一份，用当前的工具重新核对就够了
function Assert-CiTools($ci) {
    $root = (Resolve-Path (Join-Path $ToolRoot '../..')).Path
    if ($Unattended -and -not $DryRun) {
        # 拼包跑在触发那一刻的 main 上，可能比这里检出的新：都在 main 上、工具没变就行
        if (-not (Test-Ancestor $root $ci.tools 'refs/remotes/upstream/main')) { Stop-Chain "运行 $PackageRun 用的工具提交 $($ci.tools) 不在 main 上" }
        $changed = @(Get-ToolChanges $root $ci.tools)
        if ($changed) { Stop-Chain "运行 $PackageRun 用的发版工具和这次的不同（$(($changed | Select-Object -First 3) -join '、')）：重新点一次 Run workflow，版本号填 $Version，会用新的工具接着做" }
        return
    }
    if (-not (Test-Ancestor $root $ci.tools 'HEAD')) { Stop-Chain "运行 $PackageRun 用的工具提交 $($ci.tools) 不在本机工具检出的历史里（main 上没有它？）" }
    foreach ($p in 'scripts', 'tools/pubrel', 'tools/local.ps1') {
        if ((Invoke-Git $root rev-parse "$($ci.tools):$p") -cne (Invoke-Git $root rev-parse "HEAD:$p")) {
            Stop-Chain "main 上的 $p 在运行 $PackageRun 之后变了：用同一个内容提交再跑一次 package-windows.yml，换成新的运行号"
        }
    }
}
# 从拼包用的提交到现在的 HEAD，只能多出发版链自己的记录：组包带出的清单和 incoming 删除、补丁登记、release/<版本>.*。
# 补丁登记要和包里导出的一样
function Assert-CiContent($ci) {
    if (-not (Test-Ancestor $Wt $ci.content 'HEAD')) { Stop-Chain "运行 $PackageRun 拼的是提交 $($ci.content)，不在 $Wt 的历史里" }
    $records = "^(manifests/manifest-[^/]+\.xml|patches/(BASE\.md|series\.json)|release/$([regex]::Escape($Version))\..+)$"
    $other = @(Invoke-Git $Wt -c core.quotepath=false diff --name-status --no-renames $ci.content HEAD | Where-Object {
            $status, $path = $_ -split "`t", 2
            $path -cnotmatch $records -and -not ($status -ceq 'D' -and $path.StartsWith('incoming/', [StringComparison]::Ordinal)) })
    if ($other) {
        Stop-Chain "拼包以后发版分支上又有了别的改动（$(($other | Select-Object -First 5) -join '；')）：推新的提交、再跑一次 package-windows.yml，换成新的运行号"
    }
}
function Assert-CiPatchRecords($ci) {
    foreach ($p in 'patches/BASE.md', 'patches/series.json') {
        if ((Invoke-Git $Wt rev-parse "$($ci.content):$p") -ceq (Invoke-Git $Wt rev-parse "HEAD:$p")) { continue }
        $exported = [IO.File]::ReadAllText((Join-Path $Output $p)).Replace("`r`n", "`n").TrimEnd("`n")
        if (((Invoke-Git $Wt show "HEAD:$p") -join "`n").TrimEnd("`n") -cne $exported) { Stop-Chain "发版分支上的 $p 和包里导出的不一样，核对后再跑" }
    }
}
function Import-CiPackage {
    $protect = @(Use-Local ProtectedRoots $null '' -Optional | Where-Object { $_ } | ForEach-Object { '--protect', $_ })
    if (Test-Path -LiteralPath $Output) {
        Invoke-Tool check-owned --output $Output --build $BuildFull | Out-Null
        Remove-Item -LiteralPath $Output -Recurse -Force
    }
    New-Item -ItemType Directory -Force $OutputRoot | Out-Null
    $import = @('import', '--path', $CiPackage.path, '--version', $Version, '--build', $Build, '--content', $CiPackage.content, '--min-updater', $MinUpdater,
        '--output', $Output, '--repository', $Wt, '--component-cache', $ComponentCache, '--resolved-components', $ComponentSelection,
        '--next-engine', $NextEngine, '--window-archive', $WindowArchive, "--minor-reason=$MinorReason", "--major-reason=$MajorReason") + $protect
    & $Python -B -I -X utf8 (Join-Path $ToolRoot 'ci_package.py') @import | Out-Host
    if ($LASTEXITCODE) { Stop-Chain "运行 $PackageRun 的包和这一版选定的输入对不上（原因见上面）" }
    # 整包的解包核对、校验表和 ZIP 的哈希都在那次运行里做过（release.ps1 第 3、6 步，ci_package.py record）。
    # 公告只靠记录和更新内容就能重做，在本机重做一遍，要和拼包时的逐字节相同
    $notes = Join-Path $Output 'release-notes.md'
    $before = Sha $notes
    Invoke-Tool notes --output $Output --version $Version --changelog $Changelog | Out-Host
    if ((Sha $notes) -cne $before) { Stop-Chain "release-notes.md 重做出来和运行 $PackageRun 里的不一样" }
    # 收录 incoming：结果要和拼包时相同。已经提交过删除的（重新导入时）本机不再有，不比
    $log = Join-Path $Output 'logs\incoming.json'
    $text = [IO.File]::ReadAllText($log)
    $there = @($text | ConvertFrom-Json | Where-Object { Test-Path -LiteralPath (Join-Path $Wt "incoming/$($_.topic)") } | ForEach-Object { $_ | ConvertTo-Json -Compress })
    $keep = @($KeepIncoming | ForEach-Object { '--keep-incoming', $_ })
    Invoke-Tool incoming --repository $Wt --output $Output --next-only --require-planned-incoming @protect @keep | Out-Host
    $here = @([IO.File]::ReadAllText($log) | ConvertFrom-Json | ForEach-Object { $_ | ConvertTo-Json -Compress })
    if (($there -join "`n") -cne ($here -join "`n")) {
        Stop-Chain "收录或扣下的 incoming 补丁和拼包时不同：核对 -KeepIncoming 和 config\package-inputs.json 里的 keep_incoming"
    }
    [IO.File]::WriteAllText($log, $text)
}
# 私有规则全扫本机的打包输出，按缓存跳过没变过的文件（release.ps1 第 8 步同样的缓存）
function Invoke-PrivacyScan {
    $cache = Use-Local PrivacyCache $null '' -Optional
    if (-not $cache) { $cache = Join-Path $OutputRoot 'privacy-cache.json' }
    Invoke-Tool privacy-release --private-rules $PrivateRules --repository $Wt --privacy-cache $cache --output $Output | Out-Host
}
# 把别的平台的包记进这一版（这一版不带的，上次记过就拿掉），重写校验表和公告。包本身不下载，Windows 的包不重打。
# 本机的输出在这里用私有规则重扫；GitHub 上拼的不扫
function Sync-PlatformPackages {
    $packages = @((Get-Content -LiteralPath (Join-Path $Output 'snapshot.json') -Raw -Encoding utf8 | ConvertFrom-Json).packages)
    $changed = $PlatformAssets.Count -or @($packages | Where-Object platform -CNE 'win-x64')
    if (-not $changed) { return }
    $options = @($PlatformAssets.Values | ForEach-Object { '--platform-record', $_ })
    Invoke-Tool platforms --output $Output --version $Version --changelog $Changelog @options | Out-Host
    Ok "平台：$(if ($PlatformAssets.Count) { "$($PlatformAssets.Keys -join '、') 的包和源码已记进这一版" } else { '上次记进来的别的平台的包已拿掉' })"
    if ($CiPackage) { return }
    # 扫过才记下：中途停了，重跑还会再扫。包、公告、私有规则、扫描器和白名单，哪个变了都重扫
    $key = @((Sha (Join-Path $Output 'SHA256SUMS.txt')), (Sha (Join-Path $Output 'release-notes.md')), (Sha $PrivateRules),
        "$(Invoke-Git $ToolRoot rev-parse 'HEAD:scripts')".Trim()) -join ' '
    if ($State.platformScan -cne $key) {
        Invoke-PrivacyScan
        $State.platformScan = $key; Save-State
    }
}
# 不带 Windows 的版本：输出里只有别的平台的包，记录沿用发版分支上的
function Invoke-PlatformsOnly {
    if (Test-Path -LiteralPath $Output) {
        Invoke-Tool check-owned --output $Output --build $BuildFull | Out-Null
        Remove-Item -LiteralPath $Output -Recurse -Force
    }
    New-Item -ItemType Directory -Force $Output | Out-Null
    Invoke-Tool own --output $Output --build $BuildFull | Out-Null
    Invoke-Tool platforms-only --output $Output --build $BuildFull --version $Version --changelog $Changelog --repository $Wt --history $History --resolved-components $ComponentSelection
    $State.Remove('platformScan')
    Sync-PlatformPackages
}
# 不带 Windows 的版本关哪些 issue 只听 -IssuesFile：写着修复 PR 的多半是等 Windows 发的
function Get-PlatformIssues {
    $listed = @(if ($IssuesFile) { (Import-PowerShellDataFile -LiteralPath $IssuesFile).Issues })
    foreach ($e in $listed) {
        if (@($e.Prs | Where-Object { $_ }).Count -or -not "$($e.Note)".Trim()) { Stop-Chain "不带 Windows 的版本里 #$($e.Issue) 不能写 Prs，要在 Note 里写明这一版做了什么" }
    }
    if (-not $listed) { Note '没有要关的 issue（要关就写进 -IssuesFile）' }
    , $listed
}
# 组件表照抄上一版，只换版本号：下一个 Windows 版本要拿它算组件更新
function Save-PreviousComponents {
    $previous = $prevTag.Substring(1)
    $attached = Join-Path $PreviousDir "$previous.components.json"
    $text = if (Test-Path -LiteralPath $attached) { [IO.File]::ReadAllText($attached) } else { (Invoke-Git $Repository show "${prevTag}:release/$previous.components.json") -join "`n" }
    $table = $text | ConvertFrom-Json -AsHashtable
    $table.version = $Version
    $path = Join-Path $WorkRoot 'components.previous.json'
    Write-Lf $path (($table | ConvertTo-Json -Depth 8) + "`n")
    $path
}
function Assert-WithoutWindows {
    if (-not $Route.Attachments) { Stop-Chain "$ReleaseBranch 相对 $prevTag 有还没发的进包改动：不带 Windows 的版本会把它们的更新说明用掉，先发 Windows" }
    if ((Read-InputTable).version -ceq $Version) { Stop-Chain "config\package-inputs.json 里 Windows 的成品是按 $Version 登记的，这一版应该带 Windows" }
    foreach ($name in 'mirrorchyan_release.yml', 'mirrorchyan_release_note.yml') {
        # 发布时跑的是 tag 上的工作流，不是 main 上的
        if ("$(Try-Git $Repository show "$($Route.Head):.github/workflows/$name")" -cnotmatch 'windows-package') {
            Stop-Chain "$ReleaseBranch 上的 $name 还不会跳过没有 Windows 包的版本，会把这一版推给 Windows 用户：从 main 切新发版线以后再发"
        }
    }
}
function Invoke-Package {
    # 不能把别人改的 manifests/ 或 incoming/ 当成上次的产物还原。
    $pk = $State.stages.package
    # release.ps1 上一轮留下的中途产物（清单、收掉的 incoming）先按记下的摘要和输出还原；
    # 判断不了就不动，下面连同别的改动一起报出来。
    Restore-PackageDirs $pk | Out-Null
    if (-not (Test-PackageWorktree $pk)) {
        $status = @(Invoke-Git $Wt status --porcelain --untracked-files=all)
        if (-not $status) { Stop-PackageHeadMismatch }
        Stop-Chain "$Wt 有没提交的改动，要重打包先提交或还原：$($status -join '；')；如果只是 release.ps1 留下的 manifests/、incoming/，确认后 git checkout HEAD -- manifests incoming 加 git clean -fd -- manifests incoming"
    }
    $previous = $pk.data
    # 不看 repack：上游合并等处只标了重打、旧产物（比如暂存的 incoming/ 删除）还在时也要撤回，
    # 不然这次换了 -KeepIncoming，保留的主题仍会随旧的删除提交出去。已经撤回过就只是再记一次要重打。
    if ($previous.worktree) { Undo-PackageDirs $pk }
    # 只有这一构建号已有导出时才去核 SDK，确认同一未发版本重编后撤回上轮的补丁记录（新增提交，不回退 HEAD）。
    if (-not $Route.Attachments -and -not $NextOnly -and $BuildFull -and @('qemu', 'gfxstream', 'crashpad' | Where-Object { Test-Path -LiteralPath (Join-Path $Wt "patches/$_/$BuildFull") -PathType Container })) {
        $before = Invoke-Git $Wt rev-parse HEAD
        & $Python -I -X utf8 $Tool reexport-candidate --repository $Wt --build $BuildFull --version $Version --snapshot (Join-Path $Sdk 'build-info.json')
        if ($LASTEXITCODE) { Stop-Chain '核对同一版重编的补丁导出失败（看上面的原因）' }
        $after = Invoke-Git $Wt rev-parse HEAD
        if ($after -cne $before -and $pk.data) {
            $pk.data.worktree = Get-PackageWorktreeKey $false $after
            $pk.data.filling = $false
            $pk.data.repack = $true
            Save-State
        }
    }
    if ($CiPackage) { Import-CiPackage; return }
    $a = @('-NoProfile', '-File', (Join-Path $ToolRoot 'release.ps1'), '-Build', $Build, '-Version', $Version,
        '-OutputRoot', $OutputRoot, '-Repository', $Wt, '-Changelog', $Changelog, '-History', $History, '-PrivateRules', $PrivateRules, '-Python', $Python) + $componentOptions
    if ($NextOnly) {
        $a += @('-NextOnly', '-RequirePlannedIncoming', '-NextSharedRuntime', $NextSharedRuntime, '-NextSharedSources', $NextSharedSources)
    } else { $a += @('-Sdk', $Sdk) }
    if ($Route.Attachments) { $a += '-AttachmentRelease' }
    if ($previous.inputs -and $previous.inputs['private-rules'] -ne (Sha $PrivateRules)) { $a += '-NoPrivacyCache' }
    if ($MinorReason) { $a += @('-MinorReason', $MinorReason) }
    if ($MajorReason) { $a += @('-MajorReason', $MajorReason) }
    if ($KeepIncoming) { $a += @('-KeepIncoming', ($KeepIncoming -join ',')) }
    if ($RequireRebuiltEngine) { $a += '-RequireRebuiltEngine' }
    if ($NextEngine -and $NextEngineManifest) { $a += @('-NextEngine', $NextEngine, '-NextEngineManifest', $NextEngineManifest) }
    if ($WindowArchive) { $a += @('-WindowArchive', $WindowArchive, '-WindowManifest', $WindowManifest,
        '-WindowSource', $WindowSource) }
    if ($WindowReusePackage) { $a += @('-WindowReusePackage', $WindowReusePackage) }
    if ($KernelsuNextDir) { $a += @('-KernelsuNextDir', $KernelsuNextDir) }
    if ($NoNextBridge) { $a += '-NoNextBridge' }
    if (Test-Path -LiteralPath $Output) { $a += '-Force' }
    New-Item -ItemType Directory -Force $OutputRoot | Out-Null
    & $PwshExe @a 2>&1 | Tee-Object -FilePath (Join-Path $WorkRoot 'logs\release.log')
    if ($LASTEXITCODE) { Stop-Chain "release.ps1 返回 $LASTEXITCODE（日志 $(Join-Path $WorkRoot 'logs\release.log')）" }
}
function Check-PackageOwn {
    & $Python -I -X utf8 $Tool check-owned --output $Output --build $BuildFull | Out-Null
    if ($LASTEXITCODE) { Stop-Chain "$Output 不是 release.ps1 建的输出" }
    foreach ($line in Get-Content -LiteralPath (Join-Path $Output 'SHA256SUMS.txt') -Encoding utf8) { if ($line.Trim()) { Ok $line } }
}
# 能不能沿用上一轮的整包：指纹相同、输出标记和 snapshot.json 里列的 Windows 包（GitHub 上拼的是它们的清单）都还在。带新引擎时再把成品清单和当前 patches/series.json 的
# engine/ 组对一遍（和打包时 release_tools.py 里同一个校验）：指纹以后漏算了别的输入，这一道也拦得住。
function Test-PackageReuse($pk, $fp) {
    if (-not ($pk -and $pk.data -and -not $pk.data.repack -and $pk.data.fingerprint -eq $fp.hash -and
              (Test-Path -LiteralPath (Join-Path $Output '.modavd-release.json')) -and
              (Test-Path -LiteralPath (Join-Path $Output 'snapshot.json')))) { return $false }
    $packages = @((Get-Content -LiteralPath (Join-Path $Output 'snapshot.json') -Raw -Encoding utf8 | ConvertFrom-Json).packages | Where-Object platform -CEQ 'win-x64')
    $kept = @($packages | ForEach-Object { if ($CiPackage) { "release\$([IO.Path]::GetFileNameWithoutExtension($_.file))\modavd-manifest.json" } else { $_.file } })
    if (-not $kept -or @($kept | Where-Object { -not (Test-Path -LiteralPath (Join-Path $Output $_)) })) { return $false }
    if (-not (Test-PackageWorktree $pk)) { return $false }
    if (-not $NextEngine) { return $true }
    $required = @(if ($RequireRebuiltEngine) { "--require-rebuilt-engine" })
    $required += @('--history', $History)
    $check = & $Python -I -X utf8 $Tool next-engine-series --next-engine $NextEngine --next-engine-manifest $NextEngineManifest --version $Version --repository $Wt @required 2>&1
    if ($LASTEXITCODE) {
        Note "指纹相同，但旧包的新引擎清单和当前补丁计划对不上，不沿用：$((@($check | ForEach-Object { "$_" }) -join ' ').Trim())"
        return $false
    }
    return $true
}

# 回放仓库里动工作区的 git（checkout、am）一律带 -c core.autocrlf=false，补丁按原始字节打：回放仓库继承了这台机器的
# core.autocrlf=true 时，检出的文件是 CRLF，git am 报「does not match index」退出 128（0.54.0 的 qemu11）。
# 检出以后按 autocrlf=false 还和索引对不上的只会是换行（各回放函数开头已核过没有未提交的改动）：从 HEAD 把它们重写一遍。
function Invoke-ReplayCheckout([string]$r) {
    Invoke-Git $r -c core.autocrlf=false checkout -q @args | Out-Null
    $eol = @(Invoke-Git $r -c core.autocrlf=false diff --name-only)
    if ($eol) {
        Invoke-Git $r -c core.autocrlf=false checkout -q -f HEAD -- . | Out-Null
        Note "$(Split-Path $r -Leaf)：$($eol.Count) 个文件的换行和索引不一致（core.autocrlf），已按 HEAD 重写"
    }
}
function Invoke-ReplayAm([string]$r) {
    & $GitExe -C $r -c core.autocrlf=false am -q --keep-cr --committer-date-is-author-date @args
}
function Stop-ReplayAm([string]$r) { & $GitExe -C $r -c core.autocrlf=false am --abort }

# 三个源码仓库的本地回放（SrcRoot 下没有 remote 的 qemu、gfxstream、crashpad）：新补丁目录从基准 git am，沿用的指上一版分支头；
# 打 v<版本>（轻量），逐提交核树（对 EmuSrc 里编译时的提交）、最后的树、Co-authored-by、超过 100 MB 的文件
function Invoke-Replay {
    $series = @(Get-Content -LiteralPath (Join-Path $Output 'patches\series.json') -Raw -Encoding utf8 | ConvertFrom-Json)
    $dirs = Get-Content -LiteralPath (Join-Path $Output 'logs\patch-dirs.json') -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
    $prevSeries = @((Invoke-Git $Repository show "${prevTag}:patches/series.json") -join "`n" | ConvertFrom-Json)
    $names = @{ 'external/qemu' = @('qemu', 'ModAVD/ModAVDQemu'); 'hardware/google/gfxstream' = @('gfxstream', 'ModAVD/ModAVDGfxstream'); 'external/crashpad' = @('crashpad', 'ModAVD/ModAVDCrashpad') }
    $tag = "v$Version"
    $sources = @()
    foreach ($repoPath in @($names.Keys | Where-Object { $dirs.Contains($_) })) {
        $name, $full = $names[$repoPath]
        $dir = $dirs[$repoPath].dir
        $s = $series | Where-Object dir -eq $dir | Select-Object -First 1
        if (-not $s) { Stop-Chain "$Output\patches\series.json 里没有 $dir" }
        $frozen = (Read-ReleaseComponents).sources.classic
        if ($frozen -notmatch '^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$') {
            Stop-Chain 'Resolved components sources.classic must be an existing tag'
        }
        if ($frozen.Substring(1) -ceq $BuildFull) {
            $r = Join-Path $SrcRoot $name
            $head = "$(Try-Git $r rev-parse --verify --quiet "refs/tags/$frozen^{commit}")".Trim()
            if (-not $head -or "$(Try-Git $r rev-parse "$head^{tree}")".Trim() -cne $s.tree) {
                Stop-Chain "$name 的既有 $frozen 不存在或树和沿用的 $dir 不同"
            }
            $sources += , ([ordered]@{ Name = $name; Repo = $full; Dir = $dir; Head = $head; Prev = $head; Tag = $frozen; Reused = $true })
            Ok "$name：沿用 $frozen，不建分支、不打 tag"
            continue
        }
        $new = -not ($prevSeries | Where-Object dir -eq $dir)
        $r = Join-Path $SrcRoot $name
        if (@(& $GitExe -C $r remote).Count) { Stop-Chain "$r 有 remote：SrcRoot 只放没有 remote 的本地回放仓库" }
        if (Invoke-Git $r status --porcelain --untracked-files=no) { Stop-Chain "$r 有没提交的改动" }
        $prevHead = "$(Try-Git $r rev-parse --verify --quiet "refs/heads/$PrevBranch^{commit}")".Trim()
        if (-not $prevHead) { Stop-Chain "$r 没有 $PrevBranch" }
        Invoke-Git $r cat-file -e "$($s.base)^{commit}" | Out-Null
        $cur = "$(Try-Git $r rev-parse --verify --quiet "refs/heads/$ReleaseBranch^{commit}")".Trim()
        $done = $cur -and "$(Invoke-Git $r rev-parse "$cur^{tree}")".Trim() -eq $s.tree -and [int]"$(Invoke-Git $r rev-list --count "$($s.base)..$cur")" -eq [int]$s.count
        if ($done) { Ok "$name：$ReleaseBranch 已经是 $dir（$($cur.Substring(0, 12))）" }
        elseif ($new) {
            $patches = @(Get-ChildItem -LiteralPath (Join-Path $Output "patches\$dir") -Filter *.patch | Sort-Object Name | ForEach-Object FullName)
            if ($patches.Count -ne [int]$s.count) { Stop-Chain "$Output\patches\$dir 有 $($patches.Count) 个补丁，series.json 记的是 $($s.count)" }
            Invoke-ReplayCheckout $r -B $ReleaseBranch $s.base
            $saved = $env:GIT_COMMITTER_NAME, $env:GIT_COMMITTER_EMAIL
            # 提交者照以前的回放：维护者本人（不是隐私：源码仓库公开的提交里就是它）
            $env:GIT_COMMITTER_NAME = "$(Invoke-Git $Repository config user.name)".Trim(); $env:GIT_COMMITTER_EMAIL = "$(Invoke-Git $Repository config user.email)".Trim()
            try { Invoke-ReplayAm $r @patches; $rc = $LASTEXITCODE }
            finally { $env:GIT_COMMITTER_NAME, $env:GIT_COMMITTER_EMAIL = $saved }
            if ($rc) { Stop-ReplayAm $r; Stop-Chain "$name：git am 返回 $rc" }
            Ok "$name：$dir 从基准回放 $($patches.Count) 个补丁"
        } else {
            if ("$(Invoke-Git $r rev-parse "$prevHead^{tree}")".Trim() -ne $s.tree) { Stop-Chain "$name 沿用 $dir，但 $PrevBranch 的树不是 series.json 记的 $($s.tree)" }
            Invoke-ReplayCheckout $r -B $ReleaseBranch $prevHead
            Ok "$name：沿用 $dir，$ReleaseBranch 指 $PrevBranch 的头"
        }
        Invoke-Git $r tag -f $tag $ReleaseBranch | Out-Null
        $ours = @(Invoke-Git $r log --reverse --format=%T "$($s.base)..$ReleaseBranch")
        $orig = @(Invoke-Git (Join-Path $EmuSrc $repoPath) log --reverse --format=%T "$($s.base)..$($s.head)")
        if ($ours.Count -ne [int]$s.count -or ($ours -join ',') -ne ($orig -join ',')) { Stop-Chain "$name：回放的 $($ours.Count) 个提交的树和 $(Join-Path $EmuSrc $repoPath) 的 $($s.head.Substring(0, 12)) 对不上" }
        $co = @(Invoke-Git $r log --format=%B "$($s.base)..$ReleaseBranch" | Select-String -Pattern '^Co-authored-by:').Count
        if ($co) { Stop-Chain "$name：有 $co 行 Co-authored-by" }
        $big = @(& $GitExe -C $r rev-list --objects $ReleaseBranch "^$prevHead" | & $GitExe -C $r cat-file --batch-check='%(objecttype) %(objectsize) %(rest)' |
                Where-Object { $_ -like 'blob *' } | ForEach-Object { $t, $z, $p = $_ -split ' ', 3; if ([int64]$z -gt 100MB) { $p } })
        if ($big) { Stop-Chain "$name：有超过 GitHub 上限（100 MB）的文件：$($big -join '、')" }
        $authors = @(Invoke-Git $r log --format='%an' "$($s.base)..$ReleaseBranch" | Sort-Object -Unique)
        $headSha = "$(Invoke-Git $r rev-parse $ReleaseBranch)".Trim()
        Note "$name：$ReleaseBranch = $($headSha.Substring(0, 12))，$tag；逐提交的树一致；作者 $($authors.Count) 种"
        $sources += , ([ordered]@{ Name = $name; Repo = $full; Dir = $dir; Head = $headSha; Prev = $prevHead })
    }
    # 一条条输出，和另外三个回放函数一样，调用处用 @(…) 收。以前是 `, $sources`（整个数组当一项）：
    # 经典沿用、没有窗口组时 sources 就成了嵌套数组，issues 阶段报「没有 gfxstream/0.53.0 qemu/0.53.0 crashpad/… 的补丁」（0.54.0）
    $sources
}

# 窗口程序自己的补丁组（build-sdk.ps1 -WindowOnly 的 window/<qemu|gfxstream|crashpad>/<版本>）：在同一个本地回放仓库里
# 建 window/release/<X>.<Y>、打 window-v<版本>。新目录从基准 git am（补丁里前面那些就是经典引擎那一批，后面是窗口新加的）；
# 上一版已经发过的目录就指上一版的 window/release 分支头。逐提交核树（对 EmuSrc 里编译时的提交）、Co-authored-by、超过 100 MB 的文件。
function Invoke-ReplayWindow {
    $dirs = Get-Content -LiteralPath (Join-Path $Output 'logs\patch-dirs.json') -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
    $keys = @($dirs.Keys | Where-Object { $_.StartsWith('window:', [StringComparison]::Ordinal) } | Sort-Object)
    if (-not $keys) { return }
    $series = @(Get-Content -LiteralPath (Join-Path $Output 'patches\series.json') -Raw -Encoding utf8 | ConvertFrom-Json)
    $prevSeries = @((Invoke-Git $Repository show "${prevTag}:patches/series.json") -join "`n" | ConvertFrom-Json)
    $names = @{ 'external/qemu' = @('qemu', 'ModAVD/ModAVDQemu'); 'hardware/google/gfxstream' = @('gfxstream', 'ModAVD/ModAVDGfxstream'); 'external/crashpad' = @('crashpad', 'ModAVD/ModAVDCrashpad') }
    $prevWindowBranch = "window/release/$(Get-ReleaseVersionLine ($prevTag.Substring(1)))"
    $sources = @()
    foreach ($key in $keys) {
        $repoPath = $key.Substring('window:'.Length)
        if (-not $names.Contains($repoPath)) { Stop-Chain "logs\patch-dirs.json 里有不认识的窗口补丁组 $key" }
        $name, $full = $names[$repoPath]
        $dir = $dirs[$key].dir
        if (-not $dir.StartsWith('window/', [StringComparison]::Ordinal)) { Stop-Chain "$key 的目录 $dir 不在 window/ 下" }
        $s = $series | Where-Object dir -eq $dir | Select-Object -First 1
        if (-not $s) { Stop-Chain "$Output\patches\series.json 里没有 $dir" }
        $r = Join-Path $SrcRoot $name
        if (@(& $GitExe -C $r remote).Count) { Stop-Chain "$r 有 remote：SrcRoot 只放没有 remote 的本地回放仓库" }
        if (Invoke-Git $r status --porcelain --untracked-files=no) { Stop-Chain "$r 有没提交的改动" }
        Invoke-Git $r cat-file -e "$($s.base)^{commit}" | Out-Null
        $prevHead = "$(Try-Git $r rev-parse --verify --quiet "refs/heads/$prevWindowBranch^{commit}")".Trim()
        $reused = [bool]($prevSeries | Where-Object dir -eq $dir)
        $cur = "$(Try-Git $r rev-parse --verify --quiet "refs/heads/$WindowReleaseBranch^{commit}")".Trim()
        $done = $cur -and "$(Invoke-Git $r rev-parse "$cur^{tree}")".Trim() -eq $s.tree -and [int]"$(Invoke-Git $r rev-list --count "$($s.base)..$cur")" -eq [int]$s.count
        if ($done) { Ok "$name（窗口）：$WindowReleaseBranch 已经是 $dir（$($cur.Substring(0, 12))）" }
        elseif ($reused) {
            if (-not $prevHead) { Stop-Chain "$name（窗口）沿用 $dir，但 $r 没有上一版的 $prevWindowBranch" }
            if ("$(Invoke-Git $r rev-parse "$prevHead^{tree}")".Trim() -ne $s.tree) { Stop-Chain "$name（窗口）沿用 $dir，但 $prevWindowBranch 的树不是 series.json 记的 $($s.tree)" }
            Invoke-ReplayCheckout $r -B $WindowReleaseBranch $prevHead
            Ok "$name（窗口）：沿用 $dir，$WindowReleaseBranch 指 $prevWindowBranch 的头"
        } else {
            $patches = @(Get-ChildItem -LiteralPath (Get-PatchExport $dir) -Filter *.patch | Sort-Object Name | ForEach-Object FullName)
            if ($patches.Count -ne [int]$s.count) { Stop-Chain "$dir 有 $($patches.Count) 个补丁，series.json 记的是 $($s.count)" }
            Invoke-ReplayCheckout $r -B $WindowReleaseBranch $s.base
            $saved = $env:GIT_COMMITTER_NAME, $env:GIT_COMMITTER_EMAIL
            $env:GIT_COMMITTER_NAME = "$(Invoke-Git $Repository config user.name)".Trim(); $env:GIT_COMMITTER_EMAIL = "$(Invoke-Git $Repository config user.email)".Trim()
            try { Invoke-ReplayAm $r @patches; $rc = $LASTEXITCODE }
            finally { $env:GIT_COMMITTER_NAME, $env:GIT_COMMITTER_EMAIL = $saved }
            if ($rc) { Stop-ReplayAm $r; Stop-Chain "$name（窗口）：git am 返回 $rc" }
            Ok "$name（窗口）：$dir 从基准回放 $($patches.Count) 个补丁"
        }
        Invoke-Git $r tag -f $WindowTag $WindowReleaseBranch | Out-Null
        $ours = @(Invoke-Git $r log --reverse --format=%T "$($s.base)..$WindowReleaseBranch")
        $orig = @(Invoke-Git (Join-Path $EmuSrc $repoPath) log --reverse --format=%T "$($s.base)..$($s.head)")
        if ($ours.Count -ne [int]$s.count -or ($ours -join ',') -ne ($orig -join ',')) { Stop-Chain "$name（窗口）：回放的 $($ours.Count) 个提交的树和 $(Join-Path $EmuSrc $repoPath) 的 $($s.head.Substring(0, 12)) 对不上" }
        $co = @(Invoke-Git $r log --format=%B "$($s.base)..$WindowReleaseBranch" | Select-String -Pattern '^Co-authored-by:').Count
        if ($co) { Stop-Chain "$name（窗口）：有 $co 行 Co-authored-by" }
        # 大文件只看这次新带进来的：上一版窗口分支、这一版和上一版的经典发版分支已经核过前面那一批
        $seen = @(foreach ($b in @($prevWindowBranch, $ReleaseBranch, $PrevBranch)) { $h = "$(Try-Git $r rev-parse --verify --quiet "refs/heads/$b^{commit}")".Trim(); if ($h) { "^$h" } })
        $big = @(& $GitExe -C $r rev-list --objects $WindowReleaseBranch @seen | & $GitExe -C $r cat-file --batch-check='%(objecttype) %(objectsize) %(rest)' |
                Where-Object { $_ -like 'blob *' } | ForEach-Object { $t, $z, $p = $_ -split ' ', 3; if ([int64]$z -gt 100MB) { $p } })
        if ($big) { Stop-Chain "$name（窗口）：有超过 GitHub 上限（100 MB）的文件：$($big -join '、')" }
        $headSha = "$(Invoke-Git $r rev-parse $WindowReleaseBranch)".Trim()
        Note "$name（窗口）：$WindowReleaseBranch = $($headSha.Substring(0, 12))，$WindowTag；逐提交的树一致"
        # Local：发布脚本在 SrcRoot 下找回放仓库用的目录名（窗口组和经典组回放在同一个仓库里）
        $entry = [ordered]@{ Name = "$name-window"; Repo = $full; Dir = $dir; Head = $headSha; Prev = $prevHead; Branch = $WindowReleaseBranch; Tag = $WindowTag; Local = $name }
        if ($prevHead) { $entry.PrevBranch = $prevWindowBranch } else { $entry.New = $true }
        $sources += , $entry
    }
    # 一条条输出（有序字典不会被展开）：调用处用 @(…) 收
    $sources
}

# 新引擎 goldfish 的回放：<SrcRoot>\goldfish 是没有 remote 的完整克隆。上一版的补丁系列里已经有这个组，就从上一版
# 的分支头（$PrevBranch，跨次版本时和这一版的 release/<X>.<Y> 不是同一条）接着打新增的补丁；第一次（或换了补丁目录）
# 从 series.json 的基线提交 git am 整个目录。补丁文件取这次发版 worktree 里的 patches\engine\（组包只导出经典三组）。
# 分支 release/<X>.<Y>、标签 v<版本>，和经典三个仓库一样。逐提交核树（对 NextSrc 下构建时的源码树）、Co-authored-by、
# 超过 100 MB 的文件；第一次没有上一版分支时，100 MB 那项从基线算起。

# After a carry-forward release the checkout's Next groups may be ahead of the published sources.
function Get-PreviousEngineRegistration {
    $name = "$($prevTag.Substring(1)).engine-sources.json"
    if ($PreviousDir -and (Test-Path -LiteralPath (Join-Path $PreviousDir $name))) {
        return Get-Content -Raw -LiteralPath (Join-Path $PreviousDir $name) | ConvertFrom-Json
    }
    $record = "release/$name"
    if (Invoke-Git $Repository ls-tree $prevTag '--' $record) {
        (Invoke-Git $Repository show "${prevTag}:$record") -join "`n" | ConvertFrom-Json
    }
}

# 引擎补丁的目录到 0.59 为止叫 next\，后来叫 engine\。旧标签、旧成品和 release/0.59 分支里还是老名字：比对时换成现在的，
# 找文件时照原样用
function ConvertTo-EngineDir([string]$dir) { $dir -creplace '^next/', 'engine/' }

function Get-PreviousPublishedSeries($Registration) {
    $series = @((Invoke-Git $Repository show "${prevTag}:patches/series.json") -join "`n" | ConvertFrom-Json)
    foreach ($s in $series) { $s.dir = ConvertTo-EngineDir $s.dir }
    if (-not $Registration) { return $series }
    $registered = @($Registration.series | ForEach-Object { $_.PSObject.Copy() })
    foreach ($s in $registered) { $s.dir = ConvertTo-EngineDir $s.dir }
    @($series | Where-Object dir -cnotlike 'engine/*') + $registered
}

function Get-RegisteredSourceTagHead([string]$Repo, [string]$Tag, [string]$Base, [string]$Tree, [int]$Count) {
    $head = "$(Try-Git $Repo rev-parse --verify --quiet "refs/tags/$Tag^{commit}")".Trim()
    if (-not $head) { Stop-Chain "$Repo 没有旧标签 $Tag；先取组织仓库的同一标签" }
    if ("$(Invoke-Git $Repo rev-parse "$head^{tree}")".Trim() -cne $Tree -or
            -not (Test-Ancestor $Repo $Base $head) -or
            [int]"$(Invoke-Git $Repo rev-list --count "$Base..$head")" -ne $Count) {
        Stop-Chain "$Repo 的旧标签 $Tag 与沿用成品登记的树、基线或补丁数对不上"
    }
    $head
}

# Verify the existing remote tag too. No checkout, replay, branch or tag is performed here.
function Get-ReusedEngineSource($engine, [string]$Name, [string]$Full, [string]$RepoPath, [string]$Tag) {
    $record = @($engine.series | Where-Object repo -ceq $RepoPath)
    if ($record.Count -ne 1) { Stop-Chain "$Name：沿用的成品缺唯一补丁组 $RepoPath" }
    $g = $record[0]
    if ($NoFetch) { $head = Get-RegisteredSourceTagHead (Join-Path $SrcRoot $Name) $Tag $g.base $g.tree $g.patches }
    else {
        # 只问 GitHub，不用本机的源码克隆
        $at = Get-GhJson api "repos/$Full/commits/tags/$Tag"
        $head = "$($at.sha)"
        $span = Get-GhJson api "repos/$Full/compare/$($g.base)...$($head)?per_page=1"
        if ($head -cnotmatch '^[0-9a-f]{40}$' -or $at.commit.tree.sha -cne $g.tree -or $span.status -cne 'ahead' -or $span.ahead_by -ne $g.patches) {
            Stop-Chain "$Full 的旧标签 $Tag 与沿用成品登记的树、基线或补丁数对不上"
        }
    }
    Ok "$Name：沿用 $Tag（只读核对，不建分支、不打 tag）"
    [ordered]@{ Name = $Name; Repo = $Full; Dir = $g.dir; Head = $head; Prev = $head; Tag = $Tag; Reused = $true }
}

# 编译时每个提交的树，给回放逐个比。引擎在别的电脑上编的，构建清单里的提交不在本机的 NextSrc 里：返回 $null，
# 只核提交数和最后的树（和 series.json、构建清单一致），回放打的就是登记的那些补丁。提交在本机就一定要比，一个都没有也算
function Get-BuildTrees([string]$srcTree, [string]$base, [string]$head) {
    if ($srcTree) {
        Invoke-Git $srcTree rev-parse --git-dir | Out-Null   # 仓库不在、打不开是错，不是「在别处编的」
        # 不带 ^{commit}：没有这个提交才返回非 0，提交坏了的让下面的 log 报错停下
        & $GitExe -C $srcTree cat-file -e $head 2>$null
        if (-not $LASTEXITCODE) { return , @(Invoke-Git $srcTree log --reverse --format=%T "$base..$head") }
    }
    Note "构建时的提交 $($head.Substring(0, 12)) 不在本机$(if ($srcTree) { " $srcTree" })：引擎在别处编的，只核提交数和最后的树"
}

function Invoke-ReplayNextGoldfish {
    $series = @(Get-Content -LiteralPath (Join-Path $Output 'patches\series.json') -Raw -Encoding utf8 | ConvertFrom-Json)
    $previousEngine = Get-PreviousEngineRegistration
    $prevSeries = @(Get-PreviousPublishedSeries $previousEngine)
    # QEMU / gfxstream / libslirp 由 Invoke-ReplayNextDependency 分别回放；这里只管 goldfish，别的 engine/ 组发版链不认识就停
    $other = @($series | Where-Object { "$($_.dir)" -cmatch '^(engine|next)/' -and "$($_.dir)" -cnotmatch '^(engine|next)/(qemu|gfxstream|libslirp)/' -and $_.repo -ne 'hardware/generic/goldfish' })
    if ($other) { Stop-Chain "这些 engine/ 组不是 goldfish，发版链不知道怎么回放：$((@($other | ForEach-Object dir)) -join '、')" }
    $groups = @($series | Where-Object { "$($_.dir)" -cmatch '^(engine|next)/' -and $_.repo -eq 'hardware/generic/goldfish' })
    if (-not $groups.Count) { Stop-Chain "$Output\patches\series.json 里没有 engine/ 组" }
    $r = Join-Path $SrcRoot 'goldfish'
    $srcTree = if ($NextSrc) { Join-Path $NextSrc 'hardware\generic\goldfish' }
    # 构建清单里每组的头就是构建时源码树里的提交（series.json 的头是同一次回放的记录，没给清单时用它）
    $builtGroups = @()
    if ($NextEngineManifest -and (Test-Path -LiteralPath $NextEngineManifest -PathType Leaf)) {
        $builtGroups = @((Get-Content -LiteralPath $NextEngineManifest -Raw -Encoding utf8 | ConvertFrom-Json).groups)
    }
    if (-not (Test-Path -LiteralPath $r -PathType Container)) { Stop-Chain "没有 $r：SrcRoot 下要放没有 remote 的完整克隆 goldfish\" }
    if (@(& $GitExe -C $r remote).Count) { Stop-Chain "$r 有 remote：SrcRoot 只放没有 remote 的本地回放仓库" }
    if ("$(Invoke-Git $r rev-parse --is-shallow-repository)".Trim() -ne 'false') { Stop-Chain "$r 是浅克隆：回放要完整的克隆" }
    if (Invoke-Git $r status --porcelain --untracked-files=no) { Stop-Chain "$r 有没提交的改动" }
    $sources = @()
    foreach ($s in $groups) {
        $dir = $s.dir
        $prev = $prevSeries | Where-Object dir -eq (ConvertTo-EngineDir $dir) | Select-Object -First 1
        $prevHead = ''
        if ($prev -and $previousEngine) {
            $prevHead = Get-RegisteredSourceTagHead $r $previousEngine.tag $prev.base $prev.tree $prev.count
        } elseif ($prev) {
            # 接着上一版的分支（跨次版本时是 release/<上一个 X>.<上一个 Y>，不是这一版的分支），和经典三个仓库的回放一样
            $prevHead = "$(Try-Git $r rev-parse --verify --quiet "refs/heads/$PrevBranch^{commit}")".Trim()
            if (-not $prevHead) { Stop-Chain "$r 没有 $PrevBranch，但上一版的补丁系列里已经有 $dir：先把上一版的回放分支准备好" }
        }
        & $GitExe -C $r cat-file -e "$($s.base)^{commit}" 2>$null
        if ($LASTEXITCODE) { Stop-Chain "$r 里没有基线提交 $($s.base)" }
        $cur = "$(Try-Git $r rev-parse --verify --quiet "refs/heads/$ReleaseBranch^{commit}")".Trim()
        $done = $cur -and "$(Invoke-Git $r rev-parse "$cur^{tree}")".Trim() -eq $s.tree -and [int]"$(Invoke-Git $r rev-list --count "$($s.base)..$cur")" -eq [int]$s.count
        if ($done) { Ok "goldfish：$ReleaseBranch 已经是 $dir（$($cur.Substring(0, 12))）" }
        else {
            $patchDir = Get-PatchExport $dir
            $patches = @(Get-ChildItem -LiteralPath $patchDir -Filter *.patch | Sort-Object Name | ForEach-Object FullName)
            if ($patches.Count -ne [int]$s.count) { Stop-Chain "$patchDir 有 $($patches.Count) 个补丁，series.json 记的是 $($s.count)" }
            $start =if ($prevHead) { $prevHead } else { $s.base }
            $skip = if ($prevHead) { [int]$prev.count } else { 0 }
            Invoke-ReplayCheckout $r -B $ReleaseBranch $start
            if ($skip -lt $patches.Count) {
                $saved = $env:GIT_COMMITTER_NAME, $env:GIT_COMMITTER_EMAIL
                # 提交者照经典的回放：维护者本人
                $env:GIT_COMMITTER_NAME = "$(Invoke-Git $Repository config user.name)".Trim(); $env:GIT_COMMITTER_EMAIL = "$(Invoke-Git $Repository config user.email)".Trim()
                try { Invoke-ReplayAm $r @($patches | Select-Object -Skip $skip); $rc = $LASTEXITCODE }
                finally { $env:GIT_COMMITTER_NAME, $env:GIT_COMMITTER_EMAIL = $saved }
                if ($rc) { Stop-ReplayAm $r; Stop-Chain "goldfish：git am 返回 $rc" }
                Ok "goldfish：$dir 从 $($start.Substring(0, 12)) 接着打 $($patches.Count - $skip) 个补丁"
            } else { Ok "goldfish：沿用 $dir，$ReleaseBranch 指 $($start.Substring(0, 12))" }
        }
        Invoke-Git $r tag -f "v$Version" $ReleaseBranch | Out-Null
        $headTree = "$(Invoke-Git $r rev-parse "$ReleaseBranch^{tree}")".Trim()
        if ($headTree -ne $s.tree) { Stop-Chain "goldfish：$ReleaseBranch 的树 $headTree 不是 series.json 记的 $($s.tree)" }
        # 逐提交核树：回放的每个提交对构建时源码树里对应的提交
        $built = $builtGroups | Where-Object { (ConvertTo-EngineDir $_.dir) -ceq (ConvertTo-EngineDir $dir) } | Select-Object -First 1
        $origHead = if ($built -and $built.head) { "$($built.head)".Trim() } else { $s.head }
        $ours = @(Invoke-Git $r log --reverse --format=%T "$($s.base)..$ReleaseBranch")
        $orig = Get-BuildTrees $srcTree $s.base $origHead
        if ($ours.Count -ne [int]$s.count) { Stop-Chain "goldfish：回放出 $($ours.Count) 个提交，series.json 记的是 $($s.count)" }
        if ($null -ne $orig -and ($ours -join ',') -ne ($orig -join ',')) { Stop-Chain "goldfish：回放的 $($ours.Count) 个提交的树和 $srcTree 的 $($origHead.Substring(0, 12)) 对不上" }
        $co = @(Invoke-Git $r log --format=%B "$($s.base)..$ReleaseBranch" | Select-String -Pattern '^Co-authored-by:').Count
        if ($co) { Stop-Chain "goldfish：有 $co 行 Co-authored-by" }
        $from = if ($prevHead) { $prevHead } else { $s.base }
        $big = @(& $GitExe -C $r rev-list --objects $ReleaseBranch "^$from" | & $GitExe -C $r cat-file --batch-check='%(objecttype) %(objectsize) %(rest)' |
                Where-Object { $_ -like 'blob *' } | ForEach-Object { $t, $z, $p = $_ -split ' ', 3; if ([int64]$z -gt 100MB) { $p } })
        if ($big) { Stop-Chain "goldfish：有超过 GitHub 上限（100 MB）的文件：$($big -join '、')" }
        $authors = @(Invoke-Git $r log --format='%an' "$($s.base)..$ReleaseBranch" | Sort-Object -Unique)
        $headSha = "$(Invoke-Git $r rev-parse $ReleaseBranch)".Trim()
        Note "goldfish：$ReleaseBranch = $($headSha.Substring(0, 12))，v$Version；$(if ($null -ne $orig) { '逐提交的树' } else { '最后的树' })一致；作者 $($authors.Count) 种"
        $entry = [ordered]@{ Name = 'goldfish'; Repo = 'ModAVD/ModAVDGoldfish'; Dir = $dir; Head = $headSha; Prev = $prevHead }
        if (-not $prevHead) { $entry.New = $true }
        # 沿用引擎的版本不建源码分支：上一版的头在编那个引擎的版本的分支上，不在上一版的
        elseif ($previousEngine) { $entry.PrevBranch = "release/$(Get-ReleaseVersionLine $previousEngine.tag.Substring(1))" }
        $sources += , $entry
    }
    $sources
}

# release.yml 上没有本机的回放仓库：engine_sources.py 从公开的源码仓库取上一版的头，打上新增的补丁，核对树和补丁数。这里只核、不推，
# 合并以后 release.yml 用同一段代码再做一遍，得到同样的提交，才推
function Get-EngineSourcesOnGitHub {
    $commit = "$(Invoke-Git $Wt rev-parse HEAD)".Trim()
    $folder = Join-Path $WorkRoot 'engine-sources'; $list = Join-Path $WorkRoot 'engine-sources.json'
    if (Test-Path -LiteralPath $folder) { Remove-Item -LiteralPath $folder -Recurse -Force }
    & $Python -B -I -X utf8 (Join-Path $ToolRoot 'engine_sources.py') replay --repository $Wt --commit $commit --previous $prevTag `
        --version $Version --work $folder --output $list | Out-Host
    if ($LASTEXITCODE) { Stop-Chain '引擎源码回放没过（原因见上面）' }
    @(Get-Content -Raw -LiteralPath $list -Encoding utf8 | ConvertFrom-Json)
}

# Next 依赖：先核公开基线，逐提交核对构建树后再更新分支和标签。
function Invoke-ReplayNextQemu([bool]$FirstNext) {
    Invoke-ReplayNextDependency $FirstNext 'qemu' 'third_party/qemu' 'qemu11' 'ModAVD/ModAVDQemu' 'QEMU 11'
}

function Invoke-ReplayNextSources([bool]$FirstNext) {
    @(Invoke-ReplayNextGoldfish) + @(Invoke-ReplayNextQemu $FirstNext) + @(Invoke-ReplayNextGfxstream $FirstNext) + @(Invoke-ReplayNextLibslirp $FirstNext)
}

function Invoke-ReplayNextGfxstream([bool]$FirstNext) {
    Invoke-ReplayNextDependency $FirstNext 'gfxstream' 'hardware/google/gfxstream' 'gfxstream-next' 'ModAVD/ModAVDGfxstream' 'gfxstream' -Optional
}

function Invoke-ReplayNextLibslirp([bool]$FirstNext) {
    Invoke-ReplayNextDependency $FirstNext 'libslirp' 'third_party/libslirp' 'libslirp' 'ModAVD/ModAVDLibslirp' 'libslirp' -Optional
}

function Invoke-ReplayNextDependency([bool]$FirstNext, [string]$Project, [string]$SourcePath, [string]$Name, [string]$PublishRepo, [string]$DisplayName, [switch]$Optional) {
    $prefix = "engine/$Project"
    $declared = Get-Content -LiteralPath (Join-Path $Wt 'patches/series.json') -Raw -Encoding utf8 | ConvertFrom-Json
    $groups = @($declared | Where-Object { (ConvertTo-EngineDir $_.dir) -clike "$prefix/*" })
    $bm = if ($NextEngineManifest) { Get-Content -LiteralPath $NextEngineManifest -Raw -Encoding utf8 | ConvertFrom-Json }
    $built = @($bm.groups | Where-Object { $_.repo -ceq $SourcePath })
    if ($groups.Count -gt 1) { Stop-Chain "发现多个 $prefix 补丁组" }
    if ($built.Count -ne $groups.Count) { Stop-Chain "构建清单和 series.json 的 $DisplayName 补丁组数对不上" }
    if ($Optional -and -not $groups.Count) { return }

    $r = Join-Path $SrcRoot $Name
    if (-not (Test-Path -LiteralPath $r -PathType Container)) { Stop-Chain "没有 $r：SrcRoot 下要放没有 remote 的完整克隆 $Name" }
    if (@(& $GitExe -C $r remote).Count) { Stop-Chain "$r 有 remote：SrcRoot 只放没有 remote 的本地回放仓库" }
    if ("$(Invoke-Git $r rev-parse --is-shallow-repository)".Trim() -ne 'false') { Stop-Chain "$r 是浅克隆：回放要完整的克隆" }
    if (Invoke-Git $r status --porcelain --untracked-files=no) { Stop-Chain "$r 有没提交的改动" }
    $snap = Get-Content -LiteralPath (Join-Path $Output 'snapshot.json') -Raw -Encoding utf8 | ConvertFrom-Json
    $q = @($snap.engine_next.upstream | Where-Object name -eq $Project)
    if (-not $q.Count -and $bm) { $q = @($bm.upstream | Where-Object name -eq $Project) }
    if ($q.Count -ne 1 -or $q[0].commit -cnotmatch '^[0-9a-f]{40}$') { Stop-Chain "需要唯一的 $DisplayName 40 位上游提交" }
    $commit = $q[0].commit
    $group = $null
    if ($groups.Count) {
        $group = $groups[0]
        if ((ConvertTo-EngineDir $group.dir) -cnotmatch "^${prefix}/[A-Za-z0-9][A-Za-z0-9_.-]*$" -or
            $group.dir.Contains('..') -or $group.repo -cne $SourcePath -or
            $q[0].path -cne $group.repo -or $group.base -cne $commit -or
            $group.tree -cnotmatch '^[0-9a-f]{40}$') {
            Stop-Chain "$prefix 与 $Project 的仓库、公开基线或最终树不匹配"
        }
    }
    & $GitExe -C $r cat-file -e "$commit^{commit}" 2>$null
    if ($LASTEXITCODE) { Stop-Chain "$r 里没有 $DisplayName 提交 $commit：先把上游这个提交取进本机仓库（git fetch）再跑" }
    $prevNextBranch = "next/release/$(Get-ReleaseVersionLine ($prevTag.Substring(1)))"
    $previousEngine = Get-PreviousEngineRegistration
    if ($previousEngine) { $prevNextBranch = "next/release/$(Get-ReleaseVersionLine $previousEngine.tag.Substring(1))" }
    $prevHead = ''
    # 可选的组（gfxstream、libslirp）：上一版发布的引擎补丁组里没有它，就按第一次发
    if ($Optional -and -not $FirstNext) {
        $previousPublished = @(Get-PreviousPublishedSeries $previousEngine)
        $FirstNext = -not @($previousPublished | Where-Object { $_.dir -clike "$prefix/*" }).Count
    }
    if (-not $FirstNext -and $previousEngine) {
        $previousDep = @($previousEngine.series | Where-Object repo -ceq $SourcePath)
        if ($previousDep.Count -ne 1) { Stop-Chain "上一版沿用的引擎登记缺唯一 $DisplayName 补丁组" }
        $old = $previousDep[0]
        $prevHead = Get-RegisteredSourceTagHead $r "next-$($previousEngine.tag)" $old.base $old.tree $old.count
    } elseif (-not $FirstNext) {
        $prevHead = "$(Try-Git $r rev-parse --verify --quiet "refs/heads/$prevNextBranch^{commit}")".Trim()
        if (-not $prevHead) { Stop-Chain "$r 没有上一版的 $prevNextBranch（上一版发过新引擎）：先把它准备好" }
        # 同一次版本重跑时，本机的分支可能已经指到本轮的头，上一版的标签不会动。
        if ($prevNextBranch -eq $NextReleaseBranch) {
            $tagHead = "$(Try-Git $r rev-parse --verify --quiet "refs/tags/next-$prevTag^{commit}")".Trim()
            if ($tagHead) { $prevHead = $tagHead }
        }
    }
    $head = $commit
    if ($group) {
        $g = $built[0]
        if ((ConvertTo-EngineDir $g.dir) -cne (ConvertTo-EngineDir $group.dir) -or $g.base -cne $commit -or $g.tree -cne $group.tree -or
            $g.patches -ne $group.count -or $g.replayed -isnot [bool] -or -not $g.replayed -or
            $g.head -cnotmatch '^[0-9a-f]{40}$') { Stop-Chain "构建清单与 $($group.dir) 不匹配或没有有效的构建提交" }
        $patches = @(Get-ChildItem -LiteralPath (Get-PatchExport $group.dir) -Filter *.patch -File |
                     Sort-Object Name)
        if ($patches.Count -lt 1 -or $patches.Count -ne $group.count) {
            Stop-Chain "${DisplayName}：补丁数量和 $($group.dir) 不匹配"
        }
        # 构建和发布分别回放，提交号可能不同。核对时用构建清单的 head，不用导出补丁时的 head。
        $srcTree = if ($NextSrc) { Join-Path $NextSrc $group.repo }
        $orig = Get-BuildTrees $srcTree $commit $g.head
        if ($null -ne $orig) { Invoke-Git $srcTree merge-base --is-ancestor $commit $g.head | Out-Null }
        # 照 goldfish：上一版已经发过同一个补丁目录（同一基线）时，从上一版的头接着打新增的补丁，
        # 新头才是上一版头的后代（发布脚本核「上一版远端分支是祖先」）。第一次、换目录或换基线才从基线打整组。
        $start = $commit; $skip = 0
        if ($prevHead) {
            $prevSeries = @(Get-PreviousPublishedSeries $previousEngine)
            $prevGroup = @($prevSeries | Where-Object { $_.dir -ceq (ConvertTo-EngineDir $group.dir) }) | Select-Object -First 1
            if ($prevGroup -and $prevGroup.repo -ceq $group.repo -and $prevGroup.base -ceq $commit) {
                $prevCount = [int]$prevGroup.count
                if ($prevCount -lt 1 -or $prevCount -gt $patches.Count) { Stop-Chain "${DisplayName}：上一版 $($group.dir) 记 $($prevGroup.count) 个补丁，这一版只有 $($patches.Count) 个" }
                & $GitExe -C $r merge-base --is-ancestor $commit $prevHead
                if ($LASTEXITCODE) { Stop-Chain "${DisplayName}：上一版的头 $prevHead 不在基线 $commit 之上" }
                $have = [int]"$(Invoke-Git $r rev-list --count "$commit..$prevHead")"
                if ($have -ne $prevCount) { Stop-Chain "${DisplayName}：上一版的头 $($prevHead.Substring(0, 12)) 在基线上有 $have 个提交，上一版 series.json 记的是 $prevCount" }
                $start = $prevHead; $skip = $prevCount
            }
        }
        Invoke-ReplayCheckout $r --detach $start
        if ($skip -lt $patches.Count) {
            $saved = $env:GIT_COMMITTER_NAME, $env:GIT_COMMITTER_EMAIL
            $env:GIT_COMMITTER_NAME = "$(Invoke-Git $Repository config user.name)".Trim()
            $env:GIT_COMMITTER_EMAIL = "$(Invoke-Git $Repository config user.email)".Trim()
            try {
                Invoke-ReplayAm $r @($patches | Select-Object -Skip $skip | ForEach-Object FullName)
                $rc = $LASTEXITCODE
            } finally { $env:GIT_COMMITTER_NAME, $env:GIT_COMMITTER_EMAIL = $saved }
            if ($rc) { Stop-ReplayAm $r; Invoke-ReplayCheckout $r --detach $commit; Stop-Chain "${DisplayName}：git am 返回 $rc" }
        }
        $head = "$(Invoke-Git $r rev-parse HEAD)".Trim()
        $ours = @(Invoke-Git $r log --reverse --format=%T "$commit..$head")
        if ($ours.Count -ne $group.count -or $ours[-1] -cne $group.tree -or ($null -ne $orig -and ($ours -join ',') -cne ($orig -join ','))) {
            Stop-Chain "${DisplayName}：回放的提交数、最终树或逐提交的树与 $($group.dir) 和构建提交 $($g.head) 对不上"
        }
        if ($skip) { Ok "${Name}：$($group.dir) 从上一版的头 $($start.Substring(0, 12)) 接着打 $($patches.Count - $skip) 个补丁" }
        else { Ok "${Name}：$($group.dir) 从基线 $($commit.Substring(0, 12)) 打 $($patches.Count) 个补丁" }
    }
    Invoke-ReplayCheckout $r -B $NextReleaseBranch $head
    Invoke-Git $r tag -f $NextTag $NextReleaseBranch | Out-Null
    Ok "${Name}：$NextReleaseBranch = $($head.Substring(0, 12))，$NextTag"
    $entry = [ordered]@{ Name = $Name; Repo = $PublishRepo; Dir = [string]$group.dir; Head = $head; Prev = $prevHead }
    if ($FirstNext) { $entry.New = $true }
    if (-not $group) { $entry.Upstream = $true }
    $entry.Branch = $NextReleaseBranch; $entry.Tag = $NextTag
    if (-not $FirstNext) { $entry.PrevBranch = $prevNextBranch }
    $entry
}

# 这次打包导出的一个补丁目录：新目录在 patches\ 下；发版分支里已经有的（比如提交以后重打包）release.ps1 导出到 work\patches-reused\。
# 新引擎的组（engine/ 开头）打包不导出：补丁本来就在这次发版 worktree 的 patches\ 下，series.json 和构建清单已经核对过它们
function Get-PatchExport([string]$dir) {
    if ($dir -cmatch '^(engine|next)/') {
        $p = Join-Path $Wt "patches\$dir"
        if (Test-Path -LiteralPath $p -PathType Container) { return $p }
        Stop-Chain "发版 worktree $Wt 里没有 $dir 的补丁（patches\ 下）"
    }
    foreach ($p in (Join-Path $Output "patches\$dir"), (Join-Path $Output "work\patches-reused\$dir")) { if (Test-Path -LiteralPath $p) { return $p } }
    Stop-Chain "打包输出 $Output 里没有 $dir 的补丁（patches\ 和 work\patches-reused\ 下都没有）"
}

# 一个补丁文件的 git patch-id --stable（只认改动本身）；不是补丁（没有 diff）时为空
function Get-PatchId([string]$file) {
    $out = & cmd.exe /d /c "`"$GitExe`" patch-id --stable < `"$file`""
    if ($LASTEXITCODE) { Stop-Chain "git patch-id 读不了 $file" }
    "$(@($out)[0])".Split(' ')[0]
}

# 这一版新增补丁的提交说明：新目录的全部补丁；目录上一版就有的（比如 goldfish 接着打）只算新增的那几个
function Get-IssuePatchText([object[]]$sources, [object[]]$prevSeries) {
    $text = (@($sources | Where-Object { -not $_.Reused -and $_.Dir -notmatch '^(engine|next|window)/' -and -not ($prevSeries | Where-Object dir -eq $_.Dir) } | ForEach-Object {
                Get-ChildItem -LiteralPath (Get-PatchExport $_.Dir) -Filter *.patch | ForEach-Object { [IO.File]::ReadAllText($_.FullName) } }) -join "`n")
    # 窗口补丁组里有经典引擎和以前的窗口组已经发过的同一批提交：只看那些都没有的补丁。按 git patch-id 比（只看改动、
    # 不看序号和顺序），两版之间窗口提交重排、rebase 过也不会漏看或多看（ModAVD#667 审查 P3-5）
    $windowNew = @($sources | Where-Object { $_.Dir -like 'window/*' -and -not ($prevSeries | Where-Object dir -eq $_.Dir) })
    $logSeries = @(if ($windowNew) { Get-Content -LiteralPath (Join-Path $Output 'logs\patch-series.json') -Raw -Encoding utf8 | ConvertFrom-Json })
    foreach ($s in $windowNew) {
        $repoOf = ($logSeries | Where-Object dir -eq $s.Dir | Select-Object -First 1).repo
        $known = @{}
        $olderDirs = @(@($logSeries | Where-Object { $_.repo -eq $repoOf -and $_.dir -notmatch '^(engine|next|window)/' } | ForEach-Object dir) +
            @($prevSeries | Where-Object { $_.repo -eq $repoOf -and $_.dir -like 'window/*' } | ForEach-Object dir))
        foreach ($d in $olderDirs) {
            $where = @((Join-Path $Output "patches\$d"), (Join-Path $Output "work\patches-reused\$d"), (Join-Path $Wt "patches\$d")) |
                Where-Object { Test-Path -LiteralPath $_ -PathType Container } | Select-Object -First 1
            if (-not $where) { Stop-Chain "找不到已发补丁目录 $d（打包输出和发版 worktree 的 patches\ 下都没有）" }
            foreach ($f in Get-ChildItem -LiteralPath $where -Filter *.patch) { $id = Get-PatchId $f.FullName; if ($id) { $known[$id] = $true } }
        }
        $text += "`n" + (@(Get-ChildItem -LiteralPath (Get-PatchExport $s.Dir) -Filter *.patch | Sort-Object Name |
                Where-Object { -not $known.ContainsKey("$(Get-PatchId $_.FullName)") } | ForEach-Object { [IO.File]::ReadAllText($_.FullName) }) -join "`n")
    }
    foreach ($s in @($sources | Where-Object { -not $_.Reused -and $_.Dir -match '^(engine|next)/' })) {
        $prev = $prevSeries | Where-Object dir -eq (ConvertTo-EngineDir $s.Dir) | Select-Object -First 1
        $skip = if ($prev) { [int]$prev.count } else { 0 }
        $text += "`n" + (@(Get-ChildItem -LiteralPath (Get-PatchExport $s.Dir) -Filter *.patch | Sort-Object Name |
                Select-Object -Skip $skip | ForEach-Object { [IO.File]::ReadAllText($_.FullName) }) -join "`n")
    }
    $text
}

# Keep the release-note and issue planners on the same incoming hold set. The artifact checker and matcher
# are read-only here; release.ps1 rejects any new automatic hold not in this plan.
function Resolve-NextOnlyIncomingHolds([string[]]$Explicit) {
    $a = @('next-only-incoming-plan', '--repository', $Wt, '--version', $Version,
        '--next-engine', $NextEngine, '--next-engine-manifest', $NextEngineManifest,
        '--window-archive', $WindowArchive, '--window-manifest', $WindowManifest, '--window-source', $WindowSource,
        '--baseline', $WindowBaseline)
    if ($WindowReusePackage) { $a += @('--window-reuse-package', $WindowReusePackage) }
    if ($RequireRebuiltEngine) { $a += '--require-rebuilt-engine' }
    $a += @($Explicit | ForEach-Object { "--keep-incoming=$_" })
    # The plan is machine-readable stdout. Let Python's stderr reach the console separately.
    $a += @('--history', $History)
    $plan = (& $Python -B -I -X utf8 $Tool @a) -join [Environment]::NewLine
    if ($LASTEXITCODE) { Stop-Chain "不能在汇总前核对仅新引擎包的 incoming（release_tools.py 返回 $LASTEXITCODE，详见上面的错误输出）。" }
    $auto = @($plan | ConvertFrom-Json)
    $related = @(foreach ($e in $auto) {
        if ($e.refs -or $e.fragments -or $e.unresolved_fragments) { $e.topic; continue }
        foreach ($number in $e.prs) {
            $body = (Get-GhJson pr view $number --repo "$Org/ModAVD" --json body).body
            if (Get-IncomingIssueRefs $body) { $e.topic; break }
        }
    })
    if ($related) {
        $missing = @($auto | ForEach-Object { $_.unresolved_fragments } | Where-Object { $_ } | Sort-Object -Unique)
        $detail = if ($missing) { "找不到原更新说明或改名后的记录：$($missing -join '、')。请核对重写后的说明；还提到未随包修复的片段要用 -Hold 指定。" } else { '' }
        Stop-Chain "这些经典主题不随包，但关联了更新说明或工单：$($related -join '、')。$($detail)请明确加 -KeepIncoming $($related -join ',') 后再汇总、组包和生成关单计划。"
    }
    if ($auto) {
        Warn "仅新引擎包自动保留的经典主题：$(($auto.topic | Sort-Object -Unique) -join '、')。"
    }
    @($Explicit + @($auto | ForEach-Object topic) | Sort-Object -Unique)
}

function Get-IncomingIssueRefs([string]$Body) {
    # Only issue numbers immediately after Refs count; allow an inline list, not unrelated links.
    $issueRef = 'ModAVD/ModAVD#(?<issue>[0-9]+)\b'
    $list = "(?i)\bRefs(?:[ \t]+|[ \t]*[:：][ \t]*)$issueRef(?:[ \t,，、;；]+$issueRef)*"
    foreach ($m in [regex]::Matches($Body, $list)) {
        foreach ($id in $m.Groups['issue'].Captures) { [int]$id.Value }
    }
}

# 改过的文件（每行一个 JSON 数组）交给汇总更新说明用的同一套规则：留在 incoming/ 的主题；是不是只和别的平台有关，
# 这样的修复随那些平台的包发，不带它们的版本里还没发出去
function Get-PrRules([string]$ref, [string[]]$paths, [string]$merge) {
    $opts = @($KeepIncoming | ForEach-Object { "--keep-incoming=$_" })
    $result = $paths | & $Python -I -X utf8 $Tool incoming-pr --repository $Repository "--commit=$merge" @opts
    if ($LASTEXITCODE) { Stop-Chain "判断 $ref 改了什么时出错" }
    $result | ConvertFrom-Json
}
# 逐页取完整的文件名，改名的两端都算
function Get-IncomingPr([string]$repo, [int]$num, [string]$merge) {
    $paths = Invoke-GhRead api "repos/$repo/pulls/$num/files" --paginate --jq '[.[] | .filename, (.previous_filename // empty)] | @json'
    $pr = Get-PrRules "$repo#$num" $paths $merge
    $refs = @(if ($pr.topics) {
        Get-IncomingIssueRefs (Get-GhJson pr view $num --repo $repo --json body).body
    })
    @{ topics = $pr.topics; only_notes = $pr.only_notes; refs = $refs; platforms = $pr.platforms; merge = $merge }
}

# 发版工具自己的功能 PR 也可能以「发版」开头。只认发版来源分支（含旧版 rel/）和它对应的目标版本线。
function Get-IssuePr([string]$repo, [int]$num) {
    $incoming = $KeepIncoming -and $repo -eq "$Org/ModAVD"
    $fields = if ($incoming) { 'headRefName,baseRefName,mergeCommit' } else { 'headRefName,baseRefName,files,mergeCommit' }
    $pr = Get-GhJson pr view $num --repo $repo --json $fields
    if (-not $pr.headRefName -or -not $pr.baseRefName) { Stop-Chain "查不到 $repo#$num 的来源或目标分支" }
    if ($pr.baseRefName -cmatch '^release/(\d+\.\d+)$') {
        $v = [regex]::Escape($Matches[1]) + '\.\d+'
        if ($pr.headRefName -cmatch "^(rel/$v(-prep)?|release-prep/$v|release-files/$v(-\d+)?)$") { return }
    }
    # 只加 changelog.d 说明文件的 PR（比如给模拟器源码补丁补的更新说明）不算修它的。
    if ($incoming) {
        $found = Get-IncomingPr $repo $num $pr.mergeCommit.oid
        $found.base = $pr.baseRefName; $found.head = $pr.headRefName
        return $found
    }
    $code = @($pr.files | Where-Object { -not $_.path.StartsWith('changelog.d/', [StringComparison]::Ordinal) })
    if (-not $code.Count) { return }
    $platforms = @(if ($repo -ceq "$Org/ModAVD" -and @($code.path -cmatch '^(ports|tests)/|^tools/pubrel/config/package-inputs\.json$').Count) {
        (Get-PrRules "$repo#$num" (ConvertTo-Json -Compress @($pr.files.path)) $pr.mergeCommit.oid).platforms
    })
    @{ topics = @(); only_notes = $false; merge = $pr.mergeCommit.oid; platforms = $platforms; base = $pr.baseRefName; head = $pr.headRefName }
}

# 这一版关的 issue：带 0-pending-release 的（或 -IssueNumbers），逐个从时间线找修它的、已合的 PR（ModAVD 和组件仓库，去掉发版 PR），
# 找不到就在新补丁目录的提交说明里找「ModAVD/ModAVD#N」（模拟器源码补丁没有 PR）；-IssuesFile 里写了的按它的
function Find-Issues([object[]]$sources) {
    if ($null -ne $PushedIssues) { return , $PushedIssues }
    # 参数是 [string[]]，转成数再比（$override 的键是数）
    $nums = @(if ($IssueNumbers.Count) { $IssueNumbers | ForEach-Object { [int]$_ } } else { @(Get-GhJson issue list --repo "$Org/ModAVD" --label 0-pending-release --state open --limit 300 --json number | ForEach-Object number) })
    $override = @{}
    if ($IssuesFile) { foreach ($e in @((Import-PowerShellDataFile -LiteralPath $IssuesFile).Issues)) { $override[[int]$e.Issue] = $e } }
    foreach ($n in $override.Keys) { if ($n -notin $nums) { $nums += $n } }
    if ($override.Count) { Note "按 $IssuesFile 的：$(($override.Keys | Sort-Object | ForEach-Object { "#$_" }) -join '、')" }
    $prevSeries = @(Get-PreviousPublishedSeries (Get-PreviousEngineRegistration))
    $patchText = Get-IssuePatchText $sources $prevSeries
    $tags = @{}
    foreach ($pin in (Read-ReleaseComponents).components.GetEnumerator()) {
        # 不是自己维护的：安装器镜像和社区界面（登记在 component_pins.py，名字都以 community_ 开头）
        if ($pin.Key -ne 'installerx' -and $pin.Key -notlike 'community_*') { $tags[$pin.Value.repo] = $pin.Value.commit }
    }
    $prFiles = @{}
    $deferred = @($script:EngineReusePlan.omitted | Where-Object { $_ })
    $out = @(); $missing = @(); $elsewhere = @()
    # gh 给的号是 Int64，$override 的键是 Int32：ContainsKey 按类型比，先都转成 [int]
    foreach ($n in @($nums | ForEach-Object { [int]$_ } | Sort-Object -Unique)) {
        if (@($deferred | Where-Object { $n -in $_.issues }).Count) {
            $reason = '补丁没进这一版的引擎（沿用成品），保留到重编后。'
            $out += , @{ Issue = $n; Prs = @(); Kind = 'hold'; Note = $reason }
            Note "#$n（hold）：$reason"; continue
        }
        if ($override.ContainsKey($n)) { $out += , $override[$n]; Note "#$n：按 $IssuesFile"; continue }
        $issue = Get-GhJson issue view $n --repo "$Org/ModAVD" --json 'state,title,labels'
        $platforms = @($issue.labels | ForEach-Object name | Where-Object { $_ -clike 'platform:*' })
        # 只有明确标为 Linux/macOS、且这一版没有相关平台成品的 issue 才保留；不改变未标注或其它平台的处理。
        if ($platforms.Count -and -not @($platforms | Where-Object { $_ -cnotin @('platform:linux', 'platform:macos') }).Count) {
            $shipped = (($platforms -ccontains 'platform:linux') -and @($PlatformAssets.Keys -clike 'linux-*').Count) -or
                       (($platforms -ccontains 'platform:macos') -and @($PlatformAssets.Keys -clike 'macos-*').Count)
            if (-not $shipped) {
                $reason = "这一版没有 issue 所涉及的平台成品（$($platforms -join '、')），保留到对应平台发出。"
                $out += , @{ Issue = $n; Prs = @(); Kind = 'hold'; Note = $reason }
                Note "#$n（hold）：$reason"; continue
            }
        }
        $kind = if ($issue.state -eq 'CLOSED') { 'comment' } else { 'close' }
        $jq = '.[] | select(.event == "cross-referenced" and .source.issue.pull_request.merged_at != null) | "\(.source.issue.repository.full_name)#\(.source.issue.number)"'
        $kept = @(); $unshipped = @(); $unshippedEngine = @(); $absent = @(); $present = @(); $onMain = @(); $inBranch = $false
        $prs = @(Invoke-GhRead api "repos/$Org/ModAVD/issues/$n/timeline" --paginate --jq $jq | ForEach-Object {
                $ref = $_
                $repo, $num = $ref -split '#'
                $short = $repo.Substring($repo.IndexOf('/') + 1)
                if ($repo -ceq "$Org/ModAVD" -and @($deferred | Where-Object pr -eq ([int]$num)).Count) {
                    $unshippedEngine += "$ref"; return
                }
                if ($repo -ceq "$Org/ModAVD" -or $tags.ContainsKey($repo)) {
                    if (-not $prFiles.ContainsKey($ref)) { $prFiles[$ref] = Get-IssuePr $repo $num }
                    $pr = $prFiles[$ref]
                    if ($pr -and $pr.topics) {
                        if ($n -in $pr.refs) { $kept += $pr.topics }
                    } elseif ($pr -and $pr.platforms) {
                        $fix = "$($pr.platforms -join '、')：$short#$num"
                        if (@($pr.platforms | Where-Object { $PlatformAssets.Contains($_) }).Count) { $present += $fix } else { $absent += $fix }
                    } elseif ($pr -and -not $pr.only_notes) {
                        if ($tags.ContainsKey($repo)) {
                            if ($pr.merge -notmatch '^[0-9a-f]{40}$') { Stop-Chain "$ref 缺少合并提交" }
                            $selectedCommit = $tags[$repo]
                            $status = Invoke-GhRead api "repos/$repo/compare/$($pr.merge)...$($selectedCommit)?per_page=1" --jq .status
                            if ($status -cnotin @('ahead', 'identical')) {
                                $unshipped += "$ref 不在本版组件提交 $selectedCommit"
                                return
                            }
                        } elseif ($Unattended) {
                            if (-not ($pr.merge -and (Test-Ancestor $Repository $pr.merge $Route.Head))) {
                                $onMain += "$ref 还没进 $ReleaseBranch"
                                return
                            }
                            if ($pr.base -ceq $ReleaseBranch -and $pr.head -cne 'main') { $inBranch = $true }   # 把 main 并进来的不是修复
                        }
                        "$short#$num"
                    }
                }
            } | Sort-Object -Unique)
        # 同一个修复在 main 和发版分支各合一次的：发版分支上那个进来了就算发了
        if (-not $inBranch) { $unshipped += $onMain }
        # 只发了一部分也不能关：必要补丁的 hold 优先于其它仓库已发的 PR；显式 -IssuesFile 已在循环开头处理。
        if ($kept) {
            $topics = ($kept | Sort-Object -Unique | ForEach-Object { "incoming/$_" }) -join '、'
            $reason = "修复所需的补丁还留在 $topics，未随 ModAVD $Version 发布，等对应引擎重编后再关。"
            # hold：不评论、留着 0-pending-release，下一版再核（keep 会去掉标签，下一版就扫不到了）
            $out += , @{ Issue = $n; Prs = @(); Kind = 'hold'; Note = $reason }
            Note "#$n（hold）：$reason"; continue
        }
        if ($unshippedEngine) {
            $reason = "补丁没进这一版的引擎（$($unshippedEngine -join '、')；沿用成品）。"
            $out += , @{ Issue = $n; Prs = @(); Kind = 'hold'; Note = $reason }
            Note "#$n（hold）：$reason"; continue
        }
        if ($unshipped) {
            $reason = $unshipped -join '；'
            $out += , @{ Issue = $n; Prs = @(); Kind = 'hold'; Note = "$reason；保留到含修复的版本发出。" }
            Note "#$n（hold）：$reason"; continue
        }
        # 有修复随这一版的 Windows 包发出就照常处理；只改别的平台的 PR 不拦，在日志里写明
        $others = if ($absent -or $present) { "；另有只改别的平台的 PR：$(($absent + $present) -join '；')" }
        if ($prs) {
            $left = if ($inBranch -and $onMain) { "$($onMain -join '；')。" } else { '' }
            $out += , @{ Issue = $n; Prs = $prs; Kind = $kind; Note = $left }
            Note "#$n：$($prs -join '、')（$kind）$others$(if ($left) { "；$left" })"; continue
        }
        if ($patchText -match "ModAVD/ModAVD#$n(?!\d)") {
            $out += , @{ Issue = $n; Prs = @(); Kind = $kind; Note = "修改是模拟器源码补丁（没有 PR），随 $Version 重编的模拟器一起发。" }
            Note "#$n：模拟器源码补丁（$kind）"; continue
        }
        if ($absent) {
            $reason = "修复在这一版不带的平台的包里（$($absent -join '；')）。"
            $out += , @{ Issue = $n; Prs = @(); Kind = 'hold'; Note = $reason }
            Note "#$n（hold）：$reason"; continue
        }
        if ($Unattended) {
            # 没人能写 -IssuesFile：不确定的不关，留着标签给下一版或者人工核。标题是外面的人写的，也会改，不写进清单
            $reason = if ($present) { "修复在别的平台的包里（$($present -join '；')），要人核对包里有没有。" } else { '找不到修它的 PR，要人核对。' }
            $out += , @{ Issue = $n; Prs = @(); Kind = 'hold'; Note = $reason }
            Warn "#$n（hold）：$reason"; continue
        }
        if ($present) { $elsewhere += "#$n $($issue.title)（$($present -join '；')）"; continue }
        $missing += "#$n $($issue.title)"
    }
    if ($elsewhere) {
        # 这些包是另外打的，和发版提交没有关系，从这里看不出含不含这些修复
        Stop-Chain "这几个 issue 的修复在别的平台的包里：$($elsewhere -join '；')。核对包里有没有，写进 -IssuesFile 再跑：有就用 Kind = 'close'，在 Note 里写明修复随哪个平台的包发出、不写 Prs；没有就用 'hold'"
    }
    if ($missing) {
        Stop-Chain "这几个 issue 找不到修它的 PR，也不在新补丁的提交说明里：$($missing -join '；')。写进 -IssuesFile（Kind = 'close' 写 Prs；这一版只修了一部分用 'keep'，评论、不关、去标签；修复还没进这一版用 'hold'，不评论、留标签下一版再核）再跑"
    }
    , $out
}

# 发布清单（publish-release.ps1 -PlanFile 读；格式见 release-pr.ps1 和维护者本机的发布脚本）
function Write-Plan([object[]]$sources, [object[]]$issues) {
    $snap = Get-Content -LiteralPath (Join-Path $Output 'snapshot.json') -Raw -Encoding utf8 | ConvertFrom-Json
    $own = $snap.own
    $pr = if ($Route.Attachments) { @{ head = $Route.Head } } else { $State.pr }
    $pinned = (Read-ReleaseComponents).components
    if ($snap.component_resolution_sha256 -and $snap.component_resolution_sha256 -cne (Sha $ComponentSelection)) {
        Stop-Chain '发布清单的组件解析表与组包快照不一致'
    }
    $tags = @(foreach ($name in ($pinned.Keys | Sort-Object)) { "$name = $(Q $pinned[$name].tag)" })
    $lines = @('@{',
        "    # ModAVD $Version 的发布清单：tools\pubrel\release-chain.ps1 生成（$((Get-Date).ToString('yyyy-MM-dd HH:mm'))），再跑会重写",
        "    Version = $(Q $Version)",
        "    ReleasePr = $(if ($pr -and $pr.number) { $pr.number } else { 0 }); ReviewedHead = $(Q $(if ($pr -and $State.reviewed -and $State.reviewed -eq $pr.head) { $State.reviewed } else { '' })); Output = $(Q $Output)",
        "    SeriesFallback = $(Q (Join-Path $Output 'patches\series.json'))",
        "    SrcRoot = $(Q $SrcRoot)",
        "    PrevBranch = $(Q $PrevBranch)",
        "    Manager = $(Q $(if ($own) { $own.manager.version } else { $pinned.manager.tag.Substring(1) }))",
        "    Components = @{ $($tags -join '; ') }")
    if ($Route.Attachments) {
        $lines += "    ReleaseHead = $(Q $Route.Head); PreviousTag = $(Q $prevTag)"
        $lines += "    RecordHashes = $(Q $State.candidate.records)"
    }
    $lines += '    Sources = @('
    foreach ($s in $sources) {
        $line = "        @{ Name = $(Q $s.Name); Repo = $(Q $s.Repo); Dir = $(Q $s.Dir); Head = $(Q $s.Head); Prev = $(Q $s.Prev)"
        if ($s.New) { $line += '; New = $true' }
        if ($s.Reused) { $line += '; Reused = $true' }
        if ($s.Upstream) { $line += '; Upstream = $true' }
        if ($s.Branch) { $line += "; Branch = $(Q $s.Branch)" }
        if ($s.Tag) { $line += "; Tag = $(Q $s.Tag)" }
        if ($s.PrevBranch) { $line += "; PrevBranch = $(Q $s.PrevBranch)" }
        if ($s.Local) { $line += "; Local = $(Q $s.Local)" }
        $lines += $line + ' }'
    }
    $lines += '    )'
    if ($NextEngine) {
        if (-not $snap.engine_next) { Stop-Chain "$Output\snapshot.json 里没有新引擎的记录（engine_next）" }
        $lines += "    NextEngine = @{ Version = $(Q $snap.engine_next.version); Sha256 = $(Q $snap.engine_next.artifact.sha256) }"
    }
    if ($snap.window) { $lines += "    Window = @{ Sha256 = $(Q $snap.window.sha256) }" }
    $lines += '    Issues = @('
    foreach ($e in $issues) { $lines += "        @{ Issue = $([int]$e.Issue); Prs = @($((@($e.Prs) | Where-Object { $_ } | ForEach-Object { Q $_ }) -join ', ')); Kind = $(Q $e.Kind); Note = $(Q $e.Note) }" }
    $lines += '    )'
    $lines += '}'
    [IO.File]::WriteAllText($PlanPath, ($lines -join "`r`n") + "`r`n", [Text.UTF8Encoding]::new($true))
    Import-PowerShellDataFile -LiteralPath $PlanPath | Out-Null
}

# 同一份记录进发版提交，或留在工作目录等发布时上传。
function Write-ReleaseRecords([string]$Root) {
    New-Item -ItemType Directory -Force (Join-Path $Root 'release') | Out-Null
    foreach ($pair in @(@('release-notes.md', "$Version.md"), @('SHA256SUMS.txt', "$Version.SHA256SUMS.txt"), @('release-assets.json', "$Version.assets.json"),
            @('source\SHA256SUMS.txt', "$Version.sources.SHA256SUMS.txt"))) {
        Copy-Item -LiteralPath (Join-Path $Output $pair[0]) -Destination (Join-Path $Root "release\$($pair[1])") -Force
    }
    Read-ReleaseComponents | Out-Null
    Copy-Item -LiteralPath $ComponentSelection -Destination (Join-Path $Root "release\$Version.components.json") -Force
    $reuseRecord = Join-Path $Output 'source\engine-sources.json'
    if (Test-Path -LiteralPath $reuseRecord -PathType Leaf) {
        Copy-Item -LiteralPath $reuseRecord -Destination (Join-Path $Root "release\$Version.engine-sources.json") -Force
    }
    & $PwshExe -NoProfile -File (Join-Path $ToolRoot 'release-pr.ps1') -PlanFile $PlanPath -Repository $Root -Python $Python
    if ($LASTEXITCODE) { Stop-Chain "release-pr.ps1 返回 $LASTEXITCODE" }
    if ($Route.Attachments) {
        foreach ($name in 'changelog.json', 'changelog-held.json') {
            Copy-Item -LiteralPath (Join-Path $config $name) -Destination (Join-Path $Root "release\$Version.$name") -Force
        }
    }
}

# 更新内容接着上一版的记录写。发版分支上先写好的、这一版要扣下的说明留着（在 GitHub 上发给不了 -Hold）
function Copy-PreviousRecords([string]$config) {
    $own = Join-Path $Wt 'tools/pubrel/config/changelog-held.json'
    $ahead = if (Test-Path -LiteralPath $own) { (Get-Content -LiteralPath $own -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable)["v$Version"] }
    New-Item -ItemType Directory -Force $config | Out-Null
    foreach ($name in 'changelog.json', 'changelog-held.json') {
        Copy-Item -LiteralPath (Join-Path $PreviousDir $name) -Destination $config -Force
    }
    if (-not $ahead) { return }
    $file = Join-Path $config 'changelog-held.json'
    $held = Get-Content -LiteralPath $file -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
    $held["v$Version"] = $ahead
    Write-Lf $file ($held | ConvertTo-Json -Depth 5)
}

function Assert-AttachmentPackage {
    $hint = '换新工作目录加 -RequireReleasePr 走发版 PR'
    if ((Invoke-Git $Wt rev-parse HEAD) -cne $Route.Head -or (Invoke-Git $Wt status --porcelain --untracked-files=all)) {
        Stop-Chain "打包后工作树有变化（含 manifests 同步、incoming 删除），$hint"
    }
    foreach ($path in 'patches/series.json', 'patches/BASE.md') {
        if ((Sha (Join-Path $Output $path)) -cne (Sha (Join-Path $Wt $path))) { Stop-Chain "$path 有新登记，$hint" }
    }
    $dirs = Get-Content -LiteralPath (Join-Path $Output 'logs/patch-dirs.json') -Raw | ConvertFrom-Json -AsHashtable
    $series = Get-Content -LiteralPath (Join-Path $Wt 'patches/series.json') -Raw | ConvertFrom-Json
    foreach ($entry in $dirs.Values) {
        if ($entry.new -or $entry.dir -cnotin $series.dir) { Stop-Chain "新增补丁目录 $($entry.dir)，$hint" }
    }
    if ($NextEngine) {
        & $Python -I -X utf8 $Tool sync-next-engine --repository $Wt --output $Output --attachment-release
        if ($LASTEXITCODE) { Stop-Chain "新引擎登记未通过，$hint" }
    }
}

function Complete-AttachmentRelease([object[]]$sources, [object[]]$issues) {
    Assert-AttachmentPackage
    $records = Join-Path $WorkRoot 'release'
    # 只清本版生成的记录，尤其是重打后可能不再生成的 engine-sources.json。
    if (Test-Path -LiteralPath $records) {
        Get-ChildItem -LiteralPath $records -File -Filter "$Version.*" | Remove-Item -Force
    }
    Write-ReleaseRecords $WorkRoot
    # 同一个提交可以发不同的包。只有这批记录（含 ZIP 校验表）没变才能沿用回归结果。
    $key = Get-TreeHash $records
    $same = $State.candidate.head -ceq $Route.Head -and $State.candidate.records -ceq $key
    if (-not $same) { $State.reviewed = '' }
    $State.candidate = @{ head = $Route.Head; records = $key }
    Save-State
    if ($ReviewedHead) {
        if (-not $same -or $ReviewedHead -cne $Route.Head) { Stop-Chain '候选包、记录或分支头已变，重新回归再标记' }
        $State.reviewed = $ReviewedHead
    }
    Write-Plan $sources $issues
    Done 'attachments'
    Ok "发版记录 $records，v$Version -> $($Route.Head)，跳过发版 PR 和并回"
    if (-not $State.reviewed) { Note "按 $Output 回归后加 -ReviewedHead $($Route.Head) 重跑" }
    else { Note "回归已标记，接下来：publish-release.ps1 -PlanFile $PlanPath" }
}

# 发版提交：打包带出的改动一个；补丁系列、BASE.md、release/<版本>.* 一个。BASE.md 的「发布前填写」要读补丁来写，有就停
function Write-ReleaseCommits {
    $pk = $State.stages.package
    if (-not (Test-PackageWorktree $pk)) { Stop-Chain "$Wt 在打包后还有其他改动，核对后再跑" }
    # git add 只给目录或暂存区里有的：release.ps1 收录 incoming/ 时已经 git rm 了，两处都没有它，git add 会报 pathspec 不匹配。
    # 提交再加上 HEAD 里有的，暂存好的删除才进得来
    $addPaths = @('manifests', 'incoming' | Where-Object { (Test-Path -LiteralPath (Join-Path $Wt $_)) -or (Try-Git $Wt ls-files '--' $_) })
    $paths = @('manifests', 'incoming' | Where-Object { $addPaths -contains $_ -or (Try-Git $Wt ls-tree -d HEAD $_) })
    # 每个提交只看、只提交自己的路径：暂存区里别的东西（比如上一轮停下时留下的）不混进来
    $before = Invoke-Git $Wt rev-parse HEAD
    $remaining = Get-PackageWorktreeKey ([bool]$pk.data.filling) $before -WithoutPackage
    if ($addPaths) { Invoke-Git $Wt add -A '--' @addPaths | Out-Null }
    if ($paths -and (Invoke-Git $Wt diff --cached --name-only '--' @paths)) {
        $expectedTree = Invoke-Git $Wt write-tree
        Invoke-Git $Wt commit -q -m "发版：ModAVD $Version 打包带出的改动" '--' @paths | Out-Null
        Save-PackageTransition $pk $before $remaining $expectedTree
        Ok "提交 $(Invoke-Git $Wt rev-parse --short=12 HEAD)：打包带出的改动（$((Invoke-Git $Wt show --name-only --format= HEAD | ForEach-Object { ($_ -split '/')[0..1] -join '/' } | Select-Object -Unique) -join '、')）"
    }
    $dirs = Get-Content -LiteralPath (Join-Path $Output 'logs\patch-dirs.json') -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
    $prevSeries = @((Invoke-Git $Repository show "${prevTag}:patches/series.json") -join "`n" | ConvertFrom-Json)
    $newDirs = @($dirs.Values | ForEach-Object { $_.dir } | Where-Object { $d = $_; -not ($prevSeries | Where-Object dir -eq $d) })
    $baseMd = Join-Path $Wt 'patches\BASE.md'
    $baseText = [IO.File]::ReadAllText($baseMd, $Utf8)
    # 在 worktree 里填过的 BASE.md 不盖掉：新目录都已经写进去了就不再拷
    if (@($newDirs | Where-Object { -not $baseText.Contains("``$_``") })) { Copy-Item -LiteralPath (Join-Path $Output 'patches\BASE.md') -Destination $baseMd -Force }
    # 只重编新引擎时没有新的经典补丁目录。单独合入新引擎版本行，重跑时也核对已填过的表。
    if ($NextEngine) {
        & $Python -I -X utf8 $Tool sync-next-engine --repository $Wt --output $Output
        if ($LASTEXITCODE) { Stop-Chain "核对新引擎版本表失败：$baseMd" }
    }
    Copy-Item -LiteralPath (Join-Path $Output 'patches\series.json') -Destination (Join-Path $Wt 'patches\series.json') -Force
    foreach ($d in $newDirs) {
        $dst = Join-Path $Wt "patches\$d"
        $src = Get-PatchExport $d
        if (Test-Path -LiteralPath $dst) { Remove-Item -LiteralPath $dst -Recurse -Force }
        New-Item -ItemType Directory -Force (Split-Path $dst -Parent) | Out-Null
        Copy-Item -LiteralPath $src -Destination $dst -Recurse
    }
    Write-ReleaseRecords $Wt
    $ph = @(Select-String -LiteralPath $baseMd -SimpleMatch $Placeholder)
    if ($ph) {
        $pk.data.worktree = Get-PackageWorktreeKey $true
        if ($null -eq $pk.data.worktree) { Stop-Chain "$Wt 有发版文件以外的改动，核对后再跑" }
        $pk.data.filling = $true
        Save-State
        Stop-Chain "$baseMd 里还有 $($ph.Count) 处「$Placeholder」（第 $(($ph.LineNumber) -join '、') 行）：读 patches 下这一版新补丁和它们所改文件的文件头，照上面几行的写法写上许可证、各做了什么（不用提交）再跑"
    }
    Invoke-Git $Wt add -A '--' patches release | Out-Null
    if (Invoke-Git $Wt diff --cached --name-only '--' patches release) {
        Invoke-Git $Wt commit -q -m "发版：ModAVD $Version 补丁系列和发版文件" '--' patches release | Out-Null
        Ok "提交 $(Invoke-Git $Wt rev-parse --short=12 HEAD)：补丁系列和发版文件"
    } else { Ok '补丁系列和发版文件没变' }
    $left = @(Invoke-Git $Wt status --porcelain)
    if ($left) { Stop-Chain "$Wt 还有没提交的改动：$($left -join '；')" }
    $pk.data.worktree = ''
    $pk.data.filling = $false
}

# 发版 PR 里新引擎那一行：版本、成品哈希、QEMU 11 和 gfxstream 的提交。不带新引擎时是空数组。
function Get-EngineSummaryLine($engine) {
    if (-not $engine) { return @() }
    $qemuCommit = @($engine.upstream | Where-Object name -eq 'qemu' | ForEach-Object commit) | Select-Object -First 1
    $gfxCommit = @($engine.upstream | Where-Object name -eq 'gfxstream' | ForEach-Object commit) | Select-Object -First 1
    $qemu = $engine.series | Where-Object repo -eq 'third_party/qemu'
    $source = if ($qemu) { "基线 ``$qemuCommit``（$($qemu.dir)，回放后的树 ``$($qemu.tree)``）" } else { "``$qemuCommit``" }
    $versionText = if ($engine.reuse) { "新引擎沿用 $($engine.version) 成品（源码 $($engine.reuse.tag)）" } else { "新引擎 $($engine.version)" }
    @("$versionText（成品 SHA-256 ``$($engine.artifact.sha256)``）：QEMU 11 $source，gfxstream ``$gfxCommit``。")
    foreach ($omission in @($script:EngineReusePlan.omitted | Where-Object { $_ })) {
        "- 这一版没带（沿用成品）：``$($omission.path)``$(if ($omission.pr) { ' (ModAVD#' + $omission.pr + ')' })。"
    }
}

# 发版 PR：推 release-prep/<版本> 到 fork（只快进），开进 release/<X>.<Y>；已经开着的只动 Reviewed-Head 那一行（正文里人写的回归不动）。
# Reviewed-Head 只在给了 -ReviewedHead、而且它就是现在的头时写；头变了，旧的标记作废
function Open-ReleasePr([object[]]$sources, [object[]]$issues) {
    $full = "$Org/ModAVD"; $fork = Get-Fork $Repository
    Fetch-ReleaseBranch $Repository
    if (-not $DryRun) { $State.remoteWriteStarted = $true; Save-State }
    if (-not (Try-Git $Repository rev-parse --verify --quiet "refs/remotes/upstream/$ReleaseBranch")) {
        if ($Unattended -and -not $DryRun) { Stop-Chain "$ReleaseBranch 不见了：推更新内容的时候建过它。看一眼是谁删的，再点一次 Run workflow，版本号填 $Version" }
        $main = "$(Invoke-Git $Repository rev-parse refs/remotes/upstream/main)".Trim()
        Note "在 upstream main 头 $($main.Substring(0, 12)) 上建 $ReleaseBranch"
        Invoke-GhChange api "repos/$full/git/refs" -f "ref=refs/heads/$ReleaseBranch" -f "sha=$main" --jq .ref | Out-Null
    }
    $head = "$(Invoke-Git $Wt rev-parse HEAD)".Trim()
    if ($DryRun) { Note "（试跑，不推）$RelBranch = $head" }
    else {
        Invoke-WithReleaseToken { & $GitExe -C $Wt push -q origin "HEAD:refs/heads/$RelBranch" }
        if ($LASTEXITCODE -and $Unattended) { Stop-Chain "$RelBranch 上有不是这一版现在做出来的提交（$ReleaseBranch 前进了、发版工具更新以后重新拼过包、issue 的处理变了，或者有人往上推过），也可能只是推送失败：看一眼那条分支，确认没用就关掉它的 PR、删掉分支，再点一次 Run workflow，版本号填 $Version" }
        if ($LASTEXITCODE) { Stop-Chain "推 $RelBranch 到 fork 没成（只快进，不 --force）：fork 上这条分支和本地分叉了，看一眼" }
    }
    if ($Unattended) { $ReviewedHead = $head }
    $pr = if ($DryRun) { $null } else { Find-Pr $full $RelBranch $ReleaseBranch $fork }
    if ($Unattended -and $pr.state -ceq 'MERGED') {
        # 合了的那个没算数，另开一个
        $pr = @(Get-GhJson pr list --repo $full --head $RelBranch --base $ReleaseBranch --state open --json 'number,state,headRepositoryOwner,url' |
            Where-Object { $_.headRepositoryOwner.login -eq $fork }) | Select-Object -First 1
    }
    if ($pr -and $pr.state -eq 'MERGED') {
        # 先合了发版 PR、再带 -ReviewedHead 重跑：合的就是回归过的头，只把它写进清单（正文不再改），照常做完
        $merged = "$((Get-GhJson pr view $pr.number --repo $full --json headRefOid).headRefOid)".Trim()
        if ($ReviewedHead -and $ReviewedHead -eq $merged) {
            $State.reviewed = $merged; $State.pr = @{ number = [int]$pr.number; head = $merged; merged = $true }; Save-State
            Write-Plan $sources $issues
            Ok "发版 PR $($pr.url) 已经合了，合的头就是 -ReviewedHead $($merged.Substring(0, 12))：清单写上 Reviewed-Head"
            return
        }
        Stop-Chain "发版 PR $($pr.url) 已经合了（头 $($merged.Substring(0, [Math]::Min(12, $merged.Length)))）；回归的就是这个头就加 -ReviewedHead $merged 再跑，要改就另开"
    }
    if ($ReviewedHead -and $ReviewedHead -ne $head) {
        Stop-Chain "-ReviewedHead $($ReviewedHead.Substring(0, 12)) 不是发版 PR 现在的头 $($head.Substring(0, 12))（之后重打过包或改过提交）：按现在的包回归，再用这个头标"
    }
    if ($ReviewedHead) { $State.reviewed = $head; Ok "回归标记：$($head.Substring(0, 12))" }
    elseif ($State.reviewed -and $State.reviewed -ne $head) {
        Warn "发版 PR 的头从 $($State.reviewed.Substring(0, 12)) 变成了 $($head.Substring(0, 12))：之前标的回归作废，按现在的包重新回归后用 -ReviewedHead 再标"
        $State.reviewed = ''
    }
    $State.pr = @{ number = $(if ($pr) { [int]$pr.number } else { 0 }); head = $head }; Save-State
    Write-Plan $sources $issues
    $reviewed = [bool]($State.reviewed -and $State.reviewed -eq $head)
    $body = Join-Path $WorkRoot 'pr-release.md'
    # 没人看着跑的，正文每次整份重写：里面的 Package-Run 要对得上这次的包
    if ($pr -and -not $Unattended) {
        # 正文里旧的 Reviewed-Head 先去掉：标的就是现在的头，下面 release-pr.ps1 再写回去；标的是旧头，换成一句作废说明
        $text = (Get-GhJson pr view $pr.number --repo $full --json body).body
        $text = [regex]::Replace($text, '(?m)^Reviewed-Head:[ \t]*(\S*)[ \t]*\r?$', {
                param($m)
                $old = $m.Groups[1].Value
                if ($old -and $old -ne $head) { "（$($old.Substring(0, [Math]::Min(12, $old.Length))) 之后包或提交变过：上面的回归针对旧的头，按现在的包重新回归后再标）" } else { '' }
            })
        Write-Lf $body $text
    } else {
        $snap = Get-Content -LiteralPath (Join-Path $Output 'snapshot.json') -Raw -Encoding utf8 | ConvertFrom-Json
        $own = $snap.own
        $engine = $snap.engine_next
        $community = @((Read-ReleaseComponents).components.GetEnumerator() | Where-Object Key -Like 'community_*' | Sort-Object Key |
                ForEach-Object { "$(Split-Path $_.Value.repo -Leaf) $($_.Value.tag)" })
        $sums = Parse-Sums ([IO.File]::ReadAllText((Join-Path $Output 'SHA256SUMS.txt'), $Utf8))
        $base = if (Try-Git $Repository rev-parse --verify --quiet "refs/remotes/upstream/$ReleaseBranch") { "refs/remotes/upstream/$ReleaseBranch" } else { 'refs/remotes/upstream/main' }
        $commits = @(Invoke-Git $Wt log --reverse --format='- %s' "$base..HEAD")
        $prevDirs = @((Invoke-Git $Repository show "${prevTag}:patches/series.json") -join "`n" | ConvertFrom-Json | ForEach-Object { ConvertTo-EngineDir $_.dir })
        $engineLine = if ($NextEngine) { Get-EngineSummaryLine $engine } else { @() }
        if ($own.kernelsu_next) {
            $ko = $own.kernelsu_next.files.'kernelsu.ko'
            $engineLine = @($engineLine) + "新引擎随包带 KernelSU $($own.kernelsu_next.version)，模块来自 [$($ko.repo) $($ko.tag)]($($ko.url))。"
        }
        $inputs = Join-Path $WorkRoot 'inputs.json'
        $about = if ($Unattended -and (Test-Path -LiteralPath $inputs)) { Get-Content -Raw -LiteralPath $inputs -Encoding utf8 | ConvertFrom-Json }
        $rebuilt = $about.window_before -or $about.engine_before
        $tested = if ($rebuilt) {
            $old = if ($pr) { "$((Get-GhJson pr view $pr.number --repo $full --json body).body)" } else { '' }
            Get-RegressionText $about.engine_before $about.window_before $old $head $CiPackage
        } elseif ($Unattended) { "引擎和窗口沿用 $prevTag，没有上机回归。" } else { '（回归后补；回归过了用 `-ReviewedHead <这个 PR 的头>` 再跑一次发版链，才写 Reviewed-Head）' }
        $runLine = if ($CiPackage.run) { @('', "Package-Run: $($CiPackage.run)") } else { @() }
        $text = @("ModAVD $Version（构建 $BuildFull）。由 ``tools/pubrel/release-chain.ps1`` 生成；$(if ($rebuilt) { '回归过了由 `.github/workflows/release.yml` 合，不要手动合并' } elseif ($Unattended) { '`.github/workflows/release.yml` 等 CI 全绿以后合，不要手动合并' } else { '回归过了再合' })。", '',
            '## 这个 PR 里有什么', '') + $commits + @('', '## 组件', '',
            "管理器 $($own.manager.version)，截图库 $($own.extras.version)，输入法 $($own.ime.version)$(if ($own.kernelsu_classic) { "，经典引擎 KernelSU 模块 $($own.kernelsu_classic.version)" })。只在 full 包里的社区界面：$($community -join '，')。",
            "应用列表桌面 [$($own.launcher.version)](https://github.com/ModAVD/ModAVDLauncher/tree/$($own.launcher.commit))，SHA-256 ``$($own.launcher.sha256)``。") + $engineLine + @('',
            '## 补丁目录', '') + @($sources | Where-Object { $_.Dir } | ForEach-Object { "- $($_.Name)：``$($_.Dir)``$(if ($_.Reused -or (ConvertTo-EngineDir $_.Dir) -in $prevDirs) { '（沿用）' } else { '（新）' })" }) + @('', '## 包', '') +
        @($sums.Keys | ForEach-Object { "- ``$_``：SHA-256 ``$($sums[$_])``" }) + $runLine + @('', '## 这一版关的 issue', '',
            "发布时由 ``release/$Version.issues.json`` 核对后关：") + @($issues | ForEach-Object {
                "- ModAVD/ModAVD#$($_.Issue)（$($_.Kind)）：$(if (@($_.Prs).Count) { (@($_.Prs) | ForEach-Object { "ModAVD/$_" }) -join '、' } else { $_.Note })" }) +
        @('', '## 回归', '') + $tested + @('')
        Write-Lf $body ($text -join "`n")
    }
    $rp = @('-NoProfile', '-File', (Join-Path $ToolRoot 'release-pr.ps1'), '-PlanFile', $PlanPath, '-Repository', $Wt, '-Python', $Python)
    if ($reviewed) { $rp += @('-BodyFile', $body) }
    & $PwshExe @rp
    if ($LASTEXITCODE) { Stop-Chain "release-pr.ps1 返回 $LASTEXITCODE" }
    if (Invoke-Git $Wt status --porcelain) { Stop-Chain "release-pr.ps1 改了 $Wt 里的 issues.json：先把它提交进发版分支（或还原）再重跑；不处理的话第 1 步会先停下" }
    if (-not $CiPackage) { Test-Privacy @($body) }
    # 应用的令牌只有用得到的权限：走 REST，不用会顺带查别的东西的 gh pr create、gh pr edit
    if ($pr) {
        if ($Unattended) { Invoke-GhChange api -X PATCH "repos/$full/pulls/$($pr.number)" -F "body=@$body" --jq .html_url | Out-Null }
        else { Invoke-GhChange pr edit $pr.number --repo $full --body-file $body | Out-Null }
        Ok "发版 PR $($pr.url)：$(if ($reviewed) { "Reviewed-Head $($head.Substring(0, 12))" } else { '还没标回归（没有 Reviewed-Head）' })"
    } else {
        if ($Unattended) { Invoke-GhChange api "repos/$full/pulls" -f "title=发版：ModAVD $Version" -f "head=$RelBranch" -f "base=$ReleaseBranch" -F "body=@$body" --jq .html_url | Out-Null }
        else { Invoke-GhChange pr create --repo $full --base $ReleaseBranch --head "${fork}:$RelBranch" --title "发版：ModAVD $Version" --body-file $body --label enhancement | Out-Null }
        if (-not $DryRun) {
            $pr = Find-Pr $full $RelBranch $ReleaseBranch $fork
            $State.pr = @{ number = [int]$pr.number; head = $head }; Save-State
            Write-Plan $sources $issues
            Ok "发版 PR $($pr.url)"
        } else { Note "正文 $body" }
    }
}

try {
    Step '0. 预检：构建输入、上一版记录和发版分支'
    if ($RegisteredInputs) {
        Get-RegisteredFiles @('--parts', 'engine,window,shared') $InputRoot
        Set-RegisteredPaths
        if (-not $KeepIncoming) { $KeepIncoming = @((Read-InputTable).keep_incoming | Where-Object { $_ }) }
        Ok "引擎、窗口、共享文件按 config\package-inputs.json 取自已发布的 Release$(if ($KeepIncoming) { "；incoming 里照登记的留下 $($KeepIncoming -join '、')" })"
    }
    # 新引擎的两个参数必须成对，给了的路径要存在：只给一个或路径不在时，不能当成「不带新引擎」继续，
    # 否则指纹和沿用旧包的判断都会把它当成没给
    if ([bool]$NextEngine -ne [bool]$NextEngineManifest) {
        Stop-Chain '-NextEngine 和 -NextEngineManifest 要一起给：成品 ZIP 和它的 build-next-manifest.json'
    }
    foreach ($pair in @(@('NextEngine', $NextEngine), @('NextEngineManifest', $NextEngineManifest))) {
        if ($pair[1] -and -not (Test-Path -LiteralPath $pair[1] -PathType Leaf)) { Stop-Chain "$($pair[0]) 指的文件不存在：$($pair[1])" }
    }
    if ([bool]$WindowArchive -ne [bool]$WindowManifest) { Stop-Chain '-WindowArchive and -WindowManifest go together' }
    if ($WindowReusePackage -and -not $WindowArchive) { Stop-Chain '-WindowReusePackage only goes with -WindowArchive and -WindowManifest' }
    if ($WindowArchive) {
        if (-not $NextEngine) { Stop-Chain '-WindowArchive requires -NextEngine and -NextEngineManifest' }
        try { Assert-WindowOutputInputs $Output $WindowArchive $WindowManifest $WindowSource $WindowReusePackage }
        catch { Stop-Chain $_.Exception.Message }
        foreach ($path in @($WindowArchive, $WindowManifest)) {
            if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { Stop-Chain "Window input does not exist: $path" }
        }
    }
    if ($KernelsuNextDir) {
        if (-not $NextEngine) { Stop-Chain '-KernelsuNextDir 只和 -NextEngine 一起用' }
        # 这里还没有选定管理器 ZIP，只检查两种清单都要的三件；打包前按选定清单核齐。
        foreach ($name in 'ksuinit', 'ksud', 'kernelsu.ko') {
            if (-not (Test-Path -LiteralPath (Join-Path $KernelsuNextDir $name) -PathType Leaf)) { Stop-Chain "-KernelsuNextDir 缺少 $name" }
        }
    }
    if ($NextEngine -and -not $Unattended) {
        # 引擎可以是在别的电脑上编的，那时本机没有它的源码树；配了就要在
        if (-not $NextSrc) { $NextSrc = Use-Local NextSrc $null '-NextSrc' -Optional }
        if ($NextSrc -and -not (Test-Path -LiteralPath $NextSrc -PathType Container)) { Stop-Chain "NextSrc 指的目录不存在：$NextSrc" }
    }
    if (-not $NoFetch) { Fetch-Upstream $Repository -WithReleaseBranch }
    Assert-ReleaseTools
    if ($NextOnly -and -not $RegisteredInputs -and -not $DryRun) { Assert-RegisteredInputs }
    if (-not $PreviousDir) { Initialize-History }
    $guardArgs = @(if ($NextEngineManifest) { '--next-engine-manifest', $NextEngineManifest })
    $checkedTag = Invoke-Tool release-version-check --repository $Repository --build $Build --version $Version --changelog (Join-Path $PreviousDir 'changelog.json') "--minor-reason=$MinorReason" "--major-reason=$MajorReason" @guardArgs
    if ($checkedTag -cne $prevTag) { Stop-Chain '上一版 tag 已变，重新核对版本后再跑' }
    $PrevBranch = "release/$(Get-ReleaseVersionLine ($prevTag.Substring(1)))"
    Note "上一版 $prevTag（源码仓库的上一版分支 $PrevBranch）"
    $Route = Get-ReleaseRoute
    if ($Route.Attachments) {
        $RelBranch = ''
        Note "进包内容未变：记录随 Release 上传，不建分支、不提交、不开 PR、不并回；v$Version -> $ReleaseBranch $($Route.Head)"
    } else {
        Note "发版 PR 路线：$RelBranch -> $ReleaseBranch $($Route.Head)，提交记录、开发版 PR、发布后并回"
    }
    if ($Unattended) { Initialize-Unattended }
    $platformPlan = @(Get-PlatformPlan)
    Note "平台：win-x64：$(if ($WithoutWindows) { '不带' } else { '带（标准包、full 包）' })；$(if ($platformPlan) { @($platformPlan | ForEach-Object { "$($_.Platform)：$($_.Text)" }) -join '；' } else { '登记表里没有别的平台' })"
    if ($WithoutWindows) {
        if (-not @($platformPlan | Where-Object Included).Count) { Stop-Chain "一个平台都不带，没有可发的。$(@($platformPlan | ForEach-Object { "$($_.Platform)：$($_.Text)" }) -join '；')" }
        Assert-WithoutWindows
    }
    if ($Until -eq 'plan') { return }
    $PlatformAssets = Get-PlatformAssets $platformPlan
    $CiPackage = $null
    if ($PackageRun) {
        $CiPackage = Get-CiPackage
        if ($State.packageRun -cne $PackageRun) {
            Assert-CiTools $CiPackage
            $State.packageRun = $PackageRun; Save-State
        }
        Note "整包取自 GitHub：运行 $PackageRun，拼的是提交 $($CiPackage.content.Substring(0, 12))，artifact $($CiPackage.digest)"
    }
    $verifiedWindowHead = ''
    if ($WindowArchive) {
        $verifiedWindowHead = Confirm-WindowReleaseWorktree
        Ok "独立窗口锁已用实际发版 worktree 核验（$($verifiedWindowHead.Substring(0,12))）"
        if ($WindowReusePackage) {
            $windowBuilt = (Get-Content -Raw -LiteralPath $WindowManifest -Encoding utf8 | ConvertFrom-Json).version
            Ok "独立窗口沿用已发布的 v$windowBuilt 成品（和 $(Split-Path $WindowReusePackage -Leaf) 里的逐文件一致），不建窗口源码分支、标签 / the window is reused unchanged from v$windowBuilt"
        }
    }
    # 上一版有没有带过新引擎：决定 QEMU 11 的清单是第一次发还是接着上一版的分支（只在带新引擎时才看）
    $FirstNext = $true
    if ($NextEngine) {
        $FirstNext = -not (Test-NextEngineShipped)
        Note $(if ($FirstNext) { '这一版第一次带新引擎' } else { "上一版 $prevTag 已经带过新引擎" })
    }

    # ================= 1. changelog
    $script:CurrentStage = 'changelog'
    Step "1. ModAVD 发版 worktree $Wt、汇总更新内容"
    if ($WindowArchive) {
        Confirm-WindowReleaseWorktree $verifiedWindowHead | Out-Null
        $up = Try-Git $Repository rev-parse --verify --quiet "refs/remotes/upstream/$ReleaseBranch^{commit}"
        if ($up -and -not $ModavdBase) { Sync-PackageAfterMerge -upstream $up -Manual }
    } else { Open-ReleaseWorktree }
    $pk = $State.stages.package
    $beforeNotes = Invoke-Git $Wt rev-parse HEAD
    # 旧版本（或主线）留下的状态没有工作树摘要：不要求它，组包前的还原和拦截在 Invoke-Package 里做。
    if ($pk -and $pk.data -and $pk.data.worktree -and -not (Test-PackageWorktree $pk)) {
        Restore-PackageDirs $pk | Out-Null
        if (-not (Test-PackageWorktree $pk)) {
            if (-not (Invoke-Git $Wt status --porcelain --untracked-files=all)) { Stop-PackageHeadMismatch }
            Stop-Chain "$Wt 在汇总前有未核对的改动，核对后再跑；如果只是 release.ps1 留下的 manifests/、incoming/ 中途产物，确认后 git checkout HEAD -- manifests incoming 加 git clean -fd -- manifests incoming 还原"
        }
    }
    $config = if ($Route.Attachments) { Join-Path $WorkRoot 'config' } else { Join-Path $Wt 'tools/pubrel/config' }
    $Changelog = Join-Path $config 'changelog.json'
    if ($PreviousDir -and $State.historyTag -cne $prevTag) {
        Copy-PreviousRecords $config
        $State.historyTag = $prevTag
    }
    if ($WithoutWindows) { $ResolvedComponents = Save-PreviousComponents }
    Initialize-ReleaseComponents
    $ComponentSelectionSha = Sha $ComponentSelection
    if ($Unattended) { Assert-UnattendedInputs }
    $script:EngineReusePlan = $null
    if ($NextEngine) {
        $reuseArgs = @('next-reuse-plan', '--history', $History, '--repository', $Wt, '--version', $Version,
            '--next-engine', $NextEngine, '--next-engine-manifest', $NextEngineManifest)
        if ($RequireRebuiltEngine) { $reuseArgs += '--require-rebuilt-engine' }
        $reuseArgs += @($Hold | ForEach-Object { "--hold=$_" })
        $reuseJson = (& $Python -B -I -X utf8 $Tool @reuseArgs) -join "`n"
        if ($LASTEXITCODE) { Stop-Chain '新引擎成品或沿用计划未通过核对（详见上面的错误输出）。' }
        $script:EngineReusePlan = $reuseJson | ConvertFrom-Json
        if ($script:EngineReusePlan.version) {
            Ok "新引擎沿用 $($script:EngineReusePlan.version) 成品；补丁来自 $($script:EngineReusePlan.tag)"
        }
        foreach ($omission in @($script:EngineReusePlan.omitted | Where-Object { $_ })) {
            Note "这一版没带（沿用成品）：$($omission.path)"
        }
    }
    if ($NextOnly) { $KeepIncoming = @(Resolve-NextOnlyIncomingHolds $KeepIncoming) }
    $ccl = @('-NoProfile', '-File', (Join-Path $ToolRoot 'collect-changelog.ps1'), '-Build', $Build, '-Version', $Version, '-Repository', $Wt,
        '-Python', $Python, '-Changelog', $Changelog, '-History', $History) + $componentOptions
    foreach ($n in $Note) { $ccl += @('-Note', $n) }
    foreach ($n in $NoteEn) { $ccl += @('-NoteEn', $n) }
    if ($MinAutoMas) { $ccl += @('-MinAutoMas', $MinAutoMas) }
    if ($MinUpdater) { $ccl += @('-MinUpdater', $MinUpdater) }
    if ($NextOnly) { $ccl += '-NextOnly' }
    if ($KeepIncoming) {
        $ccl += @('-KeepIncoming', ($KeepIncoming -join ','))
    }
    if ($NoNextBridge) { $ccl += '-NoNextBridge' }
    $ccl += @('-Platforms', (@(if (-not $WithoutWindows) { 'win-x64' }; $PlatformAssets.Keys) -join ','))
    $engineHolds = @($script:EngineReusePlan.omitted | ForEach-Object { $_.fragments } | Sort-Object -Unique)
    if ($WithoutWindows) {
        # 上一版自动扣下的说明（补丁还没进引擎之类）接着扣，下一个 Windows 版本再重新算
        $held = Get-Content -LiteralPath (Join-Path $PreviousDir 'changelog-held.json') -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
        $engineHolds = @($held[$prevTag]._auto_modavd | Where-Object { $_ })
    }
    if ($engineHolds.Count) { $ccl += @('-EngineHold', ($engineHolds -join ',')) }
    # 逗号连成一个实参：pwsh -File 把分开的几个当成位置参数，-Hold 只收到第一个（0.54.0）
    if ($Hold.Count) { $ccl += @('-Hold', ($Hold -join ',')) }
    if ($Unhold.Count) { $ccl += @('-Unhold', ($Unhold -join ',')) }
    & $PwshExe @ccl 2>&1 | Tee-Object -FilePath (Join-Path $WorkRoot 'logs\collect-changelog.log')
    if ($LASTEXITCODE) { Stop-Chain "collect-changelog.ps1 返回 $LASTEXITCODE（说明文件不合格就改那个文件再跑）" }
    if (-not $Route.Attachments) {
        # 选定的组件表和更新内容一起提交：在 GitHub 上拼包时照它取组件，不会取到之后发的
        $table = "release/$Version.components.json"
        New-Item -ItemType Directory -Force (Join-Path $Wt 'release') | Out-Null
        Copy-Item -LiteralPath $ComponentSelection -Destination (Join-Path $Wt $table) -Force
        # 这个提交可能先于整包推出去，提交之前就扫：提交过的，改掉以后还留在历史里。
        # 在 GitHub 上拼包的只扫手写的说明，其余的合 PR 时扫过
        if (-not $OnGitHub) {
            Test-Privacy @($Changelog, (Join-Path $config 'changelog-held.json'), (Join-Path $Wt $table) | Where-Object { Test-Path -LiteralPath $_ })
        } elseif (Get-ByHand) {
            $written = Join-Path $WorkRoot 'notes-by-hand.txt'
            Write-Lf $written (@(Get-ByHand) -join "`n")
            Test-Privacy @($written)
        }
        $notePaths = 'tools/pubrel/config', $table
        Invoke-Git $Wt add -A '--' @notePaths | Out-Null
        # 比较文件名、模式和完整对象号。暂存的 incoming/ 删除不能混进这次提交。
        $diffArgs = @('--raw', '--no-abbrev', '--no-renames')
        $expected = @(Invoke-Git $Wt diff --cached @diffArgs $beforeNotes '--' @notePaths)
        if ($expected) {
            if ($expected -cnotmatch "\t(tools/pubrel/config/changelog(-held)?\.json|$([regex]::Escape($table)))`$") {
                Stop-Chain "$Wt 汇总时有预期以外的配置改动，核对后再跑"
            }
            Invoke-Git $Wt commit -q -m "发版准备：$Version 更新内容汇总" '--' @notePaths | Out-Null
            $afterNotes = Invoke-Git $Wt rev-parse HEAD
            $actual = @(Invoke-Git $Wt diff @diffArgs $beforeNotes $afterNotes)
            if ((Invoke-Git $Wt rev-list --parents -n 1 $afterNotes) -cne "$afterNotes $beforeNotes" -or
                    ($actual -join "`n") -cne ($expected -join "`n")) {
                Stop-Chain "$Wt 的汇总提交和预期不符，核对后再跑"
            }
            # 只续接本轮工作树摘要，随 Done 一起写盘；保留旧输入指纹，让下一步按新说明重打。
            if ($pk.data.worktree) {
                $key = Get-PackageWorktreeKey ([bool]$pk.data.filling) $afterNotes $beforeNotes $pk.data.worktree
                if (-not $key) { Stop-Chain "$Wt 的打包产物在汇总时改过，核对后再跑" }
                $pk.data.worktree = $key
            }
            Ok "提交 $(Invoke-Git $Wt rev-parse --short=12 HEAD)：发版准备：$Version 更新内容汇总"
        } else { Ok '更新内容没变' }
    }
    Done 'changelog'
    if ($Until -eq 'changelog' -and $Unattended) {
        if (Compare-Object @((Read-InputTable).keep_incoming | Where-Object { $_ }) @($KeepIncoming | Where-Object { $_ })) {
            Stop-Chain "这一版要留在 incoming/ 的是 $($KeepIncoming -join '、')，和 config\package-inputs.json 的 keep_incoming 不同：先开 PR 改登记表"
        }
        if ($DryRun) {
            # 批准之前给人看的。引擎是沿用的，关哪些 issue 不用等拼好包就算得出来
            $planned = Find-Issues @()
            Write-Lf (Join-Path $WorkRoot 'issues.planned.json') (ConvertTo-Json -InputObject @($planned) -Depth 4)
        }
        return
    }
    if ($Until -eq 'changelog') {
        if ($RegisteredInputs -and -not $Route.Attachments) {
            $extra = @(Compare-Object @((Read-InputTable).keep_incoming | Where-Object { $_ }) @($KeepIncoming | Where-Object { $_ }))
            if ($extra) { Warn "这一版留在 incoming/ 的是 $($KeepIncoming -join '、')，和 config\package-inputs.json 的 keep_incoming 不同：要在 GitHub 上拼包，先开 PR 改登记表，再从新的 main 重跑" }
            $content = "$(Invoke-Git $Wt rev-parse HEAD)".Trim()
            Write-Host "在 GitHub 上拼包：推这个提交（fork 就行），触发工作流，跑完用同一条命令加 -PackageRun <运行号>、去掉 -Until 接着往下"
            Write-Host "  git -C `"$Wt`" push origin HEAD:refs/heads/$RelBranch"
            $reasons = "$(if ($MinorReason) { " -f $(Q "minor_reason=$MinorReason")" })$(if ($MajorReason) { " -f $(Q "major_reason=$MajorReason")" })"
            Write-Host "  gh workflow run package-windows.yml --repo $Org/ModAVD --ref main -f version=$Version -f content=$content$reasons"
        }
        return
    }

    # ================= 2. package
    $script:CurrentStage = 'package'
    if ($WithoutWindows) {
        Step '2. 不带 Windows 的版本：别的平台的记录和发布清单'
        Invoke-PlatformsOnly
        if ($Until -eq 'package') { return }
        $issues = Get-PlatformIssues
        Write-Plan @() $issues
        if ($Until -in 'replay', 'issues') { return }
        Complete-AttachmentRelease @() $issues
        return
    }
    Step "2. 打包（$(if ($CiPackage) { "GitHub 上的运行 $PackageRun" } else { 'release.ps1' })）"
    Read-ReleaseComponents | Out-Null
    if ($CiPackage) { Assert-CiContent $CiPackage }
    $fp = Get-PackageFingerprint
    $pk = $State.stages['package']
    $have = Test-PackageReuse $pk $fp
    if ($have) { Ok "输入没变（指纹 $($fp.hash.Substring(0, 12))），沿用 $Output" }
    else {
        if ($pk -and $pk.data -and $pk.data.inputs -and $pk.data.fingerprint -ne $fp.hash) {
            $old = $pk.data.inputs
            $diff = @($fp.inputs.Keys | Where-Object { "$($old[$_])" -cne "$($fp.inputs[$_])" })
            Note "输入变了，重打：$($diff -join '、')"
        }
        Invoke-Package
        $filling = [bool]$pk.data.filling
        $key = Get-PackageWorktreeKey $filling
        if ($null -eq $key) { Stop-Chain "$Wt 有打包产物以外的改动，核对后再跑" }
        Done 'package' @{ fingerprint = $fp.hash; inputs = $fp.inputs; output = $Output; worktree = $key; filling = $filling }
    }
    if ($CiPackage) { Assert-CiPatchRecords $CiPackage }
    Sync-PlatformPackages
    Check-PackageOwn
    if ($CiPackage.run) {
        Note '整包留在 GitHub 上。回归用的标准包单独下，下完会对记录核哈希（full 包加 --which full）：'
        Note "  & `"$Python`" -B -I -X utf8 `"$(Join-Path $ToolRoot 'ci_package.py')`" package --version $Version --run $($CiPackage.run) --output `"$Output`" --folder `"$(Join-Path $WorkRoot 'ci')`""
    }
    if ($have -and $CiPackage) {
        & $Python -B -I -X utf8 (Join-Path $ToolRoot 'ci_package.py') check --version $Version --output $Output
        if ($LASTEXITCODE) { Stop-Chain '沿用的记录互相对不上' }
    } elseif ($have) {
        # 沿用时没有跑 release.ps1 的第 3 步，仍须复核标准包和 full 包的内容、KernelSU 和许可证。
        & $Python -I -X utf8 $Tool verify-zip --output $Output --repository $Wt
        if ($LASTEXITCODE) { Stop-Chain '沿用的整包未通过 verify-zip' }
    }
    if ($Route.Attachments) { Assert-AttachmentPackage }
    if ($Until -eq 'package') { return }

    # ================= 3. replay
    $script:CurrentStage = 'replay'
    Step "3. 源码仓库本地回放（$SrcRoot，不推）"
    $sources = @(if (-not $NextOnly) { @(Invoke-Replay) + @(Invoke-ReplayWindow) })
    if ($NextEngine) {
        $packedEngine = (Get-Content -LiteralPath (Join-Path $Output 'snapshot.json') -Raw -Encoding utf8 | ConvertFrom-Json).engine_next
        if ($packedEngine.reuse) {
            $tag = $packedEngine.reuse.tag
            $sources = @($sources) + @(Get-ReusedEngineSource $packedEngine 'goldfish' 'ModAVD/ModAVDGoldfish' 'hardware/generic/goldfish' $tag) +
                @(Get-ReusedEngineSource $packedEngine 'qemu11' 'ModAVD/ModAVDQemu' 'third_party/qemu' "next-$tag")
            # 沿用的成品带 gfxstream 组时，同样只读核对 ModAVDGfxstream 的旧标签
            if (@($packedEngine.series | Where-Object repo -ceq 'hardware/google/gfxstream').Count) {
                $sources = @($sources) + @(Get-ReusedEngineSource $packedEngine 'gfxstream-next' 'ModAVD/ModAVDGfxstream' 'hardware/google/gfxstream' "next-$tag")
            }
            if (@($packedEngine.series | Where-Object repo -ceq 'third_party/libslirp').Count) {
                $sources = @($sources) + @(Get-ReusedEngineSource $packedEngine 'libslirp' 'ModAVD/ModAVDLibslirp' 'third_party/libslirp' "next-$tag")
            }
        } elseif ($Unattended) { $sources = @($sources) + @(Get-EngineSourcesOnGitHub) }
        else {
            $sources = @($sources) + @(Invoke-ReplayNextSources $FirstNext)
        }
    }
    Done 'replay' @{ sources = $sources }
    if ($Until -eq 'replay') { return }

    # ================= 4. issues
    $script:CurrentStage = 'issues'
    Step '4. 这一版关的 issue、发布清单'
    $issues = Find-Issues $sources
    Write-Plan $sources $issues
    Ok "发布清单 $PlanPath（$(@($issues).Count) 个 issue）"
    Done 'issues'
    if ($Until -eq 'issues') { return }

    if ($Route.Attachments) {
        $script:CurrentStage = 'attachments'
        Complete-AttachmentRelease $sources $issues
        return
    }

    # ================= 5. release-commit
    $script:CurrentStage = 'release-commit'
    Step '5. 发版提交'
    Write-ReleaseCommits
    Done 'release-commit'
    if ($Until -eq 'release-commit') { return }

    # ================= 6. pr
    $script:CurrentStage = 'pr'
    Step '6. 发版 PR'
    Open-ReleasePr $sources $issues
    Done 'pr'
    Write-Host ''
    if ($Unattended) { Write-Host '做完了，后面由 release.yml 接着做' -ForegroundColor Green }
    elseif ($State.reviewed -and $State.reviewed -eq $State.pr.head -and $State.pr.merged) {
        Write-Host "做完了，回归已标在 $($State.reviewed.Substring(0, 12))，发版 PR 已经合了。接下来：publish-release.ps1 -PlanFile $PlanPath" -ForegroundColor Green
    } elseif ($State.reviewed -and $State.reviewed -eq $State.pr.head) {
        Write-Host "做完了，回归已标在 $($State.reviewed.Substring(0, 12))。接下来：合发版 PR → publish-release.ps1 -PlanFile $PlanPath" -ForegroundColor Green
    } else {
        Write-Host "做完了。接下来：发版回归（测$(if ($CiPackage) { '第 2 步那条命令下载的包' } else { " $Output 里的包" })，PR 头 $($State.pr.head)）→ 回归过了加 -ReviewedHead $($State.pr.head) 再跑一次 → 合发版 PR → publish-release.ps1 -PlanFile $PlanPath" -ForegroundColor Green
    }
} finally {
    Stop-Transcript | Out-Null
}
