// Android NDK, API 34. Checks separate buffers across EGL image imports.
#include <android/hardware_buffer.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES3/gl3.h>
#include <GLES2/gl2ext.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>

#define CHECK(expr) do { if (!(expr)) { \
    fprintf(stderr, "line %d: %s, EGL %#x GL %#x\n", __LINE__, #expr, eglGetError(), glGetError()); exit(1); \
} } while (0)

enum { count = 16, width = 1920, height = 1080 };
static EGLDisplay dpy;
static PFNEGLGETNATIVECLIENTBUFFERANDROIDPROC client;
static PFNEGLCREATEIMAGEKHRPROC createImage;
static PFNEGLDESTROYIMAGEKHRPROC destroyImage;
static PFNGLEGLIMAGETARGETTEXTURE2DOESPROC imageTarget;
static AHardwareBuffer* buffers[count];
static GLuint fbo;
static int checkCount;
static void mark(const char *phase, int delay) {
    glFinish();
    CHECK(glGetError() == GL_NO_ERROR);
    struct timespec t;
    CHECK(clock_gettime(CLOCK_BOOTTIME, &t) == 0);
    printf("STAGE %s %ld.%06ld\n", phase, (long)t.tv_sec, t.tv_nsec / 1000);
    fflush(stdout);
    sleep(delay);
}
static void allocate(int i) {
    AHardwareBuffer_Desc desc = {
        .width = width, .height = height, .layers = 1,
        .format = AHARDWAREBUFFER_FORMAT_R8G8B8A8_UNORM,
        .usage = AHARDWAREBUFFER_USAGE_GPU_FRAMEBUFFER | AHARDWAREBUFFER_USAGE_GPU_SAMPLED_IMAGE
    };
    CHECK(AHardwareBuffer_allocate(&desc, &buffers[i]) == 0);
}
static void render(int i, int pass, int write) {
    const EGLint attrs[] = {EGL_IMAGE_PRESERVED_KHR, EGL_TRUE, EGL_NONE};
    EGLClientBuffer cb = client(buffers[i]);
    CHECK(cb);
    EGLImageKHR image = createImage(dpy, EGL_NO_CONTEXT, EGL_NATIVE_BUFFER_ANDROID, cb, attrs);
    CHECK(image != EGL_NO_IMAGE_KHR);
    GLuint tex;
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    imageTarget(GL_TEXTURE_2D, image);
    CHECK(glGetError() == GL_NO_ERROR);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex, 0);
    CHECK(glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE);
    unsigned char expected[] = {(unsigned char)(i * 13 + 20), (unsigned char)(31 + pass * 47),
                                (unsigned char)(255 - i * 10), 255};
    if (write) {
        glClearColor(expected[0]/255.f, expected[1]/255.f, expected[2]/255.f, 1.f);
        // The first write covers just the center pixel. Both corners must
        // stay transparent black across the next import. Pass two fills all.
        if (pass == 0) {
            glEnable(GL_SCISSOR_TEST);
            glScissor((width - 1) / 2, (height - 1) / 2, 1, 1);
        }
        glClear(GL_COLOR_BUFFER_BIT);
        if (pass == 0) glDisable(GL_SCISSOR_TEST);
    }
    for (int k = 0; k <= 2; ++k) {
        unsigned char pixel[4] = {};
        glReadPixels((width - 1) * k / 2, (height - 1) * k / 2, 1, 1,
                     GL_RGBA, GL_UNSIGNED_BYTE, pixel);
        CHECK(glGetError() == GL_NO_ERROR);
        for (int c = 0; c < 4; c++) {
            CHECK(pixel[c] == (pass == 0 && k != 1 ? 0 : expected[c]));
        }
        ++checkCount;
    }
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, 0, 0);
    glDeleteTextures(1, &tex);
    CHECK(destroyImage(dpy, image));
}
int main(void) {
    dpy = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    CHECK(eglInitialize(dpy, NULL, NULL));
    const EGLint config[] = {EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE,
                             EGL_OPENGL_ES3_BIT, EGL_NONE};
    EGLConfig cfg;
    EGLint n;
    CHECK(eglChooseConfig(dpy, config, &cfg, 1, &n) && n == 1);
    const EGLint ctxArgs[] = {EGL_CONTEXT_CLIENT_VERSION, 3, EGL_NONE};
    EGLContext ctx = eglCreateContext(dpy, cfg, EGL_NO_CONTEXT, ctxArgs);
    const EGLint surfaceArgs[] = {EGL_WIDTH, 16, EGL_HEIGHT, 16, EGL_NONE};
    EGLSurface surface = eglCreatePbufferSurface(dpy, cfg, surfaceArgs);
    CHECK(ctx && surface && eglMakeCurrent(dpy, surface, surface, ctx));
    client = (PFNEGLGETNATIVECLIENTBUFFERANDROIDPROC)eglGetProcAddress("eglGetNativeClientBufferANDROID");
    createImage = (PFNEGLCREATEIMAGEKHRPROC)eglGetProcAddress("eglCreateImageKHR");
    destroyImage = (PFNEGLDESTROYIMAGEKHRPROC)eglGetProcAddress("eglDestroyImageKHR");
    imageTarget = (PFNGLEGLIMAGETARGETTEXTURE2DOESPROC)eglGetProcAddress("glEGLImageTargetTexture2DOES");
    CHECK(client && createImage && destroyImage && imageTarget);
    printf("GLES %s\n", glGetString(GL_RENDERER));
    glGenFramebuffers(1, &fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    mark("idle", 8);
    for (int i = 0; i < count; ++i) allocate(i);
    mark("allocated", 8);
    for (int pass = 0; pass < 2; ++pass) {
        for (int i = 0; i < count; ++i) render(i, pass, 1);
        for (int i = count - 1; i >= 0; --i) render(i, pass, 0);
        mark(pass ? "rewrite" : "paint", 8);
    }
    for (int i = 0; i < count; ++i) AHardwareBuffer_release(buffers[i]);
    glDeleteFramebuffers(1, &fbo);
    mark("released", 9);
    CHECK(eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT));
    CHECK(eglDestroySurface(dpy, surface) && eglDestroyContext(dpy, ctx) && eglTerminate(dpy));
    printf("PASS %d pixels\n", checkCount);
    return 0;
}
