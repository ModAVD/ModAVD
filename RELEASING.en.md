# Releasing the ModAVD Windows package

[简体中文](RELEASING.md) | **English**

The package assembles binaries; it does not build, sign or publish components. The manager is versioned independently. Several bundle versions (B) can ship the same manager (M). Do not publish a manager just to build a bundle: use a published component and verify its frozen repository, tag, commit and assets. Only the maintainer creates the first independent tag, after three-platform previews and bundle and local-tool checks pass. The capture library, host IME, KernelSU modules, launcher, bridge and Digitalis translator are independently versioned. A feature or removal bumps the minor version; fixes and changes bump the patch version. Only a maintainer decides to bump the major version. Release each component from its own main branch after CI independently of the bundle release.

## Optional desktop downloads

Build and test the [Linux FlutterUI package](ports/linux/README.md) and
[Mac-UI disk image](docs/macos/RELEASE.md#mac-ui-disk-image) on their respective hosts.
Pass `-DesktopAssets <directory>` to release-chain.ps1 or release.ps1. Use a separate flat
directory containing one or both of the following pairs for the same release version X.Y.Z.
Omit this option for the usual Windows release.

- `ModAVD-X.Y.Z-linux-x64.tar.gz` and `ModAVD-X.Y.Z-linux-x64-sources.tar.gz`
- `ModAVD-X.Y.Z-macos-arm64.dmg` and `ModAVD-X.Y.Z-macos-arm64-sources.tar.gz`

Review each source archive against the components, dependencies and build scripts that produced its
binary. Scan the signed Mac app before creating the image. The release tools check the pairs and
hashes and include them in the release notes and SHA256SUMS.txt. Check that the external publishing
script uploads every listed asset and compare the GitHub digests before publishing the draft.

## Prepare components and build inputs

1. Confirm that the components have published Releases with the required attachments and sources. Check the launcher and IME's production signatures and the InstallerX mirror's source archive. The chain selects the latest stable releases at the start. To hold one back, set a `tag` in the [component policy](tools/pubrel/config/components.json). Do not substitute branch heads or local builds. Windows Next packages require ModAVDDigitalis. Test it before publishing the component. Online builds check both the ZIP and `SHA256SUMS.txt` against the SHA-256 digests from GitHub, including cached copies. Preflight also checks the [size limits and files required by the manager](tools/pubrel/README.en.md). If the selected manager commit still declares `DigitalisDigest`, the digest of the inner `SHA256SUMS` must match it.
2. Check the Classic SDK, Next engine and independent window binaries, source locks and selected patch groups. Next-only requires a published dual-engine `-MinUpdater` and the official shared runtime/source donor. A carried Classic engine references its existing pinned source tag rather than creating a new one. When nothing about the independent window changed, `-WindowReusePackage <published ModAVD-W-win-x64.zip>` ships the window released in W unchanged, with no lock rotation, rebuild, window source branch or tag; see the [build notes](tools/build/README.en.md#reusing-a-released-window-no-lock-rotation) for the conditions and checks.
3. Set up the source baseline, build sources, replay copies, output directory, Python, 7-Zip and local privacy rules. No private local component or license directory is necessary; the reviewed license texts are in `package/LICENSES/`. See the [tool reference](tools/pubrel/README.en.md).

## Prepare the candidate

Run `tools/pubrel/release-chain.ps1 -Build 0.53 -Version <X.Y.Z>` from an up-to-date `main` checkout. Supply engine, window or `-NextOnly` inputs as applicable. The caller supplies the tools and component policy. Package inputs come from `release/<X>.<Y>`. Tool updates need no merge into the release line.

Preview the decision with `-DryRun -Until plan`. A new release line, changed package inputs or an SDK window rebuilt for this version follow the usual release commit, PR and merge back after publishing. When the same line has identical inputs at the preceding tag and branch head, the chain uses a detached HEAD and skips branch creation, commits, the release PR and the merge back. The records ship as GitHub Release assets and the tag targets the verified branch head.

| Stage | What it does |
| --- | --- |
| `changelog` | Writes or reuses `components.resolved.json` in the work directory, then groups component updates against the last package's selection. Check `-Hold`, `-Unhold` and `-KeepIncoming`. |
| `package` | Fetches attachments from this run's resolution, verifies the assembled manifest, provenance, licenses, ZIP and privacy checks. |
| `replay` | Replays rebuilt sources and verifies their trees against the build. Carried Classic sources only check their old tags. |
| `issues` | A component fix ships only when its PR's merge is an ancestor of the pinned tag. Unshipped fixes remain pending. |
| `release-commit` | Generates the same records for both paths. For a PR, resolve BASE.md placeholders and commit. Otherwise the chain saves records under `release/` in the work directory and finishes with the publish plan. |
| `pr` | For a release PR only. Pushes the fork branch, opens the release PR and records the maintainer's publish plan. |

`-Until` stops after the chosen stage. Fix the problem and resume with the same command; the selection stays fixed unless `-RefreshComponents` is used. A changed input requires a new package and regression. Use `-ComponentsDir` for offline fixture assembly. `-DryRun` prevents remote writes, not all network accesses; see the tool reference.

## Regress, merge and publish

- Regress the actual candidate ZIP. At minimum check Android 17 creation, independent windows, key mapping, the signed-in game flow and the upgrade path required for this release. Follow the version's acceptance checklist for any Classic-instance tests. Verify the host IME version code advances and the launcher, bridge and launch prefetch use the packaged files.
- Ensure both ZIPs, checksums and notes match. Rerun with `-ReviewedHead` set to the tested PR head or, for attachments, the release branch head. A new head or rebuilt package requires another regression. Only a maintainer merges and publishes.
- Verify preflight, live results and the privacy scan before the maintainer publishes. Advance source branches/tags only for sources rebuilt in this release. Check the issue plan; component Releases are not republished here.
- Before adopting this flow, publish ModAVDBridge v1.0.0 and make the other initial component Releases, the mirrors and the matching maintainer publisher available. Without a PR, the publisher checks the previous release, package diff, tested head and every attachment digest.
