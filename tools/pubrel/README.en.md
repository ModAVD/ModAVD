# Windows release tools

[简体中文](README.md) | **English**

See [RELEASING.en.md](../../RELEASING.en.md) for the full release checklist. These tools assemble and verify the package and prepare the release PR; they do not publish components.

## Tools and release records

Run the chain from main. The caller supplies PowerShell, Python, the scanner, component policy and templates. Preflight requires clean `tools/` and `scripts/` directories there. Outside `-DryRun`, HEAD must match `upstream/main`. The release worktree supplies `package/` (including LICENSE and LICENSES), `patches/` (including BASE.md and series.json), `incoming/`, `changelog.d/`, `manifests/`, the window source lock and the runtime inventory. On an existing line, `git diff --quiet <previous-tag> <branch-head> -- package patches incoming changelog.d manifests tools/build/window-source-lock.json tools/build/window-runtime-files.txt` determines whether a PR is needed. Preview with `-DryRun -Until plan` before creating a worktree.

Changes or an SDK window rebuilt for this version require a release PR with records under `release/`. If attachment packaging produces new registrations, manifest changes or incoming deletions, the chain stops. Rerun with `-RequireReleasePr` and a fresh work directory. For an unchanged package checkout, the publisher uploads the following records from the work directory's `release/`, each prefixed with `<version>.`, alongside three ZIPs (the standard package, the full package and the source bundle) and the original `SHA256SUMS.txt`.

- `md`, `SHA256SUMS.txt`, `sources.SHA256SUMS.txt`, `assets.json`, `components.json`, `issues.json` and, when present, `engine-sources.json`.
- `assets.json` is also the list of packages: each has its platform and whether it is the full one, and the attachments are checked against it after publishing. Releases up to 0.59.0 had one package and no such fields.
- `changelog.json` and `changelog-held.json` preserve version history and deferred entries. Changed records require another regression even at the same head.

The next run selects the preceding tag by version even when tags share a commit. It stages the required assets in `history/v<version>/` and requires both changelog assets when the component record is attached. Readers prefer `ModAVD-<version>-release-record.zip`, then the individual version-prefixed attachments (still the upload format). A bad archive is an error, not a reason to fall back. Without attached records, the chain reads the tagged configuration only if the tag contains that version's `release/<version>.md`. Query or download errors stop the chain. For `-NoFetch`, put the previous version-prefixed records in that directory first. When collecting and packaging separately, pass the same `-Repository`, `-History` and `-Changelog` to both scripts.

## Component attachments

Stage one selects the newest eligible published Release by version from each component repository and saves its repository, tag and tag commit in `components.resolved.json` in the release work directory. Drafts are excluded, and only the two community UIs can use prereleases. KernelSU's upstream/source mirrors are not component versions; InstallerX uses its own tag format. Select and freeze the manager's own stable tag; it need not match the bundle. Windows downloads only its ZIP and `SHA256SUMS.txt`. macOS selects the ARM64 ZIP at the same commit; if missing, skip that platform rather than changing versions. Linux x64 is a standalone manager, not a bundle. The announcement opens with the bundle version; component changes are measured from the preceding bundle's actual tags.

To temporarily hold a component back, add its `"tag": "vX.Y.Z"` (use the component's own tag format) in [`config/components.json`](config/components.json). Without a tag the tool selects the newest; for an override it verifies the selected Release and reports the held and latest tags. The release PR does not write the selection back to this policy file.

```powershell
python -I tools/pubrel/release_tools.py resolve-components --version <bundle-version> --output <work>/components.resolved.json
python -I tools/pubrel/release_tools.py fetch-components --resolved-components <work>/components.resolved.json --component-cache <cache> [--next-engine <Next ZIP>]
```

Collection, assembly, issue checks and the release PR use that same resolution. Resuming reuses it and rejects an explicitly supplied table that differs. Both the release chain and standalone `release.ps1` accept `-RefreshComponents` to choose a new online set deliberately; rebuild the package and rerun regression afterward. The release records include `<version>.components.json`; `issues.json` also retains its compatibility tag map. Missing component records in both locations stop collection.

Pass `-RequiredManagerPr <number>` to require a specific merged manager PR before packaging; an excluded PR or unverifiable offline request stops the run without replacing the frozen table.

Attachments are cached under `<cache>/<component>/<tag>/`, with Git objects in `.sources/<component>/<tag>/`. The current checkout for each component also needs the prior tag when collecting notes offline. The bundle records the size and SHA-256 of every included file; KernelSU runtime inputs retain the selected Manager profile's exact size and hash checks. InstallerX needs both the APK and its matching source archive.

For offline assembly, use `-ComponentsDir` with its `components.resolved.json`, or supply `-ResolvedComponents` explicitly. `fetch-components --next-engine` also prepares the Next KernelSU cache; `-KernelsuNextDir` remains available for explicitly provided inputs. The bridge and prefetch are release assets and are not staged into the SDK during builds.

Windows Next packages use the latest stable `ModAVD/ModAVDDigitalis` release unless you set a `tag` to hold it back. Test the component before publishing it. Online, both the ZIP and `SHA256SUMS.txt` must match their respective GitHub Release API `digest` values, whether cached or freshly downloaded. Preflight checks `modavd-digitalis-<version>.zip` against `SHA256SUMS.txt`, then verifies the inner `SHA256SUMS`, file set and metadata. The inner manifest must be at most 16 KiB. Uncompressed `system/` files must total at most 32 MiB and include `system/lib64/libberberis_arm64.so` and `system/bin/berberis_program_runner_binfmt_misc_arm64`. If the selected manager commit still declares `DigitalisDigest`, the digest of the inner manifest must also match it. The component is unpacked unchanged under `sdk/emulator/engine-next/digitalis/`; this directory is reserved and must not come from the engine ZIP. The source bundle includes the component tag’s sources and identifies upstream commits from `SOURCES.json`, not an entire AOSP checkout. macOS and Linux packages do not ship this component.

## Assembling from published builds only

Build the engine and the window locally, upload them to a release of [ModAVDPrebuilts](https://github.com/ModAVD/ModAVDPrebuilts), then register the tag and the SHA-256 of each file in [`config/package-inputs.json`](config/package-inputs.json). After that, the Windows package is assembled without a local source tree:

- **GitHub Actions**: start [`package-windows.yml`](../../.github/workflows/package-windows.yml) by hand with the package version and a commit of the release branch whose release notes are already collected. It has read access only and creates no release. The package, the source bundle and the records are an artifact of that run, kept for 7 days; download it for the usual regression.
- **Locally**: `package-from-releases.ps1 -Version <version> -Content <commit> -WorkRoot <empty folder>` does the same. Add `-Rebuild` to assemble a published version again for comparison; in the workflow, tick `compare`.

Where each input comes from:

| Input | Source |
|---|---|
| Components | Their releases: as listed in `release/<version>.components.json` when the release commit has it, otherwise the latest |
| New engine, window | Releases of ModAVDPrebuilts |
| Shared files such as `qemu-img.exe` | The package and source bundle of v0.53.0 |
| Source baseline | Taken out of two published source bundles, each file checked against `mas30.SHA256SUMS.txt` or `next-source-lock.json`; files marked `git-archive` there are made from their public commit |
| Proof of the window source | Only the commits in `window-source-lock.json` are fetched, about 1 MB, with nothing checked out |

The privacy scan uses the public rules only, and `logs/privacy.json` records `"rules": "public"`. The private rules never go to GitHub: **scan the result with them locally before publishing**.

When a pull request changes these scripts or the pins, the workflow assembles the registered version again and compares it with the published package, file by file. Every program file must be the same, and so must every source file inside `modavd-src.tar.xz`; the license and source texts are generated by the tools, so their differences are only listed, and so are source files that `next-source-lock.json` has got since that release. Up to 0.59.0 the only package had the community UIs in it. It is compared with the rebuilt full package: a manifest that no longer registers them and the extra `LICENSES/ModAVD-community-NOTICE.txt` are expected, while the files of the community UIs are compared like all others. `content` is the release commit that version was packaged from. Leave it out for a version that is not published yet, and pull requests assemble nothing.

This works only for versions released through a release PR. A version whose release records are attachments has no commit with the collected release notes and the component table, so there is nothing to put in `content`: do not register it, and keep the last version that can be assembled again.

## Assemble and verify

- Releases are Next-only packages: `release.ps1 -Build 0.53 -Version <package version> -NextOnly` with `-NextEngine` and `-NextEngineManifest`, the independent window's `-WindowArchive`, `-WindowManifest` and `-WindowSource`, and `-NextSharedRuntime` and `-NextSharedSources`; to ship a window released by an earlier version unchanged, add `-WindowReusePackage <that release's published bundle ZIP>` (see the [build notes](../build/README.en.md#reusing-a-released-window-no-lock-rotation)). Dual-engine packages with `-Sdk` are no longer released.
- Every release has two Windows packages. `packages` in `snapshot.json` lists them (`release_packages` in `release_records.py`), and the checksums, the announcement and the release checks follow that list:
  - `ModAVD-<version>-win-x64.zip`: the standard package with the official manager only, for MirrorChyan, the updater and GitHub.
  - `ModAVD-<version>-win-x64-full.zip`: the standard package unchanged plus the community UIs, on GitHub only. Both have the same `modavd-manifest.json`, byte for byte, which does not register the community UIs.
- The full package is a copy of the verified standard one with files added to it. Those are in `release/ModAVD-<version>-win-x64-full/` of the output: only the registered ones and `LICENSES/ModAVD-community-NOTICE.txt`. `verify-zip` checks that the standard package has no trace of a community UI, that the full package without these files equals the standard one, and that their hashes are those of the selected releases.
- To add a community UI: an entry in `COMMUNITY` in [`component_pins.py`](component_pins.py), its repository in [`config/components.json`](config/components.json), and `config/notice-community-<name>.txt` with its license and where its source is. Its release needs `<repository>-<version>-win-x64.zip` with a NOTICE and the AGPL-3.0 full text as LICENSE.
- `collect-changelog.ps1` compares the previous package selection with the current one and groups changed components and their fragments at the end of the announcement. The machine comment retains all items. Manual holds carry forward until explicitly released. InstallerX or community-only issue refs do not prove that the fix ships: add a matching first-party fix reference or verify and close it manually.
- `release-chain.ps1 -Until package` resolves components and collects notes before assembly. Resume with `replay`, `issues`, `release-commit` or `pr`; changed inputs require a new package.
- `-DryRun` does not write remotely, but may read official release data, download published inputs or query issues. Offline preparation uses `-NoFetch -ComponentsDir ... -Until package`; the existing read-only official transition-release check still applies to Next-only.
- Source archives use the exact commits behind selected component tags; InstallerX uses the corresponding-source attachment of its own release. `modavd-manifest.json.components` records repository, version, APK-only version code, and actual `size`/`sha256` for each file of the components in the standard package. The publish plan and issues file record the exact selected tags.

### Reuse an already released Next engine build

Same-version builds must match the current patch registration. For a repack, pass the previous engine ZIP and build manifest. Packaging still checks the full ZIP size and SHA-256, internal marker, and individual files. If registration has advanced, the chain starts at the build version and selects the earliest release tag matching the exact artifact digest, patch bases, counts and trees. The source bundle includes the historical registration and patch bytes; the chain verifies the existing organization source tags without replaying or publishing them again. If it cannot prove the match, it stops. When the patch groups still match, the normal path applies. The next rebuild resumes from the actual published source head.

Unshipped patches, their release-note fragments, and associated issues are deferred. If a fragment cannot be mapped, review it and use `-Hold ModAVD:<file>`. Logs, the release pull request, and the announcement identify the reused build. Pass `-RequireRebuiltEngine` to `release-chain.ps1` or `release.ps1` when a fresh engine is required.
