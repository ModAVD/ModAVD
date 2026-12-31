#!/usr/bin/env python3
"""Assemble the program units for a Next installation without Google SDK files or user data."""

from __future__ import annotations

import argparse
import datetime as dt
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import tempfile
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
import next_display
import next_engine
import package as pkg
from manager import component

PROFILE = "custom-next"
ENGINE = "sdk/engine-next"
DISPLAY = next_display.DISPLAY
EXTRAS = next_display.EXTRAS
IME = "extras/modavd-ime.apk"
UNITS = (ENGINE, DISPLAY, "ModAVD.app", "tools", "extras", "provenance", "licenses")
REGISTER = "tools/register-next.py"
TOOL = "ModAVD macOS Next assembler"
README = """ModAVD Next · Apple Silicon

将整个目录放在自己可读写的位置。临时签名仅供本机验证，未公证。
请先核验来源和摘要。首次使用本机临时签名时，从此目录运行
python3 -B -I tools/register-next.py --root .
程序签名变化后请先核验，再加 --replace 重新登记。开发者 ID 同团队正式签名无需登记。

新安装需自行准备已获许可的 Google SDK 工具 37.3.10，放到 sdk/emulator。
保留 sdk/engine-next 和 sdk/emulator 并列。首次运行 tools/modavd components fetch --engine next
时请先阅读许可，再选择是否安装平台工具和 Android 17 Google Play arm64-v8a 镜像。
用 FlutterUI 选择此目录。也可以运行 tools/modavd --json help start 检查窗口能力。
更新前关闭实例和管理器，使用配套 Next 更新包。请保管好本地工作区和 Maa 连接目录。
"""


def identity(version, build):
    version, build = pkg.manager_module().package_identity(version, build)
    next_engine.check_build(build)
    if tuple(map(int, build.split("."))) > tuple(map(int, version.split("."))):
        pkg.fail("A Next engine build cannot exceed the package version")
    return dict(version=version, build=build, profile=PROFILE, platform=pkg.PLATFORM, channel="local-development")


def verify_role(root, name, identifier):
    path = next_display.program(root, name)
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", "--deep",
                    "-R=identifier \"" + identifier + "\"", path], timeout=60, check=True)
    if name.endswith(".app"):
        info = plistlib.loads((path / "Contents/Info.plist").read_bytes())
        exe = name.removesuffix(".app")
        if info.get("CFBundleIdentifier") != identifier or info.get("CFBundleExecutable") != exe:
            pkg.fail("Unexpected bundle identifier or entry point: " + name)
        path = path / "Contents/MacOS" / exe
    pkg.arm64_executable(path)


def check_manager(files, manager, hashes, meta):
    """The assembler relocates the receipt and notices, never the signed programs."""
    builder = pkg.manager_module()
    if (manager.get("platform") != pkg.PLATFORM or manager.get("checks") != "test-and-vet"
            or manager.get("upstream") != builder.UPSTREAM
            or any(not component.COMMIT.fullmatch(str(manager.get(k))) for k in ("revision", "tree"))):
        pkg.fail("Unexpected Manager provenance")
    if manager.get("schema") == builder.RECEIPT_SCHEMA:
        if any(manager.get(k) != meta[k] for k in ("version", "build")):
            pkg.fail("Manager and Next package versions differ")
    elif (manager.get("schema") != component.SCHEMA or manager.get("component") != "manager"
          or {"version", "build"} & manager.keys()
          or manager.get("tag") != "v" + str(manager.get("managerVersion"))
          or not component.TAG.fullmatch(str(manager.get("tag")))):
        pkg.fail("Unexpected Manager receipt format")
    moved = {component.RECEIPT: "provenance/manager.json",
             "LICENSE": "licenses/Manager-LICENSE", "NOTICE": "licenses/Manager-NOTICE"}
    required = component.FILES - {component.CHECKSUMS}
    programs = {n for n in files if n.startswith(("ModAVD.app/", "tools/"))}
    if (programs != (required - moved.keys()) | {REGISTER} or set(hashes) != required or
            any(files.get(moved.get(n, n), {}).get("sha256") != hashes[n] for n in required)):
        pkg.fail("Manager receipt differs from its packaged programs")
    if files[REGISTER]["sha256"] != pkg.digest(Path(__file__).with_name("next_display.py")):
        pkg.fail("Next registration program differs from the reviewed source")


def verify(output):
    if output.is_symlink() or not output.is_dir():
        pkg.fail("Choose a real Next program directory")
    for name in [*pkg.PAYLOAD_FILES, pkg.MANIFEST]:
        if (output / name).is_symlink() or not (output / name).is_file():
            pkg.fail("Missing Next package metadata: " + name)
    marker = component.read_json(output / pkg.MARKER)
    index = component.read_json(output / pkg.MANIFEST)
    meta = identity(index.get("version"), index.get("build"))
    if (marker.get("schema") != 1 or marker.get("tool") != TOOL or
            not re.fullmatch("[a-f0-9]{32}", str(marker.get("owner"))) or
            marker["owner"] != index.get("owner") or index.get("schema") != pkg.INVENTORY_SCHEMA or
            any(index.get(k) != v for k, v in meta.items()) or
            component.read_json(output / "modavd-manifest.json") != {"schema": 1, **meta}):
        pkg.fail("Next package identity mismatch")
    files = pkg.inventory(output, program_dirs=UNITS)
    if files != index.get("files") or any(item["type"] != "file" or item["mode"] & 0o7022 for item in files.values()):
        pkg.fail("Next program inventory differs or contains unsafe files")
    manager = component.read_json(output / "provenance/manager.json")
    hashes = component.read_json(output / "provenance/manager-files.json")
    if manager != index.get("manager"):
        pkg.fail("Manager provenance differs from the package manifest")
    check_manager(files, manager, hashes, meta)
    if {n for n in files if n.startswith("extras/")} != ({EXTRAS, IME} if "hostImeSha256" in manager else {EXTRAS}):
        pkg.fail("Unexpected extras payload")
    notices = {"licenses/ModAVD-LICENSE", "licenses/Manager-LICENSE", "licenses/Manager-NOTICE",
               "licenses/Extras-LICENSE", "licenses/Extras-COPYING"}
    if IME in files:
        notices.update({"licenses/HostIME-LICENSE", "licenses/HostIME-NOTICE"})
    if {n for n in files if n.startswith(("licenses/", "provenance/"))} != (
            notices | {"provenance/manager.json", "provenance/manager-files.json"}):
        pkg.fail("Unexpected Next notices or provenance files")
    if IME in files:
        digest = files[IME]["sha256"]
        if manager.get("hostImeSha256") != digest or not all(
                pkg.contains(output / n, digest.encode()) for n in component.PROGRAMS):
            pkg.fail("HostIME is not pinned to the packaged manager")
    for name, role in {**next_display.ROLES, EXTRAS: "org.modavd.extras"}.items():
        verify_role(output, name, role)
    if not pkg.contains(output / EXTRAS, b"modavd-next-v1"):
        pkg.fail("Requires the Next profile support in ModAVDExtras v5")
    next_engine.verify(output / ENGINE, meta["build"])
    return index


def assemble(args):
    dest = args.output.absolute()
    if os.path.lexists(dest):
        pkg.fail("Assembly requires a new directory")
    dest.parent.mkdir(parents=True, exist_ok=True)
    for source in (args.manager, args.display, args.engine, args.extras_source, args.manager_source, args.ime_source):
        if source is not None and (source.is_symlink() or not source.is_dir() or
                                   dest.resolve().is_relative_to(source.resolve())):
            pkg.fail("Use real input directories outside the new output")
    pkg.space(dest.parent, 2 << 30)
    meta = identity(args.version, args.build)
    pin = {"tag": args.manager_tag, "commit": args.manager_revision} if args.manager_tag else None
    manager = pkg.validate_manager(args.manager, args.manager_source, args.manager_revision,
                                   meta["version"], meta["build"], pin)
    if manager.get("checks") != "test-and-vet":
        pkg.fail("The manager needs the full build checks")
    if bool(args.ime) != bool(args.ime_source) or (pkg.digest(args.ime) if args.ime else None) != manager.get("hostImeSha256"):
        pkg.fail("Supply the exact HostIME pinned at Manager build time and its source for licensing")
    next_engine.verify(args.engine, meta["build"])
    stats = {"clonedFiles": 0, "copiedFiles": 0}
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".next-package-") as work:
        stage = Path(work) / "program"
        stage.mkdir(mode=0o700)

        def copy(path, name):
            if path.is_symlink() or not path.is_file():
                pkg.fail("Expected a regular input for " + name)
            (stage / name).parent.mkdir(exist_ok=True, parents=True)
            pkg.copy_file(path, stage / name, stats)

        for unit in ("ModAVD.app", "tools"):
            pkg.copy_tree(args.manager / unit, stage / unit, stats)
        pkg.copy_tree(args.engine, stage / ENGINE, stats)
        pkg.copy_tree(args.display, stage / DISPLAY, stats)
        copy(Path(__file__).with_name("next_display.py"), REGISTER)
        copy(args.extras, EXTRAS)
        copy(args.manager / component.RECEIPT, "provenance/manager.json")
        copy(args.manager / component.CHECKSUMS, "provenance/manager-files.json")
        copy(pkg.ROOT / "LICENSE", "licenses/ModAVD-LICENSE")
        for project, source, files in (("Manager", args.manager, ["LICENSE", "NOTICE"]),
                                       ("Extras", args.extras_source, ["LICENSE", "COPYING"]),
                                       ("HostIME", args.ime_source, ["LICENSE", "NOTICE"])):
            if source:
                for name in files:
                    copy(source / name, f"licenses/{project}-{name}")
        if args.ime:
            copy(args.ime, IME)
        owner = uuid.uuid4().hex
        pkg.write_json(stage / pkg.MARKER, dict(schema=1, tool=TOOL, owner=owner))
        pkg.write_json(stage / "modavd-manifest.json", {"schema": 1, **meta})
        (stage / "README.zh-CN.txt").write_text(README, encoding="utf-8")
        pkg.write_json(stage / pkg.MANIFEST, dict(schema=pkg.INVENTORY_SCHEMA, owner=owner, **meta,
                       createdAt=dt.datetime.now(dt.timezone.utc).isoformat(), manager=manager,
                       files=pkg.inventory(stage, program_dirs=UNITS)))
        verify(stage)
        pkg.rename_exclusive(stage, dest)
    return dest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    check = sub.add_parser("verify")
    check.add_argument("root", type=Path)
    build = sub.add_parser("assemble")
    for option in ("output", "manager", "manager-source", "display", "engine", "extras", "extras-source"):
        build.add_argument("--" + option, type=Path, required=True)
    for option in ("version", "build", "manager-revision"):
        build.add_argument("--" + option, required=True)
    build.add_argument("--manager-tag", help="For an extracted Manager release component")
    build.add_argument("--ime", type=Path)
    build.add_argument("--ime-source", type=Path)
    args = parser.parse_args()
    if args.action == "verify":
        print("Verified Next package", verify(args.root)["version"])
    else:
        print("Assembled Next package", assemble(args))


if __name__ == "__main__":
    main()
