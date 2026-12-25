"""Run in a Visual Studio Developer shell with Python 3.10+ and C++20.

    python check_anb_release.py <patched-gfxstream>
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def between(text: str, begin: str, end: str) -> str:
    start = text.index(begin)
    return text[start:text.index(end, start)]


def extract(tree: Path, tmp: Path) -> None:
    def read(name):
        return (tree / "host/vulkan" / name).read_text(encoding="utf-8")

    h = read("vk_common_operations.h")
    c = read("vk_common_operations.cpp")
    ah = read("vk_android_native_buffer_operations.h")
    ac = read("vk_android_native_buffer_operations.cpp")

    def method(name):
        match = re.search(rf"^.+ VkEmulation::{name}\(", c, re.M)
        if not match:
            raise ValueError(f"Missing VkEmulation::{name}")
        return c[match.start():c.index("\n}", match.start()) + 2]

    declarations = between(h, "    struct ExternalMemoryInfo {", "    bool allocExternalMemory(")
    declarations += between(h, "    bool getColorBufferShareInfo(", "    bool getColorBufferAllocationInfo(")
    methods = between(c, "void VkEmulation::PendingAnbRelease::finish()", "bool VkEmulation::getColorBufferAllocationInfoLocked(")
    for name in ("findBackedColorBufferLocked", "getColorBufferInfo",
                 "releaseColorBufferForGuestUse", "releaseColorBufferForGuestUseLocked"):
        methods += "\n" + method(name)
    # Skip only the queue/timeline setup and teardown, which require the emulator.
    fields = between(ah, "    VulkanDispatch* mDeviceDispatch", "    struct InFlightAcquireCommandBuffer")
    fields += between(ah, "    static std::unique_ptr<AndroidNativeBufferInfo> create(", "    AndroidNativeBufferInfo(const")
    create = between(ac, "std::unique_ptr<AndroidNativeBufferInfo> AndroidNativeBufferInfo::create(",
                     "    out->mQsriWaitFencePool =")
    destructor = ac[ac.index("AndroidNativeBufferInfo::~AndroidNativeBufferInfo()"):]
    create += "    return out;\n}\nAndroidNativeBufferInfo::~AndroidNativeBufferInfo() {\n"
    create += between(destructor, "    if (mImage != VK_NULL_HANDLE)", "\n}") + "\n}\n"
    for name, code in (("emulation", declarations), ("methods", methods), ("fields", fields), ("anb", create)):
        (tmp / f"{name}.inc").write_text(code, encoding="utf-8")


def main(tree: Path) -> None:
    compiler = shutil.which("cl") or shutil.which("c++") or shutil.which("clang++")
    if not compiler:
        raise SystemExit("Put a C++20 compiler in PATH")
    fixture = Path(__file__).with_name("anb_release_test.cpp").resolve()
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        extract(tree, tmp)
        exe = tmp / "check.exe"
        includes = [tree / "third_party/vulkan/include", tree / "common/base/include", tmp]
        if Path(compiler).stem.lower() == "cl":
            args = ["/nologo", "/std:c++20", "/EHsc", "/utf-8", f"/Fe:{exe}",
                    *(f"/I{path}" for path in includes)]
        else:
            args = ["-std=c++20", "-pthread", "-o", str(exe), *(f"-I{path}" for path in includes)]
        subprocess.run([compiler, *args, str(fixture)], cwd=tmp, check=True)
        subprocess.run([str(exe)], cwd=tmp, check=True, timeout=20)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]).resolve())
