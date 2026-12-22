# SPDX-License-Identifier: Apache-2.0
param(
  [Parameter(Mandatory)][string]$Ndk,
  [Parameter(Mandatory)][string]$OutDir
)
$ErrorActionPreference = 'Stop'
$ndk = (Resolve-Path -LiteralPath $Ndk).Path
$ndkBuild = Join-Path $ndk 'ndk-build.cmd'
$readelf = Join-Path $ndk 'toolchains\llvm\prebuilt\windows-x86_64\bin\llvm-readelf.exe'
if (!(Test-Path -LiteralPath $ndkBuild -PathType Leaf) -or !(Test-Path -LiteralPath $readelf -PathType Leaf)) {
  throw 'Android NDK for Windows not found'
}
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$out = [IO.Path]::GetFullPath($OutDir)
if ($out.Equals($root, [StringComparison]::OrdinalIgnoreCase) -or $out.StartsWith($root.TrimEnd('\')+'\', [StringComparison]::OrdinalIgnoreCase)) {
  throw 'Place output outside the source checkout'
}
$null = New-Item -ItemType Directory -Force -Path $out
$makeArgs = @('-C', (Join-Path $PSScriptRoot 'jni'),
  ('NDK_PROJECT_PATH='+$PSScriptRoot), ('NDK_APPLICATION_MK='+(Join-Path $PSScriptRoot 'jni\Application.mk')),
  ('NDK_LIBS_OUT='+(Join-Path $out 'libs')), ('NDK_OUT='+(Join-Path $out 'obj')))
& $ndkBuild @makeArgs
if ($LASTEXITCODE -ne 0) { throw "Native build failed: $LASTEXITCODE" }
foreach ($abi in @('x86_64','arm64-v8a')) {
  $so = Join-Path $out "libs\$abi\libmodavd_unity_refresh.modavdunity.so"
  if (!(Test-Path -LiteralPath $so -PathType Leaf)) { throw "Missing $abi result" }
  & $readelf --file-header --program-headers --dynamic --dyn-syms $so
  if ($LASTEXITCODE -ne 0) { throw "Invalid $abi ELF" }
  Write-Output ("{0}  {1}/libmodavd_unity_refresh.modavdunity.so" -f (Get-FileHash -LiteralPath $so -Algorithm SHA256).Hash.ToLower(),$abi)
}
