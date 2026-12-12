// Allocation policy and snapshot framing only. Stand-ins replace WHPX, the
// console agents, suballocator metadata and the shared-slot free list.
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <optional>
#include <vector>

#define CHECK(expr) do { if (!(expr)) { \
    std::fprintf(stderr, "line %d: %s\n", __LINE__, #expr); std::exit(1); \
} } while (false)

constexpr size_t MiB = 1 << 20, kAsgBlockSize = 16 * MiB;
constexpr size_t kAsgPageSize = 4096, kAsgConsumerRingStorageSize = 12288;
uint32_t page = 4096;
bool available = true;
bool agentsAvailable() { return available; }
struct Options { bool no_snapshot = true; } options;
struct Settings { Options* (*android_cmdLineOptions)() = [] { return &options; }; } settings;
struct Agents { Settings* settings; } agents{&settings};
Agents* getConsoleAgents() { return &agents; }
[[noreturn]] void crashhandler_die(const char*, ...) { std::abort(); }

struct Hardware {
    uint32_t (*getGuestPageSize)() = [] { return page; };
    uint64_t getPhysAddrStartLocked() const { return 0; }
    int allocSharedHostRegionLocked(size_t n, uint64_t* out) {
        CHECK(n == 16 * MiB); *out = 4096; return 0;
    }
    int allocSharedHostRegionFixedLocked(size_t n, uint64_t offset) {
        CHECK(n == 16 * MiB && offset == 4096); return 0;
    }
    void freeSharedHostRegionLocked(uint64_t offset) { CHECK(offset == 4096); }
    size_t mapped = 0;
    void add_memory_mapping(uint64_t, void*, size_t n) { CHECK(!mapped); mapped = n; }
    void remove_memory_mapping(uint64_t, void*, size_t n) { CHECK(n == mapped); mapped = 0; }
    void hostmem_unregister(uint64_t) { std::abort(); }
} hw;
Hardware* get_address_space_device_hw_funcs() { return &hw; }
void* aligned_buf_alloc(size_t, size_t n) { return new char[n]; }
void aligned_buf_free(char* p) { delete[] p; }

namespace base {
struct Stream {
    std::vector<char> data;
    size_t pos = 0;
    void write(const char* p, size_t n) { data.insert(data.end(), p, p + n); }
    void read(char* p, size_t n) {
        CHECK(pos + n <= data.size());
        std::memcpy(p, data.data() + pos, n); pos += n;
    }
    void putBe32(uint32_t n) { for (int i = 24; i >= 0; i -= 8) data.push_back(char(n >> i)); }
    void putBe64(uint64_t n) { putBe32(uint32_t(n >> 32)); putBe32(uint32_t(n)); }
    uint32_t getBe32() {
        CHECK(pos + 4 <= data.size());
        uint32_t v = 0;
        for (int i = 0; i < 4; ++i) v = (v << 8) | uint8_t(data[pos++]);
        return v;
    }
    uint64_t getBe64() { uint64_t high = getBe32(); return (high << 32) | getBe32(); }
};
}
struct SubAllocator {
    size_t size;
    SubAllocator(void*, size_t n, size_t) : size(n) {}
    void save(base::Stream* s) { s->putBe64(size); }
    void load(base::Stream* s) { size = s->getBe64(); }
};
struct AddressSpaceDeviceLoadResources {
    struct External { void* externalAddress; };
    std::map<uint32_t, External> contextExternalMemoryMap;
};
struct Asg {
    size_t mPerContextBufferSize = MiB;
    Hardware* mControlOps = &hw;
#include "asg.inc"
};

void snapshot(bool cold) {
    options.no_snapshot = cold;
    Asg asg;
    Asg::AllocationCreateInfo create{};
    create.size = kAsgConsumerRingStorageSize;
    Asg::Block block;
    asg.fillBlockLocked(block, create);
    const size_t expected = cold ? MiB : 16 * MiB;
    CHECK(block.bufferSize == expected && hw.mapped == expected && block.subAlloc->size == expected);
    std::memset(block.buffer, 0x5a, expected);
    base::Stream stream;
    asg.saveBlockLocked(&stream, block);
    asg.destroyBlockLocked(block);
    CHECK(hw.mapped == 0);
    // 36 bytes of block header and 8 bytes of stand-in suballocator metadata.
    CHECK(stream.data.size() == 44 + 16 * MiB);
    CHECK(stream.getBe32() == 1 && stream.getBe64() == 16 * MiB);
    stream.pos = 0;
    stream.putBe32(0xdeadbeef);
    options.no_snapshot = true;
    Asg::Block loaded;
    asg.loadBlockLocked(&stream, std::nullopt, loaded);
    CHECK(stream.getBe32() == 0xdeadbeef && hw.mapped == 16 * MiB);
    CHECK(loaded.bufferSize == 16 * MiB && loaded.subAlloc->size == expected);
    for (size_t i = 0; i < 16 * MiB; ++i) CHECK(loaded.buffer[i] == (i < expected ? 0x5a : 0));
    asg.destroyBlockLocked(loaded);
}

struct MemBlock {
    uint64_t physBase;
    uint32_t bitsSize, used = 0;
    std::map<uint32_t, uint32_t> freeSubblocks;
    MemBlock(int, Hardware*, uint32_t n) : bitsSize(n) {
        freeSubblocks.emplace(0, n);
        static uint64_t next = 0;
        physBase = (next += 1ULL << 32);
    }
    bool isAllFree() const { return used == 0; }
    uint64_t allocate(uint32_t n) {
        if (n > bitsSize - used) return 0;
        used += n;
        freeSubblocks.clear();
        if (used < bitsSize) freeSubblocks.emplace(used, bitsSize - used);
        return physBase + used - n;
    }
};
std::map<uint64_t, MemBlock> g_blocks;
int g_blocksLock;
struct AutoLock { explicit AutoLock(int) {} };
uint32_t GetPageSize() { return 4096; }
uint32_t align(uint32_t size, uint32_t p) { return (size + p - 1) / p * p; }
struct AddressSpaceDevicePingInfo { uint32_t size; };
struct AddressSpaceSharedSlotsHostMemoryAllocatorContext {
    int m_ops = 0;
    Hardware* m_hw = &hw;
    void gcEmptyBlocks(int);
    uint64_t allocate(AddressSpaceDevicePingInfo*);
    uint64_t populatePhysAddr(AddressSpaceDevicePingInfo*, uint64_t, uint32_t, MemBlock* b) {
        return b->bitsSize;
    }
} slots;
#include "slots.inc"

void request(uint32_t size, uint32_t expected) {
    AddressSpaceDevicePingInfo info{size};
    CHECK(slots.allocate(&info) == expected);
}

int main() {
    snapshot(true);
    snapshot(false);
    // Mixed dimensions: keep four 1440p frames alongside a 900p frame.
    const uint32_t small = 1407 * 4096, big = 3600 * 4096;
    request(small, 6 * small);
    request(big, 6 * small);
    for (int i = 0; i < 3; ++i) request(big, 3 * big);
    CHECK(g_blocks.size() == 2);
    g_blocks.clear();
    // An entire new frame may equal the first block but not its remaining space.
    request(600 * 4096, big);
    for (int i = 0; i < 4; ++i) request(big, 4 * big);
    CHECK(g_blocks.size() == 2);
    g_blocks.clear();
    // A lower-address, smaller second block should not outlive the larger one.
    const uint32_t full = 1920 * 1080 * 4;
    g_blocks.emplace(1, MemBlock(0, &hw, 64 * MiB - 6 * full));
    g_blocks.emplace(2, MemBlock(0, &hw, 6 * full));
    for (int round = 0; round < 3; ++round) {
        slots.gcEmptyBlocks(1);
        CHECK(g_blocks.size() == 1);
        for (int i = 0; i < 5; ++i) request(full, 6 * full);
        g_blocks.begin()->second.used = 0;
    }
    g_blocks.clear();
    // Fit the same number of whole frames as one original 64 MiB mapping.
    for (uint32_t frame : {1280u * 720 * 4, 1920u * 1080 * 4}) {
        g_blocks.clear();
        const uint32_t count = 6;
        for (uint32_t i = 0; i < 64 * MiB / frame; ++i) {
            request(frame, i < count ? count * frame : 64 * MiB - count * frame);
        }
        CHECK(g_blocks.size() == 2);
        // Simulate cleanup retaining the second mapping.
        g_blocks.erase(g_blocks.begin());
        auto& retained = g_blocks.begin()->second;
        retained.used = 0;
        const auto retainedFrames = retained.bitsSize / frame;
        for (uint32_t i = 0; i < 64 * MiB / frame; ++i) {
            request(frame, i < retainedFrames ? retained.bitsSize : count * frame);
        }
        CHECK(g_blocks.size() == 2);
    }
    g_blocks.clear();
    for (int i = 0; i < 6; ++i) request(8 * MiB, 48 * MiB);
    CHECK(g_blocks.size() == 1);
    request(1, 16 * MiB);
    CHECK(g_blocks.size() == 2);
    request(48 * MiB, 64 * MiB);  // Third mapping uses normal growth.
    g_blocks.clear();
    request(1, 16 * MiB);
    request(20 * MiB, 48 * MiB);
    g_blocks.clear();
    request(1, 16 * MiB);
    request(48 * MiB + 1, 48 * MiB + 4096);
    g_blocks.clear();
    request(8 * MiB + 1, 64 * MiB);
    request(60 * MiB, 64 * MiB);  // No compact first block.
    g_blocks.clear();
    request(1, 16 * MiB);
    options.no_snapshot = false;
    request(20 * MiB, 64 * MiB);
    options.no_snapshot = true;
    g_blocks.clear();
    request(80 * MiB, 80 * MiB);

    Asg asg;
    Asg::AllocationCreateInfo c{};
    c.size = MiB;
    CHECK(asg.backingSize(c) == 16 * MiB);
    c.size = kAsgConsumerRingStorageSize;
    c.fromLoad = true;
    CHECK(asg.backingSize(c) == 16 * MiB);
    c.fromLoad = false;
    asg.mPerContextBufferSize = 2 * MiB;
    CHECK(asg.backingSize(c) == 16 * MiB);
    asg.mPerContextBufferSize = MiB;
    auto fallback = [&] {
        CHECK(asg.backingSize(c) == 16 * MiB);
        g_blocks.clear();
        request(4096, 64 * MiB);
    };
    page = 16384; fallback(); page = 4096;
    options.no_snapshot = false; fallback(); options.no_snapshot = true;
    available = false; fallback(); available = true;
    agents.settings = nullptr; fallback();
    std::puts("ASG and SharedSlots allocation checks passed");
}
