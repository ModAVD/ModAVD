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
$wanted = @('Test-NextEngineShipped', 'Invoke-ReplayNextGoldfish', 'Invoke-ReplayNextQemu', 'Write-Plan',
    'Get-PatchExport', 'Find-Issues', 'Get-IssuePatchText', 'Get-EngineSummaryLine')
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
$case = Join-Path $OwnRoot 'qemu11'
New-Item -ItemType Directory -Path $case | Out-Null
$SrcRoot = $case
$Output = Join-Path $case 'out'
New-Item -ItemType Directory -Path $Output | Out-Null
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
Check ($entry.Name -eq 'qemu11' -and $entry.Upstream -and $entry.Branch -eq $NextReleaseBranch -and $entry.Tag -eq $NextTag) 'first release: upstream entry with branch and tag'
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
    own = @{ manager = @{ version = '1.0.0' }; extras = @{ version = '1.0.0' }; ime = @{ version = '1.0.0' }; kernelsu = @{ version = 'v1.0.0' } }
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
        "    NextEngine = @{ Version = '0.49.0'; Sha256 = '$('3' * 64)' }",
        "    Window = @{ Sha256 = '$('4' * 64)' }")) {
    Check ($text.Contains($part)) "with the new engine: $($part.Substring(0, [Math]::Min(60, $part.Length)))…"
}

if (Test-Path -LiteralPath $OwnRoot) { Remove-Item -LiteralPath $OwnRoot -Recurse -Force }
if ($script:Failures) { Write-Host "$($script:Failures) check(s) failed" -ForegroundColor Red; exit 1 }
Write-Host 'Release-chain checks passed.'
