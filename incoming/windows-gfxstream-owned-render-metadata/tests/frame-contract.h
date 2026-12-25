// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <vulkan/vulkan.h>
#include <array>
#include <cmath>
#include <cstdint>
#include <string>
namespace modavd::qa {
// Explicit, self-owned fixture semantic contract. Native handles are local to
// a VkDevice; never serialize them as cross-process/host resource handles.
enum class Role : uint32_t { PreHudColor, Depth, Motion, MotionValid, HudAlpha, Count };
constexpr uint32_t roleCount=uint32_t(Role::Count);
struct Resource {Role role{};VkImage image=VK_NULL_HANDLE;VkImageView view=VK_NULL_HANDLE;VkFormat format=VK_FORMAT_UNDEFINED;VkImageLayout layout=VK_IMAGE_LAYOUT_UNDEFINED;VkExtent2D extent{};VkImageUsageFlags usage=0;uint32_t queueFamily=VK_QUEUE_FAMILY_IGNORED;};
struct Frame {
 uint64_t frameId=0, previousFrameId=0;uint32_t slot=0;VkExtent2D render{},output{};
 float jitterX=0,jitterY=0,deltaMs=0,mvScaleX=0,mvScaleY=0,exposure=1;
 bool reset=true, depthInverted=false, depthLinear=true, mvIncludesCamera=true,mvIncludesJitter=false, currentToPrevious=true;
 VkDevice device=VK_NULL_HANDLE;VkFence ready=VK_NULL_HANDLE;
 std::array<Resource,roleCount> resources{};
};
inline bool validate(const Frame& f,std::string& reason){
 auto fail=[&](const char* s){reason=s;return false;};
 if(!f.device||!f.ready||!f.frameId||f.slot>1||!f.render.width||!f.render.height||!f.output.width||!f.output.height)return fail("frame identity/size/fence");
 if(!f.reset&&f.previousFrameId+1!=f.frameId)return fail("missing predecessor");
 if(!std::isfinite(f.jitterX)||!std::isfinite(f.jitterY)||std::fabs(f.jitterX)>.5f||std::fabs(f.jitterY)>.5f||!std::isfinite(f.deltaMs)||f.deltaMs<=0||!std::isfinite(f.exposure)||f.exposure<=0)return fail("frame constants");
 if(!f.currentToPrevious||!std::isfinite(f.mvScaleX)||!std::isfinite(f.mvScaleY)||std::abs(f.mvScaleX-1.f/f.render.width)>1e-6f||std::abs(f.mvScaleY-1.f/f.render.height)>1e-6f)return fail("motion direction/scale");
 constexpr VkFormat formats[]={VK_FORMAT_R8G8B8A8_UNORM,VK_FORMAT_D32_SFLOAT,VK_FORMAT_R32G32_SFLOAT,VK_FORMAT_R8_UNORM,VK_FORMAT_R8_UNORM};
 for(uint32_t i=0;i<roleCount;i++){
  const auto&r=f.resources[i];bool depth=i==uint32_t(Role::Depth);VkImageUsageFlags attach=depth?VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT:VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT;
  if(r.role!=Role(i)||!r.image||!r.view||r.format!=formats[i]||r.extent.width!=f.render.width||r.extent.height!=f.render.height||r.queueFamily==VK_QUEUE_FAMILY_IGNORED||(r.usage&(attach|VK_IMAGE_USAGE_SAMPLED_BIT))!=(attach|VK_IMAGE_USAGE_SAMPLED_BIT)||(r.usage&VK_IMAGE_USAGE_TRANSIENT_ATTACHMENT_BIT))return fail("resource role/format/extent/usage");
  if(r.layout!=(depth?VK_IMAGE_LAYOUT_DEPTH_STENCIL_READ_ONLY_OPTIMAL:VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL))return fail("resource layout");
  for(uint32_t j=0;j<i;j++)if(r.image==f.resources[j].image)return fail("duplicate native image");
 }
 reason.clear();return true;
}
// Ownership gate independent of graphics API: publish only after producer
// submission; wait its fence before sampling. Reuse only on consumer receipt.
class Lease {
 enum class State { Empty,Submitted,Acquired };struct Slot{State state=State::Empty;uint64_t id=0;};std::array<Slot,2> s{};uint64_t last=0;
public:
 bool publish(uint32_t slot,uint64_t id){if(slot>=2||id<=last||s[slot].state!=State::Empty)return false;s[slot]={State::Submitted,id};last=id;return true;}
 bool acquire(uint32_t slot,uint64_t id,bool ready){if(slot>=2||!ready||s[slot].state!=State::Submitted||s[slot].id!=id)return false;s[slot].state=State::Acquired;return true;}
 bool release(uint32_t slot,uint64_t id,bool consumerFenceDone){if(slot>=2||!consumerFenceDone||s[slot].state!=State::Acquired||s[slot].id!=id)return false;s[slot]={};return true;}
};
}
