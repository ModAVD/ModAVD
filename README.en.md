# ModAVD

[简体中文](README.md) | **English**

<!-- README.md and README.en.md match section by section: if you change one, change the other in the same PR. -->

![ModAVD](assets/banner-en.png)

[![Release](https://img.shields.io/github/v/release/ModAVD/ModAVD)](https://github.com/ModAVD/ModAVD/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/ModAVD/ModAVD/total)](https://github.com/ModAVD/ModAVD/releases)
[![Stars](https://img.shields.io/github/stars/ModAVD/ModAVD?style=flat)](https://github.com/ModAVD/ModAVD/stargazers)
[![QQ group](https://img.shields.io/badge/QQ_group-1121101737-12B7F5?logo=qq&logoColor=white)](https://qm.qq.com/q/LhFTP5ii4w)
[![Discord](https://img.shields.io/badge/Discord-join-5865F2?logo=discord&logoColor=white)](https://discord.gg/jauZQgGBH2)
[![Discussions](https://img.shields.io/github/discussions/ModAVD/ModAVD?label=Discussions)](https://github.com/ModAVD/ModAVD/discussions)

ModAVD is an Android emulator for Windows, with more platforms planned.

**Documentation: <https://modavd.github.io/en/>** (installation, upgrade, feedback, privacy, the components and how to contribute are all there)

> The documentation on `main` may describe unreleased changes. For installation and upgrades, follow the release notes for the version you use.

- [What is ModAVD](#what-is-modavd)
- [Tested games](#tested-games)
- [Requirements](#requirements)
- [Install](#install)
- [Upgrade](#upgrade)
- [Licenses and source code](#licenses-and-source-code)
- [Feedback](#feedback)
- [Community](#community)
- [Privacy](#privacy)
- [Support](#support)
- [Disclaimer](#disclaimer)
- [Icon and artwork](#icon-and-artwork)

## What is ModAVD

- Start an instance in a window from the manager, or run it without a window from the command line.
- A cloned instance comes with the original instance's games, sign-in state, and settings.
- Choose a resolution and a landscape or portrait orientation for each instance.
- Type directly in the emulator window with your Windows input method.
- Updating ModAVD keeps your existing instances, games, and sign-in state.
- ModAVD works with automation tools such as AUTO-MAS and MAA.

<!-- Add the manager instance list screenshot when available. -->

| Instance settings | Emulator window |
| --- | --- |
| ![Resolution, DPI, and orientation settings in the manager](assets/readme/manager-settings.png) | ![Emulator window showing Android Settings and title bar buttons for screenshots, rotation, maximizing, and volume](assets/readme/instance-window.png) |

Compared with the official emulator, the published 0.43.0 release no longer uploads usage statistics or crash reports to Google, and no longer checks Google for updates or downloads feature flags. Write-through lowers the risk of qcow2 metadata corruption when an instance is force-killed, but you should still run `sync` first. Memory that Android frees goes back to Windows. The data disk is 256 GB by default and takes only as much space on the PC as has actually been written; it can also be set to a fixed size. *Arknights* and *Arknights: Endfield* download their resources to a separate download disk, so frequent flushes to disk no longer slow them down. In a window, the title bar has maximize, screenshot and rotate buttons, plus a volume button when sound is on for the instance. A batch of graphics, networking and WHPX problems are fixed. From 0.36.0 the package includes the arm64 execution bridge, which lets some games that ship only for arm64 run; any other arm64-only game still has to be verified one by one. For the games we have tested, see [Tested games](#tested-games). For the item-by-item differences see [How ModAVD differs from the official emulator](https://modavd.github.io/en/guide/changes) on the docs site; for each patch see `patches/`.

Version numbers are written as `0.<Y>.<Z>`; 0 means it is still in beta. Y goes up only when the emulator is rebuilt, and Z when only components such as the manager or the capture library change. From 0.42.0 the emulator build number is the version of that rebuild (for example `0.42.0`); up to 0.41 it was mas-N, and Y was N.

This repository holds the emulator patches, the arm64 execution bridge ([bridge/](bridge/README.en.md)) and the bundled scripts ([package/](package/README.en.md)). The manager and the CLI are in [ModAVDManager](https://github.com/ModAVD/ModAVDManager), the host IME is in [ModAVDHostIME](https://github.com/ModAVD/ModAVDHostIME), and the capture library is in [ModAVDExtras](https://github.com/ModAVD/ModAVDExtras).

## Tested games

These are the games the maintainer has actually run in the pre-release regression, all on one Windows 11 computer with an AMD CPU and an NVIDIA discrete GPU. "Last tested" is the ModAVD version of the most recent test, with the game version in parentheses. A game that is not listed may well run; we just have not tested it. Reports are welcome, see [Testing on real games and compatibility reports](https://modavd.github.io/en/develop/testing).

| Game | Last tested | What was tested and the frame rate | Instance (memory / cores) | Resource use (median / max) | Notes |
|---|---|---|---|---|---|
| *Arknights* dailies | 0.44.0 | MAA ran the dailies for about 12 minutes (wake-up, green-ticket shop, sanity stage, base, credits, rewards) with no crash; performance level "Medium", anti-aliasing off, in-game frame limit 60; median about 61 fps (about 54 in sanity-stage battle, about 61 in base and menus); on 0.39.0, downloaded all 12.8 GB of resources from scratch | 4 GB / 4 cores | qemu 1.0 / 1.8 cores; private commit 6.0 / 6.2 GB; host GPU 3D 1.5 %; lowest guest available memory 722 MB | Now and then resource initialization fails at launch and the whole package is downloaded again ([#89](https://github.com/ModAVD/ModAVD/issues/89)) |
| *Arknights* Integrated Strategies | 0.44.0 | MAA ran Integrated Strategies (the newest theme) for 15 minutes and finished 3 battles with no crash; same graphics settings; median about 61 fps (about 61 in battle) | 4 GB / 4 cores | qemu 1.4 / 2.6 cores; private commit 6.3 / 6.7 GB; host GPU 3D 4.0 % (8.0 % in battle); lowest guest available memory 411 MB (in battle) | — |
| *Reverse: 1999* | 0.44.0 | M9A ran the dailies for about 8 minutes (wasteland, shopping, material stages, rewards and more) with no crash; graphics quality "Medium" (the game's recommendation), in-game frame limit 60, median about 57 fps (about 56 collecting the wasteland, about 57 in material stages, about 60 in dream-awakening and rewards) | 4 GB / 4 cores | qemu 1.1 / 2.0 cores; private commit 6.7 / 7.1 GB; host GPU 3D 3.3 %; lowest guest available memory 1234 MB | — |
| *Honkai: Star Rail* | 0.44.0 | StarRailCopilot ran the dailies and Simulated Universe for 15 minutes with no crash; graphics quality "High", in-game frame limit 60, median about 54 fps in the dailies (60 when idle, about 34 while loading a stage, 48–54 in battle) and about 54 fps in Simulated Universe (60 when idle, 47–56 in a run) | 6 GB / 6 cores | Simulated Universe: qemu 2.6 / 3.0 cores; private commit 10.1 / 10.8 GB; host GPU 3D 13.3 %; lowest guest available memory 1379 MB. Dailies: qemu 2.0 / 3.0 cores; private commit 8.0 / 10.6 GB; GPU 3D 12.9 %; lowest guest available memory 1513 MB | A cold start takes about 3 minutes ([#42](https://github.com/ModAVD/ModAVD/issues/42)) |
| *Arknights: Endfield* | 0.44.0 | MaaEnd ran 14 daily items (including about 26 minutes of Protocol Space battles) with no crash; graphics quality "Medium", in-game frame limit 60, median about 43 fps (41–50 in the open world, about 40 in Protocol Space battles) | 6 GB / 6 cores | qemu 3.5 / 4.3 cores; private commit 9.8 / 9.9 GB; host GPU 3D 6.6 %; lowest guest available memory 1035 MB | A cold start to the title screen takes over a minute ([#42](https://github.com/ModAVD/ModAVD/issues/42)) |
| *Onmyoji* (official server) | 0.44.0 | With the arm64 execution bridge; MaaYYs entered the courtyard and fought 3 Soul battles with no crash; graphics quality "Fine", in-game frame limit 60, about 60 fps in the courtyard and about 59 fps in battle | 4 GB / 4 cores | qemu 1.7 / 2.0 cores; private commit 6.5 / 6.7 GB; host GPU 3D 4.0 % (max 7.7 %); lowest guest available memory — | A cold start now and then hangs at the audio list; close the game and open it again ([#36](https://github.com/ModAVD/ModAVD/issues/36)). The other channel builds are on the bridge's list but were not tested one by one |
| *Ruyuan* (China server) | 0.37.0 | With the arm64 execution bridge; 20 cold starts in a row all worked, and MaaYuan's daily tasks run | — | — | Host memory grows when MaaYuan drives it ([#156](https://github.com/ModAVD/ModAVD/issues/156)) |
| *Honkai Impact 3rd* | 0.41.0 | Only a cold start to the "download resources" prompt; did not go in | — | — | — |
| *World of Airports* | 0.41.0 | With the arm64 execution bridge and the Google Play Store, and "report GLES 3.2" turned on; entered an airport in a window at 30 fps (the game caps at 30); on 0.39.0, played 13 minutes at an airport | — | — | For the setup steps see the [0.39.0 release notes](https://github.com/ModAVD/ModAVD/releases/tag/v0.39.0) ([#131](https://github.com/ModAVD/ModAVD/issues/131)) |

The 0.44.0 rows were tested on instances at 1280×720 and 60 Hz with the in-game frame limit set to 60. Frame rates are medians of samples taken every 30 seconds while automation tools ran, split by task. Rows without these numbers still show an older result and have "—" for resource use. *Honkai: Star Rail* and *Arknights: Endfield* ran on an instance with 6 GB and 6 cores (one instance alone); the others ran on an instance with 4 GB and 4 cores. The two configurations differ, so the resource figures cannot be compared across them. "qemu cores" is how many CPU cores the emulator process used on average, "private commit" is the private committed memory of that process, "host GPU 3D" is the 3D engine load of the host graphics card, and "lowest guest available memory" is the lowest MemAvailable inside Android.

## Requirements

| Item | Requirement |
|---|---|
| OS | Windows 10 / 11, 64-bit |
| CPU | x86_64 (Intel / AMD) with virtualization enabled in the BIOS (Intel VT-x / AMD SVM) |
| Windows feature | Windows Hypervisor Platform (WHPX) |
| GPU | A discrete GPU, or a recent integrated GPU, with Vulkan support |
| Memory | Each instance gets 6 GB by default (3, 4, 5, 6 or 8 GB can be chosen); the PC needs about 1.5 GB more free when an instance starts |
| Disk | An NTFS drive. Fetching the components needs about 6.5 GB free; the first start of each instance needs more than 10 GB free, and usage then grows with game data, usually tens of GB per game |
| Path | A path with only ASCII letters and digits, for example `D:\ModAVD` |
| AUTO-MAS (optional) | If you manage instances with AUTO-MAS, check the release notes for your ModAVD version to find a compatible AUTO-MAS version |

## Install

1. Download the Windows x64 package (`ModAVD-<version>-win-x64.zip`) from the [latest release](../../releases/latest).
2. Right-click it and choose Extract All (the zip has no outer folder, so do not use "extract here"), and put the resulting folder in a path with only ASCII letters and digits, for example `D:\ModAVD`.
3. Double-click `ModAVD.exe` (the manager) in the folder and click **Fetch components** in the notice at the top. Once you pick a download source and accept Google's license agreement, it downloads adb and the Android 14 system image (about 1.5 GB). You can also run `tools\modavd.exe components fetch` in the folder.
4. Use the manager (`ModAVD.exe`) or CLI (`tools\modavd.exe`) to create and start an instance. If you use AUTO-MAS, add ModAVD in its emulator management and select the extracted folder.

For detailed steps, how to turn on virtualization and common problems, see [Install](https://modavd.github.io/en/guide/install) on the docs site.

## Upgrade

From 0.39.1 you can click **Update** in the manager's **Settings**: it downloads and verifies the new version, shuts down running instances normally, replaces the package and reopens the manager. The update source can be GitHub or MirrorChyan (which needs a CDK). On the command line it is `tools\modavd.exe update install`, after you close all instances and the manager.

You can also update by hand: shut down all instances, wait about half a minute, then extract the new package over the old root folder and overwrite files with the same names.

Neither way touches `avd\`, where your instances, games and logins are. Before you go back to a version older than 0.36.0, uninstall the arm64 execution bridge from every instance first. For the details see [Upgrade](https://modavd.github.io/en/guide/upgrade) on the docs site.

## Licenses and source code

- **Everything in this repository except `package/`, `bridge/`, `prefetch/`, `assets/` and the `.patch` files under `patches/`** (README and the other documents, `docs/`, `scripts/`, the release and build tools in `tools/`, `.github/`, and so on): Apache License 2.0, see [LICENSE](LICENSE) at the root. Copyright 2026 qiyinxi. Files whose header names another license follow their header (`tools/gate/stage-payload.ps1` is AGPL-3.0-or-later). `package/`, `bridge/` and `prefetch/` are AGPL-3.0-or-later (see the next item), patches follow the license of the file they change (see the "Patches" item), and for the images and program icons under `assets/` see [Icon and artwork](#icon-and-artwork).
- **ModAVD's own programs**: from 0.36.0 they are all under the GNU Affero General Public License, version 3 or later (AGPL-3.0-or-later).
  - The script in the package that installs the bridge, `tools\modavd-bridge.ps1`: [package/](package/) in this repository; the full license text is in [package/LICENSE](package/LICENSE). Fetching the components, collecting a problem report and copying the system info are in the manager and the CLI (see the ModAVDManager item below); the `.bat` files and scripts that did them in 0.38.1 and earlier packages also shipped from `package/`. The scripts in the 0.35.0 and earlier packages were published under Apache License 2.0.
  - The arm64 execution bridge (`sdk\emulator\resources\modavd\`, from 0.36.0): [bridge/](bridge/) in this repository; the full license text is in [bridge/LICENSE](bridge/LICENSE). It is also in the source bundle of the same Release (see the "Source code" item below).
  - The launch prefetch guest program `sdk\emulator\resources\modavd\modavd-prefetch`: [prefetch/](prefetch/) in this repository; the full license text is in [prefetch/LICENSE](prefetch/LICENSE). It is also in the source bundle of the same Release.
  - The manager `ModAVD.exe` and the CLI `tools\modavd.exe` (from 0.36.0): in the [ModAVD/ModAVDManager](https://github.com/ModAVD/ModAVDManager) repository.
  - The host IME `components\modavd-ime.apk` (from 0.36.0): in the [ModAVD/ModAVDHostIME](https://github.com/ModAVD/ModAVDHostIME) repository.
- **The capture library** `extras\modavd_extras.dll` (from 0.39.0) and the MuMu compatibility shell `mumu-shim\` (from 0.40.1): written by ModAVD, but not AGPL: they are published under the GNU Lesser General Public License, version 3 or later (LGPL-3.0-or-later). The source is in the [ModAVD/ModAVDExtras](https://github.com/ModAVD/ModAVDExtras) repository and in the source bundle of the same Release.
- **Patches**: each patch is published under the license of the file it changes, matching the upstream file header:
  - In the QEMU repository (`platform/external/qemu`), patches to QEMU's own files and to files with a GPL-2.0 header are GPL-2.0; patches to files with an Apache-2.0 header (some files under `android/` and `android-qemu2-glue/`) are Apache License 2.0. The license of each patch is listed in [patches/BASE.md](patches/BASE.md).
  - The gfxstream and Crashpad patches are published under Apache License 2.0, like the projects themselves.
- **Programs in the Release**: they contain third-party components such as QEMU (GPL-2.0), FFmpeg (GPL-2.0 or later, statically linked), Qt 6.5.3 (LGPL-3.0), and GLib and libusb (LGPL-2.1). Programs such as `qemu-system` are distributed as a whole under GPL-2.0. The license of each component is in `LICENSES\NOTICE.txt` in the package, and a summary is in [THIRD_PARTY.md](THIRD_PARTY.md).
- **Source code**: the source bundle of the same Release (`ModAVD-<version>-sources.zip`) holds the complete corresponding source: the exact build-time version of each of the 24 repositories compiled into the programs (one `.tar.xz` per repository; the QEMU one includes the build scripts), the source packages of FFmpeg / libvpx / libxml2 / pixman, the SeaBIOS and iPXE sources, the Qt 6.5.3 source, GLib 2.82.2 (statically linked into `netsimd.exe`) with its build modules and the netsim source, two repository manifests (also in [manifests/](manifests/) in this repository), and a `SOURCES.txt` that explains each file. From 0.36.0 it also has `modavd-src.tar.xz` (called `modavd-src-<commit>.tar.xz` in 0.36.0), the source of ModAVD's own programs (the manager and CLI, the arm64 execution bridge, the host IME, from 0.39.0 the capture library, and the launch prefetch guest program), published under AGPL-3.0-or-later (the capture library under LGPL-3.0-or-later), with `LICENSE` and `NOTICE` inside the archive. The patches are in [patches/](patches/) in this repository; to build it yourself see [Building from source](https://modavd.github.io/en/develop/build) on the docs site. The patched source is also in three repositories, [ModAVDQemu](https://github.com/ModAVD/ModAVDQemu), [ModAVDGfxstream](https://github.com/ModAVD/ModAVDGfxstream) and [ModAVDCrashpad](https://github.com/ModAVD/ModAVDCrashpad): the AOSP history plus ModAVD's patches, with one `release/0.<N>` branch and one `v0.<N>.<P>` tag per version (0.36.0 is `release/0.36` and `v0.36.0`). The source tree is the same as the one you get by replaying `patches/`.
- **Google components**: adb and the system image are not in the Release. **Fetch components** in the manager or `tools\modavd.exe components fetch` downloads them from the official channels; they are covered by the Android Software Development Kit License Agreement, which you must accept before downloading.

## Feedback

Open an issue in this repository's [Issues](../../issues); problems with the manager, the host IME and the docs site go here too. After a problem happens, do not close the emulator yet: in the manager, open **Settings** → **Components and problem reports** and click **Collect problem info**, or run `tools\modavd.exe collect-info`. It creates a problem report zip on your desktop.

Issues are public and anyone can download attachments. The report contains logs and screenshots, and, if the emulator has crashed, crash dumps (the `crash` folder, which has local paths and your Windows user name):

- In a public issue, post only the parts without the `crash` folder.
- Send the full report with crash dumps by e-mail to qiyinxi@foxmail.com, and put the issue number in the mail.

Please read [Report a problem](https://modavd.github.io/en/guide/feedback) on the docs site before you upload anything. To help with testing, documentation or patches, see [CONTRIBUTING.en.md](CONTRIBUTING.en.md) and [Contributing](https://modavd.github.io/en/develop/) on the docs site.

## Community

- QQ group: [1121101737](https://qm.qq.com/q/LhFTP5ii4w), for usage tips, release news and beta tester calls (mostly in Chinese).
- [Discord](https://discord.gg/jauZQgGBH2): the same, in English or Chinese.
- [GitHub Discussions](https://github.com/ModAVD/ModAVD/discussions): questions, ideas and tips, in English or Chinese.

Confirmed bugs go to Issues as described under Feedback above; messages in the group are not tracked.

If ModAVD is useful to you, a Star is welcome.

<a href="https://www.star-history.com/#ModAVD/ModAVD&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=ModAVD/ModAVD&type=Date&theme=dark" />
    <img alt="Star History" src="https://api.star-history.com/svg?repos=ModAVD/ModAVD&type=Date" width="600" />
  </picture>
</a>

## Privacy

- The emulator program in the current release package does not upload usage statistics or crash reports to Google on its own, does not check Google for updates, and does not download feature flags from Google. Exception: when it runs in a window and you open the Location page of the extended controls, the map contacts Google Maps.
- The Android system and the apps in it (games, Google Play services and so on) use the network as usual; that traffic is theirs.
- In the current version, crash dumps stay on your computer, and the emulator does not upload them to Google.
- **Fetch components** only contacts the download mirrors after you click it (or run `components fetch`), and **Collect problem info** only packs files locally and uploads nothing.
- An update check or download that you trigger explicitly in the manager or the CLI is component behavior started by you, and it is not the same as the emulator's own network activity.

For details see [Privacy](https://modavd.github.io/en/guide/privacy) on the docs site.

## Support

ModAVD is free and open source. A donation buys no extra features and no priority support. If it has been useful and you would like to give something, you can donate on Afdian (WeChat Pay and Alipay) to help cover the cost of development: <https://ifdian.net/a/qiyinxi>

<img src="assets/afdian-qiyinxi.png" alt="QR code of https://ifdian.net/a/qiyinxi" width="200">

## Disclaimer

- Android is a trademark of Google LLC.
- The software is provided "as is", without warranty of any kind; see the licenses.
- Whether running a game with an emulator and scripts complies with the game's terms of use is for you to judge.

## Icon and artwork

- The images under `assets/` (banner, avatar, social preview image) and the icons built into the programs (the program icons and window icons of `emulator.exe`, `emulator-check.exe` and `qemu-system-x86_64*.exe`) are ModAVD's own icon and artwork. **They are not covered by this repository's Apache-2.0 license**, and no other license of this project covers them.
- If you have a copyright concern, contact us through [Issues](https://github.com/ModAVD/ModAVD/issues) or by e-mail at qiyinxi@foxmail.com, and we will deal with it right away.
