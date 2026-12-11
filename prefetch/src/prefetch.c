/*
 * Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later.
 *
 * modavd-prefetch - warm the guest page cache with the file ranges a game used at its last start.
 *
 *   modavd-prefetch record <package> <manifest> [options]
 *   modavd-prefetch replay <manifest> [options]
 *   modavd-prefetch show <manifest>
 *
 * record: run as root once the game has been used (home page reached). It finds the package's files (/data/app,
 * /data/data, /data/media/0/Android/{data,obb}, dalvik-cache, plus what the game process maps or has open), asks
 * mincore() which of their pages are in the page cache and writes those ranges (path, offset, length) to the
 * manifest. For the best manifest drop the caches (echo 3 > /proc/sys/vm/drop_caches) before the game is started,
 * so that the cache holds what this start read and not what the installer wrote.
 *   --max-total-mb N  (400)   all ranges together; the rest is cut by file rank, then by range length
 *   --max-file-mb N   (256)   per file
 *   --max-ranges N    (4096)  per file: the gap that is closed between ranges is widened until they fit
 *   --gap-pages N     (16)    start gap (pages) that is read although not cached, to join two ranges
 *   --max-files N     (30000) candidate files looked at
 *   --max-map-mb N    (8192)  files larger than this are skipped
 *   --time-limit S    (60)    stop looking after this long, write what there is
 *   --no-fuse --no-proc       do not look at the FUSE view of /data/media, do not look at /proc/<pid>
 *   --root PATH               more directories to scan (repeatable)
 *   --verbose
 * replay: reads the ranges in manifest order, skipping files that are gone or whose size or mtime changed.
 *   --threads N (2)  --method read|auto|readahead|fadvise (read: pread into a buffer, default; auto: read for FUSE paths, readahead otherwise;
 *   readahead and fadvise only hint, and measured on an instance the cache held only about half of the ranges afterwards)
 *   --chunk-kb N (4096)  --rate-mb-s N (0 = unlimited)  --max-mb N (0 = all of it)  --deadline S (120)
 *   --keep-free-mb N (0 = off)  only read into memory that is free now: plan cut to MemFree - N
 *   --nice N (10)  --ioprio idle|be0..be7|none (be7)  --sched idle|other (other)
 *   --verify (after reading, mincore() says how much of it is cached)  --dry-run (check files only)  --verbose
 *   Exit status: 0 every planned range read in full; 4 partial (deadline or signal, a read error, or a file shorter
 *   than its ranges: some was read); 5 nothing read although something was planned; 3 no usable manifest.
 *   With --method read the byte count is what pread() returned; readahead and fadvise count what was asked for.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdatomic.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#include "pfcore.h"

#ifndef __NR_ioprio_set
#define __NR_ioprio_set 251
#endif
#define IOPRIO_WHO_PROCESS 1
#define IOPRIO_CLASS_SHIFT 13
#define IOPRIO_CLASS_BE 2
#define IOPRIO_CLASS_IDLE 3

static uint64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static int g_verbose;

/* a /proc/meminfo value in kB, -1 if not found */
static long meminfo_kb(const char *key) {
    FILE *fp = fopen("/proc/meminfo", "re");
    if (!fp) return -1;
    char line[256];
    size_t k = strlen(key);
    long v = -1;
    while (fgets(line, sizeof line, fp))
        if (!strncmp(line, key, k) && line[k] == ':') {
            v = atol(line + k + 1);
            break;
        }
    fclose(fp);
    return v;
}

/* ================================================================= record */

typedef struct {
    const char *pkg, *out;
    uint64_t max_total, max_file, max_map;
    size_t gap, max_ranges, max_files;
    int use_fuse, use_proc;
    double time_limit;
    const char *roots[16];
    int nroots;
} rec_opts;

typedef struct {
    char **v;
    size_t n, cap;
} strset;

static void ss_add(strset *s, const char *p) {
    if (s->n == s->cap) {
        s->cap = s->cap ? s->cap * 2 : 1024;
        s->v = (char **)realloc(s->v, s->cap * sizeof *s->v);
        if (!s->v) abort();
    }
    s->v[s->n] = strdup(p);
    if (!s->v[s->n]) abort();
    s->n++;
}

static int cmp_str(const void *a, const void *b) { return strcmp(*(char *const *)a, *(char *const *)b); }

static void ss_uniq(strset *s) {
    qsort(s->v, s->n, sizeof *s->v, cmp_str);
    size_t w = 0;
    for (size_t i = 0; i < s->n; i++) {
        if (w && !strcmp(s->v[w - 1], s->v[i])) {
            free(s->v[i]);
            continue;
        }
        s->v[w++] = s->v[i];
    }
    s->n = w;
}

static strset g_cand;
static size_t g_cand_max;
static uint64_t g_deadline_ns;

static void cand_add_canon(const char *p) {
    char c[PF_MAXPATH];
    if (pf_canon(p, c, sizeof c)) return;
    ss_add(&g_cand, c);
}

static void walk(const char *dir, int depth) {
    if (depth > 24 || g_cand.n >= g_cand_max || now_ns() > g_deadline_ns) return;
    DIR *d = opendir(dir);
    if (!d) return;
    struct dirent *e;
    char p[PF_MAXPATH];
    while ((e = readdir(d)) != NULL) {
        if (e->d_name[0] == '.' && (!e->d_name[1] || (e->d_name[1] == '.' && !e->d_name[2]))) continue;
        int r = snprintf(p, sizeof p, "%s/%s", dir, e->d_name);
        if (r < 0 || (size_t)r >= sizeof p) continue;
        unsigned char t = e->d_type;
        if (t == DT_UNKNOWN) {
            struct stat st;
            if (lstat(p, &st)) continue;
            t = S_ISDIR(st.st_mode) ? DT_DIR : S_ISREG(st.st_mode) ? DT_REG : 0;
        }
        if (t == DT_DIR) walk(p, depth + 1);
        else if (t == DT_REG) {
            if (g_cand.n >= g_cand_max) break;
            cand_add_canon(p);
        }
    }
    closedir(d);
}

static int has_prefix(const char *s, const char *pre) { return !strncmp(s, pre, strlen(pre)); }

/* /data/app/<anything>/<pkg>-<hash>/ and /data/app/<pkg>-<hash>/ */
static void scan_app(const char *pkg) {
    DIR *d = opendir("/data/app");
    if (!d) return;
    size_t k = strlen(pkg);
    struct dirent *e;
    char p[PF_MAXPATH];
    while ((e = readdir(d)) != NULL) {
        if (e->d_name[0] == '.') continue;
        snprintf(p, sizeof p, "/data/app/%s", e->d_name);
        if (!strncmp(e->d_name, pkg, k) && (e->d_name[k] == '-' || !e->d_name[k])) {
            walk(p, 0);
            continue;
        }
        DIR *s = opendir(p);
        if (!s) continue;
        struct dirent *f;
        while ((f = readdir(s)) != NULL) {
            if (!strncmp(f->d_name, pkg, k) && (f->d_name[k] == '-' || !f->d_name[k])) {
                char q[PF_MAXPATH];
                snprintf(q, sizeof q, "%s/%s", p, f->d_name);
                walk(q, 0);
            }
        }
        closedir(s);
    }
    closedir(d);
}

static void scan_dalvik(const char *pkg) {
    DIR *d = opendir("/data/dalvik-cache");
    if (!d) return;
    struct dirent *e;
    while ((e = readdir(d)) != NULL) {
        if (e->d_name[0] == '.') continue;
        char dir[PF_MAXPATH];
        snprintf(dir, sizeof dir, "/data/dalvik-cache/%s", e->d_name);
        DIR *s = opendir(dir);
        if (!s) continue;
        struct dirent *f;
        while ((f = readdir(s)) != NULL) {
            if (!strstr(f->d_name, pkg)) continue;
            char p[PF_MAXPATH];
            snprintf(p, sizeof p, "%s/%s", dir, f->d_name);
            cand_add_canon(p);
        }
        closedir(s);
    }
    closedir(d);
}

static int path_ok_for_pkg(const char *p, const char *pkg) {
    if (!strstr(p, pkg)) return 0;
    return has_prefix(p, "/data/") || has_prefix(p, "/storage/") || has_prefix(p, "/mnt/") || has_prefix(p, "/sdcard/");
}

static void proc_admit(const char *p, const char *pkg) {
    size_t n = strlen(p);
    if (p[0] != '/' || (n > 10 && !strcmp(p + n - 10, " (deleted)")) || !path_ok_for_pkg(p, pkg)) return;
    struct stat st;
    if (stat(p, &st) || !S_ISREG(st.st_mode)) return;
    cand_add_canon(p);
}

/* what the package's processes map or hold open: found by cmdline == <pkg> or <pkg>:<service> */
static void scan_proc(const char *pkg) {
    DIR *d = opendir("/proc");
    if (!d) return;
    size_t k = strlen(pkg);
    struct dirent *e;
    while ((e = readdir(d)) != NULL) {
        if (e->d_name[0] < '0' || e->d_name[0] > '9') continue;
        char p[128], cmd[512] = {0};
        snprintf(p, sizeof p, "/proc/%s/cmdline", e->d_name);
        int fd = open(p, O_RDONLY | O_CLOEXEC);
        if (fd < 0) continue;
        ssize_t r = read(fd, cmd, sizeof cmd - 1);
        close(fd);
        if (r <= 0 || strncmp(cmd, pkg, k) || (cmd[k] && cmd[k] != ':')) continue;
        snprintf(p, sizeof p, "/proc/%s/maps", e->d_name);
        FILE *m = fopen(p, "re");
        if (m) {
            char line[PF_MAXPATH + 256];
            while (fgets(line, sizeof line, m)) {
                char *q = line;
                for (int f = 0; f < 5 && *q; f++) {
                    while (*q && *q != ' ') q++;
                    while (*q == ' ') q++;
                }
                size_t l = strlen(q);
                while (l && (q[l - 1] == '\n' || q[l - 1] == '\r')) q[--l] = 0;
                proc_admit(q, pkg);
            }
            fclose(m);
        }
        snprintf(p, sizeof p, "/proc/%s/fd", e->d_name);
        DIR *fdd = opendir(p);
        if (fdd) {
            struct dirent *f;
            while ((f = readdir(fdd)) != NULL) {
                char lp[192], tgt[PF_MAXPATH];
                snprintf(lp, sizeof lp, "%s/%s", p, f->d_name);
                ssize_t n = readlink(lp, tgt, sizeof tgt - 1);
                if (n > 0) {
                    tgt[n] = 0;
                    proc_admit(tgt, pkg);
                }
            }
            closedir(fdd);
        }
    }
    closedir(d);
}

/* Residency of one file: 0 and a malloc'ed vec on success. */
static int residency(const char *path, uint64_t max_map, uint64_t page, struct stat *st, unsigned char **vec, size_t *np,
                     uint64_t *resident) {
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return -1;
    if (fstat(fd, st) || !S_ISREG(st->st_mode) || st->st_size <= 0 || (uint64_t)st->st_size > max_map) {
        close(fd);
        return -1;
    }
    size_t size = (size_t)st->st_size;
    void *m = mmap(NULL, size, PROT_READ, MAP_SHARED, fd, 0);
    close(fd);
    if (m == MAP_FAILED) return -1;
    size_t n = (size + page - 1) / page;
    unsigned char *v = (unsigned char *)malloc(n);
    int rc = v ? mincore(m, size, v) : -1;
    munmap(m, size);
    if (rc) {
        free(v);
        return -1;
    }
    uint64_t res = 0;
    for (size_t i = 0; i < n; i++) res += v[i] & 1;
    *vec = v;
    *np = n;
    *resident = res;
    return 0;
}

static int do_record(const rec_opts *o) {
    uint64_t t0 = now_ns();
    g_deadline_ns = t0 + (uint64_t)(o->time_limit * 1e9);
    g_cand_max = o->max_files;
    uint64_t page = (uint64_t)sysconf(_SC_PAGESIZE);
    char p[PF_MAXPATH];

    scan_app(o->pkg);
    snprintf(p, sizeof p, "/data/data/%s", o->pkg);
    walk(p, 0);
    snprintf(p, sizeof p, "/data/media/0/Android/data/%s", o->pkg);
    walk(p, 0);
    snprintf(p, sizeof p, "/data/media/0/Android/obb/%s", o->pkg);
    walk(p, 0);
    scan_dalvik(o->pkg);
    for (int i = 0; i < o->nroots; i++) walk(o->roots[i], 0);
    size_t from_walk = g_cand.n;
    if (o->use_proc) scan_proc(o->pkg);
    ss_uniq(&g_cand);
    printf("record: %zu candidate files (%zu from the directories, the rest from /proc, with duplicates)\n", g_cand.n,
           from_walk);

    pf_list l = {0};
    snprintf(l.pkg, sizeof l.pkg, "%s", o->pkg);
    l.page = page;
    l.recorded = (int64_t)time(NULL);
    size_t unreadable = 0, empty = 0, timed_out = 0, fuse_used = 0;
    uint64_t resident_total = 0;
    for (size_t i = 0; i < g_cand.n; i++) {
        if (now_ns() > g_deadline_ns) {
            timed_out = g_cand.n - i;
            break;
        }
        const char *c = g_cand.v[i];
        struct stat st = {0};
        unsigned char *vec = NULL;
        size_t np = 0;
        uint64_t res = 0;
        const char *use = c;
        char fp[PF_MAXPATH];
        if (residency(c, o->max_map, page, &st, &vec, &np, &res)) {
            if (!o->use_fuse || pf_to_fuse(c, fp, sizeof fp)) {
                unreadable++;
                continue;
            }
            /* not readable in the lower view: the FUSE view alone */
        }
        if (o->use_fuse && !pf_to_fuse(c, fp, sizeof fp)) {
            struct stat st2;
            unsigned char *v2 = NULL;
            size_t n2 = 0;
            uint64_t r2 = 0;
            if (!residency(fp, o->max_map, page, &st2, &v2, &n2, &r2)) {
                /* the name that is stored is the FUSE one, with its own stat: that is what replay will compare */
                if (vec && n2 == np && st2.st_size == st.st_size) {
                    for (size_t k = 0; k < np; k++) vec[k] |= v2[k];
                    free(v2);
                    st = st2;
                    use = fp;
                    fuse_used++;
                } else if (!vec) {
                    vec = v2;
                    np = n2;
                    st = st2;
                    use = fp;
                    fuse_used++;
                } else {
                    free(v2);
                }
            }
        }
        if (!vec) {
            unreadable++;
            continue;
        }
        uint64_t n_res = 0;
        for (size_t k = 0; k < np; k++) n_res += vec[k] & 1;
        if (n_res == 0) {
            empty++;
            free(vec);
            continue;
        }
        resident_total += n_res * page;
        pf_file *f = pf_list_add(&l, use);
        if (!f) abort();
        f->size = (uint64_t)st.st_size;
        f->mtime_sec = (int64_t)st.st_mtim.tv_sec;
        f->mtime_nsec = (int64_t)st.st_mtim.tv_nsec;
        f->rank = pf_rank_for_path(use);
        if (pf_runs_adaptive(f, vec, np, page, f->size, o->max_ranges, o->gap)) abort();
        if (g_verbose)
            printf("  %s: %.1f of %.1f MB cached, %zu ranges\n", use, (double)n_res * page / 1048576.0,
                   (double)f->size / 1048576.0, f->n);
        free(vec);
    }
    uint64_t before = pf_list_bytes(&l);
    size_t cached_files = l.n;
    if (pf_apply_limits(&l, o->max_total, o->max_file)) abort();
    printf("record: %zu files with cached pages (%.1f MB cached, %.1f MB as ranges), %zu without, %zu unreadable, %zu "
           "read through the FUSE view%s\n",
           cached_files, (double)resident_total / 1048576.0, (double)before / 1048576.0, empty, unreadable, fuse_used,
           timed_out ? " ; TIME LIMIT HIT" : "");
    printf("record: after the limits ");
    pf_summary(&l, stdout, 0);

    /* write next to the target, then rename: replay never sees half a manifest */
    char tmp[PF_MAXPATH];
    snprintf(tmp, sizeof tmp, "%s.tmp.%d", o->out, (int)getpid());
    char dir[PF_MAXPATH];
    snprintf(dir, sizeof dir, "%s", o->out);
    char *sl = strrchr(dir, '/');
    if (sl && sl != dir) {
        *sl = 0;
        mkdir(dir, 0755);
    }
    FILE *fp2 = fopen(tmp, "we");
    if (!fp2 || pf_write(&l, fp2) || fflush(fp2) || fsync(fileno(fp2)) || fclose(fp2) || rename(tmp, o->out)) {
        fprintf(stderr, "record: cannot write %s: %s\n", o->out, strerror(errno));
        unlink(tmp);
        return 1;
    }
    printf("record: wrote %s in %.2f s\n", o->out, (double)(now_ns() - t0) / 1e9);
    pf_list_free(&l);
    return 0;
}

/* ================================================================= replay */

typedef struct {
    int threads, nice_v, ioprio_class, ioprio_level, sched_idle, method, verify, dry, verbose;
    size_t chunk;
    uint64_t rate_bps, max_bytes, keep_free;
    double deadline;
} rep_opts;

enum { M_AUTO, M_READAHEAD, M_FADVISE, M_READ };

static rep_opts g_ro;
static pf_list g_list;
static uint64_t g_t0;
static _Atomic size_t g_next;
static _Atomic uint64_t g_bytes, g_ranges, g_files_ok, g_files_part, g_skip[4], g_ioerr, g_short;
static volatile sig_atomic_t g_stop;
static uint8_t *g_done;

static void on_term(int sig) {
    (void)sig;
    g_stop = 1;
}

static int is_fuse_path(const char *p) { return has_prefix(p, "/mnt/user/") || has_prefix(p, "/storage/") || has_prefix(p, "/sdcard/"); }

static void sleep_ns(uint64_t ns) {
    struct timespec ts = {(time_t)(ns / 1000000000ull), (long)(ns % 1000000000ull)};
    nanosleep(&ts, NULL);
}

static void set_thread_prio(void) {
    if (g_ro.nice_v) setpriority(PRIO_PROCESS, (id_t)syscall(SYS_gettid), g_ro.nice_v);
    if (g_ro.ioprio_class)
        syscall(__NR_ioprio_set, IOPRIO_WHO_PROCESS, 0, (g_ro.ioprio_class << IOPRIO_CLASS_SHIFT) | g_ro.ioprio_level);
    if (g_ro.sched_idle) {
        struct sched_param sp = {0};
        sched_setscheduler(0, SCHED_IDLE, &sp);
    }
}

static void *worker(void *arg) {
    (void)arg;
    set_thread_prio();
    char *buf = NULL;
    for (;;) {
        if (g_stop) break;
        size_t i = atomic_fetch_add(&g_next, 1);
        if (i >= g_list.n) break;
        pf_file *f = &g_list.f[i];
        int fd = open(f->path, O_RDONLY | O_CLOEXEC);
        struct stat st;
        int ok = fd >= 0 && fstat(fd, &st) == 0 && S_ISREG(st.st_mode);
        int why = pf_check(f, ok, ok ? (uint64_t)st.st_size : 0, ok ? (int64_t)st.st_mtim.tv_sec : 0,
                           ok ? (int64_t)st.st_mtim.tv_nsec : 0);
        if (why) {
            atomic_fetch_add(&g_skip[why], 1);
            if (g_ro.verbose) printf("  skip (%s): %s\n", why == PF_SKIP_MISSING ? "gone" : why == PF_SKIP_SIZE ? "size changed" : "mtime changed", f->path);
            if (fd >= 0) close(fd);
            continue;
        }
        int method = g_ro.method;
        if (method == M_AUTO) method = is_fuse_path(f->path) ? M_READ : M_READAHEAD;
        if (g_ro.dry) {
            atomic_fetch_add(&g_files_ok, 1);
            atomic_fetch_add(&g_ranges, f->n);
            atomic_fetch_add(&g_bytes, pf_bytes(f));
            g_done[i] = 1;
            close(fd);
            continue;
        }
        if (method == M_READ && !buf && !(buf = (char *)malloc(g_ro.chunk))) method = M_READAHEAD;
        int whole = 1; /* every range of this file read in full */
        size_t k = 0;
        for (; k < f->n && !g_stop; k++) {
            uint64_t off = f->r[k].off, left = f->r[k].len;
            while (left) {
                if (g_stop) break;
                uint64_t n = left < g_ro.chunk ? left : g_ro.chunk;
                uint64_t el = now_ns() - g_t0;
                if (g_ro.deadline > 0 && (double)el > g_ro.deadline * 1e9) {
                    g_stop = 1;
                    break;
                }
                uint64_t w = pf_throttle_wait_ns(atomic_load(&g_bytes), el, g_ro.rate_bps);
                if (w) sleep_ns(w);
                int rc = 0;
                uint64_t got = n;
                if (method == M_READAHEAD) rc = (int)readahead(fd, (off64_t)off, (size_t)n);
                else if (method == M_FADVISE) rc = posix_fadvise(fd, (off_t)off, (off_t)n, POSIX_FADV_WILLNEED);
                else {
                    ssize_t r = pread(fd, buf, (size_t)n, (off_t)off);
                    if (r < 0 && errno == EINTR) continue;
                    rc = r < 0 ? -1 : 0;
                    got = r > 0 ? (uint64_t)r : 0;
                }
                if (rc) {
                    atomic_fetch_add(&g_ioerr, 1);
                    break; /* the rest of this range is not worth retrying */
                }
                if (!got) {
                    atomic_fetch_add(&g_short, 1); /* end of file before the range ends: the file got shorter */
                    break;
                }
                atomic_fetch_add(&g_bytes, got);
                off += got;
                left -= got;
            }
            if (left) whole = 0;
            atomic_fetch_add(&g_ranges, 1);
        }
        if (k < f->n) whole = 0; /* stopped before the last range */
        g_done[i] = 1;
        atomic_fetch_add(whole ? &g_files_ok : &g_files_part, 1);
        close(fd);
    }
    free(buf);
    return NULL;
}

/* How much of the replayed ranges is in the page cache now. */
static void verify(uint64_t *req, uint64_t *res) {
    uint64_t page = g_list.page ? g_list.page : 4096;
    *req = *res = 0;
    for (size_t i = 0; i < g_list.n; i++) {
        if (!g_done[i]) continue;
        pf_file *f = &g_list.f[i];
        struct stat st;
        unsigned char *vec = NULL;
        size_t np = 0;
        uint64_t r = 0;
        if (residency(f->path, UINT64_MAX, page, &st, &vec, &np, &r)) continue;
        for (size_t k = 0; k < f->n; k++) {
            uint64_t a = f->r[k].off / page, b = (f->r[k].off + f->r[k].len + page - 1) / page;
            for (uint64_t q = a; q < b && q < np; q++) {
                *req += page;
                *res += (vec[q] & 1) ? page : 0;
            }
        }
        free(vec);
    }
}

static int do_replay(const char *manifest) {
    FILE *fp = fopen(manifest, "re");
    if (!fp) {
        printf("replay: no manifest %s (%s)\n", manifest, strerror(errno));
        return 3;
    }
    size_t cap = 1 << 20, len = 0, r;
    char *data = (char *)malloc(cap);
    while ((r = fread(data + len, 1, cap - len, fp)) > 0) {
        len += r;
        if (len == cap) data = (char *)realloc(data, cap *= 2);
    }
    fclose(fp);
    pf_pstat ps;
    if (pf_parse(data, len, &g_list, &ps)) {
        printf("replay: %s is not a manifest of this version (version %d)\n", manifest, ps.version);
        free(data);
        return 3;
    }
    free(data);
    if (ps.bad_blocks || ps.bad_ranges || !ps.has_end || ps.end_mismatch)
        printf("replay: manifest is damaged or cut off (bad blocks %zu, bad ranges %zu, END %s); using what is whole\n",
               ps.bad_blocks, ps.bad_ranges, !ps.has_end ? "missing" : ps.end_mismatch ? "does not match" : "ok");
    if (g_ro.max_bytes) pf_budget_cut(&g_list, g_ro.max_bytes);
    long free_kb = meminfo_kb("MemFree"), cached_kb = meminfo_kb("Cached");
    if (g_ro.keep_free && free_kb >= 0) {
        /* only into memory that is free now, so that nothing has to be reclaimed for it */
        uint64_t fb = (uint64_t)free_kb << 10, budget = fb > g_ro.keep_free ? fb - g_ro.keep_free : 0;
        if (budget < pf_list_bytes(&g_list)) {
            printf("replay: MemFree %.0f MB, keeping %.0f MB free: cutting the plan to %.0f MB\n", (double)fb / 1048576.0,
                   (double)g_ro.keep_free / 1048576.0, (double)budget / 1048576.0);
            pf_budget_cut(&g_list, budget);
        }
    }
    uint64_t planned = pf_list_bytes(&g_list);
    g_done = (uint8_t *)calloc(g_list.n ? g_list.n : 1, 1);
    signal(SIGTERM, on_term);
    signal(SIGINT, on_term);
    if (g_ro.nice_v) setpriority(PRIO_PROCESS, 0, g_ro.nice_v);
    g_t0 = now_ns();
    int nt = g_ro.threads < 1 ? 1 : g_ro.threads > 16 ? 16 : g_ro.threads;
    pthread_t th[16];
    int started = 0;
    for (int i = 0; i < nt; i++)
        if (pthread_create(&th[started], NULL, worker, NULL) == 0) started++;
    if (!started) worker(NULL);
    for (int i = 0; i < started; i++) pthread_join(th[i], NULL);
    double el = (double)(now_ns() - g_t0) / 1e9;
    uint64_t by = atomic_load(&g_bytes);
    printf("replay: MemFree %ld -> %ld MB, Cached %ld -> %ld MB (kernel numbers, before / after)\n", free_kb >> 10, meminfo_kb("MemFree") >> 10,
           cached_kb >> 10, meminfo_kb("Cached") >> 10);
    uint64_t part = atomic_load(&g_files_part), ioerr = atomic_load(&g_ioerr), shortr = atomic_load(&g_short);
    /* complete: every file that was still there read in full; nothing: something planned and not a byte read */
    int rc = g_ro.dry ? 0 : (planned && !by) ? 5 : (g_stop || part || ioerr || shortr) ? 4 : 0;
    printf("replay: %s %s: %" PRIu64 " of %zu files, %" PRIu64 " ranges, %.1f MB %s in %.2f s (%.0f MB/s), skipped: gone %" PRIu64
           " size %" PRIu64 " mtime %" PRIu64 ", io errors %" PRIu64 ", short reads %" PRIu64 ", partial files %" PRIu64
           ", planned %.1f MB%s, %s\n",
           g_list.pkg, g_ro.dry ? "(dry run)" : "", atomic_load(&g_files_ok), g_list.n, atomic_load(&g_ranges), (double)by / 1048576.0,
           g_ro.dry ? "to read" : g_ro.method == M_READ ? "read" : "requested", el, el > 0 ? (double)by / 1048576.0 / el : 0.0,
           atomic_load(&g_skip[PF_SKIP_MISSING]), atomic_load(&g_skip[PF_SKIP_SIZE]), atomic_load(&g_skip[PF_SKIP_MTIME]), ioerr, shortr,
           part, (double)planned / 1048576.0, g_stop ? ", STOPPED (deadline or signal)" : "",
           rc == 0 ? "complete" : rc == 4 ? "PARTIAL" : "NOTHING READ");
    if (g_ro.verify && !g_ro.dry) {
        uint64_t rq, rs;
        verify(&rq, &rs);
        printf("replay: verify: %.1f of %.1f MB of the replayed ranges are in the page cache (%.0f%%)\n",
               (double)rs / 1048576.0, (double)rq / 1048576.0, rq ? 100.0 * (double)rs / (double)rq : 0.0);
    }
    pf_list_free(&g_list);
    return rc;
}

/* ================================================================= main */

static int usage(void) {
    fputs("usage: modavd-prefetch record <package> <manifest> [options] | replay <manifest> [options] | show <manifest>\n"
          "see the head of prefetch.c for the options\n",
          stderr);
    return 2;
}

static int opt_val(int argc, char **argv, int *i, const char *name, const char **out) {
    if (strcmp(argv[*i], name)) return 0;
    if (*i + 1 >= argc) {
        fprintf(stderr, "%s needs a value\n", name);
        exit(2);
    }
    *out = argv[++*i];
    return 1;
}

int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IOLBF, 0);
    if (argc < 3) return usage();
    const char *cmd = argv[1], *v;
    if (!strcmp(cmd, "show")) {
        FILE *fp = fopen(argv[2], "re");
        if (!fp) return 3;
        size_t cap = 1 << 20, len = 0, r;
        char *data = (char *)malloc(cap);
        while ((r = fread(data + len, 1, cap - len, fp)) > 0) {
            len += r;
            if (len == cap) data = (char *)realloc(data, cap *= 2);
        }
        fclose(fp);
        pf_list l;
        pf_pstat ps;
        if (pf_parse(data, len, &l, &ps)) {
            printf("not a manifest of this version (%d)\n", ps.version);
            return 3;
        }
        pf_summary(&l, stdout, 15);
        printf("END line %s, bad blocks %zu, bad ranges %zu\n", ps.has_end ? (ps.end_mismatch ? "does not match" : "ok") : "missing",
               ps.bad_blocks, ps.bad_ranges);
        return 0;
    }
    if (!strcmp(cmd, "record")) {
        if (argc < 4) return usage();
        rec_opts o = {.pkg = argv[2],
                      .out = argv[3],
                      .max_total = 400ull << 20,
                      .max_file = 256ull << 20,
                      .max_map = 8192ull << 20,
                      .gap = 16,
                      .max_ranges = 4096,
                      .max_files = 30000,
                      .use_fuse = 1,
                      .use_proc = 1,
                      .time_limit = 60};
        for (int i = 4; i < argc; i++) {
            if (opt_val(argc, argv, &i, "--max-total-mb", &v)) o.max_total = strtoull(v, 0, 10) << 20;
            else if (opt_val(argc, argv, &i, "--max-file-mb", &v)) o.max_file = strtoull(v, 0, 10) << 20;
            else if (opt_val(argc, argv, &i, "--max-map-mb", &v)) o.max_map = strtoull(v, 0, 10) << 20;
            else if (opt_val(argc, argv, &i, "--max-ranges", &v)) o.max_ranges = strtoull(v, 0, 10);
            else if (opt_val(argc, argv, &i, "--gap-pages", &v)) o.gap = strtoull(v, 0, 10);
            else if (opt_val(argc, argv, &i, "--max-files", &v)) o.max_files = strtoull(v, 0, 10);
            else if (opt_val(argc, argv, &i, "--time-limit", &v)) o.time_limit = atof(v);
            else if (opt_val(argc, argv, &i, "--root", &v)) {
                if (o.nroots < 16) o.roots[o.nroots++] = v;
            } else if (!strcmp(argv[i], "--no-fuse")) o.use_fuse = 0;
            else if (!strcmp(argv[i], "--no-proc")) o.use_proc = 0;
            else if (!strcmp(argv[i], "--verbose")) g_verbose = 1;
            else return usage();
        }
        if (!strchr(o.pkg, '.') || strchr(o.pkg, '/')) {
            fprintf(stderr, "record: %s is not a package name\n", o.pkg);
            return 2;
        }
        return do_record(&o);
    }
    if (!strcmp(cmd, "replay")) {
        g_ro = (rep_opts){.threads = 2, .nice_v = 10, .ioprio_class = IOPRIO_CLASS_BE, .ioprio_level = 7, .method = M_READ,
                          .chunk = 4u << 20, .deadline = 120};
        for (int i = 3; i < argc; i++) {
            if (opt_val(argc, argv, &i, "--threads", &v)) g_ro.threads = atoi(v);
            else if (opt_val(argc, argv, &i, "--nice", &v)) g_ro.nice_v = atoi(v);
            else if (opt_val(argc, argv, &i, "--chunk-kb", &v)) g_ro.chunk = (size_t)strtoull(v, 0, 10) << 10;
            else if (opt_val(argc, argv, &i, "--rate-mb-s", &v)) g_ro.rate_bps = strtoull(v, 0, 10) << 20;
            else if (opt_val(argc, argv, &i, "--max-mb", &v)) g_ro.max_bytes = strtoull(v, 0, 10) << 20;
            else if (opt_val(argc, argv, &i, "--keep-free-mb", &v)) g_ro.keep_free = strtoull(v, 0, 10) << 20;
            else if (opt_val(argc, argv, &i, "--deadline", &v)) g_ro.deadline = atof(v);
            else if (opt_val(argc, argv, &i, "--method", &v)) {
                g_ro.method = !strcmp(v, "readahead") ? M_READAHEAD : !strcmp(v, "fadvise") ? M_FADVISE : !strcmp(v, "read") ? M_READ : M_AUTO;
            } else if (opt_val(argc, argv, &i, "--ioprio", &v)) {
                if (!strcmp(v, "idle")) g_ro.ioprio_class = IOPRIO_CLASS_IDLE, g_ro.ioprio_level = 0;
                else if (!strcmp(v, "none")) g_ro.ioprio_class = 0;
                else if (!strncmp(v, "be", 2)) g_ro.ioprio_class = IOPRIO_CLASS_BE, g_ro.ioprio_level = atoi(v + 2) & 7;
                else return usage();
            } else if (opt_val(argc, argv, &i, "--sched", &v)) g_ro.sched_idle = !strcmp(v, "idle");
            else if (!strcmp(argv[i], "--verify")) g_ro.verify = 1;
            else if (!strcmp(argv[i], "--dry-run")) g_ro.dry = 1;
            else if (!strcmp(argv[i], "--verbose")) g_ro.verbose = 1;
            else return usage();
        }
        if (g_ro.chunk < 65536) g_ro.chunk = 65536;
        return do_replay(argv[2]);
    }
    return usage();
}
