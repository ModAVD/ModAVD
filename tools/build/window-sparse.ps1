#requires -Version 7.0
<#
窗口程序 fishtank.exe 的精简检出：Qt、common、clang 三个预编译项目只检出 Windows 编译要的部分（git 稀疏检出，非 cone 模式）。
Slim checkout for the window program fishtank.exe: check out only what the Windows build needs from the Qt, common and
clang prebuilt projects (git sparse checkout, non-cone patterns).

  pwsh -NoProfile -File tools/build/window-sparse.ps1 -Root E:\aosp [-WhatIf]
  pwsh -NoProfile -File tools/build/window-sparse.ps1 -Root E:\aosp -Disable     # 恢复完整检出 / back to a full checkout

- Qt：根目录的文件、deps\、windows_msvc-x86_64\（约 3.2 GB，完整约 16.8 GB）
- common：去掉各库下的 linux*、darwin* 子目录（约 0.8 GB，完整约 9.1 GB）
- clang：根目录的文件、toolchain-prebuilts\ 和 external/qemu/android/build/toolchains.json 指定的那个版本（约 0.9 GB，完整约 4.8 GB）

只改这三个项目自己 .git 里的稀疏设置，不碰别的；工作区有没提交的改动就停。repo sync 之后设置还在（git 自己记）。
Only the sparse settings of these three projects change; a project with uncommitted changes stops the script.
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    # repo 检出的根目录（.repo 所在的那一层） / the repo checkout root (where .repo is)
    [Parameter(Mandatory)][string]$Root,
    # 关掉稀疏检出，恢复完整检出 / turn sparse checkout off again
    [switch]$Disable
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$Root = [IO.Path]::GetFullPath($Root)
$git = (Get-Command git -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source

function Get-SparsePlan([string]$root) {
    $toolchains = Join-Path $root 'external\qemu\android\build\toolchains.json'
    if (-not (Test-Path -LiteralPath $toolchains -PathType Leaf)) { throw "找不到 / missing $toolchains：先 repo sync external/qemu" }
    $clang = [string](Get-Content -LiteralPath $toolchains -Raw | ConvertFrom-Json).clang
    if ($clang -notmatch '^clang-r[0-9a-z]+$') { throw "toolchains.json 的 clang 版本不对 / bad clang version in toolchains.json: '$clang'" }
    [ordered]@{
        'prebuilts/android-emulator-build/qt'     = @('/*', '!/*/', '/deps/', '/windows_msvc-x86_64/')
        'prebuilts/android-emulator-build/common' = @('/*', '!/*/linux*/', '!/*/darwin*/', '!/*/aarch64-linux/')
        'prebuilts/clang/host/windows-x86'        = @('/*', '!/*/', '/toolchain-prebuilts/', "/$clang/")
    }
}

function Invoke-ProjectGit([string]$dir, [string[]]$argv, [string]$stdin) {
    if ($PSBoundParameters.ContainsKey('stdin')) { $out = $stdin | & $git -C $dir @argv 2>&1 } else { $out = & $git -C $dir @argv 2>&1 }
    if ($LASTEXITCODE) { throw "git -C $dir $($argv -join ' ') 失败 / failed ($LASTEXITCODE): $($out -join ' ')" }
    $out
}

if (-not (Test-Path -LiteralPath (Join-Path $Root '.repo') -PathType Container)) { throw "$Root 不是 repo 检出的根目录（没有 .repo） / not a repo checkout root" }
$plan = Get-SparsePlan $Root
foreach ($rel in $plan.Keys) {
    $dir = Join-Path $Root ($rel -replace '/', '\')
    if (-not (Test-Path -LiteralPath $dir -PathType Container)) { throw "缺项目 / missing project: $rel" }
    $dirty = Invoke-ProjectGit $dir @('status', '--porcelain', '--untracked-files=no')
    if ($dirty) { throw "$rel 有没提交的改动，先处理 / has uncommitted changes: $($dirty -join '; ')" }
    if ($Disable) {
        if ($PSCmdlet.ShouldProcess($rel, '恢复完整检出 / disable sparse checkout')) { Invoke-ProjectGit $dir @('sparse-checkout', 'disable') | Out-Null; Write-Host "$rel：完整检出 / full checkout" }
        continue
    }
    $patterns = $plan[$rel]
    if ($PSCmdlet.ShouldProcess($rel, "稀疏检出 / sparse checkout: $($patterns -join ' ')")) {
        Invoke-ProjectGit $dir @('sparse-checkout', 'set', '--no-cone', '--stdin') (($patterns -join "`n") + "`n") | Out-Null
        Write-Host "$rel：$($patterns -join ' ')"
    }
}
