"""Compile the patched ColorBuffer lifetime code against a fake Vulkan dispatch.

Run with Python 3.10+ and a C++17 compiler in PATH:
    python check_lazy_colorbuffer.py <patched-gfxstream>
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def extract(source: str) -> str:
    def function(name: str) -> str:
        pattern = rf"^[^\n]*VkEmulation::{name}\([^{{]*\{{.*?^\}}"
        match = re.search(pattern, source, re.M | re.S)
        if not match:
            raise ValueError(f"Missing definition for {name}")
        return match[0].replace("VkEmulation::", "")

    create = function("createVkColorBufferLocked")
    gate = create[create.index("    infoPtr->memory.dedicatedAllocation = useDedicated;"):]
    gate = gate.replace("#ifdef _WIN32", "#if 1")
    bind = function("bindColorBufferBackingLocked")
    # No Android or YCbCr driver in this test. Keep the actual allocation, binding,
    # view creation, failure handling and publication logic on both sides.
    bind = (bind[:bind.index("#ifdef __ANDROID__")] +
            "    int imageViewCi = 0;\n" + bind[bind.index("    VkImageView view ="):])
    for name in ("getColorBufferShareInfo", "exportColorBufferMemory", "getColorBufferInfo",
                 "readColorBufferToBytes", "readColorBufferToBytesLocked", "readColorBufferPixelsScaledCpu",
                 "readColorBufferPixelsScaledGpu", "clearColorBuffer",
                 "updateColorBufferFromBytes", "updateColorBufferFromBytesLocked",
                 "dupColorBufferExtMemoryHandle", "mapGpaToBufferHandle",
                 "releaseColorBufferForGuestUse", "prepareColorBufferForComposition",
                 "prepareColorBufferForDisplay"):
        if "findBackedColorBufferLocked(" not in function(name):
            raise ValueError(f"{name} can access an unbound image")
    if not re.search(r"if \(allocRes != VK_SUCCESS\) \{\s*info->memory = VK_NULL_HANDLE;", source):
        raise ValueError("Failed vkAllocateMemory output must be discarded")
    result = [gate, bind]
    for name in ("findBackedColorBufferLocked", "getColorBufferAllocationInfoLocked",
                 "getColorBufferInfo", "dupColorBufferExtMemoryHandle",
                 "teardownVkColorBufferLocked", "teardownVkColorBuffer"):
        result.append(function(name))
    return "\n".join(result)


def main(tree: Path) -> None:
    source = tree / "host/vulkan/vk_common_operations.cpp"
    compiler = shutil.which("cl") or shutil.which("c++") or shutil.which("clang++")
    if not compiler:
        raise SystemExit("Use a Visual Studio Developer shell or put a C++17 compiler in PATH")
    fixture = Path(__file__).with_name("lazy_colorbuffer_test.cpp").resolve()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "lifetime.inc").write_text(extract(source.read_text(encoding="utf-8")), encoding="utf-8")
        binary = root / "check.exe"
        if Path(compiler).stem.lower() == "cl":
            args = ["/nologo", "/std:c++17", "/EHsc", "/utf-8", f"/I{root}", f"/Fe:{binary}"]
        else:
            args = ["-std=c++17", "-pthread", "-I", tmp, "-o", str(binary)]
        subprocess.run([compiler, *args, str(fixture)], cwd=root, check=True)
        subprocess.run([str(binary)], cwd=root, check=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]))
