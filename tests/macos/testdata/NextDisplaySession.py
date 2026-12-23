"""Process-level v1 regression with an ad-hoc signed, RPC-free peer."""

import array
from concurrent.futures import ThreadPoolExecutor
import contextlib
import ctypes
import json
import os
from pathlib import Path
import re
import secrets
import select
import shutil
import socket
import stat
import struct
import subprocess
import sys
import threading
import time


ROOT = Path(subprocess.check_output(["getconf", "DARWIN_USER_TEMP_DIR"], text=True).strip()).resolve()
BOOT = "abcdabcd-abcd-abcd-abcd-abcdabcdabcd"
BEAT = struct.pack("<BI", 1, 37) + BOOT.encode() + b"\n"


def digest(path):
    raw = subprocess.check_output(["codesign", "-d", "--verbose=4", path], stderr=subprocess.STDOUT)
    return re.search(rb"(?m)^CDHash=([a-f0-9]{40})$", raw)[1]


def packet(data):
    body = json.dumps(data, separators=(",", ":")).encode()
    return struct.pack("!I", len(body)) + body


def reply(conn, request):
    length, = struct.unpack("!I", conn.recv(4, socket.MSG_WAITALL))
    assert 0 < length <= 65536
    body = json.loads(conn.recv(length, socket.MSG_WAITALL))
    assert "grpc_token" not in body and "grpc_port" not in body
    assert all(body[k] == v for k, v in request.items())
    return body


def call(target, command, stream=None, *, replay=None, drop=False):
    key = target["rendezvous"]
    hello = dict(window_protocol=1, command=command, window_session_id=key * 2,
                 boot_id=target["boot"], launch_id=target["launch"],
                 client_nonce=secrets.token_hex(16), request_id=target["request"])
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(4)
        conn.connect(str(ROOT / ("mv." + key) / "w"))
        conn.sendall(packet(hello))
        first = reply(conn, hello)
        assert first["state"] == "Challenge"
        nonce = first["nonce"]
        assert re.fullmatch("[0-9a-f]{32}", nonce) and replay != nonce
        request = dict(hello, nonce=replay or nonce)
        if stream is not None:
            body = packet(dict(request, qemu_pid=target["pid"], qemu_created=target["created"],
                               grpc_port=65535, grpc_token="synthetic"))
            rights = array.array("i", [stream.fileno()])
            assert conn.sendmsg([body], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, rights)]) == len(body)
        else:
            conn.sendall(packet(request))
        if drop:
            # Only the response is lost. Reconcile on a different connection.
            # Keep peer authentication possible until the first response
            # byte is queued, then drop the entire frame without parsing.
            assert conn.recv(1, socket.MSG_PEEK)
            conn.close()
            return call(target, "Status")
        return reply(conn, dict(hello, nonce=nonce))


def event(proc):
    assert select.select([proc.stdout], [], [], 6)[0]
    return proc.stdout.readline().strip()


@contextlib.contextmanager
def session(work, label, *, pending=False):
    key = secrets.token_hex(8)
    folder = ROOT / ("mv." + key)
    directory = work / "avd"
    directory.mkdir(parents=True)
    shutil.copy2("peer", directory / "peer")
    read, write = socket.socketpair()
    args = ["./peer", key, label] + (["hold"] if pending else [])
    with read, write, subprocess.Popen(args, cwd=directory, stdout=subprocess.PIPE,
                                       bufsize=0) as proc:
        stop = threading.Event()

        def beats():
            while not stop.wait(.5):
                try:
                    write.sendall(BEAT)
                except OSError:
                    return

        monitor = threading.Thread(target=beats, daemon=True)
        try:
            read.shutdown(socket.SHUT_WR)
            target = dict(rendezvous=key, boot=BOOT, launch=secrets.token_hex(16),
                          request=secrets.token_hex(16), pid=proc.pid, created=int(event(proc)))
            (directory / ".mas_0.window").write_text(json.dumps(target))
            assert stat.S_IMODE(folder.stat().st_mode) == 0o700
            assert stat.S_IMODE((folder / "w").stat().st_mode) == 0o600
            write.sendall(BEAT[:3])
            write.sendall(BEAT[3:])
            monitor.start()
            if pending:
                # Revoke through a second connection while the first frame is withheld.
                with ThreadPoolExecutor(1) as pool:
                    attach = pool.submit(call, target, "Attach", read)
                    assert event(proc) == b"preparing"
                    start = time.monotonic()
                    assert call(target, "Revoke")["state"] == "Closed"
                    assert time.monotonic() - start < 5
                    assert attach.result()["state"] == "Preparing"
                assert event(proc) == b"released"
                yield
                assert proc.wait(timeout=5) == 0 and not folder.exists()
                assert not (ROOT / f"mv.input.{proc.pid}.{target['created']}").exists()
                return
            ready = call(target, "Attach", read, drop=True)
            deadline = time.monotonic() + 3
            while ready["state"] == "Preparing" and time.monotonic() < deadline:
                time.sleep(.02)
                ready = call(target, "Status")
            assert ready["state"] == "Ready"
            assert call(target, "Attach", read)["error"] == "stale_session"
            read.close()
            wrong = dict(target, request=secrets.token_hex(16))
            assert call(wrong, "Commit")["error"] == "stale_session"
            assert call(target, "Status")["state"] == "Ready"
            # Commit from a short-lived process and lose its response too.
            subprocess.run([sys.executable, "-B", "-I", "session.py", "commit"],
                           input=json.dumps(target).encode(), check=True, timeout=6)
            assert event(proc) == b"interactive" and proc.poll() is None
            assert call(target, "Hide")["state"] == "Active"
            assert event(proc) == b"hidden"
            assert call(target, "Commit")["state"] == "Active"
            assert not select.select([proc.stdout], [], [], .1)[0]
            active = call(target, "Activate")
            assert active["state"] == "Active"
            assert event(proc) == b"revealed"
            assert call(target, "Revoke", replay=active["nonce"])["error"] == "stale_session"
            assert call(dict(target, launch="old"), "Revoke")["error"] == "stale_session"
            assert call(target, "Status")["state"] == "Active"
            write.sendall(BEAT)
            yield target, proc, write, stop
            assert proc.wait(timeout=6) == 0
            assert not folder.exists()
            assert not (ROOT / f"mv.input.{proc.pid}.{target['created']}").exists()
            if write.fileno() >= 0:
                write.settimeout(1)
                assert write.recv(1) == b""
        finally:
            stop.set()
            if monitor.ident is not None:
                monitor.join()
            if proc.poll() is None:
                write.close()
                proc.wait(timeout=6)


def run():
    os.umask(0o077)
    # Pin the running image, including on framework builds of Python.
    executable = ctypes.create_string_buffer(4096)
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    assert lib.proc_pidpath(os.getpid(), executable, len(executable)) > 0
    pins = digest(os.fsdecode(executable.value)) + b"\n" + digest("peer") + b"\n"
    label = secrets.token_hex(8)
    manifest = ROOT / ("mv.peer." + label)
    with manifest.open("xb") as f:
        f.write(pins)
    try:
        with session(Path("等待首帧"), label, pending=True):
            pass
        with session(Path("根 A"), label) as (a, one, output, _):
            with session(Path("根 B"), label) as (b, two, _, _):
                assert one.pid != two.pid and a["rendezvous"] != b["rendezvous"]
                assert call(dict(b, launch=a["launch"]), "Detach")["error"] == "stale_session"
                assert call(b, "Detach")["state"] == "Closed"
                assert event(two) == b"released"
            assert call(a, "Reveal")["state"] == "Active"
            output.close()
            assert event(one) == b"paused"
        with session(Path("重启"), label) as (_, proc, output, stop):
            stop.set()
            output.sendall(BEAT[:5] + b"0" + BEAT[6:])
            assert event(proc) == b"paused"
        with session(Path("停顿"), label) as (_, proc, output, stop):
            stop.set()
            start = time.monotonic()
            output.sendall(BEAT)
            assert event(proc) == b"paused"
            assert 2.9 <= time.monotonic() - start < 6
    finally:
        manifest.unlink()


if __name__ == "__main__":
    if sys.argv[1:] == ["commit"]:
        assert call(json.load(sys.stdin), "Commit", drop=True)["state"] == "Active"
    else:
        run()
