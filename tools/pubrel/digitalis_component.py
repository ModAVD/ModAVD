"""Read the Windows Digitalis release as data; never execute its contents."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import tempfile
import zipfile

import component_pins as pins

DIRECTORY = "sdk/emulator/engine-next/digitalis"
METADATA = {"SHA256SUMS", "LICENSE", "NOTICE", "MANIFEST.txt", "SOURCES.json"}
MANAGER_SOURCE = "internal/emu/ksu/digitalis.go"
DIGEST = re.compile(r"[0-9a-f]{64}")
MAX_METADATA = 1 << 20
# Keep these limits and required paths in sync with the manager's internal/emu/ksu/digitalis.go.
MAX_SUMS = 16 << 10
MAX_SYSTEM = 32 << 20
REQUIRED_SYSTEM = {"system/lib64/libberberis_arm64.so", "system/bin/berberis_program_runner_binfmt_misc_arm64"}


def manager_digest(source):
    declarations = [line.strip() for line in source.splitlines()
                    if re.match(r'\s*(?:(?:const|var)\b\s*\(?\s*)?DigitalisDigest\b', line)]
    if not declarations:
        return None
    value = re.fullmatch(r'(?:const\s+)?DigitalisDigest\s*=\s*"([0-9a-f]{64})"\s*(?://.*)?', declarations[0])
    if len(declarations) != 1 or not value:
        raise ValueError(f"Digitalis: selected manager must declare exactly one literal DigitalisDigest in {MANAGER_SOURCE}")
    return value[1]


def check_pair(actual, wanted):
    if actual != wanted:
        raise ValueError(f"Digitalis SHA256SUMS SHA-256 {actual} differs from selected manager DigitalisDigest {wanted}")


@contextmanager
def checked_zip(path, expected):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"Digitalis release ZIP SHA-256 differs: {path.name}")
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            yield archive


def upstream_sources(raw):
    obj = json.loads(raw)
    if not isinstance(obj, dict) or not isinstance(obj.get("projects"), dict) or not obj["projects"]:
        raise ValueError("Digitalis SOURCES.json lacks upstream projects")
    entries = dict(obj["projects"])
    for key in ("manifest", "superproject"):
        if key in entries or key not in obj:
            raise ValueError(f"Digitalis SOURCES.json: missing or duplicate source {key}")
        entries[key] = obj[key]
    result = {}
    for key, entry in sorted(entries.items()):
        if not isinstance(entry, dict) or any(not isinstance(entry.get(k), str) for k in ("url", "commit")):
            raise ValueError(f"Invalid source record {key} in Digitalis SOURCES.json")
        url, commit = entry["url"], entry["commit"]
        if not (re.fullmatch(r"https://(?:github\.com|android\.googlesource\.com)/[A-Za-z0-9_/.-]+", url)
                and pins.COMMIT.fullmatch(commit) and re.fullmatch(r"[A-Za-z0-9_/.-]+", key)):
            raise ValueError("Invalid upstream project in Digitalis SOURCES.json")
        result[key] = (url, commit)
    return result


def inspect(archive, wanted):
    infos = archive.infolist()
    if not infos or len(infos) > 4096 or sum(i.file_size for i in infos) > 512 << 20:
        raise ValueError("Digitalis ZIP exceeds size or entry limits")
    entries, folded, parents = {}, set(), {}
    for info in infos:
        name = info.orig_filename
        parts = name.split("/")
        if (info.filename != name or name not in METADATA and not name.startswith("system/")
                or any(not re.fullmatch(r"[A-Za-z0-9_@.+-]+", part) or part.endswith(".")
                       or PureWindowsPath(part).is_reserved() for part in parts)):
            raise ValueError(f"Digitalis ZIP: unsafe or unexpected member {name!r}")
        mode = stat.S_IFMT(info.external_attr >> 16)
        # DOS directory and reparse bits; disallow Unix links, special files and encrypted entries.
        if (mode not in (0, stat.S_IFREG) or info.external_attr & 0x410 or info.flag_bits & 1
                or info.is_dir() or info.file_size < 1):
            raise ValueError(f"Digitalis ZIP: not a nonempty regular file: {name}")
        key = name.casefold()
        if key in folded or key in parents:
            raise ValueError(f"Digitalis ZIP: duplicate or conflicting name {name}")
        for i in range(1, len(parts)):
            parent = "/".join(parts[:i])
            if parent.casefold() in folded or parents.setdefault(parent.casefold(), parent) != parent:
                raise ValueError(f"Digitalis ZIP: conflicting parent in {name}")
        entries[name] = info
        folded.add(key)
    if not METADATA <= entries.keys() or any(entries[n].file_size > MAX_METADATA for n in METADATA):
        raise ValueError("Digitalis ZIP: missing or oversized metadata")
    if entries["SHA256SUMS"].file_size > MAX_SUMS:
        raise ValueError("Digitalis SHA256SUMS exceeds 16 KiB")
    raw = archive.read("SHA256SUMS")
    actual = hashlib.sha256(raw).hexdigest()
    if wanted is not None:
        check_pair(actual, wanted)
    rows = {}
    if not raw.endswith(b"\n"):
        raise ValueError("Digitalis SHA256SUMS must end with LF")
    for line in raw[:-1].decode("ascii").split("\n"):
        match = re.fullmatch(r"([0-9a-f]{64})  (system/[A-Za-z0-9_@.+/-]+)", line)
        if not match or match[2] in rows:
            raise ValueError("Digitalis SHA256SUMS: invalid or duplicate row")
        rows[match[2]] = match[1]
    if not rows or rows.keys() | METADATA != entries.keys():
        raise ValueError("Digitalis ZIP file set differs from SHA256SUMS and required metadata")
    if missing := REQUIRED_SYSTEM - rows.keys():
        raise ValueError(f"Digitalis SHA256SUMS missing required files: {sorted(missing)}")
    if sum(entries[name].file_size for name in rows) > MAX_SYSTEM:
        raise ValueError("Digitalis system files exceed 32 MiB uncompressed")
    files = {}
    for name in sorted(entries):
        with archive.open(entries[name]) as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if name in rows and digest != rows[name]:
            raise ValueError(f"Digitalis inner SHA-256 differs: {name}")
        files[name] = digest
    return {"digest": actual, "files": files, "upstream": upstream_sources(archive.read("SOURCES.json"))}


def stage(path, profile, parent):
    dest = pins.check_path(parent / DIRECTORY)
    if dest.exists():
        raise ValueError("Digitalis package destination is occupied")
    with checked_zip(path, profile["zip_sha256"]) as archive:
        actual = inspect(archive, profile["digest"])
        if actual["files"] != profile["files"]:
            raise ValueError("Digitalis ZIP changed since preflight")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            tree = Path(tmp) / "digitalis"
            for name in actual["files"]:
                target = tree / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(name) as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
            tree.rename(dest)


def verify_tree(tree, profile, wanted=None):
    target = pins.check_path(tree / DIRECTORY)
    if not profile:
        if target.exists():
            raise ValueError("Digitalis: undeclared package directory")
        return
    if not target.is_dir():
        raise ValueError("Digitalis: missing package directory")
    actual = {}
    for path in target.rglob("*"):
        pins.check_path(path)
        if path.is_file():
            with path.open("rb") as stream:
                actual[path.relative_to(target).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual.get("SHA256SUMS") != profile["digest"]:
        raise ValueError("Digitalis staged SHA256SUMS differs from preflight")
    if wanted is not None:
        check_pair(profile["digest"], wanted)
    if actual != profile["files"]:
        raise ValueError("Digitalis staged files differ from the verified component")


def notices(part):
    paths = ["./engine-next/digitalis/" + name for name in sorted(part["files"])]
    source = f"https://github.com/{part['release_repo']}/tree/{part['commit']}"
    note = "Digitalis is Apache-2.0; bundled Android sources have their own terms (including BSD). See digitalis/LICENSE, NOTICE and SOURCES.json."
    row = ["Digitalis translator", "https://www.apache.org/licenses/LICENSE-2.0", "Apache-2.0 and upstream notices",
           " ".join(paths), source, note]
    text = "\n".join(["Notices for file(s):", *paths, "The notices is included for the library: Digitalis translator",
                      note, f"Source: {source} ({part['tag']}).", ""])
    return text, row
