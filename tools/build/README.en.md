# Building the window program

[简体中文](README.md) | **English**

<!-- README.md and README.en.md correspond section by section: change both in the same PR. -->

`fishtank.exe`, the window program of the new engine, is built from the `emu-main-dev` source tree of the AOSP emulator, separately from the engine itself. The scripts here check out the slim sources, build the window and pack it into an independent archive; a release puts that archive and the new engine into the package. The engine's own build is in [`next/`](next/README.en.md).

| File | What it does |
| --- | --- |
| `window-sparse.ps1` | Slim checkout: only what Windows needs from the Qt, common and clang prebuilt projects |
| `fishtank.py` | `build` builds and installs only the `fishtank` target; `install` puts `fishtank.exe` into an SDK and checks the DLLs it imports |
| `framegen.py`, `framegen-sdk.json` | The three SDKs for frame generation and super resolution: download, verify, keep only the headers; after the build, check that all three backends are there |
| `package-window.py` | Packs the built window into an independent archive and checks the source lock, the file list and the licenses |
| `window-source-lock.json` | Every source repository and commit of this release's window |
| `window-runtime-files.txt` | The files the archive must contain |
| `build-sdk.ps1` | The old build script of the classic engine, [no longer used](#classic-engine-no-longer-used) |
| `test_fishtank.py`, `test_framegen.py`, `test_package_window.py` | Offline tests (run in CI) |

How a release uses the archive: [tools/pubrel/README.en.md](../pubrel/README.en.md), "Assemble and verify". How the package version is chosen: [RELEASING.en.md](../../RELEASING.en.md), "Package version number".

## What to install

- Visual Studio 2022 Build Tools (`toolchains.json` wants 17 or later): "Desktop development with C++" with MSVC v143 and C++ ATL (linking needs `atls.lib`); the DIA SDK comes with the Build Tools.
- Windows SDK 10.0.26100.
- Python 3.12 (`cmake.py` and CMake use the one on PATH).
- [Git 2.31 or later](https://git-scm.com/docs/git-config/2.31.0#Documentation/git-config.txt-GITCONFIGCOUNT), repo, and [PowerShell 7.2 or later](https://learn.microsoft.com/en-us/powershell/scripting/whats-new/what-s-new-in-powershell-72). Check with `git --version` and `$PSVersionTable.PSVersion`.
- The compiler clang, CMake and ninja are in the tree's `prebuilts\`; nothing else to install.

## Slim source checkout

The slim manifest [`manifests/window.xml`](../../manifests/window.xml) keeps only the projects that the window build and the CMake configuration read. The patched sources come straight from the organisation's repositories, already replayed: [ModAVDQemu](https://github.com/ModAVD/ModAVDQemu) is pinned to the commit of this release's window, [ModAVDGfxstream](https://github.com/ModAVD/ModAVDGfxstream) and [ModAVDCrashpad](https://github.com/ModAVD/ModAVDCrashpad) use the `release/0.53` branch.

Space and time of one clean build (2026-12-18, Windows x64 Release, four sync workers, four build jobs):

| Stage | Window-only measurement |
| --- | ---: |
| Git packs retained from the fresh checkout | 8.38 GiB |
| Source working tree (excluding `.repo` and `objs`) | 32.88 GiB before sparse checkout; 7.17 GiB after |
| CMake configure, measured separately | 44.30 seconds |
| Cold Fishtank build and component install | 22 min 13.48 seconds |
| Warm build after changing one comment in one C++ translation unit, then relink and install | 11.16 seconds |
| Cold `objs` (includes the install directory below) | 3.93 GiB |
| Fishtank install directory | 170 files, 335.51 MiB total |

Sparse checkout happens after the sync, so have about 33 GiB ready for the source working tree, plus about 8.5 GiB for `.repo`.

Run this on Windows with Developer Mode on (an ordinary process can create NTFS symlinks), from the parent directory of your `ModAVD` clone; keep the path short. With `core.symlinks=false`, Git writes aliases such as `clang-cl.exe` as text and the configuration fails; the script turns the setting on only for the child PowerShell and its Git processes. The first time, use `$mode = 'new'` to create `window-src`. If the sync is interrupted, set `$mode` to `'resume'` and run it again from the same parent directory; it continues the sync without deleting the sources.

```powershell
$mode = 'new'
$modavd = (Resolve-Path -LiteralPath '.\ModAVD' -ErrorAction Stop).Path
$src = Join-Path $PWD.Path 'window-src'

pwsh -NoProfile -Command {
    param([string]$src, [string]$modavd, [ValidateSet('new','resume')][string]$mode)
    $ErrorActionPreference = 'Stop'
    if ($PSVersionTable.PSVersion -lt [version]'7.2') {
        throw 'PowerShell 7.2 or newer is required'
    }
    $gitOutput = git --version
    $gitVersion = [regex]::Match([string]$gitOutput, '^git version (\d+\.\d+(?:\.\d+)?)')
    if ($LASTEXITCODE -ne 0 -or -not $gitVersion.Success -or
        [version]$gitVersion.Groups[1].Value -lt [version]'2.31') {
        throw 'Git 2.31 or newer is required'
    }

    $n = [int]$env:GIT_CONFIG_COUNT
    Set-Item "Env:GIT_CONFIG_KEY_$n" 'core.symlinks'
    Set-Item "Env:GIT_CONFIG_VALUE_$n" 'true'
    $env:GIT_CONFIG_COUNT = ($n + 1).ToString()

    if ($mode -eq 'new') { New-Item -ItemType Directory -Path $src | Out-Null }
    Set-Location -LiteralPath $src
    if ($mode -eq 'new') {
        repo init -u https://github.com/ModAVD/ModAVD -b main -m manifests/window.xml --depth=1
        if ($LASTEXITCODE -ne 0) { throw 'repo init failed' }
    }
    if (-not (Test-Path -LiteralPath '.repo/manifest.xml' -PathType Leaf)) {
        throw 'Resume requires the same initialized window checkout'
    }

    repo sync -c -j4 --no-tags --no-clone-bundle
    if ($LASTEXITCODE -ne 0) { throw 'repo sync failed; keep the directory and inspect the failing project' }

    [xml]$manifest = Get-Content -LiteralPath '.repo/manifests/manifests/window.xml' -Raw
    $projects = @($manifest.SelectNodes('/manifest/project'))
    if ($projects.Count -ne 53) { throw 'Unexpected project count in the window manifest' }
    foreach ($p in $projects) {
        $path = $p.GetAttribute('path')
        if (-not $path) { $path = $p.GetAttribute('name') }
        if (-not (Test-Path -LiteralPath (Join-Path $path '.git'))) { throw "Missing checkout: $path" }
        $rev = $p.GetAttribute('revision')
        if ($rev -match '^[0-9a-f]{40}$') {
            $expected = $rev
        } elseif ($p.GetAttribute('remote') -eq 'modavd' -and $rev -eq 'release/0.53') {
            $expected = git -C $path rev-parse --verify "refs/remotes/modavd/$rev^{commit}"
            if ($LASTEXITCODE -ne 0) { throw "Missing fetched release ref: $path" }
        } else {
            throw "Unexpected manifest revision: $path"
        }
        $head = git -C $path rev-parse --verify HEAD
        if ($LASTEXITCODE -ne 0 -or $head -ne $expected) { throw "HEAD mismatch: $path" }
    }
    Write-Host "Verified $($projects.Count) project HEADs"
    & "$modavd/tools/build/window-sparse.ps1" -Root $src

    $clang = (Get-Content 'external/qemu/android/build/toolchains.json' -Raw | ConvertFrom-Json).clang
    $bin = (Resolve-Path -LiteralPath "prebuilts/clang/host/windows-x86/$clang/bin").Path
    foreach ($exe in 'clang-cl.exe', 'lld-link.exe', 'llvm-lib.exe') {
        $link = Get-Item -LiteralPath (Join-Path $bin $exe) -Force
        if ($link.LinkType -ne 'SymbolicLink' -or -not $link.ResolveLinkTarget($true).Exists) {
            throw "$exe is not a native symlink to an existing tool"
        }
    }
} -args @($src, $modavd, $mode)
if ($LASTEXITCODE -ne 0) { throw 'Window checkout failed; stop before configuring' }
```

After the sync the script checks the HEAD of all 53 projects: `gfxstream` and `crashpad` against the `release/0.53` just fetched, the others against the commits in the manifest. Sparse checkout runs only when all of them match. Stop if a project fails to sync.

`window-sparse.ps1` only changes the sparse checkout settings of those three projects (git non-cone patterns); they survive `repo sync`:

- Qt: the root files, `deps\`, `windows_msvc-x86_64\` (about 3.2 GB of 16.8 GB);
- common: without the `linux*` and `darwin*` folders of each library (about 0.8 GB of 9.1 GB);
- clang: the root files, `toolchain-prebuilts\` and the version `external/qemu/android/build/toolchains.json` names (about 0.9 GB of 4.8 GB).

## Building

Continue in the same PowerShell session after the checkout succeeds, with the same `$src` and `$modavd`. Leave `clean` and `removeleftover` disabled; `clean` deletes all of `--out` by default (the incremental build cache here).

```powershell
$objs = Join-Path $src 'objs'
Set-Location -LiteralPath (Join-Path $src 'external/qemu')
$framegen = @(python "$modavd/tools/build/framegen.py" prepare --out (Join-Path (Split-Path $src) 'framegen-sdk') --gfxstream '<engine gfxstream repository>')
if ($LASTEXITCODE -ne 0) { throw 'Frame generation SDKs are not ready' }
$framegen = @($framegen | ForEach-Object { '--cmake_option'; $_ })
python android/build/python/cmake.py --out $objs --task-disable clean --task-disable removeleftover --task-disable compile --task-disable distribution --task-disable prebuilts --task-disable ctest --task-disable emugentest --task-disable genentriestest --task-disable coveragereport --task-disable packagesamples --task-disable zipintegrationtests --task-disable integrationtest @framegen
if ($LASTEXITCODE -ne 0) { throw 'Fishtank configure failed' }
python "$modavd/tools/build/fishtank.py" build --aosp $src --objs $objs
if ($LASTEXITCODE -ne 0) { throw 'Fishtank build failed' }
python "$modavd/tools/build/framegen.py" check --install (Join-Path $objs 'distribution-fishtank/fishtank')
if ($LASTEXITCODE -ne 0) { throw 'Fishtank lacks a frame generation backend' }
```

`framegen.py prepare` gets the three SDKs for frame generation and super resolution (FSR, XeSS, DLSS) at the versions and SHA-256 pinned in `framegen-sdk.json`, takes the shared `capture-v4-wire.h` from the engine's gfxstream, and prints four CMake options. Downloads stay in `dl\` under `--out` and are fetched again if deleted. Anything that cannot be downloaded or verified stops it.

- `--gfxstream` is a Git repository with the gfxstream commit of this version's engine: `hardware/google/gfxstream` of the engine build, or a clone of [ModAVDGfxstream](https://github.com/ModAVD/ModAVDGfxstream). The default commit is the one `patches/series.json` registers for `engine/gfxstream`; until the engine patches are registered, name it with `--gfxstream-commit`.
- Put `bin\10.0.26100.0\x64` of the Windows SDK on PATH before configuring; the shaders need its `dxc.exe`.
- When an SDK is missing, CMake reports no error and leaves that backend out, so run `framegen.py check` after the build. It looks in `fishtank.exe` for the code of each backend that loads its runtime library. The `.mdpr` section only shows that the DLSS SDK was there and is no evidence.
- The vendors' runtime libraries do not ship with the window; the manager downloads them from the vendors. `check` stops if one is in the install directory.
- Window sources of 0.60.0 and earlier do not have these backends: skip these steps. You can also build without the SDKs while changing something else, but such a window cannot be packaged.

The component goes into `$objs\distribution-fishtank\fishtank\`. To try your own change, run `fishtank.py install --objs $objs --engine <copy path> --require-same-dlls` on a **copy** of an installed `sdk\emulator`. It checks the DLLs and overwrites `fishtank.exe` in the target. Do not run it on the SDK in use.

<a id="independent-fishtank-archive-e33"></a>

## Independent Fishtank archive

The window archive of a release is built from locked sources. [`window-source-lock.json`](window-source-lock.json) records the public ModAVD manifest commit (`manifest_commit`) and the commits of the 53 projects. Make a new slim checkout from that manifest commit, then configure and build it as above. Do not reuse another SDK or an old `objs`, edit the manifest or substitute another revision. Then pack it:

```powershell
python -I tools/build/package-window.py --source <slim-root> --install <slim-root>/objs/distribution-fishtank/fishtank --licenses <reviewed-window-notices-directory> --output <new-output-dir> --version <registered-release-version> --toolchain "<observed toolchain>" --protocol "<verified protocol>"
```

`package-window.py` checks that:

- the effective manifest and the synced projects match the lock exactly, no project has local changes, and every HEAD is the locked commit;
- every DLL the window EXE imports directly is there, and the install directory matches `window-runtime-files.txt` with nothing missing or extra, including both locations of the Qt WebEngine resources;
- if the window source has the frame generation backends, all three are built in and no vendor library is in the directory (the same as `framegen.py check`);
- the license directory has the window's own `NOTICE.txt` and `NOTICE.csv`, the full `LGPL-3.0.txt` and `GPL-3.0.txt` for Qt, a `GPL-2.0.txt` identical to `external/qemu/COPYING` in the locked QEMU checkout, and the applicable third-party texts. The "Binaries using the license" column of `NOTICE.csv` has to list each Qt DLL and every file under `lib64/qt/`. If the dependencies have not changed, use the `LICENSES` folder of the previous window ZIP in [ModAVDPrebuilts](https://github.com/ModAVD/ModAVDPrebuilts), without its `window-source-lock.json`, and change the ModAVDQemu commit and the window version in `NOTICE.txt` and `NOTICE.csv` to those of this version, whichever one they name now (`external/qemu` in `window-source-lock.json` has the commit). The packaging script does not check these two: if you miss them, the source links stay old. For the first version with the frame generation backends, also add `fsr\Kits\FidelityFX\docs\license.md` and `streamline\license.txt` from `framegen.py prepare` to the license directory and list both in the two NOTICE files: code from these two is compiled into `fishtank.exe`.

Any mismatch stops it. The result is a ZIP and a JSON manifest with the size and SHA-256 of the ZIP and of every file; the ZIP carries a copy of the source lock.

Keep this slim checkout: a release points `-WindowSource` at it, and the release tools check its Git objects offline. A release also needs the eight official Qt 6.5.3 source archives published with 0.53.0 in the source baseline directory, and puts the source lock and the window section of `SOURCES.txt` into the sources ZIP.

### Rotating the lock for a new release

1. The maintainer replays the new window patches from the public base in ModAVDQemu's `release/<version>` branch and pushes the commit to that public repository. Do the same in the respective public repository if gfxstream or Crashpad changes.
2. Register `window/qemu/<version>` in `patches/series.json`, `patches/BASE.md` and the patch directory. Register `window/gfxstream/<version>` or `window/crashpad/<version>` for any of those projects changed for this release.
3. Update `release_version`, each relevant `commit`, `tree` and `patch_group` in `window-source-lock.json`, and update the public `manifest_commit`, `manifest_sha256` and `qemu_copying_sha256` when they actually change. If gfxstream or Crashpad has no new patches, keep its earlier registered group and tree and state `"reuse": {"from_release": "0.53.0", "no_new_patches": true}` (use the actual earlier release). The earlier version, its registered group and the locked commit tree must agree. A newer registered group for the same project, up to and including this release, blocks reuse.
4. Make a fresh slim checkout with all the locked Git objects; select the manifest with `repo init -m manifests/window.xml`. Do not reuse an AOSP checkout with `local_manifests` or an old `objs`. Rebuild and run `package-window.py --source <slim-root> --version <version>` with the remaining arguments above. If an object is missing, check out the exact named commit rather than switching revisions or weakening verification.
5. For the release, pass the new archive and manifest, `-Version`, and `-WindowSource` pointing to this checkout. An older archive cannot simply be relabelled; to ship one unchanged, see the next section.

### Reusing a released window (no lock rotation)

When nothing about the window changed, a later release V can ship the window released in W unchanged, without a rebuild or a lock rotation: leave the window of W in [`package-inputs.json`](../pubrel/config/package-inputs.json), and the release chain fetches the bundle W published to check it. To run `release.ps1` alone, pass the same W archive, manifest and `-WindowSource`, plus `-WindowReusePackage <local copy of ModAVD-W-win-x64.zip>`. The tools check that the archive was built for a W older than V; that `vW` is a published tag, the ZIP's SHA-256 equals the value in `release/W.SHA256SUMS.txt` at that tag, and the window entry and every `sdk/emulator/window/` file in the ZIP's `modavd-manifest.json` match this archive file by file; that `window-source-lock.json` (still `release_version` W), `manifests/window.xml`, `window-runtime-files.txt`, every `window/` patch group and the groups the lock names (with their `series.json` entries) are identical to `vW`; and that no release after W and before V rotated the window lock or recorded a newer window row in `BASE.md`. If any check fails, or `-RequireRebuiltEngine` is given, rotate the lock and rebuild as above. A reuse adds no patch group, `BASE.md` row, window source branch or tag; the `window` entry of the package's `modavd-manifest.json` gains a `reuse` marker and the source bundle's `SOURCES.txt` names `vW` as the origin.

## Classic engine (no longer used)

The classic engine stays at 0.53.0 and is not rebuilt; see the [archive](https://modavd.github.io/en/archive/classic-engine) on the docs site. `build-sdk.ps1` is only kept for reproducing old builds. It needs a full AOSP checkout (about 32 GB to download, 64 GB unpacked, plus 50 GB or more for `objs` and `dist`); the parameters are described at the top of the script.

```powershell
pwsh -NoProfile -File tools/build/build-sdk.ps1 -Build 0.53 -WhatIf
```

Its `-WindowOnly` is no longer used either: an SDK built that way cannot be packaged together with an independent window archive, and the release tools reject it.
