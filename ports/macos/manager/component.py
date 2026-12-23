"""Fixed layout of the independently released Apple Silicon Manager component."""

import hashlib
import json
from pathlib import Path
import plistlib
import re
import shutil
import stat
import struct
import subprocess
import sys
import zipfile


SCHEMA = 4
PLATFORM = "macos-arm64"
RECEIPT = ".modavd-manager-build.json"
CHECKSUMS = "SHA256SUMS.json"
APP = "ModAVD.app"
PLIST = APP + "/Contents/Info.plist"
CLI = "tools/modavd"
CLI_IDENTIFIER = "org.modavd.cli"
GUI = "tools/modavd-manager"
ENTRY = APP + "/Contents/MacOS/ModAVD"
PROGRAMS = frozenset((CLI, GUI, ENTRY))
FILES = PROGRAMS | {PLIST, APP + "/Contents/_CodeSignature/CodeResources", "LICENSE", "NOTICE", RECEIPT, CHECKSUMS}
DIRS = {p.as_posix() for name in FILES for p in Path(name).parents if p != Path(".")}
SHA = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
TAG = re.compile(r"v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")
LIMIT = 192 << 20


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def asset_name(tag):
    need(isinstance(tag, str) and TAG.fullmatch(tag) and not tag.startswith("v0."), "Invalid Manager component tag")
    return f"ModAVDManager-{tag[1:]}-{PLATFORM}.zip"


def unique_pairs(items):
    result = {}
    for key, value in items:
        need(key not in result, f"Duplicate Manager JSON field: {key}")
        result[key] = value
    return result


def read_json(path):
    result = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_pairs)
    need(isinstance(result, dict), f"Manager component expected a JSON object: {path.name}")
    return result


def validate_mode(name, mode):
    need(stat.S_ISREG(mode) and mode & 0o400 and not (mode & 0o7022)
         and (bool(mode & 0o100) if name in PROGRAMS else not mode & 0o111),
         f"Invalid Manager component file type or permissions: {name}")


def check_size(name, size):
    need(0 < size <= (LIMIT if name in PROGRAMS else 2 << 20), f"Invalid Manager file size: {name}")


def check_tree(root):
    need(not root.is_symlink() and root.is_dir(), "Manager payload is not a real directory")
    found = set()
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode) and name in DIRS:
            continue
        need(name in FILES, f"Unexpected Manager payload path: {name}")
        validate_mode(name, mode)
        check_size(name, path.stat().st_size)
        found.add(name)
    need(found == FILES, "Missing Manager payload files: " + ", ".join(sorted(FILES - found)))


def check_metadata(root, receipt, tag, state, builder, expected_builder=None):
    """Match the receipt to the frozen Manager source; the checkout's development version is not M."""
    asset_name(tag)
    need(type(receipt.get("schema")) is int and receipt["schema"] == SCHEMA, "Expected Manager component receipt schema 4")
    expected = {"component": "manager", "tag": tag, "managerVersion": tag[1:], "platform": PLATFORM,
                "upstream": builder.UPSTREAM, "builderRepo": "ModAVD/ModAVD", "checks": "test-and-vet",
                "signature": "ad-hoc-integrity", "appNotarized": False, "notarySubmission": None,
                **{k: state[k] for k in ("revision", "tree", "protocol")}}
    need(not ({"version", "build"} & set(receipt))
         and all(k in receipt and type(receipt[k]) is type(v) and receipt[k] == v for k, v in expected.items())
         and isinstance(receipt.get("builderCommit"), str) and COMMIT.fullmatch(receipt["builderCommit"])
         and (expected_builder is None or expected_builder == receipt["builderCommit"])
         and isinstance(receipt.get("toolchain"), str)
         and re.fullmatch(r"go[0-9]+\.[0-9]+\.[0-9]+", receipt["toolchain"]),
         "Manager component receipt differs from its frozen tag, source, builder or platform")
    builder.validate_guest_receipts(receipt.get("guestPayloads"))
    built = receipt.get("builtBinarySha256")
    need(isinstance(built, dict) and set(built) == {"modavd", "modavd-manager"}
         and all(isinstance(s, str) and SHA.fullmatch(s) for s in built.values()), "Invalid unsigned Manager binary identities")
    info = plistlib.loads((root / PLIST).read_bytes())
    need(isinstance(info, dict) and all(info.get(k) == v for k, v in {
        "CFBundleIdentifier": "org.modavd.manager", "CFBundleExecutable": "ModAVD", "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": tag[1:], "CFBundleVersion": tag[1:], "LSMinimumSystemVersion": "13.0",
    }.items()), "Manager component plist differs from its frozen version or identity")
    hashes = read_json(root / CHECKSUMS)
    need(set(hashes) == FILES - {CHECKSUMS}, "Manager checksum inventory is incomplete or has unexpected paths")
    for name, value in hashes.items():
        need(isinstance(value, str) and SHA.fullmatch(value) and sha(root / name) == value, f"Manager file SHA256 mismatch: {name}")


def native(root, version, protocol, *, probe):
    need(sys.platform == "darwin", "Native Manager component verification requires macOS")
    for name in PROGRAMS:
        with (root / name).open("rb") as stream:
            header = stream.read(32)
        need(len(header) == 32 and struct.unpack_from("<III", header)[0:2] == (0xFEEDFACF, 0x0100000C)
             and struct.unpack_from("<I", header, 12)[0] == 2, f"Manager must be a thin ARM64 Mach-O executable: {name}")
        build = subprocess.run(["/usr/bin/xcrun", "vtool", "-show-build", root / name], check=True,
                               text=True, capture_output=True, timeout=30).stdout
        need(re.search(r"^\s*platform\s+MACOS\s*$", build, re.M | re.I)
             and re.search(r"^\s*minos\s+13\.0(?:\.0)?\s*$", build, re.M), f"Incorrect macOS deployment target: {name}")
    for name, identifier in ((CLI, CLI_IDENTIFIER), (GUI, "org.modavd.manager-cli"), (APP, "org.modavd.manager")):
        target = root / name
        options = ["--deep"] if name == APP else []
        subprocess.run(["/usr/bin/codesign", "--verify", *options, "--strict", target], check=True, timeout=60)
        details = subprocess.run(["/usr/bin/codesign", "--display", "--verbose=4", target], check=True,
                                 capture_output=True, text=True, timeout=30).stderr.splitlines()
        need("Signature=adhoc" in details and "Identifier=" + identifier in details,
             f"Manager requires its own ad-hoc integrity signature: {name}")
    if probe:
        for name, args in ((CLI, ["version", "--json"]), (GUI, ["__version"]), (ENTRY, ["__version"])):
            result = subprocess.run([root / name, *args], check=True, capture_output=True, text=True, timeout=30)
            reply = json.loads(result.stdout)
            need(reply.get("ok") is True and reply.get("data", {}).get("version") == version
                 and type(reply["data"].get("protocol")) is int and reply["data"]["protocol"] == protocol,
                 f"Packaged Manager version/protocol mismatch: {name}")


def verify(root, tag, state, builder, *, expected_builder=None, probe=False):
    check_tree(root)
    receipt = read_json(root / RECEIPT)
    check_metadata(root, receipt, tag, state, builder, expected_builder)
    native(root, tag[1:], state["protocol"], probe=probe)
    return receipt


def pack(root, dest):
    """No AppleDouble, resource forks or links: the checked bundle has embedded Mach-O signatures."""
    check_tree(root)
    if sys.platform == "darwin":
        for path in (root, *root.rglob("*")):
            keys = subprocess.run(["/usr/bin/xattr", path], capture_output=True, check=True, timeout=30).stdout.splitlines()
            need(not any(key.startswith(b"com.apple.cs.") or key == b"com.apple.ResourceFork" for key in keys),
                 "Manager ZIP cannot discard signing attributes: " + path.name)
    with zipfile.ZipFile(dest, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(FILES):
            archive.write(root / name, name)


def unpack(archive, root):
    """Accept only the builder's exact leaf files; do not delegate path/mode handling to extractall."""
    with zipfile.ZipFile(archive) as source:
        entries = source.infolist()
        need(len(entries) == len(FILES) and {e.orig_filename for e in entries} == FILES, "Unexpected or missing Manager ZIP members")
        need(sum(e.file_size for e in entries) <= 512 << 20, "Manager component exceeds the unpack limit")
        for entry in entries:
            need(entry.filename == entry.orig_filename and entry.create_system == 3 and not entry.flag_bits & 1
                 and entry.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
                 "Unsupported Manager ZIP member: " + entry.filename)
            validate_mode(entry.filename, entry.external_attr >> 16)
            check_size(entry.filename, entry.file_size)
        root.mkdir()  # Never extract over an existing directory.
        for entry in entries:
            target = root / entry.filename
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.open(entry) as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst, length=1 << 20)
            need(target.stat().st_size == entry.file_size, "Incomplete Manager ZIP member: " + entry.filename)
            target.chmod(stat.S_IMODE(entry.external_attr >> 16))
