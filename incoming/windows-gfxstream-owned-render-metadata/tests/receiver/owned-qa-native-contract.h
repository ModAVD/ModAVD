// SPDX-License-Identifier: Apache-2.0
#pragma once
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <array>
#include <cstdint>
#include <cmath>
namespace modavd::qa {
// Process-local typed handle transfer contract. Not an authenticated wire
// protocol; the QA launcher must authenticate exact owned producer/consumer.
constexpr uint64_t kOwnedQaMagic=0x4d41564451463101ULL;
constexpr uint32_t kOwnedQaReset=1,kOwnedQaDepthLinear=4,kOwnedQaCameraMotion=8,kOwnedQaCurrentToPrevious=32;
enum class OwnedQaRole:uint32_t{PreHudColor,Depth,Motion,MotionValid,HudAlpha,Count};
class OwnedQaHandle {
 HANDLE h=nullptr;
public:
 OwnedQaHandle()=default;explicit OwnedQaHandle(HANDLE value):h(value){}
 ~OwnedQaHandle(){if(h&&h!=INVALID_HANDLE_VALUE)CloseHandle(h);}
 OwnedQaHandle(const OwnedQaHandle&)=delete;OwnedQaHandle&operator=(const OwnedQaHandle&)=delete;
 OwnedQaHandle(OwnedQaHandle&& x)noexcept:h(x.h){x.h=nullptr;}
 OwnedQaHandle&operator=(OwnedQaHandle&& x)noexcept{if(this!=&x){if(h&&h!=INVALID_HANDLE_VALUE)CloseHandle(h);h=x.h;x.h=nullptr;}return *this;}
 HANDLE get()const{return h;}explicit operator bool()const{return h&&h!=INVALID_HANDLE_VALUE;}
};
struct OwnedQaFrameInfo {
 uint64_t magic=kOwnedQaMagic,frameId=0,previousId=0;
 uint32_t slot=0,width=320,height=180,outputWidth=640,outputHeight=360,flags=0;
 LUID adapter{};
 float jitterX=0,jitterY=0,deltaMs=16.6667f,mvScaleX=1.f/320,mvScaleY=1.f/180,exposure=1.f;
 int32_t knownRectX=0,knownDeltaX=0;
 uint64_t readyValue=0,retiredValue=0;
 bool noHud=true;
};
struct OwnedQaFrame{OwnedQaFrameInfo info{};std::array<OwnedQaHandle,5> images{};OwnedQaHandle ready,retired;};
struct OwnedQaOutputReceipt {uint64_t frameId=0,rgbHash=0;uint32_t background=0,foreground=0,width=0,height=0;};
inline bool validateOwnedQaSenderFrameInfo(const OwnedQaFrameInfo& f)noexcept{
 if(f.magic!=kOwnedQaMagic||!f.frameId||f.frameId>4||f.slot!=(f.frameId-1)%2||f.previousId!=f.frameId-1||
    f.width!=320||f.height!=180||f.outputWidth!=640||f.outputHeight!=360||!f.noHud||
    f.readyValue!=f.frameId||f.retiredValue!=f.frameId)return false;
 const bool reset=f.frameId==1||f.frameId==4;constexpr int32_t rect[]={48,60,72,40};
 if(f.flags!=(kOwnedQaDepthLinear|kOwnedQaCameraMotion|kOwnedQaCurrentToPrevious|(reset?kOwnedQaReset:0))||
    f.knownRectX!=rect[f.frameId-1]||f.knownDeltaX!=(reset?0:12))return false;
 // Exact V2 witness: unjittered current-to-previous motion is unchanged;
 // raster jitter is in render pixels and must correspond to the frame.
 constexpr float jitterX[]={0.f,-.25f,.25f,0.f};
 constexpr float jitterY[]={0.f,.25f,-.25f,0.f};
 return f.jitterX==jitterX[f.frameId-1]&&f.jitterY==jitterY[f.frameId-1]&&std::isfinite(f.deltaMs)&&f.deltaMs>=16&&f.deltaMs<=17&&
        std::isfinite(f.mvScaleX)&&std::isfinite(f.mvScaleY)&&std::abs(f.mvScaleX-1.f/320)<1e-6f&&std::abs(f.mvScaleY-1.f/180)<1e-6f&&f.exposure==1;
}
}
