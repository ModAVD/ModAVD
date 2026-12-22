# Independent Manager component for Apple Silicon

[简体中文](COMPONENT.md) | **English**

`M` is the Manager version; `B` is the emulator package version; `build` identifies the emulator core. A package can change either of the latter two values without modifying the Manager. `1.0.0`, `0.56.1` and `0.55.0` below are examples, not published versions.

## Rebuild the component

Use an Apple Silicon Mac, Python 3.11+, the macOS SDK, the exact Go toolchain declared in the Manager's `go.mod` and a deployment target of macOS 13. Use two separate checkouts: the clean Manager tag (including its local tag ref), and the main-repository builder at the exact commit pinned in that Manager revision's `scripts/macos-builder.sha`. The output must be new and outside both trees.

```sh
TAG=v1.0.0
M=1.0.0
REV=$(git -C "$MANAGER" rev-parse --verify "refs/tags/$TAG^{commit}")
python3 -B "$BUILDER/ports/macos/manager/build.py" \
  --component-tag "$TAG" --source "$MANAGER" --revision "$REV" \
  --output "$OUT/ModAVDManager-$M-macos-arm64.zip"
```

The builder checks the tag and checkout before injecting M into an archived **temporary source copy** with the Manager's `scripts/prepare_component_version.py`. It regenerates test resources in that snapshot, not in the tag checkout. It uses CGO for the native host, regenerates and checks the Linux guest proxies for `arm64-v8a` and `x86_64` in each host program, runs native Go tests and vet, and then signs. These guest ABIs do not make this a universal Mac build.

The ZIP contains only `ModAVD.app`, `tools/modavd`, `tools/modavd-manager`, `LICENSE`, `NOTICE`, `.modavd-manager-build.json` and `SHA256SUMS.json`. The schema 4 build receipt identifies the Manager tag, version, revision and tree, builder commit, protocol, platform, Go, checks, pre-signing hashes, guest hashes and signing status; it contains no package version or core build. Both plist versions are M. After extraction into a fresh directory the builder checks the file inventory, hashes, executable modes, thin ARM64 slices, deployment target, strict tool signatures, deep/strict bundle signature, and version/protocol replies. The standalone GUI and bundle executable are signed separately and need not be byte-for-byte identical.

Signing is **ad hoc for integrity only**: no Developer ID, notarization or Gatekeeper distribution claim. No signing key or credentials are required. The separate `release.py --distribution` whole-package checks are unchanged. See the [public distribution requirements](../../../docs/macos/RELEASE.md#public-distribution).

## Assemble a package from frozen inputs

Use the same `components.resolved.json` as Windows. Its `version` is B; its `components.manager` selects the exact repository, tag and commit to use for the Manager and SDK checker. The cache contains `manager/vM/ModAVDManager-M-macos-arm64.zip` and `manager/vM/SHA256SUMS.txt`. Even if no optional APK is included, the assembler checks this resolution, platform attachment, transport SHA-256, exact internal file inventory, source and signatures.

```sh
python3 -B "$BUILDER/ports/macos/package.py" assemble \
  --manager-component --components-dir "$OFFLINE_CACHE" \
  --manager-source "$MANAGER" --manager-revision "$REV" \
  --emulator "$CORE" --profile custom --core-receipt "$CORE_RECEIPT" \
  --runtime-root "$SDK_ROOT" --version 0.56.1 --build 0.55.0 --output "$OUT/ModAVD"
python3 -B "$BUILDER/ports/macos/package.py" verify --output "$OUT/ModAVD"
```

`--components-dir` is offline. To fill a cache online, use `--component-cache <dir> --resolved-components <frozen-file>` instead. Missing Mac attachment means no distribution for that platform at this M. There is no implicit latest/older tag or Windows fallback. `--manager <directory>` remains a separate input for legacy schema 3: its original B, core build, plist and Manager source must still match.

The assembled package records M in `components.manager.version` and keeps the frozen attachment identity and original checksums under `provenance/`. B and the core build belong to the emulator package, which does not re-sign or rewrite the app. A Mac updater consumes only `ModAVD-B-macos-arm64.zip`. The independent Manager ZIP is not an update and contains no emulator, SDK, image or user data.

## Read-only rehearsal

`python3 -B ports/macos/tests/test_manager_component.py -v` runs the portable contract tests. On Apple Silicon, `python3 -B ports/macos/tests/smoke.py --component --manager-source "$MANAGER" --gomodcache "$GOMODCACHE" --work-parent "$TMPDIR"` builds a **synthetic local tag**: SDK fixtures are pinned in a private temporary repo, and a test-only version-preparation fixture is added only if the pinned old source predates the shared script. The real packaging entry point builds one signed ZIP and installs the identical application and tools into two package versions. The smoke also exercises schema 3, rejects altered inputs, and checks that the native updater rejects the Manager ZIP. PR artifacts named `preview-…` and their hash report are not release inputs.
