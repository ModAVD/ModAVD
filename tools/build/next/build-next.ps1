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
    # 自编标记文件 modavd-engine.json 里的 version；不给时写 dev
    [string]$Version = 'dev',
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
# 磁盘看门狗和停止信号的设置。离线测试点引入本脚本后会调短间隔，并替换探测剩余空间的脚本块，
# 不去真的填满磁盘。
$script:DiskCheckIntervalSeconds = 60
$script:ServerKillGraceSeconds = 5
$script:DiskFreeGBProvider = {
    param([string]$DriveRoot)
    return ([IO.DriveInfo]::new($DriveRoot)).AvailableFreeSpace / 1GB
}
# 标记文件只是给人看的记录；写失败时测试可以替换成会抛错的脚本块。
$script:StopMarkerWriter = {
    param([string]$Path, [string]$Text)
    [IO.File]::WriteAllText($Path, "$Text`n")
}
$script:NextRunId = $null
$script:NextStopSignal = $null
# 本轮被看门狗停下的原因只放在内存里，标记文件写不写得成都不影响判断。
$script:NextStopReason = $null
# 本轮的服务端是否已经确认结束；外层收尾据此决定还要不要等 bazel shutdown。
$script:NextServerStopped = $false
if ($Jobs -le 0) { $Jobs = [Math]::Max(1, [Math]::Floor([Environment]::ProcessorCount / 2)) }

$RepoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\..')).Path
$SeriesFile = Join-Path $RepoRoot 'patches\series.json'
$PatchesRoot = Join-Path $RepoRoot 'patches'
$ZipName = 'sdk-repo-windows-emulator-developer.zip'
# 清单的 upstream 记公开基准，有补丁的项目另在 groups 里记回放后的头和树。
# QEMU 11 的检出路径是 third_party/qemu，不是 AOSP 项目名 platform/external/qemu。
# libslirp 的 AOSP 项目名是 trusty/external/qemu-libslirp。Optional 的项目只在声明了补丁组时才记。
$UpstreamProjects = @(
    [pscustomobject]@{ Name = 'qemu'; Path = 'third_party/qemu'; Optional = $false }
    [pscustomobject]@{ Name = 'gfxstream'; Path = 'hardware/google/gfxstream'; Optional = $false }
    [pscustomobject]@{ Name = 'libslirp'; Path = 'third_party/libslirp'; Optional = $true }
)
$UpstreamTests = @(
    '@goldfish//emulator/libs/hardware_config:memory_config_test'
    '@goldfish//emulator/launcher/launch_qemu:memory_device_test'
    '@goldfish//emulator/launcher/launch_qemu:disk_drive_test'
    '@goldfish//emulator/launcher:gpu_selection_test'
    '@goldfish//emulator/libs/discovery:emulator_advertisement_test'
    '@goldfish//emulator/plugin/netsim/grpc_transport:startup_chip_test'
)

# 补丁系列自己带的单测：回放了补丁才有这些目标，-StockOnly 时不跑。
$SeriesTests = @(
    '@goldfish//emulator/plugin/display:video_share_test'
    '@goldfish//emulator/launcher/launch_qemu:share_vid_device_test'
    '@goldfish//emulator/telnet:legacy_console_bridge_test'
    '@goldfish//emulator/plugin/grpc/input:v1_input_translator_test'
    '@goldfish//emulator/plugin/grpc/keyboard:qemu_keyboard_sink_unittests'
    '@goldfish//emulator/launcher:session_end_shutdown_test'
    '@goldfish//emulator/libs/windows:session_end_window_test'
    '@qemu//:main_loop_win32_test'
    '@libslirp//:winsocktest'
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
    $groups = @($all | Where-Object { $_.dir -match '^engine/' })
    $seen = @{}
    foreach ($s in $groups) {
        foreach ($key in 'dir', 'repo', 'base', 'tree', 'count') {
            if (-not $s.PSObject.Properties[$key]) { throw "series.json entry $($s.dir) is missing '$key'" }
        }
        if ($s.dir -match '[:\\]' -or $s.dir -match '\.\.') { throw "Unsafe series directory: $($s.dir)" }
        if ($s.repo -notmatch '^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)+$') { throw "Invalid repo in series.json: $($s.repo)" }
        $expected = switch -CaseSensitive -Regex ($s.dir) {
            '^engine/goldfish/[A-Za-z0-9][A-Za-z0-9_.-]*$' { 'hardware/generic/goldfish' }
            '^engine/qemu/[A-Za-z0-9][A-Za-z0-9_.-]*$'     { 'third_party/qemu' }
            '^engine/gfxstream/[A-Za-z0-9][A-Za-z0-9_.-]*$' { 'hardware/google/gfxstream' }
            '^engine/libslirp/[A-Za-z0-9][A-Za-z0-9_.-]*$' { 'third_party/libslirp' }
            default { throw "Unknown engine/ patch group: $($s.dir)" }
        }
        if ($s.repo -cne $expected) { throw "Expected $expected for $($s.dir), got $($s.repo)" }
        if ($seen[$s.repo]) { throw "Multiple engine/ patch groups for $($s.repo)" }
        $seen[$s.repo] = $true
        if ($s.base -cnotmatch '^[0-9a-f]{40}$' -or $s.tree -cnotmatch '^[0-9a-f]{40}$') {
            throw "series.json entry $($s.dir) needs 40-hex base and tree"
        }
        if (($s.count -isnot [long] -and $s.count -isnot [int]) -or $s.count -lt 1) {
            throw "series.json entry $($s.dir) needs a positive integer patch count"
        }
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

# 回放 engine/ 各组补丁。每一组都要么在基准提交上（新开分支回放），要么已经是回放后的树；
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
        $branch = 'modavd-next-' + (($s.dir -replace '^engine/', '') -replace '[/\\]', '-')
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
            $results.Add([pscustomobject]@{ Dir = $s.dir; Repo = $s.repo; Base = $s.base; Head = $head; Patches = [int]$s.count; Tree = $tree; Replayed = $false })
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
            $results.Add([pscustomobject]@{ Dir = $s.dir; Repo = $s.repo; Base = $s.base; Head = $head; Patches = [int]$s.count; Tree = $tree; Replayed = $true })
        } elseif ($tree -eq $s.tree) {
            Invoke-Git $repo merge-base --is-ancestor $s.base HEAD | Out-Null
            $count = [int](Invoke-Git $repo rev-list --count "$($s.base)..HEAD")
            if ($count -ne [int]$s.count) {
                throw "Existing replay for $($s.dir) has $count commits, expected $($s.count)."
            }
            Write-Host "  $($s.dir): already replayed, HEAD $head, tree $tree"
            $results.Add([pscustomobject]@{ Dir = $s.dir; Repo = $s.repo; Base = $s.base; Head = $head; Patches = [int]$s.count; Tree = $tree; Replayed = $true })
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

function Get-ZipEntryPath([IO.Compression.ZipArchiveEntry]$Entry) {
    return ($Entry.FullName -replace '\\', '/')
}

function Get-ZipEntryLeaf([IO.Compression.ZipArchiveEntry]$Entry) {
    $name = Get-ZipEntryPath $Entry
    return $name.Substring($name.LastIndexOf('/') + 1)
}

function Get-ZipEntryDirectory([IO.Compression.ZipArchiveEntry]$Entry) {
    $name = Get-ZipEntryPath $Entry
    if (-not $name.Contains('/')) { return '' }
    return $name.Substring(0, $name.LastIndexOf('/'))
}

function Find-ZipEntry([IO.Compression.ZipArchive]$Zip, [string]$Path) {
    $normalized = $Path -replace '\\', '/'
    return @($Zip.Entries | Where-Object { (Get-ZipEntryPath $_) -ieq $normalized })
}

function Get-ZipEntrySha256([IO.Compression.ZipArchiveEntry]$Entry) {
    $stream = $Entry.Open()
    try {
        return ([Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($stream))).ToLowerInvariant()
    } finally {
        $stream.Dispose()
    }
}

function Get-ZipEntryText([IO.Compression.ZipArchiveEntry]$Entry) {
    $stream = $Entry.Open()
    try {
        $reader = [IO.StreamReader]::new($stream, [Text.UTF8Encoding]::new($false), $true)
        try { return $reader.ReadToEnd() } finally { $reader.Dispose() }
    } finally {
        $stream.Dispose()
    }
}

# 标记文件 sha256 的键是相对标记文件所在目录的路径：用 / 分隔，每一段非空、
# 不是 . 或 ..，不以 / 开头，不带反斜杠、盘符或冒号。
function Assert-MarkerRelativePath([string]$Path) {
    if (-not $Path) { throw 'modavd-engine.json sha256 keys must be relative paths, not empty.' }
    if ($Path.StartsWith('/') -or $Path.Contains('\') -or $Path.Contains(':')) {
        throw "modavd-engine.json sha256 keys must be relative paths with '/': '$Path'"
    }
    foreach ($segment in $Path.Split('/')) {
        if (-not $segment -or $segment -eq '.' -or $segment -eq '..') {
            throw "modavd-engine.json sha256 keys must be relative paths without empty, '.' or '..' segments: '$Path'"
        }
    }
}

# The full companion product build (not the HAL or module-only artifact) stages
# this fixed bundle and a verified image receipt into the release assembly.
# Never synthesize the capability from user input or an Android build property.
function Get-VerifiedMpr2Companion([IO.Compression.ZipArchive]$Zip, [string]$Prefix) {
    $bundle = "${Prefix}present-mpr2/"
    $receipts = @(Find-ZipEntry $Zip "${bundle}verified-companion.json")
    $hostReceipts = @(Find-ZipEntry $Zip "${bundle}verified-host-mpr2.json")
    if ($receipts.Count -eq 0 -or $hostReceipts.Count -eq 0) { return $null }
    if ($hostReceipts.Count -ne 1 -or $hostReceipts[0].Length -gt 65536) {
        throw 'Invalid compiled MPR2 host verification receipt.'
    }
    try { $hostProof = Get-ZipEntryText $hostReceipts[0] | ConvertFrom-Json -ErrorAction Stop }
    catch { throw "Invalid compiled MPR2 host verification receipt: $_" }
    if ($hostProof.schema -cne 'modavd-present-mpr2-host-v1' -or
        $hostProof.build_result -cne 'verified-host-build' -or
        $hostProof.qemu_device -cne 'modavd-present-port' -or
        $hostProof.rc_opcode -ne 10074 -or $hostProof.backend_protocol -ne 2 -or
        -not $hostProof.PSObject.Properties['sha256']) {
        throw 'MPR2 host receipt must attest the actual compiled device and backend protocol.'
    }
    foreach ($name in 'bin/qemu-system-x86_64.exe', 'lib64/libgfxstream_backend.dll') {
        $entries = @(Find-ZipEntry $Zip "${Prefix}$name")
        $record = $hostProof.sha256.PSObject.Properties[$name]
        if ($entries.Count -ne 1 -or -not $record -or
            "$($record.Value)" -cnotmatch '^[0-9a-f]{64}$' -or
            (Get-ZipEntrySha256 $entries[0]) -cne "$($record.Value)") {
            throw "MPR2 verified host binary mismatch: $name."
        }
    }
    if ($receipts.Count -ne 1 -or $receipts[0].Length -gt 65536) {
        throw 'Invalid MPR2 companion verification receipt.'
    }
    try { $receipt = Get-ZipEntryText $receipts[0] | ConvertFrom-Json -ErrorAction Stop }
    catch { throw "Invalid MPR2 companion verification receipt: $_" }
    if ($receipt.schema -cne 'modavd-present-mpr2-image-v1' -or
        $receipt.product -cne 'sdk_phone64_x86_64-cp2a-userdebug' -or
        $receipt.build_result -cne 'verified-full-images' -or
        $receipt.source_pins.frameworks_native -cne 'ae266dcb706d083868578cfedce381ef44488a07' -or
        $receipt.source_pins.goldfish -cne '296e55aa0244e8929e393e00e34471fef2a5d662' -or
        $receipt.source_pins.gfxstream -cne 'b46f0d4b4545def09bdf30651d4bf848b2ba0c34' -or
        $receipt.source_pins.mesa -cne '875160ed32cc5bc32777fa04870a0a57ed38c987' -or
        $receipt.source_pins.system_sepolicy -cne 'e066568e98d86db31a9346d30977f3632fa7073c' -or
        -not $receipt.PSObject.Properties['sha256']) {
        throw 'MPR2 requires the actual verified full companion product image receipt.'
    }
    $required = [ordered]@{
        kernel_image_sha256 = 'kernel-ranchu'
        ramdisk_image_sha256 = 'ramdisk.img'
        verified_boot_params_sha256 = 'VerifiedBootParams.textproto'
        system_image_sha256 = 'system.img'
        vendor_image_sha256 = 'vendor.img'
    }
    $result = [ordered]@{ version = 2 }
    foreach ($key in $required.Keys) {
        $name = $required[$key]
        $entries = @(Find-ZipEntry $Zip "${bundle}$name")
        $record = $receipt.sha256.PSObject.Properties[$name]
        if ($entries.Count -ne 1 -or $entries[0].Length -le 0 -or
            -not $record -or "$($record.Value)" -cnotmatch '^[0-9a-f]{64}$') {
            throw "MPR2 companion full-image artifact is missing: $name."
        }
        $actual = Get-ZipEntrySha256 $entries[0]
        if ($actual -cne "$($record.Value)") { throw "MPR2 companion hash mismatch: $name." }
        $result[$key] = $actual
    }
    $kernelCmdline = @(Find-ZipEntry $Zip "${bundle}kernel_cmdline.txt")
    $record = $receipt.sha256.PSObject.Properties['kernel_cmdline.txt']
    if ($kernelCmdline.Count -eq 0 -and -not $record) {
        $result.kernel_cmdline_sha256 = 'absent'
    } else {
        if ($kernelCmdline.Count -ne 1 -or -not $record -or
            "$($record.Value)" -cnotmatch '^[0-9a-f]{64}$') {
            throw 'Invalid MPR2 kernel_cmdline receipt.'
        }
        $actual = Get-ZipEntrySha256 $kernelCmdline[0]
        if ($actual -cne "$($record.Value)") { throw 'MPR2 kernel_cmdline hash mismatch.' }
        $result.kernel_cmdline_sha256 = $actual
    }
    return $result
}

# 在 emulator.exe 所在目录写自编标记文件 modavd-engine.json：版本、goldfish 上游基线，
# 以及 emulator.exe 和 bin/qemu-system-x86_64.exe（相对标记文件所在目录）的 SHA-256。
function Add-EngineMarker {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$ZipPath,
        [string]$Version = 'dev',
        [Parameter(Mandatory)][string]$BaseCommit
    )
    if (-not $Version) { throw '-Version must not be empty.' }
    if ($BaseCommit -notmatch '^[0-9a-f]{40}$') { throw "base_commit must be 40 lowercase hex characters: $BaseCommit" }

    $zip = [IO.Compression.ZipFile]::Open($ZipPath, [IO.Compression.ZipArchiveMode]::Update)
    try {
        $emulators = @($zip.Entries | Where-Object { (Get-ZipEntryLeaf $_) -ieq 'emulator.exe' })
        if ($emulators.Count -ne 1) {
            throw "Expected exactly one emulator.exe in the artifact, found $($emulators.Count): $(@($emulators | ForEach-Object { Get-ZipEntryPath $_ }) -join ', ')"
        }
        $directory = Get-ZipEntryDirectory $emulators[0]
        $prefix = if ($directory) { "$directory/" } else { '' }
        $qemu = @(Find-ZipEntry $zip "${prefix}bin/qemu-system-x86_64.exe")
        if ($qemu.Count -ne 1) {
            throw "Expected exactly one ${prefix}bin/qemu-system-x86_64.exe in the artifact, found $($qemu.Count): $ZipPath"
        }

        $files = [ordered]@{ 'emulator.exe' = $emulators[0]; 'bin/qemu-system-x86_64.exe' = $qemu[0] }
        $companion = Get-VerifiedMpr2Companion $zip $prefix
        if ($null -ne $companion) {
            $backend = @(Find-ZipEntry $zip "${prefix}lib64/libgfxstream_backend.dll")
            if ($backend.Count -ne 1) { throw 'MPR2 requires the matching bundled Gfxstream backend.' }
            $files['lib64/libgfxstream_backend.dll'] = $backend[0]
        }
        $hashes = [ordered]@{}
        foreach ($name in $files.Keys) {
            Assert-MarkerRelativePath $name
            $hashes[$name] = Get-ZipEntrySha256 $files[$name]
        }
        $marker = [ordered]@{ version = $Version; base_commit = $BaseCommit; sha256 = $hashes }
        if ($null -ne $companion) { $marker.present_mpr2 = $companion }
        $markerPath = "${prefix}modavd-engine.json"
        foreach ($old in (Find-ZipEntry $zip $markerPath)) { $old.Delete() }
        $entry = $zip.CreateEntry($markerPath)
        $writer = [IO.StreamWriter]::new($entry.Open(), [Text.UTF8Encoding]::new($false))
        try { $writer.Write((($marker | ConvertTo-Json -Depth 4) + "`n")) } finally { $writer.Dispose() }
    } finally {
        $zip.Dispose()
    }
    return [pscustomobject]@{ Path = $markerPath; Version = $Version; Hashes = $hashes }
}

# 从 ZIP 里读回标记文件：字段齐全、sha256 的键都是合法的相对路径、
# emulator.exe 和 bin/qemu-system-x86_64.exe 两项都在，每个哈希和 ZIP 里对应条目一致。
function Assert-EngineMarker {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$ZipPath,
        [Parameter(Mandatory)][string]$Version,
        [Parameter(Mandatory)][string]$BaseCommit
    )
    $zip = [IO.Compression.ZipFile]::OpenRead($ZipPath)
    try {
        $emulators = @($zip.Entries | Where-Object { (Get-ZipEntryLeaf $_) -ieq 'emulator.exe' })
        if ($emulators.Count -ne 1) {
            throw "Expected exactly one emulator.exe in the artifact, found $($emulators.Count): $ZipPath"
        }
        $directory = Get-ZipEntryDirectory $emulators[0]
        $prefix = if ($directory) { "$directory/" } else { '' }
        $markers = @(Find-ZipEntry $zip "${prefix}modavd-engine.json")
        if ($markers.Count -ne 1) {
            throw "Expected exactly one ${prefix}modavd-engine.json in the artifact, found $($markers.Count): $ZipPath"
        }
        try { $marker = Get-ZipEntryText $markers[0] | ConvertFrom-Json -ErrorAction Stop } catch { throw "modavd-engine.json is not valid JSON: $_" }
        if (-not $marker.PSObject.Properties['version'] -or $marker.version -cne $Version) {
            throw "modavd-engine.json version is '$($marker.version)', expected '$Version'."
        }
        if (-not $marker.PSObject.Properties['base_commit'] -or $marker.base_commit -cne $BaseCommit) {
            throw "modavd-engine.json base_commit is '$($marker.base_commit)', expected '$BaseCommit'."
        }
        if (-not $marker.PSObject.Properties['sha256']) { throw 'modavd-engine.json has no sha256 object.' }
        $hashes = @($marker.sha256.PSObject.Properties)
        $seen = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
        foreach ($hash in $hashes) {
            Assert-MarkerRelativePath $hash.Name
            if (-not $seen.Add($hash.Name)) { throw "modavd-engine.json has duplicate sha256 keys: '$($hash.Name)'" }
            if ("$($hash.Value)" -notmatch '^[0-9a-f]{64}$') {
                throw "modavd-engine.json has an invalid SHA-256 for $($hash.Name): $($hash.Value)"
            }
        }
        foreach ($required in 'emulator.exe', 'bin/qemu-system-x86_64.exe') {
            if (-not ($hashes | Where-Object { $_.Name -ieq $required })) {
                throw "modavd-engine.json must record ${required}."
            }
        }
        foreach ($hash in $hashes) {
            $entries = @(Find-ZipEntry $zip "${prefix}$($hash.Name)")
            if ($entries.Count -ne 1) {
                throw "Expected exactly one ${prefix}$($hash.Name) in the artifact, found $($entries.Count)."
            }
            $actual = Get-ZipEntrySha256 $entries[0]
            if ($actual -cne "$($hash.Value)") { throw "SHA-256 mismatch for $($hash.Name): marker $($hash.Value), ZIP $actual" }
        }
        $companion = Get-VerifiedMpr2Companion $zip $prefix
        $presentMarker = $marker.PSObject.Properties['present_mpr2']
        if (($null -eq $companion) -ne ($null -eq $presentMarker)) {
            throw 'MPR2 release marker and verified full-image bundle do not agree.'
        }
        if ($null -ne $companion) {
            if (-not $seen.Contains('lib64/libgfxstream_backend.dll')) {
                throw 'MPR2 release marker is missing the matching backend hash.'
            }
            $actualProperties = @($presentMarker.Value.PSObject.Properties)
            if ($actualProperties.Count -ne $companion.Count) { throw 'Invalid MPR2 release marker fields.' }
            foreach ($key in $companion.Keys) {
                $value = $presentMarker.Value.PSObject.Properties[$key]
                if (-not $value -or "$($value.Value)" -cne "$($companion[$key])") {
                    throw "MPR2 release marker mismatch: $key."
                }
            }
        }
    } finally {
        $zip.Dispose()
    }
}

# 每个条目（名字、解压后大小、内容 SHA-256）的指纹，用来核对出包前后条目没被改坏。
function Get-ZipEntryFingerprints {
    [CmdletBinding()]
    param([Parameter(Mandatory)][string]$ZipPath)
    $result = [ordered]@{}
    $zip = [IO.Compression.ZipFile]::OpenRead($ZipPath)
    try {
        foreach ($entry in $zip.Entries) {
            $name = Get-ZipEntryPath $entry
            if ($result.Contains($name)) { throw "The ZIP has more than one entry named ${name}: $ZipPath" }
            $result[$name] = "$(Get-ZipEntrySha256 $entry)|$($entry.Length)"
        }
    } finally {
        $zip.Dispose()
    }
    return $result
}

function Assert-ZipEntryFingerprints {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$ZipPath,
        [Parameter(Mandatory)][System.Collections.IDictionary]$Expected
    )
    $actual = Get-ZipEntryFingerprints $ZipPath
    if ($actual.Count -ne $Expected.Count) {
        throw "ZIP entry count changed: expected $($Expected.Count), got $($actual.Count): $ZipPath"
    }
    foreach ($name in $Expected.Keys) {
        if (-not $actual.Contains($name)) { throw "ZIP entry disappeared: $name ($ZipPath)" }
        if ($actual[$name] -cne $Expected[$name]) { throw "ZIP entry changed: $name ($ZipPath)" }
    }
}

# 自编标记里的 base_commit 是 goldfish 的上游基线，不是回放补丁后的 HEAD。
function Get-NextBaseCommit {
    [CmdletBinding()]
    param([Parameter(Mandatory)][object[]]$Groups)
    $engine = @($Groups | Where-Object { $_.Repo -eq 'hardware/generic/goldfish' })
    if ($engine.Count -ne 1) {
        throw "Expected exactly one hardware/generic/goldfish group in the patch series, found $($engine.Count): $(@($engine | ForEach-Object { $_.Dir }) -join ', ')"
    }
    if ("$($engine[0].Base)" -notmatch '^[0-9a-f]{40}$') {
        throw "The goldfish base commit is not 40 lowercase hex characters: $($engine[0].Base)"
    }
    return $engine[0].Base
}

# 构建清单记实际检出的头和树，不能把导出补丁时的 head 当成这次构建的头。
function Get-NextManifestGroups([object[]]$Groups) {
    foreach ($g in $Groups) {
        [ordered]@{ dir = $g.Dir; repo = $g.Repo; base = $g.Base; head = $g.Head; patches = $g.Patches; tree = $g.Tree; replayed = $g.Replayed }
    }
}

# 回放过的项目用补丁组的公开基线；groups 另记这次回放的实际头和树。
function Get-UpstreamCommits {
    [CmdletBinding()]
    param([Parameter(Mandatory)][string]$SourceRoot, [object[]]$Groups = @())
    $result = [Collections.Generic.List[object]]::new()
    foreach ($project in $UpstreamProjects) {
        $patches = @($Groups | Where-Object { $_.Repo -ceq $project.Path })
        $dir = Join-Path $SourceRoot ($project.Path -replace '/', [IO.Path]::DirectorySeparatorChar)
        if ($project.Optional -and -not $patches.Count) {
            # 清单不记它，所以上一次构建回放过的补丁不能悄悄编进来。
            if ((Test-Path -LiteralPath $dir -PathType Container) -and (Invoke-Git $dir branch --show-current).Trim() -clike 'modavd-next-*') {
                throw "$dir is still on a replayed patch branch, but series.json has no group for $($project.Path); check out its public base first."
            }
            continue
        }
        if (-not (Test-Path -LiteralPath $dir -PathType Container)) {
            throw "Upstream project $($project.Name) is missing: $dir (expected at $($project.Path) in the source tree)"
        }
        try {
            $commit = (Invoke-Git $dir rev-parse HEAD).Trim()
        } catch {
            throw "Cannot read the checked-out commit of upstream project $($project.Name) in ${dir}: $($_.Exception.Message)"
        }
        if ($commit -notmatch '^[0-9a-f]{40}$') {
            throw "Upstream project $($project.Name) in ${dir} has no 40-hex HEAD commit: '$commit'"
        }
        if ($patches.Count -gt 1) { throw "Multiple engine/ patch groups for $($project.Path)" }
        if ($patches.Count) {
            $group = $patches[0]
            if ($commit -cne $group.Head) {
                throw "HEAD changed after replay of $($group.Dir): $commit, expected $($group.Head)"
            }
            $commit = $group.Base
        }
        $result.Add([ordered]@{ name = $project.Name; path = $project.Path; commit = $commit })
    }
    return $result
}

# Bazel 给的路径可能是绝对的，也可能相对 execroot（cquery 和编译日志都常见后者）。
function ConvertTo-AbsoluteArtifactPath([string]$Path, [string]$ExecRoot) {
    $value = $Path.Trim() -replace '/', '\'
    if ([IO.Path]::IsPathRooted($value)) { return [IO.Path]::GetFullPath($value) }
    return [IO.Path]::GetFullPath((Join-Path $ExecRoot $value))
}

# 从 cquery 的输出里挑出唯一的成品 ZIP。找不到或不止一个都报错，并列出看到的路径。
function Resolve-ZipArtifactPath {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][AllowEmptyCollection()][string[]]$Lines,
        [Parameter(Mandatory)][string]$ExecRoot,
        [Parameter(Mandatory)][string]$ZipName
    )
    $resolved = @($Lines | Where-Object { $_.Trim() } | ForEach-Object { ConvertTo-AbsoluteArtifactPath $_ $ExecRoot })
    $seen = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    $matches = @($resolved | Where-Object { [IO.Path]::GetFileName($_) -ieq $ZipName } | Where-Object { $seen.Add($_) })
    if ($matches.Count -eq 0) {
        throw "${ZipName} was not in Bazel's output. Paths seen:`n$($resolved -join "`n")"
    }
    if ($matches.Count -gt 1) {
        throw "More than one ${ZipName} was in Bazel's output:`n$($matches -join "`n")"
    }
    return $matches[0]
}

# 编译日志里 "Target ... up-to-date:" 后面的成品路径，用来核对 cquery 的结果。
function Get-UpToDateArtifactPaths {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$LogPath,
        [Parameter(Mandatory)][string]$ExecRoot,
        [Parameter(Mandatory)][string]$ZipName
    )
    if (-not (Test-Path -LiteralPath $LogPath -PathType Leaf)) { return @() }
    $result = [Collections.Generic.List[string]]::new()
    $inBlock = $false
    foreach ($line in (Get-Content -LiteralPath $LogPath)) {
        if ($line -match 'up-to-date:\s*$') { $inBlock = $true; continue }
        if (-not $inBlock) { continue }
        if ($line -match '^\s+(\S.*)$') {
            $path = ConvertTo-AbsoluteArtifactPath $Matches[1] $ExecRoot
            if ([IO.Path]::GetFileName($path) -ieq $ZipName) { $result.Add($path) }
        } elseif ($line.Trim()) {
            $inBlock = $false
        }
    }
    return $result
}

function Invoke-NextBazelCapture([string]$BazelProgram, [string[]]$Arguments) {
    $lines = @(& $BazelProgram @Arguments 2>&1 | ForEach-Object { "$_" })
    $code = $LASTEXITCODE
    if ($code -ne 0) { throw "bazel $($Arguments -join ' ') failed with exit code $code`n$($lines -join "`n")" }
    return $lines
}

# 成品路径只用 Bazel 自己给的：cquery --output=files 是主路径，编译日志里的 up-to-date 行做核对。
function Find-NextArtifact {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$BazelProgram,
        [Parameter(Mandatory)][string[]]$StartupArguments,
        [Parameter(Mandatory)][string[]]$CommonArguments,
        [Parameter(Mandatory)][string]$Target,
        [Parameter(Mandatory)][string]$LogPath,
        [Parameter(Mandatory)][string]$ZipName
    )
    $rootLines = @(Invoke-NextBazelCapture $BazelProgram ($StartupArguments + @(Get-NextExecutionRootArguments)) | Where-Object { $_.Trim() })
    if (-not $rootLines) { throw 'bazel info execution_root printed nothing.' }
    $execRoot = $rootLines[-1].Trim()
    if (-not (Test-Path -LiteralPath $execRoot -PathType Container)) { throw "bazel info execution_root did not return a directory: $execRoot" }

    $lines = Invoke-NextBazelCapture $BazelProgram ($StartupArguments + @(Get-NextArtifactArguments $CommonArguments $Target))
    $artifact = Resolve-ZipArtifactPath -Lines $lines -ExecRoot $execRoot -ZipName $ZipName
    if (-not (Test-Path -LiteralPath $artifact -PathType Leaf)) { throw "Bazel listed $artifact but it does not exist." }

    $logged = @(Get-UpToDateArtifactPaths -LogPath $LogPath -ExecRoot $execRoot -ZipName $ZipName)
    if ($logged.Count -gt 0 -and -not ($logged | Where-Object { $_ -ieq $artifact })) {
        throw "cquery found $artifact, but the build log lists:`n$($logged -join "`n")"
    }
    return [pscustomobject]@{ Path = $artifact; ExecRoot = $execRoot; Logged = $logged }
}


# Derive provenance from the configured release dependency graph. The local
# Android registry is not represented in MODULE.bazel.lock's registry hashes,
# and a MODULE.bazel declaration alone does not prove selection.
function Get-NextDependencyArguments([string[]]$Common, [string]$Target) {
    $query = 'filter(":(ffmpeg|x264|7za|glib|windows_msvc-x86_64/lib/libx264[.]lib)$", deps(' + $Target + '))'
    $expr = "--starlark:expr='modavd-input|' + target.label.repo_name + '|' + target.label.name if not target.label.package or (target.label.package == 'glib' and target.label.name == 'glib') else ''"
    return @('cquery') + $Common + @('--config=release', '--output=starlark', $expr, $query)
}

# 成品里从源码编出来的程序（Bazel 目标 -> 包内路径）。它们的链接命令里出现的第三方仓库记进构建清单的 linkedLibraries，
# 打包时（tools/pubrel/next_engine_notices.py）核对每个都有许可证声明。以后新增的程序漏加在这里，打包时会报错。
$LinkedPrograms = [ordered]@{
    'emulator/launcher:emulator' = 'emulator.exe'
    'emulator/launcher/emulator-check:emulator-check' = 'emulator-check.exe'
    'emulator/launcher/mksdcard:mksdcard' = 'mksdcard.exe'
    'emulator/crashreport/tool:crashreport' = 'bin/crashreport.exe'
    'third_party/sparse:img2simg' = 'bin/img2simg.exe'
    'handler:crashpad_handler' = 'bin/crashpad_handler.exe'
    ':qemu-system-x86_64' = 'bin/qemu-system-x86_64.exe'
    'emulator/plugin:goldfish' = 'lib/qemu/goldfish.dll'
    'host:gfxstream_backend' = 'lib/qemu/gfxstream_backend.dll'
    ':libvulkan_lvp.dll' = 'lib64/libvulkan_lvp.dll'
}

# 只查这几个程序的链接动作：整个发布目标的输出有 1 GB 多。
function Get-NextLinkArguments([string[]]$Common, [string]$Target) {
    $labels = ($LinkedPrograms.Keys | ForEach-Object { $_.Replace('.', '[.]') }) -join '|'
    $query = "mnemonic('CppLink', filter('//($labels)`$', deps($Target)))"
    return @('aquery') + $Common + @('--config=release', '--output=text', '--include_param_files', $query)
}

function Read-NextLinkedLibraries([string[]]$Lines) {
    $found = @{}
    $repos = $null
    foreach ($line in $Lines) {
        if ($line.StartsWith('action ', [StringComparison]::Ordinal)) { $repos = $null; continue }
        if ($line -cmatch '^  Target: [^/\s]*//(\S+)$') {
            $program = $LinkedPrograms[$Matches[1]]
            if (!$program) { throw "Next linked libraries: unexpected program $($Matches[1])" }
            if ($found.ContainsKey($program)) { throw "Next linked libraries: more than one link command for $program" }
            $repos = $found[$program] = [Collections.Generic.SortedSet[string]]::new([StringComparer]::Ordinal)
            continue
        }
        if ($null -eq $repos) { continue }
        foreach ($m in [regex]::Matches($line, '(?i)(?<![^\s/"''\[,=:])external/([^/\s"'',]+)/[^\s"'',]+[.](?:lib|obj|o|a)(?![A-Za-z0-9_.])')) {
            [void]$repos.Add($m.Groups[1].Value.TrimEnd('+'))
        }
    }
    $result = [ordered]@{}
    foreach ($program in $LinkedPrograms.Values) {
        if (!$found.ContainsKey($program) -or !$found[$program].Count) { throw "Next linked libraries: no link command for $program" }
        $result[$program] = [string[]]@($found[$program])
    }
    return $result
}

function Read-NextDependencyRepos([string[]]$Lines) {
    $repos = @{}
    foreach ($line in $Lines) {
        if (!$line.StartsWith('modavd-input|', [StringComparison]::Ordinal)) { continue }
        if ($line -cnotmatch '^modavd-input\|([A-Za-z0-9_][A-Za-z0-9_.+~-]*)\|(ffmpeg|x264|7za|glib|windows_msvc-x86_64/lib/libx264[.]lib)$') {
            throw "Next third-party inputs: malformed Bazel dependency label: $line"
        }
        $repo, $label = $Matches[1], $Matches[2]
        if ($repos.ContainsKey($label) -and $repos[$label] -cne $repo) {
            throw "Next third-party inputs: more than one repository selected for $label"
        }
        $repos[$label] = $repo
    }
    foreach ($label in 'ffmpeg', 'x264', '7za', 'glib', 'windows_msvc-x86_64/lib/libx264.lib') {
        if (!$repos.ContainsKey($label)) { throw "Next third-party inputs: release graph did not resolve $label" }
    }
    if ($repos.x264 -cne $repos['windows_msvc-x86_64/lib/libx264.lib']) {
        throw 'Next third-party inputs: the Windows x264 .lib was not selected from the x264 repository'
    }
    return $repos
}

function Get-NextInputHash([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Next third-party inputs: expected regular file $Path"
    }
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Get-NextInputTreeHash([string]$Root) {
    # Portable hash of sorted "sha256 relative/posix/path\n" rows; no timestamps,
    # attributes or cache directory names. A Bazel external root can be a
    # junction, but no ambiguous links inside an input tree are accepted.
    $paths = [Collections.Generic.Dictionary[string, string]]::new([StringComparer]::Ordinal)
    foreach ($item in Get-ChildItem -LiteralPath $Root -Force -Recurse) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Next third-party inputs: unexpected link under $Root"
        }
        if ($item.PSIsContainer) { continue }
        $relative = [IO.Path]::GetRelativePath($Root, $item.FullName).Replace('\', '/')
        if ($relative -match '[\x00-\x1f]') { throw "Next third-party inputs: invalid path under $Root" }
        $paths.Add($relative, $item.FullName)
    }
    if (!$paths.Count) { throw "Next third-party inputs: empty input tree $Root" }
    $names = [string[]]@($paths.Keys)
    [Array]::Sort($names, [StringComparer]::Ordinal)
    $rows = foreach ($n in $names) { "$(Get-NextInputHash $paths[$n]) $n" }
    $bytes = [Text.Encoding]::UTF8.GetBytes(($rows -join [char]10) + [char]10)
    return [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($bytes)).ToLowerInvariant()
}

function Get-NextInputModuleVersion([string]$Manifest, [string]$Name) {
    $text = Get-Content -LiteralPath $Manifest -Raw
    $declarations = [regex]::Matches($text, '(?ms)^\s*module\s*\(([^)]*)\)')
    if ($declarations.Count -ne 1) { throw "Next third-party inputs: cannot read module declaration $Manifest" }
    $fields = $declarations[0].Groups[1].Value
    $names = [regex]::Matches($fields, '(?m)\bname\s*=\s*"([a-z0-9_]+)"')
    $versions = [regex]::Matches($fields, '(?m)\bversion\s*=\s*"([a-zA-Z0-9][a-zA-Z0-9._+-]*)"')
    if ($names.Count -ne 1 -or $names[0].Groups[1].Value -cne $Name -or $versions.Count -ne 1) {
        throw "Next third-party inputs: cannot determine the selected $Name version from $Manifest"
    }
    return $versions[0].Groups[1].Value
}

function Get-NextThirdPartyInputs([string]$SourceRoot, [string]$OutputBase, [string[]]$Lines) {
    $repos = Read-NextDependencyRepos $Lines
    $external = Join-Path $OutputBase 'external'
    $ffmpeg = Join-Path $external $repos.ffmpeg
    $x264 = Join-Path $external $repos.x264
    $sevenzip = Join-Path $external $repos['7za']
    $glib = Join-Path $external $repos.glib

    # The current FFmpeg build compiles an AOSP Git checkout, not a prebuilt.
    # Refuse a different layout rather than mislabelling it with another HEAD.
    $ffGit = @(Get-Item -LiteralPath (Join-Path $ffmpeg '.git') -Force -ErrorAction SilentlyContinue)
    if ($ffGit.Count -ne 1) { throw 'Next third-party inputs: selected FFmpeg is not the AOSP source checkout' }
    $ffCommit = [string](& git --no-optional-locks -C $ffmpeg rev-parse --verify HEAD)
    if ($LASTEXITCODE -ne 0 -or $ffCommit -cnotmatch '^[a-f0-9]{40}$') {
        throw 'Next third-party inputs: cannot determine the selected FFmpeg commit'
    }
    $dirty = @(& git --no-optional-locks -C $ffmpeg status --porcelain --untracked-files=normal)
    if ($LASTEXITCODE -ne 0 -or $dirty.Count) {
        throw 'Next third-party inputs: the selected FFmpeg Git checkout must be clean'
    }

    $xModule = Join-Path $x264 'MODULE.bazel'
    $sevenModule = Join-Path $sevenzip 'MODULE.bazel'
    $sevenVersion = Get-NextInputModuleVersion $sevenModule 'sevenzip'
    $glibModule = Join-Path $glib 'MODULE.bazel'
    $glibVersion = Get-NextInputModuleVersion $glibModule 'glib'
    $glibRegistry = Join-Path $SourceRoot "build/bazel/registry/modules/glib/$glibVersion/source.json"
    $registry = Join-Path $SourceRoot "build/bazel/registry/modules/sevenzip/$sevenVersion/source.json"
    return [ordered]@{
        ffmpeg = [ordered]@{ commit = $ffCommit }
        x264 = [ordered]@{
            version = Get-NextInputModuleVersion $xModule 'x264'
            module_sha256 = Get-NextInputHash $xModule
            build_sha256 = Get-NextInputHash (Join-Path $x264 'BUILD.bazel')
            prebuilt_sha256 = Get-NextInputHash (Join-Path $x264 'windows_msvc-x86_64/lib/libx264.lib')
            headers_sha256 = Get-NextInputTreeHash (Join-Path $x264 'windows_msvc-x86_64/include')
        }
        sevenzip = [ordered]@{
            version = $sevenVersion
            module_sha256 = Get-NextInputHash $sevenModule
            registry_source_sha256 = Get-NextInputHash $registry
            resolved_tree_sha256 = Get-NextInputTreeHash $sevenzip
        }
        glib = [ordered]@{
            version = $glibVersion
            module_sha256 = Get-NextInputHash $glibModule
            registry_source_sha256 = Get-NextInputHash $glibRegistry
            resolved_build_sha256 = Get-NextInputHash (Join-Path $glib 'BUILD.bazel')
        }
    }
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

# bazel version 的输出可能是一整行（前面还带 JVM 警告），也可能分成多行；
# 只取 Build label: 后面的版本号，取不到就报错并带上原文。
function Get-NextBazelVersion([string[]]$Lines) {
    $text = @($Lines) -join "`n"
    $match = [regex]::Match($text, 'Build label:\s*(\S+)')
    if (-not $match.Success) {
        throw "bazel version output has no 'Build label: <version>':`n$text"
    }
    return $match.Groups[1].Value
}

function Get-NextBuildPhases([string[]]$Common, [string]$Target) {
    return @(
        @{ Name = 'analyze'; Label = '1-analyze'; Args = @('build') + $Common + @('--nobuild', $Target) },
        @{ Name = 'gen'; Label = '2-gen'; Args = @('build') + $Common + @('--config=release', '@goldfish//emulator/libs/hardware_config:hw-config-gen', '@mesa3d//:generate_lvp_icd') },
        @{ Name = 'whpxCheck'; Label = '3-whpx-check'; Args = @('build') + $Common + @('--config=release', '@goldfish//emulator/launcher/emulator-check:whpx') },
        @{ Name = 'release'; Label = '4-release'; Args = @('build') + $Common + @('--config=release', $Target) }
    )
}

function Get-NextTestArguments([string[]]$Common, [switch]$StockOnly) {
    $tests = if ($StockOnly) { $UpstreamTests } else { $UpstreamTests + $SeriesTests }
    return @('test') + $Common + @('--config=release', '--test_output=errors') + $tests
}

# execution_root 不随配置变化，info 只带启动参数（调用方加在最前）。
function Get-NextExecutionRootArguments { return @('info', 'execution_root') }

# cquery 看的是配置后的目标，参数和 release 段完全一样；--output=files 列出成品的实际路径
# （带配置切换的 -ST-<哈希> 目录，不能写死 x64_windows-opt）。
function Get-NextArtifactArguments([string[]]$Common, [string]$Target) {
    return @('cquery') + $Common + @('--config=release', '--output=files', $Target)
}

# shutdown 只认启动参数，不认 --config 之类的子命令参数。
function Get-NextShutdownArguments { return @('shutdown') }

# ---- 磁盘看门狗和按轮的停止信号 ----
# 停止信号按轮区分：每轮一个 DISK-LOW.<轮标识>.txt。上一轮的标记和日志都保留，但不参与这一轮的判断。

function Start-NextRunSignal {
    [CmdletBinding()]
    param([Parameter(Mandatory)][string]$LogDir)
    $id = '{0}-{1}-{2}' -f (Get-Date -Format 'yyyyMMdd-HHmmss'), $PID, ([guid]::NewGuid().ToString('N').Substring(0, 8))
    $script:NextRunId = $id
    $script:NextStopSignal = Join-Path $LogDir "DISK-LOW.$id.txt"
    $script:NextStopReason = $null
    $script:NextServerStopped = $false
    return $id
}

# 本轮是否被看门狗停过：先看内存里的原因，再看标记文件（只作补充）。
function Test-NextStopSignal {
    if ($script:NextStopReason) { return $true }
    return [bool]($script:NextStopSignal -and (Test-Path -LiteralPath $script:NextStopSignal -PathType Leaf))
}

function Get-NextStopSignalText {
    if ($script:NextStopReason) { return $script:NextStopReason }
    if (-not ($script:NextStopSignal -and (Test-Path -LiteralPath $script:NextStopSignal -PathType Leaf))) { return $null }
    return (Get-Content -LiteralPath $script:NextStopSignal -Raw).Trim()
}

# 先在内存里记下原因；主流程只认这个，不依赖标记文件写得成。
function Set-NextStopReason([string]$Text) {
    $script:NextStopReason = $Text
}

# 标记文件放在停止动作之后写，尽力而为：盘满时写不进去只记一句，不改已经做出的停止决定。
function Write-NextStopMarker([string]$Text) {
    if (-not $script:NextStopSignal) { return }
    try {
        & $script:StopMarkerWriter $script:NextStopSignal $Text
    } catch {
        Write-Host "=== Could not write the disk stop marker $($script:NextStopSignal): $($_.Exception.Message)"
    }
}

# 本轮被看门狗取消、服务端也确认结束了：外层收尾不再做 shutdown，免得等同一把命令锁。
function Test-NextShutdownNeeded {
    return -not ($script:NextStopReason -and $script:NextServerStopped)
}

function Get-NextDiskFreeGB([string]$DriveRoot) {
    return [double](& $script:DiskFreeGBProvider $DriveRoot)
}

function Format-NextDiskStopText([string]$DriveRoot, [double]$FreeGB, [int]$MinFreeGB, [string]$Stage) {
    return ('Disk {0} has {1} GB free, below -MinFreeGB {2} GB; stopped {3} (run {4}, {5}).' -f
        $DriveRoot, [math]::Round($FreeGB, 1), $MinFreeGB, $Stage, $script:NextRunId, (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
}

# 每个阶段开始前都过一遍：先看本轮有没有停止信号，再看一眼实际剩余空间。
function Assert-NextDiskRoom([string]$DriveRoot, [int]$MinFreeGB, [string]$Stage) {
    if (Test-NextStopSignal) {
        throw "The disk watchdog stopped this run at ${Stage}: $(Get-NextStopSignalText)"
    }
    $free = Get-NextDiskFreeGB $DriveRoot
    if ($free -lt $MinFreeGB) {
        $text = Format-NextDiskStopText $DriveRoot $free $MinFreeGB $Stage
        Set-NextStopReason $text
        Write-NextStopMarker $text
        throw "Disk is low at ${Stage}: $text"
    }
}

# 进程的启动时间（Windows FILETIME，100 纳秒）：PID 会被系统复用，启动时间不会。
function Get-NextProcessStartTime([Diagnostics.Process]$Process) {
    return $Process.StartTime.ToUniversalTime().ToFileTime()
}

# 结束一个已经确认过身份的进程树（连同子进程），再等它真的退出。
# ExpectedStartTime 非 0 时先核对启动时间，对不上就不碰。
function Stop-NextProcessTree {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][Diagnostics.Process]$Process,
        [long]$ExpectedStartTime = 0
    )
    if ($Process.HasExited) { return $false }
    if ($ExpectedStartTime) {
        try {
            if ((Get-NextProcessStartTime $Process) -ne $ExpectedStartTime) { return $false }
        } catch {
            return $false
        }
    }
    & taskkill.exe /PID $Process.Id /T /F *> $null
    return [bool]$Process.WaitForExit(5000)
}

# 按 <output_base>\server 里的记录强停服务端，但只在能证明它就是本轮的服务端时：
# 可执行文件在这次的 output_user_root（安装目录在它下面），启动时间和 server.starttime 一致。
# 任何一条读不到或对不上都不碰那个进程。返回 Outcome（no-record/unreadable/exited/unverified/stopped/failed）、
# Gone（服务端是否确认不在了）和 Message。
function Stop-NextBazelServer {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$OutputBase,
        [Parameter(Mandatory)][string]$UserRoot
    )
    $serverDir = Join-Path $OutputBase 'server'
    $pidFile = Join-Path $serverDir 'server.pid.txt'
    $startTimeFile = Join-Path $serverDir 'server.starttime'
    if (-not (Test-Path -LiteralPath $pidFile -PathType Leaf)) {
        return [pscustomobject]@{ Outcome = 'no-record'; Gone = $false; Message = "No ${pidFile}: the server identity cannot be confirmed, so nothing was force-stopped." }
    }
    $serverPid = 0
    try { $pidText = (Get-Content -LiteralPath $pidFile -Raw).Trim() } catch { $pidText = $null }
    if (-not $pidText -or -not [int]::TryParse($pidText, [ref]$serverPid) -or $serverPid -le 0) {
        return [pscustomobject]@{ Outcome = 'unreadable'; Gone = $false; Message = "Cannot read a PID from ${pidFile}: the server identity cannot be confirmed, so nothing was force-stopped." }
    }
    $process = Get-Process -Id $serverPid -ErrorAction SilentlyContinue
    if (-not $process) {
        return [pscustomobject]@{ Outcome = 'exited'; Gone = $true; Message = "The Bazel server recorded in ${pidFile} (PID $serverPid) is no longer running." }
    }
    if (-not (Test-Path -LiteralPath $startTimeFile -PathType Leaf)) {
        return [pscustomobject]@{ Outcome = 'unverified'; Gone = $false; Message = "No ${startTimeFile}: the server identity of PID $serverPid cannot be confirmed, so it was not force-stopped." }
    }
    $recordedStart = [long]0
    try { $startText = (Get-Content -LiteralPath $startTimeFile -Raw).Trim() } catch { $startText = $null }
    if (-not $startText -or -not [long]::TryParse($startText, [ref]$recordedStart)) {
        return [pscustomobject]@{ Outcome = 'unverified'; Gone = $false; Message = "Cannot read a start time from ${startTimeFile}: the server identity of PID $serverPid cannot be confirmed, so it was not force-stopped." }
    }
    $exe = $null
    try { $exe = $process.Path } catch { $exe = $null }
    if (-not $exe -or -not (Test-PathInside $exe $UserRoot)) {
        $shown = if ($exe) { $exe } else { 'unknown' }
        return [pscustomobject]@{ Outcome = 'unverified'; Gone = $false; Message = "PID $serverPid is not the Bazel server under ${UserRoot} (executable: ${shown}): the server identity cannot be confirmed, so it was not force-stopped." }
    }
    $actualStart = $null
    try { $actualStart = Get-NextProcessStartTime $process } catch { $actualStart = $null }
    if ($null -eq $actualStart -or $actualStart -ne $recordedStart) {
        $shown = if ($null -eq $actualStart) { 'unknown' } else { $actualStart }
        return [pscustomobject]@{ Outcome = 'unverified'; Gone = $false; Message = "PID $serverPid has start time ${shown}, not the recorded ${recordedStart}: the server identity cannot be confirmed, so it was not force-stopped." }
    }
    if (Stop-NextProcessTree -Process $process -ExpectedStartTime $recordedStart) {
        return [pscustomobject]@{ Outcome = 'stopped'; Gone = $true; Message = "Stopped the Bazel server (PID $serverPid) after confirming its identity." }
    }
    if (-not (Get-Process -Id $serverPid -ErrorAction SilentlyContinue)) {
        return [pscustomobject]@{ Outcome = 'stopped'; Gone = $true; Message = "The Bazel server (PID $serverPid) exited while it was being stopped." }
    }
    return [pscustomobject]@{ Outcome = 'failed'; Gone = $false; Message = "Tried to stop the Bazel server (PID $serverPid), but it is still running." }
}

# 起一条 Bazel 客户端命令并等它结束。等待期间按间隔看盘；低于下限时先在内存里记下原因，
# 立刻结束客户端（连同子进程），再尽力写标记；过几秒服务端还在就核对身份后结束服务端。
# 返回退出码、这一轮是否被看门狗停下、原因和服务端是否已确认结束（不靠标记文件传这些）。
# 现在看门狗就在主流程同一个 runspace 里，$script: 状态直接可见；即使以后把它挪进作业或线程，
# 这些结果也随返回值交回主流程，而不是只留在文件里。
function Invoke-NextBazelClient {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$BazelProgram,
        [Parameter(Mandatory)][string[]]$Arguments,
        [Parameter(Mandatory)][string]$LogPath,
        [Parameter(Mandatory)][string]$WorkingDirectory,
        [Parameter(Mandatory)][string]$DriveRoot,
        [Parameter(Mandatory)][int]$MinFreeGB,
        [Parameter(Mandatory)][string]$Stage,
        [Parameter(Mandatory)][string]$OutputBase,
        [Parameter(Mandatory)][string]$UserRoot
    )
    $psi = [Diagnostics.ProcessStartInfo]::new()
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.WorkingDirectory = $WorkingDirectory
    $psi.CreateNoWindow = $true
    if ($BazelProgram -match '\.ps1$') {
        # 测试里的假 Bazel 是 PowerShell 脚本，用当前 PowerShell 跑它。
        $psi.FileName = (Get-Process -Id $PID).Path
        foreach ($argument in '-NoProfile', '-File', $BazelProgram) { $psi.ArgumentList.Add($argument) }
    } else {
        $psi.FileName = $BazelProgram
    }
    foreach ($argument in $Arguments) { $psi.ArgumentList.Add($argument) }

    $errorPath = "$LogPath.err"
    $process = [Diagnostics.Process]::new()
    $process.StartInfo = $psi
    $outStream = [IO.File]::Create($LogPath)
    $errStream = [IO.File]::Create($errorPath)
    try {
        if (-not $process.Start()) { throw "Could not start Bazel for ${Stage}: $BazelProgram" }
        # 起进程时记下启动时间；结束时核对它，不靠事后按 PID 重新找。
        $clientStartTime = 0
        try { $clientStartTime = Get-NextProcessStartTime $process } catch { $clientStartTime = 0 }
        $stopped = $false
        $serverStopped = $false
        $serverStopMessage = $null
        $outCopy = $process.StandardOutput.BaseStream.CopyToAsync($outStream)
        $errCopy = $process.StandardError.BaseStream.CopyToAsync($errStream)
        $pollMilliseconds = [int][Math]::Max(100, $script:DiskCheckIntervalSeconds * 1000)
        while (-not $process.WaitForExit($pollMilliseconds)) {
            $free = Get-NextDiskFreeGB $DriveRoot
            if ($free -lt $MinFreeGB) {
                $text = Format-NextDiskStopText $DriveRoot $free $MinFreeGB $Stage
                # 先记在内存里：主流程只看它，标记文件写不写得成都不影响停止和报错。
                Set-NextStopReason $text
                $stopped = $true
                Write-Host "=== Disk low during ${Stage}: $text"
                # 立刻取消本轮客户端，再尽力写标记。
                if (-not (Stop-NextProcessTree -Process $process -ExpectedStartTime $clientStartTime)) {
                    if (-not $process.HasExited) { Write-Host "=== Could not stop the Bazel client (PID $($process.Id))." }
                }
                Write-NextStopMarker $text
                Start-Sleep -Seconds $script:ServerKillGraceSeconds
                $serverStop = Stop-NextBazelServer -OutputBase $OutputBase -UserRoot $UserRoot
                $serverStopMessage = $serverStop.Message
                if ($serverStopMessage) { Write-Host "=== $serverStopMessage" }
                $serverStopped = [bool]$serverStop.Gone
                if ($serverStopped) { $script:NextServerStopped = $true }
                break
            }
        }
        if (-not $process.HasExited) { $process.WaitForExit(10000) | Out-Null }
        if (-not $process.HasExited) { throw "Bazel client $($process.Id) did not exit after it was stopped (${Stage})." }
        $outCopy.Wait(10000) | Out-Null
        $errCopy.Wait(10000) | Out-Null
        return [pscustomobject]@{
            ExitCode = $process.ExitCode
            Stopped = $stopped
            StopReason = $script:NextStopReason
            ServerStopped = $serverStopped
            ServerStopMessage = $serverStopMessage
        }
    } finally {
        $outStream.Dispose()
        $errStream.Dispose()
        $process.Dispose()
        if (Test-Path -LiteralPath $errorPath -PathType Leaf) {
            $stderr = [IO.File]::ReadAllText($errorPath)
            if ($stderr) { [IO.File]::AppendAllText($LogPath, $stderr) }
            Remove-Item -LiteralPath $errorPath -Force
        }
    }
}

# 依次跑编译阶段和单测。每个阶段开始前检查停止信号；被看门狗打断时带上阶段名和原因失败。
function Invoke-NextBazelPhases {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$BazelProgram,
        [Parameter(Mandatory)][string[]]$StartupArguments,
        [Parameter(Mandatory)][object[]]$Phases,
        [Parameter(Mandatory)][string[]]$TestArguments,
        [Parameter(Mandatory)][string]$LogDir,
        [Parameter(Mandatory)][string]$WorkingDirectory,
        [Parameter(Mandatory)][string]$DriveRoot,
        [Parameter(Mandatory)][int]$MinFreeGB,
        [Parameter(Mandatory)][string]$OutputBase,
        [Parameter(Mandatory)][string]$UserRoot,
        [Parameter(Mandatory)][System.Collections.IDictionary]$Durations,
        [switch]$SkipTests
    )
    $runId = Start-NextRunSignal -LogDir $LogDir
    Write-Host "=== Run $runId; this run's disk stop signal: $($script:NextStopSignal)"

    foreach ($phase in $Phases) {
        Assert-NextDiskRoom -DriveRoot $DriveRoot -MinFreeGB $MinFreeGB -Stage "before $($phase.Label)"
        $log = Join-Path $LogDir "$($phase.Label).log"
        Write-Host "=== $($phase.Label) started, $([math]::Round((Get-NextDiskFreeGB $DriveRoot), 1)) GB free"
        $watch = [Diagnostics.Stopwatch]::StartNew()
        $result = Invoke-NextBazelClient -BazelProgram $BazelProgram -Arguments ($StartupArguments + @($phase.Args)) `
            -LogPath $log -WorkingDirectory $WorkingDirectory -DriveRoot $DriveRoot -MinFreeGB $MinFreeGB `
            -Stage $phase.Label -OutputBase $OutputBase -UserRoot $UserRoot
        $code = $result.ExitCode
        $watch.Stop()
        $Durations[$phase.Name] = [math]::Round($watch.Elapsed.TotalSeconds, 1)
        Write-Host "=== $($phase.Label) finished, exit $code, $([math]::Round($watch.Elapsed.TotalMinutes, 1)) min"
        if ($result.Stopped) {
            Write-Host "--- tail of $log"
            Get-Content -LiteralPath $log -Tail 40 | Write-Host
            $message = "Bazel phase $($phase.Label) was stopped by the disk watchdog: $($result.StopReason)"
            if (-not $result.ServerStopped -and $result.ServerStopMessage) { $message += " The Bazel server was not confirmed stopped: $($result.ServerStopMessage)" }
            throw $message
        }
        if ($code -ne 0) {
            Write-Host "--- tail of $log"
            Get-Content -LiteralPath $log -Tail 40 | Write-Host
            throw "Bazel phase $($phase.Label) failed with exit code $code; see $log"
        }
    }

    if ($SkipTests) {
        $Durations['tests'] = $null
        Write-Host '=== Tests skipped (-SkipTests)'
    } else {
        Assert-NextDiskRoom -DriveRoot $DriveRoot -MinFreeGB $MinFreeGB -Stage 'before 5-tests'
        $log = Join-Path $LogDir '5-tests.log'
        Write-Host '=== Tests started'
        $watch = [Diagnostics.Stopwatch]::StartNew()
        $result = Invoke-NextBazelClient -BazelProgram $BazelProgram -Arguments ($StartupArguments + $TestArguments) `
            -LogPath $log -WorkingDirectory $WorkingDirectory -DriveRoot $DriveRoot -MinFreeGB $MinFreeGB `
            -Stage '5-tests' -OutputBase $OutputBase -UserRoot $UserRoot
        $code = $result.ExitCode
        $watch.Stop()
        $Durations['tests'] = [math]::Round($watch.Elapsed.TotalSeconds, 1)
        Write-Host "=== Tests finished, exit $code, $([math]::Round($watch.Elapsed.TotalMinutes, 1)) min"
        if ($result.Stopped) {
            Write-Host "--- tail of $log"
            Get-Content -LiteralPath $log -Tail 40 | Write-Host
            $message = "The tests were stopped by the disk watchdog: $($result.StopReason)"
            if (-not $result.ServerStopped -and $result.ServerStopMessage) { $message += " The Bazel server was not confirmed stopped: $($result.ServerStopMessage)" }
            throw $message
        }
        if ($code -ne 0) {
            Write-Host "--- tail of $log"
            Get-Content -LiteralPath $log -Tail 40 | Write-Host
            throw "Upstream tests failed with exit code $code; see $log"
        }
    }
}

# 组包：找到 Bazel 的成品、复制到 dist、去掉 Device Hub 入口、写并核对标记文件。
# bazel info / cquery 只能在工作区目录里跑，所以这里自己进源码树再回来。
function Invoke-NextPackage {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$SourceRoot,
        [Parameter(Mandatory)][string]$BazelProgram,
        [Parameter(Mandatory)][string[]]$StartupArguments,
        [Parameter(Mandatory)][string[]]$CommonArguments,
        [Parameter(Mandatory)][string]$Target,
        [Parameter(Mandatory)][string]$LogPath,
        [Parameter(Mandatory)][string]$DistDir,
        [Parameter(Mandatory)][string]$ZipName,
        [string]$Version = 'dev',
        [Parameter(Mandatory)][string]$BaseCommit
    )
    Push-Location $SourceRoot
    try {
        $artifact = Find-NextArtifact -BazelProgram $BazelProgram -StartupArguments $StartupArguments `
            -CommonArguments $CommonArguments -Target $Target -LogPath $LogPath -ZipName $ZipName
    } finally {
        Pop-Location
    }
    Write-Host "  artifact: $($artifact.Path)"
    if ($artifact.Logged.Count) { Write-Host "  the build log agrees: $($artifact.Logged.Count) path(s)" }
    $artifactPath = Join-Path $DistDir $ZipName
    Copy-Item -LiteralPath $artifact.Path -Destination $artifactPath -Force
    # Bazel 的输出是只读的，复制时属性会带过来；后面要改这份 ZIP，先去掉只读。
    (Get-Item -LiteralPath $artifactPath).IsReadOnly = $false
    # 成品 ZIP 的根是 emulator/，Device Hub 的入口在 emulator/bin/android.exe。
    $zipResult = Remove-ZipEntry -ZipPath $artifactPath -EntryName 'emulator\bin\android.exe'
    Write-Host "  removed $($zipResult.Removed) entr$(if ($zipResult.Removed -eq 1) { 'y' } else { 'ies' }), $($zipResult.Entries) entries left"
    # 不管它在哪一层，成品里都不能再有 android.exe。
    $zipCheck = [IO.Compression.ZipFile]::OpenRead($artifactPath)
    try {
        $leftover = @($zipCheck.Entries | Where-Object { $_.Name -ieq 'android.exe' } | ForEach-Object { $_.FullName })
    } finally {
        $zipCheck.Dispose()
    }
    if ($leftover.Count) { throw "android.exe is still in the ZIP: $($leftover -join ', ')" }
    $beforeMarker = Get-ZipEntryFingerprints $artifactPath
    $marker = Add-EngineMarker -ZipPath $artifactPath -Version $Version -BaseCommit $BaseCommit
    Assert-EngineMarker -ZipPath $artifactPath -Version $Version -BaseCommit $BaseCommit
    $final = Get-ZipEntryFingerprints $artifactPath
    if ($final.Count -ne $beforeMarker.Count + 1) {
        throw "Expected one more ZIP entry after adding $($marker.Path), got $($final.Count) instead of $($beforeMarker.Count + 1)."
    }
    foreach ($name in $beforeMarker.Keys) {
        if (-not $final.Contains($name) -or $final[$name] -cne $beforeMarker[$name]) {
            throw "ZIP entry changed while adding $($marker.Path): $name"
        }
    }
    Assert-ZipEntryFingerprints -ZipPath $artifactPath -Expected $final
    $markerHash = ($final[$marker.Path] -split '\|')[0]
    Write-Host "  added $($marker.Path): version $($marker.Version), SHA-256 $markerHash"
    return [pscustomobject]@{
        Path = $artifactPath
        Artifact = $artifact.Path
        Marker = $marker
        MarkerHash = $markerHash
        Sha256 = (Get-FileHash -LiteralPath $artifactPath -Algorithm SHA256).Hash.ToLowerInvariant()
        Size = (Get-Item -LiteralPath $artifactPath).Length
    }
}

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
        Write-Host "  Version     = $Version"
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
            Write-Host ('  & ' + (Format-Command $bazelDisplay ($startup + (Get-NextTestArguments $common -StockOnly:$StockOnly))) + "  *> '$logDisplay\5-tests.log'")
        }

        Write-Host '[6/7] Package'
        $dryGroups = @(Get-NextSeriesGroups -SeriesFile $SeriesFile)
        $dryBase = Get-NextBaseCommit $dryGroups
        foreach ($project in $UpstreamProjects) {
            $dir = Join-Path $sourceDisplay ($project.Path -replace '/', '\')
            $group = $dryGroups | Where-Object { $_.Repo -ceq $project.Path }
            if ($project.Optional -and -not $group) { continue }
            $upstream = if ($group) { "$($group.base) (series base)" } else { 'HEAD' }
            Write-Host "  git -C '$dir' rev-parse HEAD   # upstream $($project.Name) ($($project.Path)): $upstream"
        }
        Write-Host ('  & ' + (Format-Command $bazelDisplay ($startup + (Get-NextDependencyArguments $common $target))))
        Write-Host ('  & ' + (Format-Command $bazelDisplay ($startup + (Get-NextLinkArguments $common $target))))
        Write-Host ('  & ' + (Format-Command $bazelDisplay ($startup + (Get-NextExecutionRootArguments))))
        Write-Host ('  & ' + (Format-Command $bazelDisplay ($startup + (Get-NextArtifactArguments $common $target))))
        Write-Host "  take the single '$ZipName' path from the cquery output (cross-check: the up-to-date: lines in '$logDisplay\4-release.log')"
        Write-Host "  copy it to '$distDisplay\$ZipName'"
        Write-Host "  remove 'emulator\bin\android.exe' from the copy, verify the other entries and that no android.exe is left"
        Write-Host "  add 'modavd-engine.json' next to emulator.exe (version '$Version', base_commit '$dryBase', SHA-256 of emulator.exe and bin/qemu-system-x86_64.exe) and read it back"
        Write-Host "  write '$distDisplay\build-next-manifest.json' (schema 2: base, groups with their head, upstream commits, selected third-party inputs, linked libraries, tree, size, SHA-256, marker, durations, Bazel version)"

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
    $initialFreeGB = Get-NextDiskFreeGB $driveRoot
    if ($initialFreeGB -lt $MinFreeGB) {
        throw "$driveRoot needs at least $MinFreeGB GB free (-MinFreeGB), now $([math]::Round($initialFreeGB, 1)) GB."
    }
    if ($output.Length -gt 60) {
        Write-Warning "OutputRoot is $($output.Length) characters long: $output. Keep it short; Bazel's generated Python programs can fail to find the interpreter on long Windows paths."
    }

    New-Item -ItemType Directory -Path $bazelUserRoot, $bazelOutputBase, $tempDir, $logDir, $distDir -Force | Out-Null

    Write-Host '=== Replay patches'
    $groups = @(Invoke-PatchReplay -SourceRoot $source -SeriesFile $SeriesFile -PatchesRoot $PatchesRoot -StockOnly:$StockOnly)
    $baseCommit = Get-NextBaseCommit $groups
    Write-Host "  goldfish base commit (for modavd-engine.json): $baseCommit"
    $upstreamCommits = @(Get-UpstreamCommits $source -Groups $groups)
    foreach ($upstream in $upstreamCommits) { Write-Host "  upstream $($upstream.name) ($($upstream.path)): $($upstream.commit)" }

    $oldEnv = @{
        BAZEL_SH = $env:BAZEL_SH
        TEMP = $env:TEMP
        TMP = $env:TMP
        TMPDIR = $env:TMPDIR
    }
    $durations = [ordered]@{}
    $bazelVersion = $null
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
        $bazelVersion = Get-NextBazelVersion $versionLines

        $phases = Get-NextBuildPhases $commonArgs $target
        Invoke-NextBazelPhases -BazelProgram $bazelProgram -StartupArguments $startupArgs -Phases $phases `
            -TestArguments (Get-NextTestArguments $commonArgs -StockOnly:$StockOnly) -LogDir $logDir -WorkingDirectory $source `
            -DriveRoot $driveRoot -MinFreeGB $MinFreeGB -OutputBase $bazelOutputBase -UserRoot $bazelUserRoot `
            -Durations $durations -SkipTests:$SkipTests
        if (Test-NextStopSignal) {
            throw "The disk watchdog stopped this run: $(Get-NextStopSignalText)"
        }

        Write-Host '=== Package'
        Push-Location $source
        try {
            $dependencyLines = @(Invoke-NextBazelCapture $bazelProgram ($startupArgs + @(Get-NextDependencyArguments $commonArgs $target)))
            $thirdPartyInputs = Get-NextThirdPartyInputs $source $bazelOutputBase $dependencyLines
            $linkedLibraries = Read-NextLinkedLibraries @(Invoke-NextBazelCapture $bazelProgram ($startupArgs + @(Get-NextLinkArguments $commonArgs $target)))
        } finally {
            Pop-Location
        }
        $package = Invoke-NextPackage -SourceRoot $source -BazelProgram $bazelProgram `
            -StartupArguments $startupArgs -CommonArguments $commonArgs -Target $target `
            -LogPath (Join-Path $logDir '4-release.log') -DistDir $distDir -ZipName $ZipName `
            -Version $Version -BaseCommit $baseCommit
        $artifactPath = $package.Path
        $marker = $package.Marker
        $markerHash = $package.MarkerHash
        $artifactHash = $package.Sha256
        $artifactSize = $package.Size

        $sumSeconds = ($durations.Values | Where-Object { $null -ne $_ } | Measure-Object -Sum).Sum
        if ($null -eq $sumSeconds) { $sumSeconds = 0 }
        $totalSeconds = [math]::Round($sumSeconds, 1)
        $manifest = [ordered]@{
            schema = 2
            engine = 'emu-main-next'
            stockOnly = [bool]$StockOnly
            bazelVersion = $bazelVersion
            groups = @(Get-NextManifestGroups $groups)
            upstream = @($upstreamCommits)
            thirdPartyInputs = $thirdPartyInputs
            linkedLibraries = $linkedLibraries
            artifact = [ordered]@{
                name = $ZipName
                size = $artifactSize
                sha256 = $artifactHash
                removedEntries = @('emulator/bin/android.exe')
                marker = [ordered]@{
                    path = $marker.Path
                    version = $marker.Version
                    sha256 = $markerHash
                    files = $marker.Hashes
                }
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
        Write-Host "  Marker: $($marker.Path), version $($marker.Version), SHA-256 $markerHash"
        Write-Host "  Manifest: $manifestPath"
        Write-Host "  Disk free: $([math]::Round((Get-NextDiskFreeGB $driveRoot), 1)) GB"
    } finally {
        foreach ($key in $oldEnv.Keys) {
            if ($null -eq $oldEnv[$key]) { Remove-Item -Path "Env:$key" -ErrorAction SilentlyContinue }
            else { Set-Item -Path "Env:$key" -Value $oldEnv[$key] }
        }
        # 本轮已经被看门狗取消、服务端也已经结束时，shutdown 只会去等同一把命令锁，跳过它。
        if (Test-NextShutdownNeeded) {
            & $bazelProgram @startupArgs @(Get-NextShutdownArguments) *> $null
        } else {
            Write-Host '=== Skipping bazel shutdown: the disk watchdog already stopped this run and its server'
        }
    }
}
