# Copyright 2026 qiyinxi
# SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)
#
# Build and run the pretranslator's host tests (bridge\pretrans without
# pt_runtime.cc) with a host C++17 compiler. No Android device, no NDK.
#
#   pwsh -File bridge\tests\pretrans\run-host-tests.ps1 [-Cxx <g++ or clang++>] [-OutDir <dir>]
#        [-Translators '<so>;<so>;...' (config_test: the real libndk_translation.so files)]
#        [-ArmElf '<an arm64 .so>' (modules_test: parse a real file)]
#        [-Only 'plan_test,format_test'] [-Jobs 4 (parallel compiles)]
#
# Exit code 0 only when every program built and every case passed.
param(
  [string]$Cxx,
  [string]$OutDir,
  [string]$Translators = $env:MODAVD_PT_TRANSLATORS,
  [string]$ArmElf = $env:MODAVD_PT_ARM_ELF,
  [string]$Only = '',
  [int]$Jobs = 4,
  [string]$SrcDir = ''
)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$pt = if ($SrcDir) { $SrcDir } else { Join-Path (Split-Path -Parent (Split-Path -Parent $here)) 'pretrans' }

if (-not $Cxx) {
  foreach ($name in 'g++', 'clang++') {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue
    if ($cmd) { $Cxx = $cmd.Source; break }
  }
}
if (-not $Cxx) { throw 'no host C++ compiler found: pass -Cxx <path to g++ or clang++>' }
if (-not $OutDir) { $OutDir = Join-Path ([IO.Path]::GetTempPath()) 'modavd-pt-tests' }
New-Item -ItemType Directory -Force $OutDir | Out-Null

$core = @('pt_format.cc', 'pt_modules.cc', 'pt_record.cc', 'pt_plan.cc') | ForEach-Object { Join-Path $pt $_ }
$tests = @('format_test', 'modules_test', 'record_test', 'plan_test', 'config_test', 'io_test')
if ($Only) {
  $want = $Only -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ }
  $unknown = $want | Where-Object { $tests -notcontains $_ }
  if ($unknown) { throw "-Only: no such test program: $($unknown -join ', ')" }
  $tests = $tests | Where-Object { $want -contains $_ }
}
$flags = @('-std=c++17', '-O2', '-g', '-Wall', '-Wextra', '-Werror', '-fno-strict-aliasing', '-pthread', "-I$pt")
$isWin = $IsWindows -or $env:OS -eq 'Windows_NT'
if ($isWin) { $flags += '-static' }

if ($Translators) { $env:MODAVD_PT_TRANSLATORS = $Translators } else { Remove-Item Env:MODAVD_PT_TRANSLATORS -ErrorAction SilentlyContinue }
if ($ArmElf) { $env:MODAVD_PT_ARM_ELF = $ArmElf } else { Remove-Item Env:MODAVD_PT_ARM_ELF -ErrorAction SilentlyContinue }

# Compile in parallel (bounded), run one after the other.
$builds = @{}
$queue = [System.Collections.Generic.Queue[string]]::new()
$tests | ForEach-Object { $queue.Enqueue($_) }
$running = @()
while ($queue.Count -gt 0 -or $running.Count -gt 0) {
  while ($queue.Count -gt 0 -and $running.Count -lt $Jobs) {
    $t = $queue.Dequeue()
    $exe = Join-Path $OutDir ($t + $(if ($isWin) { '.exe' } else { '' }))
    $src = Join-Path $here ($t + '.cc')
    $log = Join-Path $OutDir ($t + '.build.txt')
    $argList = ($flags + @('-o', $exe, $src) + $core) | ForEach-Object { '"' + $_ + '"' }
    $p = Start-Process -FilePath $Cxx -ArgumentList $argList -NoNewWindow -PassThru -RedirectStandardError $log -RedirectStandardOutput ($log + '.out')
    $running += [pscustomobject]@{ Name = $t; Proc = $p; Log = $log; Exe = $exe }
  }
  Start-Sleep -Milliseconds 200
  $still = @()
  foreach ($r in $running) {
    if ($r.Proc.HasExited) { $r.Proc.WaitForExit(); $builds[$r.Name] = $r } else { $still += $r }
  }
  $running = $still
}

$failed = 0
$summary = @()
foreach ($t in $tests) {
  $b = $builds[$t]
  if ($b.Proc.ExitCode -ne 0 -or -not (Test-Path $b.Exe)) {
    Write-Output "BUILD FAILED $t"
    Get-Content $b.Log | Select-Object -First 60 | ForEach-Object { Write-Output $_ }
    $failed++
    $summary += "RESULT $t build-failed"
    continue
  }
  $run = & $b.Exe 2>&1 | Out-String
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
