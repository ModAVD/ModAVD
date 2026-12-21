"""Offline provenance and notice checks for the independent Windows window."""
from contextlib import contextmanager
import csv
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import xml.etree.ElementTree as ET

import checks


MANIFEST_NAME = "manifests/window.xml"
QEMU = "external/qemu"
PATCH_ROOTS = {QEMU: "qemu", "hardware/google/gfxstream": "gfxstream", "external/crashpad": "crashpad"}
LOCK_GUIDE = "tools/build/README.en.md#rotating-the-lock-for-a-new-release"
VERSION = r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
NOTICE_MAX = 8 * 1024 * 1024
COPYING_MAX = 128 * 1024


def is_match(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def digest_lf(raw):
    return hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()


def check_version(lock, version):
    if not is_match(VERSION, version):
        raise ValueError(f"Independent window requires an explicit numeric release version; see {LOCK_GUIDE}")
    if not isinstance(lock, dict):
        raise ValueError("Invalid independent window source lock")
    if lock.get("release_version") != version:
        raise ValueError(f"Independent window source lock is for release {lock.get('release_version')!r}, not {version}; "
                         f"register this release's public window source and patch groups first; see {LOCK_GUIDE}")


def version_key(version):
    return tuple(map(int, version.split(".")))


def classic_release_group(base_text, version, family):
    """Read the earlier released group's identity from the Classic source table."""
    index = tuple(PATCH_ROOTS.values()).index(family) + 1
    rows = []
    for line in base_text.splitlines():
        if not line.startswith("|"):
            continue
        fields = [cell.strip().strip(chr(96)) for cell in line.split("|")[1:-1]]
        if (len(fields) == 4 and re.match(re.escape(version) + r"(?:$|[（ (])", fields[0])
                and all(group.startswith(family + "/") for family, group in zip(PATCH_ROOTS.values(), fields[1:]))):
            rows.append(fields[index])
    return rows[0] if len(rows) == 1 else None


def check_patch_group(record, path, version, base_text):
    family = PATCH_ROOTS[path]
    group = record.get("patch_group")
    if (not is_match(r"[a-f0-9]{40}", record.get("tree"))
            or not is_match(r"(?:window/)?" + family + r"/[A-Za-z0-9][A-Za-z0-9_.-]*", group)):
        raise ValueError(f"Invalid independent window patch/source registration: {path}; see {LOCK_GUIDE}")
    # These two groups were the published 0.53.0 Classic source offer, not a
    # precedent for choosing a stale group for a new release.
    legacy = version == "0.53.0" and family in ("qemu", "gfxstream") and group == f"{family}/{version}"
    if "reuse" not in record and (legacy or group == f"window/{family}/{version}"):
        return
    reuse = record.get("reuse")
    if (path != QEMU and isinstance(reuse, dict) and set(reuse) == {"from_release", "no_new_patches"}
            and reuse["no_new_patches"] is True and is_match(VERSION, reuse["from_release"])
            and version_key(reuse["from_release"]) < version_key(version)):
        previous = reuse["from_release"]
        if group in (f"window/{family}/{previous}", classic_release_group(base_text, previous, family)):
            return
    raise ValueError(f"Independent window {family} patch group {group!r} does not match release {version}; "
                     f"gfxstream/Crashpad reuse must name a verified earlier group with no new patches; see {LOCK_GUIDE}")


def check_reused_groups(records, series, version):
    """A prior tree is valid only when this range has no registered successor."""
    upper = version_key(version)
    for path, record in records.items():
        if "reuse" not in record:
            continue
        family = PATCH_ROOTS[path]
        prior = record["reuse"]["from_release"]
        lower = version_key(prior)
        newer = []
        for entry in series:
            if entry.get("repo") != path:
                continue
            group = entry.get("dir", "")
            match = re.fullmatch(rf"(?:window/)?{re.escape(family)}/(?P<version>{VERSION})", group)
            if match and lower < version_key(match["version"]) <= upper:
                newer.append(group)
        if newer:
            raise ValueError(f"Independent window {family} cannot reuse {prior} for {version}: "
                             f"newer registered patch group(s) {', '.join(sorted(set(newer)))}; see {LOCK_GUIDE}")


def read_lock(raw, manifest, version, base_text):
    lock = json.loads(raw, object_pairs_hook=checks.strict_json_pairs)
    if not isinstance(lock, dict) or type(lock.get("schema")) is not int or lock["schema"] != 1:
        raise ValueError("Invalid independent window source lock schema")
    check_version(lock, version)
    if (not is_match(r"[a-f0-9]{40}", lock.get("manifest_commit"))
            or not is_match(r"[a-f0-9]{64}", lock.get("qemu_copying_sha256"))
            or not isinstance(lock.get("projects"), list) or not lock["projects"]):
        raise ValueError(f"Independent window source registration lacks the public project lock; see {LOCK_GUIDE}")
    if digest_lf(manifest) != lock.get("manifest_sha256"):
        raise ValueError("Independent window window.xml SHA-256 differs from the registered manifest")
    try:
        root = ET.fromstring(manifest)
    except ET.ParseError as exc:
        raise ValueError("Invalid independent window.xml") from exc
    default = root.find("default")
    if root.tag != "manifest" or default is None or any(
            not isinstance(p, dict) or not isinstance(p.get("path"), str) for p in lock["projects"]):
        raise ValueError("Invalid independent window manifest/lock project set")
    remotes = {r.get("name"): r.get("fetch", "").rstrip("/") for r in root.findall("remote")}
    projects = {p.get("path"): p for p in root.findall("project")}
    records = {p["path"]: p for p in lock["projects"]}
    count = len(lock["projects"])
    if (len(root.findall("project")) != len(projects) or len(records) != count
            or set(records) != set(projects) or not PATCH_ROOTS.keys() <= records.keys()):
        raise ValueError(f"Independent window manifest must match the exact {count}-entry project lock; see {LOCK_GUIDE}")
    for name, project in projects.items():
        if not is_match(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*(/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*", name):
            raise ValueError("Unsafe project path in the independent window manifest")
        revision = project.get("revision")
        remote = remotes.get(project.get("remote", default.get("remote")))
        if not remote or not project.get("name"):
            raise ValueError(f"Missing public source URL in independent window manifest: {name}")
        url = remote + "/" + project.get("name")
        found = records[name]
        if (found.get("repo") != url or not is_match(r"[a-f0-9]{40}", found.get("commit"))
                or (is_match(r"[a-f0-9]{40}", revision) and found["commit"] != revision)):
            raise ValueError(f"Independent window source registration lock differs from the public manifest: {name}")
        if name in PATCH_ROOTS:
            check_patch_group(found, name, version, base_text)
        elif any(field in found for field in ("patch_group", "tree", "reuse")):
            raise ValueError(f"Unexpected patch/source registration: {name}")
    return lock, records


def ordinary(path, *, directory=False):
    st = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(st.st_mode) or getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Not an ordinary {'directory' if directory else 'file'}: {path}")


def check_output_inputs(output, archive, manifest, source, published=None):
    """Guard actual filesystem targets as well as the Windows spelling used by the wrapper. `published` is the
    optional local copy of the released bundle ZIP a reused window is checked against."""
    if not output:
        return

    def canonical(path, label, required):
        if not path:
            raise ValueError(f"{label} is required for an independent window")
        path = Path(path).absolute()
        for part in (*reversed(path.parents), path):
            if part.is_symlink() or part.is_junction():
                raise ValueError(f"{label} cannot use a linked path: {part}")
        return path.resolve(strict=required)

    directory = canonical(output, "Independent window release output", False)
    inputs = (("-WindowArchive", archive), ("-WindowManifest", manifest), ("-WindowSource", source))
    if published:
        inputs += (("-WindowReusePackage", published),)
    for label, path in inputs:
        entry = canonical(path, label, True)
        if entry.is_relative_to(directory):
            raise ValueError(f"{label} cannot be inside the release output directory")
        if label == "-WindowSource" and directory.is_relative_to(entry):
            raise ValueError("The release output directory cannot be inside -WindowSource")


def git_bytes(repo, *args):
    # Never fetch a missing promisor object or resolve a local replacement.
    env = {k: v for k, v in os.environ.items()
           if k not in ("GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
                        "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_REPLACE_REF_BASE")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
    return subprocess.check_output(
        ["git", "--no-optional-locks", "--no-replace-objects", "-c", "core.fsmonitor=false",
         "-C", str(repo), *args], env=env, stderr=subprocess.PIPE)


def git_text(repo, *args):
    return git_bytes(repo, *args).decode("utf-8").strip()


@contextmanager
def require_checkout_objects(label, commit):
    try:
        yield
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        raise ValueError(f"Cannot read local Git objects for {label} at locked commit {commit}; "
                         f"re-check out that exact commit in a fresh slim checkout (--source for packaging, "
                         f"-WindowSource for release); "
                         f"see {LOCK_GUIDE}") from exc


def prove_project(project, commit):
    ordinary(project, directory=True)
    if (Path(git_text(project, "rev-parse", "--show-toplevel")).resolve() != project.resolve()
            or git_text(project, "rev-parse", "HEAD") != commit):
        raise ValueError(f"Checkout does not contain locked public commit {commit} at {project.name}; "
                         f"re-check out that exact commit; see {LOCK_GUIDE}")


def verify_objects(source, lock, records):
    """Recompute provenance from the exact retained checkout; no network or source writes."""
    if not source:
        raise ValueError("Independent window requires the locked checkout (--window-source)")
    source = Path(source).absolute()
    for folder in (*reversed(source.parents), source, source / ".repo", source / ".repo/manifests"):
        ordinary(folder, directory=True)
    manifest_checkout = source / ".repo/manifests"
    commit = lock["manifest_commit"]
    with require_checkout_objects("the public manifest", commit):
        prove_project(manifest_checkout, commit)
        raw = git_bytes(manifest_checkout, "cat-file", "blob", f"{commit}:{MANIFEST_NAME}")
    if digest_lf(raw) != lock["manifest_sha256"]:
        raise ValueError("Independent window window.xml Git blob differs from the registered manifest")
    for path in PATCH_ROOTS:
        project = source / path
        for parent in project.parents:
            if parent == source:
                break
            ordinary(parent, directory=True)
        record = records[path]
        commit = record["commit"]
        with require_checkout_objects(path, commit):
            prove_project(project, commit)
            if git_text(project, "rev-parse", "--verify", commit + "^{tree}") != record["tree"]:
                raise ValueError(f"Independent window locked commit tree differs: {path}")
            if git_text(project, "cat-file", "-t", record["tree"]) != "tree":
                raise ValueError(f"Independent window locked object is not a tree: {path}")
    with require_checkout_objects(QEMU, records[QEMU]["commit"]):
        copying = git_bytes(source / QEMU, "cat-file", "blob", records[QEMU]["commit"] + ":COPYING")
    check_copying(io.BytesIO(copying), lock)


def check_checkout_inventory(source, expected):
    repo = source / ".repo"
    override = repo / "local_manifests"
    if override.exists() or override.is_symlink():
        ordinary(override, directory=True)
        if any(override.glob("*.xml")):
            raise ValueError("Local manifest overrides are not part of the pinned public build")
    active = repo / "manifest.xml"
    checkout = repo / "manifests"
    pinned = checkout / MANIFEST_NAME
    guide = (f"Effective Repo manifest is not the locked {MANIFEST_NAME}; "
             f"re-initialize the fresh checkout with repo init -m {MANIFEST_NAME}; see {LOCK_GUIDE}")
    if active.is_symlink():
        if active.resolve() != pinned.resolve():
            raise ValueError(guide)
    else:
        ordinary(active)
        try:
            xml = ET.parse(active).getroot()
        except ET.ParseError as exc:
            raise ValueError(guide) from exc
        include = list(xml)
        if (xml.tag != "manifest" or len(include) != 1 or include[0].tag != "include"
                or set(include[0].attrib) != {"name"} or len(include[0])):
            raise ValueError(guide)
        chosen = PurePosixPath(include[0].get("name").replace("\\", "/"))
        if (not chosen.parts or chosen.is_absolute() or ".." in chosen.parts
                or any(":" in part for part in chosen.parts) or (checkout / chosen).resolve() != pinned.resolve()):
            raise ValueError(guide)
    listing = repo / "project.list"
    ordinary(listing)
    paths = listing.read_text(encoding="utf-8").splitlines()
    if len(paths) != len(expected) or set(paths) != set(expected):
        raise ValueError("Repo checkout project set differs from the lock (extra, missing or duplicate projects)")


def check_copying(stream, lock):
    if digest_lf(stream.read(COPYING_MAX + 1)) != lock["qemu_copying_sha256"]:
        raise ValueError("GPL-2.0.txt/COPYING differs from the pinned QEMU full license")


def check_notice(stream, names):
    raw = stream.read(NOTICE_MAX + 1)
    if len(raw) > NOTICE_MAX:
        raise ValueError("Independent window NOTICE.csv is too large")
    try:
        rows = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        header = next(rows, ())
        name = "Binaries using the license"
        if header.count(name) != 1:
            raise ValueError(f"Independent window NOTICE.csv needs exactly one {name!r} column")
        column = header.index(name)
        covered = set()
        for row in rows:
            if not row:
                continue
            if len(row) != len(header):
                raise ValueError("Independent window NOTICE.csv has an invalid row width")
            covered.update(p.replace("\\", "/").removeprefix("./").casefold() for p in row[column].split())
    except (UnicodeError, csv.Error) as exc:
        raise ValueError("Independent window NOTICE.csv is not valid UTF-8 CSV") from exc
    casefolded = {n.casefold() for n in names}
    wanted = {n for n in casefolded if n.startswith("lib64/qt/")
              or (n.rsplit("/", 1)[-1].startswith("qt6") and n.endswith(".dll"))}
    missing = wanted - covered
    if missing:
        raise ValueError(f"Independent window NOTICE.csv is missing Qt paths: {', '.join(sorted(missing))}")
