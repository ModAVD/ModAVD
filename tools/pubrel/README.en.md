# Windows release tools

[简体中文](README.md) | **English**

See [RELEASING.en.md](../../RELEASING.en.md) for the full release checklist. These tools assemble and verify the package and prepare the release PR; they do not publish components.

## Component attachments

[`config/components.json`](config/components.json) pins organization repositories and published tags. The Manager pin must equal the package version; the remaining components are independently versioned. To check inputs separately:

```powershell
python -I tools/pubrel/release_tools.py fetch-components --output <cache-parent> [--next-engine <Next ZIP>]
```

Attachments are cached in `<cache-parent>/components/<name>/<tag>/`; a complete tag cache is reused. License texts live in `package/LICENSES`. Component `SHA256SUMS.txt` is for downloaders, not a second set of package pins. The package manifest still records the actual packaged file sizes and SHA-256 checksums. KernelSU also uses the selected Manager tag's profile.go and keeps its runtime hash and size checks. Stock KernelSU files come from the organization's `upstream-v*` mirror attachment, never a user's running instance.

Use `-ComponentCache` to share a download cache across `release.ps1` and `release-chain.ps1`. For offline component inputs, use `-ComponentsDir` with the same `<name>/<tag>/` layout and tagged Git repositories under `.sources/<name>/<tag>/`. The current source cache must also contain the prior tag used for changelog collection. With `--next-engine`, fetch-components also fills the runtime KernelSU cache. The same cache works without network with `-ComponentsDir`; for an explicit offline override, use `kernelsu-profile/<profile tag>/<asset name>` or explicit `-KernelsuNextDir`. InstallerX must have both its APK and `InstallerX-Revived-<version>-<commit12>.tar.gz` in the same mirror Release. An unset tag stops assembly rather than guessing an upstream release.

Bridge and prefetch attachments come from ModAVDBridge. Classic files go to `sdk/emulator/resources/modavd/`, and the Next pair goes to `sdk/emulator/engine-next/bridge-next/`. Both layouts carry prefetch. With explicit `-NoNextBridge`, assembly omits the Next pair and holds its announcement. SDK builds no longer stage these components.

## Assemble and verify

- `release.ps1 -Build <Classic build> -Version <package version> -Sdk <SDK>` uses the full Classic SDK. Add `-NextEngine` and `-NextEngineManifest` and, when needed, the independent `-WindowArchive`, `-WindowManifest` and `-WindowSource`. The Next-only variant omits `-Sdk` and requires both pairs plus `-NextSharedRuntime` and `-NextSharedSources`.
- `collect-changelog.ps1` requires the Manager's published package-version tag and takes notes from the main checkout and between first-party component pins. NuxtUI, FlutterUI and InstallerX do not contribute release notes or issue-closing evidence. An issue whose references point only to those projects is not closed automatically: add the applicable first-party fix PR or commit, or verify and close the issue manually if the fix is external. When first migrating from a package with no pin table, compare against each first-party component's highest historical `v0.N.P` tag. Manual holds carry over; use `-Unhold <repository>:<file>` when the selected artifact ships a previously held change.
- `release-chain.ps1 -Until package` collects notes and assembles. Continue through `replay`, `issues`, `release-commit` and `pr` to prepare release files and a PR. Changed pins, licenses, build inputs or options require a new package.
- `-DryRun` does not write remotely, but may read official release data, download published inputs or query issues. Offline preparation uses `-NoFetch -ComponentsDir ... -Until package`; the existing read-only official transition-release check still applies to Next-only.
- Source archives use the exact commits behind selected component tags; InstallerX uses the corresponding-source attachment of its own release. `modavd-manifest.json.components` records repository, version, APK-only version code, and actual `size`/`sha256` for each placed file. The publish plan and issues file record the exact selected tags.

The pin-follow workflow proposes one-line PRs for newer Releases every day. It does not merge or publish. The organization must permit GitHub Actions to create pull requests. CI uses synthetic fixtures; it does not dispatch the workflow or publish local build artifacts.
