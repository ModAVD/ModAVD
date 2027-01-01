// Windows x64, with at least 264 MiB free in the DXGI local budget.
// Compile this file in place of vk_decoder_global_state_unittest.cpp
// and run the GuestMemoryBudgetTest.* filter with VK_EXT_memory_budget.
#include "vk_decoder_global_state_unittest.cpp"

namespace gfxstream::host::vk {
namespace {

class GuestMemoryBudgetTest : public VkDecoderGlobalStateTest {
   protected:
    // Each test sets the environment before VkEmulation::create.
    void SetUp() override {}

    void checkBudget(const std::string& setting, bool enabled);
};

void GuestMemoryBudgetTest::checkBudget(const std::string& setting, bool enabled) {
    constexpr auto key = "ANDROID_EMU_VK_VRAM_GUARD";
    const auto original = gfxstream::base::getEnvironmentVariable(key);
    gfxstream::base::setEnvironmentVariable(key, setting);
    VkDecoderGlobalStateTest::SetUp();
    gfxstream::base::setEnvironmentVariable(key, original);
    if (HasFatalFailure()) return;

    mVkEmu->initFeatures({.guestVulkanOnly = true});
    ASSERT_NO_FATAL_FAILURE(createInstanceAndDevice());
    constexpr auto call = kInvalidSnapshotApiCallHandle;
    constexpr VkDeviceSize MiB = 1024 * 1024;
    VkPhysicalDeviceMemoryProperties props{};
    mState->on_vkGetPhysicalDeviceMemoryProperties(&mPool, call, mBoxedPhysDev, &props);
    uint32_t type = 0;
    while (type < props.memoryTypeCount &&
           !(props.memoryTypes[type].propertyFlags & VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT)) {
        ++type;
    }
    ASSERT_LT(type, props.memoryTypeCount);
    auto* ivk = mVkEmu->getInstanceDispatch();
    auto* vk = dispatch_VkDevice(Boxed<VkDevice>(mBoxedDevice));
    static PFN_vkGetPhysicalDeviceMemoryProperties2 query;
    query = ivk->vkGetPhysicalDeviceMemoryProperties2;
    ASSERT_NE(nullptr, query);
    static VkDeviceSize usage;
    static VkDeviceSize budget;
    static uint32_t targetHeap;
    static int driverCalls;
    static int preflightQueries;
    targetHeap = props.memoryTypes[type].heapIndex;
    driverCalls = 0;
    preflightQueries = 0;
    budget = 1024 * MiB;
    usage = 954 * MiB;
    ivk->vkGetPhysicalDeviceMemoryProperties2 = [](VkPhysicalDevice pd,
                                                   VkPhysicalDeviceMemoryProperties2* info) {
        query(pd, info);
        auto* ext = static_cast<VkPhysicalDeviceMemoryBudgetPropertiesEXT*>(info->pNext);
        if (!ext || ext->sType != VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MEMORY_BUDGET_PROPERTIES_EXT) {
            return;
        }
        // The original OOM diagnostics can also query budgets after the driver fails.
        if (!driverCalls) ++preflightQueries;
        for (uint32_t i = 0; i < info->memoryProperties.memoryHeapCount; ++i) {
            ext->heapBudget[i] = budget;
            ext->heapUsage[i] = i == targetHeap ? usage : budget;
        }
    };
    const auto allocate = vk->vkAllocateMemory;
    vk->vkAllocateMemory = [](VkDevice, const VkMemoryAllocateInfo*, const VkAllocationCallbacks*,
                              VkDeviceMemory*) {
        ++driverCalls;
        return VK_ERROR_OUT_OF_HOST_MEMORY;
    };
    auto request = [&](VkDeviceSize size) {
        const VkMemoryAllocateInfo ai = {.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
                                         .allocationSize = size, .memoryTypeIndex = type};
        VkDeviceMemory memory = VK_NULL_HANDLE;
        return mState->on_vkAllocateMemory(&mPool, call, mBoxedDevice, &ai, nullptr, &memory);
    };
    // Changing the environment after initialization must not affect this instance.
    gfxstream::base::setEnvironmentVariable(key, enabled ? "0" : "1");
    ::testing::internal::CaptureStderr();
    const auto first = request(8 * MiB);
    const auto log = ::testing::internal::GetCapturedStderr();
    gfxstream::base::setEnvironmentVariable(key, original);
    if (!enabled) {
        EXPECT_EQ(VK_ERROR_OUT_OF_HOST_MEMORY, first);
        EXPECT_EQ(0, preflightQueries);
        EXPECT_EQ(1, driverCalls);
        EXPECT_EQ(log.find("Guest allocation rejected"), std::string::npos);
        EXPECT_NE(log.find("vkAllocateMemory failed:"), std::string::npos);
    } else {
        EXPECT_EQ(VK_ERROR_OUT_OF_DEVICE_MEMORY, first);
        EXPECT_EQ(1, preflightQueries);
        EXPECT_EQ(log.find("Vulkan OOM:"), std::string::npos);
        EXPECT_EQ(0, driverCalls);
    }
    if (setting.empty()) {
        EXPECT_EQ(VK_ERROR_OUT_OF_DEVICE_MEMORY, request(8 * MiB));
        EXPECT_EQ(VK_ERROR_OUT_OF_DEVICE_MEMORY, request(8 * MiB));
        usage = budget + MiB;
        EXPECT_EQ(VK_ERROR_OUT_OF_DEVICE_MEMORY, request(4 * MiB));
        EXPECT_EQ(0, driverCalls);
        EXPECT_EQ(VK_ERROR_OUT_OF_HOST_MEMORY, request(MiB));
        // Other heaps remain full. The target heap has exactly 8 MiB above the reserve.
        usage = 952 * MiB;
        EXPECT_EQ(VK_ERROR_OUT_OF_HOST_MEMORY, request(8 * MiB));
        budget = 8192 * MiB;
        usage = budget - 264 * MiB;
        EXPECT_EQ(VK_ERROR_OUT_OF_HOST_MEMORY, request(8 * MiB));
        usage += 1;
        EXPECT_EQ(VK_ERROR_OUT_OF_DEVICE_MEMORY, request(8 * MiB));
        budget = 0;
        EXPECT_EQ(VK_ERROR_OUT_OF_HOST_MEMORY, request(8 * MiB));
        EXPECT_EQ(4, driverCalls);
    }
    ivk->vkGetPhysicalDeviceMemoryProperties2 = query;
    vk->vkAllocateMemory = allocate;
}

TEST_F(GuestMemoryBudgetTest, LeavesRoomForCompositionAndRecoversOnRetry) {
    checkBudget("", true);
}

TEST_F(GuestMemoryBudgetTest, ZeroBypassesGuardAndPreservesDriverFailures) {
    checkBudget("0", false);
}

TEST_F(GuestMemoryBudgetTest, OneEnablesGuard) { checkBudget("1", true); }

TEST_F(GuestMemoryBudgetTest, OnlyExactZeroDisablesGuard) { checkBudget("00", true); }

}  // namespace
}  // namespace gfxstream::host::vk
