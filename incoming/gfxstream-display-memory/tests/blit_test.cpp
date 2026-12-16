#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <map>
#include <memory>
#include <optional>
#include <utility>
#include <vector>

#define EGL_NO_PLATFORM_SPECIFIC_TYPES
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES3/gl31.h>
#include <GLES2/gl2ext.h>
#include "context_helper.h"
#include "gfxstream/host/gfxstream_format.h"

#define GFXSTREAM_ENABLE_HOST_GLES 1
#define GL_SCOPED_DEBUG_GROUP(...)
#define GFXSTREAM_ERROR(...)
#define GFXSTREAM_INFO(...)
#define GFXSTREAM_FATAL(...) assert(false)

namespace gfxstream {
namespace base {
struct ManagedDescriptor {
    using DescriptorType = int;
    std::optional<int> get() { return 42; }
    void release() {}
};
}  // namespace base
using base::ManagedDescriptor;

struct Stream {
    std::vector<uint32_t> words;
    size_t offset = 0;
    bool fail = false;
    void putBe32(uint32_t word) { words.push_back(word); }
    uint32_t getBe32() { return words.at(offset++); }
    bool hasErrors() const { return fail; }
};

namespace host {
struct FeatureSet {};
namespace gl {
using HandleType = uint32_t;
struct ComposeLayer {};
struct Rect {};
struct PixelReadFormats {} formats;
struct TextureDraw {};
struct TextureResize {
    TextureResize(int, int) {}
    void abandonGlResources() {}
};
struct YUVConverter {
    YUVConverter(int, int, GfxstreamFormat) {}
    void abandonGlResources() {}
};
enum class DiagnosticEvent { CleanupDeferred, CleanupRecovered, CleanupAbandoned };
struct ReadbackDiagnostics {
    static ReadbackDiagnostics get() { return {}; }
    bool shouldLog(DiagnosticEvent) { return false; }
    void colorBufferCreated(uint64_t) {}
    void colorBufferReleased(uint64_t) {}
    void cleanupDeferred(uint64_t) {}
    void cleanupFinished(uint64_t, bool) {}
};
constexpr int SELECTED_RENDERER_HOST = 1;
int get_gfxstream_renderer() { return SELECTED_RENDERER_HOST; }
void* SafePointerFromUInt(uintptr_t id) { return reinterpret_cast<void*>(id); }

struct TestContext : ContextHelper {
    int depth = 0;
    bool fail = false;
    bool setupContext() override { ++depth; return !fail; }
    bool isBound() const override { return depth > 0 && !fail; }
    void teardownContext() override { assert(depth > 0); --depth; }
} context;

struct Storage {
    GLuint width, height;
    GLint internalFormat;
    GLenum components, type;
    bool operator==(const Storage&) const = default;
};
struct GL {
    std::map<GLuint, Storage> textures;
    GLuint next = 0, bound = 0;
    GLint alignment = 4, unpack = 0;
    GLint rowLength = 0, skipPixels = 0, skipRows = 0;
    GLsizei zeroRows = 0;
    int zeroUploads = 0;
    GLenum error = GL_NO_ERROR;
    int oomAt = 0;
    GLenum glGetError() { return std::exchange(error, GL_NO_ERROR); }
    void glBindBuffer(GLenum key, GLuint name) {
        assert(key == GL_PIXEL_UNPACK_BUFFER);
        unpack = name;
    }
    void glGetIntegerv(GLenum key, GLint* out) {
        if (key == GL_UNPACK_ROW_LENGTH) { *out = rowLength; return; }
        if (key == GL_UNPACK_SKIP_PIXELS) { *out = skipPixels; return; }
        if (key == GL_UNPACK_SKIP_ROWS) { *out = skipRows; return; }
        if (key == GL_DRAW_FRAMEBUFFER_BINDING) { *out = drawFbo; return; }
        if (key == GL_PIXEL_UNPACK_BUFFER_BINDING) *out = unpack;
        else *out = key == GL_UNPACK_ALIGNMENT ? alignment : static_cast<GLint>(bound);
    }
    void glPixelStorei(GLenum key, GLint value) {
        if (key == GL_UNPACK_ALIGNMENT) alignment = value;
        else if (key == GL_UNPACK_ROW_LENGTH) rowLength = value;
        else if (key == GL_UNPACK_SKIP_PIXELS) skipPixels = value;
        else if (key == GL_UNPACK_SKIP_ROWS) skipRows = value;
        else assert(false);
    }
    void glGenTextures(int count, GLuint* name) {
        assert(context.isBound() && count == 1);
        *name = ++next;
        textures.emplace(*name, Storage{});
    }
    void glBindTexture(GLenum, GLuint name) {
        assert(!name || textures.count(name));
        bound = name;
    }
    void glTexImage2D(GLenum, int, GLint fmt, GLuint w, GLuint h, int, GLenum c, GLenum t, void*) {
        assert(context.isBound() && bound && !unpack);
        textures.at(bound) = {w, h, fmt, c, t};
        if (oomAt && --oomAt == 0) error = GL_OUT_OF_MEMORY;
    }
    void glEGLImageTargetTexture2DOES(GLenum, EGLImageKHR);
    void glDeleteTextures(int count, const GLuint* names) {
        assert(context.isBound());
        for (int i = 0; i < count; ++i) {
            if (names[i]) assert(textures.erase(names[i]) == 1);
            if (names[i] == bound) bound = 0;
        }
    }
    void glTexParameteri(GLenum, GLenum, GLint) {}
    int finishes = 0;
    void glFinish() { ++finishes; }
    enum Failure { None, Import, StorageAlloc, Image, Incomplete, Clear, Read, Upload } failure = None;
    GLuint drawFbo = 6, memory = 0, temporary = 0;
    bool scissor = true, discard = true;
    std::array<GLboolean, 4> mask = {1, 0, 1, 0};
    int reads = 0, uploads = 0, clears = 0, flushes = 0, fences = 0;
    void glGetBooleanv(GLenum key, GLboolean* out) {
        assert(key == GL_COLOR_WRITEMASK);
        for (int i = 0; i < 4; ++i) out[i] = mask[i];
    }
    void glColorMask(GLboolean r, GLboolean g, GLboolean b, GLboolean a) { mask = {r, g, b, a}; }
    bool& glIsEnabled(GLenum key) {
        assert(key == GL_SCISSOR_TEST || key == GL_RASTERIZER_DISCARD);
        return key == GL_SCISSOR_TEST ? scissor : discard;
    }
    void glEnable(GLenum key) { glIsEnabled(key) = true; }
    void glDisable(GLenum key) { glIsEnabled(key) = false; }
    void glGenFramebuffers(int, GLuint* name) { assert(!temporary); *name = temporary = 9; }
    void glBindFramebuffer(GLenum target, GLuint name) {
        assert(target == GL_DRAW_FRAMEBUFFER);
        drawFbo = name;
    }
    void glFramebufferTexture2D(GLenum target, GLenum, GLenum, GLuint texture, int) {
        assert(target == GL_DRAW_FRAMEBUFFER && drawFbo == 9 && texture == bound);
    }
    GLenum glCheckFramebufferStatus(GLenum) {
        return failure == Incomplete || failure == Upload ? GL_FRAMEBUFFER_UNSUPPORTED
                                                          : GL_FRAMEBUFFER_COMPLETE;
    }
    void glClearBufferfv(GLenum buffer, GLint index, const GLfloat* rgba) {
        assert(buffer == GL_COLOR && !index && drawFbo == 9 && !scissor && !discard);
        for (int i = 0; i < 4; ++i) assert(mask[i] && rgba[i] == 0.0f);
        if (failure == Clear) error = GL_INVALID_OPERATION;
        ++clears;
    }
    void glDeleteFramebuffers(int, GLuint* name) {
        assert(*name && *name == temporary && drawFbo == 6);
        temporary = 0;
    }
    void glCreateMemoryObjectsEXT(int, GLuint* name) { assert(!memory); *name = memory = 1; }
    void glDeleteMemoryObjectsEXT(int, GLuint* name) { assert(*name == memory); memory = 0; }
    void glMemoryObjectParameterivEXT(GLuint, GLenum, const GLint*) {}
    void glImportMemoryWin32HandleEXT(GLuint, uint64_t, GLenum, int) {
        if (failure == Import) error = GL_INVALID_OPERATION;
    }
    void glImportMemoryFdEXT(GLuint m, uint64_t s, GLenum f, int fd) {
        glImportMemoryWin32HandleEXT(m, s, f, fd);
    }
    void glTexParameteriHOST(GLenum, GLenum, GLint) {}
    void glTexStorageMem2DEXT(GLenum, int, GLenum fmt, GLuint w, GLuint h, GLuint obj, int) {
        assert(bound && obj == memory && obj);
        if (failure == StorageAlloc) error = GL_OUT_OF_MEMORY;
        textures.at(bound) = {w, h, static_cast<GLint>(fmt), GL_RGBA, GL_UNSIGNED_BYTE};
    }
    void glTexSubImage2D(GLenum target, GLint level, GLint x, GLint y, GLsizei width,
                         GLsizei height, GLenum fmt, GLenum type, const void* pixels) {
        assert(context.isBound() && target == GL_TEXTURE_2D && !level && !x && y == zeroRows);
        assert(fmt == GL_RGBA && type == GL_UNSIGNED_BYTE && pixels);
        assert(!unpack && alignment == 1 && !rowLength && !skipPixels && !skipRows);
        assert(width == 257 && height > 0 && width * height <= 65536);
        assert(textures.at(bound).width == 257 && textures.at(bound).height == 257);
        const auto* bytes = static_cast<const uint8_t*>(pixels);
        for (int i = 0; i < width * height * 4; ++i) assert(!bytes[i]);
        zeroRows += height;
        if (++zeroUploads == 2 && failure == Upload) error = GL_OUT_OF_MEMORY;
    }
    void glFlush() { ++flushes; }
} s_gles2;

struct EGL {
    std::map<EGLImageKHR, Storage> images, saved;
    unsigned next = 0;
    int failAt = 0;
    EGLContext eglGetCurrentContext() { assert(context.isBound()); return nullptr; }
    EGLImageKHR eglCreateImageKHR(EGLDisplay, EGLContext, EGLenum, EGLClientBuffer tex, const EGLint*) {
        if (failAt && --failAt == 0) return nullptr;
        auto image = SafePointerFromUInt(++next);
        images.emplace(image, s_gles2.textures.at(reinterpret_cast<uintptr_t>(tex)));
        return image;
    }
    void eglDestroyImageKHR(EGLDisplay, EGLImageKHR image) {
        assert(context.isBound() && images.erase(image) == 1);
    }
} s_egl;

void GL::glEGLImageTargetTexture2DOES(GLenum, EGLImageKHR image) {
    textures.at(bound) = s_egl.images.at(image);
}

#include "color.inc"

bool ColorBufferGl::readContents(std::vector<uint8_t>* bytes) {
    ++s_gles2.reads;
    bytes->assign(m_numBytes, 123);
    return s_gles2.failure != GL::Read;
}
bool ColorBufferGl::replaceContents(const void* bytes, size_t size) {
    ++s_gles2.uploads;
    assert(size && size == m_numBytes && *static_cast<const uint8_t*>(bytes) == 123);
    return true;
}
void ColorBufferGl::setSync(bool) { ++s_gles2.fences; }

struct Buffer {
    std::unique_ptr<ColorBufferGl> gl;
    ColorBufferGl* getColorBufferGl() { return gl.get(); }
};
using ColorBufferPtr = std::shared_ptr<Buffer>;
using AutoLock = std::lock_guard<std::mutex>;

constexpr size_t kNumMaxColorBuffers = 16000;
struct Frame {
    Frame* m_emulationGl = this;
    std::mutex m_colorBufferMapLock;
    struct Ref { ColorBufferPtr cb; };
    std::map<HandleType, Ref> m_colorbuffers;
    ContextHelper* getPbufferSurfaceContextHelper() { return &context; }
    bool beforeCleanup() {
#include "cleanup.inc"
        return true;
    }
    bool beforeImport() {
#include "import.inc"
        return true;
    }
    bool beforeRestore() {
#include "restore.inc"
        return true;
    }
    unsigned preSaves = 0;
    void preSave(Stream*, int) {
        assert(context.isBound());
        ++preSaves;
        s_egl.saved = s_egl.images;
    }
    bool save(Stream* stream) {
        int textureSaver = 0;
#include "save.inc"
        for (auto& [handle, ref] : m_colorbuffers) {
            if (!ref.cb->gl->onSave(stream)) return false;
        }
        return true;
    }
    void add(HandleType id, bool fast, GfxstreamFormat fmt, int width = 96, int height = 54) {
        auto buffer = std::make_shared<Buffer>();
        buffer->gl = ColorBufferGl::create(nullptr, width, height, fmt, id, &context, nullptr,
                                           fast, {}, formats);
        assert(buffer->gl);
        m_colorbuffers[id].cb = buffer;
    }
};

void check(size_t count) {
    assert(context.depth == 0 && s_gles2.alignment == 4);
    assert(s_gles2.textures.size() == count && s_egl.images.size() == count);
}

void sharedImport(GL::Failure failure, bool preserve = false, bool fast = true,
                  GfxstreamFormat fmt = GfxstreamFormat::R8G8B8A8_UNORM) {
    Frame frame;
    // Odd width and a short final batch on the fallback path.
    frame.add(9, fast, fmt, 257, 257);
    auto& gl = *frame.m_colorbuffers.at(9).cb->gl;
    const auto texture = gl.getTexture();
    auto& g = s_gles2;
    const auto originalMask = g.mask;
    g.reads = g.uploads = g.clears = g.flushes = g.fences = g.finishes = 0;
    const bool retry = failure == GL::Clear || failure == GL::Incomplete || failure == GL::Upload;
    g.zeroRows = g.zeroUploads = 0;
    if (retry) {
        g.unpack = 42;
        g.alignment = 8;
        g.rowLength = 512;
        g.skipPixels = 7;
        g.skipRows = 3;
    }
    g.failure = failure;
    if (failure == GL::Image) s_egl.failAt = 1;
    const bool ok = gl.importMemory({}, 65536, true, false, preserve);
    g.failure = GL::None;
    assert(ok == (failure == GL::None || failure == GL::Clear || failure == GL::Incomplete));
    if (retry) {
        assert(g.zeroUploads == 2 && g.zeroRows == 257);
        assert(g.unpack == 42 && g.alignment == 8 && g.rowLength == 512);
        assert(g.skipPixels == 7 && g.skipRows == 3);
        g.unpack = g.rowLength = g.skipPixels = g.skipRows = 0;
        g.alignment = 4;
    } else {
        assert(g.zeroUploads == 0);
    }
    assert((gl.getTexture() != texture) == ok);
    assert(g.scissor && g.discard && g.mask == originalMask && g.drawFbo == 6 && !g.temporary);
    check(fast ? 1 : 2);
    const bool copy = preserve || !fast || fmt != GfxstreamFormat::R8G8B8A8_UNORM;
    assert(g.reads == int(copy) && g.uploads == int(ok && copy));
    assert(g.clears == int((failure == GL::None && !copy) || failure == GL::Clear));
    assert(g.finishes == int((ok && !copy) || failure == GL::Upload));
    frame.m_colorbuffers.clear();
    assert(!g.memory);
    check(0);
}

void roundTrip(bool fast, bool loadFast, GfxstreamFormat fmt) {
    Frame frame;
    frame.add(9, fast, fmt);
    check(fast ? 1 : 2);
    if (fmt == GfxstreamFormat::R8G8B8A8_UNORM) {
        RecursiveScopedContextBind bind(&context);
        fmt = GfxstreamFormat::R5G6B5_UNORM;
        frame.m_colorbuffers.at(9).cb->gl->reformat(fmt);
    }
    check(fast ? 1 : 2);
    Stream stream;
    for (int i = 0; i < 2; ++i) {
        stream = {};
        auto bound = s_gles2.bound;
        assert(frame.save(&stream));
        assert(s_gles2.bound == bound);
        check(fast ? 1 : 2);
        const auto& words = stream.words;
        assert(words.size() == 7 && words[0] == 9 && words[1] == 96 && words[2] == 54);
        assert(words[3] == static_cast<uint32_t>(fmt) && words[4] != words[5] && words[6] == 1);
        auto primary = s_egl.saved.at(SafePointerFromUInt(words[4]));
        assert(primary == s_egl.saved.at(SafePointerFromUInt(words[5])));
        assert(primary.width == 96 && primary.height == 54);
        assert(primary.internalFormat == (fmt == GfxstreamFormat::NV12 ? GL_RGBA8 : GL_RGB565));
    }
    frame.m_colorbuffers.clear();
    check(0);
    s_egl.images = s_egl.saved;
    auto loaded = ColorBufferGl::onLoad(&stream, nullptr, &context, nullptr, loadFast, {}, formats);
    assert(loaded && stream.offset == 7);
    loaded->restore();
    check(loadFast ? 1 : 2);
    assert(s_egl.images.count(SafePointerFromUInt(stream.words[4])));
    context.fail = true;
    loaded.reset();
    assert(context.hasPendingCleanup());
    context.fail = false;
    { RecursiveScopedContextBind bind(&context); }
    check(0);
}

void imageLess(bool fast) {
    Frame frame;
    s_egl.failAt = 1;
    frame.add(7, fast, GfxstreamFormat::R8G8B8A8_UNORM);
    Stream stream;
    assert(frame.save(&stream));
    assert(frame.preSaves == 1 && s_egl.saved.empty());
    assert(stream.words.size() == 7 && !stream.words[4] && !stream.words[5]);
    {
        RecursiveScopedContextBind bind(&context);
        frame.m_colorbuffers.at(7).cb->gl->reformat(GfxstreamFormat::R5G6B5_UNORM);
    }
    check(fast ? 1 : 2);
    frame.m_colorbuffers.clear();
    check(0);
    auto loaded = ColorBufferGl::onLoad(&stream, nullptr, &context, nullptr, fast, {}, formats);
    assert(loaded && loaded->getTexture());
    auto texture = loaded->getTexture();
    loaded->restore();
    loaded->restore();
    assert(loaded->getTexture() == texture);
    check(fast ? 1 : 2);
}

void invalidPair() {
    Frame frame;
    frame.add(1, true, GfxstreamFormat::R8G8B8A8_UNORM);
    frame.add(2, false, GfxstreamFormat::R8G8B8A8_UNORM);
    auto* slow = frame.m_colorbuffers.at(2).cb->gl.get();
    for (int failedImage : {2, 1}) {
        {
            RecursiveScopedContextBind bind(&context);
            s_egl.failAt = failedImage;
            slow->reformat(GfxstreamFormat::R5G6B5_UNORM);
        }
        Stream stream;
        assert(!frame.save(&stream));
        assert(!frame.preSaves && stream.words.empty());
        assert(s_gles2.textures.size() == 3 && s_egl.images.size() == 2);
    }
}

void failures() {
    Frame frame;
    for (int i = 1; i <= 3; ++i) frame.add(i, i != 3, GfxstreamFormat::R8G8B8A8_UNORM);
    check(4);
    Stream stream;
    context.fail = true;
    assert(!frame.beforeCleanup() && !frame.beforeImport() && !frame.beforeRestore());
    assert(!frame.save(&stream));
    context.fail = false;
    assert(frame.beforeCleanup() && frame.beforeImport() && frame.beforeRestore());
    check(4);
    auto bound = s_gles2.bound;
    s_gles2.unpack = 42;
    s_gles2.oomAt = 2;
    assert(!frame.save(&stream));
    assert(s_gles2.unpack == 42 && s_gles2.bound == bound);
    check(4);
    s_egl.failAt = 2;
    assert(!frame.save(&stream));
    assert(s_gles2.unpack == 42 && s_gles2.bound == bound);
    check(4);
    assert(!frame.preSaves);
    stream.fail = true;
    assert(!frame.save(&stream));
    check(4);
    stream = {};
    s_gles2.error = GL_INVALID_OPERATION;
    assert(frame.save(&stream));
    assert(s_gles2.unpack == 42 && s_gles2.bound == bound);
    s_gles2.unpack = 0;
    check(4);
}

}  // namespace gl
}  // namespace host
}  // namespace gfxstream

int main() {
    using namespace gfxstream::host;
    for (bool fast : {false, true}) {
        gl::imageLess(fast);
        gl::check(0);
        for (bool loadFast : {false, true}) {
            gl::roundTrip(fast, loadFast, GfxstreamFormat::R8G8B8A8_UNORM);
            gl::roundTrip(fast, loadFast, GfxstreamFormat::NV12);
        }
    }
    for (auto failure : {gl::GL::None, gl::GL::Import, gl::GL::StorageAlloc, gl::GL::Image,
                         gl::GL::Incomplete, gl::GL::Clear, gl::GL::Upload}) gl::sharedImport(failure);
    gl::sharedImport(gl::GL::Read, true);
    gl::sharedImport(gl::GL::None, true);
    gl::sharedImport(gl::GL::None, false, false);
    gl::sharedImport(gl::GL::None, false, true, GfxstreamFormat::R5G6B5_UNORM);
    gl::invalidPair();
    gl::check(0);
    gl::failures();
    gl::check(0);
    std::puts("PASS: 11 shared imports, 8 blit round trips and mixed-buffer snapshot failures");
}
