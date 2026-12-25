# macOS ARM64 release packaging

This is a local, explicit release procedure. It does not change GitHub Actions,
upload assets, create tags or publish a release. Stage 13 supplies `package.py`
and the Manager builder; the Manager native updater must already be integrated.

Run the commands below from the ModAVD repository root. Use the exact Manager
revision listed in the [packaging guide](../../ports/macos/README.md) and the pinned Go
toolchain. The package version and core build are independent. For example,
`--version 0.42.1 --build 0.42.0` packages the core with `Pkg.BuildId=0.42.0`.
For an integer core build, `--build Y` matches `Pkg.BuildId=mas-Y`. The headless QEMU must contain
the real `free-page-reporting` implementation. The assembler's `official-validation`
profile is for local SDK acceptance only; it cannot produce a release update.
Never edit the official SDK's properties to impersonate a custom core.

## Local update archive

Finish all signing before assembly records file digests. Keep the entire package
directory together, including its inventory and provenance. Choose a new output
directory and retain at least 20 GiB free throughout:

```sh
python3 ports/macos/package.py verify --output /absolute/path/ModAVD
python3 ports/macos/release.py \
  --source /absolute/path/ModAVD \
  --output /absolute/path/assets/ModAVD-0.42.1-macos-arm64.zip
shasum -a 256 /absolute/path/assets/ModAVD-0.42.1-macos-arm64.zip
```

The ZIP is the updater payload, without an enclosing directory. It includes the
signed emulator, app, tools, components, licenses and provenance. It excludes
platform-tools, system images, local license receipts, AVDs, logs, settings,
credentials and user data. The schema 3 program inventory has the same scope
regardless of the locally installed SDK. Reassemble schema 2 input before making
a new update archive.
The root transport manifest is `modavd-macos-update-v1`, platform
`macos-arm64`. Signature attributes are captured only from the supported
`com.apple.cs.*` allowlist. Use code bundles with file-based signatures. A directory
with signature attributes is rejected because the transport cannot restore them.
The generator verifies the source inventory and
signatures before and after streaming, enforces updater resource limits and
refuses to overwrite an existing archive.

By default only the integrity of the signatures is checked, so ad hoc ones pass, and
the command prints `"profile": "local-development"`. This is the archive that an
official package uses.

## Public distribution

Official macOS packages are ad hoc signed, without a paid Developer ID and without
notarization (ModAVD/ModAVD#30). Make the archive with the command above, without
`--distribution`. Such signatures give no publisher identity, so macOS blocks the
first start of a package downloaded with a browser. `ports/macos/RELEASE-NOTES.md`,
the macOS part of the announcement, must tell users how to allow it:
`xattr -dr com.apple.quarantine <folder>`, or **Open Anyway** in
**System Settings → Privacy & Security**.

Before handing the archive over, exercise `update prepare`, `update install` and `update recover`
on a disposable copy with the actual archive and its independently recorded
SHA256. Verify that guest data and existing SDK components survive. Repeat
Finder launch, CLI/MCP, real HVF boot, window/headless transitions, daily
operations, disk compaction and report collection on the actual signed build.
Keep regression evidence in the tracking issue, not in the source tree. Do not
label an unrun or resource-blocked check as passing.

The matching ModAVD release tag is `vX.Y.Z`, with an asset named exactly
`ModAVD-X.Y.Z-macos-arm64.zip`; the Manager's GitHub selector uses this name and
requires its asset size and `digest` field (`sha256:…`). Do not upload to that
release yourself. Hand over the archive and its source bundle, and the release
tools add both to the release of that version. See
[Linux and macOS packages](../../tools/pubrel/README.en.md#linux-and-macos-packages)
([中文](../../tools/pubrel/README.md#linux-和-macos-整包)) for the two files, the
check to run, where to publish them and how to register them. Publish the SHA256
through an independent trusted channel for local `--package` users. A missing
macOS asset remains `update_unavailable` and must never select a Windows package.

### Optional: Developer ID and notarization

Nothing below is required for an official package.

The [independent Manager component](../../ports/macos/manager/COMPONENT.en.md) is ad-hoc signed, without Developer ID or notarization. Its original bytes may be reused in local packages but do not meet the Developer ID requirements below. Never re-sign the frozen component in assembly or submit its ZIP as an emulator update. The following identity-signed path is for the legacy local Manager builder, not the independent release job.

Build the Manager with an explicit `--sign-identity` for the release maintainer's
Developer ID Application identity. This enables hardened runtime and secure
timestamps. Add `--notary-profile` to submit the app and both standalone tools to
Apple using the specified keychain profile. Submission, acceptance, stapling and
Gatekeeper checks finish before the build receipt and file hashes are recorded;
without this option the builder makes no notary requests. The default identity
remains ad hoc. No credentials are stored in the receipt.

Sign the custom emulator with the same identity. Preserve the emulator's required
virtualization/JIT entitlements when signing; do not use an indiscriminate deep
resign that replaces nested entitlements. Hardened runtime, secure timestamp and
the complete nested library set must be reviewed for the actual emulator build.
Never commit certificates, private keys, passwords or notary profiles.

Assemble from the final signed inputs after the app has been stapled. Generate a
public archive with `release.py --distribution --notary-profile PROFILE`. This
requires Developer ID, Hardened Runtime and a secure timestamp on all native
executables and on the app and emulator bundles, with a common TeamIdentifier.
It validates the stapled app and Gatekeeper assessment, then submits the exact
finished update ZIP (including the standalone tools and core) to Apple. The ZIP
is published to the requested local path only after acceptance and the command
prints the submission ID. A local development archive makes no notary request.

## Local cross-repository smoke test

Run from the ModAVD checkout on Apple Silicon with Python 3.11+ and the pinned
Go toolchain on `PATH`. Populate and verify the module cache from the selected
Manager checkout before running the offline fixture. The fixture uses an isolated
`GOPATH` and disables module downloads. An explicit `--gomodcache` takes precedence
over an inherited `GOMODCACHE`.

For matching pull requests, the [macOS packaging workflow](../../.github/workflows/macos-p0-smoke.yml)
runs `--component` on a hosted Apple Silicon runner with a pinned Manager revision.
It builds and signs one Manager component, assembles two package versions offline
and checks that both contain the same Manager bytes. Update the pin when the
cross-repository contract changes.

Manually dispatch the workflow with a reviewed Manager commit SHA to also run
the full assembly, release and offline update test shown below. Keep at least
20 GiB free throughout the run. Insufficient space fails the check.

```sh
MANAGER_SOURCE=/path/to/local/ModAVDManager
CACHE=$(cd "$MANAGER_SOURCE" && go env GOMODCACHE)
(cd "$MANAGER_SOURCE" && go mod download && go mod verify)
python3 -B -I tests/macos/smoke.py --manager-source "$MANAGER_SOURCE" --gomodcache "$CACHE"
```

The test checks the bundled license texts against the Manager catalogue, then
uses disposable source copies, synthetic signed executables and a loopback SDK
mirror. It exercises Manager fetch and receipt publication, assembly rejection
after SDK or receipt changes, independently versioned build IDs in both wire formats, and an offline update
that preserves installed SDK files and receipts even when the packaging SDK
differs. It also verifies preservation of AVD data. The test accepts only synthetic fixture
terms, and does not download Google archives or submit to Apple. The temporary
build needs at least 20 GiB free; pass `--work-parent` to select its volume.

Publishing, signing credentials, Apple approval and machine acceptance are
maintainer actions. This procedure and archive creation do not publish a release.
