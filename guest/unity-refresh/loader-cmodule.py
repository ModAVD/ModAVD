"""Bounded, explicit developer CModule session; no guest installation or policy changes."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

import loader

PAYLOAD_SIZE = 8648
MODULE = re.compile(r"lib[A-Za-z0-9_.-]+\.so")
SYMBOL = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
COMPONENT = re.compile(r"(?:[A-Za-z_$][A-Za-z0-9_$]*\.)+[A-Za-z_$][A-Za-z0-9_$]*")


def payload(path):
    path = path.resolve(strict=True)
    loader.require(path.is_file() and path.stat().st_size == PAYLOAD_SIZE, "Unexpected native payload size")
    data = path.read_bytes()
    loader.require(hashlib.sha256(data).hexdigest() == loader.expected_payload_digest(),
                   "Native payload differs from source pin")
    return data


def validate_args(args):
    loader.require(loader.PACKAGE.fullmatch(args.package) and len(args.package) < 128, "Invalid package")
    loader.require(loader.SHA.fullmatch(args.apk_sha256), "APK digest required")
    loader.require(1024 <= args.frida_port <= 65535 and args.frida_port != 5037, "Invalid loopback port")
    loader.require(60 < args.fps <= 500, "Invalid target")
    loader.require(args.authorized_app, "Explicit application-operator approval required")
    if args.experimental_async_unity_main:
        loader.require(not args.owned_boundary_module and not args.owned_boundary_symbol,
                       "Choose only one invocation mode")
        loader.require(args.activity and COMPONENT.fullmatch(args.activity), "Exact foreground activity required")
        loader.require(1 <= args.seconds <= 30, "Experimental async session limited to 30 seconds")
    else:
        loader.require(args.owned_boundary_module and MODULE.fullmatch(args.owned_boundary_module)
                       and args.owned_boundary_symbol and SYMBOL.fullmatch(args.owned_boundary_symbol),
                       "An app-owned native callback module and exported symbol are required")
        loader.require(args.owned_boundary_module not in ("libunity.so", "libil2cpp.so", "libc.so", "libdl.so"),
                       "Boundary must belong to the app's own callback library")
        loader.require(not args.activity or COMPONENT.fullmatch(args.activity), "Invalid foreground activity")
        loader.require(1 <= args.seconds <= 60, "Owned callback session limited to 60 seconds")


def foreground(activity, package, expected=None):
    lines = activity.splitlines()
    top = [line for line in lines if re.search(r"\btopResumedActivity\b", line)]
    candidates = top or [line for line in lines if re.search(r"\bmResumedActivity\b", line)]
    pattern = re.compile(r"(?<![A-Za-z0-9_.])" + re.escape(package) +
                         r"/([^\s}]+)(?=\s|\})")
    if len(candidates) != 1:
        return False
    match = pattern.search(candidates[0])
    if not match:
        return False
    component = match[1]
    if component.startswith("."):
        component = package + component
    return bool(COMPONENT.fullmatch(component) and (expected is None or component == expected))


def validate(adb, args, serial, avd, pid=None):
    actual = loader.validate_context(adb, args, serial, avd, pid)
    loader.require(adb("shell", "getprop", "ro.build.version.sdk") == "37",
                   "Only the tested Next Android API is supported")
    loader.require(foreground(adb("shell", "dumpsys", "activity", "activities"), args.package,
                              args.activity), "Selected foreground activity is not active")
    if not args.experimental_async_unity_main:
        identity = adb("shell", "run-as", args.package, "id")
        loader.require(re.fullmatch(r"uid=\d+\(u0_a\d+\).*", identity) and not identity.startswith("uid=0"),
                       "Owned callback requires a debuggable application and its app UID")
    return actual


def config(args, pid, apk):
    return {"package": args.package, "pid": int(pid), "apk": apk,
            "mode": "async" if args.experimental_async_unity_main else "owned",
            "module": args.owned_boundary_module or "", "symbol": args.owned_boundary_symbol or ""}


def checked_restore(result, applied):
    loader.require(result.get("disposed") is True and type(result.get("code")) is int
                   and result["code"] in (0, 1, 2), "Restoration/disposal not confirmed")
    if applied is not None:
        if applied["code"] == 0:
            # A newer app-selected rate must be preserved, not silently called a restore.
            loader.require((result["code"] == 0 and result["after"] == applied["before"]) or
                           (result["code"] == 2 and result["before"] == result["after"]
                            and result["after"] != applied["after"]),
                           "Restoration does not match original or app-selected value")
        else:
            loader.require(result["code"] == 1, "Unexpected mutation in unchanged session")


def cancellation_path(raw, directory):
    path = Path(raw)
    expected = directory.resolve(strict=True) / "cancel"
    loader.require(path.is_absolute() and path == expected and not path.is_symlink(),
                   "Expected exact session-owned cancellation sentinel beside the controller")
    return path


def cancelled(path):
    # An unexpected symlink is also a stop signal, never followed.
    return path.is_symlink() or path.exists()


def run(args):
    import frida
    loader.require(frida.__version__ == loader.VERSION, "Unexpected official Frida client")
    token_value = os.environ.pop("MODAVD_FRIDA_TOKEN", "")
    loader.require(loader.SHA.fullmatch(token_value), "Authenticated Frida session token required")
    cancel = cancellation_path(os.environ.pop("MODAVD_FRIDA_CANCEL", ""), Path(__file__).parent)
    loader.require(not cancelled(cancel), "Developer session cancelled before attachment")
    data = payload(args.native_library)
    executable, private, serial, avd = loader.device_config(args.root, args.instance)
    adb = loader.adb_for(executable, private, serial)

    def bounded(fn, *argv, deadline=None, **kwargs):
        timeout = 15
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Dwell status deadline reached")
            timeout = min(timeout, remaining)
        token = frida.Cancellable()
        timer = threading.Timer(timeout, token.cancel)
        timer.daemon = True
        timer.start()
        try:
            with token:
                return fn(*argv, **kwargs)
        finally:
            timer.cancel()

    pid = validate(adb, args, serial, avd)
    apk = adb("shell", "pm", "path", args.package)
    loader.require(re.fullmatch(r"package:/data/app/[A-Za-z0-9_~./=-]+/base\.apk", apk) and
                   ".." not in apk.split("/"), "One ordinary APK required")
    selected = config(args, pid, apk[8:])
    device = bounded(frida.get_device_manager().add_remote_device, f"127.0.0.1:{args.frida_port}", token=token_value)
    apps = [a for a in bounded(device.enumerate_applications)
            if a.identifier == args.package and a.pid == int(pid)]
    procs = [p for p in bounded(device.enumerate_processes) if p.pid == int(pid)]
    loader.require(len(apps) == len(procs) == 1 and apps[0].name == procs[0].name,
                   "Frida application/process identity mismatch")
    validate(adb, args, serial, avd, pid)
    loader.require(not cancelled(cancel), "Developer session cancelled before attachment")
    session = bounded(device.attach, int(pid))
    script = None
    pending = False
    applied = None
    try:
        script = bounded(session.create_script,
                         Path(__file__).with_name("loader-cmodule.js").read_text(encoding="utf-8"))
        bounded(script.load)
        validate(adb, args, serial, avd, pid)
        loader.require(not cancelled(cancel), "Developer session cancelled before probing")
        probe = bounded(script.exports_sync.probe, selected, data)
        loader.require(probe == {"mapped": True, "disposed": True}, "Mapping/disposal not confirmed")
        print(json.dumps({"probe": probe, "pid": pid}), flush=True)
        if not args.apply:
            return
        validate(adb, args, serial, avd, pid)
        loader.require(not cancelled(cancel), "Developer session cancelled before mutation")
        pending = True
        try:
            result = bounded(script.exports_sync.apply, selected, args.fps, data)
        except Exception as exc:
            # A lost/rejected RPC may have run, but cannot establish which state
            # remains. Do not make another native call after an unknown failure.
            pending = False
            raise RuntimeError("Apply receipt unavailable; stop and restart selected test app normally") from exc
        if result.get("code") in (-2, -3):
            pending = False
            raise RuntimeError("Native identity/protection check refused; stop instrumentation")
        loader.require((result["code"] == 0 and result["after"] == args.fps) or
                       (result["code"] == 1 and result["before"] == result["after"] >= args.fps),
                       f"Native mutation not confirmed: {result}")
        applied = result
        print(json.dumps({"applied": applied, "pid": pid}), flush=True)
        deadline = time.monotonic() + args.seconds
        dwell_adb = loader.adb_for(executable, private, serial, deadline=deadline)
        while time.monotonic() < deadline and not cancelled(cancel):
            time.sleep(min(1, max(0, deadline - time.monotonic())))
            if time.monotonic() >= deadline or cancelled(cancel):
                break
            try:
                validate(dwell_adb, args, serial, avd, pid)
            except (TimeoutError, subprocess.TimeoutExpired) as exc:
                if time.monotonic() >= deadline:
                    break
                pending = False
                raise RuntimeError("Dwell guard timed out; restart the selected test app normally") from exc
            except Exception as exc:
                pending = False
                raise RuntimeError("Dwell guard refused; no further native calls, restart selected test app normally") from exc
            if time.monotonic() >= deadline or cancelled(cancel):
                break
            try:
                bounded(script.exports_sync.status, selected, deadline=deadline)
            except Exception as exc:
                # A failed status RPC might report protection/identity rejection;
                # never infer that it was simply the deadline firing.
                pending = False
                raise RuntimeError("Dwell status unavailable; restart selected test app normally") from exc
        # Cancel/deadline are cooperative: recheck all authorization guards once
        # before restore, and do not retry a rejected guard or lost restore RPC.
        pending = False
        try:
            validate(adb, args, serial, avd, pid)
            restored = bounded(script.exports_sync.restore, selected)
        except Exception as exc:
            raise RuntimeError("Restore unavailable; restart the selected test app normally") from exc
        try:
            checked_restore(restored, applied)
        except Exception as exc:
            raise RuntimeError("Restore receipt not verified; restart the selected test app normally") from exc
        print(json.dumps({"restored": restored, "pid": pid}), flush=True)
    finally:
        try:
            if pending and script is not None:
                validate(adb, args, serial, avd, pid)
                restored = bounded(script.exports_sync.restore, selected)
                checked_restore(restored, applied)
                print(json.dumps({"rollback": restored, "pid": pid}), flush=True)
        except Exception as exc:
            raise RuntimeError("Restore unavailable; stop instrumentation and restart selected test app normally") from exc
        finally:
            prior_error = sys.exc_info()[0] is not None
            cleanup_failed = False
            try:
                if script is not None:
                    bounded(script.unload)
            except Exception:
                cleanup_failed = True
            finally:
                try:
                    bounded(session.detach)
                except Exception:
                    cleanup_failed = True
            if cleanup_failed:
                message = "Transport cleanup unavailable; restart selected test app normally if restoration was not verified"
                if prior_error:
                    print(message, file=sys.stderr, flush=True)
                else:
                    raise RuntimeError(message)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--instance", type=int, required=True)
    p.add_argument("--package", required=True)
    p.add_argument("--apk-sha256", required=True)
    p.add_argument("--native-library", type=Path, required=True)
    p.add_argument("--frida-port", type=int, required=True)
    p.add_argument("--fps", type=int, required=True)
    p.add_argument("--seconds", type=int, default=15)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--authorized-app", action="store_true", required=True)
    p.add_argument("--owned-boundary-module")
    p.add_argument("--owned-boundary-symbol")
    p.add_argument("--experimental-async-unity-main", action="store_true")
    p.add_argument("--activity")
    args = p.parse_args()
    validate_args(args)
    run(args)


if __name__ == "__main__":
    main()
