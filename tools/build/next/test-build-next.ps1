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

# 每一类 Bazel 调用拼出来的参数都要满足上面的顺序；info 还要带上和编译同一套配置。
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

$info = Get-NextInfoArguments $common
Assert-BazelArgumentOrder ($startup + $info) 'info'
foreach ($config in '--config=aosp', '--config=release') {
    $index = [Array]::IndexOf($info, $config)
    if ($index -lt 0 -or $index -gt [Array]::IndexOf($info, 'bazel-bin')) {
        throw "info needs $config before bazel-bin so it points at the built configuration."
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
$zip = [IO.Compression.ZipFile]::Open($zipPath, [IO.Compression.ZipArchiveMode]::Create)
try {
    foreach ($item in @(@('bin/android.exe', 'device hub'), @('bin/emulator.exe', 'emulator'), @('lib/a.dll', 'library'))) {
        $entry = $zip.CreateEntry($item[0])
        $writer = [IO.StreamWriter]::new($entry.Open())
        $writer.Write($item[1])
        $writer.Dispose()
    }
} finally {
    $zip.Dispose()
}
$zipResult = Remove-ZipEntry -ZipPath $zipPath -EntryName 'bin\android.exe'
if ($zipResult.Removed -ne 1 -or $zipResult.Entries -ne 2) { throw "Unexpected ZIP result: $($zipResult | ConvertTo-Json -Compress)" }
$remaining = [ordered]@{}
$zip = [IO.Compression.ZipFile]::OpenRead($zipPath)
try {
    foreach ($entry in $zip.Entries) {
        $reader = [IO.StreamReader]::new($entry.Open())
        try { $remaining[$entry.FullName] = $reader.ReadToEnd() } finally { $reader.Dispose() }
    }
} finally {
    $zip.Dispose()
}
if ($remaining.Contains('bin/android.exe')) { throw 'bin/android.exe is still in the ZIP.' }
if ($remaining.Count -ne 2 -or $remaining['bin/emulator.exe'] -ne 'emulator' -or $remaining['lib/a.dll'] -ne 'library') {
    throw "Other ZIP entries changed: $($remaining | ConvertTo-Json -Compress)"
}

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
$infoLine = @($dryLines | Where-Object { $_ -match '\binfo\b' })[0]
if (-not $infoLine) { throw 'Dry run did not print the info command.' }
if ($infoLine.IndexOf('--output_base=') -gt $infoLine.IndexOf(' info ')) {
    throw "Dry-run info command has a startup option after the subcommand: $infoLine"
}
foreach ($config in '--config=aosp', '--config=release') {
    $index = $infoLine.IndexOf($config)
    if ($index -lt 0 -or $index -gt $infoLine.IndexOf('bazel-bin')) {
        throw "Dry-run info command needs $config before bazel-bin: $infoLine"
    }
}
$shutdownLine = @($dryLines | Where-Object { $_ -match '&\s+.*\sshutdown\s*$' })[0]
if (-not $shutdownLine) { throw 'Dry run did not print the shutdown command.' }
if ($shutdownLine -match '--config=') { throw "Dry-run shutdown must not pass --config: $shutdownLine" }
# 没有源码树、没有 Bazel、没有 DISM 也能演练。
$bare = & $pwsh -NoProfile -File $buildScript -DryRun -OutputRoot (Join-Path $base 'out') 2>&1 | Out-String
if ($LASTEXITCODE) { throw "Bare dry run failed: $bare" }
if (-not $bare.Contains('--output_user_root') -or -not $bare.Contains('--config=aosp')) { throw 'Bare dry run did not print the Bazel command.' }

'Build-next checks passed.'
