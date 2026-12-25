param(
 [Parameter(Mandatory)][string]$QemuSource,
 [Parameter(Mandatory)][string]$StreamlineSdk,
 [Parameter(Mandatory)][string]$Output
)
$ErrorActionPreference='Stop'
if(Test-Path -LiteralPath $Output){throw 'Use a fresh independent output directory'}
$qt=Join-Path $QemuSource 'android/android-ui/modules/aemu-ui-qt/src/android/skin/qt'
$sdk=Join-Path $StreamlineSdk 'include'
if(!(Test-Path -LiteralPath "$qt/host-dlss-sr.cpp") -or !(Test-Path -LiteralPath "$sdk/sl_dlss.h")){throw 'Matching QEMU source and official SDK are required'}
Get-Command cl.exe -ErrorAction Stop|Out-Null
Get-Command link.exe -ErrorAction Stop|Out-Null
New-Item -ItemType Directory -Path $Output|Out-Null
$dst=(Resolve-Path -LiteralPath $Output).Path
$src=Join-Path $PSScriptRoot receiver
$flags=@('/nologo','/utf-8','/std:c++17','/EHsc','/O2','/W3','/DMODAVD_HOST_DLSS_SR=1','/DMODAVD_HOST_OWNED_QA_FRAME_INPUT=1',"/I$sdk","/I$qt")
foreach($name in @('receiver-main','owned-qa-fishtank-receiver','host-owned-qa-dlss-sr','dlss-host-presenter')){
 & cl.exe @flags /c "$src/$name.cpp" "/Fo:$dst/$name.obj"
 if($LASTEXITCODE){throw "Receiver compilation failed: $name"}
}
& cl.exe @flags /c "$qt/host-dlss-sr.cpp" "/Fo:$dst/host-dlss-sr.obj"
if($LASTEXITCODE){throw 'DLSS SR dependency compilation failed'}
& link.exe /nologo "$dst/receiver-main.obj" "$dst/owned-qa-fishtank-receiver.obj" "$dst/host-owned-qa-dlss-sr.obj" "$dst/dlss-host-presenter.obj" "$dst/host-dlss-sr.obj" dxgi.lib d3d12.lib user32.lib "/OUT:$dst/owned-qa-receiver.exe"
if($LASTEXITCODE){throw 'Owned receiver linking failed'}
Get-FileHash -LiteralPath "$dst/owned-qa-receiver.exe"
