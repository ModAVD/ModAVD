# 本机配置：工具里和这台电脑有关的路径（源码树、临时目录、外部输入、测试机）都从这里取，仓库里不写死。
# 读环境变量 MODAVD_TOOLS_CONFIG 指的文件；没设就读本目录的 local.psd1（不进 git，照 local.example.psd1 写）。
# 两处都没有就是空配置：参数没给、配置里也没有的路径直接报错，不猜。
#
# 用法（脚本的 param 之后）：
#   . (Join-Path $PSScriptRoot '..\local.ps1')
#   $EmuSrc = Use-Local EmuSrc $EmuSrc '-EmuSrc'
$script:ModAVDLocalFile = if ($env:MODAVD_TOOLS_CONFIG) { $env:MODAVD_TOOLS_CONFIG } else { Join-Path $PSScriptRoot 'local.psd1' }
$script:ModAVDLocal = $null

function Get-Local {
    if ($null -eq $script:ModAVDLocal) {
        if (Test-Path -LiteralPath $script:ModAVDLocalFile -PathType Leaf) {
            $script:ModAVDLocal = Import-PowerShellDataFile -LiteralPath $script:ModAVDLocalFile
        } elseif ($env:MODAVD_TOOLS_CONFIG) {
            throw "MODAVD_TOOLS_CONFIG 指的本机配置不存在 / The local config named by MODAVD_TOOLS_CONFIG does not exist: $($env:MODAVD_TOOLS_CONFIG)"
        } else {
            $script:ModAVDLocal = @{}
        }
    }
    $script:ModAVDLocal
}

# 参数给了就用参数；否则取本机配置里的 $Key（分层的用点：Regress.TestRoot）。都没有时 -Optional 返回 $null，否则报错。
# 数组照原样返回，调用方用 @(...) 接。
function Use-Local([string]$Key, $Value, [string]$Param, [switch]$Optional) {
    if ($null -ne $Value -and "$Value" -ne '') { return $Value }
    $v = Get-Local
    foreach ($k in $Key.Split('.')) {
        if ($v -is [System.Collections.IDictionary] -and $v.Contains($k)) { $v = $v[$k] } else { $v = $null; break }
    }
    if ($null -ne $v -and "$v" -ne '') { return $v }
    if ($Optional) { return $null }
    throw "没有 ${Key}：给 $Param，或者写进本机配置 $($script:ModAVDLocalFile)（照 tools\local.example.psd1） / No ${Key}: pass $Param, or put it in the local config $($script:ModAVDLocalFile) (see tools\local.example.psd1)"
}

# Optional new-engine bridge. Never fill half of an explicit pair from
# local configuration and never fall back to the classic payload.
function Resolve-NextBridgePair([string]$Engine, [string]$Bridge, [string]$Gate, [switch]$NoNextBridge) {
    if ($NoNextBridge) {
        if ($Bridge -or $Gate) { throw '-NoNextBridge 不能和显式 -NextBridgeSo/-NextGateSo 一起用' }
        Write-Host '-NoNextBridge：本次不打包新引擎执行桥双库，不读取本机配置的 NextBridgeSo/NextGateSo。'
        return
    }
    if ($Engine -and !$Bridge -and !$Gate) {
        $Bridge = Use-Local NextBridgeSo $null '-NextBridgeSo' -Optional
        $Gate = Use-Local NextGateSo $null '-NextGateSo' -Optional
    }
    if (!$Bridge -and !$Gate) { return }
    if (!$Engine -or !$Bridge -or !$Gate) { throw '-NextBridgeSo 和 -NextGateSo 要成对提供，且只能和 -NextEngine 一起用' }
    foreach ($path in $Bridge, $Gate) {
        if (!(Test-Path -LiteralPath $path -PathType Leaf)) { throw "找不到新引擎执行桥文件：$path" }
        (Get-Item -LiteralPath $path -Force).FullName
    }
}

# $Path 是 $Roots 里某一个本身或在它下面时返回那一个（不分大小写，不解析链接），否则返回 $null
function Test-Inside([string]$Path, [string[]]$Roots) {
    $p = [IO.Path]::GetFullPath($Path).TrimEnd('\', '/')
    foreach ($r in $Roots) {
        if (-not $r) { continue }
        $f = [IO.Path]::GetFullPath($r).TrimEnd('\', '/')
        if ($p -eq $f -or $p.StartsWith($f + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) { return $r }
    }
    return $null
}

function Assert-WindowOutputInputs([string]$Output, [string]$Archive, [string]$Manifest, [string]$Source) {
    # Use the same output boundary as the other -Force inputs. release_tools.py
    # also checks resolved filesystem paths and rejects links before using them.
    $fullOutput = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
    foreach ($entry in @(@('-WindowArchive', $Archive), @('-WindowManifest', $Manifest), @('-WindowSource', $Source))) {
        if (-not $entry[1]) { throw "$($entry[0]) is required for an independent window" }
        $fullInput = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($entry[1])
        if (Test-Inside $fullInput @($fullOutput)) { throw "$($entry[0]) cannot be inside the release output directory" }
        if ($entry[0] -eq '-WindowSource' -and (Test-Inside $fullOutput @($fullInput))) {
            throw 'The release output directory cannot be inside -WindowSource'
        }
    }
}
