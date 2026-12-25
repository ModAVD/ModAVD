#!/usr/bin/env python3
"""Source-only QA parent for the independent CaptureV2 inherited pipe pair.

Does not alter Manager, install binaries, attach to an existing game/process,
or bypass guest checks. Requires explicitly selected, hash-pinned new host
binaries and an exact QA AVD. Only the two newly made pipe ends are inherited
by each child. Do not run until all three new host components are built.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import tempfile
import subprocess
import sys
import time


def sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(data)
    return digest.hexdigest()


def pinned_exe(path: str, expected: str) -> pathlib.Path:
    result = pathlib.Path(path).resolve(strict=True)
    if result.suffix.lower() != ".exe" or not result.is_file():
        raise ValueError(f"not a Windows executable: {result.name}")
    if len(expected) != 64 or sha256(result) != expected.lower():
        raise ValueError(f"SHA256 mismatch: {result.name}")
    return result


def read_args(path: str, avd: str) -> list[str]:
    value = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, list) or any(not isinstance(x, str) or "\0" in x for x in value):
        raise ValueError("arguments must be a JSON list of strings")
    names = [x[1:] for x in value if x.startswith("@")]
    names += [value[i + 1] for i, x in enumerate(value[:-1]) if x == "-avd"]
    if names != [avd]:
        raise ValueError("exactly one explicit matching QA AVD is required")
    return value


def child_env(read: int, write: int, candidate_v3: bool = False) -> dict[str, str]:
    reserved = {"MODAVD_PRESENT_PIPE_READ", "MODAVD_PRESENT_PIPE_WRITE",
                "MODAVD_PRESENT_PIPE_FDS", "MODAVD_CAPTURE_V2_PIPE_READ",
                "MODAVD_CAPTURE_V2_PIPE_WRITE", "MODAVD_CAPTURE_V2_PIPE_FDS",
                "MODAVD_CAPTURE_V2_TEST", "MODAVD_CAPTURE_V3_CANDIDATE"}
    env = {k: v for k, v in os.environ.items() if k.upper() not in reserved}
    env.update(MODAVD_CAPTURE_V2_TEST="1", MODAVD_CAPTURE_V2_PIPE_READ=str(read),
               MODAVD_CAPTURE_V2_PIPE_WRITE=str(write))
    if candidate_v3:
        env["MODAVD_CAPTURE_V3_CANDIDATE"] = "1"
    return env


def accepted_capture_prefix(raw: bytes, pid: int, stamp: int,
                            temp_root: pathlib.Path) -> pathlib.Path | None:
    """Admit only the exact pinned-process filename under the known temp root.
    Goldfish may append AndroidEmulator to its child TMP/TEMP. Never accept an
    arbitrary log-supplied directory, symlink escape, PID or creation stamp.
    """
    try:
        root = temp_root.resolve(strict=True)
        allowed = {root}
        android = root / "AndroidEmulator"
        if android.is_dir():
            child = android.resolve(strict=True)
            if child.parent == root and child.name.casefold() == "androidemulator":
                allowed.add(child)
        raw_path = pathlib.Path(os.fsdecode(raw))
        if not raw_path.is_absolute():
            return None
        candidate = raw_path.resolve()
        if candidate.name != f"modavd-depth-capture-{pid}-{stamp}" or candidate.parent not in allowed:
            return None
        return candidate
    except (OSError, RuntimeError, ValueError):
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for kind in ("launcher", "qemu", "window"):
        parser.add_argument("--" + kind, required=True)
        parser.add_argument("--" + kind + "-sha256", required=True)
    parser.add_argument("--qa-avd", required=True)
    parser.add_argument("--engine-args-json", required=True)
    parser.add_argument("--window-args-json", required=True)
    parser.add_argument("--discovery-dir", required=True)
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument("--candidate-v3", action="store_true",
                        help="opt in the exact hash-pinned window to paired candidate transport")
    parser.add_argument("--capture-profile", help="exact existing candidate V3 QA profile")
    parser.add_argument("--capture-ready-log", action="append", default=[],
                        help="existing redirected child stdout/stderr log; repeat if separate")
    parser.add_argument("--execute-qa-only", action="store_true",
                        help="explicitly authorize starting these exact QA executables")
    args = parser.parse_args()
    if sys.platform != "win32":
        raise SystemExit("This parent only launches Windows QA binaries.")
    if not args.execute_qa_only or not args.qa_avd or not (1 <= args.timeout <= 300):
        raise SystemExit("Explicit QA launch authorization and bounded timeout required.")
    launcher = pinned_exe(args.launcher, args.launcher_sha256)
    qemu = pinned_exe(args.qemu, args.qemu_sha256)
    window = pinned_exe(args.window, args.window_sha256)
    engine_args = read_args(args.engine_args_json, args.qa_avd)
    window_args = read_args(args.window_args_json, args.qa_avd)
    if engine_args.count("-fishtank") or window_args.count("-fishtank") != 1:
        raise ValueError("window requires exactly one -fishtank discovery placeholder")
    idx = window_args.index("-fishtank")
    if idx + 1 >= len(window_args) or window_args[idx + 1] != "{DISCOVERY}":
        raise ValueError("window -fishtank value must be {DISCOVERY}")
    discovery_dir = pathlib.Path(args.discovery_dir).resolve(strict=True)
    if not discovery_dir.is_dir():
        raise ValueError("discovery directory missing")
    original_files = {p.name for p in discovery_dir.glob("pid_*.ini")}
    auto_arm = args.candidate_v3 and os.environ.get("MODAVD_CAPTURE_V3_DLSS_QA") == "1"
    profile = b""
    ready_logs = {}
    if auto_arm:
        if not args.capture_profile or not args.capture_ready_log:
            raise ValueError("automatic QA capture requires profile and redirected child log paths")
        profile = pathlib.Path(args.capture_profile).read_bytes()
        if (not profile or len(profile) > 512 or
                not profile.startswith(b"MODAVD_CAPTURE_V3_CANDIDATE_PROFILE_1 ")):
            raise ValueError("invalid candidate V3 profile")
        for name in args.capture_ready_log:
            path = pathlib.Path(name).resolve()
            if not path.is_file():
                raise ValueError("redirected capture log must exist before launch")
            ready_logs[path] = path.stat().st_size

    # Import native Windows APIs only after validating platform and targets.
    import ctypes as c
    from ctypes import wintypes as w
    k = c.WinDLL("kernel32", use_last_error=True)
    HANDLE = w.HANDLE
    DWORD = w.DWORD
    ULONG_PTR = c.c_size_t
    INVALID_HANDLE = c.c_void_p(-1).value

    class PROCESSENTRY32W(c.Structure):
        _fields_ = [("dwSize", DWORD), ("cntUsage", DWORD), ("th32ProcessID", DWORD),
                    ("th32DefaultHeapID", ULONG_PTR), ("th32ModuleID", DWORD),
                    ("cntThreads", DWORD), ("th32ParentProcessID", DWORD),
                    ("pcPriClassBase", w.LONG), ("dwFlags", DWORD), ("szExeFile", w.WCHAR * 260)]

    k.CreatePipe.argtypes = [c.POINTER(HANDLE), c.POINTER(HANDLE), c.c_void_p, DWORD]
    k.CreatePipe.restype = w.BOOL
    k.CloseHandle.argtypes, k.CloseHandle.restype = [HANDLE], w.BOOL
    k.GetProcessId.argtypes, k.GetProcessId.restype = [HANDLE], DWORD
    k.OpenProcess.argtypes, k.OpenProcess.restype = [DWORD, w.BOOL, DWORD], HANDLE
    k.WaitForSingleObject.argtypes, k.WaitForSingleObject.restype = [HANDLE, DWORD], DWORD
    k.GetProcessTimes.argtypes = [HANDLE] + [c.POINTER(w.FILETIME)] * 4
    k.GetProcessTimes.restype = w.BOOL
    k.QueryFullProcessImageNameW.argtypes = [HANDLE, DWORD, w.LPWSTR, c.POINTER(DWORD)]
    k.QueryFullProcessImageNameW.restype = w.BOOL
    k.CreateToolhelp32Snapshot.argtypes, k.CreateToolhelp32Snapshot.restype = [DWORD, DWORD], HANDLE
    for fn in (k.Process32FirstW, k.Process32NextW):
        fn.argtypes, fn.restype = [HANDLE, c.POINTER(PROCESSENTRY32W)], w.BOOL

    def close(h: int) -> None:
        if h:
            k.CloseHandle(h)

    def pipe() -> tuple[int, int]:
        r, w_handle = HANDLE(), HANDLE()
        # Null SECURITY_ATTRIBUTES: noninheritable until exact spawn.
        if not k.CreatePipe(c.byref(r), c.byref(w_handle), None, 65536):
            raise c.WinError(c.get_last_error())
        return r.value, w_handle.value

    def child(path: pathlib.Path, argv: list[str], pair: tuple[int, int], candidate_v3: bool = False) -> subprocess.Popen:
        # Python CPython/Win32 uses PROC_THREAD_ATTRIBUTE_HANDLE_LIST for this
        # list. The unused peer ends stay noninheritable and close_fds is true.
        info = subprocess.STARTUPINFO(lpAttributeList={"handle_list": list(pair)})
        for h in pair:
            os.set_handle_inheritable(h, True)
        try:
            return subprocess.Popen([str(path), *argv], executable=str(path), cwd=str(path.parent),
                                    env=child_env(*pair, candidate_v3), close_fds=True, startupinfo=info,
                                    stdout=sys.stdout, stderr=sys.stderr)
        finally:
            for h in pair:
                os.set_handle_inheritable(h, False)

    def process_tree(root: int) -> set[int]:
        snapshot = k.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
        if snapshot == INVALID_HANDLE:
            raise c.WinError(c.get_last_error())
        try:
            e = PROCESSENTRY32W(); e.dwSize = c.sizeof(e)
            edges: list[tuple[int, int]] = []
            ok = k.Process32FirstW(snapshot, c.byref(e))
            while ok:
                edges.append((e.th32ParentProcessID, e.th32ProcessID))
                ok = k.Process32NextW(snapshot, c.byref(e))
            # The maintained Goldfish launcher directly spawns QEMU via
            # libuv. Refuse an intermediate/unrelated parent rather than
            # guessing through a recycled process-tree entry.
            return {root} | {pid for parent, pid in edges if parent == root}
        finally:
            close(snapshot)

    def pin_engine(pid: int) -> int | None:
        # QUERY_LIMITED_INFORMATION + SYNCHRONIZE only. No injection or
        # remote process memory access. Hold identity across window spawn.
        h = k.OpenProcess(0x1000 | 0x00100000, False, pid)
        if not h:
            return None
        buf = c.create_unicode_buffer(32768); length = DWORD(len(buf))
        if (k.GetProcessId(h) == pid and k.WaitForSingleObject(h, 0) == 0x102
                and k.QueryFullProcessImageNameW(h, 0, buf, c.byref(length))):
            try:
                if pathlib.Path(buf.value).resolve(strict=True) == qemu and sha256(qemu) == args.qemu_sha256.lower():
                    return h
            except OSError:
                pass
        close(h)
        return None

    def arm_candidate(pid: int, process: int, ui: subprocess.Popen) -> None:
        # Only this launch's logs (starting offsets captured before spawn) and
        # exact pinned QEMU PID/creation time can authorize the private prefix.
        creation, exited, kernel, user = (w.FILETIME() for _ in range(4))
        if not k.GetProcessTimes(process, c.byref(creation), c.byref(exited),
                                 c.byref(kernel), c.byref(user)):
            raise c.WinError(c.get_last_error())
        stamp = (creation.dwHighDateTime << 32) | creation.dwLowDateTime
        temp_root = pathlib.Path(tempfile.gettempdir()).resolve(strict=True)
        prefix: pathlib.Path | None = None
        mode = b"capture_v3_stream"
        buffers = {path: b"" for path in ready_logs}
        ready = receiver = retired = failed = False
        owned = []
        end = time.monotonic() + 270  # bounded negotiation, not lifetime of an armed stream
        try:
            while (owned or time.monotonic() < end) and ui.poll() is None and k.WaitForSingleObject(process, 0) == 0x102:
                for path in ready_logs:
                    with path.open("rb") as f:
                        f.seek(ready_logs[path])
                        chunk = f.read(256 * 1024)
                        ready_logs[path] += len(chunk)
                    data = buffers[path] + chunk
                    lines = data.split(b"\n")
                    buffers[path] = lines.pop()[-4096:]
                    for line in lines:
                        ready |= b"HOST_CAPTURE_V3 test_transport_ready=1 stream_supported=1" in line
                        receiver |= b"HOST_CAPTURE_V3 receiver_ready=1 diagnostic_stream=1" in line
                        marker = re.search(rb"MODAVD_DEPTH_CAPTURE_TEST prefix=(.*?) trigger=\.request", line)
                        if marker:
                            seen = accepted_capture_prefix(marker.group(1), pid, stamp, temp_root)
                            if seen is not None:
                                if prefix is not None and prefix != seen:
                                    failed = True
                                else:
                                    prefix = seen
                        retired |= bool(re.search(rb"HOST_CAPTURE_V3 capture=\d+ pair_retired=1", line))
                        failed |= (b"HOST_CAPTURE_V3 receiver_read_ended=" in line or
                                   b"HOST_CAPTURE_V3 test_transport_timeout=" in line or
                                   b"MODAVD_CAPTURE_V3_SERIES stopped reason=" in line or
                                   b"MODAVD_CAPTURE_V3_SERIES end reason=deadline" in line)
                if failed:
                    break
                if ready and receiver and prefix is not None and not owned:
                    request = pathlib.Path(str(prefix) + ".request")
                    profile_path = pathlib.Path(str(prefix) + ".profile")
                    pending = pathlib.Path(str(prefix) + ".request.auto")
                    # Profile is visible before publishing request atomically.
                    # Exclusive writes/rename never overwrite existing QA files.
                    with profile_path.open("xb") as f:
                        f.write(profile)
                    owned.append((profile_path, profile))
                    with pending.open("xb") as f:
                        f.write(mode)
                    owned.append((pending, mode))
                    pending.rename(request)
                    owned[-1] = (request, mode)
                    print(f"QA V3 automatically armed: {prefix}", flush=True)
                time.sleep(0.15)
            print(f"QA V3 automatic arm result: armed={bool(owned)} retired={retired} "
                  f"receiver_failed={failed}", flush=True)
        finally:
            # Never remove other captures or modified data. Keep the request
            # live through every retirement until shutdown or transport failure.
            for path, contents in reversed(owned):
                try:
                    if path.read_bytes() == contents:
                        path.unlink()
                except FileNotFoundError:
                    pass

    engine_read = engine_write = window_read = window_write = pinned = 0
    try:
        engine_read, window_write = pipe()
        window_read, engine_write = pipe()
        engine = child(launcher, engine_args, (engine_read, engine_write))
        close(engine_read); close(engine_write); engine_read = engine_write = 0
        deadline = time.monotonic() + args.timeout
        chosen = None
        while time.monotonic() < deadline:
            descendants = process_tree(engine.pid)
            for file in discovery_dir.glob("pid_*.ini"):
                if file.name in original_files or not file.stem[4:].isdigit():
                    continue
                pid = int(file.stem[4:])
                if pid == engine.pid or pid not in descendants:
                    continue
                pinned = pin_engine(pid)
                if pinned:
                    # Discovery identity is pinned to the actual new QEMU;
                    # Fishtank independently authenticates its control channel.
                    chosen = file.resolve(strict=True)
                    break
            if chosen:
                break
            time.sleep(0.1)
        if not chosen or not pinned:
            raise TimeoutError("new hash-pinned QA QEMU discovery was not proved")
        if k.WaitForSingleObject(pinned, 0) != 0x102:
            raise RuntimeError("exact QA engine already exited")
        window_args[idx + 1] = str(chosen)
        ui = child(window, window_args, (window_read, window_write), args.candidate_v3)
        close(window_read); close(window_write); window_read = window_write = 0
        print(f"QA pair spawned: launcher_pid={engine.pid} qemu_pid={k.GetProcessId(pinned)} window_pid={ui.pid}")
        if auto_arm:
            arm_candidate(k.GetProcessId(pinned), pinned, ui)
        print("No success claimed. Inspect the CaptureV2 GPU-copy/fence logs; parent closes only its own pipe ends.")
        return 0
    finally:
        for h in (engine_read, engine_write, window_read, window_write, pinned):
            close(h)


if __name__ == "__main__":
    raise SystemExit(main())
