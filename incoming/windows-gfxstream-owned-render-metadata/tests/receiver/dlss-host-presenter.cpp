// SPDX-License-Identifier: Apache-2.0
#define NOMINMAX
#include <windows.h>
#include <dxgi1_6.h>
#include <d3d12.h>
#include <wrl/client.h>
#include "sl.h"
#include "sl_security.h"
#include "dlss-host-presenter.h"
#include "host-frame-upload.h"
#ifdef MODAVD_HOST_DLSS_SR
#include "host-dlss-sr.h"
#ifdef MODAVD_HOST_OWNED_QA_FRAME_INPUT
#include "host-owned-qa-dlss-sr.h"
#endif
#include "host-sr-scene-change.h"
#include "sl_dlss.h"
#endif
#ifdef MODAVD_HOST_VIDEO_MOTION
#include "host-video-motion.h"
#endif
#ifdef MODAVD_HOST_SUPER_RESOLUTION
#include "host-fsr1-spatial.h"
#endif
#ifdef MODAVD_HOST_NVIDIA_VFX_SR
#include "host-nvidia-vfx-sr.h"
#endif
#include <atomic>
#include <array>
#include <algorithm>
#include <iterator>
#include <string_view>
#include "sl_dlss_g.h"
#include "sl_reflex.h"
#include "sl_pcl.h"
#include <cstdio>
#include <filesystem>
#include <stdexcept>
#include <vector>
#include <chrono>
#include <thread>
#include <cstring>
using Microsoft::WRL::ComPtr;
using Clock=std::chrono::steady_clock;
static HMODULE runtimeSL=nullptr;
static std::atomic<bool> contextInUse{false};
template<class T> T* slLoad(const char* name){return reinterpret_cast<T*>(GetProcAddress(runtimeSL,name));}
extern "C" sl::Result slInit(const sl::Preferences& p,uint64_t i){

 auto dll=std::filesystem::path(p.pathsToPlugins[0])/L"sl.interposer.dll";
 if(!runtimeSL)runtimeSL=LoadLibraryExW(dll.c_str(),nullptr,LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR|LOAD_LIBRARY_SEARCH_SYSTEM32);
 if(!runtimeSL)return sl::Result::eErrorIO;
 auto f=slLoad<PFun_slInit>("slInit");return f?f(p,i):sl::Result::eErrorMissingOrInvalidAPI;
}
#define WRAP(name, args, call) extern "C" sl::Result name args {auto fn=slLoad<PFun_##name>(#name);return fn?fn call:sl::Result::eErrorMissingOrInvalidAPI;}
WRAP(slShutdown,(),())
WRAP(slSetD3DDevice,(void* d),(d))
WRAP(slIsFeatureSupported,(sl::Feature feature,const sl::AdapterInfo& info),(feature,info))
WRAP(slUpgradeInterface,(void** p),(p))
#ifdef MODAVD_HOST_VIDEO_MOTION
WRAP(slGetNativeInterface,(void* proxy,void** native),(proxy,native))
#endif
WRAP(slGetFeatureFunction,(sl::Feature feature,const char* name,void*& f),(feature,name,f))
WRAP(slGetNewFrameToken,(sl::FrameToken*& t,const uint32_t* i),(t,i))
WRAP(slSetConstants,(const sl::Constants& c,const sl::FrameToken& t,const sl::ViewportHandle& v),(c,t,v))
WRAP(slSetTagForFrame,(const sl::FrameToken& t,const sl::ViewportHandle& v,const sl::ResourceTag* tags,uint32_t n,sl::CommandBuffer* cmd),(t,v,tags,n,cmd))
#ifdef MODAVD_HOST_DLSS_SR
WRAP(slEvaluateFeature,(sl::Feature f,const sl::FrameToken& t,const sl::BaseStructure** in,uint32_t n,sl::CommandBuffer* cmd),(f,t,in,n,cmd))
WRAP(slFreeResources,(sl::Feature f,const sl::ViewportHandle& v),(f,v))
#endif
#undef WRAP
static void hr(HRESULT v,const char* name){if(FAILED(v)){fprintf(stderr,"%s HRESULT=%08lx\n",name,(unsigned long)v);throw std::runtime_error(name);}}
static void ck(sl::Result v,const char* name){if(v!=sl::Result::eOk){fprintf(stderr,"%s SL=%d\n",name,int(v));throw std::runtime_error(name);}}
static void logMsg(sl::LogType type,const char* msg){if(type!=sl::LogType::eInfo)fprintf(stderr,"SL %d %s",int(type),msg);}
template<class T> void upgrade(ComPtr<T>& p){auto* raw=p.Detach();auto r=slUpgradeInterface(reinterpret_cast<void**>(&raw));p.Attach(raw);ck(r,"upgrade interface");}

static bool verifyNvidiaAuthenticode(const std::filesystem::path& path){
    static const auto trust=LoadLibraryExW(L"wintrust.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
    static const auto crypt=LoadLibraryExW(L"crypt32.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
    if(!trust||!crypt)return false;
    const auto verify=reinterpret_cast<decltype(&WinVerifyTrust)>(GetProcAddress(trust,"WinVerifyTrust"));
    const auto data=reinterpret_cast<decltype(&WTHelperProvDataFromStateData)>(GetProcAddress(trust,"WTHelperProvDataFromStateData"));
    const auto signer=reinterpret_cast<decltype(&WTHelperGetProvSignerFromChain)>(GetProcAddress(trust,"WTHelperGetProvSignerFromChain"));
    const auto getName=reinterpret_cast<decltype(&CertGetNameStringW)>(GetProcAddress(crypt,"CertGetNameStringW"));
    if(!verify||!data||!signer||!getName)return false;
    WINTRUST_FILE_INFO file{};file.cbStruct=sizeof(file);file.pcwszFilePath=path.c_str();
    WINTRUST_DATA wtd{};wtd.cbStruct=sizeof(wtd);wtd.dwUIChoice=WTD_UI_NONE;wtd.fdwRevocationChecks=WTD_REVOKE_NONE;
    wtd.dwUnionChoice=WTD_CHOICE_FILE;wtd.pFile=&file;wtd.dwStateAction=WTD_STATEACTION_VERIFY;
    GUID action=WINTRUST_ACTION_GENERIC_VERIFY_V2;
    bool valid=false;
    if(verify(nullptr,&action,&wtd)==ERROR_SUCCESS){
        auto* provider=data(wtd.hWVTStateData);auto* author=provider?signer(provider,0,FALSE,0):nullptr;
        if(author&&author->csCertChain&&author->pasCertChain&&author->pasCertChain[0].pCert){
            wchar_t name[256]{};
            if(getName(author->pasCertChain[0].pCert,CERT_NAME_SIMPLE_DISPLAY_TYPE,0,nullptr,name,DWORD(std::size(name))))
                valid=std::wstring_view(name)==L"NVIDIA Corporation";
        }
    }
    wtd.dwStateAction=WTD_STATEACTION_CLOSE;verify(nullptr,&action,&wtd);
    return valid;
}
static bool verifyDlssRuntime(const std::wstring& dir){
    for(auto name:{L"sl.interposer.dll",L"sl.common.dll",L"sl.reflex.dll",L"sl.pcl.dll",L"sl.dlss_g.dll"}){
        const auto path=std::filesystem::path(dir)/name;
        if(!sl::security::verifyEmbeddedSignature(path.c_str()))return false;
    }
    // NGX/driver libraries use NVIDIA's regular Authenticode signature, not
    // Streamline's secondary plugin signature. Validate rather than bypass it.
    for(auto name:{L"nvngx_dlssg.dll",L"NvLowLatencyVk.dll"}){
        if(!verifyNvidiaAuthenticode(std::filesystem::path(dir)/name))return false;
    }
    return true;
}
#ifdef MODAVD_HOST_DLSS_SR
static bool verifyDlssSrRuntime(const std::wstring& dir){
    return sl::security::verifyEmbeddedSignature((std::filesystem::path(dir)/L"sl.interposer.dll").c_str())&&
           sl::security::verifyEmbeddedSignature((std::filesystem::path(dir)/L"sl.common.dll").c_str())&&
           sl::security::verifyEmbeddedSignature((std::filesystem::path(dir)/L"sl.dlss.dll").c_str())&&
           verifyNvidiaAuthenticode(std::filesystem::path(dir)/L"nvngx_dlss.dll");
}
#endif
constexpr auto readState=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
struct modavd::DlssHostPresenter::Impl{
 unsigned W=0,H=0,inW=0,inH=0,frameId=0;bool lockHeld=false,fgEnabled=true,srReported=false,ownedQaMode=false;
 PFun_slDLSSGGetState* getState=nullptr;PFun_slDLSSGSetOptions* setOptions=nullptr;PFun_slReflexSetOptions* setReflex=nullptr;PFun_slReflexSleep* sleepReflex=nullptr;PFun_slPCLSetMarker* markPCL=nullptr;
 bool active=false;HANDLE event{};UINT64 fenceId{};bool tearing=false;
 ComPtr<IDXGIFactory6> factory;ComPtr<ID3D12Device> dev;ComPtr<ID3D12CommandQueue> queue;ComPtr<ID3D12CommandAllocator> alloc;
 ComPtr<ID3D12GraphicsCommandList> list;ComPtr<ID3D12Fence> fence;ComPtr<IDXGISwapChain3> swap;
 struct Tex{ComPtr<ID3D12Resource> image,upload;D3D12_PLACED_SUBRESOURCE_FOOTPRINT fp{};UINT64 bytes{};};
 // Two slots bound CPU/GPU overlap to one additional real input. Each owns
 // its upload bytes, HUD-less texture, allocator and both last-use fences.
 // The presenting thread still calls the proxy Present and GetState exactly once.
 struct FrameSlot{
  ComPtr<ID3D12CommandAllocator> allocator;
#ifdef MODAVD_HOST_NVIDIA_VFX_SR
  ComPtr<ID3D12CommandAllocator> postSrAllocator;
#endif
  Tex color,nativeColor;
  uint8_t* mapped=nullptr;
  UINT64 clientValue=0;
  ComPtr<ID3D12Fence> inputsFence;
  UINT64 inputsValue=0;
  bool inputsUnknown=false,presentSucceeded=false;
 };
 std::array<FrameSlot,2> slots;
 DWORD presentOwner=0;
 Tex depth,motion,ui;
#ifdef MODAVD_HOST_VIDEO_MOTION
 std::unique_ptr<modavd::HostVideoMotion> estimatedMotion;
#endif
 // Independent provider timings; no synthetic output counters.
 struct Timings{
  Clock::time_point report=Clock::now();
  uint64_t frames=0,output=0;
  double slotWait=0,reflex=0,copy=0,record=0,present=0,state=0;
  double ageMax=0;
  void add(double waitMs,double reflexMs,double copyMs,double recordMs,double presentMs,double stateMs,
           double totalMs,uint32_t actualOutput){
   ++frames;output+=actualOutput;slotWait+=waitMs;reflex+=reflexMs;copy+=copyMs;
   record+=recordMs;present+=presentMs;state+=stateMs;ageMax=(std::max)(ageMax,totalMs);
   const auto now=Clock::now();const auto seconds=std::chrono::duration<double>(now-report).count();
   if(seconds<5)return;
   fprintf(stderr,"HOST_DLSS_DETAIL real=%.2f proxy=%.2f slotWaitMeanMs=%.3f reflexMeanMs=%.3f copyMeanMs=%.3f recordMeanMs=%.3f proxyPresentMeanMs=%.3f stateMeanMs=%.3f providerMaxMs=%.3f\n",
           frames/seconds,output/seconds,slotWait/frames,reflex/frames,copy/frames,record/frames,present/frames,state/frames,ageMax);
   *this=Timings{};report=now;
  }
 } timings;
#ifdef MODAVD_HOST_SUPER_RESOLUTION
 std::unique_ptr<HostFsr1SpatialPass> spatial;
#endif
#ifdef MODAVD_HOST_DLSS_SR
 std::unique_ptr<HostDlssSrPass> dlssSr;
#ifdef MODAVD_HOST_OWNED_QA_FRAME_INPUT
 std::unique_ptr<qa::HostOwnedQaDlssSr> ownedQaSr;
 uint32_t qaLastSlot=0,qaRectX=0;uint64_t qaLastId=0;
#endif
 HostSrSceneChange srScene;
#endif
#ifdef MODAVD_HOST_NVIDIA_VFX_SR
 std::unique_ptr<HostNvidiaVfxSRPass> nvidiaVsr;
#endif
 sl::ViewportHandle viewport{0};
 template<class T> void feature(sl::Feature id,const char* name,T*& out){void* f{};ck(slGetFeatureFunction(id,name,f),name);if(!f)throw std::runtime_error(name);out=reinterpret_cast<T*>(f);}
 void rememberInputs(FrameSlot& slot,const sl::DLSSGState& state){
  if(state.lastPresentInputsProcessingCompletionFenceValue){
   if(!state.inputsProcessingCompletionFence)throw std::runtime_error("DLSS input fence unavailable");
   slot.inputsFence=static_cast<ID3D12Fence*>(state.inputsProcessingCompletionFence);
   slot.inputsValue=state.lastPresentInputsProcessingCompletionFenceValue;
  }
  slot.inputsUnknown=false;
 }
 bool shutdown() {
  // A failed marker/GetState after Present cannot be treated as a known
  // input lifetime. Recover the most recent successful Present on the
  // owner thread, or retain the whole Impl if the device is still alive.
  if(dev&&SUCCEEDED(dev->GetDeviceRemovedReason())){
   for(auto& slot:slots)if(slot.inputsUnknown){
    if(!slot.presentSucceeded||GetCurrentThreadId()!=presentOwner||!getState)return false;
    try{sl::DLSSGState state{};ck(getState(viewport,state,nullptr),"recover DLSS input fence");rememberInputs(slot,state);}
    catch(...){return false;}
   }
  }
  if(queue&&fence&&event){try{
    sync();
    // GetState supplies the SDK's input-consumption fence. Even though all
    // mutations are on the presenting queue, drain this fence before release.
    for(auto& slot:slots)waitSlot(slot);
   }catch(...){if(!dev||SUCCEEDED(dev->GetDeviceRemovedReason()))return false;}}
  for(auto& slot:slots)slot.inputsFence.Reset();
#ifdef MODAVD_HOST_DLSS_SR
#ifdef MODAVD_HOST_OWNED_QA_FRAME_INPUT
  if(ownedQaSr){try{ownedQaSr->close();ownedQaSr.reset();}catch(...){return false;}}
#endif
  if(dlssSr){try{dlssSr->close();dlssSr.reset();}catch(...){return false;}}
#endif
#ifdef MODAVD_HOST_NVIDIA_VFX_SR
  // A removed device cannot prove CUDA/D3D queue completion. Do not release
  // imported VRAM in-flight; preserve it until the process exits.
  if(nvidiaVsr&&dev&&FAILED(dev->GetDeviceRemovedReason())){
      fprintf(stderr,"HOST_SR backend=NVIDIA_Maxine_VSR status=device_removed_retained\n");
      (void)nvidiaVsr.release();
  }else nvidiaVsr.reset();
#endif
  if(active){
   if(setOptions){sl::DLSSGOptions off{};setOptions(viewport,off);}
   try{if(queue&&fence&&event&&dev&&SUCCEEDED(dev->GetDeviceRemovedReason()))sync();}catch(...){return false;}
   swap.Reset();if(slShutdown()!=sl::Result::eOk)return false;active=false;getState=nullptr;setOptions=nullptr;setReflex=nullptr;sleepReflex=nullptr;markPCL=nullptr;
  }
#ifdef MODAVD_HOST_VIDEO_MOTION
  // SDK input fences are retired and the provider is disabled/shut down.
  // Only now release the estimated motion resources and native queues.
  if(estimatedMotion&&!estimatedMotion->shutdown())return false;
  estimatedMotion.reset();
#endif
  return true;
 }
 ~Impl(){
  for(auto& slot:slots)if(slot.mapped){
   auto& upload=slot.nativeColor.upload?slot.nativeColor.upload:slot.color.upload;
   upload->Unmap(0,nullptr);
  }
  if(event)CloseHandle(event);
  if(lockHeld)contextInUse.store(false);
 }
 void waitFence(ID3D12Fence* waitOn,UINT64 value){
   if(!value)return;
   if(!waitOn||value==UINT64_MAX)throw std::runtime_error("invalid DLSS completion fence");
   const auto val=waitOn->GetCompletedValue();
   if(val==UINT64_MAX)throw std::runtime_error("device removed");
   if(val<value){
    hr(waitOn->SetEventOnCompletion(value,event),"event");const auto deadline=GetTickCount64()+5000;
    // A still-registered earlier timeout can signal the shared event. Only
    // the actual requested SDK/client fence value authorizes resource reuse.
    for(;;){const auto completed=waitOn->GetCompletedValue();if(completed==UINT64_MAX)throw std::runtime_error("device removed");
     if(completed>=value)break;const auto now=GetTickCount64();
     if(now>=deadline||WaitForSingleObject(event,DWORD(deadline-now))!=WAIT_OBJECT_0)throw std::runtime_error("fence timeout");}
   }
 }
 void waitSlot(FrameSlot& slot){
   if(slot.inputsUnknown&&dev&&SUCCEEDED(dev->GetDeviceRemovedReason()))throw std::runtime_error("DLSS input lifetime unknown");
   waitFence(fence.Get(),slot.clientValue);
   waitFence(slot.inputsFence.Get(),slot.inputsValue);
   slot.clientValue=slot.inputsValue=0;
   slot.inputsFence.Reset();
 }
 void sync(){hr(queue->Signal(fence.Get(),++fenceId),"signal");waitFence(fence.Get(),fenceId);}
 void begin(ID3D12CommandAllocator* allocator){hr(allocator->Reset(),"reset allocator");hr(list->Reset(allocator,nullptr),"reset list");}
 void execute(){hr(list->Close(),"close list");ID3D12CommandList* q[]={list.Get()};queue->ExecuteCommandLists(1,q);}
 void barrier(ID3D12Resource* r,D3D12_RESOURCE_STATES from,D3D12_RESOURCE_STATES to){D3D12_RESOURCE_BARRIER b{};b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;b.Transition={r,D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,from,to};list->ResourceBarrier(1,&b);}
 Tex texture(DXGI_FORMAT fmt,unsigned width=0,unsigned height=0,bool allocateUpload=true,bool uav=false){Tex t;D3D12_RESOURCE_DESC d{};d.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;d.Width=width?width:W;d.Height=height?height:H;d.DepthOrArraySize=1;d.MipLevels=1;d.Format=fmt;d.SampleDesc.Count=1;if(uav)d.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;D3D12_HEAP_PROPERTIES hp{};hp.Type=D3D12_HEAP_TYPE_DEFAULT;hp.CreationNodeMask=hp.VisibleNodeMask=1;
  hr(dev->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&d,readState,nullptr,IID_PPV_ARGS(&t.image)),"texture");
  if(!allocateUpload)return t;
  dev->GetCopyableFootprints(&d,0,1,0,&t.fp,nullptr,nullptr,&t.bytes);hp.Type=D3D12_HEAP_TYPE_UPLOAD;
  D3D12_RESOURCE_DESC b{};b.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;b.Width=t.bytes;b.Height=1;b.DepthOrArraySize=1;b.MipLevels=1;b.SampleDesc.Count=1;b.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
  hr(dev->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&b,D3D12_RESOURCE_STATE_GENERIC_READ,nullptr,IID_PPV_ARGS(&t.upload)),"upload buffer");return t;}
 void upload(Tex& t,const void* data,size_t stride){
  void* ptr{};D3D12_RANGE noRead{0,0};hr(t.upload->Map(0,&noRead,&ptr),"map");for(unsigned y=0;y<H;y++)memcpy(static_cast<uint8_t*>(ptr)+t.fp.Offset+size_t(y)*t.fp.Footprint.RowPitch,static_cast<const uint8_t*>(data)+size_t(y)*stride,stride);t.upload->Unmap(0,nullptr);
  barrier(t.image.Get(),readState,D3D12_RESOURCE_STATE_COPY_DEST);
  D3D12_TEXTURE_COPY_LOCATION src{};src.pResource=t.upload.Get();src.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;src.PlacedFootprint=t.fp;
  D3D12_TEXTURE_COPY_LOCATION dst{};dst.pResource=t.image.Get();dst.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;list->CopyTextureRegion(&dst,0,0,0,&src,nullptr);
  barrier(t.image.Get(),D3D12_RESOURCE_STATE_COPY_DEST,readState);}
 void init(HWND wnd,unsigned w,unsigned h,const std::wstring& dir,unsigned multiplier,unsigned targetShortEdge,bool ownedQa=false){
  ownedQaMode=ownedQa;
  if(!wnd||!w||!h||multiplier<1||multiplier>6)throw std::runtime_error("invalid DLSS host configuration");
  if(contextInUse.exchange(true))throw std::runtime_error("DLSS accepts only one host swapchain per process");lockHeld=true;W=inW=w;H=inH=h;unsigned gen=multiplier-1;fgEnabled=gen!=0;
  wchar_t backendName[32]{};
  const auto backendLength=GetEnvironmentVariableW(L"MODAVD_HOST_SUPER_RESOLUTION_BACKEND",backendName,DWORD(std::size(backendName)));
  if(targetShortEdge&&backendLength>=std::size(backendName))throw std::runtime_error("invalid super resolution backend");
  const std::wstring_view srBackend=backendLength<std::size(backendName)?std::wstring_view(backendName,backendLength):std::wstring_view{};
  const bool useVfx=!ownedQaMode&&srBackend==L"nvidia-vsr";
  const bool useDlssSr=ownedQaMode||srBackend==L"dlss";
  if(!fgEnabled&&(!useDlssSr||!targetShortEdge))throw std::runtime_error("DLSS host without FG requires DLSS SR");
  if(targetShortEdge&&!srBackend.empty()&&!useVfx&&!useDlssSr&&srBackend!=L"fsr1")throw std::runtime_error("invalid super resolution backend");
  if(ownedQaMode){
#ifdef MODAVD_HOST_OWNED_QA_FRAME_INPUT
      if(w!=320||h!=180||multiplier!=1||targetShortEdge!=360)throw std::runtime_error("owned QA fixture dimensions rejected");
      W=640;H=360;
#else
      throw std::runtime_error("owned QA frame input not built");
#endif
  }else if(useDlssSr){
      if(targetShortEdge!=0&&targetShortEdge!=1080&&targetShortEdge!=1440&&targetShortEdge!=2160)throw std::runtime_error("invalid DLSS SR target");
      const auto shortEdge=(std::min)(w,h);
      if(targetShortEdge>shortEdge){
#ifdef MODAVD_HOST_DLSS_SR
          const auto scale=[&](unsigned n){return (uint64_t(n)*targetShortEdge+shortEdge/2)/shortEdge;};
          const auto width=scale(w),height=scale(h);
          if(width>D3D12_REQ_TEXTURE2D_U_OR_V_DIMENSION||height>D3D12_REQ_TEXTURE2D_U_OR_V_DIMENSION)throw std::runtime_error("DLSS SR target exceeds GPU extent");
          W=unsigned(width);H=unsigned(height);
#else
          throw std::runtime_error("official DLSS SR not built");
#endif
      }
  }else if(useVfx){
      if(targetShortEdge!=0&&targetShortEdge!=1080&&targetShortEdge!=1440&&targetShortEdge!=2160)throw std::runtime_error("invalid NVIDIA Maxine VSR target");
      const auto shortEdge=(std::min)(w,h);
      if(targetShortEdge>shortEdge){
#ifdef MODAVD_HOST_NVIDIA_VFX_SR
          const auto scale=[&](unsigned n){return (uint64_t(n)*targetShortEdge+shortEdge/2)/shortEdge;};
          const auto width=scale(w),height=scale(h);
          if(width>D3D12_REQ_TEXTURE2D_U_OR_V_DIMENSION||height>D3D12_REQ_TEXTURE2D_U_OR_V_DIMENSION)throw std::runtime_error("NVIDIA VSR target exceeds GPU extent");
          W=unsigned(width);H=unsigned(height);
#else
          throw std::runtime_error("NVIDIA Maxine VSR not built");
#endif
      }
  }else{
#ifdef MODAVD_HOST_SUPER_RESOLUTION
      auto extent=hostSpatialExtent(w,h,targetShortEdge);W=extent.width;H=extent.height;
#else
      if(targetShortEdge)throw std::runtime_error("FSR1 super resolution not built");
#endif
  }
  if(!std::filesystem::path(dir).is_absolute())throw std::runtime_error("DLSS SDK path must be absolute");
  if(fgEnabled&&!verifyDlssRuntime(dir))throw std::runtime_error("NVIDIA FG runtime signature rejected");
  const wchar_t* paths[]={dir.c_str()};std::vector<sl::Feature> features;
  if(fgEnabled){features={sl::kFeatureDLSS_G,sl::kFeatureReflex,sl::kFeaturePCL};}
  if(useDlssSr){
#ifdef MODAVD_HOST_DLSS_SR
      if(!verifyDlssSrRuntime(dir))throw std::runtime_error("NVIDIA DLSS SR runtime signature rejected");
      features.push_back(sl::kFeatureDLSS);
#else
      throw std::runtime_error("official DLSS SR not built");
#endif
  }
  sl::Preferences p{};p.renderAPI=sl::RenderAPI::eD3D12;p.engine=sl::EngineType::eCustom;p.engineVersion="ModAVD host QA 0.56.0";p.projectId="7d2c53b0-998e-4eb5-a65c-58d9ec641824";
  p.flags=sl::PreferenceFlags::eUseManualHooking|sl::PreferenceFlags::eDisableCLStateTracking|sl::PreferenceFlags::eUseDXGIFactoryProxy|sl::PreferenceFlags::eUseFrameBasedResourceTagging;
  p.featuresToLoad=features.data();p.numFeaturesToLoad=uint32_t(features.size());p.pathsToPlugins=paths;p.numPathsToPlugins=1;p.pathToLogsAndData=nullptr;p.logMessageCallback=logMsg;
  ck(slInit(p),"SL init");active=true;
  hr(CreateDXGIFactory2(0,IID_PPV_ARGS(&factory)),"factory");ComPtr<IDXGIAdapter1> a;
  for(UINT i=0;;i++){ComPtr<IDXGIAdapter1> candidate;if(factory->EnumAdapters1(i,&candidate)==DXGI_ERROR_NOT_FOUND)break;DXGI_ADAPTER_DESC1 d{};candidate->GetDesc1(&d);
  if(d.VendorId!=0x10de||d.Flags&DXGI_ADAPTER_FLAG_SOFTWARE)continue;sl::AdapterInfo ai{};ai.deviceLUID=(uint8_t*)&d.AdapterLuid;ai.deviceLUIDSizeInBytes=sizeof(LUID);if((!fgEnabled||slIsFeatureSupported(sl::kFeatureDLSS_G,ai)==sl::Result::eOk)&&(!useDlssSr||slIsFeatureSupported(sl::kFeatureDLSS,ai)==sl::Result::eOk)){a=candidate;break;}}
  if(!a)throw std::runtime_error("no compatible GPU");
  auto d3d=LoadLibraryExW(L"d3d12.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);auto create=reinterpret_cast<decltype(&D3D12CreateDevice)>(GetProcAddress(d3d,"D3D12CreateDevice"));
  if(!create)throw std::runtime_error("D3D12 missing");hr(create(a.Get(),D3D_FEATURE_LEVEL_12_0,IID_PPV_ARGS(&dev)),"device");
  ck(slSetD3DDevice(dev.Get()),"set native device");upgrade(dev);upgrade(factory);
  if(fgEnabled){feature(sl::kFeatureDLSS_G,"slDLSSGGetState",getState);feature(sl::kFeatureDLSS_G,"slDLSSGSetOptions",setOptions);feature(sl::kFeatureReflex,"slReflexSetOptions",setReflex);feature(sl::kFeatureReflex,"slReflexSleep",sleepReflex);feature(sl::kFeaturePCL,"slPCLSetMarker",markPCL);}
  D3D12_COMMAND_QUEUE_DESC q{};q.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;hr(dev->CreateCommandQueue(&q,IID_PPV_ARGS(&queue)),"queue");
  hr(dev->CreateCommandAllocator(q.Type,IID_PPV_ARGS(&alloc)),"allocator");
  hr(dev->CreateCommandList(0,q.Type,alloc.Get(),nullptr,IID_PPV_ARGS(&list)),"list");hr(list->Close(),"initial close");
  hr(dev->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)),"fence");event=CreateEventW(nullptr,FALSE,FALSE,nullptr);if(!event)throw std::runtime_error("fence event unavailable");
  BOOL allow=FALSE;if(SUCCEEDED(factory->CheckFeatureSupport(DXGI_FEATURE_PRESENT_ALLOW_TEARING,&allow,sizeof(allow))))tearing=allow;
  DXGI_SWAP_CHAIN_DESC1 sc{};sc.Width=W;sc.Height=H;sc.Format=DXGI_FORMAT_R8G8B8A8_UNORM;sc.SampleDesc.Count=1;sc.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;sc.BufferCount=3;sc.SwapEffect=DXGI_SWAP_EFFECT_FLIP_DISCARD;sc.Scaling=DXGI_SCALING_STRETCH;sc.AlphaMode=DXGI_ALPHA_MODE_IGNORE;sc.Flags=tearing?DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING:0;
  ComPtr<IDXGISwapChain1> temp;hr(factory->CreateSwapChainForHwnd(queue.Get(),wnd,&sc,nullptr,nullptr,&temp),"proxy swapchain");hr(temp.As(&swap),"swapchain3");temp.Reset();
  if(fgEnabled){
  sl::ReflexOptions reflex{};reflex.mode=sl::ReflexMode::eLowLatency;ck(setReflex(reflex),"reflex");
  sl::DLSSGState state{};ck(getState(viewport,state,nullptr),"DLSS state");
  fprintf(stderr,"HOST_DLSS maxMultiplier=%u requested=%u dynamic=%d\n",state.numFramesToGenerateMax+1,multiplier,int(state.bIsDynamicMFGSupported));
  if(gen>state.numFramesToGenerateMax)throw std::runtime_error("unsupported multiplier");
  sl::DLSSGOptions options{};options.mode=gen?sl::DLSSGMode::eOn:sl::DLSSGMode::eOff;options.numFramesToGenerate=gen?gen:1;
  ck(setOptions(viewport,options),"DLSS options");
  depth=texture(DXGI_FORMAT_R32_FLOAT);ui=texture(DXGI_FORMAT_R8_UNORM);
#ifdef MODAVD_HOST_VIDEO_MOTION
  wchar_t motionQaOptIn[2]{};
  const bool enableExperimentalMotion=GetEnvironmentVariableW(L"MODAVD_HOST_FRAME_GENERATION_EXPERIMENTAL_VIDEO_MOTION",motionQaOptIn,DWORD(std::size(motionQaOptIn)))==1&&motionQaOptIn[0]==L'1';
  if(!enableExperimentalMotion){
    fprintf(stderr,"HOST_DLSS motion=static_host_plane reason=experimental host motion not enabled (quality validation pending)\n");
  }else try {
    // Use the same native device and direct queue as the proxy presenter,
    // not a second adapter or an unrecognized video command-list proxy.
    ComPtr<ID3D12Device> nativeDevice;ComPtr<ID3D12CommandQueue> nativeQueue;
    ck(slGetNativeInterface(dev.Get(),reinterpret_cast<void**>(nativeDevice.GetAddressOf())),"native motion device");
    ck(slGetNativeInterface(queue.Get(),reinterpret_cast<void**>(nativeQueue.GetAddressOf())),"native motion queue");
    auto candidate=std::make_unique<modavd::HostVideoMotion>();
    // With cameraMotionIncluded=true the SDK does not require use of its
    // invalid-float sentinel. Use a neutral zero fallback for low confidence;
    // official DLSS-G ASCD remains enabled with an orthonormal host plane.
    candidate->open(nativeDevice.Get(),nativeQueue.Get(),inW,inH,W,H,modavd::HostVideoMotion::InvalidVector::Zero);
    estimatedMotion=std::move(candidate);
    fprintf(stderr,"HOST_DLSS motion=hardware_host_estimate source=%ux%u target=%ux%u (not game vectors)\n",inW,inH,W,H);
  } catch(const std::exception& e) {
    fprintf(stderr,"HOST_DLSS motion=static_host_plane reason=%s\n",e.what());
  }
#else
  fprintf(stderr,"HOST_DLSS motion=static_host_plane reason=motion module not built\n");
#endif
  // Static vectors exist only when the optional hardware path was not opened.
#ifdef MODAVD_HOST_VIDEO_MOTION
  if(!estimatedMotion)
#endif
    motion=texture(DXGI_FORMAT_R32G32_FLOAT);
  std::vector<float> z(size_t(W)*H,.5f); // Host display plane, not guest geometry.
  std::vector<uint8_t> alpha(size_t(W)*H,0);
  begin(alloc.Get());upload(depth,z.data(),W*4);
  if(motion.image){std::vector<float> mv(size_t(W)*H*2,0.f);upload(motion,mv.data(),W*8);}
  upload(ui,alpha.data(),W);execute();sync();
  // These inputs are immutable for the lifetime of this context. Their
  // initialization-only upload buffers can be released after the fence.
  depth.upload.Reset();motion.upload.Reset();ui.upload.Reset();
  }
  const bool upscale=W!=inW||H!=inH;
  if(ownedQaMode){
#ifdef MODAVD_HOST_OWNED_QA_FRAME_INPUT
      ownedQaSr=std::make_unique<qa::HostOwnedQaDlssSr>();ownedQaSr->open(dev.Get(),queue.Get());
#else
      throw std::runtime_error("owned QA frame input not built");
#endif
  }else if(upscale){
      if(useDlssSr){
#ifdef MODAVD_HOST_DLSS_SR
          dlssSr=std::make_unique<HostDlssSrPass>();dlssSr->open(dev.Get(),inW,inH,W,H);
#else
          throw std::runtime_error("official DLSS SR not built");
#endif
      }else if(useVfx){
#ifdef MODAVD_HOST_NVIDIA_VFX_SR
          const auto count=GetEnvironmentVariableW(L"MODAVD_HOST_NVIDIA_VFX_SDK_DIR",nullptr,0);
          if(!count)throw std::runtime_error("NVIDIA Maxine VSR SDK not installed");
          std::wstring sdkDir(count,L'\0');if(GetEnvironmentVariableW(L"MODAVD_HOST_NVIDIA_VFX_SDK_DIR",sdkDir.data(),count)!=count-1)throw std::runtime_error("NVIDIA Maxine VSR directory changed");
          sdkDir.resize(count-1);
          nvidiaVsr=std::make_unique<HostNvidiaVfxSRPass>();nvidiaVsr->open(dev.Get(),queue.Get(),sdkDir,inW,inH,W,H);
#else
          throw std::runtime_error("NVIDIA Maxine VSR not built");
#endif
      }else{
#ifdef MODAVD_HOST_SUPER_RESOLUTION
          spatial=std::make_unique<HostFsr1SpatialPass>();spatial->open(dev.Get(),inW,inH,W,H);
          fprintf(stderr,"HOST_SR backend=AMD_FSR1 %ux%u -> %ux%u\n",inW,inH,W,H);
#else
          throw std::runtime_error("FSR1 super resolution not built");
#endif
      }
  }
  for(unsigned index=0;index<slots.size();++index){
   auto& slot=slots[index];
   hr(dev->CreateCommandAllocator(q.Type,IID_PPV_ARGS(&slot.allocator)),"frame allocator");
#ifdef MODAVD_HOST_NVIDIA_VFX_SR
   if(nvidiaVsr)hr(dev->CreateCommandAllocator(q.Type,IID_PPV_ARGS(&slot.postSrAllocator)),"post-VSR allocator");
#endif
   // When SR is active only the low-resolution image needs CPU upload.
   slot.color=texture(DXGI_FORMAT_R8G8B8A8_UNORM,W,H,!upscale,useDlssSr&&upscale);
   if(ownedQaMode)continue; // shared QA input, no CPU-upload buffers
   if(upscale)slot.nativeColor=texture(DXGI_FORMAT_R8G8B8A8_UNORM,inW,inH);
#ifdef MODAVD_HOST_DLSS_SR
   if(dlssSr)dlssSr->bind(index,slot.nativeColor.image.Get());
#endif
   auto& input=slot.nativeColor.upload?slot.nativeColor:slot.color;
   D3D12_RANGE noRead{0,0};hr(input.upload->Map(0,&noRead,reinterpret_cast<void**>(&slot.mapped)),"persistent color slot");
  }
  timings=Timings{};

 }
#ifdef MODAVD_HOST_OWNED_QA_FRAME_INPUT
 void ownedQaFrame(qa::OwnedQaFrame&& f){
  if(!ownedQaMode||!ownedQaSr||!qa::validateOwnedQaFrameInfo(f.info))throw std::runtime_error("no authorized owned QA input session");
  if(!presentOwner)presentOwner=GetCurrentThreadId();if(presentOwner!=GetCurrentThreadId())throw std::runtime_error("QA presentation thread changed");
  const auto id=f.info.frameId;const auto index=f.info.slot;const auto rectX=f.info.knownRectX;auto& slot=slots[index];waitSlot(slot);
  uint32_t frame=uint32_t(id);sl::FrameToken* token{};ck(slGetNewFrameToken(token,&frame),"QA frame token");
  ComPtr<ID3D12Resource> back;hr(swap->GetBuffer(swap->GetCurrentBackBufferIndex(),IID_PPV_ARGS(&back)),"QA backbuffer");
  begin(slot.allocator.Get());
  try{ownedQaSr->record(list.Get(),*token,std::move(f),slot.color.image.Get());}
  catch(...){(void)list->Close();throw;} // rejected QA lease: never execute/signal retirement
  barrier(slot.color.image.Get(),readState,D3D12_RESOURCE_STATE_COPY_SOURCE);
  barrier(back.Get(),D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_COPY_DEST);list->CopyResource(back.Get(),slot.color.image.Get());
  barrier(back.Get(),D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATE_PRESENT);barrier(slot.color.image.Get(),D3D12_RESOURCE_STATE_COPY_SOURCE,readState);
  execute();ownedQaSr->submitted(index,id);slot.clientValue=++fenceId;hr(queue->Signal(fence.Get(),slot.clientValue),"QA consumer slot");
  hr(swap->Present(tearing?0:1,tearing?DXGI_PRESENT_ALLOW_TEARING:0),"QA native Present");
  // Bounded QA-only completion proof (no production stall).
  waitFence(fence.Get(),slot.clientValue);qaLastSlot=index;qaLastId=id;qaRectX=unsigned(rectX);
  fprintf(stderr,"HOST_OWNED_QA_PRESENT status=gpu_evaluate_complete frame=%llu output=640x360\n",(unsigned long long)id);
 }
 qa::OwnedQaOutputReceipt ownedQaReceipt(){
  if(!ownedQaMode||!qaLastId)throw std::runtime_error("no owned QA output receipt");
  auto& slot=slots[qaLastSlot];waitSlot(slot);
  const auto desc=slot.color.image->GetDesc();D3D12_PLACED_SUBRESOURCE_FOOTPRINT fp{};uint64_t bytes{};
  dev->GetCopyableFootprints(&desc,0,1,0,&fp,nullptr,nullptr,&bytes);
  D3D12_HEAP_PROPERTIES hp{};hp.Type=D3D12_HEAP_TYPE_READBACK;hp.CreationNodeMask=hp.VisibleNodeMask=1;
  D3D12_RESOURCE_DESC b{};b.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;b.Width=bytes;b.Height=1;b.DepthOrArraySize=1;b.MipLevels=1;b.SampleDesc.Count=1;b.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
  ComPtr<ID3D12Resource> readback;hr(dev->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&b,D3D12_RESOURCE_STATE_COPY_DEST,nullptr,IID_PPV_ARGS(&readback)),"QA receipt buffer");
  begin(slot.allocator.Get());barrier(slot.color.image.Get(),readState,D3D12_RESOURCE_STATE_COPY_SOURCE);
  D3D12_TEXTURE_COPY_LOCATION src{},dst{};src.pResource=slot.color.image.Get();src.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;dst.pResource=readback.Get();dst.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;dst.PlacedFootprint=fp;
  list->CopyTextureRegion(&dst,0,0,0,&src,nullptr);barrier(slot.color.image.Get(),D3D12_RESOURCE_STATE_COPY_SOURCE,readState);execute();sync();
  void* mem{};D3D12_RANGE range{0,size_t(bytes)};hr(readback->Map(0,&range,&mem),"QA receipt map");
  qa::OwnedQaOutputReceipt result{};result.frameId=qaLastId;result.width=W;result.height=H;result.rgbHash=14695981039346656037ull;
  auto pixel=[&](unsigned x,unsigned y){uint32_t v=0;std::memcpy(&v,static_cast<const uint8_t*>(mem)+size_t(y)*fp.Footprint.RowPitch+size_t(x)*4,4);return v&0xffffffu;};
  for(unsigned y=0;y<H;y++)for(unsigned x=0;x<W;x++){result.rgbHash^=pixel(x,y);result.rgbHash*=1099511628211ull;}
  result.foreground=pixel((qaRectX+20)*2,120);result.background=pixel(20,20);
  D3D12_RANGE none{};readback->Unmap(0,&none);return result;
 }
#endif
 sl::DLSSGState frame(const uint8_t* pixels,size_t stride,bool reset,bool rgb888){
  if(ownedQaMode)throw std::runtime_error("owned QA session requires authorized shared frame input");
  if(!pixels||stride<size_t(inW)*(rgb888?3:4))throw std::runtime_error("invalid host frame");uint32_t i=frameId++;
  if(!presentOwner)presentOwner=GetCurrentThreadId();
  if(presentOwner!=GetCurrentThreadId())throw std::runtime_error("DLSS present thread changed");
  auto& slot=slots[i%slots.size()];
  auto ms=[](Clock::time_point a,Clock::time_point b){return std::chrono::duration<double,std::milli>(b-a).count();};
  const auto started=Clock::now();
  waitSlot(slot);
  const auto slotReady=Clock::now();
  sl::FrameToken* token{};ck(slGetNewFrameToken(token,&i),"frame token");
  if(fgEnabled)ck(sleepReflex(*token),"reflex sleep");const auto reflexEnd=Clock::now();
  if(fgEnabled)ck(markPCL(sl::PCLMarker::eSimulationStart,*token),"sim start");
  sl::Constants c{};auto ident=[](){sl::float4x4 m{};for(unsigned j=0;j<4;j++)m[j]=sl::float4(j==0,j==1,j==2,j==3);return m;};
  c.cameraViewToClip=c.clipToCameraView=c.clipToLensClip=c.clipToPrevClip=c.prevClipToClip=ident();
  c.jitterOffset={0,0};c.mvecScale={1.f/W,1.f/H};c.cameraPinholeOffset={0,0};c.cameraPos={0,0,0};c.cameraUp={0,1,0};c.cameraRight={1,0,0};c.cameraFwd={0,0,1};c.cameraNear=.1f;c.cameraFar=100.f;c.cameraFOV=1.0472f;c.cameraAspectRatio=float(W)/H;c.motionVectorsInvalidValue=sl::INVALID_FLOAT;c.depthInverted=sl::eFalse;c.cameraMotionIncluded=sl::eTrue;c.motionVectors3D=sl::eFalse;c.reset=(i==0||reset)?sl::eTrue:sl::eFalse;c.orthographicProjection=sl::eTrue;
  // Constants are submitted after motion estimation so scene resets can be reflected.
  if(fgEnabled){ck(markPCL(sl::PCLMarker::eSimulationEnd,*token),"sim end");ck(markPCL(sl::PCLMarker::eRenderSubmitStart,*token),"render start");}
  ComPtr<ID3D12Resource> back;hr(swap->GetBuffer(swap->GetCurrentBackBufferIndex(),IID_PPV_ARGS(&back)),"proxy back buffer");
  begin(slot.allocator.Get());
  auto& color=slot.color;
  auto& input=slot.nativeColor.upload?slot.nativeColor:color;
  const auto copyStart=Clock::now();
  copyHostFrameToRgba(slot.mapped+input.fp.Offset,input.fp.Footprint.RowPitch,pixels,stride,inW,inH,rgb888);
  const auto copyEnd=Clock::now();
  barrier(input.image.Get(),readState,D3D12_RESOURCE_STATE_COPY_DEST);
  D3D12_TEXTURE_COPY_LOCATION uploadSrc{};uploadSrc.pResource=input.upload.Get();uploadSrc.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;uploadSrc.PlacedFootprint=input.fp;
  D3D12_TEXTURE_COPY_LOCATION uploadDst{};uploadDst.pResource=input.image.Get();uploadDst.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
  list->CopyTextureRegion(&uploadDst,0,0,0,&uploadSrc,nullptr);
    barrier(input.image.Get(),D3D12_RESOURCE_STATE_COPY_DEST,readState);
  ID3D12Resource* frameMotion=motion.image.Get();
#ifdef MODAVD_HOST_VIDEO_MOTION
  if(estimatedMotion){
    // Submit the upload first. The module records private lists on the same
    // native graphics queue, asynchronously bridges the video queue, and
    // returns a slot-owned DX12 texture ready in readState by queue ordering.
    // Reset only the command list here, not the allocator (upload in flight).
    execute();
    try{
      ComPtr<ID3D12Resource> nativeInput;
      ck(slGetNativeInterface(input.image.Get(),reinterpret_cast<void**>(nativeInput.GetAddressOf())),"native motion input");
      const auto estimate=estimatedMotion->update(nativeInput.Get(),unsigned(i%slots.size()),i==0||reset);
      frameMotion=estimate.motion;
      if(estimate.sdkReset)c.reset=sl::eTrue;
    }catch(const std::exception& e){
      fprintf(stderr,"HOST_DLSS hardware motion failed: %s; stop this presenter\n",e.what());throw;
    }
    hr(list->Reset(slot.allocator.Get(),nullptr),"reset post-motion list");
  }
#endif
  if(fgEnabled){if(!frameMotion)throw std::runtime_error("motion texture unavailable");
  ck(slSetConstants(c,*token,viewport),"constants");}
#ifdef MODAVD_HOST_DLSS_SR
  if(dlssSr){
    // Raw frame is already resident in the CPU upload path. A bounded grid
    // observes broad content changes without reading any additional GPU data.
    const auto scene=srScene.observe(pixels,stride,inW,inH,rgb888);
    dlssSr->record(list.Get(),*token,unsigned(i%slots.size()),color.image.Get(),i,i==0||reset||scene.reset,true);
  }
#endif
#ifdef MODAVD_HOST_NVIDIA_VFX_SR
  if(nvidiaVsr){
      nvidiaVsr->recordInput(list.Get(),input.image.Get(),readState);
      execute();nvidiaVsr->dispatch();
      begin(slot.postSrAllocator.Get());
      nvidiaVsr->recordOutput(list.Get(),color.image.Get(),readState);
  }
#endif
#ifdef MODAVD_HOST_SUPER_RESOLUTION
  if(spatial)spatial->record(list.Get(),input.image.Get(),readState,color.image.Get(),readState);
#endif
  barrier(color.image.Get(),readState,D3D12_RESOURCE_STATE_COPY_SOURCE);
  barrier(back.Get(),D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_COPY_DEST);list->CopyResource(back.Get(),color.image.Get());barrier(back.Get(),D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATE_PRESENT);barrier(color.image.Get(),D3D12_RESOURCE_STATE_COPY_SOURCE,readState);
  if(fgEnabled){sl::Resource rd(sl::ResourceType::eTex2d,depth.image.Get(),readState),rm(sl::ResourceType::eTex2d,frameMotion,readState),rc(sl::ResourceType::eTex2d,color.image.Get(),readState),ru(sl::ResourceType::eTex2d,ui.image.Get(),readState);
  sl::Extent full{0,0,W,H};auto life=sl::ResourceLifecycle::eValidUntilPresent;
  sl::ResourceTag tags[]={{nullptr,sl::kBufferTypeBackbuffer,life,&full},{&rd,sl::kBufferTypeDepth,life,&full},{&rm,sl::kBufferTypeMotionVectors,life,&full},{&rc,sl::kBufferTypeHUDLessColor,life,&full},{&ru,sl::kBufferTypeUIAlpha,life,&full}};
  ck(slSetTagForFrame(*token,viewport,tags,5,list.Get()),"tag host plane");}execute();
  // This fence covers the slot's upload read and allocator use. Signal before
  // proxy Present instead of draining all queued generated frames on the CPU.
  slot.clientValue=++fenceId;
  hr(queue->Signal(fence.Get(),slot.clientValue),"signal frame slot");
  if(fgEnabled){ck(markPCL(sl::PCLMarker::eRenderSubmitEnd,*token),"render end");ck(markPCL(sl::PCLMarker::ePresentStart,*token),"present start");}
  const auto presentStart=Clock::now();
  slot.inputsUnknown=fgEnabled;slot.presentSucceeded=false;
  auto result=swap->Present(tearing?0:1,tearing?DXGI_PRESENT_ALLOW_TEARING:0);hr(result,"proxy present");slot.presentSucceeded=true;
  const auto presentEnd=Clock::now();
  if(fgEnabled)ck(markPCL(sl::PCLMarker::ePresentEnd,*token),"present end");
  // GetState is not thread safe: call it once on the Present owner thread,
  // with null options (no expensive VRAM query). Only its output is counted.
  sl::DLSSGState state{};
  if(fgEnabled){ck(getState(viewport,state,nullptr),"DLSS present state");rememberInputs(slot,state);}
  else{state.numFramesActuallyPresented=1;state.status=sl::DLSSGStatus::eOk;} // exactly one successful native Present, no generated frames
#ifdef MODAVD_HOST_DLSS_SR
  if(dlssSr&&!srReported){
      // Prove the initial SDK evaluation completed on the GPU before announcing
      // success. Subsequent frames remain asynchronously queued.
      waitFence(fence.Get(),slot.clientValue);srReported=true;
      fprintf(stderr,"HOST_SR backend=NVIDIA_DLSS_SR status=gpu_evaluate_complete raw=%ux%u output=%ux%u fg=%s\n",inW,inH,W,H,fgEnabled?"DLSS":"off");
  }
#endif
  const auto finished=Clock::now();
  timings.add(ms(started,slotReady),ms(slotReady,reflexEnd),ms(copyStart,copyEnd),
              ms(reflexEnd,copyStart)+ms(copyEnd,presentStart),ms(presentStart,presentEnd),
              ms(presentEnd,finished),ms(started,finished),state.numFramesActuallyPresented);
  return state;
 }
};

namespace modavd {
DlssHostPresenter::DlssHostPresenter()=default;
DlssHostPresenter::~DlssHostPresenter(){if(impl&&!impl->shutdown())(void)impl.release();}
void DlssHostPresenter::open(HWND hwnd,unsigned w,unsigned h,const std::wstring& dir,unsigned multiplier,unsigned targetShortEdge){
    if(impl){if(!impl->shutdown())throw std::runtime_error("previous DLSS session could not retire");impl.reset();}
    impl=std::make_unique<Impl>();
    try {impl->init(hwnd,w,h,dir,multiplier,targetShortEdge);}
    catch(...){if(!impl->shutdown())(void)impl.release();else impl.reset();throw;}
}
#ifdef MODAVD_HOST_OWNED_QA_FRAME_INPUT
void DlssHostPresenter::openOwnedQa(HWND hwnd,const std::wstring& dir){
    impl=std::make_unique<Impl>();
    try{impl->init(hwnd,320,180,dir,1,360,true);}
    catch(...){if(!impl->shutdown())(void)impl.release();else impl.reset();throw;}
}
DlssHostPresenter::Result DlssHostPresenter::presentOwnedQaFrame(qa::OwnedQaFrame&& frame){
    if(!impl)throw std::runtime_error("owned QA presenter not open");
    impl->ownedQaFrame(std::move(frame));return {1,0};
}
qa::OwnedQaOutputReceipt DlssHostPresenter::ownedQaReadbackReceipt(){
    if(!impl)throw std::runtime_error("owned QA presenter not open");return impl->ownedQaReceipt();
}
#endif
DlssHostPresenter::Result DlssHostPresenter::present(const uint8_t* pixels,size_t stride,bool reset,bool rgb888){
    if(!impl)throw std::runtime_error("DLSS not open");
    auto state=impl->frame(pixels,stride,reset,rgb888);
    return {state.numFramesActuallyPresented,uint32_t(state.status)};
}
}
namespace modavd {
// Read-only, short-lived hardware query; no swapchain, no emulator and no UI.
HostFgCapabilities queryDlssCapabilities(){
    // Capability queries are also Streamline sessions. Do not unload a live presenter.
    if(contextInUse.exchange(true))return {};
    bool supported=false,dynamic=false,initialized=false;
    unsigned maxMultiplier=0;
    char luid[32]{};
    std::string adapterName;
    ComPtr<ID3D12Device> nativeDevice;
    try{
        wchar_t exe[32768]{};DWORD n=GetModuleFileNameW(nullptr,exe,DWORD(std::size(exe)));
        if(!n||n>=std::size(exe))throw std::runtime_error("module path unavailable");
        auto dir=(std::filesystem::path(exe).parent_path()/L"dlss").wstring();
        if(!verifyDlssRuntime(dir))throw std::runtime_error("NVIDIA runtime signature rejected");
        const wchar_t* paths[]={dir.c_str()};sl::Feature features[]={sl::kFeatureDLSS_G,sl::kFeatureReflex,sl::kFeaturePCL};
        sl::Preferences p{};p.renderAPI=sl::RenderAPI::eD3D12;p.engine=sl::EngineType::eCustom;
        p.engineVersion="ModAVD host 0.56.0";p.projectId="7d2c53b0-998e-4eb5-a65c-58d9ec641824";
        p.flags=sl::PreferenceFlags::eUseManualHooking|sl::PreferenceFlags::eDisableCLStateTracking|sl::PreferenceFlags::eUseDXGIFactoryProxy|sl::PreferenceFlags::eUseFrameBasedResourceTagging;
        p.featuresToLoad=features;p.numFeaturesToLoad=3;p.pathsToPlugins=paths;p.numPathsToPlugins=1;p.logMessageCallback=logMsg;
        ck(slInit(p),"SL init");initialized=true;
        ComPtr<IDXGIFactory6> factory;hr(CreateDXGIFactory2(0,IID_PPV_ARGS(&factory)),"DXGI factory");
        ComPtr<IDXGIAdapter1> adapter;DXGI_ADAPTER_DESC1 chosen{};
        for(UINT i=0;;i++){
            ComPtr<IDXGIAdapter1> a;auto h=factory->EnumAdapters1(i,&a);if(h==DXGI_ERROR_NOT_FOUND)break;hr(h,"adapter enumeration");
            DXGI_ADAPTER_DESC1 d{};hr(a->GetDesc1(&d),"adapter description");
            if(d.VendorId!=0x10de||d.Flags&DXGI_ADAPTER_FLAG_SOFTWARE)continue;
            sl::AdapterInfo info{};info.deviceLUID=reinterpret_cast<uint8_t*>(&d.AdapterLuid);info.deviceLUIDSizeInBytes=sizeof(LUID);
            if(slIsFeatureSupported(sl::kFeatureDLSS_G,info)==sl::Result::eOk){adapter=a;chosen=d;break;}
        }
        if(!adapter)throw std::runtime_error("no supported NVIDIA adapter");
        auto d3d=LoadLibraryExW(L"d3d12.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
        auto create=d3d?reinterpret_cast<decltype(&D3D12CreateDevice)>(GetProcAddress(d3d,"D3D12CreateDevice")):nullptr;
        if(!create)throw std::runtime_error("D3D12 unavailable");
        hr(create(adapter.Get(),D3D_FEATURE_LEVEL_12_0,IID_PPV_ARGS(&nativeDevice)),"D3D12 device");
        ck(slSetD3DDevice(nativeDevice.Get()),"set device");
        void* ptr{};ck(slGetFeatureFunction(sl::kFeatureDLSS_G,"slDLSSGGetState",ptr),"query function");
        if(!ptr)throw std::runtime_error("missing DLSS capability function");
        auto get=reinterpret_cast<PFun_slDLSSGGetState*>(ptr);sl::ViewportHandle viewport(0);sl::DLSSGState state{};
        ck(get(viewport,state,nullptr),"DLSS capability");
        if(!state.numFramesToGenerateMax||state.status!=sl::DLSSGStatus::eOk)throw std::runtime_error("DLSS capability unavailable");
        maxMultiplier=(std::min)(6u,state.numFramesToGenerateMax+1);dynamic=state.bIsDynamicMFGSupported==sl::eTrue;
        snprintf(luid,sizeof(luid),"%08x:%08x",unsigned(chosen.AdapterLuid.HighPart),unsigned(chosen.AdapterLuid.LowPart));
        char name[512]{};WideCharToMultiByte(CP_UTF8,0,chosen.Description,-1,name,sizeof(name),nullptr,nullptr);
        adapterName=name;
        supported=true;
    }catch(const std::exception& e){fprintf(stderr,"HOST_DLSS capability unavailable: %s\n",e.what());}
    // Do not admit a new session if shutdown could not retire this one.
    if(!initialized||slShutdown()==sl::Result::eOk){nativeDevice.Reset();contextInUse.store(false);}
    else supported=false;
    if(!supported){maxMultiplier=0;dynamic=false;luid[0]=0;adapterName.clear();}
    return {supported,maxMultiplier,luid,adapterName,dynamic};
}
#ifdef MODAVD_HOST_DLSS_SR
HostFgCapabilities queryDlssSrCapabilities(){
    if(contextInUse.exchange(true))return {};
    bool supported=false,dynamic=false,initialized=false;
    unsigned maxMultiplier=0;
    char luid[32]{};
    std::string adapterName;
    ComPtr<ID3D12Device> nativeDevice;
    try{
        wchar_t exe[32768]{};DWORD n=GetModuleFileNameW(nullptr,exe,DWORD(std::size(exe)));
        if(!n||n>=std::size(exe))throw std::runtime_error("module path unavailable");
        auto dir=(std::filesystem::path(exe).parent_path()/L"dlss").wstring();
        if(!verifyDlssSrRuntime(dir))throw std::runtime_error("NVIDIA runtime signature rejected");
        const wchar_t* paths[]={dir.c_str()};sl::Feature features[]={sl::kFeatureDLSS};
        sl::Preferences p{};p.renderAPI=sl::RenderAPI::eD3D12;p.engine=sl::EngineType::eCustom;
        p.engineVersion="ModAVD host 0.56.0";p.projectId="7d2c53b0-998e-4eb5-a65c-58d9ec641824";
        p.flags=sl::PreferenceFlags::eUseManualHooking|sl::PreferenceFlags::eDisableCLStateTracking|sl::PreferenceFlags::eUseDXGIFactoryProxy|sl::PreferenceFlags::eUseFrameBasedResourceTagging;
        p.featuresToLoad=features;p.numFeaturesToLoad=1;p.pathsToPlugins=paths;p.numPathsToPlugins=1;p.logMessageCallback=logMsg;
        ck(slInit(p),"SL init");initialized=true;
        ComPtr<IDXGIFactory6> factory;hr(CreateDXGIFactory2(0,IID_PPV_ARGS(&factory)),"DXGI factory");
        ComPtr<IDXGIAdapter1> adapter;DXGI_ADAPTER_DESC1 chosen{};
        for(UINT i=0;;i++){
            ComPtr<IDXGIAdapter1> a;auto h=factory->EnumAdapters1(i,&a);if(h==DXGI_ERROR_NOT_FOUND)break;hr(h,"adapter enumeration");
            DXGI_ADAPTER_DESC1 d{};hr(a->GetDesc1(&d),"adapter description");
            if(d.VendorId!=0x10de||d.Flags&DXGI_ADAPTER_FLAG_SOFTWARE)continue;
            sl::AdapterInfo info{};info.deviceLUID=reinterpret_cast<uint8_t*>(&d.AdapterLuid);info.deviceLUIDSizeInBytes=sizeof(LUID);
            if(slIsFeatureSupported(sl::kFeatureDLSS,info)==sl::Result::eOk){adapter=a;chosen=d;break;}
        }
        if(!adapter)throw std::runtime_error("no supported NVIDIA adapter");
        auto d3d=LoadLibraryExW(L"d3d12.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
        auto create=d3d?reinterpret_cast<decltype(&D3D12CreateDevice)>(GetProcAddress(d3d,"D3D12CreateDevice")):nullptr;
        if(!create)throw std::runtime_error("D3D12 unavailable");
        hr(create(adapter.Get(),D3D_FEATURE_LEVEL_12_0,IID_PPV_ARGS(&nativeDevice)),"D3D12 device");
        ck(slSetD3DDevice(nativeDevice.Get()),"set device");
        void* ptr{};ck(slGetFeatureFunction(sl::kFeatureDLSS,"slDLSSGetOptimalSettings",ptr),"query SR function");
        if(!ptr)throw std::runtime_error("missing DLSS SR capability function");
        auto get=reinterpret_cast<PFun_slDLSSGetOptimalSettings*>(ptr);
        sl::DLSSOptions opts{};opts.mode=sl::DLSSMode::eMaxPerformance;opts.outputWidth=1280;opts.outputHeight=720;
        sl::DLSSOptimalSettings optimal{};ck(get(opts,optimal),"DLSS SR capability");
        if(!optimal.optimalRenderWidth||!optimal.optimalRenderHeight)throw std::runtime_error("DLSS SR capability unavailable");
        snprintf(luid,sizeof(luid),"%08x:%08x",unsigned(chosen.AdapterLuid.HighPart),unsigned(chosen.AdapterLuid.LowPart));
        char name[512]{};WideCharToMultiByte(CP_UTF8,0,chosen.Description,-1,name,sizeof(name),nullptr,nullptr);
        adapterName=name;
        supported=true;
    }catch(const std::exception& e){fprintf(stderr,"HOST_DLSS_SR capability unavailable: %s\n",e.what());}
    // Do not admit a new session if shutdown could not retire this one.
    if(!initialized||slShutdown()==sl::Result::eOk){nativeDevice.Reset();contextInUse.store(false);}
    else supported=false;
    if(!supported){maxMultiplier=0;dynamic=false;luid[0]=0;adapterName.clear();}
    return {supported,maxMultiplier,luid,adapterName,dynamic};
}
#else
HostFgCapabilities queryDlssSrCapabilities(){return {};}
#endif
}
