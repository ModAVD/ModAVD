// CPU-only fixture for the actual patched functions extracted by check_lazy_colorbuffer.py.
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <mutex>
#include <optional>
#include <thread>
#include <unordered_map>
#include <vector>

#ifdef NDEBUG
#error "This test needs assertions enabled"
#endif

#define GFXSTREAM_ERROR(...) ((void)0)
#define REQUIRES(...)
#define VK_CHECK(call) assert((call) == 0)

using VkImage = int;
using VkImageView = int;
using VkDeviceSize = uint64_t;
using VkResult = int;
using ExternalHandleInfo = int;
constexpr int VK_SUCCESS = 0, VK_NULL_HANDLE = 0, VK_IMAGE_TILING_OPTIMAL = 0;
constexpr int VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT = 1, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT = 2;
constexpr int kPageSize = 4096;
constexpr auto kNullopt = std::nullopt;
template <typename T>
struct Optional : std::optional<T> {
    using std::optional<T>::optional;
    bool hasValue() const { return this->has_value(); }
};
enum class GfxstreamFormat { R8G8B8A8_UNORM, Other };
namespace ExternalMemory { enum class Mode { OpaqueWin32, Other }; }
namespace gfxstream::base {
using AutoLock = std::lock_guard<std::mutex>;
template <class Map> auto* find(Map& map, uint32_t key) {
    auto it = map.find(key);
    return it == map.end() ? nullptr : &it->second;
}
}
struct Compositor { void onImageDestroyed(uint32_t) {} };

struct Fixture {
    enum Failure { None, Allocate, Export, Bind, View } failure = None;
    struct Memory {
        uint64_t size = 3932160;
        uint32_t typeIndex = 0;
        void* mappedPtr = nullptr;
        uint32_t pageOffset = 0, bindOffset = 0;
        int memory = 0;
        bool dedicatedAllocation = false;
        std::optional<int> handleInfo;
    };
    struct ColorBufferInfo {
        Memory memory;
        uint32_t handle = 1, memoryProperty = VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT;
        bool initialized = false, backingPending = false;
        int image = 11, imageView = 0;
        GfxstreamFormat format = GfxstreamFormat::R8G8B8A8_UNORM;
        struct { int format = 37; } imageCreateInfoShallow;
        struct { uint32_t alignment = 4096, memoryTypeBits = 1; } imageMemReqs;
    };
    struct Feature { bool value = false; bool enabled() const { return value; } };
    struct { Feature VulkanSnapshots; } mFeatures;
    struct {
        struct { uint32_t vendorID = 0x10de; } physdevProps;
        struct { struct { uint32_t propertyFlags = 1; } memoryTypes[1]; } memProps;
        ExternalMemory::Mode externalMemoryMode = ExternalMemory::Mode::OpaqueWin32;
        bool supportsExternalMemoryExport = true, supportsExternalMemoryImport = true;
    } mDeviceInfo;
    struct { void addDebugLabel(int, const char*, uint32_t) {} } mDebugUtilsHelper;
    std::unordered_map<uint32_t, ColorBufferInfo> mColorBuffers{{1, {}}};
    std::mutex mMutex, queueLock;
    std::mutex* mQueueLock = &queueLock;
    Fixture* mDvk = this;
    int mDevice = 1, mQueue = 1;
    int attempts = 0, binds = 0, frees = 0, closes = 0, views = 0;
    int destroyedImages = 0, destroyedViews = 0, waits = 0;
    bool vulkanOnly = true, useDedicated = true;
    int tiling = VK_IMAGE_TILING_OPTIMAL, mipLevels = 1;
    Compositor* getCompositor() { return nullptr; }
    std::optional<int> dupExternalMemory(std::optional<int> handle) { return handle; }

    bool allocExternalMemory(Fixture*, Memory* memory, Optional<uint64_t>, std::nullopt_t,
                             Optional<int> image, ColorBufferInfo*) {
        ++attempts;
        assert(!memory->memory && !memory->handleInfo);
        assert(image.hasValue() == useDedicated);
        if (failure == Allocate) return false;
        memory->memory = 22;
        if (failure == Export) return false;
        memory->handleInfo = 33;
        return true;
    }
    void freeExternalMemoryLocked(Fixture*, Memory* memory) {
        if (memory->memory) { ++frees; memory->memory = 0; }
        if (memory->handleInfo) { ++closes; memory->handleInfo.reset(); }
    }
    int vkBindImageMemory(int, int img, int mem, int offset) {
        assert(img == 11 && mem == 22 && offset == 0);
        ++binds;
        return failure == Bind;
    }
    int vkCreateImageView(int, int*, std::nullptr_t, int* out) {
        ++views;
        *out = failure == View ? -1 : 44;
        return failure == View;
    }
    int vkQueueWaitIdle(int) { ++waits; return 0; }
    void vkDestroyImageView(int, int view, std::nullptr_t) {
        assert(view == 44 && ++destroyedViews == 1);
    }
    void vkDestroyImage(int, int img, std::nullptr_t) {
        assert(img == 11 && ++destroyedImages == 1);
    }
    bool create() {
        auto* infoPtr = &mColorBuffers.at(1);
        const auto format = infoPtr->format;
        // The include finishes create() and defines the extracted methods.
#include "lifetime.inc"
};

int main() {
    constexpr uint64_t MiB = 1024 * 1024;
    for (int choice = 0; choice < 14; ++choice) {
        Fixture f;
        auto& d = f.mDeviceInfo;
        switch (choice) {
            case 0: f.vulkanOnly = false; break;
            case 1: f.mFeatures.VulkanSnapshots.value = true; break;
            case 2: d.physdevProps.vendorID = 0x8086; break;
            case 3: d.externalMemoryMode = ExternalMemory::Mode::Other; break;
            case 4: d.supportsExternalMemoryExport = false; break;
            case 5: d.supportsExternalMemoryImport = false; break;
            case 6: f.mColorBuffers[1].format = GfxstreamFormat::Other; break;
            case 7: f.tiling = 1; break;
            case 8: f.mipLevels = 2; break;
            case 9: d.memProps.memoryTypes[0].propertyFlags = 3; break;
            case 10: f.mColorBuffers[1].memory.size = MiB - 1; break;
            case 11: f.mColorBuffers[1].memory.size = 16 * MiB + 1; break;
            case 12: d.memProps.memoryTypes[0].propertyFlags = 0; break;
            case 13: f.mColorBuffers[1].imageMemReqs.memoryTypeBits = 0; break;
        }
        assert(f.create() && f.attempts == 1);
        assert(f.teardownVkColorBuffer(1) && f.frees == 1);
    }
    for (auto size : {MiB, 16 * MiB}) {
        Fixture f;
        f.mColorBuffers[1].memory.size = size;
        assert(f.create() && !f.attempts);
        assert(f.teardownVkColorBuffer(1) && !f.frees);
    }
    {
        Fixture f;
        assert(f.create() && !f.attempts);
        VkDeviceSize size = 0;
        bool dedicated = false;
        assert(f.getColorBufferAllocationInfoLocked(1, &size, nullptr, &dedicated, nullptr));
        assert(size == 3932160 && dedicated && !f.attempts);
        assert(f.teardownVkColorBuffer(1) && !f.teardownVkColorBuffer(1));
        assert(f.destroyedImages == 1 && !f.frees && !f.waits);
    }
    for (auto failure : {Fixture::Allocate, Fixture::Export}) {
        Fixture f;
        f.failure = failure;
        assert(f.create() && !f.dupColorBufferExtMemoryHandle(1));
        assert(!f.binds && !f.closes && f.frees == (failure == Fixture::Export));
        f.failure = Fixture::None;
        assert(f.dupColorBufferExtMemoryHandle(1) == 33 && f.attempts == 2 && f.binds == 1);
        assert(f.teardownVkColorBuffer(1) && f.closes == 1 && f.waits == 1);
        assert(f.frees == 1 + (failure == Fixture::Export));
    }
    for (auto failure : {Fixture::Bind, Fixture::View}) {
        Fixture f;
        f.failure = failure;
        assert(f.create() && !f.getColorBufferInfo(1));
        assert(!f.dupColorBufferExtMemoryHandle(1) && !f.getColorBufferInfo(1));
        assert(!f.getColorBufferAllocationInfoLocked(1, nullptr, nullptr, nullptr, nullptr));
        assert(f.teardownVkColorBuffer(1) && !f.teardownVkColorBuffer(1));
        assert(f.attempts == 1 && f.binds == 1 && f.frees == 1 && f.closes == 1);
        assert(f.destroyedImages == 1 && !f.destroyedViews && !f.waits);
    }
    for (bool dedicated : {true, false}) {
        Fixture f;
        f.useDedicated = dedicated;
        assert(f.create() && !f.attempts);
        std::vector<std::thread> threads;
        for (int i = 0; i < 32; ++i) {
            threads.emplace_back([&, i] {
                if (i % 2) assert(f.dupColorBufferExtMemoryHandle(1) == 33);
                else assert(f.getColorBufferInfo(1)->imageView == 44);
            });
        }
        for (auto& thread : threads) thread.join();
        assert(f.attempts == 1 && f.views == 1 && f.binds == 1);
        assert(f.teardownVkColorBuffer(1) && !f.getColorBufferInfo(1));
        assert(f.destroyedImages == 1 && f.destroyedViews == 1 && f.waits == 1);
        assert(f.frees == 1 && f.closes == 1);
    }
    puts("PASS: eager exclusions, unused, retry, failed binding/view, concurrent first access");
}
