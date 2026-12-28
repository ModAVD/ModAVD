# Building the new engine

[简体中文](README.md) | **English**

The new engine in the Windows package is built here. `build-next.ps1` replays the patches in [`patches/engine/`](../../../patches/engine/) onto an `emu-main-next` source tree, builds it with Bazel, runs the unit tests and packs the result: a product ZIP and `build-next-manifest.json`. Both are uploaded to [ModAVDPrebuilts](https://github.com/ModAVD/ModAVDPrebuilts) and [registered](../../pubrel/README.en.md#assembling-from-published-builds-only); the release chain takes them from there. Use a separate checkout, not the one for [building the window program](../README.en.md).

For a first build: [prepare a separate checkout](#prepare-a-separate-checkout), then [build it with one command](#build-it-with-one-command). If it fails, see [common problems](#common-problems).

## Disk

About 11.6 GiB of source and about 15 GiB of Bazel build cache; a build from scratch uses about 27 GiB in all (source, cache and one package). Each extra build directory (a different `-OutputRoot`) adds about 6.5 GiB.

`-MinFreeGB` (default 60 GiB) is the headroom the script keeps on the output disk: it checks once before starting, and again before and during each Bazel stage and the tests, and stops below it. With source and output on the same disk and starting from nothing, have about 90 GiB free. Lower `-MinFreeGB` if space is tight.

## Prepare a separate checkout

Use a version of repo that supports [linkfile and base-rev under extend-project](https://gerrit.googlesource.com/git-repo/+/HEAD/docs/manifest-format.md)
and a Git installation that can create symlinks. Preserve original bytes and symlinks from the first checkout.
On Windows, check that `core.autocrlf=false`, `core.symlinks=true` and `core.longpaths=true` apply to this checkout.
There is no need to change global settings.

In PowerShell 7.2 or later, set `$next` to the absolute path of this tools directory. Start in a **new, empty directory**.
The local manifest adds four links that upstream lacks and pins every project of a Windows checkout to the revision the patches
are made for: the upstream branches keep moving, and the patches only apply to this set. See
[why a local manifest is needed](#why-a-local-manifest-is-needed). Once upstream has fixed these, stop copying it as is.
In an existing checkout, inspect the destinations
first so that repo sync cannot replace local files.

```powershell
repo init -u https://android.googlesource.com/platform/manifest -b emu-main-next --platform=windows
New-Item -ItemType Directory -Path .repo/local_manifests -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $next 'emu-main-next.xml') -Destination .repo/local_manifests/
repo sync -c -j4
& (Join-Path $next 'check-layout.ps1') -SourceRoot $PWD.Path
```

The [checker](check-layout.ps1) runs offline and only reads files. It checks the link targets and the presence of all five protocol files, then verifies
the SHA-256 digests of the local Bazel registry's patches and overlays against each module's `source.json`.
With the upstream manifest of 2026-12-12 it reports Bazel 9.3.3, 8 links, 32 patches and 181 overlay files.
If a digest differs, check line endings and symlinks. Keep the registry digests intact.
The checker does not verify installed toolchains or external downloads.

## Stage the netsim protocol for this build

`build-next.ps1` does this step before every build; run it yourself only when building in stages.

Switching `tools/netsim` alone still leaves `mutable_cellular_properties` missing because Bazel reads the prebuilt
repository by default. [stage-netsim.ps1](stage-netsim.ps1) verifies both files by SHA-256 and creates a temporary
tree of links outside the checkout. Only `netsim/proto/netsim/startup.proto` points to the source version pinned by the local manifest.
Do not write through the links. Set `$temp` to an absolute temporary directory or omit `-TempRoot` to use the
[local configuration](../../README.en.md).

```powershell
$commonRepo = & (Join-Path $next 'stage-netsim.ps1') -SourceRoot $PWD.Path -TempRoot $temp
```

The netsim executables remain unchanged.

## Build it with one command

[build-next.ps1](build-next.ps1) chains "check the checkout → replay patches → build → run the upstream unit tests →
package → write the manifest" into one command. It needs PowerShell 7.2 or later and only sets environment
variables in its own process; it does not change system settings.

| Parameter | Meaning |
| --- | --- |
| `-SourceRoot` | Root of the `emu-main-next` checkout (the directory `repo` creates) |
| `-Bazel` | Bazel executable of the version in `.bazelversion`, from the [Bazel releases](https://github.com/bazelbuild/bazel/releases); the script stops on any other version. The one under `prebuilts` in the checkout may differ |
| `-OutputRoot` | Output root for Bazel's user root, output base, temporary directory, logs and artifacts. Keep it short |
| `-Dism` | Optional directory of the DISM override repository; without it the `dism_adk` override is not added (ADK in its upstream default location) |
| `-BashPath` | Optional Git's own `bash.exe`; without it the script derives it from `git.exe` instead of using a WSL bash from PATH |
| `-Jobs` | Parallelism for both `--jobs` and `--local_resources=cpu`; defaults to half the cores |
| `-MinFreeGB` | Minimum free space in GB on the output drive; default 60 |
| `-Version` | Optional version written to `modavd-engine.json` in the artifact; defaults to `dev` |
| `-StockOnly` | Build the stock tree without replaying patches; every patched repository must be at its base commit |
| `-SkipTests` | Do not run the unit tests. The targets are listed in `$UpstreamTests` and `$SeriesTests` in the script; with `-StockOnly` only `$UpstreamTests` run |
| `-DryRun` | Print each command instead of running it; does not check the source tree |

Example (use your own paths):

```powershell
& "$next\build-next.ps1" -SourceRoot D:\src\emu-main-next -Bazel D:\tools\bazel.exe `
    -OutputRoot D:\out -Dism D:\adk-dism -Jobs 12
```

A dry run works on a machine without a source tree:

```powershell
& "$next\build-next.ps1" -DryRun -OutputRoot D:\out -Jobs 12
```

The artifact is `<OutputRoot>\dist\sdk-repo-windows-emulator-developer.zip`, with upstream's `emulator\bin\android.exe`
(the Device Hub entry point that downloads things from the network) removed and a `modavd-engine.json` marker
next to `emulator.exe` (version, goldfish upstream base commit, SHA-256 of `emulator.exe` and of
`bin/qemu-system-x86_64.exe`, with keys relative to the marker's directory). The artifact path comes from
`bazel cquery --output=files` instead of a hard-coded configuration directory name; the `up-to-date:` lines in
the build log are used as a cross-check. `build-next-manifest.json` next to it (`schema` 2) records the base
commits, each patch group's directory, repository, base, actual build commit (`head`), patch count and replayed tree,
the public upstream bases (`upstream`, each
`{name, path, commit}`: QEMU at `third_party/qemu` in the source tree (its AOSP project name is
`platform/external/qemu`; they are not the same thing) and gfxstream at `hardware/google/gfxstream`; a
missing directory or commit stops the build and names the project), the artifact name, size and SHA-256, the
marker's SHA-256, version and per-file hashes, the duration of each phase and the Bazel version number.
`linkedLibraries` lists the third-party repositories on each program's link command; packaging checks the license
notices against it (see [Third-party sources of the new engine](../../pubrel/NEXT-SOURCE-OFFER.md#when-the-engine-gains-a-library-or-a-program)).

The QEMU commit in `upstream` is the `engine/qemu/` group's `base`, not the locally patched commit.

Replay the `engine/` groups in `patches\series.json`: `engine/goldfish/` maps to `hardware/generic/goldfish` and
`engine/qemu/` to `third_party/qemu`. Unknown groups, mismatched repositories and duplicate repositories are errors.
At the base commit the script creates a branch starting with `modavd-next-` and runs `git am --keep-cr`. It reuses
a matching tree only if the base is an ancestor and the commit count matches. A dirty working tree or any other commit makes the script stop
without touching your changes.

Optional `engine/gfxstream/<directory>` groups map to `hardware/google/gfxstream`. For a declared group, the manifest records the public baseline under `upstream` and the replayed HEAD and tree under `groups`. Without a group, the existing unpatched path is unchanged.

Optional `engine/libslirp/<directory>` groups map to `third_party/libslirp` (its AOSP project name is `trusty/external/qemu-libslirp`). Only a declared group is recorded in the manifest, with its public baseline under `upstream` and the replayed HEAD and tree under `groups`. Without a group, libslirp does not appear in the manifest.

## Common problems

- **Bazel writes its cache to the system drive.** Always pass `--output_user_root`. The script points it at
  `<OutputRoot>\bazel-user-root` and the output base at `<OutputRoot>\output-base`; without it the first build
  takes several GB under `%USERPROFILE%`.
- **Bazel picks up WSL's bash.** The script sets `BAZEL_SH` to Git's own `bash.exe` in its process only
  (`-BashPath` overrides it) and leaves system environment variables alone.
- **Paths are too long and Bazel's generated Python programs cannot find the interpreter.** Keep `-OutputRoot`
  near the drive root and short (for example `D:\out`); the script warns above 60 characters.
- **`dismapi.h` / `dismapi.lib` are missing.** They come with the Deployment Tools in the Windows ADK. Put them in
  a dedicated directory under the ADK license, prepare the override repository as in "Verify the build in
  stages", and pass it as `-Dism`. Omit it when the ADK is installed in its upstream default location.
- **The netsim protocol revision is wrong.** Before every build the script runs `stage-netsim.ps1` and passes the
  temporary repository through `--override_repository=goldfish_prebuilts_common+=...`; there is nothing to
  prepare by hand.
- **The build uses every core.** `-Jobs` sets both `--jobs` and `--local_resources=cpu`; the default uses half the
  cores.
- **The artifact contains `emulator\bin\android.exe`.** That is upstream's Device Hub entry point, which downloads
  things from the network. The script removes it when packaging, checks that every other ZIP entry is still there,
  and checks that no `android.exe` entry remains anywhere in the ZIP.
- **The build fills the disk.** During the build and tests the script checks the `-OutputRoot` drive every 60
  seconds. Below `-MinFreeGB` it first records the reason in memory (phase, free space, threshold, time) and
  immediately stops the running Bazel client command (with its child processes, using the process object and
  start time captured when it was started). Only then does it try to write this run's own
  `<OutputRoot>\logs\DISK-LOW.<run id>.txt`; if that write fails it logs one line and changes neither the stop nor
  the error message or the non-zero exit. If the server is still running a few seconds later, the script stops it
  only when it can prove the process is this run's server: the executable must be under
  `<OutputRoot>\bazel-user-root` and its start time must match `output-base\server\server.starttime`. If either
  cannot be read or does not match, the process is left alone and the script says the identity could not be
  confirmed. Before every phase it checks the in-memory stop state; once set, no later phase starts and the
  script fails with the free space and threshold at that time. Markers belong to one run: logs and markers from
  earlier runs are kept but do not affect the current run. A successful run still shuts down the server
  separately; when this run was already stopped by the watchdog and its server is confirmed gone, that shutdown
  is skipped so it cannot wait on the same command lock.

## Verify the build in stages

These manual steps are what `build-next.ps1` does in order; they stay separate for troubleshooting.
Run Bazel from the checkout root. Set `$bazel` to the executable for the version in `.bazelversion`,
and `$out` to a short absolute path for a separate temporary output directory in the workspace. Long paths on Windows can prevent
Bazel's generated Python programs from finding the interpreter or `encodings`. A junction can resolve back to the
long path. These commands use the [AOSP configuration](https://android.googlesource.com/platform/build/bazel/+/3085c55124eb9bcf544c56032d154a1c7b3bdbf6/base.bazelrc)
and the host Visual Studio C++ Build Tools and Windows SDK. They preserve the upstream lockfile and download checks.
MSVC 14.44.35207 and Windows SDK 10.0.26100.0 are known to work.
[Breakpad](https://android.googlesource.com/platform/external/google-breakpad/+/9d85e9d9d70ce17afe0f5581d62b737030e1777b/src/common/BUILD.bazel)
also uses the DIA SDK and x64 ATL. A missing `atlbase.h` may only surface when compiling `dia_util.cc`.

```powershell
$startup = @('--nosystem_rc', '--nohome_rc', "--output_base=$out")
$common = @('--config=aosp', '--lockfile_mode=error', '--symlink_prefix=/',
            "--override_repository=goldfish_prebuilts_common+=$($commonRepo.Replace('\', '/'))")
$target = '@goldfish//emulator:release'
& $bazel @startup build @common --nobuild $target
```

`--nobuild` analyzes the target and may download dependencies. Compilation also needs `Include/dismapi.h`
and `Lib/amd64/dismapi.lib` from the Deployment Tools in the [Windows ADK](https://learn.microsoft.com/windows-hardware/get-started/adk-install).
The [upstream toolchain](https://android.googlesource.com/platform/build/bazel/+/3085c55124eb9bcf544c56032d154a1c7b3bdbf6/extensions/toolchain.bzl)
allows the directory to be missing during analysis. The failure shows up when compiling `emulator-check`.

Skip this optional step if the ADK is installed at the location expected by upstream. If you have the two files
under the ADK license in a dedicated temporary directory, preserve the relative paths above and set `$dism`
to its absolute path. Only write to that temporary directory. Leave installed ADK files untouched.
The Bazel repository name below is specific to this snapshot.

```powershell
Copy-Item -LiteralPath 'build/bazel/toolchains/cc/windows_clang/dism_adk.BUILD' -Destination (Join-Path $dism 'BUILD.bazel')
New-Item -ItemType File -Path (Join-Path $dism 'REPO.bazel') | Out-Null
$common += "--override_repository=goldfish_build++toolchain+dism_adk=$dism"
```

Check the Python generators and the WHPX check library before building the full target. Check each exit code.

```powershell
& $bazel @startup build @common --config=release '@goldfish//emulator/libs/hardware_config:hw-config-gen' '@mesa3d//:generate_lvp_icd'
& $bazel @startup build @common --config=release '@goldfish//emulator/launcher/emulator-check:whpx'
& $bazel @startup build @common --config=release $target
```

Then run the upstream unit tests:

```powershell
$tests = @(
    '@goldfish//emulator/libs/hardware_config:memory_config_test'
    '@goldfish//emulator/launcher/launch_qemu:memory_device_test'
    '@goldfish//emulator/launcher/launch_qemu:disk_drive_test'
    '@goldfish//emulator/launcher:gpu_selection_test'
    '@goldfish//emulator/libs/discovery:emulator_advertisement_test'
    '@goldfish//emulator/plugin/netsim/grpc_transport:startup_chip_test'
)
& $bazel @startup test @common --config=release --test_output=errors @tests
```

The patches are based on [goldfish e5796de](https://android.googlesource.com/platform/hardware/generic/goldfish/+/e5796de409e8e612fa969f313ceabb4a9ea61d93/)
with [QEMU e5999e0](https://android.googlesource.com/platform/external/qemu/+/e5999e05bcf002fbb49efe65942849d55b71488a/)
and [gfxstream 5c1c8f9](https://android.googlesource.com/platform/hardware/google/gfxstream/+/5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942/).

## Test these tools offline

Set `$work` to a new directory path in your workspace outside the AOSP checkout. The script keeps the fixtures
for inspection. Omit `-SourceRoot` to test just the manifest links, missing inputs, digests and out-of-bounds
paths. With the checkout above, it also copies both `startup.proto` files into the fixture and checks the
replacement, repeat runs and paths that point back into the source tree through symlinks. No Bazel run is needed.

```powershell
& (Join-Path $next 'test-next.ps1') -Work $work -SourceRoot $PWD.Path
```

[build-next.ps1](build-next.ps1) has its own offline tests. They need no Bazel run and no source tree: they create
small git repositories, a small `series.json`, ZIPs and a fake Bazel in a fresh directory, then test the four
replay cases, a replayed tree that does not match, removal of `emulator\bin\android.exe` without changing the other
entries, finding the artifact in a directory with the `-ST-<hash>` suffix, the marker file's contents and checks,
the branch head each group records, reading the upstream projects' commits (and the error naming a missing
directory), and the required arguments in the dry-run output.
Like real Bazel, the fake one fails `info`, `cquery`, `build` and `test` outside a workspace directory. The fake
artifact is read-only and uses the real layout: the root is `emulator\` and the qemu main binary is in `emulator\bin\`.
The disk watchdog is covered too: the fake Bazel can hang, free space is injected by a script block and the check
interval is shortened, and the tests verify that the hung client and the server are stopped, that no later phase
starts, that an old marker from a previous run does not affect this run, and that every phase still runs when the
watchdog does not trigger. They also check that a failed marker write still stops the client and makes the script
entry point exit non-zero with the disk reason in the error, and that a server record pointing at a process with
the wrong identity is left alone while a matching one is stopped.

```powershell
& (Join-Path $next 'test-build-next.ps1') -Work $buildWork
```

## Why a local manifest is needed

On 2026-12-12, [AOSP manifest 120d664](https://android.googlesource.com/platform/manifest/+/120d664b6ff51738f70cefbed7fb87550183f758/default.xml)
linked only `MODULE.bazel`, the lockfile, `.bazelrc` and `.bazelversion` from the build project into the checkout root.
[build/bazel 3085c55](https://android.googlesource.com/platform/build/bazel/+/3085c55124eb9bcf544c56032d154a1c7b3bdbf6/toplevel.MODULE.bazel)
also references `//build/bzlmod:toolchain.MODULE.bazel` and `//:vendor.MODULE.bazel`.
Even `bazel query` fails if the first include is missing.

The [local manifest](emu-main-next.xml) adds four links to the same project. The root `BUILD.bazel` and `REPO.bazel`
use the corresponding upstream `toplevel.*` files, `build/bzlmod` links to the upstream directory, and
`vendor.MODULE.bazel` selects the [public AOSP module](https://android.googlesource.com/platform/build/bazel/+/3085c55124eb9bcf544c56032d154a1c7b3bdbf6/bzlmod/aosp.MODULE.bazel).

There are also two revision mismatches. The manifest selects `studio-main` for `tools/analytics-library`. That branch ends at
[aaf1c00](https://android.googlesource.com/platform/tools/analytics-library/+/aaf1c002a05ed837069eb494db62aaf86d1accba/protos/src/main/proto/)
and lacks `analytics_settings.proto`, `android_cli_stats.proto` and `model_registry.proto`.
The [goldfish build rules](https://android.googlesource.com/platform/hardware/generic/goldfish/+/e5796de409e8e612fa969f313ceabb4a9ea61d93/studio_stats.BUILD) require all three.
The local manifest pins [29b3bf3](https://android.googlesource.com/platform/tools/analytics-library/+/29b3bf3920daf6c5574b3bf4a7c9001e8aecadde/)
from build 17124834, the same build as goldfish.

The [netsim client](https://android.googlesource.com/platform/hardware/generic/goldfish/+/e5796de409e8e612fa969f313ceabb4a9ea61d93/emulator/plugin/netsim/grpc_transport/startup_chip.cc#54)
uses `Chip.cellular_properties`, which is missing from [the prebuilt startup.proto](https://android.googlesource.com/platform/prebuilts/android-emulator-build/common/+/9a1433b8f1217e4f50f0c8c423dbbc3b167fd230/netsim/proto/netsim/startup.proto).
The local manifest pins `tools/netsim` to [80f683d](https://android.googlesource.com/platform/tools/netsim/+/80f683d1787dc543c0a43483fd5e650fea2cd172/proto/netsim/startup.proto)
for a protocol definition that retains the existing field numbers. Only these two projects
are on another branch than the upstream manifest says. The others are pinned to commits of their own branches from around build 17124834.
When the upstream base changes, change the revisions here together with the patches.
If upstream changes the original branches, `base-rev` makes repo stop. Recheck the revisions and links before proceeding.

For the early same-host comparison with the classic engine, see [RESULTS.en.md](RESULTS.en.md).
