#requires -Version 7.3
<#
release-chain.ps1 的离线测试：不跑整条链，从脚本里取出汇总和组包两步、可以单独测的函数（Test-NextEngineShipped、
Invoke-ReplayNextGoldfish、Invoke-ReplayNextQemu、Invoke-ReplayWindow、Write-Plan），用临时目录里现建的小 git 仓库当回放仓库和源码树。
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
# ---- 从 release-chain.ps1 取出要测的函数（汇总和组包的主流程另取）
$tokens = $null; $errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($Chain, [ref]$tokens, [ref]$errors)
if ($errors) { throw "release-chain.ps1 does not parse: $($errors[0].Message)" }
$wanted = @('Invoke-Tool', 'Initialize-ReleaseComponents', 'Read-ReleaseComponents', 'Get-ReleaseVersionLine', 'Invoke-Package', 'Stop-PackageHeadMismatch', 'Get-PackageFingerprint', 'Test-PackageReuse', 'Done', 'Save-State', 'Write-Lf',
    'Assert-ReleaseTools', 'Assert-AttachmentPackage', 'Get-ReleaseBase', 'Get-ReleaseRoute', 'New-ReleaseWorktree', 'Open-ReleaseWorktree', 'Complete-AttachmentRelease', 'Write-ReleaseRecords', 'Test-Privacy', 'Get-TreeHash', 'Get-PackageWorktreeKey', 'Test-PackageWorktree', 'Save-PackageTransition', 'Write-ReleaseCommits', 'Sha',
    'Test-NextEngineShipped', 'Invoke-ReplayNextGoldfish', 'Invoke-ReplayNextQemu', 'Invoke-ReplayNextGfxstream', 'Invoke-ReplayNextLibslirp', 'Invoke-ReplayNextSources', 'Invoke-ReplayNextDependency', 'Invoke-ReplayWindow', 'Write-Plan', 'Get-PatchId', 'Get-DefaultSdk',
    'Get-PatchExport', 'Get-PreviousEngineRegistration', 'ConvertTo-EngineDir', 'Get-PreviousPublishedSeries', 'Get-RegisteredSourceTagHead', 'Get-BuildTrees', 'Get-ByHand', 'Find-Issues', 'Get-IssuePr', 'Get-IncomingPr', 'Get-IssuePatchText', 'Get-EngineSummaryLine',
    'Sync-PackageAfterMerge', 'Restore-PackageDirs', 'Undo-PackageDirs', 'Test-Ancestor', 'Resolve-NextOnlyIncomingHolds', 'Get-IncomingIssueRefs',
    'Invoke-Replay', 'Invoke-ReplayCheckout', 'Invoke-ReplayAm', 'Stop-ReplayAm', 'Open-ReleasePr', 'Fetch-ReleaseBranch',
    'Confirm-WindowRegistration', 'Get-NextSeriesKey', 'Get-CiPackage', 'Assert-CiTools', 'Assert-CiContent', 'Assert-CiPatchRecords', 'Import-CiPackage', 'Invoke-PrivacyScan',
    'Sync-PlatformPackages', 'Read-InputTable', 'Assert-RegisteredInputs', 'Get-CarriedTag', 'Get-PlatformPlan', 'Get-PlatformAssets', 'Get-PrRules', 'Get-PlatformIssues',
    'Save-PreviousComponents', 'Assert-WithoutWindows', 'Confirm-WindowReleaseWorktree', 'Get-ReusedEngineSource', 'Invoke-WithReleaseToken', 'Invoke-GhChange', 'Initialize-Unattended', 'Get-Fork', 'Get-ToolChanges', 'Get-PushedHead', 'Q', 'Parse-Sums', 'Get-RegressionText', 'Get-EngineSourcesOnGitHub', 'Copy-PreviousRecords')
foreach ($f in $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -in $wanted }, $true)) {
    . ([scriptblock]::Create($f.Extent.Text))
}
foreach ($name in $wanted) { if (-not (Get-Command $name -ErrorAction SilentlyContinue)) { throw "Could not extract $name from release-chain.ps1" } }

Check ((Get-ReleaseVersionLine '0.54.0') -ceq '0.54') 'release branch: 0.54.0 keeps the old release line'
Check ((Get-ReleaseVersionLine '1.0.0') -ceq '1.0') 'release branch: 1.0.0 uses the new major'
Check ((Get-ReleaseVersionLine '1.0.4') -ceq '1.0') 'release branch: a 1.x repack stays on its release line'
foreach ($bad in '1.0', '01.0.0', '1.00.0', '1.0.0-rc') {
    Check-Throws { Get-ReleaseVersionLine $bad } 'X\.Y\.Z' "release branch: rejects $bad"
}

# ---- 组包输出里的两个包和列着它们的 snapshot.json
function Write-Packages {
    $packages = @(foreach ($full in $false, $true) { @{ file = "ModAVD-$Version-win-x64$(if ($full) { '-full' }).zip"; platform = 'win-x64'; full = $full } })
    [IO.File]::WriteAllText((Join-Path $Output 'snapshot.json'), (@{ packages = $packages } | ConvertTo-Json -Depth 4))
    foreach ($p in $packages) { [IO.File]::WriteAllText((Join-Path $Output $p.file), 'bundle') }
}
# ---- 发版链里的辅助函数：真的 git 版本，输出/stub 版本
function Ok([string]$m) { Write-Host "   ok  $m" }
function Note([string]$m) { Write-Host "   $m" }
function Stop-Chain([string]$m) { throw $m }

function Invoke-Git { $dir = $args[0]; $rest = @($args | Select-Object -Skip 1); $o = & $GitExe -C $dir @rest; if ($LASTEXITCODE) { throw "git -C $dir $($rest -join ' ') returned $LASTEXITCODE" }; $o }
function Try-Git { $dir = $args[0]; $rest = @($args | Select-Object -Skip 1); $o = & $GitExe -C $dir @rest 2>$null; if ($LASTEXITCODE) { return $null }; $o }
$script:CurrentStage = 'test'
# GitHub 只有 Find-Issues 用：没有联网，issue 是开着的、时间线上没有修它的 PR（只能靠补丁提交说明里的 ModAVD/ModAVD#N 找到）
function Get-GhJson { [pscustomobject]@{ state = 'OPEN'; title = 'a fix in the new engine' } }
function Invoke-GhRead { @() }
$Org = 'ModAVD'
$IssuesFile = ''
$Wt = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$ComponentSelection = Join-Path $PSScriptRoot 'fixtures/components.resolved.fixture.json'

$Tool = Join-Path $PSScriptRoot 'release_tools.py'
$History = Join-Path $OwnRoot 'history'
# Resolution arguments sent by the release chain; fixtures never contact GitHub.
& {
    $ComponentSelection = Join-Path $OwnRoot 'resolved-fixture.json'
    $Version = '1.0.0'; $ComponentsDir = ''; $ResolvedComponents = ''
    $NoFetch = $false; $RefreshComponents = $false
    $seen = [Collections.Generic.List[object]]::new()
    $Python = { $seen.Add($args) }
    $LASTEXITCODE = 0
    Initialize-ReleaseComponents
    Check ($seen[0].Contains('resolve-components') -and -not $seen[0].Contains('--refresh-components')) 'chain resolves once without refreshing by default'
    $RefreshComponents = $true
    Initialize-ReleaseComponents
    Check ($seen[1].Contains('--refresh-components')) 'chain forwards explicit component refresh'
    $State = @{remoteWriteStarted = $true}
    Check-Throws { Initialize-ReleaseComponents } 'ReviewedHead' 'refresh cannot replace a candidate after a remote write'
    $State = @{}; $ReviewedHead = 'f' * 40
    Check-Throws { Initialize-ReleaseComponents } 'ReviewedHead' 'refresh cannot reuse its regression head'
    $RefreshComponents = $false; $ReviewedHead = $null; $RequiredManagerPr = @(41)
    $NoFetch = $true; $ResolvedComponents = 'existing selection'
    Initialize-ReleaseComponents
    Check ($seen[2].Contains('--required-manager-pr') -and $seen[2].Contains('41') -and $seen[2].Contains('--offline-components') -and $seen[2].Contains('existing selection')) 'chain imports the requested component table offline'
}

# Exercise the real standalone component-selection block with only its Python invocation stubbed.
& {
    $standalone = Join-Path $PSScriptRoot 'release.ps1'
    $releaseAst = [System.Management.Automation.Language.Parser]::ParseFile($standalone, [ref]$null, [ref]$null)
    $resolution = @($releaseAst.EndBlock.Statements | Where-Object {
        $_.Extent.Text.StartsWith('if ($RefreshComponents -and ($ResolvedComponents -or $ComponentsDir))') -or
        $_.Extent.Text.StartsWith('if (-not $ResolvedComponents)')
    })
    Check ($resolution.Count -eq 2) 'extract standalone resolved component selection'
    $select = [scriptblock]::Create(($resolution.Extent.Text -join [Environment]::NewLine))
    $root = $OwnRoot; $Repository = $Wt; $out = Join-Path $OwnRoot 'package'
    $version = '0.54.2'; $ResolvedComponents = $ComponentsDir = ''
    $seen = [Collections.Generic.List[object]]::new()
    function Run-Python([string[]]$Arguments) { $seen.Add($Arguments) }
    function Test-Inside { $false }
    $RefreshComponents = $false
    . $select
    Check ($ResolvedComponents -ceq (Join-Path $root 'components-v0.54.2.resolved.json') -and
        -not $seen[0].Contains('--refresh-components')) 'standalone reuses its versioned table by default'
    $ResolvedComponents = ''; $RefreshComponents = $true
    . $select
    Check ($seen[1].Contains('--refresh-components')) 'standalone explicitly refreshes the same versioned table'
    Check-Throws { . $select } 'requires online resolution' 'standalone refuses refresh of supplied table'
    $ResolvedComponents = ''; $ComponentsDir = $OwnRoot
    Check-Throws { . $select } 'requires online resolution' 'standalone refuses refresh of offline cache'
    Check ($seen.Count -eq 2) 'invalid refresh does not invoke Python'
}

# The startup window gate forwards a reuse package (and must-rebuild) to release_tools.py only when given.
& {
    $NextOnly = $false; $Version = '1.0.1'; $Output = 'fixture output'; $Tool = 'fixture tool'
    $WindowArchive = 'window.zip'; $WindowManifest = 'window.json'; $WindowSource = 'checkout'; $WindowBaseline = 'baseline'
    $RequireRebuiltEngine = $false; $WindowReusePackage = ''
    $seen = [Collections.Generic.List[object]]::new()
    $Python = { $seen.Add(@($args)); 'registered' }
    $LASTEXITCODE = 0
    Confirm-WindowRegistration 'content'
    Check (-not $seen[0].Contains('--window-reuse-package') -and -not $seen[0].Contains('--require-rebuilt-engine')) 'window gate: a rebuilt window passes no reuse arguments'
    $WindowReusePackage = 'ModAVD-1.0.0-win-x64.zip'; $RequireRebuiltEngine = $true
    Confirm-WindowRegistration 'content'
    $argv = $seen[1]
    Check ($argv.Contains('--window-reuse-package') -and $argv[$argv.IndexOf('--window-reuse-package') + 1] -ceq $WindowReusePackage -and
        $argv.Contains('--require-rebuilt-engine')) 'window gate: the reuse package and must-rebuild reach release_tools.py'
}

# Stop before changelog / issue planning for linked, unacknowledged holds; use the same explicit set on retry.
& {
    $Wt = $WindowArchive = $WindowManifest = $WindowSource = $NextEngine = $NextEngineManifest = $WindowBaseline = 'fixture'
    $Version = '1.0.0'
    $Python = (Get-Command python -CommandType Application | Select-Object -First 1).Source
    $Tool = Join-Path $OwnRoot 'incoming-plan-fixture.py'
    $contents = @(
        'import json, sys'
        'held = "--keep-incoming=classic-topic" in sys.argv'
        'print(json.dumps([] if held else [dict(topic="classic-topic", fragments=[], prs=[123], refs=False)]))'
    )
    [IO.File]::WriteAllLines($Tool, $contents)
    function Get-GhJson { @{ body = 'Refs ModAVD/ModAVD#129' } }
    $message = ''
    try { Resolve-NextOnlyIncomingHolds @() | Out-Null } catch { $message = $_.Exception.Message }
    Check ($message -match 'classic-topic.*-KeepIncoming classic-topic') 'incoming plan: a deferred PR Ref stops before notes and issue planning'
    $holds = @(Resolve-NextOnlyIncomingHolds @('classic-topic'))
    Check ($holds.Count -eq 1 -and $holds[0] -ceq 'classic-topic') 'incoming plan: explicit retry passes the same hold to notes and issues'
    function Get-GhJson { @{ body = 'no issue link' } }
    $script:IncomingWarnings = @()
    function Warn([string]$m) { $script:IncomingWarnings += $m }
    $holds = @(Resolve-NextOnlyIncomingHolds @())
    Check ($holds.Count -eq 1 -and $holds[0] -ceq 'classic-topic') 'incoming plan: an unlinked Classic topic is automatically held in both stages'
    Check ($IncomingWarnings.Count -eq 1 -and $IncomingWarnings[0] -match 'classic-topic') 'incoming plan: warn which Classic topics were retained automatically'
    [IO.File]::WriteAllLines($Tool, $contents + 'print("benign fixture warning from Python stderr", file=sys.stderr)')
    $holds = @(Resolve-NextOnlyIncomingHolds @())
    Check ($holds.Count -eq 1 -and $holds[0] -ceq 'classic-topic') 'incoming plan: parse valid stdout JSON despite a benign stderr diagnostic'

    # Even valid stdout is not trustworthy when the child process failed.
    [IO.File]::WriteAllLines($Tool, $contents + @('print("fixture failure from Python stderr", file=sys.stderr)', 'sys.exit(23)'))
    Check-Throws { Resolve-NextOnlyIncomingHolds @('classic-topic') } 'release_tools\.py 返回 23' 'incoming plan: a nonzero exit still stops before parsing valid stdout'
    $contents = @(
        'import json, sys'
        'held = "--keep-incoming=classic-topic" in sys.argv'
        'print(json.dumps([] if held else [dict(topic="classic-topic", fragments=[], prs=[], refs=False, unresolved_fragments=["changelog.d/original.fix.md"])]))'
    )
    [IO.File]::WriteAllLines($Tool, $contents)
    Check-Throws { Resolve-NextOnlyIncomingHolds @() } 'original\.fix\.md.*-KeepIncoming classic-topic' 'incoming plan: an untraceable missing fragment stops before notes and issue planning'
    $holds = @(Resolve-NextOnlyIncomingHolds @('classic-topic'))
    Check ($holds.Count -eq 1 -and $holds[0] -ceq 'classic-topic') 'incoming plan: explicit hold still works after unresolved rename warning'
}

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

# The extracted production functions use the real local release tools unless a fixture overrides them.
$Python = (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$ToolRoot = $PSScriptRoot
$Tool = Join-Path $ToolRoot 'release_tools.py'
# ================= 工具检出
& {
    $repo = New-Repo (Join-Path $OwnRoot 'caller')
    $ToolRoot = Join-Path $repo 'tools/pubrel'
    $head = Add-Commit $repo 'tools/pubrel/tool' 'clean' 'tool'
    Invoke-Git $repo update-ref refs/remotes/upstream/main $head
    $DryRun = $false
    Assert-ReleaseTools
    Add-Commit $repo 'scripts/check' 'new' 'ahead' | Out-Null
    Check-Throws { Assert-ReleaseTools } 'upstream/main' 'real release requires current main'
    $DryRun = $true
    Assert-ReleaseTools
    [IO.File]::WriteAllText((Join-Path $repo 'scripts/untracked'), 'dirty')
    Check-Throws { Assert-ReleaseTools } '未提交' 'dry runs reject dirty tools too'
    # release.yml：main 可以前进，工具不能变
    Remove-Item (Join-Path $repo 'scripts/untracked')
    $DryRun = $false; $Unattended = $true
    $here = "$(Invoke-Git $repo rev-parse HEAD)".Trim()
    Add-Commit $repo 'README.md' 'new' 'only docs' | Out-Null
    $docs = Add-Commit $repo 'tools/pubrel/test_x.py' 'new' 'only a test'
    $tools = Add-Commit $repo 'scripts/check' 'newer' 'other tools'
    & $GitExe -C $repo checkout -q --detach $here
    Invoke-Git $repo update-ref refs/remotes/upstream/main $docs
    Assert-ReleaseTools
    Invoke-Git $repo update-ref refs/remotes/upstream/main $tools
    Check-Throws { Assert-ReleaseTools } 'main 上的发版工具在这次运行开始以后变了' 'unattended: other tools on main stop the run'
    $PackageRun = '7'
    Assert-ReleaseTools   # 包已经拼好，由 Assert-CiTools 核
    Assert-CiTools @{ tools = $docs }
    Check-Throws { Assert-CiTools @{ tools = $tools } } '用的发版工具和这次的不同' 'unattended: the package has to be made with the tools that are here'
    Invoke-Git $repo update-ref refs/remotes/upstream/main $head
    Check-Throws { Assert-ReleaseTools } '不在 main 上' 'unattended: the tools have to be on main'
    Check-Throws { Assert-CiTools @{ tools = $docs } } '不在 main 上' 'unattended: those of the package as well'
}

# ================= release.yml 跑的 -Unattended
Write-Host '== -Unattended'
& {
    $run = { param([string[]]$more) (& pwsh -NoProfile -File $Chain -Build 0.53 -Version 0.60.1 -Unattended @more 2>&1 | Out-String) -replace '\s+', '' }
    foreach ($option in @(@('-Note', 'x'), @('-Hold', 'x'), @('-IssuesFile', 'x'), @('-WindowArchive', 'x'), @('-MinorReason', 'x'), @('-ReviewedHead', ('a' * 40)))) {
        $said = & $run (@('-NextOnly', '-WorkRoot', $OwnRoot) + $option)
        Check ($LASTEXITCODE -and $said.Contains("-Unattended不和$($option[0])一起用")) "unattended: $($option[0]) is refused"
    }
    & $run @('-NextOnly') | Out-Null
    Check ($LASTEXITCODE -ne 0) 'unattended: a work folder has to be named'
}
& {
    $Unattended = $true
    $repo = $Repository = New-Repo (Join-Path $OwnRoot 'unattended')
    $WorkRoot = Join-Path $OwnRoot 'unattended-work'; New-Item -ItemType Directory $WorkRoot | Out-Null
    $Utf8 = [Text.UTF8Encoding]::new($false); $Version = '0.60.1'
    $ReleaseBranch = 'release/0.60'; $RelBranch = 'release-prep/0.60.1'
    $ComponentSelection = Join-Path $WorkRoot 'components.resolved.json'
    $base = Add-Commit $repo 'a' 'a' 'base'
    $Route = @{ Head = $base }
    $names = 'GIT_AUTHOR_NAME', 'GIT_AUTHOR_EMAIL', 'GIT_AUTHOR_DATE', 'GIT_COMMITTER_NAME', 'GIT_COMMITTER_EMAIL', 'GIT_COMMITTER_DATE'
    try {
        $GhExe = { if ($args[1] -cne 'repos/ModAVD/ModAVD/git/ref/heads/release-prep/0.60.1') { throw "unexpected $args" }; $global:LASTEXITCODE = $answer[0]; $answer[1] }
        $answer = 1, 'gh: Not Found (HTTP 404)'
        $show = { param($sha) @(0, (@{ ref = "refs/heads/$RelBranch"; object = @{ sha = $sha } } | ConvertTo-Json -Compress)) }
        Check-Throws { Initialize-Unattended } '还没有 release/0.60' 'unattended: without its branch a version cannot continue a line'
        & {
            $Version = '0.61.0'; $ReleaseBranch = 'release/0.61'
            $script:ResolvedComponents = ''
            Initialize-Unattended
            Check (-not $script:ResolvedComponents) 'unattended: the first version of a line starts from main, its branch comes later'
        }
        Invoke-Git $repo update-ref "refs/remotes/upstream/$ReleaseBranch" $base
        $script:ResolvedComponents = ''
        Initialize-Unattended
        Check (-not $script:ResolvedComponents) 'unattended: nothing pushed yet, the components are chosen'
        $made = foreach ($i in 1, 2) {
            & $GitExe -C $repo checkout -q --detach $base
            New-Item -ItemType Directory -Force (Join-Path $repo 'release') | Out-Null
            Write-Lf (Join-Path $repo 'release/0.60.1.components.json') "{`n  `"x`": 1`n}`n"
            & $GitExe -C $repo add -A; & $GitExe -C $repo commit -q -m notes
            Start-Sleep -Milliseconds 1100
            Invoke-Git $repo rev-parse HEAD
        }
        Check ($made[0] -ceq $made[1]) 'unattended: the same content is the same commit, whenever it is made'
        # 本地引用名不可信：在 Windows 上它可能是只差大小写的另一条分支
        Invoke-Git $repo update-ref "refs/remotes/upstream/$RelBranch" $made[0]
        Initialize-Unattended
        Check (-not $script:ResolvedComponents) 'unattended: only what GitHub says about the branch counts'
        $answer = 1, 'gh: Server Error (HTTP 502)'
        Check-Throws { Initialize-Unattended } '查不到 release-prep' 'unattended: an error is not a missing branch'
        $answer = 0, '{"ref":"refs/heads/Release-prep/0.60.1","object":{"sha":"aa"}}'
        Check-Throws { Initialize-Unattended } '认不出' 'unattended: nor is another branch the one'
        $answer = & $show $made[0]
        Initialize-Unattended
        Check ([IO.File]::ReadAllText($script:ResolvedComponents) -ceq "{`n  `"x`": 1`n}`n") 'unattended: the components that were pushed are taken again, byte for byte'
        Check ($null -eq $script:PushedIssues) 'unattended: before the records are pushed the issues are looked up'
        function Get-GhJson { throw 'nothing is asked again' }
        Add-Commit $repo 'release/0.60.1.SHA256SUMS.txt' 'first package' 'sums' | Out-Null
        foreach ($case in @('[]', ''), @('[{"issue": 7, "prs": ["ModAVD#5", "ModAVD#6"], "kind": "close", "note": ""}, {"issue": 9, "prs": [], "kind": "hold", "note": "wait"}]', '7 close ModAVD#5,ModAVD#6 |9 hold  wait')) {
            $answer = & $show (Add-Commit $repo 'release/0.60.1.issues.json' "{`"issues`": $($case[0])}" 'records')
            Initialize-Unattended
            $taken = Find-Issues @()
            Check ((@($taken | ForEach-Object { "$($_.Issue) $($_.Kind) $($_.Prs -join ',') $($_.Note)" }) -join '|') -ceq $case[1]) "unattended: the $(@($taken).Count) issues are those that were pushed, whatever happened to them since"
        }
        # 合进了发版分支却没算数的：重新选
        $Route.Head = Add-Commit $repo 'b' 'b' 'something else in the release branch'
        $script:ResolvedComponents = ''
        Initialize-Unattended
        Check (-not $script:ResolvedComponents -and $null -eq $script:PushedIssues) 'unattended: a merge that did not count is made anew from the start'
        # 重做时先推的只有内容，旧记录是从发版分支带来的
        $answer = & $show (Add-Commit $repo 'release/0.60.1.components.json' '{"x": 2}' 'content again')
        Initialize-Unattended
        Check ($script:ResolvedComponents -and $null -eq $script:PushedIssues) 'unattended: the issues of a merge that did not count are looked up again'
        $answer = & $show (Add-Commit $repo 'release/0.60.1.SHA256SUMS.txt' 'second package' 'records again')
        Initialize-Unattended
        Check (@($script:PushedIssues).Count -eq 2) 'unattended: until the records of this time are pushed'
        Check ((Get-Fork $repo) -ceq 'ModAVD') 'unattended: the release branch is in the main repository'
    } finally {
        foreach ($name in $names) { Remove-Item "env:$name" -ErrorAction Ignore }
        Remove-Variable -Scope Script -Name ResolvedComponents, PushedIssues -ErrorAction Ignore
    }
}
& {
    # 做到一半发版分支进了提交：runner 上没人能去合，写明怎么重来
    $Unattended = $true; $Version = '0.60.1'
    $ReleaseBranch = 'release/0.60'; $RelBranch = 'release-prep/0.60.1'
    $Repository = New-Repo (Join-Path $OwnRoot 'moved'); $Wt = Join-Path $OwnRoot 'moved-wt'
    $base = Add-Commit $Repository 'a' 'a' 'base'
    $Route = @{ Head = $base; Attachments = $false }
    Invoke-Git $Repository update-ref "refs/remotes/upstream/$ReleaseBranch" $base
    Invoke-Git $Repository worktree add -q -b $RelBranch $Wt $base | Out-Null
    Invoke-Git $Repository update-ref "refs/remotes/upstream/$ReleaseBranch" (Add-Commit $Repository 'b' 'b' 'more')
    Check-Throws { Confirm-WindowReleaseWorktree } '^(?!.*git -C).*进了提交：关掉发版 PR（有的话）、删掉 release-prep/0\.60\.1，再点一次' 'unattended: the release branch moved on, start over'
}
& {
    # 只有改 GitHub 的命令用发布的令牌
    $GhExe = { "$($env:GH_TOKEN)|$args"; $global:LASTEXITCODE = 0 }
    $DryRun = $false
    $kept = $env:GH_TOKEN, $env:RELEASE_TOKEN
    try {
        $env:GH_TOKEN = 'reading'; $env:RELEASE_TOKEN = 'writing'
        Check ((Invoke-GhChange api x -f 'a=b') -ceq 'writing|api x -f a=b' -and $env:GH_TOKEN -ceq 'reading') 'a change has the release token, and only the change'
        try { Invoke-WithReleaseToken { throw 'x' } } catch { }
        Check ($env:GH_TOKEN -ceq 'reading') 'also when it fails'
        Remove-Item env:RELEASE_TOKEN
        Check ((Invoke-GhChange api x) -ceq 'reading|api x') 'without a release token there is one identity, as on the maintainer''s computer'
    } finally { $env:GH_TOKEN, $env:RELEASE_TOKEN = $kept }
}
& {
    # 沿用的源码问 GitHub 核
    $NoFetch = $false
    $engine = [pscustomobject]@{ series = @([pscustomobject]@{ repo = 'third_party/qemu'; dir = 'engine/qemu/1'; base = 'b' * 40; tree = 'c' * 40; patches = 22 }) }
    $answer = @{ sha = 'd' * 40; tree = 'c' * 40; status = 'ahead'; ahead = 22 }
    function Get-GhJson {
        if ($args[1] -ceq 'repos/ModAVD/ModAVDQemu/commits/tags/next-v0.60.0') { return [pscustomobject]@{ sha = $answer.sha; commit = [pscustomobject]@{ tree = [pscustomobject]@{ sha = $answer.tree } } } }
        if ($args[1] -ceq "repos/ModAVD/ModAVDQemu/compare/$('b' * 40)...$($answer.sha)?per_page=1") { return [pscustomobject]@{ status = $answer.status; ahead_by = $answer.ahead } }
        throw "unexpected $args"
    }
    $got = Get-ReusedEngineSource $engine 'qemu11' 'ModAVD/ModAVDQemu' 'third_party/qemu' 'next-v0.60.0'
    Check ($got.Head -ceq 'd' * 40 -and $got.Reused -and $got.Tag -ceq 'next-v0.60.0' -and $got.Dir -ceq 'engine/qemu/1') 'a carried source is checked without a clone'
    foreach ($wrong in @{ tree = 'e' * 40 }, @{ ahead = 21 }, @{ status = 'diverged' }) {
        $good = $answer.Clone(); foreach ($k in $wrong.Keys) { $answer[$k] = $wrong[$k] }
        Check-Throws { Get-ReusedEngineSource $engine 'qemu11' 'ModAVD/ModAVDQemu' 'third_party/qemu' 'next-v0.60.0' } '树、基线或补丁数对不上' "another $($wrong.Keys) stops"
        $answer = $good
    }
}

# ================= 进包目录、附件、回归头
& {
    $WorkRoot = Join-Path $OwnRoot 'attachments'
    $Repository = New-Repo (Join-Path $WorkRoot 'repo')
    $Wt = Join-Path $WorkRoot 'ModAVD'
    $Version = '1.0.0'
    $ReleaseBranch = $PrevBranch = 'release/1.0'
    $RelBranch = ''
    $Sdk = $WorkRoot
    $info = Join-Path $Sdk 'build-info.json'
    [IO.File]::WriteAllText($info, '{}')
    Add-Commit $Repository 'patches/series.json' '[]' 'series' | Out-Null
    Add-Commit $Repository 'patches/BASE.md' 'old' 'registration' | Out-Null
    $prevTag = Add-Commit $Repository 'package/one' 'original' 'base'
    $head = Add-Commit $Repository 'tools/pubrel/release-pr.ps1' "throw 'old tool ran'" 'tools only'
    Invoke-Git $Repository update-ref "refs/remotes/upstream/$ReleaseBranch" $head
    [IO.File]::WriteAllText($info, '{"window_build":{"version":"1.0.0"}}')
    Check (-not (Get-ReleaseRoute).Attachments) 'a window rebuilt for this package requires a release PR'
    [IO.File]::WriteAllText($info, '{}')
    $WindowArchive = Join-Path $WorkRoot 'window.zip'
    $WindowManifest = Join-Path $WorkRoot 'window.json'
    [IO.File]::WriteAllText($WindowManifest, '{"version":"1.0.0"}')
    Check (-not (Get-ReleaseRoute).Attachments) 'an independent window built for this package requires a release PR'
    [IO.File]::WriteAllText($WindowManifest, '{"version":"0.9.0"}')
    Check ((Get-ReleaseRoute).Attachments) 'an independent window reused from an earlier release keeps the attachment route'
    $WindowArchive = $WindowManifest = $null
    $Route = Get-ReleaseRoute
    Check ($Route.Attachments -and $Route.Head -ceq $head) 'tools-only change keeps the release head'
    Open-ReleaseWorktree
    $Output = Join-Path $WorkRoot 'out'
    $config = Join-Path $WorkRoot 'config'
    $PlanPath = Join-Path $WorkRoot 'plan.psd1'
    $StatePath = Join-Path $WorkRoot 'state.json'
    $Utf8 = [Text.UTF8Encoding]::new($false)
    $State = @{ stages = @{} }
    $PwshExe = (Get-Command pwsh -CommandType Application | Select-Object -First 1).Source
    New-Item -ItemType Directory -Force $config, (Join-Path $Output 'source') | Out-Null
    foreach ($name in 'release-notes.md','SHA256SUMS.txt','release-assets.json','source/SHA256SUMS.txt','source/engine-sources.json') {
        Write-Lf (Join-Path $Output $name) '{}'
    }
    Write-Lf (Join-Path $Output 'snapshot.json') '{"own":{"manager":{"version":"1.0.0"}}}'
    Write-Lf (Join-Path $config 'changelog.json') '[]'
    Write-Lf (Join-Path $config 'changelog-held.json') '{}'
    Copy-Item (Join-Path $Wt 'patches') $Output -Recurse
    New-Item -ItemType Directory (Join-Path $Output 'logs') | Out-Null
    Write-Lf (Join-Path $Output 'logs/patch-dirs.json') '{"qemu":{"dir":"new","new":true}}'
    Check-Throws { Assert-AttachmentPackage } 'RequireReleasePr' 'reject new patch directories'
    Write-Lf (Join-Path $Output 'logs/patch-dirs.json') '{}'
    Add-Content (Join-Path $Output 'patches/BASE.md') 'new row'
    Check-Throws { Assert-AttachmentPackage } 'RequireReleasePr' 'reject new registration'
    Copy-Item (Join-Path $Wt 'patches/BASE.md') (Join-Path $Output 'patches') -Force
    New-Item -ItemType Directory (Join-Path $Wt 'manifests') | Out-Null
    Write-Lf (Join-Path $Wt 'manifests/new.xml') 'new'
    Check-Throws { Assert-AttachmentPackage } 'RequireReleasePr' 'reject generated manifest'
    Remove-Item -LiteralPath (Join-Path $Wt 'manifests/new.xml')
    Write-Plan @() @()
    Complete-AttachmentRelease @() @()
    $ReviewedHead = $head
    Complete-AttachmentRelease @() @()
    $plan = Import-PowerShellDataFile $PlanPath
    Check ($plan.ReleasePr -eq 0 -and $plan.ReleaseHead -ceq $head -and $plan.ReviewedHead -ceq $head -and
        (Invoke-Git $Wt rev-parse HEAD) -ceq $head -and -not (Invoke-Git $Wt branch --show-current) -and
        -not (Invoke-Git $Wt branch --list "release-prep/$Version") -and -not (Invoke-Git $Wt status --porcelain)) 'no prep branch, PR or commit, tag target is unchanged'
    Check ((Get-ChildItem (Join-Path $WorkRoot 'release') -File).Count -eq 9 -and
        $plan.RecordHashes -ceq (Get-TreeHash (Join-Path $WorkRoot 'release'))) 'plan binds all nine attachments'
    $PreviousDir = Join-Path $WorkRoot 'release'
    $prevTag = 'v1.0.0'
    Write-Lf (Join-Path $PreviousDir '1.0.0.engine-sources.json') '{"tag":"v0.54.1"}'
    Check ((Get-PreviousEngineRegistration).tag -ceq 'v0.54.1') 'previous engine registration from attachment'
    Write-Lf (Join-Path $Output 'SHA256SUMS.txt') 'repack'
    Check-Throws { Complete-AttachmentRelease @() @() } '重新回归' 'cannot reuse review for changed ZIPs on the same head'
    $ReviewedHead = ''
    Remove-Item -LiteralPath (Join-Path $Output 'source/engine-sources.json')
    Complete-AttachmentRelease @() @()
    Check (-not (Test-Path (Join-Path $WorkRoot "release/$Version.engine-sources.json"))) 'stale engine attachment removed'
    $prevTag = $head
    foreach ($name in 'window-source-lock.json', 'window-runtime-files.txt') {
        $head = Add-Commit $Repository "tools/build/$name" 'changed' $name
        Invoke-Git $Repository update-ref "refs/remotes/upstream/$ReleaseBranch" $head
        Check (-not (Get-ReleaseRoute).Attachments) "$name changes require a PR"
        $prevTag = $head
    }
    $head = Add-Commit $Repository 'package/one' 'new' 'package change'
    Invoke-Git $Repository update-ref "refs/remotes/upstream/$ReleaseBranch" $head
    $Route = Get-ReleaseRoute
    $Wt = Join-Path $WorkRoot 'changed'
    $RelBranch = "release-prep/$Version"
    Open-ReleaseWorktree
    Check (-not $Route.Attachments -and (Invoke-Git $Wt branch --show-current) -ceq $RelBranch) 'package change takes the release PR path'
}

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
    New-Item -ItemType Directory -Force (Join-Path $Wt 'tools/pubrel/config'), (Join-Path $Wt 'package/LICENSES') | Out-Null
    $pinFixture = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'config/components.json'))
    $Changelog = Join-Path $Wt 'tools/pubrel/config/changelog.json'
    [IO.File]::WriteAllText($Changelog, '[]')
    [IO.File]::WriteAllText((Join-Path $Wt 'tools/pubrel/config/components.json'), $pinFixture)
    [IO.File]::WriteAllText((Join-Path $Sdk 'build-info.json'), '{}')
    $Utf8 = [Text.UTF8Encoding]::new($false)
    $Components = @{}; $files = @{}; $DryRun = $true
    function Invoke-Git {}
    function Try-Git {}
    function Get-LatestTag { 'v0.51.1' }
    $PrivateRules = Join-Path $WorkRoot 'selected rules.json'
    [IO.File]::WriteAllText($PrivateRules, '{}')
    $engine = Join-Path $Sdk 'emulator/lib/example.dll'
    New-Item -ItemType Directory -Force (Split-Path $engine -Parent) | Out-Null
    [IO.File]::WriteAllText($engine, 'first')
    $calls = @{}
    $PwshExe = { $calls[(Split-Path $args[2] -Leaf)] = $args }
    $LASTEXITCODE = 0
    $MinorReason = '新引擎改用 Google Play 正式版系统镜像'
    $Scanner = $WorkRoot
    $Python = { $calls.scan = $args[5] }
    Test-Privacy @('body')
    Invoke-Package $files
    $argv = $calls['release.ps1']
    Check ($calls.scan -ceq $PrivateRules -and $argv.Contains('-PrivateRules') -and
        $argv[$argv.IndexOf('-PrivateRules') + 1] -ceq $PrivateRules) 'outer scan and release.ps1 use the selected rules file'
    foreach ($name in @('release.ps1')) {
        $argv = $calls[$name]
        Check ($argv -and $argv.Contains('-MinorReason') -and $argv[$argv.IndexOf('-MinorReason') + 1] -ceq $MinorReason) "$name receives the reason as one argument"
    }
    $StatePath = Join-Path $WorkRoot 'chain-state.json'
    $State = @{ stages = @{} }
    $fp = Get-PackageFingerprint $files
    Done 'package' @{ fingerprint = $fp.hash; inputs = $fp.inputs; output = $Output }
    $pk = (Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json -AsHashtable).stages.package
    Check ($pk.data.inputs.minor_reason -ceq $MinorReason) 'state records the reason'
    $savedMinorReason = $MinorReason
    $MinorReason = ''
    $MajorReason = 'new major with spaces'
    Invoke-Package $files
    $majorArgv = $calls['release.ps1']
    Check ($majorArgv.Contains('-MajorReason') -and $majorArgv[$majorArgv.IndexOf('-MajorReason') + 1] -ceq $MajorReason) 'the leaf packager receives MajorReason as one argument'
    $majorFp = Get-PackageFingerprint $files
    Check ($majorFp.inputs.major_reason -ceq $MajorReason) 'the fingerprint records the major reason'
    $MajorReason = 'different major reason'
    Check ((Get-PackageFingerprint $files).hash -cne $majorFp.hash) 'a different major reason requires a fresh package'
    $MajorReason = ''
    $MinorReason = $savedMinorReason
    New-Item -ItemType Directory -Path $Output | Out-Null
    New-Item -ItemType File -Path (Join-Path $Output '.modavd-release.json') | Out-Null
    Check (-not (Test-PackageReuse $pk (Get-PackageFingerprint $files))) 'an output without a snapshot is packaged again'
    Write-Packages
    Check (Test-PackageReuse $pk (Get-PackageFingerprint $files)) 'same reason reuses the package'
    foreach ($suffix in '', '-full') {
        $kept = Join-Path $Output "ModAVD-$Version-win-x64$suffix.zip"
        Remove-Item -LiteralPath $kept
        Check (-not (Test-PackageReuse $pk (Get-PackageFingerprint $files))) "not reused without $(Split-Path $kept -Leaf)"
        Write-Packages
    }
    $stamp = [IO.File]::GetLastWriteTimeUtc($engine)
    [IO.File]::WriteAllText($engine, 'other')
    [IO.File]::SetLastWriteTimeUtc($engine, $stamp)
    $changed = Get-PackageFingerprint $files
    Check ($changed.hash -ne $fp.hash -and -not (Test-PackageReuse $pk $changed)) 'same size and time, changed SDK content requires repackaging'
    [IO.File]::WriteAllText($engine, 'first')
    [IO.File]::WriteAllText($PrivateRules, '{"rules":{}}')
    $changed = Get-PackageFingerprint $files
    Check ($changed.hash -ne $fp.hash -and -not (Test-PackageReuse $pk $changed)) 'new rules at the same path require repackaging'
    Invoke-Package $files
    Check ($calls['release.ps1'].Contains('-NoPrivacyCache')) 'a rules change forces a full scan'
    [IO.File]::WriteAllText($PrivateRules, '{}')
    $ComponentSelection = Join-Path $WorkRoot 'components.resolved.json'
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'fixtures/components.resolved.fixture.json') -Destination $ComponentSelection
    $initial = Get-PackageFingerprint
    [IO.File]::AppendAllText($ComponentSelection, [Environment]::NewLine)
    Check ($initial.hash -cne (Get-PackageFingerprint).hash) 'a changed resolved table requires repackaging'
    $ComponentSelection = Join-Path $PSScriptRoot 'fixtures/components.resolved.fixture.json'
    $NoNextBridge = $true
    Invoke-Package
    $argv = $calls['release.ps1']
    Check ($argv.Contains('-NoNextBridge') -and $fp.hash -cne (Get-PackageFingerprint).hash) 'the Next bridge opt-out requires repackaging'
    $NoNextBridge = $false
    $WindowArchive = Join-Path $WorkRoot 'window fixture.zip'
    $WindowManifest = Join-Path $WorkRoot 'window fixture.json'
    $WindowSource = Join-Path $WorkRoot 'source fixture'
    [IO.File]::WriteAllText($WindowArchive, 'synthetic archive')
    [IO.File]::WriteAllText($WindowManifest, 'synthetic manifest')
    $lockBlob = 'initial fixture lock'
    function Try-Git { if ($args[0] -eq $Wt -and $args[2] -eq 'HEAD:tools/build/window-source-lock.json') { $lockBlob } }
    $withWindow = Get-PackageFingerprint $files
    Check ($withWindow.hash -ne $fp.hash) 'adding an independent window requires repackaging'
    $lockBlob = 'different fixture lock'
    Check ($withWindow.hash -ne (Get-PackageFingerprint $files).hash) 'changed window registration requires repackaging'
    $lockBlob = 'initial fixture lock'
    Invoke-Package $files
    $argv = $calls['release.ps1']
    Check ($argv.Contains('-WindowArchive') -and $argv[$argv.IndexOf('-WindowArchive') + 1] -ceq $WindowArchive -and
        $argv.Contains('-WindowManifest') -and $argv[$argv.IndexOf('-WindowManifest') + 1] -ceq $WindowManifest -and
        $argv.Contains('-WindowSource') -and $argv[$argv.IndexOf('-WindowSource') + 1] -ceq $WindowSource) 'independent window archive, manifest and source are forwarded'
    Check (-not $argv.Contains('-WindowReusePackage')) 'a rebuilt window forwards no published bundle'
    $WindowReusePackage = Join-Path $WorkRoot 'ModAVD-0.51.0-win-x64.zip'
    [IO.File]::WriteAllText($WindowReusePackage, 'synthetic published bundle')
    $reusing = Get-PackageFingerprint $files
    Check ($reusing.hash -ne $withWindow.hash -and $reusing.inputs['file:WindowReusePackage'] -ceq (Sha $WindowReusePackage)) 'a reused window binds its published bundle into the fingerprint'
    Invoke-Package $files
    $argv = $calls['release.ps1']
    Check ($argv.Contains('-WindowReusePackage') -and $argv[$argv.IndexOf('-WindowReusePackage') + 1] -ceq $WindowReusePackage) 'the published bundle of a reused window is forwarded'
    $WindowReusePackage = $null
    Check ($withWindow.hash -eq (Get-PackageFingerprint $files).hash) 'without a reuse package the window fingerprint is unchanged'
    [IO.File]::WriteAllText($WindowManifest, 'modified manifest')
    Check ($withWindow.hash -ne (Get-PackageFingerprint $files).hash) 'modified window manifest requires repackaging'
    [IO.File]::WriteAllText($WindowManifest, 'synthetic manifest')
    [IO.File]::WriteAllText($WindowArchive, 'modified archive')
    Check ($withWindow.hash -ne (Get-PackageFingerprint $files).hash) 'modified window archive requires repackaging'
    $WindowArchive = $WindowManifest = $WindowSource = $null
    Check ($fp.hash -eq (Get-PackageFingerprint $files).hash) 'omitting window inputs keeps the original fingerprint'
    $MinorReason = '改动理由'
    Check (-not (Test-PackageReuse $pk (Get-PackageFingerprint $files))) 'changed reason requires repackaging'
    $MinorReason = ''
    Check (-not (Test-PackageReuse $pk (Get-PackageFingerprint $files))) 'cleared reason requires repackaging'
}

# ================= 用临时仓库走一遍组包产物、填写占位符和续跑
Write-Host '== Package resume'
& {
    $Utf8 = [Text.UTF8Encoding]::new($false)
    $Version = '0.51.1'; $prevTag = 'v0.51.0'; $Placeholder = '发布前填写'
    $Wt = $Repository = New-Repo (Join-Path $OwnRoot 'resume')
    $Output = Join-Path $OwnRoot 'bundle'
    $StatePath = Join-Path $OwnRoot 'resume.json'
    $State = @{ stages = @{} }
    Add-Commit $Wt 'patches/BASE.md' 'old' 'base' | Out-Null
    Add-Commit $Wt 'patches/series.json' '[]' 'series' | Out-Null
    Add-Commit $Wt 'incoming/engine/topic/a.patch' 'input' 'topic' | Out-Null
    Invoke-Git $Wt tag $prevTag
    foreach ($dir in 'logs', 'patches/qemu/new', 'source') {
        New-Item -ItemType Directory -Force (Join-Path $Output $dir) | Out-Null
    }
    Write-Lf (Join-Path $Output 'patches/BASE.md') '`qemu/new` 发布前填写'
    Write-Lf (Join-Path $Output 'patches/series.json') '[{"dir":"qemu/new"}]'
    Write-Packages
    foreach ($file in '.modavd-release.json', 'patches/qemu/new/1.patch',
            'release-notes.md', 'SHA256SUMS.txt', 'release-assets.json', 'source/SHA256SUMS.txt') {
        Write-Lf (Join-Path $Output $file) 'generated'
    }
    $PwshExe = { Write-Lf (Join-Path $Wt "release/$Version.issues.json") '[]' }
    $fp = @{ hash = 'fp' }
    Invoke-Git $Wt rm -q -- incoming/engine/topic/a.patch
    New-Item -ItemType Directory (Join-Path $Wt 'manifests') | Out-Null
    Write-Lf (Join-Path $Wt 'manifests/manifest-test.xml') 'manifest'
    Done 'package' @{ fingerprint = $fp.hash; worktree = Get-PackageWorktreeKey $false }
    Check (Test-PackageReuse $State.stages.package $fp) 'manifest and staged incoming deletion from packaging can resume'
    # 第一笔提交之后故意缺一份输入。重载时只认这棵树和这一次提交，不再重复提交清单。
    $before = Invoke-Git $Wt rev-parse HEAD
    Check-Throws { Write-ReleaseCommits } 'patch-dirs.json' 'stop immediately after committing package files'
    $committed = Invoke-Git $Wt rev-parse HEAD
    $State = Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json -AsHashtable
    $pk = $State.stages.package
    Check ((Invoke-Git $Wt rev-parse HEAD^) -ceq $before -and -not (Invoke-Git $Wt status --porcelain) -and
        (Test-PackageReuse $pk $fp)) 'reload the verified first commit and reuse its package'
    Check-Throws { Save-PackageTransition $pk $before '' (Get-Tree $Wt $before) } '打包提交和预期不符' 'reject a different committed tree'
    Invoke-Git $Wt commit -q --allow-empty -m 'unexpected commit'
    Check-Throws { Write-ReleaseCommits } '其他改动' 'another clean HEAD cannot stand in for the first commit'
    Invoke-Git $Wt checkout -q --detach $committed
    Write-Lf (Join-Path $Output 'logs/patch-dirs.json') '{"qemu":{"dir":"qemu/new"}}'
    Check-Throws { Write-ReleaseCommits } '发布前填写' 'stop at the placeholder'
    Check ((Invoke-Git $Wt rev-parse HEAD) -ceq $committed) 'retry does not duplicate the first commit'
    $State = Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json -AsHashtable
    $pk = $State.stages.package
    Write-Lf (Join-Path $Wt 'patches/BASE.md') '`qemu/new` filled'
    Check (Test-PackageReuse $pk $fp) 'resume with generated patches and release notes after filling BASE.md'
    $WorkRoot = $OutputRoot = $Output
    $releasePr = $PwshExe
    $PwshExe = { Write-Lf (Join-Path $Output 'repacked') 'yes' }
    Invoke-Package @{}
    Check ($pk.data.repack -and (Test-PackageWorktree $pk) -and -not (Test-PackageReuse $pk $fp)) 'repack is pending until its output is recorded'
    Done 'package' @{ fingerprint = $fp.hash; worktree = Get-PackageWorktreeKey $true; filling = $true }
    $pk = $State.stages.package
    Check ((Test-Path -LiteralPath (Join-Path $Output 'repacked')) -and (Test-PackageReuse $pk $fp) -and
        (Get-Content -LiteralPath (Join-Path $Wt 'patches/BASE.md')).Contains('filled')) 'repackaging keeps the filled BASE.md'
    $PwshExe = $releasePr
    foreach ($file in 'unrelated', 'patches/other.patch', 'release/older.md', 'manifests/other.xml') {
        $path = Join-Path $Wt $file
        Write-Lf $path 'extra'
        Check (-not (Test-PackageReuse $pk $fp)) "reject unrecorded $file"
        Remove-Item -LiteralPath $path
    }
    $notes = Join-Path $Wt "release/$Version.md"
    Write-Lf $notes 'edited'
    Check (-not (Test-PackageReuse $pk $fp)) 'reject changed release notes'
    Write-Lf $notes 'generated'
    Write-ReleaseCommits
    Check ((Test-PackageReuse $pk $fp) -and -not (Invoke-Git $Wt status --porcelain)) 'clean after release commits'
    Check ((Sha (Join-Path $Wt "release/$Version.components.json")) -ceq (Sha $ComponentSelection)) 'release commit records the exact selection bytes'
}

# ================= release.ps1 在第 6–8 步失败后续跑：还原它留下的 manifests/、incoming/
Write-Host '== Package leftovers'
& {
    $Utf8 = [Text.UTF8Encoding]::new($false)
    $Version = '0.51.1'; $Build = '0.51'; $BuildFull = '0.51.0'
    $Repository = $Wt = New-Repo (Join-Path $OwnRoot 'leftovers')
    $Output = $OutputRoot = Join-Path $OwnRoot 'leftovers-out'
    $WorkRoot = $OwnRoot
    $StatePath = Join-Path $OwnRoot 'leftovers.json'
    $Sdk = Join-Path $OwnRoot 'leftovers-sdk'
    New-Item -ItemType Directory -Force $Sdk | Out-Null
    Write-Lf (Join-Path $Sdk 'build-info.json') '{}'
    $PrivateRules = Join-Path $OwnRoot 'leftovers-rules.json'
    Write-Lf $PrivateRules '{}'
    $State = @{ stages = @{} }
    Add-Commit $Wt 'manifests/manifest-test.xml' 'old' 'manifest' | Out-Null
    Add-Commit $Wt 'incoming/engine/topic/a.patch' 'input' 'topic' | Out-Null
    Add-Commit $Wt 'incoming/window/kept/b.patch' 'kept' 'kept topic' | Out-Null
    foreach ($dir in 'source', 'logs') { New-Item -ItemType Directory -Force (Join-Path $Output $dir) | Out-Null }
    Write-Lf (Join-Path $Output 'source/manifest-test.xml') 'generated'
    Write-Lf (Join-Path $Output 'logs/incoming.json') '[{"topic":"engine/topic","patch":"a.patch"}]'
    $calls = @{ packages = 0 }
    $PwshExe = { $calls.packages++ }
    $files = @{}
    # 第 4、5 步做了以后失败：清单同步了、收掉的 topic 已 git rm，第 6–8 步没过；状态是旧版本的（没有摘要）
    Write-Lf (Join-Path $Wt 'manifests/manifest-test.xml') 'generated'
    Invoke-Git $Wt rm -q -r -- incoming/engine/topic
    Invoke-Package $files
    Check ($calls.packages -eq 1 -and -not (Invoke-Git $Wt status --porcelain) -and
        (Get-Content -LiteralPath (Join-Path $Wt 'manifests/manifest-test.xml') -Raw) -ceq 'old' -and
        (Test-Path -LiteralPath (Join-Path $Wt 'incoming/engine/topic/a.patch'))) 'restore the packager leftovers and package again (old state, no summary)'
    # 收掉的 topic 不在输出的 incoming.json 里：判断不了是中途产物，不还原、也不接着打包
    Write-Lf (Join-Path $Wt 'manifests/manifest-test.xml') 'generated'
    Invoke-Git $Wt rm -q -r -- incoming/window/kept
    Check-Throws { Invoke-Package $files } '判断不了是不是 release.ps1 留下的'
    Check ($calls.packages -eq 1 -and (Get-Content -LiteralPath (Join-Path $Wt 'manifests/manifest-test.xml') -Raw) -ceq 'generated' -and
        -not (Test-Path -LiteralPath (Join-Path $Wt 'incoming/window/kept/b.patch'))) 'unverified leftovers are left alone'
    Invoke-Git $Wt checkout -q HEAD -- manifests incoming
    # 有摘要、其余是记下的那份：还原后摘要按干净的工作树记下，并要求重打
    $State = @{ stages = @{} }
    Done 'package' @{ fingerprint = 'fp'; output = $Output; worktree = (Get-PackageWorktreeKey $false (Invoke-Git $Wt rev-parse HEAD) -WithoutPackage) }
    Write-Lf (Join-Path $Wt 'manifests/manifest-test.xml') 'generated'
    Invoke-Git $Wt rm -q -r -- incoming/engine/topic
    Invoke-Package $files
    $pk = $State.stages.package
    Check ($calls.packages -eq 2 -and $pk.data.repack -and (Test-PackageWorktree $pk) -and -not (Invoke-Git $Wt status --porcelain)) 'a recorded summary is re-keyed after restoring'
    # incoming/ 还没分 engine/、window/ 的发版分支
    Add-Commit $Wt 'incoming/plain/c.patch' 'plain' 'plain topic' | Out-Null
    Write-Lf (Join-Path $Output 'logs/incoming.json') '[{"topic":"plain","patch":"c.patch"}]'
    $State = @{ stages = @{} }
    Invoke-Git $Wt rm -q -r -- incoming/plain
    Invoke-Package $files
    Check ($calls.packages -eq 3 -and (Test-Path -LiteralPath (Join-Path $Wt 'incoming/plain/c.patch'))) 'leftovers of a release branch with the old incoming layout'
}

# ================= 续跑前上游发版分支前进：按新 HEAD 重算摘要，别的变化仍停
Write-Host '== Resume after the release branch moves'
& {
    $Utf8 = [Text.UTF8Encoding]::new($false)
    $ReleaseBranch = 'release/0.50'; $RelBranch = 'release-prep/0.50.0'; $ModavdBase = ''
    $Repository = New-Repo (Join-Path $OwnRoot 'merge')
    $Wt = Join-Path $OwnRoot 'merge-wt'
    $StatePath = Join-Path $OwnRoot 'merge.json'
    Add-Commit $Repository 'a.txt' "one`n" 'base' | Out-Null
    Invoke-Git $Repository branch $ReleaseBranch | Out-Null
    Invoke-Git $Repository update-ref "refs/remotes/upstream/$ReleaseBranch" $ReleaseBranch | Out-Null
    Invoke-Git $Repository worktree add -q -b $RelBranch $Wt $ReleaseBranch | Out-Null
    $State = @{ stages = @{} }
    # 组包后撤回过的摘要：干净工作树，记的是 HEAD 加一个换行
    Done 'package' @{ fingerprint = 'fp'; output = (Join-Path $OwnRoot 'merge-out'); worktree = (Get-PackageWorktreeKey $false (Invoke-Git $Wt rev-parse HEAD)) }
    Invoke-Git $Repository checkout -q $ReleaseBranch
    Add-Commit $Repository 'b.txt' "two`n" 'upstream moves' | Out-Null
    Invoke-Git $Repository update-ref "refs/remotes/upstream/$ReleaseBranch" $ReleaseBranch
    Open-ReleaseWorktree
    $pk = $State.stages.package
    Check ((Test-PackageWorktree $pk) -and $pk.data.repack) 'an upstream merge re-keys the package summary and invalidates the package'
    # 再记一次摘要，然后加一个没记下的改动：核不上就在合并前停，HEAD 不动
    Done 'package' @{ fingerprint = 'fp'; output = (Join-Path $OwnRoot 'merge-out'); worktree = (Get-PackageWorktreeKey $false (Invoke-Git $Wt rev-parse HEAD)) }
    Write-Lf (Join-Path $Wt 'extra.txt') 'extra'
    Add-Commit $Repository 'c.txt' "three`n" 'upstream moves again' | Out-Null
    Invoke-Git $Repository update-ref "refs/remotes/upstream/$ReleaseBranch" $ReleaseBranch
    $before = Invoke-Git $Wt rev-parse HEAD
    Check-Throws { Open-ReleaseWorktree } '摘要以外的改动' 'an extra change is not blessed by the merge'
    Check ((Invoke-Git $Wt rev-parse HEAD) -ceq $before) 'nothing is merged while the worktree does not match'
    Remove-Item -LiteralPath (Join-Path $Wt 'extra.txt')

    # 同一轮里两件事都有：重打到一半失败（新清单写出、收掉的 topic 已 git rm），上游发版分支又前进了。
    # 先在旧 HEAD 上认出并还原中途产物，再并上游、按新 HEAD 重记摘要；不会停在合并后的摘要核对上。
    Invoke-Git $Wt reset -q --hard
    Add-Commit $Wt 'manifests/manifest-test.xml' 'old' 'manifest' | Out-Null
    Add-Commit $Wt 'incoming/engine/topic/a.patch' 'input' 'topic' | Out-Null
    $out = Join-Path $OwnRoot 'merge-out2'
    foreach ($dir in 'source', 'logs') { New-Item -ItemType Directory -Force (Join-Path $out $dir) | Out-Null }
    Write-Lf (Join-Path $out 'source/manifest-test.xml') 'generated'
    Write-Lf (Join-Path $out 'logs/incoming.json') '[{"topic":"engine/topic","patch":"a.patch"}]'
    Done 'package' @{ fingerprint = 'fp'; output = $out; worktree = (Get-PackageWorktreeKey $false (Invoke-Git $Wt rev-parse HEAD)) }
    Write-Lf (Join-Path $Wt 'manifests/manifest-test.xml') 'generated'
    Invoke-Git $Wt rm -q -r -- incoming/engine/topic
    $before = Invoke-Git $Wt rev-parse HEAD
    $up = Add-Commit $Repository 'd.txt' "four`n" 'upstream moves while packaging failed'
    Invoke-Git $Repository update-ref "refs/remotes/upstream/$ReleaseBranch" $ReleaseBranch
    Open-ReleaseWorktree
    $pk = $State.stages.package
    Check ((Invoke-Git $Wt rev-list --parents -n 1 HEAD) -cmatch "^[0-9a-f]{40} $before $up$") 'merged upstream after restoring the leftovers'
    Check (-not (Invoke-Git $Wt status --porcelain) -and
        (Get-Content -LiteralPath (Join-Path $Wt 'manifests/manifest-test.xml') -Raw) -ceq 'old' -and
        (Test-Path -LiteralPath (Join-Path $Wt 'incoming/engine/topic/a.patch'))) 'leftovers restored on the old HEAD'
    Check ((Test-PackageWorktree $pk) -and $pk.data.repack) 'summary re-keyed on the merged HEAD, package invalidated'
    $merged = Invoke-Git $Wt rev-parse HEAD
    Open-ReleaseWorktree
    Check ((Test-PackageWorktree $pk) -and (Invoke-Git $Wt rev-parse HEAD) -ceq $merged) 'running again goes straight through'

    # 包做完了、收了 incoming 主题（暂存的删除），之后在 replay 等后面的阶段停下，上游前进：摘要对得上，
    # 先撤回这两处产物再合并（暂存的删除会让 git merge 直接拒绝），按新 HEAD 重记摘要、要求重打。
    Write-Lf (Join-Path $Wt 'manifests/manifest-test.xml') 'generated'
    Invoke-Git $Wt rm -q -r -- incoming/engine/topic
    Done 'package' @{ fingerprint = 'fp'; output = $out; worktree = (Get-PackageWorktreeKey $false (Invoke-Git $Wt rev-parse HEAD)) }
    $pk = $State.stages.package
    Check ((Test-PackageWorktree $pk) -and -not $pk.data.repack) 'package finished with collected incoming topics'
    $before = Invoke-Git $Wt rev-parse HEAD
    $up = Add-Commit $Repository 'e.txt' "five`n" 'upstream moves after packaging'
    Invoke-Git $Repository update-ref "refs/remotes/upstream/$ReleaseBranch" $ReleaseBranch
    Open-ReleaseWorktree
    $pk = $State.stages.package
    Check ((Invoke-Git $Wt rev-list --parents -n 1 HEAD) -cmatch "^[0-9a-f]{40} $before $up$") 'finished package: merged upstream after withdrawing its products'
    Check (-not (Invoke-Git $Wt status --porcelain) -and (Test-Path -LiteralPath (Join-Path $Wt 'incoming/engine/topic/a.patch')) -and
        (Test-PackageWorktree $pk) -and $pk.data.repack) 'finished package: products withdrawn, summary re-keyed, repack required'

    # 第一次组包就在 release.ps1 收 incoming 之后失败，还没有 stages.package，上游前进：按中途产物核对后还原再合并。
    $State = @{ stages = @{} }
    $Output = $out
    Write-Lf (Join-Path $Wt 'manifests/manifest-test.xml') 'generated'
    Invoke-Git $Wt rm -q -r -- incoming/engine/topic
    $before = Invoke-Git $Wt rev-parse HEAD
    $up = Add-Commit $Repository 'f.txt' "six`n" 'upstream moves after the first packaging failed'
    Invoke-Git $Repository update-ref "refs/remotes/upstream/$ReleaseBranch" $ReleaseBranch
    Open-ReleaseWorktree
    Check ((Invoke-Git $Wt rev-list --parents -n 1 HEAD) -cmatch "^[0-9a-f]{40} $before $up$" -and -not (Invoke-Git $Wt status --porcelain) -and
        (Get-Content -LiteralPath (Join-Path $Wt 'manifests/manifest-test.xml') -Raw) -ceq 'old' -and
        -not $State.stages.package) 'first packaging failed: leftovers restored, then merged'

    # 合并没开始（暂存区的改动挡住了）：提示里说可能是工作区或暂存区的改动，不留 MERGE_HEAD，HEAD 不动
    Write-Lf (Join-Path $Wt 'a.txt') "local`n"
    Invoke-Git $Wt add -- a.txt
    Invoke-Git $Repository checkout -q $ReleaseBranch
    Add-Commit $Repository 'a.txt' "upstream`n" 'upstream edits a.txt' | Out-Null
    Invoke-Git $Repository update-ref "refs/remotes/upstream/$ReleaseBranch" $ReleaseBranch
    $before = Invoke-Git $Wt rev-parse HEAD
    Check-Throws { Open-ReleaseWorktree } '工作区或暂存区' 'a merge refused by local changes says so'
    Check (-not (Try-Git $Wt rev-parse -q --verify MERGE_HEAD) -and (Invoke-Git $Wt rev-parse HEAD) -ceq $before) 'no merge was left behind'
    Invoke-Git $Wt reset -q --hard
    Invoke-Git $Wt merge -q --no-edit "refs/remotes/upstream/$ReleaseBranch"

    # 打包后同一行两边都改了：自动合并失败并退出，照提示手动合并再跑。
    $before = Add-Commit $Wt 'a.txt' "prep`n" 'local preparation'
    Done 'package' @{ fingerprint = 'fp'; output = $out; worktree = (Get-PackageWorktreeKey $false $before) }
    $oldKey = $State.stages.package.data.worktree
    $up = Add-Commit $Repository 'a.txt' "remote`n" 'conflicting release change'
    Invoke-Git $Repository update-ref "refs/remotes/upstream/$ReleaseBranch" $ReleaseBranch
    Check-Throws { Open-ReleaseWorktree } '可能有冲突' 'a real conflict stops the chain'
    Check (-not (Try-Git $Wt rev-parse -q --verify MERGE_HEAD) -and (Invoke-Git $Wt rev-parse HEAD) -ceq $before) 'aborted the conflict'
    & $GitExe -C $Wt merge -q --no-edit "refs/remotes/upstream/$ReleaseBranch"
    Check ($LASTEXITCODE -eq 1 -and (Invoke-Git $Wt rev-parse MERGE_HEAD) -ceq $up) 'manual merge has a genuine conflict'
    $resolved = Add-Commit $Wt 'a.txt' "resolved`n" 'resolve conflict'
    $interrupted = Get-Content -LiteralPath $StatePath -Raw -Encoding utf8
    Check ((Invoke-Git $Wt rev-list --parents -n 1 HEAD) -ceq "$resolved $before $up") 'resolution has the two intended parents'
    $State = Get-Content -LiteralPath $StatePath -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
    $pk = $State.stages.package
    Write-Lf (Join-Path $Wt 'extra.txt') 'another edit'
    Open-ReleaseWorktree
    Check ($pk.data.worktree -ceq $oldKey -and -not (Test-PackageWorktree $pk)) 'an extra edit during manual resolution is not blessed'
    Remove-Item -LiteralPath (Join-Path $Wt 'extra.txt')
    Open-ReleaseWorktree
    $State = Get-Content -LiteralPath $StatePath -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
    $pk = $State.stages.package
    Check ((Test-PackageWorktree $pk) -and $pk.data.repack -and $pk.data.worktree -cne $oldKey) 'a manual merge persists the new summary and forces repacking'
    Open-ReleaseWorktree
    Check ((Test-PackageWorktree $pk) -and (Invoke-Git $Wt rev-parse HEAD) -ceq $resolved) 'rerun accepts the resolution without merging again'

    # 同一个冲突，但上游在手动解决的这段时间又前进了：先续接解冲突的提交，再并入新来的提交。
    $State = $interrupted | ConvertFrom-Json -AsHashtable
    $next = Add-Commit $Repository 'later.txt' 'next' 'upstream advances during conflict resolution'
    Invoke-Git $Repository update-ref "refs/remotes/upstream/$ReleaseBranch" $ReleaseBranch
    Open-ReleaseWorktree
    $pk = $State.stages.package
    Check ((Invoke-Git $Wt rev-list --parents -n 1 HEAD) -cmatch "^[0-9a-f]{40} $resolved $next$" -and
        (Test-PackageWorktree $pk) -and $pk.data.repack -and -not $pk.data.conflictedUpstream) 'merged the next upstream after accepting the manual resolution'
}

# ================= 包做完停下以后换了 -KeepIncoming：旧包留下的 incoming/ 删除不能跟着提交
Write-Host '== Keep list changed after a finished package'
& {
    $Utf8 = [Text.UTF8Encoding]::new($false)
    $ReleaseBranch = 'release/0.50'; $RelBranch = 'release-prep/0.50.0'; $ModavdBase = ''
    $Version = '0.50.0'; $Build = '0.50'
    $Repository = New-Repo (Join-Path $OwnRoot 'keep')
    $Wt = Join-Path $OwnRoot 'keep-wt'
    $StatePath = Join-Path $OwnRoot 'keep.json'
    $Output = $OutputRoot = $WorkRoot = Join-Path $OwnRoot 'keep-out'
    foreach ($dir in 'source', 'logs') { New-Item -ItemType Directory -Force (Join-Path $Output $dir) | Out-Null }
    Add-Commit $Repository 'manifests/manifest-test.xml' 'old' 'manifest' | Out-Null
    Add-Commit $Repository 'incoming/engine/topic/a.patch' 'input' 'topic' | Out-Null
    Add-Commit $Repository 'incoming/window/kept/b.patch' 'kept' 'kept topic' | Out-Null
    Invoke-Git $Repository branch $ReleaseBranch | Out-Null
    Invoke-Git $Repository update-ref "refs/remotes/upstream/$ReleaseBranch" $ReleaseBranch | Out-Null
    Invoke-Git $Repository worktree add -q -b $RelBranch $Wt $ReleaseBranch | Out-Null
    $files = @{}
    # 假的 release.ps1：同步清单，收掉不在保留名单里的主题
    $PwshExe = {
        Write-Lf (Join-Path $Wt 'manifests/manifest-test.xml') 'generated'
        foreach ($t in 'engine/topic', 'window/kept') { if ($t -notin $KeepIncoming -and (Test-Path -LiteralPath (Join-Path $Wt "incoming/$t"))) { Invoke-Git $Wt rm -q -r -- "incoming/$t" | Out-Null } }
    }
    $finish = { Done 'package' @{ fingerprint = 'fp'; output = $Output; worktree = (Get-PackageWorktreeKey $false (Invoke-Git $Wt rev-parse HEAD)) } }
    $kept = { (Test-Path -LiteralPath (Join-Path $Wt 'incoming/window/kept/b.patch')) -and -not (Invoke-Git $Wt status --porcelain -- incoming/window/kept) }

    # 包做完（两个主题都收了），上游前进标了重打；续跑新加 -KeepIncoming kept
    $State = @{ stages = @{} }
    $KeepIncoming = @()
    Invoke-Package $files
    & $finish
    Invoke-Git $Repository checkout -q $ReleaseBranch
    Add-Commit $Repository 'up.txt' "up`n" 'upstream moves' | Out-Null
    Invoke-Git $Repository update-ref "refs/remotes/upstream/$ReleaseBranch" $ReleaseBranch
    Open-ReleaseWorktree
    $KeepIncoming = @('window/kept')
    Invoke-Package $files
    Check ((& $kept) -and -not (Test-Path -LiteralPath (Join-Path $Wt 'incoming/engine/topic'))) 'after an upstream merge the new keep list keeps its topic'

    # 只标了重打、旧产物还在（比如旧版本留下的状态）：组包前照样撤回，不靠 repack 判断
    Invoke-Git $Wt reset -q --hard
    $KeepIncoming = @()
    $State = @{ stages = @{} }
    Invoke-Package $files
    & $finish
    $State.stages.package.data.repack = $true
    $KeepIncoming = @('window/kept')
    Invoke-Package $files
    Check (& $kept) 'a package marked for repacking still has its products withdrawn first'
}

# ================= Re-export an unpublished build before invoking the packager, not while replaying the old output.
Write-Host '== Candidate patch re-export'
& {
    $Utf8 = [Text.UTF8Encoding]::new($false)
    $WorkRoot = Join-Path $OwnRoot 'reexport'
    $Wt = New-Repo (Join-Path $WorkRoot 'repo')
    $ReleaseBranch = 'release/0.53'; $Build = '0.53'; $BuildFull = $Version = '0.53.0'
    $Sdk = Join-Path $WorkRoot 'sdk'
    $Output = $OutputRoot = Join-Path $WorkRoot 'out'
    $StatePath = Join-Path $WorkRoot 'state.json'
    $Tool = Join-Path $OwnRoot 'test-tool.py'
    New-Item -ItemType Directory -Force (Join-Path $WorkRoot 'logs') | Out-Null
    $old = "patches/qemu/$BuildFull/0001-old.patch"
    $before = Add-Commit $Wt $old 'old candidate patch' 'old export'
    $pk = @{ data = @{ fingerprint = 'old'; worktree = '' } }
    $State = @{ stages = @{ package = $pk } }
    Save-State
    $savedBefore = Get-Content -LiteralPath $StatePath -Raw
    $Python = { $global:LASTEXITCODE = 1 }
    $PwshExe = { throw 'packager must not run after a failed re-export' }
    Check-Throws { Invoke-Package @{} } '核对同一版重编的补丁导出失败' 'stop the chain on a nonzero re-export exit code'
    Check (($State | ConvertTo-Json -Depth 8) -ceq $savedBefore -and
        (Get-Content -LiteralPath $StatePath -Raw) -ceq $savedBefore -and
        (Invoke-Git $Wt rev-parse HEAD) -ceq $before) 'failed re-export leaves memory, saved state and HEAD unchanged'

    $Python = {
        Check ($args[3] -ceq $Tool -and $args[4] -ceq 'reexport-candidate' -and
            $args[$args.IndexOf('--repository') + 1] -ceq $Wt -and
            $args[$args.IndexOf('--build') + 1] -ceq $BuildFull -and
            $args[$args.IndexOf('--version') + 1] -ceq $Version -and
            $args[$args.IndexOf('--snapshot') + 1] -ceq (Join-Path $Sdk 'build-info.json')) 'pass the candidate worktree and SDK snapshot to re-export'
        Invoke-Git $Wt rm -q -- $old
        Invoke-Git $Wt commit -qm 'restore candidate baseline'
    }
    $PwshExe = {
        $saved = Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json -AsHashtable
        Check ((Invoke-Git $Wt rev-parse HEAD^) -ceq $before -and -not (Test-Path -LiteralPath (Join-Path $Wt $old)) -and
            $saved.stages.package.data.repack -and (Test-PackageWorktree $saved.stages.package)) 'restore in a forward commit and record its digest before the mock packager'
        $global:LASTEXITCODE = 0
    }
    Invoke-Package @{}

    # Model interruption after the forward commit but before Save-State.
    $savedAfter = Get-Content -LiteralPath $StatePath -Raw
    $savedKey = $pk.data.worktree
    $advanced = Add-Commit $Wt 'patches/synthetic.txt' 'changed commit' 'another forward commit'
    $Python = { throw 're-export must not run with an unverified HEAD' }
    $PwshExe = { throw 'packager must not run with an unverified HEAD' }
    Check-Throws { Invoke-Package @{} } '工作树干净.*HEAD.*记录的打包状态不符.*尚未保存状态' 'a clean HEAD drift is not reported as unstaged changes'
    Check ((Invoke-Git $Wt rev-parse HEAD) -ceq $advanced -and
        (Get-Content -LiteralPath $StatePath -Raw) -ceq $savedAfter -and
        $pk.data.worktree -ceq $savedKey) 'a clean but unrecorded forward commit leaves HEAD and saved state untouched'
}

# ================= 跑主流程的第 4、5 步（包括两处 -Until），不运行其他阶段。
Write-Host '== Repackage after automatic changelog commits'
& {
    $stage = ''
    $steps = foreach ($s in $ast.EndBlock.Statements[-1].Body.Statements) {
        if ($s.Left.VariablePath.UserPath -eq 'script:CurrentStage') { $stage = $s.Right.Extent.Text.Trim("'") }
        if ($stage -in 'changelog', 'package') { $s.Extent.Text }
    }
    $stages = [scriptblock]::Create($steps -join "`n")
    $WorkRoot = Join-Path $OwnRoot 'repack'
    $StatePath = Join-Path $WorkRoot 'chain-state.json'
    $Wt = $Repository = $KernelsuRepo = New-Repo (Join-Path $WorkRoot 'ModAVD')
    $Utf8 = [Text.UTF8Encoding]::new($false)
    $Components = @{}; $Build = '0.51'; $BuildFull = '0.51.0'; $Version = '0.51.1'
    $Sdk = Join-Path $WorkRoot 'sdk'
    $OutputRoot = Join-Path $WorkRoot 'package'
    $Output = Join-Path $OutputRoot "$BuildFull-v$Version"
    $PrivateRules = Join-Path $WorkRoot 'rules.json'
    $manifest = Join-Path $Wt 'manifests/m.xml'
    $changelog = Join-Path $Wt 'tools/pubrel/config/changelog.json'
    $collector = Join-Path $PSScriptRoot 'release_tools.py'
    New-Item -ItemType Directory -Force $Sdk, (Join-Path $WorkRoot 'logs') | Out-Null
    Write-Lf $PrivateRules '{}'
    Write-Lf (Join-Path $Sdk 'build-info.json') '{}'
    Add-Commit $Wt 'incoming/engine/topic/a.patch' 'input' 'topic' | Out-Null
    Add-Commit $Wt 'manifests/m.xml' 'initial' 'manifest' | Out-Null
    Add-Commit $Wt 'tools/pubrel/config/changelog.json' '[]' 'config' | Out-Null
    Add-Commit $Wt 'tools/pubrel/config/components.json' ([IO.File]::ReadAllText((Join-Path $PSScriptRoot 'config/components.json'))) 'pins' | Out-Null
    Add-Commit $Wt 'package/LICENSES/LICENSE.txt' 'fixture' 'licenses' | Out-Null
    $RelBranch = Invoke-Git $Wt branch --show-current
    $componentOptions = @('-ResolvedComponents', $ComponentSelection)
    $calls = @{ packages = 0 }
    function Step {}
    function Get-PackageFiles { @{} }
    function Check-PackageOwn {}
    $scan = @{ fails = $false; files = @() }
    function Test-Privacy([string[]]$files) { $scan.files = $files; if ($scan.fails) { Stop-Chain 'private name' } }
    $Python = {
        if ('verify-zip' -notin $args -and 'resolve-components' -notin $args) {
            throw "unexpected Python call in fake packager: $args"
        }
        $global:LASTEXITCODE = 0
    }
    function Read-Package { (Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json -AsHashtable).stages.package }
    function Run-To([string]$Until, [string]$text) {
        $State = if (Test-Path -LiteralPath $StatePath) { Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json -AsHashtable } else { @{ stages = @{} } }
        $Note = @($text); $NoteEn = @("Note $text")
        & $stages | Out-Null
    }
    # 汇总用真命令；只在临时仓库里模拟组包的写清单、暂存删除和产物标记。
    $PwshExe = {
        switch (Split-Path $args[2] -Leaf) {
            'collect-changelog.ps1' {
                if ($calls.mustNotCollect) { throw 'collector must not run with an unverified HEAD' }
                $calls.noNextBridge = $args.Contains('-NoNextBridge')
                $calls.collectArgs = @($args)
                $collected = @(@{ version = $Version; build = $BuildFull; notes = $args[$args.IndexOf('-Note') + 1] })
                [IO.File]::WriteAllText($changelog, (ConvertTo-Json -InputObject $collected -Compress))
                if ($calls.edit) { Write-Lf $manifest 'changed during collection' }
                if ($calls.interleave) { Invoke-Git $Wt commit -q --only --allow-empty -m 'intervening commit' }
            }
            'release.ps1' {
                if ($calls.preflightFails) { throw 'disk space preflight' }
                $calls.packages++
                $calls.packageArgs = @($args)
                Invoke-Git $Wt rm -q -- incoming/engine/topic/a.patch
                Write-Lf $manifest 'generated'
                New-Item -ItemType Directory -Force $Output | Out-Null
                Write-Lf (Join-Path $Output '.modavd-release.json') '{}'
                Write-Packages
            }
            default { throw "unexpected command: $($args[2])" }
        }
    }
    # 正常续跑从第 4 步核已保存的打包摘要；模拟撤回补丁已经提交、但新摘要还没写盘。
    $export = Add-Commit $Wt 'patches/synthetic.patch' 'candidate' 'export candidate patch'
    $State = @{ stages = @{} }
    Done 'package' @{ fingerprint = 'previous'; output = $Output; worktree = (Get-PackageWorktreeKey $false $export) }
    $stateHash = Sha $StatePath
    Invoke-Git $Wt revert --no-edit $export | Out-Null
    $withdrawn = Invoke-Git $Wt rev-parse HEAD
    $calls.mustNotCollect = $true
    Check-Throws { Run-To package '一' } "工作树干净.*HEAD $withdrawn.*记录的打包状态不符.*核对 git log 和本轮状态文件" 'resume at changelog reports the clean committed withdrawal, not dirty leftovers'
    Check ($script:CurrentStage -ceq 'changelog' -and $calls.packages -eq 0 -and
        (Invoke-Git $Wt rev-parse HEAD) -ceq $withdrawn -and -not (Invoke-Git $Wt status --porcelain) -and
        (Sha $StatePath) -ceq $stateHash) 'resume stop does not collect, repackage, change HEAD or rewrite saved state'
    $calls.mustNotCollect = $false
    Remove-Item -LiteralPath $StatePath

    $NoNextBridge = $true; $PlatformAssets = [ordered]@{}
    # 0.54.0: -Hold a b went to pwsh -File as separate arguments and only the first one bound
    $Hold = @('ModAVD:a.fix.md', 'ModAVDManager:b.fix.md'); $Unhold = @('ModAVDHostIME:c.fix.md', 'ModAVD:d.fix.md')
    Run-To changelog '一'
    Check ($calls.noNextBridge) 'actual changelog dispatch forwards the explicit Next bridge opt-out'
    $sent = $calls.collectArgs
    Check ($sent[[Array]::IndexOf($sent, '-Platforms') + 1] -ceq 'win-x64') 'a release for Windows alone holds the notes of the other platforms'
    $at = [Array]::IndexOf($sent, '-Hold'); $un = [Array]::IndexOf($sent, '-Unhold')
    Check ($at -gt 0 -and $sent[$at + 1] -ceq 'ModAVD:a.fix.md,ModAVDManager:b.fix.md' -and $un -gt 0 -and
        $sent[$un + 1] -ceq 'ModAVDHostIME:c.fix.md,ModAVD:d.fix.md' -and
        @($sent | Where-Object { $_ -like '*.fix.md*' }).Count -eq 2) 'changelog dispatch passes all -Hold / -Unhold items as one comma-joined argument each'
    $Hold = @(); $Unhold = @()
    $NoNextBridge = $false
    # 要先推出去的提交：没过私有规则就停，不提交，也不打印推送的命令
    & {
        $RegisteredInputs = $true
        function Read-InputTable { @{ keep_incoming = @() } }
        $printed = [Collections.Generic.List[string]]::new()
        function Write-Host { $printed.Add("$args"); Microsoft.PowerShell.Utility\Write-Host @args }
        $scan.fails = $true
        $PlatformAssets = [ordered]@{ 'linux-x64' = 'a'; 'macos-arm64' = 'b' }
        $head = Invoke-Git $Wt rev-parse HEAD
        Check-Throws { Run-To changelog '私人名字' } 'private name' 'private names in the notes stop before anything is pushed'
        Check ((Invoke-Git $Wt rev-parse HEAD) -ceq $head) 'they are not committed, so they are not in the history either'
        Check (-not @($printed | Where-Object { $_ -match 'push origin|workflow run' }).Count) 'no command to push is printed then'
        Check (($scan.files | Split-Path -Leaf) -join ' ' -ceq "changelog.json $Version.components.json") 'the notes and the component table are scanned'
        $sent = $calls.collectArgs
        Check ($sent[[Array]::IndexOf($sent, '-Platforms') + 1] -ceq 'win-x64,linux-x64,macos-arm64') 'with their packages the notes of the others are announced'
        $scan.fails = $false
        Run-To changelog '一'
        Check (@($printed | Where-Object { $_ -match 'push origin|workflow run' }).Count -eq 2) 'both commands are printed after the scan'
        # 要在 GitHub 上拼的：只扫手写的说明，在提交之前；没有手写的就不扫
        $OnGitHub = $true
        $scan.fails = $true; $scan.files = @()
        $head = Invoke-Git $Wt rev-parse HEAD
        Check-Throws { Run-To changelog '手写的' } 'private name' 'private names in hand-written notes stop a package from GitHub too'
        Check ((Invoke-Git $Wt rev-parse HEAD) -ceq $head -and (Split-Path $scan.files -Leaf) -ceq 'notes-by-hand.txt' -and
            [IO.File]::ReadAllText($scan.files[0]) -ceq "手写的`nNote 手写的") 'only they are scanned, before the commit'
        $State = @{ stages = @{} }; $Note = @(); $NoteEn = @(); $scan.files = @(); $Until = 'changelog'
        $PwshExe = { [IO.File]::WriteAllText($changelog, '["collected"]') }
        & $stages | Out-Null
        Check (-not $scan.files -and (Invoke-Git $Wt rev-parse HEAD) -cne $head) 'without them nothing is scanned'
        Check (@($printed | Where-Object { $_ -match 'workflow run' })[-1] -match '-f content=[0-9a-f]{40}$') 'the command has no reasons then'
        Invoke-Git $Wt reset -q --hard $head
        # 版本理由交给工作流就公开了：一样先扫，再写进命令
        foreach ($which in 'minor', 'major') {
            $MinorReason, $MajorReason = if ($which -eq 'minor') { "it's new", '' } else { '', "it's new" }
            $State = @{ stages = @{} }; $scan.fails = $true; $scan.files = @()
            Check-Throws { & $stages | Out-Null } 'private name' "private names in a $which reason stop it too"
            Check ([IO.File]::ReadAllText($scan.files[0]) -ceq "it's new") "the $which reason is scanned"
            $scan.fails = $false; $State = @{ stages = @{} }
            & $stages | Out-Null
            Check (@($printed | Where-Object { $_ -match 'workflow run' })[-1].EndsWith(" -f '${which}_reason=it''s new'")) "the $which reason goes to the workflow, quoted"
            Invoke-Git $Wt reset -q --hard $head
        }
        $MinorReason = $MajorReason = ''
        $scan.fails = $false
    }
    Run-To package '一'
    $first = Read-Package
    Check ($calls.packages -eq 1 -and $first.data.worktree -and (Test-PackageWorktree $first)) 'package records manifest and staged deletion'
    $notesPath = $calls.collectArgs[$calls.collectArgs.IndexOf('-ResolvedComponents') + 1]
    $packagePath = $calls.packageArgs[$calls.packageArgs.IndexOf('-ResolvedComponents') + 1]
    Check ($notesPath -ceq $ComponentSelection -and $packagePath -ceq $ComponentSelection) 'changelog and package take the same saved component resolution'
    Run-To package '二'
    $second = Read-Package
    Check ($calls.packages -eq 2 -and $second.data.fingerprint -ne $first.data.fingerprint -and (Test-PackageWorktree $second)) 'changed notes commit and repackage in one run'
    Run-To changelog '三'
    $pending = Read-Package
    Check ($calls.packages -eq 2 -and $pending.data.worktree -cne $second.data.worktree -and (Test-PackageWorktree $pending) -and
        $pending.data.fingerprint -ceq $second.data.fingerprint -and (Invoke-Git $Wt diff --cached --name-only) -ceq 'incoming/engine/topic/a.patch') 'changelog stop saves only the new worktree key'
    $head = Invoke-Git $Wt rev-parse HEAD
    Write-Lf $manifest 'manual'
    Check-Throws { Run-To package '四' } '汇总前' 'reject manual manifest before committing notes'
    Check ((Invoke-Git $Wt rev-parse HEAD) -ceq $head -and (Get-Content $manifest -Raw) -ceq 'manual') 'manual edit preserved, no commit'
    Write-Lf $manifest 'generated'
    # 清单和暂存删除已撤回，旧包还在，但预检失败。重载后即使指纹回到旧值也得重打。
    $calls.preflightFails = $true
    Check-Throws { Run-To package '三' } 'disk space preflight' 'stop after rollback, before the packager can replace the old output'
    $retry = Read-Package
    Check ($retry.data.repack -and (Test-PackageWorktree $retry) -and -not (Invoke-Git $Wt status --porcelain) -and
        -not (Test-PackageReuse $retry @{ hash = $pending.data.fingerprint })) 'clean rollback cannot reuse an old ZIP with matching inputs'
    $calls.preflightFails = $false
    Write-Lf $manifest 'manual after preflight'
    Check-Throws { Run-To package '三' } '汇总前' 'reject a manual edit after rollback'
    Check ((Get-Content $manifest -Raw) -ceq 'manual after preflight') 'a failed retry does not remove a manual edit'
    Write-Lf $manifest 'initial'
    Run-To package '三'
    Run-To package '三'
    Check ($calls.packages -eq 3 -and -not (Read-Package).data.repack -and
        (Read-Package).data.fingerprint -cne $pending.data.fingerprint) 'segmented retry repackages exactly once'
    $saved = Invoke-Git $Wt rev-parse HEAD
    $calls.edit = $true
    Check-Throws { Run-To changelog '四' } '打包产物在汇总时改过' 'reject a manifest change during collection'
    Check ($calls.packages -eq 3 -and -not (Test-PackageWorktree (Read-Package))) 'changed files are not blessed by the new commit'
    # 仍是原来的工作树和摘要，只多一个非汇总提交，也不能续接。
    Write-Lf $manifest 'generated'
    Check-Throws { Run-To changelog '五' } '汇总前' 'reject an unrecorded HEAD with unchanged outputs'
    Invoke-Git $Wt checkout -q --detach $saved
    $RelBranch = ''
    $calls.edit = $false; $calls.interleave = $true
    Check-Throws { Run-To changelog '五' } '汇总提交和预期不符' 'reject an intervening commit even when the config diff matches'
    Check ((Read-Package).data.worktree -ceq $pending.data.worktree) 'failed checks do not update the saved worktree key'
}

# ================= 用 GitHub 上拼好的包
Write-Host '== Package from GitHub'
& {
    $WorkRoot = Join-Path $OwnRoot 'ci'
    $Wt = $Repository = New-Repo (Join-Path $WorkRoot 'ModAVD')
    $Utf8 = [Text.UTF8Encoding]::new($false)
    $Version = '0.60.0'; $Build = '0.53'; $BuildFull = '0.53.0'; $MinUpdater = '0.54.0'; $NextOnly = $true; $PackageRun = '77'
    $OutputRoot = Join-Path $WorkRoot 'package'; $Output = Join-Path $OutputRoot "$BuildFull-v$Version"
    $StatePath = Join-Path $WorkRoot 'state.json'; $State = @{ stages = @{} }
    $PrivateRules = Join-Path $WorkRoot 'rules.json'
    Write-Lf $PrivateRules '{}'
    # 工具检出：扫描标记要看它的 scripts
    $ToolRoot = Join-Path (New-Repo (Join-Path $WorkRoot 'tool-checkout')) 'tools/pubrel'
    Add-Commit (Join-Path $WorkRoot 'tool-checkout') 'tools/pubrel/tool' 'a' 'tool' | Out-Null
    Add-Commit (Join-Path $WorkRoot 'tool-checkout') 'scripts/privacy.py' 'a' 'scanner' | Out-Null
    function Use-Local { $null }
    $NextSharedRuntime = $NextSharedSources = $NextEngine = $NextEngineManifest = $WindowArchive = $WindowManifest = Join-Path $WorkRoot 'input.zip'
    Write-Lf $NextEngine 'input'
    $KeepIncoming = @('window/later')
    Add-Commit $Wt 'patches/BASE.md' "old`n" 'base' | Out-Null
    Add-Commit $Wt 'patches/series.json' "[]`n" 'series' | Out-Null
    Add-Commit $Wt 'incoming/engine/topic/a.patch' 'patch' 'topic' | Out-Null
    Add-Commit $Wt 'incoming/window/later/a.patch' 'patch' 'later' | Out-Null
    $Changelog = Join-Path $Wt 'tools/pubrel/config/changelog.json'
    $before = Add-Commit $Wt 'package/one' 'one' 'before'
    $content = Add-Commit $Wt 'tools/pubrel/config/changelog.json' '[]' 'notes'
    $CiPackage = @{ run = '77'; attempt = '1'; digest = 'sha256:1'; content = $content; tools = 'f' * 40; path = 'a.zip' }

    # 从主流程取 package 阶段的语句，导入换成假的：只写输出、数次数
    $stage = ''
    $steps = foreach ($s in $ast.EndBlock.Statements[-1].Body.Statements) {
        if ($s.Left.VariablePath.UserPath -eq 'script:CurrentStage') { $stage = $s.Right.Extent.Text.Trim("'") }
        if ($stage -ceq 'package') { $s.Extent.Text }
    }
    $packageStage = [scriptblock]::Create($steps -join "`n")
    $calls = @{ imports = 0 }
    $realImport = ${function:Import-CiPackage}
    function Import-CiPackage {
        $calls.imports++
        New-Item -ItemType Directory -Force (Join-Path $Output 'patches') | Out-Null
        Write-Lf (Join-Path $Output '.modavd-release.json') '{}'
        Write-Packages
        foreach ($n in 'SHA256SUMS.txt', 'release-notes.md') { Write-Lf (Join-Path $Output $n) $n }
        [IO.File]::WriteAllText((Join-Path $Output 'patches/BASE.md'), "old`r`nrow`r`n")
        Write-Lf (Join-Path $Output 'patches/series.json') "[]`n"
        Invoke-Git $Wt rm -r -q -- incoming/engine/topic | Out-Null
    }
    function Step {}
    function Check-PackageOwn {}
    $realReuse = ${function:Test-PackageReuse}
    function Test-PackageReuse($pk, $fp) { $pk.data.fingerprint -ceq $fp.hash -and -not $pk.data.repack -and (Test-PackageWorktree $pk) }
    $toolCalls = [Collections.Generic.List[string]]::new()
    $Python = {
        $toolCalls.Add("$args"); $global:LASTEXITCODE = 0
        if ($args -contains 'platforms') { Write-Lf (Join-Path $Output 'SHA256SUMS.txt') 'with linux' }
    }
    function Get-Scans { @($toolCalls | Where-Object { $_ -match ' privacy-release ' }).Count }
    function Run-Stage { $Until = 'package'; . $packageStage | Out-Null }
    $toolTree = 'first'
    function Try-Git { if ($args[0] -eq $PSScriptRoot -or $args[0] -eq $ToolRoot) { return $toolTree }; $dir = $args[0]; $rest = @($args | Select-Object -Skip 1); $o = & $GitExe -C $dir @rest 2>$null; if ($LASTEXITCODE) { return $null }; $o }

    $said = @(Run-Stage 6>&1 | ForEach-Object { "$_" }) -join "`n"
    Check ($calls.imports -eq 1 -and $State.stages.package.data.worktree) 'the package of a run is taken in once'
    Check ($said -match 'ci_package\.py" package --version 0\.60\.0 --run 77 --output "[^"]*0\.53\.0-v0\.60\.0" --folder "[^"]*ci"') 'the command for the package to test is printed'
    # 发版链自己的两个提交，和 main 上工具的变化，都不用重来
    Invoke-Git $Wt commit -q -m 'packaging changes' | Out-Null
    Add-Commit $Wt 'patches/BASE.md' "old`nrow`n" 'records' | Out-Null
    Add-Commit $Wt "release/$Version.md" 'notes' 'records' | Out-Null
    $State.stages.package.data.worktree = Get-PackageWorktreeKey $false
    $toolTree = 'second'
    Run-Stage
    Check ($calls.imports -eq 1 -and @($toolCalls | Where-Object { $_ -match 'ci_package\.py check' }).Count -eq 1 -and
        -not ($toolCalls -match 'verify-zip')) 'committing the records and newer tools do not take it in again; its records are compared again'
    # 别的平台的包记进来、扫描器或私有规则变了：都不用重新接收，本机也不扫
    $PlatformAssets = @{ 'linux-x64' = 'assets' }
    Add-Commit (Join-Path $WorkRoot 'tool-checkout') 'scripts/privacy.py' 'b' 'newer scanner' | Out-Null
    Write-Lf $PrivateRules '{"rules":{}}'
    Run-Stage
    Check ($calls.imports -eq 1 -and $toolCalls -match 'platforms .*--platform-record assets') 'a package of another platform joins, other rules do not take the package in again'
    Check ((Get-Scans) -eq 0) 'nothing of a package from GitHub is scanned here'
    Write-Lf $PrivateRules '{}'
    $PlatformAssets = $null
    $records = Invoke-Git $Wt rev-parse HEAD
    # 换一次运行就重新接收；同一次运行、同一份 artifact 不会
    $CiPackage.run = '78'; $CiPackage.digest = 'sha256:2'
    Check ((Get-PackageFingerprint).hash -cne $State.stages.package.data.fingerprint) 'another run is another package'
    $CiPackage.run = '77'; $CiPackage.digest = 'sha256:1'
    Check ((Get-PackageFingerprint).hash -ceq $State.stages.package.data.fingerprint) 'the fingerprint of a run stays'
    $CiPackage = $null
    Check ((Get-PackageFingerprint).inputs.Contains('modavd:tools/pubrel') -and (Get-PackageFingerprint).inputs.Contains('modavd:patches/BASE.md')) 'a package made here still follows the tools and the registrations'
    $CiPackage = @{ run = '77'; attempt = '1'; digest = 'sha256:1'; content = $content; tools = 'f' * 40; path = 'a.zip' }

    foreach ($case in @(@('package/one', 'two', '别的改动'), @('patches/new/1.patch', 'x', '别的改动'), @('incoming/new/1.patch', 'x', '别的改动'),
            @('tools/pubrel/config/changelog.json', '[1]', '别的改动'), @('release/0.61.0.md', 'x', '别的改动'), @('patches/BASE.md', "old`nother`n", 'BASE\.md 和包里导出的不一样'))) {
        Add-Commit $Wt $case[0] $case[1] 'something else' | Out-Null
        Check-Throws { Assert-CiContent $CiPackage; Assert-CiPatchRecords $CiPackage } $case[2] "content after the run: $($case[0])"
        Invoke-Git $Wt checkout -q --detach $records
    }
    # 主流程真的在收包以后核这两样
    Add-Commit $Wt 'package/one' 'two' 'something else' | Out-Null
    Check-Throws { Run-Stage } '拼包以后发版分支上又有了别的改动' 'the package stage stops at other content'
    Invoke-Git $Wt checkout -q --detach $records
    Add-Commit $Wt 'patches/BASE.md' "old`nother`n" 'something else' | Out-Null
    $State.stages.package.data.worktree = Get-PackageWorktreeKey $false
    Check-Throws { Run-Stage } 'BASE\.md 和包里导出的不一样' 'the package stage stops at other registrations'
    Invoke-Git $Wt checkout -q --detach $records
    Check-Throws { Assert-CiContent @{ content = 'f' * 40 } } '不在 .* 的历史里' 'a run of another commit'
    Assert-CiContent @{ content = $content }

    # 工具：运行用的提交要在 main 的历史里，三处都没变
    & {
        $root = New-Repo (Join-Path $WorkRoot 'tools-checkout')
        $ToolRoot = Join-Path $root 'tools/pubrel'
        Add-Commit $root 'scripts/a' 'a' 'scripts' | Out-Null
        Add-Commit $root 'tools/local.ps1' 'a' 'local' | Out-Null
        $used = Add-Commit $root 'tools/pubrel/tool' 'a' 'tool'
        Add-Commit $root 'docs/a' 'a' 'docs' | Out-Null
        Assert-CiTools @{ tools = $used }
        Check-Throws { Assert-CiTools @{ tools = 'f' * 40 } } '不在本机工具检出的历史里' 'a run of tools that are not on main'
        foreach ($file in 'scripts/a', 'tools/local.ps1', 'tools/pubrel/tool') {
            Add-Commit $root $file 'b' 'newer' | Out-Null
            Check-Throws { Assert-CiTools @{ tools = $used } } "$(($file -replace '/(a|tool)$')) 在运行 77 之后变了" "tools changed since the run: $file"
            Invoke-Git $root reset -q --hard HEAD~1
        }
        # release.yml：拼包跑在触发那一刻的 main 上，比这里检出的新
        $Unattended = $true; $DryRun = $false; $Version = '0.60.1'
        $here = "$(Invoke-Git $root rev-parse HEAD)".Trim()
        foreach ($case in @(@('docs/a', $true), @('tools/pubrel/README.md', $true), @('tools/pubrel/test-x.ps1', $true), @('tools/pubrel/release-notes.template.md', $false),
                @('scripts/a', $false), @('.github/workflows/package-windows.yml', $false))) {
            $newer = Add-Commit $root $case[0] 'newer' 'newer'
            Invoke-Git $root update-ref refs/remotes/upstream/main $newer
            & $GitExe -C $root checkout -q --detach $here
            if ($case[1]) { Assert-CiTools @{ tools = $newer }; Check $true "unattended: main went on, the tools did not: $($case[0])" }
            else { Check-Throws { Assert-CiTools @{ tools = $newer } } '发版工具和这次的不同.*版本号填 0\.60\.1' "unattended: the run had other tools: $($case[0])" }
        }
        Invoke-Git $root update-ref refs/remotes/upstream/main $here
        Check-Throws { Assert-CiTools @{ tools = $newer } } '不在 main 上' 'unattended: a run of tools that are not on main'
    }

    # 沿用：GitHub 上拼的看两个包的清单在不在，不要 ZIP
    & {
        ${function:Test-PackageReuse} = $realReuse
        function Test-PackageWorktree { $true }
        $NextEngine = ''; $WindowArchive = ''; $fp = @{ hash = 'same' }; $pk = @{ data = @{ fingerprint = 'same' } }
        Get-ChildItem -LiteralPath $Output -Filter '*.zip' | Remove-Item
        $kept = foreach ($suffix in '', '-full') { Join-Path $Output "release/ModAVD-$Version-win-x64$suffix/modavd-manifest.json" }
        foreach ($path in $kept) { New-Item -ItemType Directory -Force (Split-Path $path) | Out-Null; Write-Lf $path '{}' }
        Check (Test-PackageReuse $pk $fp) 'the records of a run are reused without its packages'
        foreach ($path in $kept) {
            Remove-Item -LiteralPath $path
            Check (-not (Test-PackageReuse $pk $fp)) "not without $(Split-Path (Split-Path $path) -Leaf)/modavd-manifest.json"
            Write-Lf $path '{}'
        }
        $CiPackage = $null
        Check (-not (Test-PackageReuse $pk $fp)) 'a package made here needs its ZIP files'
    }

    # 真的 Import-CiPackage：每一步都要跑，重做的公告和 incoming 结果要和运行里的一样
    ${function:Import-CiPackage} = $realImport
    Invoke-Git $Wt checkout -q --detach $content
    $ComponentCache = Join-Path $WorkRoot 'cache'
    $entries = @(@{ topic = 'window/later'; kept = $true }, @{ topic = 'engine/topic'; patch = 'a.patch'; in = 'engine/x/1'; matched_by = 'patch-id' })
    $fake = @{ changes = ''; incoming = $entries }
    $Python = {
        $global:LASTEXITCODE = 0
        $words = @($args)
        $at = [Array]::FindIndex([object[]]$words, [Predicate[object]] { "$($args[0])" -match '(release_tools|ci_package)\.py$' })
        $command = $words[$at + 1]
        $toolCalls.Add("$command $($words[($at + 2)..($words.Count - 1)])")
        switch ($command) {
            'import' {
                New-Item -ItemType Directory -Force (Join-Path $Output 'logs') | Out-Null
                foreach ($n in 'SHA256SUMS.txt', 'release-assets.json', 'release-notes.md') { Write-Lf (Join-Path $Output $n) $n }
                Write-Lf (Join-Path $Output 'logs/incoming.json') (ConvertTo-Json $entries)
            }
            'notes' { if ($fake.changes) { Write-Lf (Join-Path $Output $fake.changes) 'other' } }
            'incoming' { Write-Lf (Join-Path $Output 'logs/incoming.json') (ConvertTo-Json @($fake.incoming)) }
        }
    }
    function Run-Import { $toolCalls.Clear(); Import-CiPackage | Out-Null }
    Remove-Item -LiteralPath $Output -Recurse
    Run-Import
    Check ((@($toolCalls | ForEach-Object { ($_ -split ' ')[0] }) -join ' ') -ceq 'import notes incoming') 'taking a package in repeats what the records allow'
    Check ($toolCalls[0].Contains("--content $content") -and $toolCalls[2].Contains('--keep-incoming window/later')) 'with this release''s content and holds'
    & { $MinorReason = 'why now'; Run-Import; Check (@($toolCalls -match '^import ')[0].Contains('--minor-reason=why now --major-reason=')) 'and the reasons of this release, to compare' }
    Run-Import
    Check (($toolCalls[0] -split ' ')[0] -ceq 'check-owned') 'an earlier output is removed only when it is ours'
    $fake.changes = 'release-notes.md'
    Check-Throws { Run-Import } 'release-notes\.md 重做出来和运行 77 里的不一样' 'an announcement that is written again differently'
    $fake.changes = ''
    $fake.incoming = @($entries[0])
    Check-Throws { Run-Import } '收录或扣下的 incoming 补丁和拼包时不同' 'other incoming patches than in the run'
    Invoke-Git $Wt rm -r -q -- incoming/engine/topic | Out-Null
    Run-Import
    Check ((Get-Content (Join-Path $Output 'logs/incoming.json') -Raw).Contains('a.patch')) 'topics already removed by the release commit are not compared, the run''s own list is kept'

    $Route = @{ Attachments = $true }
    Check-Throws { Get-CiPackage } '-RequireReleasePr' 'a release without a release commit cannot come from GitHub'
}

# ================= 登记的成品、别的平台的包
Write-Host '== Registered inputs and platforms'
& {
    $WorkRoot = Join-Path $OwnRoot 'platforms'
    New-Item -ItemType Directory -Path $WorkRoot | Out-Null
    $Utf8 = [Text.UTF8Encoding]::new($false)
    $Version = '0.60.0'; $StatePath = Join-Path $WorkRoot 'state.json'; $State = @{ stages = @{} }
    $InputTable = Join-Path $WorkRoot 'package-inputs.json'
    $files = @{}
    foreach ($name in 'NextEngine', 'NextEngineManifest', 'WindowArchive', 'WindowManifest', 'NextSharedRuntime', 'NextSharedSources') {
        $files[$name] = Join-Path $WorkRoot $name
        Write-Lf $files[$name] $name
    }
    function Save-Table([hashtable]$others = @{}) {
        $table = @{ version = '0.59.0'; 'win-x64' = @{ engine = @{ files = @{ a = Sha $files.NextEngine; b = Sha $files.NextEngineManifest } }
                window = @{ files = @{ a = Sha $files.WindowArchive; b = Sha $files.WindowManifest } }
                shared = @{ files = @{ a = Sha $files.NextSharedRuntime; b = Sha $files.NextSharedSources } } } }
        foreach ($name in $others.Keys) { $table[$name] = $others[$name] }
        Write-Lf $InputTable ($table | ConvertTo-Json -Depth 6)
    }
    Save-Table
    foreach ($name in $files.Keys) { Set-Variable -Scope Script -Name $name -Value $files[$name] }
    try {
        Assert-RegisteredInputs
        Check $true 'paths with the registered files are fine'
        foreach ($name in $files.Keys) {
            Set-Variable -Scope Script -Name $name -Value $InputTable
            Check-Throws { Assert-RegisteredInputs } "-$name 不是登记的成品" "a real release refuses another file: $name"
            Set-Variable -Scope Script -Name $name -Value $files[$name]
        }
    } finally { foreach ($name in $files.Keys) { Remove-Variable -Scope Script -Name $name } }

    $package = @{ repo = 'ModAVD/ModAVDPrebuilts'; tag = 'package-linux-x64-v0.60.0' }
    $macPackage = @{ repo = 'ModAVD/ModAVD'; tag = 'package-macos-arm64-v0.60.0' }
    $ready = @{ version = '0.60.0'; package = $package }; $macReady = @{ version = '0.60.0'; package = $macPackage }
    $late = @{ version = '0.59.9'; package = $package }; $inputsOnly = @{ version = '0.60.0'; flutterui = $package }
    function Show-Plan { @(Get-PlatformPlan | ForEach-Object { "$($_.Platform) $($_.Included) $($_.Text)" }) }
    Check (@(Get-PlatformPlan).Count -eq 0) 'no section: no other platform in this release'
    foreach ($c in @(@{ 'linux-x64' = $late }, '^linux-x64 False .*0\.59\.9', 'a package of another version stays out'),
            @(@{ 'linux-x64' = $inputsOnly }, '^linux-x64 False .*还没有登记打好的包', 'inputs without a finished package stay out'),
            @(@{ 'linux-x64' = $ready }, '^linux-x64 True .*ModAVDPrebuilts package-linux-x64-v0\.60\.0', 'Linux alone; the plan names the release its package is from'),
            @(@{ 'macos-arm64' = $macReady }, '^macos-arm64 True .*ModAVD/ModAVD package-macos-arm64-v0\.60\.0', 'macOS alone'),
            @(@{ 'macos-arm64' = $macReady; 'linux-x64' = $ready }, '^linux-x64 True .*\|macos-arm64 True ', 'both, in one order'),
            @(@{ 'macos-arm64' = $macReady; 'linux-x64' = $late }, '^linux-x64 False .*\|macos-arm64 True ', 'the one that is late does not stop the other'),
            @(@{ 'macos-arm64' = $late; 'linux-x64' = $late }, '^linux-x64 False .*\|macos-arm64 False ', 'neither')) {
        Save-Table $c[0]
        Check ((@(Show-Plan) -join '|') -cmatch $c[1]) $c[2]
    }

    # 登记时没写版本的包：以前没带过才带，而且只有在 GitHub 上拼包的版本带得了
    & {
        $ToolRoot = 'tools'; $Repository = 'checkout'; $had = @{ tag = '' }; $asked = [Collections.Generic.List[string]]::new()
        $Python = { $asked.Add("$($args[5..($args.Count - 1)])"); $global:LASTEXITCODE = [int]($had.tag -ceq 'fails'); $had.tag }
        $OnGitHub = $true
        Save-Table @{ 'linux-x64' = @{ package = $package }; 'macos-arm64' = $macReady }
        Check ((@(Show-Plan) -join '|') -cmatch '^linux-x64 True 带，取自 ModAVD/ModAVDPrebuilts package-linux-x64-v0\.60\.0，登记时没写版本，拼包时盖上 0\.60\.0\|macos-arm64 True ' -and
            ($asked -join '|') -ceq 'carried --version 0.60.0 --platform linux-x64 --repository checkout') 'a package without a version joins; one with a version is not asked about'
        $had.tag = 'v0.59.2'
        Check ((@(Show-Plan) -join '|') -cmatch '^linux-x64 False 不带（登记的包 v0\.59\.2 已经带过，没有换过）\|macos-arm64 True ') 'what a release had already stays out, and the plan says which one'
        $had.tag = 'fails'
        Check-Throws { Get-PlatformPlan } '查不出 linux-x64 登记的包以前带过没有' 'not knowing stops the chain'
        $had.tag = ''
        foreach ($c in @(@{ OnGitHub = $false }, 'assembled on this computer'), @(@{ WithoutWindows = $true }, 'without Windows'), @(@{ Route = @{ Attachments = $true } }, 'with its records as attachments')) {
            & {
                foreach ($name in $c[0].Keys) { Set-Variable -Name $name -Value $c[0][$name] }
                Check (@(Show-Plan)[0] -cmatch '^linux-x64 False 不带（登记时没写版本，只有在 GitHub 上拼 Windows 包的版本盖得上.*写上 version 登记') "a release $($c[1]) cannot put the version in, and the plan says what to do"
            }
        }
        Save-Table @{ 'linux-x64' = @{ window = $package } }
        Check (@(Show-Plan)[0] -cmatch '^linux-x64 False 不带（还没有登记打好的包）') 'inputs alone, without a version'
    }

    # 只取登记的包的记录，不下载包；试包只看目录
    & {
        $ToolRoot = 'tools'; $asked = [Collections.Generic.List[string]]::new(); $bad = @{ platform = 'none' }
        function Get-RegisteredFiles { throw 'nothing is downloaded' }
        $Python = { $asked.Add("$($args[5..($args.Count - 1)])"); $global:LASTEXITCODE = [int]("$args" -match "--platform $($bad.platform)") }
        Save-Table @{ 'macos-arm64' = $macReady; 'linux-x64' = $ready }
        $got = Get-PlatformAssets @(Get-PlatformPlan)
        $record = { param($p) Join-Path $WorkRoot "platforms\$p.json" }
        Check (($got.Keys -join ' ') -ceq 'linux-x64 macos-arm64' -and $got['macos-arm64'] -ceq (& $record 'macos-arm64') -and
            ($asked -join '|') -ceq (@('linux-x64', 'macos-arm64' | ForEach-Object { "record --version 0.60.0 --platform $_ --output $(& $record $_)" }) -join '|')) 'both registered packages get a record'
        $bad.platform = 'macos-arm64'
        Check-Throws { Get-PlatformAssets @(Get-PlatformPlan) } 'macos-arm64 的包没过核对' 'a package that was not checked stops the chain and is named'
        $bad.platform = 'none'
        Save-Table @{ 'macos-arm64' = $late }
        Check ((Get-PlatformAssets @(Get-PlatformPlan)).Count -eq 0) 'nothing registered for this version: nothing is taken in'
        $asked.Clear()
        $trial = foreach ($p in 'macos-arm64', 'linux-x64') {
            $folder = (New-Item -ItemType Directory -Path (Join-Path $WorkRoot "trial-$p")).FullName
            Write-Lf (Join-Path $folder "ModAVD-$Version-$p-sources.tar.gz") 'x'
            $folder
        }
        foreach ($c in @(@($trial[0]), 'macos-arm64'), @(@($trial[1]), 'linux-x64'), @($trial, 'macos-arm64 linux-x64')) {
            $DesktopAssets = $c[0]
            Check (((Get-PlatformAssets @(Get-PlatformPlan)).Keys -join ' ') -ceq $c[1] -and $asked[-1].Contains('--assets') -and -not ($asked -match '--platform ')) "folders alone decide in a trial: $($c[1])"
        }
        Check (@(Show-Plan)[0] -match '只能试包') 'and the plan says it is one'
        $DesktopAssets = $trial[0], $trial[0]
        Check-Throws { Get-PlatformAssets @(Get-PlatformPlan) } 'macos-arm64 给了两个目录' 'one folder for each platform'
        $DesktopAssets = @($WorkRoot)
        Check-Throws { Get-PlatformPlan } '要正好有一个平台' 'a folder without a package is refused'
    }

    # 放进输出：没有别的平台也没放过时一步都不跑；扫过才记下
    $Output = Join-Path $WorkRoot 'out'; $Wt = $WorkRoot; $Changelog = 'changelog'; $PrivateRules = Join-Path $WorkRoot 'rules'; $OutputRoot = $WorkRoot
    Write-Lf $PrivateRules '{}'
    New-Item -ItemType Directory -Path $Output | Out-Null
    Write-Packages
    foreach ($n in 'SHA256SUMS.txt', 'release-notes.md') { Write-Lf (Join-Path $Output $n) $n }
    $seen = [Collections.Generic.List[string]]::new()
    $scan = @{ fails = $false }
    function Invoke-Tool { $seen.Add("$args"); if ($args[0] -ceq 'privacy-release' -and $scan.fails) { throw 'private name' } }
    function Use-Local { $null }
    $PlatformAssets = [ordered]@{}
    Sync-PlatformPackages
    Check ($seen.Count -eq 0) 'a release for Windows alone goes on as before'
    $PlatformAssets = [ordered]@{ 'linux-x64' = 'a'; 'macos-arm64' = 'b' }
    $scan.fails = $true
    Check-Throws { Sync-PlatformPackages } 'private name' 'private names in the new announcement stop the chain'
    $scan.fails = $false; $seen.Clear()
    Sync-PlatformPackages
    Check ($seen.Count -eq 2 -and $seen[0].Contains('platforms') -and $seen[0].EndsWith('--platform-record a --platform-record b') -and $seen[1].StartsWith('privacy-release')) 'a failed scan is repeated'
    $seen.Clear()
    Sync-PlatformPackages
    Check ($seen.Count -eq 1) 'an unchanged one is not scanned again'
    Write-Lf $PrivateRules '{"rules":{}}'
    Sync-PlatformPackages
    Check ($seen.Count -eq 3 -and $seen[2].StartsWith('privacy-release')) 'other private rules scan it again'
    $PlatformAssets = [ordered]@{}; $seen.Clear()
    $snapshot = Get-Content (Join-Path $Output 'snapshot.json') -Raw | ConvertFrom-Json -AsHashtable
    $snapshot.packages += @{ file = 'ModAVD-0.60.0-macos-arm64.zip'; platform = 'macos-arm64'; full = $false }
    Write-Lf (Join-Path $Output 'snapshot.json') ($snapshot | ConvertTo-Json -Depth 4)
    Sync-PlatformPackages
    Check ($seen[0].StartsWith('platforms') -and -not $seen[0].Contains('--platform-record')) 'a package that is no longer wanted is taken out'

    # issue：只改了别的平台的 PR，不带那个平台时留着
    $IssueNumbers = @('7'); $KeepIncoming = @(); $prevTag = 'v0.59.0'; $changed = @{ files = @('ports/linux/package.py'); second = @() }
    $Repository = New-Repo (Join-Path $WorkRoot 'prs')
    Add-Commit $Repository 'README.md' 'x' 'base' | Out-Null
    $changed.merge = Add-Commit $Repository 'tools/pubrel/config/package-inputs.json' '{"linux-x64":{}}' 'registration'
    function Get-PreviousEngineRegistration {}
    function Get-PreviousPublishedSeries {}
    function Get-IssuePatchText { $changed.patches }
    function Read-ReleaseComponents { @{ components = @{} } }
    # #8 改了 files，给了 second 才有 #9
    function Invoke-GhRead {
        if ($args[1] -match '/pulls/(\d+)/files$') { ConvertTo-Json -Compress @($changed[$(if ($Matches[1] -eq 9) { 'second' } else { 'files' })]) }
        else { 'ModAVD/ModAVD#8'; if ($changed.second) { 'ModAVD/ModAVD#9' } }
    }
    function Get-GhJson {
        if ($args[0] -ceq 'issue') { return [pscustomobject]@{ state = 'OPEN'; title = 't' } }
        [pscustomobject]@{ headRefName = 'feat/x'; baseRefName = 'main'; mergeCommit = [pscustomobject]@{ oid = $changed.merge }
            files = @($changed[$(if ($args[2] -eq 9) { 'second' } else { 'files' })] | ForEach-Object { [pscustomobject]@{ path = $_ } }) }
    }
    foreach ($KeepIncoming in @(), @('topic')) {
        foreach ($c in @('linux-x64', 'macos-arm64', @('ports/linux/package.py', 'changelog.d/a.fix.md')), @('linux-x64', 'macos-arm64', @('tools/pubrel/config/package-inputs.json')),
                @('macos-arm64', 'linux-x64', @('ports/macos/package.py', 'tests/macos/a.py', 'changelog.d/a.fix.md'))) {
            $mine, $other, $changed.files = $c
            foreach ($PlatformAssets in @{}, @{ $other = 'folder' }) {
                $got = Find-Issues @()
                Check ($got[0].Kind -ceq 'hold' -and $got[0].Note -match "不带的平台的包里（${mine}：ModAVD#8）") "a fix for $mine stays pending in a release with $(@('win-x64') + $PlatformAssets.Keys)"
            }
            # 带的时候，包里有没有它从提交上看不出来
            $PlatformAssets = @{ $mine = 'folder' }
            Check-Throws { Find-Issues @() } "在别的平台的包里：#7 t（${mine}：ModAVD#8）.*-IssuesFile" "with the $mine package someone has to say whether it is in there"
            $IssuesFile = Join-Path $WorkRoot 'platform-issues.psd1'
            Write-Lf $IssuesFile "@{ Issues = @(@{ Issue = 7; Prs = @(); Kind = 'close'; Note = 'in the package' }) }"
            Check ((Find-Issues @())[0].Note -ceq 'in the package') 'and that is what counts'
            $IssuesFile = ''
        }
        $PlatformAssets = @{}
        foreach ($port in 'linux', 'macos') {
            $changed.files = "ports/$port/package.py", 'package/a'
            Check ((Find-Issues @())[0].Kind -ceq 'close') "a PR for $port that also changes the Windows package is closed"
            # 修复本身在 Windows 包里，另一个 PR 只补了那个平台
            $changed.files = @("ports/$port/package.py"); $changed.second = @('package/a')
            foreach ($PlatformAssets in @{}, @{ $(if ($port -ceq 'linux') { 'linux-x64' } else { 'macos-arm64' }) = 'folder' }) {
                $got = @((Find-Issues @())[0])
                Check ($got[0].Kind -ceq 'close' -and ($got[0].Prs -join ' ') -ceq 'ModAVD#9') "a fix in the Windows package is closed whatever else changed ports/$port, in a release with $(@('win-x64') + $PlatformAssets.Keys)"
            }
            $PlatformAssets = @{}; $changed.second = @()
            $changed.patches = 'Refs ModAVD/ModAVD#7'
            Check ((Find-Issues @())[0].Kind -ceq 'close') "so is one in an emulator patch: ports/$port"
            $changed.patches = ''
        }
    }

    # 不带 Windows 的版本
    $Repository = New-Repo (Join-Path $WorkRoot 'repo')
    Add-Commit $Repository 'release/0.59.0.components.json' '{"schema":1,"version":"0.59.0","components":{"manager":{"tag":"v1.5.0"}},"sources":{"classic":"v0.53.0"}}' 'table' | Out-Null
    Invoke-Git $Repository tag 'v0.59.0'
    $PreviousDir = Join-Path $WorkRoot 'history'
    $table = Get-Content (Save-PreviousComponents) -Raw | ConvertFrom-Json
    Check ($table.version -ceq '0.60.0' -and $table.components.manager.tag -ceq 'v1.5.0') 'the component table is the previous one with this version'
    $Route = @{ Attachments = $false }
    Check-Throws { Assert-WithoutWindows } '先发 Windows' 'unreleased changes to the Windows package come first'
    $Route = @{ Attachments = $true; Head = 'HEAD' }
    Check-Throws { Assert-WithoutWindows } 'mirrorchyan_release\.yml 还不会跳过' 'the workflows on the release branch must know such a release'
    foreach ($n in 'mirrorchyan_release.yml', 'mirrorchyan_release_note.yml') { Add-Commit $Repository ".github/workflows/$n" 'id: windows-package' $n | Out-Null }
    Assert-WithoutWindows
    $Version = '0.59.0'
    Check-Throws { Assert-WithoutWindows } '应该带 Windows' 'a version whose engine is registered has Windows packages'
    $IssuesFile = Join-Path $WorkRoot 'issues.psd1'
    Write-Lf $IssuesFile "@{ Issues = @(@{ Issue = 9; Prs = @(); Kind = 'close'; Note = 'text' }) }"
    Check (@(Get-PlatformIssues)[0].Issue -eq 9) 'issues of such a release come from the list alone'
    foreach ($entry in "Prs = @('ModAVD#1'); Kind = 'close'; Note = 'text'", "Prs = @(); Kind = 'close'; Note = ' '") {
        Write-Lf $IssuesFile "@{ Issues = @(@{ Issue = 9; $entry }) }"
        Check-Throws { Get-PlatformIssues } '#9 不能写 Prs' "refused there: $entry"
    }
}

# ================= 主流程的预检：该调用的核对都调用了
Write-Host '== Preflight of the main flow'
& {
    $steps = foreach ($s in $ast.EndBlock.Statements[-1].Body.Statements) {
        if ($s.Left.VariablePath.UserPath -eq 'script:CurrentStage') { break }
        $s.Extent.Text
    }
    $preflight = [scriptblock]::Create($steps -join "`n")
    $WorkRoot = Join-Path $OwnRoot 'preflight'
    New-Item -ItemType Directory -Path $WorkRoot | Out-Null
    $StatePath = Join-Path $WorkRoot 'state.json'; $Utf8 = [Text.UTF8Encoding]::new($false)
    $Version = '0.60.0'; $Build = '0.53'; $ReleaseBranch = 'release/0.60'; $RelBranch = 'release-prep/0.60.0'; $NoFetch = $true; $NextSrc = $WorkRoot
    $given = Join-Path $WorkRoot 'given.zip'
    Write-Lf $given 'x'
    $seen = [Collections.Generic.List[string]]::new()
    function Step {}
    function Assert-ReleaseTools { $seen.Add('tools') }
    function Assert-RegisteredInputs { $seen.Add('registered hashes') }
    function Assert-CiTools($ci) { $seen.Add("ci tools $($ci.run)") }
    function Assert-WithoutWindows { $seen.Add('without windows') }
    function Assert-WindowOutputInputs {}
    function Get-RegisteredFiles([string[]]$options, [string]$folder) { $seen.Add("fetch $options") }
    function Set-RegisteredPaths { foreach ($n in 'NextEngine', 'NextEngineManifest', 'WindowArchive', 'WindowManifest') { Set-Variable -Scope 1 -Name $n -Value $given } }
    function Read-InputTable { @{ keep_incoming = @('registered-topic') } }
    function Initialize-History { Set-Variable -Scope 1 -Name prevTag -Value 'v0.59.0'; Set-Variable -Scope 1 -Name PreviousDir -Value $WorkRoot }
    function Invoke-Tool { 'v0.59.0' }
    function Get-ReleaseRoute { @{ Attachments = $false; Head = 'a' * 40 } }
    function Get-PlatformPlan { foreach ($p in $platforms.Keys) { [pscustomobject]@{ Platform = $p; Included = $platforms[$p]; Text = 'text' } } }
    function Get-PlatformAssets([object[]]$plan) { $assets = [ordered]@{}; foreach ($p in $plan | Where-Object Included) { $assets[$p.Platform] = 'folder' }; $assets }
    function Get-CiPackage { @{ run = $PackageRun; content = 'c' * 40; digest = 'sha256:1' } }
    function Confirm-WindowReleaseWorktree { $seen.Add('window'); 'b' * 40 }
    function Test-NextEngineShipped { $true }
    $platforms = [ordered]@{ 'linux-x64' = $false; 'macos-arm64' = $false }
    # 参数在调用处设：每次都从干净的一份开始
    function Run-Preflight([string]$Until) {
        $seen.Clear(); $script:PreflightState = @{}
        . $preflight | Out-Null
        $script:PreflightState = @{ keep = $KeepIncoming; platforms = $PlatformAssets.Keys -join ' ' }
    }
    & {
        $NextOnly = $true; $RegisteredInputs = $true; $State = @{ stages = @{} }
        Run-Preflight
        Check ($seen[0] -ceq 'fetch --parts engine,window,shared' -and -not $seen.Contains('registered hashes') -and $seen.Contains('window')) 'without paths the registered files are fetched'
        Check ($PreflightState.keep -join ',' -ceq 'registered-topic' -and -not $PreflightState.platforms) 'and the registered holds are taken'
        $KeepIncoming = @('mine'); $platforms['linux-x64'] = $platforms['macos-arm64'] = $true
        Run-Preflight
        Check ($PreflightState.keep -join ',' -ceq 'mine' -and $PreflightState.platforms -ceq 'linux-x64 macos-arm64') 'given holds win; the registered packages are fetched'
        $platforms['linux-x64'] = $platforms['macos-arm64'] = $false
        $PackageRun = '77'
        Run-Preflight
        Check ($seen.Contains('ci tools 77') -and $State.packageRun -ceq '77') 'the tools of a run are checked when it is first taken'
        Run-Preflight
        Check (-not ($seen -match '^ci tools')) 'and not again for the same run'
        $PackageRun = '78'
        Run-Preflight
        Check ($seen.Contains('ci tools 78')) 'another run is checked'
    }
    & {
        $NextOnly = $true; $RegisteredInputs = $false; $State = @{ stages = @{} }
        $NextEngine = $NextEngineManifest = $WindowArchive = $WindowManifest = $given
        Run-Preflight
        Check ($seen.Contains('registered hashes') -and -not ($seen -match '^fetch')) 'given paths are held against the registered hashes'
        $DryRun = $true
        Run-Preflight
        Check (-not $seen.Contains('registered hashes')) 'a trial may use other files'
    }
    & {
        $WithoutWindows = $true; $State = @{ stages = @{} }
        foreach ($p in @($platforms.Keys)) {
            $platforms[$p] = $true
            Run-Preflight -Until plan
            Check ($seen.Contains('without windows')) "a release with $p alone is checked before the plan ends"
            $platforms[$p] = $false
        }
        Check-Throws { Run-Preflight -Until plan } '一个平台都不带，没有可发的。linux-x64：text；macos-arm64：text' 'and needs another platform; the reasons are in the message'
    }
    Remove-Variable -Scope Script -Name PreflightState
}
# 接着上一版的记录写，先写在发版分支上的这一版要扣下的说明留着
& {
    $WorkRoot = Join-Path $OwnRoot 'previous-records'
    $Wt = Join-Path $WorkRoot 'ModAVD'; $PreviousDir = Join-Path $WorkRoot 'history'; $Version = '0.60.0'; $Utf8 = [Text.UTF8Encoding]::new($false)
    $own = Join-Path $Wt 'tools/pubrel/config'
    New-Item -ItemType Directory -Force $own, $PreviousDir | Out-Null
    Write-Lf (Join-Path $PreviousDir 'changelog.json') '{"v0.59.0":"published"}'
    Write-Lf (Join-Path $PreviousDir 'changelog-held.json') '{"v0.59.0":{"ModAVD":["old.fix.md"]}}'
    foreach ($config in $own, (Join-Path $WorkRoot 'config')) {
        Write-Lf (Join-Path $own 'changelog.json') '{"v0.59.0":"draft"}'
        Write-Lf (Join-Path $own 'changelog-held.json') '{"v0.60.0":{"ModAVDManager":["linux.fix.md"]},"v0.59.0":{"ModAVD":["draft.fix.md"]}}'
        Copy-PreviousRecords $config
        $held = Get-Content -LiteralPath (Join-Path $config 'changelog-held.json') -Raw | ConvertFrom-Json -AsHashtable
        Check ($held['v0.60.0'].ModAVDManager -join ',' -ceq 'linux.fix.md') 'what the release branch holds for this version is kept'
        Check ($held['v0.59.0'].ModAVD -join ',' -ceq 'old.fix.md' -and (Get-Content -LiteralPath (Join-Path $config 'changelog.json') -Raw) -match 'published') 'everything else is the record of the previous release'
    }
    Write-Lf (Join-Path $own 'changelog-held.json') '{}'
    Copy-PreviousRecords $own
    Check ((Get-FileHash -LiteralPath (Join-Path $own 'changelog-held.json')).Hash -ceq (Get-FileHash -LiteralPath (Join-Path $PreviousDir 'changelog-held.json')).Hash) 'without such an entry the record is copied as it is'
}
# 核对窗口来源的提交只取一次，登记每次都核
& {
    $WorkRoot = Join-Path $OwnRoot 'window-proof'
    $Repository = New-Repo (Join-Path $WorkRoot 'repo')
    $Wt = Join-Path $WorkRoot 'ModAVD'
    $ReleaseBranch = 'release/0.60'; $RelBranch = 'release-prep/0.60.0'; $ModavdBase = ''
    $Route = @{ Attachments = $false }; $InputRoot = 'inputs'
    Invoke-Git $Repository update-ref "refs/remotes/upstream/$ReleaseBranch" (Add-Commit $Repository 'a' 'a' 'base') | Out-Null
    $seen = [Collections.Generic.List[string]]::new()
    function Get-RegisteredFiles([string[]]$options, [string]$folder) { $seen.Add("fetch $options") }
    function Set-RegisteredPaths { $seen.Add('paths') }
    function Confirm-WindowRegistration { $seen.Add('registration') }
    try {
        $RegisteredInputs = $true
        $head = Confirm-WindowReleaseWorktree
        Confirm-WindowReleaseWorktree $head | Out-Null
        Check ($seen -join '; ' -ceq "fetch --parts window-source --content $Wt; paths; registration; registration") 'the proof of the window is fetched once, its registration checked each time'
        $seen.Clear(); $RegisteredInputs = $false; $script:WindowProofTaken = $false
        Confirm-WindowReleaseWorktree $head | Out-Null
        Check ($seen -join '; ' -ceq 'registration') 'nothing is fetched when the paths are given'
    } finally { Remove-Variable -Scope Script -Name WindowProofTaken -ErrorAction Ignore }
}

# ================= Test-NextEngineShipped
Write-Host '== Test-NextEngineShipped'
$Repository = New-Repo (Join-Path $OwnRoot 'modavd')
Add-Commit $Repository 'patches/BASE.md' "# ModAVD`n`n## 新一代引擎`n`n说明。`n" 'no table' | Out-Null
$prevTag = 'v0.50.0'
& $GitExe -C $Repository tag $prevTag
Check (-not (Test-NextEngineShipped)) 'no version table: not shipped'
Add-Commit $Repository 'patches/BASE.md' ("# ModAVD`n`n## 新一代引擎`n`n| 新引擎版本 | 编成品的版本 | 成品 SHA-256 | goldfish 补丁目录 | QEMU 提交 | gfxstream 提交 |`n" +
    "| --- | --- | --- | --- | --- | --- |`n| 0.50.0（``Pkg.BuildId=0.50.0``） | 0.50.0 | " + "3" * 64 + " | engine/goldfish/1 | " + "1" * 40 + " | " + "2" * 40 + " |`n") 'with row' | Out-Null
& $GitExe -C $Repository tag -f $prevTag
Check (Test-NextEngineShipped) 'a version table row: shipped'

# ================= Invoke-ReplayNextGoldfish（真实的布局：组包只导出经典的补丁，新引擎的补丁在发版 worktree 里）
Write-Host '== Invoke-ReplayNextGoldfish'
# 没有联网时 Try-Case 把抛出的错记成一条失败，不让后面的检查跟着中断
function Try-Case([string]$what, [scriptblock]$block) {
    try { return @(& $block) } catch { Check $false "$what ($($_.Exception.Message.Split([Environment]::NewLine)[0]))"; return @() }
}
function Write-Series([string]$path, [int]$count, [string]$head, [string]$tree) {
    # 组包写出的 series.json：这一版的经典组和 worktree 里的 engine/ 组放在一起
    [IO.File]::WriteAllText($path, ('[{"dir":"qemu/0.51.0","repo":"external/qemu","base":"' + 'a' * 40 + '","head":"' + 'c' * 40 + '","count":1,"tree":"' + 'd' * 40 + '"},' +
            '{"dir":"engine/goldfish/1","repo":"hardware/generic/goldfish","base":"' + $base + '","head":"' + $head + '","count":' + $count + ',"tree":"' + $tree + '"}]'))
}
$case = Join-Path $OwnRoot 'goldfish-first'
New-Item -ItemType Directory -Path $case | Out-Null
$SrcRoot = $case
$Output = Join-Path $case 'out'
$Wt = Join-Path $case 'wt'
$pinsFixture = Join-Path $Wt 'tools/pubrel/config'
New-Item -ItemType Directory -Force $pinsFixture | Out-Null
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'config/components.json') -Destination (Join-Path $pinsFixture 'components.json')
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
# 新引擎的补丁在这次发版 worktree 的 patches\engine\ 下（已提交的）；组包输出里只有经典的导出，没有 engine\
$patchDir = Join-Path $Wt 'patches\engine\goldfish\1'
New-Item -ItemType Directory -Path $patchDir -Force | Out-Null
& $GitExe -C $srcTree format-patch -q "$base..$head" -o $patchDir | Out-Null
$classicDir = Join-Path $Output 'patches\qemu\0.51.0'
New-Item -ItemType Directory -Path $classicDir -Force | Out-Null
[IO.File]::WriteAllText((Join-Path $classicDir '0001-classic.patch'), 'classic patch of this release')
$tree = Get-Tree $srcTree $head
Write-Series (Join-Path $Output 'patches\series.json') 2 $head $tree
# 同一份 series.json 里还有 engine/qemu 组（由 Invoke-ReplayNextQemu 回放）：goldfish 的回放不该因它停下
$seriesPath = Join-Path $Output 'patches\series.json'
$rows = @(Get-Content -LiteralPath $seriesPath -Raw -Encoding utf8 | ConvertFrom-Json)
$rows += [pscustomobject]@{ base = '1' * 40; dir = 'engine/qemu/1'; head = '2' * 40; repo = 'third_party/qemu'; upstream = 'platform/external/qemu'; count = 1; platforms = @(, @('windows')); tree = '3' * 40 }
[IO.File]::WriteAllText($seriesPath, (ConvertTo-Json -InputObject $rows -Depth 5))
Check (-not (Test-Path -LiteralPath (Join-Path $Output 'patches\engine'))) 'the layout: the package output has no engine\ export'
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
& {
    $Unattended = $true
    function Warn([string]$m) { Note $m }
    $held = Find-Issues (@($classicSource) + $entries)
    $unsure = @($held | Where-Object { $_.Kind -ceq 'hold' -and $_.Note -ceq '找不到修它的 PR，要人核对。' })
    Check ($unsure.Count -eq 1 -and $unsure[0].Issue -eq 8) 'unattended: such an issue is held, not closed, and does not stop the release'
    $PushedIssues = @()
    $none = Find-Issues (@($classicSource) + $entries)
    Check ($none.Count -eq 0) 'unattended: a release without issues stays one'
}

# 标题不是发版标志：#636 是功能，改过标题的发版 PR 也不算修复；同一 PR 对多张工单只查一次。
& {
    $IssueNumbers = @('635', '636')
    $KeepIncoming = @()
    $seen = @{}
    function Get-GhJson {
        if ($args[0] -eq 'issue') { return @{ state = 'OPEN'; title = 'fix' } }
        if ($args[0] -ne 'pr' -or $args[-1] -ne 'headRefName,baseRefName,files,mergeCommit') { throw "unexpected gh $args" }
        $num = $args[2]
        if ($seen.ContainsKey($num)) { throw "duplicate PR request #$num" }
        $seen[$num] = $true
        $data = @{ title = 'release'; baseRefName = 'release/0.53'; files = @(@{ path = 'tools/pubrel/release.ps1' }); mergeCommit = @{ oid = 'e' * 40 } }
        switch ($num) {
            636 { $data.title = '发版工具：附带社区管理器'; $data.headRefName = 'feat/community-flutterui'; $data.baseRefName = 'main' }
            349 { $data.headRefName = 'rel/0.44.1'; $data.baseRefName = 'release/0.44' }
            491 { $data.headRefName = 'rel/0.44.1-prep'; $data.baseRefName = 'release/0.44' }
            492 { $data.headRefName = 'rel/0.44.1-prep' }
            493 { $data.headRefName = 'rel/0.53.0-prep-fix' }
            645 { $data.headRefName = 'release-prep/0.53.0' }
            482 { $data.headRefName = 'release-files/0.53.0' }
            483 { $data.headRefName = 'release-files/0.53.0-2' }
            484 { $data.headRefName = 'release-prep/0.53.0-changelog'; $data.files = @(@{ path = 'changelog.d/test.fix.md' }) }
            485 { $data.headRefName = 'release-prep/0.53.0'; $data.baseRefName = 'main' }
            486 { $data.headRefName = 'release-prep/0.52.0' }
            487 { $data.headRefName = 'release-prep/0.53.0-fix' }
            488 { $data.headRefName = '' }
            489 { $data.headRefName = 'rel/0.44.1' }
            490 { $data.headRefName = 'rel/0.53.0-fix' }
            default { throw "unexpected PR $args" }
        }
        $data
    }
    function Invoke-GhRead {
        if ($args[1] -cmatch '^repos/ModAVD/ModAVDManager/compare/e{40}\.\.\.1{40}\?per_page=1$') { return 'ahead' }
        if ($args[1] -notlike '*/timeline' -or $args[-1] -match 'title' -or $args[-1] -notmatch 'merged_at') { throw "unexpected timeline $args" }
        'ModAVD/ModAVD#636', 'ModAVD/ModAVD#645', 'other/ModAVD#512', 'ModAVD/ModAVDManager#482',
        'ModAVD/ModAVDManager#483', 'ModAVD/ModAVD#484', 'ModAVD/ModAVD#485', 'ModAVD/ModAVD#486', 'ModAVD/ModAVD#487',
        'ModAVD/ModAVD#349', 'ModAVD/ModAVD#489', 'ModAVD/ModAVD#490', 'ModAVD/ModAVD#491', 'ModAVD/ModAVD#492', 'ModAVD/ModAVD#493'
    }
    $got = Find-Issues @()
    Check ($got.Count -eq 2 -and ($seen.Keys | Sort-Object) -join ',' -eq '349,482,483,484,485,486,487,489,490,491,492,493,636,645') 'cache branch and file lookups, including release and notes-only PRs'
    foreach ($row in $got) {
        Check ($row.Prs -join ',' -eq 'ModAVD#485,ModAVD#486,ModAVD#487,ModAVD#489,ModAVD#490,ModAVD#492,ModAVD#493,ModAVD#636') 'exclude current and legacy release pairs, not feature titles or lookalikes'
    }
    Check-Throws { Get-IssuePr 'ModAVD/ModAVD' 488 } '来源或目标分支' 'missing PR metadata cannot count as a fix'
}

# 时间线和文件列表用离线数据，文件分类跑汇总更新说明用的 Python。
& {
    $Python = (Get-Command python -CommandType Application | Select-Object -First 1).Source
    $Tool = Join-Path $PSScriptRoot 'release_tools.py'
    $KeepIncoming = @('window/windows-keymap-sequence-drag', 'window/windows-socket-inheritance')
    $IssueNumbers = @('483', '535', '536', '537', '538', '539')
    $IssuesFile = Join-Path $OwnRoot 'overrides.psd1'
    [IO.File]::WriteAllText($IssuesFile, "@{ Issues = @(@{ Issue = 539; Prs = @('ModAVD#549'); Kind = 'close'; Note = 'manual' }) }")
    $timeline = @{
        '483' = @('ModAVD#533', 'ModAVDManager#382', 'ModAVD#549', 'ModAVD#566')
        '535' = @('ModAVD#563', 'ModAVDManager#386')
        '536' = @('ModAVD#564')
        '537' = @('ModAVD#549', 'ModAVD#563', 'ModAVD#564')
        '538' = @('ModAVD#563', 'ModAVD#549', 'ModAVD#563')
    }
    function Get-GhJson {
        if ($args[0] -eq 'issue') { return @{ state = 'OPEN'; title = 'fix' } }
        if ($args[0] -eq 'pr' -and $args[-1] -like 'headRefName,*') {
            return @{ headRefName = 'fix/feature'; baseRefName = 'main'; files = @(@{ path = 'file' }); mergeCommit = @{ oid = 'e' * 40 } }
        }
        if ($args[0] -ne 'pr' -or $args[-1] -ne 'body') { throw "unexpected gh $args" }
        switch ($args[2]) {
            '549' { @{ body = "See ModAVD/ModAVD#537`r`n- Refs ModAVD/ModAVD#483、ModAVD/ModAVD#538（补丁）" } }
            '563' { @{ body = "修复：Refs: ModAVD/ModAVD#535, ModAVD/ModAVD#5370; see ModAVD/ModAVD#537`nRefs ModAVD/ModAVD#538" } }
            default { throw "unexpected PR body $args" }
        }
    }
    function Invoke-GhRead {
        if ($args[1] -cmatch '^repos/ModAVD/ModAVDManager/compare/e{40}\.\.\.1{40}\?per_page=1$') { return 'ahead' }
        if ($args[1] -match '/issues/(\d+)/timeline$') {
            $id = $Matches[1]
            if (-not $timeline.ContainsKey($id)) { throw "unexpected issue #$id" }
            foreach ($ref in $timeline[$id]) { "ModAVD/$ref" }
        } elseif ($args[1] -match '/pulls/(\d+)/files$' -and $args -contains '--paginate') {
            switch ($Matches[1]) {
                # 533 和 549 是 incoming/ 分成 engine/、window/ 以前合的
                '533' { '["incoming/windows-keymap-tap-hints/0001.patch","changelog.d/483-tap-sequence-hints.fix.md"]' }
                '549' { '["incoming/windows-keymap-sequence-drag/0001.patch","changelog.d/483-sequence-drag.fix.md","docs/input.md"]' }
                '563' { '["incoming/window/windows-socket-inheritance/0003.patch","package/tests/test-bridge-sync.ps1"]' }
                '564' { '["incoming/window/windows-socket-inheritance/0004.patch"]'; '["package/modavd-bridge.ps1"]' }
                '566' { '["changelog.d/note.fix.md"]' }
                default { throw "unexpected PR $args" }
            }
        } else { throw "unexpected gh $args" }
    }
    Check (((Get-IncomingPr 'ModAVD/ModAVD' 549).refs -join ',') -ceq '483,538') 'Refs in a bullet, two targets and trailing text'
    Check (((Get-IncomingPr 'ModAVD/ModAVD' 563).refs -join ',') -ceq '535,5370,538') 'inline Refs and a standalone line, not incidental mentions'
    $got = Find-Issues @()
    Check ($got[0].Kind -eq 'hold' -and -not $got[0].Prs -and $got[0].Note -match 'incoming/window/windows-keymap-sequence-drag') '#483: held #549 outweighs shipped #533 and Manager #382, ignoring notes-only #566'
    Check ($got[1].Kind -eq 'hold' -and -not $got[1].Prs -and $got[1].Note -match 'incoming/window/windows-socket-inheritance') '#535: held #563 outweighs Manager #386'
    Check ($got[2].Kind -eq 'close' -and $got[2].Prs -join ',' -eq 'ModAVD#564') 'a shipped script on the second page counts'
    Check ($got[3].Kind -eq 'close' -and $got[3].Prs -join ',' -eq 'ModAVD#564') 'mentions and Refs to other issues do not block #537'
    Check ($got[4].Kind -eq 'hold' -and $got[4].Note -match 'incoming/window/windows-keymap-sequence-drag、incoming/window/windows-socket-inheritance') 'name both held topics'
    Check ($got[5].Kind -eq 'close' -and $got[5].Note -eq 'manual') 'IssuesFile takes precedence'
    $IssueNumbers = @('535')
    [IO.File]::WriteAllText($IssuesFile, "@{ Issues = @(@{ Issue = 535; Prs = @('ModAVDManager#386'); Kind = 'close'; Note = 'manual' }) }")
    $got = Find-Issues @()
    Check ($got[0].Kind -eq 'close' -and $got[0].Note -eq 'manual') 'explicit override may release a mixed issue'
    $IssuesFile = ''
    $KeepIncoming = @('window/windows-socket-inheritance')
    $got = Find-Issues @()
    Check ($got[0].Kind -eq 'hold') 'a single KeepIncoming topic reaches the classifier as one argument'
    $KeepIncoming = @()
    $got = Find-Issues @()
    Check ($got[0].Kind -eq 'close' -and $got[0].Prs -join ',' -eq 'ModAVD#563,ModAVDManager#386') 'without KeepIncoming both PRs count'
    # release.yml：修复合进了 main、没进发版分支的，这一版里没有
    $Unattended = $true
    $ReleaseBranch = 'release/0.53'; $Route = @{ Head = Invoke-Git $Repository rev-parse HEAD }
    $got = Find-Issues @()
    Check ($got.Count -eq 1 -and $got[0].Kind -eq 'hold' -and $got[0].Note -match 'ModAVD/ModAVD#563 还没进 release/0\.53' -and -not $got[0].Prs) 'unattended: a fix that is only on main holds its issue'
    # 挑进发版分支的另有一个 PR：它进来了，main 上那个就不算没发
    $timeline['535'] = @('ModAVD#563', 'ModAVD#582')
    foreach ($case in @(@('release/0.53', $Route.Head, 'close', 'ModAVD#582', 'fix/feature'), @('main', $Route.Head, 'hold', '', 'fix/feature'), @('release/0.53', ('e' * 40), 'hold', '', 'fix/feature'), @('release/0.53', $Route.Head, 'hold', '', 'main'))) {
        function Get-GhJson {
            if ($args[0] -eq 'issue') { return @{ state = 'OPEN'; title = 'fix' } }
            $picked = $args[2] -eq 582
            @{ headRefName = $(if ($picked) { $case[4] } else { 'fix/feature' }); baseRefName = $(if ($picked) { $case[0] } else { 'main' }); files = @(@{ path = 'file' }); mergeCommit = @{ oid = $(if ($picked) { $case[1] } else { 'e' * 40 }) } }
        }
        $got = Find-Issues @()
        Check ($got[0].Kind -ceq $case[2] -and ($got[0].Prs -join ',') -ceq $case[3] -and $got[0].Note.Contains('ModAVD/ModAVD#563 还没进 release/0.53')) "unattended: a fix picked into the release branch counts, the one left on main is named ($($case[4]) to $($case[0]), $($case[2]))"
    }
}

# 下一版：上一版分支已有前两个补丁，只打新增的第三个
$c3 = Add-Commit $srcTree 'c.txt' "four`n" "patch three`n`nRefs ModAVD/ModAVD#9"
$head = $c3
& $GitExe -C $srcTree format-patch -q "$base..$head" -o $patchDir | Out-Null
$tree3 = Get-Tree $srcTree $head
Write-Series (Join-Path $Output 'patches\series.json') 3 $head $tree3
$prevHead = ("$(& $GitExe -C $replay rev-parse $ReleaseBranch)").Trim()
$Version = '0.50.1'
$PrevBranch = 'release/0.50'
# 上一版的标签里，这个目录还叫 next/（0.59.1 及以前）：认得出是同一组，接着打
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

# 改名以前编的成品：构建清单里是 next/goldfish/1，头是构建时的提交；series.json 的头是导出时的，构建树里没有
$PrevBranch = 'release/0.51'
$NextEngineManifest = Join-Path $case 'old-names.json'
[IO.File]::WriteAllText($NextEngineManifest, (ConvertTo-Json -Depth 4 @{ groups = @(@{ dir = 'next/goldfish/1'; head = $head }) }))
Write-Series (Join-Path $Output 'patches\series.json') 3 ('9' * 40) $tree3
$entries = @(Try-Case 'engine built before the rename: replay' { Invoke-ReplayNextGoldfish })
Check ($entries.Count -eq 1 -and $entries[0].Dir -eq 'engine/goldfish/1' -and (Get-Tree $replay $entries[0].Head) -eq $tree3) 'engine built before the rename: checked against its build head'
# 发版分支里还是 patches\next\（release/0.59）：认得出是引擎组，补丁照原来的目录取，上一版接着打
$oldWt = $Wt
$Wt = Join-Path $case 'wt-old'
New-Item -ItemType Directory -Force (Join-Path $Wt 'patches\next\goldfish') | Out-Null
Copy-Item -LiteralPath $patchDir -Destination (Join-Path $Wt 'patches\next\goldfish\1') -Recurse
$oldSeries = Join-Path $Output 'patches\series.json'
[IO.File]::WriteAllText($oldSeries, [IO.File]::ReadAllText($oldSeries).Replace('engine/goldfish/1', 'next/goldfish/1'))
& $GitExe -C $replay checkout -q --detach
& $GitExe -C $replay branch -q -D release/0.52
$entries = @(Try-Case 'release branch with patches\next: replay' { Invoke-ReplayNextGoldfish })
Check ($entries.Count -eq 1 -and $entries[0].Dir -eq 'next/goldfish/1' -and $entries[0].Prev -eq $prevHead -and (Get-Tree $replay $entries[0].Head) -eq $tree3) 'release branch with patches\next: only the new patch, from its own folder'
Check ((Get-NextSeriesKey $oldSeries).StartsWith('next/goldfish/1|')) 'release branch with patches\next: its engine groups are in the package fingerprint'
$oldText = Get-IssuePatchText $entries @(Get-PreviousPublishedSeries (Get-PreviousEngineRegistration))
Check ($oldText -match 'ModAVD/ModAVD#9' -and $oldText -notmatch 'ModAVD/ModAVD#7') 'release branch with patches\next: only the new patch is scanned for issues'
$Wt = $oldWt
$NextEngineManifest = ''
Write-Series $oldSeries 3 $head $tree3

# ================= Invoke-ReplayNextQemu
Write-Host '== Invoke-ReplayNextQemu'
# 沿用上面的 goldfish 组；旧版本没有 engine/qemu/，分支和标签直接指向上游。
# 发版 worktree 的 series.json：这几例没有 engine/qemu 组，照旧直接给上游提交打标签
[IO.File]::WriteAllText((Join-Path $Wt 'patches\series.json'), '[]')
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
# 弯引号对 PowerShell 也是引号：清单里的文字要原样读得回来
foreach ($text in "it's", "doesn$([char]0x2019)t", "$([char]0x2018)x$([char]0x2019)", "x$([char]0x2019); Kind = $([char]0x2018)close", 'a "b" $c `d') {
    Check ((& ([scriptblock]::Create((Q $text)))) -ceq $text) "the plan keeps $text"
}

# 同一个次版本从上游原样换到有补丁的 QEMU。构建用真实的回放和清单取值函数，发布仓库里只有上游提交。
Write-Host '== Patched QEMU 11'
$seriesPath = Join-Path $Wt 'patches\series.json'
$oldRows = @(Get-Content -LiteralPath (Join-Path $Output 'patches\series.json') -Raw | ConvertFrom-Json)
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
Add-Commit $qSrc 'qemu.txt' "qemu`nfirst`n" 'QEMU patch one' | Out-Null
$q2 = Add-Commit $qSrc 'two.txt' "second`n" "QEMU patch two`n`nRefs ModAVD/ModAVD#10"
$qTree = Get-Tree $qSrc $q2
$qDir = Join-Path $Wt 'patches\engine\qemu\1'
New-Item -ItemType Directory -Path $qDir -Force | Out-Null
Invoke-Git $qSrc format-patch -q "$q..$q2" -o $qDir
Invoke-Git $qSrc checkout -q --detach $q
# 故意让 series.json 的 head 在构建树里找不到，以验证逐提交核树读的是构建清单。
$qSeries = [ordered]@{ dir = 'engine/qemu/1'; repo = 'third_party/qemu'; base = $q; head = 'f' * 40; count = 2; tree = $qTree }
$rows = @($qSeries) + $oldRows
[IO.File]::WriteAllText($seriesPath, (ConvertTo-Json -InputObject $rows))
Copy-Item -LiteralPath $seriesPath -Destination (Join-Path $Output 'patches\series.json')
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
# 数量、最终树、构建历史或来源不符时，不能移动已有分支或写出标签。
$qBuilt.patches = 3
[IO.File]::WriteAllText($NextEngineManifest, ($built | ConvertTo-Json -Depth 6))
Check-Throws { Invoke-ReplayNextQemu $false } '构建清单与.*不匹配' 'QEMU patch count mismatch'
$qBuilt.patches = 2
$qBuilt.tree = $qSeries.tree = '9' * 40
[IO.File]::WriteAllText($seriesPath, (ConvertTo-Json -InputObject $rows))
[IO.File]::WriteAllText($NextEngineManifest, ($built | ConvertTo-Json -Depth 6))
Check-Throws { Invoke-ReplayNextQemu $false } '最终树.*对不上' 'QEMU final tree mismatch'
$qBuilt.tree = $qSeries.tree = $qTree
[IO.File]::WriteAllText($seriesPath, (ConvertTo-Json -InputObject $rows))
# 相同基线、提交数和最终树，只换掉中间那棵树。
$otherFirst = Invoke-Git $qSrc commit-tree $qTree -p $q -m 'different first tree'
$qBuilt.head = Invoke-Git $qSrc commit-tree $qTree -p $otherFirst -m 'same final tree'
[IO.File]::WriteAllText($NextEngineManifest, ($built | ConvertTo-Json -Depth 6))
Check-Throws { Invoke-ReplayNextQemu $false } '逐提交的树.*对不上' 'QEMU intermediate build tree mismatch'
$qBuilt.head = Invoke-Git $qSrc rev-parse HEAD
[IO.File]::WriteAllText($NextEngineManifest, ($built | ConvertTo-Json -Depth 6))
$snapshot.engine_next.upstream[0].commit = $qBuilt.Head
[IO.File]::WriteAllText($snapPath, ($snapshot | ConvertTo-Json -Depth 6))
Check-Throws { Invoke-ReplayNextQemu $false } '公开基线.*不匹配' 'QEMU upstream cannot be the patched build head'
$snapshot.engine_next.upstream[0].commit = $q
[IO.File]::WriteAllText($snapPath, ($snapshot | ConvertTo-Json -Depth 6))
Check ((Invoke-Git $replay rev-parse $NextReleaseBranch) -eq $q -and -not (Invoke-Git $replay tag --list $NextTag)) 'no changed release refs after failed validation'
# Enabling the Next gfxstream lane is entirely data driven. A plain-text synthetic
# patch exercises the real git replay and build-manifest functions, never shipping code.
Check (@(Invoke-ReplayNextGfxstream $false).Count -eq 0 -and
    -not (Test-Path (Join-Path $SrcRoot 'gfxstream-next'))) 'gfxstream: no group needs no replay checkout'
$gfxHead = Add-Commit $gfxSrc 'gfx.txt' "gfx test`n" 'synthetic gfxstream patch'
$gfxTree = Get-Tree $gfxSrc $gfxHead
$gfxDir = Join-Path $Wt 'patches/engine/gfxstream/1'
New-Item -ItemType Directory -Path $gfxDir -Force | Out-Null
Invoke-Git $gfxSrc format-patch -q "$gfx..$gfxHead" -o $gfxDir
$gfxReplay = Join-Path $SrcRoot 'gfxstream-next'
& $GitExe clone -q -c core.autocrlf=false $gfxSrc $gfxReplay
Invoke-Git $gfxReplay remote remove origin
Invoke-Git $gfxSrc checkout -q --detach $gfx
$gfxSeries = [ordered]@{ dir = 'engine/gfxstream/1'; repo = 'hardware/google/gfxstream'; base = $gfx; head = $gfxHead; count = 1; tree = $gfxTree }
[IO.File]::WriteAllText($seriesPath, (ConvertTo-Json -InputObject (@($gfxSeries) + $rows)))
Copy-Item -LiteralPath $seriesPath -Destination (Join-Path $Output 'patches/series.json')
Check-Throws { Invoke-ReplayNextGfxstream $false } '补丁组数对不上' 'gfxstream: rejects missing build provenance'
$gfxBuild = & {
    . (Join-Path $PSScriptRoot '../build/next/build-next.ps1')
    $results = @(Invoke-PatchReplay -SourceRoot $NextSrc -SeriesFile $seriesPath -PatchesRoot (Join-Path $Wt 'patches'))
    [ordered]@{ schema = 2; stockOnly = $false; upstream = @(Get-UpstreamCommits $NextSrc -Groups $results); groups = @(Get-NextManifestGroups $results) }
}
$gfxBuilt = $gfxBuild.groups | Where-Object repo -eq 'hardware/google/gfxstream'
Check (($gfxBuild.upstream | Where-Object name -eq 'gfxstream').commit -eq $gfx -and $gfxBuilt.head -ne $gfx -and
    $gfxBuilt.tree -eq $gfxTree) 'gfxstream: build manifest keeps upstream base and actual replay tree separate'
[IO.File]::WriteAllText($NextEngineManifest, ($gfxBuild | ConvertTo-Json -Depth 6))
$nextSources = @(Invoke-ReplayNextSources $false)
Check (($nextSources.Name -join ',') -eq 'goldfish,qemu11,gfxstream-next') 'Next release dispatcher returns all declared source lanes'
$gfxEntry = $nextSources | Where-Object Name -eq 'gfxstream-next'
Check ($gfxEntry.Repo -eq 'ModAVD/ModAVDGfxstream' -and $gfxEntry.New -and $gfxEntry.Dir -eq $gfxSeries.dir -and
    $gfxEntry.Branch -eq $NextReleaseBranch -and $gfxEntry.Tag -eq $NextTag -and
    (Get-Tree $gfxReplay $gfxEntry.Head) -eq $gfxTree) 'gfxstream: first optional series matches the build tree and uses separate Next refs'
# libslirp is the other optional lane, next to the gfxstream one.
Check (@(Invoke-ReplayNextLibslirp $false).Count -eq 0 -and
    -not (Test-Path (Join-Path $SrcRoot 'libslirp'))) 'libslirp: no group needs no replay checkout'
Check (@($gfxBuild.upstream | Where-Object name -eq 'libslirp').Count -eq 0) 'libslirp: no group, no upstream entry in the build manifest'
$slirpSrc = New-Repo (Join-Path $NextSrc 'third_party\libslirp')
$slirp = Add-Commit $slirpSrc 'slirp.txt' "slirp`n" 'libslirp'
$slirpHead = Add-Commit $slirpSrc 'slirp.txt' "slirp test`n" 'synthetic libslirp patch'
$slirpTree = Get-Tree $slirpSrc $slirpHead
$slirpDir = Join-Path $Wt 'patches/engine/libslirp/1'
New-Item -ItemType Directory -Path $slirpDir -Force | Out-Null
Invoke-Git $slirpSrc format-patch -q "$slirp..$slirpHead" -o $slirpDir
$slirpReplay = Join-Path $SrcRoot 'libslirp'
& $GitExe clone -q -c core.autocrlf=false $slirpSrc $slirpReplay
Invoke-Git $slirpReplay remote remove origin
Invoke-Git $slirpSrc checkout -q --detach $slirp
$slirpSeries = [ordered]@{ dir = 'engine/libslirp/1'; repo = 'third_party/libslirp'; base = $slirp; head = $slirpHead; count = 1; tree = $slirpTree }
[IO.File]::WriteAllText($seriesPath, (ConvertTo-Json -InputObject (@($slirpSeries, $gfxSeries) + $rows)))
Copy-Item -LiteralPath $seriesPath -Destination (Join-Path $Output 'patches/series.json')
$slirpBuild = & {
    . (Join-Path $PSScriptRoot '../build/next/build-next.ps1')
    $results = @(Invoke-PatchReplay -SourceRoot $NextSrc -SeriesFile $seriesPath -PatchesRoot (Join-Path $Wt 'patches'))
    [ordered]@{ schema = 2; stockOnly = $false; upstream = @(Get-UpstreamCommits $NextSrc -Groups $results); groups = @(Get-NextManifestGroups $results) }
}
$slirpUpstream = $slirpBuild.upstream | Where-Object name -eq 'libslirp'
Check ($slirpUpstream.commit -eq $slirp -and $slirpUpstream.path -eq 'third_party/libslirp') 'libslirp: build manifest names the public base'
[IO.File]::WriteAllText($NextEngineManifest, ($slirpBuild | ConvertTo-Json -Depth 6))
$slirpSnapshot = @{ engine_next = @{ upstream = $slirpBuild.upstream; series = $slirpBuild.groups } }
[IO.File]::WriteAllText($snapPath, ($slirpSnapshot | ConvertTo-Json -Depth 6))
$nextSources = @(Invoke-ReplayNextSources $false)
Check (($nextSources.Name -join ',') -eq 'goldfish,qemu11,gfxstream-next,libslirp') 'Next release dispatcher includes the libslirp lane'
$slirpEntry = $nextSources | Where-Object Name -eq 'libslirp'
Check ($slirpEntry.Repo -eq 'ModAVD/ModAVDLibslirp' -and $slirpEntry.New -and $slirpEntry.Dir -eq $slirpSeries.dir -and
    $slirpEntry.Branch -eq $NextReleaseBranch -and $slirpEntry.Tag -eq $NextTag -and
    (Get-Tree $slirpReplay $slirpEntry.Head) -eq $slirpTree) 'libslirp: first optional series matches the build tree and uses separate Next refs'
[IO.File]::WriteAllText($snapPath, ($snapshot | ConvertTo-Json -Depth 6))
$unknownSeries = [ordered]@{ dir = 'engine/other/1'; repo = 'third_party/other'; base = $slirp; head = $slirpHead; count = 1; tree = $slirpTree }
[IO.File]::WriteAllText((Join-Path $Output 'patches/series.json'), (ConvertTo-Json -InputObject (@($unknownSeries) + $rows)))
Check-Throws { Invoke-ReplayNextGoldfish } '不知道怎么回放' 'an unknown Next group still stops the release chain'
[IO.File]::WriteAllText($seriesPath, (ConvertTo-Json -InputObject $rows))
Copy-Item -LiteralPath $seriesPath -Destination (Join-Path $Output 'patches/series.json')
[IO.File]::WriteAllText($NextEngineManifest, ($built | ConvertTo-Json -Depth 6))
$gold = Invoke-ReplayNextGoldfish
$patched = Invoke-ReplayNextQemu $false
Check ($gold.Dir -eq 'engine/goldfish/1' -and (Get-Tree (Join-Path $SrcRoot 'goldfish') $gold.Head) -eq $tree3) 'goldfish still replays with a QEMU group present'
Check ($patched.Dir -eq $qSeries.dir -and -not $patched.Contains('Upstream') -and $patched.Prev -eq $q -and $patched.PrevBranch -eq 'next/release/0.52') 'QEMU plan: real directory, not upstream, previous branch retained'
Check ($patched.Head -ne $q -and $patched.Head -ne $qBuilt.Head -and (Get-Tree $replay $patched.Head) -eq $qTree) 'QEMU release and build: different commits, same tree'
Check ((Invoke-Git $replay rev-parse $NextReleaseBranch) -eq $patched.Head -and (Invoke-Git $replay rev-parse $NextTag) -eq $patched.Head) 'QEMU branch and tag at the replayed head'
Check ((Invoke-Git $replay rev-parse "$NextTag~2") -eq $q -and (Invoke-Git $replay rev-parse "next-$prevTag") -eq $q) 'QEMU replay starts at the upstream base and preserves the previous tag'
$again = Invoke-ReplayNextQemu $false
Check ($again.Head -eq $patched.Head -and $again.Prev -eq $q) 'QEMU rerun preserves both head and previous release'
Check ((Get-IssuePatchText @($gold, $patched) $oldRows) -match 'ModAVD/ModAVD#10') 'QEMU issue appears in the patch scan'
# 引擎在别的电脑上编的：构建清单里的提交不在本机。只少了逐提交的比对，提交数和最后的树照样核。
& {
    $here = $built | ConvertTo-Json -Depth 6
    $elsewhere = $here | ConvertFrom-Json
    foreach ($g in $elsewhere.groups) { $g.head = 'e' * 40 }
    [IO.File]::WriteAllText($NextEngineManifest, ($elsewhere | ConvertTo-Json -Depth 6))
    $sourceTree = $NextSrc
    foreach ($NextSrc in $sourceTree, '') {
        $where = if ($NextSrc) { 'a source tree without that commit' } else { 'no source tree' }
        $said = @($goldThere = Invoke-ReplayNextGoldfish; $qThere = Invoke-ReplayNextQemu $false) 6>&1 | ForEach-Object { "$_" }
        Check ($goldThere.Head -eq $gold.Head -and $qThere.Head -eq $patched.Head) "built elsewhere, ${where}: the same replay"
        Check (@($said -match '不在本机').Count -eq 2) "built elsewhere, ${where}: said for both"
    }
    $NextSrc = $sourceTree
    $good = [IO.File]::ReadAllText($seriesPath)
    foreach ($g in $elsewhere.groups | Where-Object repo -eq 'third_party/qemu') { $g.tree = '9' * 40 }
    [IO.File]::WriteAllText($NextEngineManifest, ($elsewhere | ConvertTo-Json -Depth 6))
    [IO.File]::WriteAllText($seriesPath, $good.Replace($qTree, '9' * 40))
    Check-Throws { Invoke-ReplayNextQemu $false } '最终树.*对不上' 'built elsewhere: another final tree still stops'
    [IO.File]::WriteAllText($seriesPath, $good)
    [IO.File]::WriteAllText($NextEngineManifest, $here)
    # 源码仓库坏了、不在，不是「在别处编的」
    & {
        $NextSrc = Join-Path $case 'no-repositories'
        New-Item -ItemType Directory -Force (Join-Path $NextSrc 'third_party\qemu') | Out-Null
        Check-Throws { Invoke-ReplayNextGoldfish } 'git -C' 'goldfish: a source tree without the repository stops'
        Check-Throws { Invoke-ReplayNextQemu $false } 'git -C' 'QEMU: a folder that is no repository stops'
    }
    # 提交在本机，却不是在基线上打出来的：不能当成「不在本机」放过去
    $wrong = $here | ConvertFrom-Json
    foreach ($g in $wrong.groups) { $g.head = $g.base }
    [IO.File]::WriteAllText($NextEngineManifest, ($wrong | ConvertTo-Json -Depth 6))
    Check-Throws { Invoke-ReplayNextGoldfish } '对不上' 'goldfish: a build commit that is here is always compared'
    Check-Throws { Invoke-ReplayNextQemu $false } '对不上' 'QEMU: a build commit that is here is always compared'
    [IO.File]::WriteAllText($NextEngineManifest, $here)
}

# 下一个次版本：上一版已发同一个 engine/qemu 目录，这一版只新增一个补丁。上一版的头故意用和作者时间不同的
# 提交时间打（0.53.0 的 3d7e5bcd 就是这样），从基线重打必然换提交号；要从上一版的头接着打，新头是它的后代。
Write-Host '== Patched QEMU 11: next minor version'
$qBuiltHead2 = $qBuilt.head
Add-Commit $Repository 'patches/series.json' (ConvertTo-Json -InputObject $rows) 'goldfish and QEMU 1-2' | Out-Null
$prevTag = 'v0.52.1'
Invoke-Git $Repository tag $prevTag
Invoke-Git $replay checkout -q --detach $q
$env:GIT_COMMITTER_DATE = '2001-02-03T04:05:06+0000'
try { Invoke-Git $replay -c core.autocrlf=false am -q --keep-cr @(Get-ChildItem -LiteralPath $qDir -Filter *.patch | Sort-Object Name | ForEach-Object FullName) | Out-Null }
finally { Remove-Item Env:GIT_COMMITTER_DATE }
$drift = "$(Invoke-Git $replay rev-parse HEAD)".Trim()
Check ($drift -ne $patched.Head -and (Get-Tree $replay $drift) -eq $qTree) 'previous QEMU head: same tree, different commit from a base replay'
Invoke-Git $replay checkout -q --detach $q
Invoke-Git $replay branch -f next/release/0.52 $drift
Invoke-Git $replay tag -f next-v0.52.1 $drift
Invoke-Git $qSrc checkout -q --detach $qBuilt.Head
$q3 = Add-Commit $qSrc 'three.txt' "third`n" 'QEMU patch three'
$q3Tree = Get-Tree $qSrc $q3
Invoke-Git $qSrc format-patch -q --start-number 3 "$($qBuilt.Head)..$q3" -o $qDir
Invoke-Git $qSrc checkout -q --detach $q
$qSeries.count = 3; $qSeries.tree = $q3Tree
[IO.File]::WriteAllText($seriesPath, (ConvertTo-Json -InputObject $rows))
$qBuilt.head = $q3; $qBuilt.patches = 3; $qBuilt.tree = $q3Tree
[IO.File]::WriteAllText($NextEngineManifest, ($built | ConvertTo-Json -Depth 6))
$Version = '0.53.0'; $NextReleaseBranch = 'next/release/0.53'; $NextTag = "next-v$Version"
$next = Invoke-ReplayNextQemu $false
Check ($next.Prev -eq $drift -and $next.PrevBranch -eq 'next/release/0.52' -and $next.Dir -eq 'engine/qemu/1') 'next minor: Prev is the previous release head'
Check ((Invoke-Git $replay rev-parse "$($next.Head)~1") -eq $drift -and (Get-Tree $replay $next.Head) -eq $q3Tree) 'next minor: only the new patch on top of the previous head'
& $GitExe -C $replay merge-base --is-ancestor $drift $next.Head
Check (-not $LASTEXITCODE) 'next minor: the previous head is an ancestor of the new head'
Check ((Invoke-Git $replay rev-parse $NextTag) -eq $next.Head -and (Invoke-Git $replay rev-parse next-v0.52.1) -eq $drift) 'next minor: new tag, previous tag kept'
$again = Invoke-ReplayNextQemu $false
Check ($again.Head -eq $next.Head) 'next minor: rerun gives the same head'
# 改名以前编的成品，构建清单里还是 next/qemu/1
$qBuilt.dir = 'next/qemu/1'
[IO.File]::WriteAllText($NextEngineManifest, ($built | ConvertTo-Json -Depth 6))
$again = Invoke-ReplayNextQemu $false
Check ($again.Head -eq $next.Head -and $again.Dir -eq 'engine/qemu/1') 'an engine built when the folder was next/ is the same group'
# 发版分支里也还是 patches\next\
Copy-Item -LiteralPath (Split-Path $qDir) -Destination (Join-Path (New-Item -ItemType Directory -Force (Join-Path $Wt 'patches\next')).FullName 'qemu') -Recurse
Rename-Item -LiteralPath (Split-Path $qDir) 'qemu-away'
$qSeries.dir = 'next/qemu/1'
[IO.File]::WriteAllText($seriesPath, (ConvertTo-Json -InputObject $rows))
$again = Invoke-ReplayNextQemu $false
Check ($again.Head -eq $next.Head -and $again.Prev -eq $drift -and $again.Dir -eq 'next/qemu/1') 'a release branch with patches\next continues the previous QEMU head'
Rename-Item -LiteralPath (Join-Path $Wt 'patches\engine\qemu-away') 'qemu'
$qSeries.dir = 'engine/qemu/1'
[IO.File]::WriteAllText($seriesPath, (ConvertTo-Json -InputObject $rows))
$qBuilt.dir = 'engine/qemu/1'
[IO.File]::WriteAllText($NextEngineManifest, ($built | ConvertTo-Json -Depth 6))
# 上一版的头和上一版 series.json 记的补丁数对不上：停下，不动分支
Invoke-Git $replay branch -f next/release/0.52 $q
Check-Throws { Invoke-ReplayNextQemu $false } '上一版的头' 'next minor: previous head without its patches stops'
Invoke-Git $replay branch -f next/release/0.52 $drift
# A repack has the third patch in its checkout but shipped the old two-patch tag.
$previousBuiltTag = $prevTag
Add-Commit $Repository 'patches/series.json' (ConvertTo-Json -InputObject $rows) 'three registered, two shipped' | Out-Null
# 沿用的成品登记的是旧目录名
$actualQemu = [ordered]@{ dir = 'next/qemu/1'; repo = 'third_party/qemu'; base = $q; head = $qBuiltHead2; count = 2; tree = $qTree }
$carried = @{ tag = $previousBuiltTag; commit = (Invoke-Git $Repository rev-parse $previousBuiltTag); series = @($actualQemu) + $oldRows }
Add-Commit $Repository 'release/0.52.2.engine-sources.json' (ConvertTo-Json -InputObject $carried -Depth 5) 'repack source record' | Out-Null
$prevTag = 'v0.52.2'
Invoke-Git $Repository tag $prevTag
$afterRepack = Invoke-ReplayNextQemu $false
Check ($afterRepack.Prev -eq $drift -and (Invoke-Git $replay rev-parse "$($afterRepack.Head)~1") -eq $drift -and (Get-Tree $replay $afterRepack.Head) -eq $q3Tree) 'rebuild after a repack applies only the third patch on the published head'
$issueText = Get-IssuePatchText @($afterRepack) @(Get-PreviousPublishedSeries (Get-PreviousEngineRegistration))
Check ($issueText -match 'QEMU patch three' -and $issueText -notmatch 'QEMU patch two') 'rebuild after a repack includes the third patch in issue planning'
# 沿用引擎的那一版进了第二位：它没有自己的源码分支，上一版的头在编那个引擎的版本的分支上
Add-Commit $Repository 'release/0.53.0.engine-sources.json' (ConvertTo-Json -InputObject $carried -Depth 5) 'carried over a minor version' | Out-Null
$prevTag = 'v0.53.0'
Invoke-Git $Repository tag $prevTag
$acrossMinor = Invoke-ReplayNextQemu $false
Check ($acrossMinor.Prev -eq $drift -and $acrossMinor.PrevBranch -ceq 'next/release/0.52') 'a rebuild after an engine carried over a minor version names the branch that has the previous head'
$goldRepo = Join-Path $SrcRoot 'goldfish'
$goldRow = $oldRows | Where-Object repo -ceq 'hardware/generic/goldfish'
$goldOld = & $GitExe -C $goldRepo rev-list --all | Where-Object { (Get-Tree $goldRepo $_) -ceq $goldRow.tree } | Select-Object -First 1
Invoke-Git $goldRepo tag -f $carried.tag $goldOld | Out-Null
$goldAcross = Invoke-ReplayNextGoldfish
Check ($goldAcross.Prev -eq $goldOld -and $goldAcross.PrevBranch -ceq 'release/0.52') 'and so does goldfish'
$prevTag = $previousBuiltTag
# 换了目录：上一版没有这个目录，从基线整组打
$qDir2 = Join-Path $Wt 'patches\engine\qemu\2'
Copy-Item -LiteralPath $qDir -Destination $qDir2 -Recurse
$qSeries.dir = 'engine/qemu/2'; $qBuilt.dir = 'engine/qemu/2'
[IO.File]::WriteAllText($seriesPath, (ConvertTo-Json -InputObject $rows))
[IO.File]::WriteAllText($NextEngineManifest, ($built | ConvertTo-Json -Depth 6))
$moved = Invoke-ReplayNextQemu $false
& $GitExe -C $replay merge-base --is-ancestor $drift $moved.Head
$isAnc = -not $LASTEXITCODE
Check ((Invoke-Git $replay rev-parse "$($moved.Head)~3") -eq $q -and -not $isAnc -and (Get-Tree $replay $moved.Head) -eq $q3Tree -and $moved.Prev -eq $drift) 'new directory: the whole group from the base'
# 后面的用例按两个补丁的那一版取值
$qSeries.dir = 'engine/qemu/1'; $qBuilt.dir = 'engine/qemu/1'
$qSeries.count = 2; $qSeries.tree = $qTree; $qBuilt.patches = 2; $qBuilt.tree = $qTree; $qBuilt.head = $qBuiltHead2

# ================= Get-IssuePatchText
Write-Host '== Get-IssuePatchText'
$case = Join-Path $OwnRoot 'issue-text'
$Output = Join-Path $case 'out'
$Wt = Join-Path $case 'wt'
# 经典的补丁在组包输出里；新引擎的在发版 worktree 里（组包不导出）
foreach ($pair in @(@('patches\qemu\0.50.0\0001-old.patch', 'qemu-old'), @('patches\qemu\0.50.0\0002-old.patch', 'qemu-old-2'),
        @('patches\qemu\0.51.0\0001-fresh.patch', 'qemu-fresh'),
        @('wt:patches\engine\goldfish\1\0001-old.patch', 'next-old'), @('wt:patches\engine\goldfish\1\0002-old.patch', 'next-old-2'),
        @('wt:patches\engine\goldfish\1\0003-new.patch', 'next-new'))) {
    $f = if ($pair[0].StartsWith('wt:')) { Join-Path $Wt $pair[0].Substring(3) } else { Join-Path $Output $pair[0] }
    New-Item -ItemType Directory -Force (Split-Path $f -Parent) | Out-Null
    [IO.File]::WriteAllText($f, $pair[1])
}
$prevSeries = @([pscustomobject]@{ dir = 'qemu/0.50.0'; count = 2 }, [pscustomobject]@{ dir = 'engine/goldfish/1'; count = 2 })
$text = Get-IssuePatchText @([ordered]@{ Dir = 'qemu/0.50.0' }, [ordered]@{ Dir = 'engine/goldfish/1' }) $prevSeries
Check ($text -notmatch 'qemu-old') 'a directory the previous release had: not scanned again'
Check ($text -match 'next-new' -and $text -notmatch 'next-old') 'next: only the patches after the previous count'
$text = Get-IssuePatchText @([ordered]@{ Dir = 'qemu/0.51.0' }, [ordered]@{ Dir = 'engine/goldfish/1' }, [ordered]@{ Dir = '' }) @()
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
Check ((Get-EngineSummaryLine $engine) -match "QEMU 11 基线 .*engine/qemu/1.*$qTree") 'patched engine summary distinguishes the public base from the replay tree'

# ================= Write-Plan
Write-Host '== Write-Plan'
$case = Join-Path $OwnRoot 'plan'
New-Item -ItemType Directory -Path $case | Out-Null
$Output = Join-Path $case 'out'
New-Item -ItemType Directory -Path (Join-Path $Output 'patches') -Force | Out-Null
$SrcRoot = Join-Path $case 'src'
$Wt = Join-Path $case 'fixture'
New-Item -ItemType Directory -Force (Join-Path $Wt 'tools/pubrel/config') | Out-Null
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'config/components.json') -Destination (Join-Path $Wt 'tools/pubrel/config/components.json')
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
$plan = Import-PowerShellDataFile -LiteralPath $PlanPath
Check ($plan.Components.Count -eq 10 -and $plan.Components.digitalis -ceq 'v1.0.0' -and $plan.Components.manager -ceq 'v1.0.0' -and
    $plan.Components.ime -ceq 'v1.1.0' -and $plan.Sources.Count -eq 3 -and $plan.Issues.Count -eq 1 -and
    -not $plan.ContainsKey('NextEngine') -and -not $plan.ContainsKey('Window')) 'the plan keeps exact pinned tags, issues and sources'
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
    [ordered]@{ Name = 'goldfish'; Repo = 'ModAVD/ModAVDGoldfish'; Dir = 'engine/goldfish/1'; Head = 'a' * 40; Prev = ''; New = $true }
    [ordered]@{ Name = 'qemu11'; Repo = 'ModAVD/ModAVDQemu'; Dir = ''; Head = 'b' * 40; Prev = ''; New = $true; Upstream = $true
        Branch = 'next/release/0.50'; Tag = 'next-v0.50.0' }
    [ordered]@{ Name = 'qemu11'; Repo = 'ModAVD/ModAVDQemu'; Dir = ''; Head = 'c' * 40; Prev = 'd' * 40; Upstream = $true
        Branch = 'next/release/0.51'; Tag = 'next-v0.51.0'; PrevBranch = 'next/release/0.50' }
)
Write-Plan $sources @()
$text = [IO.File]::ReadAllText($PlanPath)
foreach ($part in @(
        "@{ Name = 'goldfish'; Repo = 'ModAVD/ModAVDGoldfish'; Dir = 'engine/goldfish/1'; Head = '$('a' * 40)'; Prev = ''; New = `$true }",
        "@{ Name = 'qemu11'; Repo = 'ModAVD/ModAVDQemu'; Dir = ''; Head = '$('b' * 40)'; Prev = ''; New = `$true; Upstream = `$true; Branch = 'next/release/0.50'; Tag = 'next-v0.50.0' }",
        "@{ Name = 'qemu11'; Repo = 'ModAVD/ModAVDQemu'; Dir = ''; Head = '$('c' * 40)'; Prev = '$('d' * 40)'; Upstream = `$true; Branch = 'next/release/0.51'; Tag = 'next-v0.51.0'; PrevBranch = 'next/release/0.50' }",
        "    NextEngine = @{ Version = '0.49.0'; Sha256 = '$('3' * 64)' }",
        "    Window = @{ Sha256 = '$('4' * 64)' }")) {
    Check ($text.Contains($part)) "with the new engine: $($part.Substring(0, [Math]::Min(60, $part.Length)))…"
}

Write-Plan @($gold, $patched) @()
$qPlan = (Import-PowerShellDataFile -LiteralPath $PlanPath).Sources | Where-Object Name -eq 'qemu11'
Check ($qPlan.Head -eq $patched.Head -and $qPlan.Dir -eq 'engine/qemu/1' -and -not $qPlan.ContainsKey('Upstream') -and
    $qPlan.Branch -eq 'next/release/0.52' -and $qPlan.Tag -eq 'next-v0.52.1' -and $qPlan.PrevBranch -eq 'next/release/0.52') 'patched QEMU plan survives serialization'

# ================= 经典三个仓库的回放（Invoke-Replay）：输出不再嵌套；回放仓库继承了 core.autocrlf=true 也能 git am
Write-Host '== Invoke-Replay: flat sources, core.autocrlf=true replay repository'
& {
    $case = Join-Path $OwnRoot 'classic-replay'
    $EmuSrc = Join-Path $case 'emu'
    $SrcRoot = Join-Path $case 'src'
    $Output = Join-Path $case 'out'
    $BuildFull = '0.54.0'; $Version = '0.54.0'; $prevTag = 'v0.53.0'; $PrevBranch = 'release/0.53'; $ReleaseBranch = 'release/0.54'
    $text = { param([int]$n, [string]$line) ((1..40 | ForEach-Object { if ($_ -eq $n) { $line } else { "line $_" } }) -join "`n") + "`n" }
    # qemu：新目录，一个补丁从基准 git am；crashpad：沿用上一版的目录，分支指上一版的头
    $qEmu = New-Repo (Join-Path $EmuSrc 'external\qemu')
    $qBase = Add-Commit $qEmu 'f.c' (& $text 0 '') 'base'
    $qHead = Add-Commit $qEmu 'f.c' (& $text 10 'LINE TEN') 'fix ten'
    $cEmu = New-Repo (Join-Path $EmuSrc 'external\crashpad')
    $cBase = Add-Commit $cEmu 'c.c' (& $text 0 '') 'base'
    $cHead = Add-Commit $cEmu 'c.c' (& $text 5 'FIVE') 'fix five'
    $patchDir = Join-Path $Output 'patches\qemu\0.54.0'
    New-Item -ItemType Directory -Force $patchDir, (Join-Path $Output 'logs'), $SrcRoot | Out-Null
    & $GitExe -C $qEmu format-patch -q -1 $qHead -o $patchDir
    $series = @(
        [ordered]@{ dir = 'qemu/0.54.0'; base = $qBase; head = $qHead; tree = (Get-Tree $qEmu $qHead); count = 1 }
        [ordered]@{ dir = 'crashpad/v1'; base = $cBase; head = $cHead; tree = (Get-Tree $cEmu $cHead); count = 1 })
    [IO.File]::WriteAllText((Join-Path $Output 'patches\series.json'), (ConvertTo-Json -InputObject $series -Depth 4))
    [IO.File]::WriteAllText((Join-Path $Output 'logs\patch-dirs.json'), '{"external/qemu":{"dir":"qemu/0.54.0"},"external/crashpad":{"dir":"crashpad/v1"}}')
    $Wt = $Repository = New-Repo (Join-Path $case 'modavd')
    Add-Commit $Repository 'tools/pubrel/config/components.json' ([IO.File]::ReadAllText((Join-Path $PSScriptRoot 'config/components.json'))) 'pins' | Out-Null
    Add-Commit $Repository 'patches/series.json' '[{"dir":"qemu/0.53.0"},{"dir":"crashpad/v1"}]' 'previous release' | Out-Null
    Invoke-Git $Repository tag $prevTag
    foreach ($pair in @(@('qemu', $qEmu, $qBase), @('crashpad', $cEmu, $cHead))) {
        $r = Join-Path $SrcRoot $pair[0]
        & $GitExe clone -q $pair[1] $r
        & $GitExe -C $r remote remove origin
        & $GitExe -C $r config user.name 'Test'; & $GitExe -C $r config user.email 'test@example.com'
        Invoke-Git $r branch -f $PrevBranch $pair[2]
    }
    # 0.54.0 的 qemu11：回放仓库继承了 core.autocrlf=true，检出的文件是 CRLF；索引对着 CRLF 的文件，git am 报 does not match index
    $qr = Join-Path $SrcRoot 'qemu'
    & $GitExe -C $qr config core.autocrlf true
    & $GitExe -C $qr checkout -q -B stale $qBase
    Check ([IO.File]::ReadAllText((Join-Path $qr 'f.c')).Contains("`r`n")) 'replay fixture: the checkout under core.autocrlf=true has CRLF files'
    $sources = @(if ($true) { @(Invoke-Replay) + @(Invoke-ReplayWindow) })  # 同第 6 步的写法：经典沿用、没有窗口组
    Check ($sources.Count -eq 2 -and -not @($sources | Where-Object { $_ -isnot [Collections.IDictionary] }).Count -and
        (@($sources | ForEach-Object Name | Sort-Object) -join ',') -ceq 'crashpad,qemu') 'classic replay without a window group: sources are flat entries, not one nested array'
    Check ((Get-Tree $qr $ReleaseBranch) -ceq (Get-Tree $qEmu $qHead) -and
        -not [IO.File]::ReadAllText((Join-Path $qr 'f.c')).Contains("`r")) 'git am replays in a core.autocrlf=true repository, files keep the patch bytes'
    Check ("$(Invoke-Git (Join-Path $SrcRoot 'crashpad') rev-parse $ReleaseBranch)".Trim() -ceq $cHead) 'reused classic directory points at the previous branch head'
    # A carried SDK uses already published source tags, not fresh local release refs.
    $BuildFull = '0.53.0'
    $carriedName = 'release/0.55'
    Invoke-Git $qr tag v0.53.0 $ReleaseBranch
    $cr = Join-Path $SrcRoot 'crashpad'
    Invoke-Git $cr tag v0.53.0 $ReleaseBranch
    $ReleaseBranch = $carriedName
    $Version = '0.55.0'
    $carried = @(Invoke-Replay)
    Check ($carried.Count -eq 2 -and @($carried | Where-Object { -not $_.Reused -or $_.Tag -cne 'v0.53.0' }).Count -eq 0) 'a reused Classic SDK records both published source tags'
    Check (-not (Invoke-Git $qr branch --list $carriedName) -and -not (Invoke-Git $cr tag --list v0.55.0)) 'reused SDK creates no release branch or tag'
    $issuesSeen = @($sources | Where-Object { $_.Dir } | ForEach-Object { $_.Dir } | Sort-Object)
    Check (($issuesSeen -join ' ') -ceq 'crashpad/v1 qemu/0.54.0') 'each source keeps its own patch directory (no 「没有 qemu/… crashpad/… 的补丁」)'
}

# ================= 发版分支按全名单独取：临时检出的 upstream 只取 main 时也认得出 release/<X>.<Y>
Write-Host '== Fetch-ReleaseBranch'
& {
    $case = Join-Path $OwnRoot 'release-fetch'
    $up = New-Repo (Join-Path $case 'upstream')
    $mainHead = Add-Commit $up 'a.txt' 'a' 'main'
    & $GitExe -C $up branch -M main
    $relHead = Add-Commit $up 'b.txt' 'b' 'release'
    & $GitExe -C $up branch -f release/0.54 $relHead
    & $GitExe -C $up reset -q --hard $mainHead
    $repo = New-Repo (Join-Path $case 'clone')
    & $GitExe -C $repo remote add upstream $up
    & $GitExe -C $repo config remote.upstream.fetch '+refs/heads/main:refs/remotes/upstream/main'
    & $GitExe -C $repo fetch -q upstream
    Check (-not (Try-Git $repo rev-parse --verify --quiet refs/remotes/upstream/release/0.54)) 'fixture: a main-only refspec does not bring the release branch'
    $NoFetch = $false; $ReleaseBranch = 'release/0.54'
    Fetch-ReleaseBranch $repo
    Check ("$(Try-Git $repo rev-parse --verify --quiet refs/remotes/upstream/release/0.54)".Trim() -ceq $relHead) 'the release branch is fetched by its full name'
    Invoke-Git $repo update-ref refs/remotes/upstream/release/0.99 $mainHead
    $ReleaseBranch = 'release/0.99'
    Fetch-ReleaseBranch $repo
    Check (-not (Try-Git $repo rev-parse --verify --quiet refs/remotes/upstream/release/0.99)) 'a branch upstream does not have: no error, the stale tracking ref goes'
    $NoFetch = $true; $ReleaseBranch = 'release/0.54'
    Invoke-Git $repo update-ref -d refs/remotes/upstream/release/0.54
    Fetch-ReleaseBranch $repo
    Check (-not (Try-Git $repo rev-parse --verify --quiet refs/remotes/upstream/release/0.54)) '-NoFetch: nothing is fetched'
}

# ================= 发版 PR 先合了、再带 -ReviewedHead 重跑：清单写上 ReviewedHead，不停下
Write-Host '== Open-ReleasePr: already merged release PR'
& {
    $case = Join-Path $OwnRoot 'merged-release-pr'
    $Wt = $Repository = New-Repo $case
    Add-Commit $Wt 'tools/pubrel/config/components.json' ([IO.File]::ReadAllText((Join-Path $PSScriptRoot 'config/components.json'))) 'pins' | Out-Null
    $head = Add-Commit $Wt 'a.txt' 'release' 'release prep'
    Invoke-Git $Wt update-ref "refs/remotes/upstream/release/0.52" $head
    $ReleaseBranch = 'release/0.52'; $RelBranch = 'release-prep/0.52.1'; $NoFetch = $true; $DryRun = $false
    $WorkRoot = $case; $StatePath = Join-Path $case 'chain-state.json'; $Utf8 = [Text.UTF8Encoding]::new($false)
    $State = @{ pr = $null; reviewed = '' }
    $realGit = $GitExe
    $GitExe = { if ($args -contains 'push') { $global:LASTEXITCODE = 0; return }; & $realGit @args }
    function Get-Fork { 'fork' }
    function Find-Pr { [pscustomobject]@{ number = 715; state = 'MERGED'; url = 'https://example.invalid/pull/715' } }
    function Get-GhJson { [pscustomobject]@{ headRefOid = $head } }
    $ReviewedHead = $head
    Open-ReleasePr @($gold, $patched) @()
    $plan = Import-PowerShellDataFile -LiteralPath $PlanPath
    Check ($plan.ReleasePr -eq 715 -and $plan.ReviewedHead -ceq $head -and $State.pr.merged) 'merged release PR whose head is -ReviewedHead: the plan gets ReviewedHead, the chain finishes'
    $ReviewedHead = ''
    Check-Throws { Open-ReleasePr @($gold, $patched) @() } "已经合了.*-ReviewedHead $head" 'merged release PR without -ReviewedHead still stops and says how to mark it'
    $ReviewedHead = 'f' * 40
    Check-Throws { Open-ReleasePr @($gold, $patched) @() } '已经合了' 'merged release PR with another head stops'

    # release.yml 续跑：PR 开着，头就是现在做出来的
    $Unattended = $true; $ReviewedHead = ''; $CiPackage = @{ run = '77' }
    $WorkRoot = Join-Path $OwnRoot 'unattended-pr'; New-Item -ItemType Directory $WorkRoot | Out-Null
    $StatePath = Join-Path $WorkRoot 'chain-state.json'
    $plan = [IO.File]::ReadAllBytes($PlanPath); $PlanPath = Join-Path $WorkRoot 'plan.psd1'; [IO.File]::WriteAllBytes($PlanPath, $plan)
    $asked = [Collections.Generic.List[string]]::new()
    $GhExe = { $asked.Add("$args"); $global:LASTEXITCODE = 0 }
    function Find-Pr { [pscustomobject]@{ number = 716; state = 'OPEN'; url = 'https://example.invalid/pull/716' } }
    function Get-GhJson { throw 'the text of the open PR is not taken over' }
    $snapshot = Get-Content -LiteralPath (Join-Path $Output 'snapshot.json') -Raw | ConvertFrom-Json -AsHashtable
    $snapshot.own = @{ manager = @{ version = '1.0.0' }; extras = @{ version = '1.0.0' }; ime = @{ version = '1.0.0' }; launcher = @{ version = '1.0.0'; commit = 'c'; sha256 = 'd' } }
    $Output = Join-Path $WorkRoot 'out'; New-Item -ItemType Directory $Output | Out-Null
    Write-Lf (Join-Path $Output 'snapshot.json') ($snapshot | ConvertTo-Json -Depth 12)
    Write-Lf (Join-Path $Output 'SHA256SUMS.txt') "$('a' * 64)  ModAVD-x.zip`n"
    Add-Commit $Wt 'patches/series.json' '[]' 'series' | Out-Null
    $prevTag = 'v0.52.0'; & $realGit -C $Wt tag $prevTag
    $PwshExe = (Get-Command pwsh -CommandType Application | Select-Object -First 1).Source
    & $PwshExe -NoProfile -File (Join-Path $PSScriptRoot 'release-pr.ps1') -PlanFile $PlanPath -Repository $Wt -Python $Python | Out-Null   # 发版提交里已经有的那份
    & $realGit -C $Wt add -A; & $realGit -C $Wt commit -q -m records
    $head = "$(Invoke-Git $Wt rev-parse HEAD)".Trim()
    Open-ReleasePr @($gold, $patched) @()
    $text = [IO.File]::ReadAllText((Join-Path $WorkRoot 'pr-release.md'))
    Check ($asked.Count -eq 1 -and $asked[0].StartsWith('api -X PATCH repos/ModAVD/ModAVD/pulls/716 -F body=@') -and
        $text.Contains("Reviewed-Head: $head") -and $text.Contains("`nPackage-Run: 77`n") -and $text.Contains('不要手动合并') -and
        $text.Contains('引擎和窗口沿用 v0.52.0，没有上机回归。')) 'unattended: the open PR is taken again and its head counts as reviewed'
    Check (-not $text.Contains('Regression:')) 'unattended: with the window of the previous version nobody is asked for a result'

    # 换了窗口：正文里留一行等着填回归结果；重写正文时，对的留下，对别的头或别的包的作废
    Write-Lf (Join-Path $WorkRoot 'inputs.json') '{ "window_before": "0.52.0" }'
    $CiPackage = @{ run = '77'; attempt = '1' }
    $link = 'https://github.com/ModAVD/ModAVD/pull/716#issuecomment-1'
    $good = "Regression: $link head=$head run=77 attempt=1"
    $other = 'e' * 40
    foreach ($case in @(
            @('no line', "x`r`n", "Regression: pending head=$head run=77 attempt=1", ''),
            @('a result for this head and package', "x`r`n$good`r`ny", $good, ''),
            @('a result for another head', "Regression: $link head=$other run=77 attempt=1", "Regression: pending head=$head run=77 attempt=1", 'eeeeeeeeeeee、拼包运行 77 的'),
            @('a result for another run', "Regression: $link head=$head run=76 attempt=1", "Regression: pending head=$head run=77 attempt=1", '拼包运行 76 的'),
            @('a result for another attempt', "Regression: $link head=$head run=77 attempt=2", "Regression: pending head=$head run=77 attempt=1", '拼包运行 77 的'),
            @('two results', "$good`n$good", "Regression: pending head=$head run=77 attempt=1", ''),
            @('a link to somewhere else', "Regression: https://example.com/x head=$head run=77 attempt=1", "Regression: pending head=$head run=77 attempt=1", ''))) {
        $oldBody = $case[1]
        function Get-GhJson { [pscustomobject]@{ body = $oldBody } }
        Open-ReleasePr @($gold, $patched) @()
        $text = [IO.File]::ReadAllText((Join-Path $WorkRoot 'pr-release.md'))
        $lines = @($text -split "`n" | Where-Object { $_.StartsWith('Regression:') })
        Check ($lines.Count -eq 1 -and $lines[0] -ceq $case[2] -and $text.Contains('作废了') -eq [bool]$case[3] -and (-not $case[3] -or $text.Contains($case[3])) -and
            $text.Contains("窗口从 0.52.0 换到 $Version，要上机回归") -and -not $text.Contains('没有上机回归') -and $text.Contains("Reviewed-Head: $head") -and
            $text.Contains("`nPackage-Run: 77`n")) "unattended, new window: $($case[0])"
    }
    # 重编了引擎：窗口可以一起换，也可以沿用
    function Get-GhJson { [pscustomobject]@{ body = '' } }
    foreach ($case in @(@('{ "engine_before": "0.52.0" }', "引擎从 0.52.0 换到 $Version，窗口沿用 v0.52.0，要上机回归"),
            @('{ "engine_before": "0.52.0", "window_before": "0.51.0" }', "引擎从 0.52.0 换到 $Version，窗口从 0.51.0 换到 $Version，要上机回归"))) {
        Write-Lf (Join-Path $WorkRoot 'inputs.json') $case[0]
        Open-ReleasePr @($gold, $patched) @()
        $text = [IO.File]::ReadAllText((Join-Path $WorkRoot 'pr-release.md'))
        Check ($text.Contains($case[1]) -and $text.Contains("`nRegression: pending head=$head run=77 attempt=1") -and $text.Contains('回归过了由') -and
            -not $text.Contains('没有上机回归')) "unattended, new engine: $($case[1])"
    }
    $GitExe = { if ($args -contains 'push') { $global:LASTEXITCODE = 1; return }; & $realGit @args }
    Check-Throws { Open-ReleasePr @($gold, $patched) @() } '不是这一版现在做出来的提交' 'unattended: a branch with other commits stops'
    $GitExe = { if ($args -contains "refs/remotes/upstream/$ReleaseBranch") { $global:LASTEXITCODE = 1; return }; & $realGit @args }
    Check-Throws { Open-ReleasePr @($gold, $patched) @() } '不见了：推更新内容的时候建过它' 'unattended: the release branch is not made again from a later main'
}

# ================= release.yml 上回放引擎源码：交给 engine_sources.py（它自己的测试在 test_engine_sources.py）
Write-Host '== engine sources on GitHub'
& {
    $Wt = New-Repo (Join-Path $OwnRoot 'engine-sources-wt'); $head = Add-Commit $Wt 'a' 'a' 'release'
    $WorkRoot = Join-Path $OwnRoot 'engine-sources'; $Version = '0.61.0'; $prevTag = 'v0.60.1'
    New-Item -ItemType Directory (Join-Path $WorkRoot 'engine-sources/goldfish') | Out-Null   # 上一次停在半路留下的
    $Utf8 = [Text.UTF8Encoding]::new($false); $code = 0
    $Python = {
        $script:asked = @($args); $to = $args[[array]::IndexOf($args, '--output') + 1]
        $script:clean = -not (Test-Path -LiteralPath $args[[array]::IndexOf($args, '--work') + 1])
        [IO.File]::WriteAllText($to, '[{"Name": "goldfish", "Dir": "engine/goldfish/1"}, {"Name": "qemu11", "Dir": "engine/qemu/1"}]')
        $global:LASTEXITCODE = $code
    }
    $made = @(Get-EngineSourcesOnGitHub)
    $said = $script:asked -join ' '
    Check ($made.Count -eq 2 -and $made[1].Name -ceq 'qemu11' -and $made[0].Dir -ceq 'engine/goldfish/1') 'engine sources: one entry for each repository'
    Check ($said.Contains("--repository $Wt --commit $head --previous v0.60.1 --version 0.61.0") -and $said -match 'engine_sources\.py replay') 'engine sources: of the commit that is being released'
    Check $script:clean 'engine sources: every time from the start'
    $code = 1
    Check-Throws { Get-EngineSourcesOnGitHub } '引擎源码回放没过' 'engine sources: what does not fit stops the release'
}

# ================= collect-changelog.ps1 自己也拆逗号（发版链给的是一个逗号连起来的实参）
Write-Host '== collect-changelog.ps1 -Hold / -Unhold'
& {
    $case = Join-Path $OwnRoot 'collect-args'
    New-Item -ItemType Directory -Path $case | Out-Null
    $fake = Join-Path $case 'python.cmd'
    [IO.File]::WriteAllText($fake, "@echo off`r`n(echo %*)>`"%~dp0args.txt`"`r`n")
    $config = Join-Path $case 'local.psd1'
    [IO.File]::WriteAllText($config, '@{}')
    $saved = $env:MODAVD_TOOLS_CONFIG
    try {
        $env:MODAVD_TOOLS_CONFIG = $config
        & pwsh -NoProfile -File (Join-Path $PSScriptRoot 'collect-changelog.ps1') -Build 0.53 -Version 0.54.1 -Repository $case -Python $fake -ComponentCache (Join-Path $case 'cache') `
            -Hold 'ModAVD:a.fix.md,ModAVDManager:b.fix.md' -Unhold 'ModAVDManager:576-next-keymap-live.fix.md' | Out-Null
    } finally { $env:MODAVD_TOOLS_CONFIG = $saved }
    $sent = if (Test-Path -LiteralPath (Join-Path $case 'args.txt')) { [IO.File]::ReadAllText((Join-Path $case 'args.txt')) } else { '' }
    Check ($sent.Contains('--hold ModAVD:a.fix.md --hold ModAVDManager:b.fix.md') -and
        $sent.Contains('--unhold ModAVDManager:576-next-keymap-live.fix.md')) "collect-changelog.ps1 splits a comma-joined -Hold / -Unhold into one --hold / --unhold each ($($sent.Trim()))"
    Check $sent.Contains('--credit-authors') "collect-changelog.ps1 names the pull request authors when it is online ($($sent.Trim()))"
}

# ================= Invoke-ReplayWindow（只编窗口时窗口自己的补丁组，ModAVD#576）
Write-Host '== Invoke-ReplayWindow'
$case = Join-Path $OwnRoot 'window-replay'
New-Item -ItemType Directory -Path $case | Out-Null
$SrcRoot = Join-Path $case 'src'
$EmuSrc = Join-Path $case 'aosp'
$Output = Join-Path $case 'out'
$Wt = Join-Path $case 'wt'
$Version = '0.54.0'
$ReleaseBranch = 'release/0.54'
$PrevBranch = 'release/0.53'
$WindowReleaseBranch = 'window/release/0.54'
$WindowTag = 'window-v0.54.0'
$prevTag = 'v0.53.0'
$Repository = New-Repo (Join-Path $case 'modavd')
Add-Commit $Repository 'patches/series.json' '[{"dir":"qemu/0.53.0","repo":"external/qemu","count":1}]' 'classic only' | Out-Null
& $GitExe -C $Repository tag $prevTag
# 编译时的源码树：基准 + 经典引擎 0.53.0 的一个提交 + 窗口程序的一个提交
$wsrc = New-Repo (Join-Path $EmuSrc 'external\qemu')
$wbase = Add-Commit $wsrc 'a.txt' "base`n" 'baseline'
$wclassic = Add-Commit $wsrc 'a.txt' "base`nclassic`n" 'classic 0.53.0'
$whead = Add-Commit $wsrc 'fishtank.txt' "window`n" "fishtank fix`n`nRefs ModAVD/ModAVD#9"
$wtree = Get-Tree $wsrc $whead
$wreplay = Join-Path $SrcRoot 'qemu'
& $GitExe clone -q $wsrc $wreplay
& $GitExe -C $wreplay remote remove origin
& $GitExe -C $wreplay config core.autocrlf false
& $GitExe -C $wreplay reset -q --hard
& $GitExe -C $wreplay branch -q $PrevBranch $wclassic
$wdir = Join-Path $Output 'patches\window\qemu\0.54.0'
New-Item -ItemType Directory -Path $wdir -Force | Out-Null
& $GitExe -C $wsrc format-patch -q "$wbase..$whead" -o $wdir | Out-Null
New-Item -ItemType Directory -Path (Join-Path $Output 'logs') -Force | Out-Null
[IO.File]::WriteAllText((Join-Path $Output 'patches\series.json'), ('[{"dir":"window/qemu/0.54.0","repo":"external/qemu","base":"' + $wbase + '","head":"' + $whead + '","count":2,"tree":"' + $wtree + '"},' +
        '{"dir":"qemu/0.53.0","repo":"external/qemu","base":"' + $wbase + '","head":"' + $wclassic + '","count":1,"tree":"' + (Get-Tree $wsrc $wclassic) + '"}]'))
[IO.File]::WriteAllText((Join-Path $Output 'logs\patch-dirs.json'), '{"external/qemu":{"dir":"qemu/0.53.0","new":false},"window:external/qemu":{"dir":"window/qemu/0.54.0","new":true}}')
[IO.File]::WriteAllText((Join-Path $Output 'logs\patch-series.json'), ('[{"dir":"window/qemu/0.54.0","repo":"external/qemu","count":2},{"dir":"qemu/0.53.0","repo":"external/qemu","count":1}]'))
$wentries = @(Try-Case 'window: first replay' { Invoke-ReplayWindow })
Check ($wentries.Count -eq 1 -and $wentries[0] -is [System.Collections.Specialized.OrderedDictionary] -and $wentries[0].Name -eq 'qemu-window' -and $wentries[0].Repo -eq 'ModAVD/ModAVDQemu') 'window: one qemu-window source'
Check ($wentries.Count -eq 1 -and $wentries[0].Branch -eq 'window/release/0.54' -and $wentries[0].Tag -eq 'window-v0.54.0' -and $wentries[0].New -and $wentries[0].Prev -eq '' -and $wentries[0].Local -eq 'qemu') 'window: first time New, on window/release/0.54 with window-v0.54.0'
Check ((Get-Tree $wreplay $WindowReleaseBranch) -eq $wtree) 'window: replayed tree matches the build'
Check ("$(& $GitExe -C $wreplay rev-parse "$WindowTag^{commit}")".Trim() -eq "$(& $GitExe -C $wreplay rev-parse $WindowReleaseBranch)".Trim()) 'window: tag on the branch head'
Check (-not "$(& $GitExe -C $wreplay rev-parse --verify --quiet 'refs/heads/release/0.54')") 'window: the classic release branch is not touched'
$again = @(Try-Case 'window: rerun' { Invoke-ReplayWindow })
Check ($again.Count -eq 1 -and $again[0].Head -eq $wentries[0].Head) 'window: a rerun finds the branch done'
# 下一个次版本沿用同一个窗口组：指上一版的 window/release 分支头
Add-Commit $Repository 'patches/series.json' ('[{"dir":"window/qemu/0.54.0","repo":"external/qemu","count":2},{"dir":"qemu/0.53.0","repo":"external/qemu","count":1}]') 'window published' | Out-Null
& $GitExe -C $Repository tag 'v0.54.0'
$prevTag = 'v0.54.0'; $Version = '0.55.0'; $WindowReleaseBranch = 'window/release/0.55'; $WindowTag = 'window-v0.55.0'; $ReleaseBranch = 'release/0.55'; $PrevBranch = 'release/0.54'
$reused = @(Try-Case 'window: reuse' { Invoke-ReplayWindow })
Check ($reused.Count -eq 1 -and $reused[0].PrevBranch -eq 'window/release/0.54' -and -not $reused[0].New -and $reused[0].Head -eq $wentries[0].Head) 'window: a published group points the new branch at the previous one'
# 这一版没有窗口组：什么都不做
[IO.File]::WriteAllText((Join-Path $Output 'logs\patch-dirs.json'), '{"external/qemu":{"dir":"qemu/0.53.0","new":false}}')
Check (@(Invoke-ReplayWindow).Count -eq 0) 'window: no window group, no source'

# 发 issue 时只看窗口组里新加的补丁：经典组和上一版窗口组已经有的（按 patch-id，不按位置）都不看
$case = Join-Path $OwnRoot 'window-issue-text'
$Output = Join-Path $case 'out'
$Wt = Join-Path $case 'wt'
$pr = New-Repo (Join-Path $case 'repo')
$pbase = Add-Commit $pr 'base.txt' "base`n" 'baseline'
$pa = Add-Commit $pr 'a.txt' "a`n" "classic A`n`nRefs ModAVD/ModAVD#1 issue-A"
$pb = Add-Commit $pr 'b.txt' "b`n" "window B`n`nRefs ModAVD/ModAVD#2 issue-B"
& $GitExe -C $pr format-patch -q "$pbase..$pa" -o (Join-Path $Output 'patches\qemu\0.53.0') | Out-Null
& $GitExe -C $pr format-patch -q "$pbase..$pb" -o (Join-Path $Wt 'patches\window\qemu\0.54.0') | Out-Null
# 下一版的窗口组：重排过（C 插到 B 前面），按个数跳过会把 B 当新的、漏掉 C
& $GitExe -C $pr checkout -q -b reordered $pa
$pc = Add-Commit $pr 'c.txt' "c`n" "window C`n`nRefs ModAVD/ModAVD#3 issue-C"
& $GitExe -C $pr cherry-pick $pb | Out-Null; Check ($LASTEXITCODE -eq 0) 'window issue text: the reordered branch is set up'
& $GitExe -C $pr format-patch -q "$pbase..HEAD" -o (Join-Path $Output 'patches\window\qemu\0.54.1') | Out-Null
New-Item -ItemType Directory -Force (Join-Path $Output 'logs') | Out-Null
[IO.File]::WriteAllText((Join-Path $Output 'logs\patch-series.json'), '[{"dir":"window/qemu/0.54.1","repo":"external/qemu","count":3},{"dir":"qemu/0.53.0","repo":"external/qemu","count":1}]')
$prevW = @([pscustomobject]@{ dir = 'window/qemu/0.54.0'; repo = 'external/qemu'; count = 2 }, [pscustomobject]@{ dir = 'qemu/0.53.0'; repo = 'external/qemu'; count = 1 })
$text = Get-IssuePatchText @([ordered]@{ Dir = 'qemu/0.53.0' }, [ordered]@{ Dir = 'window/qemu/0.54.1' }) $prevW
Check ($text -match 'issue-C' -and $text -notmatch 'issue-B' -and $text -notmatch 'issue-A') 'window: only patches neither the classic nor an earlier window group has are scanned for issues (by patch-id)'
# 第一次发窗口：只排除经典组的
$text = Get-IssuePatchText @([ordered]@{ Dir = 'window/qemu/0.54.1' }) @([pscustomobject]@{ dir = 'qemu/0.53.0'; repo = 'external/qemu'; count = 1 })
Check ($text -match 'issue-B' -and $text -match 'issue-C' -and $text -notmatch 'issue-A') 'window: the first window group skips only the classic patches'

Write-Host '== Get-DefaultSdk'
$case = Join-Path $OwnRoot 'default-sdk'
New-Item -ItemType Directory -Force (Join-Path $case 'sdk-0.53.0') | Out-Null
Check ((Get-DefaultSdk $case '0.53.0' '0.54.0') -eq (Join-Path $case 'sdk-0.53.0')) 'default SDK: no window SDK at all -> the classic one'
New-Item -ItemType Directory -Force (Join-Path $case 'sdk-0.53.0-w0.54.0') | Out-Null
Check ((Get-DefaultSdk $case '0.53.0' '0.54.0') -eq (Join-Path $case 'sdk-0.53.0-w0.54.0')) 'default SDK: this release''s window SDK'
Check ((Get-DefaultSdk $case '0.53.0' '0.54.0' $true) -eq (Join-Path $case 'sdk-0.53.0')) 'independent window: prefer classic even when this version has a window SDK'
Check-Throws { Get-DefaultSdk $case '0.51.0' '0.54.0' $true } '请用 -Sdk' 'independent window: missing classic SDK asks for an explicit classic SDK'
Check-Throws { Get-DefaultSdk $case '0.53.0' '0.55.0' } 'sdk-0\.53\.0-w0\.54\.0' 'default SDK: only another version''s window SDK stops instead of falling back to the classic one'
# ================= tools/build：window-sparse.ps1、build-sdk.ps1 -WindowOnly 的前置检查
Write-Host '== window-sparse.ps1'
$Sparse = Join-Path $PSScriptRoot '..\build\window-sparse.ps1'
$case = Join-Path $OwnRoot 'sparse'
New-Item -ItemType Directory -Path (Join-Path $case '.repo') -Force | Out-Null
$tc = Join-Path $case 'external\qemu\android\build\toolchains.json'
New-Item -ItemType Directory -Force (Split-Path $tc -Parent) | Out-Null
[IO.File]::WriteAllText($tc, '{"clang": "clang-r2"}')
$layout = @{
    'prebuilts\android-emulator-build\qt' = @('README', 'deps\d.txt', 'windows_msvc-x86_64\bin\q.dll', 'linux-x86_64\lib\q.so', 'darwin-x86_64\lib\q.dylib', 'windows-x86\bin\q.dll')
    'prebuilts\android-emulator-build\common' = @('BUILD.bazel', 'ffmpeg\windows_msvc-x86_64\f.dll', 'ffmpeg\linux-x86_64\f.so', 'ffmpeg\darwin-aarch64\f.dylib', 'skins\x86_64\s.png', 'automation\aarch64-linux\a')
    'prebuilts\clang\host\windows-x86' = @('OWNERS', 'clang-r1\bin\old.exe', 'clang-r2\bin\clang.exe', 'toolchain-prebuilts\t.txt')
}
foreach ($rel in $layout.Keys) {
    $repo = New-Repo (Join-Path $case $rel)
    foreach ($f in $layout[$rel]) { $p = Join-Path $repo $f; New-Item -ItemType Directory -Force (Split-Path $p -Parent) | Out-Null; [IO.File]::WriteAllText($p, $f) }
    & $GitExe -C $repo add -A; & $GitExe -C $repo commit -qm files
}
$out = & pwsh -NoProfile -File $Sparse -Root $case 2>&1
Check ($LASTEXITCODE -eq 0) "window-sparse: runs ($($out -join ' '))"
$has = { param($rel, $f) Test-Path -LiteralPath (Join-Path (Join-Path $case $rel) $f) }
Check ((& $has 'prebuilts\android-emulator-build\qt' 'windows_msvc-x86_64\bin\q.dll') -and (& $has 'prebuilts\android-emulator-build\qt' 'README') -and (& $has 'prebuilts\android-emulator-build\qt' 'deps\d.txt')) 'window-sparse: Qt keeps windows_msvc-x86_64, deps and root files'
Check (-not (& $has 'prebuilts\android-emulator-build\qt' 'linux-x86_64') -and -not (& $has 'prebuilts\android-emulator-build\qt' 'windows-x86') -and -not (& $has 'prebuilts\android-emulator-build\qt' 'darwin-x86_64')) 'window-sparse: Qt drops the other platforms'
Check ((& $has 'prebuilts\android-emulator-build\common' 'ffmpeg\windows_msvc-x86_64\f.dll') -and (& $has 'prebuilts\android-emulator-build\common' 'skins\x86_64\s.png') -and -not (& $has 'prebuilts\android-emulator-build\common' 'ffmpeg\linux-x86_64') -and -not (& $has 'prebuilts\android-emulator-build\common' 'ffmpeg\darwin-aarch64') -and -not (& $has 'prebuilts\android-emulator-build\common' 'automation\aarch64-linux')) 'window-sparse: common drops linux and darwin only'
Check ((& $has 'prebuilts\clang\host\windows-x86' 'clang-r2\bin\clang.exe') -and (& $has 'prebuilts\clang\host\windows-x86' 'toolchain-prebuilts\t.txt') -and -not (& $has 'prebuilts\clang\host\windows-x86' 'clang-r1')) 'window-sparse: clang keeps the version toolchains.json names'
Check (-not "$(& $GitExe -C (Join-Path $case 'prebuilts\android-emulator-build\qt') status --porcelain)") 'window-sparse: the projects stay clean'
$out = & pwsh -NoProfile -File $Sparse -Root $case -Disable 2>&1
Check ($LASTEXITCODE -eq 0 -and (& $has 'prebuilts\android-emulator-build\qt' 'linux-x86_64\lib\q.so') -and (& $has 'prebuilts\clang\host\windows-x86' 'clang-r1\bin\old.exe')) 'window-sparse: -Disable brings the full checkout back'
[IO.File]::WriteAllText((Join-Path $case 'prebuilts\android-emulator-build\qt\README'), 'edited')
$out = & pwsh -NoProfile -File $Sparse -Root $case 2>&1
Check ($LASTEXITCODE -ne 0 -and ($out -join ' ') -match '没提交的改动') 'window-sparse: a project with changes stops'
$out = & pwsh -NoProfile -File $Sparse -Root (Join-Path $case 'prebuilts') 2>&1
Check ($LASTEXITCODE -ne 0 -and ($out -join ' ') -match '\.repo') 'window-sparse: not a repo checkout root stops'

Write-Host '== build-sdk.ps1 -WindowOnly preconditions'
$BuildSdk = Join-Path $PSScriptRoot '..\build\build-sdk.ps1'
$case = Join-Path $OwnRoot 'build-sdk'
New-Item -ItemType Directory -Path $case | Out-Null
$common = @('-NoProfile', '-File', $BuildSdk, '-EmuSrc', $case, '-LogRoot', (Join-Path $case 'logs'), '-WhatIf')
$out = & pwsh @common -WindowOnly 2>&1
Check ($LASTEXITCODE -ne 0 -and ($out -join ' ') -match 'needs -Version') 'build-sdk: -WindowOnly needs -Version'
$out = & pwsh @common -Build 0.53 -Version 0.54.0 2>&1
Check ($LASTEXITCODE -ne 0 -and ($out -join ' ') -match 'go with -WindowOnly') 'build-sdk: -Version only with -WindowOnly'
$out = & pwsh @common -WindowOnly -Version 0.54.0 -BaseSdk (Join-Path $case 'nowhere') 2>&1
Check ($LASTEXITCODE -ne 0 -and ($out -join ' ') -match 'the base SDK lacks') 'build-sdk: a missing base SDK stops'
$base = Join-Path $case 'sdk-0.53.0'
New-Item -ItemType Directory -Force (Join-Path $base 'emulator') | Out-Null
[IO.File]::WriteAllText((Join-Path $base 'emulator\source.properties'), "Pkg.BuildId=0.53.0`r`n")
[IO.File]::WriteAllText((Join-Path $base 'build-info.json'), '{"build":"0.53.0","series":[]}')
$out = & pwsh @common -WindowOnly -Version 0.54.0 -Build 0.52 2>&1
Check ($LASTEXITCODE -ne 0 -and ($out -join ' ') -match 'differs from the base SDK') 'build-sdk: -Build must be the base SDK build'
New-Item -ItemType Directory -Force (Join-Path $case 'sdk-0.53.0-w0.54.0') | Out-Null
$out = & pwsh @common -WindowOnly -Version 0.54.0 2>&1
Check ($LASTEXITCODE -ne 0 -and ($out -join ' ') -match 'sdk-0\.53\.0-w0\.54\.0') 'build-sdk: the window SDK is sdk-<build>-w<version> and is never overwritten'

if (Test-Path -LiteralPath $OwnRoot) { Remove-Item -LiteralPath $OwnRoot -Recurse -Force }
if ($script:Failures) { Write-Host "$($script:Failures) check(s) failed" -ForegroundColor Red; exit 1 }
Write-Host 'Release-chain checks passed.'
# The last build-sdk cases leave $LASTEXITCODE non-zero on purpose; the script's own result is the check count.
exit 0
