"""Check a finished Linux package before a release takes it in. The release tools run this same check.

  python3 -I tools/pubrel/desktop_package.py --version X.Y.Z --assets <folder>

The folder holds exactly ModAVD-X.Y.Z-linux-x64.tar.gz and ModAVD-X.Y.Z-linux-x64-sources.tar.gz. Checked: both files are
regular and read to their end, every path in them is safe, everything in the package is below ModAVD-X.Y.Z-linux-x64/,
modavd-manifest.json there names this version and platform, ports/linux/RELEASE-NOTES.md can go into the announcement, and
the privacy scan finds nothing. Home folders count as private here: any in the package, in the sources (upstream files name
many) only the one of the user who runs this, so run it where the package was built. What files the package has is up to
ports/linux/. Standard library only; nothing is unpacked. Prints the SHA-256 of both files.
"""
import argparse
import contextlib
import gzip
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
import sys
import tarfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE), str(REPO / "scripts")]
import privacy
from release_records import platform_package, release_files

PLATFORM = "linux-x64"
MANIFEST = "modavd-manifest.json"
NOTES = "ports/linux/RELEASE-NOTES.md"
MAX_BYTES = 2 * 1024 ** 3   # what a GitHub Release takes
MAX_MANIFEST = 16 * 1024 ** 2
MAX_NOTES = 2000
# Home folders that name nobody: GitHub's machines, and what the prebuilt FFmpeg and Qt in the window carry.
HOME = r"(?<!www\.quad9\.net)/home/(?!(?:runner|user|usr)/)[^/\s\"'<>|:]+/"
VERSION = r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"


def member_path(member, where):
    """The path of a tar member without a leading ./, or None for the root folder itself."""
    name = member.name.removeprefix("./").rstrip("/")
    if name in ("", ".") and member.isdir():
        return None
    if (any(part in ("", ".", "..") for part in name.split("/")) or "\\" in name or ":" in name
            or any(ord(c) < 32 or ord(c) == 127 for c in name)):
        raise ValueError(f"{where}: unsafe path {member.name!r}")
    return name


def read_to_end(path):
    """Read the whole gzip stream: a tar reader stops at the end mark and never sees the checksum behind it."""
    try:
        with gzip.open(path) as stream:
            while stream.read(1 << 20):
                pass
    except (OSError, EOFError) as exc:
        raise ValueError(f"{path.name} does not read to its end: {exc}") from exc


def check_archive(path, root=None):
    """Paths of the archive; with `root`, that everything is below that folder, with links that stay in it. Returns the
    package's manifest then."""
    names, links, manifest = set(), {}, None
    try:
        with tarfile.open(path, "r|gz") as archive:
            for member in archive:
                name = member_path(member, path.name)
                if name is None:
                    continue
                if not member.isdir():
                    if name in names:
                        raise ValueError(f"{path.name}: {name} is in it twice")
                    names.add(name)
                if root is None:
                    continue
                if name != root and not name.startswith(root + "/") or name == root and not member.isdir():
                    raise ValueError(f"{path.name}: {name} is not below {root}/")
                if member.issym():
                    target = posixpath.normpath(posixpath.join(posixpath.dirname(name), member.linkname))
                    if member.linkname.startswith("/") or "\\" in member.linkname or not target.startswith(root + "/"):
                        raise ValueError(f"{path.name}: {name} links outside the package: {member.linkname}")
                    links[name] = target
                elif not member.isdir() and not member.isfile():
                    raise ValueError(f"{path.name}: {name} is not a regular file, a folder or a relative link")
                if name == f"{root}/{MANIFEST}" and member.isfile():
                    if member.size > MAX_MANIFEST:
                        raise ValueError(f"{path.name}: {MANIFEST} is too large")
                    manifest = archive.extractfile(member).read()
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise ValueError(f"{path.name} is not a complete tar.gz: {exc}") from exc
    if not names:
        raise ValueError(f"{path.name} has no files")
    # A path below a link would be written to wherever the link points.
    for name in names:
        if any(name.startswith(link + "/") for link in links):
            raise ValueError(f"{path.name}: {name} is below a link")
    return manifest


def check_manifest(raw, version, where):
    if raw is None:
        raise ValueError(f"{where} has no {MANIFEST}")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError(f"{where}: {MANIFEST} is not JSON: {exc}") from exc
    found = (data.get("version"), data.get("platform")) if isinstance(data, dict) else None
    if found != (version, PLATFORM):
        raise ValueError(f"{where}: {MANIFEST} must say version {version!r} and platform {PLATFORM!r}, it says {found}")


def release_notes(path=None):
    """The part of the announcement that ports/linux writes: how to install the package and what else is needed."""
    path = Path(path or REPO / NOTES)
    if not path.is_file():
        raise ValueError(f"{NOTES} is missing: it is the Linux part of the announcement")
    text = path.read_text(encoding="utf-8").strip()
    if not text or len(text) > MAX_NOTES:
        raise ValueError(f"{NOTES} has {len(text)} characters; the limit is {MAX_NOTES}, and it cannot be empty")
    if "<!--" in text or "{{" in text or re.search(r"[0-9a-f]{64}|(?m:^#{1,3} )", text):
        raise ValueError(f"{NOTES} cannot have HTML comments, {{{{ }}}}, SHA-256 values or headings above level 4")
    return text


def scan(path, home):
    """The privacy scan of one of the files, with home folders matching `home` as one more rule. Not one of the scanner's
    own: Windows packages have reviewed upstream files that name some."""
    public = privacy.PUBLIC_RULES
    try:
        if home:
            privacy.PUBLIC_RULES = {**public, "home-path": (home, ["/home/"])}
        privacy.use_rules(privacy.PRIVATE_RULES_FILE)
        with contextlib.redirect_stdout(sys.stderr):   # its progress; stdout has the hashes only
            return privacy.scan_files([(path, path.name)], REPO / "scripts/privacy-allowlist.json")["failures"]
    finally:
        privacy.PUBLIC_RULES = public
        privacy.use_rules(privacy.PRIVATE_RULES_FILE)


def own_home():
    """The home folder of whoever runs this, as a pattern; None when it names nobody."""
    home = os.path.expanduser("~").rstrip("/") + "/"
    return re.escape(home) if home.isascii() and re.fullmatch(HOME, home) else None


def check(version, directory, notes=None):
    """{file name: SHA-256} of the two files, or a ValueError that says what is wrong."""
    if not re.fullmatch(VERSION, version or ""):
        raise ValueError(f"The version is not X.Y.Z: {version!r}")
    directory = Path(directory)
    package, sources = names = release_files(version, [platform_package(version, PLATFORM)])
    if (found := sorted(p.name for p in directory.iterdir())) != sorted(names):
        raise ValueError(f"{directory} must hold exactly {package} and {sources}; it holds {', '.join(found) or 'nothing'}")
    hashes = {}
    for name in names:
        path = directory / name
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size < MAX_BYTES:
            raise ValueError(f"{name} must be a regular file, not empty and below 2 GiB")
        with path.open("rb") as stream:
            hashes[name] = hashlib.file_digest(stream, "sha256").hexdigest()
        read_to_end(path)
    check_manifest(check_archive(directory / package, package.removesuffix(".tar.gz")), version, package)
    check_archive(directory / sources)
    release_notes(notes)
    if failures := scan(directory / package, HOME) + scan(directory / sources, own_home()):
        found = sorted({f"{e['file']} ({e['rule']}, string_sha256 {e['string_sha256']})" for e in failures})
        raise ValueError(f"The privacy scan found {len(found)} files with private names or paths: {', '.join(found[:20])}")
    return hashes


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True)
    parser.add_argument("--assets", required=True, type=Path, help="folder with exactly the package and its sources")
    args = parser.parse_args()
    try:
        hashes = check(args.version, args.assets)
    except (ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    for name, digest in hashes.items():
        print(f"{digest}  {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())