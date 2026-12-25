#!/usr/bin/env bash
set -euo pipefail
if [ "$#" != 4 ]; then echo "usage: $0 /absolute/aosp-root /absolute/output-dir /absolute/pinned-build-tools /absolute/source-overlay" >&2; exit 2; fi
root="$(realpath "$1")"
output="$(realpath -m "$2")"
tools="$(realpath "$3")"
overlay="$(realpath "$4")"
here="$(cd "$(dirname "$0")" && pwd)"
target=sdk_phone64_x86_64-cp2a-userdebug
test "$(git -C "$tools" rev-parse HEAD)" = 631dc9b3fae1a55bff2aa9f67bc546a09c3365fc
base_lock="$here/guest-hal-aosp-lock.json"
companion_lock="$here/guest-companion-aosp-lock.json"
mesa="$root/external/mesa3d"
test "$(git -C "$mesa" rev-parse HEAD)" = 875160ed32cc5bc32777fa04870a0a57ed38c987
apply_patch() {
    local project="$1" file="$2" checksum="$3"
    test "$(sha256sum "$here/$file" | cut -d' ' -f1)" = "$checksum"
    git -C "$root/$project" apply --check "$here/$file"
    git -C "$root/$project" apply "$here/$file"
}
apply_patch external/mesa3d mesa-owned-qa-tag-forward-v1.patch 84c058f2ad2f800dfb5fe51638b80bfbdf3bdfe22dd9d6ba47cd9ec79dbc4ed1
apply_patch external/mesa3d mesa-android17-production-render-input-command-v2.patch 03cd41691d8c319722b90e808213bcb3dd0f17e679bb122a4ddeeb511f11ea8d
apply_patch frameworks/native android17-surfaceflinger-present-broker-v2.patch 85c92b04a52459f332fb5068c4d27ce1666ac4824b17c8d69653512bf8aa0d37
apply_patch device/generic/goldfish android17-goldfish-present-broker-v2.patch 89403ef30864c03075117dc737e21f16e83e6ada93aca250e6876252dac669d5
apply_patch hardware/google/gfxstream android17-gfxstream-rc-mpr2-bind.patch 67cab83bef77319166ed035e7f04659bbe0a07febece24c3ba665805fb1508e4
git -C "$mesa" diff --check
cd "$root"
export ALLOW_MISSING_DEPENDENCIES=true
export SOONG_ONLY=true
export SOONG_NINJA=ninja
# Native and policy targets do not require Java or boot-image dexpreopt.
export WITH_DEXPREOPT=false
export BUILD_USERNAME=modavd-companions
export BUILD_HOSTNAME=github-actions
set +u
source build/envsetup.sh
configured=false
for pass in 1 2 3; do
    lunch_log="$root/out/guest-companion-product-$pass.log"
    mkdir -p "$(dirname "$lunch_log")"
    if lunch "$target" >"$lunch_log" 2>&1; then
        cat "$lunch_log"
        configured=true
        break
    fi
    cat "$lunch_log" >&2
    missing_makefiles="$root/out/guest-companion-product-missing.txt"
    python3 - "$lunch_log" "$missing_makefiles" <<'PYPRODUCT'
import pathlib,re,sys
log,out=map(pathlib.Path,sys.argv[1:])
paths=set(re.findall(r"error:\s+([A-Za-z0-9_./-]+\.mk) does not exist",log.read_text()))
out.write_text("".join(x+"\n" for x in sorted(paths)))
PYPRODUCT
    if [[ ! -s "$missing_makefiles" || "$pass" == 3 ]]; then exit 1; fi
    python3 "$here/fetch-guest-companion-aosp.py" --top "$root" --overlay "$overlay" --build-tools "$tools" product --missing "$missing_makefiles"
done
test "$configured" = true
set -u
test "$(get_build_var TARGET_PRODUCT)" = sdk_phone64_x86_64
test "$(get_build_var TARGET_BUILD_VARIANT)" = userdebug
test "$(get_build_var TARGET_ARCH)" = x86_64
test "$(get_build_var PLATFORM_SDK_VERSION)" = 37
test "$(get_build_var BOARD_API_LEVEL)" = 202604
test "$(get_build_var TARGET_COPY_OUT_VENDOR)" = vendor
test "$(get_build_var WITH_DEXPREOPT)" = false
# The selected native modules do not depend on serialservice.
if [[ -f frameworks/native/services/serialservice/Android.bp ]] &&
   ! grep -Fq 'name: "trendy_team_webapps_cros_android"' build/make/teams/Android.bp; then
    omitted="$root/frameworks/native/services/serialservice/Android.bp"
    test "$(sha256sum "$omitted" | cut -d' ' -f1)" = "9f1f577d4c747e85e765d43c72ff8bfa25ec6d21c951e6d19e3d62b4ca583f30"
    excluded="$root/out/modavd-companion-excluded/serialservice.Android.bp"
    mkdir -p "$(dirname "$excluded")"
    test ! -e "$excluded"
    mv "$omitted" "$excluded"
    trap 'mv "$excluded" "$omitted"' EXIT
fi
product_out="$(get_build_var PRODUCT_OUT)"
product="$(get_build_var TARGET_PRODUCT)"
graph="$root/out/combined-$product.ninja"
ninja="$root/prebuilts/build-tools/linux-x86/bin/ninja"
sf="$product_out/system/bin/surfaceflinger"
hwc="$product_out/vendor/bin/hw/android.hardware.graphics.composer3-service.ranchu"
hal="$product_out/vendor/lib64/hw/vulkan.ranchu.so"
host_bindgen="$(get_build_var HOST_OUT)/bin/bindgen"
# Soong resolves the host bindgen executable as a selected module, not a
# source-tree leaf. Include its real build rule in the native graph.
targets=("$sf" "$hwc" "$hal" "$host_bindgen" selinux_policy precompiled_sepolicy)
missing="$root/out/guest-companion-missing-modules.txt"
resolved=false
for pass in 1 2 3 4 5 6 7 8; do
    graph_log="$root/out/guest-companion-graph-$pass.log"
    if ! m -j4 --skip-ninja bindgen surfaceflinger android.hardware.graphics.composer3-service.ranchu vulkan.ranchu selinux_policy precompiled_sepolicy 2>&1 | tee "$graph_log"; then
        # Resolve only explicit missing-module errors; preserve other graph failures.
        missing_bp="$root/out/guest-companion-missing-blueprints.txt"
        python3 - "$graph_log" "$missing" "$missing_bp" <<'PYGRAPH'
import pathlib,re,sys
log,out,bp=map(pathlib.Path,sys.argv[1:])
text=log.read_text()
names=set(re.findall(r'depends on undefined module "([^"]+)"',text))
paths=set(re.findall(r'"([^"\n]+\.bp)": not found',text))
out.write_text("".join(n+"\n" for n in sorted(names)))
bp.write_text("".join(n+"\n" for n in sorted(paths)))
PYGRAPH
        if [[ "$pass" == 8 || ( ! -s "$missing" && ! -s "$missing_bp" ) ]]; then exit 1; fi
        if [[ -s "$missing_bp" ]]; then
            python3 "$here/fetch-guest-companion-aosp.py" --top "$root" --overlay "$overlay" --build-tools "$tools" blueprint --missing "$missing_bp"
        fi
        if [[ -s "$missing" ]]; then
            python3 "$here/fetch-guest-companion-aosp.py" --top "$root" --overlay "$overlay" --build-tools "$tools" resolve --missing "$missing"
            python3 "$here/fetch-guest-companion-aosp.py" --top "$root" --overlay "$overlay" --build-tools "$tools" blueprint
        fi
        continue
    fi
    python3 - "$ninja" "$graph" "$missing" "${targets[@]}" <<'PY'
import ctypes,os,pathlib,re,subprocess,sys
ninja, graph, missing, *targets=sys.argv[1:]
names=set()
bindgen_toolchains=set()
# These unconditional production rustlibs are taken from the pinned Android.bp
# of the selected aconfig tools and native Rust dependencies. Do not invent
# missing modules from crate names: retain the actual module names, including
# the log/serde variants, and ignore unrelated tests/benchmark dependencies.
required_externs={
    "build/make/tools/aconfig/convert_finalized_flags/src/main.rs": (
        ("anyhow","libanyhow"),("clap","libclap"),("itertools","libitertools"),
        ("protobuf","libprotobuf"),("serde","libserde"),("serde_json","libserde_json"),
        ("tinytemplate","libtinytemplate"),("convert_finalized_flags","libconvert_finalized_flags")),
    "build/make/tools/aconfig/aconfig/src/main.rs": (
        ("aconfig_protos","libaconfig_protos"),("anyhow","libanyhow"),
        ("clap","libclap"),("itertools","libitertools"),("lazy_static","liblazy_static"),
        ("protobuf","libprotobuf"),("serde","libserde"),("serde_json","libserde_json"),
        ("tinytemplate","libtinytemplate"),("convert_finalized_flags","libconvert_finalized_flags"),
        ("walkdir","libwalkdir")),
    "external/rust/android-crates-io/crates/bindgen/lib.rs": (
        ("annotate_snippets","libannotate_snippets"),("bitflags","libbitflags"),("cexpr","libcexpr"),
        ("clang_sys","libclang_sys"),("clap","libclap"),("clap_complete","libclap_complete"),
        ("itertools","libitertools"),("proc_macro2","libproc_macro2"),("quote","libquote"),
        ("regex","libregex"),("rustc_hash","librustc_hash"),("shlex","libshlex"),("syn","libsyn")),
    "external/rust/android-crates-io/crates/bindgen-cli/main.rs": (
        ("bindgen","libbindgen"),("env_logger","libenv_logger"),("log","liblog_rust"),
        ("proc_macro2","libproc_macro2"),("shlex","libshlex")),
    "external/rust/android-crates-io/crates/walkdir/src/lib.rs": (("same_file","libsame_file"),),
    "external/rust/android-crates-io/crates/annotate-snippets/src/lib.rs": (
        ("anstyle","libanstyle"),("unicode_width","libunicode_width")),
    "external/rust/android-crates-io/crates/clap_complete/src/lib.rs": (("clap","libclap"),),
    "external/rust/android-crates-io/crates/nom/src/lib.rs": (
        ("memchr","libmemchr"),("minimal_lexical","libminimal_lexical")),
    "external/rust/android-crates-io/crates/android_logger/src/lib.rs": (
        ("env_filter","libenv_filter"),("log","liblog_rust")),
    "external/rust/android-crates-io/crates/env_filter/src/lib.rs": (
        ("log","liblog_rust"),("regex","libregex")),
    "external/rust/android-crates-io/crates/serde_json/src/lib.rs": (
        ("itoa","libitoa"),("memchr","libmemchr"),("ryu","libryu"),("serde_core","libserde_core")),
    "external/rust/android-crates-io/crates/tinytemplate/src/lib.rs": (
        ("serde","libserde"),("serde_json","libserde_json")),
    "external/rust/cxx/gen/cmd/src/main.rs": (
        ("clap","libclap"),("codespan_reporting","libcodespan_reporting"),
        ("proc_macro2","libproc_macro2"),("quote","libquote"),("syn","libsyn"),("indexmap","libindexmap")),
    "external/rust/cxx/gen/lib/src/lib.rs": (
        ("codespan_reporting","libcodespan_reporting"),("proc_macro2","libproc_macro2"),
        ("quote","libquote"),("syn","libsyn"),("indexmap","libindexmap")),
    "external/rust/cxx/macro/src/lib.rs": (
        ("proc_macro2","libproc_macro2"),("quote","libquote"),("syn","libsyn"),
        ("indexmap","libindexmap"),("rustversion","librustversion")),
    "external/rust/cxx/src/lib.rs": (
        ("anyhow","libanyhow"),("thiserror","libthiserror"),("foldhash","libfoldhash"),
        ("cxxbridge_macro","libcxxbridge_macro")),
    "external/rust/android-crates-io/crates/codespan-reporting/src/lib.rs": (
        ("termcolor","libtermcolor"),("unicode_width","libunicode_width")),
    "external/rust/crabbyavif/src/lib.rs": (
        ("libc","liblibc"),("libyuv_sys","liblibyuv_sys"),("log","liblog_rust"),
        ("logger","liblogger"),("ndk_sys","libndk_sys"),("rustutils","librustutils")),
    "system/librustutils/rustutils/src/lib.rs": (
        ("libc","liblibc"),("log","liblog_rust"),("nix","libnix"),("thiserror","libthiserror")),
    "external/rust/android-crates-io/crates/nix/src/lib.rs": (
        ("bitflags","libbitflags"),("cfg_if","libcfg_if"),("libc","liblibc"),("memoffset","libmemoffset")),
    "system/logging/rust/src/lib.rs": (
        ("env_filter","libenv_filter"),("env_logger","libenv_logger"),("log","liblog_rust")),
}
# Dependencies declared only in the Android target block of the same pinned
# production Android.bp. Do not require these in Linux host variants.
android_externs={
    "system/librustutils/rustutils/src/lib.rs": (
        ("bionic_bindgen","libbionic_bindgen"),("cutils_bindgen","libcutils_bindgen"),
        ("system_properties_bindgen","libsystem_properties_bindgen_sys")),
    "system/logging/rust/src/lib.rs": (("android_logger","libandroid_logger"),),
    "external/rust/android-crates-io/crates/android_logger/src/lib.rs": (("android_log_sys","libandroid_log_sys"),),
}
def bindgen_paths(command):
    # The pinned Soong rust/bindgen.go deliberately uses a different Clang
    # revision than cc/config. Check the generated rule, not a guessed alias.
    clang=re.search(r"(?:^|\s)CLANG_PATH=([^\s]+)",command)
    library=re.search(r"(?:^|\s)LIBCLANG_PATH=([^\s]+)",command)
    if not clang and not library:
        return None
    if not clang or not library:
        raise SystemExit("Incomplete selected bindgen toolchain environment")
    return clang[1],library[1]

def verify_bindgen_toolchain(clang_rel,lib_rel):
    expected=pathlib.Path("prebuilts/clang/host/linux-x86/clang-r584948")
    if pathlib.Path(clang_rel)!=expected/"bin/clang" or pathlib.Path(lib_rel)!=expected/"lib":
        raise SystemExit(f"Selected bindgen toolchain is not the pinned r584948 runtime: {clang_rel} / {lib_rel}")
    base=expected.resolve(strict=True)
    clang=(base/"bin/clang").resolve(strict=True)
    library=(base/"lib/libclang.so").resolve(strict=True)
    if not clang.is_file() or not os.access(clang,os.X_OK) or not library.is_file():
        raise SystemExit("Pinned bindgen Clang executable or libclang.so is missing")
    version=subprocess.check_output([str(clang),"--version"],text=True,timeout=20)
    if "based on r584948)" not in version:
        raise SystemExit("Unexpected bindgen Clang revision: "+version)
    resource=pathlib.Path(subprocess.check_output([str(clang),"-print-resource-dir"],text=True,timeout=20).strip()).resolve(strict=True)
    if resource!=base/"lib/clang/22" or not (resource/"include").is_dir():
        raise SystemExit("Unexpected or missing pinned bindgen Clang resource directory")
    for name in ("stddef.h","stdint.h","stdarg.h"):
        if not (resource/"include"/name).is_file():
            raise SystemExit(f"Missing pinned bindgen Clang resource header: {name}")
    # The exact r584948 clang-22 and libclang.so ELF DT_NEEDED closure uses
    # standard host glibc, libgcc and zlib only (no libLLVM shared library).
    for elf in (base/"bin/clang-22",library):
        deps=subprocess.check_output(["ldd",str(elf)],text=True,timeout=20)
        if "not found" in deps:
            raise SystemExit(f"Unresolved pinned bindgen runtime dependencies: {elf}\n{deps}")
    class CXString(ctypes.Structure):
        _fields_=[("data",ctypes.c_void_p),("private_flags",ctypes.c_uint)]
    lib=ctypes.CDLL(str(library))
    lib.clang_getClangVersion.restype=CXString
    lib.clang_getCString.argtypes=[CXString]
    lib.clang_getCString.restype=ctypes.c_char_p
    lib.clang_disposeString.argtypes=[CXString]
    value=lib.clang_getClangVersion()
    try:
        lib_version=lib.clang_getCString(value).decode()
        if "based on r584948)" not in lib_version:
            raise SystemExit("Unexpected loaded libclang revision: "+lib_version)
    finally:
        lib.clang_disposeString(value)
    subprocess.run([str(clang),"-x","c","-target","x86_64-linux-android","-ffreestanding",
                    "-fsyntax-only","-"],input="#include <stddef.h>\n#include <stdint.h>\n#include <stdarg.h>\n",
                   text=True,check=True,timeout=20)
    print(f"Selected bindgen runtime PASS: {clang_rel}, {lib_rel}, {lib_version}",flush=True)

with subprocess.Popen([ninja,"-f",graph,"-t","commands",*targets],stdout=subprocess.PIPE,text=True) as proc:
    for command in proc.stdout:
        pair=bindgen_paths(command)
        if pair is not None:
            bindgen_toolchains.add(pair)
        # ALLOW_MISSING_DEPENDENCIES may omit a Rust --extern entirely instead
        # of emitting a synthetic missing-module command. Diagnose the actual
        # production command and resolve named modules through the pinned lock.
        if "rustc" in command:
            for source,required in required_externs.items():
                if source in command:
                    if re.search(r"--target(?:=|\s+)\S*linux-android",command):
                        required=required+android_externs.get(source,())
                    for crate,module in required:
                        if f"--extern {crate}=" not in command:
                            names.add(module)
                            print(f"Selected Rust source {source} missing declared --extern {crate}",file=sys.stderr)
        if "missing dependencies:" not in command or "&& false" not in command:
            continue
        match=re.search(r"missing dependencies:\s*(.*?)'\s*&& false",command)
        if not match:
            raise SystemExit("Cannot parse selected Soong missing-module rule: "+command)
        items=re.findall(r"(?://[A-Za-z0-9_@.+/-]+:)?[A-Za-z0-9_@.+:-]+",match[1])
        if "exactly_one_aconfig_declarations_required" in items:
            items.remove("exactly_one_aconfig_declarations_required")
            if not items:
                raise SystemExit("Aconfig declaration dependency is invalid: "+command)
        names.update(items)
        print(command.rstrip(),file=sys.stderr)
    if proc.wait():
        raise SystemExit("Cannot enumerate exact native and policy build targets")
if not names:
    # Explicitly check the pinned Soong default even if a final implicit goal
    # adds its bindgen rule later. Every actual selected rule must agree.
    bindgen_toolchains.add(("prebuilts/clang/host/linux-x86/clang-r584948/bin/clang",
                           "prebuilts/clang/host/linux-x86/clang-r584948/lib"))
    for clang,library in sorted(bindgen_toolchains):
        verify_bindgen_toolchain(clang,library)
pathlib.Path(missing).write_text("".join(x+"\n" for x in sorted(names)))
PY
    if [[ ! -s "$missing" ]]; then
        resolved=true
        break
    fi
    if [[ "$pass" == 8 ]]; then break; fi
    python3 "$here/fetch-guest-companion-aosp.py" --top "$root" --overlay "$overlay" --build-tools "$tools" resolve --missing "$missing"
    python3 "$here/fetch-guest-companion-aosp.py" --top "$root" --overlay "$overlay" --build-tools "$tools" blueprint
done
if [[ "$resolved" != true ]]; then
    cat "$missing" >&2
    exit 1
fi
leaf_report="$root/out/guest-companion-missing-inputs.txt"
leaf_complete=false
for pass in 1 2 3; do
    rm -f "$leaf_report"
    if python3 "$tools/scripts/check_ninja_inputs.py" --top "$root" --ninja "$ninja" --file "$graph" --report "$leaf_report" "${targets[@]}"; then
        leaf_complete=true
        break
    fi
    if [[ "$pass" == 3 || ! -s "$leaf_report" ]]; then break; fi
    python3 "$here/fetch-guest-companion-aosp.py" --top "$root" --overlay "$overlay" --build-tools "$tools" leaf --missing "$leaf_report"
done
test "$leaf_complete" = true
# The product-configured Soong invocation can add implicit Ninja goals that
# are not present in a direct graph query of the individual output paths.
# Run the identical final m invocation in Ninja dry-run mode before any real
# compilation, and resolve only reported missing inputs from the pinned lock.
dry_complete=false
for pass in 1 2 3 4 5 6 7 8; do
    dry_log="$root/out/guest-companion-ninja-dry-run-$pass.log"
    if NINJA_ARGS=-n m -j4 "${targets[@]}" >"$dry_log" 2>&1; then
        tail -n 5 "$dry_log"
        dry_complete=true
        break
    fi
    tail -n 30 "$dry_log" >&2
    python3 - "$dry_log" "$leaf_report" <<'PYDRY'
import pathlib,re,sys
log,out=map(pathlib.Path,sys.argv[1:])
text=log.read_text()
paths=sorted(set(re.findall(r"ninja: '([^'\n]+)', needed by '[^'\n]+', missing and no known rule to make it",text)))
if not paths:
    out.write_text("")
else:
    out.write_text(f"Ninja dry-run reported {len(paths)} missing inputs\n"+"".join(f"missing input: {p}\n" for p in paths))
PYDRY
    if [[ "$pass" == 8 || ! -s "$leaf_report" ]]; then break; fi
    python3 "$here/fetch-guest-companion-aosp.py" --top "$root" --overlay "$overlay" --build-tools "$tools" leaf --missing "$leaf_report"
done
test "$dry_complete" = true
m -j4 "${targets[@]}"
test -s "$sf" && test -s "$hwc" && test -s "$hal"
test -x "$host_bindgen"
test -s "$product_out/vendor/etc/selinux/vendor_sepolicy.cil"
test -s "$product_out/vendor/etc/selinux/vendor_file_contexts"
grep -Fq vendor_modavd_sf_present_device "$product_out/vendor/etc/selinux/vendor_sepolicy.cil"
grep -Fq vendor_modavd_hwc_present_device "$product_out/vendor/etc/selinux/vendor_sepolicy.cil"
grep -Fq '/dev/vport0p28' "$product_out/vendor/etc/selinux/vendor_file_contexts"
grep -Fq '/dev/vport0p29' "$product_out/vendor/etc/selinux/vendor_file_contexts"
mkdir -p "$output"
python3 "$here/verify-guest-companion.py" "$product_out" "$output" "$root" "$here"
