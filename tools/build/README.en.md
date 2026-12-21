# Building the classic engine and the window program

[简体中文](README.md) | **English**

<!-- README.md and README.en.md correspond section by section: change both in the same PR. -->

These scripts build ModAVD's classic engine SDK and its window program `fishtank.exe` from the AOSP emulator source tree. The next-generation engine's build is in [`next/`](next/README.en.md).

| File | What it does |
| --- | --- |
| `build-sdk.ps1` | Incrementally builds `sdk-0.N.0`; `-WindowOnly` builds just the window program, see below |
| `fishtank.py` | Puts `fishtank.exe` into an SDK and checks the DLLs it imports; the `build` subcommand builds and installs only the `fishtank` target |
| `window-sparse.ps1` | Slim checkout: only what Windows needs from the Qt, common and clang prebuilt projects |
| `test_fishtank.py` | Offline tests of `fishtank.py` (run in CI) |

How the release uses these outputs: [tools/pubrel/README.en.md](../pubrel/README.en.md), "Build".

## From 0.54: the classic engine is not rebuilt, only the window program

Since new instances use only the new engine, the classic engine (Android 14) itself stays at 0.53.0 and is not rebuilt; the new engine's window program `fishtank.exe` is still built from the classic source tree. So:

- Each release only rebuilds `fishtank.exe`: `build-sdk.ps1 -WindowOnly -Version <this release>`. It only runs the CMake configuration and builds and installs only the `fishtank` target (about 40 % of the commands of a full build), copies the base SDK (by default `<EmuSrc>\sdk-0.53.0`) to `sdk-0.53.0-w<version>` and puts the new `fishtank.exe` in, keeping `Pkg.BuildId` 0.53.0.
- At run time `fishtank.exe` loads the base SDK's Qt, `libandroid-emu-*`, protobuf, abseil and other DLLs. Every non-system DLL the new exe imports must therefore be the same code as the base's (byte-identical apart from the link-time stamps a relink of unchanged code changes)'s; `fishtank.py install --require-same-dlls` compares them one by one and stops on a difference: the change touched a shared library, and the exe alone would not match the DLLs next to it.
- Version numbers: rebuilding the new engine moves the second digit; changing only the window program, the manager or components moves the third ([ModAVD#667](https://github.com/ModAVD/ModAVD/pull/667)).
- The source tree only needs what the window program needs: the slim manifest [`manifests/window.xml`](../../manifests/window.xml) plus `window-sparse.ps1`.

## Slim source checkout

Historical full-build figures: a full AOSP emulator checkout (`emu-main-dev`, depth=1) downloads about 32 GB and takes about 64 GB unpacked; `objs` and `dist` add 50 GB or more, and a classic engine build with debug info takes about 45 GB. The table below describes the separate window-only path. A release also copies the roughly 1.1 GiB base SDK `sdk-0.53.0`; that copy is not part of this table.

**One clean build on 2026-12-18**: Windows x64 Release, 53 projects from the public manifest, no old SDK or `objs` and no system-wide Qt. The checkout used four workers and the build used four jobs. The host had Visual Studio 2022 Build Tools 17.14.37710 and Python 3.12; CMake 4.1.2 and Ninja came from the source tree.

| Stage | Window-only measurement |
| --- | ---: |
| Git packs retained from the fresh checkout | 8.38 GiB |
| Source working tree (excluding `.repo` and `objs`) | 32.88 GiB before sparse checkout; 7.17 GiB after |
| CMake configure, measured separately | 44.30 seconds |
| Cold Fishtank build and component install | 22 min 13.48 seconds |
| Warm build after changing one comment in one C++ translation unit, then relink and install | 11.16 seconds |
| Cold `objs` (includes the install directory below) | 3.93 GiB |
| Fishtank install directory | 170 files, 335.51 MiB total |

The 8.38 GiB is retained Git pack data, not network interface traffic; protocol/TLS overhead and loose objects that were not counted are excluded. The measured 8.51 GiB in `.repo` already includes the packs. A fresh checkout takes up the pre-sparse space before it is trimmed. These figures are not a peak disk requirement or a timing guarantee.

All 20 of the EXE’s direct non-system DLL imports were present in the install directory. This shows the public slim tree builds the window component and passes that static import check; the window and emulator were not run, and dynamic loading, Windows compatibility and equivalence to the old SDK were not verified. The other 169 files matched between cold and warm builds; the EXEs differed even after normalizing timestamp and checksum fields. This is not a bit-for-bit reproducibility result. It does not validate a separate build system or a release artifact produced by `-WindowOnly`.

`window.xml` derives from `manifest-0.53.0.xml` without what only the classic engine itself uses: jdk, deqp, adt-infra, archive, mesa3d, mesa, mesa-deps, tools/emulator and system-images. The CMake configuration of `external/qemu` needs the whole tree, so the small projects it reads stay. qemu, gfxstream and crashpad come straight from the organisation's source repositories [ModAVDQemu](https://github.com/ModAVD/ModAVDQemu), [ModAVDGfxstream](https://github.com/ModAVD/ModAVDGfxstream) and [ModAVDCrashpad](https://github.com/ModAVD/ModAVDCrashpad) at `release/0.53`, already replayed from `patches/`.

Before downloading, check for [Git ≥ 2.31](https://git-scm.com/docs/git-config/2.31.0#Documentation/git-config.txt-GITCONFIGCOUNT) and [PowerShell ≥ 7.2](https://learn.microsoft.com/en-us/powershell/scripting/whats-new/what-s-new-in-powershell-72) with `git --version` and `$PSVersionTable.PSVersion`. The script also checks both versions before any download. Git supplies `GIT_CONFIG_COUNT`; PowerShell supplies the .NET runtime with `ResolveLinkTarget()`.

Use a Windows Developer Mode environment where the current user can already create native NTFS symlinks. Run from a short parent directory containing the `ModAVD` clone. With `core.symlinks=false`, Git writes aliases such as `clang-cl.exe` as text and configuration fails. The override below applies only to the child PowerShell and its Git processes. On the first run, leave `$mode = 'new'` to create `window-src`. If the same `window-src` was initialized but did not finish syncing, set `$mode` to `'resume'` and rerun from the same parent. The script skips initialization and `repo sync` refreshes the selected manifest and continues without deleting the source. Use the corrected `window.xml` from ModAVD `main`: the official `main` is only a branch hint, and `repohooks` stays pinned to [the same commit](https://android.googlesource.com/platform/tools/repohooks/+/ee593394dd36395f0f9433b738abf1859e92193d).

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

After sync, the script checks all 53 checkout HEADs, including the five Windows-only projects: pinned SHAs against the manifest and the three organization projects against the `release/0.53` refs fetched for this sync. Sparse checkout only runs after all match. Stop if another project fails to sync.

`window-sparse.ps1` only changes the sparse checkout settings of those three projects (git non-cone patterns); they survive `repo sync`:

- Qt: the root files, `deps\`, `windows_msvc-x86_64\` (about 3.2 GB of 16.8 GB);
- common: without the `linux*` and `darwin*` folders of each library (about 0.8 GB of 9.1 GB);
- clang: the root files, `toolchain-prebuilts\` and the version `external/qemu/android/build/toolchains.json` names (about 0.9 GB of 4.8 GB).

An existing full checkout can become a slim one in place: remove the projects above with `<remove-project>` in `.repo\local_manifests\` (so `repo sync` does not bring them back), delete their work trees and their folders under `.repo\projects` and `.repo\project-objects`, then run `window-sparse.ps1`. A slim checkout only builds the window program: the `-WindowOnly` source snapshot records the missing projects as `omitted` rather than inventing commits for them; a full build (without `-WindowOnly`) stops at its first snapshot in a slim checkout instead of building the classic engine for an hour in vain.

**A fresh checkout from `window.xml` is for developers building to try; the release's `-WindowOnly` does not work on it.** qemu, gfxstream and crashpad come from the organisation's replayed `release/0.53` (`depth=1`), whose commits differ from the original `mas/*` heads that `sdk-0.53.0`'s `build-info.json` records. `window-snapshot` requires the new heads to build on the classic heads and stops there; the patch export could not reach the base commits either. Releases slim the maintainer's source tree with its `mas/*` history in place (previous paragraph).

## What to install

- Visual Studio 2022 Build Tools (`toolchains.json` wants 17 or later): "Desktop development with C++" with MSVC v143 (0.53.0 used 14.44) and C++ ATL (linking needs `atls.lib`); the DIA SDK comes with the Build Tools.
- Windows SDK 10.0.26100.
- Python 3.12 (`cmake.py` and CMake use the one on PATH; `build-sdk.ps1` looks at `-Python`, `MODAVD_PYTHON` and the local config `Python`).
- Git 2.31 or later, repo, and PowerShell 7.2 or later.
- The compiler clang (`clang-r596125`), CMake and ninja are in the tree's `prebuilts\`; nothing else to install.
- A base SDK: maintainers use `<EmuSrc>\sdk-0.53.0` (with `build-info.json`). Developers who only want to build and try it use `sdk\emulator` of an installed ModAVD 0.53.0 or later as the run-time environment (below).

## Building the window program only

For a release (maintainers):

```powershell
pwsh -NoProfile -File tools/build/build-sdk.ps1 -WindowOnly -Version 0.54.0 -WhatIf
```

Drop `-WhatIf` to build. `-Build` is optional: it is the base SDK's build (if given it must match). `-BaseSdk` defaults to the local config `WindowBaseSdk`, then `<EmuSrc>\sdk-0.53.0`; `-MinFreeGB` defaults to 30. Steps:

1. `release_tools.py window-snapshot` takes the source snapshot: the base SDK's `build-info.json` as it is (it describes the classic engine that stays), plus `window_build` (the version, the slim checkout's manifest, one `window/<repo>/<version>` patch group for each repository whose head moved on from the classic build). A new head must build on the classic head, or it stops.
2. `cmake.py` only configures (compile, packaging and the other tasks are off); `fishtank.py build` runs `cmake --build objs --target fishtank` and `cmake --install objs --component fishtank` with the tree's own build environment.
3. A second snapshot is compared with the first; changed sources stop it.
4. The base SDK's `emulator\` is copied to `sdk-0.53.0-w<version>\emulator\`; `fishtank.py install --require-same-dlls` puts the new exe in and compares the DLLs.
5. `build-info.json` (with the hash of `fishtank.exe`) is written and the execution bridge payload put in, as for a normal build.

Developers building to try it (no release, no snapshot): continue in the same PowerShell session after the checkout succeeds, with the same `$src` and `$modavd`. Leave `clean` and `removeleftover` disabled; `clean` deletes all of `--out` by default (the incremental build cache here).

```powershell
$objs = Join-Path $src 'objs'
Set-Location -LiteralPath (Join-Path $src 'external/qemu')
python android/build/python/cmake.py --out $objs --task-disable clean --task-disable removeleftover --task-disable compile --task-disable distribution --task-disable prebuilts --task-disable ctest --task-disable emugentest --task-disable genentriestest --task-disable coveragereport --task-disable packagesamples --task-disable zipintegrationtests --task-disable integrationtest
if ($LASTEXITCODE -ne 0) { throw 'Fishtank configure failed' }
python "$modavd/tools/build/fishtank.py" build --aosp $src --objs $objs
if ($LASTEXITCODE -ne 0) { throw 'Fishtank build failed' }
```

The component goes into `$objs\distribution-fishtank\fishtank\`. To test compatibility with an installed SDK separately, use `fishtank.py install --objs $objs --engine <copy path> --require-same-dlls` on a **copy** of `sdk\emulator`. This checks the DLLs and overwrites `fishtank.exe` in the target. Do not run it on the SDK in use. The measured clean build stopped at component install, before this comparison.

## Full build (the classic engine itself)

```powershell
pwsh -NoProfile -File tools/build/build-sdk.ps1 -Build 0.42 -WhatIf
```

Needs a full checkout. Parameters and steps: [tools/pubrel/README.en.md](../pubrel/README.en.md), "Build". From 0.54 releases normally do not take this path.

## Independent Fishtank archive (E33)

For the independent Windows window archive, use a new short checkout from the exact public ModAVD manifest revision in
[`window-source-lock.json`](window-source-lock.json), not a copy of a base Classic SDK or an existing `objs`.
Use the slim build above to configure only and run `fishtank.py build`; don't run the `install` step that copies the EXE
into a Classic SDK. On Windows ensure Git checks out tool aliases as real symlinks (set `core.symlinks=true` only in
the checkout process, and check the aliases before configuring); use the pinned Windows projects too. Follow repohooks' branch hint
in the locked manifest, without editing the manifest or substituting another revision.

```powershell
python -I tools/build/package-window.py --source <slim-root> --install <slim-root>/objs/distribution-fishtank/fishtank --licenses <reviewed-window-notices-directory> --output <new-output-dir> --version <registered-release-version> --toolchain "<observed toolchain>" --protocol "<verified protocol>"
```

The producer checks the manifest and every clean public project head in the lock (including the three formerly movable organisation
branch heads), verifies the direct window DLL imports, and checks the **full** install inventory, including both
locations of the Qt WebEngine resources. It uses the exact Windows names expected by the release reader. Licensing
inputs must contain window-specific `NOTICE.txt` and `NOTICE.csv`, full `LGPL-3.0.txt` and `GPL-3.0.txt` for Qt,
the pinned QEMU checkout's full `external/qemu/COPYING` as `GPL-2.0.txt`, and applicable third-party texts. The
GPL-2.0 text retains the QEMU source terms; it does not change the licence of Fishtank's Apache-2.0 source. It writes a ZIP plus schema-1 JSON with the archive and per-file SHA-256
and size; the ZIP carries the **build-input** project lock. Missing, extra or unsafe files stop packaging.
The effective Repo manifest and synced project list must contain exactly the locked set. List each Qt DLL and
every file under lib64/qt/ in the NOTICE.csv "Binaries using the license" column, not merely in another
column. Retain this slim checkout so the release tools can verify its local Git objects.

The formal release baseline must contain the same eight official Qt 6.5.3 tarballs as 0.53.0 with the same
published hashes, and the archive's project lock must match the registered public sources. The source ZIP carries
the lock and a `SOURCES.txt` section. This is the existing source-package convention, not proof of the original Qt Windows CI inputs. Release tools validate the hashes of
the local source assets offline; the mirror link is a source offer, not an online validation step. Use reviewed
window-specific notices for releases. No Classic engine or updater behavior changes.

### Rotating the lock for a new release

1. The maintainer replays the new window patches from the public base in ModAVDQemu's `release/<version>` branch and pushes the commit to that public repository. Do the same in the respective public repository if gfxstream or Crashpad changes.
2. Register `window/qemu/<version>` in `patches/series.json`, `patches/BASE.md` and the patch directory. Register `window/gfxstream/<version>` or `window/crashpad/<version>` for any of those projects changed for this release.
3. Update `release_version`, each relevant `commit`, `tree` and `patch_group` in `window-source-lock.json`, and update the public `manifest_commit`, `manifest_sha256` and `qemu_copying_sha256` when they actually change. If gfxstream or Crashpad has no new patches, keep its earlier registered group and tree and state `"reuse": {"from_release": "0.53.0", "no_new_patches": true}` (use the actual earlier release). The earlier version, its registered group and the locked commit tree must agree. A newer registered group for the same project, up to and including this release, blocks reuse.
4. Make a fresh slim checkout with all the locked Git objects; select the manifest with `repo init -m manifests/window.xml`. Do not reuse an AOSP checkout with `local_manifests` or an old `objs`. Rebuild and run `package-window.py --source <slim-root> --version <version>` with the remaining arguments above. If an object is missing, check out the exact named commit rather than switching revisions or weakening verification.
5. Pass the new archive and manifest, the explicit `-Version`, and `-WindowSource` pointing to that retained checkout when packaging the release. Do not relabel an older archive; to ship one unchanged, see the next section.

### Reusing a released window (no lock rotation)

When nothing about the window changed, a later release V can ship the window released in W unchanged, without a rebuild or a lock rotation: pass the release chain or `release.ps1` the same W archive, manifest and `-WindowSource`, plus `-WindowReusePackage <local copy of ModAVD-W-win-x64.zip>` (the bundle W published). The tools check that the archive was built for a W older than V; that `vW` is a published tag, the ZIP's SHA-256 equals the value in `release/W.SHA256SUMS.txt` at that tag, and the window entry and every `sdk/emulator/window/` file in the ZIP's `modavd-manifest.json` match this archive file by file; that `window-source-lock.json` (still `release_version` W), `manifests/window.xml`, `window-runtime-files.txt`, every `window/` patch group and the groups the lock names (with their `series.json` entries) are identical to `vW`; and that no release after W and before V rotated the window lock or recorded a newer window row in `BASE.md`. If any check fails, or `-RequireRebuiltEngine` is given, rotate the lock and rebuild as above. A reuse adds no patch group, `BASE.md` row, window source branch or tag; the `window` entry of the package's `modavd-manifest.json` gains a `reuse` marker and the source bundle's `SOURCES.txt` names `vW` as the origin.
