#requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$SourceRoot,
    [string]$TempRoot
)

# 只为本次构建准备一个临时的 Bazel 仓库。原始源码、预编译程序和协议文件都不改。
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../../local.ps1')
$root = (Get-Item -LiteralPath $SourceRoot -Force).FullName
$temp = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath(
    (Use-Local TempRoot $TempRoot '-TempRoot'))
$common = Join-Path $root 'prebuilts/android-emulator-build/common'
$original = Join-Path $common 'netsim/proto/netsim/startup.proto'
$replacement = Join-Path $root 'tools/netsim/proto/netsim/startup.proto'

# 只替换核对过的这一对。若上游已更新，先检查是否还需要这个临时仓库。
if ((Get-FileHash -LiteralPath $original -Algorithm SHA256).Hash -ne
    '8067C2D3C89892C95173A2DD5DE66977DD1B9C6FDFF5ED6E834C653FA1A63B5F') {
    throw 'The prebuilt startup.proto changed. Recheck line endings and whether this override is still needed.'
}
if ((Get-FileHash -LiteralPath $replacement -Algorithm SHA256).Hash -ne
    '8B7D51D56BC50458ABD83EAB0D008938FDAFC4E0BAB85D150766BE6A8A8CF1F6') {
    throw 'Unexpected tools/netsim startup.proto. Check the local manifest and line endings.'
}

# 临时目录的某一级也可能是指回源码树的目录联接。逐级检查后再创建输出。
function Resolve-StagingDirectory([string]$Path) {
    $current = [IO.Path]::GetPathRoot($Path)
    foreach ($name in $Path.Substring($current.Length).Split([IO.Path]::DirectorySeparatorChar)) {
        if (-not $name) { continue }
        $current = Join-Path $current $name
        $dir = [IO.DirectoryInfo]::new($current)
        if ($dir.LinkTarget) { $current = $dir.ResolveLinkTarget($true).FullName }
    }
    return $current
}
$inputs = @($root, $common, (Join-Path $root 'tools/netsim'))
$realInputs = foreach ($dir in $inputs) { Resolve-StagingDirectory $dir }
if ((Test-Inside $temp $inputs) -or (Test-Inside (Resolve-StagingDirectory $temp) $realInputs)) {
    throw 'Choose a temporary directory outside the source checkout.'
}

# 仅展开通向 startup.proto 的四级目录。大文件和其他目录都只建链接。
$out = Join-Path $temp ('next-netsim-' + [guid]::NewGuid().ToString('N'))
$source = $common
$target = $out
foreach ($part in 'netsim', 'proto', 'netsim', 'startup.proto') {
    New-Item -ItemType Directory -Path $target | Out-Null
    foreach ($entry in Get-ChildItem -LiteralPath $source -Force) {
        if ($entry.Name -in '.git', $part) { continue }
        New-Item -ItemType SymbolicLink -Path (Join-Path $target $entry.Name) -Target $entry.FullName | Out-Null
    }
    $source = Join-Path $source $part
    $target = Join-Path $target $part
}
New-Item -ItemType SymbolicLink -Path $target -Target $replacement | Out-Null
$out
