# Copyright 2026 qiyinxi
# SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)
#
# Builds the launch prefetch tool modavd-prefetch for an x86_64 guest (Android NDK r27c, API 28), after the host tests
# of its logic (pfcore.h) have passed.
#
#   pwsh -File prefetch\scripts\build-prefetch.ps1 [-Ndk <NDK r27c>] [-OutDir <dir>] [-HostCc <gcc>]
#   pwsh -File prefetch\scripts\build-prefetch.ps1 -HostTests          host tests only (no NDK needed)
#
# Host tests: tests\pfhost.c built with a host C compiler (gcc or MinGW gcc; -HostCc, default gcc from PATH), its
# built-in asserts, then tests\test_pfcore.py (400 fixed-seed cases against an independent Python implementation).
# Output: <OutDir>\modavd-prefetch (stripped) and <OutDir>\pfhost(.exe); OutDir defaults to %TEMP%\modavd-prefetch,
# where tools\gate\stage-payload.ps1 looks for the tool when it is not told otherwise.
param(
  [string]$Ndk = $env:ANDROID_NDK_ROOT,
  [string]$OutDir,
  [string]$HostCc = 'gcc',
  [string]$Python,
  [int]$Cases = 400,
  [switch]$HostTests,
  [switch]$SkipHostTests
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot            # prefetch
$src = Join-Path $root 'src'
$tests = Join-Path $root 'tests'
if (-not $OutDir) { $OutDir = Join-Path ([IO.Path]::GetTempPath()) 'modavd-prefetch' }
New-Item -ItemType Directory -Force $OutDir | Out-Null

if (-not $SkipHostTests) {
  $exe = Join-Path $OutDir ($IsWindows -or $env:OS -eq 'Windows_NT' ? 'pfhost.exe' : 'pfhost')
  # gnu11 as for the guest: glibc hides strdup under plain c11
  & $HostCc -std=gnu11 -g -O1 -Wall -Wextra -Werror -o $exe (Join-Path $tests 'pfhost.c')
  if ($LASTEXITCODE -ne 0) { throw "host test build failed (exit $LASTEXITCODE)" }
  & $exe selftest
  if ($LASTEXITCODE -ne 0) { throw "pfhost selftest failed (exit $LASTEXITCODE)" }
  # on Windows python3 is often only the Store's placeholder
  if (-not $Python) { $Python = ($IsWindows -or $env:OS -eq 'Windows_NT') ? 'python' : 'python3' }
  $env:PFHOST = $exe
  try { & $Python -I (Join-Path $tests 'test_pfcore.py') $Cases } finally { Remove-Item Env:PFHOST }
  if ($LASTEXITCODE -ne 0) { throw "differential test failed (exit $LASTEXITCODE)" }
}
if ($HostTests) { return }

if (-not $Ndk) { throw 'Android NDK not given: set ANDROID_NDK_ROOT to an NDK r27c, or pass -Ndk' }
$hostTag = ($IsWindows -or $env:OS -eq 'Windows_NT') ? 'windows-x86_64' : ($IsMacOS ? 'darwin-x86_64' : 'linux-x86_64')
$bin = Join-Path $Ndk "toolchains/llvm/prebuilt/$hostTag/bin"
$ext = $hostTag -eq 'windows-x86_64' ? '.exe' : ''
$clang = Join-Path $bin "clang$ext"
$strip = Join-Path $bin "llvm-strip$ext"
if (-not (Test-Path -LiteralPath $clang)) { throw "clang not found: $clang (pass -Ndk or set ANDROID_NDK_ROOT)" }
$out = Join-Path $OutDir 'modavd-prefetch'
# bionic only (libc, libdl): no libc++, nothing else to ship or to license
& $clang --target=x86_64-linux-android28 -std=gnu11 -O2 -Wall -Wextra -Werror -fstack-protector-strong -D_FORTIFY_SOURCE=2 `
  -o $out (Join-Path $src 'prefetch.c') '-Wl,--gc-sections'
if ($LASTEXITCODE -ne 0) { throw "guest build failed (exit $LASTEXITCODE)" }
& $strip $out
if ($LASTEXITCODE -ne 0) { throw "llvm-strip failed (exit $LASTEXITCODE)" }
Write-Output "OK $((Get-Item $out).Length) bytes  sha256=$((Get-FileHash $out -Algorithm SHA256).Hash.ToLower())"
Write-Output $out
