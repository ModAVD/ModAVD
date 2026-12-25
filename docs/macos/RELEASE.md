# macOS ARM64 release packaging

Use the [Mac-UI disk image](#mac-ui-disk-image) for the Next desktop app.
The [legacy update ZIP](#legacy-update-zip) uses a different layout and updater.
Both procedures run locally from the ModAVD repository root. Neither creates a
Git tag nor publishes a GitHub release.

## Mac-UI disk image

The DMG installs [ModAVD-Mac-UI](https://github.com/ModAVD/ModAVD-Mac-UI)
on Apple Silicon (deployment target macOS 13). The app contains the Rust
desktop manager, the Go CLI and NextDisplay. It needs an existing writable
Next workspace outside the app. Keep Android components, local license
receipts, instances and development bindings out of the disk image.

### Build the signed app

Use clean checkouts pinned to reviewed commits. Set `MAC_UI` and `MANAGER` to
the absolute paths of ModAVD-Mac-UI and ModAVDManager. Follow the
[Mac-UI build instructions](https://github.com/ModAVD/ModAVD-Mac-UI/blob/main/README.en.md)
for compatible revisions and toolchains. Set `ND_ARCHIVES` and `ND_PROTO` to
the [offline NextDisplay inputs](../../ports/macos/next-display/README.md).
Set `IDENTITY` to the full Developer ID Application identity including the
parenthesized Team ID. Build natively on Apple Silicon with Python 3.11+.

```sh
umask 077
WORK=$(mktemp -d)
cmake -S ports/macos/next-display -B "$WORK/display" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_OSX_SYSROOT="$(xcrun --sdk macosx --show-sdk-path)" \
  -DND_ARCHIVES="$ND_ARCHIVES" -DND_PROTO="$ND_PROTO" \
  -DND_TESTING=OFF -DND_EXPERIMENTAL_CLIPBOARD=OFF
cmake --build "$WORK/display" --target NextDisplay
python3 -B "$MAC_UI/build.py" --manager-source "$MANAGER" \
  --display-build "$WORK/display" --output "$WORK/app" --identity "$IDENTITY"
APP="$WORK/app/ModAVD.app"
```

The Mac-UI builder signs the CLI and NextDisplay under `Contents/MacOS` and
then signs the outer app. Keep these signatures intact. Builds made with
`--local-session` and the ad-hoc Manager component cannot be packaged here.

### Create the disk image

Set `VERSION` to the ModAVD release version `X.Y.Z` without a leading `v`.
The app's internal version follows the bundled Manager and may differ.
For a local rehearsal, omit `--notary-profile` and use the preview filename.
The rehearsal scans the staged app using the public privacy rules and any
configured private rules, signs the DMG without a timestamp and skips
submission to Apple. Keep this file out of release assets.

```sh
python3 -B -I ports/macos/dmg.py --app "$APP" --version "$VERSION" \
  --identity "$IDENTITY" --output "$WORK/ModAVD-$VERSION-macos-arm64-preview.dmg"
```

For distribution, set `ASSETS` to the release asset directory and
`NOTARY_PROFILE` to an existing notarytool keychain profile. Export
`MODAVD_PRIVATE_RULES` with the path of the private rules file used by the
privacy scanner. Keep this file outside the checkout and release assets.
The command below **submits the signed DMG to Apple**. It stops before
creating the image if the private rules are missing or a file in the
staged signed app fails the [privacy scan](../../scripts/privacy.py).

```sh
DMG="$ASSETS/ModAVD-$VERSION-macos-arm64.dmg"
python3 -B -I ports/macos/dmg.py --app "$APP" --version "$VERSION" \
  --identity "$IDENTITY" --output "$DMG" --notary-profile "$NOTARY_PROFILE"
shasum -a 256 "$DMG"
```

The tool copies only the app, adds an Applications link and signs the
compressed read-only image. It follows [Apple's distribution procedure](https://developer.apple.com/documentation/xcode/packaging-mac-software-for-distribution)
to notarize the outer image and staple the ticket. It checks the ticket,
Gatekeeper assessment and disk image before creating the requested file.
Existing files are never overwritten. Keep the JSON receipt locally and
check that `privacy.privateRules` is true. Verify the final byte count and
SHA-256 against the [release assets](../../RELEASING.en.md).

### Install, test and upgrade

1. Test the actual downloaded DMG on an Apple Silicon Mac with download
   quarantine intact. Drag `ModAVD.app` to Applications, eject the image
   and launch the installed copy in Finder.
2. Press ⌘O and choose a trusted, writable Next workspace with private
   ports. The [Manager engine guide](https://github.com/ModAVD/ModAVDManager/blob/main/internal/engine/README.en.md)
   describes the supported layouts. In a portable test root,
   `sdk/emulator` (SDK tools 37.3.10) and `sdk/engine-next` (N11 37.1.11,
   build 17204250) are siblings. Native workspaces bind these program
   directories externally. On macOS, `components fetch --engine next`
   only supplies adb and the Android 17 Google Play ARM64 system image.
   Prepare the tools and engine separately. Never distribute a
   [local test root](NextHeadless.en.md).
3. With a disposable instance, test HVF boot, window attachment, input,
   detaching, reconnecting and a synchronized shutdown. Confirm the
   instance is offline. Record the OS version and results outside the tree.
4. For upgrades, shut down all instances in every workspace, then quit
   all display windows and the manager. Drag the new app to Applications
   and choose Replace. Reopen the original workspace and verify that the
   instances, settings and SDK components are still present. The ZIP
   updater below cannot install a DMG.

## Legacy update ZIP

Stage 13 supplies `package.py` and the Manager builder. The Manager native
updater must already be integrated.

Run the commands below from the ModAVD repository root. Use the exact Manager
revision listed in the [packaging guide](../../ports/macos/README.md) and the pinned Go
toolchain. The package version and core build are independent. For example,
`--version 0.42.1 --build 0.42.0` packages the core with `Pkg.BuildId=0.42.0`.
For an integer core build, `--build Y` matches `Pkg.BuildId=mas-Y`. The headless QEMU must contain
the real `free-page-reporting` implementation. The assembler's `official-validation`
profile is for local SDK acceptance only; it cannot produce a release update.
Never edit the official SDK's properties to impersonate a custom core.

### Local update archive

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

The default archive has local development signing requirements. Ad hoc signatures
check integrity; they provide no publisher identity or notarization assurance.
Treat it as a local development artifact, not a public distribution.

### Public distribution

The [independent Manager component](../../ports/macos/manager/COMPONENT.en.md) is ad-hoc signed, without Developer ID or notarization. Its original bytes may be reused in local packages but do not meet the requirements below. Never re-sign the frozen component in assembly or submit its ZIP as an emulator update. The following identity-signed path is for the legacy local Manager builder, not the independent release job.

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

Before uploading, exercise `update prepare`, `update install` and `update recover`
on a disposable copy with the actual archive and its independently recorded
SHA256. Verify that guest data and existing SDK components survive. Repeat
Finder launch, CLI/MCP, real HVF boot, window/headless transitions, daily
operations, disk compaction and report collection on the actual signed build.
Keep regression evidence in the tracking issue, not in the source tree. Do not
label an unrun or resource-blocked check as passing.

The matching ModAVD release tag is `vX.Y.Z`. Upload exactly
`ModAVD-X.Y.Z-macos-arm64.zip`; the Manager's GitHub selector uses this name and
requires its asset size and `digest` field (`sha256:…`). Compare GitHub's digest
and byte size with the local result after upload. Publish the SHA256 through an
independent trusted channel for local `--package` users. Keep Windows assets and
their release process unchanged. A missing macOS asset remains
`update_unavailable` and must never select a Windows package.

### Local cross-repository smoke test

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
