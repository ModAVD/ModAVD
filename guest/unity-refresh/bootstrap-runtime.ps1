# SPDX-License-Identifier: Apache-2.0
param(
    [Parameter(Mandatory=$true)][string]$RuntimeDir,
    [string]$CancelFile,
    [switch]$VerifyOnly
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$RuntimeDir = [IO.Path]::GetFullPath($RuntimeDir)
$Pins = [Collections.Generic.Dictionary[string,string]]::new([StringComparer]::Ordinal)
foreach ($line in Get-Content -LiteralPath (Join-Path $PSScriptRoot 'runtime.SHA256SUMS.txt')) {
    if ($line -cnotmatch '^([0-9a-f]{64})  ([A-Za-z0-9_./-]+)$' -or $Matches[2].Split('/') -contains '..') {
        throw 'Invalid runtime integrity manifest.'
    }
    $Pins.Add($Matches[2], $Matches[1])
}
function Test-Cancel {
    if ($CancelFile -and (Test-Path -LiteralPath $CancelFile)) { throw 'Runtime preparation cancelled.' }
}
function Verify-Runtime([string]$dir) {
    if (!(Test-Path -LiteralPath $dir -PathType Container)) { throw 'Optional runtime is not installed.' }
    $todo = [Collections.Generic.Stack[string]]::new()
    $todo.Push($dir)
    $count = 0
    while ($todo.Count) {
        Test-Cancel
        $base = $todo.Pop()
        $node = Get-Item -LiteralPath $base -Force
        if ($node.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Linked runtime directory.' }
        foreach ($item in Get-ChildItem -LiteralPath $base -Force) {
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Linked runtime entry.' }
            if ($item.PSIsContainer) { $todo.Push($item.FullName); continue }
            $name = $item.FullName.Substring($dir.Length + 1).Replace('\', '/')
            if (!$Pins.ContainsKey($name) -or (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash.ToLowerInvariant() -cne $Pins[$name]) {
                throw 'Optional runtime integrity failed.'
            }
            $count++
        }
    }
    if ($count -ne $Pins.Count) { throw 'Optional runtime is incomplete.' }
}
function Fetch-Pinned([string]$name,[string]$url,[string]$sha,[string]$dir) {
    Test-Cancel
    $file = Join-Path $dir $name
    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $file -TimeoutSec 180
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant() -cne $sha) {
        throw "Official archive integrity failed: $name"
    }
    Test-Cancel
}
$stage = $null
$lock = $null
$locked = $false
try {
    if ($VerifyOnly -or (Test-Path -LiteralPath $RuntimeDir)) {
        Verify-Runtime $RuntimeDir
    } else {
        Test-Cancel
        $parent = Split-Path -Parent $RuntimeDir
        [IO.Directory]::CreateDirectory($parent) | Out-Null
        $digest = [Security.Cryptography.SHA256]::Create()
        try { $key = [BitConverter]::ToString($digest.ComputeHash([Text.Encoding]::UTF8.GetBytes($RuntimeDir.ToUpperInvariant()))).Replace('-','') }
        finally { $digest.Dispose() }
        $lock = [Threading.Mutex]::new($false, "Local\ModAVD-UnityRuntime-$key")
        try { $locked = $lock.WaitOne(0) } catch [Threading.AbandonedMutexException] { $locked = $true }
        if (!$locked) { throw 'Runtime preparation is already running.' }
        if (Test-Path -LiteralPath $RuntimeDir) {
            Verify-Runtime $RuntimeDir
        } else {
            $stage = Join-Path $parent ('.unity-runtime-' + [Guid]::NewGuid().ToString('N'))
            [IO.Directory]::CreateDirectory($stage) | Out-Null
            $pythonZip = 'python-3.14.11-embed-amd64.zip'
            Fetch-Pinned $pythonZip 'https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip' '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964' $stage
            Fetch-Pinned 'frida-17.32.1-cp37-abi3-win_amd64.whl' 'https://files.pythonhosted.org/packages/ab/f2/effa1fb0b1a8c2428e64aa2d5a760058287f0f58bc01a77732f98bca5a8d/frida-17.32.1-cp37-abi3-win_amd64.whl' '93ad6ddb85f93373fdd3fc93981c3e8f373e97e4d617968fa1682ab267e9f912' $stage
            Fetch-Pinned 'frida-server-17.32.1-android-x86_64.xz' 'https://github.com/frida/frida/releases/download/17.32.1/frida-server-17.32.1-android-x86_64.xz' '8f3ae0a4218fb02122ff5a193597d65c301538010ecceaa30b6e2a342c6dd2bb' $stage
            # The exact pinned official flat CPython ZIP is the only archive
            # opened before starting the verified embedded interpreter.
            $boot = Join-Path $stage 'bootstrap'
            Expand-Archive -LiteralPath (Join-Path $stage $pythonZip) -DestinationPath $boot
            $python = Join-Path $boot 'python.exe'
            if ((Get-FileHash -LiteralPath $python -Algorithm SHA256).Hash.ToLowerInvariant() -cne $Pins['python.exe']) { throw 'Bootstrap interpreter integrity failed.' }
            Test-Cancel
            $built = Join-Path $stage 'runtime'
            & $python -I -B (Join-Path $PSScriptRoot 'build_runtime.py') $stage $built
            if ($LASTEXITCODE -ne 0) { throw 'Pinned runtime assembly failed.' }
            Verify-Runtime $built
            Test-Cancel
            [IO.Directory]::Move($built, $RuntimeDir)
        }
    }
    @{ok=$true;state='ready';message='Optional runtime verified.'} | ConvertTo-Json -Compress
} catch {
    @{ok=$false;state='unavailable';message=$_.Exception.Message} | ConvertTo-Json -Compress
    exit 1
} finally {
    if ($stage) {
        # Only our freshly allocated private staging folder may be removed.
        $safe = [IO.Path]::GetFullPath($stage)
        $expectedParent = [IO.Path]::GetFullPath($parent).TrimEnd('\') + '\'
        if ($safe.StartsWith($expectedParent,[StringComparison]::OrdinalIgnoreCase) -and [IO.Path]::GetFileName($safe) -cmatch '^\.unity-runtime-[0-9a-f]{32}$' -and (Test-Path -LiteralPath $safe)) {
            Remove-Item -LiteralPath $safe -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
    if ($locked) { $lock.ReleaseMutex() }
    if ($lock) { $lock.Dispose() }
}
