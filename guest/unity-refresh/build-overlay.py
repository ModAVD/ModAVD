"""Build an optional additive KernelSU developer module; never install it."""
from __future__ import annotations
import argparse
import hashlib
from pathlib import Path
import zipfile

HERE = Path(__file__).resolve().parent
LIB = "libmodavd_unity_refresh.modavdunity.so"
PUBLIC = "public.libraries-modavdunity.txt"
ABIS = ("x86_64", "arm64-v8a")


def build(payload: Path, abi: str, output: Path):
    if abi not in ABIS:
        raise ValueError("Unsupported guest ABI")
    # The build's exact source-pinned artifact is the only accepted payload.
    pin = {name: digest for digest, name in
           (line.split() for line in (HERE / "payload.SHA256SUMS.txt").read_text().splitlines())}
    name = f"{abi}/{LIB}"
    data = (payload / abi / LIB).read_bytes()
    if hashlib.sha256(data).hexdigest() != pin[name]:
        raise ValueError("Payload SHA-256 mismatch")
    public = (HERE / PUBLIC).read_bytes()
    if public != (LIB + "\n").encode():
        raise ValueError("Public namespace list mismatch")
    output = output.resolve()
    if output.is_relative_to(HERE.parents[1]):
        raise ValueError("Keep binary output outside source checkout")
    props = (
        "id=modavd-unity-refresh\n"
        "name=ModAVD Unity refresh developer library\n"
        "version=1\nversionCode=1\nauthor=ModAVD\n"
        "description=Optional native public library only; no automatic app attachment\n"
    )
    # KernelSU's normal install customization can reject a collision or wrong
    # architecture. No mounting script, policy change, or executable service.
    guard = (
        '#!/system/bin/sh\n'
        f'[ "$(getprop ro.product.cpu.abi)" = "{abi}" ] || abort "Unsupported guest ABI"\n'
        f'[ ! -e /system/lib64/{LIB} ] || abort "Library already exists; uninstall previous overlay first"\n'
        f'[ ! -e /system/etc/{PUBLIC} ] || abort "Public list exists; no file will be overwritten"\n'
        'set_perm "$MODPATH/system/lib64/' + LIB + '" 0 0 0644\n'
        'set_perm "$MODPATH/system/etc/' + PUBLIC + '" 0 0 0644\n'
    )
    # Deterministic archive metadata, fixed mode and filenames; no user path.
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as z:
        for path, content, mode in (
            ("module.prop", props.encode(), 0o644),
            ("LICENSE", (HERE / "LICENSE").read_bytes(), 0o644),
            ("NOTICE", (HERE / "NOTICE").read_bytes(), 0o644),
            ("customize.sh", guard.encode(), 0o644),
            (f"system/lib64/{LIB}", data, 0o644),
            (f"system/etc/{PUBLIC}", public, 0o644),
        ):
            info = zipfile.ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (0o100000 | mode) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, content)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--payload", type=Path, required=True, help="Directory containing ABI subfolders")
    p.add_argument("--abi", choices=ABIS, required=True)
    p.add_argument("--output", type=Path, required=True, help="New ZIP outside the checkout")
    a = p.parse_args()
    build(a.payload, a.abi, a.output)


if __name__ == "__main__":
    main()
