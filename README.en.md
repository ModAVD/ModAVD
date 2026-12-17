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

![Manager home page: two instance cards, one shut down and one running](assets/readme/manager-home-en.png)

| Instance settings | Emulator window |
| --- | --- |
| ![Resolution, DPI, and orientation settings in the manager](assets/readme/manager-settings.png) | ![Emulator window showing the app-list home screen](assets/readme/instance-window.png) |

Besides the classic engine with Android 14, you can create "new engine (preview)" instances: Google's next-generation emulator engine with Android 17, on the Google Play release system image with the Play Store built in. The root ModAVD needs at boot comes from the bundled KernelSU, and no app gets root by default. So far we have only checked that *Arknights* and *Reverse: 1999* launch, not that they are playable. For the current state of the new engine, see the [0.52.0 release notes](https://github.com/ModAVD/ModAVD/releases/tag/v0.52.0).

If you created preview instances with 0.51.x, **export any local data you want to keep before upgrading, while the old version can still boot them**. After you upgrade, you must delete and recreate those instances. See the [announcement](https://github.com/ModAVD/ModAVD/issues/614).

Compared with the official emulator, ModAVD now no longer uploads usage statistics or crash reports to Google, and no longer checks Google for updates or downloads feature flags. Write-through lowers the risk of qcow2 metadata corruption when an instance is force-killed, but you should still run `sync` first. Memory that Android frees goes back to Windows. The data disk is 256 GB by default and takes only as much space on the PC as has actually been written; it can also be set to a fixed size. On the classic engine, *Arknights* and *Arknights: Endfield* download their resources to a separate download disk, so frequent flushes to disk no longer slow them down. In a window, the title bar has maximize and rotate buttons, plus a volume button when sound is on for the instance. A batch of graphics, networking and WHPX problems are fixed. The classic engine has included the arm64 execution bridge since 0.36.0, which lets some games that ship only for arm64 run; any other arm64-only game still has to be verified one by one. For the games we have tested, see [Tested games](https://modavd.github.io/en/develop/testing#tested-games). For the item-by-item differences see [How ModAVD differs from the official emulator](https://modavd.github.io/en/guide/changes) on the docs site; for each patch see `patches/`.

Version numbers are written as `0.<Y>.<Z>`; 0 means it is still in beta. Y usually goes up when the emulator is rebuilt, and Z when only components such as the manager or the capture library change. From 0.54 the classic engine stays at 0.53.0 and is no longer rebuilt: rebuilding the new engine moves Y, and changing only the window program, the manager or components moves Z. A major change that needs telling apart also moves Y, for example 0.52.0: new engine instances switched to the Google Play release system image, while the emulator itself was not rebuilt. From 0.42.0 the emulator build number is the version of that rebuild (for example `0.42.0`); up to 0.41 it was mas-N, and Y was N.

This repository holds the emulator patches, the arm64 execution bridge ([bridge/](bridge/README.en.md)) and the bundled scripts ([package/](package/README.en.md)). The manager and CLI are in [ModAVDManager](https://github.com/ModAVD/ModAVDManager), the app list launcher is in [ModAVDLauncher](https://github.com/ModAVD/ModAVDLauncher), the host IME is in [ModAVDHostIME](https://github.com/ModAVD/ModAVDHostIME), and the capture library is in [ModAVDExtras](https://github.com/ModAVD/ModAVDExtras).

## Tested games

For the games the maintainer has tested in the pre-release regression, with the latest frame-rate and resource figures, see [Testing on real games and compatibility reports](https://modavd.github.io/en/develop/testing#tested-games) on the docs site. A game that is not listed may well run; we just have not tested it. Reports are welcome, following the instructions on that page.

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
- **The following ModAVD programs** have used the GNU Affero General Public License, version 3 or later (AGPL-3.0-or-later), since 0.36.0.
  - The script in the package that installs the bridge, `tools\modavd-bridge.ps1`: [package/](package/) in this repository; the full license text is in [package/LICENSE](package/LICENSE). Fetching the components, collecting a problem report and copying the system info are in the manager and the CLI (see the ModAVDManager item below); the `.bat` files and scripts that did them in 0.38.1 and earlier packages also shipped from `package/`. The scripts in the 0.35.0 and earlier packages were published under Apache License 2.0.
  - The arm64 execution bridge (`sdk\emulator\resources\modavd\`, from 0.36.0): [bridge/](bridge/) in this repository; the full license text is in [bridge/LICENSE](bridge/LICENSE). It is also in the source bundle of the same Release (see the "Source code" item below).
  - The launch prefetch guest program `sdk\emulator\resources\modavd\modavd-prefetch`: [prefetch/](prefetch/) in this repository; the full license text is in [prefetch/LICENSE](prefetch/LICENSE). It is also in the source bundle of the same Release.
  - The manager `ModAVD.exe` and the CLI `tools\modavd.exe` (from 0.36.0): in the [ModAVD/ModAVDManager](https://github.com/ModAVD/ModAVDManager) repository.
  - The host IME `components\modavd-ime.apk` (from 0.36.0): in the [ModAVD/ModAVDHostIME](https://github.com/ModAVD/ModAVDHostIME) repository.
- **The app list launcher** `components\com.modavd.applist_3.apk` uses the MIT License. See [ModAVD/ModAVDLauncher](https://github.com/ModAVD/ModAVDLauncher) for the source and license.
- **The capture library** `extras\modavd_extras.dll` (from 0.39.0) and the MuMu compatibility shell `mumu-shim\` (from 0.40.1): written by ModAVD, but not AGPL: they are published under the GNU Lesser General Public License, version 3 or later (LGPL-3.0-or-later). The source is in the [ModAVD/ModAVDExtras](https://github.com/ModAVD/ModAVDExtras) repository and in the source bundle of the same Release.
- **Patches**: each patch is published under the license of the file it changes, matching the upstream file header:
  - In the QEMU repository (`platform/external/qemu`), patches to QEMU's own files and to files with a GPL-2.0 header are GPL-2.0; patches to files with an Apache-2.0 header (some files under `android/` and `android-qemu2-glue/`) are Apache License 2.0. The license of each patch is listed in [patches/BASE.md](patches/BASE.md).
  - The gfxstream and Crashpad patches are published under Apache License 2.0, like the projects themselves.
- **Programs in the Release**: they contain third-party components such as QEMU (GPL-2.0), FFmpeg (GPL-2.0 or later, statically linked), Qt 6.5.3 (LGPL-3.0), and GLib and libusb (LGPL-2.1). Programs such as `qemu-system` are distributed as a whole under GPL-2.0. The license of each component is in `LICENSES\NOTICE.txt` in the package, and a summary is in [THIRD_PARTY.md](THIRD_PARTY.md).
- **Source code**: the source bundle of the same Release (`ModAVD-<version>-sources.zip`) holds the complete corresponding source: the exact build-time version of each of the 24 repositories compiled into the programs (one `.tar.xz` per repository; the QEMU one includes the build scripts), the source packages of FFmpeg / libvpx / libxml2 / pixman, the SeaBIOS and iPXE sources, the Qt 6.5.3 source, GLib 2.82.2 (statically linked into `netsimd.exe`) with its build modules and the netsim source, two repository manifests (also in [manifests/](manifests/) in this repository), and a `SOURCES.txt` that explains each file. From 0.36.0 it also has `modavd-src.tar.xz` (called `modavd-src-<commit>.tar.xz` in 0.36.0), the source of ModAVD's own programs (the manager and CLI, the arm64 execution bridge, the host IME, the capture library from 0.39.0, the launch prefetch guest program and the app list launcher). The launcher uses the MIT License and the capture library uses LGPL-3.0-or-later. The other programs listed here use AGPL-3.0-or-later. See `LICENSE` and `NOTICE` inside the archive. The patches are in [patches/](patches/) in this repository; to build it yourself see [Building from source](https://modavd.github.io/en/develop/build) on the docs site. The patched source is also in three repositories, [ModAVDQemu](https://github.com/ModAVD/ModAVDQemu), [ModAVDGfxstream](https://github.com/ModAVD/ModAVDGfxstream) and [ModAVDCrashpad](https://github.com/ModAVD/ModAVDCrashpad): the AOSP history plus ModAVD's patches, with one `release/0.<N>` branch and one `v0.<N>.<P>` tag per version (0.36.0 is `release/0.36` and `v0.36.0`). The source tree is the same as the one you get by replaying `patches/`.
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
