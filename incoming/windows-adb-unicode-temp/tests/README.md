# Windows 宿主回归

只把主题顶层的 `0001-file-win32-adb-utf8-temp.patch` 导入 QEMU。此目录的 `host-gtest.patch` 是单独的测试差异，不进发版补丁系列。

在一次性 QEMU 检出里用 `git am --keep-cr` 导入产品补丁，再用 `git apply` 应用此目录的测试差异。用现有 Windows 构建树编译 `android-emu-base_unittests` 和 `android-emu-adb-interface_unittests`。在两个测试程序所在的目录、新开的 PowerShell 中运行以下命令。`ANDROID_HOME` 须指向可信的本机 SDK，包含 `platform-tools\adb.exe`。不连接设备或 adb 服务，无需创建或启动实例。

```powershell
$ErrorActionPreference = 'Stop'
if (-not $env:ANDROID_HOME -or !(Test-Path -LiteralPath (Join-Path $env:ANDROID_HOME 'platform-tools\adb.exe'))) { throw 'SDK' }
$env:ANDROID_SDK_ROOT = $env:ANDROID_HOME
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot;$PWD;$PWD\lib64"
$root = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString('N')))
$env:ANDROID_EMULATOR_LAUNCHER_DIR = (New-Item -ItemType Directory -Path (Join-Path $root.FullName 'launcher')).FullName
foreach ($name in 'ascii space', '中文 用户', '中文目录') {
    $dir = New-Item -ItemType Directory -Path (Join-Path $root.FullName $name)
    $env:TMP = $env:TEMP = $dir.FullName
    .\android-emu-base_unittests.exe '--gtest_filter=System.captureInUnicodeTempDirectory:System.runCommandWithResultsSaysHello:System.runCommandWithResultsHasExitCode:tempfile.*'
    if ($LASTEXITCODE) { throw 'capture' }
    .\android-emu-adb-interface_unittests.exe '--gtest_also_run_disabled_tests' '--gtest_filter=AdbInterfaceTest.DISABLED_hostSdkProtocolProbe'
    if ($LASTEXITCODE) { throw 'probe' }
    if (Get-ChildItem -LiteralPath $dir.FullName -Recurse -File -Force) { throw 'temp file left behind' }
}
```

每轮应分别运行并通过 7 个、1 个测试。第一个程序还会自行设置中英文目录，检查捕获输出、错误返回和空目录清理。第二个测试默认不运行：它替换的是 daemon，SDK 定位、`adb version`、协议解析和版本选择都走实际逻辑。检查了路径和版本，且要求 daemon 查询次数为零。宿主测试不能代替窗口和拖放安装回归。
