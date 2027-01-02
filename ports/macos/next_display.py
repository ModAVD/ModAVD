"""Inspect a fixed Next installation and explicitly authorize its local ad-hoc signatures."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

DISPLAY = "NextDisplay.app"
EXTRAS = "extras/libmodavd_extras.dylib"
ROLES = {"tools/modavd": "org.modavd.cli", DISPLAY: "org.modavd.NextDisplay.lab",
         "tools/modavd-manager": "org.modavd.manager-cli", "ModAVD.app": "org.modavd.manager"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def program(root, relative):
    path = root
    for part in Path(relative).parts:
        path = path / part
        st = path.lstat()
        require(st.st_uid == os.geteuid() and not st.st_mode & 0o022 and
                (stat.S_ISDIR(st.st_mode) if path.name.endswith(".app") or path.name != Path(relative).name
                 else stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_mode & 0o100),
                "Unsafe installation entry")
    return path


def signature(path, role):
    # Only local builds need a registration. A Developer ID installation
    # uses the same-team requirements checked by both processes at runtime.
    cmd = ["/usr/bin/codesign"]
    subprocess.run([*cmd, "--verify", "--strict", "--deep", path], check=True, capture_output=True)
    info = subprocess.run([*cmd, "-dvvv", path], check=True, text=True, capture_output=True).stderr.splitlines()

    def field(name):
        values = [line[len(name) + 1:] for line in info if line.startswith(name + "=")]
        require(len(values) == 1, "Ambiguous signature field")
        return values[0]

    require(field("Identifier") == role and field("Signature") == "adhoc", "Expected the local ad-hoc signing role")
    digest = field("CDHash")
    require(re.fullmatch("[0-9a-f]{40}", digest), "Unexpected signature digest")
    return digest


def inspect(root):
    root = root.resolve(strict=True)
    st = root.stat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid() and not st.st_mode & 0o022,
            "Choose a trusted, user-owned installation")
    pins = [signature(program(root, relative), role) for relative, role in ROLES.items()]
    if os.path.lexists(root / EXTRAS):
        pins.append(signature(program(root, EXTRAS), "org.modavd.extras"))
    require(len(set(pins)) == len(pins), "The signing roles must be distinct")
    return root, "".join(pin + "\n" for pin in pins).encode("ascii")


def register(root, *, replace=False):
    root, data = inspect(root)
    parent = Path.home().resolve(strict=True)
    for part in ("Library", "Application Support", "ModAVD", "NextDisplay"):
        parent = parent / part
        parent.mkdir(mode=0o700, exist_ok=True)
        st = parent.lstat()
        require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid() and not st.st_mode & 0o022,
                "Unsafe application support directory")
    require(stat.S_IMODE(st.st_mode) == 0o700, "NextDisplay registration directory must be private")
    target = parent / (hashlib.sha256(os.fsencode(root)).hexdigest() + ".pair")
    if os.path.lexists(target):
        st = target.lstat()
        require(stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o600 and st.st_nlink == 1 and
                st.st_uid == os.geteuid() and st.st_size in (164, 205), "Unsafe existing registration")
        if target.read_bytes() == data:
            return
        require(replace, "Signatures changed. Verify all installed programs before using --replace")
    with tempfile.NamedTemporaryFile(dir=parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            if replace:
                os.replace(tmp, target)
            else:
                os.link(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="Trusted directory containing ModAVD.app and NextDisplay.app")
    parser.add_argument("--replace", action="store_true", help="Reauthorize a verified local upgrade")
    args = parser.parse_args()
    try:
        require(sys.platform == "darwin", "Requires macOS")
        register(args.root, replace=args.replace)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error) if isinstance(error, ValueError) else "Could not verify or register this installation")
    print("Registered the local NextDisplay installation for this user.")


if __name__ == "__main__":
    main()
