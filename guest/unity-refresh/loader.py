"""Explicit developer-session loader for native ModAVD Unity refresh library.

No install, root enable, process spawn, security-policy change or APK change.
Requires an already provisioned, authorized rooted developer image and a local
official Frida server forwarded over the selected private ADB connection.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import threading
import time

VERSION = "17.32.1"
SERVER_X86_64_SHA256 = "b1b2eadc628290ceec15b16b9baf02d18a907a0ca90f17351a05486a55111ec4"
SECURITY = re.compile(r"anogs|tersafe|anticheat|anti-cheat|tss_sdk", re.I)
PACKAGE = re.compile(r"[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+")
SHA = re.compile(r"[0-9a-f]{64}")
LIBRARIES = ("/system/lib64/libmodavd_unity_refresh.modavdunity.so",)


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def expected_payload_digest():
    expected = "x86_64/libmodavd_unity_refresh.modavdunity.so"
    entries = [line.split() for line in Path(__file__).with_name("payload.SHA256SUMS.txt").read_text().splitlines()]
    matches = [digest for digest, name in entries if name == expected]
    require(len(matches) == 1 and SHA.fullmatch(matches[0]), "Missing or invalid native payload pin")
    return matches[0]


def ini_config(path):
    return dict(line.split("=", 1) for line in path.read_text(encoding="utf-8-sig").splitlines() if "=" in line)


def device_config(root, index):
    root = root.resolve(strict=True)
    require(type(index) is int and 0 <= index <= 9 and index != 5, "Unsupported ModAVD instance")
    metadata = json.loads((root / "mas-avd.json").read_text(encoding="utf-8-sig"))
    instance = metadata["instances"][str(index)]
    require(instance.get("engine") == "next" and instance.get("initialized") is True, "Initialized Next required")
    avd = root / "avd" / f"mas_{index}.avd"
    ini = ini_config(root / "avd" / f"mas_{index}.ini")
    require(Path(ini.get("path", "")).resolve() == avd.resolve(strict=True), "AVD identity mismatch")
    base = metadata.get("portBase", 20000)
    # Manager-owned ADB server uses emulator-<console> serials. The separate
    # script-facing ADB server uses NAT endpoint identities, and may omit the
    # selected Next instance entirely. Never scan/fallback to another server.
    private = metadata.get("adbServerPort", 20050)
    script = metadata.get("scriptAdbServerPort", 20048 if private == 20049 else 20049)
    require(type(base) is int and 1100 <= base <= 49000 and base % 100 == 0 and base != 5500,
            "Unsupported private instance port plan")
    instance_ports = {base + i * 10 + j for i in range(10) if i != 5 for j in range(3)}
    require(type(private) is int and 1024 <= private <= 65535 and private != 5037 and
            private not in instance_ports and private != script, "Invalid manager private ADB port")
    executable = root / "sdk" / "platform-tools" / "adb.exe"
    require(executable.is_file(), "ModAVD SDK ADB missing")
    return executable, private, f"emulator-{base + index * 10}", f"mas_{index}"


def adb_for(executable, private, serial, *, deadline=None):
    def adb(*args):
        timeout = 15
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Dwell validation deadline reached")
            timeout = min(timeout, remaining)
        return subprocess.run([str(executable), "-H", "127.0.0.1", "-P", str(private), "-s", serial, *args],
                              check=True, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout).stdout.strip()
    return adb


def validate_context(adb, args, serial, avd, pid=None):
    require(adb("emu", "avd", "name").splitlines()[:1] == [avd], "ADB instance identity mismatch")
    require(adb("shell", "getenforce") == "Enforcing", "SELinux must stay enforcing")
    require(adb("shell", "su", "0", "id").startswith("uid=0("), "Existing authorized root required")
    require(adb("shell", "getprop", "ro.product.cpu.abi") == "x86_64",
            "Only the pinned x86_64 official server is supported by this loader")
    sockets = adb("shell", "su", "0", "ss", "-lntp")
    listeners = [line for line in sockets.splitlines()
                 if len(line.split()) >= 5 and line.split()[3].endswith(":27042")]
    require(len(listeners) == 1 and listeners[0].split()[3] == "127.0.0.1:27042",
            "Frida server must bind guest loopback only")
    server_pids = set(re.findall(r"\bpid=(\d+)\b", listeners[0]))
    require(len(server_pids) == 1, "Cannot verify listener owner")
    server = adb("shell", "su", "0", "sha256sum", "/proc/" + next(iter(server_pids)) + "/exe").split()
    require(server and server[0] == SERVER_X86_64_SHA256, "Official Frida server digest mismatch")
    display = adb("shell", "dumpsys", "display")
    active = re.findall(r"mActiveRenderFrameRate=([0-9.]+)", display)
    require(any(float(rate) + .01 >= args.fps for rate in active), "Active display rate below target")
    apk = adb("shell", "pm", "path", args.package)
    require(re.fullmatch(r"package:/data/app/[A-Za-z0-9_~./=-]+/base\.apk", apk) and
            ".." not in apk.split("/"), "One ordinary installed APK path required")
    digest = adb("shell", "sha256sum", apk[8:]).split()
    require(digest and digest[0] == args.apk_sha256, "Selected APK digest mismatch")
    actual = adb("shell", "pidof", args.package)
    require(actual.isdecimal() and (pid is None or actual == pid), "App process absent or changed")
    maps = adb("shell", "su", "0", "cat", "/proc/" + actual + "/maps")
    require("libunity.so" in maps and "libil2cpp.so" in maps, "Supported Unity native runtime not loaded")
    require(not SECURITY.search(maps), "Known protection module loaded; stop")
    # Never contact a remote host or a forward assigned to another instance.
    rows = [line.split() for line in adb("forward", "--list").splitlines()]
    selected = [r for r in rows if len(r) == 3 and r[1] == f"tcp:{args.frida_port}"]
    require(selected == [[serial, f"tcp:{args.frida_port}", "tcp:27042"]], "Not exclusive loopback transport")
    return actual


def validate(adb, args, serial, avd, pid=None):
    actual = validate_context(adb, args, serial, avd, pid)
    expected = expected_payload_digest()
    require(args.library_sha256 == expected, "Selected native payload digest differs from source pin")
    library = adb("shell", "sha256sum", args.guest_library).split()
    require(library and library[0] == expected, "Native payload digest mismatch")
    return actual


def run(args):
    import frida
    require(frida.__version__ == VERSION, "Unexpected Frida dependency version")
    executable, private, serial, avd = device_config(args.root, args.instance)
    adb = adb_for(executable, private, serial)

    def bounded(fn, *argv):
        token = frida.Cancellable()
        timer = threading.Timer(15, token.cancel)
        timer.daemon = True
        timer.start()
        try:
            with token:
                return fn(*argv)
        finally:
            timer.cancel()

    pid = validate(adb, args, serial, avd)
    device = bounded(frida.get_device_manager().add_remote_device, f"127.0.0.1:{args.frida_port}")
    require(len([app for app in bounded(device.enumerate_applications)
                 if app.identifier == args.package and app.pid == int(pid)]) == 1, "Frida app identity mismatch")
    validate(adb, args, serial, avd, pid)
    session = bounded(device.attach, int(pid))
    script = None
    pending_restore = False
    try:
        script = bounded(session.create_script, Path(__file__).with_name("loader.js").read_text(encoding="utf-8"))
        bounded(script.load)
        validate(adb, args, serial, avd, pid)
        pending_restore = True
        result = bounded(script.exports_sync.apply, args.package, int(pid), args.guest_library, args.fps)
        require(result["code"] in (0, 1), f"Native adapter declined: {result}")
        print(json.dumps({"applied": result}), flush=True)
        deadline = time.monotonic() + args.seconds
        while time.monotonic() < deadline:
            time.sleep(min(1, max(0, deadline - time.monotonic())))
            validate(adb, args, serial, avd, pid)
            bounded(script.exports_sync.status, args.package, int(pid))
    finally:
        try:
            if pending_restore and script is not None:
                validate(adb, args, serial, avd, pid)
                restored = bounded(script.exports_sync.restore, args.package, int(pid))
                require(restored["code"] >= 0, f"Restoration not verified: {restored}")
                print(json.dumps({"restored": restored}), flush=True)
        except Exception as err:
            # Do not work around a security check or a process exit. Restarting
            # the app naturally discards this session's in-memory modification.
            raise RuntimeError("Restoration unavailable; close/restart selected app without adapter") from err
        finally:
            try:
                if script is not None:
                    bounded(script.unload)
            finally:
                bounded(session.detach)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--instance", type=int, required=True)
    p.add_argument("--package", required=True)
    p.add_argument("--apk-sha256", required=True)
    p.add_argument("--guest-library", choices=LIBRARIES, required=True)
    p.add_argument("--library-sha256", required=True)
    p.add_argument("--frida-port", type=int, required=True)
    p.add_argument("--fps", type=int, required=True)
    p.add_argument("--seconds", type=int, default=30)
    p.add_argument("--authorized-app", action="store_true", required=True,
                   help="I control this test app/image or have explicit app-operator authorization")
    args = p.parse_args()
    require(PACKAGE.fullmatch(args.package) and len(args.package) < 128, "Invalid package")
    require(SHA.fullmatch(args.apk_sha256) and SHA.fullmatch(args.library_sha256), "SHA-256 required")
    require(1024 <= args.frida_port <= 65535 and args.frida_port != 5037, "Invalid loopback port")
    require(60 < args.fps <= 500 and 1 <= args.seconds <= 300, "Unsupported session range")
    run(args)


if __name__ == "__main__":
    main()
