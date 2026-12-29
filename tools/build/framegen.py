"""Get the frame generation SDKs for a window build, and check that the window was built with them.

prepare downloads the three official SDKs named in framegen-sdk.json, verifies them, writes only their headers
to --out and prints one NAME=path line per CMake option of the window (progress goes to stderr). The window's
CMakeLists quietly leaves a backend out when its SDK is missing, so anything that cannot be downloaded or
verified stops here. Downloads are kept in <out>\\dl and verified again on every run.

check reads fishtank.exe and stops if a backend is missing, or if a vendor library is in the install directory:
those are downloaded by the manager from AMD, Intel and NVIDIA and never ship with ModAVD.
"""
import argparse
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
PINS = HERE / "framegen-sdk.json"
SERIES = HERE.parents[1] / "patches/series.json"
WIRE = "host/common/include/gfxstream/host/capture-v4-wire.h"
UI_CMAKE = "external/qemu/android/android-ui/modules/aemu-ui-qt/CMakeLists.txt"

# Text that is compiled in together with each part. Every backend loads its runtime library by name, from code
# that is only built when its SDK was given. The .mdpr section is no evidence: it only depends on the DLSS SDK.
MARKERS = {
    "FSR": "amd_fidelityfx_loader_dx12.dll".encode("utf-16-le"),
    "XeSS": "libxess_fg.dll".encode("utf-16-le"),
    "DLSS": "sl.dlss_g.dll".encode("utf-16-le"),
    "FSR1 super resolution (needs dxc.exe when configuring)": b"HOST_SR FSR1 EASU+RCAS",
    "Capture-V4 input for DLSS": b"HOST_CAPTURE_V4 receiver_ready=",
}
VENDOR_FILES = ("amd_fidelityfx*", "ffx_*.dll", "libxess*", "libxell*", "igxess*", "sl.*.dll", "nvngx*",
                "nvlowlatency*")


class FramegenError(RuntimeError):
    """An SDK that cannot be used, or a window built without a backend."""


def log(text):
    print(text, file=sys.stderr, flush=True)


def git(repo, *args, env=None):
    done = subprocess.run(["git", "-C", str(repo), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env=os.environ | (env or {}))
    if done.returncode:
        raise FramegenError(f"git {args[0]} failed in {repo}: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout


def sha256(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(url, target, expected, attempts=3):
    """`target` with the pinned SHA-256: the cached copy if it still matches, otherwise a new download."""
    if target.is_file():
        if sha256(target) == expected:
            return target
        log(f"{target.name}: the cached file does not match its SHA-256, downloading it again")
    part = target.with_name(target.name + ".part")
    for attempt in range(1, attempts + 1):
        try:
            log(f"downloading {url}")
            request = urllib.request.Request(url, headers={"User-Agent": "modavd-build"})
            with urllib.request.urlopen(request, timeout=60) as source, part.open("wb") as output:
                shutil.copyfileobj(source, output, 1 << 20)
            break
        except OSError as error:
            part.unlink(missing_ok=True)
            if attempt == attempts:
                raise FramegenError(f"cannot download {url}: {error}") from error
            log(f"  {error}; trying again")
            time.sleep(5 * attempt)
    actual = sha256(part)
    if actual != expected:
        part.unlink()
        raise FramegenError(f"{url}: SHA-256 is {actual}, expected {expected}")
    os.replace(part, target)
    return target


def write_tree(target, files):
    """Make `target` hold exactly `files`. Unchanged files are left alone so an incremental build stays one."""
    for old in [p for p in target.rglob("*") if p.is_file()] if target.is_dir() else []:
        if old.relative_to(target).as_posix() not in files:
            old.unlink()
    for name, data in files.items():
        path = target / name
        if not path.resolve().is_relative_to(target.resolve()):
            raise FramegenError(f"unsafe path in an SDK: {name}")
        if not path.is_file() or path.read_bytes() != data:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)


def selected(name, paths):
    return any(name == p or name.startswith(p + "/") for p in paths)


def zip_files(archive, paths):
    with zipfile.ZipFile(archive) as source:
        return {i.filename: source.read(i) for i in source.infolist() if not i.is_dir() and selected(i.filename, paths)}


def git_files(repo, commit, paths):
    names = git(repo, "ls-tree", "-r", "-z", "--name-only", commit, "--", *paths).decode().split("\0")
    return {name: git(repo, "cat-file", "blob", f"{commit}:{name}") for name in names if name}


def fetch_commit(pin, repo):
    """Have the pinned commit in `repo`; Git object names vouch for every file read from it."""
    if not (repo / ".git").exists():
        git(repo.parent, "init", "-q", str(repo))
        git(repo, "config", "remote.origin.url", pin["url"])
        git(repo, "config", "remote.origin.promisor", "true")
        git(repo, "config", "remote.origin.partialclonefilter", "blob:none")
        git(repo, "sparse-checkout", "set", "--no-cone", *("/" + p for p in pin["paths"]))
    checkout = ("checkout", "-q", "--force", "--detach", pin["commit"])
    try:
        git(repo, *checkout, env={"GIT_NO_LAZY_FETCH": "1"})
    except FramegenError:
        log(f"fetching {pin['url']} {pin['commit']}")
        git(repo, "fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", pin["commit"])
        # A checkout downloads all the wanted files in one request; reading them one by one would not.
        git(repo, *checkout)


def wire_header(gfxstream, commit):
    """The Capture-V4 header both sides are built with, from the engine source this window will ship with."""
    if commit is None:
        commit = next(s["head"] for s in json.loads(SERIES.read_bytes()) if s["dir"].startswith("engine/gfxstream/"))
    try:
        return git(gfxstream, "cat-file", "blob", f"{commit}:{WIRE}")
    except FramegenError as error:
        raise FramegenError(f"{WIRE} is not in commit {commit} of {gfxstream}. Register the engine patches in "
                            "patches/series.json first, or name the engine's gfxstream commit with "
                            f"--gfxstream-commit.\n{error}") from error


def prepare(out, gfxstream, commit=None):
    """Returns {CMake option: directory}."""
    pins = json.loads(PINS.read_bytes())
    out = Path(out).resolve()
    (out / "dl").mkdir(parents=True, exist_ok=True)
    options = {}
    for name, pin in pins.items():
        if "commit" in pin:
            repo = out / "dl" / name
            fetch_commit(pin, repo)
            files = git_files(repo, pin["commit"], pin["paths"])
        else:
            files = zip_files(download(pin["url"], out / "dl" / pin["url"].rsplit("/", 1)[1], pin["sha256"]), pin["paths"])
        absent = [p for p in pin["paths"] if not any(selected(f, [p]) for f in files)]
        if absent:
            raise FramegenError(f"{name} {pin['version']} lacks {', '.join(absent)}")
        write_tree(out / name, files)
        options[pin["option"]] = out / name
        log(f"{name} {pin['version']}: {len(files)} files verified")
    write_tree(out / "capture-v4", {Path(WIRE).name: wire_header(gfxstream, commit)})
    options["MODAVD_CAPTURE_V4_INCLUDE_DIR"] = out / "capture-v4"
    return options


def has_framegen(source):
    """Whether this window source has the frame generation backends at all (0.60.0 and earlier do not)."""
    return b"MODAVD_HOST_FRAMEGEN_" in (Path(source) / UI_CMAKE).read_bytes()


def check(install):
    """Every backend must be in <install>\\fishtank.exe, and no vendor library next to it or below."""
    install = Path(install)
    vendor = sorted(p.relative_to(install).as_posix() for p in install.rglob("*")
                    if any(fnmatch.fnmatch(p.name.casefold(), pattern) for pattern in VENDOR_FILES))
    if vendor:
        raise FramegenError("vendor frame generation libraries must not ship with the window: " + ", ".join(vendor))
    data = (install / "fishtank.exe").read_bytes()
    missing = [name for name, marker in MARKERS.items() if marker not in data]
    if missing:
        raise FramegenError("fishtank.exe was built without: " + ", ".join(missing)
                            + ". Configure it with every option framegen.py prepare prints.")
    return list(MARKERS)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("prepare", help="download and verify the SDKs, print the CMake options")
    command.add_argument("--out", required=True, type=Path, help="directory for the headers and the download cache")
    command.add_argument("--gfxstream", required=True, type=Path, help="Git repository with the engine's gfxstream")
    command.add_argument("--gfxstream-commit", help="default: the engine/gfxstream head in patches/series.json")
    command = commands.add_parser("check", help="check a built window")
    command.add_argument("--install", required=True, type=Path, help="objs/distribution-fishtank/fishtank")
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            for name, path in prepare(args.out, args.gfxstream, args.gfxstream_commit).items():
                print(f"{name}={path.as_posix()}")
        else:
            print("fishtank.exe has: " + ", ".join(check(args.install)) + "; no vendor libraries")
    except (FramegenError, OSError, zipfile.BadZipFile) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
