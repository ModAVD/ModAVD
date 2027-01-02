# ModAVD

[简体中文](README.md) | **English**
<!-- README.md and README.en.md match section by section: if you change one, change the other in the same PR. -->

![ModAVD](assets/banner-en.png)

[![Release](https://img.shields.io/github/v/release/ModAVD/ModAVD)](https://github.com/ModAVD/ModAVD/releases/latest) [![Downloads](https://img.shields.io/github/downloads/ModAVD/ModAVD/total)](https://github.com/ModAVD/ModAVD/releases) [![Stars](https://img.shields.io/github/stars/ModAVD/ModAVD?style=flat)](https://github.com/ModAVD/ModAVD/stargazers)
[![QQ users](https://img.shields.io/badge/QQ_users-1075218579-12B7F5?logo=qq&logoColor=white)](https://modavd.github.io/en/guide/feedback#qq) [![Discord](https://img.shields.io/badge/Discord-join-5865F2?logo=discord&logoColor=white)](https://discord.gg/jauZQgGBH2) [![Discussions](https://img.shields.io/github/discussions/ModAVD/ModAVD?label=Discussions)](https://github.com/ModAVD/ModAVD/discussions)

ModAVD is an open-source Android emulator that runs Android 17 apps and games on Windows. It is based on Google's open-source Android Emulator. macOS and Linux support is [in progress, and contributions are welcome](https://github.com/ModAVD/ModAVD/issues/27).

[Download](https://github.com/ModAVD/ModAVD/releases/latest) | [Documentation](https://modavd.github.io/en/) | [Contributing](CONTRIBUTING.en.md) | [Community](#feedback-privacy-and-community) | [Official Bilibili channel](https://space.bilibili.com/3747596036213428)

[![A 15-second intro: the host holds up a screen; Space pauses Arknights; the game keeps running in the background with no window](assets/readme/intro-en.webp)](https://modavd.github.io/en/)

## What it can do

- Create Android 17 instances with the Google Play Store built in. Run several at once, clone them, and import games from MuMu and LDPlayer.
- Run apps that only come as ARM64, translated by the bundled Digitalis.
- Run in a window, or without one for scripts in the background.
- Work with automation tools such as MAA and AUTO-MAS, or be controlled from the command line and over MCP.

![Manager home page: two instance cards, one shut down and one running](assets/readme/manager-home-en.png)

## How it fits together

```mermaid
flowchart LR
  tools["Automation tools<br/>MAA, AUTO-MAS, scripts"] -->|start and stop instances| manager["Manager and CLI"]
  tools -->|screenshots, taps| extras["Capture library"]
  manager -->|starts| window["Window program fishtank"]
  manager -->|starts| engine["Emulator engine<br/>goldfish, QEMU, gfxstream, libslirp"]
  window -->|display, input| engine
  extras -->|shared memory, console| engine
  engine -->|runs| guest["Android 17 instance<br/>Digitalis, KernelSU, host IME, app list launcher"]
```

Each component is developed and released in its own repository. This repository assembles them and the engine into the Windows package. For details see [Architecture](https://modavd.github.io/en/develop/architecture).

## Where to start

| You want to | Go to |
|---|---|
| Install and use it | [Install](https://modavd.github.io/en/guide/install), [Upgrade](https://modavd.github.io/en/guide/upgrade), <a id="tested-games"></a>[Tested games](https://modavd.github.io/en/develop/testing#tested-games), [How it differs from the official emulator](https://modavd.github.io/en/guide/changes) |
| Connect an automation tool or write scripts | [Automation tools](https://modavd.github.io/en/guide/automation), [Command line](https://modavd.github.io/en/reference/cli), [MCP](https://modavd.github.io/en/reference/mcp) |
| Change code or documentation, or help test | [CONTRIBUTING.en.md](CONTRIBUTING.en.md), [Contributing](https://modavd.github.io/en/develop/), [Building from source](https://modavd.github.io/en/develop/build) |
| Report a problem or suggest something | [Issues](https://github.com/ModAVD/ModAVD/issues) in this repository, for every component. Read [Report a problem](https://modavd.github.io/en/guide/feedback) first |
| <a id="classic-instances"></a>Keep using an Android 14 instance | [Archive: Android 14 instances](https://modavd.github.io/en/archive/) |

## Repositories

| Group | Repository | What it holds | Status |
|---|---|---|---|
| Main | ModAVD (this one) | Engine and window patches, package assembly and releases, macOS packaging tools, issues for every component | Maintained |
| Documentation | [modavd.github.io](https://github.com/ModAVD/modavd.github.io) | The docs site | Maintained |
| Bundled components | [ModAVDManager](https://github.com/ModAVD/ModAVDManager) | The manager `ModAVD.exe`, the CLI `modavd.exe` and the MCP server | Maintained |
| | [ModAVDDigitalis](https://github.com/ModAVD/ModAVDDigitalis) | ARM64 translator | Maintained |
| | [ModAVDExtras](https://github.com/ModAVD/ModAVDExtras) | Capture library for automation tools, with a MuMu compatibility shell | Maintained |
| | [ModAVDHostIME](https://github.com/ModAVD/ModAVDHostIME) | Host IME: text typed on the computer goes straight into Android | Maintained |
| | [ModAVDLauncher](https://github.com/ModAVD/ModAVDLauncher) | App list launcher | Maintained |
| | [ModAVDKernelSU](https://github.com/ModAVD/ModAVDKernelSU) | KernelSU modules built for the kernels of the system images | Maintained |
| Optional component | [ModAVDRemote](https://github.com/ModAVD/ModAVDRemote) | View an instance from a phone that is on a different network | Maintained, source only, build it yourself |
| Engine source (with patches) | [ModAVDGoldfish](https://github.com/ModAVD/ModAVDGoldfish) | Launcher and Android device layer | Read the highest-numbered [`release/0.<N>`](https://github.com/ModAVD/ModAVDGoldfish/branches/all?query=release%2F) branch |
| | [ModAVDQemu](https://github.com/ModAVD/ModAVDQemu) | The QEMU 11 virtual machine; the window program fishtank | For QEMU, the highest-numbered [`next/release/0.<N>`](https://github.com/ModAVD/ModAVDQemu/branches/all?query=next%2Frelease%2F) branch; for the window program, the commit pinned in [`manifests/window.xml`](manifests/window.xml) |
| | [ModAVDGfxstream](https://github.com/ModAVD/ModAVDGfxstream), [ModAVDLibslirp](https://github.com/ModAVD/ModAVDLibslirp) | Graphics; user-mode networking | Read the highest-numbered `next/release/0.<N>` branch ([graphics](https://github.com/ModAVD/ModAVDGfxstream/branches/all?query=next%2Frelease%2F), [networking](https://github.com/ModAVD/ModAVDLibslirp/branches/all?query=next%2Frelease%2F)) |
| | [ModAVDCrashpad](https://github.com/ModAVD/ModAVDCrashpad) | Crash handling, used to build the window program | No longer updated |
| Third-party mirrors and source | [ModAVDInstallerX](https://github.com/ModAVD/ModAVDInstallerX), [ModAVDFFmpeg](https://github.com/ModAVD/ModAVDFFmpeg), [ModAVDx264](https://github.com/ModAVD/ModAVDx264), [ModAVD7Zip](https://github.com/ModAVD/ModAVD7Zip), [ModAVDQt](https://github.com/ModAVD/ModAVDQt) | An unmodified mirror of the bundled installer InstallerX-Revived; the corresponding source of third-party libraries in the package | Stored as is |
| Community UIs | [ModAVD-FlutterUI](https://github.com/ModAVD/ModAVD-FlutterUI), [ModAVD-NuxtUI](https://github.com/ModAVD/ModAVD-NuxtUI), [ModAVD-MilkFrogUI](https://github.com/ModAVD/ModAVD-MilkFrogUI), [ModAVD-Mac-UI](https://github.com/ModAVD/ModAVD-Mac-UI) | Other interfaces for the manager. Beta builds of the first two come with the package up to 0.59.0, and with the `-win-x64-full.zip` package after that; Mac-UI is for Apple Silicon | Community-maintained, unofficial |
| Discontinued | [ModAVDBridge](https://github.com/ModAVD/ModAVDBridge) | The old ARM64 execution bridge and launch prefetch | Archived |

## Platforms

| Platform | Status |
|---|---|
| Windows 10 / 11 x64 | [Released](https://github.com/ModAVD/ModAVD/releases/latest) |
| macOS (Apple Silicon) | In progress, contributions welcome. No package yet; see the [packaging guide](ports/macos/README.md) (in Chinese) and [#27](https://github.com/ModAVD/ModAVD/issues/27) |
| Linux x64 | Experimental. Packages from 0.61.0 on, in [Releases](https://github.com/ModAVD/ModAVD/releases); you prepare the engine and the system image yourself, following `README.en.md` in the package. Contributions welcome, see [#27](https://github.com/ModAVD/ModAVD/issues/27) |

## Licenses and source code

- The documentation and tools in this repository use [Apache-2.0](LICENSE), and `package/` uses [AGPL-3.0-or-later](package/LICENSE). Patches follow the license of the files they change (see [patches/BASE.md](patches/BASE.md)). A file whose header names another license follows its header.
- The images in `assets/` and the program icons are not covered by these licenses; see [assets/README.md](assets/README.md). Android is a trademark of Google LLC.
- Every Release comes with a source bundle. The patched engine source is in the repositories listed above, with one tag per version. Third-party components are listed in [THIRD_PARTY.md](THIRD_PARTY.md) (in Chinese), and the full explanation is in [Licenses and source code](https://modavd.github.io/en/guide/license) on the docs site.

## Feedback, privacy and community

- The `crash` folder in a problem report contains local paths and your Windows user name. Do not attach it to a public issue. Send the full report with crash dumps by e-mail to qiyinxi@foxmail.com.
- The emulator does not upload usage statistics or crash reports to Google. The manager sends anonymous usage statistics by default; you can turn that off under **Settings → General**. See [Privacy](https://modavd.github.io/en/guide/privacy).
- Community: QQ user group 1075218579 and developer group 333980661 (mostly in Chinese), [Discord](https://discord.gg/jauZQgGBH2), [Discussions](https://github.com/ModAVD/ModAVD/discussions). Donations: [Afdian](https://ifdian.net/a/qiyinxi).

## Acknowledgements

ModAVD is built on these open-source projects. Thank you to their authors:

- Engine and window: Google's [Android Emulator](https://android.googlesource.com/platform/external/qemu) and [gfxstream](https://github.com/google/gfxstream), plus [QEMU](https://www.qemu.org/) and [libslirp](https://gitlab.freedesktop.org/slirp/libslirp).
- Bundled components: [Digitalis](https://github.com/DigitalisX64) (ARM64 translation), [KernelSU](https://github.com/tiann/KernelSU), [InstallerX-Revived](https://github.com/wxxsfxyzm/InstallerX-Revived) and [android-app-list](https://github.com/alexeygrigorev/android-app-list) (the app list launcher is based on it).

The other projects we use are listed in [THIRD_PARTY.md](THIRD_PARTY.md) (in Chinese).

Thank you also to everyone who takes part:

- Everyone who has contributed code and documentation, listed on GitHub's contributor pages: [main repository](https://github.com/ModAVD/ModAVD/graphs/contributors), [manager](https://github.com/ModAVD/ModAVDManager/graphs/contributors), [Digitalis](https://github.com/ModAVD/ModAVDDigitalis/graphs/contributors), [docs site](https://github.com/ModAVD/modavd.github.io/graphs/contributors).
- The authors of the community UIs: [wess09](https://github.com/wess09) and [3265204](https://github.com/3265204) (FlutterUI), [ClozyA](https://github.com/ClozyA) (NuxtUI), [TrivialHe](https://github.com/TrivialHe) (Mac-UI).
- [jinghero](https://github.com/jinghero), who reviews pull requests.
- Everyone who files issues, sends problem reports, helps with testing or donates.
