# Copyright 2026 jinghero
# SPDX-License-Identifier: Apache-2.0
"""Run python owner_probe.py <patched qemu source> [sh] with POSIX sh or Git Bash."""

import ast
import os
from pathlib import Path
from shlex import quote
import subprocess
import sys
import tempfile


def check(name, links, expected):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "data/system").mkdir(parents=True)
        (root / "data/system/packages.list").write_bytes(b"org.modavd.ime 10235 0\n")
        (root / "proc/net").mkdir(parents=True)
        (root / "proc/net/unix").write_bytes(
            b"0: 2 0 10000 0001 01 41 @modavd_ime\n0: 3 0 0 0001 03 42 @modavd_ime\n"
        )
        for pid, uid, cmd in [(101, 10235, "org.modavd.ime"), (202, 10299, "example")]:
            path = root / "proc" / str(pid)
            (path / "fd").mkdir(parents=True)
            (path / "cmdline").write_bytes(cmd.encode() + b"\0")
            (path / "status").write_bytes(("Uid:" + f" {uid}" * 4 + "\n").encode())

        # Use the shell's ln so Git Bash can represent arbitrary link targets too.
        setup = "".join(
            f"ln -s {quote(target)} proc/{fd} || exit 1\n" for fd, target in links.items()
        )
        result = subprocess.run(
            [shell, "-c", setup + probe], cwd=root, text=True,
            env=dict(os.environ, LC_ALL="C", MSYS="winsymlinks:sys"),
            stdout=subprocess.PIPE, timeout=10, check=True,
        )
        lines = result.stdout.splitlines()
        if (
            lines[:3] != ["PKG 10235", "SOCK 01 41", "SOCK 03 42"]
            or lines[-1:] != ["END"]
            or sorted(lines[3:-1]) != sorted(expected)
        ):
            raise AssertionError(f"{name}: {lines}")
        print(f"OK: {name}")


if __name__ == "__main__":
    shell = sys.argv[2] if len(sys.argv) > 2 else "sh"
    source = Path(sys.argv[1]) / "android/android-ui/apps/fishtank/agents/ime_agent.cpp"
    code = source.read_text(encoding="utf-8").split("const QByteArray script =", 1)[1]
    # Decode the adjacent C++ string literals, redirect only the two filesystem roots.
    probe = ast.literal_eval("(" + code.split(";\n", 1)[0] + ")")
    probe = probe.replace("/proc/", "./proc/").replace("/data/system/", "./data/system/")

    ime = {"101/fd/7": "socket:[41]", "101/fd/8": "socket:[42]"}
    owners = [f"OWNER {n} 101 10235 10235 10235 10235 org.modavd.ime" for n in (41, 42)]
    other = "OWNER 42 202 10299 10299 10299 10299 example"
    check("normal", ime, owners)
    check("mixed owners", {**ime, "202/fd/8": "socket:[42]"}, [*owners, other])
    check("multiline name", {"202/fd/3": "notes\n./proc/101/fd:", "202/fd/8": "socket:[42]"}, [other])
    check("stale record", {
        "202/fd/3": "notes\n./proc/101/fd/7 -> socket:[41]",
        "101/fd/7": "socket:[99]",
    }, [])
    check("unrelated text", {**ime, "202/fd/3": "notes\n./proc/202/fd/9 -> socket:[42]"}, owners)
