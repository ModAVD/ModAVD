#!/usr/bin/env python3
"""Assemble the Linux x64 desktop archive from FlutterUI and standalone Fishtank."""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update


FLUTTER_ROOT = {"modavd", "modavd-gui", "install-desktop.sh", "LICENSE", "NOTICE"}
PROGRAMS = {"modavd", "modavd-gui", "ui/flutter/modavd_fluent", "ui/fishtank/fishtank"}
REQUIRED = PROGRAMS | FLUTTER_ROOT | {
    "ui/flutter/lib/libapp.so", "ui/flutter/lib/libflutter_linux_gtk.so",
    "ui/flutter/lib/libfile_selector_linux_plugin.so", "ui/flutter/data/icudtl.dat",
    "ui/flutter/data/flutter_assets/NOTICES.Z", "ui/flutter/data/flutter_assets/AssetManifest.bin",
    "ui/flutter/data/flutter_assets/assets/modavd-icon-256.png",
    "ui/fishtank/lib64/libandroid-emu-protos.so",
    "ui/fishtank/lib64/qt/lib/libQt6WidgetsAndroidEmu.so.6",
    "ui/fishtank/lib64/qt/plugins/platforms/libqxcbAndroidEmu.so",
    "LICENSES/Fishtank-NOTICE.txt", "LICENSES/Flutter.txt", "LICENSES/Go.txt",
    "LICENSES/LGPL-3.0-only.txt", "LICENSES/GPL-3.0-only.txt",
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unpack_flutter(source, expected, root):
    # Read the checked bytes. Never extract links or accept a populated runtime root.
    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError("FlutterUI SHA-256 mismatch")
        stream.seek(0)
        total = 0
        with tarfile.open(fileobj=stream, mode="r|gz") as archive:
            for index, item in enumerate(archive):
                name = item.name.removeprefix("./")
                if item.isdir() and name in (".", "", "sdk", "ui", "ui/flutter"):
                    continue
                total += item.size
                if index >= 10000 or total > 1024**3:
                    raise ValueError("FlutterUI archive exceeds the desktop bundle limit")
                if (not (name in FLUTTER_ROOT or name == "ui/flutter/modavd_fluent"
                         or name.startswith(("ui/flutter/lib/", "ui/flutter/data/"))
                         or (item.isdir() and name in ("ui/flutter/lib", "ui/flutter/data")))
                        or any(part.startswith(".") or not part for part in name.split("/"))
                        or "\\" in name or any(ord(c) < 32 for c in name)):
                    raise ValueError(f"Unexpected FlutterUI path: {name}")
                if item.isdir():
                    continue
                if not item.isfile() or item.issparse() or item.size < 0:
                    raise ValueError(f"Unexpected FlutterUI entry: {name}")
                dest = root / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(item) as src, dest.open("xb") as out:
                    shutil.copyfileobj(src, out)
                dest.chmod(item.mode & 0o755)


def stage_files(source, dest, pattern):
    # Only accept links directly to regular files within this same component.
    if source.is_symlink() or not source.is_dir():
        raise ValueError(f"Expected a component directory: {source.name}")
    source = source.resolve(strict=True)
    for path in source.rglob("*"):
        name = path.relative_to(source).as_posix()
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            continue
        if not re.fullmatch(pattern, name):
            raise ValueError(f"Unexpected {dest.name} file: {name}")
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if stat.S_ISLNK(mode):
            link = os.readlink(path)
            if (not name.startswith("lib64/") or not re.fullmatch(r"[A-Za-z0-9_+.-]+", link)
                    or not stat.S_ISREG((path.parent / link).lstat().st_mode)):
                raise ValueError(f"Unsafe library link: {name}")
            target.symlink_to(link)
        elif stat.S_ISREG(mode):
            shutil.copyfile(path, target)
            target.chmod(mode & 0o755)
        else:
            raise ValueError(f"Unsupported file type: {name}")


def validate(root):
    for name in sorted(REQUIRED):
        path = root / name
        if not path.is_file() or path.stat().st_size == 0:
            raise ValueError(f"Missing or empty file: {name}")
        if name in PROGRAMS or name == "install-desktop.sh":
            if not path.stat().st_mode & stat.S_IXUSR:
                raise ValueError(f"Not executable: {name}")
        if name in PROGRAMS or ".so" in path.name:
            with path.open("rb") as stream:
                header = stream.read(20)
            if header[:6] != b"\x7fELF\x02\x01" or header[18:20] != b"\x3e\x00":
                raise ValueError(f"Expected Linux x86_64 ELF: {name}")


def normalize(info):
    info.uid = info.gid = info.mtime = 0
    info.uname = info.gname = ""
    info.mode = 0o777 if info.issym() else 0o755 if info.isdir() or info.mode & 0o100 else 0o644
    return info


def create(version, flutter, flutter_sha256, fishtank, licenses, output):
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version):
        raise ValueError("Expected version X.Y.Z")
    base = f"ModAVD-{version}-linux-x64"
    if output.name != base + ".tar.gz" or os.path.lexists(output):
        raise ValueError(f"Expected a new file named {base}.tar.gz")
    if any(output.resolve().is_relative_to(p.resolve()) for p in (fishtank, licenses)):
        raise ValueError("Place output outside the inputs")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as work:
        root = Path(work) / base
        (root / "sdk").mkdir(parents=True)
        unpack_flutter(flutter, flutter_sha256, root)
        stage_files(fishtank, root / "ui/fishtank",
                    r"fishtank|NOTICE|LICENSE[.A-Za-z0-9_-]*|fonts\.conf|fonts/[\w.-]+\.(?:ttf|ttc|otf|txt)"
                    r"|lib/ca-bundle\.pem|lib64/(?:[\w+-]+/)*[\w+.-]+\.so(?:\.\d+)*")
        stage_files(licenses, root / "LICENSES", r"LICENSE[.]Apache-2[.]0|COPYING(?:\.LIB)?|[\w+.-]+\.txt")
        validate(root)
        for name in ("update.sh", "update.py", "README.txt"):
            shutil.copyfile(Path(__file__).with_name(name), root / name)
        (root / "update.sh").chmod(0o755)
        manifest = {"version": version, "platform": "linux-x64", "flutterui_sha256": flutter_sha256}
        data = {**manifest, "format": update.FORMAT, "files": update.inventory(root)}
        (root / update.MANIFEST).write_text(json.dumps(data, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        temp = Path(work) / output.name
        with temp.open("xb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=6) as gz:
            with tarfile.open(fileobj=gz, mode="w|") as archive:
                archive.add(root, arcname=base, filter=normalize)
        result = {**manifest, "output": output.name, "bytes": temp.stat().st_size, "sha256": digest(temp)}
        os.link(temp, output)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--flutter", required=True, type=Path, help="FlutterUI Linux x64 release tar.gz")
    parser.add_argument("--flutter-sha256", required=True, help="Reviewed digest of the FlutterUI archive")
    parser.add_argument("--fishtank", required=True, type=Path, help="Standalone window directory containing fishtank and lib64")
    parser.add_argument("--licenses", required=True, type=Path, help="Reviewed third-party notices directory")
    parser.add_argument("--output", required=True, type=Path)
    try:
        print(json.dumps(create(**vars(parser.parse_args())), indent=2))
    except (OSError, ValueError, tarfile.TarError, EOFError) as error:
        parser.exit(1, f"Linux packaging failed: {error}\n")


if __name__ == "__main__":
    main()
