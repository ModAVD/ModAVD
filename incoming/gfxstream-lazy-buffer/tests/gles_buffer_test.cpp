// Link with the translator's gles_pointer, range_manip and
// object_data objects. Use the same compile flags as gles_buffer.cpp.
#include <common/gles_buffer.h>
#include <common/gles_context.h>
#include <common/gles_pointer.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <new>
#include <stdlib.h>
#include <thread>
#include <vector>

#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "%d: %s\n", __LINE__, #x); std::exit(1); } } while (0)

static constexpr GLuint sizeBytes = 8193;
static std::atomic<int> allocations{0};
static std::atomic<int> fullWrites{0};
static std::atomic<bool> fail{false};

// Compile the production source here so the test can count and fail
// deferred allocations without changing any code in the translator.
static void* trackedCalloc(size_t n, size_t width) {
    if (n * width == sizeBytes) {
        ++allocations;
        if (fail) return nullptr;
        std::this_thread::yield();
    }
    return std::calloc(n, width);
}

static void* trackedMalloc(size_t n) {
    if (n == sizeBytes) {
        ++allocations;
        ++fullWrites;
        if (fail) return nullptr;
    }
    return std::malloc(n);
}

#define calloc trackedCalloc
#define malloc trackedMalloc
#include "gles_buffer.cpp"
#undef malloc
#undef calloc

GLDispatch::GLDispatch() = default;
GLDispatch GLEScontext::s_glDispatch;
decltype(GLDispatch::glMapBufferRange) GLDispatch::glMapBufferRange = nullptr;
decltype(GLDispatch::glGetIntegerv) GLDispatch::glGetIntegerv = nullptr;
decltype(GLDispatch::glBindBuffer) GLDispatch::glBindBuffer = nullptr;
decltype(GLDispatch::glUnmapBuffer) GLDispatch::glUnmapBuffer = nullptr;
decltype(GLDispatch::glBufferData) GLDispatch::glBufferData = nullptr;

struct Memory : gfxstream::Stream {
    std::vector<unsigned char> bytes;
    std::optional<std::string> error;
    size_t pos = 0;

    ssize_t read(void* dst, size_t n) override {
        CHECK(pos + n <= bytes.size());
        std::memcpy(dst, bytes.data() + pos, n);
        pos += n;
        return n;
    }
    ssize_t write(const void* src, size_t n) override {
        if (n) {
            CHECK(src != nullptr);
            const auto* p = static_cast<const unsigned char*>(src);
            bytes.insert(bytes.end(), p, p + n);
        }
        return n;
    }
    bool hasErrors() const override { return false; }
    const std::optional<std::string>& getErrors() const override { return error; }
    void addErrorV(const char*, va_list) const override { CHECK(false); }
};

int main() {
    auto owner = std::make_shared<GLESbuffer>();
    auto& buffer = *owner;
    CHECK(buffer.setBuffer(sizeBytes, GL_STATIC_DRAW, nullptr));
    CHECK(allocations == 0);
    CHECK(buffer.getSize() == sizeBytes && buffer.getUsage() == GL_STATIC_DRAW);
    CHECK(!buffer.fullyConverted());
    unsigned char value = 7;
    CHECK(!buffer.setSubBuffer(~0u, 2, &value));
    CHECK(!buffer.setSubBuffer(sizeBytes, 1, &value));
    CHECK(buffer.setSubBuffer(sizeBytes, 0, nullptr));
    CHECK(allocations == 0);
    // A successful map wins. On a failed map or on a backend without mapping,
    // an untouched buffer still needs exactly sizeBytes bytes in the snapshot.
    static std::array<unsigned char, sizeBytes> gpu;
    gpu.fill(0x51);
    static GLuint bound = 4;
    static int maps = 0;
    static int unmaps = 0;
    static bool mapOk = false;
    static bool restored = false;
    GLDispatch::glGetIntegerv = [](GLenum name, GLint* out) {
        CHECK(name == GL_ARRAY_BUFFER_BINDING);
        *out = bound;
    };
    GLDispatch::glBindBuffer = [](GLenum target, GLuint name) {
        CHECK(target == GL_ARRAY_BUFFER);
        bound = name;
    };
    GLDispatch::glUnmapBuffer = [](GLenum target) -> GLboolean {
        CHECK(target == GL_ARRAY_BUFFER && bound == 9);
        ++unmaps;
        return GL_TRUE;
    };
    buffer.setBinded();
    Memory noMap;
    buffer.onSave(&noMap, 9);
    CHECK(noMap.bytes.size() == sizeBytes + 13);
    CHECK(noMap.bytes.back() == 1);
    CHECK(std::all_of(noMap.bytes.begin() + 12, noMap.bytes.end() - 1,
                      [](unsigned char b) { return b == 0; }));
    GLDispatch::glMapBufferRange = [](GLenum target, GLintptr off, GLsizeiptr n,
                                      GLbitfield mode) -> void* {
        CHECK(target == GL_ARRAY_BUFFER && bound == 9 && off == 0);
        CHECK(n == sizeBytes && mode == GL_MAP_READ_BIT);
        ++maps;
        return mapOk ? gpu.data() : nullptr;
    };
    Memory fallback;
    buffer.onSave(&fallback, 9);
    CHECK(bound == 4 && maps == 1 && unmaps == 0 && fallback.bytes == noMap.bytes);
    mapOk = true;
    Memory mapped;
    buffer.onSave(&mapped, 9);
    CHECK(bound == 4 && maps == 2 && unmaps == 1 && allocations == 0);
    CHECK(std::equal(gpu.begin(), gpu.end(), mapped.bytes.begin() + 12));
#ifdef __cpp_exceptions
    // Allocation failure must stop the restore before consuming the payload.
    Memory truncated = mapped;
    fail = true;
    try {
        GLESbuffer unexpected(&truncated);
        CHECK(false);
    } catch (const std::bad_alloc&) {
        CHECK(truncated.pos == 12);
    }
    fail = false;
#endif
    GLESbuffer loaded(&mapped);
    CHECK(loaded.needRestore() && loaded.wasBinded() && loaded.getSize() == sizeBytes);
    CHECK(!loaded.fullyConverted() && mapped.pos == mapped.bytes.size());
    Memory copy;
    loaded.onSave(&copy, 9);
    CHECK(copy.bytes == mapped.bytes && maps == 2);
    GLDispatch::glBufferData = [](GLenum target, GLsizeiptr n, const GLvoid* p, GLenum usage) {
        CHECK(target == GL_ARRAY_BUFFER && bound == 17 && usage == GL_STATIC_DRAW);
        CHECK(n == sizeBytes && std::memcmp(p, gpu.data(), sizeBytes) == 0);
        restored = true;
    };
    loaded.restore(3, [](NamedObjectType, ObjectLocalName) { return 17; });
    CHECK(restored && !loaded.needRestore());
    GLDispatch::glMapBufferRange = nullptr;

    // A first access that fails must not leave a published pointer or an
    // offset from null. Retrying a sub-update must initialize the untouched bytes.
    GLESpointer pointer;
    pointer.setBuffer(2, GL_FLOAT, 8, owner, 1, 4);
    fail = true;
    CHECK(!buffer.getData() && !pointer.getBufferData());
    CHECK(!buffer.setSubBuffer(4, 1, &value));
    fail = false;
    allocations = 0;
    CHECK(buffer.setSubBuffer(sizeBytes - 1, 1, &value));
    CHECK(buffer.setSubBuffer(4, 1, &value));
    const auto* data = static_cast<unsigned char*>(buffer.getData());
    CHECK(data && data + 4 == pointer.getBufferData() && allocations == 1 && fullWrites == 0);
    CHECK(data[4] == 7 && data[0] == 0 && data[sizeBytes - 1] == 7);
    Memory partial;
    buffer.onSave(&partial, 9);
    CHECK(std::memcmp(partial.bytes.data() + 12, data, sizeBytes) == 0);
    RangeList all, converted;
    all.addRange(Range(0, sizeBytes));
    buffer.getConversions(all, converted);
    CHECK(buffer.fullyConverted() && converted.size() == 1);
    CHECK(buffer.setSubBuffer(4, 1, &value));
    RangeList dirty;
    buffer.getConversions(all, dirty);
    CHECK(dirty.size() == 1 && dirty[0] == Range(4, 1));

    fail = true;
    CHECK(buffer.setBuffer(sizeBytes, GL_DYNAMIC_DRAW, gpu.data()));
    CHECK(allocations == 1 && !buffer.fullyConverted() && data == buffer.getData());
    fail = false;
    CHECK(std::memcmp(buffer.getData(), gpu.data(), sizeBytes) == 0);
    CHECK(buffer.getUsage() == GL_DYNAMIC_DRAW);
    CHECK(buffer.setBuffer(sizeBytes - 1, GL_DYNAMIC_DRAW, gpu.data()));
    fail = true;
    CHECK(!buffer.setBuffer(sizeBytes, GL_STATIC_DRAW, gpu.data()));
    CHECK(fullWrites == 1);
    CHECK(buffer.getSize() == sizeBytes - 1 && buffer.getUsage() == GL_DYNAMIC_DRAW);
    CHECK(std::memcmp(buffer.getData(), gpu.data(), sizeBytes - 1) == 0);
    fail = false;
    allocations = 0;
    CHECK(buffer.setBuffer(sizeBytes, GL_STATIC_DRAW, gpu.data()));
    CHECK(allocations == 1 && fullWrites == 2);
    CHECK(std::memcmp(buffer.getData(), gpu.data(), sizeBytes) == 0);
    CHECK(buffer.setBuffer(sizeBytes, GL_DYNAMIC_DRAW, gpu.data()));
    CHECK(allocations == 1);
    CHECK(buffer.setBuffer(0, GL_STATIC_DRAW, nullptr));
    CHECK(buffer.setSubBuffer(0, 0, nullptr) && !pointer.getBufferData());
    Memory empty;
    buffer.onSave(&empty, 1);
    CHECK(empty.bytes.size() == 13 && empty.bytes.back() == 1);

    // Shared contexts may ask for the first CPU pointer simultaneously.
    for (int round = 0; round < 32; ++round) {
        allocations = 0;
        CHECK(buffer.setBuffer(sizeBytes, GL_STATIC_DRAW, nullptr));
        CHECK(buffer.wasBinded() && allocations == 0);
        std::array<void*, 8> seen{};
        std::atomic<bool> start{false};
        std::array<std::thread, 8> threads;
        for (size_t i = 0; i < threads.size(); ++i) {
            threads[i] = std::thread([&, i] {
                while (!start.load()) std::this_thread::yield();
                seen[i] = buffer.getData();
            });
        }
        start = true;
        for (auto& t : threads) t.join();
        CHECK(allocations == 1);
        for (auto p : seen) CHECK(p && p == seen.front());
        CHECK(*static_cast<unsigned char*>(pointer.getBufferData()) == 0);
    }
    std::puts("GLESbuffer checks passed");
    return 0;
}
