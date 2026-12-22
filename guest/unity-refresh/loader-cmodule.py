"""Profile-gated native Unity compatibility session; no guest mounting."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time

import loader

ROOT = Path(__file__).resolve().parent
RATES = {-1, 30, 60}
FINGERPRINT_KEYS = {"package", "abi", "apk", "unity", "il2cpp", "policy"}
PAYLOAD_SIZE = 7008


def digest(adb, path):
    result = adb("shell", "sha256sum", path).split()
    loader.require(len(result)==2 and loader.SHA.fullmatch(result[0]) and result[1]==path,
                   "Cannot verify selected application files")
    return result[0]


def check_foreground(adb,package):
    activity=adb("shell","dumpsys","activity","activities")
    rows=[x for x in activity.splitlines() if re.search(r"\btopResumedActivity\b",x)]
    rows=rows or [x for x in activity.splitlines() if re.search(r"\bmResumedActivity\b",x)]
    loader.require(len(rows)==1 and re.search(r"(?<![A-Za-z0-9_.])"+re.escape(package)+r"/",rows[0]),
                   "Selected application is not foreground")


def process_start(adb,pid):
    # /proc/PID/stat field 22 after the final ')' is the boot-relative start time.
    fields=adb("shell","su","0","cat",f"/proc/{pid}/stat").rsplit(")",1)[-1].split()
    loader.require(len(fields)>19 and fields[19].isdecimal(),"Cannot verify process generation")
    return fields[19]


def fingerprint(adb, args, avd, expected_pid=None):
    loader.check_avd(adb,avd)
    apk = adb("shell","pm","path",args.package)
    loader.require(re.fullmatch(r"package:/data/app/[A-Za-z0-9_~./=-]+/base\.apk",apk) and
                   ".." not in apk.split("/"), "One ordinary installed APK required")
    apk = apk[8:]
    current = digest(adb,apk)
    if getattr(args,"apk_sha256",None) is not None:
        loader.require(args.apk_sha256==current,"Selected APK changed")
    args.apk_sha256=current
    pid=loader.validate_app(adb,args,avd,expected_pid)
    loader.require(adb("shell","getprop","ro.build.version.sdk")=="37","Unsupported guest API")
    check_foreground(adb,args.package)
    maps=adb("shell","su","0","cat",f"/proc/{pid}/maps")
    native_dir=apk.rsplit("/",1)[0]+"/lib/x86_64/"
    fp={"package":args.package,"abi":"x86_64","apk":current,"policy":loader.expected_payload_digest()}
    for name in ("unity","il2cpp"):
        path=native_dir+"lib"+name+".so"
        loader.require(any(row.split()[-1:]==[path] for row in maps.splitlines()),
                       "Selected Unity library is not an extracted x86_64 APK library")
        fp[name]=digest(adb,path)
    return fp,pid,apk


def wait_launch_ready(adb,args,avd,cancel,end):
    """Only an explicit existing Manager app launch; never spawn or scan other apps."""
    expected=None
    while time.monotonic()<end and not cancel.exists() and not cancel.is_symlink():
        loader.check_avd(adb,avd)
        loader.require(adb("shell","cat","/proc/sys/kernel/random/boot_id")==args.expected_boot_id,
                       "Selected launch belongs to an old guest boot")
        loader.require(preference_enabled(args),"High-refresh compatibility disabled")
        try:
            pid=adb("shell","pidof",args.package)
        except subprocess.CalledProcessError as exc:
            if exc.returncode!=1 or (exc.stderr or "").strip() or (exc.stdout or "").strip():
                raise
            time.sleep(.3)
            continue
        loader.require(pid.isascii() and pid.isdecimal() and int(pid)>1,"Selected process ambiguous")
        loader.require(expected is None or expected==pid,"Selected process changed during launch")
        expected=pid
        maps=adb("shell","su","0","cat",f"/proc/{pid}/maps")
        loader.require(not loader.SECURITY.search(maps),"Known protection module loaded; stop")
        if "libunity.so" in maps and "libil2cpp.so" in maps:
            check_foreground(adb,args.package)
            return True
        time.sleep(.3)
    return False


def profile_match(entries, fp):
    if not isinstance(entries,list):
        return []
    matches=[p for p in entries if isinstance(p,dict) and p.get("fingerprint")==fp]
    if len(matches)!=1:
        return []
    rates=matches[0].get("rates")
    if (not isinstance(rates,list) or not rates or
            any(type(x) is not int or x not in RATES for x in rates)):
        return []
    return sorted(set(rates))


def load_profiles(path):
    if not path.exists():
        return []
    loader.require(path.is_file() and not path.is_symlink() and path.stat().st_size<=65536,
                   "Invalid profile file")
    entries=json.loads(path.read_text(encoding="utf-8"))
    loader.require(isinstance(entries,list) and len(entries)<=64,"Invalid profile entries")
    return entries


def save_profile(path, fp, rates):
    loader.require(set(fp)==FINGERPRINT_KEYS and rates and set(rates)<=RATES,"Invalid observed profile")
    entries=[p for p in load_profiles(path) if isinstance(p,dict) and isinstance(p.get("fingerprint"),dict) and
             p["fingerprint"].get("package")!=fp["package"]]
    loader.require(len(entries)<64,"Local profile limit reached")
    entries.append({"fingerprint":fp,"rates":sorted(set(rates))})
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False) as tmp:
        json.dump(entries,tmp,sort_keys=True)
    try:
        os.replace(tmp.name,path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def payload(path):
    loader.require(path.is_file() and path.stat().st_size==PAYLOAD_SIZE,"Pinned native payload missing")
    data=path.read_bytes()
    loader.require(hashlib.sha256(data).hexdigest()==loader.expected_payload_digest(),
                   "Native payload digest mismatch")
    return data


def checked_observation(status,rates):
    observed,modified,requests=status.get("observed"),status.get("modified"),status.get("requests")
    loader.require(type(observed) is int and type(modified) is int and 0<=modified<=observed and
                   isinstance(requests,list) and all(type(x) is int and x in rates for x in requests) and
                   len(set(requests))==len(requests) and (bool(requests)==bool(modified)),
                   "Invalid native observation receipt")
    loader.require(status.get("disposed") is True,"Native disposal not verified")
    return {"observed":observed,"modified":modified,"requests":requests}


def observe(args, transport, fp, pid, apk, rates, result):
    import frida
    loader.require(frida.__version__==loader.VERSION,"Unexpected official Frida client")
    def bounded(fn,*a,**kw):
        token=frida.Cancellable()
        timer=threading.Timer(15,token.cancel);timer.daemon=True;timer.start()
        try:
            with token:return fn(*a,**kw)
        finally:timer.cancel()
    generation=process_start(transport.adb,pid)
    def verify(full=True,adb=None):
        adb=adb or transport.adb
        transport.verify(adb,strict=full)
        loader.require(process_start(adb,pid)==generation,"Selected process generation changed")
        if full:
            current,actual,_=fingerprint(adb,args,transport.avd,pid)
            loader.require(current==fp and actual==pid,"Selected application/profile changed")
        else:
            # Exact files are hashed before attachment/start. Poll the same
            # process generation, package path and security state, not the
            # entire APK/server binary every second.
            loader.validate_app(adb,args,transport.avd,pid,verify_digest=False)
            loader.require(adb("shell","pm","path",args.package)=="package:"+apk,"Selected APK path changed")
            check_foreground(adb,args.package)
    verify()
    device=bounded(frida.get_device_manager().add_remote_device,
                   f"127.0.0.1:{transport.port}",token=transport.token)
    apps=[a for a in bounded(device.enumerate_applications) if a.identifier==args.package and a.pid==int(pid)]
    procs=[p for p in bounded(device.enumerate_processes) if p.pid==int(pid)]
    loader.require(len(apps)==len(procs)==1 and apps[0].name==procs[0].name,"Application identity mismatch")
    transport.check_cancel();verify()
    session=bounded(device.attach,int(pid)); script=None;started=False
    try:
        script=bounded(session.create_script,(ROOT/"loader-cmodule.js").read_text(encoding="utf-8"))
        bounded(script.load);transport.check_cancel();verify()
        config={"package":args.package,"pid":int(pid),"apk":apk,"target":args.fps,"rates":rates}
        loader.require(bounded(script.exports_sync.start,config,payload(args.native_library)) is True,
                       "Natural observer did not start")
        started=True
        deadline=time.monotonic()+args.seconds
        dwell_adb=loader.adb_for(transport.executable,transport.private,transport.serial,deadline=deadline)
        while time.monotonic()<deadline and not transport.cancel.exists() and not transport.cancel.is_symlink():
            time.sleep(min(2,max(0,deadline-time.monotonic())))
            if time.monotonic()>=deadline or transport.cancel.exists():break
            try:
                verify(full=False,adb=dwell_adb)
            except (TimeoutError,subprocess.TimeoutExpired):
                if time.monotonic()>=deadline:break
                raise
            if time.monotonic()>=deadline or transport.cancel.exists():break
            status=bounded(script.exports_sync.status,config)
            loader.require(not status.get("refused"),"Natural setter guard refused; stop")
    finally:
        try:
            if script is not None and started:
                status=bounded(script.exports_sync.stop)
                result.update(checked_observation(status,rates))
                loader.require(not status.get("refused"),"Natural setter guard refused; stop")
        finally:
            try:
                if script is not None:bounded(script.unload)
            finally:bounded(session.detach)


def preference_enabled(args):
    metadata=json.loads((args.root/"mas-avd.json").read_text(encoding="utf-8-sig"))
    return metadata["instances"][str(args.instance)].get("unityHighRefresh",True) is True


def run(args,result):
    loader.require(type(args.fps) is int and 15<=args.fps<=500,"Configured refresh is outside 15-500 Hz")
    if args.disabled or args.fps<=60:
        result.update(state="skipped",message="High-refresh compatibility disabled or not required",cleaned=True)
        return
    loader.require(loader.PACKAGE.fullmatch(args.package) and len(args.package)<128 and 60<args.fps<=500,
                   "Invalid selected app/target")
    loader.require(sum([args.status,args.self_test,args.on_launch])<=1,"Choose one invocation mode")
    if args.on_launch:
        loader.require(args.expected_boot_id and re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}",args.expected_boot_id),
                       "Normal launch requires selected guest boot ID")
    if not preference_enabled(args):
        result.update(state="skipped",message="High-refresh compatibility disabled",cleaned=True)
        return
    cancel=Path(os.environ.pop("MODAVD_FRIDA_CANCEL",str(ROOT/"cancel")))
    loader.require(cancel.is_absolute() and cancel.parent.resolve()==ROOT and cancel.name=="cancel" and not cancel.is_symlink(),
                   "Invalid session cancellation sentinel")
    executable,private,serial,avd=loader.device_config(args.root,args.instance)
    path=args.root.resolve()/"avd"/(avd+".avd")/"unity-refresh-profiles.json"
    shipped=load_profiles(ROOT/"profiles.json")
    local=load_profiles(path)
    candidates=[p for p in local+shipped if isinstance(p,dict) and
                isinstance(p.get("fingerprint"),dict) and p["fingerprint"].get("package")==args.package]
    if not args.self_test and not candidates:
        result.update(state="skipped",message="No locally tested exact app profile",cleaned=True)
        return
    if cancel.exists():
        result.update(state="skipped",message="Session cancelled",cleaned=True)
        return
    adb=loader.adb_for(executable,private,serial)
    loader.check_avd(adb,avd)
    result["requested_target"]=args.fps
    args.fps=loader.select_target(args.fps,adb("shell","dumpsys","display"))
    result["target"]=args.fps
    if args.fps<=60:
        result.update(state="unsupported",message="Verified active display does not support high refresh",cleaned=True)
        return
    if args.on_launch:
        deadline=time.monotonic()+12
        try:
            ready=wait_launch_ready(loader.adb_for(executable,private,serial,deadline=deadline),args,avd,cancel,deadline)
        except (TimeoutError,subprocess.TimeoutExpired):
            if time.monotonic()<deadline:raise
            ready=False
        if not ready:
            result.update(state="unsupported",message="Selected Unity launch did not become ready; no attachment",cleaned=True)
            return
    fp,pid,apk=fingerprint(adb,args,avd)
    rates=profile_match(local,fp) or profile_match(shipped,fp)
    result["fingerprint"]=fp
    if args.status:
        result.update(state="observed" if rates else "unsupported",
                      message="Exact locally tested profile found" if rates else "App build does not match a tested profile",
                      cleaned=True)
        return
    if args.self_test and not rates:
        rates=sorted(RATES)
    if not rates:
        result.update(state="unsupported",message="App build changed; self-test required",cleaned=True)
        return
    transport=loader.Transport(args,cancel)
    try:
        transport.open()
        observe(args,transport,fp,pid,apk,rates,result)
    finally:
        transport.close()
        result["cleaned"]=True
    if not result.get("modified"):
        result.update(state="unsupported",message="No eligible natural setter call observed; no profile saved")
        return
    if args.self_test:
        result["profile_saved"]=False
        if not (cancel.exists() or cancel.is_symlink()):
            save_profile(path,fp,result["requests"])
            result["profile_saved"]=True
    result.update(state="observed",message="Natural target change observed; actual FPS is not measured. Restart app to clear target if needed.")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--instance",type=int,required=True)
    p.add_argument("--package",required=True);p.add_argument("--fps",type=int,required=True)
    p.add_argument("--native-library",type=Path,default=ROOT/"x86_64"/"libmodavd_unity_refresh.modavdunity.so")
    p.add_argument("--frida-server",type=Path,default=ROOT/"runtime"/"frida-server")
    p.add_argument("--self-test",action="store_true");p.add_argument("--status",action="store_true")
    p.add_argument("--on-launch",action="store_true");p.add_argument("--expected-boot-id")
    p.add_argument("--disabled",action="store_true")
    args=p.parse_args();args.seconds=30 if args.self_test else 600
    result={"index":args.instance,"ok":False,"state":"error","cleaned":False}
    try:
        run(args,result)
        result["ok"]=True
    except RuntimeError as exc:
        result["message"]=str(exc)
    except Exception:
        result["message"]="Compatibility session unavailable; stop and restart selected app normally if needed"
    print(json.dumps(result),flush=True)
    return 0 if result["ok"] else 1


if __name__=="__main__":
    sys.exit(main())
