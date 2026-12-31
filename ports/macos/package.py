#!/usr/bin/env python3
"""Assemble a new macOS ARM64 package from checked local inputs; never update an installation."""

from __future__ import annotations

import argparse
import base64
import ctypes
import datetime as dt
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import plistlib
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile
from xml.parsers.expat import ExpatError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tools/pubrel"))
import component_pins as pins
sys.path.insert(0, str(ROOT / "ports/macos"))
from manager import component as mgr_component

RESERVE = 20 * 1024**3
MARKER = ".modavd-macos-package.json"
MANIFEST = "PACKAGE-MANIFEST.json"
SDK_CATALOGUE = "provenance/runtime/sdk-catalogue.json"
PLATFORM = "macos-arm64"
CORE_RECEIPT = "modavd-macos-core-v1"
CORE_PROJECTS = ("external/qemu", "hardware/google/gfxstream", "external/crashpad")
QEMU = ("qemu/darwin-aarch64/qemu-system-aarch64", "qemu/darwin-aarch64/qemu-system-aarch64-headless")
HVF = "com.apple.security.hypervisor"
PROGRAM_DIRS = ("sdk/emulator", "tools", "ModAVD.app", "provenance", "licenses")
LEGACY_DIRS = ("sdk", "tools", "ModAVD.app", "components", "provenance", "licenses")
INVENTORY_SCHEMA = 3
PAYLOAD_FILES = (MARKER, "README.zh-CN.txt", "modavd-manifest.json")
SIGNATURE_XATTRS = frozenset(("com.apple.cs.CodeDirectory", "com.apple.cs.CodeRequirements",
                             "com.apple.cs.CodeSignature", "com.apple.cs.CodeEntitlements"))
# Only the 37.3 SDK test payload carries the alternate requirement.
# Keep the release package allowlist unchanged.
SDK_37_3_SIGNATURE_XATTRS = SIGNATURE_XATTRS | {"com.apple.cs.CodeRequirements-1"}
LAUNCHER_LICENSE = "app-list-LICENSE.txt"
LAUNCHER_LICENSE_SHA256 = "31d2bdde09dfc4b04a16ff211e473c936029c1fd32c550f37e74269a7c91db42"
LIBC = ctypes.CDLL(None, use_errno=True) if sys.platform in ("darwin", "linux") else None
if sys.platform == "darwin":
    for name, arguments in (
        ("listxattr", (ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int)),
        ("getxattr", (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_int)),
        ("setxattr", (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_int)),
        ("removexattr", (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int)),
    ):
        function = getattr(LIBC, name)
        function.argtypes = arguments
        function.restype = ctypes.c_ssize_t if name in ("listxattr", "getxattr") else ctypes.c_int


def fail(message):
    raise RuntimeError(message)


def xattr_result(result, path):
    if result < 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(path))
    return result


def list_xattrs(path):
    if sys.platform != "darwin":
        return os.listxattr(path, follow_symlinks=False)
    size = xattr_result(LIBC.listxattr(os.fsencode(path), None, 0, 1), path)
    if size > 65536:
        fail("Extended attribute names exceed 64 KiB: " + str(path))
    if not size:
        return []
    buffer = ctypes.create_string_buffer(size)
    length = xattr_result(LIBC.listxattr(os.fsencode(path), buffer, size, 1), path)
    return [os.fsdecode(name) for name in buffer.raw[:length].split(b"\0") if name]


def get_xattr(path, name):
    if sys.platform != "darwin":
        return os.getxattr(path, name, follow_symlinks=False)
    args = (os.fsencode(path), os.fsencode(name))
    size = xattr_result(LIBC.getxattr(*args, None, 0, 0, 1), path)
    if size > 1 << 20:
        fail("Code signature attribute exceeds 1 MiB: " + str(path))
    buffer = ctypes.create_string_buffer(size)
    length = xattr_result(LIBC.getxattr(*args, buffer, size, 0, 1), path)
    if length != size:
        fail("Extended attribute changed while reading: " + str(path))
    return buffer.raw[:length]


def set_xattr(path, name, value):
    if sys.platform != "darwin":
        return os.setxattr(path, name, value, follow_symlinks=False)
    buffer = ctypes.create_string_buffer(value)
    xattr_result(LIBC.setxattr(os.fsencode(path), os.fsencode(name), buffer, len(value), 0, 1), path)


def remove_xattr(path, name):
    if sys.platform != "darwin":
        return os.removexattr(path, name, follow_symlinks=False)
    xattr_result(LIBC.removexattr(os.fsencode(path), os.fsencode(name), 1), path)


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def contains(path, needle):
    tail = b""
    with path.open("rb") as source:
        while chunk := source.read(1 << 20):
            if needle in tail + chunk:
                return True
            tail = chunk[-len(needle):]
    return False


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def space(path, additional=0):
    while not path.exists():
        path = path.parent
    free = shutil.disk_usage(path).free
    if free - additional < RESERVE:
        fail(f"Space stopped: {free / 1024**3:.1f} GiB free, {additional / 1024**3:.1f} GiB next; retain 20 GiB")
    return free


def relative_name(name):
    value = PurePosixPath(name)
    if (not name or value.as_posix() != name or value.is_absolute() or ".." in value.parts or
            "\\" in name or name == "." or any(ord(c) < 32 or ord(c) > 126 for c in name)):
        fail(f"Unsafe/non-ASCII payload path: {name!r}")
    return Path(*value.parts)


def entries(root, boundary=None):
    """Inspect without following directory links; a link must stay inside its unit."""
    boundary = (boundary or root).resolve()
    for parent, directories, files in os.walk(root, followlinks=False,
                                            onerror=lambda error: fail(f"Cannot read input: {error}")):
        directories.sort()
        for name in sorted(directories + files):
            path = Path(parent) / name
            relative_name(path.relative_to(root).as_posix())
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                target = os.readlink(path)
                if (not target or len(target) > 4096 or os.path.isabs(target) or "\\" in target or
                        any(ord(c) < 32 or ord(c) > 126 for c in target) or
                        not path.resolve(strict=True).is_relative_to(boundary)):
                    fail(f"External/absolute link rejected: {path} -> {target}")
                # Each intermediate '..' must stay within the unit too.
                current = path.parent
                for part in PurePosixPath(target).parts:
                    current = current.parent if part == ".." else current / part
                    if not current.resolve(strict=True).is_relative_to(boundary):
                        fail(f"Link escapes its unit: {path}")
            elif not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)) or stat.S_IMODE(mode) & ~0o777:
                fail(f"Special file/permissions rejected: {path}")
            yield path


def signature_xattrs(path):
    if sys.platform != "darwin":
        return {}
    names = list_xattrs(path)
    unsupported = sorted(n for n in names if n.startswith("com.apple.cs.") and n not in SIGNATURE_XATTRS)
    if unsupported:
        fail(f"Unsupported code signature attributes: {path} ({unsupported!r})")
    result = {}
    for name in sorted(set(names) & SIGNATURE_XATTRS):
        value = get_xattr(path, name)
        if len(value) > 1 << 20:
            fail("Code signature attribute exceeds 1 MiB")
        result[name] = base64.b64encode(value).decode("ascii")
    return result


def require_executable_file(path):
    if path.is_symlink() or not path.is_file() or not path.stat().st_mode & 0o111:
        fail(f"Missing real ARM64 executable: {path}")


def macho_format(path):
    """Classify the header before asking lipo to resolve a universal binary."""
    with path.open("rb") as source:
        header = source.read(32)
    magic = header[:4]
    if magic in (b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe"):
        fail(f"32-bit Mach-O is unsupported: {path}")
    if magic in (b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf"):
        endian = "<" if magic == b"\xcf\xfa\xed\xfe" else ">"
        if len(header) < 32 or struct.unpack_from(endian + "I", header, 4)[0] != 0x0100000C:
            fail(f"Mach-O lacks ARM64 code or has an invalid header: {path}")
        return "thin"
    if magic in (b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca", b"\xbe\xba\xfe\xca"):
        fail(f"Unsupported fat Mach-O format: {path}")
    return "fat" if magic == b"\xca\xfe\xba\xbe" else None


def macho(path):
    kind = macho_format(path)
    if kind != "fat":
        return kind == "thin"
    result = subprocess.run(["/usr/bin/lipo", "-archs", str(path)], capture_output=True, timeout=30)
    if result.returncode == 0:
        if not any(arch == b"arm64" or arch.partition(b".")[0] == b"arm64e" for arch in result.stdout.split()):
            fail(f"Mach-O lacks ARM64 code: {path}")
        return True
    if path.suffix == ".class":
        kind = subprocess.run(["/usr/bin/file", "-b", str(path)], capture_output=True, check=True, timeout=30)
        if kind.stdout.startswith(b"compiled Java class data,"):
            return False
    fail(f"Invalid fat Mach-O header: {path}")


def arm64_executable(path):
    require_executable_file(path)
    if not macho(path):
        fail(f"Missing real ARM64 executable: {path}")


def verify_hypervisor_slice(path, name, arch):
    result = subprocess.run(["/usr/bin/codesign", "--display", "--arch", arch,
                             "--entitlements", "-", "--xml", path], capture_output=True, timeout=30)
    if result.returncode != 0 or b"invalid entitlements blob" in result.stderr:
        detail = result.stderr[:8192].decode(errors="replace").strip()
        fail(f"Cannot inspect {arch.upper()} signing entitlements for {name}: {detail}")
    try:
        values = plistlib.loads(result.stdout) if result.stdout else {}
    except (plistlib.InvalidFileException, ValueError, ExpatError):
        fail(f"Cannot decode {arch.upper()} signing entitlements for {name}")
    if not isinstance(values, dict) or values.get(HVF) is not True:
        fail(f"Missing {arch.upper()} {HVF} entitlement on {name}")


def verify_hypervisor(emulator, executables=QEMU):
    """Each Apple Silicon slice of every QEMU carries its own entitlements."""
    if sys.platform != "darwin":
        fail("Signature verification requires macOS")
    for name in executables:
        path = emulator / name
        # QEMU requires an explicit arm64 slice. Read the architecture list once,
        # including for thin binaries, where the Mach-O CPU family alone is insufficient.
        require_executable_file(path)
        if not macho_format(path):
            fail(f"QEMU is not a Mach-O executable: {name}")
        result = subprocess.run(["/usr/bin/lipo", "-archs", path], capture_output=True, timeout=30)
        if result.returncode:
            fail(f"Cannot list QEMU architectures for {name}: {result.stderr[:8192].decode(errors='replace').strip()}")
        arches = result.stdout.split()
        if b"arm64" not in arches:
            fail(f"Missing required ARM64 slice on {name}")
        verify_hypervisor_slice(path, name, "arm64")
        if any(arch.partition(b".")[0] == b"arm64e" for arch in arches):
            verify_hypervisor_slice(path, name, "arm64e")


def verify_signatures(directory, bundle=False):
    if sys.platform != "darwin":
        fail("Signature verification requires macOS")
    deadline = time.monotonic() + 120
    targets = [p for p in entries(directory) if p.is_file() and not p.is_symlink() and macho(p)]
    if bundle:
        targets.append(directory)
    for target in targets:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            fail("Code signature verification exceeded two minutes")
        result = subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(target)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=min(30, remaining))
        if result.returncode:
            fail(f"Signature integrity failed: {target}: {result.stderr[:8192].decode(errors='replace')}")


def properties(path):
    result = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = (s.strip() for s in line.split("=", 1))
            if key in result:
                fail("Duplicate source.properties key: " + key)
            result[key] = value
    return result


def component_inputs(args):
    return args.components_dir or args.component_cache or (args.output.parent / "component-cache")


def release_records(args):
    if not hasattr(args, "_release_records"):
        args._release_records = pins.component_resolution(args, args.version, historical=True)["components"]
    return args._release_records


def optional_apks(args):
    names = [name for name in ("ime", "launcher")
             if getattr(args, f"{name}_apk") or getattr(args, f"include_{name}")]
    selected = {}
    args._selected_apk_releases = {}
    if not names:
        return selected
    records = release_records(args)
    pins.report_overrides({name: records[name] for name in names})
    for name in names:
        given = getattr(args, f"{name}_apk")
        pin = records[name]
        args._selected_apk_releases[name] = pin
        filename, path = next(iter(pins.ensure_assets(
            component_inputs(args),
            name, pin, offline=bool(args.components_dir),
        ).items()))
        if given and (not given.is_file() or digest(given) != digest(path)):
            fail(f"{name}: supplied APK differs from the selected release attachment")
        code = pins.apk_manifest_version_code(path)
        version = pin["tag"].removeprefix("v")
        if name == "launcher":
            if code != int(pins.LAUNCHER_ASSET.fullmatch(filename)[1]):
                fail("Launcher APK versionCode differs from the release filename")
            check_launcher(path)
        elif code != pins.apk_code(version):
            fail("IME APK versionCode differs from the selected tag")
        selected[name] = (path, {"repo": pin["repo"], "version": version, "version_code": code,
                                 "files": {"components/" + filename: {
                                     "size": path.stat().st_size, "sha256": digest(path)}}})
    return selected


def check_launcher(path):
    if digest(ROOT / "ports/macos/licenses" / LAUNCHER_LICENSE) != LAUNCHER_LICENSE_SHA256:
        fail("Launcher license differs from the reviewed MIT text")
    with zipfile.ZipFile(path) as apk:
        if "classes.dex" not in apk.namelist():
            fail("Launcher APK lacks classes.dex")
        for member in apk.infolist():
            if member.filename.startswith("lib/") or member.filename.lower().endswith((".so", ".dll", ".dylib")):
                fail("Launcher contains unexpected native code")
            if not member.is_dir():
                with apk.open(member) as source:
                    if source.read(4) == b"\x7fELF":
                        fail("Launcher contains unexpected ELF code")


def verify_receipt(directory, files):
    if directory.is_symlink() or not directory.is_dir() or not isinstance(files, dict):
        fail(f"Receipt requires a real component directory and file map: {directory}")
    actual = {p.relative_to(directory).as_posix() for p in entries(directory) if not p.is_dir() or p.is_symlink()}
    if actual != set(files):
        fail(f"Input file set differs from receipt: {directory}")
    for name, expected in files.items():
        path = directory / relative_name(name)
        if isinstance(expected, dict):
            if expected.get("type") == "symlink":
                target = os.readlink(path) if path.is_symlink() else None
                if not isinstance(target, str) or target != expected.get("target") or hashlib.sha256(target.encode()).hexdigest() != expected.get("sha256"):
                    fail(f"Receipt link mismatch: {path}")
                continue
            if expected.get("type") != "file" or expected.get("mode") != stat.S_IMODE(path.lstat().st_mode):
                fail(f"Receipt type/mode mismatch: {path}")
            expected = expected.get("sha256", "")
        if path.is_symlink() or not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected) or digest(path) != expected:
            fail(f"Receipt SHA256 mismatch: {path}")


def manager_module():
    from manager import build
    return build


def check_core(emulator, profile, build_id, builder):
    if emulator.is_symlink() or not emulator.is_dir():
        fail("Core must be a real directory")
    for name in ("emulator", "qemu-img"):
        arm64_executable(emulator / name)
    verify_hypervisor(emulator)
    if (emulator / "source.properties").is_symlink():
        fail("Linked core properties are unsupported")
    props = properties(emulator / "source.properties")
    if profile == "official-validation":
        if props.get("Pkg.BuildId") != "16740729" or props.get("Pkg.Revision") not in ("37.2.13", "37.2.13.0"):
            fail("official-validation requires unchanged official emulator 37.2.13 / build 16740729")
    else:
        if props.get("Pkg.BuildId") != builder.core_build_id(build_id) or not props.get("Pkg.Revision"):
            fail("Custom core BuildId must already match --build; it is never rewritten")
        headless = emulator / QEMU[1]
        if not contains(headless, b"free-page-reporting"):
            fail("Custom core lacks the free-page-reporting capability marker")
    for name in ("NOTICE.txt", "NOTICE.csv"):
        if (emulator / name).is_symlink() or not (emulator / name).is_file() or not (emulator / name).stat().st_size:
            fail("Core lacks license inventory: " + name)
    return props


def core_state(emulator):
    # Guard the interval between hashing and checking signatures without
    # reading the entire emulator a second time. Never persist this snapshot.
    if emulator.is_symlink() or not emulator.is_dir():
        fail("Core must be a real directory")
    def stamp(path):
        st = path.lstat()
        return (st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    return {p: stamp(p) for p in (emulator, *entries(emulator))}


def core_files(emulator, *, verified=None):
    if signature_xattrs(emulator):
        fail("Expected a file-based core bundle signature")
    files, folded = {}, set()
    for path in entries(emulator):
        name = path.relative_to(emulator).as_posix()
        if name.lower() in folded:
            fail("Case-ambiguous core entry: " + name)
        folded.add(name.lower())
        if path.is_symlink():
            target = os.readlink(path)
            files[name] = {"type": "symlink", "target": target, "sha256": hashlib.sha256(target.encode()).hexdigest()}
        elif path.is_dir():
            if signature_xattrs(path):
                fail("Directory signatures cannot travel in an update: " + name)
        else:
            mode = stat.S_IMODE(path.stat().st_mode)
            if verified is None:
                sha = digest(path)
            else:
                # Only verify() supplies its freshly computed inventory.
                item = verified.get("sdk/emulator/" + name)
                if not item or item.get("type") != "file" or item["mode"] != mode or item["bytes"] != path.stat().st_size:
                    fail("Core file differs from the verified package: " + name)
                sha = item["sha256"]
            files[name] = {"type": "file", "mode": mode, "sha256": sha}
    return files


def verify_core_receipt(emulator, receipt, props, *, verified=None):
    if (not isinstance(receipt, dict) or not isinstance(receipt.get("source"), dict)
            or not receipt["source"] or not isinstance(receipt.get("files"), dict) or not receipt["files"]):
        fail("Core receipt requires source identity and complete files")
    if "format" not in receipt:
        # A damaged versioned receipt must not opt into the historical schema.
        if set(receipt) != {"source", "files"} or {"manifestSha256", "buildRecordSha256"} & receipt["source"].keys():
            fail("Core receipt without format contains versioned fields")
        actual = core_files(emulator, verified=verified)
        for name, expected in receipt["files"].items():
            if isinstance(expected, str) and actual.get(name, {}).get("type") == "file":
                actual[name] = actual[name]["sha256"]
        if actual != receipt["files"]:
            fail("Legacy core receipt differs from the signed file map")
        return
    source = receipt["source"]
    projects = source.get("projects")
    if (set(receipt) != {"format", "platform", "buildId", "revision", "source", "files"}
            or receipt["format"] != CORE_RECEIPT or receipt["platform"] != PLATFORM
            or receipt["buildId"] != props["Pkg.BuildId"] or receipt["revision"] != props["Pkg.Revision"]
            or set(source) != {"projects", "manifestSha256", "buildRecordSha256"}
            or not isinstance(projects, dict) or "external/qemu" not in projects
            or projects.keys() - set(CORE_PROJECTS)
            or any(not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{40}", v) or v == "0" * 40
                   for v in projects.values())
            or any(not isinstance(source[k], str) or not re.fullmatch(r"[0-9a-f]{64}", source[k])
                   for k in ("manifestSha256", "buildRecordSha256"))):
        fail("Core receipt source or build identity mismatch")
    if receipt["files"] != core_files(emulator, verified=verified):
        fail("Core receipt differs from the signed file map")


def validate_manager(manager, source, revision, version, build_id, pin=None):
    builder = manager_module()
    state = builder.source_state(source, revision)
    if pin:
        if revision != pin["commit"]:
            fail("Manager SDK source commit differs from the frozen Manager release")
        receipt = mgr_component.verify(manager, pin["tag"], state, builder,
                                       expected_builder=builder.manager_builder_pin(source, pin["commit"]))
        if receipt["toolchain"] != builder.pinned_go(source):
            fail("Manager component toolchain differs from the frozen source")
    else:
        receipt = mgr_component.read_json(manager / builder.RECEIPT)
        if (receipt.get("schema") != builder.RECEIPT_SCHEMA or receipt.get("upstream") != builder.UPSTREAM or
                receipt.get("platform") != PLATFORM or receipt.get("version") != version or
                type(receipt.get("build")) is not type(build_id) or receipt["build"] != build_id or
                any(receipt.get(k) != v for k, v in state.items())):
            fail("Manager receipt differs from the exact source/platform/package identity; rebuild with manager/build.py")
        builder.validate_guest_receipts(receipt.get("guestPayloads"))
        binaries = receipt.get("builtBinarySha256", {})
        if (set(binaries) != {"modavd", "modavd-manager"} or
                any(not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value) for value in binaries.values())):
            fail("Manager receipt lacks the built host executable identities")
        checksums = mgr_component.read_json(manager / "SHA256SUMS.json")
        verify_receipt(manager, {**checksums, "SHA256SUMS.json": digest(manager / "SHA256SUMS.json")})
        for name in ("tools/modavd", "tools/modavd-manager", "ModAVD.app/Contents/MacOS/ModAVD"):
            arm64_executable(manager / name)
        info = plistlib.loads((manager / "ModAVD.app/Contents/Info.plist").read_bytes())
        if (info.get("CFBundleExecutable") != "ModAVD" or info.get("CFBundleShortVersionString") != state["managerVersion"] or
                info.get("CFBundleVersion") != version):
            fail("Manager plist and build receipt disagree")
    verify_signatures(manager)
    verify_signatures(manager / "ModAVD.app", bundle=True)
    return receipt


def validate_inputs(args):
    emulator, manager, runtime = args.emulator, args.manager, args.runtime_root
    for directory in (manager, runtime):
        if directory.is_symlink() or not directory.is_dir():
            fail(f"Input is not a real directory: {directory}")
    builder = manager_module()
    version, build_id = builder.package_identity(args.version, args.build)
    props = check_core(emulator, args.profile, build_id, builder)
    if args.profile == "custom" and args.core_receipt is None:
        fail("Custom builds require --core-receipt with source identity and complete file hashes")
    core = {"profile": args.profile, "sourceProperties": props,
            "identity": "local-signed-input" if args.profile == "official-validation" else "custom-build-receipt"}
    if args.core_receipt:
        if args.core_receipt.is_symlink() or not args.core_receipt.is_file():
            fail("Expected a regular core receipt")
        receipt = mgr_component.read_json(args.core_receipt)
        verify_core_receipt(emulator, receipt, props)
        core["receipt"] = receipt
    receipt = validate_manager(args.manager, args.manager_source, args.manager_revision, version, build_id,
                               args._manager_release if args.manager_component else None)
    args._selected_apks = optional_apks(args)
    verify_signatures(emulator, bundle=args.profile == "custom")
    return version, build_id, core, receipt


def copy_file(source, destination, stats):
    before = source.stat()
    space(destination.parent)
    attributes = signature_xattrs(source)
    cloned = False
    if sys.platform == "darwin":
        clonefile = LIBC.clonefile
        clonefile.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int)
        clonefile.restype = ctypes.c_int
        cloned = clonefile(os.fsencode(source), os.fsencode(destination), 0) == 0
    if cloned:
        stats["clonedFiles"] += 1
    else:
        if os.path.lexists(destination):
            fail(f"Copy destination already exists: {destination}")
        space(destination.parent, before.st_size)
        with source.open("rb") as src, destination.open("xb") as dst:
            while chunk := src.read(16 << 20):
                space(destination.parent, len(chunk))
                dst.write(chunk)
        stats["copiedFiles"] += 1
    shutil.copystat(source, destination)
    if sys.platform == "darwin":
        for name in list_xattrs(destination):
            if name not in SIGNATURE_XATTRS:
                remove_xattr(destination, name)
        for name, encoded in attributes.items():
            set_xattr(destination, name, base64.b64decode(encoded))
    after = source.stat()
    if ((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) !=
            (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns) or
            digest(source) != digest(destination) or signature_xattrs(source) != attributes or
            signature_xattrs(destination) != attributes):
        fail(f"Input changed while copying: {source}")
    space(destination.parent)


def copy_tree(source, destination, stats):
    destination.mkdir(parents=True)
    directories = [source]
    for path in entries(source):
        target = destination / path.relative_to(source)
        if path.is_symlink():
            target.symlink_to(os.readlink(path))
        elif path.is_dir():
            target.mkdir()
            directories.append(path)
        else:
            copy_file(path, target, stats)
    for path in reversed(directories):
        target = destination / path.relative_to(source)
        shutil.copystat(path, target)
        # Generic (flat bundle) signatures may live on the directory itself.
        for name, value in signature_xattrs(path).items():
            set_xattr(target, name, base64.b64decode(value))


def local_sdk_receipts(root):
    path = root / SDK_CATALOGUE
    if not path.exists():
        return set()
    if path.resolve(strict=True) != root.resolve(strict=True) / SDK_CATALOGUE or not path.is_file():
        fail("SDK catalogue must be a regular package file")
    catalogue = json.loads(path.read_text())
    receipt = relative_name(catalogue["receiptFile"])
    if len(receipt.parts) != 1:
        fail("Invalid SDK receipt filename in the catalogue")
    return {
        (Path("sdk") / relative_name(component["destination"]) / receipt).as_posix()
        for component in catalogue["components"]
    }


def inventory(root, *, legacy=False, include_components=False, program_dirs=PROGRAM_DIRS):
    sdk_receipts = local_sdk_receipts(root) if legacy else set()
    paths = []
    for name in PAYLOAD_FILES:
        path = root / name
        if path.is_symlink() or not path.is_file():
            fail("Missing package metadata: " + name)
        paths.append(path)
    directories = LEGACY_DIRS if legacy else program_dirs
    if include_components and not legacy:
        directories += ("components",)
    for name in directories:
        path = root / name
        if path.resolve() != root.resolve() / name or not path.is_dir():
            fail("Missing or linked package directory: " + name)
        if legacy:
            paths.extend([path, *entries(path)])
        else:
            # The update transport represents files and links, not directory metadata.
            paths.extend(p for p in entries(path) if p.is_symlink() or not p.is_dir())
    result, folded = {}, {}
    for path in paths:
        name = path.relative_to(root).as_posix()
        if name == MANIFEST or name in sdk_receipts:
            continue
        relative_name(name)
        if name.lower() in folded and folded[name.lower()] != name:
            fail("Case-ambiguous package paths: " + name)
        folded[name.lower()] = name
        info = path.lstat()
        record = {}
        if legacy or stat.S_ISREG(info.st_mode):
            record["mode"] = stat.S_IMODE(info.st_mode)
        if path.is_symlink():
            target = os.readlink(path)
            record.update(type="symlink", target=target, sha256=hashlib.sha256(target.encode()).hexdigest())
        elif path.is_dir():
            record.update(type="directory")
        else:
            record.update(type="file", bytes=info.st_size, sha256=digest(path))
        attributes = signature_xattrs(path)
        if attributes:
            record["xattrs"] = attributes
        result[name] = record
    return result


def verify_component_provenance(root, receipt, identity):
    # The update/package schemas are unchanged. The component is copied, never retagged or re-signed.
    component = identity.get("components", {}).get("manager")
    if not isinstance(component, dict):
        fail("Package lacks its independently versioned Manager identity")
    parent = root.resolve(strict=True)
    def checked(name):
        p = root / name
        if p.resolve(strict=True) != parent / name or not p.is_file():
            fail("Linked or missing Manager provenance: " + name)
        return p
    frozen = mgr_component.read_json(checked("provenance/components.json"))["manager"]
    tag = frozen["tag"]
    if (frozen["repo"] != "ModAVD/ModAVDManager" or frozen.get("platform") != PLATFORM
            or frozen.get("asset") != mgr_component.asset_name(tag)
            or not isinstance(frozen.get("sha256"), str) or not mgr_component.SHA.fullmatch(frozen["sha256"])
            or component.get("version") != tag[1:] or receipt.get("managerVersion") != tag[1:]
            or receipt.get("tag") != tag or receipt.get("revision") != frozen["commit"]
            or any(component.get(k) != frozen[k] for k in ("asset", "sha256", "repo", "commit", "tag"))):
        fail("Package Manager identity differs from the frozen component")
    provenance = "provenance/manager/"
    if mgr_component.read_json(checked(provenance + mgr_component.RECEIPT)) != receipt:
        fail("Package Manager receipt differs from provenance")
    checksums = mgr_component.read_json(checked(provenance + mgr_component.CHECKSUMS))
    if set(checksums) != mgr_component.FILES - {mgr_component.CHECKSUMS}:
        fail("Package Manager file inventory differs from the frozen payload")
    for name, value in checksums.items():
        path = checked(name if name.startswith(("ModAVD.app/", "tools/")) else provenance + name)
        if digest(path) != value:
            fail("Copied Manager file differs from its signed component: " + name)


def verify(output):
    if output.is_symlink() or (output / MARKER).is_symlink() or not (output / MARKER).is_file():
        fail("Output lacks an owned package marker")
    if (output / MANIFEST).is_symlink() or not (output / MANIFEST).is_file():
        fail("Output lacks its immutable inventory")
    marker = mgr_component.read_json(output / MARKER)
    manifest = mgr_component.read_json(output / MANIFEST)
    if manifest.get("profile") == "custom-next":
        from next_package import verify as verify_next
        return verify_next(output)
    if (marker.get("schema") != 1 or marker.get("tool") != "ModAVD macOS local assembler" or
            manifest.get("schema") not in (2, INVENTORY_SCHEMA) or manifest.get("owner") != marker.get("owner") or
            manifest.get("platform") != PLATFORM or manifest.get("profile") not in ("custom", "official-validation")):
        fail("Package marker and inventory disagree")
    builder = manager_module()
    version, build_id = builder.package_identity(manifest.get("version"), manifest.get("build"))
    identity = mgr_component.read_json(output / "modavd-manifest.json")
    if any(identity.get(key) != manifest.get(key) for key in ("platform", "version", "build", "channel", "profile")):
        fail("Package manifest and runtime identity disagree")
    if (version != manifest["version"] or build_id != manifest["build"]
            or type(identity.get("build")) is not type(build_id)):
        fail("Package version and build must use their normalized forms")
    legacy = manifest["schema"] == 2
    files = manifest.get("files")
    if not isinstance(files, dict):
        fail("Package inventory lacks a file map")
    if not legacy:
        # Earlier schema 3 manifests may carry the producer's symlink umask.
        for entry in files.values():
            if isinstance(entry, dict) and entry.get("type") == "symlink":
                entry.pop("mode", None)
    include_components = any(name.startswith("components/") for name in files)
    emulator = output / "sdk/emulator"
    before = core_state(emulator) if not legacy and manifest["profile"] == "custom" else None
    checked = inventory(output, legacy=legacy, include_components=include_components)
    if checked != files:
        fail("Package payload differs from its inventory")
    manager = manifest.get("manager") or {}
    if (isinstance(manager, dict) and manager.get("schema") == mgr_component.SCHEMA) or "manager" in (identity.get("components") or {}):
        verify_component_provenance(output, manager, identity)
    verify_signatures(emulator, bundle=manifest.get("profile") == "custom")
    if legacy:
        verify_hypervisor(emulator)
    else:
        props = check_core(emulator, manifest["profile"], build_id, builder)
        core = mgr_component.read_json(output / "provenance/core.json")
        if (not isinstance(core, dict) or core != manifest.get("core") or core.get("profile") != manifest["profile"]
                or props != core.get("sourceProperties") or props != manifest.get("emulatorProperties")):
            fail("Core provenance differs from the packaged core")
        if manifest["profile"] == "custom":
            verify_core_receipt(emulator, core.get("receipt"), props, verified=checked)
            if core_state(emulator) != before:
                fail("Core changed during package verification")
    verify_signatures(output / "ModAVD.app", bundle=True)
    verify_signatures(output / "tools")
    if legacy:
        verify_signatures(output / "sdk/platform-tools")
    return manifest


def rename_exclusive(source, destination):
    if sys.platform == "darwin":
        rename = LIBC.renamex_np
        rename.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
        rename.restype = ctypes.c_int
        result = rename(os.fsencode(source), os.fsencode(destination), 4)
    elif sys.platform == "linux" and hasattr(LIBC, "renameat2"):
        rename = LIBC.renameat2
        rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        rename.restype = ctypes.c_int
        result = rename(-100, os.fsencode(source), -100, os.fsencode(destination), 1)
    else:
        fail("Host lacks atomic exclusive directory publication")
    if result:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(destination))


def sdk_tool_result(builder, command):
    try:
        return json.loads(builder.run(command, capture=True).stdout)
    except subprocess.CalledProcessError as error:
        fail(error.stderr.strip() or "Manager SDK tool failed")


def stage_sdk(args, temporary, stage, stats):
    builder = manager_module()
    snapshot = builder.source_snapshot(args.manager_source, args.manager_revision, temporary)
    tool = temporary / "macossdk"
    env = builder.build_environment()
    env.update(GOTOOLCHAIN="local", GOPROXY="off", GOSUMDB="off")
    version = builder.run(["go", "env", "GOVERSION"], cwd=snapshot, env=env, capture=True).stdout.strip()
    expected = builder.pinned_go(snapshot) if args.manager_component else builder.TOOLCHAIN
    if version != expected:
        fail(f"SDK verification requires {expected} on PATH, found {version}")
    builder.run(["go", "build", "-trimpath", "-buildvcs=false", "-o", tool, "./internal/tools/macossdk"],
                cwd=snapshot, env=env)
    catalogue = sdk_tool_result(builder, [tool, "catalogue"])
    if catalogue.get("schema") != 1 or catalogue.get("platform") != PLATFORM:
        fail("Manager returned an unsupported SDK catalogue")

    for component in catalogue["components"]:
        relative = relative_name(component["destination"])
        source = args.runtime_root / "sdk" / relative
        if source.resolve(strict=True) != source or not source.is_dir():
            fail(f"SDK component must be a real directory: {source}")
        copy_tree(source, stage / "sdk" / relative, stats)

    for license_id in sorted({component["license"]["id"] for component in catalogue["components"]}):
        filename = relative_name(license_id + ".txt")
        target = stage / "licenses" / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        copy_file(ROOT / "ports/macos/runtime/licenses" / filename, target, stats)

    result = sdk_tool_result(builder, [tool, "verify", stage / "sdk", stage / "licenses"])
    arm64_executable(stage / "sdk/platform-tools/adb")
    verify_signatures(stage / "sdk/platform-tools")
    write_json(stage / SDK_CATALOGUE, catalogue)
    return result


def assemble(args):
    if not args.manager_component:
        return assemble_local(args)
    if os.path.lexists(args.output):
        fail("Refusing to overwrite an existing output or installation")
    # Resolve before looking for a single optional APK. Never substitute a Windows ZIP or another tag.
    pin = release_records(args)["manager"]
    if pin["commit"] != args.manager_revision:
        fail("Manager SDK source commit differs from the frozen Manager release")
    if not pins.independent_manager(pin["tag"]):
        fail(f"Mac distribution unavailable for historical Manager {pin['tag']}; use its original schema 3 input")
    cache = component_inputs(args)
    for path in (cache, args.manager_source, args.runtime_root, args.emulator):
        if args.output.is_relative_to(path) or path.is_relative_to(args.output):
            fail("Output and input paths must not overlap")
    pins.report_overrides({"manager": pin})
    try:
        archive = pins.fetch_manager_platform(cache, pin, PLATFORM, offline=bool(args.components_dir))
    except FileNotFoundError as error:
        fail(f"Mac distribution unavailable for {pin['tag']}: {error}")
    if archive.name != mgr_component.asset_name(pin["tag"]):
        fail("Incorrect platform-specific Manager attachment")
    args._manager_release = pin
    expected = pins.manager_sums(archive.parent / pins.MANAGER_SUMS, pin["tag"]).get(archive.name)
    if not expected:
        fail(f"Mac distribution unavailable for {pin['tag']}: checksum list has no {archive.name}")
    args._manager_artifact = {"asset": archive.name, "sha256": expected}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    space(args.output.parent, 1 << 30)
    with tempfile.TemporaryDirectory(prefix=".manager-component-", dir=args.output.parent) as directory:
        # A concurrent cache refill must not change the bytes between hash verification and extraction.
        snapshot = Path(directory) / archive.name
        size, checksum = 0, hashlib.sha256()
        with archive.open("rb") as src, snapshot.open("xb") as dst:
            while chunk := src.read(1 << 20):
                size += len(chunk)
                if size > 512 << 20:
                    fail("Manager ZIP exceeds the component size limit")
                checksum.update(chunk)
                dst.write(chunk)
        if checksum.hexdigest() != expected:
            fail("Manager ZIP changed after release checksum verification")
        args.manager = Path(directory) / "manager"
        mgr_component.unpack(snapshot, args.manager)
        return assemble_local(args)


def assemble_local(args):
    output = args.output
    if os.path.lexists(output):
        fail("Refusing to overwrite an existing output or installation")
    for source in (args.emulator, args.manager, args.runtime_root, args.manager_source):
        if output.is_relative_to(source) or source.is_relative_to(output):
            fail("Output and input paths must not overlap")
    version, build_id, core, manager = validate_inputs(args)
    output.parent.mkdir(parents=True, exist_ok=True)
    space(output.parent)
    with tempfile.TemporaryDirectory(prefix=f".{output.name}.assembling-", dir=output.parent) as directory:
        stage = Path(directory) / "payload"
        owner = uuid.uuid4().hex
        write_json(stage / MARKER, {"schema": 1, "tool": "ModAVD macOS local assembler", "owner": owner})
        stats = {"clonedFiles": 0, "copiedFiles": 0}
        sdk_components = stage_sdk(args, Path(directory), stage, stats)
        for source, relative in ((args.emulator, "sdk/emulator"), (args.manager / "tools", "tools"),
                                 (args.manager / "ModAVD.app", "ModAVD.app")):
            print("Assembling " + relative, flush=True)
            copy_tree(source, stage / relative, stats)
        (stage / "components").mkdir()
        extras = [(ROOT / "LICENSE", "licenses/port-LICENSE")]
        apks = args._selected_apks
        components = {name: record for name, (_, record) in apks.items()}
        records = dict(args._selected_apk_releases)
        if args.manager_component:
            pin = args._manager_release
            records["manager"] = {**pin, **args._manager_artifact, "platform": PLATFORM}
            components["manager"] = {"repo": pin["repo"], "commit": pin["commit"], "tag": pin["tag"],
                                     "version": pin["tag"][1:], **args._manager_artifact}
        if records:
            write_json(stage / "provenance/components.json", records)
        for path, record in apks.values():
            extras.append((path, next(iter(record["files"]))))
        if "launcher" in apks:
            extras.append((ROOT / "ports/macos/licenses" / LAUNCHER_LICENSE, "licenses/" + LAUNCHER_LICENSE))
        for name in ("LICENSE", "NOTICE", "SHA256SUMS.json", ".modavd-manager-build.json"):
            path = args.manager / name
            if path.is_file():
                extras.append((path, "provenance/manager/" + name))
        for source, relative in extras:
            target = stage / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            copy_file(source, target, stats)
        write_json(stage / "provenance/core.json", core)
        (stage / "README.zh-CN.txt").write_text(
            "ModAVD macOS ARM64\n\n双击 ModAVD.app；命令行 tools/modavd --root <本目录>。\n"
            "组件、诊断、问题包均由同一个 Go CLI 提供；不需要 Python 维护脚本。\n"
            "实例与日志存在本目录。Google Play 文件准备不代表实例装卸已开放。\n"
            "此包采用本地 ad-hoc/输入现有签名，只验证完整性；未声明 Developer ID 或公证。\n"
            + ("官方 37.2.13 仅用于机器验收，不是 ModAVD 自编核心，不能当作生产更新包。\n"
               if args.profile == "official-validation" else "自编核心身份见 provenance/core.json。\n")
            + "来源、平台、版本与逐文件摘要见 PACKAGE-MANIFEST.json；分享前检查自己生成的问题包。\n")
        updater = {"schema": 1, "version": version, "build": build_id,
                   "platform": PLATFORM, "channel": "local-development", "profile": args.profile}
        if components:
            updater["components"] = components
        write_json(stage / "modavd-manifest.json", updater)
        manifest = {"schema": INVENTORY_SCHEMA, "owner": owner, "createdAt": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "platform": PLATFORM, "channel": "local-development", "version": version, "build": build_id,
                    "profile": args.profile, "emulatorProperties": core["sourceProperties"], "core": core,
                    "manager": manager, "ime": components.get("ime", {"included": False, "optional": True}),
                    "launcher": components.get("launcher", {"included": False, "optional": True}),
                    "sdkComponents": sdk_components,
                    "validation": "not_run_by_assembler", "copyStatistics": stats, "files": inventory(stage, include_components=bool(apks))}
        write_json(stage / MANIFEST, manifest)
        verify(stage)
        # Recheck the original Manager and core inputs before publishing.
        validate_inputs(args)
        rename_exclusive(stage, output)
    print(json.dumps({"output": str(output), "version": version, "profile": args.profile, **stats}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("assemble", "verify"))
    parser.add_argument("--emulator", type=Path)
    manager_input = parser.add_mutually_exclusive_group()
    manager_input.add_argument("--manager", type=Path, help="Local legacy schema 3 Manager directory")
    manager_input.add_argument("--manager-component", action="store_true", help="Use the frozen independent macos-arm64 ZIP")
    parser.add_argument("--manager-source", type=Path)
    parser.add_argument("--manager-revision")
    parser.add_argument("--runtime-root", type=Path, help="Isolated root with SDK components prepared by Manager fetch")
    parser.add_argument("--ime-apk", type=Path)
    parser.add_argument("--launcher-apk", type=Path)
    parser.add_argument("--include-ime", action="store_true", help="Include the selected IME release attachment")
    parser.add_argument("--include-launcher", action="store_true", help="Include the selected launcher release attachment")
    cache_input = parser.add_mutually_exclusive_group()
    cache_input.add_argument("--components-dir", type=Path, help="Reuse an offline component cache and its components.resolved.json")
    cache_input.add_argument("--component-cache", type=Path, help="Reuse/fill this online component attachment cache")
    parser.add_argument("--resolved-components", type=Path, help="Use the same release resolution as the Windows package")
    parser.add_argument("--profile", choices=("custom", "official-validation"))
    parser.add_argument("--core-receipt", type=Path, help="Custom core: source object plus complete file SHA256 map")
    parser.add_argument("--version")
    parser.add_argument("--build", type=manager_module().build_arg)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    for key, value in vars(args).items():
        if isinstance(value, Path):
            path = Path(os.path.abspath(value.expanduser()))
            setattr(args, key, path.parent.resolve() / path.name)
    if args.command == "assemble":
        if not (args.manager or args.manager_component):
            parser.error("assemble requires --manager or --manager-component")
        for key in ("emulator", "manager_source", "manager_revision", "runtime_root", "profile", "version", "build"):
            if getattr(args, key) is None:
                parser.error("assemble requires --" + key.replace("_", "-"))
        assemble(args)
    else:
        manifest = verify(args.output)
        print(json.dumps({"ok": True, "version": manifest["version"], "profile": manifest["profile"],
                          "payloadEntries": len(manifest["files"])}))


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError, KeyError, zipfile.BadZipFile, subprocess.SubprocessError) as error:
        print(f"Package failed: {error}", file=sys.stderr)
        sys.exit(1)
