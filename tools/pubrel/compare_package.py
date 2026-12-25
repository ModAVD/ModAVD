"""Compare a package built again with the one that was published, file by file.

The ZIPs themselves always differ (time stamps), so the members are compared: path, size and SHA-256. The license
and source texts are written by the packaging tools and change with them, and next-source-lock.json may have got more
source files. These differences are listed and do not fail the comparison; every program file has to be the same.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "scripts")]
from package_inputs import MODAVD, fetch
import next_source_closure as next_sources
from release_tools import read_sums


MANIFEST = "modavd-manifest.json"
GENERATED = re.compile(r"(LICENSES|sdk/emulator)/NOTICE\.(txt|csv)|sdk/emulator/engine-next/notice\.md"
                       r"|ModAVD-[0-9.]+-sources/(SOURCES\.txt|next-source-lock\.json|SHA256SUMS\.txt|modavd-src\.tar\.xz)")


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


def registered_later(line):
    """A third-party source file that next-source-lock.json has only got since that release."""
    kind, name = line.split(None, 1)
    return kind == "extra" and re.fullmatch(r"ModAVD-[0-9.]+-sources/[^/]+", name) and name.rsplit("/", 1)[1] in next_sources.load_lock()["assets"]


def manifest_without_texts(path):
    """The package manifest minus the records of the generated texts, or None for the source bundle."""
    with zipfile.ZipFile(path) as z:
        if MANIFEST not in z.namelist():
            return None
        data = json.loads(z.read(MANIFEST))
    data["files"] = {n: r for n, r in data["files"].items() if not GENERATED.fullmatch(n)}
    return data


def compare(built, published):
    """(failures, differences of generated texts only)"""
    old, new = members(published), members(built)
    lines = differences(new, old)
    texts = [x for x in lines if x.startswith("different") and GENERATED.fullmatch(x.split(None, 1)[1])]
    if f"different  {MANIFEST}" in lines and manifest_without_texts(built) == manifest_without_texts(published):
        texts.append(f"different  {MANIFEST}")
    texts += [x for x in lines if registered_later(x)]
    return [x for x in lines if x not in texts], texts, len(old)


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
            failures, texts, count = compare(args.built / name, published)
            failed |= bool(failures)
            print(f"{name}: {count} files, {len(failures)} unexpected differences, {len(texts)} in generated texts")
            print("".join(f"  {line}\n" for line in failures), end="")
            print("".join(f"  {line}  (generated text)\n" for line in texts), end="", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
