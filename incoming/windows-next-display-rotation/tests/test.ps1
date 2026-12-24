# Run from an x64 VS developer shell. Both source trees must have the
# corresponding patches applied. Uses the Qt and clang from the window build.
param(
    [Parameter(Mandatory)][string]$WindowRoot,
    [Parameter(Mandatory)][string]$NextRoot,
    [string]$Compiler
)

$ErrorActionPreference = 'Stop'
$window = (Resolve-Path -LiteralPath $WindowRoot).Path
$next = (Resolve-Path -LiteralPath $NextRoot).Path
$qt = "$window\prebuilts\android-emulator-build\qt\windows_msvc-x86_64"
$ui = "$window\external\qemu\android\android-ui\modules\aemu-ui-qt\src\android\skin\qt"
$display = "$next\hardware\generic\goldfish\emulator\plugin\grpc\services\emulator_controller_methods"
if (!$Compiler) {
    $Compiler = "$window\prebuilts\clang\host\windows-x86\clang-r596125\bin\clang-cl.exe"
}
$work = Join-Path ([IO.Path]::GetTempPath()) ([IO.Path]::GetRandomFileName())
$null = New-Item -ItemType Directory -Path $work
$oldPath = $env:PATH
Push-Location $work
try {
    $env:PATH = "$qt\bin;$window\objs;$oldPath"
    foreach ($name in 'slots-test', 'presentation-test') {
        & $Compiler /nologo /EHsc /std:c++17 /Zc:__cplusplus /MD /O2 /utf-8 /UNDEBUG `
            /DNOMINMAX /DWIN32_LEAN_AND_MEAN /DQT_NO_DEBUG /DQT_GUI_LIB /DQT_CORE_LIB `
            /I"$ui" /I"$display" /I"$qt\include" /I"$qt\include\QtCore" /I"$qt\include\QtGui" `
            "$PSScriptRoot\$name.cpp" "/Fe:$name.exe" /link "/LIBPATH:$qt\lib" Qt6CoreAndroidEmu.lib Qt6GuiAndroidEmu.lib
        if ($LASTEXITCODE) { throw "Could not compile $name" }
        & ".\$name.exe"
        if ($LASTEXITCODE) { throw "$name failed ($LASTEXITCODE)" }
    }
} finally {
    Pop-Location
    $env:PATH = $oldPath
    Get-ChildItem -LiteralPath $work -File | Remove-Item
    Remove-Item -LiteralPath $work
}
