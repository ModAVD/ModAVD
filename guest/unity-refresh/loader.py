"""Shared identity, integrity and private-transport guards for the CModule developer controller."""
from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import shlex
import socket
import struct
import subprocess
import tempfile
import time

VERSION = "17.32.1"
SERVER_X86_64_SHA256 = "b1b2eadc628290ceec15b16b9baf02d18a907a0ca90f17351a05486a55111ec4"
SECURITY = re.compile(r"anogs|tersafe|anticheat|anti-cheat|tss_sdk", re.I)
PACKAGE = re.compile(r"[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+")
SHA = re.compile(r"[0-9a-f]{64}")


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
    def adb(*args, timeout=15):
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Dwell validation deadline reached")
            timeout = min(timeout, remaining)
        return subprocess.run([str(executable), "-H", "127.0.0.1", "-P", str(private), "-s", serial, *args],
                              check=True, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout).stdout.strip()
    return adb


def check_avd(adb, avd):
    lines = [x.strip() for x in adb("emu", "avd", "name").splitlines() if x.strip()]
    require(lines in ([avd], [avd, "OK"]), "ADB instance identity mismatch")


def select_target(configured, display):
    """Use only verified current Android render rates, never a synthetic 240 cap."""
    require(type(configured) is int and 15 <= configured <= 500, "Configured refresh is outside 15-500 Hz")
    active = [float(x) for x in re.findall(r"mActiveRenderFrameRate=([0-9]+(?:\.[0-9]+)?)(?=\s|[,}]|$)", display)]
    require(active and all(math.isfinite(rate) and 0 < rate <= 1000 for rate in active),
            "Active display render rate not verified")
    # If multiple render displays are reported, use the lowest verified rate
    # instead of claiming another display's rate applies to the selected app.
    return min(configured, math.floor(min(active)+0.01))


def validate_app(adb, args, avd, pid=None, *, verify_digest=True):
    check_avd(adb, avd)
    require(adb("shell", "getenforce") == "Enforcing", "SELinux must stay enforcing")
    require(adb("shell", "su", "0", "id").startswith("uid=0("), "Existing authorized root required")
    require(adb("shell", "getprop", "ro.product.cpu.abi") == "x86_64",
            "Only the pinned x86_64 official server is supported by this controller")
    require(select_target(args.fps, adb("shell","dumpsys","display")) == args.fps,
            "Active display rate below session target")
    apk = adb("shell", "pm", "path", args.package)
    require(re.fullmatch(r"package:/data/app/[A-Za-z0-9_~./=-]+/base\.apk", apk) and
            ".." not in apk.split("/"), "One ordinary installed APK path required")
    if verify_digest:
        digest = adb("shell", "sha256sum", apk[8:]).split()
        require(digest and digest[0] == args.apk_sha256, "Selected APK digest mismatch")
    actual = adb("shell", "pidof", args.package)
    require(actual.isascii() and actual.isdecimal() and int(actual)>1 and (pid is None or actual == pid), "App process absent or changed")
    maps = adb("shell", "su", "0", "cat", "/proc/" + actual + "/maps")
    require("libunity.so" in maps and "libil2cpp.so" in maps, "Supported Unity native runtime not loaded")
    require(not SECURITY.search(maps), "Known protection module loaded; stop")
    return actual

def listener(adb):
    rows = [line for line in adb("shell", "su", "0", "ss", "-lntp").splitlines()
            if len(line.split()) >= 5 and line.split()[3].endswith(":27042")]
    if not rows:
        return None
    pids = re.findall(r"\bpid=(\d+)\b", rows[0])
    require(len(rows) == 1 and rows[0].split()[3] == "127.0.0.1:27042" and
            len(pids) == 1 and int(pids[0]) > 1, "Unexpected debugger listener")
    return pids[0]


def forward_rows(adb):
    return [line.split() for line in adb("forward", "--list").splitlines() if line.strip()]


def forward_matches(adb, serial, port):
    selected = [r for r in forward_rows(adb) if len(r) >= 2 and r[1] == f"tcp:{port}"]
    if not selected:
        return False
    require(selected == [[serial, f"tcp:{port}", "tcp:27042"]], "Debugger forward ownership changed")
    return True


def host_listener(port, owner=None):
    """Windows TCP owner-PID listener table; reject wildcards or other owners."""
    require(os.name == "nt", "Windows developer transport required")
    api = ctypes.WinDLL("iphlpapi").GetExtendedTcpTable
    api.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.c_int,
                    ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    api.restype = ctypes.c_ulong
    found = []
    for family, fmt in ((socket.AF_INET, "<6I"), (socket.AF_INET6, "<16sII16sIIII")):
        size = ctypes.c_ulong()
        code = api(None, ctypes.byref(size), 0, family, 3, 0)
        require(code in (0, 122) and 4 <= size.value <= 16 * 1024 * 1024, "Cannot inspect host TCP listeners")
        table = ctypes.create_string_buffer(size.value)
        require(api(table, ctypes.byref(size), 0, family, 3, 0) == 0, "Cannot inspect host TCP listeners")
        count, = struct.unpack_from("<I", table)
        step = struct.calcsize(fmt)
        require(4 + count * step <= len(table), "Invalid host TCP table")
        for offset in range(4, 4 + count * step, step):
            row = struct.unpack_from(fmt, table, offset)
            address = struct.pack("<I", row[1]) if family == socket.AF_INET else row[0]
            local_port, pid = socket.ntohs(row[2] & 0xffff), row[-1]
            if local_port == port:
                allowed = (address == b"\x7f\x00\x00\x01" if family == socket.AF_INET else
                           address == b"\x00" * 15 + b"\x01")
                require(allowed and pid > 1 and (owner is None or owner == pid),
                        "Host ADB/forward listener is not verified loopback-only")
                found.append((family, pid))
    require(any(f == socket.AF_INET for f, _ in found) and len({p for _, p in found}) == 1,
            "Expected one verified host listener owner")
    return found[0][1]


GUEST_SERVER_SIZE = 174471208
LAUNCHER = """#!/system/bin/sh
dir="$1"
cleanup() { rm -f "$dir/frida-server" "$dir/token" "$dir/pid" "$dir/run.sh"; rmdir "$dir"; }
trap cleanup EXIT
timeout -k 5 "$2" sh -c 'echo "$$" > "$1/pid"; exec "$1/frida-server" --listen 127.0.0.1:27042 --token "$(cat "$1/token")"' sh "$dir"
"""


def copy_server(source, dest):
    require(source.is_absolute() and source.is_file() and source.stat().st_size == GUEST_SERVER_SIZE,
            "Select the exact pinned official Frida server executable")
    digest = hashlib.sha256()
    with source.open("rb") as inp, dest.open("xb") as out:
        size = 0
        while chunk := inp.read(1024*1024):
            size += len(chunk)
            require(size <= GUEST_SERVER_SIZE, "Frida server size changed")
            digest.update(chunk)
            out.write(chunk)
    require(size == GUEST_SERVER_SIZE and digest.hexdigest() == SERVER_X86_64_SHA256,
            "Official Frida server digest mismatch")


class Transport:
    """One instance, boot, root-owned server and forward; no mounting or policy changes."""
    def __init__(self, args, cancel):
        self.args, self.cancel = args, cancel
        self.executable, self.private, self.serial, self.avd = device_config(args.root, args.instance)
        self.adb = adb_for(self.executable, self.private, self.serial)
        self.remote = "/data/local/tmp/modavd-unity-" + secrets.token_hex(16)
        self.token = secrets.token_hex(32)
        self.boot = self.adb("shell", "cat", "/proc/sys/kernel/random/boot_id")
        require(not self.args.expected_boot_id or self.args.expected_boot_id==self.boot,
                "Selected launch belongs to an old guest boot")
        require(re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", self.boot),
                "Cannot verify guest boot identity")
        self.allocated = self.launched = self.forward_attempted = False
        self.port = None
        self.pid = None

    def check_enabled(self):
        metadata = json.loads((self.args.root/"mas-avd.json").read_text(encoding="utf-8-sig"))
        value = metadata["instances"][str(self.args.instance)].get("unityHighRefresh", True)
        require(value is True,"High-refresh compatibility disabled or invalid preference")

    def check_boot(self, adb=None):
        adb = adb or self.adb
        check_avd(adb, self.avd)
        require(adb("shell", "cat", "/proc/sys/kernel/random/boot_id") == self.boot,
                "Selected guest boot changed")

    def check_cancel(self):
        require(not (self.cancel.exists() or self.cancel.is_symlink()), "Developer session cancelled")

    def root(self, command, timeout=15):
        return self.adb("shell", "su 0 sh -c " + shlex.quote(command), timeout=timeout)

    def owned(self, pid, adb=None):
        adb = adb or self.adb
        if not pid or not pid.isdecimal() or int(pid) <= 1:
            return False
        try:
            return (adb("shell", "su", "0", "readlink", f"/proc/{pid}/exe") == self.remote+"/frida-server" and
                    adb("shell", "su", "0", "sha256sum", f"/proc/{pid}/exe").split() ==
                    [SERVER_X86_64_SHA256, f"/proc/{pid}/exe"])
        except subprocess.CalledProcessError:
            return False

    def open(self):
        self.check_cancel()
        self.check_enabled()
        self.check_boot()
        self.host_pid = host_listener(self.private)
        require(self.root('[ -x /data/adb/ksud ] && command -v timeout >/dev/null && command -v nohup >/dev/null && echo ready') == "ready",
                "Supported existing KernelSU developer root required")
        require(listener(self.adb) is None and
                not any(r[:1] == [self.serial] and r[-1:] == ["tcp:27042"] for r in forward_rows(self.adb)),
                "Debugger port already in use")
        with tempfile.TemporaryDirectory(prefix="transport-", dir=Path(__file__).parent) as temp:
            temp = Path(temp)
            asset = "/data/adb/modules/modavd/assets/unity-refresh/frida-server"
            present = self.root(f"if [ -e {asset} ] || [ -L {asset} ]; then echo present; fi") == "present"
            if present:
                self.root(f'test "$(readlink -f {asset})" = {asset} && '
                          f'test "$(stat -c %u {asset})" = 0 && '
                          f'test "$(sha256sum {asset} | cut -d " " -f 1)" = {SERVER_X86_64_SHA256}')
            else:
                copy_server(self.args.frida_server, temp/"frida-server")
            (temp/"token").write_text(self.token, encoding="ascii")
            (temp/"run.sh").write_bytes(LAUNCHER.encode("ascii"))
            launch_hash = hashlib.sha256(LAUNCHER.encode("ascii")).hexdigest()
            self.check_cancel()
            self.adb("shell", "mkdir", "-m", "700", self.remote)
            self.allocated = True
            for name in ("frida-server", "token", "run.sh"):
                self.check_cancel()
                if name == "frida-server" and present:
                    self.root(f"cp {asset} {self.remote}/frida-server", 30)
                else:
                    self.adb("push", str(temp/name), self.remote+"/"+name, timeout=120)
            d = self.remote
            self.root(f'test "$(sha256sum {d}/frida-server | cut -d " " -f 1)" = {SERVER_X86_64_SHA256} && '
                      f'test "$(sha256sum {d}/run.sh | cut -d " " -f 1)" = {launch_hash} && '
                      f'chown 0:0 {d} {d}/frida-server {d}/token {d}/run.sh && '
                      f'chmod 700 {d} {d}/frida-server {d}/run.sh && chmod 600 {d}/token', 30)
            self.check_boot()
            self.check_cancel()
            self.launched = True
            self.root(f"nohup sh {d}/run.sh {d} {self.args.seconds+600} >/dev/null 2>&1 </dev/null &")
        for _ in range(20):
            self.check_cancel()
            self.pid = listener(self.adb)
            if self.pid:
                break
            time.sleep(.5)
        require(self.owned(self.pid), "Official debugger listener identity not verified")
        self.forward_attempted = True
        value = self.adb("forward", "--no-rebind", "tcp:0", "tcp:27042")
        require(value.isdecimal() and 1024 <= int(value) <= 65535 and int(value) != 5037,
                "Unable to allocate private debugger forward")
        self.port = int(value)
        metadata = json.loads((self.args.root/"mas-avd.json").read_text(encoding="utf-8-sig"))
        base = metadata.get("portBase",20000)
        reserved = {base+i*10+j for i in range(10) if i != 5 for j in range(3)}
        reserved |= {self.private, metadata.get("scriptAdbServerPort",20048 if self.private == 20049 else 20049)}
        require(self.port not in reserved and forward_matches(self.adb,self.serial,self.port),
                "Private debugger forward collided or ownership changed")
        host_listener(self.port, self.host_pid)
        self.check_boot()

    def verify(self, adb=None, *, strict=True):
        adb = adb or self.adb
        self.check_enabled()
        self.check_boot(adb)
        require(listener(adb) == self.pid and
                (self.owned(self.pid,adb) if strict else
                 adb("shell","su","0","readlink",f"/proc/{self.pid}/exe")==self.remote+"/frida-server") and
                forward_matches(adb,self.serial,self.port), "Owned debugger transport changed")
        host_listener(self.private,self.host_pid)
        host_listener(self.port,self.host_pid)

    def close(self):
        if not self.allocated:
            return
        self.check_boot()
        failures = []
        try:
            if self.port is None and self.forward_attempted:
                require(not any(r[:1] == [self.serial] and r[-1:] == ["tcp:27042"]
                                for r in forward_rows(self.adb)), "Unknown forward; cleanup not confirmed")
            elif self.port is not None and forward_matches(self.adb,self.serial,self.port):
                self.adb("forward","--remove",f"tcp:{self.port}")
                require(not forward_matches(self.adb,self.serial,self.port), "Debugger forward cleanup not confirmed")
        except Exception:
            failures.append("forward")
        try:
            if self.launched:
                d = self.remote
                pid = self.root(f"if [ -f {d}/pid ]; then cat {d}/pid; fi")
                if self.owned(pid):
                    self.root(f'test "$(readlink /proc/{pid}/exe)" = {d}/frida-server && '
                              f'test "$(sha256sum /proc/{pid}/exe | cut -d " " -f 1)" = {SERVER_X86_64_SHA256} && kill -TERM {pid}', 20)
                    for _ in range(10):
                        if not self.owned(pid):
                            break
                        time.sleep(.2)
                    require(not self.owned(pid), "Debugger stop not confirmed")
                require(listener(self.adb) is None, "Debugger listener remains")
            d = self.remote
            self.root(f"if [ -d {d} ]; then rm -f {d}/frida-server {d}/token {d}/pid {d}/run.sh && rmdir {d}; fi; test ! -e {d}")
        except Exception:
            failures.append("guest")
        require(not failures, "Developer transport cleanup unavailable; guest watchdog may expire")
