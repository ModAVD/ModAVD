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
    VkDeviceMemory backing = VK_NULL_HANDLE;
    ASSERT_EQ(VK_SUCCESS, mState->on_vkAllocateMemory(&mPool, call, mBoxedDevice, &ai, nullptr, &backing));
    backing = unbox_VkDeviceMemory(Boxed<VkDeviceMemory>(backing));
    ASSERT_EQ(VK_SUCCESS, mState->on_vkBindImageMemory(
        &mPool, call, mBoxedDevice, images[0], backing, 0));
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
    EXPECT_NE(log.find("bound=1 exactAllocationBytes=" + std::to_string(req.size)),
              std::string::npos);
    ::testing::internal::CaptureStderr();
    const auto result = mState->on_vkAllocateMemory(&mPool, call, mBoxedDevice, &ai, nullptr, &memory);
    const auto retry = ::testing::internal::GetCapturedStderr();
    EXPECT_EQ(retry.find("Vulkan OOM"), std::string::npos);
    ASSERT_EQ(VK_SUCCESS, result);
    for (int i = 0; i < 2; ++i) {
        mState->on_vkDestroyImage(&mPool, call, mBoxedDevice, images[i], nullptr);
    }
    mState->on_vkFreeMemory(&mPool, call, mBoxedDevice, backing, nullptr);
    mState->on_vkFreeMemory(&mPool, call, mBoxedDevice,
                            unbox_VkDeviceMemory(Boxed<VkDeviceMemory>(memory)), nullptr);
}

TEST_F(VulkanPressureTest, FailedMipDoesNotReachMemoryQueryOrLeakEarlierImages) {
    mVkEmu->initFeatures({.guestVulkanOnly = true, .enableProtectedMemoryEmulation = false});
    ASSERT_NO_FATAL_FAILURE(createInstanceAndDevice());
    auto* vk = dispatch_VkDevice(Boxed<VkDevice>(mBoxedDevice));
    const auto physical = unbox_VkPhysicalDevice(Boxed<VkPhysicalDevice>(mBoxedPhysDev));
    VkPhysicalDeviceFeatures features{};
    dispatch_VkInstance(Boxed<VkInstance>(mBoxedInstance))->vkGetPhysicalDeviceFeatures(
        physical, &features);
    if (features.textureCompressionASTC_LDR) GTEST_SKIP() << "Native ASTC";
    const VkImageCreateInfo ci = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,
        .imageType = VK_IMAGE_TYPE_2D,
        .format = VK_FORMAT_ASTC_6x6_UNORM_BLOCK,
        .extent = {256, 256, 1},
        .mipLevels = 3,
        .arrayLayers = 1,
        .samples = VK_SAMPLE_COUNT_1_BIT,
        .tiling = VK_IMAGE_TILING_OPTIMAL,
        .usage = VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT,
    };
    static int creates, queries, destroys;
    static VkImage created[2];
    const auto saved = *vk;
    vk->vkCreateImage = [](VkDevice, const VkImageCreateInfo*, const VkAllocationCallbacks*,
                           VkImage* image) {
        ++creates;
        if (creates >= 3) {
            *image = VK_NULL_HANDLE;
            return VK_ERROR_OUT_OF_DEVICE_MEMORY;
        }
        *image = (VkImage)(uintptr_t)creates;
        created[creates - 1] = *image;
        return VK_SUCCESS;
    };
    vk->vkGetImageMemoryRequirements = [](VkDevice, VkImage, VkMemoryRequirements* req) {
        ++queries;
        *req = {4096, 256, 1};
    };
    vk->vkDestroyImage = [](VkDevice, VkImage image, const VkAllocationCallbacks*) {
        ++destroys;
        if (image && created[0] == image) created[0] = VK_NULL_HANDLE;
        else if (image && created[1] == image) created[1] = VK_NULL_HANDLE;
        else ADD_FAILURE() << "Destroyed invalid image";
    };
    vk->vkGetDeviceImageMemoryRequirements =
        [](VkDevice, const VkDeviceImageMemoryRequirements*, VkMemoryRequirements2* req) {
            req->memoryRequirements = {1234, 256, 1};
        };
    for (bool temporary : {false, true}) {
        creates = queries = destroys = 0;
        if (temporary) {
            VkDeviceImageMemoryRequirements query{
                .sType = VK_STRUCTURE_TYPE_DEVICE_IMAGE_MEMORY_REQUIREMENTS, .pCreateInfo = &ci};
            VkMemoryRequirements2 req{.sType = VK_STRUCTURE_TYPE_MEMORY_REQUIREMENTS_2};
            mState->on_vkGetDeviceImageMemoryRequirements(
                &mPool, kInvalidSnapshotApiCallHandle, mBoxedDevice, &query, &req);
            EXPECT_EQ(req.memoryRequirements.memoryTypeBits, 0u);
        } else {
            VkImage image = VK_NULL_HANDLE;
            const auto result = mState->on_vkCreateImage(&mPool, kInvalidSnapshotApiCallHandle,
                                                          mBoxedDevice, &ci, nullptr, &image);
            EXPECT_EQ(result, VK_ERROR_OUT_OF_DEVICE_MEMORY);
            EXPECT_EQ(image, VK_NULL_HANDLE);
            if (result == VK_SUCCESS) {
                mState->on_vkDestroyImage(&mPool, kInvalidSnapshotApiCallHandle, mBoxedDevice,
                                          unbox_VkImage(Boxed<VkImage>(image)), nullptr);
            }
        }
        EXPECT_EQ(creates, 3);
        EXPECT_EQ(queries, 0);
        EXPECT_EQ(destroys, 2);
        EXPECT_EQ(created[0], VK_NULL_HANDLE);
        EXPECT_EQ(created[1], VK_NULL_HANDLE);
    }
    *vk = saved;
}


}  // namespace
}  // namespace gfxstream::host::vk
