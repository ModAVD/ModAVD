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

For a community UI without a tag the tool takes the newest release that can go into the full package. It downloads the latest one and holds it against what packaging needs. When files are missing, the layout is different or the attachment has another name, it goes back to the newest one that fits. The approval page says which one that is and why the latest cannot go in; the component table has the reason in `unusable`. A failed download is not such a reason and still stops the release, and so does a UI with no release that fits.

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

Build the engine and the window, upload them to a release of [ModAVDPrebuilts](https://github.com/ModAVD/ModAVDPrebuilts) with [`publish-prebuilt.ps1`](#where-to-build-and-uploading-the-result), then register the tag and the SHA-256 of each file in [`config/package-inputs.json`](config/package-inputs.json). What is not built again is not registered again; later versions go on using the old tag. After that, the Windows package is assembled without a local source tree, and the release chain takes the engine, the window and the shared files from the same table, without paths on its command line:

- **GitHub Actions**: start [`package-windows.yml`](../../.github/workflows/package-windows.yml) by hand with the package version and a commit of the release branch whose release notes are already collected. It has read access only and creates no release. The standard package, the full package, the source bundle and the records are one artifact each, kept for 30 days. Linux and macOS packages that are registered [without a version](#without-a-version) get theirs in this run too, one artifact for each file. The release chain [takes in the records](#continuing-with-a-package-from-github) with `-PackageRun`.
- **Locally**: `package-from-releases.ps1 -Version <version> -Content <commit> -WorkRoot <empty folder>` does the same. Add `-Rebuild` to assemble a published version again for comparison; in the workflow, tick `compare`.

Where each input comes from:

| Input | Source |
|---|---|
| Components | Their releases: as listed in `release/<version>.components.json` when the release commit has it, otherwise the latest |
| New engine, window | Releases of ModAVDPrebuilts |
| Shared files such as `qemu-img.exe` | The package and source bundle of v0.53.0 |
| Source baseline | Taken out of two published source bundles, each file checked against `mas30.SHA256SUMS.txt` or `next-source-lock.json`; files marked `git-archive` there are made from their public commit |
| Proof of the window source | Only the commits in `window-source-lock.json` are fetched, about 1 MB, with nothing checked out. If the window's manifest names an earlier version, the window is reused, and the package published for that version is fetched to compare it with |

The privacy scan uses the public rules only, and `logs/privacy.json` records `"rules": "public"`. The private rules never go to GitHub, and nothing has to be scanned with them locally either: the package is made from releases and commits that are already public, and the release notes were scanned when their pull requests were merged. Only `-Note`, `-NoteEn`, `-MinorReason` and `-MajorReason` are new text; the release chain scans them with the private rules before it commits them.

The path parameters of `release-chain.ps1`, such as `-NextEngine` and `-WindowArchive`, are for offline tests and trial packages. In a real release, files given by path must have the registered hashes.

When a pull request changes these scripts or the pins, the workflow assembles the registered version again and compares it with the published package, file by file. Every program file must be the same, and so must every source file inside `modavd-src.tar.xz`; the license and source texts are generated by the tools, so their differences are only listed, and so are source files that `next-source-lock.json` has got since that release. Up to 0.59.0 the only package had the community UIs in it. It is compared with the rebuilt full package: a manifest that no longer registers them and the extra `LICENSES/ModAVD-community-NOTICE.txt` are expected, while the files of the community UIs are compared like all others. `content` is the release commit that version was packaged from. Leave it out for a version that is not published yet, and pull requests assemble nothing.

This works only for versions released through a release PR. A version whose release records are attachments has no commit with the collected release notes and the component table, so there is nothing to put in `content`: do not register it, and keep the last version that can be assembled again.

## Where to build, and uploading the result

The engine and the window can be built on any Windows computer. Besides the tools named in the two build guides, all it needs is a public checkout of this repository, PowerShell 7.3, Python 3.12 and `gh`: no local configuration and no private rules. To try assembling a package there, install 7-Zip too.

1. Merge the pull request that registers the patches and the window lock first, check out that public commit there, and build as described in [Building the new engine](../build/next/README.en.md) and [Building the window program](../build/README.en.md). Build the engine with `-Version <version of this release>`: without it the build is marked `dev` and cannot be uploaded.
2. Put the two files into a folder and upload them. Run it with `-CheckOnly` first, then without:

   ```powershell
   pwsh -NoProfile -File tools/pubrel/publish-prebuilt.ps1 -Kind engine -Version <version> -Artifacts <folder> -PublicRulesOnly -CheckOnly
   ```

   The script copies the ZIP and manifest to a temporary folder and records their SHA-256 hashes. It uses those copies to check the patch groups, window lock, license notices and public source commits, then scans and uploads the same files. Use `-Kind window` for the window. If the source baseline is missing, the script retrieves it from the published source bundles, downloading about 1.8 GB more. Wait for the script to finish before rebuilding in the original folder. It stops if the files change.

   After an interrupted upload, check the draft for this tag in ModAVDPrebuilts. A rerun publishes an existing draft only if its title, notes and all three assets match the current run. If you confirm the draft is incomplete or differs, delete that draft manually and rerun. Published releases are immutable. If the wrong files were uploaded, or the same version was built again after a failed test, add `-Rebuild 2` (then 3 and so on) to upload another one: the tag gets `-r2`, the version in the files stays, and the table points to the new one.
3. Register: the same command writes the verified hashes into `package-inputs.json` in that checkout. If the build computer's token only grants write access to ModAVDPrebuilts, update the table on the computer you use to open pull requests:

   ```powershell
   pwsh -NoProfile -File tools/pubrel/publish-prebuilt.ps1 -Kind engine -Version <version> -FromRelease
   ```

   `-FromRelease` requires a published, immutable release. It downloads only the manifest and `SHA256SUMS.txt`, checks their sizes and digests against GitHub, then verifies the version, ZIP size and hash in the manifest and both entries in the checksum file. Add `-CheckOnly` to run these checks without writing the table.

4. The package is still [assembled on GitHub](#continuing-with-a-package-from-github). To try one on that computer, use `package-from-releases.ps1` with `-CheckHome`.

For the token, use a fine-grained one with read and write access to the Contents of ModAVDPrebuilts alone, in `GH_TOKEN`. Reading the other public repositories needs no further permission.

**Which rules are used**: the private rules are required by default, and without them the script stops. `-PublicRulesOnly` is for a computer that does not have them. It has to be given, and a computer with private rules configured refuses it. It scans with the public rules and one more: the home folder of that computer, with either slash, with or without a drive letter, or as an 8.3 short name. Exceptions for other rules do not count for it; it needs one of its own that pins the hash of the file. Only two upstream files in the Qt sources have one, which name Administrator themselves. `-CheckHome` of `package-from-releases.ps1` looks for the same, and `logs/privacy.json` then records `"own_home": true`.

When the engine was built elsewhere, the release chain does not find the commits it was built from. Its replay of the sources then compares the number of commits and the final tree with what is registered; for an engine built locally it still compares commit by commit.

## Continuing with a package from GitHub

Instead of assembling the package locally, the release chain can go on with the one that `package-windows.yml` made. It downloads the records only (less than 1 MB); the packages stay on GitHub. The workflow runs once per release:

1. Run the release chain with `-Until changelog`. It commits the collected release notes and the selected component table on the release branch and prints two commands. With `-Note` and `-NoteEn`, or a reason for the version number, it scans those texts with the private rules first.
2. Run them: they push the commit to your fork and start the workflow. GitHub serves a fork's commit under the main repository's address too, so no pull request is needed yet.
3. When the workflow is done, run the command of step 1 again without `-Until changelog` and with `-PackageRun <run number>`. Later runs do not need it again. To go back to assembling locally, use a new `-WorkRoot`.

This is checked in the workflow:

- The unpacked content: the standard and the full package equal their folders file by file, the full one without the community UIs is the standard one, and the manifests are the same byte for byte (`verify-zip`, step 3 of `release.ps1`). Steps 6 and 7 write the checksums and the announcement, step 8 scans every file with the public rules.
- Before the upload (`ci_package.py record`): size and SHA-256 of the three ZIP files are compared with the checksums once more, both `modavd-manifest.json` are taken out of the ZIP files into the records, and the records are compared with each other.

This is checked when the records are taken in, and anything that does not match stops the chain:

- **Origin**: GitHub says that it was `package-windows.yml` of the main repository, started by hand on main and finished successfully; the records have the SHA-256 that GitHub gives; the tools are the same as on main now.
- **Inputs**: the version, the content commit, the new engine, the window, the component table and the held patches are the ones selected for this release. The components are verified again locally from their own releases.
- **Records**: the checksums, `release-assets.json`, the announcement, both manifests and `snapshot.json` describe the same package; the announcement is written again from the local release notes and has to be the same byte for byte. Later runs compare the records again.

The hashes in the records are compared with the real files on GitHub when [the draft is made](#making-the-draft-on-github). To use a package locally, download that one with the command that the release chain prints; it checks the hash against the records:

```powershell
python -B -I tools/pubrel/ci_package.py package --version <version> --run <run number> --output <package output> --folder <where it goes> [--which full]
```

The package is not made again after that. Committing the patch records and the release files on the release branch does not change it, so the ZIP that was regressed is the one that is published. Any other change on the release branch needs another workflow run with the new commit. The downloaded records stay in `<WorkRoot>/ci/` and can be taken in again after they have expired on GitHub.

**Do not press Re-run on a packaging run**: every assembly makes ZIP files with other hashes. Once the records are taken in, the first files are still found by their recorded hashes until they expire; before that, the new ones would be taken in. If the artifacts have expired (30 days) or were deleted, start the workflow anew with the same content commit, take in the new run number with `-PackageRun` and commit the release records again.

GitHub cannot assemble a version whose package content did not change and whose records are attachments, nor one that uses `-KernelsuNextDir` or `-NoNextBridge`; assemble those locally. For the first kind, `-RequireReleasePr` makes it a release with a release PR, which GitHub can assemble. `-MinorReason` and `-MajorReason` go to the workflow with the command that the release chain prints. They become public there, so the chain scans them with the private rules first. Taking the package in checks that both sides say the same.

### From start to end on GitHub

Most versions are released by [`release.yml`](../../.github/workflows/release.yml); [RELEASING.en.md](../../RELEASING.en.md#releasing-on-github) says what to press and which versions it cannot release. It runs this same `release-chain.ps1` with `-Unattended`: no local configuration, the source baseline taken out of published source bundles, always a release PR, whose head is written down as `Reviewed-Head`. It stops when the engine, the window or their patches changed but were not built for this version, or when nothing changed. The workflow has two jobs: `plan` can only read, writes what would be released into the summary and holds the dry run; `release` has to be approved, makes everything again and stops when its commit is not the one that was shown. The other steps (pushing, starting the assembly, waiting for checks, merging, checking the draft, publishing, merging back) are in `release_on_github.py`, one subcommand for each step of the workflow.

Previews (`X.Y.Z-beta.K`) are published by [`preview.yml`](../../.github/workflows/preview.yml); [RELEASING.en.md](../../RELEASING.en.md#previews) says how. `preview_release.py` does not assemble anything: it takes the packages of a finished `package-windows.yml` run, puts the preview's version into `modavd-manifest.json`, and stops if any other file differs. No other tool here takes a version with a suffix, and a preview's tag is not counted as a release.

A version with a new engine or window takes two runs. `start` looks at whether the third number is 0 (a rebuilt engine) and at the window source lock on the release branch, and sets the output `gate`. With `make`, the run ends at the release PR, and `hand-over` says which package to test. With `ready`, the release PR is there and the `Regression` line in its text fits its head and packaging run; `tested` checks that it is what was approved, and the run goes straight on to the merge without the chain. The chain writes that line as `pending`. When it writes the text again, it keeps a result that still fits and voids one that does not.

It stores nothing: each step looks at what this version already has on GitHub. The release commits have a fixed author and date, so the same input is the same commit. A new run therefore pushes to the same branch, and a branch with other commits on it refuses the push. The components and issues that were pushed stay the ones; when what was pushed does not fit what is made now, the run stops before the approval.

A merge cannot be taken back, so everything that publishing needs is checked before it: the records, the component Releases, the workflows that follow, the files of the packaging run. What is merged into `release/<X>.<Y>` later belongs to the next version. Three merges do not count and the same version is made again, all only before there is a tag: when the PR did not bring the release records itself, so the workflow was not done with it; when the branch moved at the very moment of the merge, so that the records are not of what is there; and when the assembled files are gone. The last one is also the way out: if anything else is wrong after the merge, delete the packaging run and everything is made anew.

### Pushing the source of the engine

With a rebuilt engine, four source repositories each get a new branch and tag: `release/<X>.<Y>` and `v<version>` in ModAVDGoldfish, `next/release/<X>.<Y>` and `next-v<version>` in ModAVDQemu, ModAVDGfxstream and ModAVDLibslirp. `engine_sources.py` starts from the tag of the last engine version and applies the patches that are new in `patches/engine/`:

- It runs once before the release PR is opened, to check without pushing, and again after the merge, from the merged commit, and then pushes. The committer is fixed and the dates are those of the patches, so both runs make the same commits.
- It checks that the previous tag fits its `patches/series.json`, that the patches carried before are unchanged byte for byte and new ones only come after them, and that the resulting tree and number of patches are the registered ones. A new baseline or a patch group that appears for the first time cannot be continued, and it stops.
- It only creates and never changes or forces anything. It looks at all four repositories before touching the first: a name that has another commit stops it, and one that has the same commit is skipped, so a push that stopped halfway can go on.
- A repository without new patches gets them too, on the commit it already had.

On the maintainer's computer `release-chain.ps1` uses its own replay instead.

### Making the draft on GitHub

After the release PR is merged into `release/<X>.<Y>`, start [`release-draft.yml`](../../.github/workflows/release-draft.yml) by hand with the version, the release commit (the merge commit of the release PR) and the number of the `package-windows.yml` run. It takes the Windows packages and their sources from that run, those of Linux and macOS from the registered releases (or from the same run when they were registered without a version), and makes a draft, so nobody has to download the files and upload them again. [release.yml](../../RELEASING.en.md#releasing-on-github) and the maintainer's publish script start it and wait for it.

- The files, their sizes and hashes and the release notes are those of `release/<version>.*` at the release commit. If one file does not match, no draft is made. The commit has to be in the history of the protected release branch.
- If the version already has a draft or a release, it stops and changes nothing. If it fails halfway, delete the draft and run it again.
- It publishes nothing, makes no tag and runs nothing out of a package. The publish script checks the draft against the same records and makes the tag on the release commit before making it public. Do not publish the draft on the web page: the tag would end up on main.
- Each of the three Windows files is in an artifact of its own and is downloaded and checked on its own. When the packaging run was run again, the artifacts of every attempt are still there, and the one with the recorded hash is taken. It cannot be used for packages assembled locally or for versions whose release records are attachments; those are uploaded from the local machine. Expired artifacts cannot be replaced from there with the same files either: [assemble and take in again](#continuing-with-a-package-from-github).

## Linux and macOS packages

The Linux x64 package is built by `ports/linux/`, the macOS arm64 one by `ports/macos/`. The release tools only take them in: into the same draft, checksums, announcement and checks after publishing. The release chain does not download them; it records their sizes, their hashes and the release they come from. Whether a release has one depends on that platform's own section of [`config/package-inputs.json`](config/package-inputs.json) (`linux-x64`, `macos-arm64`): a registered `package` [without a `version`](#without-a-version) is included unless an earlier release had it; one with a `version` only in that release. When a platform is not included, the others are released as usual. The two do not depend on each other, and a release can have just one. The preflight of the release chain says for each whether it is in and where the package comes from. Changing your own section is enough; the scripts here stay as they are.

What whoever builds a package does, from start to end: [fetch the inputs](#fetch-the-inputs), write the announcement text, build, [check it](#check-it-yourself), and [publish and register it](#build-and-register). Usually you write no version: register the package when it is done, and the next release whose Windows packages are assembled on GitHub takes it along. One with a `version` that came too late has to be built again for the next version.

### What to hand over

A folder with exactly two files, one folder for each platform:

| Platform | Package | Sources | Announcement text |
|---|---|---|---|
| `linux-x64` | `ModAVD-X.Y.Z-linux-x64.tar.gz` | `ModAVD-X.Y.Z-linux-x64-sources.tar.gz` | `ports/linux/RELEASE-NOTES.md` |
| `macos-arm64` | `ModAVD-X.Y.Z-macos-arm64.zip` | `ModAVD-X.Y.Z-macos-arm64-sources.tar.gz` | `ports/macos/RELEASE-NOTES.md` |

- **Linux package**: everything is below `ModAVD-X.Y.Z-linux-x64/`, with a `modavd-manifest.json` whose `version` is `X.Y.Z` (no v) and whose `platform` is `linux-x64`.
- **macOS package**: the update archive that [`ports/macos/release.py`](../../ports/macos/release.py) makes. The manager looks for updates under this file name (see the [macOS release guide](../../docs/macos/RELEASE.md)). The files are at the root of the ZIP, with Unix permissions. In `modavd-update-manifest.json` at the root, `format` is `modavd-macos-update-v1`, `platform` is `macos-arm64`, `version` is `X.Y.Z` (no v), `files` lists every file of the package, and `units` the folders and files that an update replaces as a whole: at least `sdk/emulator`, `ModAVD.app`, `tools` and `modavd-manifest.json`. The `modavd-manifest.json` in the package has the same version and platform. Ad-hoc signatures are enough; Developer ID and notarization are not required (see ModAVD/ModAVD#30). Run `release.py` without `--distribution`, and say in the announcement text how to allow the app when it is opened for the first time.
- **Sources**: the corresponding source, a tar.gz for both platforms.
- **Announcement text**: this platform's part of the announcement, with how to install the package and what else is needed. Chinese first, then English, at most 2000 characters, headings of level 4 or below, no HTML comments and no hashes. Get it into main first; it goes into the announcement unchanged.

### Without a version

Register the package when it is done, and the next release whose Windows packages are assembled on GitHub takes it along, whatever its number will be. Only this is different:

- The section of the table has no `version`. The files for Linux are called `ModAVD-linux-x64.tar.gz` and `ModAVD-linux-x64-sources.tar.gz`, those for macOS `ModAVD-macos-arm64.zip` and `ModAVD-macos-arm64-sources.tar.gz`.
- Where the package would have the ModAVD version, it says `0.0.0`. That may only be here: for Linux the outermost folder `ModAVD-0.0.0-linux-x64/`, `README.md`, `README.en.md` and `modavd-manifest.json`; for macOS `README.zh-CN.txt`, `modavd-manifest.json`, `PACKAGE-MANIFEST.json` and `modavd-update-manifest.json`. Run the packaging script as usual with the version `0.0.0`, then rename the two files. The check finds it in other places, but does not look into programs: do not compile the ModAVD version into them.
- Signed files cannot be changed. Make the macOS package with the official manager component (`ports/macos/package.py --manager-component`), whose `Info.plist` has the manager's own version. With a manager built from source, `Info.plist` has the ModAVD version, and the package is refused when it is registered.
- `components` in `modavd-manifest.json` needs the version of the manager (`version` of `manager`), and that of Digitalis if it is in the package (`version` of `digitalis`). The release tools put them into the announcement, because they can be older than those in the Windows package.
- Give `--version 0.0.0` to the commands below that check the package and fetch the inputs.
- The announcement text does not name the ModAVD version. The sources only get another file name in the release, so do not write it in there either.

What the release does:

- The run that assembles the Windows packages (`package-windows.yml`) downloads the registered package, replaces `0.0.0` with its version, corrects the entries of the manifests that change, packs it again and checks it as that version. Packing twice can give other hashes, so this happens once in a release: its records, the checksums, the draft and the checks after publishing are all about these files.
- The same package goes out once. `registered` in `release/<version>.assets.json` says which two registered files the package of that release was made from. When the last release with this platform was made from the ones that are registered now, the next release goes without, and the preflight says which one had it. Build and register another package, and the next release has it.
- Only a release whose Windows packages are assembled on GitHub can do this. One that is packaged locally, has its records as attachments or [has no Windows](../../RELEASING.en.md#a-version-without-windows) goes without the package, and the preflight says why. To have it in there, build it for that version and register it with its `version`.
- A release that waits for its test is not affected by a registration after its release PR is made. That package is for the next one.

To see the result first, run this locally:

```sh
python3 -I tools/pubrel/platform_packages.py stamp --version X.Y.Z --assets <folder> --output <existing folder>
```

### Check it yourself

```sh
python3 -I tools/pubrel/desktop_package.py --version X.Y.Z --assets <folder>
```

It needs only Python 3.12 and this repository, on Linux, macOS or Windows, and tells the platform by the file names. GitHub runs the same code again when the package is registered, so a package that passes will be taken. It prints the SHA-256 of both files and checks:

- the names; that both are regular files, not empty and below 2 GiB; that both can be read to their end;
- that the paths in them are safe and not repeated, and that the package has only folders, regular files and relative links that stay in it;
- the version and the platform in the manifest, for macOS the format too. The other fields of the Linux manifest, and what other files either package has, are up to `ports/`;
- for macOS only, what the updater checks as well and would refuse otherwise:
  - every file has Unix permissions without special bits such as setuid; permissions, sizes, contents and link targets are what the manifest says, with nothing missing or left over;
  - the required `units` are there and none the updater does not know; every file is in one of them and none is empty; the manifest has the `build` of the emulator;
  - paths are ASCII, and no files or folders differ only in upper and lower case;
  - relative links in the `.app` are fine; each is followed step by step and must lead to something that exists without leaving its unit;
- signatures and the architecture of the programs cannot be checked here. `ports/macos/release.py` does that on the Mac when it makes the archive: by default only that signatures are intact and programs are arm64, with `--distribution` also Developer ID and notarization;
- the announcement text above;
- the privacy scan with the public rules. A `.tar`, `.tar.gz`, `.tar.xz` or `.tar.bz2` in the sources is opened too, one level deep;
- home folders. The Linux package must not have any `/home/<name>/`, except `runner` and the `user` and `usr` of the upstream FFmpeg build. The macOS package must not have any `/Users/<name>/`, except `runner` and the `you` of an example in the manager's messages. Upstream sources name many people, so in the sources only the home folder of the user who runs the command is looked for: **check what you built on your own machine on that same machine**.

The release does not scan again. Only the maintainer has the private rules, and those do not know who built the package and will not recognise that home folder. Before the registration the maintainer decides whether to scan with them as well; by default not. To do so, set `MODAVD_PRIVATE_RULES` and run the same command. If a hit comes from upstream and can stay, add an entry to [`privacy-allowlist.json`](../../scripts/privacy-allowlist.json): `path` is the path in the package (for Linux without the outermost folder), and `rule` and `string_sha256` are as the error says.

### Fetch the inputs

The builds the package is made from are registered in the same section, under names of your choice. Those for macOS go into `macos-arm64` in the same way:

```json
"linux-x64": {
  "version": "X.Y.Z",
  "flutterui": {"repo": "ModAVD/ModAVD-FlutterUI", "tag": "<tag>", "files": {"<file>": "<SHA-256>"}},
  "window": {"repo": "ModAVD/ModAVDPrebuilts", "tag": "window-linux-x64-vX.Y.Z", "files": {"<file>": "<SHA-256>"}}
}
```

```sh
python3 -I tools/pubrel/package_inputs.py --version X.Y.Z --platform <linux-x64 or macos-arm64> --output <folder>
```

Each one is downloaded and checked into `<folder>/<name>/`, where the packaging script reads it. Skip this step when there is nothing to register. Builds that GitHub's machines cannot make go to [ModAVDPrebuilts](https://github.com/ModAVD/ModAVDPrebuilts), whatever the platform. For those they can make, whoever makes them picks the public ModAVD repository.

### Build and register

Whoever builds the package decides where. Both ways start with the check above and end with the registration. `<platform>` is `linux-x64` or `macos-arm64`:

- **GitHub Actions can build it**: the workflow is in the main repository or the one of your component. In the main repository it is called `.github/workflows/package-linux.yml` or `package-macos.yml`: started by hand, input `version`, read access only. It runs the two commands above to fetch the inputs and check the result, then uploads the artifact `ModAVD-X.Y.Z-<platform>` with just the two files. Download it and publish it in a release of that repository.
- **Only your own machine can build it**: build it, check it, and publish it in a release of ModAVDPrebuilts whose description has the system, the toolchain versions and the complete commands.

Then:

1. Tag the release `package-<platform>-vX.Y.Z`. Make a draft first, publish it when both files are uploaded and their hashes are right, and do not mark it as latest. In the main repository, mark it as a pre-release so that the in-app update does not see it early.
2. Add `package` to your section and open a pull request. The `changelog.d` note that announces the package belongs in it too. [Without a version](#without-a-version), the tag has something else that tells your packages apart, such as the date:

   ```json
   "linux-x64": {
     "package": {"repo": "ModAVD/ModAVD-PrismUI", "tag": "package-linux-x64-20270102", "files": {
       "ModAVD-linux-x64.tar.gz": "<SHA-256>", "ModAVD-linux-x64-sources.tar.gz": "<SHA-256>"}}
   }
   ```

   For one release only, set `version` to that ModAVD version:

   ```json
   "macos-arm64": {
     "version": "X.Y.Z",
     "package": {"repo": "ModAVD/ModAVDPrebuilts", "tag": "package-macos-arm64-vX.Y.Z", "files": {
       "ModAVD-X.Y.Z-macos-arm64.zip": "<SHA-256>", "ModAVD-X.Y.Z-macos-arm64-sources.tar.gz": "<SHA-256>"}}
   }
   ```

3. [`desktop-package.yml`](../../.github/workflows/desktop-package.yml) runs on the pull request and again on main: it downloads the two registered files, compares their hashes and runs the check. The release chain only takes a package that passed on main and stops otherwise; start the workflow by hand on main to check once more.
4. That version is then released with the package. Sizes and digests come from the GitHub API and must be the registered ones. For another build, use another tag and register it again; the files of a registered release must not change. When the file names have the ModAVD version in them, a package that moves to the next version is built again for it.

In a version without the package of a platform, the notes of changes that concern only that platform (`ports/linux/` and `tests/linux/`, or `ports/macos/` and `tests/macos/`, and its section of the table; documentation, `.github/` and `tests/contracts/` in the same change make no difference) are held back for the next version that has it. This goes by the files changed in the commit that added the note, so put a note in the same pull request as its change, and do not mix in changes for other platforms: a note for both platforms is announced as soon as one of them is in.

`-DesktopAssets <folder>` makes the release chain check and take the two files from a local folder instead of the table. It only works with `-DryRun`, for trials. To try both platforms, give both folders, separated by a comma.

## Assemble and verify

- Releases are Next-only packages: `release.ps1 -Build 0.53 -Version <package version> -NextOnly` with `-NextEngine` and `-NextEngineManifest`, the independent window's `-WindowArchive`, `-WindowManifest` and `-WindowSource`, and `-NextSharedRuntime` and `-NextSharedSources`; to ship a window released by an earlier version unchanged, add `-WindowReusePackage <that release's published bundle ZIP>` (see the [build notes](../build/README.en.md#reusing-a-released-window-no-lock-rotation)). Dual-engine packages with `-Sdk` are no longer released.
- `packages` in `snapshot.json` lists the packages of a release, and the checksums, the announcement and the release checks follow that list. The rules are in `release_records.py`: Windows always has the two below, every other platform has one; a platform may be missing, but not all of them. File names and extensions are in `EXTENSIONS` there. Another platform also needs its check in `desktop_package.py` and changes in the maintainer's publish tools. The two Windows packages:
  - `ModAVD-<version>-win-x64.zip`: the standard package with the official manager only, for MirrorChyan, the updater and GitHub.
  - `ModAVD-<version>-win-x64-full.zip`: the standard package unchanged plus the community UIs, on GitHub only. Both have the same `modavd-manifest.json`, byte for byte, which does not register the community UIs.
- The full package is a copy of the verified standard one with files added to it. Those are in `release/ModAVD-<version>-win-x64-full/` of the output: only the registered ones and `LICENSES/ModAVD-community-NOTICE.txt`. `verify-zip` checks that the standard package has no trace of a community UI, that the full package without these files equals the standard one, and that their hashes are those of the selected releases.
- To add a community UI: an entry in `COMMUNITY` in [`component_pins.py`](component_pins.py), its repository in [`config/components.json`](config/components.json), and `config/notice-community-<name>.txt` with its license and where its source is. Its release needs `<repository>-<version>-win-x64.zip` with a NOTICE and the AGPL-3.0 full text as LICENSE.
- `collect-changelog.ps1` compares the previous package selection with the current one and groups changed components and their fragments at the end of the announcement. The machine comment retains all items. Each English item ends with the GitHub login of its pull request's author, which is looked up online; if that fails it warns and leaves the name out, and offline preparation with `-ComponentsDir` does not look it up. Manual holds carry forward until explicitly released. InstallerX or community-only issue refs do not prove that the fix ships: add a matching first-party fix reference or verify and close it manually.
- `release-chain.ps1 -Until package` resolves components and collects notes before assembly. Resume with `replay`, `issues`, `release-commit` or `pr`; changed inputs require a new package.
- `-DryRun` does not write remotely, but may read official release data, download published inputs or query issues. Offline preparation uses `-NoFetch -ComponentsDir ... -Until package` together with the paths of the engine, the window and the shared files. Without those paths the registered files are downloaded (about 1.7 GB, once). The existing read-only official transition-release check still applies to Next-only.
- Source archives use the exact commits behind selected component tags; InstallerX uses the corresponding-source attachment of its own release. `modavd-manifest.json.components` records repository, version, APK-only version code, and actual `size`/`sha256` for each file of the components in the standard package. The publish plan and issues file record the exact selected tags.

### Reuse an already released Next engine build

Same-version builds must match the current patch registration. For a repack, pass the previous engine ZIP and build manifest. Packaging still checks the full ZIP size and SHA-256, internal marker, and individual files. For an engine built for an earlier version, the chain starts at that version and selects the earliest release tag matching the exact artifact digest, patch bases, counts and trees, whether or not the registration has moved since. The source bundle includes the historical registration and patch bytes; the chain asks GitHub about the existing organization source tags without replaying or publishing them again, and needs no local clones for it. If it cannot prove the match, it stops. The next rebuild resumes from the actual published source head.

Unshipped patches, their release-note fragments, and associated issues are deferred. If a fragment cannot be mapped, review it and use `-Hold ModAVD:<file>`. Logs, the release pull request, and the announcement identify the reused build. Pass `-RequireRebuiltEngine` to `release-chain.ps1` or `release.ps1` when a fresh engine is required.
