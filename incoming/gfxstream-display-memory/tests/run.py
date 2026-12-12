"""Exercise the patched implementations against a counting GL/EGL dispatch."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def section(source, start, end):
    first = source.index(start)
    return source[first:source.index(end, first)]


def extract(root, work):
    gl = root / "host/gl"
    source = (gl / "color_buffer_gl.cpp").read_text(encoding="utf-8")
    header = (gl / "color_buffer_gl.h").read_text(encoding="utf-8")
    frame = (root / "host/frame_buffer.cpp").read_text(encoding="utf-8")
    definitions = [
        section(header, "class ColorBufferGl {", "typedef std::shared_ptr<ColorBufferGl>"),
        section(source, "struct ColorBufferGlCleanup {", "// Lazily create and bind"),
        section(source, "std::optional<GLenum> GetSizedInternalFormat", "}  // namespace"),
        section(source, "std::unique_ptr<ColorBufferGl> ColorBufferGl::create(",
                "static void convertRgbaToRgbPixels"),
        section(source, "bool ColorBufferGl::createBlitImage()", "void ColorBufferGl::swapYUVTextures"),
        section(source, "HandleType ColorBufferGl::getHndl()", "void ColorBufferGl::postLayer"),
        section(source, "static bool clearImportedRgba8(", "bool ColorBufferGl::importEglNativePixmap"),
    ]
    save = section(frame[frame.index("bool FrameBuffer::Impl::onSave("):],
                   "std::unique_ptr<RecursiveScopedContextBind> bind;",
                   "// Don't save subWindow")
    load = section(frame, "bool FrameBuffer::Impl::onLoad(", "// Restore Vulkan state")
    bind = "std::unique_ptr<RecursiveScopedContextBind> bind;"
    for name, start in [("cleanup", load.index(bind)), ("restore", load.rindex(bind)),
                        ("import", load.index("#if", load.index("snapshot load: load color buffers")))]:
        guard = load[start:load.index("#endif", start) + len("#endif")]
        (work / f"{name}.inc").write_text(guard + "\n", encoding="utf-8")
    (work / "color.inc").write_text("\n".join(definitions), encoding="utf-8")
    (work / "save.inc").write_text(save, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gfxstream", type=Path)
    parser.add_argument("--cxx", default=os.environ.get("CXX", "clang++"))
    args = parser.parse_args()
    root = args.gfxstream.resolve()
    harness = Path(__file__).resolve().with_name("blit_test.cpp")
    with tempfile.TemporaryDirectory(prefix="blit-") as tmp:
        work = Path(tmp)
        extract(root, work)
        binary = work / ("blit_test.exe" if os.name == "nt" else "blit_test")
        includes = [work, root / "host/gl", root / "host/common/include",
                    root / "third_party/opengl/include"]
        if Path(args.cxx).stem.lower() in {"cl", "clang-cl"}:
            flags = ["/nologo", "/std:c++20", "/EHsc", *("/I" + str(p) for p in includes),
                     str(harness), "/Fe:" + str(binary)]
        else:
            flags = ["-std=c++20", *("-I" + str(p) for p in includes),
                     str(harness), "-o", str(binary)]
        subprocess.run([args.cxx, *flags], check=True, cwd=work)
        subprocess.run([str(binary)], check=True, cwd=work)


if __name__ == "__main__":
    main()
