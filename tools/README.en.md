# Release and build tools

[简体中文](README.md) | **English**

<!-- README.md and README.en.md match section by section: if you change one, change the other in the same PR. -->

Tools for the maintainer and platform leads; they do not ship in the package. The entry points are all PowerShell 7 (`pwsh`), and helper code uses only the Python 3.12 standard library.

| Directory | What it does |
| --- | --- |
| [`build/`](build/README.en.md) | Builds `fishtank.exe`, the window program of the new engine: check out the slim sources (`manifests/window.xml`, `window-sparse.ps1`), build with `fishtank.py` and pack an independent archive with `package-window.py`. The classic engine's `build-sdk.ps1` is here too and is no longer used |
| [`build/next/`](build/next/README.en.md) | Builds the new engine: `build-next.ps1` replays the `patches/next/` series, builds the product ZIP with Bazel, runs the unit tests, removes `android.exe` and writes the self-built marker. The product ZIP and `build-next-manifest.json` go straight into a release |
| [`installer/`](installer/README.md) | `build-installer.ps1`: builds the Inno Setup installer `ModAVD-<version>-win-x64-setup.exe` from the release zip (not yet part of the release flow) |
| [`pubrel/`](pubrel/README.en.md) | `release.ps1`: assembles the package, exports and replays patches, builds the source bundle and the Release notes, runs the privacy scan, and can optionally create a GitHub draft |

The checks used by CI (`checks.py`, `privacy.py`, the allowlist) are in [`scripts/`](../scripts/) in this repository, and the release tools use that same copy directly.
The release checklist is in [RELEASING.en.md](../RELEASING.en.md).

## Local configuration

The repository hard-codes no local paths. Anything specific to this computer (where the source tree is, where temporary files go, where external inputs are) is given as an argument on the command line; if you do not want to pass it every time, put it in the local configuration:

1. Copy [`local.example.psd1`](local.example.psd1) to `local.psd1` in the same directory (it is already in `.gitignore` and will not be committed) and fill it in following the comments;
2. Or keep it outside the repository and point to it with the environment variable `MODAVD_TOOLS_CONFIG` (handy when several clones share one copy).

The reading rules are in [`local.ps1`](local.ps1): arguments take priority, then the local configuration; a path that is in neither is an error, and no default is guessed.
If `MODAVD_TOOLS_CONFIG` is set but points to a file that does not exist, that is also an error.

The private privacy rules `privacy-private-rules.json` are likewise kept outside the repository and pointed to with `PrivateRules` in the local configuration or the environment variable `MODAVD_PRIVATE_RULES`;
never copy them into the repository (this file name is also blocked in `.gitignore`).

## Safety conventions

- Output and logs are written only to the temporary directory (`TempRoot` in the local configuration). The release output directory and the release clone must not land inside the source tree, the SDK, or the directories listed in `ProtectedRoots` in the local configuration (for example backups or the production root directory).
- The source tree is read-only: a build requires all source to be committed, and the artifacts are installed only if the commits of each repository are the same before and after the build; a release takes things only from commits.
- Always run `adb shell sync` and then `emu kill` when shutting down an instance; adb uses only the private port, never touches 5037, and never touches the port of the production root directory.
