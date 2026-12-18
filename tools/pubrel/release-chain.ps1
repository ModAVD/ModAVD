#requires -Version 7.3
<#
release-chain.ps1：发版链从「改组件版本号」到「开好 ModAVD 发版 PR」的一条命令（ModAVD#354；维护者 11-30：「这些要进发版链我说了八百遍了」）。
头接 chain-components.ps1（改版本号、开组件 PR），尾接维护者本机的发布脚本（publish-release.ps1 -PlanFile <这里写的清单>）。

  pwsh -NoProfile -File tools\pubrel\release-chain.ps1 -Build 0.47 [-Version 0.47.0] [-MinorReason <理由>] [-KeepIncoming <主题,…>] [-Sdk <SDK 根>] [-Note … -NoteEn …]
       [-Hold <仓库>:<changelog.d 文件名>,…] [-Unhold <仓库>:<changelog.d 文件名>,…] [-IssuesFile <清单片段.psd1>] [-Until <阶段>] [-WaitCi] [-DryRun]

一路做下去，前一步没过就停；停下以后照提示处理再跑同一条命令，做过的认出来跳过，从断点接着做（状态在 <WorkRoot>\chain-state.json，
但每一步都按 GitHub 和磁盘上的实际情况再核一遍，不只信状态文件）。阶段（-Until 停在它做完以后）：
  1. components：chain-components.ps1 -Apply（组件改版本号、共享脚本照 ModAVD main 同步、开 PR 进各自的 release/<X>.<Y>）。
  2. merge-prep：用合并提交合这些 PR（发版准备 PR 由维护者自己的工具开、自己合，12-04 定）。发版链自己开的 PR 默认不等检查，
     开了就合（0.54.1：每个 PR 白等 Windows CI 10–15 分钟）；加 -WaitCi 才等检查跑完、全过再合。等的时候有人已经手动合了就不再等。
  3. artifacts：每个这一版重发的组件在发版分支头上出产物、写校验表：管理器本机 build.ps1 + mkzip；截图库取那个提交的 CI
     （windows-libs 产物、Linux / macOS 两个库的哈希从任务日志取；缺项或没过就自动重跑一次失败的任务，没有 CI 就手动触发，
     还不行明确报错停下）；输入法本机正式签名（release-local.ps1 -SignOnly，密钥取本机配置 ImeKey*，没配就停在这里要人签）。
     发版分支上还没有、或者和这次的不一样的，开 PR 写 release/<版本>.SHA256SUMS.txt 和 component-notes 生成的 release/<版本>.md，
     合并（同第 2 步，-WaitCi 才等检查）。之后只改了 release/ 下文件的提交，产物沿用，不重编。
  4. changelog：ModAVD 的发版 worktree（<WorkRoot>\ModAVD，分支 release-prep/<版本>，从 upstream 的 release/<X>.<Y>；没有这条分支就从
     main 头建）里跑 collect-changelog.ps1（-Note、-NoteEn、-MinAutoMas、-MinUpdater、-NextOnly、-Hold、-Unhold、-KeepIncoming 照传；
     上一版扣下、还没发的说明文件这一版默认接着扣，见 collect-changelog.ps1 的 -Unhold），输入法重签了就把它的哈希钉进
     tools/pubrel/config/components.SHA256SUMS.txt，提交。
  5. package：用这个 worktree 的 release.ps1 打包。输入（worktree 里 package/、bridge/、prefetch/、scripts/、tools/pubrel/ 的树，组件发版
     分支头，组件产物、SDK、私有隐私规则、社区版管理器参数）记成指纹：指纹没变、输出还在且没有本轮产物以外的改动就不重打；任何一项变了（比如组件发版分支上改了
     更新说明）自动重打，后面的发版文件跟着重拼。
  6. replay：按这一版的补丁在本机配置 SrcRoot 的三个源码仓库里回放 release/<X>.<Y> 和 tag v<版本>（不推），逐提交核树、作者。
  7. issues：带 0-pending-release 的 issue 逐个找修它的 PR（issue 时间线里引用它、已合的组件和 ModAVD PR，去掉发版 PR），
     找不到 PR 的在这一版新补丁的提交说明里找；都找不到就停，写进 -IssuesFile 再跑。写发布清单 <WorkRoot>\publish-<版本>.psd1。
  8. release-commit：打包带出的改动（manifests、收录的 incoming）一个提交；补丁系列、BASE.md、release/<版本>.*（说明、两份
     校验表、assets、release-pr.ps1 生成的 issues.json）一个提交。BASE.md 里新补丁的「发布前填写」（许可证、做了什么）要读补丁来写：有就停在这里，
     在 worktree 里写好再跑（写过的不会被盖掉）。
  9. pr：推 release-prep/<版本> 到 fork（只快进），开 ModAVD 的发版 PR（进 release/<X>.<Y>，标签 enhancement），正文用私有规则扫过 0 失败
     才发；把 PR 号写进清单。开 PR 时不写 Reviewed-Head：回归过了，用 -ReviewedHead <回归测的那个头> 再跑一次，它等于现在的头
     才写进清单和正文。之后头变了（重打包、改了提交），再跑时旧标记作废、从正文里去掉，要按新包重新回归再标。
     发版 PR 已经合了、合的头就是 -ReviewedHead：只把 Reviewed-Head 写进清单（正文不再改），照常做完。
     upstream 的 release/<X>.<Y> 按全名单独 fetch（临时检出的 fetch 规则可能只取 main），没有才在 main 头上建。

阶段之前每次都先预检应用列表桌面（-DryRun 也跑，纯本机）：LauncherApk、LauncherRepo 缺了、或和固定的提交、校验和不符（launcher-check，package 阶段用同一个函数再核一遍），
在改组件版本号之前就停；打包指纹还含许可证包 LICENSES\ 的内容和源码基准的 SHA256SUMS-sources.txt。

只在这几处停下：应用列表桌面的输入缺了或不符、输入法签名密钥没配、检查没过或合并被拦；BASE.md 的「发布前填写」、找不到修它的 PR 的 issue（这两种由跑这条链的人或代理补上再跑）。
不发 Release、不打 tag、不推 upstream（发布照旧是 publish-release.ps1，由维护者跑）。
-DryRun：什么都不离开本机，不推、不开 PR、不合、不改 GitHub（要做的打出来）；组件只看发版分支上已有的东西，产物照样本机编、
  签名、下载 CI 产物来核对；本机的 worktree、打包输出、源码仓库回放照做（源码仓库给 -SrcRoot 指到试跑用的副本）。
-NoFetch：不 fetch upstream（试跑用本机副本时）。
-ModavdBase：只给试跑用，release-prep/<版本> 从这个提交开，不从 upstream 的发版分支。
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
    [string]$ManagerRepo, [string]$ExtrasRepo, [string]$ImeRepo, [string]$KernelsuRepo,
    # local replay of the three source repositories (local config SrcRoot)
    [string]$SrcRoot,
    # the new engine's build source tree (local config NextSrc): goldfish under hardware\generic\goldfish, QEMU 11 under third_party\qemu;
    # with -NextEngine the goldfish\ and qemu11\ replay repositories are under SrcRoot (gfxstream-next\ only for a declared Next gfxstream series)
    [string]$NextSrc,
    # collect-changelog.ps1; -Hold and -Unhold take several <repository>:<file name> (an array or comma-separated) and are
    # handed over as one comma-joined argument (pwsh -File binds only the first of separate ones)
    [string[]]$Note = @(), [string[]]$NoteEn = @(), [string]$MinAutoMas,
    [ValidateNotNullOrEmpty()][string]$MinUpdater, [switch]$NextOnly, [string[]]$Hold = @(), [string[]]$Unhold = @(),
    # release.ps1 -CommunityManager: latest, or a ZIP
    [string]$CommunityManager = 'latest',
    # From 0.53.0: independent community Flutter UI; '' disables it.
    [string]$CommunityFlutter = 'latest',
    [string]$LauncherApk, [string]$LauncherRepo,
    [string]$InstallerApk, [string]$InstallerRepo,
    # release.ps1 -NextEngine/-NextEngineManifest: the optional new engine's built ZIP and its build manifest
    [string]$NextEngine, [string]$NextEngineManifest, [string]$KernelsuNextDir,
    [string]$NextBridgeSo, [string]$NextGateSo, [switch]$NoNextBridge,
    # .psd1 with Issues = @( @{ Issue = 1; Prs = @(); Kind = 'keep'; Note = '…' } ): replaces the found entries of those issues
    [string]$IssuesFile,
    # the issues to look at instead of the open ones labelled 0-pending-release (a dry run of a published release)
    [string[]]$IssueNumbers = @(),
    # capture library files this release ships without (their CI job got no runner): left out of its checksums and
    # written to the plan's SkipAssets, e.g. libmodavd_extras.dylib
    [string[]]$SkipExtrasAsset = @(),
    [ValidateSet('components', 'merge-prep', 'artifacts', 'changelog', 'package', 'replay', 'issues', 'release-commit', 'pr')][string]$Until,
    # after the regression passed: the release PR head the regressed package was made from (40 hex); written to the plan
    # and the PR body only when it is the current head
    [ValidatePattern('^([0-9a-f]{40})?$')][string]$ReviewedHead,
    [switch]$DryRun,
    # don't fetch upstream (a dry run against local copies whose upstream must not come back)
    [switch]$NoFetch,
    [string]$ModavdBase,
    [string]$Python,
    # waiting for checks and CI runs
    [double]$TimeoutMinutes = 90, [int]$PollSeconds = 30,
    # wait for the checks of the PRs this chain opens itself (component version bump, component checksums) and stop on a
    # failed one before merging; by default they are merged as soon as they are open
    [switch]$WaitCi,
    [string]$MinorReason = '',
    [string]$MajorReason = '',
    # release.ps1 -KeepIncoming: incoming/ topics already merged but not in this release's patch series (the engine they
    # patch is not rebuilt this time); they stay in incoming/ for the next rebuild
    [string[]]$KeepIncoming = @(),
    [string]$WindowArchive, [string]$WindowManifest, [string]$WindowSource,
    [string]$NextSharedRuntime, [string]$NextSharedSources, [string]$Prefetch
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Text.UTF8Encoding]::new($false)
. (Join-Path $PSScriptRoot '..\local.ps1')
$Utf8 = [Text.UTF8Encoding]::new($false)
# pwsh -File 把 `-IssueNumbers 1,2` 当成一个字符串
$IssueNumbers = @($IssueNumbers | ForEach-Object { $_ -split ',' } | Where-Object { $_.Trim() } | ForEach-Object { [int]$_ })
$SkipExtrasAsset = @($SkipExtrasAsset | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$Hold = @($Hold | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$Unhold = @($Unhold | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })

function Stop-Chain([string]$m) { throw "停在「$script:CurrentStage」：$m`n处理完再跑同一条命令，做过的会跳过。" }
# 第 0 步只读校验独立窗口归档、已检出的 Git 对象和源码基准。不推算版本、不创建工作目录、不修改远端；Next-only 会查询官方过渡版。
$script:CurrentStage = 'preflight'
function Resolve-ReleasePython([string]$configured) {
    if (-not $configured) { $configured = $env:MODAVD_PYTHON }
    if (-not $configured) { $configured = Use-Local Python $null '-Python' -Optional }
    if (-not $configured) { $configured = (Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source }
    if (-not $configured) { throw '找不到 Python 3.12：给 -Python，或者设 MODAVD_PYTHON、本机配置 Python' }
    $configured
}
function Confirm-WindowRegistration([string]$ToolPath, [string]$OutputPath) {
    if (-not (Test-Path -LiteralPath $ToolPath -PathType Leaf)) {
        Stop-Chain "发版工具缺少 $ToolPath，不能核独立窗口源码锁"
    }
    $command = if ($NextOnly) { 'next-only-input-check' } else { 'window-source-check' }
    $expected = if ($NextOnly) { 'verified' } else { 'registered' }
    $sourceArgs = @($command, '--window-archive', $WindowArchive, '--window-manifest', $WindowManifest,
        '--window-source', $WindowSource, '--version', $Version)
    if ($NextOnly) {
        $sourceArgs += @('--next-engine', $NextEngine, '--next-engine-manifest', $NextEngineManifest,
            '--next-shared-runtime', $NextSharedRuntime, '--next-shared-sources', $NextSharedSources, '--prefetch', $Prefetch)
    }
    if ($WindowBaseline) { $sourceArgs += @('--baseline', $WindowBaseline) }
    if ($OutputPath) { $sourceArgs += @('--output', $OutputPath) }
    $registration = (& $Python -B -I -X utf8 $ToolPath @sourceArgs 2>&1) -join [Environment]::NewLine
    if ($LASTEXITCODE -or $registration.Trim() -cne $expected) {
        Stop-Chain "独立窗口源码未在 $ToolPath 核验：$registration"
    }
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
    foreach ($value in @($WindowArchive, $WindowManifest, $NextEngine, $NextEngineManifest, $NextSharedRuntime, $NextSharedSources, $Prefetch)) {
        if (-not $value -or -not (Test-Path -LiteralPath $value -PathType Leaf)) {
            Stop-Chain '-NextOnly requires Next engine and window archive pairs, -NextSharedRuntime, -NextSharedSources and -Prefetch'
        }
    }
    if (-not $Version -or -not $WindowSource) {
        Stop-Chain 'Independent window requires explicit -Version and -WindowSource; see tools/build/README.en.md#rotating-the-lock-for-a-new-release'
    }
    try { $Python = Resolve-ReleasePython $Python; $WindowBaseline = Use-Local Baseline $null '-Baseline' }
    catch { Stop-Chain $_.Exception.Message }
    $startupTool = Join-Path $PSScriptRoot 'release_tools.py'
    Confirm-WindowRegistration $startupTool
    # This gate runs once at startup, before any git/release stages; assembly rechecks it.
    $minimumArgs = @('next-only-min-updater-check', '--version', $Version, '--min-updater', $MinUpdater)
    # Only stdout carries the policy result; leave Python diagnostics on stderr.
    $minimumPolicy = (& $Python -B -I -X utf8 $startupTool @minimumArgs) -join [Environment]::NewLine
    if ($LASTEXITCODE) {
        Stop-Chain "最低更新器预检失败 / minimum updater preflight failed (exit $LASTEXITCODE; see stderr above)"
    }
    if ($minimumPolicy.Trim() -cne 'verified') {
        Stop-Chain "最低更新器预检失败 / minimum updater preflight failed: unexpected stdout: $minimumPolicy"
    }
} elseif ($NextSharedRuntime -or $NextSharedSources -or $Prefetch) {
    Stop-Chain '-NextSharedRuntime, -NextSharedSources and -Prefetch require -NextOnly'
} elseif ($PSBoundParameters.ContainsKey('WindowArchive') -or $PSBoundParameters.ContainsKey('WindowManifest') -or
    $PSBoundParameters.ContainsKey('WindowSource')) {
    try { $Python = Resolve-ReleasePython $Python }
    catch { Stop-Chain $_.Exception.Message }
    if (-not $WindowArchive -or -not $WindowManifest) { Stop-Chain '-WindowArchive and -WindowManifest go together' }
    if (-not $Version -or -not $WindowSource) { Stop-Chain 'Independent window requires explicit -Version and -WindowSource; see tools/build/README.en.md#rotating-the-lock-for-a-new-release' }
    try { $WindowBaseline = Use-Local Baseline $null '-Baseline' -Optional }
    catch { Stop-Chain $_.Exception.Message }
    Confirm-WindowRegistration (Join-Path $PSScriptRoot 'release_tools.py')
}

# ---- 参数和本机配置
if (-not $Repository) { $Repository = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path }
$ManagerRepo = Use-Local ManagerRepo $ManagerRepo '-ManagerRepo'
$ExtrasRepo = Use-Local ExtrasRepo $ExtrasRepo '-ExtrasRepo'
$ImeRepo = Use-Local ImeRepo $ImeRepo '-ImeRepo'
$KernelsuRepo = Use-Local KernelsuRepo $KernelsuRepo '-KernelsuRepo'
$SrcRoot = Use-Local SrcRoot $SrcRoot '-SrcRoot'
$InstallerApk = Use-Local InstallerApk $InstallerApk '-InstallerApk'
$InstallerRepo = Use-Local InstallerRepo $InstallerRepo '-InstallerRepo'
# 桌面的 APK 和源码克隆：缺了在下面的预检（Get-LauncherPin）里走 Stop-Chain 报，不在这里未包装地 throw
$LauncherApk = Use-Local LauncherApk $LauncherApk '-LauncherApk' -Optional
$LauncherRepo = Use-Local LauncherRepo $LauncherRepo '-LauncherRepo' -Optional
# 打包指纹要读的两个外部输入（release.ps1 也从本机配置取同样的键）
$Baseline = Use-Local Baseline $null '-Baseline' -Optional
$LicensePackage = Use-Local LicensePackage $null '-LicensePackage' -Optional
$EmuSrc = if (-not $NextOnly) { Use-Local EmuSrc $null '-EmuSrc' }
$PrivateRules = if ($env:MODAVD_PRIVATE_RULES) { $env:MODAVD_PRIVATE_RULES } else { Use-Local PrivateRules $null '-PrivateRules' }
$PrivateRules = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($PrivateRules)
$Python = Resolve-ReleasePython $Python
# 外部程序：变量名、函数名都不和 git、gh 撞（PowerShell 不分大小写）
$GitExe = (Get-Command git -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$GhExe = (Get-Command gh -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$PwshExe = (Get-Command pwsh -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
# 版本无关的小工具（chain-sync、component-notes、next-version）用这份；随版本发的（汇总、打包、issues.json）用发版 worktree 里的
$Tool = Join-Path $PSScriptRoot 'release_tools.py'
$Org = 'ModAVD'
$Stages = @('components', 'merge-prep', 'artifacts', 'changelog', 'package', 'replay', 'issues', 'release-commit', 'pr')

# 只用 $args：声明了参数的话 git 的 -d、-D 会被 PowerShell 当成它的缩写吃掉；单独的 -- 要写成 '--'
function Invoke-Git { $dir = $args[0]; $rest = @($args | Select-Object -Skip 1); $o = & $GitExe -C $dir @rest; if ($LASTEXITCODE) { throw "git -C $dir $($rest -join ' ') 返回 $LASTEXITCODE" }; $o }
function Try-Git { $dir = $args[0]; $rest = @($args | Select-Object -Skip 1); $o = & $GitExe -C $dir @rest 2>$null; if ($LASTEXITCODE) { return $null }; $o }
function Invoke-Tool { $o = & $Python -I -X utf8 $Tool @args; if ($LASTEXITCODE) { throw "release_tools.py $($args[0]) 返回 $LASTEXITCODE" }; $o }
# 读 gh 的输出（只查询）
function Invoke-GhRead { $o = & $GhExe @args; if ($LASTEXITCODE) { throw "gh $($args -join ' ') 返回 $LASTEXITCODE" }; $o }
function Get-GhJson { (Invoke-GhRead @args) -join "`n" | ConvertFrom-Json }
# 改 GitHub 的命令都走这里：-DryRun 只打出来
function Invoke-GhChange {
    if ($DryRun) { Write-Host "   （试跑，不执行）gh $($args -join ' ')" -ForegroundColor DarkYellow; return $null }
    $o = & $GhExe @args; if ($LASTEXITCODE) { throw "gh $($args -join ' ') 返回 $LASTEXITCODE" }; $o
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

# 新 worktree 和预检要选同一个基线；已有 worktree 以它实际会执行的文件为准。
function Get-ReleaseBase {
    if ($ModavdBase) { return $ModavdBase }
    $ref = "refs/remotes/upstream/$ReleaseBranch"
    if (Try-Git $Repository rev-parse --verify --quiet "${ref}^{commit}") { return $ref }
    'refs/remotes/upstream/main'
}
function Assert-WindowReleaseParameters([string]$ScriptText, [string]$Target) {
    $tokens = $errors = $null
    $ast = [Management.Automation.Language.Parser]::ParseInput($ScriptText.TrimStart([char]0xfeff), [ref]$tokens, [ref]$errors)
    $parameters = @($ast.ParamBlock.Parameters.Name.VariablePath.UserPath)
    $required = @('Version', 'WindowArchive', 'WindowManifest', 'WindowSource')
    if ($NextOnly) { $required += @('NextOnly', 'NextSharedRuntime', 'NextSharedSources', 'Prefetch') }
    $missing = @($required | Where-Object { $_ -notin $parameters })
    if ($errors -or $missing.Count) {
        Stop-Chain "$Target 的 release.ps1 不支持独立窗口参数（$($missing -join '、')）：先同步发版 worktree 的工具和源码锁"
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
        $script = (Try-Git $Repository cat-file blob "$($base):tools/pubrel/release.ps1") -join [Environment]::NewLine
        Assert-WindowReleaseParameters $script $base
        if (Try-Git $Repository rev-parse --verify --quiet "refs/heads/$RelBranch") {
            Stop-Chain "$Repository 已经有本地分支 $RelBranch（不在 $Wt）：先核对，不能挪用它"
        }
        # This is the intended release worktree, created before component PRs; never prune or alter another checkout.
        Invoke-Git $Repository worktree add -q -b $RelBranch $wtPath $base | Out-Null
    }

    $top = "$(Try-Git $wtPath rev-parse --show-toplevel)".Trim()
    $common = "$(Try-Git $wtPath rev-parse --path-format=absolute --git-common-dir)".Trim()
    $repoCommon = "$(Try-Git $Repository rev-parse --path-format=absolute --git-common-dir)".Trim()
    if (-not $top -or [IO.Path]::GetFullPath($top) -ne [IO.Path]::GetFullPath($wtPath) -or
            -not $common -or -not $repoCommon -or [IO.Path]::GetFullPath($common) -ne [IO.Path]::GetFullPath($repoCommon) -or
            (Try-Git $wtPath branch --show-current) -cne $RelBranch -or (Try-Git $wtPath rev-parse --verify --quiet MERGE_HEAD)) {
        Stop-Chain "$Wt 不是此仓库的干净发版分支 $RelBranch；先核对，不会借用或合并其他 worktree"
    }
    $head = "$(Invoke-Git $wtPath rev-parse HEAD)".Trim()
    if ($VerifiedHead -and $head -cne $VerifiedHead) {
        Stop-Chain "$Wt 自独立窗口预检后变更了提交；重新预检，不能沿用旧核验"
    }
    $upRef = "refs/remotes/upstream/$ReleaseBranch"
    $up = Try-Git $Repository rev-parse --verify --quiet "$upRef^{commit}"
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
    $guardPaths = @('scripts', 'tools/local.ps1', 'tools/pubrel/release.ps1', 'tools/pubrel/release_tools.py',
        'tools/pubrel/config/mas30.SHA256SUMS.txt', 'tools/build/window-source-lock.json', 'tools/build/window-runtime-files.txt',
        'manifests/window.xml', 'release/0.53.0.sources.SHA256SUMS.txt', 'patches')
    if ($NextOnly) { $guardPaths += @('release/0.53.0.SHA256SUMS.txt', 'tools/gate/payload.SHA256SUMS.txt') }
    if (Invoke-Git $wtPath --no-optional-locks -c core.fsmonitor=false status --porcelain --untracked-files=all '--' @guardPaths) {
        Stop-Chain "$Wt 的独立窗口工具或登记有未提交改动；先核对，不运行改动过的工具"
    }
    foreach ($p in 'tools', 'tools/pubrel', 'tools/pubrel/release.ps1', 'tools/pubrel/release_tools.py') {
        $item = Get-Item -LiteralPath (Join-Path $wtPath $p) -Force -ErrorAction SilentlyContinue
        if (-not $item -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            Stop-Chain "$Wt 的 $p 不存在或是链接；不能运行未核验的发版工具"
        }
    }
    $releaseScript = Join-Path $wtPath 'tools/pubrel/release.ps1'
    if (-not (Test-Path -LiteralPath $releaseScript -PathType Leaf)) { Stop-Chain "$releaseScript 不存在" }
    Assert-WindowReleaseParameters ([IO.File]::ReadAllText($releaseScript)) $wtPath
    Confirm-WindowRegistration (Join-Path $wtPath 'tools/pubrel/release_tools.py') $Output
    if ((Invoke-Git $wtPath rev-parse HEAD) -cne $head) { Stop-Chain "$Wt 在独立窗口核验期间变更了提交" }
    return $head
}

function Assert-NoNextBridgeTools {
    $existing = Test-Path -LiteralPath $Wt
    $target = if ($existing) { $Wt } else { Get-ReleaseBase }
    foreach ($name in 'collect-changelog.ps1', 'release.ps1') {
        $file = "tools/pubrel/$name"
        $src = if ($existing) {
            $path = Join-Path $Wt $file
            if (Test-Path -LiteralPath $path -PathType Leaf) { [IO.File]::ReadAllText($path) }
        } else { ((Try-Git $Repository cat-file blob "$($target):$file") -join [Environment]::NewLine).TrimStart([char]0xfeff) }
        $tokens = $errors = $null
        $ast = [Management.Automation.Language.Parser]::ParseInput([string]$src, [ref]$tokens, [ref]$errors)
        if ($errors -or $ast.ParamBlock.Parameters.Name.VariablePath.UserPath -notcontains 'NoNextBridge') {
            Stop-Chain "$target 的 $file 不支持 -NoNextBridge：先同步发版工具再跑，不能忽略不带双库的要求。"
        }
    }
}
function Assert-IncomingTools {
    $existing = Test-Path -LiteralPath $Wt
    $target = if ($existing) { $Wt } else { Get-ReleaseBase }
    # 只读代码，不执行待检分支上的脚本；旧版可能只在打包时认识 -KeepIncoming。
    function Read-Tool([string]$file) {
        $path = "tools/pubrel/$file"
        if (-not $existing) {
            # git cat-file 会保留 UTF-8 BOM，和 ReadAllText 一样在解析前去掉。
            return ((Try-Git $Repository cat-file blob "${target}:$path") -join "`n").TrimStart([char]0xfeff)
        }
        $local = Join-Path $Wt $path
        if (Test-Path -LiteralPath $local -PathType Leaf) { return [IO.File]::ReadAllText($local) }
        ''
    }
    $missing = @()
    foreach ($file in 'collect-changelog.ps1', 'release.ps1') {
        $tokens = $errors = $null
        $ast = [Management.Automation.Language.Parser]::ParseInput((Read-Tool $file), [ref]$tokens, [ref]$errors)
        if ($errors -or $ast.ParamBlock.Parameters.Name.VariablePath.UserPath -notcontains 'KeepIncoming') { $missing += $file }
    }
    # 必须同时能重算自动保留、判断 PR、识别 hold，不能只把新参数补到入口。
    $tool = Read-Tool 'release_tools.py'
    if ($tool -cnotmatch '(?m)^AUTO_HELD\s*=' -or $tool -notmatch 'incoming-pr') { $missing += 'release_tools.py' }
    if ((Read-Tool 'release_ci.py') -cnotmatch '(?m)^KINDS\s*=\s*\([^)]*["'']hold["'']') { $missing += 'release_ci.py' }
    if ($missing) {
        Stop-Chain "$target 的发版工具不支持 -KeepIncoming（$($missing -join '、')）：先同步 tools/pubrel 下的配套脚本和发版分支，再跑；不能忽略这个参数。"
    }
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
if (-not $Version) {
    # 新引擎重编进第二位（0.54 起）：带了 -NextEngineManifest 就按成品标记的版本判断是不是这一版重编的
    $nvArgs = @(if ($NextEngineManifest) { '--next-engine-manifest', $NextEngineManifest })
    $Version = Invoke-Tool next-version --build $Build --repository $Repository "--minor-reason=$MinorReason" @nvArgs | Select-Object -Last 1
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
if (-not $NextOnly -and -not $Sdk) { $Sdk = Get-DefaultSdk $EmuSrc $BuildFull $Version ([bool]$WindowArchive) }
if (-not $WorkRoot) { $WorkRoot = Join-Path (Use-Local TempRoot $null '-WorkRoot') "rel-$Version" }
$Wt = Join-Path $WorkRoot 'ModAVD'
# 已有工作树按磁盘上的工具核；新建时除非明确不取上游，否则等 Fetch-All 后再选基线。
if ($KeepIncoming -and ($NoFetch -or (Test-Path -LiteralPath $Wt))) { Assert-IncomingTools }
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
$ArtifactRoot = Join-Path $WorkRoot 'artifacts'
$log = Join-Path $WorkRoot "logs\chain-$(Get-Date -Format 'yyyyMMdd-HHmmss').log"
Start-Transcript -LiteralPath $log -UseMinimalHeader | Out-Null
Write-Host "ModAVD $Version（构建 $BuildFull，发版分支 $ReleaseBranch）；工作目录 $WorkRoot$(if ($DryRun) { '；试跑：什么都不离开本机' })"

# 组件：仓库名、本机克隆、版本文件
$Components = [ordered]@{
    manager = @{ Name = 'ModAVDManager'; Repo = $ManagerRepo; VersionFile = 'internal/buildinfo/buildinfo.go'; Pattern = '(?m)^(?:var|const)\s+Version\s*=\s*"([^"]+)"' }
    extras  = @{ Name = 'ModAVDExtras'; Repo = $ExtrasRepo; VersionFile = 'CMakeLists.txt'; Pattern = '(?m)^project\(ModAVDExtras VERSION (\d+\.\d+\.\d+)' }
    ime     = @{ Name = 'ModAVDHostIME'; Repo = $ImeRepo; VersionFile = 'ime/AndroidManifest.xml'; Pattern = 'android:versionName="([^"]*)"' }
}
function Get-Fork([string]$repo) {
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
function Fetch-All([switch]$ComponentsOnly) {
    if ($NoFetch) { return }
    if (-not $ComponentsOnly) { Fetch-Upstream $Repository -WithReleaseBranch }
    foreach ($c in $Components.Values) { Fetch-Upstream $c.Repo -WithReleaseBranch }
    Fetch-Upstream $KernelsuRepo
}
function Invoke-Components([string]$toolsDir) {
    $ccArgs = @('-NoProfile', '-File', (Join-Path $toolsDir 'chain-components.ps1'), '-Version', $Version, '-Repository', $Repository,
        '-ManagerRepo', $ManagerRepo, '-ExtrasRepo', $ExtrasRepo, '-ImeRepo', $ImeRepo, '-KernelsuRepo', $KernelsuRepo, '-NoFetch',
        '-LauncherRepo', $LauncherRepo, '-WorkRoot', (Join-Path $WorkRoot 'components'), '-Python', $Python)
    if ($MinorReason) { $ccArgs += @('-MinorReason', $MinorReason) }
    if (-not $DryRun) { $ccArgs += @('-Apply', '-Yes') }
    & $PwshExe @ccArgs
    if ($LASTEXITCODE) { Stop-Chain "chain-components.ps1 返回 $LASTEXITCODE（看上面它打的原因）" }
}

# 这一版重发的组件：upstream 的 release/<X>.<Y> 头上写的版本号就是这一版
function Get-Rebuilt {
    $list = [ordered]@{}
    foreach ($k in $Components.Keys) {
        $c = $Components[$k]
        $head = Try-Git $c.Repo rev-parse --verify --quiet "refs/remotes/upstream/$ReleaseBranch^{commit}"
        if (-not $head) { continue }
        $text = (Try-Git $c.Repo show "${head}:$($c.VersionFile)") -join "`n"
        if ($text -match $c.Pattern -and $Matches[1] -eq $Version) { $list[$k] = "$head".Trim() }
    }
    $list
}
# 一个 PR 等检查跑完（只在 -WaitCi 时用）：全过返回 $true；等的时候已经有人合了返回 $false，不再等；有失败的停下
function Wait-PrChecks([string]$full, [int]$number) {
    $due = (Get-Date).AddMinutes($TimeoutMinutes)
    while ($true) {
        if ((Get-GhJson pr view $number --repo $full --json state).state -eq 'MERGED') { return $false }
        # gh pr checks 有检查没跑完时退出码是 8、有失败的是 1：不按退出码，只看它打出的 JSON
        $raw = (& $GhExe pr checks $number --repo $full --json 'name,bucket,link' 2>$null) -join "`n"
        $checks = @(if ($raw.Trim()) { $raw | ConvertFrom-Json })
        $pending = @($checks | Where-Object { $_.bucket -eq 'pending' })
        $failed = @($checks | Where-Object { $_.bucket -in 'fail', 'cancel' })
        if ($failed) { Stop-Chain "$full#$number 的检查没过：$(($failed | ForEach-Object { "$($_.name) $($_.link)" }) -join '；')" }
        if ($checks.Count -and -not $pending) { return $true }
        if ((Get-Date) -gt $due) { Stop-Chain "$full#$number 的检查 $TimeoutMinutes 分钟还没跑完" }
        Start-Sleep -Seconds $PollSeconds
    }
}
# 合一个发版链自己开的 PR（合并提交）；被权限拦下就把命令交给人。给了 $expectHead（核过的那个头）就只合它：PR 的头变了就停，不换成新头。
# 默认不等检查（内容是发版链自己生成的版本号、校验表，CI 跑的是同一份代码；每个 PR 等 Windows CI 要 10–15 分钟），-WaitCi 才等
function Merge-Pr([string]$full, [int]$number, [string]$expectHead = '') {
    $pr = Get-GhJson pr view $number --repo $full --json 'state,headRefOid,mergeCommit,url'
    if ($expectHead -and $pr.headRefOid -ne $expectHead) {
        Stop-Chain "$($pr.url) 的头是 $($pr.headRefOid.Substring(0, 12))，不是核过的 $($expectHead.Substring(0, 12))（中间有人推过）：看一眼再跑"
    }
    if ($pr.state -eq 'MERGED') { Ok "$($pr.url) 已经合了"; return }
    if ($pr.state -ne 'OPEN') { Stop-Chain "$($pr.url) 是 $($pr.state)，不是开着的" }
    if ($DryRun) { Note "（试跑，不合）$($pr.url)"; return }
    if ($WaitCi) {
        if (-not (Wait-PrChecks $full $number)) { Ok "$($pr.url) 等检查的时候已经合了"; return }
    } else { Note "$($pr.url)：不等检查直接合（要等检查就加 -WaitCi）" }
    $sha = if ($expectHead) { $expectHead } else { $pr.headRefOid }
    $cmd = @('pr', 'merge', "$number", '--repo', $full, '--merge', '--match-head-commit', $sha)
    & $GhExe @cmd
    if ($LASTEXITCODE) { Stop-Chain "合 $($pr.url) 失败（权限或规则拦下就由你合）：gh $($cmd -join ' ')" }
    # 有合并队列的分支上 gh 只是排进队列（或开自动合并）：等它真合了
    $due = (Get-Date).AddMinutes($TimeoutMinutes)
    while ((Get-GhJson pr view $number --repo $full --json state).state -ne 'MERGED') {
        if ((Get-Date) -gt $due) { Stop-Chain "$($pr.url) 排进去 $TimeoutMinutes 分钟还没合（合并队列？去网页看一眼）" }
        Start-Sleep -Seconds $PollSeconds
    }
    Ok "合了 $($pr.url)（合并提交）"
}
# fork 上某个分支开进 base 的 PR（开着的或已经合了的）
function Find-Pr([string]$full, [string]$head, [string]$base, [string]$owner) {
    @(Get-GhJson pr list --repo $full --head $head --base $base --state all --json 'number,state,headRepositoryOwner,url' |
        Where-Object { $_.headRepositoryOwner.login -eq $owner -and $_.state -ne 'CLOSED' }) | Select-Object -First 1
}
# 要发出去的 PR 正文：私有规则扫过 0 失败才用
$Scanner = Join-Path $PSScriptRoot '..\..\scripts'
function Test-Privacy([string[]]$files) {
    $code = "import os, sys; os.environ['MODAVD_PRIVATE_RULES'] = sys.argv[1]; sys.path.insert(0, sys.argv[2]); import privacy as p; assert p.PRIVATE_RULES_LOADED; r = p.scan_files([(f, f) for f in sys.argv[3:]], p.Path(p.__file__).with_name('privacy-allowlist.json')); print(len(r['failures']), 'failures'); [print(x['file'], x['rule']) for x in r['failures']]; sys.exit(1 if r['failures'] else 0)"
    $o = & $Python -I -X utf8 -c $code $PrivateRules (Resolve-Path $Scanner).Path @files
    if ($LASTEXITCODE) { Stop-Chain "PR 正文没过私有规则扫描：$($o -join '；')" }
}
# 组件 PR 的正文
function New-BodyFile([string]$name, [string]$text) {
    $f = Join-Path $WorkRoot "pr-$name.md"; Write-Lf $f $text; Test-Privacy @($f); $f
}
function Q([string]$s) { "'" + $s.Replace("'", "''") + "'" }
$Placeholder = '发布前填写'
$GoExe = if ($env:MODAVD_GO) { $env:MODAVD_GO } else { (Get-Command go -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source }

# ---- 各阶段用到的函数
# 组件仓库在某个提交上的分离 worktree（<WorkRoot> 下，由本脚本建、本脚本换）
function New-Worktree([string]$repo, [string]$path, [string]$commit) {
    if (Test-Path -LiteralPath $path) {
        if ("$(Try-Git $path rev-parse HEAD)".Trim() -eq $commit -and -not (Try-Git $path status --porcelain)) { return }
        Invoke-Git $repo worktree remove --force $path | Out-Null
    }
    Invoke-Git $repo worktree prune | Out-Null
    Invoke-Git $repo worktree add -q --detach $path $commit | Out-Null
}
# <WorkRoot> 下本脚本自己的目录：清空重建
function Reset-Dir([string]$path) {
    if (-not (Test-Inside $path @($WorkRoot))) { throw "$path 不在 $WorkRoot 下" }
    if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
    New-Item -ItemType Directory -Force $path | Out-Null
}
# 产物记录：{ commit; sums = { 名字 = 哈希 }; files = { 名字 = { path; sha256 } } }
function New-Art([string]$head, $files) {
    $sums = [ordered]@{}; $f = [ordered]@{}
    foreach ($n in $files.Keys) {
        if (-not (Test-Path -LiteralPath $files[$n] -PathType Leaf)) { Stop-Chain "缺产物 $n：$($files[$n])" }
        $h = Sha $files[$n]; $sums[$n] = $h; $f[$n] = @{ path = $files[$n]; sha256 = $h }
    }
    @{ commit = $head; sums = $sums; files = $f }
}

# 管理器：本机 build.ps1 + mkzip（可复现，和 CI、别的机器编的字节相同）
function Build-Manager([string]$head) {
    if (-not $GoExe) { Stop-Chain '找不到 go（环境变量 MODAVD_GO 或 PATH）' }
    $src = Join-Path $WorkRoot 'build\ModAVDManager'
    New-Worktree $ManagerRepo $src $head
    $dir = Join-Path $ArtifactRoot "manager-$($head.Substring(0, 12))"
    Reset-Dir $dir
    $out = Join-Path $dir 'out'
    Note "管理器：在 $src（$($head.Substring(0, 12))）跑 build.ps1、mkzip"
    $env:MODAVD_GO = $GoExe
    & $PwshExe -NoProfile -File (Join-Path $src 'build.ps1') -Out $out -Go $GoExe
    if ($LASTEXITCODE) { Stop-Chain "管理器 build.ps1 返回 $LASTEXITCODE" }
    $zipName = "ModAVDManager-$Version-win-x64.zip"; $zip = Join-Path $dir $zipName
    $oldToolchain = $env:GOTOOLCHAIN; $env:GOTOOLCHAIN = 'local'
    Push-Location $src
    try { & $GoExe run ./internal/tools/mkzip -dir $out -version $Version -out $zip; $rc = $LASTEXITCODE } finally { Pop-Location; $env:GOTOOLCHAIN = $oldToolchain }
    if ($rc) { Stop-Chain "mkzip 返回 $rc" }
    New-Art $head ([ordered]@{ 'ModAVD.exe' = (Join-Path $out 'ModAVD.exe'); $zipName = $zip; 'tools/modavd.exe' = (Join-Path $out 'tools\modavd.exe') })
}

# 截图库：取发版分支头那个提交的 CI（ci.yml）。Windows 两个 DLL 从产物 windows-libs 下载；Linux、macOS 的库不上传，
# 哈希从 posix 两个任务的日志里取（cmake -E sha256sum 那一行）。要的任务没成功就重跑一次失败的任务，还不行就停
function Get-ExtrasCi([string]$head) {
    $full = "$Org/ModAVDExtras"
    $posix = [ordered]@{ 'posix (ubuntu-24.04)' = 'libmodavd_extras.so'; 'posix (macos-15)' = 'libmodavd_extras.dylib' }
    foreach ($skip in $SkipExtrasAsset) {
        $k = @($posix.Keys | Where-Object { $posix[$_] -eq $skip })
        if (-not $k) { throw "-SkipExtrasAsset 只能是 $($posix.Values -join '、')：$skip" }
        $posix.Remove($k[0]); Warn "这一版截图库不带 $skip（-SkipExtrasAsset）：校验表里没有它，清单写进 SkipAssets"
    }
    $need = @('windows') + @($posix.Keys)
    $runs = @(Get-GhJson run list --repo $full --workflow ci.yml --commit $head --limit 20 --json 'databaseId,event,status,conclusion,url,createdAt' |
            Where-Object { $_.event -in 'push', 'workflow_dispatch' } | Sort-Object createdAt -Descending)
    if (-not $runs) {
        if ($DryRun) { Stop-Chain "$full 在 $($head.Substring(0, 12)) 上没有 CI（push）；试跑不手动触发" }
        Warn "$full 在 $($head.Substring(0, 12)) 上没有 CI，手动触发 ci.yml（$ReleaseBranch）"
        Invoke-GhChange workflow run ci.yml --repo $full --ref $ReleaseBranch | Out-Null
        $due = (Get-Date).AddMinutes(5)
        while (-not $runs) {
            if ((Get-Date) -gt $due) { Stop-Chain "手动触发的 $full CI 5 分钟还没出现" }
            Start-Sleep -Seconds 15
            $runs = @(Get-GhJson run list --repo $full --workflow ci.yml --commit $head --limit 20 --json 'databaseId,event,status,conclusion,url,createdAt' |
                    Where-Object { $_.event -in 'push', 'workflow_dispatch' } | Sort-Object createdAt -Descending)
        }
    }
    $id = $runs[0].databaseId
    for ($try = 0; ; $try++) {
        $due = (Get-Date).AddMinutes($TimeoutMinutes)
        while ($true) {
            $run = Get-GhJson run view $id --repo $full --json 'status,conclusion,url,jobs'
            $jobs = @($run.jobs | Where-Object { $_.name -in $need })
            $waiting = @($need | Where-Object { $n = $_; -not ($jobs | Where-Object { $_.name -eq $n -and $_.status -eq 'completed' }) })
            if (-not $waiting) { break }
            if ((Get-Date) -gt $due) {
                Stop-Chain "截图库 CI $($run.url) 等了 $TimeoutMinutes 分钟，这几个任务还没跑完：$($waiting -join '、')$(if ($waiting -match 'macos') { '。macOS 排不到编译机时，这一版可以不带它：-SkipExtrasAsset libmodavd_extras.dylib' })"
            }
            Note "等截图库 CI $($run.url)：$($waiting -join '、')"
            Start-Sleep -Seconds $PollSeconds
        }
        $bad = @($need | Where-Object { $n = $_; -not ($jobs | Where-Object { $_.name -eq $n -and $_.conclusion -eq 'success' }) })
        if (-not $bad) { break }
        if ($try -ge 1 -or $DryRun) { Stop-Chain "截图库 CI $($run.url) 这几个任务没成功：$($bad -join '、')$(if ($try) { '（已经重跑过一次）' })" }
        Warn "截图库 CI 这几个任务没成功：$($bad -join '、')；重跑一次失败的任务"
        if ($run.status -ne 'completed') {
            # 别的任务还在跑：等整个运行结束才能重跑失败的
            while ((Get-GhJson run view $id --repo $full --json status).status -ne 'completed') { Start-Sleep -Seconds $PollSeconds }
        }
        Invoke-GhChange run rerun $id --repo $full --failed | Out-Null
        Start-Sleep -Seconds $PollSeconds
    }
    $dir = Join-Path $ArtifactRoot "extras-$($head.Substring(0, 12))"
    Reset-Dir $dir
    Invoke-GhRead run download $id --repo $full --name windows-libs --dir $dir | Out-Null
    $files = [ordered]@{ 'external_renderer_ipc.dll' = (Join-Path $dir 'external_renderer_ipc.dll'); 'modavd_extras.dll' = (Join-Path $dir 'modavd_extras.dll') }
    $art = New-Art $head $files
    foreach ($jn in $posix.Keys) {
        $job = $jobs | Where-Object name -eq $jn | Select-Object -First 1
        $lib = $posix[$jn]
        $log = (Invoke-GhRead run view --repo $full --job $job.databaseId --log) -join "`n"
        $m = @([regex]::Matches($log, "(?m)\b([0-9a-f]{64})  $([regex]::Escape($lib))\s*$") | ForEach-Object { $_.Groups[1].Value } | Select-Object -Unique)
        if ($m.Count -ne 1) { Stop-Chain "截图库 CI 任务「$jn」的日志里找不到正好一个 $lib 的哈希（找到 $($m.Count) 个）：$($run.url)" }
        $art.sums[$lib] = $m[0]
    }
    $art.run = $run.url
    Ok "截图库 CI $($run.url)：$(($art.sums.Keys | ForEach-Object { "$_ $($art.sums[$_].Substring(0, 12))" }) -join '，')"
    $art
}

# 离线和自动取件共用这份清单，以整包实际选中的管理器 ZIP 为准。
function Get-KernelsuNextInfo([string]$managerZip) {
    (Invoke-Tool next-ksu-profile --manager $managerZip --manager-repo $ManagerRepo --release-branch $ReleaseBranch --kernelsu-repo $KernelsuRepo) -join "`n" | ConvertFrom-Json
}

# 新引擎随包的 KernelSU 文件从哪来。管理器钉的模块已经是公开的 Release 附件（或用的是上游的模块）时返回空串：
# release_tools.py 按清单里的地址下载进缓存。钉的是这一版才发的 tag、Release 还没公开时那个地址取不到：有草稿就取草稿的附件；
# 没有就取 ModAVDKernelSU main 上那个提交手动触发的 build-ksu-lkm.yml（产物 verified-ksu-lkm-<目标>，targets.json 钉了的
# 目标才出），没有带这个产物的运行就触发一次。和清单列出的上游文件一起放进 <ArtifactRoot>\kernelsu-next-<模块哈希前 12 位>，
# 每个文件都按管理器的清单核大小和 SHA-256（打包时 release_tools.py 还会再核一遍）。
function Get-KernelsuNextDir($info) {
    if (-not $info.profile -or -not $info.module) { return '' }
    $full = "$Org/ModAVDKernelSU"
    $ko = $info.profile.files.'kernelsu.ko'
    $rel = $null
    try { $rel = Get-GhJson release view $ko.tag --repo $full --json 'isDraft,assets' } catch { }
    $attached = [bool]($rel -and @($rel.assets | Where-Object { $_.name -ceq $ko.asset }).Count)
    if ($attached -and -not $rel.isDraft) { return '' }
    $names = @($info.profile.files.PSObject.Properties.Name)
    $upstream = @($names | Where-Object { $_ -ne 'kernelsu.ko' })
    $dir = Join-Path $ArtifactRoot "kernelsu-next-$($ko.sha256.Substring(0, 12))"
    $wrong = {
        @($names | Where-Object {
                $path = Join-Path $dir $_; $listed = $info.profile.files.$_
                -not (Test-Path -LiteralPath $path -PathType Leaf) -or (Get-Item -LiteralPath $path).Length -ne [long]$listed.size -or (Sha $path) -ne $listed.sha256
            })
    }
    if (-not (& $wrong)) { Ok "新引擎的 KernelSU：沿用 $dir（清单里的 $($names.Count) 个文件均已核对）"; return $dir }
    $raw = "$dir.raw"
    Reset-Dir $dir; Reset-Dir $raw
    if ($attached) {
        Invoke-GhRead release download $ko.tag --repo $full --pattern $ko.asset --dir $raw | Out-Null
        $from = "$full $($ko.tag) 的草稿"
    } else {
        $sha = [string]$info.module.commit
        $target = ($ko.asset -split '_kernelsu-')[0]
        $artifact = "verified-ksu-lkm-$target"
        $where = "$full 的 main（$($sha.Substring(0, 12))）"
        $list = {
            @(Get-GhJson run list --repo $full --workflow build-ksu-lkm.yml --commit $sha --limit 20 --json 'databaseId,event,status,conclusion,url,createdAt,headBranch' |
                    Where-Object { $_.event -eq 'workflow_dispatch' -and $_.headBranch -eq 'main' } | Sort-Object createdAt -Descending)
        }
        $tried = @{}; $build = $null; $dispatched = $false
        $due = (Get-Date).AddMinutes($TimeoutMinutes)
        while (-not $build) {
            $runs = @(& $list)
            foreach ($r in @($runs | Where-Object { $_.status -eq 'completed' -and $_.conclusion -eq 'success' -and -not $tried["$($_.databaseId)"] })) {
                $tried["$($r.databaseId)"] = $true
                # 手动触发时可以只编别的目标：那样的运行里没有这个产物，看下一个
                try { Invoke-GhRead run download $r.databaseId --repo $full --name $artifact --dir $raw | Out-Null; $build = $r; break } catch { }
            }
            if ($build) { break }
            $running = @($runs | Where-Object { $_.status -ne 'completed' })
            if ($running) {
                if ((Get-Date) -gt $due) { Stop-Chain "等 $full 的 build-ksu-lkm.yml 超过 $TimeoutMinutes 分钟：$($running[0].url)" }
                Note "等 $full 的 build-ksu-lkm.yml：$($running[0].url)"
                Start-Sleep -Seconds $PollSeconds
                continue
            }
            if ($dispatched) { Stop-Chain "$where 手动触发的 build-ksu-lkm.yml 没出产物 $artifact（没编成，或 targets.json 没钉 $target）$(if ($runs) { "：$($runs[0].url)" })" }
            if ($DryRun) { Stop-Chain "$where 上没有带产物 $artifact 的 build-ksu-lkm.yml；试跑不手动触发。要离线打包就用 -KernelsuNextDir 给出 $($names -join '、')" }
            Warn "$where 上没有带产物 $artifact 的 build-ksu-lkm.yml，手动触发一次（目标 $target）"
            Invoke-GhChange workflow run build-ksu-lkm.yml --repo $full --ref main -f "target=$target" | Out-Null
            $dispatched = $true
            $known = @($runs | ForEach-Object { "$($_.databaseId)" })
            $appear = (Get-Date).AddMinutes(5)
            while (-not @(& $list | Where-Object { "$($_.databaseId)" -notin $known })) {
                if ((Get-Date) -gt $appear) { Stop-Chain "手动触发的 $full build-ksu-lkm.yml 5 分钟还没出现在 $($sha.Substring(0, 12)) 上（main 的头变了就再跑同一条命令，它会重新取）" }
                Start-Sleep -Seconds 15
            }
        }
        $from = "$full 的 build-ksu-lkm.yml $($build.url)"
    }
    $koFile = Join-Path $raw $ko.asset
    if (-not (Test-Path -LiteralPath $koFile -PathType Leaf)) { Stop-Chain "$from 里没有 $($ko.asset)" }
    Copy-Item -LiteralPath $koFile -Destination (Join-Path $dir 'kernelsu.ko')
    foreach ($n in $upstream) {
        $listed = $info.profile.files.$n
        Invoke-GhRead release download $listed.tag --repo $listed.repo --pattern $listed.asset --dir $raw | Out-Null
        $got = Join-Path $raw $listed.asset
        if (-not (Test-Path -LiteralPath $got -PathType Leaf)) { Stop-Chain "$($listed.repo) $($listed.tag) 的 Release 里没有 $($listed.asset)" }
        Copy-Item -LiteralPath $got -Destination (Join-Path $dir $n)
    }
    Remove-Item -LiteralPath $raw -Recurse -Force
    $bad = @(& $wrong)
    if ($bad) { Stop-Chain "新引擎的 KernelSU：$($bad -join '、') 的大小或 SHA-256 和管理器的清单对不上（模块取自 $from）：$dir" }
    Ok "新引擎的 KernelSU：模块取自 $from，$($upstream -join '、') 取自 $($listed.repo) $($listed.tag)，放在 $dir"
    $dir
}

# 输入法：本机正式签名（ModAVDHostIME 的 scripts\release-local.ps1 -SignOnly，编那个提交、签名、不建 Release）
function Sign-Ime([string]$head) {
    $keys = [ordered]@{ ImeKeyStore = (Use-Local ImeKeyStore $null '' -Optional); ImeKeyAlias = (Use-Local ImeKeyAlias $null '' -Optional); ImeKeyPassFile = (Use-Local ImeKeyPassFile $null '' -Optional) }
    $missing = @($keys.Keys | Where-Object { -not $keys[$_] -or ($_ -ne 'ImeKeyAlias' -and -not (Test-Path -LiteralPath $keys[$_] -PathType Leaf)) })
    if ($missing) { Stop-Chain "输入法 $Version 要正式签名，本机配置里 $($missing -join '、') 没配或文件不在（键见 tools\local.example.psd1）" }
    $src = Join-Path $WorkRoot 'build\ModAVDHostIME'
    New-Worktree $ImeRepo $src $head
    $script = Join-Path $src 'scripts\release-local.ps1'
    if (-not (Select-String -LiteralPath $script -SimpleMatch 'SignOnly' -Quiet)) { Stop-Chain "$($head.Substring(0, 12)) 的 scripts\release-local.ps1 还没有 -SignOnly" }
    $dir = Join-Path $ArtifactRoot "ime-$($head.Substring(0, 12))"
    Reset-Dir $dir
    $apk = Join-Path $dir 'modavd-ime.apk'
    $work = Join-Path $WorkRoot "build\ime-work-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
    $a = @('-NoProfile', '-File', $script, '-SignOnly', '-Commit', $head, '-Out', $apk, '-WorkDir', $work,
        '-FormalKeyStore', $keys.ImeKeyStore, '-FormalKeyAlias', $keys.ImeKeyAlias, '-FormalKeyPassFile', $keys.ImeKeyPassFile)
    $bt = Use-Local ImeBuildTools $null '' -Optional; if ($bt) { $a += @('-BuildTools', $bt) }
    $jar = Use-Local ImeAndroidJar $null '' -Optional; if ($jar) { $a += @('-AndroidJar', $jar) }
    Note "输入法：在 $src 编 $($head.Substring(0, 12)) 并正式签名"
    & $PwshExe @a
    $rc = $LASTEXITCODE
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue }
    if ($rc) { Stop-Chain "输入法签名（release-local.ps1 -SignOnly）返回 $rc" }
    New-Art $head ([ordered]@{ 'modavd-ime.apk' = $apk })
}

# 组件发版分支上的校验表和发布说明：在发版分支头上开 release-files/<版本>，写好、同步共享脚本、提交，推 fork、开 PR、等检查、合
function Publish-ComponentFiles([string]$k, [string]$head, $art) {
    $c = $Components[$k]; $full = "$Org/$($c.Name)"; $fork = Get-Fork $c.Repo
    $wt = Join-Path $WorkRoot "files\$($c.Name)"
    if (Test-Path -LiteralPath $wt) { Invoke-Git $c.Repo worktree remove --force $wt | Out-Null }
    Invoke-Git $c.Repo worktree prune | Out-Null
    # fork 上已有、又接不上这次提交的分支不动它（只快进），换个名字
    $branch = "release-files/$Version"
    for ($n = 2; ; $n++) {
        $remote = "$(Try-Git $c.Repo ls-remote origin "refs/heads/$branch")".Split("`t")[0]
        if (-not $remote) { break }
        Try-Git $c.Repo fetch -q origin "refs/heads/$branch" | Out-Null
        if (Test-Ancestor $c.Repo $remote $head) { break }
        $branch = "release-files/$Version-$n"
    }
    Invoke-Git $c.Repo worktree add -q -B $branch $wt $head | Out-Null
    New-Item -ItemType Directory -Force (Join-Path $wt 'release') | Out-Null
    $sumsPath = Join-Path $wt "release\$Version.SHA256SUMS.txt"
    Write-Lf $sumsPath (Sums-Text $art.sums)
    Invoke-Tool component-notes --component $k --version $Version --sums $sumsPath --notes-output (Join-Path $wt "release\$Version.md") | Out-Null
    Invoke-Tool chain-sync --repository $Repository --sums $wt | Out-Null
    Invoke-Git $wt add -A | Out-Null
    $changed = @(Invoke-Git $wt diff --cached --name-only)
    # 上次推了、还没合进去的 release-files PR（检查没过、排队超时）：再跑先认它，不另开
    $open = @(Get-GhJson pr list --repo $full --base $ReleaseBranch --state open --json 'number,headRefName,headRefOid,headRepositoryOwner,url' |
        Where-Object { $_.headRepositoryOwner.login -eq $fork -and $_.headRefName -match "^release-files/$([regex]::Escape($Version))(-\d+)?$" })
    if (-not $changed) {
        if ($open) { Warn "$($c.Name)：发版分支头上的文件已经是这样，$(($open | ForEach-Object url) -join '、') 用不上了，关掉它" }
        Ok "$($c.Name)：发版分支头上的文件已经是这样"; return
    }
    $title = "发版：$($c.Name) $Version 校验表和发布说明"
    Invoke-Git $wt commit -q -m $title -m "Refs ModAVD/ModAVD#354" | Out-Null
    Note "$($c.Name)：$wt 提交 $(Invoke-Git $wt rev-parse --short=12 HEAD)（$($changed -join '、')）"
    if ($open.Count -gt 1) { Stop-Chain "$full 有好几个开着的 release-files PR：$(($open | ForEach-Object url) -join '、')。只留一个（或都关掉）再跑" }
    if ($open.Count -eq 1) {
        $o = $open[0]
        Try-Git $c.Repo fetch -q origin "refs/heads/$($o.headRefName)" | Out-Null
        $parent = "$(Try-Git $c.Repo rev-parse "$($o.headRefOid)^")".Trim()
        $tree = "$(Try-Git $c.Repo rev-parse "$($o.headRefOid)^{tree}")".Trim()
        if ($parent -ne $head -or $tree -ne "$(Invoke-Git $wt rev-parse 'HEAD^{tree}')".Trim()) {
            Stop-Chain "$($o.url) 还开着，但它不是直接在发版分支头 $($head.Substring(0, 12)) 上，或者内容和这次的产物不一样：看一眼，关掉它再跑"
        }
        Ok "$($c.Name)：沿用开着的 $($o.url)（基线和内容都和这次一样）"
        Merge-Pr $full $o.number $o.headRefOid
        return
    }
    if ($DryRun) { Note "（试跑，不推、不开 PR、不合）$full $branch → $ReleaseBranch"; return }
    & $GitExe -C $wt push -q origin "HEAD:refs/heads/$branch"
    if ($LASTEXITCODE) { Stop-Chain "推 $branch 到 $($c.Name) 的 fork 没成（只快进）" }
    $pr = Find-Pr $full $branch $ReleaseBranch $fork
    if (-not $pr -or $pr.state -eq 'MERGED') {
        $src = switch ($k) { 'manager' { '本机 build.ps1 + mkzip 编的（可复现）' } 'extras' { "CI $($art.run) 编的" } 'ime' { '本机正式签名的' } }
        $body = New-BodyFile "$($c.Name)-files" ("$($c.Name) $Version 的校验表 ``release/$Version.SHA256SUMS.txt`` 和发布说明 ``release/$Version.md``：" +
            "文件是发版分支头 $($head.Substring(0, 12)) 上$src。由 ModAVD 的 ``tools/pubrel/release-chain.ps1`` 开、自己合（默认不等检查）。`n`nRefs ModAVD/ModAVD#354`n")
        Invoke-GhChange pr create --repo $full --base $ReleaseBranch --head "${fork}:$branch" --title $title --body-file $body --label enhancement | Out-Null
        $pr = Find-Pr $full $branch $ReleaseBranch $fork
        if (-not $pr) { Stop-Chain "开了 $full 的 PR 却找不到它（$branch）" }
    }
    Merge-Pr $full $pr.number ("$(Invoke-Git $wt rev-parse HEAD)".Trim())
}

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
        Invoke-Git $Repository worktree prune | Out-Null
        if (Try-Git $Repository rev-parse --verify --quiet "refs/heads/$RelBranch") { Stop-Chain "$Repository 已经有本地分支 $RelBranch（不在 $Wt）：看一眼，删掉再跑" }
        Invoke-Git $Repository worktree add -q -b $RelBranch $Wt $base | Out-Null
        Ok "$Wt（$RelBranch，从 $base）"
        return
    }
    $branch = "$(Invoke-Git $Wt branch --show-current)".Trim()
    if ($branch -ne $RelBranch) { Stop-Chain "$Wt 不在 $RelBranch 上（在 $branch）" }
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
function Get-LatestTag([string]$repo, [string]$component) {
    Invoke-Tool component-tag --repository $repo --version $Version --component $component
}
# 应用列表桌面：APK、源码克隆和固定的提交（config/launcher.json）、校验和对得上才往下走。开头预检和 package 阶段用这同一个函数，
# $toolPath 是 release_tools.py（预检在发版 worktree 还没有时用本检出的，package 用 worktree 里的）。缺键、不符都走 Stop-Chain 给出怎么办
function Get-LauncherPin([string]$toolPath) {
    $where = "本机配置 $script:ModAVDLocalFile（照 tools\local.example.psd1）"
    $name = ''
    try { $name = "（文件名按 tools/pubrel/config/launcher.json 的 version_code，现在是 com.modavd.applist_$((Get-Content -LiteralPath (Join-Path (Split-Path $toolPath) 'config\launcher.json') -Raw -Encoding utf8 | ConvertFrom-Json).version_code).apk）" } catch { }
    if (-not $LauncherApk) { Stop-Chain "没有 LauncherApk，应用列表桌面的正式签名 APK$name：给 -LauncherApk，或写进 $where" }
    if (-not $LauncherRepo) { Stop-Chain "没有 LauncherRepo，ModAVDLauncher 的本机克隆（要含 config/launcher.json 固定的提交）：给 -LauncherRepo，或写进 $where" }
    if (-not (Test-Path -LiteralPath $LauncherApk -PathType Leaf)) { Stop-Chain "LauncherApk 指的文件不存在：$LauncherApk$name" }
    if (-not (Test-Path -LiteralPath $LauncherRepo -PathType Container)) { Stop-Chain "LauncherRepo 指的目录不存在：$LauncherRepo" }
    $out = & $Python -I -X utf8 $toolPath launcher-check --apk $LauncherApk --launcher-repo $LauncherRepo 2>&1
    $rc = $LASTEXITCODE
    $lines = @($out | ForEach-Object { "$_".Trim() } | Where-Object { $_ })
    if ($rc) {
        Stop-Chain "应用列表桌面的 APK 与固定的源码或校验和不符：$($lines -join '；')`n要核的三处：$LauncherApk 的文件名和哈希对 tools/pubrel/config/launcher.json、config/components.SHA256SUMS.txt；$LauncherRepo 要含固定的提交（git fetch）、那个提交里的 release/<版本>.SHA256SUMS.txt 要列着这个 APK"
    }
    ($out | Where-Object { $_ -isnot [Management.Automation.ErrorRecord] }) -join "`n" | ConvertFrom-Json
}
# 打包要的组件文件：这一版重发的用上面出的产物；沿用的从它上一版的 GitHub Release 下载，按那个 tag 的校验表核
function Get-PackageFiles {
    $rebuilt = Get-Rebuilt
    $want = @{ manager = @('ModAVDManager-*-win-x64.zip'); extras = @('modavd_extras.dll', 'external_renderer_ipc.dll'); ime = @('modavd-ime.apk') }
    $paths = @{}
    foreach ($k in $Components.Keys) {
        $c = $Components[$k]
        if ($rebuilt.Contains($k)) {
            $art = $State.artifacts[$k]
            if (-not $art -or $art.commit -ne $rebuilt[$k] -and -not (Test-Ancestor $c.Repo $art.commit $rebuilt[$k])) { Stop-Chain "$($c.Name) 的产物不是发版分支头的：先跑 artifacts" }
            foreach ($n in $art.files.Keys) { $paths[$n] = $art.files[$n].path }
            continue
        }
        $tag = Get-LatestTag $c.Repo $k
        if (-not $tag) { Stop-Chain "$($c.Name) 没有发布 tag，这一版又不重发" }
        $sums = Parse-Sums ((Invoke-Git $c.Repo show "${tag}:release/$($tag.Substring(1)).SHA256SUMS.txt") -join "`n")
        $dir = Join-Path $ArtifactRoot "$k-$tag"
        $names = @($sums.Keys | Where-Object { $n = $_; $want[$k] | Where-Object { $n -like $_ } })
        $ok = $names.Count -and -not @($names | Where-Object { -not (Test-Path -LiteralPath (Join-Path $dir $_)) -or (Sha (Join-Path $dir $_)) -ne $sums[$_] })
        if (-not $ok) {
            Reset-Dir $dir
            $pat = @($names | ForEach-Object { '--pattern', $_ })
            Invoke-GhRead release download $tag --repo "$Org/$($c.Name)" --dir $dir @pat | Out-Null
            foreach ($n in $names) { if ((Sha (Join-Path $dir $n)) -ne $sums[$n]) { Stop-Chain "$($c.Name) $tag 的 $n 和它的校验表对不上" } }
        }
        Note "$($c.Name)：沿用 $tag（Release 附件，核过校验表）"
        foreach ($n in $names) { $paths[$n] = Join-Path $dir $n }
    }
    # 桌面独立编号，使用与源码提交一起核准的正式 APK。即使复用整包，也先核对这个提交和 APK。
    $pin = Get-LauncherPin (Join-Path $Wt 'tools\pubrel\release_tools.py')
    @{
        LauncherApk = $LauncherApk; LauncherRepo = $LauncherRepo; Launcher = $pin
        Manager = $paths[@($paths.Keys | Where-Object { $_ -like 'ModAVDManager-*-win-x64.zip' })[0]]
        ImeApk = $paths['modavd-ime.apk']; ExtrasDll = $paths['modavd_extras.dll']; MumuShim = $paths['external_renderer_ipc.dll']
    }
}
# 目录下所有文件的「相对路径=哈希」，相对路径（用 /）逐字节排序、用 ; 连起来；没有这个目录就是空串
function Get-TreeHash([string]$dir) {
    if (-not $dir -or -not (Test-Path -LiteralPath $dir -PathType Container)) { return '' }
    $root = (Resolve-Path -LiteralPath $dir).Path
    $byRel = [Collections.Generic.Dictionary[string, string]]::new([StringComparer]::Ordinal)
    foreach ($f in Get-ChildItem -LiteralPath $root -File -Recurse -Force) { $byRel[[IO.Path]::GetRelativePath($root, $f.FullName).Replace('\', '/')] = $f.FullName }
    $keys = [string[]]@($byRel.Keys); [Array]::Sort($keys, [StringComparer]::Ordinal)
    @($keys | ForEach-Object { "$_=$(Sha $byRel[$_])" }) -join ';'
}
# patches/series.json 里 next/ 各组（目录、仓库、基线提交、补丁数、回放后的树）：新引擎照这些组编，计划变了就不能沿用旧包。
# 读不出来时给一个正常值里不会出现的标记；真正的错误由打包时的 release_tools.py 报。
function Get-NextSeriesKey([string]$path) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return 'missing' }
    try { $rows = @(Get-Content -LiteralPath $path -Raw -Encoding utf8 | ConvertFrom-Json) } catch { return 'invalid' }
    $keys = [string[]]@($rows | Where-Object { "$($_.dir)".StartsWith('next/', [StringComparison]::Ordinal) } |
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
function Get-PackageFingerprint($files, $ksuProfile) {
    $in = [ordered]@{ version = "$BuildFull $Version"; minor_reason = $MinorReason }
    if ($NextOnly) {
        $in['next-only'] = $true
        $in['min-updater'] = $MinUpdater
        $in['file:NextSharedRuntime'] = Sha $NextSharedRuntime
        $in['file:NextSharedSources'] = Sha $NextSharedSources
        $in['file:Prefetch'] = Sha $Prefetch
    } else {
        $in['sdk'] = Sha (Join-Path $Sdk 'build-info.json')
    }
    # 留在 incoming/ 的主题决定组包时收录哪些、发版提交删哪些
    if ($MajorReason) { $in['major_reason'] = $MajorReason }
    $in['keep-incoming'] = $KeepIncoming -join ','
    foreach ($p in 'package', 'bridge', 'prefetch', 'scripts', 'tools/pubrel', 'tools/gate') { $in["modavd:$p"] = "$(Try-Git $Wt rev-parse "HEAD:$p")".Trim() }
    # 每次读完整棵树，免得同名、等长、保留时间戳的替换漏掉。状态里只存汇总哈希。
    if (-not $NextOnly) {
        $tree = Get-TreeHash (Join-Path $Sdk 'emulator')
        $in['emulator'] = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($Utf8.GetBytes($tree)))
    }
    $in['private-rules'] = Sha $PrivateRules
    foreach ($k in $Components.Keys) {
        $in["${k}:branch"] = "$(Try-Git $Components[$k].Repo rev-parse --verify --quiet "refs/remotes/upstream/$ReleaseBranch")".Trim()
        $in["${k}:tag"] = Get-LatestTag $Components[$k].Repo $k
    }
    $in['kernelsu:main'] = "$(Try-Git $KernelsuRepo rev-parse --verify --quiet refs/remotes/upstream/main)".Trim()
    $in['kernelsu:tag'] = Get-LatestTag $KernelsuRepo kernelsu
    foreach ($n in 'Manager', 'ImeApk', 'ExtrasDll', 'MumuShim') { $in["file:$n"] = if ($files[$n]) { Sha $files[$n] } else { '' } }
    $in['launcher:commit'] = $files.Launcher.commit
    $in['launcher:filename'] = $files.Launcher.filename
    $in['file:LauncherApk'] = $files.Launcher.sha256
    $in['installer'] = if ($InstallerApk) { Sha $InstallerApk } else { '' }
    # 新引擎是可选的：带没带，以及成品和清单各自的哈希，都进指纹（路径在预检里核过，不会把「没给」和「给了一个不存在的」算成一样）
    $in['next-engine'] = [bool]$NextEngine
    $in['file:NextBridgeSo'] = if ($bridgePair.Count) { Sha $bridgePair[0] } else { '' }
    $in['file:NextGateSo'] = if ($bridgePair.Count) { Sha $bridgePair[1] } else { '' }
    $in['file:NextEngine'] = if ($NextEngine) { Sha $NextEngine } else { '' }
    $in['file:NextEngineManifest'] = if ($NextEngineManifest) { Sha $NextEngineManifest } else { '' }
    if ($WindowArchive) {
        $in['file:WindowArchive'] = Sha $WindowArchive
        $in['file:WindowManifest'] = Sha $WindowManifest
        foreach ($p in 'tools/build/window-source-lock.json', 'tools/build/window-runtime-files.txt',
            'manifests/window.xml', 'patches/series.json', 'patches/BASE.md') {
            $in["modavd:$p"] = "$(Try-Git $Wt rev-parse "HEAD:$p")".Trim()
        }
    }
    if ($KernelsuNextDir) {
        if (-not $ksuProfile) { Stop-Chain '管理器没有新引擎的 KernelSU 清单' }
        foreach ($name in ($ksuProfile.files.PSObject.Properties.Name | Sort-Object)) {
            $path = Join-Path $KernelsuNextDir $name
            if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { Stop-Chain "-KernelsuNextDir 缺少 $name" }
            $in["kernelsu-next:$name"] = Sha $path
        }
    }
    # 新引擎的补丁计划（patches/series.json 的 next/ 组）：成品照这些组编，只改了计划、旧 ZIP 和清单不动时也不能沿用旧包
    $in['patch-next'] = if ($NextEngine) { Get-NextSeriesKey (Join-Path $Wt 'patches\series.json') } else { '' }
    # 经典引擎成品里的窗口程序：有没有、实际是哪个文件都进指纹（同一份源码下 fishtank.exe 可能增、换）
    if (-not $NextOnly) {
        $window = Join-Path $Sdk 'emulator\fishtank.exe'
        $in['window:fishtank'] = [bool](Test-Path -LiteralPath $window -PathType Leaf)
        $in['file:fishtank.exe'] = if (Test-Path -LiteralPath $window -PathType Leaf) { Sha $window } else { '' }
    }
    # 许可证包的 LICENSES\ 和源码基准的校验表是 release.ps1 的外部输入：修了许可证（或换了基准）以后不能静默沿用旧包
    $in['license-package'] = if ($LicensePackage) { Get-TreeHash (Join-Path $LicensePackage 'LICENSES') } else { '' }
    $sourcesSums = if ($Baseline) { Join-Path $Baseline 'SHA256SUMS-sources.txt' } else { '' }
    $in['baseline-sources'] = if ($sourcesSums -and (Test-Path -LiteralPath $sourcesSums -PathType Leaf)) { Sha $sourcesSums } else { '' }
    $in['community'] = if ($CommunityManager -eq 'latest') {
        "latest:$((& $GhExe release list --repo "$Org/ModAVD-NuxtUI" --exclude-drafts --limit 1 --json tagName --jq '.[0].tagName' 2>$null) -join '')"
    } elseif ($CommunityManager) { Sha $CommunityManager } else { '' }
    # Record the actual verified input (or absence), not just the requested release tag.
    $in['community-flutter'] = if ($files.Flutter) { $files.Flutter.pin } else { '' }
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
            $topic = ($path -split '/')[1]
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
function Invoke-Package($files) {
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
    if (-not $NextOnly -and $BuildFull -and @('qemu', 'gfxstream', 'crashpad' | Where-Object { Test-Path -LiteralPath (Join-Path $Wt "patches/$_/$BuildFull") -PathType Container })) {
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
    $a = @('-NoProfile', '-File', (Join-Path $Wt 'tools\pubrel\release.ps1'), '-Build', $Build, '-Version', $Version,
        '-OutputRoot', $OutputRoot, '-Repository', $Wt, '-PrivateRules', $PrivateRules, '-Manager', $files.Manager, '-ManagerRepo', $ManagerRepo, '-ImeRepo', $ImeRepo,
        '-ExtrasRepo', $ExtrasRepo, '-KernelsuRepo', $KernelsuRepo, '-ImeApk', $files.ImeApk, '-ExtrasDll', $files.ExtrasDll,
        '-MumuShim', $files.MumuShim, '-Python', $Python, '-Apk', $files.LauncherApk, '-LauncherRepo', $files.LauncherRepo)
    if ($NextOnly) {
        $a += @('-NextOnly', '-RequirePlannedIncoming', '-NextSharedRuntime', $NextSharedRuntime, '-NextSharedSources', $NextSharedSources, '-Prefetch', $Prefetch)
    } else { $a += @('-Sdk', $Sdk) }
    if ($previous.inputs -and $previous.inputs['private-rules'] -ne (Sha $PrivateRules)) { $a += '-NoPrivacyCache' }
    if ($MinorReason) { $a += @('-MinorReason', $MinorReason) }
    if ($MajorReason) { $a += @('-MajorReason', $MajorReason) }
    if ($KeepIncoming) { $a += @('-KeepIncoming', ($KeepIncoming -join ',')) }
    if ($InstallerApk) { $a += @('-InstallerApk', $InstallerApk, '-InstallerRepo', $InstallerRepo) }
    if ($NextEngine -and $NextEngineManifest) { $a += @('-NextEngine', $NextEngine, '-NextEngineManifest', $NextEngineManifest) }
    if ($WindowArchive) { $a += @('-WindowArchive', $WindowArchive, '-WindowManifest', $WindowManifest,
        '-WindowSource', $WindowSource) }
    if ($KernelsuNextDir) { $a += @('-KernelsuNextDir', $KernelsuNextDir) }
    if ($bridgePair.Count) { $a += @('-NextBridgeSo', $bridgePair[0], '-NextGateSo', $bridgePair[1]) }
    if ($NoNextBridge) { $a += '-NoNextBridge' }
    if ($CommunityManager) { $a += @('-CommunityManager', $CommunityManager) }
    if ($files.Flutter) { $a += @('-CommunityFlutter', $files.Flutter.path, '-FlutterPin', $files.Flutter.pin) }
    if (Test-Path -LiteralPath $Output) { $a += '-Force' }
    New-Item -ItemType Directory -Force $OutputRoot | Out-Null
    & $PwshExe @a 2>&1 | Tee-Object -FilePath (Join-Path $WorkRoot 'logs\release.log')
    if ($LASTEXITCODE) { Stop-Chain "release.ps1 返回 $LASTEXITCODE（日志 $(Join-Path $WorkRoot 'logs\release.log')）" }
}
function Check-PackageOwn {
    & $Python -I -X utf8 (Join-Path $Wt 'tools\pubrel\release_tools.py') check-owned --output $Output --build $BuildFull | Out-Null
    if ($LASTEXITCODE) { Stop-Chain "$Output 不是 release.ps1 建的输出" }
    foreach ($line in Get-Content -LiteralPath (Join-Path $Output 'SHA256SUMS.txt') -Encoding utf8) { if ($line.Trim()) { Ok $line } }
}
# 能不能沿用上一轮的整包：指纹相同、输出标记和主包还在。带新引擎时再把成品清单和当前 patches/series.json 的
# next/ 组对一遍（和打包时 release_tools.py 里同一个校验）：指纹以后漏算了别的输入，这一道也拦得住。
function Test-PackageReuse($pk, $fp) {
    if (-not ($pk -and $pk.data -and -not $pk.data.repack -and $pk.data.fingerprint -eq $fp.hash -and
              (Test-Path -LiteralPath (Join-Path $Output '.modavd-release.json')) -and
              (Test-Path -LiteralPath (Join-Path $Output "ModAVD-$Version-win-x64.zip")))) { return $false }
    if (-not (Test-PackageWorktree $pk)) { return $false }
    if (-not $NextEngine) { return $true }
    $toolPath = Join-Path $Wt 'tools\pubrel\release_tools.py'
    if (-not (Test-Path -LiteralPath $toolPath -PathType Leaf)) { $toolPath = $Tool }
    $check = & $Python -I -X utf8 $toolPath next-engine-series --next-engine-manifest $NextEngineManifest --repository $Wt 2>&1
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
# 从 series.json 的基线提交 git am 整个目录。补丁文件取这次发版 worktree 里的 patches\next\（组包只导出经典三组）。
# 分支 release/<X>.<Y>、标签 v<版本>，和经典三个仓库一样。逐提交核树（对 NextSrc 下构建时的源码树）、Co-authored-by、
# 超过 100 MB 的文件；第一次没有上一版分支时，100 MB 那项从基线算起。
function Invoke-ReplayNextGoldfish {
    $series = @(Get-Content -LiteralPath (Join-Path $Output 'patches\series.json') -Raw -Encoding utf8 | ConvertFrom-Json)
    $prevSeries = @((Invoke-Git $Repository show "${prevTag}:patches/series.json") -join "`n" | ConvertFrom-Json)
    # QEMU / gfxstream 由 Invoke-ReplayNextDependency 分别回放。
    $other = @($series | Where-Object { "$($_.dir)" -clike 'next/*' -and "$($_.dir)" -cnotlike 'next/qemu/*' -and "$($_.dir)" -cnotlike 'next/gfxstream/*' -and $_.repo -ne 'hardware/generic/goldfish' })
    if ($other) { Stop-Chain "这些 next/ 组不是 goldfish，发版链不知道怎么回放：$((@($other | ForEach-Object dir)) -join '、')" }
    $groups = @($series | Where-Object { "$($_.dir)".StartsWith('next/', [StringComparison]::Ordinal) -and $_.repo -eq 'hardware/generic/goldfish' })
    if (-not $groups.Count) { Stop-Chain "$Output\patches\series.json 里没有 next/ 组" }
    $r = Join-Path $SrcRoot 'goldfish'
    $srcTree = Join-Path $NextSrc 'hardware\generic\goldfish'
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
        $prev = $prevSeries | Where-Object dir -eq $dir | Select-Object -First 1
        $prevHead = ''
        if ($prev) {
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
        $built = $builtGroups | Where-Object dir -eq $dir | Select-Object -First 1
        $origHead = if ($built -and $built.head) { "$($built.head)".Trim() } else { $s.head }
        $ours = @(Invoke-Git $r log --reverse --format=%T "$($s.base)..$ReleaseBranch")
        $orig = @(Invoke-Git $srcTree log --reverse --format=%T "$($s.base)..$origHead")
        if ($ours.Count -ne [int]$s.count -or ($ours -join ',') -ne ($orig -join ',')) { Stop-Chain "goldfish：回放的 $($ours.Count) 个提交的树和 $srcTree 的 $($origHead.Substring(0, 12)) 对不上" }
        $co = @(Invoke-Git $r log --format=%B "$($s.base)..$ReleaseBranch" | Select-String -Pattern '^Co-authored-by:').Count
        if ($co) { Stop-Chain "goldfish：有 $co 行 Co-authored-by" }
        $from = if ($prevHead) { $prevHead } else { $s.base }
        $big = @(& $GitExe -C $r rev-list --objects $ReleaseBranch "^$from" | & $GitExe -C $r cat-file --batch-check='%(objecttype) %(objectsize) %(rest)' |
                Where-Object { $_ -like 'blob *' } | ForEach-Object { $t, $z, $p = $_ -split ' ', 3; if ([int64]$z -gt 100MB) { $p } })
        if ($big) { Stop-Chain "goldfish：有超过 GitHub 上限（100 MB）的文件：$($big -join '、')" }
        $authors = @(Invoke-Git $r log --format='%an' "$($s.base)..$ReleaseBranch" | Sort-Object -Unique)
        $headSha = "$(Invoke-Git $r rev-parse $ReleaseBranch)".Trim()
        Note "goldfish：$ReleaseBranch = $($headSha.Substring(0, 12))，v$Version；逐提交的树一致；作者 $($authors.Count) 种"
        $entry = [ordered]@{ Name = 'goldfish'; Repo = 'ModAVD/ModAVDGoldfish'; Dir = $dir; Head = $headSha; Prev = $prevHead }
        if (-not $prevHead) { $entry.New = $true }
        $sources += , $entry
    }
    $sources
}

# Next 依赖：先核公开基线，逐提交核对构建树后再更新分支和标签。
function Invoke-ReplayNextQemu([bool]$FirstNext) {
    Invoke-ReplayNextDependency $FirstNext 'qemu' 'third_party/qemu' 'qemu11' 'ModAVD/ModAVDQemu' 'QEMU 11'
}

function Invoke-ReplayNextSources([bool]$FirstNext) {
    @(Invoke-ReplayNextGoldfish) + @(Invoke-ReplayNextQemu $FirstNext) + @(Invoke-ReplayNextGfxstream $FirstNext)
}

function Invoke-ReplayNextGfxstream([bool]$FirstNext) {
    Invoke-ReplayNextDependency $FirstNext 'gfxstream' 'hardware/google/gfxstream' 'gfxstream-next' 'ModAVD/ModAVDGfxstream' 'gfxstream' -Optional
}

function Invoke-ReplayNextDependency([bool]$FirstNext, [string]$Project, [string]$SourcePath, [string]$Name, [string]$PublishRepo, [string]$DisplayName, [switch]$Optional) {
    $prefix = "next/$Project"
    $declared = Get-Content -LiteralPath (Join-Path $Wt 'patches/series.json') -Raw -Encoding utf8 | ConvertFrom-Json
    $groups = @($declared | Where-Object { $_.dir -clike "$prefix/*" })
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
        if ($group.dir -cnotmatch "^${prefix}/[A-Za-z0-9][A-Za-z0-9_.-]*$" -or
            $group.dir.Contains('..') -or $group.repo -cne $SourcePath -or
            $q[0].path -cne $group.repo -or $group.base -cne $commit -or
            $group.tree -cnotmatch '^[0-9a-f]{40}$') {
            Stop-Chain "$prefix 与 $Project 的仓库、公开基线或最终树不匹配"
        }
    }
    & $GitExe -C $r cat-file -e "$commit^{commit}" 2>$null
    if ($LASTEXITCODE) { Stop-Chain "$r 里没有 $DisplayName 提交 $commit：先把上游这个提交取进本机仓库（git fetch）再跑" }
    $prevNextBranch = "next/release/$(Get-ReleaseVersionLine ($prevTag.Substring(1)))"
    $prevHead = ''
    if ($Optional -and -not $FirstNext) {
        $previous = @((Invoke-Git $Repository show "${prevTag}:patches/series.json") -join "`n" | ConvertFrom-Json)
        $FirstNext = -not @($previous | Where-Object { $_.dir -clike "$prefix/*" }).Count
    }
    if (-not $FirstNext) {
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
        if ($g.dir -cne $group.dir -or $g.base -cne $commit -or $g.tree -cne $group.tree -or
            $g.patches -ne $group.count -or $g.replayed -isnot [bool] -or -not $g.replayed -or
            $g.head -cnotmatch '^[0-9a-f]{40}$') { Stop-Chain "构建清单与 $($group.dir) 不匹配或没有有效的构建提交" }
        $patches = @(Get-ChildItem -LiteralPath (Get-PatchExport $group.dir) -Filter *.patch -File |
                     Sort-Object Name)
        if ($patches.Count -lt 1 -or $patches.Count -ne $group.count) {
            Stop-Chain "${DisplayName}：补丁数量和 $($group.dir) 不匹配"
        }
        # 构建和发布分别回放，提交号可能不同。核对时用构建清单的 head，不用导出补丁时的 head。
        $srcTree = Join-Path $NextSrc $group.repo
        Invoke-Git $srcTree merge-base --is-ancestor $commit $g.head | Out-Null
        $orig = @(Invoke-Git $srcTree log --reverse --format=%T "$commit..$($g.head)")
        # 照 goldfish：上一版已经发过同一个补丁目录（同一基线）时，从上一版的头接着打新增的补丁，
        # 新头才是上一版头的后代（发布脚本核「上一版远端分支是祖先」）。第一次、换目录或换基线才从基线打整组。
        $start = $commit; $skip = 0
        if ($prevHead) {
            $prevSeries = @((Invoke-Git $Repository show "${prevTag}:patches/series.json") -join "`n" | ConvertFrom-Json)
            $prevGroup = @($prevSeries | Where-Object { $_.dir -ceq $group.dir }) | Select-Object -First 1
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
        if ($ours.Count -ne $group.count -or $ours[-1] -cne $group.tree -or ($ours -join ',') -cne ($orig -join ',')) {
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
# 新引擎的组（next/ 开头）打包不导出：补丁本来就在这次发版 worktree 的 patches\ 下，series.json 和构建清单已经核对过它们
function Get-PatchExport([string]$dir) {
    if ($dir.StartsWith('next/', [StringComparison]::Ordinal)) {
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
    $text = (@($sources | Where-Object { $_.Dir -notlike 'next/*' -and $_.Dir -notlike 'window/*' -and -not ($prevSeries | Where-Object dir -eq $_.Dir) } | ForEach-Object {
                Get-ChildItem -LiteralPath (Get-PatchExport $_.Dir) -Filter *.patch | ForEach-Object { [IO.File]::ReadAllText($_.FullName) } }) -join "`n")
    # 窗口补丁组里有经典引擎和以前的窗口组已经发过的同一批提交：只看那些都没有的补丁。按 git patch-id 比（只看改动、
    # 不看序号和顺序），两版之间窗口提交重排、rebase 过也不会漏看或多看（ModAVD#667 审查 P3-5）
    $windowNew = @($sources | Where-Object { $_.Dir -like 'window/*' -and -not ($prevSeries | Where-Object dir -eq $_.Dir) })
    $logSeries = @(if ($windowNew) { Get-Content -LiteralPath (Join-Path $Output 'logs\patch-series.json') -Raw -Encoding utf8 | ConvertFrom-Json })
    foreach ($s in $windowNew) {
        $repoOf = ($logSeries | Where-Object dir -eq $s.Dir | Select-Object -First 1).repo
        $known = @{}
        $olderDirs = @(@($logSeries | Where-Object { $_.repo -eq $repoOf -and $_.dir -notlike 'window/*' -and $_.dir -notlike 'next/*' } | ForEach-Object dir) +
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
    foreach ($s in @($sources | Where-Object { $_.Dir -like 'next/*' })) {
        $prev = $prevSeries | Where-Object dir -eq $s.Dir | Select-Object -First 1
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
    $a += @($Explicit | ForEach-Object { "--keep-incoming=$_" })
    # The plan is machine-readable stdout. Let Python's stderr reach the console separately.
    $plan = (& $Python -B -I -X utf8 $wtTool @a) -join [Environment]::NewLine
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

# 逐页取完整的文件名（改名的两端都算），交给汇总更新说明用的同一套组包规则判断。
function Get-IncomingPr([string]$repo, [int]$num) {
    $paths = Invoke-GhRead api "repos/$repo/pulls/$num/files" --paginate --jq '[.[] | .filename, (.previous_filename // empty)] | @json'
    $opts = @($KeepIncoming | ForEach-Object { "--keep-incoming=$_" })
    $result = $paths | & $Python -I -X utf8 $wtTool incoming-pr @opts
    if ($LASTEXITCODE) { Stop-Chain "判断 $repo#$num 是否留在 incoming/ 时出错" }
    $pr = $result | ConvertFrom-Json
    $refs = @(if ($pr.topics) {
        Get-IncomingIssueRefs (Get-GhJson pr view $num --repo $repo --json body).body
    })
    @{ topics = $pr.topics; only_notes = $pr.only_notes; refs = $refs }
}

# 发版工具自己的功能 PR 也可能以「发版」开头。只认发版来源分支（含旧版 rel/）和它对应的目标版本线。
function Get-IssuePr([string]$repo, [int]$num) {
    $incoming = $KeepIncoming -and $repo -eq "$Org/ModAVD"
    $fields = if ($incoming) { 'headRefName,baseRefName' } else { 'headRefName,baseRefName,files' }
    $pr = Get-GhJson pr view $num --repo $repo --json $fields
    if (-not $pr.headRefName -or -not $pr.baseRefName) { Stop-Chain "查不到 $repo#$num 的来源或目标分支" }
    if ($pr.baseRefName -cmatch '^release/(\d+\.\d+)$') {
        $v = [regex]::Escape($Matches[1]) + '\.\d+'
        if ($pr.headRefName -cmatch "^(rel/$v(-prep)?|release-prep/$v|release-files/$v(-\d+)?)$") { return }
    }
    # 只加 changelog.d 说明文件的 PR（比如给模拟器源码补丁补的更新说明）不算修它的。
    if ($incoming) { return Get-IncomingPr $repo $num }
    $code = @($pr.files | Where-Object { -not $_.path.StartsWith('changelog.d/', [StringComparison]::Ordinal) })
    if ($code.Count) { return @{ topics = @(); only_notes = $false } }
}

# 这一版关的 issue：带 0-pending-release 的（或 -IssueNumbers），逐个从时间线找修它的、已合的 PR（ModAVD 和组件仓库，去掉发版 PR），
# 找不到就在新补丁目录的提交说明里找「ModAVD/ModAVD#N」（模拟器源码补丁没有 PR）；-IssuesFile 里写了的按它的
function Find-Issues([object[]]$sources) {
    # 参数是 [string[]]，转成数再比（$override 的键是数）
    $nums = @(if ($IssueNumbers.Count) { $IssueNumbers | ForEach-Object { [int]$_ } } else { @(Get-GhJson issue list --repo "$Org/ModAVD" --label 0-pending-release --state open --limit 300 --json number | ForEach-Object number) })
    $override = @{}
    if ($IssuesFile) { foreach ($e in @((Import-PowerShellDataFile -LiteralPath $IssuesFile).Issues)) { $override[[int]$e.Issue] = $e } }
    foreach ($n in $override.Keys) { if ($n -notin $nums) { $nums += $n } }
    if ($override.Count) { Note "按 $IssuesFile 的：$(($override.Keys | Sort-Object | ForEach-Object { "#$_" }) -join '、')" }
    $prevSeries = @((Invoke-Git $Repository show "${prevTag}:patches/series.json") -join "`n" | ConvertFrom-Json)
    $patchText = Get-IssuePatchText $sources $prevSeries
    $repos = @('ModAVD', 'ModAVDManager', 'ModAVDExtras', 'ModAVDHostIME', 'ModAVDKernelSU')
    $prFiles = @{}
    $out = @(); $missing = @()
    # gh 给的号是 Int64，$override 的键是 Int32：ContainsKey 按类型比，先都转成 [int]
    foreach ($n in @($nums | ForEach-Object { [int]$_ } | Sort-Object -Unique)) {
        if ($override.ContainsKey($n)) { $out += , $override[$n]; Note "#$n：按 $IssuesFile"; continue }
        $issue = Get-GhJson issue view $n --repo "$Org/ModAVD" --json 'state,title'
        $kind = if ($issue.state -eq 'CLOSED') { 'comment' } else { 'close' }
        $jq = '.[] | select(.event == "cross-referenced" and .source.issue.pull_request.merged_at != null) | "\(.source.issue.repository.full_name)#\(.source.issue.number)"'
        $kept = @()
        $prs = @(Invoke-GhRead api "repos/$Org/ModAVD/issues/$n/timeline" --paginate --jq $jq | ForEach-Object {
                $ref = $_
                $repo, $num = $ref -split '#'
                $short = $repo.Substring($repo.IndexOf('/') + 1)
                if ($repo.StartsWith("$Org/") -and $short -in $repos) {
                    if (-not $prFiles.ContainsKey($ref)) { $prFiles[$ref] = Get-IssuePr $repo $num }
                    $pr = $prFiles[$ref]
                    if ($pr -and $pr.topics) {
                        if ($n -in $pr.refs) { $kept += $pr.topics }
                    } elseif ($pr -and -not $pr.only_notes) { "$short#$num" }
                }
            } | Sort-Object -Unique)
        # 只发了一部分也不能关：必要补丁的 hold 优先于其它仓库已发的 PR；显式 -IssuesFile 已在循环开头处理。
        if ($kept) {
            $topics = ($kept | Sort-Object -Unique | ForEach-Object { "incoming/$_" }) -join '、'
            $reason = "修复所需的补丁还留在 $topics，未随 ModAVD $Version 发布，等对应引擎重编后再关。"
            # hold：不评论、留着 0-pending-release，下一版再核（keep 会去掉标签，下一版就扫不到了）
            $out += , @{ Issue = $n; Prs = @(); Kind = 'hold'; Note = $reason }
            Note "#$n（hold）：$reason"; continue
        }
        if ($prs) { $out += , @{ Issue = $n; Prs = $prs; Kind = $kind; Note = '' }; Note "#$n：$($prs -join '、')（$kind）"; continue }
        if ($patchText -match "ModAVD/ModAVD#$n(?!\d)") {
            $out += , @{ Issue = $n; Prs = @(); Kind = $kind; Note = "修改是模拟器源码补丁（没有 PR），随 $Version 重编的模拟器一起发。" }
            Note "#$n：模拟器源码补丁（$kind）"; continue
        }
        $missing += "#$n $($issue.title)"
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
    $pr = $State.pr
    # 发布清单只能记一个 ModAVDKernelSU 版本。只有新引擎重发时，不能把它漏掉。
    $ksuVersion = $own.kernelsu.version
    if ($own.kernelsu_next_module -and ($ksuVersion -notmatch '^\d+\.\d+\.\d+$' -or
        [version]$own.kernelsu_next_module.version -gt [version]$ksuVersion)) {
        $ksuVersion = $own.kernelsu_next_module.version
    }
    $lines = @('@{',
        "    # ModAVD $Version 的发布清单：tools\pubrel\release-chain.ps1 生成（$((Get-Date).ToString('yyyy-MM-dd HH:mm'))），再跑会重写",
        "    Version = $(Q $Version)",
        "    ReleasePr = $(if ($pr -and $pr.number) { $pr.number } else { 0 }); ReviewedHead = $(Q $(if ($pr -and $State.reviewed -and $State.reviewed -eq $pr.head) { $State.reviewed } else { '' })); Output = $(Q $Output)",
        "    SeriesFallback = $(Q (Join-Path $Output 'patches\series.json'))",
        "    SrcRoot = $(Q $SrcRoot)",
        "    PrevBranch = $(Q $PrevBranch)",
        "    Manager = $(Q $own.manager.version)",
        "    Components = @{ extras = $(Q $own.extras.version); ime = $(Q $own.ime.version); kernelsu = $(Q $ksuVersion) }")
    if ($SkipExtrasAsset.Count) { $lines += "    SkipAssets = @{ extras = @($(($SkipExtrasAsset | ForEach-Object { Q $_ }) -join ', ')) }" }
    $lines += '    Sources = @('
    foreach ($s in $sources) {
        $line = "        @{ Name = $(Q $s.Name); Repo = $(Q $s.Repo); Dir = $(Q $s.Dir); Head = $(Q $s.Head); Prev = $(Q $s.Prev)"
        if ($s.New) { $line += '; New = $true' }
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
        & $Python -I -X utf8 (Join-Path $Wt 'tools\pubrel\release_tools.py') sync-next-engine --repository $Wt --output $Output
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
    New-Item -ItemType Directory -Force (Join-Path $Wt 'release') | Out-Null
    foreach ($pair in @(@('release-notes.md', "$Version.md"), @('SHA256SUMS.txt', "$Version.SHA256SUMS.txt"), @('release-assets.json', "$Version.assets.json"),
            @('source\SHA256SUMS.txt', "$Version.sources.SHA256SUMS.txt"))) {
        Copy-Item -LiteralPath (Join-Path $Output $pair[0]) -Destination (Join-Path $Wt "release\$($pair[1])") -Force
    }
    & $PwshExe -NoProfile -File (Join-Path $Wt 'tools\pubrel\release-pr.ps1') -PlanFile $PlanPath -Repository $Wt -Python $Python
    if ($LASTEXITCODE) { Stop-Chain "release-pr.ps1 返回 $LASTEXITCODE" }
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
    @("新引擎 $($engine.version)（成品 SHA-256 ``$($engine.artifact.sha256)``）：QEMU 11 $source，gfxstream ``$gfxCommit``。")
}

# 发版 PR：推 release-prep/<版本> 到 fork（只快进），开进 release/<X>.<Y>；已经开着的只动 Reviewed-Head 那一行（正文里人写的回归不动）。
# Reviewed-Head 只在给了 -ReviewedHead、而且它就是现在的头时写；头变了，旧的标记作废
function Open-ReleasePr([object[]]$sources, [object[]]$issues) {
    $full = "$Org/ModAVD"; $fork = Get-Fork $Repository
    Fetch-ReleaseBranch $Repository
    if (-not (Try-Git $Repository rev-parse --verify --quiet "refs/remotes/upstream/$ReleaseBranch")) {
        $main = "$(Invoke-Git $Repository rev-parse refs/remotes/upstream/main)".Trim()
        Note "在 upstream main 头 $($main.Substring(0, 12)) 上建 $ReleaseBranch"
        Invoke-GhChange api "repos/$full/git/refs" -f "ref=refs/heads/$ReleaseBranch" -f "sha=$main" --jq .ref | Out-Null
    }
    $head = "$(Invoke-Git $Wt rev-parse HEAD)".Trim()
    if ($DryRun) { Note "（试跑，不推）$RelBranch = $head" }
    else {
        & $GitExe -C $Wt push -q origin "HEAD:refs/heads/$RelBranch"
        if ($LASTEXITCODE) { Stop-Chain "推 $RelBranch 到 fork 没成（只快进，不 --force）：fork 上这条分支和本地分叉了，看一眼" }
    }
    $pr = if ($DryRun) { $null } else { Find-Pr $full $RelBranch $ReleaseBranch $fork }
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
    if ($pr) {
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
        $sums = Parse-Sums ([IO.File]::ReadAllText((Join-Path $Output 'SHA256SUMS.txt'), $Utf8))
        $base = if (Try-Git $Repository rev-parse --verify --quiet "refs/remotes/upstream/$ReleaseBranch") { "refs/remotes/upstream/$ReleaseBranch" } else { 'refs/remotes/upstream/main' }
        $commits = @(Invoke-Git $Wt log --reverse --format='- %s' "$base..HEAD")
        $prevDirs = @((Invoke-Git $Repository show "${prevTag}:patches/series.json") -join "`n" | ConvertFrom-Json | ForEach-Object dir)
        $engineLine = if ($NextEngine) { Get-EngineSummaryLine $engine } else { @() }
        if ($own.kernelsu_next) {
            $ko = $own.kernelsu_next.files.'kernelsu.ko'
            $engineLine = @($engineLine) + "新引擎随包带 KernelSU $($own.kernelsu_next.version)，模块来自 [$($ko.repo) $($ko.tag)]($($ko.url))。"
        }
        $text = @("ModAVD $Version（构建 $BuildFull）。由 ``tools/pubrel/release-chain.ps1`` 生成；回归过了再合。", '',
            '## 这个 PR 里有什么', '') + $commits + @('', '## 组件', '',
            "管理器 $($own.manager.version)，截图库 $($own.extras.version)，输入法 $($own.ime.version)，经典引擎 KernelSU 模块 $($own.kernelsu.version)$(if ($own.community) { "；社区版 NuxtUI $($own.community.tag)" })$(if ($own.community_flutter) { "；社区版 FlutterUI $($own.community_flutter.tag)" })。",
            "应用列表桌面 [$($own.launcher.version)](https://github.com/ModAVD/ModAVDLauncher/tree/$($own.launcher.commit))，SHA-256 ``$($own.launcher.sha256)``。") + $engineLine + @('',
            '## 补丁目录', '') + @($sources | Where-Object { $_.Dir } | ForEach-Object { "- $($_.Name)：``$($_.Dir)``$(if ($_.Dir -in $prevDirs) { '（沿用）' } else { '（新）' })" }) + @('', '## 包', '') +
        @($sums.Keys | ForEach-Object { "- ``$_``：SHA-256 ``$($sums[$_])``" }) + @('', '## 这一版关的 issue', '',
            "发布时由 ``release/$Version.issues.json`` 核对后关：") + @($issues | ForEach-Object {
                "- ModAVD/ModAVD#$($_.Issue)（$($_.Kind)）：$(if (@($_.Prs).Count) { (@($_.Prs) | ForEach-Object { "ModAVD/$_" }) -join '、' } else { $_.Note })" }) +
        @('', '## 回归', '', '（回归后补；回归过了用 `-ReviewedHead <这个 PR 的头>` 再跑一次发版链，才写 Reviewed-Head）', '')
        Write-Lf $body ($text -join "`n")
    }
    $rp = @('-NoProfile', '-File', (Join-Path $Wt 'tools\pubrel\release-pr.ps1'), '-PlanFile', $PlanPath, '-Repository', $Wt, '-Python', $Python)
    if ($reviewed) { $rp += @('-BodyFile', $body) }
    & $PwshExe @rp
    if ($LASTEXITCODE) { Stop-Chain "release-pr.ps1 返回 $LASTEXITCODE" }
    if (Invoke-Git $Wt status --porcelain) { Stop-Chain "release-pr.ps1 改了 $Wt 里的 issues.json：先把它提交进发版分支（或还原）再重跑；不处理的话第 4 步会先停下" }
    Test-Privacy @($body)
    if ($pr) {
        Invoke-GhChange pr edit $pr.number --repo $full --body-file $body | Out-Null
        Ok "发版 PR $($pr.url)：$(if ($reviewed) { "Reviewed-Head $($head.Substring(0, 12))" } else { '还没标回归（没有 Reviewed-Head）' })"
    } else {
        Invoke-GhChange pr create --repo $full --base $ReleaseBranch --head "${fork}:$RelBranch" --title "发版：ModAVD $Version" --body-file $body --label enhancement | Out-Null
        if (-not $DryRun) {
            $pr = Find-Pr $full $RelBranch $ReleaseBranch $fork
            $State.pr = @{ number = [int]$pr.number; head = $head }; Save-State
            Write-Plan $sources $issues
            Ok "发版 PR $($pr.url)"
        } else { Note "正文 $body" }
    }
}

try {
    # ================= 0. 预检（不是阶段，每次都跑，-DryRun 也跑；纯本机，不联网）：新桌面的 APK、源码克隆、固定的提交和校验和缺了或不符，
    # 在 fetch 和改组件版本号之前就停，不等做完四个阶段才在 package 停下
    Step '0. 预检：新引擎参数、应用列表桌面'
    # 新引擎的两个参数必须成对，给了的路径要存在：只给一个或路径不在时，不能当成「不带新引擎」继续，
    # 否则指纹和沿用旧包的判断都会把它当成没给
    if ([bool]$NextEngine -ne [bool]$NextEngineManifest) {
        Stop-Chain '-NextEngine 和 -NextEngineManifest 要一起给：成品 ZIP 和它的 build-next-manifest.json'
    }
    foreach ($pair in @(@('NextEngine', $NextEngine), @('NextEngineManifest', $NextEngineManifest))) {
        if ($pair[1] -and -not (Test-Path -LiteralPath $pair[1] -PathType Leaf)) { Stop-Chain "$($pair[0]) 指的文件不存在：$($pair[1])" }
    }
    if ([bool]$WindowArchive -ne [bool]$WindowManifest) { Stop-Chain '-WindowArchive and -WindowManifest go together' }
    if ($WindowArchive) {
        if (-not $NextEngine) { Stop-Chain '-WindowArchive requires -NextEngine and -NextEngineManifest' }
        try { Assert-WindowOutputInputs $Output $WindowArchive $WindowManifest $WindowSource }
        catch { Stop-Chain $_.Exception.Message }
        foreach ($path in @($WindowArchive, $WindowManifest)) {
            if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { Stop-Chain "Window input does not exist: $path" }
        }
    }
    try { $bridgePair = @(Resolve-NextBridgePair $NextEngine $NextBridgeSo $NextGateSo -NoNextBridge:$NoNextBridge) }
    catch { Stop-Chain $_.Exception.Message }
    foreach ($file in $bridgePair) {
        if (Test-Inside $file @($Output)) { Stop-Chain "新引擎执行桥输入不能放在发版输出目录里：$file" }
    }
    if ($KernelsuNextDir) {
        if (-not $NextEngine) { Stop-Chain '-KernelsuNextDir 只和 -NextEngine 一起用' }
        # 这里还没有选定管理器 ZIP，只检查两种清单都要的三件；打包前按选定清单核齐。
        foreach ($name in 'ksuinit', 'ksud', 'kernelsu.ko') {
            if (-not (Test-Path -LiteralPath (Join-Path $KernelsuNextDir $name) -PathType Leaf)) { Stop-Chain "-KernelsuNextDir 缺少 $name" }
        }
    }
    if ($NextEngine) {
        if (-not $NextSrc) { $NextSrc = Use-Local NextSrc $null '-NextSrc' -Optional }
        if (-not $NextSrc) { Stop-Chain '带新引擎时要有 NextSrc（本机配置，见 tools\local.example.psd1）：新引擎的源码树和回放仓库都在它下面' }
        if (-not (Test-Path -LiteralPath $NextSrc -PathType Container)) { Stop-Chain "NextSrc 指的目录不存在：$NextSrc" }
    }
    $wtTool = Join-Path $Wt 'tools\pubrel\release_tools.py'
    $verifiedWindowHead = ''
    if ($WindowArchive) {
        # The startup checker also guards canonical output paths, even when the
        # release worktree predates that protection. Never execute its helpers until verified.
        Confirm-WindowRegistration $Tool $Output
        if (-not $NoFetch) { Fetch-Upstream $Repository -WithReleaseBranch }
        $verifiedWindowHead = Confirm-WindowReleaseWorktree
        Ok "独立窗口锁已用实际发版 worktree 核验（$($verifiedWindowHead.Substring(0,12))）"
        $launcherPin = Get-LauncherPin $wtTool
    } else {
        $launcherPin = Get-LauncherPin $(if (Test-Path -LiteralPath $wtTool -PathType Leaf) { $wtTool } else { $Tool })
    }
    Ok "应用列表桌面 $($launcherPin.version)（$($launcherPin.commit.Substring(0, 12))）：APK、源码提交、校验和都对得上"
    Fetch-All -ComponentsOnly:([bool]$WindowArchive)
    # fetch 可能新建、更新或移除发版分支。改组件之前，核对实际会用的基线。
    if ($KeepIncoming -and -not $NoFetch) { Assert-IncomingTools }
    if ($NoNextBridge) { Assert-NoNextBridgeTools }
    $guardArgs = @(if ($NextEngineManifest) { '--next-engine-manifest', $NextEngineManifest })
    $prevTag = Invoke-Tool release-version-check --repository $Repository --build $Build --version $Version "--minor-reason=$MinorReason" "--major-reason=$MajorReason" @guardArgs
    $PrevBranch = "release/$(Get-ReleaseVersionLine ($prevTag.Substring(1)))"
    Note "上一版 $prevTag（源码仓库的上一版分支 $PrevBranch）"
    # 上一版有没有带过新引擎：决定 QEMU 11 的清单是第一次发还是接着上一版的分支（只在带新引擎时才看）
    $FirstNext = $true
    if ($NextEngine) {
        $FirstNext = -not (Test-NextEngineShipped)
        Note $(if ($FirstNext) { '这一版第一次带新引擎' } else { "上一版 $prevTag 已经带过新引擎" })
    }

    # ================= 1. components
    $script:CurrentStage = 'components'
    Step '1. 组件改版本号、开 PR（chain-components.ps1）'
    Invoke-Components $PSScriptRoot
    Done 'components'
    if ($Until -eq 'components') { return }

    # ================= 2. merge-prep
    $script:CurrentStage = 'merge-prep'
    Step '2. 合组件改版本号的 PR'
    foreach ($k in $Components.Keys) {
        $c = $Components[$k]
        $pr = Find-Pr "$Org/$($c.Name)" "release-prep/$Version" $ReleaseBranch (Get-Fork $c.Repo)
        if (-not $pr) { Note "$($c.Name)：没有 release-prep/$Version 的 PR（这一版沿用，或者早就合了）"; continue }
        Merge-Pr "$Org/$($c.Name)" $pr.number
    }
    if (-not $DryRun) { Fetch-All }
    Done 'merge-prep'
    if ($Until -eq 'merge-prep') { return }

    # ================= 3. artifacts
    $script:CurrentStage = 'artifacts'
    Step '3. 组件产物和校验表'
    if (-not $State.artifacts) { $State.artifacts = @{} }
    $rebuilt = Get-Rebuilt
    if (-not $rebuilt.Count) { Note '没有组件这一版重发（都沿用）' }
    foreach ($k in $rebuilt.Keys) {
        $c = $Components[$k]; $full = "$Org/$($c.Name)"
        for ($round = 1; ; $round++) {
            $head = $rebuilt[$k]
            # 沿用上次的产物：同一个提交，或者之后只改了 release/ 下的文件（校验表、发布说明）
            $prev = $State.artifacts[$k]
            $reuse = $false
            if ($prev -and $prev.files -and @($prev.files.Values | Where-Object { -not (Test-Path -LiteralPath $_.path) -or (Sha $_.path) -ne $_.sha256 }).Count -eq 0) {
                if ($prev.commit -eq $head) { $reuse = $true }
                elseif (Test-Ancestor $c.Repo $prev.commit $head) {
                    $changed = @(Invoke-Git $c.Repo diff --name-only "$($prev.commit)..$head")
                    $reuse = -not @($changed | Where-Object { $_ -notlike 'release/*' }).Count
                }
            }
            if ($reuse) {
                Ok "$($c.Name)：沿用 $($prev.commit.Substring(0, 12)) 的产物（之后只改了 release/）"
                $art = $prev
            } else {
                $art = switch ($k) { 'manager' { Build-Manager $head } 'extras' { Get-ExtrasCi $head } 'ime' { Sign-Ime $head } }
                $State.artifacts[$k] = $art; Save-State
            }
            $want = Sums-Text $art.sums
            $have = (Try-Git $c.Repo cat-file blob "${head}:release/$Version.SHA256SUMS.txt") -join "`n"
            if ($have) { $have += "`n" }
            if ($have -eq $want) { Ok "$($c.Name)：发版分支头 $($head.Substring(0, 12)) 的 release/$Version.SHA256SUMS.txt 和这次的产物一致"; break }
            if ($round -gt 1) { Stop-Chain "$($c.Name)：合了校验表的 PR，发版分支头上的校验表还是和产物对不上" }
            if ($have) { Warn "$($c.Name)：发版分支头上的校验表和这次的产物不同，开 PR 换掉`n$have---`n$want" }
            Publish-ComponentFiles $k $head $art
            if ($DryRun) { break }
            Fetch-All
            $rebuilt = Get-Rebuilt
            if (-not $rebuilt.Contains($k)) { Stop-Chain "$($c.Name) 的 upstream/$ReleaseBranch 不是 $Version 了" }
        }
    }
    Done 'artifacts'
    if ($Until -eq 'artifacts') { return }

    # ================= 4. changelog
    $script:CurrentStage = 'changelog'
    Step "4. ModAVD 发版 worktree $Wt（$RelBranch）、汇总更新内容"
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
    if ($NextOnly) { $KeepIncoming = @(Resolve-NextOnlyIncomingHolds $KeepIncoming) }
    $ccl = @('-NoProfile', '-File', (Join-Path $Wt 'tools\pubrel\collect-changelog.ps1'), '-Build', $Build, '-Version', $Version, '-Repository', $Wt,
        '-ManagerRepo', $ManagerRepo, '-ExtrasRepo', $ExtrasRepo, '-ImeRepo', $ImeRepo, '-KernelsuRepo', $KernelsuRepo, '-Python', $Python)
    foreach ($n in $Note) { $ccl += @('-Note', $n) }
    foreach ($n in $NoteEn) { $ccl += @('-NoteEn', $n) }
    if ($MinAutoMas) { $ccl += @('-MinAutoMas', $MinAutoMas) }
    if ($MinUpdater) { $ccl += @('-MinUpdater', $MinUpdater) }
    if ($NextOnly) { $ccl += '-NextOnly' }
    if ($KeepIncoming) {
        Assert-IncomingTools  # worktree 可能刚并入了更新的发版分支
        $ccl += @('-KeepIncoming', ($KeepIncoming -join ','))
    }
    if ($NoNextBridge) { $ccl += '-NoNextBridge' }
    # 逗号连成一个实参：pwsh -File 把分开的几个当成位置参数，-Hold 只收到第一个（0.54.0）
    if ($Hold.Count) { $ccl += @('-Hold', ($Hold -join ',')) }
    if ($Unhold.Count) { $ccl += @('-Unhold', ($Unhold -join ',')) }
    & $PwshExe @ccl 2>&1 | Tee-Object -FilePath (Join-Path $WorkRoot 'logs\collect-changelog.log')
    if ($LASTEXITCODE) { Stop-Chain "collect-changelog.ps1 返回 $LASTEXITCODE（说明文件不合格就改那个文件再跑）" }
    $imeNote = ''
    $rebuilt = Get-Rebuilt
    if ($rebuilt.Contains('ime')) {
        $apk = $State.artifacts.ime.files['modavd-ime.apk']
        $pin = Join-Path $Wt 'tools\pubrel\config\components.SHA256SUMS.txt'
        $text = [IO.File]::ReadAllText($pin, $Utf8)
        $new = [regex]::Replace($text, '(?m)^[0-9a-f]{64}(  components/modavd-ime\.apk)', "$($apk.sha256)`$1")
        if ($new -eq $text -and $text -notmatch "(?m)^$($apk.sha256)  components/modavd-ime\.apk") { Stop-Chain "$pin 里没有 components/modavd-ime.apk 这一行" }
        if ($new -ne $text) { [IO.File]::WriteAllText($pin, $new, $Utf8); $imeNote = "，输入法换成 $Version 的 APK" }
    }
    Invoke-Git $Wt add -A '--' tools/pubrel/config | Out-Null
    # 比较文件名、模式和完整对象号。暂存的 incoming/ 删除不能混进这次提交。
    $diffArgs = @('--raw', '--no-abbrev', '--no-renames')
    $expected = @(Invoke-Git $Wt diff --cached @diffArgs $beforeNotes '--' tools/pubrel/config)
    if ($expected) {
        if ($expected -cnotmatch '\ttools/pubrel/config/(changelog(-held)?\.json|components\.SHA256SUMS\.txt)$') {
            Stop-Chain "$Wt 汇总时有预期以外的配置改动，核对后再跑"
        }
        Invoke-Git $Wt commit -q -m "发版准备：$Version 更新内容汇总$imeNote" '--' tools/pubrel/config | Out-Null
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
        Ok "提交 $(Invoke-Git $Wt rev-parse --short=12 HEAD)：发版准备：$Version 更新内容汇总$imeNote"
    } else { Ok '更新内容和钉值都没变' }
    Done 'changelog'
    if ($Until -eq 'changelog') { return }

    # ================= 5. package
    $script:CurrentStage = 'package'
    Step '5. 打包（release.ps1）'
    $files = Get-PackageFiles
    if ($CommunityFlutter -and [version]$Version -ge [version]'0.53.0') {
        $files.Flutter = & (Join-Path $Wt 'tools\pubrel\select-flutter.ps1') -Source $CommunityFlutter -Python $Python -Root $ArtifactRoot
    }
    # 只解析一次，离线目录和自动取件都只将这份清单上的文件计入指纹。
    $ksuProfile = $null
    if ($NextEngine) {
        $ksuInfo = Get-KernelsuNextInfo $files.Manager
        $ksuProfile = $ksuInfo.profile
        if (-not $KernelsuNextDir) { $KernelsuNextDir = Get-KernelsuNextDir $ksuInfo }
    }
    $fp = Get-PackageFingerprint $files $ksuProfile
    $pk = $State.stages['package']
    $have = Test-PackageReuse $pk $fp
    if ($have) { Ok "输入没变（指纹 $($fp.hash.Substring(0, 12))），沿用 $Output" }
    else {
        if ($pk -and $pk.data -and $pk.data.inputs -and $pk.data.fingerprint -ne $fp.hash) {
            $old = $pk.data.inputs
            $diff = @($fp.inputs.Keys | Where-Object { "$($old[$_])" -cne "$($fp.inputs[$_])" })
            Note "输入变了，重打：$($diff -join '、')"
        }
        Invoke-Package $files
        $filling = [bool]$pk.data.filling
        $key = Get-PackageWorktreeKey $filling
        if ($null -eq $key) { Stop-Chain "$Wt 有打包产物以外的改动，核对后再跑" }
        Done 'package' @{ fingerprint = $fp.hash; inputs = $fp.inputs; output = $Output; worktree = $key; filling = $filling }
    }
    Check-PackageOwn
    if ($have -and ($NextEngine -or $files.Flutter)) {
        # 沿用时没有跑 release.ps1 的第 3 步，仍须复核包内 KernelSU、FlutterUI 和许可证。
        & $Python -I -X utf8 (Join-Path $Wt 'tools\pubrel\release_tools.py') verify-zip --output $Output
        if ($LASTEXITCODE) { Stop-Chain '沿用的整包未通过 verify-zip' }
    }
    if ($Until -eq 'package') { return }

    # ================= 6. replay
    $script:CurrentStage = 'replay'
    Step "6. 源码仓库本地回放（$SrcRoot，不推）"
    $sources = @(if (-not $NextOnly) { @(Invoke-Replay) + @(Invoke-ReplayWindow) })
    if ($NextEngine) {
        $sources = @($sources) + @(Invoke-ReplayNextSources $FirstNext)
    }
    Done 'replay' @{ sources = $sources }
    if ($Until -eq 'replay') { return }

    # ================= 7. issues
    $script:CurrentStage = 'issues'
    Step '7. 这一版关的 issue、发布清单'
    $issues = Find-Issues $sources
    Write-Plan $sources $issues
    Ok "发布清单 $PlanPath（$(@($issues).Count) 个 issue）"
    Done 'issues'
    if ($Until -eq 'issues') { return }

    # ================= 8. release-commit
    $script:CurrentStage = 'release-commit'
    Step '8. 发版提交'
    Write-ReleaseCommits
    Done 'release-commit'
    if ($Until -eq 'release-commit') { return }

    # ================= 9. pr
    $script:CurrentStage = 'pr'
    Step '9. 发版 PR'
    Open-ReleasePr $sources $issues
    Done 'pr'
    Write-Host ''
    if ($State.reviewed -and $State.reviewed -eq $State.pr.head -and $State.pr.merged) {
        Write-Host "做完了，回归已标在 $($State.reviewed.Substring(0, 12))，发版 PR 已经合了。接下来：publish-release.ps1 -PlanFile $PlanPath" -ForegroundColor Green
    } elseif ($State.reviewed -and $State.reviewed -eq $State.pr.head) {
        Write-Host "做完了，回归已标在 $($State.reviewed.Substring(0, 12))。接下来：合发版 PR → publish-release.ps1 -PlanFile $PlanPath" -ForegroundColor Green
    } else {
        Write-Host "做完了。接下来：发版回归（测 $Output 里的包，PR 头 $($State.pr.head)）→ 回归过了加 -ReviewedHead $($State.pr.head) 再跑一次 → 合发版 PR → publish-release.ps1 -PlanFile $PlanPath" -ForegroundColor Green
    }
} finally {
    Stop-Transcript | Out-Null
}
