"""Lay out everything a package is assembled from, using only published releases and public Git commits.

config/package-inputs.json pins each release asset by tag and SHA-256. The layout is what release.ps1 takes:
  engine/, window/, shared/   the pinned files as published
  baseline/                   the frozen source archives, taken out of source bundles that are already published
  window-source/              the few Git objects that prove where the window comes from, not a full checkout
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE), str(REPO / "scripts")]
import checks
import next_source_closure as next_sources
from release_tools import read_sums
import window_source

PINS = HERE / "config/package-inputs.json"
PARTS = ("engine", "window", "shared", "sources", "next-sources")
MODAVD = "https://github.com/ModAVD/ModAVD"


def load_pins(raw, version, platform):
    data = json.loads(raw, object_pairs_hook=checks.strict_json_pairs)
    if not isinstance(data, dict) or data.get("schema") != 1:
        raise ValueError("package-inputs.json: unknown schema")
    if data.get("version") != version:
        raise ValueError(f"package-inputs.json is for {data.get('version')!r}, not {version}; "
                         "register this version's inputs first")
    if "content" in data and not re.fullmatch(r"[0-9a-f]{40}", str(data["content"])):
        raise ValueError("package-inputs.json: content is a full commit SHA; leave it out until the version is published")
    parts = data.get(platform)
    if not isinstance(parts, dict) or set(parts) != set(PARTS):
        raise ValueError(f"package-inputs.json: {platform} needs exactly {', '.join(PARTS)}")
    for name, pin in parts.items():
        if (not isinstance(pin, dict) or set(pin) != {"repo", "tag", "files"}
                or not re.fullmatch(r"ModAVD/[A-Za-z0-9-]+", str(pin["repo"]))
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", str(pin["tag"]))
                or not isinstance(pin["files"], dict) or not pin["files"]):
            raise ValueError(f"package-inputs.json: invalid entry {platform}/{name}")
        for file, digest in pin["files"].items():
            if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", file)
                    or not re.fullmatch(r"[0-9a-f]{64}", str(digest))):
                raise ValueError(f"package-inputs.json: invalid file in {platform}/{name}: {file}")
    return data, parts


def digest_of(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fetch(url, target, expected, attempts=3):
    """Download to a .part file and rename it once its hash is right. A file that is already right is kept.
    A connection that breaks off can end like a complete download, so a wrong hash is tried again too."""
    if target.is_file() and digest_of(target) == expected:
        return
    part = target.with_name(target.name + ".part")
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(url, timeout=60) as source, part.open("wb") as out:
                shutil.copyfileobj(source, out, 1 << 20)
            if (actual := digest_of(part)) != expected:
                raise OSError(f"SHA-256 is {actual}, expected {expected}")
            break
        except OSError as exc:
            if attempt == attempts:
                part.unlink(missing_ok=True)
                raise RuntimeError(f"Cannot download {url}: {exc}") from exc
            time.sleep(5 * attempt)
    part.replace(target)


def download(parts, root):
    jobs = []
    for name, pin in parts.items():
        (root / name).mkdir(parents=True, exist_ok=True)
        for file, expected in pin["files"].items():
            url = f"https://github.com/{pin['repo']}/releases/download/{pin['tag']}/{file}"
            jobs.append((url, root / name / file, expected))
    with ThreadPoolExecutor(4) as pool:
        for job, done in [(j, pool.submit(fetch, *j)) for j in jobs]:
            done.result()
            print(f"ok {job[1].relative_to(root).as_posix()}", flush=True)


def take_members(bundles, wanted, dest):
    """Copy the files named in `wanted` (name -> SHA-256) out of the source bundles, each checked against its hash."""
    dest.mkdir(parents=True, exist_ok=True)
    missing = dict(wanted)
    for bundle in bundles:
        with zipfile.ZipFile(bundle) as z:
            for info in z.infolist():
                name = info.filename.rsplit("/", 1)[-1]
                if info.is_dir() or name not in missing:
                    continue
                target = dest / name
                with z.open(info) as source, target.open("wb") as out:
                    shutil.copyfileobj(source, out, 1 << 20)
                if digest_of(target) != missing[name]:
                    target.unlink()
                    continue
                del missing[name]
    if missing:
        raise ValueError(f"Not in the published source bundles: {', '.join(sorted(missing))}")


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, stdout=subprocess.PIPE).stdout


def fetch_commit(url, commit, dest, blobs=()):
    """A repository whose HEAD is `commit` with its trees and the named files, and nothing checked out."""
    dest.mkdir(parents=True, exist_ok=True)
    git(dest, "init", "-q")
    git(dest, "fetch", "-q", "--depth=1", "--filter=blob:none", "--no-tags", url, commit)
    git(dest, "update-ref", "--no-deref", "HEAD", commit)
    if blobs:
        # The registration check reads these offline. Fetch them now, while the network may be used.
        for path in blobs:
            blob = git(dest, "rev-parse", f"{commit}:{path}").decode().strip()
            git(dest, "fetch", "-q", "--depth=1", "--no-tags", url, blob)


def archive_commit(name, record, dest):
    """A source archive that is no published file: `git archive` of its commit gives the same bytes everywhere."""
    commit = record["git_commit"]
    with tempfile.TemporaryDirectory(dir=dest) as folder:
        repo = Path(folder) / "source"
        repo.mkdir()
        git(repo, "init", "-q")
        git(repo, "fetch", "-q", "--depth=1", "--no-tags", record["url"], commit)
        made = Path(folder) / name
        git(repo, "-c", "core.autocrlf=false", "-c", "core.eol=lf", "-c", "core.attributesFile=", "-c", "tar.umask=0002",
            "archive", "--format=tar", f"--prefix={Path(name).stem}/", f"--output={made}", commit)
        if digest_of(made) != record["sha256"]:
            raise ValueError(f"{name}: git archive of {commit} gives SHA-256 {digest_of(made)}, "
                             f"next-source-lock.json has {record['sha256']}")
        made.replace(dest / name)


def window_objects(content, version, root):
    lock, records = window_source.read_lock(
        (content / "tools/build/window-source-lock.json").read_bytes(), (content / window_source.MANIFEST_NAME).read_bytes(),
        version, (content / "patches/BASE.md").read_text(encoding="utf-8"))
    fetch_commit(MODAVD, lock["manifest_commit"], root / ".repo/manifests", [window_source.MANIFEST_NAME])
    for path in window_source.PATCH_ROOTS:
        fetch_commit(records[path]["repo"], records[path]["commit"], root / path,
                     ["COPYING"] if path == window_source.QEMU else [])
    window_source.verify_objects(root, lock, records)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True)
    parser.add_argument("--platform", default="win-x64")
    parser.add_argument("--content", required=True, type=Path, help="checkout of the release branch")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    _, parts = load_pins(PINS.read_text(encoding="utf-8"), args.version, args.platform)
    root = args.output.absolute()
    download(parts, root)
    baseline = root / "baseline"
    frozen = {n: h for n, h in read_sums(HERE / "config/mas30.SHA256SUMS.txt").items() if not n.endswith(".zip")}
    take_members([root / "sources" / f for f in parts["sources"]["files"]], frozen, baseline / "source")
    (baseline / "SHA256SUMS-sources.txt").write_text("".join(f"{h}  {n}\n" for n, h in frozen.items()), encoding="utf-8")
    extra = next_sources.load_lock()["assets"]
    archives = {n: record for n, record in extra.items() if record.get("transport") == "git-archive"}
    take_members([root / "next-sources" / f for f in parts["next-sources"]["files"]],
                 {n: record["sha256"] for n, record in extra.items() if n not in archives}, baseline / next_sources.BASELINE_DIR)
    for name, record in archives.items():
        archive_commit(name, record, baseline / next_sources.BASELINE_DIR)
    # Everything needed is out of these two; the runner's disk is small.
    for name in ("sources", "next-sources"):
        shutil.rmtree(root / name)
    print(f"ok baseline: {len(frozen)} + {len(extra)} source files")
    window_objects(args.content.absolute(), args.version, root / "window-source")
    print("ok window-source: locked public commits")


if __name__ == "__main__":
    main()
