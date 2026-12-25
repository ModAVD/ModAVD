"""Compare a package built again with the one that was published, file by file.

The ZIPs themselves always differ (time stamps), so the members are compared: path, size and SHA-256.
"""
import argparse
import hashlib
from pathlib import Path
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "scripts")]
from package_inputs import MODAVD, fetch
from release_tools import read_sums


def members(path):
    found = {}
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            if info.filename in found:
                raise ValueError(f"{path.name}: {info.filename} is in the ZIP twice")
            with z.open(info) as stream:
                found[info.filename] = (info.file_size, hashlib.file_digest(stream, "sha256").hexdigest())
    if not found:
        raise ValueError(f"{path.name}: no files")
    return found


def differences(built, published):
    lines = [f"missing    {n}" for n in sorted(published.keys() - built.keys())]
    lines += [f"extra      {n}" for n in sorted(built.keys() - published.keys())]
    lines += [f"different  {n}" for n in sorted(built.keys() & published.keys()) if built[n] != published[n]]
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True)
    parser.add_argument("--built", required=True, type=Path, help="release.ps1 output folder")
    parser.add_argument("--sums", required=True, type=Path, help="release/<version>.SHA256SUMS.txt of the published release")
    args = parser.parse_args()
    failed = False
    with tempfile.TemporaryDirectory() as folder:
        for name, digest in read_sums(args.sums).items():
            published = Path(folder) / name
            fetch(f"{MODAVD}/releases/download/v{args.version}/{name}", published, digest)
            old, new = members(published), members(args.built / name)
            lines = differences(new, old)
            failed |= bool(lines)
            print(f"{name}: " + (f"{len(lines)} of {len(old)} files differ" if lines else f"all {len(old)} files are identical"))
            print("".join(f"  {line}\n" for line in lines), end="", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
