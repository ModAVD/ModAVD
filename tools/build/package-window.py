"""Package the *entire* independently installed Fishtank component for E33.

This producer creates the transport ZIP and schema-1 runtime manifest. It
does not authorize distribution: pubrel separately validates the registered
window sources against its release baseline. The checkout lock identifies build inputs,
including prebuilt repositories; it is not a substitute for their source.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "scripts")]
import checks
import fishtank

CANONICAL = {name.casefold(): name for name in checks.WINDOW_REQUIRED}
LOCK = HERE / "window-source-lock.json"
INVENTORY = HERE / "window-runtime-files.txt"
LOCK_MEMBER = "LICENSES/window-source-lock.json"
SOURCE_REPO = "https://github.com/ModAVD/ModAVDQemu"


def ordinary(path, *, directory=False):
    st = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(st.st_mode) or getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Not an ordinary {'directory' if directory else 'file'}: {path}")


def raise_walk_error(exc):
    raise exc


def tree(path):
    """Enumerate without traversing symlinks or Windows reparse points."""
    path = path.absolute()
    for parent in (*reversed(path.parents), path):
        ordinary(parent, directory=True)
    for folder, dirs, files in os.walk(path, followlinks=False, onerror=raise_walk_error):
        for name in dirs:
            ordinary(Path(folder) / name, directory=True)
        for name in files:
            file = Path(folder) / name
            ordinary(file)
            yield file.relative_to(path).as_posix(), file


def git(project, *args):
    # Only query the separately checked-out public repos; don't fetch or modify them.
    return subprocess.check_output(
        ["git", "--no-optional-locks", "-C", str(project), *args], text=True, encoding="utf-8").strip()


def lock_checkout(root):
    raw = LOCK.read_bytes()
    lock = json.loads(raw, object_pairs_hook=checks.strict_json_pairs)
    if any((root / ".repo/local_manifests").glob("*.xml")):
        raise ValueError("Local manifest overrides are not part of the pinned public build")
    checkout = root / ".repo/manifests"
    manifest = (checkout / "manifests/window.xml").read_bytes()
    # Public Git bytes are LF; Windows Repo may materialize this text file as CRLF.
    manifest = hashlib.sha256(manifest.replace(b"\r\n", b"\n")).hexdigest()
    expected = lock["projects"]
    if (lock["schema"] != 1 or manifest != lock["manifest_sha256"] or len(expected) != 53
            or git(checkout, "rev-parse", "HEAD") != lock["manifest_commit"]
            or len({p["path"] for p in expected}) != 53):
        raise ValueError("Update/review the complete 53-project checkout lock for the public window manifest")
    for p in expected:
        project = root / p["path"]
        ordinary(project, directory=True)
        if (Path(git(project, "rev-parse", "--show-toplevel")).resolve() != project.resolve()
                or git(project, "rev-parse", "HEAD") != p["commit"]):
            raise ValueError(f"Checkout does not contain the locked public commit at {p['path']}")
        if git(project, "status", "--porcelain=v1", "--untracked-files=normal"):
            raise ValueError(f"Tracked build source differs from its lock: {p['path']}")
        remotes = (git(project, "remote", "get-url", name) for name in git(project, "remote").splitlines())
        if not any(url.rstrip("/").removesuffix(".git") == p["repo"] for url in remotes):
            raise ValueError(f"Expected public source URL not found for {p['path']}")
    qemu = next(p["commit"] for p in expected if p["repo"] == SOURCE_REPO)
    return qemu, raw


def check_qemu_full_license(source, licenses):
    """Keep the full GPL-2.0 text from the same public QEMU checkout."""
    original = source / "external/qemu/COPYING"
    supplied = licenses / "GPL-2.0.txt"
    ordinary(original)
    ordinary(supplied)
    norm = lambda p: p.read_bytes().replace(b"\r\n", b"\n")
    if norm(original) != norm(supplied):
        raise ValueError("GPL-2.0.txt differs from the full COPYING at the locked QEMU commit")


def package_files(install, licenses):
    # Refuse even optional-looking missing files: compare the *entire* recorded Windows install,
    # not just the floor used by the consumer. Normalize only the required Windows names' case.
    members = dict(tree(install))
    expected = checks.window_runtime_files(canonical=False)
    if members.keys() != expected:
        raise ValueError(f"Incomplete/different Fishtank install; missing {sorted(expected - members.keys())}, "
                         f"unexpected {sorted(members.keys() - expected)}")
    members = {CANONICAL.get(k.casefold(), k): v for k, v in members.items()}
    license_files = {"LICENSES/" + k: v for k, v in tree(licenses)}
    mandatory = {"LICENSES/NOTICE.txt", "LICENSES/NOTICE.csv"} | checks.WINDOW_FULL_LICENSES
    if not mandatory <= license_files.keys() or LOCK_MEMBER in license_files:
        raise ValueError(f"Need independent window notices and LGPL/GPL full texts: {sorted(mandatory - license_files.keys())}")
    files = members | license_files
    checks.check_window_paths([*files, LOCK_MEMBER])
    checks.check_window_inventory([*files, LOCK_MEMBER])
    for p in license_files.values():
        with p.open("rb") as stream:
            checks.check_window_license_text(stream)
    return files


def zip_member(target, name, blocks):
    entry = zipfile.ZipInfo(name)
    entry.compress_type = zipfile.ZIP_DEFLATED
    entry.create_system = 3
    entry.external_attr = 0o100644 << 16
    h = hashlib.sha256()
    size = 0
    with target.open(entry, "w") as dst:
        for block in blocks:
            dst.write(block)
            h.update(block)
            size += len(block)
    if not size:
        raise ValueError(f"Empty window payload member: {name}")
    return {"size": size, "sha256": h.hexdigest()}


def build_archive(install, licenses, out, *, version, commit, toolchain, protocol, source_lock):
    files = package_files(install, licenses)
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Expected a numeric window/release version, without v prefix")
    # Explicit new output directory avoids replacing earlier artifacts.
    ordinary(out.absolute().parent, directory=True)
    out.mkdir()
    archive, manifest = out / "window-win-x64.zip", out / "window-runtime-manifest.json"
    try:
        with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as target:
            records = {}
            for name in sorted([*files, LOCK_MEMBER]):
                if name == LOCK_MEMBER:
                    records[name] = zip_member(target, name, [source_lock])
                else:
                    with files[name].open("rb") as stream:
                        records[name] = zip_member(target, name, iter(lambda: stream.read(1 << 20), b""))
        with archive.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        descriptor = {
            "schema": 1, "kind": "standalone-window", "platform": "win-x64", "version": version,
            "archive": {"size": archive.stat().st_size, "sha256": digest},
            "source": {"repo": SOURCE_REPO, "commit": commit, "toolchain": toolchain, "protocol": protocol},
            "files": records,
        }
        checks.check_window_descriptor(descriptor, version)
        with manifest.open("x", encoding="utf-8", newline="\n") as output:
            json.dump(descriptor, output, ensure_ascii=False, indent=2)
            output.write("\n")
    except Exception:
        # Only own recently created filenames under the still-private new output.
        manifest.unlink(missing_ok=True)
        archive.unlink(missing_ok=True)
        out.rmdir()
        raise
    return archive, manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="clean public slim checkout, not a Classic SDK")
    parser.add_argument("--install", type=Path, required=True, help="fishtank CMake install, with full new closure")
    parser.add_argument("--licenses", type=Path, required=True, help="independently reviewed window-only notices/texts")
    parser.add_argument("--output", type=Path, required=True, help="new directory for the ZIP and runtime manifest")
    parser.add_argument("--version", required=True)
    parser.add_argument("--toolchain", required=True, help="actual toolchain observed in this build")
    parser.add_argument("--protocol", required=True, help="protocol actually supported by this window source")
    args = parser.parse_args()
    try:
        if not args.install.resolve().is_relative_to(args.source.resolve() / "objs"):
            raise ValueError("The install must be under objs/ of the verified private source checkout")
        commit, lock = lock_checkout(args.source)
        check_qemu_full_license(args.source, args.licenses)
        fishtank.check_dependencies(args.install / fishtank.EXE, args.install)
        files = build_archive(args.install, args.licenses, args.output, version=args.version, commit=commit,
                              toolchain=args.toolchain, protocol=args.protocol, source_lock=lock)
    except (OSError, ValueError, subprocess.SubprocessError, fishtank.FishtankError) as exc:
        parser.exit(1, f"{exc}\n")
    print("\n".join(map(str, files)))


if __name__ == "__main__":
    main()
