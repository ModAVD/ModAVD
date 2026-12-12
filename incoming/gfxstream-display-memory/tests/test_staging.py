"""Test the patched staging allocator and transfer entry points with a fake Vulkan dispatch."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def section(src, first, last):
    start = src.index(first)
    return src[start:src.index(last, start)]


def extract(root, out):
    ops = root / "host/vulkan/vk_common_operations"
    src = ops.with_suffix(".cpp").read_text(encoding="utf-8")
    header = ops.with_suffix(".h").read_text(encoding="utf-8")
    anb = (ops.parent / "vk_android_native_buffer_operations.cpp").read_text(encoding="utf-8")
    pieces = {
        "anb.inc": section(anb, "        if (!out->mUseVulkanNativeImage) {",
                           "        const auto& importedColorBufferMemoryInfo"),
        "staging.inc": section(header, "static constexpr VkDeviceSize kInitialStagingBufferSize",
                               "// Track what is supported"),
        "dispatch.inc": section(src, "bool getStagingMemoryTypeIndex(",
                                "ExternalMemory::Mode VkEmulation::getExternalMemoryMode("),
        "startup.inc": section(src, "if ((emulation->mFeatures.VulkanSnapshots.enabled() ||",
                               "emulation->mTransferQueueCommandBufferPool.resize(0)"),
    }
    # Run the real validation, size checks and staging setup. Stop before issuing GPU commands.
    methods = []
    for name, end in [
        ("readColorBufferToBytes(", "// Avoid transitioning from VK_IMAGE_LAYOUT_UNDEFINED"),
        ("updateColorBufferFromBytesLocked(", "// Copy the data into the staging memory first."),
        ("readColorBufferPixelsScaledGpu(", "// 1. Create temporary VkImage"),
        ("readBufferToBytes(", "const VkCommandBufferBeginInfo beginInfo"),
        ("updateBufferFromBytes(", "const void* srcPtr = bytes;"),
    ]:
        methods.append(section(src, "bool VkEmulation::" + name, end) +
                       "return mStaging.mMappedPtr != nullptr;\n}\n")
    methods.append(section(src, "bool VkEmulation::finalizeColorBufferSharing(",
                           "static void convertRgbToRgbaPixels"))
    pieces["transfers.inc"] = "\n".join(methods).replace("bool VkEmulation::", "bool ")
    for path, body in pieces.items():
        (out / path).write_text(body, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Patched gfxstream source root")
    parser.add_argument("--cxx", default="clang-cl" if os.name == "nt" else "c++")
    parser.add_argument("--include", type=Path, help="Directory containing vulkan/vulkan_core.h")
    args = parser.parse_args()
    includes = (args.include or args.root / "third_party/vulkan/include").resolve()
    source = Path(__file__).resolve().with_name("staging_test.cpp")
    with tempfile.TemporaryDirectory() as name:
        out = Path(name)
        extract(args.root, out)
        exe = out / ("staging.exe" if os.name == "nt" else "staging")
        if Path(args.cxx).stem.lower() in ("cl", "clang-cl"):
            cmd = ["/nologo", "/std:c++20", "/EHsc", f"/I{includes}", f"/I{out}", f"/Fe:{exe}"]
        else:
            cmd = ["-std=c++20", "-I", includes, "-I", out, "-o", exe]
        subprocess.run([args.cxx, *cmd, source], cwd=out, check=True)
        subprocess.run([exe], cwd=out, check=True)


if __name__ == "__main__":
    main()
