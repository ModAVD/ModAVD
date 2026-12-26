# Bundled scripts and licenses

[简体中文](README.md) | **English**

<!-- README.md and README.en.md match section by section: if you change one, change the other in the same PR. -->

The scripts and license texts that ship inside the main Release package. The `modavd-bridge.ps1` in the package is the file in this directory, byte for byte.

| File | What it does |
| --- | --- |
| `modavd-bridge.ps1` | Installs, removes or verifies the arm64 execution bridge on an existing Android 14 instance; it is in the package's `tools\` folder. See the notes at the top of the file for usage. The bridge is discontinued: its source is in [ModAVDBridge](https://github.com/ModAVD/ModAVDBridge) and its documentation in the [archive](https://modavd.github.io/en/archive/bridge) on the docs site |
| `LICENSES/` | Full third-party license texts, and the base text of `NOTICE.txt` and `NOTICE.csv`. When the package is assembled, [`release_tools.py`](../tools/pubrel/release_tools.py) fills in the version, adds the entries of the components and puts the result in the package's `LICENSES\`. The community UIs are not in `NOTICE`; their notice is `LICENSES\ModAVD-community-NOTICE.txt` in the full package. It looks up the passages it replaces by their exact text, so read `extend_texts` and `ICON_NOTICE_EDITS` before changing `NOTICE.txt`. For a summary see [THIRD_PARTY.md](../THIRD_PARTY.md) (Chinese) |
| `LICENSE` | Full text of the AGPL-3.0, the license of the scripts here |
| `tests/` | Offline tests of `modavd-bridge.ps1`, not shipped in the package: `pwsh -NoProfile -File package/tests/test-bridge-sync.ps1` |

Fetching missing components, collecting problem information and copying the config information are in the manager `ModAVD.exe` and the command line `tools\modavd.exe`. The source is in [ModAVDManager](https://github.com/ModAVD/ModAVDManager); to change them, raise it there:

| What to do | In the manager | Command line |
| --- | --- | --- |
| Fetch missing components: first pick a download source, show Google's "Android Software Development Kit License Agreement", and after you agree, download adb and the system image, verify them and install them into `sdk\`; downloads can resume | When a component is missing, "下载组件" (Download) on the "组件" (Components) page, opened from the top bar | `tools\modavd.exe components fetch` |
| Collect problem information: generates a problem package on the desktop. What may be posted publicly is described in [Reporting issues](https://modavd.github.io/en/guide/feedback) on the docs site | "问题反馈" (Problem reports) in the top bar → "导出日志" (Export logs) | `tools\modavd.exe collect-info` |
| Copy config information: puts the PC configuration and the game packages installed on each instance into a block of text and copies it to the clipboard, to paste under **Configuration info** when you open a new issue in [Issues](https://github.com/ModAVD/ModAVD/issues) | "问题反馈" (Problem reports) in the top bar → "复制配置信息" (Copy configuration info) | `tools\modavd.exe report-config` |

## Rules for writing them

- `.ps1` files must also run on the Windows built-in PowerShell 5.1 and are saved as UTF-8 with BOM. `.gitattributes` makes this directory store files as they are, with no line-ending conversion; when you submit a PR, please keep each file's original line endings and BOM.
- Do not hard-code local paths; adb goes only through the private port in `mas-avd.json` in the ModAVD root, and never touches 5037.
- Before a restart or shutdown, run `adb shell sync` and then end the emulator.

## Changing these files

Open a PR directly. Once merged, it ships with the next Release and the release notes will mention it. The scripts are licensed under the GNU Affero General Public License version 3 or later (AGPL-3.0-or-later); the full text is in [LICENSE](LICENSE) in this directory.
