// SPDX-License-Identifier: Apache-2.0
// Black-box projection & sl::Constants validation test.
// Links directly against official Streamline SDK 2.14.16 headers when
// -DHAS_STREAMLINE_SDK=1 is provided; also includes a self-contained fallback
// mode for platform-independent CI builds.

#include <cmath>
#include <cstdio>

#if defined(HAS_STREAMLINE_SDK) && HAS_STREAMLINE_SDK
#include "sl.h"
#include "sl_consts.h"
#include "sl_matrix_helpers.h"
#if defined(HAS_HOST_V4_CONSTANTS) && HAS_HOST_V4_CONSTANTS
#include "host-v4-constants.h"
#endif
#else
#include <cstdint>
namespace sl {
constexpr float INVALID_FLOAT = 3.40282346638528859811704183484516925440e38f;
struct float2 { float x = INVALID_FLOAT, y = INVALID_FLOAT; float2() = default; float2(float a, float b) : x(a), y(b) {} };
struct float3 { float x = INVALID_FLOAT, y = INVALID_FLOAT, z = INVALID_FLOAT; float3() = default; float3(float a, float b, float c) : x(a), y(b), z(c) {} };
struct float4 { float x = INVALID_FLOAT, y = INVALID_FLOAT, z = INVALID_FLOAT, w = INVALID_FLOAT; float4() = default; float4(float a, float b, float c, float d) : x(a), y(b), z(c), w(d) {} };
struct float4x4 {
    float4 row[4];
    float4& operator[](uint32_t i) { return row[i]; }
    const float4& operator[](uint32_t i) const { return row[i]; }
};
enum Boolean : char { eFalse, eTrue, eInvalid };
inline void matrixMul(float4x4& result, const float4x4& a, const float4x4& b) {
    const float* pA = &a[0].x;
    const float* pB = &b[0].x;
    for (int r = 0; r < 4; ++r) {
        float* dst = &result[r].x;
        for (int c = 0; c < 4; ++c) {
            dst[c] = pA[r * 4 + 0] * pB[0 * 4 + c] + pA[r * 4 + 1] * pB[1 * 4 + c] +
                     pA[r * 4 + 2] * pB[2 * 4 + c] + pA[r * 4 + 3] * pB[3 * 4 + c];
        }
    }
}
inline void matrixFullInvert(float4x4& result, const float4x4& mat) {
    const float* pMat = &mat[0].x;
    float* pResult = &result[0].x;
    pResult[0] = pMat[5]*pMat[10]*pMat[15] - pMat[5]*pMat[11]*pMat[14] - pMat[9]*pMat[6]*pMat[15] + pMat[9]*pMat[7]*pMat[14] + pMat[13]*pMat[6]*pMat[11] - pMat[13]*pMat[7]*pMat[10];
    pResult[4] = -pMat[4]*pMat[10]*pMat[15] + pMat[4]*pMat[11]*pMat[14] + pMat[8]*pMat[6]*pMat[15] - pMat[8]*pMat[7]*pMat[14] - pMat[12]*pMat[6]*pMat[11] + pMat[12]*pMat[7]*pMat[10];
    pResult[8] = pMat[4]*pMat[9]*pMat[15] - pMat[4]*pMat[11]*pMat[13] - pMat[8]*pMat[5]*pMat[15] + pMat[8]*pMat[7]*pMat[13] + pMat[12]*pMat[5]*pMat[11] - pMat[12]*pMat[7]*pMat[9];
    pResult[12] = -pMat[4]*pMat[9]*pMat[14] + pMat[4]*pMat[10]*pMat[13] + pMat[8]*pMat[5]*pMat[14] - pMat[8]*pMat[6]*pMat[13] - pMat[12]*pMat[5]*pMat[10] + pMat[12]*pMat[6]*pMat[9];
    pResult[1] = -pMat[1]*pMat[10]*pMat[15] + pMat[1]*pMat[11]*pMat[14] + pMat[9]*pMat[2]*pMat[15] - pMat[9]*pMat[3]*pMat[14] - pMat[13]*pMat[2]*pMat[11] + pMat[13]*pMat[3]*pMat[10];
    pResult[5] = pMat[0]*pMat[10]*pMat[15] - pMat[0]*pMat[11]*pMat[14] - pMat[8]*pMat[2]*pMat[15] + pMat[8]*pMat[3]*pMat[14] + pMat[12]*pMat[2]*pMat[11] - pMat[12]*pMat[3]*pMat[10];
    pResult[9] = -pMat[0]*pMat[9]*pMat[15] + pMat[0]*pMat[11]*pMat[13] + pMat[8]*pMat[1]*pMat[15] - pMat[8]*pMat[3]*pMat[13] - pMat[12]*pMat[1]*pMat[11] + pMat[12]*pMat[3]*pMat[9];
    pResult[13] = pMat[0]*pMat[9]*pMat[14] - pMat[0]*pMat[10]*pMat[13] - pMat[8]*pMat[1]*pMat[14] + pMat[8]*pMat[2]*pMat[13] + pMat[12]*pMat[1]*pMat[10] - pMat[12]*pMat[2]*pMat[9];
    pResult[2] = pMat[1]*pMat[6]*pMat[15] - pMat[1]*pMat[7]*pMat[14] - pMat[5]*pMat[2]*pMat[15] + pMat[5]*pMat[3]*pMat[14] + pMat[13]*pMat[2]*pMat[7] - pMat[13]*pMat[3]*pMat[6];
    pResult[6] = -pMat[0]*pMat[6]*pMat[15] + pMat[0]*pMat[7]*pMat[14] + pMat[4]*pMat[2]*pMat[15] - pMat[4]*pMat[3]*pMat[14] - pMat[12]*pMat[2]*pMat[7] + pMat[12]*pMat[3]*pMat[6];
    pResult[10] = pMat[0]*pMat[5]*pMat[15] - pMat[0]*pMat[7]*pMat[13] - pMat[4]*pMat[1]*pMat[15] + pMat[4]*pMat[3]*pMat[13] + pMat[12]*pMat[1]*pMat[7] - pMat[12]*pMat[3]*pMat[5];
    pResult[14] = -pMat[0]*pMat[5]*pMat[14] + pMat[0]*pMat[6]*pMat[13] + pMat[4]*pMat[1]*pMat[14] - pMat[4]*pMat[2]*pMat[13] - pMat[12]*pMat[1]*pMat[6] + pMat[12]*pMat[2]*pMat[5];
    pResult[3] = -pMat[1]*pMat[6]*pMat[11] + pMat[1]*pMat[7]*pMat[10] + pMat[5]*pMat[2]*pMat[11] - pMat[5]*pMat[3]*pMat[10] - pMat[9]*pMat[2]*pMat[7] + pMat[9]*pMat[3]*pMat[6];
    pResult[7] = pMat[0]*pMat[6]*pMat[11] - pMat[0]*pMat[7]*pMat[10] - pMat[4]*pMat[2]*pMat[11] + pMat[4]*pMat[3]*pMat[10] + pMat[8]*pMat[2]*pMat[7] - pMat[8]*pMat[3]*pMat[6];
    pResult[11] = -pMat[0]*pMat[5]*pMat[11] + pMat[0]*pMat[7]*pMat[9] + pMat[4]*pMat[1]*pMat[11] - pMat[4]*pMat[3]*pMat[9] - pMat[8]*pMat[1]*pMat[7] + pMat[8]*pMat[3]*pMat[5];
    pResult[15] = pMat[0]*pMat[5]*pMat[10] - pMat[0]*pMat[6]*pMat[9] - pMat[4]*pMat[1]*pMat[10] + pMat[4]*pMat[2]*pMat[9] + pMat[8]*pMat[1]*pMat[6] - pMat[8]*pMat[2]*pMat[5];
    float det = pMat[0]*pResult[0] + pMat[1]*pResult[4] + pMat[2]*pResult[8] + pMat[3]*pResult[12];
    if (det != 0.f) {
        det = 1.0f / det;
        for (int i = 0; i < 16; ++i) pResult[i] *= det;
    }
}
}  // namespace sl
#endif

namespace {

int gFailures = 0;

sl::float4x4 buildProjection(float fovYRad, float aspect, float n, float f, bool reversed) {
    const float fy = 1.0f / std::tan(fovYRad * 0.5f);
    const float fx = fy / aspect;
    sl::float4x4 m{};
    m[0] = sl::float4(fx, 0.0f, 0.0f, 0.0f);
    m[1] = sl::float4(0.0f, fy, 0.0f, 0.0f);
    if (!reversed) {
        m[2] = sl::float4(0.0f, 0.0f, f / (f - n), 1.0f);
        m[3] = sl::float4(0.0f, 0.0f, -(n * f) / (f - n), 0.0f);
    } else {
        m[2] = sl::float4(0.0f, 0.0f, -n / (f - n), 1.0f);
        m[3] = sl::float4(0.0f, 0.0f, (n * f) / (f - n), 0.0f);
    }
    return m;
}

float maxIdentityError(const sl::float4x4& prod) {
    const float* p = &prod[0].x;
    float maxErr = 0.0f;
    for (int r = 0; r < 4; ++r) {
        for (int c = 0; c < 4; ++c) {
            const float expected = (r == c) ? 1.0f : 0.0f;
            const float err = std::fabs(p[r * 4 + c] - expected);
            if (err > maxErr) maxErr = err;
        }
    }
    return maxErr;
}

void checkProjection(uint32_t w, uint32_t h, bool reversed) {
    constexpr float kFovY = 60.0f * 3.14159265358979323846f / 180.0f;
    constexpr float kNear = 0.1f;
    constexpr float kFar = 10000.0f;
    const float aspect = static_cast<float>(w) / static_cast<float>(h);

    sl::float4x4 viewToClip = buildProjection(kFovY, aspect, kNear, kFar, reversed);
    sl::float4x4 clipToView{};
    sl::matrixFullInvert(clipToView, viewToClip);

    sl::float4x4 prod{};
    sl::matrixMul(prod, viewToClip, clipToView);
    const float err = maxIdentityError(prod);
    if (!(err < 1e-4f)) {
        std::fprintf(stderr, "FAIL projection (%ux%u reversed=%d): ||M*inv(M)-I|| = %g\n",
                     w, h, int(reversed), double(err));
        ++gFailures;
    }

    // Verify z_ndc at near (z_view = kNear) and far (z_view = kFar) under row-vector clip = view * M
    const float zNearClip = kNear * viewToClip[2].z + viewToClip[3].z;
    const float wNearClip = kNear * viewToClip[2].w + viewToClip[3].w;
    const float zNearNdc = zNearClip / wNearClip;

    const float zFarClip = kFar * viewToClip[2].z + viewToClip[3].z;
    const float wFarClip = kFar * viewToClip[2].w + viewToClip[3].w;
    const float zFarNdc = zFarClip / wFarClip;

    const float expectedNear = reversed ? 1.0f : 0.0f;
    const float expectedFar = reversed ? 0.0f : 1.0f;
    if (std::fabs(zNearNdc - expectedNear) > 1e-4f || std::fabs(zFarNdc - expectedFar) > 1e-4f) {
        std::fprintf(stderr, "FAIL z_ndc (%ux%u reversed=%d): near=%g far=%g\n",
                     w, h, int(reversed), double(zNearNdc), double(zFarNdc));
        ++gFailures;
    }
}

#if defined(HAS_HOST_V4_CONSTANTS) && HAS_HOST_V4_CONSTANTS
void checkHostV4Constants(uint32_t w, uint32_t h,
                          modavd::capture_v4::DepthConvention conv,
                          bool reset) {
    sl::Constants c{};
    const bool ok = modavd::buildV4SlConstants(w, h, conv, reset, c);
    if (conv == modavd::capture_v4::DepthConvention::Unknown || !w || !h) {
        if (ok) {
            std::fprintf(stderr, "FAIL buildV4SlConstants should reject invalid input\n");
            ++gFailures;
        }
        return;
    }
    if (!ok) {
        std::fprintf(stderr, "FAIL buildV4SlConstants(%ux%u) returned false\n", w, h);
        ++gFailures;
        return;
    }

    sl::float4x4 prod{};
    sl::matrixMul(prod, c.cameraViewToClip, c.clipToCameraView);
    const float err = maxIdentityError(prod);
    if (!(err < 1e-4f)) {
        std::fprintf(stderr, "FAIL host-v4-constants (%ux%u): ||M*inv(M)-I|| = %g\n",
                     w, h, double(err));
        ++gFailures;
    }

    const bool expectedRev = (conv == modavd::capture_v4::DepthConvention::Reversed);
    if (c.depthInverted != (expectedRev ? sl::eTrue : sl::eFalse) ||
        c.cameraMotionIncluded != sl::eTrue ||
        c.motionVectors3D != sl::eFalse ||
        c.reset != (reset ? sl::eTrue : sl::eFalse) ||
        std::fabs(c.mvecScale.x - (1.0f / float(w))) > 1e-6f ||
        std::fabs(c.mvecScale.y - (1.0f / float(h))) > 1e-6f) {
        std::fprintf(stderr, "FAIL host-v4-constants metadata mismatch (%ux%u)\n", w, h);
        ++gFailures;
    }
}
#endif

}  // namespace

int main() {
    checkProjection(1280, 720, false);
    checkProjection(1280, 720, true);
    checkProjection(1920, 1080, true);
    checkProjection(720, 1280, false);
    checkProjection(720, 1280, true);
#if defined(HAS_HOST_V4_CONSTANTS) && HAS_HOST_V4_CONSTANTS
    checkHostV4Constants(1280, 720, modavd::capture_v4::DepthConvention::Standard, false);
    checkHostV4Constants(1280, 720, modavd::capture_v4::DepthConvention::Reversed, true);
    checkHostV4Constants(1920, 1080, modavd::capture_v4::DepthConvention::Reversed, false);
    checkHostV4Constants(720, 1280, modavd::capture_v4::DepthConvention::Standard, true);
    checkHostV4Constants(1280, 720, modavd::capture_v4::DepthConvention::Unknown, false);
    checkHostV4Constants(0, 720, modavd::capture_v4::DepthConvention::Reversed, false);
#endif
    if (gFailures == 0) {
        std::printf("v4_math_test: ALL PASSED\n");
        return 0;
    }
    std::fprintf(stderr, "v4_math_test: %d FAILURE(S)\n", gFailures);
    return 1;
}
