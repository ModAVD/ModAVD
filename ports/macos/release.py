#!/usr/bin/env python3
"""Create a checked macOS update payload without SDK components or user state."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import stat
import subprocess
import sys
import tempfile
import time
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import package as assembler
import next_package

TRANSPORT = "modavd-update-manifest.json"
DIRECTORIES = ("sdk/emulator", "ModAVD.app", "tools", "components", "licenses", "provenance")
ROOT_FILES = ("modavd-manifest.json", "README.zh-CN.txt", assembler.MARKER, assembler.MANIFEST)
MAX_FILES = 19999  # transport manifest occupies the remaining updater entry
MAX_BYTES = 4 * 1024**3


def distribution_team(path, timeout=30):
    details = subprocess.run(["/usr/bin/codesign", "--display", "--verbose=4", str(path)],
                             capture_output=True, text=True, check=True, timeout=timeout).stderr
    identity = re.search(r"^TeamIdentifier=([A-Z0-9]{10})$", details, re.M)
    authority = re.search(r"^Authority=Developer ID Application:[ \t]+\S", details, re.M)
    flags = re.findall(r"^CodeDirectory\b[^\r\n]*\bflags=0x([0-9a-fA-F]+)\(([^)\r\n]*)\)", details, re.M)
    timestamp = re.search(r"^Timestamp=[ \t]*\S", details, re.M)
    if not identity or not authority:
        raise RuntimeError("公开发行需要 Developer ID Application 和 TeamIdentifier：" + str(path))
    if not flags or any(not int(bits, 16) & 0x10000 or "runtime" not in labels.split(",") for bits, labels in flags):
        raise RuntimeError("公开发行需要 Hardened Runtime：" + str(path))
    if not timestamp:
        raise RuntimeError("公开发行需要安全时间戳：" + str(path))
    return identity[1]


def release_identity(source, files, distribution=False):
    """Do not advertise official SDK validation builds as installable ModAVD releases."""
    version = json.loads((source / "modavd-manifest.json").read_text())
    builder = assembler.manager_module()
    normalized, build_id = builder.package_identity(version.get("version"), version.get("build"))
    profile = version.get("profile")
    if (version.get("platform") != assembler.PLATFORM or version["version"] != normalized
            or version["build"] != build_id or profile not in ("custom", next_package.PROFILE)):
        raise RuntimeError("源包的格式或自编核心身份无效")
    required = ("tools/modavd", "tools/modavd-manager", "ModAVD.app/Contents/MacOS/ModAVD")
    if profile == next_package.PROFILE:
        # Both passes of assembler.verify check the Next marker, signatures,
        # signing roles, companion digest and the single ARM64 HVF executable.
        bundles = ("ModAVD.app", next_package.DISPLAY)
        required += ("NextDisplay.app/Contents/MacOS/NextDisplay", "sdk/engine-next/emulator",
                     "sdk/engine-next/emulator-check", "sdk/engine-next/bin/qemu-system-aarch64",
                     next_package.EXTRAS)
    else:
        bundles = ("ModAVD.app", "sdk/emulator")
        props = assembler.properties(source / "sdk/emulator/source.properties")
        if props.get("Pkg.BuildId") != builder.core_build_id(build_id):
            raise RuntimeError("官方 SDK 验证包不能发布为 ModAVD 更新；需要版本匹配的自编核心")
        qemu = source / "sdk/emulator" / assembler.QEMU[1]
        if not assembler.contains(qemu, b"free-page-reporting"):
            raise RuntimeError("自编核心缺少更新器要求的 free-page-reporting 标识")
        required += ("sdk/emulator/emulator", *("sdk/emulator/" + name for name in assembler.QEMU))
    for name in required:
        assembler.arm64_executable(source / name)
    info = plistlib.loads((source / "ModAVD.app/Contents/Info.plist").read_bytes())
    if info.get("CFBundleExecutable") != "ModAVD":
        raise RuntimeError("应用入口必须是 ModAVD")
    # Signatures are verified again after streaming, before publishing the ZIP.
    deadline = time.monotonic() + 600
    teams = set()
    for unit in bundles:
        path = source / unit
        subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(path)], check=True, timeout=120)
        if distribution:
            teams.add(distribution_team(path))
    for name, entry in files.items():
        path = source / name
        if entry["type"] == "file" and assembler.macho(path):
            if time.monotonic() > deadline:
                raise RuntimeError("代码签名总校验超过 10 分钟")
            subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(path)], check=True, timeout=30)
            if distribution:
                teams.add(distribution_team(path))
    if distribution:
        if len(teams) != 1:
            raise RuntimeError("公开发行的应用、独立工具和核心必须使用同一 TeamIdentifier")
        app = source / "ModAVD.app"
        subprocess.run(["/usr/bin/xcrun", "stapler", "validate", str(app)], check=True, timeout=120)
        subprocess.run(["/usr/sbin/spctl", "--assess", "--type", "execute", str(app)], check=True, timeout=120)
    return version


def check_paths(files, units):
    """Match updater path, case and resource limits before writing an archive."""
    folded = {}
    size = 0
    encoded_attributes = 0
    for name, entry in files.items():
        assembler.relative_name(name)
        if any(ord(c) < 32 or ord(c) > 126 for c in name):
            raise RuntimeError("更新路径必须为可打印 ASCII：" + name)
        parts = name.split("/")
        for index in range(1, len(parts) + 1):
            prefix = "/".join(parts[:index])
            previous = folded.setdefault(prefix.lower(), prefix)
            if previous != prefix:
                raise RuntimeError("更新路径大小写冲突：" + name)
            if index < len(parts) and prefix in files:
                raise RuntimeError("更新路径穿过文件或链接：" + name)
        size += entry.get("size", len(entry.get("target", "").encode("utf-8")))
        encoded_attributes += sum(len(value) for value in entry.get("xattrs", {}).values())
    if len(files) > MAX_FILES or size > MAX_BYTES or encoded_attributes > 12 * 1024**2:
        raise RuntimeError("更新负载超过更新器条目、4 GiB 或签名属性限制")
    graph = {name: item["type"] for name, item in files.items()}
    for name in files:
        parts = name.split("/")
        for index in range(1, len(parts)):
            graph.setdefault("/".join(parts[:index]), "dir")
    for name, item in files.items():
        if item["type"] != "symlink":
            continue
        unit = next((unit for unit in units if name.startswith(unit + "/")), None)
        if unit is None:
            raise RuntimeError("更新链接缺少所属单元：" + name)
        stack, todo = name.split("/")[:-1], item["target"].split("/")
        floor, expansions = len(unit.split("/")), 0
        while todo:
            part = todo.pop(0)
            if part in ("", "."):
                continue
            if part == "..":
                if len(stack) <= floor:
                    raise RuntimeError("链接越过更新单元：" + name)
                stack.pop()
                continue
            prefix = "/".join(stack + [part])
            kind = graph.get(prefix)
            if kind is None:
                raise RuntimeError("更新包含悬空链接：" + name)
            if kind == "symlink":
                expansions += 1
                if expansions > 64:
                    raise RuntimeError("更新链接循环或过深：" + name)
                todo = files[prefix]["target"].split("/") + todo
            else:
                if todo and kind != "dir":
                    raise RuntimeError("更新链接穿过普通文件：" + name)
                stack.append(part)
    return size


def record(path, unit):
    info = path.lstat()
    mode = stat.S_IMODE(info.st_mode)
    if mode & ~0o777:
        raise RuntimeError("更新负载不能含特殊权限：" + path.name)
    if stat.S_ISLNK(info.st_mode):
        target = os.readlink(path)
        if os.path.isabs(target) or "\\" in target or "\x00" in target:
            raise RuntimeError("更新负载含不安全链接：" + path.name)
        try:
            resolved = path.resolve(strict=True)
        except (OSError, RuntimeError) as error:
            raise RuntimeError("更新负载含悬空或循环链接：" + path.name) from error
        if not resolved.is_relative_to(unit):
            raise RuntimeError("更新链接不能跨越目录单元：" + path.name)
        return {"type": "symlink", "target": target,
                "sha256": hashlib.sha256(target.encode("utf-8")).hexdigest()}
    if not stat.S_ISREG(info.st_mode):
        raise RuntimeError("更新负载仅接受普通文件和内部链接：" + path.name)
    if mode & 0o022:
        raise RuntimeError(f"更新文件 {path.name}（{mode:04o}）允许同组或其他用户写入，请修正源文件权限后重新装配")
    result = {"type": "file", "mode": mode, "size": info.st_size,
              "sha256": assembler.digest(path)}
    attributes = assembler.signature_xattrs(path)
    if attributes:
        result["xattrs"] = attributes
    return result


def collect(source, *, include_components=False, next_engine=False):
    units, files = [], {}
    if next_engine and include_components:
        raise RuntimeError("Next 更新包不能包含 SDK 或用户组件")
    directories = next_package.UNITS if next_engine else DIRECTORIES
    required = next_package.UNITS if next_engine else ("sdk/emulator", "ModAVD.app", "tools")
    for name in directories:
        if name == "components" and not include_components:
            continue
        unit = source / name
        if not unit.exists() and name not in required:
            continue
        if unit.is_symlink() or not unit.is_dir():
            raise RuntimeError("缺少更新目录单元：" + name)
        before_count = len(files)
        for path in (unit, *assembler.entries(unit)):
            relative = path.relative_to(source).as_posix()
            if path.is_dir() and not path.is_symlink():
                if assembler.signature_xattrs(path):
                    raise RuntimeError("更新格式不支持目录级签名属性，请使用标准签名包：" + relative)
                continue
            if relative.startswith("provenance/runtime/") and relative.endswith("-license.json"):
                raise RuntimeError("更新负载不能携带本机 SDK 许可收据：" + relative)
            files[relative] = record(path, unit)
        if len(files) > before_count:
            units.append(name)
        elif name in required:
            raise RuntimeError("必需更新目录为空：" + name)
    for name in ROOT_FILES:
        path = source / name
        if path.is_symlink() or not path.is_file():
            raise RuntimeError("缺少更新根文件：" + name)
        files[name] = record(path, path.parent)
        units.append(name)
    check_paths(files, units)
    return units, dict(sorted(files.items()))


def create(source, output, distribution=False, notary_profile=None):
    if distribution != bool(notary_profile):
        raise RuntimeError("公开发行必须同时指定 --distribution 和 --notary-profile")
    source = Path(source).expanduser().resolve(strict=True)
    output = Path(output).expanduser().absolute()
    if output.is_symlink() or output.exists():
        raise RuntimeError("更新归档已存在，拒绝覆盖")
    if output.resolve().is_relative_to(source):
        raise RuntimeError("更新归档必须放在源包目录之外")
    source_manifest = assembler.verify(source)
    if source_manifest["schema"] != assembler.INVENTORY_SCHEMA:
        raise RuntimeError("请先使用新版装配器生成独立于 SDK 的程序清单")
    include_components = any(name.startswith("components/") for name in source_manifest["files"])
    units, files = collect(source, include_components=include_components,
                           next_engine=source_manifest.get("profile") == next_package.PROFILE)
    version = release_identity(source, files, distribution)
    expected_name = "ModAVD-" + version["version"].removeprefix("v") + "-macos-arm64.zip"
    if output.name != expected_name:
        raise RuntimeError("附件名必须与管理器远端选择规则一致：" + expected_name)
    manifest = {"schema": 1, "format": "modavd-macos-update-v1", "platform": "macos-arm64",
                "version": version["version"], "build": version["build"], "units": units, "files": files}
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(manifest_bytes) > 16 * 1024**2:
        raise RuntimeError("更新清单超过 16 MiB")
    if check_paths(files, units) + len(manifest_bytes) > MAX_BYTES:
        raise RuntimeError("更新负载与清单合计超过 4 GiB")
    output.parent.mkdir(parents=True, exist_ok=True)
    assembler.space(output.parent)
    fd, name = tempfile.mkstemp(prefix=".modavd-update-", suffix=".zip", dir=output.parent)
    temporary = Path(name)
    os.close(fd)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as archive:
            archive.writestr(TRANSPORT, manifest_bytes)
            for relative, expected in files.items():
                path = source / relative
                before = path.lstat()
                entry = zipfile.ZipInfo(relative)
                entry.create_system = 3
                entry.compress_type = zipfile.ZIP_DEFLATED
                if expected["type"] == "symlink":
                    entry.external_attr = (stat.S_IFLNK | 0o777) << 16
                    data = os.readlink(path).encode("utf-8")
                    if hashlib.sha256(data).hexdigest() != expected["sha256"]:
                        raise RuntimeError("生成归档时链接发生变化：" + relative)
                    archive.writestr(entry, data)
                else:
                    entry.external_attr = (stat.S_IFREG | expected["mode"]) << 16
                    checksum = hashlib.sha256()
                    with path.open("rb") as incoming, archive.open(entry, "w", force_zip64=True) as outgoing:
                        while chunk := incoming.read(1024 * 1024):
                            assembler.space(output.parent, len(chunk))
                            checksum.update(chunk)
                            outgoing.write(chunk)
                    if checksum.hexdigest() != expected["sha256"]:
                        raise RuntimeError("生成归档时文件发生变化：" + relative)
                    if assembler.signature_xattrs(path) != expected.get("xattrs", {}):
                        raise RuntimeError("生成归档时代码签名属性发生变化：" + relative)
                after = path.lstat()
                if (before.st_ino, before.st_mode, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_mode, after.st_size, after.st_mtime_ns):
                    raise RuntimeError("生成归档时负载发生变化：" + relative)
        # Preserve the source's owner and package inventory as one update unit;
        # transport metadata is deliberately never installed in the target root.
        assembler.verify(source)
        release_identity(source, files, distribution)
        if temporary.stat().st_size > MAX_BYTES:
            raise RuntimeError("最终 ZIP 超过 4 GiB")
        submission = assembler.manager_module().submit_notary(temporary, notary_profile) if distribution else None
        checksum = assembler.digest(temporary)
        os.link(temporary, output)
        return {"output": str(output), "sha256": checksum, "bytes": output.stat().st_size,
                "files": len(files), "units": units, "version": version["version"], "build": version["build"],
                "platform": "macos-arm64", "profile": "distribution" if distribution else "local-development",
                "notarySubmission": submission, "published": False}
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--distribution", action="store_true", help="额外检查 Developer ID、hardened runtime、公证票据和 Gatekeeper")
    parser.add_argument("--notary-profile", help="公证完整更新 ZIP 的 notarytool keychain profile")
    args = parser.parse_args()
    try:
        print(json.dumps(create(args.source, args.output, args.distribution, args.notary_profile), ensure_ascii=False, indent=2))
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, "更新归档生成失败：" + str(error) + "\n")


if __name__ == "__main__":
    main()
