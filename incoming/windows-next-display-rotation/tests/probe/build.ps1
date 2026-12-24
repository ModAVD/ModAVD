# A test APK with no permissions. Requires a JDK, Android SDK build tools
# and android.jar (API 34). Run from PowerShell 7 on Windows.
param(
    [Parameter(Mandatory)][string]$BuildTools,
    [Parameter(Mandatory)][string]$AndroidJar,
    [Parameter(Mandatory)][string]$Out
)

$ErrorActionPreference = 'Stop'
$tools = (Resolve-Path -LiteralPath $BuildTools).Path
$jar = (Resolve-Path -LiteralPath $AndroidJar).Path
$work = (New-Item -ItemType Directory -Path $Out).FullName
Push-Location $work
try {
    $null = New-Item -ItemType Directory -Path 'classes', 'dex'
    & javac.exe --release 8 -encoding UTF-8 -classpath $jar -d classes "$PSScriptRoot\RotationProbe.java"
    if ($LASTEXITCODE) { throw 'javac failed' }
    $files = Get-ChildItem classes -Filter '*.class' -Recurse | Select-Object -ExpandProperty FullName
    & "$tools\d8.bat" --lib $jar --min-api 33 --output dex $files
    if ($LASTEXITCODE) { throw 'd8 failed' }
    & "$tools\aapt.exe" package --min-sdk-version 33 --target-sdk-version 34 `
        -M "$PSScriptRoot\AndroidManifest.xml" -I $jar -F plain.apk dex
    if ($LASTEXITCODE) { throw 'aapt failed' }
    & "$tools\zipalign.exe" 4 plain.apk aligned.apk
    if ($LASTEXITCODE) { throw 'zipalign failed' }
    # Sign this build only. Use the same APK for all comparison runs.
    $pass = [guid]::NewGuid().ToString('N')
    & keytool.exe -genkeypair -keystore probe.p12 -storetype PKCS12 -storepass $pass `
        -alias probe -keyalg RSA -keysize 2048 -validity 365 -dname 'CN=Rotation Probe'
    if ($LASTEXITCODE) { throw 'keytool failed' }
    & "$tools\apksigner.bat" sign --ks probe.p12 --ks-pass "pass:$pass" --out rotation.apk aligned.apk
    if ($LASTEXITCODE) { throw 'apksigner failed' }
    Write-Output (Join-Path $work 'rotation.apk')
} finally {
    if (Test-Path -LiteralPath 'probe.p12') { Remove-Item -LiteralPath 'probe.p12' }
    Pop-Location
}
