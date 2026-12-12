"""Rebuild in isolation and prepare the ETC2 host test. Requires glslc and spirv-val on PATH."""

import argparse
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile


def extract(path, destination):
    words = [int(word, 16) for word in path.read_text().split(",") if word.strip()]
    destination.write_bytes(struct.pack(f"<{len(words)}I", *words))
    validate(destination)


def validate(path):
    subprocess.run(["spirv-val", "--target-env", "vulkan1.1", path], check=True)


def check(root, work, output):
    for pattern in ("*.comp", "*.glsl", "build_shaders.py"):
        for shader in root.glob(pattern):
            shutil.copy(shader, work)
    subprocess.run([sys.executable, "-I", work / "build_shaders.py"], check=True)

    header = (root / "decompression_shaders.h").read_text()
    names = set(re.findall(r'#include "compiled/([^"]+\.inl)"', header))
    generated = work / "compiled"
    actual = {p.name for p in generated.iterdir()}
    if not names or names != actual:
        raise RuntimeError(f"Missing {names - actual}, unexpected {actual - names}")
    for name in sorted(names):
        extract(generated / name, work / "check.spv")
    print(f"Validated {len(names)} shader modules")

    for source, name in (("etc2_rgb8", "Etc2RGB8_2D"), ("etc2_rgba8", "Etc2RGBA8_2D")):
        # Compare the shipped modules against unoptimized builds of the same sources.
        ref = output / f"{name}.ref.spv"
        cmd = ["glslc", "-DDIM=2", "--target-env=vulkan1.1", f"{source}.comp"]
        subprocess.run([*cmd, "-o", ref], cwd=work, check=True)
        validate(ref)
        extract(root / "compiled" / f"{name}.inl", output / f"{name}.spv")
        subprocess.run([*cmd, "-O", "-o", work / "optimized.spv"], cwd=work, check=True)
        extract(generated / f"{name}.inl", work / "actual.spv")
        optimized = (work / "optimized.spv").read_bytes()
        if (output / f"{name}.spv").read_bytes() != optimized:
            raise RuntimeError(f"{name} differs from the shipped binary. Use NDK r27c glslc.")
        if (work / "actual.spv").read_bytes() != optimized:
            raise RuntimeError(f"{name} does not match the optimized build")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shaders", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if any(args.output.iterdir()):
        parser.error("Output directory must be empty")
    with tempfile.TemporaryDirectory() as temp:
        check(args.shaders.resolve(), Path(temp).resolve(), args.output.resolve())
