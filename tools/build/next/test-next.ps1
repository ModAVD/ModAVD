#requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Work,
    [string]$SourceRoot
)

# 只在全新目录里构造小型样本，保留结果供检查。可选的真实检出只用来读两份协议文件。
$ErrorActionPreference = 'Stop'
$layout = Join-Path $PSScriptRoot 'check-layout.ps1'
$stage = Join-Path $PSScriptRoot 'stage-netsim.ps1'
$base = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Work)
if (Test-Path -LiteralPath $base) { throw 'Use a new work directory.' }
New-Item -ItemType Directory -Path $base | Out-Null

function Assert-NextFailure([scriptblock]$Run, [string]$Message) {
    try {
        & $Run | Out-Null
    } catch {
        if (-not $_.Exception.Message.Contains($Message)) { throw }
        return
    }
    throw "Expected an error containing '$Message'."
}

# 预期值独立于本地清单，删错或改错一条链接也要被测出来。
$links = @{
    'MODULE.bazel' = 'toplevel.MODULE.bazel'
    'MODULE.bazel.lock' = 'toplevel.MODULE.bazel.lock'
    '.bazelrc' = 'toplevel.bazelrc'
    '.bazelversion' = 'toplevel.bazelversion'
    'BUILD.bazel' = 'toplevel.BUILD.bazel'
    'REPO.bazel' = 'toplevel.REPO.bazel'
    'vendor.MODULE.bazel' = 'bzlmod/aosp.MODULE.bazel'
    'build/bzlmod' = 'bzlmod'
}

$root = Join-Path $base 'source [1]'
$build = Join-Path $root 'build/bazel'
$toolchain = Join-Path $build 'bzlmod/toolchain.MODULE.bazel'
$proto = Join-Path $root 'tools/analytics-library/protos/src/main/proto'
$module = Join-Path $build 'registry/modules/example/1.0'
foreach ($dir in (Split-Path $toolchain), $proto, "$module/patches", "$module/overlay/sub") {
    [IO.Directory]::CreateDirectory($dir) | Out-Null
}
[IO.File]::WriteAllText($toolchain, '')
foreach ($name in $links.Keys) {
    $target = Join-Path $build $links[$name]
    if ($name -ne 'build/bzlmod') { [IO.File]::WriteAllText($target, $name) }
    if ($name -ne 'vendor.MODULE.bazel') {
        New-Item -ItemType SymbolicLink -Path (Join-Path $root $name) -Target $target | Out-Null
    }
}
foreach ($name in 'android_cli_stats', 'model_registry', 'google_logs_publishing', 'studio_stats') {
    [IO.File]::WriteAllText("$proto/$name.proto", '')
}

$check = { & $layout -SourceRoot $root }
Assert-NextFailure $check 'Expected vendor.MODULE.bazel to link'
$vendor = Join-Path $root 'vendor.MODULE.bazel'
$actual = Join-Path $build $links['vendor.MODULE.bazel']
[IO.File]::Copy($actual, $vendor)
Assert-NextFailure $check 'Expected vendor.MODULE.bazel to link'
[IO.File]::Move($vendor, "$base/copied-vendor")
New-Item -ItemType SymbolicLink -Path $vendor -Target $actual | Out-Null
Assert-NextFailure $check 'Missing analytics_settings.proto'
[IO.File]::WriteAllText("$proto/analytics_settings.proto", '')
Assert-NextFailure $check 'No local registry hashes'

$bytes = [Text.Encoding]::UTF8.GetBytes("one`ntwo`n")
$digest = 'sha256-' + [Convert]::ToBase64String([Security.Cryptography.SHA256]::HashData($bytes))
$metadata = @{ patches = @{ 'one.patch' = $digest }; overlay = @{ 'sub/BUILD.bazel' = $digest } }
$spec = Join-Path $module 'source.json'
[IO.File]::WriteAllText($spec, ($metadata | ConvertTo-Json))
$files = "$module/patches/one.patch", "$module/overlay/sub/BUILD.bazel"
foreach ($path in $files) { [IO.File]::WriteAllBytes($path, $bytes) }
$result = & $check
if ($result.Links -ne 8 -or $result.Patches -ne 1 -or $result.Overlays -ne 1) { throw 'Wrong layout counts.' }
foreach ($path in $files) {
    [IO.File]::WriteAllText($path, "one`r`ntwo`r`n")
    Assert-NextFailure $check 'SHA-256 mismatch'
    [IO.File]::WriteAllBytes($path, $bytes)
}
$metadata.overlay = @{ '../patches/one.patch' = $digest }
[IO.File]::WriteAllText($spec, ($metadata | ConvertTo-Json))
Assert-NextFailure $check 'Invalid overlay path'
'Layout checks passed.'
if (-not $SourceRoot) { 'Skipped netsim checks (pass -SourceRoot to run them).'; return }

$prebuilt = 'prebuilts/android-emulator-build/common'
$original = "$prebuilt/netsim/proto/netsim/startup.proto"
$replacement = 'tools/netsim/proto/netsim/startup.proto'
foreach ($path in $original, $replacement) {
    $copy = Join-Path $root $path
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($copy)) | Out-Null
    [IO.File]::Copy((Join-Path $SourceRoot $path), $copy)
}
$common = Join-Path $root $prebuilt
[IO.File]::WriteAllText("$common/BUILD.bazel", '')
[IO.File]::WriteAllText("$common/netsim/proto/netsim/common.proto", '')
$workRoot = Join-Path $base 'staging [2]'
$link = Join-Path $base 'alias'
New-Item -ItemType SymbolicLink -Path $link -Target $root | Out-Null
foreach ($bad in $root, "$root/output", "$link/nested") {
    Assert-NextFailure { & $stage -SourceRoot $root -TempRoot $bad } 'outside the source'
}
$run = { & $stage -SourceRoot $root -TempRoot $workRoot }
$one = & $run
$two = & $run
if ($one -eq $two) { throw 'Reused output directory.' }
foreach ($file in 'BUILD.bazel', 'netsim/proto/netsim/common.proto', 'netsim/proto/netsim/startup.proto') {
    $want = if ($file.EndsWith('/startup.proto')) { Join-Path $root $replacement } else { Join-Path $common $file }
    if ((Get-Item -LiteralPath (Join-Path $one $file)).ResolveLinkTarget($false).FullName -ne $want) {
        throw "Unexpected mapping for $file."
    }
}
[IO.File]::AppendAllText((Join-Path $root $replacement), 'changed')
Assert-NextFailure $run 'Unexpected tools/netsim'
[IO.File]::AppendAllText((Join-Path $root $original), 'changed')
Assert-NextFailure $run 'prebuilt startup.proto changed'
'Netsim staging checks passed.'
