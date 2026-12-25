// SPDX-License-Identifier: Apache-2.0
#pragma once
#include "owned-qa-native-contract.h"
#include <bcrypt.h>
#include <array>
#include <cstring>
#include <stdexcept>
#include <string>
namespace modavd::qa {
// QA-only inherited pipe transport. The only target process handle is the
// exact handle returned by CreateProcess for the owned receiver. No named
// endpoint accessible to other processes, PID search, credential or memory read.
inline constexpr uint64_t kHello=0x514148454c4c4f31ULL,kHelloAck=0x514148454c4c4f32ULL,
 kPacket=0x51415850524f5431ULL,kReceipt=0x5141585243505431ULL;
using Nonce=std::array<uint64_t,2>;
using Words=std::array<uint64_t,32>; // explicit LE fixed words (Windows x64)
using Hello=std::array<uint64_t,4>;
using Ack=std::array<uint64_t,10>;
inline void pipeWrite(HANDLE h,const void* buf,DWORD size){DWORD done=0;while(done<size){DWORD n=0;if(!WriteFile(h,static_cast<const uint8_t*>(buf)+done,size-done,&n,nullptr)||!n)throw std::runtime_error("QA pipe write");done+=n;}}
inline void pipeRead(HANDLE h,void* buf,DWORD size,HANDLE child=nullptr,uint32_t timeout=25000){
 DWORD done=0;const auto deadline=GetTickCount64()+timeout;
 while(done<size){
  DWORD available=0;if(!PeekNamedPipe(h,nullptr,0,nullptr,&available,nullptr))throw std::runtime_error("QA private pipe closed");
  if(available){DWORD n=0;if(!ReadFile(h,static_cast<uint8_t*>(buf)+done,(std::min)(available,size-done),&n,nullptr)||!n)throw std::runtime_error("QA pipe read");done+=n;continue;}
  if(child&&WaitForSingleObject(child,0)!=WAIT_TIMEOUT)throw std::runtime_error("QA exact receiver exited");
  if(GetTickCount64()>=deadline)throw std::runtime_error("QA private pipe timeout");Sleep(1);
 }
}
inline uint64_t packFloat(float x){uint32_t bits;std::memcpy(&bits,&x,4);return bits;}
inline float unpackFloat(uint64_t word){if(word>UINT32_MAX)throw std::runtime_error("QA float wire width");uint32_t bits=uint32_t(word);float x;std::memcpy(&x,&bits,4);return x;}
inline uint32_t u32(uint64_t x){if(x>UINT32_MAX)throw std::runtime_error("QA integer wire width");return uint32_t(x);}
inline Words packOwnedFrame(const OwnedQaFrame& f,Nonce nonce,HANDLE exactChild,DWORD pid){
 if(!validateOwnedQaSenderFrameInfo(f.info)||!exactChild||GetProcessId(exactChild)!=pid||WaitForSingleObject(exactChild,0)!=WAIT_TIMEOUT)throw std::runtime_error("QA exact receiver identity/metadata");
 const auto&m=f.info;Words w{};
 w[0]=kPacket;w[1]=nonce[0];w[2]=nonce[1];w[3]=pid;w[4]=m.frameId;w[5]=m.previousId;w[6]=m.slot;w[7]=m.width;w[8]=m.height;w[9]=m.outputWidth;w[10]=m.outputHeight;w[11]=m.flags;w[12]=m.adapter.LowPart;w[13]=uint32_t(m.adapter.HighPart);
 w[14]=packFloat(m.jitterX);w[15]=packFloat(m.jitterY);w[16]=packFloat(m.deltaMs);w[17]=packFloat(m.mvScaleX);w[18]=packFloat(m.mvScaleY);w[19]=packFloat(m.exposure);
 w[20]=uint32_t(m.knownRectX);w[21]=uint32_t(m.knownDeltaX);w[22]=m.readyValue;w[23]=m.retiredValue;w[24]=m.noHud?1:0;
 std::array<HANDLE,7> handles{};for(unsigned j=0;j<5;j++)handles[j]=f.images[j].get();handles[5]=f.ready.get();handles[6]=f.retired.get();
 for(unsigned j=0;j<7;j++)if(!handles[j]||handles[j]==INVALID_HANDLE_VALUE)throw std::runtime_error("QA incomplete packet");
 unsigned done=0;
 try{for(;done<7;done++){HANDLE remote{};if(!DuplicateHandle(GetCurrentProcess(),handles[done],exactChild,&remote,0,FALSE,DUPLICATE_SAME_ACCESS))throw std::runtime_error("QA DuplicateHandle failed");w[25+done]=reinterpret_cast<uintptr_t>(remote);}}
 catch(...){
  // No packet has been sent. Revoke only remote handles we just created.
  for(unsigned i=0;i<done;i++){HANDLE local{};if(DuplicateHandle(exactChild,reinterpret_cast<HANDLE>(uintptr_t(w[25+i])),GetCurrentProcess(),&local,0,FALSE,DUPLICATE_CLOSE_SOURCE|DUPLICATE_SAME_ACCESS)&&local)CloseHandle(local);}
  throw;
 }
 // Once transport starts, remote handle ownership cannot safely be revoked
 // (the child may already have read/closed/reused it). On transport failure
 // launcher terminates ONLY this self-owned fixture child and abandons lease.
 return w;
}
inline OwnedQaFrame unpackOwnedFrame(const Words& w,Nonce nonce,uint64_t expectedId){
 if(w[0]!=kPacket||w[1]!=nonce[0]||w[2]!=nonce[1]||w[3]!=GetCurrentProcessId()||w[4]!=expectedId||w[24]!=1)throw std::runtime_error("QA private packet auth/sequence");
 OwnedQaFrame f;auto& m=f.info;m.frameId=w[4];m.previousId=w[5];m.slot=u32(w[6]);m.width=u32(w[7]);m.height=u32(w[8]);m.outputWidth=u32(w[9]);m.outputHeight=u32(w[10]);m.flags=u32(w[11]);m.adapter.LowPart=u32(w[12]);m.adapter.HighPart=LONG(u32(w[13]));
 m.jitterX=unpackFloat(w[14]);m.jitterY=unpackFloat(w[15]);m.deltaMs=unpackFloat(w[16]);m.mvScaleX=unpackFloat(w[17]);m.mvScaleY=unpackFloat(w[18]);m.exposure=unpackFloat(w[19]);m.knownRectX=int32_t(u32(w[20]));m.knownDeltaX=int32_t(u32(w[21]));m.readyValue=w[22];m.retiredValue=w[23];m.noHud=true;
 if(!validateOwnedQaSenderFrameInfo(m))throw std::runtime_error("QA packet semantic metadata");
 // Authenticated private pipe from launcher; receiver owns target-process
 // handles. Fishtank still independently opens and validates typed resources.
 for(unsigned i=0;i<5;i++)f.images[i]=OwnedQaHandle(reinterpret_cast<HANDLE>(uintptr_t(w[25+i])));
 f.ready=OwnedQaHandle(reinterpret_cast<HANDLE>(uintptr_t(w[30])));f.retired=OwnedQaHandle(reinterpret_cast<HANDLE>(uintptr_t(w[31])));return f;
}
class OwnedQaChild {
 HANDLE process=nullptr,write=nullptr,read=nullptr;DWORD pid=0;Nonce nonce{};
 void cleanup()noexcept{
  if(write)CloseHandle(write);if(read)CloseHandle(read);write=read=nullptr;
  if(process){if(WaitForSingleObject(process,0)==WAIT_TIMEOUT){TerminateProcess(process,2);WaitForSingleObject(process,5000);}CloseHandle(process);process=nullptr;}
 }
public:
 OwnedQaChild()=default;~OwnedQaChild(){cleanup();}
 OwnedQaChild(const OwnedQaChild&)=delete;OwnedQaChild& operator=(const OwnedQaChild&)=delete;
 void start(const std::wstring& sdk){
  if(process)throw std::runtime_error("QA child already exists");
  if(BCryptGenRandom(nullptr,reinterpret_cast<PUCHAR>(nonce.data()),sizeof(nonce),BCRYPT_USE_SYSTEM_PREFERRED_RNG)<0)throw std::runtime_error("QA cryptographic nonce");
  SECURITY_ATTRIBUTES sa{sizeof(sa),nullptr,TRUE};HANDLE childRead=nullptr,childWrite=nullptr;
  if(!CreatePipe(&childRead,&write,&sa,0)||!CreatePipe(&read,&childWrite,&sa,0)){if(childRead)CloseHandle(childRead);if(childWrite)CloseHandle(childWrite);cleanup();throw std::runtime_error("QA private pipes");}
  OwnedQaHandle childIn(childRead),childOut(childWrite);
  if(!SetHandleInformation(write,HANDLE_FLAG_INHERIT,0)||!SetHandleInformation(read,HANDLE_FLAG_INHERIT,0)){cleanup();throw std::runtime_error("QA parent inheritance flags");}
  wchar_t exe[32768]{};const auto n=GetModuleFileNameW(nullptr,exe,DWORD(std::size(exe)));if(!n||n>=std::size(exe)){cleanup();throw std::runtime_error("QA exact own binary path");}
  SIZE_T bytes=0;InitializeProcThreadAttributeList(nullptr,1,0,&bytes);
  auto attributes=static_cast<LPPROC_THREAD_ATTRIBUTE_LIST>(HeapAlloc(GetProcessHeap(),0,bytes));
  if(!attributes){cleanup();throw std::runtime_error("QA restricted attribute alloc");}
  struct Free{LPPROC_THREAD_ATTRIBUTE_LIST p;bool initialized=false;~Free(){if(initialized)DeleteProcThreadAttributeList(p);HeapFree(GetProcessHeap(),0,p);}} free{attributes};
  if(!InitializeProcThreadAttributeList(attributes,1,0,&bytes)){cleanup();throw std::runtime_error("QA restricted attribute init");}free.initialized=true;
  HANDLE inherit[]={childRead,childWrite};if(!UpdateProcThreadAttribute(attributes,0,PROC_THREAD_ATTRIBUTE_HANDLE_LIST,inherit,sizeof(inherit),nullptr,nullptr)){cleanup();throw std::runtime_error("QA restricted handle list");}
  std::wstring cmd=L"\""+std::wstring(exe)+L"\" --receiver "+std::to_wstring(reinterpret_cast<uintptr_t>(childRead))+L" "+std::to_wstring(reinterpret_cast<uintptr_t>(childWrite))+L" \""+sdk+L"\"";
  STARTUPINFOEXW start{};start.StartupInfo.cb=sizeof(start);start.lpAttributeList=attributes;PROCESS_INFORMATION pi{};
  if(!CreateProcessW(exe,cmd.data(),nullptr,nullptr,TRUE,EXTENDED_STARTUPINFO_PRESENT|CREATE_NO_WINDOW,nullptr,nullptr,&start.StartupInfo,&pi)){cleanup();throw std::runtime_error("launch exact owned receiver");}
  process=pi.hProcess;pid=pi.dwProcessId;CloseHandle(pi.hThread);
  childIn=OwnedQaHandle{};childOut=OwnedQaHandle{}; // parent must not hold receiver pipe ends
  const Hello hello{kHello,nonce[0],nonce[1],pid};pipeWrite(write,hello.data(),sizeof(hello));Hello ack{};pipeRead(read,ack.data(),sizeof(ack),process,10000);
  if(ack!=Hello{kHelloAck,nonce[0],nonce[1],pid}||GetProcessId(process)!=pid)throw std::runtime_error("QA private receiver handshake");
 }
 Ack receive(OwnedQaFrame&& frame){
  const auto id=frame.info.frameId;const Words packet=packOwnedFrame(frame,nonce,process,pid);
  pipeWrite(write,packet.data(),sizeof(packet)); // ownership now transferred
  Ack ack{};pipeRead(read,ack.data(),sizeof(ack),process,25000);
  if(ack[0]!=kReceipt||ack[1]!=nonce[0]||ack[2]!=nonce[1]||ack[3]!=pid||ack[4]!=id||ack[5]!=0)throw std::runtime_error("QA receipt auth or frame failed");
  return ack;
 }
 void finish(){if(WaitForSingleObject(process,10000)!=WAIT_OBJECT_0)throw std::runtime_error("QA child clean exit timeout");DWORD code=1;if(!GetExitCodeProcess(process,&code)||code)throw std::runtime_error("QA child failed exit");cleanup();}
 DWORD receiverPid()const{return pid;}
};
}
