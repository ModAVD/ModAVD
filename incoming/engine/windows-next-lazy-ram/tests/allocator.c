/* Single-threaded tests of the Windows allocator, independent of Android. */
#include <windows.h>
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>

/* Exercise commit failures without putting the host under memory pressure. */
static unsigned failures_left;

static void *test_alloc(void *addr, SIZE_T size, DWORD type, DWORD protect)
{
    if (addr && type == MEM_COMMIT && failures_left) {
        failures_left--;
        SetLastError(ERROR_COMMITMENT_LIMIT);
        return NULL;
    }
    return VirtualAlloc(addr, size, type, protect);
}

#define __thread __declspec(thread)
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define getpagesize() 4096
#define g_new0(type, count) calloc((count), sizeof(type))
#define g_free free
#define info_report(...) ((void)0)
#define error_report(...) do { fprintf(stderr, __VA_ARGS__); fputc('\n', stderr); } while (0)
#define qatomic_read(p) (*(p))
#define qatomic_load_acquire(p) (*(p))
#define qatomic_store_release(p, x) (*(p) = (x))
#define VirtualAlloc test_alloc
#include "allocator.inc"
#undef VirtualAlloc

static DWORD state(const void *addr)
{
    MEMORY_BASIC_INFORMATION info;
    assert(VirtualQuery(addr, &info, sizeof(info)));
    return info.State;
}

int main(void)
{
    uint64_t align;
    size_t size = 8 * LAZY_UNIT;
    uint8_t *base = qemu_win32_lazy_alloc(size, &align);
    assert(base && align && state(base) == MEM_COMMIT);
    uint8_t *p = base + LAZY_UNIT;
    assert(state(p) == MEM_RESERVE);
    assert(!lazy_discard(base, LAZY_UNIT));
    assert(!lazy_discard(p + 4096, LAZY_UNIT));
    assert(!lazy_discard(p, LAZY_UNIT / 2));
    assert(!lazy_discard(p, size));
    assert(!qemu_win32_lazy_fault(base));
    assert(!qemu_win32_lazy_fault(base + size));

    qemu_win32_lazy_reporting(true);
    qemu_win32_lazy_ensure(p, LAZY_UNIT);
    qemu_win32_lazy_reporting(false);
    assert(state(p) == MEM_RESERVE);
    failures_left = 1;
    assert(qemu_win32_lazy_fault(p) == -1);
    assert(lazy_ram.reserve && state(p) == MEM_RESERVE && !lazy_ram.present[1]);
    qemu_win32_lazy_ensure(p + LAZY_UNIT - 1, 2);
    assert(state(p) == MEM_COMMIT && state(p + LAZY_UNIT) == MEM_COMMIT);
    p[LAZY_UNIT] = 42;

    /* Fail once before releasing the reserve and once after releasing it. */
    failures_left = 2;
    qemu_win32_lazy_ensure(p + 2 * LAZY_UNIT, 1);
    assert(!failures_left && !lazy_ram.reserve);
    assert(state(p + 2 * LAZY_UNIT) == MEM_COMMIT);
    assert(lazy_discard(p, LAZY_UNIT));
    assert(state(p) == MEM_RESERVE);
    assert(qemu_win32_lazy_fault(p) == 1 && *p == 0);
    *p = 17;
    assert(qemu_win32_lazy_fault(p) == 1 && *p == 17);
    assert(lazy_discard(p, LAZY_UNIT));
    *(volatile uint8_t *)p = 19;
    assert(*p == 19 && p[LAZY_UNIT] == 42);
    failures_left = 1;
    assert(!qemu_win32_lazy_pin());
    assert(!lazy_ram.pinned && state(base + size - 1) == MEM_RESERVE);
    assert(*p == 19 && p[LAZY_UNIT] == 42);
    assert(qemu_win32_lazy_pin());
    assert(!lazy_discard(p, LAZY_UNIT));
    assert(state(base + size - 1) == MEM_COMMIT);
    assert(*p == 19 && p[LAZY_UNIT] == 42);
    lazy_release(base);
    assert(VirtualFree(base, 0, MEM_RELEASE));
    return 0;
}
