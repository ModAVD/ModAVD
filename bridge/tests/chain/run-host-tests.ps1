# Copyright 2026 qiyinxi
# SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)
#
# Build and run the chainer's host tests (bridge\chain's OS-independent part) with a
# host C++17 compiler. No Android device, no NDK.
#
#   pwsh -File bridge\tests\chain\run-host-tests.ps1 [-Cxx <g++ or clang++>] [-OutDir <dir>]
#        [-DumpDir <dir with real dumps, see dump_data.h>]
#        [-Translators 'stock=<so>;hint=<so>;b2=<so>' (probe_test, see there)]
#        [-Only 'invalidate_test,link_test' (just these programs)]
#
# Exit code 0 only when every test program built and every case passed. Cases that
# need the real dumps or the real translator files are reported as skipped when
# -DumpDir / MODAVD_CHAIN_DUMP or -Translators / MODAVD_CHAIN_TRANSLATORS is not given.
param(
  [string]$Cxx,
  [string]$OutDir,
  [string]$DumpDir = $env:MODAVD_CHAIN_DUMP,
  [string]$Translators = $env:MODAVD_CHAIN_TRANSLATORS,
  [string]$Only = ''
)
$ErrorActionPreference = 'Stop'
$here  = $PSScriptRoot
$chain = Join-Path (Split-Path -Parent (Split-Path -Parent $here)) 'chain'

if (-not $Cxx) {
  foreach ($name in 'g++', 'clang++') {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue
    if ($cmd) { $Cxx = $cmd.Source; break }
  }
}
if (-not $Cxx) { throw 'no host C++ compiler found: pass -Cxx <path to g++ or clang++>' }
if (-not $OutDir) { $OutDir = Join-Path ([IO.Path]::GetTempPath()) 'modavd-chain-tests' }
New-Item -ItemType Directory -Force $OutDir | Out-Null

$core = @('chain_scan.cc', 'chain_table.cc')
$tests = @('scan_test', 'lock_test', 'config_test', 'probe_test')
$tests += 'window_test'
$core += 'chain_patch.cc'
$tests += 'rewrite_test'
$tests += 'link_test'
$tests += 'invalidate_test'
$tests += 'publish_test'
if ($Only) {
  $want = $Only -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ }
  $unknown = $want | Where-Object { $tests -notcontains $_ }
  if ($unknown) { throw "-Only: no such test program: $($unknown -join ', ')" }
  $tests = $tests | Where-Object { $want -contains $_ }
}
$coreSrc = $core | ForEach-Object { Join-Path $chain $_ }

$flags = @('-std=c++17', '-O2', '-g', '-Wall', '-Wextra', '-Werror', '-fno-strict-aliasing')
# A MinGW build should not depend on the compiler's runtime DLLs being on PATH.
if ($IsWindows -or $env:OS -eq 'Windows_NT') { $flags += '-static' }

if ($DumpDir) { $env:MODAVD_CHAIN_DUMP = $DumpDir } else { Remove-Item Env:MODAVD_CHAIN_DUMP -ErrorAction SilentlyContinue }
if ($Translators) { $env:MODAVD_CHAIN_TRANSLATORS = $Translators } else { Remove-Item Env:MODAVD_CHAIN_TRANSLATORS -ErrorAction SilentlyContinue }

$failed = 0
$summary = @()
foreach ($t in $tests) {
  $exe = Join-Path $OutDir ($t + $(if ($IsWindows -or $env:OS -eq 'Windows_NT') { '.exe' } else { '' }))
  $src = Join-Path $here ($t + '.cc')
  $cmdArgs = $flags + @('-o', $exe, $src) + $coreSrc
  $out = & $Cxx @cmdArgs 2>&1 | Out-String
  if ($LASTEXITCODE -ne 0) {
    Write-Output "BUILD FAILED $t"
    Write-Output $out
    $failed++
    $summary += "RESULT $t build-failed"
    continue
  }
  $run = & $exe 2>&1 | Out-String
  $code = $LASTEXITCODE
  Write-Output "== $t"
  Write-Output $run.TrimEnd()
  $line = ($run -split "`n" | Where-Object { $_ -like 'RESULT *' } | Select-Object -Last 1)
  if ($code -ne 0 -or -not $line) { $failed++ }
  $summary += $(if ($line) { $line.Trim() } else { "RESULT $t no-result exit=$code" })
}
Write-Output '== summary'
$summary | ForEach-Object { Write-Output $_ }
$cases = 0; $passed = 0; $bad = 0; $skipped = 0
foreach ($s in $summary) {
  if ($s -match 'cases=(\d+) passed=(\d+) failed=(\d+) skipped=(\d+)') {
    $cases += [int]$Matches[1]; $passed += [int]$Matches[2]; $bad += [int]$Matches[3]; $skipped += [int]$Matches[4]
  }
}
Write-Output "TOTAL programs=$($tests.Count) cases=$cases passed=$passed failed=$bad skipped=$skipped compiler=$(Split-Path -Leaf $Cxx)"
if ($failed -ne 0) { exit 1 }
exit 0
