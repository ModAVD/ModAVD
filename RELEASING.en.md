# Releasing the ModAVD package

[简体中文](RELEASING.md) | **English**

The package assembles binaries; it does not build, sign or publish components. The manager is versioned independently. Several bundle versions (B) can ship the same manager (M). Do not publish a manager just to build a bundle: use a published component and verify its frozen repository, tag, commit and assets. The capture library, host IME, KernelSU modules, launcher and Digitalis translator are independently versioned too. A feature or removal bumps the minor version; fixes and changes bump the patch version. Only a maintainer decides to bump the major version. After its CI passes, release each component independently of the bundle by pushing a `vX.Y.Z` tag on a commit already merged into main of its own repository.

## Prepare components and build inputs

1. Confirm that the components have published Releases with the required attachments and sources. Check the launcher and IME's production signatures and the InstallerX mirror's source archive. The chain selects the latest stable releases at the start. To hold one back, set a `tag` in the [component policy](tools/pubrel/config/components.json). Do not substitute branch heads or local builds. Windows Next packages require ModAVDDigitalis. Test it before publishing the component. Online builds check both the ZIP and `SHA256SUMS.txt` against the SHA-256 digests from GitHub, including cached copies. Preflight also checks the [size limits and files required by the manager](tools/pubrel/README.en.md). If the selected manager commit still declares `DigitalisDigest`, the digest of the inner `SHA256SUMS` must match it.
2. Check the [new engine](tools/build/next/README.en.md) and [independent window](tools/build/README.en.md) binaries, source locks and selected patch groups. Whatever was rebuilt goes into a Release of [ModAVDPrebuilts](https://github.com/ModAVD/ModAVDPrebuilts) first and is then registered in [`package-inputs.json`](tools/pubrel/config/package-inputs.json) with a pull request, where `keep_incoming` lists the topics that stay in `incoming/` this time (with their parent directory, such as `window/linux-next-fishtank`); leave the rest alone. The chain takes the engine, the window and the package and sources ZIP of 0.53.0 (`qemu-img.exe`, the other shared files and their sources come from them) only from that table. If the upstream base commit of a patch group changes, or another upstream project is patched, update "MODIFIED SOFTWARE" in [NOTICE.txt](package/LICENSES/NOTICE.txt) too. When nothing about the independent window changed, leave the window of release W in the table: it ships unchanged, with no lock rotation, rebuild, window source branch or tag, and the chain fetches the published package of W itself to check it; see the [build notes](tools/build/README.en.md#reusing-a-released-window-no-lock-rotation) for the conditions and checks.
3. Set up the source baseline, build sources, replay copies, output directory, Python, 7-Zip and local privacy rules. No private local component or license directory is necessary; the reviewed license texts are in `package/LICENSES/`. See the [tool reference](tools/pubrel/README.en.md).

## Package version number

The package version is `X.Y.Z`. Pass it with `-Version`; the release tools check it against the previous release:

- The new engine was rebuilt: Y goes up by one and Z returns to zero.
- Only the window program, the manager or other components changed: Z goes up by one.
- The new engine was not rebuilt, but the change is large enough to set apart: Y may also go up by one, with Z back to zero; add `-MinorReason <reason>`.
- X goes up by one only when the maintainer decides; add `-MajorReason <reason>`.

## Prepare the candidate

Run this from an up-to-date `main` checkout:

```powershell
pwsh -NoProfile -File tools/pubrel/release-chain.ps1 -Build 0.53 -Version <X.Y.Z> `
  -NextOnly -MinUpdater 0.54.0
```

A version with a release PR can be packaged on GitHub instead of locally: run the command with `-Until changelog` first, push the commit and start `package-windows.yml` with the two commands it prints, and when that is done, go on without `-Until changelog` and with `-PackageRun <run number>`. Only the records are downloaded; get the standard package for the regression with the command it prints. See [Continuing with a package from GitHub](tools/pubrel/README.en.md#continuing-with-a-package-from-github) for what is checked and for the versions that cannot do this.

Whether the release has a Linux or macOS package depends on the `linux-x64` and `macos-arm64` sections of the table; the preflight says so for each. Notes that concern only a platform without a package are held back for the next version that has it. With a package, the chain cannot tell whether a fix is in it, so it stops at `issues` when all fixing pull requests of an issue only change Linux or macOS: check, then list the issue in `-IssuesFile` with a `Note` and without `Prs`. See [Linux and macOS packages](tools/pubrel/README.en.md#linux-and-macos-packages) for who builds them and how they are registered.

`-Build` is the build number of the classic engine that the shared files belong to; it stays 0.53. `-MinUpdater` is the oldest version that can update straight to this one. It has to be a published package that carries both engines, currently 0.54.0. The caller supplies the tools and component policy. Package inputs come from `release/<X>.<Y>`. Tool updates need no merge into the release line.

Preview the decision with `-DryRun -Until plan`. A new release line, changed package inputs or an independent window rebuilt for this version follow the usual release commit, PR and merge back after publishing. When the same line has identical inputs at the preceding tag and branch head, the chain uses a detached HEAD and skips branch creation, commits, the release PR and the merge back. The records ship as GitHub Release assets and the tag targets the verified branch head.

The tools come from main, but the release notes come only from the release branch. A tool change that alters the package itself therefore takes effect in the next version, even one on an existing release line whose branch does not have its note file. Pass its two lines with `-Note` and `-NoteEn` then. When a new line is cut from main later, hold the file with `-Hold ModAVD:<file name>` so that it is not announced twice. The split into a standard and a full package is such a change: if the first version with two packages is a 0.59.x, it has to carry the two lines of `781-windows-two-packages.change.md`.

| Stage | What it does |
| --- | --- |
| `changelog` | Writes or reuses `components.resolved.json` in the work directory, then groups component updates against the last package's selection. Check `-Hold`, `-Unhold` and `-KeepIncoming`. With a release PR, commits the notes and the component table together. |
| `package` | Fetches attachments from this run's resolution, verifies the assembled manifest, provenance, licenses, ZIP and privacy checks. With `-PackageRun` it only takes in the records of the package made on GitHub, where its content was checked. The Linux and macOS packages are recorded last and not downloaded. |
| `replay` | Replays rebuilt sources and verifies their trees against the build. Carried sources only check their old tags. |
| `issues` | A component fix ships only when its PR's merge is an ancestor of the pinned tag. Unshipped fixes remain pending. |
| `release-commit` | Generates the same records for both paths. For a PR, resolve BASE.md placeholders and commit. Otherwise the chain saves records under `release/` in the work directory and finishes with the publish plan. |
| `pr` | For a release PR only. Pushes the fork branch, opens the release PR and records the maintainer's publish plan. |

`-Until` stops after the chosen stage. Fix the problem and resume with the same command; the selection stays fixed unless `-RefreshComponents` is used. A changed input requires a new package and regression. Use `-ComponentsDir` for offline fixture assembly. `-DryRun` prevents remote writes, not all network accesses; see the tool reference.

## A version without Windows

All platforms share the version number. When only Linux or macOS has something to release, a version can leave Windows out and have either of them or both:

```powershell
pwsh -NoProfile -File tools/pubrel/release-chain.ps1 -Build 0.53 -Version <X.Y.Z> -WithoutWindows `
  -Note <what this version brings, in Chinese> -NoteEn <the same in English> [-IssuesFile <issues to close>]
```

- Only the third number goes up, and the release branch must have no package changes since the previous release. That way this version does not use up Windows fixes that are not released yet, or their notes.
- The release records are attachments, the tag is on the release branch's existing commit, and the component table is the previous one.
- It is not marked as latest: older managers look only at the latest release and would find no update there. The two MirrorChyan workflows skip it. The workflows that run are those of the tagged commit, so release lines up to 0.59 cannot do this, and the chain stops there.
- Only the issues in `-IssuesFile` are closed, each with a `Note` and without `Prs`. Issues with a fixing PR wait for the next version with Windows. The other way round, issues fixed only in the Linux or macOS package stay open in a version without that platform; those that also have a fix in the Windows package are closed as usual.
- The release notes come from `-Note`, so the matching files on `main` are not used up. In the next version with Windows and these platforms, hold back what was already announced with `-Hold ModAVD:<file>`.

## Regress, merge and publish

- A version with Windows has two Windows packages: the standard `ModAVD-<version>-win-x64.zip` for MirrorChyan, the updater and GitHub, and `-win-x64-full.zip`, the standard package unchanged plus the community UIs, on GitHub only. Regress the actual candidate of the standard package; unpack the full one separately and make sure both community UIs open. At minimum check Android 17 creation, independent windows, key mapping, the signed-in game flow and the upgrade path required for this release. Verify that the host IME version code advances, that the launcher is the packaged version and that launch prefetch works.
- Ensure the standard package, the full package, the source bundle, the checksums and the notes match. Rerun with `-ReviewedHead` set to the tested PR head or, for attachments, the release branch head. A new head or rebuilt package requires another regression. Only a maintainer merges and publishes.
- Verify preflight and live results before the maintainer publishes, for a package made locally the privacy scan too. Advance source branches/tags only for sources rebuilt in this release. Check the issue plan; component Releases are not republished here. Without a PR, the publisher checks the previous release, package diff, tested head and every attachment digest.
- After publishing, open a PR in the [docs site repository](https://github.com/ModAVD/modavd.github.io) that updates, in both languages, the test results (`test-results.md`), tested games (`testing.md`), package contents (`architecture.md`) and platform status (`platforms.md`) under `docs/develop/`. Do not write patch counts or component versions as numbers; link to [`patches/series.json`](patches/series.json) and `release/<version>.components.json`.

Dual-engine packages with a Classic SDK (`-Sdk`) are no longer released.
