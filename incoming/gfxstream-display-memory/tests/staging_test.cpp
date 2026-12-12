// Exercise initialization, growth, failure and recovery without a Vulkan driver.
#include <vulkan/vulkan_core.h>

#include <algorithm>
#include <array>
#include <cassert>
#include <cinttypes>
#include <cstdio>
#include <mutex>
#include <optional>
#include <sstream>
#include <vector>

#define GFXSTREAM_INFO(...) ((void)0)
#define GFXSTREAM_ERROR(...) ((void)0)
#define GFXSTREAM_VERBOSE(...) ((void)0)
#define GFXSTREAM_WARNING(...) ((void)0)
#define GFXSTREAM_FATAL(...) return false
#define REQUIRES(...)

struct DebugUtilsHelper {
    template <typename T> void addDebugLabel(T, const char*) const {}
};

enum Failure { None, Buffer, Allocation, Map, Bind };

struct VulkanDispatch {
    Failure fail = None;
    int buffer = 0, memory = 0, mapped = 0;
    unsigned attempts = 0;
    VkDeviceSize size = 0;

    bool idle() const { return !buffer && !memory && !mapped; }
    ~VulkanDispatch() { assert(idle()); }

    // Write the output argument even on failure. Only successful calls own resources.
    VkResult vkCreateBuffer(VkDevice, const VkBufferCreateInfo* info, void*, VkBuffer* out) {
        ++attempts;
        assert(buffer < 2 && info->size);
        *out = reinterpret_cast<VkBuffer>(this);
        if (fail == Buffer) return VK_ERROR_OUT_OF_HOST_MEMORY;
        ++buffer;
        size = info->size;
        return VK_SUCCESS;
    }
    void vkGetBufferMemoryRequirements(VkDevice, VkBuffer, VkMemoryRequirements* out) {
        *out = {((size + 4095) / 4096) * 4096, 4096, 1};
    }
    VkResult vkAllocateMemory(VkDevice, const VkMemoryAllocateInfo* info, void*, VkDeviceMemory* out) {
        assert(buffer && info->allocationSize >= size);
        *out = reinterpret_cast<VkDeviceMemory>(this);
        if (fail == Allocation) return VK_ERROR_OUT_OF_DEVICE_MEMORY;
        ++memory;
        return VK_SUCCESS;
    }
    VkResult vkMapMemory(VkDevice, VkDeviceMemory, VkDeviceSize, VkDeviceSize, int, void** out) {
        assert(memory);
        *out = this;
        if (fail == Map) return VK_ERROR_MEMORY_MAP_FAILED;
        ++mapped;
        return VK_SUCCESS;
    }
    VkResult vkBindBufferMemory(VkDevice, VkBuffer, VkDeviceMemory, VkDeviceSize) {
        assert(memory && buffer && mapped);
        if (fail == Bind) {
            fail = None;  // Allow restoring the old capacity.
            return VK_ERROR_OUT_OF_DEVICE_MEMORY;
        }
        return VK_SUCCESS;
    }
    void vkUnmapMemory(VkDevice, VkDeviceMemory) {
        assert(mapped && memory);
        --mapped;
    }
    void vkDestroyBuffer(VkDevice, VkBuffer, void*) {
        assert(buffer > 0);
        --buffer;
    }
    void vkFreeMemory(VkDevice, VkDeviceMemory, void*) {
        assert(memory > mapped && memory > buffer);
        --memory;
    }
};

namespace gfxstream::base {
template <typename T> T* find(T& obj, uint32_t handle) { return handle ? &obj : nullptr; }
}

struct TransferInfo {
    VkDeviceSize stagingBufferCopySize;
    std::vector<VkBufferImageCopy> bufferImageCopies;
};

bool getFormatTransferInfo(VkFormat, VkExtent3D extent, TransferInfo* info) {
    info->stagingBufferCopySize = VkDeviceSize(extent.width) * extent.height * 4;
    return true;
}

enum GFXSTREAM_ROTATION { GFXSTREAM_ROTATION_0 };
enum class GfxstreamFormat { R8G8B8_UNORM, R8G8B8A8_UNORM };
struct Rect {};

struct VkEmulation {
    #include "staging.inc"
    StagingBuffer mStaging;
    VulkanDispatch dispatch;
    VulkanDispatch* mDvk = &dispatch;
    VkDevice mDevice = reinterpret_cast<VkDevice>(this);
    DebugUtilsHelper mDebugUtilsHelper;
    struct { VkPhysicalDeviceMemoryProperties memProps{}; } mDeviceInfo;
    struct { struct { bool on = false; bool enabled() const { return on; } }
        VulkanSnapshots, GuestVulkanOnly; } mFeatures;
    std::mutex mMutex;
    bool mCompositorVk = true;
    struct {
        bool image = true, imageView = true, glExported = false;
        int width = 1280, height = 720;
        VkImageCreateInfo imageCreateInfoShallow{};
    } mColorBuffers;
    struct { uint64_t size = 1024; } mBuffers;

    bool init(bool snapshots = false) {
        auto* emulation = this;
        mFeatures.VulkanSnapshots.on = snapshots;
        auto& props = mDeviceInfo.memProps;
        props.memoryTypeCount = 1;
        props.memoryTypes[0].propertyFlags = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT |
            VK_MEMORY_PROPERTY_HOST_COHERENT_BIT | VK_MEMORY_PROPERTY_HOST_CACHED_BIT;
        mColorBuffers.imageCreateInfoShallow.extent = {1280, 720, 1};
        #include "startup.inc"
        return true;
    }
    ~VkEmulation() { mStaging.destroy(mDvk, mDevice); }
    bool readbackFromR8G8B8A8WithFormatChange(const void*, GfxstreamFormat, int, int, void*) {
        return true;
    }
    #include "transfers.inc"
};

#include "dispatch.inc"

int main() {
    for (bool native : {false, true}) {
        struct { bool mUseVulkanNativeImage; } info{native};
        auto* out = &info;
        VkImageCreateInfo createImageCi = {};
        createImageCi.usage = VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT;
        #include "anb.inc"
        assert(createImageCi.usage == (VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT |
                                        (native ? 0 : VK_IMAGE_USAGE_TRANSFER_SRC_BIT)));
    }
    constexpr VkDeviceSize MiB = 1 << 20;
    constexpr VkDeviceSize frame = 1280 * 720 * 4;
    std::vector<uint8_t> out;
    {
        VkEmulation v;
        assert(v.init() && v.dispatch.attempts == 0);
        assert(v.readBufferToBytes(1, 0, 0, nullptr));
        assert(v.updateBufferFromBytes(1, 0, 0, nullptr));
        assert(!v.ensureStagingBufferSizeLocked(0));
        assert(!v.ensureStagingBufferSizeLocked(128 * MiB + 1));
        assert(v.dispatch.attempts == 0);
        assert(v.readColorBufferToBytes(1, &out));
        assert(out.size() == frame && v.dispatch.size == frame);
        assert(v.clearColorBuffer(1) && v.dispatch.attempts == 1);
    }
    {
        VkEmulation v;
        assert(v.init() && v.clearColorBuffer(1));
        assert(v.dispatch.size == frame);
        assert(v.ensureStagingBufferSizeLocked(10 * MiB));
        assert(v.ensureStagingBufferSizeLocked(11 * MiB));
        assert(v.dispatch.size == 16 * MiB);
        assert(v.ensureStagingBufferSizeLocked(128 * MiB));
        assert(!v.ensureStagingBufferSizeLocked(128 * MiB + 1));
        assert(v.dispatch.size == 128 * MiB && v.dispatch.mapped);
    }
    {
        VkEmulation v;
        assert(v.init());
        assert(v.readColorBufferPixelsScaledGpu(1, 640, 360, GFXSTREAM_ROTATION_0, {},
                                               GfxstreamFormat::R8G8B8A8_UNORM, nullptr, {}));
        assert(v.dispatch.size == frame / 4);
    }
    {
        VkEmulation v;
        assert(v.init());
        v.dispatch.fail = Allocation;
        assert(v.finalizeColorBufferSharing(1, true) && v.dispatch.idle());
        assert(v.mColorBuffers.glExported);
        assert(!v.finalizeColorBufferSharing(1, false) && v.dispatch.idle());
        v.dispatch.fail = None;
        assert(v.finalizeColorBufferSharing(1, false) && v.dispatch.size == frame);
        assert(!v.mColorBuffers.glExported);
        assert(v.readColorBufferToBytes(1, &out) && v.dispatch.attempts == 2);
    }
    {
        VkEmulation v;
        v.mFeatures.GuestVulkanOnly.on = true;
        assert(v.init() && v.dispatch.size == 16 * MiB);
    }
    {
        VkEmulation v;
        v.dispatch.fail = Allocation;
        assert(!v.init(true) && v.dispatch.idle());
    }
    {
        VkEmulation v;
        assert(v.init(true) && v.dispatch.size == 16 * MiB);
        v.mColorBuffers.imageCreateInfoShallow.extent = {3840, 2160, 1};
        assert(v.readColorBufferToBytes(1, &out));
        assert(out.size() == 3840 * 2160 * 4 && v.dispatch.size == 32 * MiB);
    }
    {
        VkEmulation v;
        assert(v.init());
        v.mDeviceInfo.memProps.memoryTypeCount = 0;
        assert(!v.readColorBufferToBytes(1, &out));
        assert(v.dispatch.idle());
    }
    for (auto fail : {Buffer, Allocation, Map, Bind}) {
        VkEmulation v;
        assert(v.init());
        v.dispatch.fail = fail;
        assert(!v.clearColorBuffer(1));
        assert(v.dispatch.idle() && !v.mStaging.mBufferSize);
        v.dispatch.fail = None;
        assert(v.updateBufferFromBytes(1, 0, 1, nullptr));
        assert(v.dispatch.size == 1 && v.mStaging.mAllocationSize == 4096);
        assert(v.readBufferToBytes(1, 0, 2, nullptr));
        assert(v.dispatch.size == 2);  // Padding cannot be used as buffer capacity.
        v.dispatch.fail = fail;
        assert(!v.readColorBufferToBytes(1, &out));
        assert(v.dispatch.mapped == 1 && v.mStaging.mBufferSize == 2);
        assert(v.readBufferToBytes(1, 0, 2, nullptr));
        v.dispatch.fail = None;
        assert(v.clearColorBuffer(1));
    }
    std::puts("Vulkan staging checks passed");
}
