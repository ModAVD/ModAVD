# test-bridge-sync.ps1 把本文件复制到每个用例的临时根目录。只响应脚本用到的命令。
$ErrorActionPreference = 'Stop'
$trace = Join-Path $PSScriptRoot 'trace.log'
$mode = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'case.txt'))
$hash = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'fixture.sha'))

function Write-Trace([string]$Step) {
    [IO.File]::AppendAllText($trace, $Step + [Environment]::NewLine)
}

if ($args[0] -ne '-P' -or $args[1] -ne '36199') { exit 51 }
if ($args[2] -eq 'devices') { 'emulator-36100 device'; exit 0 }
if ($args[2] -ne '-s' -or $args[3] -ne 'emulator-36100') { exit 52 }

switch ($args[4]) {
    'emu' { $PSScriptRoot; exit 0 }
    'get-state' { 'device'; exit 0 }
    'logcat' { 'shim-ctor OK version=3 wrapped=true'; exit 0 }
    'root' { exit 0 }
    'remount' { exit 0 }
    'reboot' { Write-Trace 'reboot'; exit 0 }
    'push' { exit 0 }
    'pull' {
        $path = [IO.Path]::GetFullPath($args[6])
        if (-not $path.StartsWith($PSScriptRoot + '\', [StringComparison]::OrdinalIgnoreCase)) { exit 53 }
        Write-Trace 'backup'
        [IO.File]::WriteAllText($path, 'build.prop')
        exit 0
    }
    'shell' { }
    default { Write-Trace 'unexpected-command'; exit 54 }
}

switch -Wildcard ($args[5]) {
    'su 0 sh */probe.sh' {
        $initial = -not (Test-Path -LiteralPath $trace)
        Write-Trace 'probe'
        'release=14'; 'sdk=34'; 'abilist=x86_64,arm64-v8a'
        'binfmt_arm64_exe=enabled'; 'binfmt_arm64_dyn=enabled'
        'prop_running=libmodavd_bridge.so'; 'vp=/vendor/build.prop'
        if ($initial -and $mode -in 'fresh','property') { 'vp_ours=0'; 'vp_any=0' }
        else { 'vp_ours=1'; 'vp_any=1' }
        if ($initial -and $mode -eq 'fresh') { exit 0 }
        foreach ($key in 'shim','gate','rc') {
            $sha = $hash
            if ($initial -and $mode -notin 'current','force','property' -and
                ($mode -ne 'single' -or $key -eq 'gate')) { $sha = '0' * 64 }
            if ($mode -eq 'mismatch' -and -not $initial -and $key -eq 'gate') { $sha = 'f' * 64 }
            $key + '_sha=' + $sha
            $key + '_mode=644'
            if ($key -eq 'rc') { 'rc_ctx=u:object_r:system_file:s0' }
            else { $key + '_ctx=u:object_r:system_lib_file:s0' }
        }
    }
    'su 0 sh */wtest.sh' { 'w_system_lib64=1'; 'w_system_etc_init=1'; 'w_vendor=1' }
    'su 0 sh */prop-add.sh' { Write-Trace 'prop'; 'OK: already present' }
    'chmod 644 *' { $hash }
    'mv -f *' {
        if ($mode -eq 'renamefail') { Write-Trace 'failed-mv'; exit 8 }
        Write-Trace 'mv'
    }
    'sync' {
        Write-Trace 'sync'
        if ($mode -eq 'syncfail') { 'guest-error'; exit 7 }
    }
    'getprop sys.boot_completed' { '1' }
    'mkdir *' { }
    'rm -f *' { }
    default { Write-Trace 'unexpected-shell'; exit 55 }
}
exit 0
