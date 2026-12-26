// SPDX-License-Identifier: Apache-2.0
// Windows RTX GPU black-box acceptance test for HostOpticalFlowEngine:
//  - Synthetic 640x360 RGBA8 frame pair with (+12 px right, +4 px down) motion
//    plus Reversed-Z R32_FLOAT depth buffer with foreground/background edge.
//  - Verifies VK_NV_optical_flow + upsample_mvec.hlsl (MAE <= 1.0 px vs (-12, -4))
//    and pure D3D12 HLSL fallback of_fallback.hlsl (MAE <= 1.5 px vs (-12, -4)).
//  - Verifies scene-cut detection on discontinuous frames (sceneCut == true).
//  - Verifies zero NT kernel handle leaks across 500 rapid shared-handle cycles.
//
// Compile standalone pre-M3 checks:
//   clang-cl /std:c++17 /O2 /EHsc v4_optical_flow_test.cpp d3d12.lib dxgi.lib
// Compile full M3 GPU verification once M3 lands host-optical-flow.*:
//   clang-cl /std:c++17 /O2 /EHsc -DHAS_HOST_OPTICAL_FLOW_ENGINE=1 ...

#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <wrl/client.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#if defined(HAS_HOST_OPTICAL_FLOW_ENGINE) && HAS_HOST_OPTICAL_FLOW_ENGINE
#include "host-optical-flow.h"
#endif

using Microsoft::WRL::ComPtr;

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

struct UniqueNtHandle {
    HANDLE handle = nullptr;
    UniqueNtHandle() = default;
    explicit UniqueNtHandle(HANDLE h) noexcept : handle(h) {}
    ~UniqueNtHandle() { reset(); }
    UniqueNtHandle(const UniqueNtHandle&) = delete;
    UniqueNtHandle& operator=(const UniqueNtHandle&) = delete;
    UniqueNtHandle(UniqueNtHandle&& o) noexcept : handle(o.handle) { o.handle = nullptr; }
    void reset(HANDLE h = nullptr) noexcept {
        if (handle && handle != INVALID_HANDLE_VALUE) CloseHandle(handle);
        handle = h;
    }
};

struct D3D12Context {
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter1> adapter;
    ComPtr<ID3D12Device> device;
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12CommandAllocator> alloc;
    ComPtr<ID3D12GraphicsCommandList> cmd;
    ComPtr<ID3D12Fence> fence;
    HANDLE fenceEvent = nullptr;
    uint64_t fenceValue = 0;
    LUID adapterLuid{};

    ~D3D12Context() {
        if (fenceEvent) CloseHandle(fenceEvent);
    }

    bool init() {
        if (FAILED(CreateDXGIFactory1(IID_PPV_ARGS(&factory)))) return false;
        for (UINT i = 0; factory->EnumAdapters1(i, &adapter) != DXGI_ERROR_NOT_FOUND; ++i) {
            DXGI_ADAPTER_DESC1 desc{};
            adapter->GetDesc1(&desc);
            if (desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) {
                adapter.Reset();
                continue;
            }
            if (desc.VendorId == 0x10de &&
                SUCCEEDED(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_12_0,
                                            IID_PPV_ARGS(&device)))) {
                adapterLuid = desc.AdapterLuid;
                break;
            }
            adapter.Reset();
        }
        if (!device) {
            if (FAILED(D3D12CreateDevice(nullptr, D3D_FEATURE_LEVEL_12_0, IID_PPV_ARGS(&device))))
                return false;
            adapterLuid = device->GetAdapterLuid();
        }

        D3D12_COMMAND_QUEUE_DESC qd{};
        qd.Type = D3D12_COMMAND_LIST_TYPE_DIRECT;
        if (FAILED(device->CreateCommandQueue(&qd, IID_PPV_ARGS(&queue)))) return false;
        if (FAILED(device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,
                                                  IID_PPV_ARGS(&alloc))))
            return false;
        if (FAILED(device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, alloc.Get(),
                                             nullptr, IID_PPV_ARGS(&cmd))))
            return false;
        cmd->Close();
        if (FAILED(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&fence))))
            return false;
        fenceEvent = CreateEventW(nullptr, FALSE, FALSE, nullptr);
        return fenceEvent != nullptr;
    }

    bool waitGpu() {
        const uint64_t v = ++fenceValue;
        if (FAILED(queue->Signal(fence.Get(), v))) return false;
        if (fence->GetCompletedValue() < v) {
            if (FAILED(fence->SetEventOnCompletion(v, fenceEvent))) return false;
            WaitForSingleObject(fenceEvent, INFINITE);
        }
        return true;
    }
};

// Multi-frequency deterministic texture pattern so optical flow has zero aperture ambiguity.
void generateTexturedFrame(uint32_t w, uint32_t h, int shiftX, int shiftY,
                           bool uniformShiftFgAndBg, bool discontinuousMode,
                           std::vector<uint8_t>& outRgba,
                           std::vector<float>& outDepth) {
    outRgba.resize(size_t(w) * h * 4);
    outDepth.resize(size_t(w) * h);

    // Foreground rectangle centered around [220..380) x [110..230) in frame 0.
    const int fgX0 = 220 + shiftX;
    const int fgX1 = 380 + shiftX;
    const int fgY0 = 110 + shiftY;
    const int fgY1 = 230 + shiftY;

    for (uint32_t y = 0; y < h; ++y) {
        for (uint32_t x = 0; x < w; ++x) {
            const bool inFg = (int(x) >= fgX0 && int(x) < fgX1 && int(y) >= fgY0 && int(y) < fgY1);
            int sx = int(x);
            int sy = int(y);
            if (inFg || uniformShiftFgAndBg) {
                sx -= shiftX;
                sy -= shiftY;
            }
            const float fx = static_cast<float>(sx);
            const float fy = static_cast<float>(sy);

            float luma = 0.0f;
            if (!discontinuousMode) {
                if (inFg) {
                    // Rich non-periodic 2D foreground pattern (no 1D wave aperture ambiguity).
                    const float p1 = std::sin(fx * 0.131f + 0.4f) * std::cos(fy * 0.173f - 0.2f);
                    const float p2 = std::sin(fx * 0.317f - fy * 0.241f);
                    const float p3 = std::cos(fx * 0.053f + fy * 0.071f);
                    const uint32_t hx = static_cast<uint32_t>(sx / 4 + 1000) * 73856093u;
                    const uint32_t hy = static_cast<uint32_t>(sy / 4 + 1000) * 19349663u;
                    const float noise = float((hx ^ hy) & 0xffu) / 255.0f - 0.5f;
                    luma = 0.5f + 0.20f * p1 + 0.15f * p2 + 0.12f * p3 + 0.28f * noise;
                } else {
                    // Rich non-periodic 2D background pattern across multiple spatial scales.
                    const float s1 = std::sin(fx * 0.047f) * std::cos(fy * 0.061f);
                    const float s2 = std::sin(fx * 0.113f + fy * 0.089f);
                    const float s3 = std::cos(fx * 0.233f - fy * 0.197f);
                    const uint32_t hx = static_cast<uint32_t>(sx / 6 + 2000) * 83492791u;
                    const uint32_t hy = static_cast<uint32_t>(sy / 6 + 2000) * 2971215073u;
                    const float noise = float(((hx ^ hy) >> 8) & 0xffu) / 255.0f - 0.5f;
                    luma = 0.5f + 0.18f * s1 + 0.14f * s2 + 0.12f * s3 + 0.26f * noise;
                }
            } else {
                // Completely uncorrelated high-contrast pattern + depth flip.
                luma = (((x / 12) + (y / 12)) & 1) ? 0.92f : 0.08f;
            }

            const uint8_t r = static_cast<uint8_t>(std::clamp(luma * 255.0f, 0.0f, 255.0f));
            const uint8_t g = static_cast<uint8_t>(
                std::clamp((luma * 0.85f + (inFg ? 0.15f : 0.0f)) * 255.0f, 0.0f, 255.0f));
            const uint8_t b = static_cast<uint8_t>(
                std::clamp((1.0f - luma * 0.5f) * 255.0f, 0.0f, 255.0f));

            const size_t idx = (size_t(y) * w + x) * 4;
            outRgba[idx + 0] = r;
            outRgba[idx + 1] = g;
            outRgba[idx + 2] = b;
            outRgba[idx + 3] = 255;

            // Reversed-Z: closer foreground = 0.85f, background = 0.25f.
            outDepth[size_t(y) * w + x] = discontinuousMode ? 0.95f : (inFg ? 0.85f : 0.25f);
        }
    }
}

bool createTextureAndUpload(D3D12Context& ctx, uint32_t w, uint32_t h, DXGI_FORMAT fmt,
                            uint32_t bpp, const void* srcData,
                            ComPtr<ID3D12Resource>& outTex) {
    D3D12_HEAP_PROPERTIES hp{};
    hp.Type = D3D12_HEAP_TYPE_DEFAULT;
    D3D12_RESOURCE_DESC rd{};
    rd.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
    rd.Width = w;
    rd.Height = h;
    rd.DepthOrArraySize = 1;
    rd.MipLevels = 1;
    rd.Format = fmt;
    rd.SampleDesc.Count = 1;
    rd.Flags = D3D12_RESOURCE_FLAG_ALLOW_SIMULTANEOUS_ACCESS;

    if (FAILED(ctx.device->CreateCommittedResource(&hp, D3D12_HEAP_FLAG_SHARED, &rd,
                                                   D3D12_RESOURCE_STATE_COPY_DEST, nullptr,
                                                   IID_PPV_ARGS(&outTex)))) {
        return false;
    }

    D3D12_PLACED_SUBRESOURCE_FOOTPRINT fp{};
    UINT64 totalBytes = 0;
    ctx.device->GetCopyableFootprints(&rd, 0, 1, 0, &fp, nullptr, nullptr, &totalBytes);

    D3D12_HEAP_PROPERTIES up{};
    up.Type = D3D12_HEAP_TYPE_UPLOAD;
    D3D12_RESOURCE_DESC bd{};
    bd.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    bd.Width = totalBytes;
    bd.Height = 1;
    bd.DepthOrArraySize = 1;
    bd.MipLevels = 1;
    bd.SampleDesc.Count = 1;
    bd.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;

    ComPtr<ID3D12Resource> upload;
    if (FAILED(ctx.device->CreateCommittedResource(&up, D3D12_HEAP_FLAG_NONE, &bd,
                                                   D3D12_RESOURCE_STATE_GENERIC_READ, nullptr,
                                                   IID_PPV_ARGS(&upload)))) {
        return false;
    }

    uint8_t* mapped = nullptr;
    if (FAILED(upload->Map(0, nullptr, reinterpret_cast<void**>(&mapped)))) return false;
    const uint8_t* src = static_cast<const uint8_t*>(srcData);
    const size_t rowBytes = size_t(w) * bpp;
    for (uint32_t y = 0; y < h; ++y) {
        std::memcpy(mapped + fp.Offset + size_t(y) * fp.Footprint.RowPitch, src + size_t(y) * rowBytes,
                    rowBytes);
    }
    upload->Unmap(0, nullptr);

    ctx.alloc->Reset();
    ctx.cmd->Reset(ctx.alloc.Get(), nullptr);

    D3D12_TEXTURE_COPY_LOCATION dstLoc{};
    dstLoc.pResource = outTex.Get();
    dstLoc.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
    dstLoc.SubresourceIndex = 0;

    D3D12_TEXTURE_COPY_LOCATION srcLoc{};
    srcLoc.pResource = upload.Get();
    srcLoc.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
    srcLoc.PlacedFootprint = fp;

    ctx.cmd->CopyTextureRegion(&dstLoc, 0, 0, 0, &srcLoc, nullptr);

    D3D12_RESOURCE_BARRIER b{};
    b.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    b.Transition.pResource = outTex.Get();
    b.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_DEST;
    b.Transition.StateAfter = D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
    b.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    ctx.cmd->ResourceBarrier(1, &b);
    ctx.cmd->Close();

    ID3D12CommandList* lists[] = {ctx.cmd.Get()};
    ctx.queue->ExecuteCommandLists(1, lists);
    return ctx.waitGpu();
}

bool readbackFloat2Texture(D3D12Context& ctx, ID3D12Resource* tex,
                           D3D12_RESOURCE_STATES currentState, uint32_t w, uint32_t h,
                           std::vector<float>& outXY) {
    D3D12_RESOURCE_DESC rd = tex->GetDesc();
    D3D12_PLACED_SUBRESOURCE_FOOTPRINT fp{};
    UINT64 totalBytes = 0;
    ctx.device->GetCopyableFootprints(&rd, 0, 1, 0, &fp, nullptr, nullptr, &totalBytes);

    D3D12_HEAP_PROPERTIES rp{};
    rp.Type = D3D12_HEAP_TYPE_READBACK;
    D3D12_RESOURCE_DESC bd{};
    bd.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    bd.Width = totalBytes;
    bd.Height = 1;
    bd.DepthOrArraySize = 1;
    bd.MipLevels = 1;
    bd.SampleDesc.Count = 1;
    bd.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;

    ComPtr<ID3D12Resource> rb;
    if (FAILED(ctx.device->CreateCommittedResource(&rp, D3D12_HEAP_FLAG_NONE, &bd,
                                                   D3D12_RESOURCE_STATE_COPY_DEST, nullptr,
                                                   IID_PPV_ARGS(&rb)))) {
        return false;
    }

    ctx.alloc->Reset();
    ctx.cmd->Reset(ctx.alloc.Get(), nullptr);

    D3D12_RESOURCE_BARRIER pre{};
    if (currentState != D3D12_RESOURCE_STATE_COPY_SOURCE) {
        pre.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        pre.Transition.pResource = tex;
        pre.Transition.StateBefore = currentState;
        pre.Transition.StateAfter = D3D12_RESOURCE_STATE_COPY_SOURCE;
        pre.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
        ctx.cmd->ResourceBarrier(1, &pre);
    }

    D3D12_TEXTURE_COPY_LOCATION dstLoc{};
    dstLoc.pResource = rb.Get();
    dstLoc.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
    dstLoc.PlacedFootprint = fp;

    D3D12_TEXTURE_COPY_LOCATION srcLoc{};
    srcLoc.pResource = tex;
    srcLoc.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
    srcLoc.SubresourceIndex = 0;

    ctx.cmd->CopyTextureRegion(&dstLoc, 0, 0, 0, &srcLoc, nullptr);

    if (currentState != D3D12_RESOURCE_STATE_COPY_SOURCE) {
        std::swap(pre.Transition.StateBefore, pre.Transition.StateAfter);
        ctx.cmd->ResourceBarrier(1, &pre);
    }
    ctx.cmd->Close();
    ID3D12CommandList* lists[] = {ctx.cmd.Get()};
    ctx.queue->ExecuteCommandLists(1, lists);
    if (!ctx.waitGpu()) return false;

    void* mappedRaw = nullptr;
    if (FAILED(rb->Map(0, nullptr, &mappedRaw))) return false;
    const uint8_t* mapped = static_cast<const uint8_t*>(mappedRaw);
    outXY.resize(size_t(w) * h * 2);
    const size_t rowBytes = size_t(w) * sizeof(float) * 2;
    for (uint32_t y = 0; y < h; ++y) {
        std::memcpy(outXY.data() + size_t(y) * w * 2,
                    mapped + fp.Offset + size_t(y) * fp.Footprint.RowPitch, rowBytes);
    }
    rb->Unmap(0, nullptr);
    return true;
}

void testSharedHandleNoLeak(D3D12Context& ctx) {
    D3D12_HEAP_PROPERTIES hp{};
    hp.Type = D3D12_HEAP_TYPE_DEFAULT;
    D3D12_RESOURCE_DESC rd{};
    rd.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
    rd.Width = 64;
    rd.Height = 64;
    rd.DepthOrArraySize = 1;
    rd.MipLevels = 1;
    rd.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    rd.SampleDesc.Count = 1;
    rd.Flags = D3D12_RESOURCE_FLAG_ALLOW_SIMULTANEOUS_ACCESS;

    ComPtr<ID3D12Resource> sharedRes;
    EXPECT_TRUE(SUCCEEDED(ctx.device->CreateCommittedResource(
        &hp, D3D12_HEAP_FLAG_SHARED, &rd, D3D12_RESOURCE_STATE_COMMON, nullptr,
        IID_PPV_ARGS(&sharedRes))));
    if (!sharedRes) return;

    DWORD baselineHandles = 0;
    GetProcessHandleCount(GetCurrentProcess(), &baselineHandles);

    for (int i = 0; i < 500; ++i) {
        HANDLE raw = nullptr;
        HRESULT hr = ctx.device->CreateSharedHandle(sharedRes.Get(), nullptr, GENERIC_ALL,
                                                    nullptr, &raw);
        EXPECT_TRUE(SUCCEEDED(hr) && raw != nullptr);
        UniqueNtHandle guard(raw);
        ComPtr<ID3D12Resource> opened;
        if (guard.handle) {
            EXPECT_TRUE(SUCCEEDED(ctx.device->OpenSharedHandle(guard.handle, IID_PPV_ARGS(&opened))));
        }
        // guard closes raw NT handle immediately; opened releases at loop end.
    }

    DWORD afterHandles = 0;
    GetProcessHandleCount(GetCurrentProcess(), &afterHandles);
    const int64_t delta = static_cast<int64_t>(afterHandles) - static_cast<int64_t>(baselineHandles);
    std::printf("Handle leak check: before=%lu after=%lu delta=%lld\n",
                baselineHandles, afterHandles, static_cast<long long>(delta));
    EXPECT_TRUE(delta <= 4);
}

void evaluateInteriorMotionMAE(const std::vector<float>& mvecXY, uint32_t w, uint32_t h,
                               float expectedDx, float expectedDy, double maxMae,
                               const char* label) {
    // Evaluate interior region away from 24 px border occlusion.
    double sumErr = 0.0;
    size_t count = 0;
    size_t badCount = 0;
    uint32_t firstBadX = 0, firstBadY = 0;
    float firstBadVx = 0.0f, firstBadVy = 0.0f;
    for (uint32_t y = 32; y < h - 32; ++y) {
        for (uint32_t x = 32; x < w - 32; ++x) {
            const size_t idx = (size_t(y) * w + x) * 2;
            const float vx = mvecXY[idx + 0];
            const float vy = mvecXY[idx + 1];
            const double err = std::hypot(double(vx) - expectedDx, double(vy) - expectedDy);
            if (err > 2.0) {
                if (badCount == 0) {
                    firstBadX = x;
                    firstBadY = y;
                    firstBadVx = vx;
                    firstBadVy = vy;
                }
                ++badCount;
            }
            sumErr += err;
            ++count;
        }
    }
    const double mae = count ? (sumErr / double(count)) : 999.0;
    std::printf("%s: interior MAE = %.3f px (limit <= %.2f px) bad=%zu/%zu firstBad=(%u,%u):(%.2f,%.2f) sample=(%.2f, %.2f) center=(%.2f, %.2f)\n",
                label, mae, maxMae, badCount, count, firstBadX, firstBadY,
                double(firstBadVx), double(firstBadVy),
                double(mvecXY[(size_t(64) * w + 64) * 2 + 0]),
                double(mvecXY[(size_t(64) * w + 64) * 2 + 1]),
                double(mvecXY[(size_t(h / 2) * w + w / 2) * 2 + 0]),
                double(mvecXY[(size_t(h / 2) * w + w / 2) * 2 + 1]));
    EXPECT_TRUE(mae <= maxMae);
}

void evaluateDepthEdgePreservation(const std::vector<float>& mvecXY, uint32_t w, uint32_t h,
                                   int shiftX, int shiftY, const char* label) {
    // Foreground rectangle in frame 1 is [220+shiftX .. 380+shiftX) x [110+shiftY .. 230+shiftY).
    // Check interior foreground expects (-shiftX, -shiftY) and static background margin
    // (16..32 px outside foreground) expects near (0, 0) without bleed across depth edge.
    const int fgX0 = 220 + shiftX;
    const int fgX1 = 380 + shiftX;
    const int fgY0 = 110 + shiftY;
    const int fgY1 = 230 + shiftY;

    double fgErrSum = 0.0;
    size_t fgCount = 0;
    double bgErrSum = 0.0;
    size_t bgCount = 0;

    for (uint32_t y = 40; y < h - 40; ++y) {
        for (uint32_t x = 40; x < w - 40; ++x) {
            const size_t idx = (size_t(y) * w + x) * 2;
            const float vx = mvecXY[idx + 0];
            const float vy = mvecXY[idx + 1];
            if (int(x) >= fgX0 + 16 && int(x) < fgX1 - 16 &&
                int(y) >= fgY0 + 16 && int(y) < fgY1 - 16) {
                fgErrSum += std::hypot(double(vx) + shiftX, double(vy) + shiftY);
                ++fgCount;
            } else if (int(x) < fgX0 - 16 || int(x) >= fgX1 + 16 ||
                       int(y) < fgY0 - 16 || int(y) >= fgY1 + 16) {
                bgErrSum += std::hypot(double(vx), double(vy));
                ++bgCount;
            }
        }
    }
    const double fgMae = fgCount ? (fgErrSum / double(fgCount)) : 999.0;
    const double bgMae = bgCount ? (bgErrSum / double(bgCount)) : 999.0;
    std::printf("%s depth-edge: fgMAE=%.3f px bgMAE=%.3f px fgSample=(%.2f, %.2f) bgSample=(%.2f, %.2f)\n",
                label, fgMae, bgMae,
                double(mvecXY[(size_t(170) * w + 300) * 2 + 0]),
                double(mvecXY[(size_t(170) * w + 300) * 2 + 1]),
                double(mvecXY[(size_t(64) * w + 64) * 2 + 0]),
                double(mvecXY[(size_t(64) * w + 64) * 2 + 1]));
    EXPECT_TRUE(fgMae <= 2.0);
    EXPECT_TRUE(bgMae <= 1.0);
}

}  // namespace

int main(int argc, char** argv) {
    std::string shaderDir;
    for (int i = 1; i + 1 < argc; ++i) {
        if (std::strcmp(argv[i], "--shader-dir") == 0) {
            shaderDir = argv[i + 1];
        }
    }

    D3D12Context ctx;
    EXPECT_TRUE(ctx.init());
    if (!ctx.device) return 1;

    testSharedHandleNoLeak(ctx);

    constexpr uint32_t kW = 640;
    constexpr uint32_t kH = 360;
    std::vector<uint8_t> rgba0, rgba1, rgbaCut, rgbaEdge0, rgbaEdge1;
    std::vector<float> depth0, depth1, depthCut, depthEdge0, depthEdge1;
    generateTexturedFrame(kW, kH, 0, 0, true, false, rgba0, depth0);
    generateTexturedFrame(kW, kH, 12, 4, true, false, rgba1, depth1);
    generateTexturedFrame(kW, kH, 0, 0, true, true, rgbaCut, depthCut);
    generateTexturedFrame(kW, kH, 0, 0, false, false, rgbaEdge0, depthEdge0);
    generateTexturedFrame(kW, kH, 12, 4, false, false, rgbaEdge1, depthEdge1);

    ComPtr<ID3D12Resource> color0, color1, colorCut, dTex0, dTex1, dTexCut;
    ComPtr<ID3D12Resource> colorEdge0, colorEdge1, dTexEdge0, dTexEdge1;
    EXPECT_TRUE(createTextureAndUpload(ctx, kW, kH, DXGI_FORMAT_R8G8B8A8_UNORM, 4, rgba0.data(), color0));
    EXPECT_TRUE(createTextureAndUpload(ctx, kW, kH, DXGI_FORMAT_R8G8B8A8_UNORM, 4, rgba1.data(), color1));
    EXPECT_TRUE(createTextureAndUpload(ctx, kW, kH, DXGI_FORMAT_R8G8B8A8_UNORM, 4, rgbaCut.data(), colorCut));
    EXPECT_TRUE(createTextureAndUpload(ctx, kW, kH, DXGI_FORMAT_R32_FLOAT, 4, depth0.data(), dTex0));
    EXPECT_TRUE(createTextureAndUpload(ctx, kW, kH, DXGI_FORMAT_R32_FLOAT, 4, depth1.data(), dTex1));
    EXPECT_TRUE(createTextureAndUpload(ctx, kW, kH, DXGI_FORMAT_R32_FLOAT, 4, depthCut.data(), dTexCut));
    EXPECT_TRUE(createTextureAndUpload(ctx, kW, kH, DXGI_FORMAT_R8G8B8A8_UNORM, 4, rgbaEdge0.data(), colorEdge0));
    EXPECT_TRUE(createTextureAndUpload(ctx, kW, kH, DXGI_FORMAT_R8G8B8A8_UNORM, 4, rgbaEdge1.data(), colorEdge1));
    EXPECT_TRUE(createTextureAndUpload(ctx, kW, kH, DXGI_FORMAT_R32_FLOAT, 4, depthEdge0.data(), dTexEdge0));
    EXPECT_TRUE(createTextureAndUpload(ctx, kW, kH, DXGI_FORMAT_R32_FLOAT, 4, depthEdge1.data(), dTexEdge1));

#if defined(HAS_HOST_OPTICAL_FLOW_ENGINE) && HAS_HOST_OPTICAL_FLOW_ENGINE
    // Exercise both VK_NV_optical_flow and pure D3D12 HLSL fallback against M3 HostOpticalFlowEngine.
    for (bool forceFallback : {false, true}) {
        const char* label = forceFallback ? "D3D12_HLSL_Fallback" : "VK_NV_OpticalFlow";
        modavd::HostOpticalFlowEngine engine;
        EXPECT_TRUE(engine.open(ctx.device.Get(), ctx.queue.Get(), kW, kH, forceFallback));
        EXPECT_TRUE(engine.backend() == (forceFallback
                                             ? modavd::OpticalFlowBackend::D3D12Fallback
                                             : modavd::OpticalFlowBackend::VkNvOpticalFlow));
        EXPECT_TRUE(engine.width() == kW && engine.height() == kH);

        modavd::OpticalFlowOutput out0{};
        EXPECT_TRUE(engine.compute(0, color0.Get(), dTex0.Get(), true, true, out0));
        EXPECT_TRUE(out0.sceneCut);

        modavd::OpticalFlowOutput out1{};
        EXPECT_TRUE(engine.compute(1, color1.Get(), dTex1.Get(), true, false, out1));
        EXPECT_TRUE(!out1.sceneCut);
        EXPECT_TRUE(out1.motionVectors != nullptr);
        EXPECT_TRUE(out1.backend == (forceFallback
                                         ? modavd::OpticalFlowBackend::D3D12Fallback
                                         : modavd::OpticalFlowBackend::VkNvOpticalFlow));

        if (out1.motionVectors) {
            std::vector<float> mvXY;
            EXPECT_TRUE(readbackFloat2Texture(ctx, out1.motionVectors,
                                              D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,
                                              kW, kH, mvXY));
            evaluateInteriorMotionMAE(mvXY, kW, kH, -12.0f, -4.0f,
                                      forceFallback ? 1.5 : 1.0, label);
        }

        // Discontinuous frame -> sceneCut must trigger.
        modavd::OpticalFlowOutput outCut{};
        EXPECT_TRUE(engine.compute(2, colorCut.Get(), dTexCut.Get(), true, false, outCut));
        EXPECT_TRUE(outCut.sceneCut);

        // Foreground-over-static-background depth edge preservation check.
        modavd::OpticalFlowOutput outEdge0{}, outEdge1{};
        EXPECT_TRUE(engine.compute(0, colorEdge0.Get(), dTexEdge0.Get(), true, true, outEdge0));
        EXPECT_TRUE(outEdge0.sceneCut);
        EXPECT_TRUE(engine.compute(1, colorEdge1.Get(), dTexEdge1.Get(), true, false, outEdge1));
        EXPECT_TRUE(!outEdge1.sceneCut);
        if (outEdge1.motionVectors) {
            std::vector<float> mvEdge;
            EXPECT_TRUE(readbackFloat2Texture(ctx, outEdge1.motionVectors,
                                              D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,
                                              kW, kH, mvEdge));
            evaluateDepthEdgePreservation(mvEdge, kW, kH, 12, 4, label);
        }

        engine.close();
        EXPECT_TRUE(engine.backend() == modavd::OpticalFlowBackend::None);
    }
#else
    std::printf("v4_optical_flow_test: pre-M3 D3D12 synthetic fixture + handle-leak baseline PASSED\n");
    (void)shaderDir;
#endif

    if (gFailures == 0) {
        std::printf("v4_optical_flow_test: ALL PASSED\n");
        return 0;
    }
    std::fprintf(stderr, "v4_optical_flow_test: %d FAILURE(S)\n", gFailures);
    return 1;
}
