# Releasing the ModAVD package

[简体中文](RELEASING.md) | **English**

The package assembles binaries; it does not build, sign or publish components. The manager is versioned independently. Several bundle versions (B) can ship the same manager (M). Do not publish a manager just to build a bundle: use a published component and verify its frozen repository, tag, commit and assets. The capture library, host IME, KernelSU modules, launcher and Digitalis translator are independently versioned too. A feature or removal bumps the minor version; fixes and changes bump the patch version. Only a maintainer decides to bump the major version. After its CI passes, release each component independently of the bundle by pushing a `vX.Y.Z` tag on a commit already merged into main of its own repository.

<a id="releasing-on-github-engine-not-rebuilt"></a>

## Releasing on GitHub

This is how to release a version that only changes the manager, other components or the packaged scripts. It needs nobody's computer and no test on a device: the engine and the window are the ones that were tested for the previous version. Somebody in the `maintainers` team has to approve it. A version whose engine or window was built again is released here too, with a test on a device in between; see [A version with a new engine or window](#a-version-with-a-new-engine-or-window).

1. Publish the component Releases that go in, and merge packaged changes into `release/<X>.<Y>` first. If an issue should not be closed with this version, take its `0-pending-release` label off.
2. Open the [Release workflow](https://github.com/ModAVD/ModAVD/actions/workflows/release.yml) and press Run workflow on `main`. Leave the version empty for the next one: the minor version goes up when an engine built for it is registered, otherwise the patch version.
3. Open the new run and wait for its first job (about ten minutes). **Read the summary below it**: the version, the old and new version of each component, the Linux and macOS packages that go with it, the commits on the release branch, the packaged files that changed, the notes in Chinese and English, the notes that are held back, and the issues that will be closed.
4. If all is well, press Review deployments, tick `release`, and press Approve and deploy. One approval is enough. It approves what the summary shows and the release code at the commit of this run. If a component is released or the branch moves on before that, the run stops; start again and read the new summary. The list of issues is made once more when the release PR is opened and may differ from the summary.
5. Wait for it, usually a bit over an hour. The summary lists the files that were released and the issues that were closed.

If you are not sure, tick the dry run first. It needs no approval, assembles everything on GitHub, shows the release PR it would open, and pushes and releases nothing. It cannot try out the token, pushing, starting other workflows, merging, tagging, publishing or merging back.

After the approval it pushes `release-prep/<version>`, assembles the package, opens the release PR, merges it when all checks pass, makes the draft, checks it against the records on the release branch, creates the tag, publishes, merges back to `main`, and waits for the issues and Mirror 酱.

No button to approve? The first job is probably still running, or an earlier run is waiting for approval or still at work. Only one runs at a time; cancel the one you do not need.

**When it stops halfway**, the summary says where and what to do. Then press Run workflow again **with the same version** and approve it again. What is already done is checked and skipped. Do not press Re-run on that run: it would use the old tools.

- Do not merge the release PR yourself. If it happened, the workflow still goes on from there once its checks have passed.
- The components are settled once `release-prep/<version>` is pushed, the list of issues once the release PR is open. A new run uses the same ones; the summary points out components that have a newer release since. To change them, close the release PR, delete `release-prep/<version>` and start again.
- The release PR is merged, there is no tag yet, and you want other components or its checks really cannot pass: delete the whole packaging run (Package for Windows) and start again. The components are chosen and everything is made anew. If there is a draft already, delete that first. Repair what is wrong on `release/<X>.<Y>` first.
- `release-prep/<version>` no longer fits: the release branch, or the release tools on `main` (the table of registered files is one of them), changed after it was pushed. Close the release PR, delete the branch and start again.
- Do not press Re-run on the packaging run (Package for Windows): the ZIP files it makes have other hashes. Flaky checks and Mirror 酱 uploads can be run again in their own runs with Re-run failed jobs.
- Other commits on `release-prep/<version>`: see who pushed them. If they are not needed, close the PR, delete the branch and start again.
- A wrong draft: delete it and start again. If the tag exists already and the packaged files are gone, have an admin delete that unpublished tag first, then delete the packaging run.
- Stopped after creating the tag and before publishing: go on soon. Until then anybody with write access can publish the draft on the web page.
- **Never delete a published Release or change its files**; release the next version instead. Correcting the text of the notes is fine.
- A conflict when merging back to `main`: make a branch from `main`, merge `release/<X>.<Y>` into it and solve the conflict there, open a PR, have an admin merge it with a merge commit (not squash, not through the queue), and start again.

It stops, and the local procedure below applies, when the major version changes, when the minor version changes without a rebuilt engine, when the engine's patches have a new baseline or a patch group appears for the first time, and for a version without Windows. It also stops when nothing changed since the previous version.

**Two things it cannot see, so you have to**: something the user has to do needs a note written by hand (`-Note`), which takes the local procedure. A note that should not be announced with this version, such as a component's note that is only about macOS, goes into `tools/pubrel/config/changelog-held.json` under `v<this version>` first, through a pull request: on `main` while the release branch does not exist, on `release/<X>.<Y>` once it does. It then stays held in later versions. If the summary has something wrong, do not approve.

<a id="a-version-with-a-new-window"></a>

### A version with a new engine or window

It takes two runs and two approvals, with a test on a device in between. The workflow goes by two things: a third number of 0 means a rebuilt engine, and `release_version` in the window source lock on the release branch being this version means a rebuilt window. Either one has to be tested.

1. Upload the engine or the window [to ModAVDPrebuilts](tools/pubrel/README.en.md#assembling-from-published-builds-only) and register it on `main`. It has to be built for this version.
   - Rebuilt engine: merge its patches into `main` first. Do not make `release/<X>.<Y>` yourself; after the approval the workflow makes it from the `main` that was approved. If the window was rebuilt too, its patch group, the source lock and the list of runtime files go into `main` first as well.
   - Only the window: merge its patch group, the source lock and the list of runtime files into `release/<X>.<Y>`.
   - A change that users can see needs a note in this repository's `changelog.d/`; one in the manager does not count. The summary warns when the announcement has no changes of ModAVD itself. Add the note and start again.
2. Press Run workflow, read the summary and approve it as above. This run ends with the release PR once its checks have passed. It merges and releases nothing.
3. Download the standard package as the summary at the end of that run says, compare the SHA-256 and test it on a device. The packages are kept for 30 days.
4. If it passes, write the result into a comment on the release PR. Then, in the text of the PR, replace `pending` in the line `Regression: pending head=… run=… attempt=…` with the link to that comment and leave the rest alone. Only links under `https://github.com/ModAVD/` count.
5. Press Run workflow again with the same version. The summary has the link to the result and the hashes of the files that would be released; check them and approve. It merges, makes the draft and publishes with the package that was tested. With a rebuilt engine it first pushes the [source of the engine](tools/pubrel/README.en.md#pushing-the-source-of-the-engine) to its four repositories, right after the merge. Nothing is assembled again, and it does not matter if the release tools on `main` have changed since.

Without a result, the first job stops and says how to add it. The result covers one PR head and one packaging attempt. If the test fails or someone reruns packaging after the release PR is ready, close the PR, delete `release-prep/<version>`, fix the problem and test again from the start. Leave `attempt` unchanged. If someone merged the PR before testing, add the result before continuing. Review and approve again if the result link changes after approval or someone else merges the PR while the workflow is waiting to merge it. Once the release is public, merging back to `main` no longer requires this line.

Before merging, the workflow compares the file hashes in the release PR with the packaging run’s records. Linux and macOS packages that were registered [without a version](tools/pubrel/README.en.md#without-a-version) are in that run too and are compared in the same way; their registration does not matter any more. For one with a version, it checks the package and source hashes in `tools/pubrel/config/package-inputs.json` on `main`. If a registration changes during testing or while creating the draft, verify and restore the original registration and retry with the same version. Keep the Windows packaging run.

`core-contributors` can press Run workflow but cannot approve. Without approval only the first job runs, and it can only read.

### Previews

Once the package of a version with a new window or engine is assembled, `X.Y.Z-beta.K` can be published for people who want to try it before or during the regression. Only users who choose Preview under Update channel in the manager's Settings get it.

A preview is not assembled on its own. It is the very X.Y.Z that waits for its regression, with another version in its manifest and other file names; the tool compares every file. So when it turns out well, the release that follows is the same package.

1. Have X.Y.Z assembled first. Follow the previous section until the release PR is made. For a release from a computer, follow [Prepare the candidate](#prepare-the-candidate) until `package-windows.yml` has finished.
2. Open the [Preview workflow](https://github.com/ModAVD/ModAVD/actions/workflows/preview.yml), click Run workflow and enter `X.Y.Z-beta.K`, with K starting at 1. Leave the packaging run empty when the workflow opened the release PR; for a release from a computer it is needed.
3. When the first job has made the draft, read the summary and the notes in the draft, then approve under Review deployments. The approval is for exactly the files whose hashes the summary lists.

It becomes a pre-release on GitHub and is never marked Latest. MirrorChyan puts it into its beta channel because of the `beta` in the tag. A preview closes no issue, is not merged back to `main`, and leaves the release notes to the release. When it stops halfway, click Re-run failed jobs in that run.

- **The manager in the package has to support update channels**, or it stops. Publishing runs the workflows at the tag, so the line in `close-released-issues.yml` that skips previews has to be on the release branch as well. Without it that run turns red, but closes nothing.
- For a release from a computer the commit the package was made from is often only in a fork. The tool then stops and prints the command with which an admin pushes it to this repository as `release-prep/X.Y.Z-beta.K`. The engine's patches have to be in `patches/engine/` at that commit, and its baseline commits in the source repositories.
- A published preview can be neither changed nor published again. Fix the problem, close the release PR, delete `release-prep/X.Y.Z`, assemble again and publish `beta.K+1`. To upload a window or engine that was built again for the same version, add `-Rebuild 2`; see [Where to build and how to upload](tools/pubrel/README.en.md#where-to-build-and-uploading-the-result).

There are two ways **from a preview to the release**:

- **As it is**: write the regression result into the release PR as usual (`-ReviewedHead` for a new engine) and go on to release X.Y.Z. The files of the packaging run are kept for 30 days only, so release before that. A regression done on the preview counts, since the two differ only in the version in the manifest; say in the result which preview was tested.
- **With small fixes**: assemble X.Y.Z again, test the new package, then release it. Another preview is not needed.

Updating from a preview to its release downloads only the files that changed.

### The identity it releases with
The workflow writes with one-hour tokens of the GitHub App `modavd-release`; each step takes its own with just the permissions it needs. They are for this repository only. The one that pushes the source of the engine is only for ModAVDGoldfish, ModAVDQemu, ModAVDGfxstream and ModAVDLibslirp. The app has to be installed on these four as well; if it is not, the run stops before anything is pushed. The ID and the private key are in the environment `release` (variable `RELEASE_APP_ID`, secret `RELEASE_APP_PRIVATE_KEY`), which allows only `main` and requires approval from `maintainers`. The token is taken in one place, [`release-token`](.github/actions/release-token/action.yml); that is the file to change for another identity.

| Permission of the app | Used for |
| --- | --- |
| Contents: write | create `release/<X>.<Y>`, push `release-prep/<version>`, merge the two PRs, see the draft, create the tag, publish; create branches and tags in the four source repositories |
| Pull requests: write | open the release PR and the PR that merges back to main |
| Workflows: write | push the branch, merge, create the tag, publish: the release branch may have other workflow files than `main` |

Rulesets:

| What | The app may |
| --- | --- |
| Create `v*` tags | yes |
| Change or delete `v*` tags | no |
| `main` | for pull requests only: merging back needs a merge commit and does not go through the merge queue |
| Create and push `release-prep/*` | yes. Apart from admins nobody else can, so what is on it was made by the workflow |

`release/*` needs no exception: it requires a pull request with no approvals and does not stop new branches. The rulesets of the four source repositories stop deletion, forced pushes and `v*` tags, not the new branches and `next-v*` tags made here. ModAVDGoldfish uses `v*` tags, so do not add a rule there that restricts creating them.

## Prepare components and build inputs

From here on: releasing on the maintainer's computer, for the cases listed above in which the workflow stops. Steps 1 and 2 are needed for a release on GitHub too.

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

Whether the release has a Linux or macOS package depends on the `linux-x64` and `macos-arm64` sections of the table; the preflight says so for each. A package [without a version](tools/pubrel/README.en.md#without-a-version) is included unless an earlier release had it. The packaging run on GitHub puts the version in, so a version that is packaged locally cannot have it. Notes that concern only a platform without a package are held back for the next version that has it. With a package, the chain cannot tell whether a fix is in it, so it stops at `issues` when all fixing pull requests of an issue only change Linux or macOS: check, then list the issue in `-IssuesFile` with a `Note` and without `Prs`. See [Linux and macOS packages](tools/pubrel/README.en.md#linux-and-macos-packages) for who builds them and how they are registered.

An issue labelled only `platform:linux` / `platform:macos` automatically gets `hold` and keeps `0-pending-release` when the version has no package for any of its platforms. An explicit `-IssuesFile` still takes priority.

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

- The table must have this release's `version`. A package without one gets it in the run that assembles the Windows packages; this kind of release has no such run, and the preflight stops.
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
