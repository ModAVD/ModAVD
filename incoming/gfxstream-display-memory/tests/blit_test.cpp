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

namespace gfxstream {
namespace base { class ManagedDescriptor; }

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
    GLenum error = GL_NO_ERROR;
    int oomAt = 0;
    GLenum glGetError() { return std::exchange(error, GL_NO_ERROR); }
    void glBindBuffer(GLenum key, GLuint name) {
        assert(key == GL_PIXEL_UNPACK_BUFFER);
        unpack = name;
    }
    void glGetIntegerv(GLenum key, GLint* out) {
        if (key == GL_PIXEL_UNPACK_BUFFER_BINDING) *out = unpack;
        else *out = key == GL_UNPACK_ALIGNMENT ? alignment : static_cast<GLint>(bound);
    }
    void glPixelStorei(GLenum key, GLint value) { assert(key == GL_UNPACK_ALIGNMENT); alignment = value; }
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
    void glFinish() {}
    void glDeleteFramebuffers(int, GLuint*) { assert(false); }
    void glDeleteMemoryObjectsEXT(int, GLuint*) { assert(false); }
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
    void add(HandleType id, bool fast, GfxstreamFormat fmt) {
        auto buffer = std::make_shared<Buffer>();
        buffer->gl = ColorBufferGl::create(nullptr, 96, 54, fmt, id, &context, nullptr,
                                           fast, {}, formats);
        assert(buffer->gl);
        m_colorbuffers[id].cb = buffer;
    }
};

void check(size_t count) {
    assert(context.depth == 0 && s_gles2.alignment == 4);
    assert(s_gles2.textures.size() == count && s_egl.images.size() == count);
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
    gl::invalidPair();
    gl::check(0);
    gl::failures();
    gl::check(0);
    std::puts("PASS: 8 blit round trips and mixed-buffer snapshot failures");
}
