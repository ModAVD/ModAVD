#requires -Version 7.3
<#
release-chain.ps1 的离线测试：不跑整条链，只从脚本里取出可以单独测的函数（Test-NextEngineShipped、
Invoke-ReplayNextGoldfish、Invoke-ReplayNextQemu、Write-Plan），用临时目录里现建的小 git 仓库当回放仓库和源码树。
不碰真实仓库、不联网。

  pwsh -NoProfile -File tools/pubrel/test-release-chain.ps1 [-Work <临时目录>]
#>
[CmdletBinding()]
param([string]$Work)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$Chain = Join-Path $PSScriptRoot 'release-chain.ps1'
$GitExe = (Get-Command git -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$OwnRoot = if ($Work) { $Work } else { Join-Path ([IO.Path]::GetTempPath()) "release-chain-test-$([guid]::NewGuid().ToString('N').Substring(0, 8))" }
if (Test-Path -LiteralPath $OwnRoot) { throw "$OwnRoot exists; give -Work a fresh directory" }
New-Item -ItemType Directory -Path $OwnRoot | Out-Null
$script:Failures = 0

function Check([bool]$ok, [string]$what) {
    if ($ok) { Write-Host "ok   $what" -ForegroundColor Green }
    else { Write-Host "FAIL $what" -ForegroundColor Red; $script:Failures++ }
}
function Check-Throws([scriptblock]$block, [string]$pattern, [string]$what) {
    try { & $block; Check $false "$what (did not throw)" }
    catch { Check ("$_" -match $pattern) "$what ($($_.Exception.Message.Split([Environment]::NewLine)[0]))" }
}

# ---- 从 release-chain.ps1 取出要测的函数（只取定义，不跑主流程）
$tokens = $null; $errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($Chain, [ref]$tokens, [ref]$errors)
if ($errors) { throw "release-chain.ps1 does not parse: $($errors[0].Message)" }
$wanted = @('Invoke-Components', 'Invoke-Package', 'Get-PackageFingerprint', 'Test-PackageReuse', 'Done', 'Save-State', 'Write-Lf',
    'Test-NextEngineShipped', 'Get-NextReplayGroups', 'Assert-NextReplayRepo', 'Invoke-NextPatchReplay',
    'Invoke-ReplayNextGoldfish', 'Invoke-ReplayNextQemu', 'Write-Plan',
    'Get-PatchExport', 'Find-Issues', 'Get-IssuePatchText', 'Get-EngineSummaryLine', 'Get-KernelsuNextDir')
foreach ($f in $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -in $wanted }, $true)) {
    . ([scriptblock]::Create($f.Extent.Text))
}
foreach ($name in $wanted) { if (-not (Get-Command $name -ErrorAction SilentlyContinue)) { throw "Could not extract $name from release-chain.ps1" } }

# ---- 发版链里的辅助函数：真的 git 版本，输出/stub 版本
function Ok([string]$m) { Write-Host "   ok  $m" }
function Note([string]$m) { Write-Host "   $m" }
function Stop-Chain([string]$m) { throw $m }
function Q([string]$s) { "'" + $s.Replace("'", "''") + "'" }
function Invoke-Git { $dir = $args[0]; $rest = @($args | Select-Object -Skip 1); $o = & $GitExe -C $dir @rest; if ($LASTEXITCODE) { throw "git -C $dir $($rest -join ' ') returned $LASTEXITCODE" }; $o }
function Try-Git { $dir = $args[0]; $rest = @($args | Select-Object -Skip 1); $o = & $GitExe -C $dir @rest 2>$null; if ($LASTEXITCODE) { return $null }; $o }
$script:CurrentStage = 'test'
# GitHub 只有 Find-Issues 用：没有联网，issue 是开着的、时间线上没有修它的 PR（只能靠补丁提交说明里的 ModAVD/ModAVD#N 找到）
function Get-GhJson { [pscustomobject]@{ state = 'OPEN'; title = 'a fix in the new engine' } }
function Invoke-GhRead { @() }
$Org = 'ModAVD'
$IssuesFile = ''

function New-Repo([string]$path) {
    New-Item -ItemType Directory -Path $path -Force | Out-Null
    & $GitExe -C $path init -q
    & $GitExe -C $path config user.name 'Test'
    & $GitExe -C $path config user.email 'test@example.com'
    & $GitExe -C $path config core.autocrlf false
    $path
}
function Add-Commit([string]$repo, [string]$name, [string]$content, [string]$message) {
    $file = Join-Path $repo $name
    New-Item -ItemType Directory -Force (Split-Path $file -Parent) | Out-Null
    [IO.File]::WriteAllText($file, $content)
    & $GitExe -C $repo add -- $name
    & $GitExe -C $repo commit -qm $message
    ("$(& $GitExe -C $repo rev-parse HEAD)").Trim()
}
function Get-Tree([string]$repo, [string]$rev) { ("$(& $GitExe -C $repo rev-parse "$rev^{tree}")").Trim() }

# ================= -MinorReason：截取两个子脚本的实参，在磁盘上保存、重读打包指纹
Write-Host '== MinorReason'
& {
    $WorkRoot = Join-Path $OwnRoot 'minor'
    $Wt = Join-Path $WorkRoot 'ModAVD'
    $Sdk = Join-Path $WorkRoot 'sdk'
    $OutputRoot = Join-Path $WorkRoot 'package'
    $Build = '0.51'; $BuildFull = '0.51.0'; $Version = '0.52.0'
    $Output = Join-Path $OutputRoot "$BuildFull-v$Version"
    New-Item -ItemType Directory -Force $Sdk, $Wt, (Join-Path $WorkRoot 'logs') | Out-Null
    [IO.File]::WriteAllText((Join-Path $Sdk 'build-info.json'), '{}')
    $Utf8 = [Text.UTF8Encoding]::new($false)
    $Components = @{}; $files = @{}; $DryRun = $true
    function Invoke-Git {}
    function Try-Git {}
    function Get-LatestTag { 'v0.51.1' }
    function Sha([string]$f) { (Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash }
    $calls = @{}
    $PwshExe = { $calls[(Split-Path $args[2] -Leaf)] = $args }
    $LASTEXITCODE = 0
    $MinorReason = '新引擎改用 Google Play 正式版系统镜像'
    Invoke-Components $PSScriptRoot
    Invoke-Package $files
    foreach ($name in 'chain-components.ps1', 'release.ps1') {
        $argv = $calls[$name]
        Check ($argv -and $argv.Contains('-MinorReason') -and $argv[$argv.IndexOf('-MinorReason') + 1] -ceq $MinorReason) "$name receives the reason as one argument"
    }
    $StatePath = Join-Path $WorkRoot 'chain-state.json'
    $State = @{ stages = @{} }
    $fp = Get-PackageFingerprint $files
    Done 'package' @{ fingerprint = $fp.hash; inputs = $fp.inputs; output = $Output }
    $pk = (Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json -AsHashtable).stages.package
    Check ($pk.data.inputs.minor_reason -ceq $MinorReason) 'state records the reason'
    New-Item -ItemType Directory -Path $Output | Out-Null
    New-Item -ItemType File -Path (Join-Path $Output '.modavd-release.json'), (Join-Path $Output "ModAVD-$Version-win-x64.zip") | Out-Null
    Check (Test-PackageReuse $pk (Get-PackageFingerprint $files)) 'same reason reuses the package'
    $MinorReason = '改动理由'
    Check (-not (Test-PackageReuse $pk (Get-PackageFingerprint $files))) 'changed reason requires repackaging'
    $MinorReason = ''
    Check (-not (Test-PackageReuse $pk (Get-PackageFingerprint $files))) 'cleared reason requires repackaging'
}

# ================= Test-NextEngineShipped
Write-Host '== Test-NextEngineShipped'
$Repository = New-Repo (Join-Path $OwnRoot 'modavd')
Add-Commit $Repository 'patches/BASE.md' "# ModAVD`n`n## 新一代引擎`n`n说明。`n" 'no table' | Out-Null
$prevTag = 'v0.50.0'
& $GitExe -C $Repository tag $prevTag
Check (-not (Test-NextEngineShipped)) 'no version table: not shipped'
Add-Commit $Repository 'patches/BASE.md' ("# ModAVD`n`n## 新一代引擎`n`n| 新引擎版本 | 编成品的版本 | 成品 SHA-256 | goldfish 补丁目录 | QEMU 提交 | gfxstream 提交 |`n" +
    "| --- | --- | --- | --- | --- | --- |`n| 0.50.0（``Pkg.BuildId=0.50.0``） | 0.50.0 | " + "3" * 64 + " | next/goldfish/1 | " + "1" * 40 + " | " + "2" * 40 + " |`n") 'with row' | Out-Null
& $GitExe -C $Repository tag -f $prevTag
Check (Test-NextEngineShipped) 'a version table row: shipped'

# ================= Invoke-ReplayNextGoldfish（真实的布局：组包只导出经典的补丁，新引擎的补丁在发版 worktree 里）
Write-Host '== Invoke-ReplayNextGoldfish'
# 没有联网时 Try-Case 把抛出的错记成一条失败，不让后面的检查跟着中断
function Try-Case([string]$what, [scriptblock]$block) {
    try { return @(& $block) } catch { Check $false "$what ($($_.Exception.Message.Split([Environment]::NewLine)[0]))"; return @() }
}
function Write-Series([string]$path, [int]$count, [string]$head, [string]$tree) {
    # 组包写出的 series.json：这一版的经典组和 worktree 里的 next/ 组放在一起
    [IO.File]::WriteAllText($path, ('[{"dir":"qemu/0.51.0","repo":"external/qemu","base":"' + 'a' * 40 + '","head":"' + 'c' * 40 + '","count":1,"tree":"' + 'd' * 40 + '"},' +
            '{"dir":"next/goldfish/1","repo":"hardware/generic/goldfish","base":"' + $base + '","head":"' + $head + '","count":' + $count + ',"tree":"' + $tree + '"}]'))
}
$case = Join-Path $OwnRoot 'goldfish-first'
New-Item -ItemType Directory -Path $case | Out-Null
$SrcRoot = $case
$Output = Join-Path $case 'out'
$Wt = Join-Path $case 'wt'
$NextSrc = Join-Path $case 'next'
$ReleaseBranch = 'release/0.50'
$PrevBranch = 'release/0.49'
$Version = '0.50.0'
$Repository = New-Repo (Join-Path $case 'modavd')
Add-Commit $Repository 'patches/series.json' ('[{"dir":"qemu/0.50.0","repo":"external/qemu","base":"' + 'a' * 40 + '","count":1,"tree":"' + 'b' * 40 + '"}]') 'classic only' | Out-Null
$prevTag = 'v0.50.0'
& $GitExe -C $Repository tag $prevTag
# 构建时的源码树：基线 + 两个提交（第二个的说明里写了它修的 issue）
$srcTree = Join-Path $NextSrc 'hardware\generic\goldfish'
New-Repo $srcTree | Out-Null
$base = Add-Commit $srcTree 'a.txt' "one`n" 'baseline'
$c1 = Add-Commit $srcTree 'a.txt' "one`ntwo`n" 'patch one'
$c2 = Add-Commit $srcTree 'b.txt' "three`n" "patch two`n`nRefs ModAVD/ModAVD#7"
$head = $c2
# 回放仓库：完整克隆，去掉远端，没有 release/0.50（首次双引擎发版）
$replay = Join-Path $SrcRoot 'goldfish'
& $GitExe clone -q $srcTree $replay
& $GitExe -C $replay remote remove origin
# 这台机器的全局 core.autocrlf 可能是 true：回放仓库要按补丁的原始字节（LF）
& $GitExe -C $replay config core.autocrlf false
& $GitExe -C $replay reset -q --hard
# 新引擎的补丁在这次发版 worktree 的 patches\next\ 下（已提交的）；组包输出里只有经典的导出，没有 next\
$patchDir = Join-Path $Wt 'patches\next\goldfish\1'
New-Item -ItemType Directory -Path $patchDir -Force | Out-Null
& $GitExe -C $srcTree format-patch -q "$base..$head" -o $patchDir | Out-Null
$classicDir = Join-Path $Output 'patches\qemu\0.51.0'
New-Item -ItemType Directory -Path $classicDir -Force | Out-Null
[IO.File]::WriteAllText((Join-Path $classicDir '0001-classic.patch'), 'classic patch of this release')
$tree = Get-Tree $srcTree $head
Write-Series (Join-Path $Output 'patches\series.json') 2 $head $tree
Check (-not (Test-Path -LiteralPath (Join-Path $Output 'patches\next'))) 'the layout: the package output has no next\ export'
$classicSource = [ordered]@{ Name = 'qemu'; Repo = 'ModAVD/ModAVDQemu'; Dir = 'qemu/0.51.0'; Head = 'c' * 40; Prev = 'e' * 40; New = $true }

$entries = @(Try-Case 'first release: replay' { Invoke-ReplayNextGoldfish })
Check ($entries.Count -eq 1 -and $entries[0].Name -eq 'goldfish') 'first release: one goldfish source'
Check ($entries.Count -eq 1 -and $entries[0].Prev -eq '' -and $entries[0].New) 'first release: Prev empty and New'
Check ($entries.Count -eq 1 -and $entries[0].Head -eq ("$(& $GitExe -C $replay rev-parse $ReleaseBranch)").Trim()) 'first release: plan head is the branch head'
Check ((Get-Tree $replay $ReleaseBranch) -eq $tree) 'first release: replayed tree matches the series'
Check ((& $GitExe -C $replay rev-parse "$ReleaseBranch~2") -eq $base) 'first release: replayed from the baseline'
Check ("$(& $GitExe -C $replay tag --list 'v0.50.0')".Trim() -eq 'v0.50.0') 'first release: tag v0.50.0'
# 回放之后的 issue 扫描：补丁文本也来自 worktree；#7 只在 goldfish 补丁的说明里
$IssueNumbers = @('7')
$issues = $null
try { $issues = @(Find-Issues (@($classicSource) + $entries)) } catch { Check $false "first release: issue scan ($($_.Exception.Message.Split([Environment]::NewLine)[0]))" }
Check ($issues.Count -eq 1 -and $issues[0].Issue -eq 7 -and $issues[0].Note -match '模拟器源码补丁') 'first release: the scan finds the issue named in a new-engine patch'
$IssueNumbers = @('8')
Check-Throws { Find-Issues (@($classicSource) + $entries) } '这几个 issue 找不到修它的 PR' 'first release: an issue no patch names is still reported'

# 下一版：上一版分支已有前两个补丁，只打新增的第三个
$c3 = Add-Commit $srcTree 'c.txt' "four`n" "patch three`n`nRefs ModAVD/ModAVD#9"
$head = $c3
& $GitExe -C $srcTree format-patch -q "$base..$head" -o $patchDir | Out-Null
$tree3 = Get-Tree $srcTree $head
Write-Series (Join-Path $Output 'patches\series.json') 3 $head $tree3
$prevHead = ("$(& $GitExe -C $replay rev-parse $ReleaseBranch)").Trim()
$Version = '0.50.1'
$PrevBranch = 'release/0.50'
Add-Commit $Repository 'patches/series.json' ('[{"dir":"next/goldfish/1","repo":"hardware/generic/goldfish","base":"' + $base + '","head":"' + $c2 + '","count":2,"tree":"' + $tree + '"}]') 'next group with two patches' | Out-Null
$prevTag = 'v0.50.1'
& $GitExe -C $Repository tag $prevTag
$entries = @(Try-Case 'later release: replay' { Invoke-ReplayNextGoldfish })
$range = "$base..$ReleaseBranch"
$count = [int]"$(& $GitExe -C $replay rev-list --count $range)"
Check ($entries.Count -eq 1 -and $entries[0].Prev -eq $prevHead -and -not $entries[0].New) 'later release: Prev is the previous branch head'
Check ($entries.Count -eq 1 -and $entries[0].Head -eq ("$(& $GitExe -C $replay rev-parse $ReleaseBranch)").Trim() -and $count -eq 3) "later release: only the new patch was applied (count $count)"
Check ((Get-Tree $replay $ReleaseBranch) -eq $tree3) 'later release: replayed tree matches the series'
# 扫 issue：上一版已有的两个补丁不再扫（#7），只扫新增的（#9）
$IssueNumbers = @('9')
$issues = $null
try { $issues = @(Find-Issues $entries) } catch { Check $false "later release: issue scan ($($_.Exception.Message.Split([Environment]::NewLine)[0]))" }
Check ($issues.Count -eq 1 -and $issues[0].Issue -eq 9) 'later release: the scan finds the issue of the new patch'
$IssueNumbers = @('7')
Check-Throws { Find-Issues $entries } '这几个 issue 找不到修它的 PR' 'later release: the patches of the previous release are not scanned again'

# 沿用旧成品：补丁没变，分支头不动，照样打这一版的标签
$Version = '0.50.2'
& $GitExe -C $Repository tag -f v0.50.1 | Out-Null
$prevHead = ("$(& $GitExe -C $replay rev-parse $ReleaseBranch)").Trim()
$entries = @(Try-Case 'reuse: replay' { Invoke-ReplayNextGoldfish })
Check ($entries.Count -eq 1 -and $entries[0].Head -eq $prevHead) 'reuse: branch head is the previous one'
Check ("$(& $GitExe -C $replay tag --list 'v0.50.2')".Trim() -eq 'v0.50.2') 'reuse: this release tag exists'

# 跨次版本（0.51.x → 0.52.0）：上一版的分支是 release/0.51，这一版的 release/0.52 还不存在
$Version = '0.52.0'
$ReleaseBranch = 'release/0.52'
$PrevBranch = 'release/0.51'
& $GitExe -C $Repository tag v0.51.0 v0.50.1
$prevTag = 'v0.51.0'
& $GitExe -C $replay branch release/0.51 'release/0.50~1'
$prevHead = ("$(& $GitExe -C $replay rev-parse release/0.51)").Trim()
$entries = @(Try-Case 'across minor versions: replay' { Invoke-ReplayNextGoldfish })
Check ($entries.Count -eq 1 -and $entries[0].Prev -eq $prevHead -and -not $entries[0].New) 'across minor versions: Prev is the head of the previous release branch'
Check ([int]"$(& $GitExe -C $replay rev-list --count "$base..release/0.52")" -eq 3 -and (Get-Tree $replay 'release/0.52') -eq $tree3) 'across minor versions: this release branch has the series, only the new patch applied'
Check (("$(& $GitExe -C $replay rev-parse release/0.51)").Trim() -eq $prevHead) 'across minor versions: the previous branch did not move'
Check ("$(& $GitExe -C $replay tag --list 'v0.52.0')".Trim() -eq 'v0.52.0') 'across minor versions: tag v0.52.0'
$PrevBranch = 'release/0.99'
Check-Throws { Invoke-ReplayNextGoldfish } '没有 release/0\.99' 'across minor versions: a missing previous branch is named'

# ================= Invoke-ReplayNextQemu
Write-Host '== Invoke-ReplayNextQemu'
# 沿用上面的 goldfish 组；旧版本没有 next/qemu/，分支和标签直接指向上游。
$replay = Join-Path $SrcRoot 'qemu11'
New-Repo $replay | Out-Null
$q = Add-Commit $replay 'qemu.txt' "qemu`n" 'QEMU 11 snapshot'
$NextReleaseBranch = 'next/release/0.52'
$NextTag = 'next-v0.52.0'
$prevTag = 'v0.51.0'
$NextEngineManifest = ''
[IO.File]::WriteAllText((Join-Path $Output 'snapshot.json'), ('{"engine_next":{"upstream":[{"name":"qemu","path":"third_party/qemu","commit":"' + $q + '"},{"name":"gfxstream","path":"hardware/google/gfxstream","commit":"' + '2' * 40 + '"}]}}'))
$FirstNext = $true
$entry = Invoke-ReplayNextQemu $FirstNext
Check ($entry.Name -eq 'qemu11' -and $entry.Dir -ceq '' -and $entry.Upstream -and $entry.Branch -eq $NextReleaseBranch -and $entry.Tag -eq $NextTag) 'first release: upstream entry with branch and tag'
Check ($entry.Prev -eq '' -and -not $entry.Contains('PrevBranch') -and $entry.New) 'first release: no Prev or PrevBranch, and New'
Check ((& $GitExe -C $replay rev-parse $NextReleaseBranch) -eq $q) 'first release: branch at the upstream commit'
Check ("$(& $GitExe -C $replay tag --list $NextTag)".Trim() -eq $NextTag) 'first release: tag next-v0.52.0'

# 提交不在本机仓库里：停下，说清要先取进来
[IO.File]::WriteAllText((Join-Path $Output 'snapshot.json'), ('{"engine_next":{"upstream":[{"name":"qemu","path":"third_party/qemu","commit":"' + ('9' * 40) + '"},{"name":"gfxstream","path":"hardware/google/gfxstream","commit":"' + '2' * 40 + '"}]}}'))
Check-Throws { Invoke-ReplayNextQemu $true } '先把上游这个提交取进本机仓库' 'missing commit stops with what to do'

# 以后的版本：Prev 是上一版 next/release 分支的头，PrevBranch 写它
[IO.File]::WriteAllText((Join-Path $Output 'snapshot.json'), ('{"engine_next":{"upstream":[{"name":"qemu","path":"third_party/qemu","commit":"' + $q + '"},{"name":"gfxstream","path":"hardware/google/gfxstream","commit":"' + '2' * 40 + '"}]}}'))
& $GitExe -C $replay branch next/release/0.51 $q
$FirstNext = $false
$entry = Invoke-ReplayNextQemu $FirstNext
Check ($entry.Prev -eq $q -and $entry.PrevBranch -eq 'next/release/0.51') 'later release: Prev and PrevBranch'

# 同一个次版本从上游原样换到有补丁的 QEMU。构建用真实的回放和清单取值函数，发布仓库里只有上游提交。
Write-Host '== Patched QEMU 11'
$seriesPath = Join-Path $Output 'patches\series.json'
$oldRows = @(Get-Content -LiteralPath $seriesPath -Raw | ConvertFrom-Json)
Add-Commit $Repository 'patches/series.json' (ConvertTo-Json -InputObject $oldRows) 'goldfish only' | Out-Null
$prevTag = 'v0.52.0'
Invoke-Git $Repository tag $prevTag
$Version = '0.52.1'; $NextTag = "next-v$Version"; $PrevBranch = $ReleaseBranch
$qSrc = Join-Path $NextSrc 'third_party\qemu'
$gfxSrc = New-Repo (Join-Path $NextSrc 'hardware\google\gfxstream')
$gfx = Add-Commit $gfxSrc 'gfx.txt' "gfx`n" 'gfxstream'
& $GitExe clone -q -c core.autocrlf=false $replay $qSrc
Invoke-Git $qSrc remote remove origin
Invoke-Git $qSrc config user.name 'Builder'
Invoke-Git $qSrc config user.email 'builder@example.com'
$q1 = Add-Commit $qSrc 'qemu.txt' "qemu`nfirst`n" 'QEMU patch one'
$q2 = Add-Commit $qSrc 'two.txt' "second`n" "QEMU patch two`n`nRefs ModAVD/ModAVD#10"
$qTree = Get-Tree $qSrc $q2
$qDir = Join-Path $Wt 'patches\next\qemu\1'
New-Item -ItemType Directory -Path $qDir -Force | Out-Null
Invoke-Git $qSrc format-patch -q "$q..$q2" -o $qDir
Invoke-Git $qSrc checkout -q --detach $q
# 故意让 series.json 的 head 在构建树里找不到，以验证逐提交核树读的是构建清单。
$qSeries = [ordered]@{ dir = 'next/qemu/1'; repo = 'third_party/qemu'; base = $q; head = 'f' * 40; count = 2; tree = $qTree }
$rows = @($qSeries) + $oldRows
[IO.File]::WriteAllText($seriesPath, (ConvertTo-Json -InputObject $rows))
$NextEngineManifest = Join-Path $Output 'build-next-manifest.json'
$built = & {
    # 点引入的构建脚本自带 Invoke-Git，只在这里生效，不启动 Bazel。
    . (Join-Path $PSScriptRoot '..\build\next\build-next.ps1')
    $results = @(Invoke-PatchReplay -SourceRoot $NextSrc -SeriesFile $seriesPath -PatchesRoot (Join-Path $Wt 'patches'))
    $upstream = @(Get-UpstreamCommits $NextSrc -Groups $results)
    $manifestGroups = @(Get-NextManifestGroups $results)
    ($results | Where-Object Repo -eq 'third_party/qemu').Head = $q
    Check-Throws { Get-UpstreamCommits $NextSrc -Groups $results } 'HEAD changed after replay' 'build refuses a checkout changed after replay'
    [ordered]@{ schema = 2; stockOnly = $false; upstream = $upstream; groups = $manifestGroups }
}
$qBuilt = $built.groups | Where-Object Repo -eq 'third_party/qemu'
Check (($qBuilt.Keys -join ',') -ceq 'dir,repo,base,head,patches,tree,replayed' -and $qBuilt.patches -eq 2 -and $qBuilt.replayed) 'build: schema 2 group keys and count'
Check ($built.groups.Count -eq 2 -and $qBuilt.Head -eq (Invoke-Git $qSrc rev-parse HEAD) -and $qBuilt.Head -ne $q -and $qBuilt.Tree -eq $qTree) 'build: actual QEMU head and tree in the group'
Check (($built.upstream | Where-Object name -eq 'qemu').commit -eq $q -and ($built.upstream | Where-Object name -eq 'gfxstream').commit -eq $gfx) 'build: public QEMU base, unchanged gfxstream'
[IO.File]::WriteAllText($NextEngineManifest, ($built | ConvertTo-Json -Depth 6))
$snapshot = @{ engine_next = @{ upstream = $built.upstream; series = $built.groups } }
$snapPath = Join-Path $Output 'snapshot.json'
[IO.File]::WriteAllText($snapPath, ($snapshot | ConvertTo-Json -Depth 6))
$groups = Get-NextReplayGroups
Check ($groups.qemu11.head -eq $qBuilt.Head -and $groups.goldfish.head -eq $c3) 'build heads selected by repo and directory'
# 数量、树或来源不符时，不能移动已有分支或写出标签。
$wrong = Get-NextReplayGroups
$wrong.qemu11.count = 3
Check-Throws { Invoke-ReplayNextQemu $false $wrong } '有 2 个补丁' 'QEMU patch count mismatch'
$wrong = Get-NextReplayGroups
$wrong.qemu11.tree = '9' * 40
Check-Throws { Invoke-ReplayNextQemu $false $wrong } '回放的树' 'QEMU final tree mismatch'
$wrong = Get-NextReplayGroups
$wrong.qemu11.head = $q1
Check-Throws { Invoke-ReplayNextQemu $false $wrong } '提交的树.*对不上' 'QEMU build history mismatch'
$snapshot.engine_next.upstream[0].commit = $qBuilt.Head
[IO.File]::WriteAllText($snapPath, ($snapshot | ConvertTo-Json -Depth 6))
Check-Throws { Invoke-ReplayNextQemu $false $groups } 'QEMU 上游提交或路径' 'QEMU upstream cannot be the patched build head'
$snapshot.engine_next.upstream[0].commit = $q
[IO.File]::WriteAllText($snapPath, ($snapshot | ConvertTo-Json -Depth 6))
Check ((Invoke-Git $replay rev-parse $NextReleaseBranch) -eq $q -and -not (Invoke-Git $replay tag --list $NextTag)) 'no changed release refs after failed validation'
$gold = Invoke-ReplayNextGoldfish $groups
$patched = Invoke-ReplayNextQemu $false $groups
Check ($gold.Dir -eq 'next/goldfish/1' -and (Get-Tree (Join-Path $SrcRoot 'goldfish') $gold.Head) -eq $tree3) 'goldfish still replays with a QEMU group present'
Check ($patched.Dir -eq $qSeries.dir -and -not $patched.Contains('Upstream') -and $patched.Prev -eq $q -and $patched.PrevBranch -eq 'next/release/0.52') 'QEMU plan: real directory, not upstream, previous branch retained'
Check ($patched.Head -ne $q -and $patched.Head -ne $qBuilt.Head -and (Get-Tree $replay $patched.Head) -eq $qTree) 'QEMU release and build: different commits, same tree'
Check ((Invoke-Git $replay rev-parse $NextReleaseBranch) -eq $patched.Head -and (Invoke-Git $replay rev-parse $NextTag) -eq $patched.Head) 'QEMU branch and tag at the replayed head'
Check ((Invoke-Git $replay rev-parse "$NextTag~2") -eq $q -and (Invoke-Git $replay rev-parse "next-$prevTag") -eq $q) 'QEMU replay starts at the upstream base and preserves the previous tag'
$again = Invoke-ReplayNextQemu $false
Check ($again.Head -eq $patched.Head -and $again.Prev -eq $q) 'QEMU rerun preserves both head and previous release'
Check ((Get-IssuePatchText @($gold, $patched) $oldRows) -match 'ModAVD/ModAVD#10') 'QEMU issue appears in the patch scan'
$badGroup = @{ dir = 'next/other/1'; repo = 'third_party/other' }
[IO.File]::WriteAllText($seriesPath, (ConvertTo-Json -InputObject ($rows + $badGroup)))
Check-Throws { Get-NextReplayGroups } '未知的 next/ 补丁组.*next/other/1' 'unknown group stops replay'
[IO.File]::WriteAllText($seriesPath, (ConvertTo-Json -InputObject ($rows + $qSeries)))
Check-Throws { Get-NextReplayGroups } '不止一个' 'multiple groups for one checkout refused'
$qSeries.repo = 'external/qemu'
[IO.File]::WriteAllText($seriesPath, (ConvertTo-Json -InputObject $rows))
Check-Throws { Get-NextReplayGroups } '应当回放到 third_party/qemu' 'misdirected QEMU group refused'

# ================= Get-IssuePatchText
Write-Host '== Get-IssuePatchText'
$case = Join-Path $OwnRoot 'issue-text'
$Output = Join-Path $case 'out'
$Wt = Join-Path $case 'wt'
# 经典的补丁在组包输出里；新引擎的在发版 worktree 里（组包不导出）
foreach ($pair in @(@('patches\qemu\0.50.0\0001-old.patch', 'qemu-old'), @('patches\qemu\0.50.0\0002-old.patch', 'qemu-old-2'),
        @('patches\qemu\0.51.0\0001-fresh.patch', 'qemu-fresh'),
        @('wt:patches\next\goldfish\1\0001-old.patch', 'next-old'), @('wt:patches\next\goldfish\1\0002-old.patch', 'next-old-2'),
        @('wt:patches\next\goldfish\1\0003-new.patch', 'next-new'))) {
    $f = if ($pair[0].StartsWith('wt:')) { Join-Path $Wt $pair[0].Substring(3) } else { Join-Path $Output $pair[0] }
    New-Item -ItemType Directory -Force (Split-Path $f -Parent) | Out-Null
    [IO.File]::WriteAllText($f, $pair[1])
}
$prevSeries = @([pscustomobject]@{ dir = 'qemu/0.50.0'; count = 2 }, [pscustomobject]@{ dir = 'next/goldfish/1'; count = 2 })
$text = Get-IssuePatchText @([ordered]@{ Dir = 'qemu/0.50.0' }, [ordered]@{ Dir = 'next/goldfish/1' }) $prevSeries
Check ($text -notmatch 'qemu-old') 'a directory the previous release had: not scanned again'
Check ($text -match 'next-new' -and $text -notmatch 'next-old') 'next: only the patches after the previous count'
$text = Get-IssuePatchText @([ordered]@{ Dir = 'qemu/0.51.0' }, [ordered]@{ Dir = 'next/goldfish/1' }, [ordered]@{ Dir = '' }) @()
Check ($text -match 'next-old' -and $text -match 'next-new') 'next first time: every patch'
Check ([regex]::Matches($text, 'next-old(?!-)').Count -eq 1 -and $text -match 'qemu-fresh') 'next first time: each patch once, with the classic directory beside it'

# ================= Get-EngineSummaryLine
Write-Host '== Get-EngineSummaryLine'
$engine = @{ version = '0.49.0'; artifact = @{ sha256 = '3' * 64 }
    upstream = @(@{ name = 'qemu'; commit = '1' * 40 }, @{ name = 'gfxstream'; commit = '2' * 40 }) }
$engineLines = @(Get-EngineSummaryLine $engine)
Check ($engineLines.Count -eq 1 -and $engineLines[0] -eq "新引擎 0.49.0（成品 SHA-256 ``$('3' * 64)``）：QEMU 11 ``$('1' * 40)``，gfxstream ``$('2' * 40)``。") 'engine summary line'
Check (@(Get-EngineSummaryLine $null).Count -eq 0) 'no engine: no line'
$engine.series = @($qBuilt)
Check ((Get-EngineSummaryLine $engine) -match "QEMU 11 基线 .*next/qemu/1.*$qTree") 'patched engine summary distinguishes the public base from the replay tree'

# ================= Write-Plan
Write-Host '== Write-Plan'
$case = Join-Path $OwnRoot 'plan'
New-Item -ItemType Directory -Path $case | Out-Null
$Output = Join-Path $case 'out'
New-Item -ItemType Directory -Path (Join-Path $Output 'patches') -Force | Out-Null
$SrcRoot = Join-Path $case 'src'
$Version = '0.50.0'
$PrevBranch = 'release/0.50'
$PlanPath = Join-Path $case 'publish-0.50.0.psd1'
$State = @{ pr = $null; reviewed = '' }
$SkipExtrasAsset = @()
$NextEngine = ''
[IO.File]::WriteAllText((Join-Path $Output 'snapshot.json'), '{"own":{"manager":{"version":"1.0.0"},"extras":{"version":"1.0.0"},"ime":{"version":"1.0.0"},"kernelsu":{"version":"v1.0.0"}}}')
$sources = @(
    [ordered]@{ Name = 'qemu'; Repo = 'ModAVD/ModAVDQemu'; Dir = 'qemu/0.50.0'; Head = 'a' * 40; Prev = 'b' * 40 }
    [ordered]@{ Name = 'gfxstream'; Repo = 'ModAVD/ModAVDGfxstream'; Dir = 'gfxstream/0.50.0'; Head = 'c' * 40; Prev = 'd' * 40 }
    [ordered]@{ Name = 'crashpad'; Repo = 'ModAVD/ModAVDCrashpad'; Dir = 'crashpad/module-version22'; Head = 'e' * 40; Prev = 'f' * 40 }
)
$issues = @([ordered]@{ Issue = 1; Prs = @('ModAVDManager#2'); Kind = 'close'; Note = '' })
Write-Plan $sources $issues
$text = [IO.File]::ReadAllText($PlanPath)
$text = $text -replace '（\d{4}-\d{2}-\d{2} \d{2}:\d{2}）', '（TIME）'
$expected = @(
    '@{'
    '    # ModAVD 0.50.0 的发布清单：tools\pubrel\release-chain.ps1 生成（TIME），再跑会重写'
    "    Version = '0.50.0'"
    "    ReleasePr = 0; ReviewedHead = ''; Output = '$Output'"
    "    SeriesFallback = '$Output\patches\series.json'"
    "    SrcRoot = '$SrcRoot'"
    "    PrevBranch = 'release/0.50'"
    "    Manager = '1.0.0'"
    "    Components = @{ extras = '1.0.0'; ime = '1.0.0'; kernelsu = 'v1.0.0' }"
    '    Sources = @('
    "        @{ Name = 'qemu'; Repo = 'ModAVD/ModAVDQemu'; Dir = 'qemu/0.50.0'; Head = '$(('a') * 40)'; Prev = '$(('b') * 40)' }"
    "        @{ Name = 'gfxstream'; Repo = 'ModAVD/ModAVDGfxstream'; Dir = 'gfxstream/0.50.0'; Head = '$(('c') * 40)'; Prev = '$(('d') * 40)' }"
    "        @{ Name = 'crashpad'; Repo = 'ModAVD/ModAVDCrashpad'; Dir = 'crashpad/module-version22'; Head = '$(('e') * 40)'; Prev = '$(('f') * 40)' }"
    '    )'
    '    Issues = @('
    "        @{ Issue = 1; Prs = @('ModAVDManager#2'); Kind = 'close'; Note = '' }"
    '    )'
    '}'
) -join "`r`n"
$expected += "`r`n"
Check ($text -eq $expected) 'without the new engine: exactly the old plan (no NextEngine, no Window)'
$bytes = [IO.File]::ReadAllBytes($PlanPath)
Check ($bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF) 'plan keeps the UTF-8 BOM'

# 带新引擎：goldfish / QEMU 11 的键，NextEngine 和窗口程序
[IO.File]::WriteAllText((Join-Path $Output 'snapshot.json'), (@{
    own = @{ manager = @{ version = '1.0.0' }; extras = @{ version = '1.0.0' }; ime = @{ version = '1.0.0' }; kernelsu = @{ version = '0.49.0' }; kernelsu_next_module = @{ version = '0.50.0' } }
    engine_next = @{ version = '0.49.0'; artifact = @{ sha256 = '3' * 64 } }
    window = @{ sha256 = '4' * 64 }
} | ConvertTo-Json -Depth 6))
$NextEngine = 'engine.zip'
$sources = @(
    [ordered]@{ Name = 'goldfish'; Repo = 'ModAVD/ModAVDGoldfish'; Dir = 'next/goldfish/1'; Head = 'a' * 40; Prev = ''; New = $true }
    [ordered]@{ Name = 'qemu11'; Repo = 'ModAVD/ModAVDQemu'; Dir = ''; Head = 'b' * 40; Prev = ''; New = $true; Upstream = $true
        Branch = 'next/release/0.50'; Tag = 'next-v0.50.0' }
    [ordered]@{ Name = 'qemu11'; Repo = 'ModAVD/ModAVDQemu'; Dir = ''; Head = 'c' * 40; Prev = 'd' * 40; Upstream = $true
        Branch = 'next/release/0.51'; Tag = 'next-v0.51.0'; PrevBranch = 'next/release/0.50' }
)
Write-Plan $sources @()
$text = [IO.File]::ReadAllText($PlanPath)
foreach ($part in @(
        "@{ Name = 'goldfish'; Repo = 'ModAVD/ModAVDGoldfish'; Dir = 'next/goldfish/1'; Head = '$('a' * 40)'; Prev = ''; New = `$true }",
        "@{ Name = 'qemu11'; Repo = 'ModAVD/ModAVDQemu'; Dir = ''; Head = '$('b' * 40)'; Prev = ''; New = `$true; Upstream = `$true; Branch = 'next/release/0.50'; Tag = 'next-v0.50.0' }",
        "@{ Name = 'qemu11'; Repo = 'ModAVD/ModAVDQemu'; Dir = ''; Head = '$('c' * 40)'; Prev = '$('d' * 40)'; Upstream = `$true; Branch = 'next/release/0.51'; Tag = 'next-v0.51.0'; PrevBranch = 'next/release/0.50' }",
        "    Components = @{ extras = '1.0.0'; ime = '1.0.0'; kernelsu = '0.50.0' }",
        "    NextEngine = @{ Version = '0.49.0'; Sha256 = '$('3' * 64)' }",
        "    Window = @{ Sha256 = '$('4' * 64)' }")) {
    Check ($text.Contains($part)) "with the new engine: $($part.Substring(0, [Math]::Min(60, $part.Length)))…"
}

Write-Plan @($gold, $patched) @()
$qPlan = (Import-PowerShellDataFile -LiteralPath $PlanPath).Sources | Where-Object Name -eq 'qemu11'
Check ($qPlan.Head -eq $patched.Head -and $qPlan.Dir -eq 'next/qemu/1' -and -not $qPlan.ContainsKey('Upstream') -and
    $qPlan.Branch -eq 'next/release/0.52' -and $qPlan.Tag -eq 'next-v0.52.1' -and $qPlan.PrevBranch -eq 'next/release/0.52') 'patched QEMU plan survives serialization'

# ================= Get-KernelsuNextDir：新引擎随包的 KernelSU 三个文件从哪取（gh 和 release_tools.py 都换成假的）
$ArtifactRoot = Join-Path $OwnRoot 'ksu-artifacts'
$ManagerRepo = 'mgr'; $KernelsuRepo = 'ksu'; $ReleaseBranch = 'release/0.52'; $TimeoutMinutes = 1; $PollSeconds = 0; $DryRun = $false
function Sha([string]$f) { (Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash.ToLowerInvariant() }
function Warn([string]$m) { Write-Host "   warn $m" }
function Reset-Dir([string]$path) { if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }; New-Item -ItemType Directory -Force $path | Out-Null }
# 假的时钟：等待不真的睡，每次「睡」往前拨 30 秒
$script:Clock = [datetime]'2026-01-01'
function Get-Date { $script:Clock }
function Start-Sleep { $script:Clock = $script:Clock.AddSeconds(30); if ($G.OnSleep) { & $G.OnSleep } }
function Hex([string]$s) { [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::ASCII.GetBytes($s))).ToLowerInvariant() }
$KsuText = @{ 'ksuinit' = 'init'; 'ksud' = 'daemon'; 'kernelsu.ko' = 'module' }
$KoAsset = 'a17-api37-6.12_kernelsu-v3.3.2_kernelsu.ko'
$KsuFull = 'ModAVD/ModAVDKernelSU'
# next-ksu-profile 的输出：$ours 是管理器钉着 ModAVDKernelSU 的模块（否则用上游的）
function Ksu-Info([bool]$ours = $true) {
    $files = [ordered]@{}
    foreach ($n in 'ksuinit', 'ksud') { $files[$n] = @{ name = $n; size = $KsuText[$n].Length; sha256 = (Hex $KsuText[$n]); repo = 'tiann/KernelSU'; tag = 'v3.3.2'; asset = "$n-x86_64" } }
    $files['kernelsu.ko'] = @{ name = 'kernelsu.ko'; size = $KsuText['kernelsu.ko'].Length; sha256 = (Hex $KsuText['kernelsu.ko'])
        repo = $(if ($ours) { $KsuFull } else { 'tiann/KernelSU' }); tag = $(if ($ours) { 'v0.52.0' } else { 'v3.3.2' }); asset = $(if ($ours) { $KoAsset } else { 'lkm.ko' }) }
    @{ profile = @{ version = '3.3.2'; files = $files }; module = $(if ($ours) { @{ commit = 'e' * 40; tag = 'v0.52.0'; tagged = $false } }) } | ConvertTo-Json -Depth 6
}
function Ksu-Run([int]$id, [string]$trigger = 'workflow_dispatch', [string]$status = 'completed', [string]$conclusion = 'success') {
    [pscustomobject]@{ databaseId = $id; event = $trigger; status = $status; conclusion = $conclusion; url = "https://example.invalid/runs/$id"; createdAt = "2026-01-01T00:00:$('{0:d2}' -f $id)Z"; headBranch = 'main' }
}
function Ksu-Artifact([string]$ko = 'module') { @{ $KoAsset = $ko; 'a17-api37-6.12.env' = 'env'; 'SHA256SUMS.txt' = 'sums' } }
$G = @{}
function Reset-Ksu {
    $G.Info = Ksu-Info; $G.Release = $null; $G.Runs = @(); $G.Artifacts = @{}; $G.DraftKo = 'module'; $G.OnDispatch = $null; $G.OnSleep = $null
    $G.Calls = [Collections.Generic.List[string]]::new()
    if (Test-Path -LiteralPath $ArtifactRoot) { Remove-Item -LiteralPath $ArtifactRoot -Recurse -Force }
}
function Invoke-Tool { $G.Calls.Add("tool $($args -join ' ')"); $G.Info }
function Get-GhJson {
    $line = $args -join ' '; $G.Calls.Add("json $line")
    if ($line -like 'release view*') { if ($null -eq $G.Release) { throw 'release not found' }; return $G.Release }
    if ($line -like 'run list*') { return $G.Runs }
    throw "unexpected gh $line"
}
function Invoke-GhRead {
    $line = $args -join ' '; $G.Calls.Add("read $line")
    $to = $args[[Array]::IndexOf($args, '--dir') + 1]
    if ($line -like 'run download*') {
        $files = $G.Artifacts["$($args[2])"]
        if (-not $files) { throw 'no artifact matches any of the names provided' }
        foreach ($n in $files.Keys) { [IO.File]::WriteAllText((Join-Path $to $n), $files[$n]) }
        return
    }
    if ($line -like 'release download*') {
        $asset = $args[[Array]::IndexOf($args, '--pattern') + 1]
        [IO.File]::WriteAllText((Join-Path $to $asset), $(if ($asset -eq $KoAsset) { $G.DraftKo } else { $KsuText[($asset -replace '-x86_64$', '')] }))
        return
    }
    throw "unexpected gh $line"
}
function Invoke-GhChange { $G.Calls.Add("change $($args -join ' ')"); if ($G.OnDispatch) { & $G.OnDispatch } }
function Ksu-Complete([string]$dir) {
    -not @($KsuText.Keys | Where-Object { -not (Test-Path -LiteralPath (Join-Path $dir $_)) -or [IO.File]::ReadAllText((Join-Path $dir $_)) -cne $KsuText[$_] }) -and
    @(Get-ChildItem -LiteralPath $dir).Count -eq 3 -and -not (Test-Path -LiteralPath "$dir.raw")
}
$dispatch = "change workflow run build-ksu-lkm.yml --repo $KsuFull --ref main -f target=a17-api37-6.12"

Reset-Ksu; $G.Info = '{"profile": null, "module": null}'
Check ((Get-KernelsuNextDir 'm.zip') -eq '' -and $G.Calls.Count -eq 1) 'KernelSU: a manager without the bundled profile needs no directory'
Check ($G.Calls[0] -ceq 'tool next-ksu-profile --manager m.zip --manager-repo mgr --release-branch release/0.52 --kernelsu-repo ksu') "KernelSU: asks release_tools.py with the package's manager: $($G.Calls[0])"
Reset-Ksu; $G.Info = Ksu-Info $false
Check ((Get-KernelsuNextDir 'm.zip') -eq '' -and $G.Calls.Count -eq 1) 'KernelSU: the upstream module is downloaded by release_tools.py'
Reset-Ksu; $G.Release = [pscustomobject]@{ isDraft = $false; assets = @([pscustomobject]@{ name = $KoAsset }) }
Check ((Get-KernelsuNextDir 'm.zip') -eq '' -and -not @($G.Calls | Where-Object { $_ -like 'read *' })) 'KernelSU: a published module is downloaded by release_tools.py'

# 草稿里已有模块：取草稿的附件；第二次沿用，不再碰 gh 的下载
Reset-Ksu; $G.Release = [pscustomobject]@{ isDraft = $true; assets = @([pscustomobject]@{ name = $KoAsset }) }
$got = Get-KernelsuNextDir 'm.zip'
Check ($got -and (Ksu-Complete $got)) "KernelSU: the three files from the draft and upstream: $got"
Check ($G.Calls -ccontains "read release download v0.52.0 --repo $KsuFull --pattern $KoAsset --dir $got.raw") 'KernelSU: the module comes from the draft Release'
Check ($G.Calls -ccontains "read release download v3.3.2 --repo tiann/KernelSU --pattern ksud-x86_64 --dir $got.raw") 'KernelSU: ksud comes from the upstream Release'
$before = $G.Calls.Count
Check ((Get-KernelsuNextDir 'm.zip') -eq $got -and -not @($G.Calls | Select-Object -Skip $before | Where-Object { $_ -like 'read *' })) 'KernelSU: a complete directory is reused without downloading'
[IO.File]::WriteAllText((Join-Path $got 'ksud'), 'other!')
Check ((Get-KernelsuNextDir 'm.zip') -eq $got -and (Ksu-Complete $got)) 'KernelSU: a damaged directory is fetched again'

# 没有 Release：取 main 上那个提交手动触发的构建。PR 的运行不算；只编了别的目标的运行里没有这个产物，看下一个
Reset-Ksu
$G.Runs = @((Ksu-Run 14 'pull_request'), (Ksu-Run 13), (Ksu-Run 12)); $G.Artifacts = @{ '14' = (Ksu-Artifact 'wrong!'); '12' = (Ksu-Artifact) }
$got = Get-KernelsuNextDir 'm.zip'
Check ($got -and (Ksu-Complete $got) -and $G.Calls -cnotcontains $dispatch) 'KernelSU: the verified artifact of a manual build on main'
Check (@($G.Calls | Where-Object { $_ -like 'read run download *' }).Count -eq 2 -and ($G.Calls -join "`n") -match "run list --repo $KsuFull --workflow build-ksu-lkm.yml --commit e{40} ") 'KernelSU: runs of that commit, newest first, pull request runs left out'

# 没有可用的运行：试跑停下，正式跑触发一次再取
Reset-Ksu; $G.Runs = @((Ksu-Run 14 'pull_request')); $G.Artifacts = @{ '14' = (Ksu-Artifact) }
$DryRun = $true
Check-Throws { Get-KernelsuNextDir 'm.zip' } '试跑不手动触发' 'KernelSU: a dry run does not start a build'
$DryRun = $false
$G.OnDispatch = { $G.Runs = @((Ksu-Run 15 'workflow_dispatch' 'in_progress' '')) + $G.Runs; $G.OnDispatch = $null; $G.Artifacts['15'] = Ksu-Artifact }
$script:polls = 0
$G.OnSleep = { $script:polls++; if ($script:polls -ge 2) { $G.Runs[0].status = 'completed'; $G.Runs[0].conclusion = 'success' } }
$got = Get-KernelsuNextDir 'm.zip'
Check ($got -and (Ksu-Complete $got) -and @($G.Calls | Where-Object { $_ -ceq $dispatch }).Count -eq 1) "KernelSU: starts one build of the target on main and waits for it ($script:polls waits)"

Reset-Ksu; $G.OnDispatch = { $G.Runs = @((Ksu-Run 16)); $G.OnDispatch = $null }
Check-Throws { Get-KernelsuNextDir 'm.zip' } '没出产物 verified-ksu-lkm-a17-api37-6.12' 'KernelSU: a build without the verified artifact stops'
Reset-Ksu; $G.OnDispatch = { $G.Runs = @((Ksu-Run 17 'workflow_dispatch' 'completed' 'failure')); $G.OnDispatch = $null }
Check-Throws { Get-KernelsuNextDir 'm.zip' } '没出产物' 'KernelSU: a failed build stops'
Reset-Ksu
Check-Throws { Get-KernelsuNextDir 'm.zip' } '5 分钟还没出现' 'KernelSU: a build that never shows up stops'
Reset-Ksu; $G.Runs = @((Ksu-Run 18)); $G.Artifacts = @{ '18' = (Ksu-Artifact 'modulf') }
Check-Throws { Get-KernelsuNextDir 'm.zip' } 'kernelsu\.ko 的大小或 SHA-256 和管理器的清单对不上' 'KernelSU: a module other than the pinned one stops'

if (Test-Path -LiteralPath $OwnRoot) { Remove-Item -LiteralPath $OwnRoot -Recurse -Force }
if ($script:Failures) { Write-Host "$($script:Failures) check(s) failed" -ForegroundColor Red; exit 1 }
Write-Host 'Release-chain checks passed.'
