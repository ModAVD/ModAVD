#requires -Version 7.2
[CmdletBinding()]
param(
    # emu-main-next 源码树的根（repo 检出的目录）
    [string]$SourceRoot,
    # Bazel 可执行文件（也可以给 PATH 里的命令名）
    [string]$Bazel,
    # 输出根：Bazel 的用户根、输出、临时目录、日志、成品都放在它下面。路径要尽量短。
    [string]$OutputRoot,
    # 可选：DISM 开发文件所在的覆盖仓库目录。不给就不加 dism_adk 覆盖（ADK 装在上游默认位置时）。
    [string]$Dism,
    # 可选：Git 自带的 bash.exe。不给就从 git.exe 的位置推，不用 PATH 里可能是 WSL 的 bash。
    [string]$BashPath,
    # 并行度（同时给 --jobs 和 --local_resources=cpu）。0 表示自动，取核数的一半。
    [int]$Jobs = 0,
    # 输出盘至少留多少 GB 可用空间
    [int]$MinFreeGB = 60,
    # 只编原版，不回放补丁；要求每个有补丁的仓库都在基准提交上
    [switch]$StockOnly,
    # 不跑上游单测
    [switch]$SkipTests,
    # 只打印每一步要执行的命令，不检查源码树、不执行
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
[Console]::OutputEncoding = [Text.Encoding]::UTF8
if ($Jobs -le 0) { $Jobs = [Math]::Max(1, [Math]::Floor([Environment]::ProcessorCount / 2)) }

$RepoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\..')).Path
$SeriesFile = Join-Path $RepoRoot 'patches\series.json'
$PatchesRoot = Join-Path $RepoRoot 'patches'
$ZipName = 'sdk-repo-windows-emulator-developer.zip'
$UpstreamTests = @(
    '@goldfish//emulator/libs/hardware_config:memory_config_test'
    '@goldfish//emulator/launcher/launch_qemu:memory_device_test'
    '@goldfish//emulator/launcher/launch_qemu:disk_drive_test'
    '@goldfish//emulator/launcher:gpu_selection_test'
    '@goldfish//emulator/libs/discovery:emulator_advertisement_test'
    '@goldfish//emulator/plugin/netsim/grpc_transport:startup_chip_test'
)

function Get-InputPath([string]$Path) {
    $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path)
}

function Test-PathInside([string]$Path, [string]$Root) {
    $p = [IO.Path]::GetFullPath($Path).TrimEnd('\', '/')
    $r = [IO.Path]::GetFullPath($Root).TrimEnd('\', '/')
    return ($p.Equals($r, [StringComparison]::OrdinalIgnoreCase) -or
        $p.StartsWith($r + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase))
}

function Format-Argument([string]$Value) {
    if ($Value -match '[\s''"]') { return "'" + ($Value -replace "'", "''") + "'" }
    return $Value
}

function Format-Command([string]$Program, [string[]]$Arguments) {
    $parts = @($Program) + @($Arguments | Where-Object { $null -ne $_ } | ForEach-Object { Format-Argument $_ })
    return ($parts -join ' ')
}

# 所有 git 调用都关掉换行转换，和 AOSP 检出要求的 core.autocrlf=false 一致。
function Invoke-Git {
    param(
        [Parameter(Mandatory)][string]$Repository,
        [Parameter(ValueFromRemainingArguments)][string[]]$Arguments
    )
    $full = @('-c', 'core.autocrlf=false', '-c', 'core.longpaths=true', '-C', $Repository) + $Arguments
    $lines = & git @full 2>&1
    $code = $LASTEXITCODE
    $text = (@($lines) | ForEach-Object { "$_" }) -join "`n"
    if ($code -ne 0) {
        throw "git $($Arguments -join ' ') failed in ${Repository} (exit $code):`n$text"
    }
    return $text
}

function Get-NextSeriesGroups {
    [CmdletBinding()]
    param([Parameter(Mandatory)][string]$SeriesFile)
    if (-not (Test-Path -LiteralPath $SeriesFile -PathType Leaf)) { throw "series.json not found: $SeriesFile" }
    $all = Get-Content -LiteralPath $SeriesFile -Raw | ConvertFrom-Json
    $groups = @($all | Where-Object { $_.dir -match '^next/' })
    foreach ($s in $groups) {
        foreach ($key in 'dir', 'repo', 'base', 'tree', 'count') {
            if (-not $s.PSObject.Properties[$key]) { throw "series.json entry $($s.dir) is missing '$key'" }
        }
        if ($s.dir -match '[:\\]' -or $s.dir -match '\.\.') { throw "Unsafe series directory: $($s.dir)" }
        if ($s.repo -notmatch '^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)+$') { throw "Invalid repo in series.json: $($s.repo)" }
        if ($s.base -notmatch '^[0-9a-f]{40}$' -or $s.tree -notmatch '^[0-9a-f]{40}$') {
            throw "series.json entry $($s.dir) needs 40-hex base and tree"
        }
        if ([int]$s.count -lt 1) { throw "series.json entry $($s.dir) has no patches" }
    }
    return $groups
}

function Resolve-Program([string]$Value) {
    if (Test-Path -LiteralPath $Value -PathType Leaf) { return (Resolve-Path -LiteralPath $Value).Path }
    $command = Get-Command $Value -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($command) { return $command.Source }
    throw "Program not found: $Value"
}

function Find-GitBash([string]$Explicit) {
    if ($Explicit) {
        if (-not (Test-Path -LiteralPath $Explicit -PathType Leaf)) { throw "bash not found: $Explicit" }
        return (Resolve-Path -LiteralPath $Explicit).Path
    }
    $git = Get-Command git -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $git) { throw 'git is not on PATH; pass -BashPath with Git''s bash.exe' }
    # <Git>\cmd\git.exe -> <Git>；也兼容 <Git>\bin\git.exe
    $root = Split-Path (Split-Path $git.Source -Parent) -Parent
    foreach ($candidate in @((Join-Path $root 'bin\bash.exe'), (Join-Path $root 'usr\bin\bash.exe'))) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
    }
    throw "Git's bash was not found under ${root}; pass -BashPath with bash.exe"
}

# 回放 next/ 各组补丁。每一组都要么在基准提交上（新开分支回放），要么已经是回放后的树；
# 其它情况一律停下，不动工作区。返回每组的结果，供清单使用。
function Invoke-PatchReplay {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$SourceRoot,
        [Parameter(Mandatory)][string]$SeriesFile,
        [Parameter(Mandatory)][string]$PatchesRoot,
        [switch]$StockOnly,
        [switch]$DryRun
    )
    $groups = @(Get-NextSeriesGroups -SeriesFile $SeriesFile)
    $results = [Collections.Generic.List[object]]::new()
    foreach ($s in $groups) {
        $repo = Join-Path $SourceRoot ($s.repo -replace '/', [IO.Path]::DirectorySeparatorChar)
        $patchDir = Join-Path $PatchesRoot ($s.dir -replace '/', [IO.Path]::DirectorySeparatorChar)
        $branch = 'modavd-next-' + (($s.dir -replace '^next/', '') -replace '[/\\]', '-')
        if ($DryRun) {
            Write-Host "  [$($s.dir)] $repo"
            Write-Host "    git -C '$repo' status --porcelain"
            if ($StockOnly) {
                Write-Host "    git -C '$repo' rev-parse HEAD   # 必须是 $($s.base)"
            } else {
                Write-Host "    git -C '$repo' rev-parse HEAD; git -C '$repo' rev-parse 'HEAD^{tree}'"
                Write-Host "    git -C '$repo' checkout -b '$branch'   # HEAD 在基准上时"
                Write-Host "    git -C '$repo' am --keep-cr '$patchDir'\*.patch"
                Write-Host "    git -C '$repo' rev-parse 'HEAD^{tree}'   # 必须是 $($s.tree)"
            }
            continue
        }

        if (-not (Test-Path -LiteralPath $repo -PathType Container)) {
            throw "Source repository is missing: $repo (series $($s.dir))"
        }
        $dirty = (Invoke-Git $repo status --porcelain)
        if ($dirty.Trim()) {
            throw "Working tree is not clean in ${repo}; commit or stash the changes first:`n$dirty"
        }
        $head = (Invoke-Git $repo rev-parse HEAD).Trim()
        $tree = (Invoke-Git $repo rev-parse 'HEAD^{tree}').Trim()

        if ($StockOnly) {
            if ($head -ne $s.base) {
                throw "Stock-only build needs $repo at base $($s.base), but it is at $head (tree $tree)."
            }
            $results.Add([pscustomobject]@{ Dir = $s.dir; Repo = $s.repo; Base = $s.base; Patches = [int]$s.count; Tree = $tree; Replayed = $false })
            Write-Host "  $($s.dir): stock, at $head"
            continue
        }

        if ($head -eq $s.base) {
            if (-not (Test-Path -LiteralPath $patchDir -PathType Container)) { throw "Patch directory not found: $patchDir (series $($s.dir))" }
            $patches = @(Get-ChildItem -LiteralPath $patchDir -Filter '*.patch' -File | Sort-Object Name)
            if ($patches.Count -ne [int]$s.count) {
                throw "Patch count differs for $($s.dir): series.json says $($s.count), $patchDir has $($patches.Count)."
            }
            & git -c core.autocrlf=false -C $repo rev-parse --verify --quiet "refs/heads/$branch" 2>$null | Out-Null
            if ($LASTEXITCODE -eq 0) { throw "Branch $branch already exists in $repo; delete or rename it before replaying." }
            Invoke-Git $repo checkout -b $branch | Out-Null
            foreach ($patch in $patches) {
                try {
                    Invoke-Git $repo am --keep-cr $patch.FullName | Out-Null
                } catch {
                    throw "$_`nPatch replay stopped. Inspect $repo (git am --abort / git am --continue) before retrying."
                }
            }
            $count = [int](Invoke-Git $repo rev-list --count "$($s.base)..HEAD")
            $tree = (Invoke-Git $repo rev-parse 'HEAD^{tree}').Trim()
            if ($count -ne [int]$s.count -or $tree -ne $s.tree) {
                throw "Replayed tree differs for $($s.dir): expected tree $($s.tree) after $($s.count) patches, got $tree after $count."
            }
            $head = (Invoke-Git $repo rev-parse HEAD).Trim()
            Write-Host "  $($s.dir): replayed $count patches on $branch, HEAD $head, tree $tree"
            $results.Add([pscustomobject]@{ Dir = $s.dir; Repo = $s.repo; Base = $s.base; Patches = [int]$s.count; Tree = $tree; Replayed = $true })
        } elseif ($tree -eq $s.tree) {
            Write-Host "  $($s.dir): already replayed, HEAD $head, tree $tree"
            $results.Add([pscustomobject]@{ Dir = $s.dir; Repo = $s.repo; Base = $s.base; Patches = [int]$s.count; Tree = $tree; Replayed = $true })
        } else {
            $currentBranch = (& git -C $repo branch --show-current) -join ''
            if (-not $currentBranch) { $currentBranch = '(detached)' }
            throw "Repository ${repo} is neither at base $($s.base) nor at the replayed tree $($s.tree): HEAD is $head on $currentBranch (tree $tree)."
        }
    }
    return $results
}

# 从 ZIP 里删掉一个条目，再重开核对：别的条目（名字和大小）一个不少，删掉的确实不在。
function Remove-ZipEntry {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$ZipPath,
        [Parameter(Mandatory)][string]$EntryName
    )
    $normalized = $EntryName -replace '\\', '/'
    $before = [Collections.Generic.List[string]]::new()
    $removed = [Collections.Generic.List[string]]::new()
    $zip = [IO.Compression.ZipFile]::Open($ZipPath, [IO.Compression.ZipArchiveMode]::Update)
    try {
        foreach ($entry in $zip.Entries) { $before.Add("$(($entry.FullName -replace '\\', '/'))|$($entry.Length)") }
        foreach ($entry in @($zip.Entries | Where-Object { ($_.FullName -replace '\\', '/') -eq $normalized })) {
            $removed.Add("$(($entry.FullName -replace '\\', '/'))|$($entry.Length)")
            $entry.Delete()
        }
    } finally {
        $zip.Dispose()
    }
    if ($removed.Count -eq 0) { Write-Warning "The ZIP has no ${normalized}: $ZipPath" }

    $after = [Collections.Generic.List[string]]::new()
    $zip = [IO.Compression.ZipFile]::OpenRead($ZipPath)
    try {
        foreach ($entry in $zip.Entries) { $after.Add("$(($entry.FullName -replace '\\', '/'))|$($entry.Length)") }
    } finally {
        $zip.Dispose()
    }
    foreach ($pair in $removed) {
        if (-not $before.Remove($pair)) { throw "Internal error: $pair was not in the original ZIP listing" }
    }
    if (($after -join "`n") -cne ($before -join "`n")) {
        throw "ZIP entries changed unexpectedly after removing ${normalized}: $ZipPath"
    }
    if (@($after | Where-Object { $_ -like "$normalized|*" }).Count) { throw "${normalized} is still in the ZIP: $ZipPath" }
    return [pscustomobject]@{ Removed = $removed.Count; Entries = $after.Count }
}

function Get-NextStartupArguments([string]$UserRoot, [string]$OutputBase) {
    return @('--nosystem_rc', '--nohome_rc', "--output_user_root=$UserRoot", "--output_base=$OutputBase")
}

function Get-NextCommonArguments([string]$NetsimDir, [string]$DismDir, [int]$Jobs) {
    $common = @('--config=aosp', '--lockfile_mode=error', '--symlink_prefix=/',
        "--override_repository=goldfish_prebuilts_common+=$($NetsimDir.Replace('\', '/'))")
    if ($DismDir) { $common += "--override_repository=goldfish_build++toolchain+dism_adk=$($DismDir.Replace('\', '/'))" }
    $common += "--jobs=$Jobs", "--local_resources=cpu=$Jobs", '--curses=no', '--color=no', '--show_progress_rate_limit=60'
    return $common
}

# 每一类 Bazel 调用的参数都在这里拼，演练和正式运行共用，避免两边对不上。
# Bazel 的顺序固定：启动参数（调用方加在最前）→ 子命令 → 子命令的参数。
# --version 是启动参数，不能和别的启动参数一起用；取版本用子命令 version。
function Get-NextVersionArguments { return @('version') }

function Get-NextBuildPhases([string[]]$Common, [string]$Target) {
    return @(
        @{ Name = 'analyze'; Label = '1-analyze'; Args = @('build') + $Common + @('--nobuild', $Target) },
        @{ Name = 'gen'; Label = '2-gen'; Args = @('build') + $Common + @('--config=release', '@goldfish//emulator/libs/hardware_config:hw-config-gen', '@mesa3d//:generate_lvp_icd') },
        @{ Name = 'whpxCheck'; Label = '3-whpx-check'; Args = @('build') + $Common + @('--config=release', '@goldfish//emulator/launcher/emulator-check:whpx') },
        @{ Name = 'release'; Label = '4-release'; Args = @('build') + $Common + @('--config=release', $Target) }
    )
}

function Get-NextTestArguments([string[]]$Common) {
    return @('test') + $Common + @('--config=release', '--test_output=errors') + $UpstreamTests
}

# info 也要带和编译同一套配置：bazel-bin 是随配置变化的输出目录，少了 --config 会指到别处。
function Get-NextInfoArguments([string[]]$Common) {
    return @('info') + $Common + @('--config=release', 'bazel-bin')
}

# shutdown 只认启动参数，不认 --config 之类的子命令参数。
function Get-NextShutdownArguments { return @('shutdown') }

# 演练和正式运行共用这一段参数检查。演练只打印，不要求路径存在。
if ($MyInvocation.InvocationName -ne '.') {
    if ($Jobs -lt 1) { throw "-Jobs must be positive: $Jobs" }
    if ($MinFreeGB -lt 1) { throw "-MinFreeGB must be positive: $MinFreeGB" }

    $checkLayout = Join-Path $PSScriptRoot 'check-layout.ps1'
    $stageNetsim = Join-Path $PSScriptRoot 'stage-netsim.ps1'
    $target = '@goldfish//emulator:release'

    if ($DryRun) {
        $sourceDisplay = if ($SourceRoot) { Get-InputPath $SourceRoot } else { '<SourceRoot>' }
        $bazelDisplay = if ($Bazel) { $Bazel } else { '<Bazel>' }
        $outputDisplay = if ($OutputRoot) { Get-InputPath $OutputRoot } else { '<OutputRoot>' }
        $dismDisplay = if ($Dism) { Get-InputPath $Dism } else { $null }
        $bashDisplay = if ($BashPath) {
            $BashPath
        } else {
            try { Find-GitBash } catch { '<Git bash>' }
        }
        $userRootDisplay = Join-Path $outputDisplay 'bazel-user-root'
        $outputBaseDisplay = Join-Path $outputDisplay 'output-base'
        $tempDisplay = Join-Path $outputDisplay 'tmp'
        $logDisplay = Join-Path $outputDisplay 'logs'
        $distDisplay = Join-Path $outputDisplay 'dist'
        $startup = Get-NextStartupArguments $userRootDisplay $outputBaseDisplay
        $common = Get-NextCommonArguments '<NetsimRepo>' $dismDisplay $Jobs

        Write-Host '[1/7] Parameters'
        Write-Host "  SourceRoot  = $sourceDisplay"
        Write-Host "  Bazel       = $bazelDisplay"
        Write-Host "  OutputRoot  = $outputDisplay"
        Write-Host "  Dism        = $(if ($dismDisplay) { $dismDisplay } else { '(none)' })"
        Write-Host "  Jobs        = $Jobs"
        Write-Host "  MinFreeGB   = $MinFreeGB"
        Write-Host "  StockOnly   = $([bool]$StockOnly)"
        Write-Host "  SkipTests   = $([bool]$SkipTests)"

        Write-Host '[2/7] Environment checks'
        Write-Host "  & '$checkLayout' -SourceRoot '$sourceDisplay'"
        Write-Host "  `$env:BAZEL_SH = '$bashDisplay'   # only in this process"
        Write-Host "  require $MinFreeGB GB free on the $outputDisplay drive"

        Write-Host '[3/7] Replay patches'
        Invoke-PatchReplay -SourceRoot $sourceDisplay -SeriesFile $SeriesFile -PatchesRoot $PatchesRoot -StockOnly:$StockOnly -DryRun | Out-Null

        Write-Host '[4/7] Build'
        Write-Host "  & '$stageNetsim' -SourceRoot '$sourceDisplay' -TempRoot '$tempDisplay'"
        Write-Host ('  & ' + (Format-Command $bazelDisplay ($startup + (Get-NextVersionArguments))))
        foreach ($phase in (Get-NextBuildPhases $common $target)) {
            Write-Host ('  & ' + (Format-Command $bazelDisplay ($startup + $phase.Args)) + "  *> '$logDisplay\$($phase.Label).log'")
        }

        Write-Host '[5/7] Tests'
        if ($SkipTests) {
            Write-Host '  skipped (-SkipTests)'
        } else {
            Write-Host ('  & ' + (Format-Command $bazelDisplay ($startup + (Get-NextTestArguments $common))) + "  *> '$logDisplay\5-tests.log'")
        }

        Write-Host '[6/7] Package'
        Write-Host ('  & ' + (Format-Command $bazelDisplay ($startup + (Get-NextInfoArguments $common))))
        Write-Host "  find '$ZipName' under bazel-bin"
        Write-Host "  copy it to '$distDisplay\$ZipName'"
        Write-Host "  remove 'bin\android.exe' from the copy and verify the other entries"
        Write-Host "  write '$distDisplay\build-next-manifest.json' (base, groups, tree, size, SHA-256, durations, Bazel version)"

        Write-Host '[7/7] Finish'
        Write-Host ('  & ' + (Format-Command $bazelDisplay ($startup + (Get-NextShutdownArguments))))
        Write-Host 'Dry run only; nothing was executed.'
        return
    }

    if (-not $SourceRoot) { throw 'Pass -SourceRoot (the emu-main-next checkout).' }
    if (-not $Bazel) { throw 'Pass -Bazel (the Bazel executable).' }
    if (-not $OutputRoot) { throw 'Pass -OutputRoot (a short directory for all outputs).' }

    $source = Get-InputPath $SourceRoot
    $output = Get-InputPath $OutputRoot
    if (-not (Test-Path -LiteralPath $source -PathType Container)) { throw "Source tree not found: $source" }
    $dism = if ($Dism) { Get-InputPath $Dism } else { $null }

    if ($dism) {
        if (-not (Test-Path -LiteralPath $dism -PathType Container)) { throw "DISM directory not found: $dism" }
        if (-not (Test-Path -LiteralPath (Join-Path $dism 'BUILD.bazel') -PathType Leaf)) {
            throw "DISM override directory needs BUILD.bazel: $dism (see tools/build/next/README.md)"
        }
        foreach ($relative in 'Include\dismapi.h', 'Lib\amd64\dismapi.lib') {
            if (-not (Test-Path -LiteralPath (Join-Path $dism $relative) -PathType Leaf)) {
                throw "DISM override directory is missing ${relative}: $dism (see tools/build/next/README.md)"
            }
        }
    }
    if (Test-PathInside $output $source) { throw "OutputRoot must be outside SourceRoot: $output" }

    $bazelUserRoot = Join-Path $output 'bazel-user-root'
    $bazelOutputBase = Join-Path $output 'output-base'
    $tempDir = Join-Path $output 'tmp'
    $logDir = Join-Path $output 'logs'
    $distDir = Join-Path $output 'dist'
    $startupArgs = Get-NextStartupArguments $bazelUserRoot $bazelOutputBase

    Write-Host '=== Check the source layout'
    $layout = & $checkLayout -SourceRoot $source
    Write-Host "  Bazel $($layout.Bazel), $($layout.Links) links, $($layout.Patches) patches, $($layout.Overlays) overlays"

    $bash = Find-GitBash $BashPath
    $bazelProgram = Resolve-Program $Bazel

    $driveRoot = [IO.Path]::GetPathRoot($output)
    if (-not (Test-Path -LiteralPath $driveRoot)) { throw "Output drive does not exist: $driveRoot" }
    $drive = [IO.DriveInfo]::new($driveRoot)
    if ($drive.AvailableFreeSpace -lt $MinFreeGB * 1GB) {
        throw "$driveRoot needs at least $MinFreeGB GB free (-MinFreeGB), now $([int]($drive.AvailableFreeSpace / 1GB)) GB."
    }
    if ($output.Length -gt 60) {
        Write-Warning "OutputRoot is $($output.Length) characters long: $output. Keep it short; Bazel's generated Python programs can fail to find the interpreter on long Windows paths."
    }

    New-Item -ItemType Directory -Path $bazelUserRoot, $bazelOutputBase, $tempDir, $logDir, $distDir -Force | Out-Null

    Write-Host '=== Replay patches'
    $groups = @(Invoke-PatchReplay -SourceRoot $source -SeriesFile $SeriesFile -PatchesRoot $PatchesRoot -StockOnly:$StockOnly)

    $oldEnv = @{
        BAZEL_SH = $env:BAZEL_SH
        TEMP = $env:TEMP
        TMP = $env:TMP
        TMPDIR = $env:TMPDIR
    }
    $durations = [ordered]@{}
    $bazelVersion = $null
    $watchdog = $null
    $artifactPath = $null
    $artifactHash = $null
    $artifactSize = $null

    try {
        $env:BAZEL_SH = $bash
        $env:TEMP = $tempDir
        $env:TMP = $tempDir
        $env:TMPDIR = $tempDir

        Write-Host '=== Stage the netsim protocol'
        $netsim = & $stageNetsim -SourceRoot $source -TempRoot $tempDir
        if (-not $netsim -or -not (Test-Path -LiteralPath $netsim -PathType Container)) {
            throw "stage-netsim.ps1 did not return a directory: $netsim"
        }
        $netsim = (Resolve-Path -LiteralPath $netsim).Path
        $commonArgs = Get-NextCommonArguments $netsim $dism $Jobs

        $versionLines = @(& $bazelProgram @startupArgs @(Get-NextVersionArguments) 2>&1 | ForEach-Object { "$_" })
        if ($LASTEXITCODE -ne 0) { throw "bazel version failed: $($versionLines -join ' ')" }
        $bazelVersion = ($versionLines -join ' ').Trim()

        # 磁盘看门狗：编译和单测期间每 60 秒看一下输出盘，低于下限就让 Bazel 服务停下。
        $watchdog = Start-Job -ArgumentList $bazelProgram, $bazelUserRoot, $bazelOutputBase, $MinFreeGB, $logDir, $driveRoot -ScriptBlock {
            param($bazel, $userRoot, $outputBase, $min, $logDir, $drive)
            $startup = @('--nosystem_rc', '--nohome_rc', "--output_user_root=$userRoot", "--output_base=$outputBase")
            while ($true) {
                Start-Sleep -Seconds 60
                $free = ([IO.DriveInfo]::new($drive)).AvailableFreeSpace / 1GB
                if ($free -lt $min) {
                    "Disk $drive has $([math]::Round($free, 1)) GB free, below $min GB; stopping Bazel." |
                        Set-Content -LiteralPath (Join-Path $logDir 'DISK-LOW.txt')
                    & $bazel @startup shutdown *> $null
                    break
                }
            }
        }

        $phases = Get-NextBuildPhases $commonArgs $target

        $bazelBin = $null
        Push-Location $source
        try {
            foreach ($phase in $phases) {
                $log = Join-Path $logDir "$($phase.Label).log"
                Write-Host "=== $($phase.Label) started, $([math]::Round(([IO.DriveInfo]::new($driveRoot)).AvailableFreeSpace / 1GB, 1)) GB free"
                $watch = [Diagnostics.Stopwatch]::StartNew()
                & $bazelProgram @startupArgs @($phase.Args) *> $log
                $code = $LASTEXITCODE
                $watch.Stop()
                $durations[$phase.Name] = [math]::Round($watch.Elapsed.TotalSeconds, 1)
                Write-Host "=== $($phase.Label) finished, exit $code, $([math]::Round($watch.Elapsed.TotalMinutes, 1)) min"
                if ($code -ne 0) {
                    Write-Host "--- tail of $log"
                    Get-Content -LiteralPath $log -Tail 40 | Write-Host
                    throw "Bazel phase $($phase.Label) failed with exit code $code; see $log"
                }
            }

            if ($SkipTests) {
                $durations['tests'] = $null
                Write-Host '=== Tests skipped (-SkipTests)'
            } else {
                $log = Join-Path $logDir '5-tests.log'
                Write-Host '=== Tests started'
                $watch = [Diagnostics.Stopwatch]::StartNew()
                & $bazelProgram @startupArgs @(Get-NextTestArguments $commonArgs) *> $log
                $code = $LASTEXITCODE
                $watch.Stop()
                $durations['tests'] = [math]::Round($watch.Elapsed.TotalSeconds, 1)
                Write-Host "=== Tests finished, exit $code, $([math]::Round($watch.Elapsed.TotalMinutes, 1)) min"
                if ($code -ne 0) {
                    Write-Host "--- tail of $log"
                    Get-Content -LiteralPath $log -Tail 40 | Write-Host
                    throw "Upstream tests failed with exit code $code; see $log"
                }
            }

            $infoLines = @(& $bazelProgram @startupArgs @(Get-NextInfoArguments $commonArgs) 2>&1 | ForEach-Object { "$_" } | Where-Object { $_.Trim() })
            $code = $LASTEXITCODE
            if ($code -ne 0 -or -not $infoLines) { throw "bazel info bazel-bin failed with exit code $code" }
            $bazelBin = $infoLines[-1].Trim()
        } finally {
            Pop-Location
        }

        if (Test-Path -LiteralPath (Join-Path $logDir 'DISK-LOW.txt')) {
            throw "The disk watchdog stopped Bazel: $(Get-Content -LiteralPath (Join-Path $logDir 'DISK-LOW.txt') -Raw)"
        }
        if ($watchdog) {
            Stop-Job $watchdog -ErrorAction SilentlyContinue
            Remove-Job $watchdog -Force -ErrorAction SilentlyContinue
            $watchdog = $null
        }

        Write-Host '=== Package'
        $zip = Get-ChildItem -LiteralPath $bazelBin -Recurse -Filter $ZipName -File |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if (-not $zip) { throw "The build succeeded but $ZipName was not found under $bazelBin" }
        $artifactPath = Join-Path $distDir $ZipName
        Copy-Item -LiteralPath $zip.FullName -Destination $artifactPath -Force
        $zipResult = Remove-ZipEntry -ZipPath $artifactPath -EntryName 'bin\android.exe'
        Write-Host "  removed $($zipResult.Removed) entr$(if ($zipResult.Removed -eq 1) { 'y' } else { 'ies' }), $($zipResult.Entries) entries left"
        $artifactHash = (Get-FileHash -LiteralPath $artifactPath -Algorithm SHA256).Hash.ToLowerInvariant()
        $artifactSize = (Get-Item -LiteralPath $artifactPath).Length

        $sumSeconds = ($durations.Values | Where-Object { $null -ne $_ } | Measure-Object -Sum).Sum
        if ($null -eq $sumSeconds) { $sumSeconds = 0 }
        $totalSeconds = [math]::Round($sumSeconds, 1)
        $manifest = [ordered]@{
            schema = 1
            engine = 'emu-main-next'
            stockOnly = [bool]$StockOnly
            bazelVersion = $bazelVersion
            groups = @($groups | ForEach-Object {
                [ordered]@{ dir = $_.Dir; repo = $_.Repo; base = $_.Base; patches = $_.Patches; tree = $_.Tree; replayed = $_.Replayed }
            })
            artifact = [ordered]@{
                name = $ZipName
                size = $artifactSize
                sha256 = $artifactHash
                removedEntries = @('bin/android.exe')
            }
            durationsSeconds = $durations
            totalSeconds = $totalSeconds
        }
        $manifestPath = Join-Path $distDir 'build-next-manifest.json'
        [IO.File]::WriteAllText($manifestPath, (($manifest | ConvertTo-Json -Depth 6) + "`n"), [Text.UTF8Encoding]::new($false))

        Write-Host '=== Summary'
        foreach ($group in $groups) {
            Write-Host "  $($group.Dir): base $($group.Base), $($group.Patches) patches, tree $($group.Tree), replayed $($group.Replayed)"
        }
        Write-Host "  Bazel: $bazelVersion"
        foreach ($key in $durations.Keys) {
            $value = if ($null -eq $durations[$key]) { 'skipped' } else { "$($durations[$key]) s" }
            Write-Host "  ${key}: $value"
        }
        Write-Host "  Artifact: $artifactPath"
        Write-Host "  Size: $artifactSize bytes"
        Write-Host "  SHA-256: $artifactHash"
        Write-Host "  Manifest: $manifestPath"
        Write-Host "  Disk free: $([math]::Round(([IO.DriveInfo]::new($driveRoot)).AvailableFreeSpace / 1GB, 1)) GB"
    } finally {
        if ($watchdog) {
            Stop-Job $watchdog -ErrorAction SilentlyContinue
            Remove-Job $watchdog -Force -ErrorAction SilentlyContinue
        }
        foreach ($key in $oldEnv.Keys) {
            if ($null -eq $oldEnv[$key]) { Remove-Item -Path "Env:$key" -ErrorAction SilentlyContinue }
            else { Set-Item -Path "Env:$key" -Value $oldEnv[$key] }
        }
        & $bazelProgram @startupArgs @(Get-NextShutdownArguments) *> $null
    }
}
