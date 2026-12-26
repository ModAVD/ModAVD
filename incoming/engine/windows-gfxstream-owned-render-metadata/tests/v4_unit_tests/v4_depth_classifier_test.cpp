// SPDX-License-Identifier: Apache-2.0
// Black-box unit test for Gfxstream real depth pass classification, mobile
// depth flag stripping (TRANSIENT_ATTACHMENT / LAZILY_ALLOCATED), convention
// inference (Standard vs Reversed-Z), and 2D no-depth honest skip.
//
// Compiles standalone on Ubuntu (g++ -std=c++17) and Windows (clang-cl / cl).
// Once M2 lands host-depth-capture.h, compile with -DHAS_HOST_DEPTH_CAPTURE_HEADER=1
// and -I<gfxstream/host/vulkan> to also verify header integration directly.

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <vector>

#if defined(HAS_HOST_DEPTH_CAPTURE_HEADER) && HAS_HOST_DEPTH_CAPTURE_HEADER
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef VK_USE_PLATFORM_WIN32_KHR
#define VK_USE_PLATFORM_WIN32_KHR
#endif
#include <windows.h>
#endif
#include "host-depth-capture.h"
#endif

namespace {

int gFailures = 0;

#define EXPECT_TRUE(expr)                                                     \
    do {                                                                      \
        if (!(expr)) {                                                        \
            std::fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__,      \
                         #expr);                                              \
            ++gFailures;                                                      \
        }                                                                     \
    } while (0)

#define EXPECT_FALSE(expr) EXPECT_TRUE(!(expr))
#define EXPECT_EQ(a, b) EXPECT_TRUE((a) == (b))

// Minimal Vulkan constants matching vulkan_core.h for portable compilation.
constexpr uint32_t kVkFormatR8G8B8A8Unorm = 37;
constexpr uint32_t kVkFormatD16Unorm = 124;
constexpr uint32_t kVkFormatD32Sfloat = 126;
constexpr uint32_t kVkFormatD24UnormS8Uint = 129;
constexpr uint32_t kVkFormatD32SfloatS8Uint = 130;

constexpr uint32_t kVkUsageTransferSrcBit = 0x00000001;
constexpr uint32_t kVkUsageSampledBit = 0x00000004;
constexpr uint32_t kVkUsageDepthStencilAttachmentBit = 0x00000020;
constexpr uint32_t kVkUsageTransientAttachmentBit = 0x00000040;

constexpr uint32_t kVkMemDeviceLocalBit = 0x00000001;
constexpr uint32_t kVkMemLazilyAllocatedBit = 0x00000010;

constexpr uint32_t kVkStoreOpStore = 0;
constexpr uint32_t kVkStoreOpDontCare = 1;

constexpr uint32_t kVkCompareOpLess = 1;
constexpr uint32_t kVkCompareOpLessOrEqual = 3;
constexpr uint32_t kVkCompareOpGreater = 4;
constexpr uint32_t kVkCompareOpGreaterOrEqual = 6;

enum class DepthConvention { Unknown = 0, Standard = 1, Reversed = 2 };

struct DepthPassCandidate {
    uint64_t id = 0;
    uint32_t width = 0;
    uint32_t height = 0;
    uint32_t depthWriteDraws = 0;
    bool clearObserved = false;
    float clearDepth = 1.0f;
    uint32_t lessDraws = 0;
    uint32_t greaterDraws = 0;
    uint64_t ageMs = 0;
};

constexpr bool isDepthFormat(uint32_t fmt) noexcept {
    return fmt == kVkFormatD16Unorm || fmt == kVkFormatD32Sfloat ||
           fmt == kVkFormatD24UnormS8Uint || fmt == kVkFormatD32SfloatS8Uint;
}

constexpr bool shouldTrackDepthImage(uint32_t fmt, uint32_t w, uint32_t h) noexcept {
    return isDepthFormat(fmt) && w >= 320 && h >= 180;
}

constexpr uint32_t normalizeDepthImageUsage(uint32_t fmt, uint32_t w, uint32_t h,
                                            uint32_t usage) noexcept {
    if (!shouldTrackDepthImage(fmt, w, h)) return usage;
    // Strip TRANSIENT_ATTACHMENT_BIT to satisfy VUID-VkImageCreateInfo-usage-00963.
    usage &= ~kVkUsageTransientAttachmentBit;
    usage |= kVkUsageSampledBit | kVkUsageTransferSrcBit;
    return usage;
}

constexpr uint32_t normalizeDepthMemoryProperties(uint32_t props) noexcept {
    return props & ~kVkMemLazilyAllocatedBit;
}

constexpr uint32_t normalizeDepthStoreOp(bool isTrackedDepth, uint32_t storeOp) noexcept {
    return isTrackedDepth ? kVkStoreOpStore : storeOp;
}

inline bool aspectCompatibleWithDisplay(uint32_t srcW, uint32_t srcH,
                                        uint32_t dispW, uint32_t dispH,
                                        int zRot90Steps) noexcept {
    if (srcW == 0 || srcH == 0 || dispW == 0 || dispH == 0) return false;
    const bool swap = (zRot90Steps & 1) != 0;
    const double effW = static_cast<double>(swap ? srcH : srcW);
    const double effH = static_cast<double>(swap ? srcW : srcH);
    const double srcAspect = effW / effH;
    const double dispAspect = static_cast<double>(dispW) / static_cast<double>(dispH);
    return std::fabs(srcAspect - dispAspect) <= 0.35;
}

inline bool isAcceptablePrimaryDepthPass(const DepthPassCandidate& p,
                                         uint32_t dispW, uint32_t dispH,
                                         int zRot90Steps) noexcept {
    if (p.depthWriteDraws == 0 || p.width < 320 || p.height < 180) return false;
    if (p.ageMs > 150) return false;
    // Reject square shadow maps (< 2048).
    if (p.width == p.height && p.width < 2048) return false;
    if (!aspectCompatibleWithDisplay(p.width, p.height, dispW, dispH, zRot90Steps)) return false;
    return true;
}

inline const DepthPassCandidate* selectPrimaryDepthPass(
    const std::vector<DepthPassCandidate>& passes,
    uint32_t dispW, uint32_t dispH, int zRot90Steps) noexcept {
    const DepthPassCandidate* best = nullptr;
    for (const auto& p : passes) {
        if (!isAcceptablePrimaryDepthPass(p, dispW, dispH, zRot90Steps)) continue;
        if (!best) {
            best = &p;
            continue;
        }
        if (p.depthWriteDraws != best->depthWriteDraws) {
            if (p.depthWriteDraws > best->depthWriteDraws) best = &p;
            continue;
        }
        const uint64_t dispPixels = uint64_t(dispW) * dispH;
        const uint64_t pPixels = uint64_t(p.width) * p.height;
        const uint64_t bPixels = uint64_t(best->width) * best->height;
        const uint64_t pDiff = pPixels > dispPixels ? pPixels - dispPixels : dispPixels - pPixels;
        const uint64_t bDiff = bPixels > dispPixels ? bPixels - dispPixels : dispPixels - bPixels;
        if (pDiff < bDiff) best = &p;
    }
    return best;
}

constexpr DepthConvention inferDepthConvention(const DepthPassCandidate& p) noexcept {
    if (p.clearObserved) {
        if (p.clearDepth <= 0.05f) return DepthConvention::Reversed;
        if (p.clearDepth >= 0.95f) return DepthConvention::Standard;
    }
    if (p.greaterDraws > p.lessDraws) return DepthConvention::Reversed;
    if (p.lessDraws > p.greaterDraws) return DepthConvention::Standard;
    return DepthConvention::Unknown;
}

void testMobileFlagStripping() {
    for (uint32_t fmt : {kVkFormatD32Sfloat, kVkFormatD32SfloatS8Uint,
                         kVkFormatD24UnormS8Uint, kVkFormatD16Unorm}) {
        const uint32_t orig = kVkUsageDepthStencilAttachmentBit | kVkUsageTransientAttachmentBit;
        const uint32_t norm = normalizeDepthImageUsage(fmt, 1382, 778, orig);
        EXPECT_FALSE((norm & kVkUsageTransientAttachmentBit) != 0);
        EXPECT_TRUE((norm & kVkUsageSampledBit) != 0);
        EXPECT_TRUE((norm & kVkUsageTransferSrcBit) != 0);
        EXPECT_TRUE((norm & kVkUsageDepthStencilAttachmentBit) != 0);
    }

    // Non-depth and small (<320x180) textures must remain untouched.
    const uint32_t smallOrig = kVkUsageDepthStencilAttachmentBit | kVkUsageTransientAttachmentBit;
    EXPECT_EQ(normalizeDepthImageUsage(kVkFormatD32Sfloat, 128, 128, smallOrig), smallOrig);
    EXPECT_EQ(normalizeDepthImageUsage(kVkFormatR8G8B8A8Unorm, 1920, 1080, smallOrig), smallOrig);

    // Lazily allocated memory bit stripped; storeOp forced to STORE.
    EXPECT_EQ(normalizeDepthMemoryProperties(kVkMemDeviceLocalBit | kVkMemLazilyAllocatedBit),
              kVkMemDeviceLocalBit);
    EXPECT_EQ(normalizeDepthStoreOp(true, kVkStoreOpDontCare), kVkStoreOpStore);
    EXPECT_EQ(normalizeDepthStoreOp(false, kVkStoreOpDontCare), kVkStoreOpDontCare);
}

void testPrimaryPassSelectionAndShadowRejection() {
    // Typical Endfield scene: 1024x1024 shadow map with many draws, 320x180 bloom/DOF,
    // 0-draw UI pass, and 1382x778 primary 3D scene pass against 1920x1080 display.
    const std::vector<DepthPassCandidate> passes = {
        {1, 1024, 1024, 120, true, 1.0f, 120, 0, 2},   // shadow map -> reject
        {2, 1920, 1080, 0, true, 1.0f, 0, 0, 2},       // 0 depthWriteDraws -> reject
        {3, 320, 180, 8, true, 0.0f, 0, 8, 2},         // low-res auxiliary pass
        {4, 1382, 778, 64, true, 0.0f, 0, 64, 2},      // primary 3D scene pass
        {5, 512, 1024, 90, true, 0.0f, 0, 90, 2},      // aspect mismatch -> reject
    };

    const auto* selected = selectPrimaryDepthPass(passes, 1920, 1080, 0);
    EXPECT_TRUE(selected != nullptr);
    if (selected) {
        EXPECT_EQ(selected->id, 4u);
        EXPECT_EQ(selected->width, 1382u);
        EXPECT_EQ(selected->height, 778u);
        EXPECT_EQ(inferDepthConvention(*selected), DepthConvention::Reversed);
    }

    // Rotated display (zRot = 1 => 90 degrees): pre-rotation 1382x778 becomes 778x1382,
    // matching 1080x1920 portrait display.
    const std::vector<DepthPassCandidate> rotatedPasses = {
        {10, 1382, 778, 48, true, 0.0f, 0, 48, 3},
        {11, 1024, 1024, 80, true, 1.0f, 80, 0, 3},
    };
    const auto* rotSelected = selectPrimaryDepthPass(rotatedPasses, 1080, 1920, 1);
    EXPECT_TRUE(rotSelected != nullptr);
    if (rotSelected) EXPECT_EQ(rotSelected->id, 10u);

    // 2D launcher / stale depth (>150 ms) must return nullptr (emit no V4 bundle).
    const std::vector<DepthPassCandidate> staleOnly = {
        {20, 1382, 778, 50, true, 0.0f, 0, 50, 151},
    };
    EXPECT_TRUE(selectPrimaryDepthPass(staleOnly, 1920, 1080, 0) == nullptr);
    EXPECT_TRUE(selectPrimaryDepthPass({}, 1920, 1080, 0) == nullptr);
}

void testConventionInference() {
    DepthPassCandidate revByClear{1, 1280, 720, 10, true, 0.0f, 0, 0, 1};
    EXPECT_EQ(inferDepthConvention(revByClear), DepthConvention::Reversed);

    DepthPassCandidate stdByClear{2, 1280, 720, 10, true, 1.0f, 0, 0, 1};
    EXPECT_EQ(inferDepthConvention(stdByClear), DepthConvention::Standard);

    DepthPassCandidate revByCompare{3, 1280, 720, 10, false, 0.5f, 2, 18, 1};
    EXPECT_EQ(inferDepthConvention(revByCompare), DepthConvention::Reversed);

    DepthPassCandidate stdByCompare{4, 1280, 720, 10, false, 0.5f, 18, 2, 1};
    EXPECT_EQ(inferDepthConvention(stdByCompare), DepthConvention::Standard);
}

#if defined(HAS_HOST_DEPTH_CAPTURE_HEADER) && HAS_HOST_DEPTH_CAPTURE_HEADER
void testM2HostDepthCaptureClassifier() {
    namespace dc = gfxstream::host::vk::depth_classifier;
    using DC = modavd::capture_v4::DepthConvention;

    // 1. Mobile depth flag stripping (TRANSIENT_ATTACHMENT_BIT) + SAMPLED/TRANSFER_SRC
    for (VkFormat fmt : {VK_FORMAT_D32_SFLOAT, VK_FORMAT_D32_SFLOAT_S8_UINT,
                         VK_FORMAT_D24_UNORM_S8_UINT, VK_FORMAT_D16_UNORM}) {
        VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
        ci.imageType = VK_IMAGE_TYPE_2D;
        ci.format = fmt;
        ci.extent = {1382, 778, 1};
        ci.samples = VK_SAMPLE_COUNT_1_BIT;
        ci.usage = VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT | VK_IMAGE_USAGE_TRANSIENT_ATTACHMENT_BIT;
        EXPECT_TRUE(dc::prepareTrackedDepthImageCreateInfo(ci));
        EXPECT_EQ(ci.usage & VK_IMAGE_USAGE_TRANSIENT_ATTACHMENT_BIT, 0u);
        EXPECT_TRUE((ci.usage & VK_IMAGE_USAGE_SAMPLED_BIT) != 0u);
        EXPECT_TRUE((ci.usage & VK_IMAGE_USAGE_TRANSFER_SRC_BIT) != 0u);
    }

    // Small (< 320x180) and color formats remain unmodified.
    {
        VkImageCreateInfo small{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
        small.imageType = VK_IMAGE_TYPE_2D;
        small.format = VK_FORMAT_D32_SFLOAT;
        small.extent = {128, 128, 1};
        small.samples = VK_SAMPLE_COUNT_1_BIT;
        small.usage = VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT | VK_IMAGE_USAGE_TRANSIENT_ATTACHMENT_BIT;
        EXPECT_FALSE(dc::prepareTrackedDepthImageCreateInfo(small));
        EXPECT_TRUE((small.usage & VK_IMAGE_USAGE_TRANSIENT_ATTACHMENT_BIT) != 0u);

        VkImageCreateInfo color{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
        color.imageType = VK_IMAGE_TYPE_2D;
        color.format = VK_FORMAT_R8G8B8A8_UNORM;
        color.extent = {1920, 1080, 1};
        color.samples = VK_SAMPLE_COUNT_1_BIT;
        color.usage = VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_TRANSIENT_ATTACHMENT_BIT;
        EXPECT_FALSE(dc::prepareTrackedDepthImageCreateInfo(color));
        EXPECT_TRUE((color.usage & VK_IMAGE_USAGE_TRANSIENT_ATTACHMENT_BIT) != 0u);
    }

    // 2. LAZILY_ALLOCATED_BIT stripping + stencil barrier aspect helper
    EXPECT_EQ(dc::sanitizeDepthMemoryPropertyFlags(
                  VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT | VK_MEMORY_PROPERTY_LAZILY_ALLOCATED_BIT),
              VkMemoryPropertyFlags(VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT));
    EXPECT_EQ(dc::depthImageBarrierAspects(VK_FORMAT_D32_SFLOAT),
              VkImageAspectFlags(VK_IMAGE_ASPECT_DEPTH_BIT));
    EXPECT_EQ(dc::depthImageBarrierAspects(VK_FORMAT_D24_UNORM_S8_UINT),
              VkImageAspectFlags(VK_IMAGE_ASPECT_DEPTH_BIT | VK_IMAGE_ASPECT_STENCIL_BIT));

    // 3. Primary 3D pass selection: reject square shadow map, 0 depthWriteDraws, aspect mismatch;
    //    prefer Endfield 1382x778 Reversed-Z scene.
    dc::DepthPassCandidate shadow{};
    shadow.width = 1024;
    shadow.height = 1024;
    shadow.depthWriteDraws = 500;
    shadow.hasDepthClear = true;
    shadow.depthClearValue = 1.0f;
    shadow.hasCompareOp = true;
    shadow.compareOp = VK_COMPARE_OP_LESS_OR_EQUAL;

    dc::DepthPassCandidate noWrites{};
    noWrites.width = 1920;
    noWrites.height = 1080;
    noWrites.depthWriteDraws = 0;
    noWrites.hasCompareOp = true;
    noWrites.compareOp = VK_COMPARE_OP_LESS;

    dc::DepthPassCandidate badAspect{};
    badAspect.width = 512;
    badAspect.height = 1024;
    badAspect.depthWriteDraws = 300;
    badAspect.hasDepthClear = true;
    badAspect.depthClearValue = 0.0f;
    badAspect.hasCompareOp = true;
    badAspect.compareOp = VK_COMPARE_OP_GREATER;

    dc::DepthPassCandidate auxPass{};
    auxPass.width = 320;
    auxPass.height = 180;
    auxPass.depthWriteDraws = 10;
    auxPass.hasDepthClear = true;
    auxPass.depthClearValue = 0.0f;
    auxPass.hasCompareOp = true;
    auxPass.compareOp = VK_COMPARE_OP_GREATER_OR_EQUAL;

    dc::DepthPassCandidate endfieldMain{};
    endfieldMain.width = 1382;
    endfieldMain.height = 778;
    endfieldMain.depthWriteDraws = 180;
    endfieldMain.hasDepthClear = true;
    endfieldMain.depthClearValue = 0.0f;
    endfieldMain.hasCompareOp = true;
    endfieldMain.compareOp = VK_COMPARE_OP_GREATER_OR_EQUAL;

    const dc::DepthPassCandidate cands[5] = {shadow, noWrites, badAspect, auxPass, endfieldMain};
    dc::DepthPassSelectionResult sel{};
    const int bestIdx = dc::selectPrimaryDepthCandidate(cands, 5, 1920, 1080, 0, &sel);
    EXPECT_EQ(bestIdx, 4);
    EXPECT_TRUE(sel.accepted);
    EXPECT_EQ(sel.convention, DC::Reversed);
    EXPECT_TRUE(sel.depthClearObserved);

    // 4. zRot 90/270 rotation aspect matching
    dc::DepthPassCandidate rotCand{};
    rotCand.width = 778;
    rotCand.height = 1382;
    rotCand.depthWriteDraws = 60;
    rotCand.hasDepthClear = true;
    rotCand.depthClearValue = 1.0f;
    rotCand.hasCompareOp = true;
    rotCand.compareOp = VK_COMPARE_OP_LESS;

    const auto r90 = dc::classifyDepthCandidate(rotCand, 1920, 1080, 90);
    EXPECT_TRUE(r90.accepted);
    EXPECT_EQ(r90.convention, DC::Standard);
    const auto r270 = dc::classifyDepthCandidate(rotCand, 1920, 1080, 270);
    EXPECT_TRUE(r270.accepted);
    EXPECT_FALSE(dc::classifyDepthCandidate(rotCand, 1920, 1080, 0).accepted);

    // 5. 2D no-depth skip: 0 candidates or only 0-draw passes -> -1
    EXPECT_EQ(dc::selectPrimaryDepthCandidate(nullptr, 0, 1920, 1080, 0), -1);
    EXPECT_EQ(dc::selectPrimaryDepthCandidate(&noWrites, 1, 1920, 1080, 0), -1);
}
#endif

}  // namespace

int main() {
    testMobileFlagStripping();
    testPrimaryPassSelectionAndShadowRejection();
    testConventionInference();
#if defined(HAS_HOST_DEPTH_CAPTURE_HEADER) && HAS_HOST_DEPTH_CAPTURE_HEADER
    testM2HostDepthCaptureClassifier();
#endif
    if (gFailures == 0) {
        std::printf("v4_depth_classifier_test: ALL PASSED\n");
        return 0;
    }
    std::fprintf(stderr, "v4_depth_classifier_test: %d FAILURE(S)\n", gFailures);
    return 1;
}
