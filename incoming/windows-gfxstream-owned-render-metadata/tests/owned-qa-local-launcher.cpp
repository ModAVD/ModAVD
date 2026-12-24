#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <bcrypt.h>
#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>
#include <stdexcept>
#pragma comment(lib,"bcrypt.lib")
struct H {
    HANDLE v=nullptr;
    H()=default;
    H(const H&)=delete;
    H& operator=(const H&)=delete;
    ~H(){ close(); }
    void close(){if(v && v!=INVALID_HANDLE_VALUE) CloseHandle(v); v=nullptr;}
};
static void check(bool ok,const char* what){if(!ok) throw std::runtime_error(what);}
static std::wstring quote(const std::wstring& s){
    std::wstring out=L"\""; size_t slash=0;
    for(wchar_t c:s){if(c==L'\\'){++slash;continue;}
      if(c==L'"'){out.append(slash*2+1,L'\\');out+=c;}
      else {out.append(slash,L'\\');out+=c;} slash=0;}
    out.append(slash*2,L'\\');out+=L'"';return out;
}
static std::wstring absolute(const wchar_t* path,const wchar_t* name,bool dir){
    wchar_t buf[32768]; DWORD n=GetFullPathNameW(path,32768,buf,nullptr);
    check(n && n<32768,"invalid path");
    DWORD a=GetFileAttributesW(buf);
    check(a!=INVALID_FILE_ATTRIBUTES && ((a&FILE_ATTRIBUTE_DIRECTORY)!=0)==dir,"missing or wrong path");
    if(name){auto p=wcsrchr(buf,L'\\');check(p && !_wcsicmp(p+1,name),"unexpected executable name");}
    return buf;
}
static void env(const wchar_t*n,const std::wstring&v){check(SetEnvironmentVariableW(n,v.c_str())!=0,"env");}
static std::wstring hex(uint64_t n){wchar_t b[17];swprintf_s(b,L"%llx",(unsigned long long)n);return b;}
static uint64_t hv(HANDLE h){return (uint64_t)(uintptr_t)h;}
static void spawn(const std::wstring& exe,std::wstring args,std::vector<HANDLE> handles, HANDLE output, HANDLE input, PROCESS_INFORMATION& pi){
    handles.push_back(output); handles.push_back(input);
    for(auto h:handles) check(SetHandleInformation(h,HANDLE_FLAG_INHERIT,HANDLE_FLAG_INHERIT)!=0,"inherit flag");
    STARTUPINFOEXW sx{};sx.StartupInfo.cb=sizeof(sx); sx.StartupInfo.dwFlags=STARTF_USESTDHANDLES;
    sx.StartupInfo.hStdOutput=output; sx.StartupInfo.hStdError=output; sx.StartupInfo.hStdInput=input;
    SIZE_T bytes=0;InitializeProcThreadAttributeList(nullptr,1,0,&bytes);
    std::vector<unsigned char> mem(bytes);sx.lpAttributeList=(LPPROC_THREAD_ATTRIBUTE_LIST)mem.data();
    check(InitializeProcThreadAttributeList(sx.lpAttributeList,1,0,&bytes)!=0,"attribute init");
    bool ok=UpdateProcThreadAttribute(sx.lpAttributeList,0,PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
      handles.data(),handles.size()*sizeof(HANDLE),nullptr,nullptr)!=0;
    if(ok) ok=CreateProcessW(exe.c_str(),&args[0],nullptr,nullptr,TRUE,EXTENDED_STARTUPINFO_PRESENT|CREATE_UNICODE_ENVIRONMENT,nullptr,nullptr,&sx.StartupInfo,&pi)!=0;
    DWORD err=GetLastError();
    DeleteProcThreadAttributeList(sx.lpAttributeList);
    if(!ok){fwprintf(stderr,L"CreateProcess error=%lu\n",err);throw std::runtime_error("spawn exact child");}
}
int wmain(int argc,wchar_t** argv){
    H rr,qw,qr,rw,cap,receiver,receiverThread,qemu,qemuThread,receiverLog,qemuLog,nullIn;
    try{
      check(argc>=12 && !wcscmp(argv[1],L"--run-owned-qa") && !wcscmp(argv[2],L"--receiver") &&
        !wcscmp(argv[4],L"--sl-dir") && !wcscmp(argv[6],L"--qemu") &&
        !wcscmp(argv[8],L"--run-tag") && !wcscmp(argv[10],L"--"),"usage: --run-owned-qa --receiver <fishtank.exe> --sl-dir <SDK> --qemu <qemu-system-x86_64.exe> --run-tag <32 hex> -- <QEMU args>");
      auto recv=absolute(argv[3],L"fishtank.exe",false);auto sl=absolute(argv[5],nullptr,true);
      auto qexe=absolute(argv[7],L"qemu-system-x86_64.exe",false);std::wstring tag=argv[9];
      check(tag.size()==32,"bad tag");for(auto c:tag)check((c>=L'0'&&c<=L'9')||(c>=L'a'&&c<=L'f'),"bad tag");
      const wchar_t* keys[]={L"MODAVD_OWNED_QA_BIND_TRANSPORT",L"MODAVD_GFXSTREAM_QA_METADATA_RUN",
      L"MODAVD_OWNED_QA_RECEIVER_HANDLE",L"MODAVD_OWNED_QA_RECEIVER_PID",L"MODAVD_OWNED_QA_PIPE_FROM_RECEIVER",
      L"MODAVD_OWNED_QA_PIPE_TO_RECEIVER",L"MODAVD_OWNED_QA_NONCE_LO",L"MODAVD_OWNED_QA_NONCE_HI"};
      for(auto k:keys)check(!GetEnvironmentVariableW(k,nullptr,0)&&GetLastError()==ERROR_ENVVAR_NOT_FOUND,"unexpected inherited QA env");
      SECURITY_ATTRIBUTES sa{sizeof(sa),nullptr,TRUE};
      wchar_t module[32768]; DWORD nm=GetModuleFileNameW(nullptr,module,32768);check(nm&&nm<32768,"launcher path");
      auto tail=wcsrchr(module,static_cast<wchar_t>(92));check(tail!=nullptr,"launcher dir");*tail=0;
      std::wstring prefix=std::wstring(module)+L"\\owned-"+tag;
      receiverLog.v=CreateFileW((prefix+L"-receiver.log").c_str(),GENERIC_WRITE,FILE_SHARE_READ,&sa,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,nullptr);
      qemuLog.v=CreateFileW((prefix+L"-qemu.log").c_str(),GENERIC_WRITE,FILE_SHARE_READ,&sa,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,nullptr);
      nullIn.v=CreateFileW(L"NUL",GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_WRITE,&sa,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
      check(receiverLog.v!=INVALID_HANDLE_VALUE&&qemuLog.v!=INVALID_HANDLE_VALUE&&nullIn.v!=INVALID_HANDLE_VALUE,"create unique QA logs");
      fwprintf(stdout,L"OWNED_QA_LOG qemu=%ls-qemu.log receiver=%ls-receiver.log\n",prefix.c_str(),prefix.c_str());fflush(stdout);
      check(CreatePipe(&rr.v,&qw.v,&sa,0)!=0 && CreatePipe(&qr.v,&rw.v,&sa,0)!=0,"pipe");
      PROCESS_INFORMATION p{};
      spawn(recv,quote(recv)+L" --owned-qa-receiver "+std::to_wstring(hv(rr.v))+L" "+std::to_wstring(hv(rw.v))+L" "+quote(sl),{rr.v,rw.v},receiverLog.v,nullIn.v,p);
      receiver.v=p.hProcess;receiverThread.v=p.hThread;rr.close();rw.close();
      check(DuplicateHandle(GetCurrentProcess(),receiver.v,GetCurrentProcess(),&cap.v,
        PROCESS_DUP_HANDLE|SYNCHRONIZE|PROCESS_QUERY_LIMITED_INFORMATION,TRUE,0)!=0,"restrict process capability");
      uint64_t nonce[2]{};
      check(BCryptGenRandom(nullptr,(PUCHAR)nonce,sizeof(nonce),BCRYPT_USE_SYSTEM_PREFERRED_RNG)==0 && (nonce[0]||nonce[1]),"nonce");
      env(keys[0],L"1");env(keys[1],tag);env(keys[2],hex(hv(cap.v)));env(keys[3],hex(p.dwProcessId));
      env(keys[4],hex(hv(qr.v)));env(keys[5],hex(hv(qw.v)));env(keys[6],hex(nonce[0]));env(keys[7],hex(nonce[1]));
      std::wstring qargs=quote(qexe);for(int i=11;i<argc;++i){qargs+=L' ';qargs+=quote(argv[i]);}
      DWORD rpid=p.dwProcessId;PROCESS_INFORMATION q{};
      spawn(qexe,qargs,{cap.v,qr.v,qw.v},qemuLog.v,nullIn.v,q);
      qemu.v=q.hProcess;qemuThread.v=q.hThread;cap.close();qr.close();qw.close();receiverLog.close();qemuLog.close();nullIn.close();
      for(auto k:keys)SetEnvironmentVariableW(k,nullptr);
      fwprintf(stdout,L"OWNED_QA_LAUNCH receiverPid=%lu qemuPid=%lu tag=%ls\n",rpid,q.dwProcessId,tag.c_str());fflush(stdout);
      check(WaitForSingleObject(qemu.v,INFINITE)==WAIT_OBJECT_0,"wait own QEMU");
      DWORD qexit=1,rexit=1;
      GetExitCodeProcess(qemu.v,&qexit);
      if(WaitForSingleObject(receiver.v,30000)!=WAIT_OBJECT_0){fwprintf(stderr,L"OWNED_QA receiver still alive after guest exit\n");return 2;}
      GetExitCodeProcess(receiver.v,&rexit);
      fwprintf(stdout,L"OWNED_QA_EXIT qemu=%lu receiver=%lu\n",qexit,rexit);
      return qexit||rexit?1:0;
    }catch(const std::exception&e){
      fprintf(stderr,"OWNED_QA_LAUNCH_REJECT %s\n",e.what());
      // Only an exact child we created before QEMU could start.
      if(receiver.v&&!qemu.v){TerminateProcess(receiver.v,1);WaitForSingleObject(receiver.v,5000);}
      return 2;
    }
}
