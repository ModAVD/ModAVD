#requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$NextSource,
    [Parameter(Mandatory)][string]$WindowSource,
    [Parameter(Mandatory)][string]$BazelProgram,
    [Parameter(Mandatory)][string]$Output,
    [Parameter(Mandatory)][string]$StreamlineSdk,
    [string]$PreparedNetsim,
    [string]$DismRoot,
    [string]$FsrSdk,
    [string]$XessSdk,
    [int]$BuildJobs = 4,
    [switch]$CaptureDiagnostics
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
if (-not $IsWindows) { throw 'A Windows C++ builder is required.' }
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
$next = (Resolve-Path $NextSource).Path
$window = (Resolve-Path $WindowSource).Path
$dest = [IO.Path]::GetFullPath($Output)
$sdk = (Resolve-Path $StreamlineSdk).Path
$lockPath = Join-Path $PSScriptRoot 'host-present-build-lock.json'
$lock = Get-Content -LiteralPath $lockPath -Raw | ConvertFrom-Json
function Assert-Hash([string]$File,[string]$Sha) {
    if ((Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash -cne $Sha.ToUpperInvariant()) { throw "SHA-256 mismatch: $File" }
}
function Git-Checked([string]$Directory,[string[]]$Arguments) {
    $result = & git -C $Directory @Arguments 2>&1
    if ($LASTEXITCODE -ne 0) { throw "git $($Arguments -join ' ') failed: $($result -join ' ')" }
    return @($result)
}
function Assert-Clean([string]$Directory,[string]$Expected) {
    $head = @(Git-Checked $Directory @('rev-parse','HEAD'))[-1].Trim()
    if ($head -cne $Expected) { throw "$Directory has unexpected base $head" }
    if (@(Git-Checked $Directory @('status','--porcelain')).Count -ne 0) { throw "Use an isolated clean source checkout: $Directory" }
}
function Apply-Incoming([string]$Directory,$Items) {
    foreach ($item in $Items) {
        $file=Join-Path $repo $item.file
        Assert-Hash $file $item.sha256
        Git-Checked $Directory @('apply','--check',$file) | Out-Null
        Git-Checked $Directory @('apply',$file) | Out-Null
    }
    Git-Checked $Directory @('diff','--check') | Out-Null
}
$series=Join-Path $repo 'patches/series.json'
$windowLock=Join-Path $repo 'tools/build/window-source-lock.json'
Assert-Hash $series $lock.next_maintained_series_sha256
Assert-Hash $windowLock $lock.window_source_lock_sha256
$version=Get-Content (Join-Path $sdk 'include/sl_version.h') -Raw
foreach ($nameValue in @(@('MAJOR','2'),@('MINOR','14'),@('PATCH','16'))) {
    if ($version -notmatch "(?m)^#define\s+SL_VERSION_$($nameValue[0])\s+$($nameValue[1])\s*$") { throw "NVIDIA Streamline SDK $($lock.streamline_sdk) is required." }
}
foreach ($file in 'sl.h','sl_dlss.h','sl_dlss_g.h') {
    if (-not (Test-Path -LiteralPath (Join-Path $sdk "include/$file") -PathType Leaf)) { throw "Official Streamline header missing: $file" }
}
foreach ($source in $lock.next_sources) { Assert-Clean (Join-Path $next $source.project) $source.base }
foreach ($source in (Get-Content $windowLock -Raw | ConvertFrom-Json).projects) {
    Assert-Clean (Join-Path $window $source.path) $source.commit
}
$drive=[IO.Path]::GetPathRoot($dest)
if ([IO.DriveInfo]::new($drive).AvailableFreeSpace/1GB -lt 60) { throw 'The official Next build requires at least 60 GB available on its output volume.' }
New-Item -ItemType Directory -Path $dest -Force | Out-Null
$paths=@{ next=$next; window=$window; dest=$dest; bazel=$BazelProgram; jobs=$BuildJobs; sdk=$sdk; dism=$DismRoot; fsr=$FsrSdk; xess=$XessSdk; repo=$repo; lock=$lock; series=$series; windowLock=$windowLock }
. (Join-Path $repo 'tools/build/next/build-next.ps1')
# The official script provides the maintained patch replay, pinned Bazel flags,
# disk watchdog, release target and artifact discovery.
$next=$paths.next; $window=$paths.window; $dest=$paths.dest; $repo=$paths.repo; $lock=$paths.lock
$series=$paths.series; $windowLock=$paths.windowLock; $sdk=$paths.sdk
$bazelExe=Resolve-Program $paths.bazel
$jobs=$paths.jobs
$check=Join-Path $repo 'tools/build/next/check-layout.ps1'
& $check -SourceRoot $next | Out-Null
Invoke-PatchReplay -SourceRoot $next -SeriesFile $series -PatchesRoot (Join-Path $repo 'patches') | Out-Null
foreach ($source in $lock.next_sources) {
    $project = Join-Path $next $source.project
    Apply-Incoming $project $source.patches
    if ($CaptureDiagnostics) { Apply-Incoming $project $source.capture_qa_patches }
}
$nextOut=Join-Path $dest 'next-build'
$userRoot=Join-Path $nextOut 'bazel-user-root'
$outputBase=Join-Path $nextOut 'output-base'
$tempDir=Join-Path $nextOut 'tmp'
$logs=Join-Path $nextOut 'logs'
New-Item -ItemType Directory -Path $userRoot,$outputBase,$tempDir,$logs -Force | Out-Null
$startup=Get-NextStartupArguments $userRoot $outputBase
$target='@goldfish//emulator:release'
$old=@{BAZEL_SH=$env:BAZEL_SH;TEMP=$env:TEMP;TMP=$env:TMP;TMPDIR=$env:TMPDIR}
try {
    $env:BAZEL_SH=Find-GitBash ''
    $env:TEMP=$tempDir; $env:TMP=$tempDir; $env:TMPDIR=$tempDir
    if ($PreparedNetsim) {
        # Reuse only an already staged netsim tree. Verify the redirected proto, its
        # source and its unchanged prebuilt counterpart before giving Bazel the path.
        $netsim=(Resolve-Path -LiteralPath $PreparedNetsim).Path
        $override=Join-Path $netsim 'netsim/proto/netsim/startup.proto'
        $original=Join-Path $next 'prebuilts/android-emulator-build/common/netsim/proto/netsim/startup.proto'
        $source=Join-Path $next 'tools/netsim/proto/netsim/startup.proto'
        Assert-Hash $original '8067c2d3c89892c95173a2dd5de66977dd1b9c6fdff5ed6e834c653fa1a63b5f'
        Assert-Hash $source '8b7d51d56bc50458abd83eab0d008938fdafc4e0bab85d150766be6a8a8cf1f6'
        Assert-Hash $override '8b7d51d56bc50458abd83eab0d008938fdafc4e0bab85d150766be6a8a8cf1f6'
        if ((Get-Item -LiteralPath $override).ResolveLinkTarget($true).FullName -ine (Get-Item -LiteralPath $source).FullName) {
            throw 'Prepared netsim startup.proto does not point to the selected source checkout.'
        }
    } else {
        $netsim=& (Join-Path $repo 'tools/build/next/stage-netsim.ps1') -SourceRoot $next -TempRoot $tempDir
    }
    $common=Get-NextCommonArguments $netsim $paths.dism $jobs
    if ($CaptureDiagnostics) {
        $common+=@($lock.next_qa_defines | ForEach-Object { "--define=${_}=1" })
    }
    Push-Location $next
    try {
        $actual=Get-NextBazelVersion @(& $bazelExe @startup version 2>&1 | ForEach-Object { "$_" })
        if ($actual -cne $lock.bazel) { throw "Expected Bazel $($lock.bazel), got $actual" }
    } finally { Pop-Location }
    $durations=[ordered]@{}
    Invoke-NextBazelPhases -BazelProgram $bazelExe -StartupArguments $startup -Phases (Get-NextBuildPhases $common $target) -TestArguments (Get-NextTestArguments $common) -LogDir $logs -WorkingDirectory $next -DriveRoot ([IO.Path]::GetPathRoot($dest)) -MinFreeGB 60 -OutputBase $outputBase -UserRoot $userRoot -Durations $durations
    Push-Location $next
    try {
        $artifact=Find-NextArtifact -BazelProgram $bazelExe -StartupArguments $startup -CommonArguments $common -Target $target -LogPath (Join-Path $logs '4-release.log') -ZipName 'sdk-repo-windows-emulator-developer.zip'
    } finally { Pop-Location }
    $hostZip=Join-Path $dest 'next-present-host.zip'
    Copy-Item -LiteralPath $artifact.Path -Destination $hostZip -Force
} finally {
    foreach ($key in $old.Keys) {
        if ($null -eq $old[$key]) { Remove-Item "Env:$key" -ErrorAction SilentlyContinue } else { Set-Item "Env:$key" $old[$key] }
    }
    if (Test-NextShutdownNeeded) { & $bazelExe @startup shutdown *> $null }
}
# Build the official Fishtank target with the actual selected SDK.
Apply-Incoming (Join-Path $window $lock.window.project) $lock.window.patches
$objs=Join-Path $window 'objs'
Push-Location (Join-Path $window 'external/qemu')
try {
    $options=@('--cmake_option',"MODAVD_HOST_FRAMEGEN_DLSS_SDK_ROOT=$sdk")
    if ($paths.fsr) { $options+=@('--cmake_option',"MODAVD_HOST_FRAMEGEN_FSR_SDK_ROOT=$($paths.fsr)") }
    if ($paths.xess) { $options+=@('--cmake_option',"MODAVD_HOST_FRAMEGEN_XESS_SDK_ROOT=$($paths.xess)") }
    $disabled=@('clean','removeleftover','compile','distribution','prebuilts','ctest','emugentest','genentriestest','coveragereport','packagesamples','zipintegrationtests','integrationtest')
    $configure=@('--out',$objs)+$options
    foreach ($task in $disabled) { $configure+=@('--task-disable',$task) }
    & python android/build/python/cmake.py @configure
    if ($LASTEXITCODE -ne 0) { throw 'Fishtank configure failed.' }
    & python (Join-Path $repo 'tools/build/fishtank.py') build --aosp $window --objs $objs
    if ($LASTEXITCODE -ne 0) { throw 'Fishtank actual build failed.' }
} finally { Pop-Location }
$install=Join-Path $objs 'distribution-fishtank/fishtank'
if (-not (Test-Path -LiteralPath (Join-Path $install 'fishtank.exe') -PathType Leaf)) { throw 'Actual Fishtank binary missing.' }
$windowOut=Join-Path $dest 'window'
Copy-Item -LiteralPath $install -Destination $windowOut -Recurse -Force
$receipt=[ordered]@{
    schema='modavd-present-host-components-v1'
    capture_diagnostics=[bool]$CaptureDiagnostics
    source_lock_sha256=(Get-FileHash $lockPath -Algorithm SHA256).Hash.ToLowerInvariant()
    window_source_lock_sha256=(Get-FileHash $windowLock -Algorithm SHA256).Hash.ToLowerInvariant()
    next_zip_sha256=(Get-FileHash $hostZip -Algorithm SHA256).Hash.ToLowerInvariant()
    fishtank_sha256=(Get-FileHash (Join-Path $windowOut 'fishtank.exe') -Algorithm SHA256).Hash.ToLowerInvariant()
    streamline_sdk=$lock.streamline_sdk
    streamline_version_header_sha256=(Get-FileHash (Join-Path $sdk 'include/sl_version.h') -Algorithm SHA256).Hash.ToLowerInvariant()
}
$receipt | ConvertTo-Json | Set-Content (Join-Path $dest 'host-components-receipt.json') -Encoding utf8
