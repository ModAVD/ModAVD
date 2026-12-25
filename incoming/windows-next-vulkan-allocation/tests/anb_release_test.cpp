// CPU-only Vulkan dispatch for extracted ANB creation and the real release sequence.
#define VK_NO_PROTOTYPES
#define VK_USE_64_BIT_PTR_DEFINES 0
#include <vulkan/vulkan.h>
#include <gfxstream/ThreadAnnotations.h>
#include <cassert>
#include <cstdio>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <thread>
#include <type_traits>
#include <utility>
#include <unordered_map>
#include <vector>

#ifdef NDEBUG
#error "This test needs assertions enabled"
#endif
#define VK_ANB_ERR(...) ((void)0)
#define GFXSTREAM_ERROR(...) ((void)0)
#define GFXSTREAM_FATAL(...) assert(false)
#define VK_CHECK(call) assert((call) == VK_SUCCESS)
constexpr int STREAM_HANDLE_TYPE_MEM_DMABUF = 1, STREAM_HANDLE_TYPE_MEM_OPAQUE_WIN32 = 2;
struct ExternalHandleInfo { int streamHandleType = STREAM_HANDLE_TYPE_MEM_OPAQUE_WIN32, handle = 9; };
enum class GfxstreamFormat { R8G8B8A8_UNORM };
namespace gfxstream::base {
struct BumpPool {};
using AutoLock = std::lock_guard<std::mutex>;
template <class M> auto* find(M& map, uint32_t key) {
    auto it = map.find(key);
    return it == map.end() ? nullptr : &it->second;
}
}
struct VkNativeBufferANDROID { const void* handle; int format = 0, stride = 0; };
void deepcopy_VkImageCreateInfo(void*, VkStructureType, const VkImageCreateInfo* in,
                                VkImageCreateInfo* out) { *out = *in; }
template <class T> T* vk_find_struct(VkImageCreateInfo* ci) {
    return std::is_same_v<T, VkNativeBufferANDROID> ? (T*)ci->pNext : nullptr;
}
void vk_struct_chain_remove(void*, VkImageCreateInfo*) {}
void vk_insert_struct(VkImageCreateInfo&, VkExternalMemoryImageCreateInfo&) {}
struct DebugUtilsHelper {
    void addDebugLabel(...) {}
    void cmdBeginDebugLabel(...) {}
    void cmdEndDebugLabel(...) {}
};

struct VulkanDispatch {
    enum Failure { None, Backing, Image, Import, Fallback, Bind, Buffer, Staging, Map } fail = None;
    // Failed driver calls deliberately poison outputs to catch invalid destruction.
    VkMemoryRequirements req = {3932160, 4096, 2};
    std::string calls;
    std::mutex mMutex;
    bool locked() {
        bool busy = true;
        std::thread other([&] { if (mMutex.try_lock()) { busy = false; mMutex.unlock(); } });
        other.join();
        return busy;
    }
    VkResult vkCreateImage(VkDevice, const VkImageCreateInfo*, const void*, VkImage* dst) {
        calls += 'C';
        *dst = fail == Image ? 99 : 11;
        return fail == Image ? VK_ERROR_OUT_OF_DEVICE_MEMORY : VK_SUCCESS;
    }
    void vkGetImageMemoryRequirements(VkDevice, VkImage, VkMemoryRequirements* out) { *out = req; }
    VkResult vkAllocateMemory(VkDevice, const VkMemoryAllocateInfo* ai, const void*, VkDeviceMemory* dst) {
        assert(!locked());
        const bool staging = ai->memoryTypeIndex == 4;
        calls += staging ? 'S' : 'A';
        const bool error = fail == (staging ? Staging : Fallback);
        *dst = error ? 99 : staging ? 44 : 22;
        return error ? VK_ERROR_OUT_OF_DEVICE_MEMORY : VK_SUCCESS;
    }
    VkResult vkBindImageMemory(VkDevice, VkImage image, VkDeviceMemory mem, VkDeviceSize offset) {
        assert(!locked() && image == 11 && mem == 22 && !offset);
        calls += 'B';
        return fail == Bind ? VK_ERROR_DEVICE_LOST : VK_SUCCESS;
    }
    VkResult vkCreateBuffer(VkDevice, const VkBufferCreateInfo*, const void*, VkBuffer* dst) {
        *dst = fail == Buffer ? 99 : 33;
        return fail == Buffer ? VK_ERROR_OUT_OF_DEVICE_MEMORY : VK_SUCCESS;
    }
    void vkGetBufferMemoryRequirements(VkDevice, VkBuffer, VkMemoryRequirements* out) { *out = req; }
    VkResult vkBindBufferMemory(...) { return VK_SUCCESS; }
    VkResult vkMapMemory(VkDevice, VkDeviceMemory, VkDeviceSize, VkDeviceSize, int, void** ptr) {
        *ptr = this;
        return fail == Map ? VK_ERROR_MEMORY_MAP_FAILED : VK_SUCCESS;
    }
    void vkDestroyImage(VkDevice, VkImage i, const void*) { assert(i == 11); }
    void vkFreeMemory(VkDevice, VkDeviceMemory m, const void*) { assert(m == 22 || m == 44); }
    void vkDestroyBuffer(VkDevice, VkBuffer b, const void*) { assert(b == 33); }
    void vkUnmapMemory(VkDevice, VkDeviceMemory m) { assert(m == 44 && fail != Map); }
    VkResult vkResetCommandBuffer(...) { return VK_SUCCESS; }
    VkResult vkBeginCommandBuffer(...) { return VK_SUCCESS; }
    VkResult vkEndCommandBuffer(...) { return VK_SUCCESS; }
    void vkCmdPipelineBarrier(VkCommandBuffer, int, int, int, int, void*, int, void*, int,
                              const VkImageMemoryBarrier* b) {
        assert(b->image == 7 && b->newLayout == VK_IMAGE_LAYOUT_PRESENT_SRC_KHR);
        calls += b->dstQueueFamilyIndex == VK_QUEUE_FAMILY_EXTERNAL ? 'T' : 'L';
    }
    VkResult vkQueueSubmit(...) { calls += 'Q'; return VK_SUCCESS; }
    VkResult vkWaitForFences(...) { assert(locked()); calls += 'W'; return VK_SUCCESS; }
};
bool getStagingMemoryTypeIndex(VulkanDispatch*, VkDevice, const VkPhysicalDeviceMemoryProperties*,
                               VkMemoryRequirements, uint32_t* index) { *index = 4; return true; }

class VkEmulation : public VulkanDispatch {
   public:
#include "emulation.inc"
    std::unordered_map<uint32_t, ColorBufferInfo> mColorBuffers{{5, {}}};
    ColorBufferInfo& cb = mColorBuffers.at(5);
    std::mutex queue;
    std::mutex* mQueueLock = &queue;
    VulkanDispatch* mDvk = this;
    int mDevice = 1, mQueue = 1;
    uint32_t mQueueFamilyIndex = 1;
    bool mGuestVulkanOnly = true;
    DebugUtilsHelper mDebugUtilsHelper;
    VkImageCreateInfo target{};
    VkEmulation() {
        target.imageType = VK_IMAGE_TYPE_2D;
        target.extent = {1280, 720, 1};
        target.format = VK_FORMAT_R8G8B8A8_UNORM;
        target.mipLevels = target.arrayLayers = 1;
        target.samples = VK_SAMPLE_COUNT_1_BIT;
        target.usage = VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT;
        cb.imageCreateInfoShallow = target;
        cb.handle = 5;
        cb.width = 1280;
        cb.height = 720;
        cb.currentQueueFamilyIndex = mQueueFamilyIndex;
        cb.image = 7;
        cb.backingPending = true;
        cb.vulkanMode = VulkanMode::VulkanOnly;
        cb.memory.dedicatedAllocation = true;
        cb.memory.size = req.size;
        cb.memory.typeIndex = 1;
        cb.memory.handleInfo.emplace();
        cb.externalMemoryCompatible = true;
    }
    bool bindColorBufferBackingLocked(ColorBufferInfo* info) {
        if (fail == Backing) return false;
        info->backingPending = false;
        info->initialized = true;
        return true;
    }
    ColorBufferInfo* findBackedColorBufferLocked(uint32_t);
    std::optional<ColorBufferInfo> getColorBufferInfo(uint32_t);
    void releaseColorBufferForGuestUse(uint32_t);
    void releaseColorBufferForGuestUseLocked(ColorBufferInfo*);
    VkImageLayout adjustImageLayout(VkImageLayout layout) { return layout; }
    auto allocateQueueTransferCommandBufferLocked() { return std::pair<VkCommandBuffer, VkFence>{}; }
    bool isGuestVulkanOnly() { return mGuestVulkanOnly; }
    auto getDefaultExternalMemoryHandleType() { return VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_WIN32_BIT; }
    bool importExternalMemory(VulkanDispatch*, VkDevice, const ExternalMemoryInfo* info,
                              VkMemoryDedicatedAllocateInfo* dedicated, VkDeviceMemory* out) {
        calls += locked() ? 'I' : 'i';
        assert(info->typeIndex == cb.memory.typeIndex && info->size == cb.memory.size);
        assert(dedicated && dedicated->image == 11 && info->handleInfo->handle == 9);
        *out = fail == Import ? 99 : 22;
        return fail != Import;
    }
};
#include "methods.inc"
struct AndroidNativeBufferInfo {
#include "fields.inc"
    ~AndroidNativeBufferInfo();
};
#include "anb.inc"

using F = VkEmulation;
// C=create, I/i=import with/without lock, L=layout, T=ownership, Q=submit,
// W=fence wait, A=fallback allocation, B=bind, S=staging allocation.
void run(F& f, bool success, const char* expected, const VkAllocationCallbacks* alloc = nullptr) {
    gfxstream::base::BumpPool pool;
    VkNativeBufferANDROID native{&f.cb.handle};
    f.target.pNext = &native;
    f.calls.clear();
    auto result = AndroidNativeBufferInfo::create(&f, &f, reinterpret_cast<VkDevice>(1), pool,
                                                  &f.target, &native, alloc, nullptr, {});
    assert(bool(result) == success && !f.locked());
    if (f.calls != expected) std::fprintf(stderr, "Expected %s, got %s\n", expected, f.calls.c_str());
    assert(f.calls == expected);
}

int main() {
    for (bool small : {true, false}) {
        F f;
        if (small) {
            f.cb.width = 960;
            f.cb.height = 540;
            f.target.extent = f.cb.imageCreateInfoShallow.extent = {960, 540, 1};
            f.cb.memory.size = f.req.size = 2457600;
            f.cb.memory.typeIndex = 0;
            f.req.memoryTypeBits = 1;
            f.target.usage &= ~VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
        }
        run(f, true, "CILTQWB");
        run(f, true, "CiB");  // Already backed and released to the guest.
    }
    {
        F f;
        VkAllocationCallbacks custom{};
        run(f, true, "LTQWCiB", &custom);
    }
    {
        F f;
        // ANB adds TRANSFER_SRC even when both input usage masks omit it.
        f.cb.imageCreateInfoShallow.usage = f.target.usage = VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT;
        run(f, true, "LTQWCiB");
    }
    bool gl = false, ext = false;
    {
        F f;
        assert(f.getColorBufferShareInfo(5, &gl, &ext) && ext && !gl && !f.locked());
        assert(f.calls.empty());
    }
    {
        F f;
        F::PendingAnbRelease pending;
        assert(f.getColorBufferShareInfo(5, &gl, &ext, &f.target, &pending));
        assert(pending.get() == &f.cb && f.locked());
        assert(!f.getColorBufferShareInfo(5, &gl, &ext, &f.target, &pending));
        assert(pending.get() == &f.cb && f.locked());
        pending.finish();
        pending.finish();
        assert(!pending.get() && !f.locked() && f.calls == "LTQW");
    }
    for (auto err : {F::Backing, F::Image, F::Import, F::Bind}) {
        F f;
        f.fail = err;
        if (err == F::Backing) {
            run(f, false, "");
            f.fail = F::None;
            run(f, true, "CILTQWB");
        } else if (err == F::Image) run(f, false, "CLTQW");
        else if (err == F::Import) run(f, true, "CILTQWABS");
        else run(f, false, "CILTQWB");
    }
    for (auto err : {F::None, F::Fallback, F::Buffer, F::Staging, F::Map}) {
        F f;
        f.fail = err;
        f.req.memoryTypeBits = 1;  // Target excludes the source memory type.
        run(f, err == F::None, err == F::Fallback ? "CLTQWA" : err == F::Buffer ? "CLTQWAB" : "CLTQWABS");
    }
    {
        F f;
        ++f.req.size;
        run(f, false, "CLTQW");
    }
    {
        F f;
        f.req.memoryTypeBits = 0;
        run(f, false, "CLTQW");
    }
    {
        F f;
        f.cb.memory.typeIndex = VK_MAX_MEMORY_TYPES;
        run(f, true, "CLTQWABS");
    }
    for (auto mask : {VK_IMAGE_CREATE_SPARSE_BINDING_BIT, VK_IMAGE_CREATE_SPARSE_RESIDENCY_BIT,
                      VK_IMAGE_CREATE_SPARSE_ALIASED_BIT, VK_IMAGE_CREATE_PROTECTED_BIT,
                      VK_IMAGE_CREATE_DISJOINT_BIT}) {
        F f;
        f.target.flags = mask;
        run(f, true, "LTQWCiB");
    }
    auto excluded = [&](auto change) {
        F f;
        change(f);
        F::PendingAnbRelease pending;
        assert(f.getColorBufferShareInfo(5, &gl, &ext, &f.target, &pending));
        assert(!pending.get() && !f.locked() && f.calls.empty());
    };
    excluded([](F& f) { f.cb.initialized = true; f.cb.backingPending = false; });
    excluded([](F& f) { f.cb.vulkanMode = F::VulkanMode::Default; });
    excluded([](F& f) { f.cb.glExported = true; });
    excluded([](F& f) { f.mGuestVulkanOnly = false; });
    excluded([](F& f) { f.cb.currentLayout = VK_IMAGE_LAYOUT_GENERAL; });
    excluded([](F& f) { f.cb.currentQueueFamilyIndex = VK_QUEUE_FAMILY_EXTERNAL; });
    excluded([](F& f) { f.cb.memory.dedicatedAllocation = false; });
    excluded([](F& f) { f.cb.memory.handleInfo.reset(); });
    excluded([](F& f) { f.cb.memory.handleInfo->streamHandleType = STREAM_HANDLE_TYPE_MEM_DMABUF; });
    excluded([](F& f) { f.cb.memory.handleInfo->handle = 0; });
    excluded([](F& f) { f.cb.memory.mappedPtr = &f; });
    excluded([](F& f) { f.cb.externalMemoryCompatible = false; });
    excluded([](F& f) { f.target.tiling = VK_IMAGE_TILING_LINEAR; });
    excluded([](F& f) { f.target.sharingMode = VK_SHARING_MODE_CONCURRENT; });
    excluded([](F& f) { f.target.usage |= VK_IMAGE_USAGE_STORAGE_BIT; });
    excluded([](F& f) { f.target.imageType = VK_IMAGE_TYPE_3D; });
    excluded([](F& f) { f.target.format = VK_FORMAT_B8G8R8A8_UNORM; });
    excluded([](F& f) { --f.target.extent.width; });
    excluded([](F& f) { --f.target.extent.height; });
    excluded([](F& f) { ++f.target.extent.depth; });
    excluded([](F& f) { ++f.target.mipLevels; });
    excluded([](F& f) { ++f.target.arrayLayers; });
    excluded([](F& f) { f.target.samples = VK_SAMPLE_COUNT_2_BIT; });
    excluded([](F& f) { f.target.initialLayout = VK_IMAGE_LAYOUT_PREINITIALIZED; });
    puts("PASS: ANB import, queue transfer and wait, exclusions, fallback, cleanup, lock lifetime");
}
