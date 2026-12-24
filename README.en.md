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

ModAVD is an Android emulator. This README focuses on the Android 17 new engine on Windows.

**Documentation: <https://modavd.github.io/en/>** (installation, upgrade, feedback, privacy, the components and how to contribute are all there)

> The documentation on `main` may describe unreleased changes. For installation and upgrades, follow the release notes for the version you use.

- [What is ModAVD](#what-is-modavd)
- [Tested games](#tested-games)
- [Requirements](#requirements)
- [Install Android 17](#install)
- [Existing Android 14 instances](#classic-instances)
- [Upgrade](#upgrade)
- [Licenses and source code](#licenses-and-source-code)
- [Feedback](#feedback)
- [Community](#community)
- [Privacy](#privacy)
- [Support](#support)
- [Disclaimer](#disclaimer)
- [Icon and artwork](#icon-and-artwork)

## What is ModAVD

Android 17 on the new engine uses Google's release image with the Play Store built in. KernelSU comes with the package and does not give apps root by default. **In 0.53.0, choose “New engine (preview)” when creating an instance. Starting with the next release, Windows only creates Android 17 instances.** There is no need to recreate [existing Android 14 instances](#classic-instances).

- Start an instance in a window from the manager, or run it without a window from the command line.
- Cloning an Android 17 instance keeps the original instance's games, sign-in state and settings. To move from classic, use [Import games](#classic-instances), which does not move sign-in state.
- Choose a resolution and a landscape or portrait orientation for each instance.
- Type directly in the emulator window with your Windows input method.
- Updating ModAVD keeps your existing instances, games, and sign-in state.
- ModAVD works with automation tools such as AUTO-MAS and MAA.

![Manager home page: two instance cards, one shut down and one running](assets/readme/manager-home-en.png)

| Instance settings | Emulator window |
| --- | --- |
| <img src="assets/readme/manager-settings.png" alt="Resolution, DPI, and orientation settings in the manager" width="368"> | ![Emulator window showing the app-list home screen](assets/readme/instance-window.png) |

See the [0.53.0 release notes](https://github.com/ModAVD/ModAVD/releases/tag/v0.53.0) for window and data-disk features already available on the new engine. For a particular game, look up your version and engine in the [test results](#tested-games).

If you created preview instances with 0.51.x, **export any local data you want to keep before upgrading, while the old version can still boot them**. After you upgrade, you must delete and recreate those instances. See the [announcement](https://github.com/ModAVD/ModAVD/issues/614).

Compared with the official emulator, ModAVD now no longer uploads usage statistics or crash reports to Google, and no longer checks Google for updates or downloads feature flags. Write-through lowers the risk of qcow2 metadata corruption when an instance is force-killed, but you should still run `sync` first. The data disk can grow on the PC as data is written, and its capacity can be set. In a window, the title bar has a maximize button and a three-dot menu for rotation and screenshots, plus a volume button when sound is on for the instance. A batch of graphics, networking and WHPX problems are fixed. For the games we have tested, see [Tested games](https://modavd.github.io/en/develop/testing#tested-games). For the item-by-item differences see [How ModAVD differs from the official emulator](https://modavd.github.io/en/guide/changes) on the docs site; for each patch see `patches/`.

Version numbers are written as `0.<Y>.<Z>`; 0 means it is still in beta. Y usually goes up when the emulator is rebuilt, and Z when only components such as the manager or the capture library change. From 0.54 the classic engine stays at 0.53.0 and is no longer rebuilt: rebuilding the new engine moves Y, and changing only the window program, the manager or components moves Z. A major change that needs telling apart also moves Y, for example 0.52.0: new engine instances switched to the Google Play release system image, while the emulator itself was not rebuilt. From 0.42.0 the emulator build number is the version of that rebuild (for example `0.42.0`); up to 0.41 it was mas-N, and Y was N.

This repository holds the emulator patches, the arm64 execution bridge ([bridge/](https://github.com/ModAVD/ModAVDBridge/blob/main/bridge/README.en.md)) and the bundled scripts ([package/](package/README.en.md)). The manager and CLI are in [ModAVDManager](https://github.com/ModAVD/ModAVDManager), the app list launcher is in [ModAVDLauncher](https://github.com/ModAVD/ModAVDLauncher), the host IME is in [ModAVDHostIME](https://github.com/ModAVD/ModAVDHostIME), and the capture library is in [ModAVDExtras](https://github.com/ModAVD/ModAVDExtras).

## Tested games

For the games the maintainer has tested in the pre-release regression, with the latest frame-rate and resource figures, see [Testing on real games and compatibility reports](https://modavd.github.io/en/develop/testing#tested-games) on the docs site. A game that is not listed may well run; we just have not tested it. Reports are welcome, following the instructions on that page.

## Requirements

| Item | Requirement |
|---|---|
| OS | Windows 10 / 11, 64-bit |
| CPU | x86_64 (Intel / AMD) with virtualization enabled in the BIOS (Intel VT-x / AMD SVM) |
| Windows feature | Windows Hypervisor Platform (WHPX) |
| GPU | A discrete GPU, or a recent integrated GPU, with Vulkan support |
| Memory | The Windows new engine defaults to 6 GB. In 0.53.0 you can choose 3, 4 or 6 GB. In the next release you can enter 1024–6144 MB; leave some memory for the host system as well |
| Disk | An NTFS drive with room to download and extract the Android 17 image. Leave over 10 GB free for the first boot of each instance, and usually tens of GB per game afterwards |
| Path | A path with only ASCII letters and digits, for example `D:\ModAVD` |
| AUTO-MAS (optional) | If you manage instances with AUTO-MAS, check the release notes for your ModAVD version to find a compatible AUTO-MAS version |

## Install

1. Download the Windows x64 package (`ModAVD-<version>-win-x64.zip`) from the [latest release](../../releases/latest).
2. Right-click it and choose Extract All (the zip has no outer folder, so do not use "extract here"), and put the resulting folder in a path with only ASCII letters and digits, for example `D:\ModAVD`.
3. Open `ModAVD.exe` and fetch adb and the Android 17 Google Play image (about 2.2 GB). In **0.53.0**, choose “New engine (preview)” in the create form and follow its download prompt, or run `tools\modavd.exe components fetch --engine next`. In the **next Windows release**, open **Components** in the top bar and click **Download**, or run `tools\modavd.exe components fetch`.
4. Create an Android 17 instance in the manager and click **Start**. On the command line, add `--engine next` to `create` in 0.53.0. It is optional in the next release. If you use AUTO-MAS, update the ModAVD adapter plugin before updating ModAVD to that release.

For detailed steps, how to turn on virtualization and common problems, see [Install](https://modavd.github.io/en/guide/install) on the docs site.

<a id="classic-instances"></a>

## Existing Android 14 instances

- **Keep using them:** You can still start, stop and configure existing classic instances and use the images and components installed already. Only Windows stops creating and cloning classic instances and downloading Android 14 images in the next release. That does not delete old instances or change the classic workflow on other hosts. If the root still has classic instances, do not overwrite it with a new-engine-only package.
- **Move games:** Create and start Android 17 in the same ModAVD root, open **More actions** → **Import games from an emulator…** and choose the local classic instance. App packages and readable resources move, but sign-in state and app-private directories do not. Sign in yourself and verify the game before deciding whether to remove the old instance. See [Import games](https://modavd.github.io/en/guide/apps#from-old-instance).
- The classic engine has had its [arm64 bridge](https://modavd.github.io/en/guide/bridge) since 0.36.0. It does not make every arm64-only game compatible. *Arknights* and *Arknights: Endfield* can still use the separate download disk. See the existing-instance guides for [Play Store components](https://modavd.github.io/en/guide/playstore) and [KernelSU](https://modavd.github.io/en/guide/kernelsu).

## Upgrade

From 0.39.1 you can click **Update** in the manager's **Settings**: it downloads and verifies the new version, shuts down running instances normally, replaces the package and reopens the manager. The update source can be GitHub or MirrorChyan (which needs a CDK). On the command line it is `tools\modavd.exe update install`, after you close all instances and the manager.

You can also update by hand: shut down all instances, wait about half a minute, then extract the new package over the old root folder and overwrite files with the same names.

Neither way touches `avd\`, where your instances, games and logins are. Before you go back to a version older than 0.36.0, uninstall the arm64 execution bridge from every instance first. For the details see [Upgrade](https://modavd.github.io/en/guide/upgrade) on the docs site.

## Licenses and source code

- **Everything in this repository except `package/`, `assets/` and the `.patch` files under `patches/`** (README and the other documents, `docs/`, `scripts/`, the release and build tools in `tools/`, `.github/`, and so on): Apache License 2.0, see [LICENSE](LICENSE) at the root. Copyright 2026 qiyinxi. Files whose header names another license follow their header. `package/` is AGPL-3.0-or-later (see the next item), patches follow the license of the file they change (see the "Patches" item), and for the images and program icons under `assets/` see [Icon and artwork](#icon-and-artwork).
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
- **Google components**: adb and the system image are not in the Release. **Download** (under **Components**) in the manager or `tools\modavd.exe components fetch` downloads them from the official channels; they are covered by the Android Software Development Kit License Agreement, which you must accept before downloading.

## Feedback

Open an issue in this repository's [Issues](../../issues); problems with the manager, the host IME and the docs site go here too. After a problem happens, do not close the emulator yet: in the manager, open **Problem reports** in the top bar and click **Export logs**, or run `tools\modavd.exe collect-info`. It creates a problem report zip on your desktop.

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
- The **Download** button for components only contacts the download mirrors after you click it (or run `components fetch`), and **Export logs** only packs files locally and uploads nothing.
- An update check or download that you trigger explicitly in the manager or the CLI is component behavior started by you, and it is not the same as the emulator's own network activity.
- Versions with a **Send usage statistics** switch under **Settings → General** in the manager report the ModAVD and Android versions, whether the data disk is encrypted, the system and architecture, the GPU maker and the start result after an instance starts. It is on by default and can be turned off; it contains nothing that identifies you.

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
