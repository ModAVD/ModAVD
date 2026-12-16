# Copyright 2026 qiyinxi
# SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)
#
# Build the companion (x86_64) with the NDK.
#
# NOTE: each make override must be ONE pre-built string argument. Writing
# NDK_LIBS_OUT=(Join-Path ...) makes PowerShell emit two arguments and make then
# treats the path as a goal and silently builds nothing.
param(
  [string]$Ndk = $env:ANDROID_NDK_ROOT,
  [string]$OutDir,
  [switch]$Next
)
$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'build-bridge.ps1') -Part companion -Ndk $Ndk -OutDir $OutDir -Next:$Next
