# 用 Windows PowerShell 5.1 或 PowerShell 7 执行本文件。无需安装 adb 或启动模拟器。
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$engine = if ($PSVersionTable.PSVersion.Major -eq 5) { 'powershell.exe' } else { 'pwsh.exe' }
$bridge = Join-Path $PSScriptRoot '..\modavd-bridge.ps1'
$temp = (Get-Item -LiteralPath ([IO.Path]::GetTempPath())).FullName
$work = Join-Path $temp ('bridge-sync-' + [guid]::NewGuid().ToString('N'))
$payload = Join-Path $work 'payload'

function Test-Install {
    param([string]$Name, [string]$Expected, [int]$ExitCode = 0, [string[]]$Options = @())

    # 重试复用失败现场，模拟文件都已换好、但还没有重启的情况。
    $caseName = if ($Name -eq 'retry') { 'syncfail' } else { $Name }
    $root = Join-Path $work $caseName
    $adb = Join-Path $root 'fake-adb.ps1'
    if ($Name -ne 'retry') {
        New-Item -ItemType Directory -Path $root | Out-Null
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'fake-adb.ps1') -Destination $adb
        [IO.File]::WriteAllText((Join-Path $root 'mas-avd.json'), '{"scriptAdbServerPort":36199,"adbServerPort":36199}')
        [IO.File]::WriteAllText((Join-Path $root 'fixture.sha'), $hash)
    }
    [IO.File]::WriteAllText((Join-Path $root 'case.txt'), $Name)
    $out = & (Join-Path $PSHOME $engine) -NoProfile -File $bridge install -Adb $adb -Root $root -Payload $payload -Serial emulator-36100 @Options
    $code = $LASTEXITCODE
    $actual = (Get-Content -LiteralPath (Join-Path $root 'trace.log')) -join ','
    if ($code -ne $ExitCode -or $actual -ne $Expected) {
        throw "$Name expected exit=$ExitCode $Expected, got exit=$code $actual"
    }
    if ($Name -eq 'syncfail' -and (($out -join ' ') -notmatch 'guest-error' -or
                                  ($out -join ' ') -notmatch '-Force -Reboot')) {
        throw 'Missing sync error or retry instructions'
    }
    Write-Host "PASS $Name"
}

New-Item -ItemType Directory -Path $work | Out-Null
try {
    New-Item -ItemType Directory -Path $payload | Out-Null
    foreach ($file in 'libmodavd_bridge.so','libmodavd_gate.so','modavd_bridge.rc') {
        [IO.File]::WriteAllText((Join-Path $payload $file), 'fixture')
    }
    $hash = (Get-FileHash -LiteralPath (Join-Path $payload 'libmodavd_gate.so')).Hash.ToLowerInvariant()
    $replaced = 'probe,mv,mv,mv,sync'
    $installed = "$replaced,probe,backup,prop,sync"
    Test-Install fresh $installed
    Test-Install single 'probe,mv,sync,probe,backup,prop,sync'
    Test-Install all $installed
    Test-Install current 'probe'
    Test-Install property 'probe,probe,backup,prop,sync'
    Test-Install force $installed -Options '-Force'
    Test-Install whatif 'probe,probe' -Options '-WhatIf'
    Test-Install reboot "$installed,reboot,probe" -Options '-Reboot'
    Test-Install renamefail 'probe,failed-mv' 1
    Test-Install mismatch "$replaced,probe" 1
    Test-Install syncfail $replaced 1 -Options '-Reboot'
    Test-Install retry "$replaced,$installed,reboot,probe" -Options '-Force','-Reboot'
} finally {
    $dir = Get-Item -LiteralPath $work
    if ($dir.Parent.FullName -eq $temp.TrimEnd('\') -and $dir.Name -match '^bridge-sync-[0-9a-f]{32}$') {
        Remove-Item -LiteralPath $dir.FullName -Recurse -Force
    }
}
