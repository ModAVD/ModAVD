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

# 真实成品 ZIP 的布局：根是 emulator/，Device Hub 入口和 qemu 主程序都在 emulator/bin/。
# 只放一部分条目，但第一层的文件和 bin/ 里的 android.exe、qemu-system-x86_64.exe 都有。
function New-FakeEngineZip([string]$Path) {
    New-TestZip $Path @(
        ,@('emulator/', '')
        ,@('emulator/bin/', '')
        ,@('emulator/bin/android.exe', 'device hub')
        ,@('emulator/bin/netsim.exe', 'netsim')
        ,@('emulator/bin/qemu-system-x86_64.exe', 'qemu binary')
        ,@('emulator/emulator-check.exe', 'emulator check')
        ,@('emulator/emulator.exe', 'emulator binary')
        ,@('emulator/lib/qemu/goldfish.dll', 'goldfish')
        ,@('emulator/mksdcard.exe', 'mksdcard')
        ,@('emulator/notice.md', 'notice')
        ,@('emulator/source.properties', 'properties')
        ,@('emulator/vcruntime140.dll', 'runtime')
    )
    # Bazel 的输出是只读的。
    (Get-Item -LiteralPath $Path).IsReadOnly = $true
}

# 假 Bazel：和真的一样，info / cquery / build / test 只能在有 MODULE.bazel 的工作区里跑；
# 成品在带配置切换后缀的 -ST-<哈希> 目录里；cquery 回答相对 execroot 的路径，
# info execution_root 回答 execroot，release 日志里有 up-to-date: 和成品路径。
function New-FakeBazelFixture {
    param(
        [string]$Root,
        [string]$ConfigSuffix = 'x64_windows-opt-ST-ffdedc988db9',
        [string[]]$CqueryLines,
        [string[]]$LogLines,
        [string[]]$VersionLines
    )
    $workspace = Join-Path $Root 'workspace'
    New-Item -ItemType Directory -Path $workspace -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $workspace 'MODULE.bazel'), "module(name = 'fake')`n")

    $execRoot = Join-Path $Root 'output-base\execroot\_main'
    $artifactDir = Join-Path $execRoot "bazel-out\$ConfigSuffix\bin\external\goldfish+\emulator"
    New-Item -ItemType Directory -Path $artifactDir -Force | Out-Null
    $artifact = Join-Path $artifactDir 'sdk-repo-windows-emulator-developer.zip'
    New-FakeEngineZip $artifact

    $fake = Join-Path $Root 'fake-bazel.ps1'
    [IO.File]::WriteAllText($fake, @'
param([Parameter(ValueFromRemainingArguments)][string[]]$Arguments)
# 和真 Bazel 一样：info / cquery / build / test 必须在工作区目录里跑。
$command = @($Arguments | Where-Object { $_ -in @('info', 'cquery', 'build', 'test') })[0]
if ($command) {
    $dir = (Get-Location).Path
    $workspace = $null
    while ($dir) {
        if (Test-Path -LiteralPath (Join-Path $dir 'MODULE.bazel') -PathType Leaf) { $workspace = $dir; break }
        $parent = Split-Path -Parent $dir
        if (-not $parent -or $parent -eq $dir) { break }
        $dir = $parent
    }
    if (-not $workspace) {
        Write-Error "ERROR: Bazel '$command' must be invoked from within a workspace (below a directory having a MODULE.bazel file)" -ErrorAction Continue
        exit 2
    }
}
$answers = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'fake-bazel-answers.json') -Raw | ConvertFrom-Json
if ($Arguments -contains 'version') { $answers.version; exit 0 }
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
    # 真实的 bazel version：一整行，前面带 JVM 警告；也支持分行输出。
    $version = if ($PSBoundParameters.ContainsKey('VersionLines')) {
        @($VersionLines)
    } else {
        @('OpenJDK 64-Bit Server VM warning: Options -Xverify:none and -noverify were deprecated in JDK 13 and will likely be removed in a future release. Build label: 9.3.3 Build target: @@//src/main/java/com/google/devtools/build/lib/bazel:BazelServer Build time: Thu Nov 19 17:09:57 2026 (1795108197) Build timestamp: 1795108197 Build timestamp as int: 1795108197')
    }
    @{ execRoot = $execRoot; cquery = $cquery; version = $version } | ConvertTo-Json -Depth 3 |
        Set-Content -LiteralPath (Join-Path $Root 'fake-bazel-answers.json')
    $logPath = Join-Path $Root '4-release.log'
    $logLines = if ($PSBoundParameters.ContainsKey('LogLines')) {
        @($LogLines)
    } else {
        @('Target @@goldfish+//emulator:release up-to-date:', "  $($artifact -replace '\\', '/')")
    }
    if ($logLines.Count) { [IO.File]::WriteAllLines($logPath, [string[]]$logLines) } else { [IO.File]::WriteAllText($logPath, '') }
    return [pscustomobject]@{
        Root = $Root
        Workspace = $workspace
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

# Find-NextArtifact 本身不切换目录：按真实用法，调用方已经在工作区里。
function Invoke-FindArtifact($Fixture) {
    Push-Location $Fixture.Workspace
    try {
        return Find-NextArtifact -BazelProgram $Fixture.Fake -StartupArguments $Fixture.Startup `
            -CommonArguments $Fixture.Common -Target $Fixture.Target -LogPath $Fixture.Log -ZipName $Fixture.Zip
    } finally {
        Pop-Location
    }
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
function New-ReplayFixture([string]$Root, [string]$GroupName = 'goldfish', [string]$Project = 'hardware/generic/goldfish') {
    New-Item -ItemType Directory -Path $Root | Out-Null
    $source = Join-Path $Root 'src'
    $repo = Join-Path $source $Project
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

    $patchDir = Join-Path $Root "patches/engine/$GroupName/1"
    New-Item -ItemType Directory -Path $patchDir -Force | Out-Null
    & git -C $repo format-patch -1 --output-directory $patchDir | Out-Null
    & git -C $repo checkout -q $baseCommit
    & git -C $repo branch -qD patch

    $series = Join-Path $Root 'patches\series.json'
    @([ordered]@{
            base = $baseCommit
            dir = "engine/$GroupName/1"
            repo = $Project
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
if ($result[0].Head -ne $headAfterReplay) { throw "The replay result did not record the branch head: $($result[0].Head) is not $headAfterReplay." }

# A synthetic non-runtime Next gfxstream patch goes through the same git replay and manifest code.
$gfxReplay = New-ReplayFixture (Join-Path $base 'gfx-replay') 'gfxstream' 'hardware/google/gfxstream'
$gfxResult = @(Invoke-FixtureReplay $gfxReplay)
if ($gfxResult.Count -ne 1 -or -not $gfxResult[0].Replayed -or $gfxResult[0].Tree -cne $gfxReplay.Tree) {
    throw 'Next gfxstream replay did not report the expected tree.'
}
$gfxManifest = @(Get-NextManifestGroups $gfxResult)
if ($gfxManifest[0].dir -cne 'engine/gfxstream/1' -or $gfxManifest[0].base -cne $gfxReplay.Base -or
    $gfxManifest[0].head -cne (Invoke-TestGit $gfxReplay.Repo @('rev-parse', 'HEAD')).Trim()) {
    throw 'Next gfxstream manifest did not distinguish the upstream base from the build HEAD.'
}
$gfxRow = @(Get-Content $gfxReplay.Series -Raw | ConvertFrom-Json)[0]
$gfxRow.repo = 'third_party/qemu'
@($gfxRow) | ConvertTo-Json -AsArray | Set-Content $gfxReplay.Series
Assert-Failure { Get-NextSeriesGroups $gfxReplay.Series } 'Expected hardware/google/gfxstream'

# libslirp 组同样可选，对应 third_party/libslirp。
$slirpReplay = New-ReplayFixture (Join-Path $base 'slirp-replay') 'libslirp' 'third_party/libslirp'
$slirpResult = @(Invoke-FixtureReplay $slirpReplay)
if ($slirpResult.Count -ne 1 -or -not $slirpResult[0].Replayed -or $slirpResult[0].Tree -cne $slirpReplay.Tree) {
    throw 'Next libslirp replay did not report the expected tree.'
}
$slirpManifest = @(Get-NextManifestGroups $slirpResult)
if ($slirpManifest[0].dir -cne 'engine/libslirp/1' -or $slirpManifest[0].repo -cne 'third_party/libslirp' -or
    $slirpManifest[0].base -cne $slirpReplay.Base -or
    $slirpManifest[0].head -cne (Invoke-TestGit $slirpReplay.Repo @('rev-parse', 'HEAD')).Trim()) {
    throw 'Next libslirp manifest did not distinguish the upstream base from the build HEAD.'
}
$slirpRow = @(Get-Content $slirpReplay.Series -Raw | ConvertFrom-Json)[0]
$slirpRow.repo = 'external/libslirp'
@($slirpRow) | ConvertTo-Json -AsArray | Set-Content $slirpReplay.Series
Assert-Failure { Get-NextSeriesGroups $slirpReplay.Series } 'Expected third_party/libslirp'
$slirpRow.dir = 'engine/other/1'
@($slirpRow) | ConvertTo-Json -AsArray | Set-Content $slirpReplay.Series
Assert-Failure { Get-NextSeriesGroups $slirpReplay.Series } 'Unknown engine/ patch group'

# base_commit 取 goldfish 组的基准，不是回放后的 HEAD。
if ((Get-NextBaseCommit -Groups $result) -ne $replay.Base) { throw 'Get-NextBaseCommit did not return the goldfish base.' }
Assert-Failure {
    Get-NextBaseCommit -Groups @(
        [pscustomobject]@{ Repo = 'hardware/generic/goldfish'; Base = $replay.Base; Dir = 'engine/goldfish/1' },
        [pscustomobject]@{ Repo = 'hardware/generic/goldfish'; Base = $replay.Base; Dir = 'engine/goldfish/2' }
    )
} 'Expected exactly one'

# 2. 已经回放过：直接用，不重复回放。
$second = Invoke-FixtureReplay $replay
if (-not $second[0].Replayed) { throw 'Second run did not recognize the replayed tree.' }
if ($second[0].Head -ne $headAfterReplay) { throw 'Second run did not record the existing branch head.' }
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

# 上游项目（QEMU、gfxstream，有补丁组时还有 libslirp）在源码树里的提交：路径表一处，目录不存在或取不到就点名是哪一项。
function New-UpstreamFixture([string]$Root) {
    $source = Join-Path $Root 'src'
    $commits = @{}
    foreach ($project in $UpstreamProjects) {
        $dir = Join-Path $source ($project.Path -replace '/', '\')
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
        & git -C $dir init -q
        & git -C $dir config user.name 'Test'
        & git -C $dir config user.email 'test@example.com'
        & git -C $dir config core.autocrlf false
        [IO.File]::WriteAllText((Join-Path $dir 'file.txt'), "$($project.Name)`n")
        & git -C $dir add .
        & git -C $dir commit -qm "$($project.Name) snapshot"
        $commits[$project.Name] = (Invoke-TestGit $dir @('rev-parse', 'HEAD')).Trim()
    }
    return [pscustomobject]@{ Source = $source; Commits = $commits }
}

# 路径表：源码树里 QEMU 11 检出在 third_party/qemu（AOSP 项目名是 platform/external/qemu，不是同一个东西），
# gfxstream 在 hardware/google/gfxstream，libslirp 在 third_party/libslirp。
$expectedUpstreamPaths = @{ qemu = 'third_party/qemu'; gfxstream = 'hardware/google/gfxstream'; libslirp = 'third_party/libslirp' }
foreach ($project in $UpstreamProjects) {
    if ($expectedUpstreamPaths[$project.Name] -ne $project.Path) {
        throw "Unexpected upstream path for $($project.Name): $($project.Path)"
    }
}

$upstreamFixture = New-UpstreamFixture (Join-Path $base 'upstream')
$upstream = @(Get-UpstreamCommits $upstreamFixture.Source)
if (($upstream.name -join ',') -cne 'qemu,gfxstream') { throw "Expected qemu and gfxstream upstream entries, got $($upstream.name -join ', ')." }
foreach ($entry in $upstream) {
    $project = $UpstreamProjects | Where-Object { $_.Name -eq $entry.name }
    if (-not $project -or $entry.path -ne $project.Path) { throw "Upstream entry has the wrong path: $($entry | ConvertTo-Json -Compress)" }
    if ($entry.commit -ne $upstreamFixture.Commits[$entry.name]) { throw "Upstream entry has the wrong commit for $($entry.name): $($entry.commit)" }
}

# libslirp 只在声明了补丁组时才记，记的是公开基线，不是回放后的头；前两项不变。
$slirpGroup = [pscustomobject]@{ Dir = 'engine/libslirp/1'; Repo = 'third_party/libslirp'; Base = 'a' * 40; Head = $upstreamFixture.Commits['libslirp'] }
$patchedUpstream = @(Get-UpstreamCommits $upstreamFixture.Source -Groups $slirpGroup)
if (($patchedUpstream[0..1] | ConvertTo-Json -Compress) -cne ($upstream | ConvertTo-Json -Compress)) { throw 'A libslirp group changed the other upstream entries.' }
$slirpUpstream = $patchedUpstream[2]
if ($patchedUpstream.Count -ne 3 -or $slirpUpstream.name -cne 'libslirp' -or $slirpUpstream.path -cne 'third_party/libslirp' -or
    $slirpUpstream.commit -cne $slirpGroup.Base) {
    throw "Unexpected libslirp upstream entry: $($patchedUpstream | ConvertTo-Json -Compress)"
}
$slirpGroup.Head = 'b' * 40
Assert-Failure { Get-UpstreamCommits $upstreamFixture.Source -Groups $slirpGroup } 'HEAD changed after replay of engine/libslirp/1'

# 上一次构建回放过 libslirp、这一次没有它的补丁组：停下，不把清单上没有的补丁编进去。
Invoke-TestGit (Join-Path $upstreamFixture.Source 'third_party/libslirp') @('checkout', '-q', '-b', 'modavd-next-libslirp-1') | Out-Null
Assert-Failure { Get-UpstreamCommits $upstreamFixture.Source } 'series.json has no group for third_party/libslirp'

# 目录不存在：点名是 qemu。
$missingUpstream = Join-Path $base 'upstream-missing'
New-Item -ItemType Directory -Path $missingUpstream | Out-Null
Assert-Failure { Get-UpstreamCommits $missingUpstream } 'Upstream project qemu is missing'

# 目录在但不是 git 仓库：点名是 gfxstream。
$notRepo = New-UpstreamFixture (Join-Path $base 'upstream-not-repo')
Remove-Item -LiteralPath (Join-Path $notRepo.Source 'hardware\google\gfxstream\.git') -Recurse -Force
Assert-Failure { Get-UpstreamCommits $notRepo.Source } 'upstream project gfxstream'

# ZIP：去掉 emulator\bin\android.exe，别的条目（名字和内容）不变。
$zipPath = Join-Path $base 'artifact.zip'
New-TestZip $zipPath @(
    ,@('emulator/bin/android.exe', 'device hub')
    ,@('emulator/bin/qemu-system-x86_64.exe', 'qemu')
    ,@('emulator/emulator.exe', 'emulator')
    ,@('emulator/lib/a.dll', 'library')
)
$zipResult = Remove-ZipEntry -ZipPath $zipPath -EntryName 'emulator\bin\android.exe'
if ($zipResult.Removed -ne 1 -or $zipResult.Entries -ne 3) { throw "Unexpected ZIP result: $($zipResult | ConvertTo-Json -Compress)" }
if ((Read-TestZipEntry $zipPath 'emulator/emulator.exe') -ne 'emulator' -or (Read-TestZipEntry $zipPath 'emulator/lib/a.dll') -ne 'library') {
    throw 'Other ZIP entries changed after removing emulator/bin/android.exe.'
}
Assert-Failure { Read-TestZipEntry $zipPath 'emulator/bin/android.exe' } 'Expected one emulator/bin/android.exe'

$baseCommit = 'e5796de409e8e612fa969f313ceabb4a9ea61d93'

# 标记文件：默认版本 dev；emulator.exe 和 bin/qemu-system-x86_64.exe 两项都记，
# 键是相对标记文件所在目录的路径。
$markerZip = Join-Path $base 'marker-default.zip'
New-TestZip $markerZip @(
    ,@('emulator/emulator.exe', 'emulator binary')
    ,@('emulator/bin/qemu-system-x86_64.exe', 'qemu binary')
)
$marker = Add-EngineMarker -ZipPath $markerZip -BaseCommit $baseCommit
if ($marker.Path -ne 'emulator/modavd-engine.json' -or $marker.Version -ne 'dev') { throw "Unexpected marker: $($marker | ConvertTo-Json -Compress)" }
Assert-EngineMarker -ZipPath $markerZip -Version 'dev' -BaseCommit $baseCommit
$markerJson = (Read-TestZipEntry $markerZip 'emulator/modavd-engine.json') | ConvertFrom-Json
if ($markerJson.version -ne 'dev' -or $markerJson.base_commit -ne $baseCommit) { throw "Wrong marker fields: $($markerJson | ConvertTo-Json -Compress)" }
$markerHashes = @($markerJson.sha256.PSObject.Properties)
if ($markerHashes.Count -ne 2) { throw "The marker must record two files, got: $($markerHashes.Name -join ', ')" }
if ($markerJson.sha256.'emulator.exe' -ne (Get-TestSha256 'emulator binary')) { throw 'Wrong emulator.exe hash in the marker.' }
if ($markerJson.sha256.'bin/qemu-system-x86_64.exe' -ne (Get-TestSha256 'qemu binary')) { throw 'Wrong qemu hash in the marker.' }

# -Version 给了就写进去。
$versionZip = Join-Path $base 'marker-version.zip'
New-TestZip $versionZip @(
    ,@('emulator/emulator.exe', 'emulator binary')
    ,@('emulator/bin/qemu-system-x86_64.exe', 'qemu binary')
)
$marker = Add-EngineMarker -ZipPath $versionZip -Version '0.50.1' -BaseCommit $baseCommit
if ($marker.Path -ne 'emulator/modavd-engine.json') { throw "Marker is in the wrong directory: $($marker.Path)" }
Assert-EngineMarker -ZipPath $versionZip -Version '0.50.1' -BaseCommit $baseCommit
$markerJson = (Read-TestZipEntry $versionZip 'emulator/modavd-engine.json') | ConvertFrom-Json
if ($markerJson.version -ne '0.50.1') { throw 'The marker did not keep -Version.' }

# ZIP 里没有 qemu 主程序：停下。
$noQemu = Join-Path $base 'marker-no-qemu.zip'
New-TestZip $noQemu @(,@('emulator/emulator.exe', 'emulator binary'))
Assert-Failure { Add-EngineMarker -ZipPath $noQemu -BaseCommit $baseCommit } 'bin/qemu-system-x86_64.exe'

# 版本对不上：停下。
Assert-Failure { Assert-EngineMarker -ZipPath $versionZip -Version 'dev' -BaseCommit $baseCommit } 'version is'

# emulator.exe 的哈希故意对不上：停下。
$markerJson.sha256.'emulator.exe' = ('0' * 64) -join ''
Write-TestZipEntry $versionZip 'emulator/modavd-engine.json' (($markerJson | ConvertTo-Json -Depth 4) + "`n")
Assert-Failure { Assert-EngineMarker -ZipPath $versionZip -Version '0.50.1' -BaseCommit $baseCommit } 'SHA-256 mismatch'

# 标记里少了 qemu 一项：停下。
$missingQemu = Join-Path $base 'marker-missing-qemu.zip'
New-TestZip $missingQemu @(
    ,@('emulator/emulator.exe', 'emulator binary')
    ,@('emulator/bin/qemu-system-x86_64.exe', 'qemu binary')
)
$partial = [ordered]@{ version = 'dev'; base_commit = $baseCommit; sha256 = [ordered]@{ 'emulator.exe' = (Get-TestSha256 'emulator binary') } }
Write-TestZipEntry $missingQemu 'emulator/modavd-engine.json' (($partial | ConvertTo-Json -Depth 4) + "`n")
Assert-Failure { Assert-EngineMarker -ZipPath $missingQemu -Version 'dev' -BaseCommit $baseCommit } 'must record bin/qemu-system-x86_64.exe'

# 标记里的键必须是相对路径：绝对路径、反斜杠、..、空段都拒绝。
foreach ($badKey in '/emulator.exe', 'bin\qemu-system-x86_64.exe', '../emulator.exe', 'bin//qemu-system-x86_64.exe') {
    $badZip = Join-Path $base ('marker-bad-' + [guid]::NewGuid().ToString('N') + '.zip')
    New-TestZip $badZip @(
        ,@('emulator/emulator.exe', 'emulator binary')
        ,@('emulator/bin/qemu-system-x86_64.exe', 'qemu binary')
    )
    $badHashes = [ordered]@{ 'emulator.exe' = (Get-TestSha256 'emulator binary') }
    $badHashes[$badKey] = Get-TestSha256 'qemu binary'
    $bad = [ordered]@{ version = 'dev'; base_commit = $baseCommit; sha256 = $badHashes }
    Write-TestZipEntry $badZip 'emulator/modavd-engine.json' (($bad | ConvertTo-Json -Depth 4) + "`n")
    Assert-Failure { Assert-EngineMarker -ZipPath $badZip -Version 'dev' -BaseCommit $baseCommit } 'relative path'
}

# 标记文件不在：停下。
$noMarker = Join-Path $base 'no-marker.zip'
New-TestZip $noMarker @(,@('emulator/emulator.exe', 'emulator'))
Assert-Failure { Assert-EngineMarker -ZipPath $noMarker -Version 'dev' -BaseCommit $baseCommit } 'modavd-engine.json'

# 组包：在当前目录不在工作区时也要成功；成品是只读的真实布局，删掉 android.exe 并写上两项标记。
$pack = New-FakeBazelFixture (Join-Path $base 'package')
$dist = Join-Path $pack.Root 'dist'
New-Item -ItemType Directory -Path $dist | Out-Null
$package = Invoke-NextPackage -SourceRoot $pack.Workspace -BazelProgram $pack.Fake `
    -StartupArguments $pack.Startup -CommonArguments $pack.Common -Target $pack.Target `
    -LogPath $pack.Log -DistDir $dist -ZipName $pack.Zip -Version '0.50.1' -BaseCommit $baseCommit
if (-not (Test-Path -LiteralPath $package.Path -PathType Leaf)) { throw 'Package did not write the artifact.' }
if ((Get-Item -LiteralPath $package.Path).IsReadOnly) { throw 'The packaged artifact is still read-only.' }
Assert-EngineMarker -ZipPath $package.Path -Version '0.50.1' -BaseCommit $baseCommit
$packedMarker = (Read-TestZipEntry $package.Path 'emulator/modavd-engine.json') | ConvertFrom-Json
if ($packedMarker.sha256.'emulator.exe' -ne (Get-TestSha256 'emulator binary')) { throw 'Packaged marker has the wrong emulator.exe hash.' }
if ($packedMarker.sha256.'bin/qemu-system-x86_64.exe' -ne (Get-TestSha256 'qemu binary')) { throw 'Packaged marker has the wrong qemu hash.' }
$packedZip = [IO.Compression.ZipFile]::OpenRead($package.Path)
try { $android = @($packedZip.Entries | Where-Object { $_.Name -ieq 'android.exe' } | ForEach-Object { $_.FullName }) } finally { $packedZip.Dispose() }
if ($android.Count) { throw "android.exe is still in the packaged ZIP: $($android -join ', ')" }
foreach ($name in 'emulator/emulator.exe', 'emulator/bin/qemu-system-x86_64.exe', 'emulator/notice.md') {
    Read-TestZipEntry $package.Path $name | Out-Null
}

# Source identifiers use only the selected release graph. All files here are
# synthetic; the unrelated cache entries deliberately share module names.
$sourceProof = Join-Path $base 'third-party-inputs'
$externalProof = Join-Path $sourceProof 'external'
$ff = Join-Path $externalProof 'ffmpeg+resolved'
$x = Join-Path $externalProof 'x264+selected'
$seven = Join-Path $externalProof 'sevenzip+exec'
$glib = Join-Path $externalProof 'glib+selected'
$glibRegistry = Join-Path $sourceProof 'build/bazel/registry/modules/glib/2.82.2.bcr.5.aemu'
$sevenRegistry = Join-Path $sourceProof 'build/bazel/registry/modules/sevenzip/24.09'
foreach ($dir in @($ff, "$x/windows_msvc-x86_64/lib", "$x/windows_msvc-x86_64/include", "$seven/CPP",
                   $sevenRegistry, $glib, $glibRegistry, "$externalProof/x264+")) {
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
}
Invoke-TestGit $ff @('init', '-q') | Out-Null
Set-Content -LiteralPath "$ff/BUILD.bazel" 'synthetic ffmpeg source'
Invoke-TestGit $ff @('add', '--', 'BUILD.bazel') | Out-Null
Invoke-TestGit $ff @('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.org',
    '-c', 'commit.gpgsign=false', 'commit', '-qm', 'FFmpeg fixture') | Out-Null
$ffCommit = Invoke-TestGit $ff @('rev-parse', 'HEAD')
Set-Content -LiteralPath "$x/MODULE.bazel" 'module(name = "x264", version = "0.148")'
Set-Content -LiteralPath "$x/BUILD.bazel" 'synthetic x264 selection'
Set-Content -LiteralPath "$x/windows_msvc-x86_64/lib/libx264.lib" 'selected prebuilt'
Set-Content -LiteralPath "$x/windows_msvc-x86_64/include/x264.h" 'selected header'
Set-Content -LiteralPath "$seven/MODULE.bazel" 'module(name = "sevenzip", version = "24.09")'
Set-Content -LiteralPath "$seven/CPP/file.cpp" 'selected sevenzip source'
Set-Content -LiteralPath "$sevenRegistry/source.json" '{}'
Set-Content -LiteralPath "$glib/MODULE.bazel" 'module(name = "glib", version = "2.82.2.bcr.5.aemu")'
Set-Content -LiteralPath "$glib/BUILD.bazel" 'selected patched GLib build'
Set-Content -LiteralPath "$glibRegistry/source.json" '{}'
$lines = @('INFO: query output', 'modavd-input|ffmpeg+resolved|ffmpeg', 'modavd-input|x264+selected|x264',
    'modavd-input|sevenzip+exec|7za', 'modavd-input|x264+selected|windows_msvc-x86_64/lib/libx264.lib',
    'modavd-input|sevenzip+exec|7za', 'modavd-input|glib+selected|glib')
$depQuery = Get-NextDependencyArguments $common $target
Assert-BazelArgumentOrder ($startup + $depQuery) 'cquery'
if ('--config=release' -notin $depQuery -or '--output=starlark' -notin $depQuery -or $depQuery[-1] -notlike "*deps($target)*") {
    throw 'Input provenance must use the configured release dependency graph.'
}
$inputs = Get-NextThirdPartyInputs $sourceProof $sourceProof $lines
if ($inputs.ffmpeg.commit -cne $ffCommit -or $inputs.x264.version -cne '0.148' -or $inputs.sevenzip.version -cne '24.09' -or
    $inputs.x264.prebuilt_sha256 -cne (Get-NextInputHash "$x/windows_msvc-x86_64/lib/libx264.lib") -or
    $inputs.sevenzip.registry_source_sha256 -cne (Get-NextInputHash "$sevenRegistry/source.json") -or
    $inputs.glib.version -cne '2.82.2.bcr.5.aemu' -or
    $inputs.glib.resolved_build_sha256 -cne (Get-NextInputHash "$glib/BUILD.bazel")) {
    throw 'Input provenance did not use the selected Git and Bazel dependencies.'
}
Set-Content -LiteralPath "$seven/CPP/file.cpp" 'changed sevenzip source'
if ((Get-NextThirdPartyInputs $sourceProof $sourceProof $lines).sevenzip.resolved_tree_sha256 -ceq $inputs.sevenzip.resolved_tree_sha256) {
    throw 'A same-version changed 7-Zip repository did not change its identifier.'
}
Set-Content -LiteralPath "$glibRegistry/source.json" '{"changed":"GLib recipe"}'
if ((Get-NextThirdPartyInputs $sourceProof $sourceProof $lines).glib.registry_source_sha256 -ceq $inputs.glib.registry_source_sha256) {
    throw 'A same-version changed GLib registry recipe did not change its identifier.'
}
Assert-Failure { Read-NextDependencyRepos ($lines + 'modavd-input|x264+wrong|x264') } 'more than one repository'
Assert-Failure { Read-NextDependencyRepos (@($lines | Where-Object { $_ -notlike '*/*.lib' })) } 'graph did not resolve'
Assert-Failure { Read-NextDependencyRepos ($lines -replace 'x264\+selected\|windows_', 'other+lib|windows_') } 'was not selected from the x264 repository'
# 每个程序链接的第三方仓库：只认链接动作里的库文件，头文件、别的动作和后缀相近的名字不算。
$linkQuery = Get-NextLinkArguments $common $target
Assert-BazelArgumentOrder ($startup + $linkQuery) 'aquery'
if ('--config=release' -notin $linkQuery -or '--include_param_files' -notin $linkQuery -or
    $linkQuery[-1] -notlike "mnemonic('CppLink', filter('//(*)`$', deps($target)))" -or $linkQuery[-1] -notlike '*:libvulkan_lvp`[.`]dll*') {
    throw "Linked libraries must come from the link commands of the release graph: $($linkQuery[-1])"
}
$linkLines = foreach ($label in $LinkedPrograms.Keys) {
    "action 'Linking $label'", '  Mnemonic: CppLink', "  Target: @goldfish//$label", '  Configuration: x64_windows-opt'
    '  Inputs: [external/zlib+/zlib.h, bazel-out/x/bin/external/zlib+/zlib.lib, bazel-out/x/bin/external/notes+/a.library]'
    '    /WHOLEARCHIVE:bazel-out/x/bin/external/grpc+/src/grpc.lo.lib'
    '    bazel-out/x/bin/external/goldfish_build++toolchain+vctools/lib/msvcrt.lib'
}
$linkLines = @('INFO: analysis') + $linkLines + @("action 'Compiling external/other+/other.cc'", '    external/other+/other.obj')
$linked = Read-NextLinkedLibraries $linkLines
if (($linked.Keys -join ',') -cne ($LinkedPrograms.Values -join ',') -or
    @($linked.Values | Where-Object { ($_ -join ',') -cne 'goldfish_build++toolchain+vctools,grpc,zlib' }).Count) {
    throw "Linked libraries were not read from the link commands: $($linked | ConvertTo-Json -Compress)"
}
Assert-Failure { Read-NextLinkedLibraries @($linkLines | Where-Object { $_ -notlike '*Target: *plugin:goldfish' }) } 'no link command for lib/qemu/goldfish.dll'
Assert-Failure { Read-NextLinkedLibraries ($linkLines + $linkLines) } 'more than one link command'
Assert-Failure { Read-NextLinkedLibraries ($linkLines + "action 'Linking x'" + '  Target: @x//:x') } 'unexpected program :x'
Set-Content -LiteralPath "$ff/BUILD.bazel" 'uncommitted ffmpeg source'
Assert-Failure { Get-NextThirdPartyInputs $sourceProof $sourceProof $lines } 'must be clean'

# 成品查找：目录名带 -ST-<哈希> 后缀时也能从 cquery 的回答找到成品，并用 up-to-date 行核对。
$st = New-FakeBazelFixture (Join-Path $base 'artifact-st')
$found = Invoke-FindArtifact $st
if ($found.Path -ne $st.Artifact) { throw "Expected $($st.Artifact), got $($found.Path)" }
if ($found.Logged.Count -ne 1 -or $found.Logged[0] -ne $st.Artifact) { throw "The up-to-date path was not read: $($found.Logged -join ', ')" }

# bazel version：整行带 JVM 警告、或分成多行，都只取 Build label 后面的版本号。
$oneLineVersion = 'OpenJDK 64-Bit Server VM warning: Options -Xverify:none and -noverify were deprecated in JDK 13 and will likely be removed in a future release. Build label: 9.3.3 Build target: @@//src/main/java/com/google/devtools/build/lib/bazel:BazelServer Build time: Thu Nov 19 17:09:57 2026 (1795108197) Build timestamp: 1795108197 Build timestamp as int: 1795108197'
if ((Get-NextBazelVersion @($oneLineVersion)) -ne '9.3.3') { throw 'Did not read the version from a single-line bazel version output.' }
if ((Get-NextBazelVersion @('OpenJDK warning', 'Build label: 9.3.3', 'Build target: @@//x')) -ne '9.3.3') {
    throw 'Did not read the version from a multi-line bazel version output.'
}
Assert-Failure { Get-NextBazelVersion @('Build target: @@//x') } 'Build label'
$versionRoot = Join-Path $base 'bazel-version'
New-Item -ItemType Directory -Path $versionRoot | Out-Null
[IO.File]::WriteAllText((Join-Path $versionRoot '.bazelversion'), "9.3.3`n")
Assert-NextBazelVersion '9.3.3' $versionRoot
Assert-Failure { Assert-NextBazelVersion '9.4.0' $versionRoot } 'asks for 9.3.3'
$fakeVersion = @(& $st.Fake @($st.Startup) version 2>&1 | ForEach-Object { "$_" })
if ($LASTEXITCODE) { throw "Fake bazel version failed: $($fakeVersion -join ' ')" }
if ((Get-NextBazelVersion $fakeVersion) -ne '9.3.3') { throw 'The fake version output did not parse.' }
$multiVersion = New-FakeBazelFixture (Join-Path $base 'artifact-multiline-version') -VersionLines @(
    'OpenJDK 64-Bit Server VM warning: something',
    'Build label: 9.3.3',
    'Build target: @@//x'
)
$multiLines = @(& $multiVersion.Fake @($multiVersion.Startup) version 2>&1 | ForEach-Object { "$_" })
if ((Get-NextBazelVersion $multiLines) -ne '9.3.3') { throw 'The multi-line fake version output did not parse.' }

# 假 Bazel 和真的一样：在工作区外面跑 info / cquery / build / test 会失败，退出码 2。
$outsideDir = Join-Path $base 'outside'
New-Item -ItemType Directory -Path $outsideDir | Out-Null
Push-Location $outsideDir
try {
    foreach ($command in @(@('info', 'execution_root'), @('cquery', '@x//:y'), @('build', '@x//:y'), @('test', '@x//:y'))) {
        $output = @(& $st.Fake @($st.Startup) @command 2>&1 | ForEach-Object { "$_" })
        if ($LASTEXITCODE -ne 2) { throw "Fake Bazel '$($command[0])' outside a workspace exited $LASTEXITCODE, expected 2." }
        if (-not (($output -join "`n").Contains('must be invoked from within a workspace'))) {
            throw "Fake Bazel '$($command[0])' did not print the workspace error: $($output -join ' ')"
        }
    }
} finally {
    Pop-Location
}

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
$dependencyLine = @($dryLines | Where-Object { $_ -match '\bcquery\b.*--output=starlark' })[0]
if (-not $dependencyLine -or -not $dependencyLine.Contains("deps($target)")) {
    throw 'Dry run did not print the configured dependency query.'
}
$cqueryLine = @($dryLines | Where-Object { $_ -match '\bcquery\b.*--output=files' })[0]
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
if (-not $dry.Contains('schema 2')) { throw 'Dry run does not mention manifest schema 2.' }
foreach ($name in 'qemu', 'gfxstream') {
    if (-not $dry.Contains("upstream $name")) { throw "Dry run does not print the upstream $name commit command." }
}
$slirpDeclared = [bool]@(Get-NextSeriesGroups -SeriesFile $SeriesFile | Where-Object { $_.repo -ceq 'third_party/libslirp' }).Count
if ($dry.Contains('upstream libslirp') -ne $slirpDeclared) { throw "Dry run and series.json disagree on libslirp (declared: $slirpDeclared)." }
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

# 磁盘看门狗用的假 Bazel：记录每次调用，可以让某类命令挂住不退。
# 启动参数里不要带冒号：经 pwsh -File 传参时 PowerShell 会把 -name:value 拆开（测试里用不到真的 output_base）。
function New-PhaseBazelFixture {
    param([string]$Root, [string]$HangCommand)
    New-Item -ItemType Directory -Path $Root, (Join-Path $Root 'logs') -Force | Out-Null
    $fake = Join-Path $Root 'fake-bazel.ps1'
    $hang = if ($HangCommand) { $HangCommand } else { '' }
    [IO.File]::WriteAllText($fake, @"
param([Parameter(ValueFromRemainingArguments)][string[]]`$Arguments)
Add-Content -LiteralPath (Join-Path `$PSScriptRoot 'calls.txt') -Value (`$Arguments -join ' ')
[IO.File]::WriteAllText((Join-Path `$PSScriptRoot 'client.pid'), "`$PID")
if ('$hang' -and (`$Arguments -contains '$hang')) { Start-Sleep -Seconds 300 }
exit 0
"@)
    return [pscustomobject]@{
        Root = $Root
        Fake = $fake
        Calls = Join-Path $Root 'calls.txt'
        ClientPid = Join-Path $Root 'client.pid'
        LogDir = Join-Path $Root 'logs'
        OutputBase = Join-Path $Root 'output-base'
    }
}

# 一个睡着的 pwsh，测试结束时由测试自己清理。刚启动的进程一时还读不到程序路径，等读得到再交出去：
# 真的服务端被结束时早就起好了。
function Start-SleepingTestProcess([string]$Root) {
    New-Item -ItemType Directory -Path $Root -Force | Out-Null
    $scriptPath = Join-Path $Root ('sleep-' + [guid]::NewGuid().ToString('N') + '.ps1')
    [IO.File]::WriteAllText($scriptPath, "Start-Sleep -Seconds 300`n")
    $process = Start-Process -FilePath $pwsh -ArgumentList @('-NoProfile', '-File', $scriptPath) -PassThru -WindowStyle Hidden
    $path = $null
    for ($i = 0; $i -lt 600 -and -not $path; $i++) {
        if ($i) { Start-Sleep -Milliseconds 50 }
        try { $path = (Get-Process -Id $process.Id).Path } catch { $path = $null }
    }
    if (-not $path) { throw "The sleeping test process $($process.Id) did not come up." }
    return $process
}

# 假的服务端：一个睡着的 pwsh，PID 和启动时间写进 server.pid.txt / server.starttime，
# 和真实 Bazel 的 output_base\server\ 一样。
function Start-FakeBazelServer([string]$Root) {
    $process = Start-SleepingTestProcess $Root
    $serverDir = Join-Path $Root 'output-base\server'
    New-Item -ItemType Directory -Path $serverDir -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $serverDir 'server.pid.txt'), "$($process.Id)")
    [IO.File]::WriteAllText((Join-Path $serverDir 'server.starttime'), "$(Get-NextProcessStartTime $process)")
    return $process
}

$script:DiskCheckIntervalSeconds = 1
$script:ServerKillGraceSeconds = 1

# 1. 看门狗触发：挂住的客户端被结束，服务端也被结束，后面的阶段一个都没起。
# 客户端起来、记下自己的编号以后磁盘才变低（下面几例相同）：机器再忙，也不会在它起来之前就把它结束。
$hang = New-PhaseBazelFixture (Join-Path $base 'watchdog-hang') -HangCommand 'build'
$server = Start-FakeBazelServer $hang.Root
$script:DiskFreeGBProvider = {
    param([string]$DriveRoot)
    if (Test-Path -LiteralPath $hang.ClientPid) { return 1.0 }
    return 100.0
}
try {
    $stopwatch = [Diagnostics.Stopwatch]::StartNew()
    Assert-Failure {
        Invoke-NextBazelPhases -BazelProgram $hang.Fake -StartupArguments @('--fake_startup') `
            -Phases (Get-NextBuildPhases @('--config=aosp') $target) `
            -TestArguments (Get-NextTestArguments @('--config=aosp')) `
            -LogDir $hang.LogDir -WorkingDirectory $hang.Root -DriveRoot 'C:\' -MinFreeGB 60 `
            -OutputBase $hang.OutputBase -UserRoot $PSHOME -Durations ([ordered]@{})
    } 'disk watchdog'
    $stopwatch.Stop()
    if ($stopwatch.Elapsed.TotalSeconds -gt 30) { throw "The watchdog took $($stopwatch.Elapsed.TotalSeconds) s to stop the build." }
} finally {
    if (-not $server.HasExited) { Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue }
}
$calls = @(Get-Content -LiteralPath $hang.Calls)
if ($calls.Count -ne 1 -or $calls[0] -notmatch 'build') { throw "The watchdog started later phases: $($calls -join ' / ')" }
$clientPid = [int](Get-Content -LiteralPath $hang.ClientPid -Raw)
if (Get-Process -Id $clientPid -ErrorAction SilentlyContinue) { throw 'The Bazel client was not stopped.' }
if (Get-Process -Id $server.Id -ErrorAction SilentlyContinue) { throw 'The Bazel server was not stopped.' }
$markers = @(Get-ChildItem -LiteralPath $hang.LogDir -Filter 'DISK-LOW.*.txt')
if ($markers.Count -ne 1) { throw "Expected one run marker, found $($markers.Count)." }
$markerText = Get-Content -LiteralPath $markers[0].FullName -Raw
if ($markerText -notmatch '1-analyze' -or $markerText -notmatch 'below -MinFreeGB 60') { throw "The run marker is not clear: $markerText" }
if (Test-Path -LiteralPath (Join-Path $hang.LogDir 'DISK-LOW.txt')) { throw 'The run marker is still the fixed DISK-LOW.txt.' }

# 2. 沿用同一个输出目录：上一轮的标记还在，这一轮正常成功，旧标记原样保留。
$reuse = New-PhaseBazelFixture (Join-Path $base 'watchdog-reuse')
New-Item -ItemType Directory -Path $reuse.LogDir -Force | Out-Null
$oldFixed = Join-Path $reuse.LogDir 'DISK-LOW.txt'
$oldRun = Join-Path $reuse.LogDir 'DISK-LOW.20000101-000000-1-deadbeef.txt'
[IO.File]::WriteAllText($oldFixed, 'old run: disk was low')
[IO.File]::WriteAllText($oldRun, 'old run: disk was low')
$script:DiskFreeGBProvider = { param([string]$DriveRoot) return 100.0 }
$durations = [ordered]@{}
Invoke-NextBazelPhases -BazelProgram $reuse.Fake -StartupArguments @('--fake_startup') `
    -Phases (Get-NextBuildPhases @('--config=aosp') $target) -TestArguments (Get-NextTestArguments @('--config=aosp')) `
    -LogDir $reuse.LogDir -WorkingDirectory $reuse.Root -DriveRoot 'C:\' -MinFreeGB 60 `
    -OutputBase $reuse.OutputBase -UserRoot $PSHOME -Durations $durations
if (-not (Test-Path -LiteralPath $oldFixed) -or -not (Test-Path -LiteralPath $oldRun)) { throw 'The old markers were removed.' }
$newMarkers = @(Get-ChildItem -LiteralPath $reuse.LogDir -Filter 'DISK-LOW.*.txt' | Where-Object { $_.FullName -ne $oldRun })
if ($newMarkers.Count) { throw "A successful run left a stop marker: $($newMarkers.Name -join ', ')" }
$calls = @(Get-Content -LiteralPath $reuse.Calls)
if ($calls.Count -ne 5) { throw "Expected four build phases and one test run, got $($calls.Count)." }
if (-not (Test-Path -LiteralPath (Join-Path $reuse.LogDir '5-tests.log'))) { throw 'The tests log was not written.' }
if ($durations.Keys.Count -ne 5) { throw "Expected five durations, got $($durations.Keys -join ', ')." }

# 3. 看门狗没触发：行为和原来一样，每个阶段和单测都有日志和用时。
$normal = New-PhaseBazelFixture (Join-Path $base 'watchdog-normal')
$durations = [ordered]@{}
Invoke-NextBazelPhases -BazelProgram $normal.Fake -StartupArguments @('--fake_startup') `
    -Phases (Get-NextBuildPhases @('--config=aosp') $target) -TestArguments (Get-NextTestArguments @('--config=aosp')) `
    -LogDir $normal.LogDir -WorkingDirectory $normal.Root -DriveRoot 'C:\' -MinFreeGB 60 `
    -OutputBase $normal.OutputBase -UserRoot $PSHOME -Durations $durations
$calls = @(Get-Content -LiteralPath $normal.Calls)
if ($calls.Count -ne 5) { throw "Expected five Bazel calls, got $($calls.Count)." }
foreach ($label in '1-analyze', '2-gen', '3-whpx-check', '4-release', '5-tests') {
    if (-not (Test-Path -LiteralPath (Join-Path $normal.LogDir "$label.log") -PathType Leaf)) { throw "Missing log: $label.log" }
}
if (@(Get-ChildItem -LiteralPath $normal.LogDir -Filter 'DISK-LOW.*.txt').Count) { throw 'A normal run left a stop marker.' }

# 4. 阶段之间变低：第一阶段跑完，第二阶段开始前就停下，不再起它。
$between = New-PhaseBazelFixture (Join-Path $base 'watchdog-between')
# 假 Bazel 一启动就写调用记录，阶段用时则要等客户端退出后才写入。
$betweenDurations = [ordered]@{}
$script:DiskFreeGBProvider = {
    param([string]$DriveRoot)
    if ($betweenDurations.Contains('analyze')) { return 1.0 }
    return 100.0
}
Assert-Failure {
    Invoke-NextBazelPhases -BazelProgram $between.Fake -StartupArguments @('--fake_startup') `
        -Phases (Get-NextBuildPhases @('--config=aosp') $target) -TestArguments (Get-NextTestArguments @('--config=aosp')) `
        -LogDir $between.LogDir -WorkingDirectory $between.Root -DriveRoot 'C:\' -MinFreeGB 60 `
        -OutputBase $between.OutputBase -UserRoot $PSHOME -Durations $betweenDurations
} 'Disk is low at before 2-gen'
$calls = @(Get-Content -LiteralPath $between.Calls)
if ($calls.Count -ne 1) { throw "Phase 2 was started after the disk went low: $($calls -join ' / ')" }

# 5. 同样的失败在脚本入口上是非零退出。
$exitcode = New-PhaseBazelFixture (Join-Path $base 'watchdog-exitcode') -HangCommand 'build'
$wrapper = Join-Path $exitcode.Root 'run-phases.ps1'
$wrapperText = @'
. '@BUILD@'
$script:DiskCheckIntervalSeconds = 1
$script:ServerKillGraceSeconds = 1
$script:DiskFreeGBProvider = {
    param([string]$DriveRoot)
    if (Test-Path -LiteralPath '@ROOT@\client.pid') { return 1.0 }
    return 100.0
}
Invoke-NextBazelPhases -BazelProgram '@FAKE@' -StartupArguments @('--fake_startup') `
    -Phases (Get-NextBuildPhases @('--config=aosp') '@TARGET@') -TestArguments (Get-NextTestArguments @('--config=aosp')) `
    -LogDir '@LOGDIR@' -WorkingDirectory '@ROOT@' -DriveRoot 'C:\' -MinFreeGB 60 `
    -OutputBase '@OUTPUTBASE@' -UserRoot $PSHOME -Durations ([ordered]@{})
'@
$wrapperText = $wrapperText.Replace('@BUILD@', $buildScript)
$wrapperText = $wrapperText.Replace('@FAKE@', $exitcode.Fake)
$wrapperText = $wrapperText.Replace('@TARGET@', $target)
$wrapperText = $wrapperText.Replace('@LOGDIR@', $exitcode.LogDir)
$wrapperText = $wrapperText.Replace('@ROOT@', $exitcode.Root)
$wrapperText = $wrapperText.Replace('@OUTPUTBASE@', $exitcode.OutputBase)
[IO.File]::WriteAllText($wrapper, $wrapperText)
$wrapped = & $pwsh -NoProfile -File $wrapper 2>&1 | Out-String
if ($LASTEXITCODE -eq 0) { throw "The watchdog failure exited zero: $wrapped" }
$calls = @(Get-Content -LiteralPath $exitcode.Calls)
if ($calls.Count -ne 1) { throw "The watchdog failure started later phases: $($calls -join ' / ')" }

# 6. 标记文件写不进去：内存里的原因照样让本轮停下，客户端和服务端被结束，后面的阶段不起。
$markerFail = New-PhaseBazelFixture (Join-Path $base 'watchdog-marker-fail') -HangCommand 'build'
$server = Start-FakeBazelServer $markerFail.Root
$defaultMarkerWriter = $script:StopMarkerWriter
$script:DiskFreeGBProvider = {
    param([string]$DriveRoot)
    if (Test-Path -LiteralPath $markerFail.ClientPid) { return 1.0 }
    return 100.0
}
$script:StopMarkerWriter = { param([string]$Path, [string]$Text) throw 'The disk is full' }
try {
    Assert-Failure {
        Invoke-NextBazelPhases -BazelProgram $markerFail.Fake -StartupArguments @('--fake_startup') `
            -Phases (Get-NextBuildPhases @('--config=aosp') $target) `
            -TestArguments (Get-NextTestArguments @('--config=aosp')) `
            -LogDir $markerFail.LogDir -WorkingDirectory $markerFail.Root -DriveRoot 'C:\' -MinFreeGB 60 `
            -OutputBase $markerFail.OutputBase -UserRoot $PSHOME -Durations ([ordered]@{})
    } 'below -MinFreeGB 60'
} finally {
    $script:StopMarkerWriter = $defaultMarkerWriter
    if (-not $server.HasExited) { Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue }
}
$calls = @(Get-Content -LiteralPath $markerFail.Calls)
if ($calls.Count -ne 1 -or $calls[0] -notmatch 'build') { throw "The watchdog started later phases after the marker write failed: $($calls -join ' / ')" }
$clientPid = [int](Get-Content -LiteralPath $markerFail.ClientPid -Raw)
if (Get-Process -Id $clientPid -ErrorAction SilentlyContinue) { throw 'The Bazel client was not stopped when the marker write failed.' }
if (Get-Process -Id $server.Id -ErrorAction SilentlyContinue) { throw 'The Bazel server was not stopped when the marker write failed.' }
if (-not $script:NextServerStopped) { throw 'The run did not record that the server was stopped, so the final shutdown would still run.' }
if (Test-NextShutdownNeeded) { throw 'The final shutdown would still run after the watchdog stopped the server.' }
if (@(Get-ChildItem -LiteralPath $markerFail.LogDir -Filter 'DISK-LOW.*.txt').Count) { throw 'The failed marker writer still left a marker file.' }
$script:NextStopReason = $null
$script:NextServerStopped = $false

# 7. 标记写失败时，经脚本入口运行仍然非零退出，报错里有磁盘原因。
$exitFail = New-PhaseBazelFixture (Join-Path $base 'watchdog-marker-fail-exit') -HangCommand 'build'
$wrapper = Join-Path $exitFail.Root 'run-phases.ps1'
$wrapperText = @'
. '@BUILD@'
$script:DiskCheckIntervalSeconds = 1
$script:ServerKillGraceSeconds = 1
$script:DiskFreeGBProvider = {
    param([string]$DriveRoot)
    if (Test-Path -LiteralPath '@ROOT@\client.pid') { return 1.0 }
    return 100.0
}
$script:StopMarkerWriter = { param([string]$Path, [string]$Text) throw 'The disk is full' }
Invoke-NextBazelPhases -BazelProgram '@FAKE@' -StartupArguments @('--fake_startup') `
    -Phases (Get-NextBuildPhases @('--config=aosp') '@TARGET@') -TestArguments (Get-NextTestArguments @('--config=aosp')) `
    -LogDir '@LOGDIR@' -WorkingDirectory '@ROOT@' -DriveRoot 'C:\' -MinFreeGB 60 `
    -OutputBase '@OUTPUTBASE@' -UserRoot $PSHOME -Durations ([ordered]@{})
'@
$wrapperText = $wrapperText.Replace('@BUILD@', $buildScript)
$wrapperText = $wrapperText.Replace('@FAKE@', $exitFail.Fake)
$wrapperText = $wrapperText.Replace('@TARGET@', $target)
$wrapperText = $wrapperText.Replace('@LOGDIR@', $exitFail.LogDir)
$wrapperText = $wrapperText.Replace('@ROOT@', $exitFail.Root)
$wrapperText = $wrapperText.Replace('@OUTPUTBASE@', $exitFail.OutputBase)
[IO.File]::WriteAllText($wrapper, $wrapperText)
$wrapped = & $pwsh -NoProfile -File $wrapper 2>&1 | Out-String
if ($LASTEXITCODE -eq 0) { throw "The watchdog failure exited zero: $wrapped" }
if (-not ($wrapped -match 'below -MinFreeGB 60')) { throw "The error does not mention the disk reason: $wrapped" }
$calls = @(Get-Content -LiteralPath $exitFail.Calls)
if ($calls.Count -ne 1) { throw "The watchdog failure started later phases: $($calls -join ' / ')" }
$clientPid = [int](Get-Content -LiteralPath $exitFail.ClientPid -Raw)
if (Get-Process -Id $clientPid -ErrorAction SilentlyContinue) { throw 'The Bazel client was not stopped when the marker write failed at the entry point.' }

# 8. 服务端身份相符：记录里的 PID、可执行文件和启动时间都对得上，照常结束。
$matchRoot = Join-Path $base 'server-match'
$match = Start-FakeBazelServer $matchRoot
try {
    $result = Stop-NextBazelServer -OutputBase (Join-Path $matchRoot 'output-base') -UserRoot $PSHOME
    if ($result.Outcome -ne 'stopped' -or -not $result.Gone) { throw "The matching server was not stopped: $($result | ConvertTo-Json -Compress)" }
    if (Get-Process -Id $match.Id -ErrorAction SilentlyContinue) { throw 'The matching server is still running.' }
} finally {
    if (-not $match.HasExited) { Stop-Process -Id $match.Id -Force -ErrorAction SilentlyContinue }
}

# 9. 身份不符：启动时间对，但可执行文件不在本次用户根下，不碰它。
$mismatchRoot = Join-Path $base 'server-mismatch'
$other = Start-SleepingTestProcess $mismatchRoot
try {
    $serverDir = Join-Path $mismatchRoot 'output-base\server'
    New-Item -ItemType Directory -Path $serverDir -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $serverDir 'server.pid.txt'), "$($other.Id)")
    [IO.File]::WriteAllText((Join-Path $serverDir 'server.starttime'), "$(Get-NextProcessStartTime $other)")
    $result = Stop-NextBazelServer -OutputBase (Join-Path $mismatchRoot 'output-base') -UserRoot (Join-Path $mismatchRoot 'not-the-user-root')
    if ($result.Gone) { throw 'An unrelated process was reported as a stopped server.' }
    if ($result.Message -notmatch 'cannot be confirmed') { throw "The mismatch was not explained: $($result.Message)" }
    if (-not (Get-Process -Id $other.Id -ErrorAction SilentlyContinue)) { throw 'An unrelated process was killed.' }
} finally {
    if (-not $other.HasExited) { Stop-Process -Id $other.Id -Force -ErrorAction SilentlyContinue }
}

# 10. 启动时间对不上：即使可执行文件在用户根下，也不碰。
$staleRoot = Join-Path $base 'server-stale'
$stale = Start-FakeBazelServer $staleRoot
try {
    $startFile = Join-Path $staleRoot 'output-base\server\server.starttime'
    $recorded = [long](Get-Content -LiteralPath $startFile -Raw)
    [IO.File]::WriteAllText($startFile, "$($recorded + 1)")
    $result = Stop-NextBazelServer -OutputBase (Join-Path $staleRoot 'output-base') -UserRoot $PSHOME
    if ($result.Gone) { throw 'A process with a mismatched start time was reported as a stopped server.' }
    if (-not (Get-Process -Id $stale.Id -ErrorAction SilentlyContinue)) { throw 'A process with a mismatched start time was killed.' }
} finally {
    if (-not $stale.HasExited) { Stop-Process -Id $stale.Id -Force -ErrorAction SilentlyContinue }
}

# 11. 读不到启动时间记录：不碰。
$noStartRoot = Join-Path $base 'server-no-starttime'
$noStart = Start-FakeBazelServer $noStartRoot
try {
    Remove-Item -LiteralPath (Join-Path $noStartRoot 'output-base\server\server.starttime')
    $result = Stop-NextBazelServer -OutputBase (Join-Path $noStartRoot 'output-base') -UserRoot $PSHOME
    if ($result.Gone) { throw 'A server without a start time record was reported as stopped.' }
    if (-not (Get-Process -Id $noStart.Id -ErrorAction SilentlyContinue)) { throw 'A server without a start time record was killed.' }
} finally {
    if (-not $noStart.HasExited) { Stop-Process -Id $noStart.Id -Force -ErrorAction SilentlyContinue }
}

'Build-next checks passed.'
