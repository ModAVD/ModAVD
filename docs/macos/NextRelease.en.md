# Building and updating Next on Apple Silicon

[中文](NextRelease.md) · [Window build](../../ports/macos/next-display/README.md) · [Update archive](RELEASE.md)

This procedure produces a local `custom-next` package with a patched Goldfish engine, NextDisplay, Manager, ModAVDExtras and optional ModAVDHostIME. The default uses ad-hoc signatures and has no notarization. Verify the signatures and macOS prompts on a clean machine. Public distribution also requires a license review, Developer ID, hardened runtime and notarization. Keep local trust records, signing keys, SDK license receipts, instances and Android accounts out of the archive.

## 1. Prepare the engine

Start in the repository root with Python 3.11 or later, an Apple Silicon macOS SDK, Git and the pinned Bazel binary. Use separate paths without spaces for the AOSP checkout `SRC`, build cache `WORK` and output parent `OUT`. Set `BAZEL` to a trusted bazel-9.3.3-darwin-arm64 executable. Use three-part package and engine versions for `VERSION` and `BUILD`. The engine version cannot exceed the package version.

```sh
python3 -B -I ports/macos/next_build.py fetch --source "$SRC" --jobs 2
python3 -B -I ports/macos/next_build.py check --source "$SRC"
python3 -B -I ports/macos/next_build.py build --source "$SRC" --work "$WORK" \
  --bazel "$BAZEL" --build "$BUILD" --output "$OUT/engine-next" --jobs 2
```

`fetch` downloads pinned commits into a dedicated checkout. Bazel may need additional downloads at build time. The checks cover the AOSP manifest, Darwin prebuilts, Goldfish patch order, the gfxstream decoder backport and the final source trees. The build overlays the netsim protocol file in the work directory. Tests alone use a shorter shared-memory name to fit the Darwin limit. Five test targets cover shared memory, video sharing, input and the console. Staging grants the hypervisor entitlement only to arm64 QEMU, verifies signatures and writes an engine receipt.

## 2. Assemble the programs

Set `MANAGER` to a clean checkout and `REV` to its reviewed full commit. Build NextDisplay.app as described in the window documentation and set `DISPLAY` to its path. Build ModAVDExtras API v5 with CMake and set `EXTRAS_LIB` to a staging copy of the arm64 library. Point `EXTRAS_SRC` and `IME_SRC` at their source trees and `IME` at your signed HostIME APK. Preserve your Android signing key for future upgrades.

```sh
python3 -B -I ports/macos/manager/build.py build --source "$MANAGER" --revision "$REV" \
  --version "$VERSION" --build "$BUILD" --ime-apk "$IME" --output "$OUT/manager"
codesign --force --sign - --timestamp=none --identifier org.modavd.extras "$EXTRAS_LIB"
python3 -B -I ports/macos/next_package.py assemble --output "$OUT/ModAVD" \
  --version "$VERSION" --build "$BUILD" --manager "$OUT/manager" \
  --manager-source "$MANAGER" --manager-revision "$REV" --engine "$OUT/engine-next" \
  --display "$DISPLAY" --extras "$EXTRAS_LIB" --extras-source "$EXTRAS_SRC" \
  --ime "$IME" --ime-source "$IME_SRC"
python3 -B -I ports/macos/next_package.py verify "$OUT/ModAVD"
python3 -B -I ports/macos/release.py --source "$OUT/ModAVD" \
  --output "$OUT/ModAVD-$VERSION-macos-arm64.zip"
```

Omit all three of `--ime-apk`, `--ime` and `--ime-source` for builds without HostIME. For an extracted standalone Manager component, also specify `--manager-tag` and check the frozen commit. The assembler requires a full test and vet receipt. It compares the Manager programs, notices and receipt with their hashes, verifies library identity and HostIME pins, and rejects links, unsafe modes and unexpected tools. Use the corresponding source revision when verifying the registration script.

## 3. Install and update

Check the archive against a trusted digest first. For a new workspace, supply licensed Google SDK tools 37.3.10 separately in `sdk/emulator`, alongside `sdk/engine-next`. Review the license before using `tools/modavd components fetch --engine next` to install platform tools and the Android 17 Google Play arm64-v8a image. Keep the personal workspace separate from distribution artifacts.

After verifying the origin of an ad-hoc build, run `python3 -B -I tools/register-next.py --root .` in the program directory. The CLI, both HTTP Manager entry points, NextDisplay and the library are registered for this exact installation. After a path or signature change, close all instances and windows, verify the new programs and repeat with `--replace`. Matching Developer ID builds use runtime team verification. For separate program and data directories, register the program directory and follow the window documentation for the workspace link.

Select the trusted workspace in FlutterUI. To test from the terminal use `tools/modavd start 0 --window --launch PACKAGE --wait`. To inspect the verified frame source run `tools/modavd --json list --extras`. Use frame sharing only when the custom engine, trusted library and active instance match. Keep exported MaaFramework connections private to this machine. Re-export after moving the workspace, replacing the slot or changing SDK tools.

Before updating, back up the workspace and close Manager, task runners and instances. In a compatible combined installation use `tools/modavd update prepare --package "$ZIP" --sha256 "$SHA"`, then `update install` with the same options. Verify `update status`, the engine build and instance inventory. Follow the release guide for `update recover` after an interrupted install. Only manifest-listed program units are replaced. Local SDK tools, platform tools, system images, configuration, logs and virtual disks stay in place. Maintain separate program installations independently to avoid installing programs into a data-only workspace.
