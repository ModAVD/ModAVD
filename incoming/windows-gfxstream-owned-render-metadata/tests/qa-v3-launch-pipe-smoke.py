import ctypes as C
from ctypes import wintypes as W
import pathlib, subprocess, os, time, sys
K=C.WinDLL("kernel32",use_last_error=True)
K.CreatePipe.argtypes=[C.POINTER(W.HANDLE),C.POINTER(W.HANDLE),C.c_void_p,W.DWORD]
K.CloseHandle.argtypes=[W.HANDLE]
K.PeekNamedPipe.argtypes=[W.HANDLE,C.c_void_p,W.DWORD,C.c_void_p,C.POINTER(W.DWORD),C.c_void_p]
K.WriteFile.argtypes=[W.HANDLE,C.c_void_p,W.DWORD,C.POINTER(W.DWORD),C.c_void_p]
K.ReadFile.argtypes=[W.HANDLE,C.c_void_p,W.DWORD,C.POINTER(W.DWORD),C.c_void_p]
def pair():
    r,w=W.HANDLE(),W.HANDLE()
    assert K.CreatePipe(C.byref(r),C.byref(w),None,65536)
    return r.value,w.value
r0,w0=pair();r1,w1=pair()
allh={r0,w0,r1,w1}
exe=pathlib.Path(__file__).with_suffix(".exe")
si=subprocess.STARTUPINFO(lpAttributeList={"handle_list":[r0,w1]})
env=dict(os.environ,MODAVD_CAPTURE_V2_TEST="1",MODAVD_CAPTURE_V2_PIPE_READ=str(r0),MODAVD_CAPTURE_V2_PIPE_WRITE=str(w1))
for h in (r0,w1):os.set_handle_inheritable(h,True)
p=None
try:
    p=subprocess.Popen([str(exe)],cwd=str(exe.parent),env=env,close_fds=True,startupinfo=si,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    for h in (r0,w1):os.set_handle_inheritable(h,False);K.CloseHandle(h);allh.remove(h)
    msg=b"V3PIPE_SMOKE\0";n=W.DWORD()
    assert K.WriteFile(w0,msg,len(msg),C.byref(n),None) and n.value==len(msg)
    end=time.monotonic()+10;ready=False
    while time.monotonic()<end:
        av=W.DWORD()
        if not K.PeekNamedPipe(r1,None,0,None,C.byref(av),None):break
        if av.value>=len(msg):ready=True;break
        if p.poll() not in (None,0):break
        time.sleep(.02)
    if ready:
        out=C.create_string_buffer(len(msg))
        assert K.ReadFile(r1,out,len(msg),C.byref(n),None) and out.raw==msg
    K.CloseHandle(w0);allh.remove(w0)
    stdout,stderr=p.communicate(timeout=10)
    print(stdout.decode(errors="replace"),stderr.decode(errors="replace"),sep="\n")
    print("EXACT_NATIVE_PIPE_TEST", "PASS" if ready and p.returncode==0 else "FAIL", "echo=",ready,"exit=",p.returncode)
    sys.exit(0 if ready and p.returncode==0 else 1)
finally:
    if p and p.poll() is None:p.kill();p.wait()
    for h in allh:K.CloseHandle(h)