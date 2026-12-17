#requires -Version 7.0
# 冻结时把各组件的版本号挪到这一版（ModAVD#341，维护者 11-30：「版本号不是发版脚本自己加吗」）。
# 管理器、截图库、宿主输入法、KernelSU 模块：上次发布以后 upstream/main 有新提交的，这一版重新发，版本号取这一版整包的版本；
# 没有新提交的沿用上一版，不动。整包版本不用手填：模拟器重编了（0.54 起是新引擎这一版重编，-EngineRebuilt；经典引擎 -Build 和上一版
# 不同也算）或给了 -MinorReason 进第二位 0.(N+1).0，否则（只换窗口程序、管理器、组件）进第三位
# 0.N.(P+1)（release_tools.py next-version；-Version 只用来覆盖）。模拟器本体要不要重编由人定，不在这里。
#
# 要重发的组件（不带 -Apply 只打印，什么都不改）：
#   - 管理器、截图库、输入法：组件仓库 upstream 的 release/<X>.<Y> 没有就在 main 头上建；落后 main 时不快进（release/* 只能经 PR 改），由下面改版本号的 PR 带上 main 的新提交、用合并提交合；
#     在 <WorkRoot>\<仓库> 开 worktree（分支 release-prep/<版本>，从 main 头），改版本号（管理器 internal/buildinfo/buildinfo.go，
#     截图库 CMakeLists.txt，输入法 ime/AndroidManifest.xml 的 versionName 0.N.P、versionCode N*100+P），提交，推到 fork，
#     开 PR 进 release/<X>.<Y>（标签 enhancement，正文 Refs ModAVD/ModAVD#341）。
#   - KernelSU 模块：只有 main。main 的 targets.json 钉了值（上机验证过）才重发：tag v<版本> 由 publish-release.ps1 打在
#     main 头上（release.yml 出草稿）；管理器这一版的发版分支上 internal/kernelsu/profile.go 的钉值（下载地址、大小、SHA-256）
#     由这里一起改，所以 KernelSU 换了模块，管理器也跟着重发。钉值还是 null 的新提交只报出来，沿用上一版。
#   - release/<X>.<Y> 上已经是这一版版本号的（上次跑过、PR 已合）跳过；分支有 main 上没有的提交、版本号又不对的停下，人工处理。
# 改版本号的提交里，组件带的共享脚本（scripts/privacy.py、repo_checks.py、test_repo_checks.py）照 ModAVD upstream/main 逐字节同步。
# 改完版本号以后的事（合 PR、管理器本机编、截图库取 CI 产物、输入法本机签名、校验表和发布说明、汇总、打包、开发版 PR）
# 由 release-chain.ps1 接着做，它第一步就调本脚本（ModAVD#354）。
#   pwsh -NoProfile -File tools\pubrel\chain-components.ps1 -Build 0.45 [-Apply] [-Yes] [-Version X.Y.Z] [-WorkRoot <目录>] [-NoFetch]
[CmdletBinding()]
param(
    # this release's emulator build, as release.ps1 -Build (0.N); with -Version not needed
    [string]$Build,
    [ValidatePattern('^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$')][string]$Version,
    [string]$ManagerRepo,
    [string]$ExtrasRepo,
    [string]$ImeRepo,
    [string]$KernelsuRepo,
    # ModAVDLauncher checkout (optional here: only the read-only desktop row of the table uses it)
    [string]$LauncherRepo,
    # ModAVD checkout whose release tags and config\changelog.json give the previous release (default: this one)
    [string]$Repository,
    # where the release-prep worktrees go; default <TempRoot>\chain-<version>
    [string]$WorkRoot,
    [switch]$Apply,
    [switch]$Yes,
    [switch]$NoFetch,
    [string]$Python,
    [string]$MinorReason = '',
    # 新引擎这一版要重编（build-next.ps1 -Version 这一版）：版本号进第二位
    [switch]$EngineRebuilt
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
. (Join-Path $PSScriptRoot '..\local.ps1')
$ManagerRepo = Use-Local ManagerRepo $ManagerRepo '-ManagerRepo'
$ExtrasRepo = Use-Local ExtrasRepo $ExtrasRepo '-ExtrasRepo'
$ImeRepo = Use-Local ImeRepo $ImeRepo '-ImeRepo'
$KernelsuRepo = Use-Local KernelsuRepo $KernelsuRepo '-KernelsuRepo'
$LauncherRepo = Use-Local LauncherRepo $LauncherRepo '-LauncherRepo' -Optional
if (-not $Repository) { $Repository = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path }
if (-not $Python) { $Python = $env:MODAVD_PYTHON }
if (-not $Python) { $Python = Use-Local Python $null '-Python' -Optional }
if (-not $Python) { $Python = (Get-Command python.exe -ErrorAction SilentlyContinue).Source }
if (-not $Python) { throw '找不到 Python 3.12：给 -Python，或者设 MODAVD_PYTHON、本机配置 Python' }
$tool = Join-Path $PSScriptRoot 'release_tools.py'
function Invoke-Tool { & $Python -I -X utf8 $tool @args; if ($LASTEXITCODE) { throw "release_tools.py $($args[0]) 返回 $LASTEXITCODE" } }
# 外部程序：变量名、函数名都不和 git、gh 撞（PowerShell 不分大小写）
$GitExe = (Get-Command git -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$GhExe = (Get-Command gh -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source
function Invoke-Git([string]$dir) { $o = & $GitExe -C $dir @args; if ($LASTEXITCODE) { throw "git -C $dir $($args -join ' ') 返回 $LASTEXITCODE" }; $o }

if (-not $Version) {
    if (-not $Build) { throw '给 -Build（这一版的模拟器构建号，同 release.ps1），或者直接给 -Version' }
    $Version = Invoke-Tool next-version --build $Build --repository $Repository "--minor-reason=$MinorReason" @(if ($EngineRebuilt) { '--engine-rebuilt' }) | Select-Object -Last 1
    if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw "算不出版本号：$Version" }
    Write-Host "这一版：$Version（按上一版和 -Build $Build 算的；要别的就给 -Version）"
}
$releaseBranch = 'release/' + (($Version -split '\.')[0..1] -join '.')
$prepBranch = "release-prep/$Version"
if (-not $WorkRoot) { $WorkRoot = Join-Path (Use-Local TempRoot $null '-WorkRoot') "chain-$Version" }
$repos = [ordered]@{ manager = $ManagerRepo; extras = $ExtrasRepo; ime = $ImeRepo; kernelsu = $KernelsuRepo }

if (-not $NoFetch) {
    foreach ($r in $repos.Values) { Invoke-Git $r fetch -q upstream --tags --prune | Out-Null }
    # 共享脚本（chain-sync）取 ModAVD 的 upstream/main
    Invoke-Git $Repository fetch -q upstream main | Out-Null
}
$planFile = Join-Path ([IO.Path]::GetTempPath()) "chain-plan-$PID.json"
try {
    Invoke-Tool chain-plan --version $Version --release-branch $releaseBranch --manager-repo $ManagerRepo --extras-repo $ExtrasRepo `
        --ime-repo $ImeRepo --kernelsu-repo $KernelsuRepo --output $planFile | Out-Null
    $plan = @(Get-Content -LiteralPath $planFile -Raw -Encoding utf8 | ConvertFrom-Json)
} finally { Remove-Item -LiteralPath $planFile -Force -ErrorAction SilentlyContinue }

# ---- 版本表
$label = @{ manager = '管理器'; extras = '截图库'; ime = '宿主输入法'; kernelsu = 'KernelSU 模块' }
Write-Host "组件（这一版 $Version，发版分支 $releaseBranch）："
foreach ($c in $plan) {
    $what = switch ($c.action) {
        'reuse' { "沿用 $($c.since)" }
        'bump' { "重发 v$Version$(switch ($c.branch) { 'missing' { "（在 main 头上建 $releaseBranch）" } 'behind' { "（$releaseBranch 落后 main：改版本号的 PR 带上 main 的新提交，用合并提交合）" } default { '' } })" }
        'prepared' { "$releaseBranch 已经是 $Version，跳过" }
        'stop' { "停：$($c.why)" }
    }
    Write-Host ("  {0}：上次 {1}；main 上新提交 {2} 个 → {3}" -f $label[$c.key], $(if ($c.since) { $c.since } else { '没有' }), @($c.commits).Count, $what)
    if ($c.why -and $c.action -ne 'stop') { Write-Host "      $($c.why)" -ForegroundColor Yellow }
    foreach ($s in @($c.commits | Select-Object -First 10)) { Write-Host "      $s" -ForegroundColor Gray }
    if (@($c.commits).Count -gt 10) { Write-Host "      ……还有 $(@($c.commits).Count - 10) 个" -ForegroundColor Gray }
}
# 应用列表桌面有自己的版本序列，不在这里改；只读信息，读不到也不挡（挡的是 release-chain.ps1 开头的 launcher-check）
$lrArgs = if ($LauncherRepo) { @('--launcher-repo', $LauncherRepo) } else { @() }
try { Write-Host "  $(Invoke-Tool launcher-status @lrArgs)" } catch { Write-Host "  应用列表桌面：读不到（$($_.Exception.Message)）" -ForegroundColor Yellow }
$stops = @($plan | Where-Object action -eq 'stop')
if ($stops) { throw "有组件要人工处理：$(($stops | ForEach-Object { "$($label[$_.key])（$($_.why)）" }) -join '；')" }

# ---- 要做的改动（先全部列成数据，-Apply 才按顺序执行；不用闭包，免得函数和变量的作用域出岔子）
$steps = [System.Collections.Generic.List[object]]::new()
$todo = @()
foreach ($c in @($plan | Where-Object { $_.action -eq 'bump' -and $_.key -ne 'kernelsu' })) {
    $full = "ModAVD/$($c.name)"
    $origin = Invoke-Git $c.repo remote get-url origin
    if ("$origin" -notmatch 'github\.com[:/]([^/]+)/') { throw "$($c.repo) 的 origin 不是 GitHub 上的 fork：$origin" }
    $fork = $Matches[1]
    if ($fork -eq 'ModAVD') { throw "$($c.repo) 的 origin 是组织仓库，不往那里推：改成你的 fork" }
    $versionFile = @{ manager = 'internal/buildinfo/buildinfo.go'; extras = 'CMakeLists.txt'; ime = 'ime/AndroidManifest.xml' }[$c.key]
    $s = [pscustomobject]@{ C = $c; Full = $full; Fork = $fork; Wt = (Join-Path $WorkRoot $c.name); VersionFile = $versionFile
        KsuPin = $(if ($c.kernelsu) { $c.kernelsu -join ',' } else { '' })
        KsuNextPin = $(if ($c.kernelsu_next) { $c.kernelsu_next -join ',' } else { '' }); Kind = ''; What = ''; MergeCommit = $false }
    $main12 = $c.main.Substring(0, 12)
    if ($c.branch -eq 'missing') { $steps.Add(($s | Select-Object *) ); $steps[-1].Kind = 'branch-create'; $steps[-1].What = "${full}：在 main 头 $main12 上建 $releaseBranch" }
    # 落后 main 时不直接快进：组织仓库的 release/* 有规则「只能经 PR 改」（11-30 第一次实跑 HTTP 422）。
    # 改版本号的 PR 从 main 头开，本身就带着 main 上的新提交；合的时候用合并提交（gh pr merge --merge），不用 squash。
    $s.MergeCommit = ($c.branch -eq 'behind')
    $edit = "$versionFile 改成 $Version"
    if ($c.key -eq 'ime') { $p = $Version -split '\.'; $edit += "（versionCode $([int]$p[1] * 100 + [int]$p[2])）" }
    if ($c.kernelsu) { $edit += "，internal/kernelsu/profile.go 钉 ModAVDKernelSU $($c.kernelsu[0])（$($c.kernelsu[2]) 字节，$($c.kernelsu[3].Substring(0, 12))…）" }
    if ($c.kernelsu_next) { $edit += "，WindowsX64API37Profile 钉 $($c.kernelsu_next[0])/$($c.kernelsu_next[1])（$($c.kernelsu_next[2]) 字节，$($c.kernelsu_next[3].Substring(0, 12))…）" }
    $steps.Add(($s | Select-Object *)); $steps[-1].Kind = 'commit'; $steps[-1].What = "$($c.name)：在 $($s.Wt) 开 $prepBranch（从 $main12），$edit，提交"
    $steps.Add(($s | Select-Object *)); $steps[-1].Kind = 'pr'; $steps[-1].What = "$($c.name)：推 $prepBranch 到 fork $fork，开 PR 进 $full $releaseBranch（enhancement）$(if ($s.MergeCommit) { "；$releaseBranch 落后 main，这个 PR 带着 main 上的新提交，要用合并提交合（gh pr merge --merge），别 squash" })"
}
# 合这些 PR、出组件产物（管理器本机编、截图库取 CI、输入法本机签名）、写校验表和发布说明、汇总更新内容、打包、开发版 PR：
# 都由 release-chain.ps1 接着做（ModAVD#354），它第一步就是跑这个脚本，不用单独跑
if ($steps.Count) { $todo += "改版本号的 PR 由 release-chain.ps1 接着合、出产物、打包、开发版 PR（同样的 -Build 和 -MinorReason；单独跑本脚本时接着跑它）" }
$ksu = @($plan | Where-Object { $_.key -eq 'kernelsu' -and $_.action -eq 'bump' }) | Select-Object -First 1
if ($ksu) { $todo += "KernelSU 模块：ModAVDKernelSU 的 v$Version 由 publish-release.ps1 打在 main 头 $($ksu.main.Substring(0, 12)) 上（release.yml 出草稿）；管理器的钉值在上面管理器的 PR 里改" }

if (-not $steps.Count) { Write-Host '没有要改的：各组件都沿用上一版，或者已经准备好了。'; $todo | ForEach-Object { Write-Host "  - $_" }; return }
Write-Host ''
Write-Host "要做的（$(if ($Apply) { '-Apply：照做' } else { '没加 -Apply：只打印，什么都没改' })）："
foreach ($s in $steps) { Write-Host "  - $($s.What)" }
Write-Host '接下来：'
foreach ($t in $todo) { Write-Host "  - $t" }
if (-not $Apply) { return }
if (-not $GhExe) { throw '找不到 gh' }
if (-not $Yes -and (Read-Host '输入 y 开始') -ne 'y') { throw '没确认，什么都没改' }
New-Item -ItemType Directory -Force $WorkRoot | Out-Null
foreach ($s in $steps) {
    Write-Host "== $($s.What)" -ForegroundColor Cyan
    switch ($s.Kind) {
        'branch-create' {
            & $GhExe api "repos/$($s.Full)/git/refs" -f "ref=refs/heads/$releaseBranch" -f "sha=$($s.C.main)" --jq .ref
            if ($LASTEXITCODE) { throw "建 $($s.Full) 的 $releaseBranch 失败" }
        }
        'commit' {
            # 再跑一次（PR 开了还没合，发版分支还不是这一版）：上次的提交还在就接着用
            if (Test-Path -LiteralPath $s.Wt) {
                $branch = (& $GitExe -C $s.Wt branch --show-current 2>$null)
                $subject = (& $GitExe -C $s.Wt log -1 --format=%s 2>$null)
                $dirty = (& $GitExe -C $s.Wt status --porcelain 2>$null)
                if ($branch -eq $prepBranch -and $subject -eq "发版准备：$($s.C.name) $Version" -and -not $dirty) {
                    Write-Host "   $($s.Wt) 里已经有这个提交，接着用" -ForegroundColor Green; continue
                }
                throw "$($s.Wt) 已经在了，但不是上次留下的 $prepBranch 提交：看一眼，删掉 worktree 再重跑"
            }
            Invoke-Git $s.C.repo worktree add -q -b $prepBranch $s.Wt $s.C.main | Out-Null
            Invoke-Tool chain-edit --component $s.C.key --version $Version --sums (Join-Path $s.Wt $s.VersionFile) | Out-Null
            if ($s.KsuPin) { Invoke-Tool chain-edit --component kernelsu-pin --kernelsu-pin $s.KsuPin --sums (Join-Path $s.Wt 'internal/kernelsu/profile.go') | Out-Null }
            if ($s.KsuNextPin) { Invoke-Tool chain-edit --component kernelsu-next-pin --kernelsu-pin $s.KsuNextPin --sums (Join-Path $s.Wt 'internal/kernelsu/profile.go') | Out-Null }
            if ($s.C.key -eq 'manager') {
                # 版本号进了 Windows 资源：不重新生成 syso，CI 的 TestSysoUpToDate 会挂（0.44.1 实跑，ModAVDManager#237）
                Push-Location $s.Wt
                try { & go generate ./cmd/modavd-gui; if ($LASTEXITCODE) { throw "go generate ./cmd/modavd-gui 返回 $LASTEXITCODE" } } finally { Pop-Location }
            }
            # 共享脚本照 ModAVD main 逐字节带上，不然组件 CI 的「Shared scripts are ModAVD's」挂（0.44.1 挂了三次，ModAVD#354）
            Invoke-Tool chain-sync --repository $Repository --sums $s.Wt
            Invoke-Git $s.Wt add -A | Out-Null
            Invoke-Git $s.Wt commit -q -m "发版准备：$($s.C.name) $Version" -m 'Refs ModAVD/ModAVD#341' | Out-Null
        }
        'pr' {
            Invoke-Git $s.Wt push -q origin "${prepBranch}:refs/heads/$prepBranch" | Out-Null
            $open = (& $GhExe pr list --repo $s.Full --head $prepBranch --base $releaseBranch --state open --json number,headRepositoryOwner --jq ".[] | select(.headRepositoryOwner.login == `"$($s.Fork)`") | .number" 2>$null)
            if ($open) { Write-Host "   $($s.Full)#$open 已经开着，不再开" -ForegroundColor Green; continue }
            & $GhExe pr create --repo $s.Full --base $releaseBranch --head "$($s.Fork):$prepBranch" --title "发版准备：$($s.C.name) $Version" `
                --body "这一版 ModAVD $Version 带 $($s.C.name) 的新提交，版本号改成 $Version（tools/pubrel/chain-components.ps1）。$(if ($s.MergeCommit) { "$releaseBranch 落后 main，这个 PR 从 main 头开、带着 main 上的新提交：用合并提交合（gh pr merge --merge），别 squash，免得发版分支和 main 的提交对不上。" })`n`nRefs ModAVD/ModAVD#341" --label enhancement
            if ($LASTEXITCODE) { throw "开 $($s.Full) 的 PR 失败" }
        }
    }
}
Write-Host "完成。worktree 在 $WorkRoot；release-chain.ps1 接着合 PR、出产物。" -ForegroundColor Green