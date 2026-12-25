"""Compare a package built again with the one that was published, file by file.

The ZIPs themselves always differ (time stamps), so the members are compared: path, size and SHA-256. The archive of
ModAVD's own sources is compared by its members too. The license and source texts are written by the packaging tools and
change with them, and so does next-source-lock.json, a copy of their configuration. Their differences are listed and do
not fail the comparison; every program and source file has to be the same, those named in the lock included. A source file
that the lock has only got since that release is listed as well.

Up to 0.59.0 a release had one package, with the community interfaces in it and in its manifest. It is compared with the
full package built now: there the manifest does not list them and their notices are a file of their own. That difference
in form is expected; the community files themselves are compared like all others.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import tarfile
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "scripts")]
import next_source_closure as next_sources
from package_inputs import MODAVD, fetch
from release_records import release_files, release_packages
from release_tools import COMMUNITY_NOTICE, OWN_SOURCES_NAME, read_sums


MANIFEST = "modavd-manifest.json"
GENERATED = re.compile(r"(LICENSES|sdk/emulator)/NOTICE\.(txt|csv)|LICENSES/ModAVD-community-NOTICE\.txt|sdk/emulator/engine-next/notice\.md"
                       r"|ModAVD-[0-9.]+-sources/(SOURCES\.txt|SHA256SUMS\.txt|next-source-lock\.json|modavd-src\.tar\.xz/modavd-src/NOTICE)")


def archive_members(name, stream):
    """{<name>/<member>: (size, SHA-256)} of the files in a tar.xz, for a link what it points to"""
    found = {}
    with tarfile.open(fileobj=stream, mode="r|xz") as tar:
        for info in tar:
            if info.isdir():
                continue
            path = f"{name}/{info.name}"
            if path in found:
                raise ValueError(f"{path} is in the archive twice")
            found[path] = ((info.size, hashlib.file_digest(tar.extractfile(info), "sha256").hexdigest()) if info.isfile()
                           else (info.type, info.linkname))
    if not found:
        raise ValueError(f"{name}: no files")
    return found


def members(path):
    found = {}
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            if info.filename in found:
                raise ValueError(f"{path.name}: {info.filename} is in the ZIP twice")
            with z.open(info) as stream:
                if info.filename.endswith("/" + OWN_SOURCES_NAME):
                    found.update(archive_members(info.filename, stream))
                    continue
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


def without_community(manifest, shipped):
    """A single package's manifest as the standard package has it: minus the two community interfaces, which have to be
    registered with the bytes that package has (`shipped`: its members)."""
    for name in ("community_nuxtui", "community_flutter"):
        for rel, record in manifest["components"].pop(name)["files"].items():
            if manifest["files"].pop(rel) != record or (record["size"], record["sha256"]) != shipped[rel]:
                raise ValueError(f"{MANIFEST}: {rel} is not registered as shipped")
    return manifest


def compare(built, published, single=False):
    """(failures, expected differences, files); `single`: `published` is the only package of a release up to 0.59.0"""
    old, new = members(published), members(built)
    lines = differences(new, old)
    texts = [x for x in lines if x.startswith("different") and GENERATED.fullmatch(x.split(None, 1)[1])]
    if single:
        texts += [x for x in lines if x == f"extra      {COMMUNITY_NOTICE}"]
    if f"different  {MANIFEST}" in lines:
        before = manifest_without_texts(published)
        if manifest_without_texts(built) == (without_community(before, old) if single else before):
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
        sums = read_sums(args.sums)
        standard, full = (p["file"] for p in release_packages(args.version))
        windows = release_files(args.version, release_packages(args.version))
        # Packages of other platforms are not made here, so there is nothing to compare them with.
        for name, digest in ((n, d) for n, d in sums.items() if n in windows):
            published = Path(folder) / name
            fetch(f"{MODAVD}/releases/download/v{args.version}/{name}", published, digest)
            single = name == standard and full not in sums
            failures, texts, count = compare(args.built / (full if single else name), published, single)
            failed |= bool(failures)
            print(f"{name}{f' (the only package of that release, compared with {full})' if single else ''}: {count} files, "
                  f"{len(failures)} unexpected differences, {len(texts)} expected ones")
            print("".join(f"  {line}\n" for line in failures), end="")
            print("".join(f"  {line}  (generated text{' or the split into two packages' if single else ' or a source file registered later'})\n" for line in texts),
                  end="", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
