"""Offline provenance and notice checks for the independent Windows window."""
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import xml.etree.ElementTree as ET

import checks


MANIFEST_NAME = "manifests/window.xml"
QEMU = "external/qemu"
PATCH_ROOTS = {QEMU: "qemu", "hardware/google/gfxstream": "gfxstream", "external/crashpad": "crashpad"}
PROJECT_COUNT = 53
VERSION = r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
NOTICE_MAX = 8 * 1024 * 1024
COPYING_MAX = 128 * 1024


def is_match(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def digest_lf(raw):
    return hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()


def check_version(lock, version):
    if not is_match(VERSION, version):
        raise ValueError("Independent window requires an explicit numeric release version")
    if not isinstance(lock, dict):
        raise ValueError("Invalid independent window source lock")
    if lock.get("release_version") != version:
        raise ValueError(f"Independent window source lock is for release {lock.get('release_version')!r}, not {version}; "
                         "register this release's public window source and patch group first")


def read_lock(raw, manifest, version):
    lock = json.loads(raw, object_pairs_hook=checks.strict_json_pairs)
    if not isinstance(lock, dict) or type(lock.get("schema")) is not int or lock["schema"] != 1:
        raise ValueError("Invalid independent window source lock schema")
    check_version(lock, version)
    if (not is_match(r"[a-f0-9]{40}", lock.get("manifest_commit"))
            or not is_match(r"[a-f0-9]{64}", lock.get("qemu_copying_sha256"))
            or not isinstance(lock.get("projects"), list) or len(lock["projects"]) != PROJECT_COUNT):
        raise ValueError("Independent window source registration lacks the public 53-project lock")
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
    if (len(root.findall("project")) != PROJECT_COUNT or len(projects) != PROJECT_COUNT
            or set(records) != set(projects) or not PATCH_ROOTS.keys() <= records.keys()):
        raise ValueError("Independent window manifest/lock does not contain the exact 53-project set")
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
            group = found.get("patch_group")
            if (not is_match(r"[a-f0-9]{40}", found.get("tree"))
                    or not is_match(r"(?:window/)?" + PATCH_ROOTS[name] + r"/[A-Za-z0-9][A-Za-z0-9_.-]*", group)):
                raise ValueError(f"Invalid independent window patch/source registration: {name}")
            if name == QEMU:
                # 0.53 was recovered from the Classic source offer. New
                # independent windows follow the existing window/ series convention.
                legacy = version == "0.53.0" and group == "qemu/0.53.0"
                if not legacy and group != f"window/qemu/{version}":
                    raise ValueError(f"Independent window QEMU patch group {group!r} does not match release {version}")
        elif "patch_group" in found or "tree" in found:
            raise ValueError(f"Unexpected patch/source registration: {name}")
    return lock, records


def ordinary(path, *, directory=False):
    st = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(st.st_mode) or getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Not an ordinary {'directory' if directory else 'file'}: {path}")


def git_bytes(repo, *args):
    # Never fetch a missing promisor object or resolve a local replacement.
    env = {k: v for k, v in os.environ.items()
           if k not in ("GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
                        "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_REPLACE_REF_BASE")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
    return subprocess.check_output(
        ["git", "--no-optional-locks", "--no-replace-objects", "-c", "core.fsmonitor=false",
         "-C", str(repo), *args], env=env)


def git_text(repo, *args):
    return git_bytes(repo, *args).decode("utf-8").strip()


def prove_project(project, commit):
    ordinary(project, directory=True)
    if (Path(git_text(project, "rev-parse", "--show-toplevel")).resolve() != project.resolve()
            or git_text(project, "rev-parse", "HEAD") != commit):
        raise ValueError(f"Checkout does not contain the locked public commit at {project.name}")


def verify_objects(source, lock, records):
    """Recompute provenance from the exact retained checkout; no network or source writes."""
    if not source:
        raise ValueError("Independent window requires the locked checkout (--window-source)")
    source = Path(source).absolute()
    for folder in (*reversed(source.parents), source, source / ".repo", source / ".repo/manifests"):
        ordinary(folder, directory=True)
    manifest_checkout = source / ".repo/manifests"
    commit = lock["manifest_commit"]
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
        prove_project(project, record["commit"])
        if git_text(project, "rev-parse", "--verify", record["commit"] + "^{tree}") != record["tree"]:
            raise ValueError(f"Independent window locked commit tree differs: {path}")
        if git_text(project, "cat-file", "-t", record["tree"]) != "tree":
            raise ValueError(f"Independent window locked tree object is not available: {path}")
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
    pinned = repo / "manifests" / MANIFEST_NAME
    if active.is_symlink():
        if active.resolve() != pinned.resolve():
            raise ValueError("Effective Repo manifest is not the locked window.xml")
    else:
        ordinary(active)
        try:
            xml = ET.parse(active).getroot()
        except ET.ParseError as exc:
            raise ValueError("Effective Repo manifest is not the locked window.xml") from exc
        include = list(xml)
        if (xml.tag != "manifest" or len(include) != 1 or include[0].tag != "include"
                or include[0].attrib != {"name": MANIFEST_NAME} or len(include[0])):
            raise ValueError("Effective Repo manifest is not the locked window.xml")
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
