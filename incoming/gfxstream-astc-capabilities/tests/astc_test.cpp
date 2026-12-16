#include "astc_bc3_policy.h"

#include <cassert>
#include <cstdio>

using namespace gfxstream::host::vk;

#define TEST(suite, name) static void name()
#define EXPECT_EQ(a, b) assert((a) == (b))
#define EXPECT_NE(a, b) assert((a) != (b))
#define EXPECT_TRUE(a) assert(a)
#define EXPECT_FALSE(a) assert(!(a))
#include "astc_cases.inc"

static void checkFormatQueries() {
    constexpr VkFormat format = VK_FORMAT_BC3_SRGB_BLOCK;
    constexpr VkFormatFeatureFlags sampled = VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT;
    constexpr VkFormatFeatureFlags minmax = VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_MINMAX_BIT;
    constexpr VkFormatFeatureFlags2 high = VK_FORMAT_FEATURE_2_HOST_IMAGE_TRANSFER_BIT;
    constexpr VkFormatFeatureFlags2 optional = VK_FORMAT_FEATURE_2_SAMPLED_IMAGE_DEPTH_COMPARISON_BIT;
    // ASTC without transcode and ETC2 reach the masks without a second
    // query. Only optimal tiling may advertise linear filtering.
    constexpr VkFormatFeatureFlags linear = VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT;
    constexpr VkFormatFeatureFlags src = sampled | linear | minmax;
    constexpr VkFormatFeatureFlags2 wide = src | high | (VkFormatFeatureFlags2{1} << 63) |
        VK_FORMAT_FEATURE_2_STORAGE_WRITE_WITHOUT_FORMAT_BIT | VK_FORMAT_FEATURE_2_STORAGE_IMAGE_BIT;
    VkFormatProperties3 raw = {VK_STRUCTURE_TYPE_FORMAT_PROPERTIES_3, nullptr, wide, wide, wide};
    VkFormatProperties2 plain = {VK_STRUCTURE_TYPE_FORMAT_PROPERTIES_2, &raw, {src, src, src}};
    maskFormatPropertiesForEmulatedTextures(&plain);
    maskFormatPropertiesForUnsupportedExtensions(&plain);
    assert(plain.formatProperties.linearTilingFeatures == sampled);
    assert(plain.formatProperties.optimalTilingFeatures == (sampled | linear));
    assert(plain.formatProperties.bufferFeatures == sampled);
    assert(raw.linearTilingFeatures == (sampled | high));
    assert(raw.optimalTilingFeatures == (sampled | linear | high));
    assert(raw.bufferFeatures == sampled);

    VkFormatProperties legacy = {1, sampled | minmax, 2};
    intersectFormatProperties(&legacy, VK_NULL_HANDLE, format,
                              [&](VkPhysicalDevice, VkFormat f, VkFormatProperties* out) {
                                  assert(f == format);
                                  out->optimalTilingFeatures = sampled;
                              });
    assert(legacy.optimalTilingFeatures == sampled);
    assert(legacy.linearTilingFeatures == 1 && legacy.bufferFeatures == 2);

    for (bool with3 : {false, true}) {
        for (bool hasMinmax : {false, true}) {
            VkFormatProperties3 extended = {VK_STRUCTURE_TYPE_FORMAT_PROPERTIES_3, nullptr,
                                             3, sampled | minmax | high | optional, 4};
            VkBaseOutStructure extra = {VK_STRUCTURE_TYPE_MAX_ENUM,
                with3 ? reinterpret_cast<VkBaseOutStructure*>(&extended) : nullptr};
            VkFormatProperties2 props = {VK_STRUCTURE_TYPE_FORMAT_PROPERTIES_2, &extra,
                                         {1, sampled | minmax, 2}};
            unsigned calls = 0;
            const VkFormatFeatureFlags supported = hasMinmax ? sampled | minmax : sampled;
            auto query = [&](VkPhysicalDevice, VkFormat f, VkFormatProperties2* out) {
                ++calls;
                assert(f == format && out != &props);
                assert(out->sType == VK_STRUCTURE_TYPE_FORMAT_PROPERTIES_2);
                out->formatProperties.optimalTilingFeatures = supported;
                if (with3) {
                    auto* chain = static_cast<VkFormatProperties3*>(out->pNext);
                    assert(chain && chain != &extended && !chain->pNext);
                    assert(chain->sType == VK_STRUCTURE_TYPE_FORMAT_PROPERTIES_3);
                    chain->optimalTilingFeatures = supported | high;
                } else {
                    assert(!out->pNext);
                }
            };
            intersectFormatProperties(&props, VK_NULL_HANDLE, format, query);
            assert(calls == 1 && props.pNext == &extra);
            assert(props.formatProperties.optimalTilingFeatures == supported);
            assert(props.formatProperties.linearTilingFeatures == 1);
            assert(props.formatProperties.bufferFeatures == 2);
            maskFormatPropertiesForEmulatedTextures(&props);
            maskFormatPropertiesForUnsupportedExtensions(&props);
            assert(props.formatProperties.optimalTilingFeatures == sampled);
            if (with3) {
                assert(extra.pNext == reinterpret_cast<VkBaseOutStructure*>(&extended));
                assert(extended.optimalTilingFeatures == (sampled | high));
                assert(extended.linearTilingFeatures == sampled && !extended.bufferFeatures);
            }
        }
    }
}

int main() {
    Resolve();
    ModeLine();
    ImageDescFromCreateInfo();
    checkFormatQueries();
    std::puts("ASTC startup, external memory and format queries passed");
}
