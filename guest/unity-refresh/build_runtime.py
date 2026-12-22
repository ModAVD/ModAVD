"""Build a local, pinned Windows x64 Unity test runtime from official archives.

This is a local runtime assembly helper, not a redistributable package. Frida third-party
binary notices must be audited before enabling publication of this runtime.
"""
from __future__ import annotations

import argparse
import hashlib
import lzma
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
import zipfile

ARCHIVES = {
    "python": ("python-3.14.11-embed-amd64.zip", "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"),
    "wheel": ("frida-17.32.1-cp37-abi3-win_amd64.whl", "93ad6ddb85f93373fdd3fc93981c3e8f373e97e4d617968fa1682ab267e9f912"),
    "server": ("frida-server-17.32.1-android-x86_64.xz", "8f3ae0a4218fb02122ff5a193597d65c301538010ecceaa30b6e2a342c6dd2bb"),
}
SERVER_SHA256 = "b1b2eadc628290ceec15b16b9baf02d18a907a0ca90f17351a05486a55111ec4"
PINS = Path(__file__).with_name("runtime.SHA256SUMS.txt")


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read_archive(path, key):
    name, digest = ARCHIVES[key]
    if path.name != name or not path.is_file() or path.is_symlink() or sha(path) != digest:
        raise ValueError(f"Unexpected official archive or digest: {key}")
    return path


def extract_zip(path, dest):
    """Reject aliases, encoded traversal, links and duplicate destinations."""
    with zipfile.ZipFile(path) as archive:
        seen = set()
        for item in archive.infolist():
            parts = PurePosixPath(item.filename).parts
            if (not parts or item.filename.startswith(("/", "\\")) or "\\" in item.filename
                    or any(p in ("", ".", "..") or p.rstrip(" .") != p or ":" in p for p in parts)
                    or stat.S_ISLNK(item.external_attr >> 16)):
                raise ValueError("Unsafe runtime archive member")
            target = dest.joinpath(*parts)
            key = "/".join(parts).casefold()
            if key in seen or target.exists():
                raise ValueError("Duplicate runtime archive member")
            seen.add(key)
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=False)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as src, target.open("xb") as out:
                    shutil.copyfileobj(src, out)


def records(runtime):
    result = {}
    for path in sorted(runtime.rglob("*")):
        if path.is_symlink() or not path.is_dir() and not path.is_file():
            raise ValueError("Linked or non-regular runtime files")
        if path.is_file():
            result[path.relative_to(runtime).as_posix()] = sha(path)
    return result


def format_records(sums):
    return "".join(f"{digest}  {name}\n" for name, digest in sorted(sums.items()))


def build(archives, output, *, verify=True):
    archives = archives.resolve(strict=True)
    output = output.resolve()
    if output.exists():
        raise ValueError("Runtime output must be a new directory")
    for name in ARCHIVES:
        read_archive(archives / ARCHIVES[name][0], name)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        runtime = Path(temp) / "runtime"
        runtime.mkdir()
        extract_zip(archives / ARCHIVES["python"][0], runtime)
        extract_zip(archives / ARCHIVES["wheel"][0], runtime)
        with lzma.open(archives / ARCHIVES["server"][0], "rb") as src, (runtime / "frida-server").open("xb") as out:
            shutil.copyfileobj(src, out)
        if sha(runtime / "frida-server") != SERVER_SHA256:
            raise ValueError("Unexpected unpacked Frida server SHA-256")
        if not (runtime / "LICENSE.txt").is_file() or not (runtime / "frida-17.32.1.dist-info/licenses/COPYING").is_file():
            raise ValueError("Missing official archive license")
        # Keep CPython's stock isolated _pth. The verified launcher explicitly
        # adds its adjacent staged controller directory; no PATH/site fallback.
        text = format_records(records(runtime))
        if verify and text != PINS.read_text(encoding="utf-8"):
            raise ValueError("Built runtime differs from source-pinned file tree")
        runtime.rename(output)
    return text


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.archives, args.output)
