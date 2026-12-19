#!/usr/bin/env python3
"""Record a finished, signed macOS Emulator Core without modifying its contents."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


SPEC = importlib.util.spec_from_file_location("modavd_package", Path(__file__).with_name("package.py"))
package = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(package)
builder = package.manager_module()


def source_identity(manifest, record):
    """Only export pinned revisions and digests. Build records can contain private paths."""
    for path in (manifest, record):
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            raise ValueError("Source manifest and build record must be nonempty regular files")
    with manifest.open("rb") as stream:
        raw = stream.read((4 << 20) + 1)
    if len(raw) > 4 << 20 or b"<!DOCTYPE" in raw or b"\0" in raw:
        raise ValueError("Expected a plain, resolved repo manifest of at most 4 MiB")
    root = ET.fromstring(raw.decode("utf-8"))
    unresolved = ("include", "submanifest", "extend-project", "remove-project")
    if root.tag != "manifest" or any(elem.tag in unresolved for elem in root.iter()):
        raise ValueError("Expected a flattened repo manifest with pinned project revisions")
    seen, projects = set(), {}
    for item in root.iter("project"):
        path = item.get("path", item.get("name"))
        revision = item.get("revision", "")
        if (not path or path in seen or not re.fullmatch("[0-9a-f]{40}", revision)
                or revision == "0" * 40):
            raise ValueError("Every manifest project needs a distinct path and a pinned revision")
        seen.add(path)
        if path in package.CORE_PROJECTS:
            projects[path] = revision
    if "external/qemu" not in projects:
        raise ValueError("Missing external/qemu in source manifest")
    return {"projects": projects, "manifestSha256": hashlib.sha256(raw).hexdigest(),
            "buildRecordSha256": package.digest(record)}


def inspect(emulator, build, manifest, record):
    build = builder.build_identity(build)
    # Only digests of local build records belong in the distribution. A
    # file below the emulator would also be copied by package assembly.
    if any(path.resolve().is_relative_to(emulator.resolve()) for path in (manifest, record)):
        raise ValueError("Keep source manifests and build records outside the core")
    source = source_identity(manifest, record)
    props = package.check_core(emulator, "custom", build)
    files = package.core_files(emulator)
    package.verify_signatures(emulator, bundle=True)
    receipt = {"format": package.CORE_RECEIPT, "platform": package.PLATFORM,
               "buildId": props["Pkg.BuildId"], "revision": props["Pkg.Revision"],
               "source": source, "files": files}
    package.verify_core_receipt(emulator, receipt, props)
    if source_identity(manifest, record) != source or package.check_core(emulator, "custom", build) != props:
        raise RuntimeError("Core or build inputs changed during validation")
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emulator", required=True, type=Path)
    parser.add_argument("--build", required=True, type=builder.build_arg)
    parser.add_argument("--source-manifest", required=True, type=Path, help="Resolved repo manifest -r for this build")
    parser.add_argument("--build-record", required=True, type=Path, help="Local build input record, only its digest is exported")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path, help="New JSON receipt outside the core")
    mode.add_argument("--verify", type=Path, help="Recheck an existing receipt and its source inputs")
    args = parser.parse_args()
    emulator = args.emulator.absolute()
    target = (args.output or args.verify).absolute()
    if target.resolve().is_relative_to(emulator.resolve()):
        parser.error("The receipt must be outside the core")
    if args.output and os.path.lexists(target):
        parser.error("Refusing to overwrite a core receipt")
    receipt = inspect(emulator, args.build, args.source_manifest, args.build_record)
    if args.verify:
        if target.is_symlink() or not target.is_file() or json.loads(target.read_bytes()) != receipt:
            raise ValueError("Core receipt differs from the signed files or build inputs")
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".modavd-core-") as directory:
            temp = Path(directory) / "receipt.json"
            package.write_json(temp, receipt)
            package.rename_exclusive(temp, target)
    print(json.dumps({"buildId": receipt["buildId"], "entries": len(receipt["files"]),
                      "sha256": package.digest(target)}))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, ET.ParseError, subprocess.SubprocessError) as error:
        sys.exit(f"Core receipt failed: {error}")
