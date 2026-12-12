// Use the production probes and real Windows APIs, without the emulator.
#undef NDEBUG
#include <windows.h>
#include <d3d9.h>
#include <dxgi.h>
#include <wrl/client.h>
#include <cassert>
#include <chrono>
#include <cstdio>
#include <string>
#include <vector>

// Match the hybrid graphics preferences exported by gpuinfo.cpp.
extern "C" {
__declspec(dllexport) int NvOptimusEnablement = 1;
__declspec(dllexport) int AmdPowerXpressRequestHighPerformance = 1;
}

struct GpuInfo { std::string os, make, device_id, model; };
struct GpuInfoList {
    std::vector<GpuInfo> infos;
    void addGpu() { infos.emplace_back(); }
    GpuInfo& currGpu() { return infos.back(); }
};
void crashhandler_append_message_format(const char*, ...) {}
struct Win32UnicodeString {
    static std::string convertToUtf8(const wchar_t* text) {
        char buffer[512];
        if (!WideCharToMultiByte(CP_UTF8, 0, text, -1, buffer, sizeof(buffer), nullptr, nullptr))
            return {};
        return buffer;
    }
};

#include "probes.inc"

static void checkSelection() {
    DXGI_ADAPTER_DESC1 selected{}, gpu{}, warp{};
    gpu.VendorId = 0x10de;
    gpu.DeviceId = 0x0a65;
    wcscpy_s(gpu.Description, L"Test GPU");
    warp.VendorId = 0x1414;
    warp.DeviceId = 0x008c;
    warp.Flags = DXGI_ADAPTER_FLAG_SOFTWARE;
    wcscpy_s(warp.Description, L"Microsoft Basic Render Driver");
    assert(!acceptDxgiAdapter(warp, &selected));
    auto other = gpu;
    other.Flags = DXGI_ADAPTER_FLAG_REMOTE;
    assert(!acceptDxgiAdapter(other, &selected));
    other = gpu;
    other.DeviceId = 0;
    assert(!acceptDxgiAdapter(other, &selected));
    other = gpu;
    other.VendorId = 0;
    assert(!acceptDxgiAdapter(other, &selected));
    other = gpu;
    other.Description[0] = 0;
    assert(!acceptDxgiAdapter(other, &selected));
    assert(!selected.VendorId);
    assert(acceptDxgiAdapter(gpu, &selected));
    assert(acceptDxgiAdapter(gpu, &selected));
    assert(acceptDxgiAdapter(warp, &selected));
    assert(selected.VendorId == gpu.VendorId && selected.DeviceId == gpu.DeviceId);
    other = gpu;
    other.VendorId = 0x8086;
    assert(!acceptDxgiAdapter(other, &selected));
    other = gpu;
    ++other.DeviceId;
    assert(!acceptDxgiAdapter(other, &selected));
    other = gpu;
    other.Description[0] = L'X';
    assert(!acceptDxgiAdapter(other, &selected));
    GpuInfoList list;
    recordGpu(&list, gpu.VendorId, gpu.DeviceId, "Test GPU");
    const auto& info = list.currGpu();
    assert(info.os == "W" && info.make == "10de" && info.device_id == "0a65" &&
           info.model == "Test GPU");
}

int main(int argc, char** argv) {
    if (argc != 2) return 1;
    const std::string mode(argv[1]);
    if (mode == "test") {
        checkSelection();
        return 0;
    }
    GpuInfoList list;
    using Clock = std::chrono::steady_clock;
    auto start = Clock::now();
    bool fast = mode == "patched" && queryGpuInfoDxgi(&list);
    if (!fast) {
        assert(list.infos.empty());
        if (!queryGpuInfoD3D(&list)) return 2;
    }
    std::chrono::duration<double, std::milli> elapsed = Clock::now() - start;
    assert(list.infos.size() == 1);
    const auto& gpu = list.currGpu();
    const char* path = mode == "d3d9" ? "D3D9" : (fast ? "DXGI" : "fallback");
    std::printf("%s %.3f %s %s:%s %s\n", path, elapsed.count(), gpu.os.c_str(),
                gpu.make.c_str(), gpu.device_id.c_str(), gpu.model.c_str());
}
