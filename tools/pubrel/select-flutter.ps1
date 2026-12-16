# Optional input for release.ps1 and release-chain.ps1. Resolve once, before the chain decides whether to reuse a package.
param(
    [Parameter(Mandatory)][string]$Source,
    [Parameter(Mandatory)][string]$Python,
    [Parameter(Mandatory)][string]$Root
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$previous = [Console]::OutputEncoding
try {
    [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
    $helper = Join-Path $PSScriptRoot 'release_tools.py'
    $result = (& $Python -I -X utf8 $helper flutter-select --community-flutter $Source --output $Root 2>&1 | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) { throw $result }
    $selection = $result | ConvertFrom-Json
    if (-not $selection.path -or -not $selection.pin) { throw '缺少已核对的 ZIP 或指纹' }
    Write-Host "社区版 FlutterUI：$($selection.pin)（$($selection.path)）"
    $selection
} catch {
    Write-Warning "社区版 FlutterUI：取不到或核不过，包里不带（$($_.Exception.Message)）"
} finally {
    [Console]::OutputEncoding = $previous
}
