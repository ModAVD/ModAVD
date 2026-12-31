# Contributing to ModAVD

[简体中文](CONTRIBUTING.md) | **English**

<!-- CONTRIBUTING.md and CONTRIBUTING.en.md match section by section: if you change one, change the other in the same PR. -->

The full rules are on the docs site: **[Contributing](https://modavd.github.io/en/develop/)**. This page covers what you need to know to open an issue or a PR in this repository.

- The environment and hardware each area needs, and how to verify a change: [Areas and common requirements](https://modavd.github.io/en/develop/overview).
- Getting a game to run: [Adapting a new game](https://modavd.github.io/en/develop/adapt-game).
- Changing the manager, the translator, the host IME or another component: open the PR in that component's repository, listed under [Repositories](README.en.md#repositories) in the README.

Issues, PRs, comments and commit messages can be in English or Chinese.

## Before you start

- ModAVD has one maintainer, and replies can take a few days. For anything bigger, open an issue and talk it over first; a large PR that was not discussed may not be merged.
- Say so in the issue before you start work. If an issue is assigned to someone, that person is working on it.
- What helps most is testing on your own computer, above all one with an Intel CPU, an AMD or Intel GPU, Windows 10 or 16 GB of memory. Install it, run a normal day of tasks, then open an issue with the [Issue in English](https://github.com/ModAVD/ModAVD/issues/new?template=04-english.yml) template, choose **Game or app compatibility**, and paste the output of **Copy configuration info** (under **Problem reports** in the manager, or `tools\modavd.exe report-config`) under **Configuration info**. See [Game testing and compatibility reports](https://modavd.github.io/en/develop/testing).

## Reporting problems

- Problems with every component go to this repository's [Issues](https://github.com/ModAVD/ModAVD/issues). Pick the component when you open the issue.
- Attach the problem report made by **Export logs** (under **Problem reports** in the manager, or `tools\modavd.exe collect-info`). What you may post publicly and how to send crash dumps privately is in [Report a problem](https://modavd.github.io/en/guide/feedback).
- For problems with AUTO-MAS's interface, tasks or scheduling, please go to [AUTO-MAS](https://github.com/AUTO-MAS-Project/AUTO-MAS/issues).
- Do not post security problems in public; e-mail them to qiyinxi@foxmail.com.

## What to change in this repository

For example, where you submit a change to the new engine’s game window depends on which program you’re changing.

- Fishtank, the window program for Windows and Linux, is built from the emulator source. Submit a patch as described in [incoming/README.md](incoming/README.md).
- For the [native NextDisplay window prototype](ports/macos/next-display/README.md) on macOS, edit the source under `ports/macos/next-display/` in this repository. If the change affects communication with the manager, also check the [window protocol and replay fixtures](tests/contracts/window/v1/README.md). Both guides are in Chinese.
- To change how the manager starts and connects to the window, see the [window code in ModAVDManager](https://github.com/ModAVD/ModAVDManager/tree/main/internal/emu/window) and open a PR in that repository.

| Directory | What it holds | Where it comes from | How to change it |
|---|---|---|---|
| `*.md` at the root | Project overview, contributing and release guides, third-party components | Written by hand | Open a PR directly |
| `docs/` | `docs/macos/` holds the design, planning, acceptance and release documents for macOS; design documents shared by several platforms go in `docs/architecture/`. The user and developer docs are in [the docs site's repository](https://github.com/ModAVD/modavd.github.io) | Written by hand | Open a PR directly |
| `incoming/` | Patches whose PR is merged but which are not taken in yet: `engine/` is the engine, `window/` is the window program | Exported with `git format-patch` | Open an issue first, then a PR; see [incoming/README.md](incoming/README.md) |
| `patches/` | Patches already taken in: `engine/` is the engine, `window/` is the window program, the rest is the Classic engine; see [patches/README.md](patches/README.md) | Taken in by the maintainer, who updates `series.json` and `BASE.md` with them | Put new patches in `incoming/`. The Classic engine is fixed at 0.53.0 and no longer changes |
| `package/` | Bundled scripts and licenses | Written by hand | Open a PR directly; how to write them is in [package/README.en.md](package/README.en.md) |
| `changelog.d/` | Release note lines for users | Written by hand | In the same PR as the change, see [changelog.d/README.md](changelog.d/README.md) |
| `manifests/` | Source manifests | Exported by the release tools; only `window.xml` is written by hand | Open an issue first; for `window.xml` see [tools/build/README.en.md](tools/build/README.en.md) |
| `release/` | Release notes, checksums and component records of each version | Written by the release tools | Not edited by hand. The records of a version that is not here are attached to its Release |
| `tools/` | Build and release tools | Written by hand | Open an issue first, see [tools/README.en.md](tools/README.en.md) |
| `scripts/` | CI checks and the privacy scan, also used by the release tools | Written by hand | Open an issue first |
| `ports/` | Packaging tools for each platform. `ports/macos/` has the ones for macOS and the native NextDisplay window prototype; those for Linux go in `ports/linux/` | Written by hand | For macOS, read [ports/macos/README.md](ports/macos/README.md) first (in Chinese) |
| `tests/` | `tests/pubrel/` holds the Python tests for the release tools. Put macOS tests in `tests/macos/`, Linux tests in `tests/linux/`, and window protocol samples in `tests/contracts/`. Keep other tests next to the tool they test | Written by hand | In the same PR as the change they test |
| `assets/` | Icons, banners and screenshots | Written by hand | Open an issue first, see [assets/README.md](assets/README.md) |
| `bridge/` | A page that points to ModAVDBridge | Written by hand | The execution bridge is discontinued and takes no changes |

- **Both languages**: `README`, `CONTRIBUTING`, `AGENTS` and `RELEASING` each come in Chinese (`X.md`) and English (`X.en.md`) and match section by section; Chinese is the primary language. If you change one, change the other in the same PR. If you only write one of the two languages, say so in the PR and the maintainer will add the other.
- **Engine and window patches**: open an issue first, then export a `.patch` as described in [The emulator itself](https://modavd.github.io/en/develop/emulator) and attach it to the issue, or open a PR that only adds patches to `incoming/`: `incoming/engine/<topic>/` for the engine, `incoming/window/<topic>/` for the window program, and one topic in each for a change to both. Only patches for the new engine and the window program are taken. You do not have to be able to build or run the regression tests.
  - A patch should already be in the shape we will take. Keep test scripts out of it: put them in the PR description or in `tests/` inside the topic.
  - A patch that only applies to one platform carries a platform prefix in its title (`whpx:`, `file-win32:` for Windows, `hvf:`, `macos:` for macOS), and its topic name names the platform too.
  - Once reviewed it is merged, with your authorship kept. Windows patches ship with the next release; Linux and macOS patches stay in `incoming/` until that platform gets a package.
- **Run before you submit**: at least `python scripts/checks.py metadata` and `python scripts/privacy.py .`. If you changed `tools/pubrel/`, `tests/pubrel/`, or `scripts/`, also run `python -I tests/pubrel/test_release.py --work <fresh temp dir>`. `metadata` does not try to apply patches in `incoming/`, so apply them yourself on the matching source branch before you submit. The CI checks are in [.github/workflows/](.github/workflows/): `check.yml` runs on every PR, and the macOS packaging and Windows package workflows run when certain paths change.
- **Local paths** do not go into the repository; use arguments or the local configuration, see [tools/README.en.md](tools/README.en.md).
- **`scripts/privacy.py`** is one byte-identical copy in ModAVD, ModAVDManager, ModAVDHostIME, ModAVDExtras and modavd.github.io, and each repository's CI compares it with `main` here. Change it here first, then copy it unchanged to the others.
- **Workflows**: pin third-party actions to a full 40-character commit SHA, do not use self-hosted runners, and do not use `pull_request_target`. The exception is `auto_labels.yml`: it has to label PRs from forks, and it does not check out or run code from the PR. `mirrorchyan_*.yml` is maintained by MirrorChyan and is kept as it is.
- **A change that spans repositories**: open a PR in each repository, link them to each other and explain merge order, compatibility with older versions and whether the changes must ship together.

## How pull requests are reviewed and merged

The full version is on the docs site: [How pull requests are reviewed and merged](https://modavd.github.io/en/develop/#review-and-merge). The main points:

- Open PRs from your own fork. For the first PR from a newly registered GitHub account, CI runs only after a maintainer approves it.
- Use the [PR template](.github/pull_request_template.md) to explain what changed and why. A sentence or two is enough for a small fix. Under “Things to note”, explain any impact on older versions, existing data or defaults and how to recover. Omit the section if it does not apply.
- Give results and gaps first. You can collapse commands and redacted evidence. For docs, CI or tests alone, report the relevant checks. Changes to instance behavior require testing on a real instance before merge. Follow the [instance test guidance](https://modavd.github.io/en/develop/#review-and-merge).
- For engine or window patches, give the source repository, branch and base commit. For performance changes, alternate between builds over several runs under the same conditions. For disks, upgrades, startup or shutdown, report normal operation and recovery after interruption.
- Name the issue on a line of its own, `Refs ModAVD/ModAVD#<number>`, and do not write `Fixes` or `Closes`: the issue is closed when a release that contains the fix is published.
- If AI helped, list the actual model name, version and reasoning effort for each task in the description. See [minimum effort and examples](https://modavd.github.io/en/develop/ai#ai-pr).
- For user-visible changes, add a [release note fragment](changelog.d/README.md) with exactly two lines (Chinese first, then English, no blank line between).
- A PR can be merged only when CI is all green. For a PR that touches one of the paths in [.github/CODEOWNERS](.github/CODEOWNERS), GitHub asks the code owner for a review automatically; wait for it before merging.
- Merging goes through the merge queue, which squashes automatically, so you do not have to keep your branch up to date with `main`.

## Credit and licensing

- Use your own name or a pseudonym, and a GitHub noreply address as your e-mail (`<id>+<username>@users.noreply.github.com`); do not add `Co-authored-by`. Your authorship is kept once the change is merged, and the release notes will thank you.
- Your change comes in under the license of the file it changes; see [Licenses and source code](README.en.md#licenses-and-source-code) in the README. Put your own name or pseudonym on the copyright line of new files. No CLA is needed, and `Signed-off-by` is optional.
- You may use AI tools, and you are responsible for the change you submit. The rules for AI tools are in [AGENTS.en.md](AGENTS.en.md); Codex, Claude Code and similar tools read `AGENTS.md` on their own.
- General fixes may later be sent upstream to Google (AOSP, google/gfxstream), and upstream requires the author to sign Google's CLA personally. We will ask you first; if you would rather not, the change stays in ModAVD only.
- For changes to images and icons, open an issue first and state the source and license; fan art and images with an unclear source are not accepted.

## Testing on your own

- Shut instances down from AUTO-MAS or the manager when you can. In your own scripts, use `tools\modavd.exe stop <number>`; with adb itself, run `adb -P <port> -s <device> shell sync` first and then `adb -P <port> -s <device> emu kill`: without the sync, files a game just wrote can end up as 0 bytes.
- Do kill tests on a freshly created instance with a test account, not on an instance where your main account is logged in.
- Do not use adb on the default port 5037; take the port from `scriptAdbServerPort` in `mas-avd.json` (default 20049).

If you would like to help sort issues (reproduce, merge duplicates, add labels), ask the maintainer for Triage permission.
