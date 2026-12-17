# Copyright 2026 qiyinxi
# SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)
#
# Internal common path for build-nbshim.ps1 and build-companion.ps1.
param(
  [Parameter(Mandatory)][ValidateSet('nbshim', 'companion')][string]$Part,
  [string]$Ndk,
  [string]$OutDir,
  [switch]$Next
)
$ErrorActionPreference = 'Stop'
if (-not $Ndk) { throw 'Set ANDROID_NDK_ROOT to Android NDK r27c or pass -Ndk' }
$ndkBuild = Join-Path $Ndk 'ndk-build.cmd'
$readelf = Join-Path $Ndk 'toolchains\llvm\prebuilt\windows-x86_64\bin\llvm-readelf.exe'
foreach ($tool in @($ndkBuild, $readelf)) {
  if (-not (Test-Path -LiteralPath $tool -PathType Leaf)) { throw "Missing NDK tool: $tool" }
}
$src = Join-Path (Split-Path -Parent $PSScriptRoot) $Part
$module = 'modavd_bridge'
if ($Part -eq 'companion') { $module = if ($Next) { 'modavd_gate_next' } else { 'modavd_gate' } }
$mode = if ($Next) { 'next' } else { 'classic' }
if (-not $OutDir) {
  $parent = if ($Next) { 'modavd-nbbridge-next' } else { 'modavd-nbbridge' }
  $OutDir = Join-Path (Join-Path $env:TEMP $parent) $Part
}
$OutDir = (New-Item -ItemType Directory -Force -Path $OutDir).FullName
# Each make override must be passed as a single string. Always pass the
# flavour explicitly, even when the environment happens to contain a value.
$makeArgs = @(
  '-C', (Join-Path $src 'jni'),
  ('NDK_PROJECT_PATH=' + $src),
  ('NDK_LIBS_OUT=' + (Join-Path $OutDir 'libs')),
  ('NDK_OUT=' + (Join-Path $OutDir "obj-$mode")),
  ('MODAVD_NEXT=' + [int]$Next.IsPresent),
  'APP_ABI=x86_64', ('APP_MODULES=' + $module)
)
& $ndkBuild @makeArgs 2>&1 | Out-String -Width 200
if ($LASTEXITCODE -ne 0) { throw "$Part build failed (exit $LASTEXITCODE)" }

$so = Join-Path $OutDir "libs\x86_64\lib$module.so"
if (-not (Test-Path -LiteralPath $so -PathType Leaf)) { throw "Missing artifact: $so" }
& python -I -B (Join-Path $PSScriptRoot 'audit_bridge.py') $readelf $Part $mode $so
if ($LASTEXITCODE -ne 0) { throw "$Part ELF audit failed (exit $LASTEXITCODE)" }
Write-Output "OK $((Get-Item -LiteralPath $so).Length) bytes  md5=$((Get-FileHash -LiteralPath $so -Algorithm MD5).Hash.ToLower())"
Write-Output "sha256=$((Get-FileHash -LiteralPath $so -Algorithm SHA256).Hash.ToLower())"
Write-Output $so
