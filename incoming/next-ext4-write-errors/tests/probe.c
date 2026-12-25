// Copyright 2026 jinghero
#include <windows.h>
#include <assert.h>
#include <errno.h>
#include <io.h>
#include <stdio.h>
#include <sys/stat.h>

#include "make_ext4fs.h"

static enum { OK, FULL, SHORT_WRITE, FINAL_SIZE, SKIP, CLOSE_ERROR, RESTORE, PREALLOCATE } fault;
static int writes, ends;

int probe_write(int fd, const void* data, unsigned len) {
    ++writes;
    if (writes == 2) {
        if (fault == FULL) {
            errno = ENOSPC;
            return -1;
        }
        if (fault == SHORT_WRITE) return _write(fd, data, len - 1);
    }
    return _write(fd, data, len);
}

BOOL probe_end(HANDLE h) {
    // 第一次是可选的预分配，第二次才是最后设置文件大小。
    ++ends;
    if ((ends == 2 && fault == FINAL_SIZE) || (ends == 1 && fault == PREALLOCATE)) {
        SetLastError(ERROR_DISK_FULL);
        return FALSE;
    }
    return SetEndOfFile(h);
}

long long probe_seek(int fd, long long offset, int origin) {
    if (fault == SKIP) {
        errno = EIO;
        return -1;
    }
    return _lseeki64(fd, offset, origin);
}

BOOL probe_position(HANDLE h, LARGE_INTEGER offset, PLARGE_INTEGER pos, DWORD origin) {
    if (fault == RESTORE && ends == 1 && origin == FILE_BEGIN && !offset.QuadPart) {
        SetLastError(ERROR_SEEK);
        return FALSE;
    }
    return SetFilePointerEx(h, offset, pos, origin);
}

int probe_close(int fd) {
    int result = _close(fd);
    if (fault == CLOSE_ERROR) {
        errno = EIO;
        return -1;
    }
    return result;
}

int main(void) {
    const char* path = "probe-867.img";
    assert(_access(path, 0) != 0 && errno == ENOENT);
    const long long size = 2LL << 30;
    for (int i = FULL; i <= RESTORE; ++i) {
        writes = ends = 0;
        fault = i;
        int result = make_ext4fs_from_dir(path, NULL, size, "data", -1);
        printf("fault=%d writes=%d resizes=%d result=%d\n", i, writes, ends, result);
        fflush(stdout);
        assert(result != 0);
        assert(_access(path, 0) != 0 && errno == ENOENT);
        if (i == FULL || i == SHORT_WRITE) assert(writes == 2);
        if (i == FINAL_SIZE) assert(ends == 2);

        if (i == RESTORE) assert(writes == 0);
        writes = ends = 0;
        fault = (i == RESTORE) ? PREALLOCATE : OK;
        assert(make_ext4fs_from_dir(path, NULL, size, "data", -1) == 0);
        struct _stat64 st;
        assert(_stat64(path, &st) == 0 && st.st_size == size);
        if (i == RESTORE) puts("PASS: optional preallocation can fail with position restored");
        FILE* file = fopen(path, "rb");
        assert(file && fseek(file, 0x438, SEEK_SET) == 0);
        assert(fgetc(file) == 0x53 && fgetc(file) == 0xef);
        fclose(file);
        assert(remove(path) == 0);
    }

    fault = OK;
    FILE* sentinel = fopen(path, "wb");
    assert(sentinel && fputc('A', sentinel) == 'A');
    fclose(sentinel);
    assert(make_ext4fs_from_dir(path, NULL, size, "data", -1) != 0);
    sentinel = fopen(path, "rb");
    assert(sentinel && fgetc(sentinel) == 'A' && fgetc(sentinel) == EOF);
    fclose(sentinel);
    assert(remove(path) == 0);
    puts("PASS: retries, ext4 size and magic, existing disk");
    return 0;
}
