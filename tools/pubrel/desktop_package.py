"""Check a finished Linux or macOS package before a release takes it in. The release tools run this same check.

  python3 -I tools/pubrel/desktop_package.py --version X.Y.Z --assets <folder>

The folder holds exactly the package of one platform and its sources:
  ModAVD-X.Y.Z-linux-x64.tar.gz    ModAVD-X.Y.Z-linux-x64-sources.tar.gz
  ModAVD-X.Y.Z-macos-arm64.zip     ModAVD-X.Y.Z-macos-arm64-sources.tar.gz
Checked: both files are regular and read to their end, every path in them is safe, links in the package stay in it, its
manifest names this version and platform, ports/<linux or macos>/RELEASE-NOTES.md can go into the announcement, and the
privacy scan finds nothing. Home folders count as private here: any in the package, in the sources (upstream files name
many) only the one of the user who runs this, so run it where the package was built.
Linux: everything is below ModAVD-X.Y.Z-linux-x64/, with modavd-manifest.json in it.
macOS: the update archive of ports/macos/release.py. The files are at the root, with Unix permissions, and
modavd-update-manifest.json lists every one of them as it is.
What files a package has is up to ports/. Standard library only; nothing is unpacked. Prints the SHA-256 of both files.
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
import stat
import sys
import tarfile
import zipfile
from zlib import error as ZlibError

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE), str(REPO / "scripts")]
import privacy
from release_records import EXTENSIONS, platform_package, port, release_files

# title: the heading in the announcement. home: home folders, except those that name nobody.
PLATFORMS = {
    # GitHub's machines, and what the prebuilt FFmpeg and Qt in the window carry.
    "linux-x64": {"title": "Linux x64", "home": r"(?<!www\.quad9\.net)/home/(?!(?:runner|user|usr)/)[^/\s\"'<>|:]+/"},
    # GitHub's machines, and the example in one of the manager's own messages. URLs have /users/ in lower case.
    "macos-arm64": {"title": "macOS arm64", "home": r"/(?-i:Users)/(?!(?:runner|you)/)[^/\s\"'<>|:]+/"},
}
MANIFEST = "modavd-manifest.json"
# What the updater reads (ModAVDManager internal/update/MACOS.md). It is in the archive only, not installed.
MACOS_MANIFEST = "modavd-update-manifest.json"
MACOS_FORMAT = "modavd-macos-update-v1"
MAX_BYTES = 2 * 1024 ** 3   # what a GitHub Release takes
MAX_MANIFEST = 16 * 1024 ** 2
MAX_NOTES = 2000
MAX_LINK = 4096
VERSION = r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"


def member_path(member, folder, where):
    """The path of an archive member without a leading ./, or None for the root folder itself."""
    name = member.removeprefix("./").rstrip("/")
    if name in ("", ".") and folder:
        return None
    if (any(part in ("", ".", "..") for part in name.split("/")) or "\\" in name or ":" in name
            or any(ord(c) < 32 or ord(c) == 127 for c in name)):
        raise ValueError(f"{where}: unsafe path {member!r}")
    return name


def check_below_links(names, links, where):
    """A path below a link would be written to wherever the link points."""
    for name in names:
        if any(name.startswith(link + "/") for link in links):
            raise ValueError(f"{where}: {name} is below a link")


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
                name = member_path(member.name, member.isdir(), path.name)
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
    check_below_links(names, links, path.name)
    return manifest


def check_links(links, where):
    """Follow every link the way the system does, through the links on its way: what looks like a path in the package can
    leave it there. `links`: target by path, without a difference between upper and lower case, as on most Macs."""
    folded = {name.lower(): target for name, target in links.items()}
    for name, target in links.items():
        at, todo, passed = name.split("/")[:-1], target.split("/"), 0
        while todo:
            part = todo.pop(0)
            if part in ("", "."):
                continue
            if part == "..":
                if not at:
                    raise ValueError(f"{where}: {name} links outside the package: {target}")
                at.pop()
                continue
            at.append(part)
            if (onward := folded.get("/".join(at).lower())) is not None:
                passed += 1
                if passed > 64:
                    raise ValueError(f"{where}: {name} links in a circle: {target}")
                at.pop()
                todo = onward.split("/") + todo


def check_zip(path):
    """The macOS package: safe paths, Unix permissions, links that stay in it, and every member read against its checksum.
    Returns {path: what its manifest has to say about it} and the content of the two manifests."""
    files, links, manifests, seen = {}, {}, {}, set()
    try:
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                name = member_path(info.orig_filename, info.is_dir(), path.name)
                if name != info.orig_filename.removesuffix("/"):
                    raise ValueError(f"{path.name}: unsafe path {info.orig_filename!r}")
                mode = info.external_attr >> 16
                if info.create_system != 3:
                    raise ValueError(f"{path.name}: {name} has no Unix permissions: make the ZIP on a Mac, with ports/macos/release.py")
                if info.is_dir():
                    continue
                if name.lower() in seen:
                    raise ValueError(f"{path.name}: {name} is in it twice; upper and lower case are the same on a Mac")
                seen.add(name.lower())
                # Python writes the manifest without a file type.
                if stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFLNK):
                    raise ValueError(f"{path.name}: {name} is not a regular file, a folder or a relative link")
                if stat.S_ISLNK(mode):
                    if info.file_size > MAX_LINK:
                        raise ValueError(f"{path.name}: {name} is a link with too long a target")
                    raw = archive.read(info)
                    target = raw.decode("utf-8")
                    if not target or target.startswith("/") or "\\" in target:
                        raise ValueError(f"{path.name}: {name} links outside the package: {target}")
                    links[name] = target
                    files[name] = {"type": "symlink", "target": target, "sha256": hashlib.sha256(raw).hexdigest()}
                    continue
                if stat.S_IMODE(mode) & ~0o777:
                    raise ValueError(f"{path.name}: {name} has the permissions {stat.S_IMODE(mode):o}; only 0777 and below are installed")
                with archive.open(info) as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                files[name] = {"type": "file", "mode": stat.S_IMODE(mode), "size": info.file_size, "sha256": digest}
                if name in (MANIFEST, MACOS_MANIFEST):
                    if info.file_size > MAX_MANIFEST:
                        raise ValueError(f"{path.name}: {name} is too large")
                    manifests[name] = archive.read(info)
    # RuntimeError: a member is encrypted, or packed in a way Python does not know
    except (zipfile.BadZipFile, ZlibError, OSError, EOFError, RuntimeError) as exc:
        raise ValueError(f"{path.name} is not a complete ZIP: {exc}") from exc
    check_below_links(files, links, path.name)
    check_links(links, path.name)
    files.pop(MACOS_MANIFEST, None)
    return files, manifests


def check_manifest(raw, name, expected, where):
    if raw is None:
        raise ValueError(f"{where} has no {name}")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError(f"{where}: {name} is not JSON: {exc}") from exc
    found = {key: data.get(key) for key in expected} if isinstance(data, dict) else None
    if found != expected:
        raise ValueError(f"{where}: {name} must say {expected}, it says {found}")
    return data


def check_macos_package(path, version):
    files, manifests = check_zip(path)
    identity = {"version": version, "platform": "macos-arm64"}
    listed = check_manifest(manifests.get(MACOS_MANIFEST), MACOS_MANIFEST, {"format": MACOS_FORMAT, **identity}, path.name).get("files")
    check_manifest(manifests.get(MANIFEST), MANIFEST, identity, path.name)
    if not isinstance(listed, dict) or not all(isinstance(entry, dict) for entry in listed.values()):
        raise ValueError(f"{path.name}: {MACOS_MANIFEST} has no list of files")
    # The updater refuses a package that is not what its list says. Signatures (xattrs) are only there on a Mac.
    if wrong := sorted(name for name in files.keys() | listed.keys() if name not in files or name not in listed
                       or any(listed[name].get(key) != value for key, value in files[name].items())):
        raise ValueError(f"{path.name}: {MACOS_MANIFEST} and the files differ: {', '.join(wrong[:20])}")


def release_notes(platform, path=None):
    """The part of the announcement that the platform's port writes: how to install the package and what else is needed."""
    where = f"ports/{port(platform)}/RELEASE-NOTES.md"
    path = Path(path or REPO / where)
    if not path.is_file():
        raise ValueError(f"{where} is missing: it is the {PLATFORMS[platform]['title']} part of the announcement")
    text = path.read_text(encoding="utf-8").strip()
    if not text or len(text) > MAX_NOTES:
        raise ValueError(f"{where} has {len(text)} characters; the limit is {MAX_NOTES}, and it cannot be empty")
    if "<!--" in text or "{{" in text or re.search(r"[0-9a-f]{64}|(?m:^#{1,3} )", text):
        raise ValueError(f"{where} cannot have HTML comments, {{{{ }}}}, SHA-256 values or headings above level 4")
    return text


def scan(path, home):
    """The privacy scan of one of the files, with home folders matching `home` as one more rule. Not one of the scanner's
    own: Windows packages have reviewed upstream files that name some."""
    public = privacy.PUBLIC_RULES
    try:
        if home:
            privacy.PUBLIC_RULES = {**public, "home-path": (home, ["/home/", "/Users/"])}
        privacy.use_rules(privacy.PRIVATE_RULES_FILE)
        with contextlib.redirect_stdout(sys.stderr):   # its progress; stdout has the hashes only
            return privacy.scan_files([(path, path.name)], REPO / "scripts/privacy-allowlist.json")["failures"]
    finally:
        privacy.PUBLIC_RULES = public
        privacy.use_rules(privacy.PRIVATE_RULES_FILE)


def own_home(pattern):
    """The home folder of whoever runs this, as a pattern; None when it names nobody."""
    home = os.path.expanduser("~").rstrip("/") + "/"
    return re.escape(home) if home.isascii() and re.fullmatch(pattern, home) else None


def platform_of(version, directory):
    """Whose package the folder holds, going by the names of its two files."""
    if not re.fullmatch(VERSION, version or ""):
        raise ValueError(f"The version is not X.Y.Z: {version!r}")
    wanted = {platform: release_files(version, [platform_package(version, platform)]) for platform in PLATFORMS}
    found = sorted(p.name for p in Path(directory).iterdir())
    for platform, names in wanted.items():
        if found == sorted(names):
            return platform
    raise ValueError(f"{directory} must hold exactly {', or '.join(' and '.join(names) for names in wanted.values())}; "
                     f"it holds {', '.join(found) or 'nothing'}")


def check(version, directory, notes=None):
    """{file name: SHA-256} of the two files, or a ValueError that says what is wrong."""
    directory, platform = Path(directory), platform_of(version, directory)
    package, sources = names = release_files(version, [platform_package(version, platform)])
    hashes = {}
    for name in names:
        path = directory / name
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size < MAX_BYTES:
            raise ValueError(f"{name} must be a regular file, not empty and below 2 GiB")
        with path.open("rb") as stream:
            hashes[name] = hashlib.file_digest(stream, "sha256").hexdigest()
        if name.endswith(".tar.gz"):
            read_to_end(path)
    if platform == "macos-arm64":
        check_macos_package(directory / package, version)
    else:
        manifest = check_archive(directory / package, package.removesuffix(EXTENSIONS[platform]))
        check_manifest(manifest, MANIFEST, {"version": version, "platform": platform}, package)
    check_archive(directory / sources)
    release_notes(platform, notes)
    home = PLATFORMS[platform]["home"]
    if failures := scan(directory / package, home) + scan(directory / sources, own_home(home)):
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