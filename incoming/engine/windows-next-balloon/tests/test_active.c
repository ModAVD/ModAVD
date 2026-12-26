/* Only the descriptor and QEMU environment are mocked. Use real Windows VM APIs. */
#undef NDEBUG
#include <windows.h>
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

enum { BALLOON_PAGE_SIZE = 4096, VIRTIO_BALLOON_PFN_SHIFT = 12,
       RAM_PREALLOC = 1 << 0, RAM_SHARED = 1 << 1, RAM_RESIZEABLE = 1 << 2,
       RAM_MIGRATABLE = 1 << 4, VIRTIO_BALLOON_F_PAGE_POISON = 4,
       VIRTIO_BALLOON_F_REPORTING = 5, UNIT = 2 * 1024 * 1024, GPA = 0x800000 };
typedef uint64_t hwaddr, ram_addr_t;
typedef struct { uint8_t *host; size_t used_length, page_size; int fd, guest_memfd, flags; } RAMBlock;
typedef struct { RAMBlock *ram_block; bool device, rom, romd, io; } MemoryRegion;
typedef struct { MemoryRegion *mr; uint64_t offset_within_region, offset_within_address_space, size; bool readonly; } MemoryRegionSection;
typedef struct { int id; } VirtQueue, VirtQueueElement;
typedef struct { VirtQueue *ivq, *dvq; unsigned poison_val; bool poison, reporting; } VirtIOBalloon;
typedef VirtIOBalloon VirtIODevice;
static VirtQueue ivq, dvq;
static VirtIOBalloon dev = { &ivq, &dvq };
static RAMBlock ram;
static MemoryRegion region = { &ram }, other = { &ram };
static struct { MemoryRegion *ram; } machine = { &region };
static MemoryRegionSection section = { &region, 4096, GPA, 4096 };
static unsigned queued, acks, notifies, refs, trims, resets, unlocks;
static unsigned host_page = 4096;
static bool held, blocked, lost_guard, postcopy, snapshot, fail, preserve;
static VirtQueueElement elem;

#define MIN(a,b) ((a) < (b) ? (a) : (b))
#define __thread __declspec(thread)
#define warn_report_once(...) assert(0)
#define qatomic_load_acquire(p) (*(p))
static void *record_reset(void *addr, size_t len, DWORD type, DWORD prot)
{
    assert(held && !preserve && type == MEM_RESET && len == 4096);
    assert(addr == ram.host + section.offset_within_region);
    resets++;
    return VirtualAlloc(addr, len, type, prot);
}
static BOOL record_unlock(void *addr, size_t len)
{
    assert(held && addr == ram.host + section.offset_within_region && len == 4096);
    unlocks++;
    return VirtualUnlock(addr, len);
}
#define qemu_win32_trim_reported_pages win_trim
#define VirtualAlloc record_reset
#define VirtualUnlock record_unlock
#include "backend.inc"
#undef VirtualAlloc
#undef VirtualUnlock
#undef qemu_win32_trim_reported_pages

static bool qemu_win32_trim_reported_pages(void *addr, size_t len, bool keep)
{
    assert(held && refs == 1 && addr == ram.host + section.offset_within_region);
    assert(len == 4096 && keep == dev.poison);
    preserve = keep;
    trims++;
    return !fail && win_trim(addr, len, keep);
}
static bool ram_block_win32_discard_begin(void)
{
    assert(!held && !blocked && !postcopy && !snapshot);
    return held = !lost_guard;
}
static void ram_block_win32_discard_end(void) { assert(held); held = false; }
static VirtQueueElement *pop(void)
{
    if (!queued) { return NULL; }
    queued--;
    return &elem;
}
static size_t read_pfn(size_t offset, uint32_t *p)
{
    *p = GPA / 4096;
    return offset ? 0 : 4;
}
static MemoryRegionSection find(hwaddr pa)
{
    assert(pa == GPA);
    refs += !!section.mr;
    return section;
}
static void ack(void) { assert(!held && !refs); acks++; }
#define current_machine (&machine)
#define VIRTIO_BALLOON(d) (d)
#define VIRTIO_DEVICE(d) (d)
#define virtio_vdev_has_feature(d,f) ((f) == VIRTIO_BALLOON_F_REPORTING ? (d)->reporting : (d)->poison)
#define ram_block_discard_is_disabled() blocked
#define migration_in_incoming_postcopy() postcopy
#define migration_in_bg_snapshot() snapshot
#define memory_region_is_ram(m) (!(m)->io)
#define memory_region_is_ram_device(m) ((m)->device)
#define memory_region_is_rom(m) ((m)->rom)
#define memory_region_is_romd(m) ((m)->romd)
#define memory_region_find(root,pa,size) find(pa)
#define memory_region_unref(m) do { assert(refs == 1); refs--; } while (0)
#define qemu_ram_get_used_length(rb) ((rb)->used_length)
#define qemu_ram_pagesize(rb) ((rb)->page_size)
#define qemu_real_host_page_size() host_page
#define QEMU_PTR_IS_ALIGNED(p,n) ((uintptr_t)(p) % (n) == 0)
#define QEMU_IS_ALIGNED QEMU_PTR_IS_ALIGNED
#define int128_eq(x,y) ((x) == (y))
#define int128_make64(x) (x)
#define virtqueue_pop(q,n) pop()
#define iov_to_buf(a,b,off,p,n) read_pfn(off,p)
#define virtio_ldl_p(d,p) (*(p))
#define trace_virtio_balloon_bad_addr(...) ((void)0)
#define trace_virtio_balloon_handle_output(...) ((void)0)
#define virtqueue_push(...) ack()
#define virtio_notify(...) (notifies++)
#define g_free(p) ((void)0)
#include "active.inc"

static void run(VirtQueue *vq, unsigned count)
{
    unsigned t = trims, a = acks, n = notifies;
    queued = 1;
    virtio_balloon_handle_output(&dev, vq);
    assert(trims == t + count && acks == a + 1 && notifies == n + 1);
    assert(!held && !refs && !queued);
}
#define SKIP(field, value, normal) do { field = (value); run(&ivq, 0); field = (normal); } while (0)

int main(void)
{
    MEMORY_BASIC_INFORMATION mbi;
    uint8_t *base = VirtualAlloc(NULL, 2 * UNIT, MEM_RESERVE, PAGE_READWRITE);
    assert(base && VirtualAlloc(base, UNIT, MEM_COMMIT, PAGE_READWRITE));
    ram = (RAMBlock){base, 2 * UNIT, 4096, -1, -1, RAM_MIGRATABLE};
#ifdef GROW
    bool present[2] = { true, false };
    lazy_ram.base = base;
    lazy_ram.size = 2 * UNIT;
    lazy_ram.present = present;
#endif
    base[0] = 1; base[4096] = 55; base[8192] = 3;
    assert(!balloon_win32_valid(&dev, &ram, base, 4096));
    dev.reporting = true;
    assert(balloon_win32_valid(&dev, &ram, base, 4096));
    dev.reporting = false;
    run(&dvq, 0);
    SKIP(dev.poison_val, 0xa5a5a5a5, 0);
    dev.poison = true;
    run(&ivq, 1);
    assert(!resets && unlocks == 1 && base[4096] == 55);
    dev.poison = false;
    run(&ivq, 1);
    assert(resets == 1 && unlocks == 2 && base[0] == 1 && base[8192] == 3);
    assert(VirtualQuery(base + 4096, &mbi, sizeof(mbi)) && mbi.State == MEM_COMMIT);
    base[4096] = 97;
    run(&dvq, 0);
    fail = true;
    run(&ivq, 1);
    fail = false;
    SKIP(blocked, true, false); SKIP(lost_guard, true, false);
    SKIP(snapshot, true, false); SKIP(postcopy, true, false);
    SKIP(section.mr, NULL, &region); SKIP(section.mr, &other, &region);
    SKIP(section.readonly, true, false); SKIP(section.size, 2048, 4096);
    SKIP(section.offset_within_address_space, GPA + 1, GPA);
    SKIP(section.offset_within_region, 1, 4096);
    SKIP(section.offset_within_region, 2 * UNIT, 4096);
    SKIP(region.romd, true, false); SKIP(region.rom, true, false);
    SKIP(region.io, true, false); SKIP(region.device, true, false);
    SKIP(region.ram_block, NULL, &ram); SKIP(ram.host, NULL, base);
    SKIP(ram.host, base + 1, base); SKIP(ram.used_length, 8191, 2 * UNIT);
    SKIP(host_page, 8192, 4096); SKIP(ram.page_size, 8192, 4096);
    SKIP(ram.fd, 0, -1); SKIP(ram.guest_memfd, 4, -1);
    SKIP(ram.flags, RAM_MIGRATABLE | RAM_PREALLOC, RAM_MIGRATABLE);
    SKIP(ram.flags, RAM_MIGRATABLE | RAM_SHARED, RAM_MIGRATABLE);
    ram.flags |= RAM_RESIZEABLE;
    assert(balloon_win32_private_ram(&ram));
#ifdef GROW
    section.offset_within_region = UNIT;
    run(&ivq, 1);
    assert(VirtualQuery(base + UNIT, &mbi, sizeof(mbi)) && mbi.State == MEM_RESERVE);
#endif
    assert(resets == 1 && unlocks == 2 && base[4096] == 97);
    assert(VirtualFree(base, 0, MEM_RELEASE));
    printf("PASS %u completions, %u resets, %u unlocks\n", acks, resets, unlocks);
    return 0;
}
