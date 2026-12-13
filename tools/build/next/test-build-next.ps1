#requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Work
)

# 离线测试 build-next.ps1：不跑 Bazel、不需要 AOSP 源码树。
# 在全新目录里造小 git 仓库、小 series.json 和 ZIP，跑完保留样本供检查。
$ErrorActionPreference = 'Stop'
$base = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Work)
if (Test-Path -LiteralPath $base) { throw 'Use a new work directory.' }
New-Item -ItemType Directory -Path $base | Out-Null
$buildScript = Join-Path $PSScriptRoot 'build-next.ps1'
# 只取函数；脚本末尾的入口在点引入时不执行。
. $buildScript

function Assert-Failure([scriptblock]$Run, [string]$Message) {
    try {
        & $Run | Out-Null
    } catch {
        if (-not $_.Exception.Message.Contains($Message)) {
            throw "Expected an error containing '$Message', got: $($_.Exception.Message)"
        }
        return
    }
    throw "Expected an error containing '$Message'."
}

function Invoke-TestGit([string]$Repository, [string[]]$Arguments) {
    $lines = & git -C $Repository @Arguments 2>&1
    if ($LASTEXITCODE) { throw "git $($Arguments -join ' ') failed in $Repository`: $($lines -join ' ')" }
    return (@($lines) | ForEach-Object { "$_" }) -join "`n"
}

# Bazel 的顺序：启动参数 → 子命令 → 子命令参数。启动参数落到子命令后面会被当成子命令参数，
# 子命令参数放到子命令前面会被当成启动参数，两种都会直接报错，所以每一类调用都过一遍。
function Assert-BazelArgumentOrder([string[]]$Arguments, [string]$Command) {
    if (@($Arguments | Where-Object { $_ -eq $Command }).Count -ne 1) {
        throw "Expected exactly one '$Command' in: $($Arguments -join ' ')"
    }
    $commandIndex = [Array]::IndexOf($Arguments, $Command)
    for ($i = 0; $i -lt $Arguments.Count; $i++) {
        $argument = $Arguments[$i]
        $isStartup = $argument -in @('--nosystem_rc', '--nohome_rc') -or
            $argument -like '--output_user_root=*' -or $argument -like '--output_base=*'
        if ($i -lt $commandIndex -and -not $isStartup) {
            throw "Only startup options may come before '${Command}': $argument"
        }
        if ($i -gt $commandIndex -and $isStartup) {
            throw "Startup option must come before '${Command}': $argument"
        }
    }
}

function New-TestZip([string]$Path, [object[]]$Items) {
    $zip = [IO.Compression.ZipFile]::Open($Path, [IO.Compression.ZipArchiveMode]::Create)
    try {
        foreach ($item in $Items) {
            $entry = $zip.CreateEntry($item[0])
            $writer = [IO.StreamWriter]::new($entry.Open(), [Text.UTF8Encoding]::new($false))
            try { $writer.Write($item[1]) } finally { $writer.Dispose() }
        }
    } finally {
        $zip.Dispose()
    }
}

function Read-TestZipEntry([string]$Path, [string]$Name) {
    $zip = [IO.Compression.ZipFile]::OpenRead($Path)
    try {
        $entries = @($zip.Entries | Where-Object { ($_.FullName -replace '\\', '/') -eq $Name })
        if ($entries.Count -ne 1) { throw "Expected one ${Name}, found $($entries.Count)." }
        $reader = [IO.StreamReader]::new($entries[0].Open(), [Text.UTF8Encoding]::new($false), $true)
        try { return $reader.ReadToEnd() } finally { $reader.Dispose() }
    } finally {
        $zip.Dispose()
    }
}

function Write-TestZipEntry([string]$Path, [string]$Name, [string]$Text) {
    $zip = [IO.Compression.ZipFile]::Open($Path, [IO.Compression.ZipArchiveMode]::Update)
    try {
        foreach ($entry in @($zip.Entries | Where-Object { ($_.FullName -replace '\\', '/') -eq $Name })) { $entry.Delete() }
        $entry = $zip.CreateEntry($Name)
        $writer = [IO.StreamWriter]::new($entry.Open(), [Text.UTF8Encoding]::new($false))
        try { $writer.Write($Text) } finally { $writer.Dispose() }
    } finally {
        $zip.Dispose()
    }
}

function Get-TestSha256([string]$Text) {
    return ([Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($Text)))).ToLowerInvariant()
}

# 假 Bazel：和真的一样，成品在带配置切换后缀的 -ST-<哈希> 目录里；cquery 回答相对 execroot 的路径，
# info execution_root 回答 execroot，release 日志里有 up-to-date: 和成品路径。
function New-FakeBazelFixture {
    param(
        [string]$Root,
        [string]$ConfigSuffix = 'x64_windows-opt-ST-ffdedc988db9',
        [string[]]$CqueryLines,
        [string[]]$LogLines
    )
    $execRoot = Join-Path $Root 'output-base\execroot\_main'
    $artifactDir = Join-Path $execRoot "bazel-out\$ConfigSuffix\bin\external\goldfish+\emulator"
    New-Item -ItemType Directory -Path $artifactDir -Force | Out-Null
    $artifact = Join-Path $artifactDir 'sdk-repo-windows-emulator-developer.zip'
    [IO.File]::WriteAllText($artifact, 'zip bytes')

    $fake = Join-Path $Root 'fake-bazel.ps1'
    [IO.File]::WriteAllText($fake, @'
param([Parameter(ValueFromRemainingArguments)][string[]]$Arguments)
$answers = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'fake-bazel-answers.json') -Raw | ConvertFrom-Json
if ($Arguments -contains 'info' -and $Arguments -contains 'execution_root') { $answers.execRoot; exit 0 }
if ($Arguments -contains 'cquery') { $answers.cquery; exit 0 }
Write-Output ("unexpected arguments: " + ($Arguments -join ' '))
exit 2
'@)
    $cquery = if ($PSBoundParameters.ContainsKey('CqueryLines')) {
        @($CqueryLines)
    } else {
        @("bazel-out/$ConfigSuffix/bin/external/goldfish+/emulator/sdk-repo-windows-emulator-developer.zip")
    }
    @{ execRoot = $execRoot; cquery = $cquery } | ConvertTo-Json -Depth 3 |
        Set-Content -LiteralPath (Join-Path $Root 'fake-bazel-answers.json')
    $logPath = Join-Path $Root '4-release.log'
    $logLines = if ($PSBoundParameters.ContainsKey('LogLines')) {
        @($LogLines)
    } else {
        @('Target @@goldfish+//emulator:release up-to-date:', "  $($artifact -replace '\\', '/')")
    }
    if ($logLines.Count) { [IO.File]::WriteAllLines($logPath, [string[]]$logLines) } else { [IO.File]::WriteAllText($logPath, '') }
    return [pscustomobject]@{
        ExecRoot = $execRoot
        Artifact = $artifact
        Fake = $fake
        Log = $logPath
        Startup = Get-NextStartupArguments (Join-Path $Root 'bazel-user-root') (Join-Path $Root 'output-base')
        Common = @('--config=aosp')
        Target = '@goldfish//emulator:release'
        Zip = 'sdk-repo-windows-emulator-developer.zip'
    }
}

function Invoke-FindArtifact($Fixture) {
    return Find-NextArtifact -BazelProgram $Fixture.Fake -StartupArguments $Fixture.Startup `
        -CommonArguments $Fixture.Common -Target $Fixture.Target -LogPath $Fixture.Log -ZipName $Fixture.Zip
}

# 每一类 Bazel 调用拼出来的参数都要满足上面的顺序。
$startup = Get-NextStartupArguments 'C:\bazel-user-root' 'C:\output-base'
$common = Get-NextCommonArguments 'C:\netsim' 'C:\dism' 7
$target = '@goldfish//emulator:release'

$version = Get-NextVersionArguments
Assert-BazelArgumentOrder ($startup + $version) 'version'
if ($version -contains '--version') { throw 'Use the version subcommand; --version cannot follow startup options.' }

$phases = @(Get-NextBuildPhases $common $target)
if ($phases.Count -ne 4) { throw "Expected four build phases, got $($phases.Count)." }
foreach ($phase in $phases) { Assert-BazelArgumentOrder ($startup + $phase.Args) 'build' }
$analyze = ($phases | Where-Object { $_.Name -eq 'analyze' }).Args
if ($analyze[-1] -ne $target -or [Array]::IndexOf($analyze, '--nobuild') -ge $analyze.Count - 1) {
    throw 'The analyze phase must pass --nobuild before the target.'
}

Assert-BazelArgumentOrder ($startup + (Get-NextTestArguments $common)) 'test'

$execRoot = Get-NextExecutionRootArguments
Assert-BazelArgumentOrder ($startup + $execRoot) 'info'
if ($execRoot[-1] -ne 'execution_root') { throw 'info must ask for execution_root.' }

$cquery = Get-NextArtifactArguments $common $target
Assert-BazelArgumentOrder ($startup + $cquery) 'cquery'
$outputFiles = [Array]::IndexOf($cquery, '--output=files')
if ($outputFiles -lt 0 -or $outputFiles -gt [Array]::IndexOf($cquery, $target)) {
    throw 'cquery must pass --output=files before the target.'
}
foreach ($config in '--config=aosp', '--config=release') {
    $index = [Array]::IndexOf($cquery, $config)
    if ($index -lt 0 -or $index -gt [Array]::IndexOf($cquery, $target)) {
        throw "cquery needs $config before the target so it sees the built configuration."
    }
}

$shutdown = Get-NextShutdownArguments
Assert-BazelArgumentOrder ($startup + $shutdown) 'shutdown'
if ($shutdown -match '^--config=') { throw 'shutdown does not accept --config.' }

# 一个最小的源码仓库：基准提交 + 一个补丁，外加登记它的 series.json。
function New-ReplayFixture([string]$Root) {
    New-Item -ItemType Directory -Path $Root | Out-Null
    $source = Join-Path $Root 'src'
    $repo = Join-Path $source 'hardware\generic\goldfish'
    New-Item -ItemType Directory -Path $repo -Force | Out-Null
    & git -C $repo init -q -b main
    & git -C $repo config user.name 'Test'
    & git -C $repo config user.email 'test@example.com'
    & git -C $repo config core.autocrlf false
    [IO.File]::WriteAllText((Join-Path $repo 'file.txt'), "base`n")
    & git -C $repo add .
    & git -C $repo commit -qm 'base'
    $baseCommit = (Invoke-TestGit $repo @('rev-parse', 'HEAD')).Trim()

    & git -C $repo checkout -q -b patch
    [IO.File]::WriteAllText((Join-Path $repo 'file.txt'), "changed`n")
    [IO.File]::WriteAllText((Join-Path $repo 'new.txt'), "new`n")
    & git -C $repo add .
    & git -C $repo -c user.name='Patch Author' -c user.email='patch@example.com' commit -qm 'patch one'
    $tree = (Invoke-TestGit $repo @('rev-parse', 'HEAD^{tree}')).Trim()

    $patchDir = Join-Path $Root 'patches\next\goldfish\1'
    New-Item -ItemType Directory -Path $patchDir -Force | Out-Null
    & git -C $repo format-patch -1 --output-directory $patchDir | Out-Null
    & git -C $repo checkout -q $baseCommit
    & git -C $repo branch -qD patch

    $series = Join-Path $Root 'patches\series.json'
    @([ordered]@{
            base = $baseCommit
            dir = 'next/goldfish/1'
            repo = 'hardware/generic/goldfish'
            count = 1
            tree = $tree
        }) | ConvertTo-Json -Depth 4 -AsArray | Set-Content -LiteralPath $series

    return [pscustomobject]@{
        Root = $Root
        Source = $source
        Repo = $repo
        Series = $series
        Patches = (Join-Path $Root 'patches')
        Base = $baseCommit
        Tree = $tree
    }
}

function Invoke-FixtureReplay($Fixture) {
    return @(Invoke-PatchReplay -SourceRoot $Fixture.Source -SeriesFile $Fixture.Series -PatchesRoot $Fixture.Patches)
}

# 1. 在基准上：回放，建分支，树对上。
$replay = New-ReplayFixture (Join-Path $base 'replay')
$result = Invoke-FixtureReplay $replay
if ($result.Count -ne 1 -or -not $result[0].Replayed) { throw 'Replay did not report one replayed group.' }
if ((Invoke-TestGit $replay.Repo @('rev-parse', 'HEAD^{tree}')).Trim() -ne $replay.Tree) { throw 'Replayed tree differs.' }
if (-not (Invoke-TestGit $replay.Repo @('branch', '--list', 'modavd-next-goldfish-1'))) { throw 'Replay did not create its branch.' }
$headAfterReplay = (Invoke-TestGit $replay.Repo @('rev-parse', 'HEAD')).Trim()

# base_commit 取 goldfish 组的基准，不是回放后的 HEAD。
if ((Get-NextBaseCommit -Groups $result) -ne $replay.Base) { throw 'Get-NextBaseCommit did not return the goldfish base.' }
Assert-Failure {
    Get-NextBaseCommit -Groups @(
        [pscustomobject]@{ Repo = 'hardware/generic/goldfish'; Base = $replay.Base; Dir = 'next/goldfish/1' },
        [pscustomobject]@{ Repo = 'hardware/generic/goldfish'; Base = $replay.Base; Dir = 'next/goldfish/2' }
    )
} 'Expected exactly one'

# 2. 已经回放过：直接用，不重复回放。
$second = Invoke-FixtureReplay $replay
if (-not $second[0].Replayed) { throw 'Second run did not recognize the replayed tree.' }
if ((Invoke-TestGit $replay.Repo @('rev-parse', 'HEAD')).Trim() -ne $headAfterReplay) { throw 'Second run replayed the patches again.' }

# 3. 工作区不干净：停下，不动别人的改动。
[IO.File]::WriteAllText((Join-Path $replay.Repo 'dirty.txt'), "dirty`n")
Assert-Failure { Invoke-FixtureReplay $replay } 'Working tree is not clean'
Remove-Item -LiteralPath (Join-Path $replay.Repo 'dirty.txt')

# 4. 既不在基准、也不是回放后的树：停下并报清楚。
& git -C $replay.Repo checkout -q $replay.Base
[IO.File]::WriteAllText((Join-Path $replay.Repo 'other.txt'), "other`n")
& git -C $replay.Repo add .
& git -C $replay.Repo commit -qm 'somewhere else'
Assert-Failure { Invoke-FixtureReplay $replay } 'neither at base'

# 5. 回放后的树对不上：停下。
$mismatch = New-ReplayFixture (Join-Path $base 'mismatch')
$series = Get-Content -LiteralPath $mismatch.Series -Raw | ConvertFrom-Json
$series[0].tree = '0000000000000000000000000000000000000000'
$series | ConvertTo-Json -Depth 4 -AsArray | Set-Content -LiteralPath $mismatch.Series
Assert-Failure { Invoke-FixtureReplay $mismatch } 'Replayed tree differs'

# ZIP：去掉 bin\android.exe，别的条目（名字和内容）不变。
$zipPath = Join-Path $base 'artifact.zip'
New-TestZip $zipPath @(
    ,@('bin/android.exe', 'device hub')
    ,@('bin/emulator.exe', 'emulator')
    ,@('lib/a.dll', 'library')
)
$zipResult = Remove-ZipEntry -ZipPath $zipPath -EntryName 'bin\android.exe'
if ($zipResult.Removed -ne 1 -or $zipResult.Entries -ne 2) { throw "Unexpected ZIP result: $($zipResult | ConvertTo-Json -Compress)" }
if ((Read-TestZipEntry $zipPath 'bin/emulator.exe') -ne 'emulator' -or (Read-TestZipEntry $zipPath 'lib/a.dll') -ne 'library') {
    throw 'Other ZIP entries changed after removing bin/android.exe.'
}
Assert-Failure { Read-TestZipEntry $zipPath 'bin/android.exe' } 'Expected one bin/android.exe'

# 标记文件：默认版本 dev；qemu 不在 emulator.exe 同目录时不记。
$baseCommit = 'e5796de409e8e612fa969f313ceabb4a9ea61d93'
$markerZip = Join-Path $base 'marker-default.zip'
New-TestZip $markerZip @(
    ,@('emulator.exe', 'emulator binary')
    ,@('qemu/windows-x86_64/qemu-system-x86_64.exe', 'qemu binary')
)
$marker = Add-EngineMarker -ZipPath $markerZip -BaseCommit $baseCommit
if ($marker.Path -ne 'modavd-engine.json' -or $marker.Version -ne 'dev') { throw "Unexpected marker: $($marker | ConvertTo-Json -Compress)" }
Assert-EngineMarker -ZipPath $markerZip -Version 'dev' -BaseCommit $baseCommit
$markerJson = (Read-TestZipEntry $markerZip 'modavd-engine.json') | ConvertFrom-Json
if ($markerJson.version -ne 'dev' -or $markerJson.base_commit -ne $baseCommit) { throw "Wrong marker fields: $($markerJson | ConvertTo-Json -Compress)" }
$markerHashes = @($markerJson.sha256.PSObject.Properties)
if ($markerHashes.Count -ne 1 -or $markerHashes[0].Name -ne 'emulator.exe') {
    throw "The marker must record only emulator.exe when qemu is in another directory: $($markerHashes.Name -join ', ')"
}
if ($markerHashes[0].Value -ne (Get-TestSha256 'emulator binary')) { throw 'Wrong emulator.exe hash in the marker.' }

# -Version 给了就写进去；qemu 和 emulator.exe 同目录时也记它的哈希。
$versionZip = Join-Path $base 'marker-version.zip'
New-TestZip $versionZip @(
    ,@('bin/emulator.exe', 'emulator binary')
    ,@('bin/qemu-system-x86_64.exe', 'qemu binary')
)
$marker = Add-EngineMarker -ZipPath $versionZip -Version '0.50.1' -BaseCommit $baseCommit
if ($marker.Path -ne 'bin/modavd-engine.json') { throw "Marker is in the wrong directory: $($marker.Path)" }
Assert-EngineMarker -ZipPath $versionZip -Version '0.50.1' -BaseCommit $baseCommit
$markerJson = (Read-TestZipEntry $versionZip 'bin/modavd-engine.json') | ConvertFrom-Json
if ($markerJson.version -ne '0.50.1') { throw 'The marker did not keep -Version.' }
if ($markerJson.sha256.'qemu-system-x86_64.exe' -ne (Get-TestSha256 'qemu binary')) {
    throw 'The marker did not record qemu next to emulator.exe.'
}

# 版本对不上：停下。
Assert-Failure { Assert-EngineMarker -ZipPath $versionZip -Version 'dev' -BaseCommit $baseCommit } 'version is'

# emulator.exe 的哈希故意对不上：停下。
$markerJson.sha256.'emulator.exe' = ('0' * 64) -join ''
Write-TestZipEntry $versionZip 'bin/modavd-engine.json' (($markerJson | ConvertTo-Json -Depth 4) + "`n")
Assert-Failure { Assert-EngineMarker -ZipPath $versionZip -Version '0.50.1' -BaseCommit $baseCommit } 'SHA-256 mismatch'

# 标记文件不在：停下。
$noMarker = Join-Path $base 'no-marker.zip'
New-TestZip $noMarker @(,@('emulator.exe', 'emulator'))
Assert-Failure { Assert-EngineMarker -ZipPath $noMarker -Version 'dev' -BaseCommit $baseCommit } 'modavd-engine.json'

# 成品查找：目录名带 -ST-<哈希> 后缀时也能从 cquery 的回答找到成品，并用 up-to-date 行核对。
$st = New-FakeBazelFixture (Join-Path $base 'artifact-st')
$found = Invoke-FindArtifact $st
if ($found.Path -ne $st.Artifact) { throw "Expected $($st.Artifact), got $($found.Path)" }
if ($found.Logged.Count -ne 1 -or $found.Logged[0] -ne $st.Artifact) { throw "The up-to-date path was not read: $($found.Logged -join ', ')" }

# 找不到：报错并列出看到的路径。
$empty = New-FakeBazelFixture (Join-Path $base 'artifact-empty') -CqueryLines @('INFO: no files') -LogLines @()
Assert-Failure { Invoke-FindArtifact $empty } "was not in Bazel's output"

# 不止一个：报错并列出两个路径。
$multi = New-FakeBazelFixture (Join-Path $base 'artifact-multi') -CqueryLines @(
    'bazel-out/x64_windows-opt-ST-ffdedc988db9/bin/external/goldfish+/emulator/sdk-repo-windows-emulator-developer.zip',
    'bazel-out/x64_windows-opt/bin/external/goldfish+/emulator/sdk-repo-windows-emulator-developer.zip'
)
Assert-Failure { Invoke-FindArtifact $multi } 'More than one'

# cquery 和日志说的不是同一个目录：报错，不按修改时间挑。
$disagree = New-FakeBazelFixture (Join-Path $base 'artifact-disagree') -LogLines @(
    'Target @@goldfish+//emulator:release up-to-date:',
    '  bazel-out/x64_windows-opt-ST-000000000000/bin/external/goldfish+/emulator/sdk-repo-windows-emulator-developer.zip'
)
Assert-Failure { Invoke-FindArtifact $disagree } 'the build log lists'

# 演练：不要求路径存在，打印的命令带着构建必需参数。
$pwsh = Join-Path $PSHOME 'pwsh.exe'
$dry = & $pwsh -NoProfile -File $buildScript -DryRun -SourceRoot (Join-Path $base 'no-such-source') `
    -Bazel (Join-Path $base 'no-such-bazel.exe') -OutputRoot (Join-Path $base 'out') `
    -Dism (Join-Path $base 'no-such-dism') -Jobs 7 2>&1 | Out-String
if ($LASTEXITCODE) { throw "Dry run failed: $dry" }
foreach ($needle in '--output_user_root', '--output_base', '--config=aosp',
    '--override_repository=goldfish_prebuilts_common+=', '--override_repository=goldfish_build++toolchain+dism_adk=',
    '--jobs=7', '--local_resources=cpu=7') {
    if (-not $dry.Contains($needle)) { throw "Dry run output is missing '$needle'." }
}
# 演练打印的每条 Bazel 命令也要守同样的顺序，且和正式运行用同一套参数。
if ($dry -match '--version') { throw 'Dry run printed the startup-only --version form.' }
$dryLines = $dry -split "`r?`n"
$versionLine = @($dryLines | Where-Object { $_ -match '&\s+.*\sversion\s*$' })[0]
if (-not $versionLine) { throw 'Dry run did not print the version command.' }
$rootLine = @($dryLines | Where-Object { $_ -match '\binfo\s+execution_root\b' })[0]
if (-not $rootLine) { throw 'Dry run did not print the execution_root info command.' }
if ($rootLine.IndexOf('--output_base=') -gt $rootLine.IndexOf(' info ')) {
    throw "Dry-run info command has a startup option after the subcommand: $rootLine"
}
$cqueryLine = @($dryLines | Where-Object { $_ -match '\bcquery\b' })[0]
if (-not $cqueryLine) { throw 'Dry run did not print the cquery command.' }
if ($cqueryLine.IndexOf('--output_base=') -gt $cqueryLine.IndexOf(' cquery ')) {
    throw "Dry-run cquery command has a startup option after the subcommand: $cqueryLine"
}
foreach ($config in '--config=aosp', '--config=release') {
    $index = $cqueryLine.IndexOf($config)
    if ($index -lt 0 -or $index -gt $cqueryLine.IndexOf($target)) {
        throw "Dry-run cquery command needs $config before the target: $cqueryLine"
    }
}
$outputFiles = $cqueryLine.IndexOf('--output=files')
if ($outputFiles -lt 0 -or $outputFiles -gt $cqueryLine.IndexOf($target)) {
    throw "Dry-run cquery command needs --output=files before the target: $cqueryLine"
}
if (-not $dry.Contains('modavd-engine.json')) { throw 'Dry run does not mention the marker file.' }
if (-not $dry.Contains('Version     = dev')) { throw 'Dry run does not print the default version.' }
$shutdownLine = @($dryLines | Where-Object { $_ -match '&\s+.*\sshutdown\s*$' })[0]
if (-not $shutdownLine) { throw 'Dry run did not print the shutdown command.' }
if ($shutdownLine -match '--config=') { throw "Dry-run shutdown must not pass --config: $shutdownLine" }
# 没有源码树、没有 Bazel、没有 DISM 也能演练。
$bare = & $pwsh -NoProfile -File $buildScript -DryRun -OutputRoot (Join-Path $base 'out') 2>&1 | Out-String
if ($LASTEXITCODE) { throw "Bare dry run failed: $bare" }
if (-not $bare.Contains('--output_user_root') -or -not $bare.Contains('--config=aosp')) { throw 'Bare dry run did not print the Bazel command.' }
$dryVersion = & $pwsh -NoProfile -File $buildScript -DryRun -OutputRoot (Join-Path $base 'out') -Version '9.9.9' 2>&1 | Out-String
if ($LASTEXITCODE) { throw "Dry run with -Version failed: $dryVersion" }
if (-not $dryVersion.Contains('Version     = 9.9.9')) { throw 'Dry run does not print -Version.' }

'Build-next checks passed.'
