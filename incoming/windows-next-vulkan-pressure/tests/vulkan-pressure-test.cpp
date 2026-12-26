// Windows, with a GPU that emulates ASTC. Use this file in place of
// vk_decoder_global_state_unittest.cpp in the same test target. Run the
// VulkanPressureTest.* filter in a fresh process with the default ASTC mode.
#include "vk_decoder_global_state_unittest.cpp"

namespace gfxstream::host::vk {
namespace {
class VulkanPressureTest : public VkDecoderGlobalStateTest {
    void adjustFeatures(FeatureSet& features) override {
        features.VulkanAstcEmulation.setEnabled(true);
    }
};

TEST_F(VulkanPressureTest, ReportsLiveImagesOnceAndPreservesDriverError) {
    mVkEmu->initFeatures({.guestVulkanOnly = true, .enableProtectedMemoryEmulation = false});
    ASSERT_NO_FATAL_FAILURE(createInstanceAndDevice());
    const auto physical = unbox_VkPhysicalDevice(Boxed<VkPhysicalDevice>(mBoxedPhysDev));
    VkPhysicalDeviceFeatures features{};
    dispatch_VkInstance(Boxed<VkInstance>(mBoxedInstance))->vkGetPhysicalDeviceFeatures(
        physical, &features);
    if (features.textureCompressionASTC_LDR) GTEST_SKIP() << "Native ASTC";

    const VkImageCreateInfo ci = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,
        .imageType = VK_IMAGE_TYPE_2D,
        .format = VK_FORMAT_ASTC_8x8_UNORM_BLOCK,
        .extent = {2048, 2048, 1},
        .mipLevels = 1,
        .arrayLayers = 1,
        .samples = VK_SAMPLE_COUNT_1_BIT,
        .tiling = VK_IMAGE_TILING_OPTIMAL,
        .usage = VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT,
    };
    constexpr auto call = kInvalidSnapshotApiCallHandle;
    VkImage images[3]{};
    for (auto& image : images) {
        VkImage boxed = VK_NULL_HANDLE;
        ASSERT_EQ(VK_SUCCESS,
                  mState->on_vkCreateImage(&mPool, call, mBoxedDevice, &ci, nullptr, &boxed));
        image = unbox_VkImage(Boxed<VkImage>(boxed));
    }
    mState->on_vkDestroyImage(&mPool, call, mBoxedDevice, images[2], nullptr);
    VkMemoryRequirements req{};
    mState->on_vkGetImageMemoryRequirements(&mPool, call, mBoxedDevice, images[0], &req);
    ASSERT_GT(req.size, 0u);
    ASSERT_NE(req.memoryTypeBits, 0u);
    uint32_t type = 0;
    while (!(req.memoryTypeBits & (1u << type))) ++type;
    const VkMemoryAllocateInfo ai = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
        .allocationSize = req.size,
        .memoryTypeIndex = type,
    };
    auto* vk = dispatch_VkDevice(Boxed<VkDevice>(mBoxedDevice));
    const auto realAllocate = vk->vkAllocateMemory;
    vk->vkAllocateMemory = [](VkDevice, const VkMemoryAllocateInfo*, const VkAllocationCallbacks*,
                              VkDeviceMemory*) { return VK_ERROR_OUT_OF_DEVICE_MEMORY; };
    VkDeviceMemory memory = VK_NULL_HANDLE;
    ::testing::internal::CaptureStderr();
    for (int attempt = 0; attempt < 3; ++attempt) {
        EXPECT_EQ(VK_ERROR_OUT_OF_DEVICE_MEMORY,
                  mState->on_vkAllocateMemory(&mPool, call, mBoxedDevice, &ai, nullptr, &memory));
    }
    vk->vkAllocateMemory = realAllocate;
    const auto log = ::testing::internal::GetCapturedStderr();
    EXPECT_EQ(VK_NULL_HANDLE, memory);
    EXPECT_NE(log.find("Vulkan OOM: source=guest result=-2"), std::string::npos);
    EXPECT_NE(log.find("commitLimit="), std::string::npos);
    EXPECT_EQ(log.find("commitLimit="), log.rfind("commitLimit="));
    EXPECT_NE(log.find("privateBytes="), std::string::npos);
    EXPECT_NE(log.find("format=VK_FORMAT_ASTC_8x8_UNORM_BLOCK images=2 requiredBytes=" +
                       std::to_string(2 * req.size)), std::string::npos);
    ::testing::internal::CaptureStderr();
    const auto result = mState->on_vkAllocateMemory(&mPool, call, mBoxedDevice, &ai, nullptr, &memory);
    const auto retry = ::testing::internal::GetCapturedStderr();
    EXPECT_EQ(retry.find("Vulkan OOM"), std::string::npos);
    ASSERT_EQ(VK_SUCCESS, result);
    for (int i = 0; i < 2; ++i) {
        mState->on_vkDestroyImage(&mPool, call, mBoxedDevice, images[i], nullptr);
    }
    mState->on_vkFreeMemory(&mPool, call, mBoxedDevice,
                            unbox_VkDeviceMemory(Boxed<VkDeviceMemory>(memory)), nullptr);
}
}  // namespace
}  // namespace gfxstream::host::vk
