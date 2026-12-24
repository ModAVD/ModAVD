// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <vulkan/vulkan.h>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
namespace modavd::qa {
// QA-only wire tag transported by VK_EXT_debug_utils object tagging. Typed
// objectHandle belongs to the normal Vulkan call, never contained in payload.
// This is a test transport, not the eventual stable guest ABI or authentication.
constexpr uint64_t kQaFrameTag=0x4d41564451463101ULL;
constexpr uint32_t kRoleCommit=5;
struct QaWireTag {
 uint64_t frameId,previousId;
 uint32_t role,slot,width,height,queueFamily,flags;
 float jitterX,jitterY,deltaMs,mvScaleX,mvScaleY,exposure;
 int32_t knownRectX,knownDeltaX;
};
static_assert(sizeof(QaWireTag)==72,"wire ABI v1 size");
constexpr uint32_t kReset=1,kDepthInverted=2,kDepthLinear=4,kCameraMotion=8,kMotionJitter=16,kCurrentToPrevious=32;
inline bool validateWire(const QaWireTag&t){
 if(!t.frameId||t.frameId>4||t.role>kRoleCommit||t.slot!=(t.frameId-1)%2||t.width!=320||t.height!=180||t.queueFamily==VK_QUEUE_FAMILY_IGNORED)return false;
 // Exact fixture contract (no arbitrary game resources, geometry, or coordinates).
 if(t.previousId!=t.frameId-1||t.flags&~uint32_t(63)||!(t.flags&kDepthLinear)||!(t.flags&kCameraMotion)||!(t.flags&kCurrentToPrevious)||(t.flags&(kDepthInverted|kMotionJitter)))return false;
 constexpr float jx[]={0,-.25f,.25f,0},jy[]={0,.25f,-.25f,0};
 if(t.jitterX!=jx[t.frameId-1]||t.jitterY!=jy[t.frameId-1]||!std::isfinite(t.deltaMs)||t.deltaMs<16||t.deltaMs>17||t.exposure!=1||!std::isfinite(t.mvScaleX)||!std::isfinite(t.mvScaleY)||std::fabs(t.mvScaleX-1.f/320)>1e-6f||std::fabs(t.mvScaleY-1.f/180)>1e-6f)return false;
 constexpr int32_t xs[]={48,60,72,40};const bool reset=t.frameId==1||t.frameId==4;
 return t.knownRectX==xs[t.frameId-1]&&t.knownDeltaX==(reset?0:12)&&bool(t.flags&kReset)==reset;
}
inline bool sameFrame(QaWireTag a,QaWireTag b){a.role=b.role=0;return std::memcmp(&a,&b,sizeof(a))==0;}
struct QaWireFrame{QaWireTag tag{};std::array<VkImage,5> images{};uint64_t lastCompleted=0;void clear(){tag={};images={};}};
}
