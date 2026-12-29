<#
把编好的 Windows 新引擎或窗口发到 ModAVD/ModAVDPrebuilts，再写好登记表里对应的一节。GitHub 编不了的成品都放那里，
发版链和 package-windows.yml 只按登记表取。编在哪台电脑上都行，只要这个仓库的公开检出和 gh。

用法：
  publish-prebuilt.ps1 -Kind engine|window -Version <X.Y.Z> -Artifacts <成品目录> [-Repository <检出>] [-PublicRulesOnly] [-CheckOnly]
  publish-prebuilt.ps1 -Kind engine|window -Version <X.Y.Z> -FromRelease [-Repository <检出>] [-CheckOnly]

  -Artifacts   里面正好两个文件：引擎是 sdk-repo-windows-emulator-developer.zip、build-next-manifest.json；
               窗口是 window-win-x64.zip、window-runtime-manifest.json
  -Repository  主仓的检出，默认脚本所在的这份。HEAD 是编译用的补丁和窗口锁已经合进去的公开提交。登记改动写在它的
               tools/pubrel/config/package-inputs.json 里，不提交，自己开 PR。两种成品一前一后发时，前一次留下的登记改动不碍事
  -PublicRulesOnly  没有私有规则的电脑用：只用公开规则扫，再查这台电脑自己的用户目录。不给就一定要有
               私有规则；有私有规则的电脑不收这个开关
  -FromRelease 成品已经发布了，只写登记表：下载清单和 SHA256SUMS.txt 与 GitHub 的摘要核对，不下载 ZIP。上传的电脑令牌只能写 ModAVDPrebuilts、
               开不了主仓的 PR 时，在别的电脑上用它
  -CheckOnly   核到第 5 步，要改 GitHub 的命令只打印出来，登记表也不写

  1. 文件：正好两个，取副本、记下哈希，清单里的版本和哈希对得上。
  2. 成品：用这份检出里的工具核。引擎要是这一版编的，补丁组和 patches/series.json 一致，许可证说明不缺；窗口要和窗口锁一致。
  3. 源码已公开：检出的 HEAD 在主仓的 main 或发版分支上；引擎各组的基线提交在对应的源码仓库里；窗口锁定的提交是从公开仓库现取的。
     v<版本>、next-v<版本> 这些源码 tag 发整包时才推。还没有时，说明里写公开的基线提交和补丁目录，照着做得到同一棵源码树；有了就写 tag。
  4. 隐私扫描：ZIP 解开逐个文件扫，清单、说明一起扫，0 失败才往下。
  5. 看 tag：已经发布的只核附件和不可变，不重发；有草稿的核标题、说明和附件，不对就停、草稿留着；没有就建草稿、传附件。
  6. 发布（不标 Latest），读回来核附件摘要和不可变。
  7. 写登记表。

  -Rebuild     同一个版本第几次编，从 2 起。这一版已经传过一份、上机没过又重编了才用：tag 后面多 -r2，成品里的版本不变，登记表改用新的这份

ModAVDPrebuilts 开了不可变 Release：发出去就改不了，传错或重编了就用 -Rebuild 另传一份。单测 test-publish-prebuilt.ps1。
#>
#requires -Version 7.3
[CmdletBinding(DefaultParameterSetName = 'Upload')]
param(
    [Parameter(Mandatory)][ValidateSet('engine', 'window')][string]$Kind,
    [Parameter(Mandatory)][ValidatePattern('\A(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\z')][string]$Version,
    [Parameter(Mandatory, ParameterSetName = 'Upload')][string]$Artifacts,
    [Parameter(Mandatory, ParameterSetName = 'Register')][switch]$FromRelease,
    [string]$Repository,
    [ValidateRange(2, 99)][int]$Rebuild,
    [switch]$CheckOnly,
    # 私有规则：不给就取环境变量 MODAVD_PRIVATE_RULES、本机配置 PrivateRules
    [Parameter(ParameterSetName = 'Upload')][string]$PrivateRules,
    [Parameter(ParameterSetName = 'Upload')][switch]$PublicRulesOnly,
    # 核窗口要 Qt 的源码基线（本机配置 Baseline）；没有就用 package_inputs.py --parts baseline 取一份
    [Parameter(ParameterSetName = 'Upload')][string]$Baseline,
    # 解包和说明放这里，做完删（本机配置 TempRoot，都没有就用系统的临时目录）
    [string]$TempRoot,
    [string]$Python
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
. (Join-Path $PSScriptRoot '..\local.ps1')
if (-not $Python) { $Python = $env:MODAVD_PYTHON }
if (-not $Python) { $Python = Use-Local Python $null '-Python' -Optional }
if (-not $Python) { $Python = (Get-Command python.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source }
if (-not $Repository) { $Repository = Join-Path $PSScriptRoot '..\..' }
if (-not $TempRoot) { $TempRoot = Use-Local TempRoot $null '-TempRoot' -Optional }
if (-not $TempRoot) { $TempRoot = [IO.Path]::GetTempPath() }
# 用哪种规则先定好，别等传之前才停
if (-not $FromRelease) {
    if (-not $PrivateRules) { $PrivateRules = $env:MODAVD_PRIVATE_RULES }
    if (-not $PrivateRules) { $PrivateRules = Use-Local PrivateRules $null '-PrivateRules' -Optional }
    if ($PublicRulesOnly) {
        if ($PrivateRules) { throw "这台电脑有私有规则（$PrivateRules），就用它扫：去掉 -PublicRulesOnly" }
    } else {
        if (-not $PrivateRules -or -not (Test-Path -LiteralPath $PrivateRules -PathType Leaf)) {
            throw "找不到私有隐私规则（-PrivateRules、环境变量 MODAVD_PRIVATE_RULES 或本机配置 PrivateRules）：$PrivateRules。没有私有规则的电脑要明确给 -PublicRulesOnly"
        }
    }
}
$GhExe = (Get-Command gh -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$GhPrefix = @()
# 只给单测用：gh 换成假 GitHub
if ($env:MODAVD_PUBLISH_TEST_GH) { $GhExe = $Python; $GhPrefix = @('-I', '-B', '-X', 'utf8', $env:MODAVD_PUBLISH_TEST_GH) }
$Main = 'ModAVD/ModAVD'; $Repo = 'ModAVD/ModAVDPrebuilts'
$Tag = "$Kind-win-x64-v$Version" + $(if ($Rebuild) { "-r$Rebuild" })
$Utf8 = [Text.UTF8Encoding]::new($false)

function Step([string]$m) { Write-Host "== $m" -ForegroundColor Cyan }
function Ok([string]$m) { Write-Host "   ok  $m" -ForegroundColor Green }
function Fail([string]$m) { throw "停：$m" }
function Sha([string]$f) { (Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash.ToLowerInvariant() }
function Read-Json([string]$f) { [IO.File]::ReadAllText($f) | ConvertFrom-Json }
function Invoke-Gh { $o = & $GhExe @GhPrefix @args; if ($LASTEXITCODE) { Fail "gh $($args -join ' ') 返回 $LASTEXITCODE" }; $o }
# 查不到返回空串，别的失败就停
function Find-Gh {
    $o = & $GhExe @GhPrefix @args 2>&1
    if ($LASTEXITCODE) { if ("$o" -match 'Not Found|404|No commit found') { return '' }; Fail "gh $($args -join ' ') 失败：$o" }
    "$($o | Select-Object -First 1)".Trim()
}
# 改 GitHub 的命令都走这里；-CheckOnly 时只打印
function Invoke-Change([string[]]$argv) {
    $shown = 'gh ' + (($argv | ForEach-Object { if ($_ -match '\s') { "`"$_`"" } else { $_ } }) -join ' ')
    if (-not $CheckOnly) { Write-Host "   执行：$shown" -ForegroundColor DarkGray; Invoke-Gh @argv | Out-Null; return }
    Write-Host "     （-CheckOnly，没执行）$shown" -ForegroundColor Gray
}
function Invoke-Tool([string]$script, [string[]]$options, [string]$what) {
    $o = (& $Python -B -I -X utf8 (Join-Path $Repository "tools\pubrel\$script") @options 2>&1 | ForEach-Object { "$_" }) -join "`n"
    if ($LASTEXITCODE) { Fail "${what}：$o" }
    $o
}
# 草稿不绑 tag，只能列出来找
function Find-Release {
    $jq = ".[] | select(.tag_name == `"$Tag`") | {id, draft, name, body, immutable, html_url, assets: [.assets[] | {name, size, digest}]} | tojson"
    $found = @(Invoke-Gh api "repos/$Repo/releases?per_page=100" --paginate --jq $jq | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json })
    if ($found.Count -gt 1) { Fail "$Repo 有 $($found.Count) 个 $Tag（含草稿），先人工清理" }
    $found
}
function Assert-Immutable($release) {
    if ($release.immutable -ne $true) { Fail "$Tag 不是不可变的：到 $Repo 的设置里核对「不可变 Release」" }
}
function Test-ByteCount($value) { ($value -is [long] -or $value -is [int]) -and $value -gt 0 }
function Read-Manifest([string]$path, [string]$zipSha, $zipSize) {
    $m = Read-Json $path
    $archive = if ($Kind -ceq 'engine') { $m.artifact } else { $m.archive }
    $built = if ($Kind -ceq 'engine') { $archive.marker.version } else { $m.version }
    if ($built -isnot [string] -or $built -cne $Version) { Fail "清单里的版本是 $built，不是 $Version" }
    if ($archive.sha256 -isnot [string] -or $archive.sha256 -cne $zipSha) { Fail "$ZipName 的 SHA-256 和清单记的 $($archive.sha256) 不一样" }
    if (-not (Test-ByteCount $zipSize) -or -not (Test-ByteCount $archive.size) -or $archive.size -ne $zipSize) {
        Fail "$ZipName 的 ZIP 大小不符，清单和附件的字节数必须是相同的正整数"
    }
    $m
}
function Assert-AssetNames($release) {
    $names = @($release.assets.name | Sort-Object)
    $want = @($ZipName, $ManifestName, 'SHA256SUMS.txt')
    if ($names.Count -ne $want.Count -or @($want | Where-Object { $_ -cnotin $names }).Count) {
        Fail "$Tag 的附件是 $($names -join '、')，应该是 $($want -join '、')：$($release.html_url)"
    }
}
function Assert-Assets($release) {
    Assert-AssetNames $release
    foreach ($a in $release.assets) {
        if (-not (Test-ByteCount $a.size) -or $a.size -ne $sizes[$a.name] -or $a.digest -cne "sha256:$($sha[$a.name])") {
            Fail "$Tag 的附件 $($a.name) 和本机的不是同一份：$($release.html_url)"
        }
    }
}
function Assert-Originals([switch]$Published) {
    foreach ($name in $ZipName, $ManifestName) {
        $path = Join-Path $Artifacts $name
        if (-not (Test-Path -LiteralPath $path -PathType Leaf) -or (Sha $path) -cne $sha[$name]) {
            if ($Published) { Fail "$name 已变，已发布的成品请用 -FromRelease 登记" }
            Fail "$name 已变，先确认编译完成，再从头核对"
        }
    }
}

$ZipName, $ManifestName = if ($Kind -ceq 'engine') { 'sdk-repo-windows-emulator-developer.zip', 'build-next-manifest.json' } else { 'window-win-x64.zip', 'window-runtime-manifest.json' }
$Repository = (Resolve-Path -LiteralPath $Repository).Path

# 第 7 步。只换这一节的仓库、tag 和两个哈希，别的字符不动
function Write-Registration([string]$zipSha, [string]$manifestSha) {
    Step '7. 登记表 tools/pubrel/config/package-inputs.json'
    $table = Join-Path $Repository 'tools\pubrel\config\package-inputs.json'
    $old = [IO.File]::ReadAllText($table)
    $pattern = "(?s)(`"win-x64`": \{.*?`"$Kind`": \{\s*`"repo`": `")[^`"]*(`",\s*`"tag`": `")[^`"]*(`",\s*`"files`": \{\s*`"" + [regex]::Escape($ZipName) +
        "`": `")[0-9a-f]{64}(`",\s*`"" + [regex]::Escape($ManifestName) + "`": `")[0-9a-f]{64}(`"\s*\})"
    if ([regex]::Matches($old, $pattern).Count -ne 1) { Fail "$table 里找不到 win-x64 的 $Kind 一节" }
    $new = [regex]::Replace($old, $pattern, "`${1}$Repo`${2}$Tag`${3}$zipSha`${4}$manifestSha`${5}")
    if ((Read-Json $table).version -cne $Version) {
        # 换了版本：content 是上一版的发版提交，这一版发布以后再补
        $new = [regex]::Replace($new, '(?m)^(  "version": ")[^"]*(")', "`${1}$Version`${2}")
        $new = [regex]::Replace($new, '(?m)^  "content": "[0-9a-f]{40}",\r?\n', '')
    }
    $now = $new | ConvertFrom-Json -AsHashtable
    $entry = $now['win-x64'][$Kind]
    if ($now.version -cne $Version -or $entry.tag -cne $Tag -or $entry.repo -cne $Repo -or $entry.files[$ZipName] -cne $zipSha -or $entry.files[$ManifestName] -cne $manifestSha) {
        Fail '登记表改完对不上，没有写'
    }
    if ($new -ceq $old) { Ok '已经是这一份，没有要改的' }
    elseif ($CheckOnly) { Write-Host "     （-CheckOnly，没写）$Kind -> $Tag，version -> $Version" -ForegroundColor Gray }
    else {
        [IO.File]::WriteAllText($table, $new, $Utf8)
        Ok "$Kind -> $Tag，version -> $Version；没提交：看过 git -C $Repository diff 再开 PR"
    }
}

function Register-Release {
    Step "$Repo 的 $Tag"
    $release = Find-Release
    if (-not $release -or $release.draft) { Fail "$Repo 还没有发布 $Tag" }
    Assert-Immutable $release
    Assert-AssetNames $release
    $sha = @{}
    foreach ($a in $release.assets) {
        if ($a.digest -cnotmatch '\Asha256:([0-9a-f]{64})\z') { Fail "GitHub 没有给出 $($a.name) 的 SHA-256：$($a.digest)" }
        $sha[$a.name] = $Matches[1]
    }
    Invoke-Gh release download $Tag --repo $Repo --pattern $ManifestName --pattern SHA256SUMS.txt --dir $Work | Out-Null
    foreach ($a in $release.assets) {
        if ($a.name -ceq $ZipName) { $zipSize = $a.size; continue }
        $path = Join-Path $Work $a.name
        if (-not (Test-ByteCount $a.size) -or $a.size -ne (Get-Item -LiteralPath $path).Length -or $sha[$a.name] -cne (Sha $path)) {
            Fail "$($a.name) 和 GitHub 的大小或摘要不符"
        }
    }
    Read-Manifest (Join-Path $Work $ManifestName) $sha[$ZipName] $zipSize | Out-Null
    $lines = [IO.File]::ReadAllLines((Join-Path $Work 'SHA256SUMS.txt'))
    if ($lines.Count -ne 2 -or "$($sha[$ZipName])  $ZipName" -cnotin $lines -or "$($sha[$ManifestName])  $ManifestName" -cnotin $lines) {
        Fail "SHA256SUMS.txt 的内容与 $ZipName、$ManifestName 的摘要不符"
    }
    Ok "已发布、不可变，清单和校验文件一致：$($release.html_url)"
    Write-Registration $sha[$ZipName] $sha[$ManifestName]
}

$Work = Join-Path $TempRoot "publish-prebuilt-$Kind-$PID"
if (Test-Path -LiteralPath $Work) { throw "$Work 已经在了" }
$Work = (New-Item -ItemType Directory -Path $Work).FullName
$locks = @()
try {
    if ($FromRelease) { Register-Release; return }
    $Artifacts = (Resolve-Path -LiteralPath $Artifacts).Path
    Step "1. $Artifacts 里的成品"
    $have = @(Get-ChildItem -LiteralPath $Artifacts -Force | ForEach-Object Name | Sort-Object) -join '、'
    if ($have -cne (@($ZipName, $ManifestName | Sort-Object) -join '、')) { Fail "$Artifacts 里应该正好是 $ZipName 和 $ManifestName，现在是 $have" }
    # 核成品、扫描和上传都用同一份临时副本。Windows 上保持只读共享，直到登记完才允许改写或替换。
    $sha = @{}; $sizes = @{}
    foreach ($name in $ZipName, $ManifestName) {
        $path = Join-Path $Work $name
        [IO.File]::Copy((Join-Path $Artifacts $name), $path)
        $locks += [IO.File]::OpenRead($path)
        $sha[$name] = Sha $path
        $sizes[$name] = (Get-Item -LiteralPath $path).Length
    }
    $Zip = Join-Path $Work $ZipName; $ManifestFile = Join-Path $Work $ManifestName
    $manifest = Read-Manifest $ManifestFile $sha[$ZipName] $sizes[$ZipName]
    Ok "$ZipName：$($sha[$ZipName])"

    Step '2. 核成品'
    $status = @(& git -C $Repository status --porcelain)
    if ($LASTEXITCODE) { Fail "$Repository 不是 git 工作树" }
    $dirty = @($status | Where-Object { $_ -and $_.Substring(3) -cne 'tools/pubrel/config/package-inputs.json' })
    if ($dirty) { Fail "$Repository 有没提交的改动：$($dirty -join '；')" }
    $Head = "$(& git -C $Repository rev-parse HEAD)".Trim()
    if ($Kind -ceq 'engine') {
        Invoke-Tool 'release_tools.py' @('next-engine-series', '--next-engine', $Zip, '--next-engine-manifest', $ManifestFile, '--version', $Version,
            '--repository', $Repository, '--require-rebuilt-engine') '新引擎没过核对' | Out-Null
        Ok "补丁组和 $($Head.Substring(0, 12)) 的 patches/series.json 一致，许可证说明不缺"
    } else {
        if (-not $Baseline) { $Baseline = Use-Local Baseline $null '-Baseline' -Optional }
        if (-not $Baseline) {
            Invoke-Tool 'package_inputs.py' @('--version', $Version, '--parts', 'baseline', '--output', $Work) '取源码基线没成' | Out-Null
            $Baseline = Join-Path $Work 'baseline'
        }
        Invoke-Tool 'package_inputs.py' @('--version', $Version, '--parts', 'window-source', '--content', $Repository, '--output', $Work) '按窗口锁取公开提交没成' | Out-Null
        $said = Invoke-Tool 'release_tools.py' @('window-source-check', '--window-archive', $Zip, '--window-manifest', $ManifestFile,
            '--window-source', (Join-Path $Work 'window-source'), '--version', $Version, '--baseline', $Baseline, '--repository', $Repository) '窗口没过核对'
        if (($said -split "`n")[-1].Trim() -cne 'registered') { Fail "窗口没过核对：$said" }
        Ok "窗口和 $($Head.Substring(0, 12)) 的窗口锁一致"
    }

    Step '3. 源码已经公开'
    $line = $Version -replace '\.\d+$', ''
    if (-not @('main', "release/$line" | Where-Object { (Find-Gh api "repos/$Main/compare/$Head...${_}?per_page=1" --jq .status) -cin 'ahead', 'identical' })) {
        Fail "$Repository 的 HEAD $Head 不在 $Main 的 main 或 release/$line 上：先合登记补丁和窗口锁的 PR"
    }
    $at = "https://github.com/$Main"
    if ($Kind -ceq 'engine') {
        $repos = @{ 'hardware/generic/goldfish' = 'goldfish', 'ModAVDGoldfish', "v$Version"; 'third_party/qemu' = 'QEMU', 'ModAVDQemu', "next-v$Version"
            'hardware/google/gfxstream' = 'gfxstream', 'ModAVDGfxstream', "next-v$Version"; 'third_party/libslirp' = 'libslirp', 'ModAVDLibslirp', "next-v$Version" }
        $rows = @(); $untagged = @()
        $found = foreach ($g in $manifest.groups) {
            if (-not $repos.ContainsKey($g.repo)) { Fail "不认识的源码仓库 $($g.repo)" }
            $label, $name, $sourceTag = $repos[$g.repo]
            if (-not (Find-Gh api "repos/ModAVD/$name/commits/$($g.base)" --jq .sha)) { Fail "ModAVD/$name 里没有 $($g.dir) 的基线提交 $($g.base)" }
            $commit = Find-Gh api "repos/ModAVD/$name/commits/$sourceTag" --jq .sha
            if (-not $commit) { $untagged += $name }
            elseif ((Find-Gh api "repos/ModAVD/$name/git/commits/$commit" --jq .tree.sha) -cne $g.tree) { Fail "ModAVD/$name 的 $sourceTag 不是编译用的源码树 $($g.tree)" }
            [pscustomobject]@{ Label = $label; Name = $name; Tag = $sourceTag; Commit = $commit; Group = $g }
        }
        # 补丁在主仓的哪个目录：ModAVD#917 起是 patches/engine，以前是 patches/next，照成品清单里记的写
        $patchRoot = ([string]@($manifest.groups)[0].dir -split '/')[0]
        # 有一个仓库还没推 tag，就全按基线写：说明里只有一种说法
        $tagged = -not $untagged
        $rows = @($found | ForEach-Object {
                $url = "https://github.com/ModAVD/$($_.Name)/tree"
                if ($tagged) { "| $($_.Label) | [$($_.Name) $($_.Tag)]($url/$($_.Tag)) | ``$($_.Commit)`` | ``patches/$($_.Group.dir)`` |" }
                else { "| $($_.Label) | [$($_.Name)]($url/$($_.Group.base)) | ``$($_.Group.base)`` | ``patches/$($_.Group.dir)`` |" }
            })
        Ok "$($rows.Count) 个源码仓库：$(if ($tagged) { 'tag 已经在，源码树和编译用的相同' } else { '基线提交都查得到，补丁在主仓的公开提交里' })"
    } else { Ok "窗口锁定的提交是从公开仓库现取的，HEAD 在 $Main 上" }

    # ---- 说明。整包已经发布时链接用它的 tag，否则固定到这个提交
    $released = [bool](Find-Gh api "repos/$Main/git/ref/tags/v$Version" --jq .object.sha)
    $ref = if ($released) { "v$Version" } else { $Head }
    $patchesAt = if ($released) { "ModAVD v$Version" } else { "ModAVD $($Head.Substring(0, 12))" }
    $zhWhat, $enWhat, $title = if ($Kind -ceq 'engine') { 'Windows 新引擎', 'new engine for Windows', "Windows 新引擎 $Version / New engine for Windows $Version" }
        else { 'Windows 窗口程序', 'window program for Windows', "Windows 窗口程序 $Version / Window program for Windows $Version" }
    $page = "$at/releases/tag/v$Version"; $bundle = "ModAVD-$Version-sources.zip"; $bundleUrl = "$at/releases/download/v$Version/$bundle"
    $text = @("ModAVD $Version 整包里的 ${zhWhat}，和整包用的是同一份。普通用户请下载[整包]($page)。", '',
        "The $enWhat in the ModAVD $Version package, the same build as in the package. For everyday use, download the [package]($page).", '', '### 源码 / Source', '')
    if ($Kind -ceq 'engine') {
        $text += @("| 项目 / Project | 公开仓库 / Repository | $(if ($tagged) { '提交 / Commit' } else { '基线提交 / Base commit' }) | 补丁 / Patches |", '|---|---|---|---|') + $rows + ''
        $text += if ($tagged) {
            @("编译时的提交号写在 ``$ManifestName`` 里，和上表的提交号不同，源码树（tree）相同。补丁在 [$patchesAt]($at/tree/$ref/patches/$patchRoot)。", '',
                "The commit hashes recorded in ``$ManifestName`` at build time differ from those above; the source trees are identical. The patches are in [$patchesAt]($at/tree/$ref/patches/$patchRoot).")
        } else {
            @("在基线提交上按文件名顺序 ``git am --keep-cr`` 补丁目录里的补丁，得到的源码树（tree）和 ``$ManifestName`` 里记的相同。补丁在 [$patchesAt]($at/tree/$ref/patches/$patchRoot)。整包发布时，打好补丁的源码会推到上面的仓库，标签是 ``v$Version`` 和 ``next-v$Version``。", '',
                "Apply the patches of each folder to its base commit with ``git am --keep-cr``, in file name order: the resulting source trees are those recorded in ``$ManifestName``. The patches are in [$patchesAt]($at/tree/$ref/patches/$patchRoot). When the package is released, the patched sources are pushed to the repositories above, tagged ``v$Version`` and ``next-v$Version``.")
        }
        $text += @('', '### 编译 / Build', '',
            "Windows 11 x64，Bazel $($manifest.bazelVersion)，按 [tools/build/next]($at/blob/$ref/tools/build/next/README.md) 准备源码树 / prepare the source tree as described in [tools/build/next]($at/blob/$ref/tools/build/next/README.en.md)：", '',
            '```powershell', "pwsh -NoProfile -File tools/build/next/build-next.ps1 -SourceRoot <源码树 / source tree> -Bazel <bazel-$($manifest.bazelVersion)> -OutputRoot <输出 / output> -Version $Version", '```', '',
            '### 许可证 / Licenses', '', "QEMU 是 GPL-2.0，其余各部分的许可证见整包的 ``LICENSES`` 目录。全部对应源码也在 [$bundle]($bundleUrl)。", '',
            "QEMU is licensed under GPL-2.0. The licenses of the other parts are in the ``LICENSES`` folder of the package. The complete corresponding source is also in [$bundle]($bundleUrl).")
    } else {
        $source = $manifest.source
        $text += @("- 窗口代码 / window code：[$(Split-Path $source.repo -Leaf)]($($source.repo)/tree/$($source.commit))，提交 / commit ``$($source.commit)``",
            "- 全部项目的提交 / commits of all projects：[window-source-lock.json]($at/blob/$ref/tools/build/window-source-lock.json)、[window.xml]($at/blob/$ref/manifests/window.xml)",
            "- 补丁 / patches：[$patchesAt]($at/tree/$ref/patches)", '', '### 编译 / Build', '',
            "$($source.toolchain)。检出、编译和打包的命令见 [tools/build]($at/blob/$ref/tools/build/README.md)。", '',
            "$($source.toolchain). The commands for checkout, build and packaging are in [tools/build]($at/blob/$ref/tools/build/README.en.md).", '',
            '### 许可证 / Licenses', '', "包含 GPL-2.0 的 QEMU 代码和 LGPL-3.0 的 Qt 6.5.3，全部许可证在 zip 的 ``LICENSES`` 目录。对应源码也在 [$bundle]($bundleUrl)。", '',
            "Contains QEMU code under GPL-2.0 and Qt 6.5.3 under LGPL-3.0. All licenses are in the ``LICENSES`` folder of the zip. The corresponding source is also in [$bundle]($bundleUrl).")
    }
    $notes = ($text -join "`n") + "`n"
    $NotesFile = Join-Path $Work 'notes.md'; [IO.File]::WriteAllText($NotesFile, $notes, $Utf8)
    $SumsFile = Join-Path $Work 'SHA256SUMS.txt'
    [IO.File]::WriteAllText($SumsFile, "$($sha[$ZipName])  $ZipName`n$($sha[$ManifestName])  $ManifestName`n", $Utf8)
    $locks += [IO.File]::OpenRead($NotesFile)
    $locks += [IO.File]::OpenRead($SumsFile)
    $sha['SHA256SUMS.txt'] = Sha $SumsFile
    $sizes['SHA256SUMS.txt'] = (Get-Item -LiteralPath $SumsFile).Length
    $Upload = [ordered]@{ $ZipName = $Zip; $ManifestName = $ManifestFile; 'SHA256SUMS.txt' = $SumsFile }

    $rulesName = if ($PublicRulesOnly) { '公开规则加本机的用户目录' } else { '私有规则' }
    Step "4. 隐私扫描（$rulesName）"
    $ruleArgs = @(if ($PublicRulesOnly) { '--public-rules-only' } else { '--rules', $PrivateRules })
    $placeArgs = if ($Kind -ceq 'engine') { '--inner', 'emulator/', '--place', 'sdk/emulator/engine-next/' } else { '--place', 'sdk/emulator/window/' }
    $scan = @(& $Python -B -I -X utf8 (Join-Path $PSScriptRoot 'prebuilt_scan.py') @ruleArgs --scripts (Join-Path $Repository 'scripts') --archive $Zip `
            --folder (Join-Path $Work 'unpacked') @placeArgs $ManifestFile $NotesFile $SumsFile)
    if ($LASTEXITCODE) { Fail "隐私扫描没过：$($scan -join '；')" }
    Ok "$rulesName：$($scan[-1])"

    Step "5. $Repo 的 $Tag"
    $release = Find-Release
    $retry = "请到 https://github.com/$Repo/releases 核对 $Tag，确认草稿不完整或不符后，删除草稿再重跑"
    if (-not $release) {
        if (Find-Gh api "repos/$Repo/git/ref/tags/$Tag" --jq .object.sha) { Fail "$Repo 已经有 tag $Tag，却没有 Release：人工核" }
        Assert-Originals
        try {
            Invoke-Change (@('release', 'create', $Tag, '--draft', '--repo', $Repo, '--title', $title, '--notes-file', $NotesFile) + @($Upload.Values))
            if (-not $CheckOnly) { $release = Find-Release; if (-not $release) { Fail '建完草稿以后没找到它' } }
        } catch { throw "$($_.Exception.Message)。$retry" }
    }
    if ($release) {
        try {
            Assert-Assets $release
            if ($release.draft -and ($release.name -cne $title -or
                    ([string]$release.body).Replace("`r`n", "`n").TrimEnd("`n") -cne $notes.TrimEnd("`n"))) {
                Fail "$Tag 草稿的标题或说明和本次核过的不一致"
            }
        } catch {
            if ($release.draft) { throw "$($_.Exception.Message)。$retry" }
            throw
        }
        Ok "$(if ($release.draft) { '草稿' } else { '已经发布过，不重发' })，$($Upload.Count) 个附件和本机一致：$($release.html_url)"
    }

    Step '6. 发布'
    if (-not $release -or $release.draft) {
        Assert-Originals
        $id = if ($release) { "$($release.id)" } else { '<草稿 id>' }
        Invoke-Change @('api', '-X', 'PATCH', "repos/$Repo/releases/$id", '-F', 'draft=false', '-f', 'make_latest=false', '--jq', '.html_url')
        if (-not $CheckOnly) {
            $release = Find-Release
            if (-not $release -or $release.draft) { Fail "发布以后再查还是草稿，到 https://github.com/$Repo/releases 看一下" }
            Assert-Assets $release
        }
    }
    if ($release -and -not $release.draft) {
        Assert-Immutable $release
        Ok "已发布、不可变：$($release.html_url)"
    }

    Assert-Originals -Published:($release -and -not $release.draft)
    Write-Registration $sha[$ZipName] $sha[$ManifestName]
} finally {
    foreach ($stream in $locks) { $stream.Dispose() }
    Remove-Item -LiteralPath $Work -Recurse -Force -ErrorAction SilentlyContinue
}
