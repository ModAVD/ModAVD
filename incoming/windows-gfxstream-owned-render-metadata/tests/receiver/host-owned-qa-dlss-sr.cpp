// SPDX-License-Identifier: Apache-2.0
#include "host-owned-qa-dlss-sr.h"
#include "sl_dlss.h"
#include <wrl/client.h>
#include <d3dcompiler.h>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <stdexcept>
#include <algorithm>
using Microsoft::WRL::ComPtr;
namespace modavd::qa {
namespace {
constexpr auto R=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
constexpr auto U=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
constexpr auto C=D3D12_RESOURCE_STATE_COMMON;
constexpr DXGI_FORMAT formats[]={DXGI_FORMAT_R8G8B8A8_UNORM,DXGI_FORMAT_R32_FLOAT,DXGI_FORMAT_R32G32_FLOAT,DXGI_FORMAT_R8_UNORM,DXGI_FORMAT_R8_UNORM};
void hresult(HRESULT s,const char* why){if(FAILED(s))throw std::runtime_error(why);}
void result(sl::Result s,const char* why){if(s!=sl::Result::eOk){fprintf(stderr,"HOST_OWNED_QA %s SL=%d\n",why,int(s));throw std::runtime_error(why);}}
bool equal(LUID a,LUID b){return a.HighPart==b.HighPart&&a.LowPart==b.LowPart;}
void transition(ID3D12GraphicsCommandList* l,ID3D12Resource* r,D3D12_RESOURCE_STATES before,D3D12_RESOURCE_STATES after){
 D3D12_RESOURCE_BARRIER b{};b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;b.Transition={r,D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,before,after};l->ResourceBarrier(1,&b);
}
constexpr char shader[]=R"HLSL(
Texture2D<float2> motion : register(t0);
Texture2D<float> valid : register(t1);
Texture2D<float> hudAlpha : register(t2);
RWTexture2D<float2> validatedMotion : register(u0);
RWTexture2D<float> bias : register(u1);
RWTexture2D<float> exposure : register(u2);
cbuffer Params : register(b0){float exposureValue;uint reset;uint2 size;};
[numthreads(8,8,1)]
void Sanitise(uint3 id:SV_DispatchThreadID){
 if(any(id.xy>=size))return;
 const float2 m=motion.Load(int3(id.xy,0));
 const bool known=!reset&&valid.Load(int3(id.xy,0))>=0.5&&all(isfinite(m))&&all(abs(m)<=float2(size));
 const float invalid=asfloat(0x7f7fffff);
 validatedMotion[id.xy]=known?m:float2(invalid,invalid);
 // Unknown real vectors reject history instead of replacing with invented
 // zero motion. HUD alpha comes from the fixture's actual attachment.
 bias[id.xy]=known? saturate(hudAlpha.Load(int3(id.xy,0))):1.0;
 if(all(id.xy==0))exposure[uint2(0,0)]=exposureValue;
}
)HLSL";
}
bool validateOwnedQaFrameInfo(const OwnedQaFrameInfo& f)noexcept{
 // Single shared invariant at the private sender and consumer boundary.
 return validateOwnedQaSenderFrameInfo(f);
}
struct HostOwnedQaDlssSr::Impl {
 ComPtr<ID3D12Device> dev;ComPtr<ID3D12CommandQueue> queue;
 ComPtr<ID3D12RootSignature> root;ComPtr<ID3D12PipelineState> pso;ComPtr<ID3D12DescriptorHeap> heap;
 PFun_slDLSSGetOptimalSettings* optimal=nullptr;PFun_slDLSSSetOptions* options=nullptr;
 unsigned step{};uint64_t last{};bool configured=false;
 sl::ViewportHandle viewport{2};
 struct Slot {
  std::array<ComPtr<ID3D12Resource>,5> images;
  ComPtr<ID3D12Resource> motion,bias,exposure;
  ComPtr<ID3D12Fence> retired;
  uint64_t id=0,value=0;bool recorded=false,submitted=false;
 };
 std::array<Slot,2> slots;
 template<class T>void resolve(T*& dest,const char* name){void* p{};result(slGetFeatureFunction(sl::kFeatureDLSS,name,p),name);if(!p)throw std::runtime_error(name);dest=reinterpret_cast<T*>(p);}
 D3D12_CPU_DESCRIPTOR_HANDLE cpu(unsigned n){auto h=heap->GetCPUDescriptorHandleForHeapStart();h.ptr+=size_t(n)*step;return h;}
 D3D12_GPU_DESCRIPTOR_HANDLE gpu(unsigned n){auto h=heap->GetGPUDescriptorHandleForHeapStart();h.ptr+=uint64_t(n)*step;return h;}
 ComPtr<ID3D12Resource> tex(unsigned w,unsigned h,DXGI_FORMAT format){
  D3D12_RESOURCE_DESC d{};d.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;d.Width=w;d.Height=h;d.DepthOrArraySize=1;d.MipLevels=1;d.Format=format;d.SampleDesc.Count=1;d.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
  D3D12_HEAP_PROPERTIES hp{};hp.Type=D3D12_HEAP_TYPE_DEFAULT;hp.CreationNodeMask=hp.VisibleNodeMask=1;
  ComPtr<ID3D12Resource> r;hresult(dev->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&d,R,nullptr,IID_PPV_ARGS(&r)),"QA transient texture");return r;
 }
 void open(ID3D12Device* d,ID3D12CommandQueue* q){
  if(!d||!q||q->GetDesc().Type!=D3D12_COMMAND_LIST_TYPE_DIRECT||d->GetNodeCount()!=1)throw std::runtime_error("QA D3D12 device/queue");
  ComPtr<ID3D12Device> qDev;hresult(q->GetDevice(IID_PPV_ARGS(&qDev)),"QA queue device");
  if(!equal(d->GetAdapterLuid(),qDev->GetAdapterLuid()))throw std::runtime_error("QA queue/device adapter mismatch");
  dev=d;queue=q;resolve(optimal,"slDLSSGetOptimalSettings");resolve(options,"slDLSSSetOptions");
  sl::DLSSOptions o{};o.mode=sl::DLSSMode::eMaxPerformance;o.performancePreset=sl::DLSSPreset::ePresetM;
  o.outputWidth=640;o.outputHeight=360;o.colorBuffersHDR=sl::eFalse;o.useAutoExposure=sl::eFalse;o.preExposure=1;o.exposureScale=1;
  sl::DLSSOptimalSettings range{};result(optimal(o,range),"QA DLSS accepted render dimensions");
  if(range.optimalRenderWidth!=320||range.optimalRenderHeight!=180)throw std::runtime_error("QA DLSS exact input extent unsupported");
  result(options(viewport,o),"QA DLSS options");configured=true;
  D3D12_DESCRIPTOR_HEAP_DESC hd{};hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;hd.NumDescriptors=12;
  hresult(dev->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&heap)),"QA descriptors");step=dev->GetDescriptorHandleIncrementSize(hd.Type);
  for(unsigned i=0;i<2;i++){
   auto& slot=slots[i];slot.motion=tex(320,180,DXGI_FORMAT_R32G32_FLOAT);slot.bias=tex(320,180,DXGI_FORMAT_R32_FLOAT);slot.exposure=tex(1,1,DXGI_FORMAT_R32_FLOAT);
   ID3D12Resource* a[]={slot.motion.Get(),slot.bias.Get(),slot.exposure.Get()};
   for(unsigned j=0;j<3;j++){D3D12_UNORDERED_ACCESS_VIEW_DESC u{};u.Format=a[j]->GetDesc().Format;u.ViewDimension=D3D12_UAV_DIMENSION_TEXTURE2D;dev->CreateUnorderedAccessView(a[j],nullptr,&u,cpu(i*6+3+j));}
  }
  D3D12_DESCRIPTOR_RANGE ranges[2]{};ranges[0].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_SRV;ranges[0].NumDescriptors=3;
  ranges[1].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_UAV;ranges[1].NumDescriptors=3;ranges[1].OffsetInDescriptorsFromTableStart=3;
  D3D12_ROOT_PARAMETER p[2]{};p[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;p[0].DescriptorTable={2,ranges};p[0].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
  p[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;p[1].Constants={0,0,4};p[1].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
  D3D12_ROOT_SIGNATURE_DESC rd{};rd.NumParameters=2;rd.pParameters=p;
  HMODULE d3d=GetModuleHandleW(L"d3d12.dll"),compiler=LoadLibraryExW(L"d3dcompiler_47.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
  if(!d3d||!compiler)throw std::runtime_error("QA D3D compiler unavailable");
  auto serial=reinterpret_cast<decltype(&D3D12SerializeRootSignature)>(GetProcAddress(d3d,"D3D12SerializeRootSignature"));
  auto compile=reinterpret_cast<decltype(&D3DCompile)>(GetProcAddress(compiler,"D3DCompile"));
  if(!serial||!compile)throw std::runtime_error("QA compiler exports unavailable");
  ComPtr<ID3DBlob> sig,blob,err;hresult(serial(&rd,D3D_ROOT_SIGNATURE_VERSION_1,&sig,&err),"QA root descriptor");
  hresult(dev->CreateRootSignature(0,sig->GetBufferPointer(),sig->GetBufferSize(),IID_PPV_ARGS(&root)),"QA root");
  HRESULT hr=compile(shader,sizeof(shader)-1,"OwnedQaInputs",nullptr,nullptr,"Sanitise","cs_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&blob,&err);
  if(FAILED(hr)&&err)fprintf(stderr,"QA shader %s\n",static_cast<const char*>(err->GetBufferPointer()));
  hresult(hr,"QA shader compile");D3D12_COMPUTE_PIPELINE_STATE_DESC pd{};pd.pRootSignature=root.Get();pd.CS={blob->GetBufferPointer(),blob->GetBufferSize()};
  hresult(dev->CreateComputePipelineState(&pd,IID_PPV_ARGS(&pso)),"QA mask PSO");
 }
 template<class T>ComPtr<T> openHandle(HANDLE h){ComPtr<T> x;hresult(dev->OpenSharedHandle(h,IID_PPV_ARGS(&x)),"QA OpenSharedHandle rejected");if(!x)throw std::runtime_error("QA null shared object");return x;}
 void record(ID3D12GraphicsCommandList* l,const sl::FrameToken& token,OwnedQaFrame&& f,ID3D12Resource* output){
  const auto m=f.info;if(!l||!output||!validateOwnedQaFrameInfo(m)||m.frameId!=last+1||!equal(m.adapter,dev->GetAdapterLuid()))throw std::runtime_error("QA metadata/sequence/device rejected");
  auto& s=slots[m.slot];
  if(s.recorded&&(!s.submitted||!s.retired||s.retired->GetCompletedValue()==UINT64_MAX||s.retired->GetCompletedValue()<s.value))throw std::runtime_error("QA slot not retired");
  // Validate all transferred handles and distinct kernel object identities.
  std::array<HANDLE,7> hs{};for(unsigned i=0;i<5;i++){if(!f.images[i])throw std::runtime_error("QA missing texture handle");hs[i]=f.images[i].get();}
  if(!f.ready||!f.retired)throw std::runtime_error("QA missing fence handle");hs[5]=f.ready.get();hs[6]=f.retired.get();
  auto compare=reinterpret_cast<BOOL(WINAPI*)(HANDLE,HANDLE)>(GetProcAddress(GetModuleHandleW(L"kernelbase.dll"),"CompareObjectHandles"));
  if(!compare)throw std::runtime_error("QA handle identity comparison unavailable");
  for(unsigned i=0;i<hs.size();i++)for(unsigned j=0;j<i;j++)if(hs[i]==hs[j]||compare(hs[i],hs[j]))throw std::runtime_error("QA duplicate shared resource");
  auto ready=openHandle<ID3D12Fence>(hs[5]),retired=openHandle<ID3D12Fence>(hs[6]);
  const auto rv=ready->GetCompletedValue(),cv=retired->GetCompletedValue();
  // An uncompleted producer event is not allowed to deadlock our graphics
  // queue. Bridge publishes only after producer GPU fence actually completed.
  if(rv==UINT64_MAX||cv==UINT64_MAX||rv<m.readyValue||cv>=m.retiredValue)throw std::runtime_error("QA producer/consumer fence value rejected");
  std::array<ComPtr<ID3D12Resource>,5> images;
  for(unsigned i=0;i<images.size();i++){
   images[i]=openHandle<ID3D12Resource>(hs[i]);const auto d=images[i]->GetDesc();
   // Depth bridge must export actual normalized orthographic D32 values
   // into R32_FLOAT, not reinterpret a Vulkan handle or invent a depth.
   if(d.Dimension!=D3D12_RESOURCE_DIMENSION_TEXTURE2D||d.Width!=m.width||d.Height!=m.height||d.Format!=formats[i]||
      d.DepthOrArraySize!=1||d.MipLevels!=1||d.SampleDesc.Count!=1||d.Layout!=D3D12_TEXTURE_LAYOUT_UNKNOWN||
      (d.Flags&(D3D12_RESOURCE_FLAG_DENY_SHADER_RESOURCE|D3D12_RESOURCE_FLAG_ALLOW_CROSS_ADAPTER)))
     throw std::runtime_error("QA shared texture descriptor mismatch");
  }
  const auto out=output->GetDesc();
  if(out.Dimension!=D3D12_RESOURCE_DIMENSION_TEXTURE2D||out.Width!=640||out.Height!=360||out.Format!=DXGI_FORMAT_R8G8B8A8_UNORM||
     out.MipLevels!=1||out.DepthOrArraySize!=1||out.SampleDesc.Count!=1||!(out.Flags&D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS))throw std::runtime_error("QA output descriptor mismatch");
  // Queue-level ordering even though the fence already completed; resources
  // arrive in COMMON and return to COMMON before consumer retirement.
  hresult(queue->Wait(ready.Get(),m.readyValue),"QA wait ready");
  s.images=std::move(images);s.retired=retired;s.id=m.frameId;s.value=m.retiredValue;s.recorded=false;s.submitted=false;
  for(auto& image:s.images)transition(l,image.Get(),C,R);
  for(auto* resource:{s.motion.Get(),s.bias.Get(),s.exposure.Get()})transition(l,resource,R,U);
  for(unsigned j=0;j<3;j++){auto* image=s.images[j+2].Get();D3D12_SHADER_RESOURCE_VIEW_DESC v{};v.Format=image->GetDesc().Format;v.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2D;v.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;v.Texture2D.MipLevels=1;dev->CreateShaderResourceView(image,&v,cpu(m.slot*6+j));}
  ID3D12DescriptorHeap* heaps[]={heap.Get()};l->SetDescriptorHeaps(1,heaps);l->SetComputeRootSignature(root.Get());l->SetPipelineState(pso.Get());l->SetComputeRootDescriptorTable(0,gpu(m.slot*6));
  struct Params{float exposure;uint32_t reset,w,h;} p{m.exposure,uint32_t(bool(m.flags&kOwnedQaReset)),m.width,m.height};
  l->SetComputeRoot32BitConstants(1,4,&p,0);l->Dispatch((m.width+7)/8,(m.height+7)/8,1);
  for(auto* resource:{s.motion.Get(),s.bias.Get(),s.exposure.Get()})transition(l,resource,U,R);
  transition(l,output,R,U);
  // The authorized fixture explicitly declares a true static orthographic
  // camera and normalized linear clip depth. Matrices match that camera,
  // not guessed 3D matrices for a game.
  auto identity=[](){sl::float4x4 x{};for(unsigned i=0;i<4;i++)x[i]=sl::float4(i==0,i==1,i==2,i==3);return x;};
  sl::Constants c{};c.cameraViewToClip=c.clipToCameraView=c.clipToLensClip=c.clipToPrevClip=c.prevClipToClip=identity();
  c.jitterOffset={m.jitterX,m.jitterY};c.mvecScale={m.mvScaleX,m.mvScaleY};c.cameraPinholeOffset={0,0};c.cameraPos={0,0,0};c.cameraUp={0,1,0};c.cameraRight={1,0,0};c.cameraFwd={0,0,1};c.cameraNear=0;c.cameraFar=1;c.cameraFOV=1.0472f;c.cameraAspectRatio=float(m.width)/m.height;
  c.motionVectorsInvalidValue=sl::INVALID_FLOAT;c.depthInverted=sl::eFalse;c.cameraMotionIncluded=sl::eTrue;c.motionVectors3D=sl::eFalse;c.motionVectorsJittered=sl::eFalse;c.orthographicProjection=sl::eTrue;c.reset=p.reset?sl::eTrue:sl::eFalse;
  result(slSetConstants(c,token,viewport),"QA true constants");
  sl::Resource in(sl::ResourceType::eTex2d,s.images[0].Get(),R),outRes(sl::ResourceType::eTex2d,output,U),
  depth(sl::ResourceType::eTex2d,s.images[1].Get(),R),mv(sl::ResourceType::eTex2d,s.motion.Get(),R),
  bias(sl::ResourceType::eTex2d,s.bias.Get(),R),exposure(sl::ResourceType::eTex2d,s.exposure.Get(),R);
  sl::Extent extent{0,0,m.width,m.height},outExt{0,0,640,360},one{0,0,1,1};
  auto life=sl::ResourceLifecycle::eValidUntilEvaluate;
  sl::ResourceTag tags[]={{&in,sl::kBufferTypeScalingInputColor,life,&extent},{&outRes,sl::kBufferTypeScalingOutputColor,life,&outExt},
   {&depth,sl::kBufferTypeDepth,life,&extent},{&mv,sl::kBufferTypeMotionVectors,life,&extent},{&bias,sl::kBufferTypeBiasCurrentColorHint,life,&extent},
   {&exposure,sl::kBufferTypeExposure,life,&one}};
  result(slSetTagForFrame(token,viewport,tags,6,l),"QA true resource tags");
  const sl::BaseStructure* inArgs[]={&viewport};result(slEvaluateFeature(sl::kFeatureDLSS,token,inArgs,1,l),"QA true DLSS evaluate");
  fprintf(stderr,"HOST_OWNED_QA_DLSS V2 evaluate frame=%llu jitter=(%.2f,%.2f) mv_scale=(%.8f,%.8f) reset=%u depth=actual_normalized_orthographic mvec=current_to_previous_unjittered\n",
          static_cast<unsigned long long>(m.frameId),m.jitterX,m.jitterY,m.mvScaleX,m.mvScaleY,p.reset);
  transition(l,output,U,R);for(auto& image:s.images)transition(l,image.Get(),R,C);
  s.recorded=true;last=m.frameId;
 }
 void submitted(unsigned slot,uint64_t id){
  if(slot>=slots.size())throw std::runtime_error("QA retirement slot");
  auto& s=slots[slot];if(!s.recorded||s.submitted||s.id!=id)throw std::runtime_error("QA retirement sequence");
  // Called strictly AFTER the owner executed the command list; an accepted
  // receipt is a GPU signal queued after all reads and COMMON transitions.
  hresult(queue->Signal(s.retired.Get(),s.value),"QA signal retired");s.submitted=true;
  fprintf(stderr,"HOST_OWNED_QA_DLSS frame=%llu retained_true_color_depth_motion_valid_hud_alpha exposure=1 retired_value=%llu\n",(unsigned long long)id,(unsigned long long)s.value);
 }
 void close(){
  for(auto& s:slots)if(s.recorded&&(!s.submitted||!s.retired||s.retired->GetCompletedValue()==UINT64_MAX||s.retired->GetCompletedValue()<s.value))throw std::runtime_error("QA resource lease still in flight");
  if(configured){sl::DLSSOptions off{};result(options(viewport,off),"QA SR off");result(slFreeResources(sl::kFeatureDLSS,viewport),"QA SR free");configured=false;}
 }
};
HostOwnedQaDlssSr::HostOwnedQaDlssSr()=default;
HostOwnedQaDlssSr::~HostOwnedQaDlssSr(){if(impl){try{impl->close();}catch(...){(void)impl.release();}}}
void HostOwnedQaDlssSr::open(ID3D12Device*d,ID3D12CommandQueue*q){impl=std::make_unique<Impl>();try{impl->open(d,q);}catch(...){try{impl->close();}catch(...){(void)impl.release();}throw;}}
void HostOwnedQaDlssSr::record(ID3D12GraphicsCommandList*l,const sl::FrameToken&t,OwnedQaFrame&&f,ID3D12Resource*o){impl->record(l,t,std::move(f),o);}
void HostOwnedQaDlssSr::submitted(uint32_t slot,uint64_t id){impl->submitted(slot,id);}
void HostOwnedQaDlssSr::close(){if(impl){impl->close();impl.reset();}}
}
