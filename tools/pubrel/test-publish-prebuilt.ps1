# publish-prebuilt.ps1 的端到端演练：真的起 pwsh 跑脚本本身，gh 换成假 GitHub（fixtures/fake_github.py），成品是几个小文件造的 ZIP，
# 主仓是临时目录里的小仓库（扫描器是真的，核成品的两个工具换成只记参数的）。不连网，不会真的上传。
#   pwsh -NoProfile -File tools/pubrel/test-publish-prebuilt.ps1 [-Work <新目录>]
param([string]$Work = (Join-Path ([IO.Path]::GetTempPath()) "publish-prebuilt-test-$PID"))
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$script:count = 0
function Check([bool]$ok, [string]$message) { $script:count++; if (-not $ok) { throw $message } }
$py = (Get-Command python.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$WorkDir = $Work
if (Test-Path -LiteralPath $WorkDir) { throw "$WorkDir 已经在了" }
$utf8 = [Text.UTF8Encoding]::new($false)
$scannerSrc = Join-Path $PSScriptRoot '..\..\scripts'
function Put([string]$path, [string]$text) { New-Item -ItemType Directory -Force (Split-Path -Parent $path) | Out-Null; [IO.File]::WriteAllText($path, $text, $utf8) }
function FileSha([string]$f) { (Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash.ToLowerInvariant() }
function E([string]$s) { [regex]::Escape($s) }
function Hex40([string]$c) { $c * 40 }
function Git { & git.exe -C $repo -c user.name=t -c user.email=t@example.invalid -c core.autocrlf=false @args; if ($LASTEXITCODE) { throw "git $args" } }
function Rule([string]$re, $out = $null, [hashtable]$more = @{}) { $r = [ordered]@{ re = $re; out = $out }; foreach ($k in $more.Keys) { $r[$k] = $more[$k] }; $r }
$none = @{ code = 1; err = 'gh: Not Found (HTTP 404)' }

$Ver = '0.60.0'; $repo = Join-Path $WorkDir 'main'; $log = Join-Path $WorkDir 'calls.jsonl'; $table = Join-Path $repo 'tools\pubrel\config\package-inputs.json'
$groups = @(@('hardware/generic/goldfish', 'ModAVDGoldfish', 'goldfish', "v$Ver", 'a'), @('third_party/qemu', 'ModAVDQemu', 'qemu', "next-v$Ver", 'b'),
    @('hardware/google/gfxstream', 'ModAVDGfxstream', 'gfxstream', "next-v$Ver", 'c'), @('third_party/libslirp', 'ModAVDLibslirp', 'libslirp', "next-v$Ver", 'd'))
$tableText = @"
{
  "schema": 1,
  "version": "0.59.0",
  "build": "0.53",
  "content": "$(Hex40 'e')",
  "keep_incoming": ["linux-next-fishtank"],
  "win-x64": {
    "engine": {
      "repo": "ModAVD/ModAVDPrebuilts",
      "tag": "engine-win-x64-v0.59.0",
      "files": {
        "sdk-repo-windows-emulator-developer.zip": "$('1' * 64)",
        "build-next-manifest.json": "$('2' * 64)"
      }
    },
    "window": {
      "repo": "ModAVD/ModAVDPrebuilts",
      "tag": "window-win-x64-v0.59.0",
      "files": {
        "window-win-x64.zip": "$('3' * 64)",
        "window-runtime-manifest.json": "$('4' * 64)"
      }
    }
  },
  "linux-x64": {
    "version": "0.59.0"
  }
}

"@ -replace "`r`n", "`n"

# 一份成品目录
function New-Artifacts([string]$kind, [string]$name, [string]$content = 'program', [string]$version = $Ver) {
    $dir = Join-Path $WorkDir "artifacts\$name"; $payload = Join-Path $WorkDir "payload\$name"
    $inner = if ($kind -eq 'engine') { 'emulator\' } else { '' }
    Put (Join-Path $payload "${inner}a.txt") $content
    New-Item -ItemType Directory -Force $dir | Out-Null
    $zip = Join-Path $dir $(if ($kind -eq 'engine') { 'sdk-repo-windows-emulator-developer.zip' } else { 'window-win-x64.zip' })
    [IO.Compression.ZipFile]::CreateFromDirectory($payload, $zip)
    if ($kind -eq 'engine') {
        $manifest = [ordered]@{ bazelVersion = '9.3.3'; artifact = @{ size = (Get-Item -LiteralPath $zip).Length; sha256 = (FileSha $zip); marker = @{ version = $version } }
            groups = @($groups | ForEach-Object { [ordered]@{ dir = "next/$($_[2])/1"; repo = $_[0]; base = (Hex40 $_[4]); patches = 2; tree = "tree-$($_[2])" } }) }
        Put (Join-Path $dir 'build-next-manifest.json') ($manifest | ConvertTo-Json -Depth 5)
    } else {
        $manifest = [ordered]@{ version = $version; archive = @{ size = (Get-Item -LiteralPath $zip).Length; sha256 = (FileSha $zip) }; source = @{ repo = 'https://github.com/ModAVD/ModAVDQemu'; commit = (Hex40 '7'); toolchain = 'clang-cl 22' } }
        Put (Join-Path $dir 'window-runtime-manifest.json') ($manifest | ConvertTo-Json -Depth 5)
    }
    $dir
}
# 上传以后 GitHub 上该有的样子
function Get-Release([string]$dir, [bool]$draft, [scriptblock]$change) {
    $files = @(Get-ChildItem -LiteralPath $dir | Sort-Object { $_.Extension -ne '.zip' })
    $sums = ((@($files | ForEach-Object { "$(FileSha $_.FullName)  $($_.Name)" })) -join "`n") + "`n"
    Put (Join-Path $WorkDir 'SHA256SUMS.txt') $sums
    $assets = @($files | ForEach-Object { [ordered]@{ name = $_.Name; size = $_.Length; digest = "sha256:$(FileSha $_.FullName)" } })
    $assets += [ordered]@{ name = 'SHA256SUMS.txt'; size = $sums.Length; digest = "sha256:$([Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($utf8.GetBytes($sums))).ToLowerInvariant())" }
    $release = [ordered]@{ id = 9; draft = $draft; immutable = -not $draft; html_url = 'https://example.invalid/r'; assets = $assets }
    if ($change) { & $change $release }
    ConvertTo-Json $release -Depth 4 -Compress
}
$listRe = 'api repos/ModAVD/ModAVDPrebuilts/releases\?per_page=100 --paginate --jq .*'; $createRe = 'release create .*'; $publishRe = 'api -X PATCH repos/ModAVD/ModAVDPrebuilts/releases/9 .*'
# $listed：已经在的 Release（空就是没有）；$tagged：源码 tag 和整包都已经发了
function Set-GitHub([string]$kind, [string]$dir, [string]$listed = '', [bool]$tagged = $false, $more = @()) {
    $json = (Get-ChildItem -LiteralPath $dir -Filter '*.json').FullName
    $download = "release download $kind-win-x64-v$(E $Ver) --repo ModAVD/ModAVDPrebuilts --pattern $(E (Split-Path $json -Leaf)) --pattern SHA256SUMS\.txt --dir .+"
    $rules = @($more) + @(
        (Rule $listRe (Get-Release $dir $false) @{ after = $publishRe }), (Rule $listRe (Get-Release $dir $true) @{ after = $createRe; created = $true }), (Rule $listRe $listed),
        (Rule $download $null @{ download = @($json, (Join-Path $WorkDir 'SHA256SUMS.txt')) }),
        (Rule $createRe 'https://example.invalid/r'), (Rule $publishRe 'https://example.invalid/r'),
        (Rule "api repos/ModAVD/ModAVDPrebuilts/git/ref/tags/$kind-win-x64-v$(E $Ver) --jq \.object\.sha" $null $none),
        (Rule "api repos/ModAVD/ModAVD/compare/$script:head\.\.\.main\?per_page=1 --jq \.status" 'ahead'),
        (Rule "api repos/ModAVD/ModAVD/compare/$script:head\.\.\.release/0\.60\?per_page=1 --jq \.status" $null $none),
        (Rule 'api repos/ModAVD/ModAVD/git/ref/tags/v0\.60\.0 --jq \.object\.sha' $(if ($tagged) { Hex40 'f' }) $(if ($tagged) { @{} } else { $none })))
    foreach ($g in $groups) {
        $rules += (Rule "api repos/ModAVD/$($g[1])/commits/$(Hex40 $g[4]) --jq \.sha" (Hex40 $g[4]))
        $rules += (Rule "api repos/ModAVD/$($g[1])/commits/$(E $g[3]) --jq \.sha" $(if ($tagged) { Hex40 '9' }) $(if ($tagged) { @{} } else { @{ code = 1; err = 'gh: No commit found for SHA (HTTP 422)' } }))
        $rules += (Rule "api repos/ModAVD/$($g[1])/git/commits/$(Hex40 '9') --jq \.tree\.sha" "tree-$($g[2])")
    }
    [IO.File]::WriteAllText((Join-Path $WorkDir 'scenario.json'), (ConvertTo-Json -InputObject $rules -Depth 4), $utf8)
}
function Run([string]$kind, [string]$dir, [string[]]$more = @()) {
    Remove-Item -LiteralPath $log -Force -ErrorAction SilentlyContinue
    if ($dir) { $more += @('-Artifacts', $dir) }
    # 默认用私有规则；公开规则、只登记的用例自己给开关
    if (-not ($more -match '^-(PublicRulesOnly|FromRelease|PrivateRules)$') -and -not $script:noRules) { $more += @('-PrivateRules', (Join-Path $WorkDir 'rules.json')) }
    $o = (& pwsh -NoProfile -File (Join-Path $PSScriptRoot 'publish-prebuilt.ps1') -Kind $kind -Version $Ver -Repository $repo -TempRoot $WorkDir -Python $py @more *>&1 |
            ForEach-Object { "$_" }) -join "`n"
    $calls = @(if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Encoding utf8 | ForEach-Object { ($_ | ConvertFrom-Json) -join ' ' } })
    [pscustomobject]@{ Code = $LASTEXITCODE; Text = [regex]::Replace($o, "\x1b\[[0-9;]*m", ''); Calls = $calls; Changes = @($calls | Where-Object { $_ -match '^release (create|edit|delete|upload)| -X ' }) }
}
# 换一份本机配置、环境变量跑，跑完换回来
function With([hashtable]$values, [scriptblock]$body) {
    $saved = @{}
    foreach ($k in $values.Keys) { $saved[$k] = [Environment]::GetEnvironmentVariable($k); [Environment]::SetEnvironmentVariable($k, $values[$k]) }
    try { & $body } finally { foreach ($k in $saved.Keys) { [Environment]::SetEnvironmentVariable($k, $saved[$k]) } }
}
function Check-Stop($r, [string]$why, [string]$what, [int]$changes = 0) {
    # 控制台会给长的报错折行：去掉空白和竖线再比
    $flat = $r.Text -replace '[\s|]', ''
    Check ($r.Code -ne 0 -and $flat.Contains(($why -replace '\s', ''))) "$what 要停、报「$why」：$($r.Code)`n$($r.Text)"
    Check ($r.Changes.Count -eq $changes) "${what}：改动命令应该是 $changes 条：$($r.Changes -join ' / ')"
    Check ([IO.File]::ReadAllText($table) -ceq $tableText) "${what}：停下时登记表不能动"
}

try {
    New-Item -ItemType Directory -Path $WorkDir | Out-Null
    Put (Join-Path $WorkDir 'rules.json') '{"rules": {"realname": {"pattern": "Plonkett", "prefixes": ["Plonkett"]}}}'
    Put (Join-Path $WorkDir 'config.psd1') "@{ Baseline = 'the baseline' }"
    Put (Join-Path $WorkDir 'empty.psd1') '@{}'
    Put (Join-Path $WorkDir 'private.psd1') "@{ PrivateRules = '$(Join-Path $WorkDir 'rules.json')' }"
    $env:MODAVD_TOOLS_CONFIG = Join-Path $WorkDir 'config.psd1'
    $env:MODAVD_PRIVATE_RULES = $null
    $stub = "import json, os, sys`nopen(os.environ['PREBUILT_TOOL_LOG'], 'a').write(json.dumps([os.path.basename(__file__), *sys.argv[1:]]) + '\n')`n"
    Put (Join-Path $repo 'tools\pubrel\release_tools.py') ($stub + "print('registered')`nsys.exit(int(os.environ.get('PREBUILT_TOOL_CODE', '0')))`n")
    Put (Join-Path $repo 'tools\pubrel\package_inputs.py') $stub
    foreach ($f in 'privacy.py', 'privacy-allowlist.json') { New-Item -ItemType Directory -Force (Join-Path $repo 'scripts') | Out-Null; Copy-Item -LiteralPath (Join-Path $scannerSrc $f) -Destination (Join-Path $repo 'scripts') }
    Put $table $tableText
    & git.exe init -q $repo
    Git add -A | Out-Null; Git commit -q -m main | Out-Null
    $script:head = "$(Git rev-parse HEAD)".Trim()
    $toolLog = Join-Path $WorkDir 'tools.jsonl'
    $env:PREBUILT_TOOL_LOG = $toolLog
    $env:MODAVD_PUBLISH_TEST_GH = Join-Path $PSScriptRoot 'fixtures\fake_github.py'
    $env:MODAVD_FAKE_GITHUB_SCENARIO = Join-Path $WorkDir 'scenario.json'; $env:MODAVD_FAKE_GITHUB_LOG = $log
    function Read-Tools { $t = @(Get-Content -LiteralPath $toolLog | ForEach-Object { ($_ | ConvertFrom-Json) -join ' ' }); Remove-Item -LiteralPath $toolLog; $t }
    function Reset-Table { [IO.File]::WriteAllText($table, $tableText, $utf8) }
    $engine = New-Artifacts 'engine' 'engine'; $window = New-Artifacts 'window' 'window'

    # 摘要和版本都对，ZIP 大小也要一致，不能用字符串或布尔值代替字节数。
    foreach ($kind in 'engine', 'window') {
        $bad = New-Artifacts $kind "size-$kind"
        $path = (Get-ChildItem -LiteralPath $bad -Filter '*.json').FullName
        $data = [IO.File]::ReadAllText($path) | ConvertFrom-Json
        $archive = if ($kind -eq 'engine') { $data.artifact } else { $data.archive }
        $archive.size = if ($kind -eq 'engine') { $archive.size + 1 } else { [string]$archive.size }
        Put $path ($data | ConvertTo-Json -Depth 5)
        Set-GitHub $kind $bad (Get-Release $bad $false)
        Check-Stop (Run $kind '' @('-FromRelease')) 'ZIP 大小不符' "只登记 $kind 的清单大小不对"
        Check-Stop (Run $kind $bad) 'ZIP 大小不符' "上传 $kind 的清单大小不对"
    }
    foreach ($badSize in @([string](Get-Item -LiteralPath (Join-Path $engine 'sdk-repo-windows-emulator-developer.zip')).Length, $true)) {
        Set-GitHub 'engine' $engine (Get-Release $engine $false { param($x) $x.assets[0].size = $badSize })
        Check-Stop (Run 'engine' '' @('-FromRelease')) 'ZIP 大小不符' 'GitHub 的 ZIP 大小不是整数'
    }

    # 扫描后、建草稿前重编，连第一次上传都不能发生。
    $changing = New-Artifacts 'window' 'changing'
    foreach ($name in 'window-runtime-manifest.json', 'window-win-x64.zip') {
        Set-GitHub 'window' $changing '' $false @((Rule 'api repos/ModAVD/ModAVDPrebuilts/git/ref/tags/.*' $null ($none + @{ rebuild = $name })))
        Check-Stop (Run 'window' $changing) "$name 已变" '扫描后文件变动'
    }
    # 上传时原件重编，不发布草稿。发布时原件重编，不把新哈希写进登记表。
    foreach ($name in 'window-runtime-manifest.json', 'window-win-x64.zip') {
        Copy-Item -LiteralPath (Join-Path $window $name) -Destination $changing -Force
    }
    Set-GitHub 'window' $changing '' $false @((Rule $createRe $null @{ rebuild = 'window-win-x64.zip' }))
    Check-Stop (Run 'window' $changing) 'window-win-x64.zip 已变，先确认编译完成，再从头核对' '建草稿时重编' 1
    Copy-Item -LiteralPath (Join-Path $window 'window-win-x64.zip') -Destination $changing -Force
    Set-GitHub 'window' $changing '' $false @((Rule $publishRe $null @{ rebuild = 'window-runtime-manifest.json' }))
    Check-Stop (Run 'window' $changing) 'window-runtime-manifest.json 已变，已发布的成品请用 -FromRelease 登记' '发布时重编' 2
    Remove-Item -LiteralPath $toolLog

    # ======== -CheckOnly：全核一遍，一条改动命令都不到 GitHub，登记表不动 ========
    Set-GitHub 'engine' $engine
    $r = Run 'engine' $engine @('-CheckOnly')
    Check ($r.Code -eq 0 -and $r.Changes.Count -eq 0) "-CheckOnly：$($r.Code)`n$($r.Text)"
    Check ($r.Text -match "没执行）gh release create engine-win-x64-v0\.60\.0 --draft --repo ModAVD/ModAVDPrebuilts --title `"Windows 新引擎 0\.60\.0 / New engine for Windows 0\.60\.0`" --notes-file \S+notes\.md \S+developer\.zip \S+manifest\.json \S+SHA256SUMS\.txt" -and
        $r.Text -match '没执行）gh api -X PATCH .* -F draft=false -f make_latest=false') "-CheckOnly 要打出两条命令：`n$($r.Text)"
    Check ([IO.File]::ReadAllText($table) -ceq $tableText) '-CheckOnly 不写登记表'
    $tools = @(Read-Tools)
    Check ($tools.Count -eq 1 -and $tools[0] -match '^release_tools\.py next-engine-series .*--version 0\.60\.0 .*--require-rebuilt-engine') "引擎用主仓的工具核：$($tools -join ' / ')"
    Check (-not (Get-ChildItem -LiteralPath $WorkDir -Directory -Filter 'publish-prebuilt-*')) '解包的目录要删掉'

    # ======== 同一个版本又编了一次：只有 tag 不同，登记表写新的 tag ========
    $again = @((Rule 'api repos/ModAVD/ModAVDPrebuilts/git/ref/tags/engine-win-x64-v0\.60\.0-r2 --jq \.object\.sha' $null $none))
    Set-GitHub 'engine' $engine '' $false $again
    $r = Run 'engine' $engine @('-Rebuild', '2')
    $now = [IO.File]::ReadAllText($table) | ConvertFrom-Json -AsHashtable
    Check ($r.Code -eq 0 -and $r.Changes[0] -match '^release create engine-win-x64-v0\.60\.0-r2 .*--title Windows 新引擎 0\.60\.0 / ' -and $now['win-x64'].engine.tag -ceq 'engine-win-x64-v0.60.0-r2' -and
        $now.version -ceq $Ver) "-Rebuild 2：$($r.Code)`n$($r.Text)"
    Reset-Table; Remove-Item -LiteralPath $toolLog -ErrorAction SilentlyContinue

    # ======== 引擎：建草稿 → 核 → 发布 → 读回 → 登记 ========
    # 说明在建草稿的那一刻另存一份看
    $r = Run 'engine' $engine
    Check ($r.Code -eq 0 -and $r.Changes.Count -eq 2 -and $r.Changes[0] -match '^release create .*--draft ' -and $r.Changes[1] -match '-F draft=false -f make_latest=false') "引擎：$($r.Code)`n$($r.Text)"
    Copy-Item -LiteralPath (Join-Path $WorkDir 'draft.json') -Destination (Join-Path $WorkDir 'engine-draft.json')
    $new = [IO.File]::ReadAllText($table); $now = $new | ConvertFrom-Json -AsHashtable
    $zipSha = FileSha (Join-Path $engine 'sdk-repo-windows-emulator-developer.zip'); $jsonSha = FileSha (Join-Path $engine 'build-next-manifest.json')
    $want = $tableText.Replace('"version": "0.59.0",' + "`n  `"build`"", '"version": "0.60.0",' + "`n  `"build`"").Replace("  `"content`": `"$(Hex40 'e')`",`n", '').Replace('engine-win-x64-v0.59.0', 'engine-win-x64-v0.60.0').Replace('1' * 64, $zipSha).Replace('2' * 64, $jsonSha)
    Check ($new -ceq $want) "登记表只该换这几处：`n$new"
    Check ($now['linux-x64'].version -ceq '0.59.0' -and $now['win-x64'].window.tag -ceq 'window-win-x64-v0.59.0') '别的平台和窗口那一节不动'
    # ======== 接着发窗口：登记表已经改过没提交，不碍事；version 已经是这一版 ========
    Remove-Item -LiteralPath $toolLog
    Set-GitHub 'window' $window
    $r = Run 'window' $window
    Check ($r.Code -eq 0 -and $r.Changes.Count -eq 2) "窗口：$($r.Code)`n$($r.Text)"
    $now = [IO.File]::ReadAllText($table) | ConvertFrom-Json -AsHashtable
    Check ($now.version -ceq $Ver -and $now['win-x64'].engine.tag -ceq 'engine-win-x64-v0.60.0' -and $now['win-x64'].window.tag -ceq 'window-win-x64-v0.60.0') "两节都登记：$(ConvertTo-Json $now -Depth 5)"
    $tools = @(Read-Tools)
    Check ($tools.Count -eq 2 -and $tools[0] -match '^package_inputs\.py .*--parts window-source' -and $tools[1] -match '^release_tools\.py window-source-check .*--baseline the baseline') "窗口用主仓的工具核：$($tools -join ' / ')"
    Reset-Table

    # ======== 已经发布过：只核不重发；登记表照写；再跑一次没有要改的 ========
    Set-GitHub 'engine' $engine (Get-Release $engine $false) $true
    $r = Run 'engine' $engine
    Check ($r.Code -eq 0 -and $r.Changes.Count -eq 0 -and $r.Text.Contains('不重发') -and $r.Text.Contains('tag 已经在')) "已经发布过：$($r.Code)`n$($r.Text)"
    $r = Run 'engine' $engine
    Check ($r.Code -eq 0 -and $r.Text.Contains('没有要改的')) "再跑一次：$($r.Code)`n$($r.Text)"
    Reset-Table
    # 草稿在：核过接着发
    $saved = [IO.File]::ReadAllText((Join-Path $WorkDir 'engine-draft.json')) | ConvertFrom-Json
    $resume = { param($x) $x.name = $saved.name; $x.body = $saved.body.TrimEnd("`n").Replace("`n", "`r`n") }
    Set-GitHub 'engine' $engine (Get-Release $engine $true $resume)
    $r = Run 'engine' $engine
    Check ($r.Code -eq 0 -and $r.Changes.Count -eq 1 -and $r.Changes[0] -match 'draft=false') "接着草稿发：$($r.Code)`n$($r.Text)"
    Reset-Table

    # ======== 对不上就停 ========
    foreach ($field in 'name', 'body') {
        Set-GitHub 'engine' $engine (Get-Release $engine $true { param($x) & $resume $x; $x[$field] += 'old' })
        Check-Stop (Run 'engine' $engine) '草稿的标题或说明' "草稿 $field 和现在不同"
    }
    Set-GitHub 'engine' $engine '' $false @((Rule $createRe $null @{ code = 1; err = 'upload interrupted' }))
    Check-Stop (Run 'engine' $engine) '删除草稿' '上传中断' 1
    Set-GitHub 'engine' $engine (Get-Release $engine $true { param($x) $x.assets = @() })
    Check-Stop (Run 'engine' $engine) '删除草稿' '上一次没传完'
    foreach ($draft in $true, $false) {
        foreach ($case in @(@({ param($x) $x.assets = @($x.assets | Select-Object -First 2) }, '的附件是', '少了附件'), @({ param($x) $x.assets[0].digest = "sha256:$('0' * 64)" }, '和本机的不是同一份', '摘要不对'),
                @({ param($x) $x.assets[1].size = 1 }, '和本机的不是同一份', '大小不对'))) {
            Set-GitHub 'engine' $engine (Get-Release $engine $draft $case[0])
            Check-Stop (Run 'engine' $engine) $case[1] "$(if ($draft) { '草稿' } else { '已发布的' })$($case[2])"
        }
    }
    Set-GitHub 'engine' $engine (Get-Release $engine $false { param($x) $x.immutable = $false })
    Check-Stop (Run 'engine' $engine) '不是不可变的' '发布的 Release 还能改'
    Set-GitHub 'engine' $engine '' $false @(, (Rule $listRe (Get-Release $engine $true { param($x) $x.assets[0].digest = "sha256:$('0' * 64)" }) @{ after = $createRe }))
    Check-Stop (Run 'engine' $engine) '和本机的不是同一份' '传上去的摘要不对，草稿留着、不发布' 1
    Set-GitHub 'engine' $engine '' $false @(, (Rule "api repos/ModAVD/ModAVDPrebuilts/git/ref/tags/.*" (Hex40 '1')))
    Check-Stop (Run 'engine' $engine) '却没有 Release' '只有 tag'

    Set-GitHub 'engine' $engine '' $false @((Rule "api repos/ModAVD/ModAVD/compare/.*" 'diverged'))
    Check-Stop (Run 'engine' $engine) '先合登记补丁和窗口锁的 PR' '补丁还没公开'
    Set-GitHub 'engine' $engine '' $false @((Rule "api repos/ModAVD/ModAVDQemu/commits/$(Hex40 'b') .*" $null $none))
    Check-Stop (Run 'engine' $engine) 'ModAVD/ModAVDQemu 里没有 next/qemu/1 的基线提交' '基线不公开'
    Set-GitHub 'engine' $engine '' $true @((Rule "api repos/ModAVD/ModAVDQemu/git/commits/.*" 'other tree'))
    Check-Stop (Run 'engine' $engine) '不是编译用的源码树' '源码 tag 是别的树'

    Set-GitHub 'engine' $engine
    $env:PREBUILT_TOOL_CODE = '1'
    Check-Stop (Run 'engine' $engine) '新引擎没过核对' '主仓的工具说不对'
    Remove-Item Env:PREBUILT_TOOL_CODE
    $dirty = New-Artifacts 'engine' 'dirty' 'built by Plonkett'
    Set-GitHub 'engine' $dirty
    Check-Stop (Run 'engine' $dirty) 'sdk/emulator/engine-next/a.txt realname' 'ZIP 里有私人字符串'
    $old = New-Artifacts 'window' 'old' 'program' '0.59.0'
    Check-Stop (Run 'window' $old) '清单里的版本是 0.59.0' '清单是别的版本'
    $changed = New-Artifacts 'window' 'changed'
    [IO.File]::AppendAllText((Join-Path $changed 'window-win-x64.zip'), 'x')
    Check-Stop (Run 'window' $changed) '和清单记的' 'ZIP 改过'
    Put (Join-Path $changed 'extra.txt') 'x'
    Check-Stop (Run 'window' $changed) '里应该正好是' '目录里多了文件'
    Check-Stop (Run 'engine' $window) '里应该正好是' '给错了目录'

    # ======== 用哪种规则：不给就一定要有私有规则；公开规则要明确给，有私有规则的电脑不收 ========
    Set-GitHub 'engine' $engine
    $script:noRules = $true
    Check-Stop (Run 'engine' $engine) '没有私有规则的电脑要明确给 -PublicRulesOnly' '什么规则都没有'
    With @{ MODAVD_TOOLS_CONFIG = (Join-Path $WorkDir 'private.psd1') } {
        Check ((Run 'engine' $engine @('-CheckOnly')).Text.Contains('隐私扫描（私有规则）')) '私有规则从本机配置取'
        Check-Stop (Run 'engine' $engine @('-PublicRulesOnly')) '这台电脑有私有规则' '配了私有规则还要用公开规则'
    }
    With @{ MODAVD_PRIVATE_RULES = (Join-Path $WorkDir 'rules.json') } {
        Set-GitHub 'engine' $dirty
        Check-Stop (Run 'engine' $dirty) 'realname' '私有规则从环境变量取'
        Check-Stop (Run 'engine' $dirty @('-PublicRulesOnly')) '这台电脑有私有规则' '环境变量里有私有规则'
    }
    $script:noRules = $false
    $users = 'Us' + 'ers'
    With @{ USERPROFILE = "C:\$users\Buildhost" } {
        Set-GitHub 'engine' $engine
        $r = Run 'engine' $engine @('-PublicRulesOnly', '-CheckOnly')
        Check ($r.Code -eq 0 -and $r.Text.Contains('公开规则加本机的用户目录')) "公开规则：$($r.Code)`n$($r.Text)"
        # 公开规则认不出没有盘符的写法，要靠本机的用户目录这一条
        $home1 = New-Artifacts 'engine' 'home' "built in /c/$users/Buildhost/src"
        Set-GitHub 'engine' $home1
        Check-Stop (Run 'engine' $home1 @('-PublicRulesOnly')) 'engine-next/a.txt own-home' 'ZIP 里有这台电脑的用户目录'
        $home2 = New-Artifacts 'engine' 'other' "C:\$users\somebody\src"
        Set-GitHub 'engine' $home2
        Check-Stop (Run 'engine' $home2 @('-PublicRulesOnly')) 'engine-next/a.txt user-path' '别人的用户目录照旧由公开规则拦'
    }

    # ======== 没配源码基线：核窗口之前取一份 ========
    With @{ MODAVD_TOOLS_CONFIG = (Join-Path $WorkDir 'empty.psd1') } {
        Remove-Item -LiteralPath $toolLog -ErrorAction SilentlyContinue
        Set-GitHub 'window' $window
        $r = Run 'window' $window @('-CheckOnly')
        $tools = @(Read-Tools)
        Check ($r.Code -eq 0 -and $tools.Count -eq 3 -and $tools[0] -match '^package_inputs\.py --version 0\.60\.0 --parts baseline --output (\S+)$' -and
            $tools[2] -match "--baseline $(E $Matches[1])\\baseline ") "取基线：$($r.Code) $($tools -join ' / ')`n$($r.Text)"
    }

    # ======== -FromRelease：清单和校验文件与 GitHub 的摘要一致，登记与上传时相同 ========
    Set-GitHub 'engine' $engine (Get-Release $engine $false)
    $r = Run 'engine' '' @('-FromRelease', '-CheckOnly')
    Check ($r.Code -eq 0 -and $r.Text.Contains('没写') -and [IO.File]::ReadAllText($table) -ceq $tableText) "只登记，先看一遍：$($r.Code)`n$($r.Text)"
    $r = Run 'engine' '' @('-FromRelease')
    Check ($r.Code -eq 0 -and $r.Changes.Count -eq 0 -and [IO.File]::ReadAllText($table) -ceq $want) "只登记：$($r.Code)`n$($r.Text)"
    Reset-Table
    Set-GitHub 'window' $window (Get-Release $window $false)
    $r = Run 'window' '' @('-FromRelease', '-CheckOnly')
    Check ($r.Code -eq 0 -and @($r.Calls -match '^release download .*window-runtime-manifest\.json').Count -eq 1) "只登记窗口：$($r.Code)`n$($r.Text)"
    Set-GitHub 'window' $old (Get-Release $old $false)
    Check-Stop (Run 'window' '' @('-FromRelease')) '清单里的版本是 0.59.0' '登记了别的版本'
    $wrong = New-Artifacts 'engine' 'wrong'
    [IO.File]::AppendAllText((Join-Path $wrong 'sdk-repo-windows-emulator-developer.zip'), 'x')
    Set-GitHub 'engine' $wrong (Get-Release $wrong $false)
    Check-Stop (Run 'engine' '' @('-FromRelease')) '和清单记的' '清单对应别的 ZIP'
    Set-GitHub 'engine' $engine (Get-Release $engine $false { param($x) $x.assets[1].digest = "sha256:$('3' * 64)" })
    Check-Stop (Run 'engine' '' @('-FromRelease')) 'build-next-manifest.json 和 GitHub' '下载的清单不对'
    $sums = Join-Path $WorkDir 'SHA256SUMS.txt'
    Set-GitHub 'engine' $engine (Get-Release $engine $false)
    [IO.File]::AppendAllText($sums, 'x')
    Check-Stop (Run 'engine' '' @('-FromRelease')) 'SHA256SUMS.txt 和 GitHub' '下载的校验文件不对'
    $badSums = [IO.File]::ReadAllText($sums).TrimEnd('x').Replace($zipSha, '0' * 64)
    Put $sums $badSums
    $badDigest = FileSha $sums
    Set-GitHub 'engine' $engine (Get-Release $engine $false { param($x) $x.assets[2].digest = "sha256:$badDigest" })
    Put $sums $badSums
    Check-Stop (Run 'engine' '' @('-FromRelease')) 'SHA256SUMS.txt 的内容' '校验文件里写了别的哈希'
    Set-GitHub 'engine' $engine
    Check-Stop (Run 'engine' '' @('-FromRelease')) '还没有发布 engine-win-x64-v0.60.0' '还没有 Release'
    Set-GitHub 'engine' $engine (Get-Release $engine $true)
    Check-Stop (Run 'engine' '' @('-FromRelease')) '还没有发布 engine-win-x64-v0.60.0' '还是草稿'
    foreach ($case in @(@({ param($x) $x.immutable = $false }, '不是不可变的', '还能改'), @({ param($x) $x.assets = @($x.assets | Select-Object -First 2) }, '的附件是', '少了附件'),
            @({ param($x) $x.assets[0].digest = $null }, '没有给出', '没有摘要'))) {
        Set-GitHub 'engine' $engine (Get-Release $engine $false $case[0])
        Check-Stop (Run 'engine' '' @('-FromRelease')) $case[1] "只登记：$($case[2])"
    }

    Put (Join-Path $repo 'scripts\new.py') 'x'
    Set-GitHub 'engine' $engine
    Check-Stop (Run 'engine' $engine) '有没提交的改动' '主仓工作树不干净'
} finally {
    foreach ($v in 'MODAVD_TOOLS_CONFIG', 'MODAVD_PUBLISH_TEST_GH', 'MODAVD_FAKE_GITHUB_SCENARIO', 'MODAVD_FAKE_GITHUB_LOG', 'PREBUILT_TOOL_LOG', 'PREBUILT_TOOL_CODE') { Remove-Item "Env:$v" -ErrorAction SilentlyContinue }
    if (Test-Path -LiteralPath $WorkDir) { Remove-Item -LiteralPath $WorkDir -Recurse -Force }
}
Write-Host "publish-prebuilt（假 GitHub）：$script:count checks passed"
# 最后一个用例是故意让脚本失败的，$LASTEXITCODE 还是 1，GitHub 的步骤会拿它当结果。有一项不过前面就已经抛错了
exit 0
