# Contributing to ModAVD

[简体中文](CONTRIBUTING.md) | **English**

<!-- CONTRIBUTING.md and CONTRIBUTING.en.md match section by section: if you change one, change the other in the same PR. -->

The full contributor guide is on the docs site: **[Contributing](https://modavd.github.io/en/develop/)**. For the environment and hardware each area needs and how to verify a change, see [Areas and common requirements](https://modavd.github.io/en/develop/overview). To get a game running, see [Adapting a new game](https://modavd.github.io/en/develop/adapt-game).

Issues, PRs, comments and commit messages can be in English or Chinese.

Not sure where to start? [Where to start, by what you know](https://modavd.github.io/en/develop/#where-to-start-by-what-you-know) on the docs site sorts the work by what you know (playing games, writing, Go, Java, PowerShell / Python, C / C++, macOS / Linux) and says what each needs and which issues to start from. If this is your first time, look at the issues labeled [good first issue](https://github.com/ModAVD/ModAVD/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22).

What follows are the points that matter most before you open an issue or a PR.

## Before you start

- ModAVD has one maintainer, and replies can take a few days. For anything bigger, open an issue and talk it over first; a large PR that was not discussed may not be merged.
- Say so in the issue before you start work. If an issue is assigned to someone, that person is working on it.
- What helps most is testing on your own computer: install it and run a normal day of tasks. Open an issue in [Issues](https://github.com/ModAVD/ModAVD/issues) and include the output of **Copy configuration info** (under **Problem reports** in the manager, or `tools\modavd.exe report-config`). See [Game testing and compatibility reports](https://modavd.github.io/en/develop/testing).

## Reporting problems

- Problems with every component go to this repository's [Issues](https://github.com/ModAVD/ModAVD/issues): the emulator itself, and also the manager and CLI, the host IME, the docs site and the pre-release regression. Pick the component when you open the issue.
- Attach the problem report made by **Collect problem info** (under **Problem reports** in the manager, or `tools\modavd.exe collect-info`). What you may post publicly and how to send crash dumps privately is in [Report a problem](https://modavd.github.io/en/guide/feedback).
- For problems with AUTO-MAS's interface, tasks or scheduling, please go to [AUTO-MAS](https://github.com/AUTO-MAS-Project/AUTO-MAS/issues).
- Do not post security problems in public; e-mail them to qiyinxi@foxmail.com.

## What to change in this repository

- Documentation: the user and developer docs are in the docs site's repository, [modavd.github.io](https://github.com/ModAVD/modavd.github.io), and every page has an "Edit this page on GitHub" link at the bottom. If this repository's README is wrong, open a PR directly.
- Both languages: the README, this guide and AGENTS each come in a Chinese file (`README.md`, `CONTRIBUTING.md`, `AGENTS.md`) and an English file (`README.en.md`, `CONTRIBUTING.en.md`, `AGENTS.en.md`) that match section by section; Chinese is the primary language. If you change one, change the other in the same PR. If you only write one of the two languages, say so in the PR and the maintainer will add the other. The English pages of the docs site work the same way; see [Documentation and this site](https://modavd.github.io/en/develop/docs).
- Bundled scripts in `package/`: PRs are welcome and ship with the next release once merged. How to write them is in [package/README.en.md](package/README.en.md). Fetching the components, collecting a problem report and copying the system info are changed in [ModAVDManager](https://github.com/ModAVD/ModAVDManager).
- The arm64 execution bridge in `bridge/`: open an issue first. It decides directly whether a game can start, so every version is regression-tested by running games on an instance that has the bridge installed.
- Emulator patches: open an issue first, then export a `.patch` as described in [The emulator itself](https://modavd.github.io/en/develop/emulator) and attach it to the issue, or open a PR that only adds `incoming/<topic>/*.patch`. A patch should already be in the shape we will take: keep test scripts out of the patch itself (put them in the PR description, or in `incoming/<topic>/tests/`). Once reviewed it is merged, and merged means accepted: it ships unchanged with the next release, with your authorship kept. You do not have to be able to build or run the regression tests. A patch that only applies to one platform carries a platform prefix in its title (`whpx:`, `file-win32:` for Windows, `hvf:`, `macos:` for macOS), and its `incoming/` topic name names the platform too.
- `patches/`, `manifests/` and `release/` are exported by the release tools (`tools/pubrel/`): PRs do not change them directly; if something is wrong, open an issue first. The exception is the window program's slim source manifest `manifests/window.xml`, which is written by hand (see [tools/build/README.en.md](tools/build/README.en.md)).
- The release and build tools in `tools/`, and the CI checks in `scripts/` (the release tools use them too): open an issue first. Do not write local paths into the repository; use arguments or the local configuration, see [tools/README.en.md](tools/README.en.md). If you change `tools/pubrel/` or `scripts/`, run `python -I tools/pubrel/test_release.py --work <fresh temp dir>` locally.
- `scripts/privacy.py` is one byte-identical copy in ModAVD, ModAVDManager, ModAVDHostIME, modavd.github.io and ModAVDExtras (ModAVDE2E's CI uses ModAVD's copy directly). Each repository's CI compares it with main here. Change them here first, then copy them unchanged to the others.
- The manager and the CLI are in [ModAVDManager](https://github.com/ModAVD/ModAVDManager), the host IME is in [ModAVDHostIME](https://github.com/ModAVD/ModAVDHostIME), and the pre-release regression (end-to-end tests) is in [ModAVDE2E](https://github.com/ModAVD/ModAVDE2E): PRs for those go to those repositories, but issues still go here.
- Adding or changing a workflow: pin third-party actions to a full 40-character commit SHA, do not use `pull_request_target`, and do not use self-hosted runners. `mirrorchyan_*.yml` is maintained by MirrorChyan and is kept as it is.
- A green CI run only means that the static, build or protocol checks that repository declares have passed. It does not mean a full build, a Windows start on real hardware, GPU or game compatibility has been verified, and it does not mean the full AUTO-MAS flow has been verified.
- Changes that cross repositories (protocol, version, or full-package integration) must state, in each repository involved, the baseline, the dependencies and what was actually verified. One repository's CI result cannot stand in for verification in another.
- We do not accept build CI: the source plus build output is over a hundred GB for the classic engine and about 27 GB for the new one, which GitHub's free machines cannot handle, and a self-hosted runner would let external PRs run arbitrary commands on that machine (see #5).

## How pull requests are reviewed and merged

The full version is on the docs site: [How pull requests are reviewed and merged](https://modavd.github.io/en/develop/#review-and-merge). The main points:

- Open PRs from your own fork. For the first PR from a newly registered GitHub account, CI runs only after a maintainer approves it.
- In the PR description, say what changed and which checks you actually ran. Name the issue on a line of its own, `Refs ModAVD/ModAVD#<number>`, and do not write `Fixes` or `Closes`: the issue is closed when a release that contains the fix is published.
- If AI helped, the PR description must list the actual model name, version and reasoning effort for each task. List planning, execution and review separately. For a toggle, write on or off. Mark hidden automatic choices as “auto (undisclosed)”. See [minimum effort and examples](https://modavd.github.io/en/develop/ai#ai-pr).
- For a change that users can see, add a file `changelog.d/<name>.<feat|fix|change|remove>.md` in the same PR, with two lines written for users, Chinese first, then English; the release notes (更新内容 in Chinese, "What's new" in English) are collected from these files. How to write it is in [changelog.d/README.md](changelog.d/README.md). The repositories of the manager, the capture library and the host IME work the same way.
- A PR can be merged only when CI is all green. For a PR that touches one of the high-risk paths in [.github/CODEOWNERS](.github/CODEOWNERS), GitHub asks the code owner for a review automatically; wait for it before merging. Other PRs need no approval.
- Problems raised in review are graded P0 to P3: P0, P1 and P2 are fixed before merging; P3 does not block the merge and becomes an issue afterwards.
- Merging goes through the merge queue: click **Merge when ready**, the queue runs the checks again on top of the latest `main` and then squash-merges, so you do not have to keep your branch up to date with `main`.
- The pre-release regression covers only the maintainer's own changes and the fixed regression suite; it does not test your change specifically, so your PR has to be fully tested before it is merged: list the commands you actually ran and their results, and if the change shows on an instance, also describe the test on a real instance (Windows version and GPU, ModAVD version, instance settings, scenarios, results, with logs or screenshots). A PR without this is not merged. For a change to data disks, full-package updates, emulator patches or the start / shutdown path, the maintainer also tests it on their own instance before merging. See the docs site for details.

## Credit and licensing

- Use your own name or a pseudonym, and preferably a GitHub noreply address as your e-mail (`<id>+<username>@users.noreply.github.com`); do not add `Co-authored-by`. Your authorship is kept once the change is merged, and the release notes will thank you.
- Your change comes in under the license of the file it changes; see [Licenses and source code](README.en.md#licenses-and-source-code) in the README. Put your own name or pseudonym on the copyright line of new files. No CLA is needed, and `Signed-off-by` is optional.
- You may use AI tools, but the person who commits is still responsible for the change. For code changes that can be built or run on an instance, verify them for real as far as you can, and say in the PR which checks you actually ran and what the known limits are. The rules for AI tools are in [AGENTS.md](AGENTS.md) at the repository root (in English: [AGENTS.en.md](AGENTS.en.md)); Codex, Claude Code and similar tools read `AGENTS.md` on their own.
- General fixes may later be sent upstream to Google (AOSP, google/gfxstream), and upstream requires the author to sign Google's CLA personally. We will ask you first; if you would rather not, the change stays in ModAVD only.
- For changes to images and icons, open an issue first and state the source and license; fan art and images with an unclear source are not accepted.

## Testing on your own

- Shut instances down from AUTO-MAS or the manager when you can. In your own scripts, run `adb -s <device> shell sync` first and then `adb -s <device> emu kill`: without the sync, files a game just wrote can end up as 0 bytes.
- Do kill tests on a freshly created instance with a test account, not on an instance where your main account is logged in.
- Do not use adb on the default port 5037; take the port from `scriptAdbServerPort` in `mas-avd.json` (default 20049).

If you would like to help sort issues (reproduce, merge duplicates, add labels), ask the maintainer for Triage permission.
