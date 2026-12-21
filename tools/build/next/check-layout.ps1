#requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$SourceRoot
)

# 只读检查 emu-main-next 的工作区入口和本地 Bazel 注册表，不调用 repo、Git 或 Bazel。
$ErrorActionPreference = 'Stop'
$root = (Get-Item -LiteralPath $SourceRoot -Force).FullName
$build = Join-Path $root 'build/bazel'

# 上游清单已有的四个入口，另加本地清单补的入口。文件复制品会在下一次同步后过期。
$links = [ordered]@{
    'MODULE.bazel'      = 'toplevel.MODULE.bazel'
    'MODULE.bazel.lock' = 'toplevel.MODULE.bazel.lock'
    '.bazelrc'          = 'toplevel.bazelrc'
    '.bazelversion'     = 'toplevel.bazelversion'
}
[xml]$manifest = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'emu-main-next.xml') -Raw
foreach ($link in $manifest.SelectNodes('/manifest/extend-project[@name="platform/build/bazel"]/linkfile')) {
    $links.Add($link.dest, $link.src)
}
foreach ($name in $links.Keys) {
    $entry = Join-Path $root $name
    $source = Join-Path $build $links[$name]
    if (-not (Test-Path -LiteralPath $source)) {
        throw "Missing build/bazel/$($links[$name]). Check the build/bazel revision."
    }
    $item = Get-Item -LiteralPath $entry -Force -ErrorAction SilentlyContinue
    if (-not $item -or -not $item.LinkTarget -or $item.ResolveLinkTarget($false).FullName -ne $source) {
        throw "Expected $name to link to build/bazel/$($links[$name]). Check the repo manifest and symlink support."
    }
}
if (-not (Test-Path -LiteralPath (Join-Path $root 'build/bzlmod/toolchain.MODULE.bazel') -PathType Leaf)) {
    throw 'Missing build/bzlmod/toolchain.MODULE.bazel. Check the build/bazel checkout.'
}

# goldfish 的 studio_stats.BUILD 会在分析通过后才发现缺文件。
$protos = Join-Path $root 'tools/analytics-library/protos/src/main/proto'
foreach ($name in 'analytics_settings', 'android_cli_stats', 'model_registry', 'google_logs_publishing', 'studio_stats') {
    if (-not (Test-Path -LiteralPath (Join-Path $protos "$name.proto") -PathType Leaf)) {
        throw "Missing $name.proto. Check the tools/analytics-library revision and sparse checkout."
    }
}

# 注册表里这两类文件由 Bazel 按字节校验。Windows 检出时转换换行会到下载依赖时才报错。
$modules = Join-Path $build 'registry/modules'
$counts = [ordered]@{ patches = 0; overlay = 0 }
foreach ($spec in Get-ChildItem -LiteralPath $modules -Filter source.json -Recurse -File) {
    $metadata = Get-Content -LiteralPath $spec.FullName -Raw | ConvertFrom-Json -AsHashtable
    foreach ($kind in @($counts.Keys)) {
        if (-not $metadata.Contains($kind)) { continue }
        foreach ($file in $metadata[$kind].GetEnumerator()) {
            $dir = Join-Path $spec.DirectoryName $kind
            $path = [IO.Path]::GetFullPath($file.Key, $dir)
            if (-not $path.StartsWith($dir + [IO.Path]::DirectorySeparatorChar, [StringComparison]::Ordinal)) {
                throw "Invalid $kind path in $($spec.FullName)."
            }
            $bytes = [IO.File]::ReadAllBytes($path)
            $hash = [Convert]::ToBase64String([Security.Cryptography.SHA256]::HashData($bytes))
            if ("sha256-$hash" -cne $file.Value) {
                $relative = [IO.Path]::GetRelativePath($root, $path)
                throw "SHA-256 mismatch in $relative. Check Git line endings and symlinks before running Bazel."
            }
            $counts[$kind]++
        }
    }
}
if (-not ($counts.patches + $counts.overlay)) { throw 'No local registry hashes found.' }
[pscustomobject]@{
    Bazel = (Get-Content -LiteralPath (Join-Path $root '.bazelversion') -Raw).Trim()
    Links = $links.Count
    Patches = $counts.patches
    Overlays = $counts.overlay
}
