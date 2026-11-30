#requires -Version 7.0
# 冻结时把各组件的版本号挪到这一版（ModAVD#341，维护者 11-30：「版本号不是发版脚本自己加吗」）。
# 管理器、截图库、宿主输入法、KernelSU 模块：上次发布以后 upstream/main 有新提交的，这一版重新发，版本号取这一版整包的版本；
# 没有新提交的沿用上一版，不动。整包版本不用手填：模拟器重编了（-Build 和上一版不同）进第二位 0.(N+1).0，没重编进第三位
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
# 改版本号以后还要人做的（打印出来）：管理器本机 build.ps1 mkzip、写 release/<版本>.SHA256SUMS.txt 和
# component-notes 生成的 release/<版本>.md；截图库等 CI 的 windows-libs 产物再写校验表；输入法本机签名（ModAVDHostIME 的 release-local.ps1 -SignOnly -Commit，README「发版和核对」）。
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
    # ModAVD checkout whose release tags and config\changelog.json give the previous release (default: this one)
    [string]$Repository,
    # where the release-prep worktrees go; default <TempRoot>\chain-<version>
    [string]$WorkRoot,
    [switch]$Apply,
    [switch]$Yes,
    [switch]$NoFetch,
    [string]$Python
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
. (Join-Path $PSScriptRoot '..\local.ps1')
$ManagerRepo = Use-Local ManagerRepo $ManagerRepo '-ManagerRepo'
$ExtrasRepo = Use-Local ExtrasRepo $ExtrasRepo '-ExtrasRepo'
$ImeRepo = Use-Local ImeRepo $ImeRepo '-ImeRepo'
# 输入法签名命令里要带的 build-tools、android.jar（本机配置的 ImeBuildTools、ImeAndroidJar；没配就不带，release-local.ps1 自己看 ANDROID_HOME）
$imeBuildTools = Use-Local ImeBuildTools $null '-ImeBuildTools' -Optional
$imeAndroidJar = Use-Local ImeAndroidJar $null '-ImeAndroidJar' -Optional
$imeToolArgs = (@(if ($imeBuildTools) { " -BuildTools $imeBuildTools" }) + @(if ($imeAndroidJar) { " -AndroidJar $imeAndroidJar" })) -join ''
$KernelsuRepo = Use-Local KernelsuRepo $KernelsuRepo '-KernelsuRepo'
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
    $Version = Invoke-Tool next-version --build $Build --repository $Repository | Select-Object -Last 1
    if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw "算不出版本号：$Version" }
    Write-Host "这一版：$Version（按上一版和 -Build $Build 算的；要别的就给 -Version）"
}
$releaseBranch = 'release/' + (($Version -split '\.')[0..1] -join '.')
$prepBranch = "release-prep/$Version"
if (-not $WorkRoot) { $WorkRoot = Join-Path (Use-Local TempRoot $null '-WorkRoot') "chain-$Version" }
$repos = [ordered]@{ manager = $ManagerRepo; extras = $ExtrasRepo; ime = $ImeRepo; kernelsu = $KernelsuRepo }

if (-not $NoFetch) {
    foreach ($r in $repos.Values) { Invoke-Git $r fetch -q upstream --tags --prune | Out-Null }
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
        KsuPin = $(if ($c.kernelsu) { $c.kernelsu -join ',' } else { '' }); Kind = ''; What = ''; MergeCommit = $false }
    $main12 = $c.main.Substring(0, 12)
    if ($c.branch -eq 'missing') { $steps.Add(($s | Select-Object *) ); $steps[-1].Kind = 'branch-create'; $steps[-1].What = "${full}：在 main 头 $main12 上建 $releaseBranch" }
    # 落后 main 时不直接快进：组织仓库的 release/* 有规则「只能经 PR 改」（11-30 第一次实跑 HTTP 422）。
    # 改版本号的 PR 从 main 头开，本身就带着 main 上的新提交；合的时候用合并提交（gh pr merge --merge），不用 squash。
    $s.MergeCommit = ($c.branch -eq 'behind')
    $edit = "$versionFile 改成 $Version"
    if ($c.key -eq 'ime') { $p = $Version -split '\.'; $edit += "（versionCode $([int]$p[1] * 100 + [int]$p[2])）" }
    if ($c.kernelsu) { $edit += "，internal/kernelsu/profile.go 钉 ModAVDKernelSU $($c.kernelsu[0])（$($c.kernelsu[2]) 字节，$($c.kernelsu[3].Substring(0, 12))…）" }
    $steps.Add(($s | Select-Object *)); $steps[-1].Kind = 'commit'; $steps[-1].What = "$($c.name)：在 $($s.Wt) 开 $prepBranch（从 $main12），$edit，提交"
    $steps.Add(($s | Select-Object *)); $steps[-1].Kind = 'pr'; $steps[-1].What = "$($c.name)：推 $prepBranch 到 fork $fork，开 PR 进 $full $releaseBranch（enhancement）$(if ($s.MergeCommit) { "；$releaseBranch 落后 main，这个 PR 带着 main 上的新提交，要用合并提交合（gh pr merge --merge），别 squash" })"
    $todo += switch ($c.key) {
        'manager' { "管理器：PR 合进 $releaseBranch 以后，在发版分支头本机 build.ps1 mkzip，写 release/$Version.SHA256SUMS.txt，再用 release_tools.py component-notes --component manager 生成 release/$Version.md，提交进 $releaseBranch" }
        'extras' { "截图库：PR 合进 $releaseBranch 以后，等 CI 出 windows-libs，按产物写 release/$Version.SHA256SUMS.txt 和 component-notes 的 release/$Version.md，提交进 $releaseBranch" }
        'ime' { "输入法：PR 合进 $releaseBranch 以后，在 $releaseBranch 的头提交上本机正式签名（不用等 tag、不建草稿）：ModAVDHostIME 的 scripts\release-local.ps1 -SignOnly -Commit <$releaseBranch 头> -Out <目录>\modavd-ime.apk -FormalKeyStore … -FormalKeyAlias … -FormalKeyPassFile …$imeToolArgs，它打印这份 APK 的 SHA-256；用这个哈希写 release/$Version.SHA256SUMS.txt，提交进 $releaseBranch（签名后别再往 $releaseBranch 进输入法的提交，进了就重签）；签好的 APK 给 release.ps1 -ImeApk，ModAVD 的 components.SHA256SUMS.txt 换成它的哈希；tag 和草稿由 publish-release.ps1 第 2 步用这份 APK 建" }
    }
}
$ksu = @($plan | Where-Object { $_.key -eq 'kernelsu' -and $_.action -eq 'bump' }) | Select-Object -First 1
if ($ksu) { $todo += "KernelSU 模块：ModAVDKernelSU 的 v$Version 由 publish-release.ps1 打在 main 头 $($ksu.main.Substring(0, 12)) 上（release.yml 出草稿）；管理器的钉值在上面管理器的 PR 里改" }

if (-not $steps.Count) { Write-Host '没有要改的：各组件都沿用上一版，或者已经准备好了。'; $todo | ForEach-Object { Write-Host "  - $_" }; return }
Write-Host ''
Write-Host "要做的（$(if ($Apply) { '-Apply：照做' } else { '没加 -Apply：只打印，什么都没改' })）："
foreach ($s in $steps) { Write-Host "  - $($s.What)" }
Write-Host '之后要人做的：'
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
            if (Test-Path -LiteralPath $s.Wt) { throw "$($s.Wt) 已经在了：上次没跑完？看一眼，删掉 worktree 再重跑" }
            Invoke-Git $s.C.repo worktree add -q -b $prepBranch $s.Wt $s.C.main | Out-Null
            Invoke-Tool chain-edit --component $s.C.key --version $Version --sums (Join-Path $s.Wt $s.VersionFile) | Out-Null
            if ($s.KsuPin) { Invoke-Tool chain-edit --component kernelsu-pin --kernelsu-pin $s.KsuPin --sums (Join-Path $s.Wt 'internal/kernelsu/profile.go') | Out-Null }
            if ($s.C.key -eq 'manager') {
                # 版本号进了 Windows 资源：不重新生成 syso，CI 的 TestSysoUpToDate 会挂（0.44.1 实跑，ModAVDManager#237）
                Push-Location $s.Wt
                try { & go generate ./cmd/modavd-gui; if ($LASTEXITCODE) { throw "go generate ./cmd/modavd-gui 返回 $LASTEXITCODE" } } finally { Pop-Location }
            }
            Invoke-Git $s.Wt add -A | Out-Null
            Invoke-Git $s.Wt commit -q -m "发版准备：$($s.C.name) $Version" -m 'Refs ModAVD/ModAVD#341' | Out-Null
        }
        'pr' {
            Invoke-Git $s.Wt push -q origin "${prepBranch}:refs/heads/$prepBranch" | Out-Null
            & $GhExe pr create --repo $s.Full --base $releaseBranch --head "$($s.Fork):$prepBranch" --title "发版准备：$($s.C.name) $Version" `
                --body "这一版 ModAVD $Version 带 $($s.C.name) 的新提交，版本号改成 $Version（tools/pubrel/chain-components.ps1）。$(if ($s.MergeCommit) { "$releaseBranch 落后 main，这个 PR 从 main 头开、带着 main 上的新提交：用合并提交合（gh pr merge --merge），别 squash，免得发版分支和 main 的提交对不上。" })`n`nRefs ModAVD/ModAVD#341" --label enhancement
            if ($LASTEXITCODE) { throw "开 $($s.Full) 的 PR 失败" }
        }
    }
}
Write-Host "完成。worktree 在 $WorkRoot；PR 合了以后照上面「之后要人做的」补校验表。" -ForegroundColor Green