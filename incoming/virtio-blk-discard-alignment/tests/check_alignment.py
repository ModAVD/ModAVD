"""Run the patched virtio-blk config writer's DISCARD branch in isolation.

From a Visual Studio developer prompt or a shell with cc:
    python check_alignment.py <patched-qemu>
"""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def discard_branch(qemu):
    source = (qemu / "hw/block/virtio-blk.c").read_text(encoding="utf-8")
    writer = source.index("static void virtio_blk_update_config(")
    start = source.index("    if (virtio_has_feature(", writer)
    end = source.index("    if (virtio_has_feature(", start + 1)
    return source[start:end]


HARNESS = r"""
#include <assert.h>
#include <stdint.h>

#define BDRV_SECTOR_BITS 9
#define VIRTIO_BLK_F_DISCARD 13
#define virtio_has_feature(features, n) ((features) & (1u << (n)))
#define virtio_stl_p(dev, ptr, val) (*(ptr) = (val))

static void check(int enabled, int blk_size, uint32_t bytes, uint32_t sectors)
{
    struct { uint32_t discard_granularity; } block = {bytes}, *conf = &block;
    struct {
        uint32_t host_features;
        struct { uint32_t max_discard_sectors; } conf;
    } device = {enabled ? 1u << VIRTIO_BLK_F_DISCARD : 0, {131072}}, *s = &device;
    struct {
        uint32_t max_discard_sectors, discard_sector_alignment, max_discard_seg;
    } blkcfg = {0};

    /* INSERT */
    assert(blkcfg.discard_sector_alignment == sectors);
    assert(blkcfg.max_discard_sectors == (enabled ? 131072 : 0));
    assert(blkcfg.max_discard_seg == (enabled ? 1 : 0));
}

int main(void)
{
    check(1, 512, 65536, 128);
    check(1, 4096, 65536, 128);
    check(1, 512, 4096, 8);
    check(1, 512, 131072, 256);
    check(1, 512, UINT32_MAX, 1);
    check(1, 4096, UINT32_MAX, 8);
    check(1, 4096, 0, 8);
    check(1, 4096, 512, 8);
    check(1, 4096, 6144, 8);
    check(0, 512, 65536, 0);
    return 0;
}
"""


def main(qemu):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        src = path / "alignment.c"
        exe = path / "alignment.exe"
        src.write_text(HARNESS.replace("    /* INSERT */", discard_branch(qemu)),
                       encoding="utf-8")
        command = (["cl", "/nologo", "/std:c11", src, f"/Fe:{exe}"]
                   if shutil.which("cl") else ["cc", "-std=c11", src, "-o", exe])
        subprocess.run(command, cwd=path, check=True)
        subprocess.run([exe], cwd=path, check=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
