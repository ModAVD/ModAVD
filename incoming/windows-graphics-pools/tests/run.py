"""Compile the allocation paths directly from the QEMU sources in a VS developer shell."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile


def extract(text, signature):
    # Match the outer closing brace at the declaration's indentation.
    match = re.search(r"^([ \t]*)" + re.escape(signature) + r".*?^\1\};?[ \t]*$",
                      text, re.MULTILINE | re.DOTALL)
    if not match:
        raise ValueError(f"Missing production definition: {signature}")
    return match.group(0) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path, help="Directory containing both address_space_*.cpp files")
    parser.add_argument("--compiler", default="clang-cl")
    args = parser.parse_args()
    asg = (args.source / "address_space_graphics.cpp").read_text(encoding="utf-8-sig")
    slots = (args.source / "address_space_shared_slots_host_memory_allocator.cpp").read_text(encoding="utf-8-sig")
    with tempfile.TemporaryDirectory(prefix="pool-test-") as tmp:
        work = Path(tmp)
        names = ["struct AllocationCreateInfo {", "struct Block {", "void saveBlockLocked(",
                 "void loadBlockLocked(", "size_t backingSize(", "void fillBlockLocked(",
                 "void destroyBlockLocked("]
        (work / "asg.inc").write_text("".join(extract(asg, n) for n in names), encoding="utf-8")
        method = "AddressSpaceSharedSlotsHostMemoryAllocatorContext::allocate("
        (work / "slots.inc").write_text("uint64_t\n" + extract(slots, method) +
            extract(slots, "void AddressSpaceSharedSlotsHostMemoryAllocatorContext::gcEmptyBlocks("), encoding="utf-8")
        test = Path(__file__).resolve().with_name("pool_test.cpp")
        subprocess.run([args.compiler, "/nologo", "/std:c++17", "/EHsc",
                        "/I" + str(work), str(test), "/Fepool_test.exe"], cwd=work, check=True)
        subprocess.run([str(work / "pool_test.exe")], cwd=work, check=True)


if __name__ == "__main__":
    main()
