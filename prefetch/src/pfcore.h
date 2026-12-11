/*
 * Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later.
 *
 * pfcore.h - pure logic of modavd-prefetch: range merging, size limits, the manifest text format, replay checks.
 * No OS calls beyond the C library, so it builds and is tested on the Windows host (tests/) as well as for the guest.
 *
 * Manifest format (text, one record per line, written whole to a temp file and renamed):
 *
 *   MODAVD-PREFETCH 1
 *   pkg <package>
 *   recorded <unix seconds>
 *   page <bytes>
 *   F <size> <mtime_sec> <mtime_nsec> <rank> <nranges> <escaped path>
 *   <off> <len>                        (nranges lines, bytes, ascending offset, page aligned except the file's tail)
 *   ...
 *   END <files> <ranges> <bytes>
 *
 * Paths escape every byte <= 0x20, 0x7f and '%' as %XX (hex, upper case). Unknown header lines before the first F
 * are ignored; a block that does not parse is skipped, the others are used; a missing END marks a cut-off file.
 */
#ifndef PFCORE_H
#define PFCORE_H

#include <inttypes.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PF_MAGIC "MODAVD-PREFETCH"
#define PF_VERSION 1
#define PF_MAXPATH 4096

typedef struct {
    uint64_t off, len;
} pf_range;

typedef struct {
    char *path;
    uint64_t size;
    int64_t mtime_sec, mtime_nsec;
    int rank;
    pf_range *r;
    size_t n, cap;
} pf_file;

typedef struct {
    char pkg[256];
    int64_t recorded;
    uint64_t page;
    pf_file *f;
    size_t n, cap;
} pf_list;

typedef struct {
    int version;
    int has_end;
    int end_mismatch;
    size_t bad_blocks;
    size_t bad_ranges;
} pf_pstat;

/* ---------------------------------------------------------------- containers */

static inline uint64_t pf_bytes(const pf_file *f) {
    uint64_t t = 0;
    for (size_t i = 0; i < f->n; i++) t += f->r[i].len;
    return t;
}

static inline uint64_t pf_list_bytes(const pf_list *l) {
    uint64_t t = 0;
    for (size_t i = 0; i < l->n; i++) t += pf_bytes(&l->f[i]);
    return t;
}

static inline size_t pf_list_ranges(const pf_list *l) {
    size_t t = 0;
    for (size_t i = 0; i < l->n; i++) t += l->f[i].n;
    return t;
}

static inline void pf_file_free(pf_file *f) {
    free(f->path);
    free(f->r);
    memset(f, 0, sizeof *f);
}

static inline void pf_list_free(pf_list *l) {
    for (size_t i = 0; i < l->n; i++) pf_file_free(&l->f[i]);
    free(l->f);
    memset(l, 0, sizeof *l);
}

/* Appends a zeroed entry for path; the pointer is valid until the next add. NULL when out of memory. */
static inline pf_file *pf_list_add(pf_list *l, const char *path) {
    if (l->n == l->cap) {
        size_t nc = l->cap ? l->cap * 2 : 64;
        pf_file *p = (pf_file *)realloc(l->f, nc * sizeof *p);
        if (!p) return NULL;
        l->f = p;
        l->cap = nc;
    }
    pf_file *f = &l->f[l->n];
    memset(f, 0, sizeof *f);
    f->path = strdup(path);
    if (!f->path) return NULL;
    l->n++;
    return f;
}

static inline int pf_push(pf_file *f, uint64_t off, uint64_t len) {
    if (f->n == f->cap) {
        size_t nc = f->cap ? f->cap * 2 : 16;
        pf_range *p = (pf_range *)realloc(f->r, nc * sizeof *p);
        if (!p) return -1;
        f->r = p;
        f->cap = nc;
    }
    f->r[f->n].off = off;
    f->r[f->n].len = len;
    f->n++;
    return 0;
}

/* ---------------------------------------------------------------- residency -> ranges */

static inline int pf__emit(pf_file *f, size_t a, size_t b, uint64_t page, uint64_t fsize) {
    uint64_t off = (uint64_t)a * page, end = (uint64_t)b * page;
    if (end > fsize) end = fsize;
    if (end <= off) return 0;
    return pf_push(f, off, end - off);
}

/*
 * One range per run of resident pages (vec[i] & 1, as mincore() gives them); runs separated by at most gap_pages
 * non-resident pages are joined (the gap is read too). Clamped to the file size. Appends to f.
 */
static inline int pf_runs(pf_file *f, const unsigned char *vec, size_t np, uint64_t page, uint64_t fsize, size_t gap_pages) {
    int have = 0;
    size_t a = 0, b = 0;
    for (size_t i = 0; i < np; i++) {
        if (!(vec[i] & 1)) continue;
        if (have && i - b <= gap_pages) {
            b = i + 1;
            continue;
        }
        if (have && pf__emit(f, a, b, page, fsize)) return -1;
        a = i;
        b = i + 1;
        have = 1;
    }
    if (have && pf__emit(f, a, b, page, fsize)) return -1;
    return 0;
}

/*
 * Replaces f's ranges: starts at gap_start pages (0 -> 16) and widens the gap by 4x until there are at most
 * max_ranges ranges (0 = no limit). Many tiny ranges cost more requests than the pages between them cost bytes.
 */
static inline int pf_runs_adaptive(pf_file *f, const unsigned char *vec, size_t np, uint64_t page, uint64_t fsize,
                            size_t max_ranges, size_t gap_start) {
    size_t gap = gap_start ? gap_start : 16;
    for (;;) {
        f->n = 0;
        if (pf_runs(f, vec, np, page, fsize, gap)) return -1;
        if (max_ranges == 0 || f->n <= max_ranges || gap >= np) return 0;
        gap *= 4;
    }
}

/* ---------------------------------------------------------------- limits */

static const pf_range *pf__tr;
static inline int pf__cmp_idx(const void *x, const void *y) {
    size_t a = *(const size_t *)x, b = *(const size_t *)y;
    if (pf__tr[a].len != pf__tr[b].len) return pf__tr[a].len > pf__tr[b].len ? -1 : 1;
    if (pf__tr[a].off != pf__tr[b].off) return pf__tr[a].off < pf__tr[b].off ? -1 : 1;
    return 0;
}

/*
 * Cuts f to at most budget bytes: keeps the longest ranges (ties: lower offset), the last one that does not fit
 * shortened to whole pages; the kept ranges stay in offset order. Returns -1 on out of memory.
 */
static inline int pf_trim_file(pf_file *f, uint64_t budget, uint64_t page) {
    if (pf_bytes(f) <= budget) return 0;
    size_t n = f->n;
    size_t *idx = (size_t *)malloc((n ? n : 1) * sizeof *idx);
    uint64_t *nl = (uint64_t *)calloc(n ? n : 1, sizeof *nl);
    if (!idx || !nl) {
        free(idx);
        free(nl);
        return -1;
    }
    for (size_t i = 0; i < n; i++) idx[i] = i;
    pf__tr = f->r;
    qsort(idx, n, sizeof *idx, pf__cmp_idx);
    uint64_t rem = budget;
    for (size_t k = 0; k < n && rem > 0; k++) {
        size_t i = idx[k];
        if (f->r[i].len <= rem) {
            nl[i] = f->r[i].len;
            rem -= nl[i];
        } else if (page) {
            uint64_t cut = rem / page * page;
            if (cut) {
                nl[i] = cut;
                rem -= cut;
            }
        }
    }
    size_t w = 0;
    for (size_t i = 0; i < n; i++) {
        if (!nl[i]) continue;
        f->r[w].off = f->r[i].off;
        f->r[w].len = nl[i];
        w++;
    }
    f->n = w;
    free(idx);
    free(nl);
    return 0;
}

static inline int pf__cmp_file(const void *x, const void *y) {
    const pf_file *a = (const pf_file *)x, *b = (const pf_file *)y;
    if (a->rank != b->rank) return a->rank < b->rank ? -1 : 1;
    double da = a->size ? (double)pf_bytes(a) / (double)a->size : 0;
    double db = b->size ? (double)pf_bytes(b) / (double)b->size : 0;
    if (da != db) return da > db ? -1 : 1;
    return strcmp(a->path, b->path);
}

/*
 * Orders the files (rank ascending, then the share of the file that is resident, descending, then path) and
 * applies the limits in that order: each file at most max_file bytes, all together at most max_total (0 = no
 * limit); files left with nothing are dropped. Returns -1 on out of memory.
 */
static inline int pf_apply_limits(pf_list *l, uint64_t max_total, uint64_t max_file) {
    qsort(l->f, l->n, sizeof(pf_file), pf__cmp_file);
    uint64_t rem = max_total;
    size_t w = 0;
    for (size_t i = 0; i < l->n; i++) {
        pf_file *f = &l->f[i];
        uint64_t b = max_file;
        if (max_total && (b == 0 || rem < b)) b = rem;
        int limited = max_file || max_total;
        if (limited && pf_trim_file(f, b, l->page ? l->page : 4096)) return -1;
        uint64_t got = pf_bytes(f);
        if (max_total) rem -= got;
        if (got == 0) {
            pf_file_free(f);
            continue;
        }
        if (w != i) {
            l->f[w] = *f;
            memset(f, 0, sizeof *f);
        }
        w++;
    }
    l->n = w;
    return 0;
}

/* Replay-side cut: keeps ranges in manifest order until max_bytes are used (the last one shortened to whole pages). */
static inline void pf_budget_cut(pf_list *l, uint64_t max_bytes) {
    uint64_t rem = max_bytes, page = l->page ? l->page : 4096;
    size_t w = 0;
    for (size_t i = 0; i < l->n; i++) {
        pf_file *f = &l->f[i];
        size_t k = 0;
        for (; k < f->n && rem > 0; k++) {
            if (f->r[k].len > rem) {
                uint64_t cut = rem / page * page;
                if (cut == 0) break;
                f->r[k].len = cut;
                rem -= cut;
                k++;
                break;
            }
            rem -= f->r[k].len;
        }
        f->n = k;
        if (f->n == 0) {
            pf_file_free(f);
            continue;
        }
        if (w != i) {
            l->f[w] = *f;
            memset(f, 0, sizeof *f);
        }
        w++;
    }
    l->n = w;
}

/* ---------------------------------------------------------------- paths */

/* Lower rank = read earlier: native libraries, compiled code, apk and the rest of /data/app, app data, Android/data, obb. */
static inline int pf_rank_for_path(const char *p) {
    if (strstr(p, "/Android/obb/")) return 5;
    if (strstr(p, "/Android/data/")) return 4;
    if (!strncmp(p, "/data/data/", 11) || !strncmp(p, "/data/user/", 11)) return 3;
    if (!strncmp(p, "/data/app/", 10) || !strncmp(p, "/data/dalvik-cache/", 19)) {
        const char *dot = strrchr(p, '.');
        if (dot && !strcmp(dot, ".so")) return 0;
        if (dot && (!strcmp(dot, ".oat") || !strcmp(dot, ".odex") || !strcmp(dot, ".vdex") || !strcmp(dot, ".art") ||
                    !strcmp(dot, ".dex")))
            return 1;
        if (!strncmp(p, "/data/dalvik-cache/", 19)) return 1;
        return 2;
    }
    return 6;
}

static const char *const pf__alias[] = {"/mnt/user/0/emulated/0/", "/storage/emulated/0/", "/storage/self/primary/",
                                        "/mnt/runtime/default/emulated/0/", "/sdcard/", NULL};

/*
 * The one name of a file whichever way it was reached: the emulated storage views and /data/media/0 give
 * /data/media/0/<rest>, /data/user/0 gives /data/data. Others stay as they are. 0 on success, -1 if out is too small.
 */
static inline int pf_canon(const char *in, char *out, size_t cap) {
    const char *rest = NULL, *pre = NULL;
    for (int i = 0; pf__alias[i]; i++) {
        size_t k = strlen(pf__alias[i]);
        if (!strncmp(in, pf__alias[i], k)) {
            rest = in + k;
            pre = "/data/media/0/";
            break;
        }
    }
    if (!rest && !strncmp(in, "/data/user/0/", 13)) {
        rest = in + 13;
        pre = "/data/data/";
    }
    int r = rest ? snprintf(out, cap, "%s%s", pre, rest) : snprintf(out, cap, "%s", in);
    return (r < 0 || (size_t)r >= cap) ? -1 : 0;
}

/* The FUSE view of a canonical /data/media/0 path (reading through it fills the FUSE and the lower cache); else -1. */
static inline int pf_to_fuse(const char *canon, char *out, size_t cap) {
    if (strncmp(canon, "/data/media/0/", 14)) return -1;
    int r = snprintf(out, cap, "/mnt/user/0/emulated/0/%s", canon + 14);
    return (r < 0 || (size_t)r >= cap) ? -1 : 0;
}

/* ---------------------------------------------------------------- manifest text */

static inline int pf_esc(const char *s, char *out, size_t cap) {
    size_t w = 0;
    for (; *s; s++) {
        unsigned char c = (unsigned char)*s;
        if (c <= 0x20 || c == 0x7f || c == '%') {
            if (w + 3 >= cap) return -1;
            snprintf(out + w, 4, "%%%02X", c);
            w += 3;
        } else {
            if (w + 1 >= cap) return -1;
            out[w++] = (char)c;
        }
    }
    out[w] = 0;
    return 0;
}

static inline int pf_unesc(const char *s, char *out, size_t cap) {
    size_t w = 0;
    for (; *s; s++) {
        unsigned c = (unsigned char)*s;
        if (c == '%') {
            unsigned v = 0;
            for (int k = 1; k <= 2; k++) {
                char h = s[k];
                if (h >= '0' && h <= '9') v = v * 16 + (unsigned)(h - '0');
                else if (h >= 'A' && h <= 'F') v = v * 16 + (unsigned)(h - 'A' + 10);
                else if (h >= 'a' && h <= 'f') v = v * 16 + (unsigned)(h - 'a' + 10);
                else return -1;
            }
            s += 2;
            c = v;
        }
        if (w + 1 >= cap) return -1;
        out[w++] = (char)c;
    }
    out[w] = 0;
    return 0;
}

static inline int pf_write(const pf_list *l, FILE *fp) {
    static char ep[PF_MAXPATH * 3 + 8];
    fprintf(fp, "%s %d\npkg %s\nrecorded %" PRId64 "\npage %" PRIu64 "\n", PF_MAGIC, PF_VERSION, l->pkg, l->recorded,
            l->page ? l->page : 4096);
    for (size_t i = 0; i < l->n; i++) {
        const pf_file *f = &l->f[i];
        if (pf_esc(f->path, ep, sizeof ep)) return -1;
        fprintf(fp, "F %" PRIu64 " %" PRId64 " %" PRId64 " %d %zu %s\n", f->size, f->mtime_sec, f->mtime_nsec, f->rank,
                f->n, ep);
        for (size_t k = 0; k < f->n; k++) fprintf(fp, "%" PRIu64 " %" PRIu64 "\n", f->r[k].off, f->r[k].len);
    }
    fprintf(fp, "END %zu %zu %" PRIu64 "\n", l->n, pf_list_ranges(l), pf_list_bytes(l));
    return ferror(fp) ? -1 : 0;
}

static inline int pf__is_num_line(const char *s) { return *s >= '0' && *s <= '9'; }

/* Reads a manifest. Returns -1 when it is not a manifest of this version (no entries are kept then), else 0. */
static inline int pf_parse(const char *data, size_t len, pf_list *l, pf_pstat *st) {
    pf_pstat zero = {0};
    if (st) *st = zero;
    memset(l, 0, sizeof *l);
    l->page = 4096;
    char *buf = (char *)malloc(len + 1);
    if (!buf) return -1;
    memcpy(buf, data, len);
    buf[len] = 0;
    char *line = buf, *next;
    int first = 1;
    size_t want = 0;
    pf_file *cur = NULL;
    char path[PF_MAXPATH + 1];
    int rc = 0;
    size_t end_files = 0, end_ranges = 0;
    uint64_t end_bytes = 0;
    for (; line && *line; line = next) {
        next = strchr(line, '\n');
        if (next) *next++ = 0;
        size_t ll = strlen(line);
        if (ll && line[ll - 1] == '\r') line[ll - 1] = 0;
        if (first) {
            first = 0;
            int ver = 0;
            if (strncmp(line, PF_MAGIC " ", sizeof PF_MAGIC) || sscanf(line + sizeof PF_MAGIC, "%d", &ver) != 1 ||
                ver != PF_VERSION) {
                if (st) st->version = ver;
                rc = -1;
                break;
            }
            if (st) st->version = ver;
            continue;
        }
        if (cur && want && pf__is_num_line(line)) {
            unsigned long long off, rl;
            if (sscanf(line, "%llu %llu", &off, &rl) == 2 && rl > 0 && off <= cur->size &&
                rl <= cur->size - off) {
                if (pf_push(cur, off, rl)) {
                    rc = -1;
                    break;
                }
            } else if (st) {
                st->bad_ranges++;
            }
            want--;
            continue;
        }
        if (cur && want) {
            /* the block ended early: keep what it has */
            if (st) st->bad_blocks++;
        }
        cur = NULL;
        want = 0;
        if (!strncmp(line, "F ", 2)) {
            unsigned long long size;
            long long ms, mn;
            int rank, used = 0;
            unsigned long nr;
            if (sscanf(line + 2, "%llu %lld %lld %d %lu %n", &size, &ms, &mn, &rank, &nr, &used) < 5 || used <= 0 ||
                pf_unesc(line + 2 + used, path, sizeof path) || path[0] != '/' || strstr(path, "/../")) {
                if (st) st->bad_blocks++;
                continue; /* the numeric lines that follow are ignored as unknown lines */
            }
            pf_file *f = pf_list_add(l, path);
            if (!f) {
                rc = -1;
                break;
            }
            f->size = size;
            f->mtime_sec = ms;
            f->mtime_nsec = mn;
            f->rank = rank;
            cur = f;
            want = nr;
            if (nr == 0) cur = NULL;
        } else if (!strncmp(line, "pkg ", 4)) {
            snprintf(l->pkg, sizeof l->pkg, "%s", line + 4);
        } else if (!strncmp(line, "recorded ", 9)) {
            l->recorded = atoll(line + 9);
        } else if (!strncmp(line, "page ", 5)) {
            unsigned long long p = strtoull(line + 5, NULL, 10);
            if (p >= 512 && p <= (1u << 20)) l->page = p;
        } else if (!strncmp(line, "END ", 4)) {
            unsigned long long b;
            if (sscanf(line + 4, "%zu %zu %llu", &end_files, &end_ranges, &b) == 3) {
                end_bytes = b;
                if (st) st->has_end = 1;
            }
            break;
        }
    }
    free(buf);
    if (first && !rc) rc = -1; /* nothing there, not even the magic line */
    if (rc) {
        pf_list_free(l);
        return rc;
    }
    /* a file whose block lost ranges or was cut off keeps its complete ranges; empty ones go */
    size_t w = 0;
    for (size_t i = 0; i < l->n; i++) {
        if (l->f[i].n == 0) {
            pf_file_free(&l->f[i]);
            continue;
        }
        if (w != i) {
            l->f[w] = l->f[i];
            memset(&l->f[i], 0, sizeof l->f[i]);
        }
        w++;
    }
    l->n = w;
    if (st && st->has_end &&
        (end_files != l->n || end_ranges != pf_list_ranges(l) || end_bytes != pf_list_bytes(l)))
        st->end_mismatch = 1;
    return 0;
}

/* ---------------------------------------------------------------- replay checks */

enum { PF_OK = 0, PF_SKIP_MISSING = 1, PF_SKIP_SIZE = 2, PF_SKIP_MTIME = 3 };

static inline int pf_check(const pf_file *f, int stat_ok, uint64_t size, int64_t mtime_sec, int64_t mtime_nsec) {
    if (!stat_ok) return PF_SKIP_MISSING;
    if (size != f->size) return PF_SKIP_SIZE;
    if (mtime_sec != f->mtime_sec || mtime_nsec != f->mtime_nsec) return PF_SKIP_MTIME;
    return PF_OK;
}

/* Nanoseconds to wait so that bytes_done over the elapsed time stays within rate_bps (0 = no limit). */
static inline uint64_t pf_throttle_wait_ns(uint64_t bytes_done, uint64_t elapsed_ns, uint64_t rate_bps) {
    if (!rate_bps) return 0;
    double due = (double)bytes_done * 1e9 / (double)rate_bps;
    if (due <= (double)elapsed_ns) return 0;
    return (uint64_t)(due - (double)elapsed_ns);
}

static inline void pf_summary(const pf_list *l, FILE *fp, size_t top) {
    fprintf(fp, "pkg %s, recorded %" PRId64 ", page %" PRIu64 ": %zu files, %zu ranges, %.1f MB\n", l->pkg, l->recorded,
            l->page, l->n, pf_list_ranges(l), (double)pf_list_bytes(l) / 1048576.0);
    uint64_t byrank[8] = {0};
    for (size_t i = 0; i < l->n; i++) byrank[l->f[i].rank & 7] += pf_bytes(&l->f[i]);
    static const char *const nm[8] = {"lib/*.so", "code (oat/vdex/dex)", "apk, /data/app rest", "/data/data",
                                      "Android/data", "Android/obb", "other", "-"};
    for (int k = 0; k < 7; k++)
        if (byrank[k]) fprintf(fp, "  rank %d %-20s %8.1f MB\n", k, nm[k], (double)byrank[k] / 1048576.0);
    for (size_t i = 0; i < l->n && i < top; i++)
        fprintf(fp, "  [%zu] %.1f MB in %zu ranges of %.1f MB  %s\n", i, (double)pf_bytes(&l->f[i]) / 1048576.0,
                l->f[i].n, (double)l->f[i].size / 1048576.0, l->f[i].path);
}

#endif
