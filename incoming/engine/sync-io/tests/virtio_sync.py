"""Exercise a real virtio-blk PCI queue with QTest, using only scratch files.

Pass a QTest-enabled QEMU x86_64 binary and its firmware directory. Pass
--wine on a POSIX test host to run a Windows binary in an isolated prefix.
"""

import argparse
from contextlib import contextmanager
import json
import os
import signal
from pathlib import Path
import socket
import struct
import subprocess
import tempfile
import time


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def path_for_vm(path, wine):
    absolute = str(Path(path).resolve(strict=True))
    return "Z:" + absolute.replace("/", "\\") if wine else absolute


META = ("l2_update", "refblock_update_part")


def use_qcow2(policy, error):
    return error in META or (policy == "off" and error == "flush")


@contextmanager
def machine(opts, directory, policy, error, immediate, trace=False, abrupt=False):
    # QEMU connects back to this ephemeral loopback socket. No listening
    # monitor and no persistent user image are needed.
    fmt = "qcow2" if trace or abrupt or use_qcow2(policy, error) else "raw"
    with socket.socket() as monitor, (directory / "qemu.log").open("w+") as log:
        monitor.bind(("127.0.0.1", 0))
        monitor.settimeout(20)
        monitor.listen(1)
        cmd = (["wine"] if opts.wine else []) + [
            str(Path(opts.qemu).resolve(strict=True)),
            "-L", path_for_vm(opts.bios, opts.wine),
            "-machine", "pc,accel=qtest", "-m", "64M", "-display", "none",
            "-nodefaults", "-monitor", "none", "-qtest", "stdio",
            "-qmp", f"tcp:127.0.0.1:{monitor.getsockname()[1]}",
        ]
        if trace:
            cmd += ["-trace", "file=dispatch.log"]
        drive = (f"if=none,id=d0,format={fmt},cache.no-flush=off,"
                 "werror=report,rerror=report,")
        if error:
            # With FUA the qcow2 metadata dependency can flush the file
            # before the parent reaches flush_to_disk. Arm the fault at
            # flush_to_os and restrict it to actual child flush calls.
            event = "flush_to_os" if policy == "off" else "flush_to_disk"
            if error == "write":
                event = "write_aio"
            if error in META:
                event = error
            iotype = "flush" if error == "flush" else "write"
            drive += (
                "file.driver=blkdebug,file.image.driver=file,"
                "file.image.filename=disk.raw,file.inject-error.0.errno=5,"
                f"file.inject-error.0.event={event},"
                f"file.inject-error.0.iotype={iotype},"
                "file.inject-error.0.once=on,"
                f"file.inject-error.0.immediately={'on' if immediate else 'off'}"
            )
        else:
            drive += "file=disk.raw"
        dev = ("virtio-blk-pci,drive=d0,addr=04.0,disable-modern=on,"
               f"disable-legacy=off,config-wce=off,write-cache={policy}")
        if opts.iothread:
            cmd += ["-object", "iothread,id=io0"]
            dev += ",iothread=io0"
        cmd += ["-drive", drive, "-device", dev]
        with subprocess.Popen(cmd, cwd=directory, text=True, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=log) as proc:
            try:
                sock, peer = monitor.accept()
                with sock, sock.makefile("rb") as reader:
                    require(peer[0] == "127.0.0.1", peer)
                    sock.settimeout(10)
                    require("QMP" in json.loads(reader.readline()), "QMP greeting")
                    sock.sendall(b'{"execute":"qmp_capabilities"}\r\n')
                    require("return" in json.loads(reader.readline()), "QMP init")

                    def set_trace(events, enable):
                        for name in events:
                            msg = {"execute": "trace-event-set-state",
                                   "arguments": {"name": name, "enable": enable}}
                            sock.sendall(json.dumps(msg).encode("ascii") + b"\r\n")
                            while True:
                                response = json.loads(reader.readline())
                                if "event" not in response:
                                    break
                            require("return" in response, response)

                    try:
                        yield proc, set_trace
                    finally:
                        if proc.poll() is None:
                            sock.sendall(b'{"execute":"quit"}\r\n')
                            proc.wait(timeout=10)
                expected = 0
                if abrupt:
                    expected = 1 if os.name == "nt" else -signal.SIGKILL
                require(proc.returncode == expected, f"exit {proc.returncode}")
            except BaseException:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=10)
                log.seek(0)
                print(log.read()[-900:])
                raise


class Queue:
    BASE = 0xC000
    DESC, HEADER, DATA, STATUS = 0x100000, 0x200000, 0x201000, 0x204000

    def __init__(self, proc, policy):
        self.proc = proc
        self.index = 0
        self.cmd("outl 0xcf8 0x80002000")
        require(self.num("inl 0xcfc") == 0x10011AF4, "virtio-blk PCI ID")
        self.cmd("outl 0xcf8 0x80002010")
        self.cmd(f"outl 0xcfc {self.BASE | 1}")
        self.cmd("outl 0xcf8 0x80002004")
        self.cmd("outw 0xcfc 5")
        self.cmd(f"outb {self.BASE + 18} 0")
        self.cmd(f"outb {self.BASE + 18} 1")
        self.cmd(f"outb {self.BASE + 18} 3")
        feats = self.num(f"inl {self.BASE}")
        wce = 1 << 9
        require(bool(feats & wce) == (policy == "on"), f"features {feats:#x}")
        self.cmd(f"outl {self.BASE + 4} {feats & wce}")
        self.cmd(f"outw {self.BASE + 14} 0")
        self.size = self.num(f"inw {self.BASE + 12}")
        require(8 <= self.size <= 1024, self.size)
        self.avail = self.DESC + self.size * 16
        self.used = (self.avail + 6 + 2 * self.size + 4095) & ~4095
        self.cmd(f"outl {self.BASE + 8} {self.DESC >> 12}")
        self.cmd(f"outb {self.BASE + 18} 7")

    def cmd(self, command):
        self.proc.stdin.write(command + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline().strip()
        require(line == "OK" or line.startswith("OK "),
                f"{command[:48]} -> {line[:80]}")
        return line[2:].strip()

    def num(self, command):
        return int(self.cmd(command), 0)

    def put(self, addr, data):
        self.cmd(f"write {addr} {len(data)} 0x{data.hex()}")

    def request(self, kind, payload, status, sector=0):
        data = kind != 4
        self.put(self.HEADER, struct.pack("<IIQ", kind, 0, sector))
        if data:
            self.put(self.DATA, payload if kind else bytes(len(payload)))
        self.cmd(f"writeb {self.STATUS} 255")
        desc = struct.pack("<QIHH", self.HEADER, 16, 1, 1)
        if data:
            desc += struct.pack("<QIHH", self.DATA, len(payload),
                                3 if kind == 0 else 1, 2)
        desc += struct.pack("<QIHH", self.STATUS, 1, 2, 0)
        self.put(self.DESC, desc)
        slot = self.index % self.size
        self.cmd(f"writew {self.avail + 4 + slot * 2} 0")
        self.index = (self.index + 1) & 0xffff
        self.cmd(f"writew {self.avail + 2} {self.index}")
        self.cmd(f"outw {self.BASE + 16} 0")
        deadline = time.monotonic() + 5
        while self.num(f"readw {self.used + 2}") != self.index:
            require(time.monotonic() < deadline, "missing completion")
            self.cmd("clock_step 1000")
        require(self.num(f"readl {self.used + 4 + slot * 8}") == 0, "used id")
        got = self.num(f"readb {self.STATUS}")
        require(got == status, f"request {kind} status {got}, expected {status}")
        # No event-index, MSI-X or interrupt suppression was negotiated.
        while not self.num(f"inb {self.BASE + 19}") & 1:
            require(time.monotonic() < deadline, "missing interrupt")
        require(self.num(f"readw {self.used + 2}") == self.index, "extra completion")
        if kind == 0:
            data = self.cmd(f"read {self.DATA} {len(payload)}")
            require(bytes.fromhex(data[2:]) == payload, "guest readback")

    def burst(self, round_no):
        """Kick four non-adjacent writes at once. Accept any completion order."""
        require(self.size >= 12, "queue too small for burst test")
        descriptors = bytearray()
        data = {}
        for i in range(4):
            sector = 64 + 4 * i
            head = 3 * i
            addr = 0x300000 + i * 4096
            block = struct.pack("<II", round_no, i) * 64
            self.put(addr, struct.pack("<IIQ", 1, 0, sector) + block + b"\xff")
            data[sector] = block
            descriptors += struct.pack("<QIHH", addr, 16, 1, head + 1)
            descriptors += struct.pack("<QIHH", addr + 16, 512, 1, head + 2)
            descriptors += struct.pack("<QIHH", addr + 528, 1, 2, 0)
            slot = (self.index + i) % self.size
            self.cmd(f"writew {self.avail + 4 + 2 * slot} {head}")
        self.put(self.DESC, descriptors)
        end = (self.index + 4) & 0xffff
        self.cmd(f"writew {self.avail + 2} {end}")
        self.cmd(f"outw {self.BASE + 16} 0")
        deadline = time.monotonic() + 5
        while self.num(f"readw {self.used + 2}") != end:
            require(time.monotonic() < deadline, "incomplete burst")
            self.cmd("clock_step 1000")
        heads = set()
        for i in range(4):
            slot = (self.index + i) % self.size
            heads.add(self.num(f"readl {self.used + 4 + 8 * slot}"))
            require(self.num(f"readb {0x300000 + 4096 * i + 528}") == 0,
                    "burst status")
        require(heads == {0, 3, 6, 9}, "duplicate or lost completion")
        while not self.num(f"inb {self.BASE + 19}") & 1:
            require(time.monotonic() < deadline, "missing burst interrupt")
        self.index = end
        return data


def run(opts, policy, error, immediate):
    payload = bytes(range(256)) * 32
    with tempfile.TemporaryDirectory() as folder:
        directory = Path(folder)
        # A POSIX raw file can handle FUA below blkdebug. Use qcow2
        # for the FUA fault so its explicit child flush is observable.
        cow = use_qcow2(policy, error)
        qimg = Path(opts.qemu).resolve().with_name(
            "qemu-img.exe" if opts.wine or os.name == "nt" else "qemu-img"
        )

        def img(*args):
            cmd = (["wine"] if opts.wine else []) + [str(qimg), *args]
            subprocess.run(cmd, cwd=directory, timeout=40, check=True)

        if cow:
            img("create", "-q", "-f", "qcow2", "disk.raw", "8M")
            if error in META:
                # Allocate the L2 table before arming faults. The tested
                # write will need a new mapping in an existing table.
                qio = qimg.with_name("qemu-io" + qimg.suffix)
                cmd = (["wine"] if opts.wine else []) + [
                    str(qio), "-f", "qcow2", "-c", "write -q -P 0x17 1M 8k",
                    "-c", "flush", "disk.raw",
                ]
                subprocess.run(cmd, cwd=directory, timeout=40, check=True)
        else:
            with (directory / "disk.raw").open("xb") as image:
                image.truncate(8 * 1024 * 1024)
        with machine(opts, directory, policy, error, immediate) as (proc, _):
            q = Queue(proc, policy)
            fail_write = error == "write" or (cow and policy == "off")
            q.request(1, payload, int(fail_write))
            if fail_write:
                q.request(1, payload, 0)
            if policy == "on":
                q.request(4, payload, int(error == "flush" or error in META))
                for _ in range(12):
                    q.request(4, payload, 0)
            burst = {}
            if not error:
                # Cross the end of both descriptor rings.
                for i in range(1 + q.size // 4):
                    burst = q.burst(i)
                if policy == "on":
                    q.request(4, payload, 0)
            q.request(0, payload, 0)
        if cow:
            img("check", "-q", "-f", "qcow2", "disk.raw")
            img("convert", "-f", "qcow2", "-O", "raw", "disk.raw", "out.raw")
        with (directory / ("out.raw" if cow else "disk.raw")).open("rb") as image:
            require(image.read(len(payload)) == payload, "host readback")
            for sector, block in burst.items():
                image.seek(sector * 512)
                require(image.read(len(block)) == block, "burst readback")
    print(f"ok wce={policy} fault={error or 'none'} immediate={immediate}", flush=True)


def check_acknowledged_writes(opts, policy):
    """Stop only the private QTest process after the final required ACK."""
    with tempfile.TemporaryDirectory() as folder:
        directory = Path(folder)
        suffix = ".exe" if os.name == "nt" else ""
        qimg = Path(opts.qemu).resolve(strict=True).with_name("qemu-img" + suffix)

        def img(*args):
            subprocess.run([str(qimg), *args], cwd=directory, check=True, timeout=45)

        # Leave untouched sectors between new allocations and check both
        # the private image and the immutable base after an abrupt exit.
        original = bytes(range(256)) * 32768
        (directory / "base.raw").write_bytes(original)
        img("create", "-q", "-f", "qcow2", "-F", "raw", "-b", "base.raw", "disk.raw")
        expected = bytearray(original)
        with machine(opts, directory, policy, None, False, abrupt=True) as (proc, _):
            q = Queue(proc, policy)
            for seq in range(64):
                offset = seq * 65536
                block = struct.pack("<Q", seq + 1) * 1024
                expected[offset:offset + len(block)] = block
                q.request(1, block, 0, sector=offset // 512)
            if policy == "on":
                q.request(4, b"", 0)
            # No QMP quit, guest shutdown or extra flush after that ACK.
            proc.kill()
            proc.wait(timeout=15)
        img("check", "-q", "-f", "qcow2", "disk.raw")
        img("convert", "-f", "qcow2", "-O", "raw", "disk.raw", "out.raw")
        require((directory / "base.raw").read_bytes() == original, "backing changed")
        require((directory / "out.raw").read_bytes() == expected, "lost acknowledged data")
        print(f"ok abrupt wce={policy} blocks=64 backing=unchanged", flush=True)


def count_dispatch(opts, policy):
    """Count work submissions, not elapsed time, on a clean qcow2 mapping."""
    with tempfile.TemporaryDirectory() as folder:
        directory = Path(folder)
        suffix = ".exe" if opts.wine or os.name == "nt" else ""
        qemu = Path(opts.qemu).resolve(strict=True)

        def tool(name, *args):
            cmd = (["wine"] if opts.wine else []) + [
                str(qemu.with_name(name + suffix)), *args
            ]
            subprocess.run(cmd, cwd=directory, check=True, timeout=45)

        size = opts.count_dispatch * 8192
        tool("qemu-img", "create", "-q", "-f", "qcow2", "disk.raw", str(size))
        tool("qemu-io", "-f", "qcow2", "-c", f"write -q -P 0x17 0 {size}",
             "-c", "flush", "disk.raw")
        events = ("aio_bh_call_begin", "thread_pool_submit_aio",
                  "thread_pool_complete_aio", "virtio_blk_req_complete")
        with machine(opts, directory, policy, None, False, trace=True) as (proc, toggle):
            q = Queue(proc, policy)
            toggle(events, True)
            for seq in range(opts.count_dispatch):
                block = struct.pack("<Q", seq + 1) * 1024
                q.request(1, block, 0, sector=seq * 16)
                q.request(4, b"", 0)
            toggle(events, False)
        raw = (directory / "dispatch.log").read_text(encoding="utf-8", errors="replace")
        n = {event: raw.count(event + " ") for event in events}
        bh = [line.rsplit(" name ", 1)[-1] for line in raw.splitlines()
              if "aio_bh_call_begin " in line]
        require(n["thread_pool_submit_aio"] == n["thread_pool_complete_aio"] > 0,
                "thread-pool trace is missing or incomplete")
        require(n["virtio_blk_req_complete"] == 2 * opts.count_dispatch,
                "missing or duplicate guest completions")
        tool("qemu-img", "check", "-q", "disk.raw")
        tool("qemu-img", "convert", "-f", "qcow2", "-O", "raw", "disk.raw", "out.raw")
        with (directory / "out.raw").open("rb") as disk:
            for seq in range(opts.count_dispatch):
                expected = struct.pack("<Q", seq + 1) * 1024
                require(disk.read(8192) == expected, f"bad readback at {seq}")
        # Replay's one-shot wrapper stringifies its argument as "cb".
        # This is a generic BH label, not a unique function identity.
        print(json.dumps(dict(wce=policy, iothread=opts.iothread,
                              write_flush_pairs=opts.count_dispatch,
                              pool_submits=n["thread_pool_submit_aio"],
                              completed=n["virtio_blk_req_complete"],
                              generic_cb_bh=bh.count("cb"),
                              pool_bh=bh.count("thread_pool_completion_bh"))), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("qemu")
    p.add_argument("bios")
    p.add_argument("--wine", action="store_true")
    p.add_argument("--iothread", action="store_true")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--check-abrupt", action="store_true",
                      help="stop the temporary QTest process after a write or flush ACK")
    mode.add_argument("--count-dispatch", type=int, default=0, metavar="N",
                      help="trace N 8 KiB write/flush pairs per cache mode instead")
    options = p.parse_args()
    require(0 <= options.count_dispatch <= 4096, "expected 0 through 4096 pairs")
    if options.wine:
        require(not options.check_abrupt, "abrupt tests require a native process")
        require(os.environ.get("WINEPREFIX"), "set a disposable WINEPREFIX")
    for cache in ["on", "off"]:
        if options.check_abrupt:
            check_acknowledged_writes(options, cache)
            continue
        if options.count_dispatch:
            count_dispatch(options, cache)
            continue
        run(options, cache, None, False)
        for fault in ["write", "flush", *META]:
            for sync in [False, True]:
                run(options, cache, fault, sync)
