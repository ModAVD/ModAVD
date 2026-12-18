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

A full AOSP emulator checkout (`emu-main-dev`, depth=1) downloads about 32 GB and takes about 64 GB unpacked, and a build adds 50 GB or more of `objs` and `dist`. For the window program alone use the slim checkout:

| | Download | Unpacked |
| --- | ---: | ---: |
| Full checkout | about 32 GB | about 64 GB |
| `manifests/window.xml` | about 7.4 GB | about 33 GB |
| plus `window-sparse.ps1` | about 7.4 GB (git objects unchanged) | about 7 GB |

Measured on the 0.53.0 checkout (GiB). Building only `fishtank`: the first build leaves about 10 GB of `objs` and no `dist`. The base SDK `sdk-0.53.0` is about 1.1 GiB, and each version copies it once more. Rebuilding the classic engine from scratch (normally no longer needed): the full checkout unpacks to about 64 GB, and one build with debug info adds about 45 GB.

`window.xml` derives from `manifest-0.53.0.xml` without what only the classic engine itself uses: jdk, deqp, adt-infra, archive, mesa3d, mesa, mesa-deps, tools/emulator and system-images. The CMake configuration of `external/qemu` needs the whole tree, so the small projects it reads stay. qemu, gfxstream and crashpad come straight from the organisation's source repositories [ModAVDQemu](https://github.com/ModAVD/ModAVDQemu), [ModAVDGfxstream](https://github.com/ModAVD/ModAVDGfxstream) and [ModAVDCrashpad](https://github.com/ModAVD/ModAVDCrashpad) at `release/0.53`, already replayed from `patches/`.

```powershell
# a new checkout (keep the folder name short: without long paths enabled, the deepest paths are near 260 characters)
mkdir E:\aosp; cd E:\aosp
repo init -u https://github.com/ModAVD/ModAVD -b main -m manifests/window.xml --depth=1
repo sync -c -j8 --no-tags --no-clone-bundle
# keep only what Windows needs from Qt, common and clang (run from a ModAVD clone; -Disable restores the full checkout)
pwsh -NoProfile -File <ModAVD clone>\tools\build\window-sparse.ps1 -Root E:\aosp
```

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
- Git 2.27 or later (`sparse-checkout`), repo, PowerShell 7.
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

Developers building to try it (no release, no snapshot):

```powershell
cd E:\aosp\external\qemu
# always disable clean and removeleftover: clean deletes the whole --out by default (here the incremental objs cache)
python android\build\python\cmake.py --out E:\aosp\objs --task-disable clean --task-disable removeleftover --task-disable compile --task-disable distribution --task-disable prebuilts --task-disable ctest --task-disable emugentest --task-disable genentriestest --task-disable coveragereport --task-disable packagesamples --task-disable zipintegrationtests --task-disable integrationtest
python <ModAVD clone>\tools\build\fishtank.py build --aosp E:\aosp --objs E:\aosp\objs
# the result is E:\aosp\objs\distribution-fishtank\fishtank\fishtank.exe. Compare its DLLs with sdk\emulator of ModAVD 0.53.0 or later:
python <ModAVD clone>\tools\build\fishtank.py install --objs E:\aosp\objs --engine <a copy of the ModAVD root>\sdk\emulator --require-same-dlls
```

`install` overwrites `fishtank.exe` in the target: use a copy of the ModAVD root, not the one in use.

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
3. Update `release_version`, each relevant `commit`, `tree` and `patch_group` in `window-source-lock.json`, and update the public `manifest_commit`, `manifest_sha256` and `qemu_copying_sha256` when they actually change. If gfxstream or Crashpad has no new patches, keep its earlier registered group and tree and state `"reuse": {"from_release": "0.53.0", "no_new_patches": true}` (use the actual earlier release). The earlier version, its registered group and the locked commit tree must agree. Do not mark new patches as reused.
4. Make a fresh slim checkout with all the locked Git objects; select the manifest with `repo init -m manifests/window.xml`. Do not reuse an AOSP checkout with `local_manifests` or an old `objs`. Rebuild and run `package-window.py --source <slim-root> --version <version>` with the remaining arguments above. If an object is missing, check out the exact named commit rather than switching revisions or weakening verification.
5. Pass the new archive and manifest, the explicit `-Version`, and `-WindowSource` pointing to that retained checkout when packaging the release. Do not reuse or relabel an older archive.
