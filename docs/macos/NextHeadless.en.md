# Headless Next test package for Apple silicon

[Simplified Chinese](NextHeadless.md) | **English**

Use this entry point for isolated local N2/N3 tests. It requires Apple silicon, HVF, a macOS SDK, Go 1.26.5, Python 3.11+ and a local volume that preserves extended attributes. Allow space for staging and guest disks and keep at least 20 GiB free after assembly. Do not upload or redistribute the test root, archives, receipts or guest data.

## Prepare inputs and review the licenses

Run from the Core repository root. Set the following variables to absolute paths.

- `MANAGER` points to a clean, matching Manager checkout at a verified commit.
- `ARCHIVES` contains the [four original ZIP files](../../ports/macos/next-headless.json) named after the last segment of each URL. The standard SDK 37.3.10 supplies tools. N11 37.1.11 runs the guest. The other two inputs are platform-tools 37.0.1 and the Android 17 Google Play ARM64 r08 image.
- `CATALOGS` contains the [SDK catalog](https://dl.google.com/android/repository/repository2-3.xml) and the [Play system image catalog](https://dl.google.com/android/repository/sys-img/google_apis_playstore/sys-img2-3.xml), saved as `sdk.xml` and `play.xml`. The assembler checks each package, channel, revision and license reference. N11 requires the exact preview revision. The stable emulator tools, platform-tools and system image entries may advance. Omitted minor and micro fields default to zero. Catalogs supply license text only. Remote archive metadata is discarded. Assembly still requires the four local ZIPs above at their pinned sizes. All four ZIPs and three license texts must match their [pinned SHA-256 hashes](../../ports/macos/next-headless.json). Only the verified license texts reach the local Manager. Keep verified catalogs in case required entries disappear, conflict or change license.

~~~sh
umask 077
STAGE=$(mktemp -d)
POOL="/private/tmp/modavd-next-$(id -u)"
mkdir -p -m 700 "$POOL"
# Reuse POOL and choose a new child name for each root.
R="$POOL/a"
CGO_ENABLED=1 go -C "$MANAGER" build -trimpath -o "$STAGE/modavd" .
CGO_ENABLED=1 go -C "$MANAGER" build -trimpath -o "$STAGE/macossdk" ./internal/tools/macossdk
python3 -B -I ports/macos/next_headless.py licenses --catalogs "$CATALOGS"
python3 -B -I ports/macos/next_headless.py plan > "$STAGE/accepted.json"
~~~

The `licenses` command extracts and verifies the full android-sdk-license, android-sdk-preview-license and android-sdk-arm-dbt-license texts from the local catalogs. The `plan` command emits a blank template. Review the package, revision, URL, hashes, license and scope on every row. Only after explicitly accepting the terms, fill in the actual `confirmed_at_utc` for each row using ISO 8601 UTC with a trailing `Z`. Keep mode 0600. Stop if consent is missing or the intended use exceeds the local test scope. An N0a receipt alone does not authorize assembly.

## Assemble and verify

~~~sh
python3 -B -I ports/macos/next_headless.py assemble \
  --output "$R" --archives "$ARCHIVES" --catalogs "$CATALOGS" \
  --manager "$STAGE/modavd" --sdk-tool "$STAGE/macossdk" --accepted "$STAGE/accepted.json"
python3 -B -I ports/macos/next_headless.py verify \
  --output "$R" --sdk-tool "$STAGE/macossdk" --accepted "$STAGE/accepted.json"
~~~

The assembler verifies private copies before extracting with `ditto`. Keep `sdk/emulator` and `sdk/engine-next` as siblings to preserve Google's resource signatures. The assembler checks Mach-O files, arm64 support, HVF entitlements and signature attributes. Once consent is verified, Manager installs adb and P37 from verified local archives. The sandbox allows outbound connections only to a loopback port serving two verified license manifests. A second fetch with explicit Next selection must skip both components. The **8/8/7/7** comparison includes a separate SDK Manager installation. Assembly checks catalog revision 8, pins the ZIP (including revision 7 properties) by SHA-256 and checks installed revision 7 directly. The raw ZIP lacks package.xml. Manager verifies that file only when present.

Use one private `POOL` per user. Give each new test root a fresh name directly below it, such as `R="$POOL/b"`. Under a directory lock, the assembler checks other allocations and probes 100 TCP ports one at a time on IPv4 and available IPv6. Other programs can still take a port before launch. To choose a base, pass `--port-base` with a multiple of 100 from 21000 through 49000. An occupied block fails. Index 5 is reserved. Existing assignments stay fixed. The inventory covers `tools`, `sdk`, `licenses` and signature attributes. It excludes keys, logs and guest data. Keep the private receipt for verification.

## Run the headless test

~~~sh
next_test_manager() {
  env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin LANG=en_US.UTF-8 \
    HOME="$R/home" CFFIXED_USER_HOME="$R/home" TMPDIR="$R/tmp/" \
    "$R/tools/modavd" --root "$R" --json "$@"
}
next_test_manager check
next_test_manager components status --engine next
next_test_manager create --index 0 --cpu 4 --memory 4G --data-gb 16 --resolution 720 --timeout 300
next_test_manager start 0 --headless --timeout 240
next_test_manager status 0
next_test_manager stop 0
~~~

Check every result. Creation selects Next both by default and with `--engine next`. It performs a headless initialization, syncs and stops. After a start timeout, check status and run `start` on the same root to adopt the boot. Expect `synced=true` and `method=emu_kill` on stop. Leave unresolved reservations and locks in place. Never force termination. Run `verify` again once the guest is offline.

Guest operation can involve external services. The test root disables boot counting and the launcher disables metrics and crash reporting. For manual checks use the `scriptAdbServerPort` from this root's `mas-avd.json` and a verified serial. Pass `-P` and `-s` explicitly. Avoid port 5037. Both private services can outlive a guest. Confirm their ownership and check for active clients and guests before retiring the directory. See the [hardware test record](ModAVD-macOS-Next-Checks.md#manager-headless).
