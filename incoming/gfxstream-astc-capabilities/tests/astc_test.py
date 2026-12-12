"""Run the ASTC startup and format-query regressions with just a C++ compiler."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def section(path, begin, end):
    text = path.read_text(encoding="utf-8")
    start = text.index(begin)
    return text[start:text.index(end, start)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gfxstream", type=Path)
    parser.add_argument("--cxx", default="clang-cl")
    args = parser.parse_args()
    root = args.gfxstream.resolve()
    vk = root / "host/vulkan"
    policy = vk / "emulated_textures"
    tests = policy / "astc_bc3_policy_unittest.cpp"
    # Run the production overloads with a fake driver. Restrict the struct registry to
    # the two format query structs so this does not require the Android guest headers.
    registry = vk / "cereal/common/vk_struct_id.h"
    pieces = [
        section(registry, "template <class T>\nstruct vk_get_vk_struct_id;",
                "REGISTER_VK_STRUCT_ID(VkInstanceCreateInfo"),
        *[section(registry, "REGISTER_VK_STRUCT_ID(VkFormatProperties" + n, "\n")
          for n in ("2", "3")],
        section(vk / "vk_utils.h", "template <class T, class H>\nT* vk_find_struct",
                "template <class T, class H>\nconst T* vk_find_struct"),
        section(vk / "vk_decoder_global_state.cpp",
                "    static const VkFormatFeatureFlags kEmulatedTextureBufferFeatureMask",
                "    // MAS local (ModAVD/ModAVD#254): keeps only"),
        section(vk / "vk_decoder_global_state.cpp", "    template <class Query>\n"
                "    static void intersectFormatProperties",
                "    static const VkFormatFeatureFlags kSupportedFormatFeatureFlags"),
        section(tests, "TEST(AstcBc3Policy, Resolve)", "TEST(AstcBc3Policy, OffDecodes"),
        section(tests, "AstcBc3Reason colorOnly(", "// =2 with ANDROID_EMU_"),
        section(tests, "TEST(AstcBc3Policy, ImageDescFromCreateInfo)", "}  // namespace"),
        section(vk / "vk_decoder_global_state.cpp",
                "    static const VkFormatFeatureFlags kSupportedFormatFeatureFlags",
                "    VkResult CheckImageFormatPropertiesForUnsupportedExtensions"),
    ]
    with tempfile.TemporaryDirectory() as out:
        tmp = Path(out)
        (tmp / "astc_cases.inc").write_text("\n".join(pieces), encoding="utf-8")
        src = [Path(__file__).resolve().with_suffix(".cpp"), policy / "astc_bc3_policy.cpp"]
        includes = [tmp, policy, root / "third_party/vulkan/include"]
        exe = tmp / "astc_test.exe"
        if Path(args.cxx).stem.lower() in ("cl", "clang-cl"):
            flags = ["/nologo", "/std:c++20", "/EHsc", *["/I" + str(p) for p in includes],
                     "/Fe:" + str(exe)]
        else:
            flags = ["-std=c++20", *["-I" + str(p) for p in includes], "-o", exe]
        subprocess.run([args.cxx, *flags, *src], cwd=tmp, check=True)
        subprocess.run([exe], cwd=tmp, check=True)


if __name__ == "__main__":
    main()
