/* Single-threaded tests of the Windows allocator, independent of Android. */
#undef NDEBUG
#include <windows.h>
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Fail only the selected commitment. All other calls go to Windows. */
static void *fail_at;
static unsigned failures_left, resets, unlocks;
static SIZE_T reset_bytes;

static void *test_alloc(void *addr, SIZE_T size, DWORD type, DWORD protect)
{
    if (type == MEM_COMMIT && failures_left && addr == fail_at) {
        failures_left--;
        SetLastError(ERROR_COMMITMENT_LIMIT);
        return NULL;
    }
    if (type == MEM_RESET) {
        resets++;
        reset_bytes += size;
    }
    return VirtualAlloc(addr, size, type, protect);
}

static BOOL test_free(void *addr, SIZE_T size, DWORD type)
{
    assert(type != MEM_DECOMMIT);
    return VirtualFree(addr, size, type);
}

static BOOL test_unlock(void *addr, SIZE_T size)
{
    unlocks++;
    return VirtualUnlock(addr, size);
}

#define __thread __declspec(thread)
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define getpagesize() 4096
#define g_new0(type, count) calloc((count), sizeof(type))
#define g_free free
#define info_report(...) ((void)0)
#define error_report(...) do { fprintf(stderr, __VA_ARGS__); fputc('\n', stderr); } while (0)
#define warn_report_once error_report
#define qatomic_read(p) (*(p))
#define qatomic_load_acquire(p) (*(p))
#define qatomic_store_release(p, x) (*(p) = (x))
#define VirtualAlloc test_alloc
#define VirtualFree test_free
#define VirtualUnlock test_unlock
#include "allocator.inc"
#undef VirtualAlloc
#undef VirtualFree
#undef VirtualUnlock

static void check_unit(unsigned i, DWORD expected)
{
    MEMORY_BASIC_INFORMATION info;
    uint8_t *p = lazy_ram.base + i * LAZY_UNIT;

    for (size_t n = 0; n < LAZY_UNIT; n += info.RegionSize) {
        assert(VirtualQuery(p + n, &info, sizeof(info)));
        assert(info.State == expected && info.RegionSize);
    }
    assert(lazy_ram.present[i] == (expected == MEM_COMMIT));
}

static void test_report(uint8_t *base)
{
    /* Two committed pages separated by an entirely untouched unit. */
    uint8_t *left = base + 3 * LAZY_UNIT - 4096;
    uint8_t *right = base + 4 * LAZY_UNIT;
    size_t len = LAZY_UNIT + 8192;

    left[-1] = 17;
    left[0] = 42;
    right[0] = 0;
    right[4096] = 73;
    assert(qemu_win32_trim_reported_pages(left, len, true));
    assert(unlocks == 2 && !resets && left[0] == 42 && right[0] == 0);
    check_unit(3, MEM_RESERVE);

    assert(qemu_win32_trim_reported_pages(left, len, false));
    assert(unlocks == 4 && resets == 2 && reset_bytes == 8192);
    check_unit(2, MEM_COMMIT);
    check_unit(3, MEM_RESERVE);
    check_unit(4, MEM_COMMIT);
    /* Contents of reset pages are unspecified until written again. */
    assert(left[-1] == 17 && right[4096] == 73);
    left[0] = 55;
    assert(qemu_win32_lazy_prepare(left, 1) && left[0] == 55);
    assert(qemu_win32_trim_reported_pages(base + LAZY_UNIT, LAZY_UNIT, false));
    check_unit(1, MEM_COMMIT);
}

static void test_dma(uint8_t *base)
{
    uint8_t *p = base + 6 * LAZY_UNIT - 8;
    const char pattern[] = "0123456789abcde";
    DWORD count;
    HANDLE reader, writer;

    /* Fail before and after releasing the emergency allocation. */
    fail_at = base + 5 * LAZY_UNIT;
    failures_left = 2;
    qemu_win32_lazy_ensure(p, sizeof(pattern));
    assert(!failures_left && !lazy_ram.reserve);
    check_unit(5, MEM_COMMIT);
    check_unit(6, MEM_COMMIT);
    check_unit(7, MEM_RESERVE);
    assert(CreatePipe(&reader, &writer, NULL, 0));
    assert(WriteFile(writer, pattern, sizeof(pattern), &count, NULL));
    assert(count == sizeof(pattern));
    assert(ReadFile(reader, p, sizeof(pattern), &count, NULL));
    assert(count == sizeof(pattern) && !memcmp(p, pattern, sizeof(pattern)));
    assert(CloseHandle(reader) && CloseHandle(writer));
}

int main(void)
{
    uint64_t align;
    size_t size = 9 * LAZY_UNIT;
    uint8_t *base = qemu_win32_lazy_alloc(size, &align);

    assert(base && align && lazy_ram.reserve);
    check_unit(0, MEM_COMMIT);
    base[0] = 11;
    assert(qemu_win32_lazy_prepare(base + LAZY_UNIT - 1, 1));
    assert(qemu_win32_lazy_prepare(base + size, 1));
    assert(qemu_win32_lazy_prepare(base + LAZY_UNIT, 0));
    assert(!qemu_win32_lazy_prepare(base + size - 1, 2));
    assert(!qemu_win32_trim_reported_pages(base + size - 4096, 8192, false));
    check_unit(8, MEM_RESERVE);

    qemu_win32_lazy_reporting(true);
    qemu_win32_lazy_ensure(base + LAZY_UNIT, 2 * LAZY_UNIT);
    qemu_win32_lazy_reporting(false);
    assert(qemu_win32_trim_reported_pages(base + LAZY_UNIT, 2 * LAZY_UNIT, false));
    assert(!unlocks && !resets);
    check_unit(1, MEM_RESERVE);
    check_unit(2, MEM_RESERVE);

    /* A mapping spanning a host boundary can fail on its second unit. */
    uint8_t *cross = base + 2 * LAZY_UNIT - 4096;
    fail_at = base + 2 * LAZY_UNIT;
    failures_left = 1;
    assert(!qemu_win32_lazy_prepare(cross, 8192));
    assert(!failures_left && lazy_ram.reserve);
    check_unit(1, MEM_COMMIT);
    check_unit(2, MEM_RESERVE);
    cross[0] = 97;
    assert(qemu_win32_lazy_prepare(cross, 8192) && cross[0] == 97);
    check_unit(2, MEM_COMMIT);
    check_unit(3, MEM_RESERVE);

    fail_at = base + 4 * LAZY_UNIT;
    failures_left = 1;
    assert(!qemu_win32_lazy_prepare(fail_at, 1));
    assert(!failures_left && lazy_ram.reserve);
    check_unit(4, MEM_RESERVE);
    assert(qemu_win32_lazy_prepare(fail_at, 1));
    check_unit(4, MEM_COMMIT);
    test_report(base);
    test_dma(base);

    /* A cached pointer bypasses the DMA mapper. */
    *(volatile uint8_t *)(base + 7 * LAZY_UNIT) = 91;
    check_unit(7, MEM_COMMIT);
    fail_at = base;
    failures_left = 1;
    assert(!qemu_win32_lazy_pin() && !lazy_ram.pinned && !failures_left);
    check_unit(3, MEM_RESERVE);
    check_unit(8, MEM_RESERVE);
    assert(qemu_win32_lazy_pin() && lazy_ram.pinned);
    assert(qemu_win32_lazy_pin());
    assert(qemu_win32_trim_reported_pages(base + 8 * LAZY_UNIT, LAZY_UNIT, false));
    for (unsigned i = 0; i < 9; i++) {
        check_unit(i, MEM_COMMIT);
    }
    assert(base[0] == 11 && base[7 * LAZY_UNIT] == 91);
    lazy_release(base);
    assert(VirtualFree(base, 0, MEM_RELEASE));
    base = qemu_win32_lazy_alloc(size, &align);
    assert(base && lazy_ram.reserve);
    assert(qemu_win32_lazy_pin() && lazy_ram.pinned && !lazy_ram.reserve);
    check_unit(8, MEM_COMMIT);
    lazy_release(base);
    assert(VirtualFree(base, 0, MEM_RELEASE));
    return 0;
}
