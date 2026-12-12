/*
 * Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later.
 *
 * pfhost - runs pfcore.h on the host for tests/test_pfcore.py.
 *   pfhost selftest                      built-in asserts
 *   pfhost runs GAP MAXR PAGE SIZE       stdin: a string of 0/1, one per page; prints "off len" per range
 *   pfhost limits TOTAL FILE             stdin: manifest; prints it after pf_apply_limits
 *   pfhost roundtrip                     stdin: manifest; prints it after parse + write (or the parse status)
 *   pfhost cut MAXBYTES                  stdin: manifest; prints it after pf_budget_cut
 *   pfhost canon PATH / rank PATH / esc PATH / throttle BYTES ELAPSED_NS RATE
 */
#include <assert.h>

#include "../src/pfcore.h"

static char *slurp(FILE *f, size_t *n) {
    size_t cap = 1 << 16, len = 0;
    char *b = (char *)malloc(cap);
    size_t r;
    while ((r = fread(b + len, 1, cap - len, f)) > 0) {
        len += r;
        if (len == cap) b = (char *)realloc(b, cap *= 2);
    }
    *n = len;
    return b;
}

static void selftest(void) {
    /* runs: gap merging, tail clamp */
    {
        pf_file f = {0};
        unsigned char v[10] = {0, 1, 1, 0, 0, 1, 0, 0, 0, 1};
        assert(pf_runs(&f, v, 10, 4096, 9 * 4096 + 100, 0) == 0);
        assert(f.n == 3);
        assert(f.r[0].off == 4096 && f.r[0].len == 8192);
        assert(f.r[2].off == 9 * 4096 && f.r[2].len == 100);
        f.n = 0;
        assert(pf_runs(&f, v, 10, 4096, 10 * 4096, 2) == 0);
        assert(f.n == 2 && f.r[0].off == 4096 && f.r[0].len == 5 * 4096 && f.r[1].off == 9 * 4096);
        pf_file_free(&f);
    }
    /* adaptive widens the gap until the range count fits */
    {
        pf_file f = {0};
        unsigned char v[200];
        for (int i = 0; i < 200; i++) v[i] = (i % 20 == 0);
        assert(pf_runs_adaptive(&f, v, 200, 4096, 200 * 4096, 0, 1) == 0 && f.n == 10);
        assert(pf_runs_adaptive(&f, v, 200, 4096, 200 * 4096, 5, 1) == 0 && f.n <= 5);
        pf_file_free(&f);
    }
    /* limits */
    {
        pf_list l = {0};
        l.page = 4096;
        pf_file *a = pf_list_add(&l, "/data/app/x/base.apk");
        a->size = 1 << 20;
        a->rank = 2;
        pf_push(a, 0, 8192);
        pf_push(a, 65536, 4096 * 10);
        pf_file *b = pf_list_add(&l, "/data/app/x/lib/libil2cpp.so");
        b->size = 1 << 20;
        b->rank = 0;
        pf_push(b, 0, 4096 * 4);
        assert(pf_apply_limits(&l, 4096 * 6, 0) == 0);
        assert(l.n == 2 && !strcmp(l.f[0].path, "/data/app/x/lib/libil2cpp.so"));
        assert(pf_bytes(&l.f[0]) == 4096 * 4 && pf_bytes(&l.f[1]) == 4096 * 2);
        assert(l.f[1].n == 1 && l.f[1].r[0].off == 65536 && l.f[1].r[0].len == 4096 * 2); /* the longest range wins, cut to 2 pages */
        pf_list_free(&l);
    }
    /* parse: header, bad escape, ranges beyond size, truncation */
    {
        pf_list l;
        pf_pstat st;
        const char *m = "MODAVD-PREFETCH 1\npkg p\nrecorded 5\npage 4096\nF 8192 1 2 0 1 /a/b%20c\n0 4096\n"
                        "F 100 1 2 0 2 /bad%zz\n0 10\n10 10\nF 100 1 2 0 2 /ok\n0 10\n90 20\nEND 1 1 4096\n";
        assert(pf_parse(m, strlen(m), &l, &st) == 0);
        assert(l.n == 2 && !strcmp(l.f[0].path, "/a/b c") && st.bad_blocks == 1 && st.has_end);
        assert(l.f[1].n == 1 && st.bad_ranges == 1);
        pf_list_free(&l);
        assert(pf_parse("garbage\n", 8, &l, &st) == -1);
        assert(pf_parse("MODAVD-PREFETCH 2\n", 18, &l, &st) == -1 && st.version == 2);
    }
    /* check / throttle / canon / rank */
    {
        pf_file f = {0};
        f.size = 10;
        f.mtime_sec = 1;
        f.mtime_nsec = 2;
        assert(pf_check(&f, 0, 0, 0, 0) == PF_SKIP_MISSING);
        assert(pf_check(&f, 1, 11, 1, 2) == PF_SKIP_SIZE);
        assert(pf_check(&f, 1, 10, 1, 3) == PF_SKIP_MTIME);
        assert(pf_check(&f, 1, 10, 1, 2) == PF_OK);
        assert(pf_throttle_wait_ns(1000000, 0, 1000000) == 1000000000ull);
        assert(pf_throttle_wait_ns(1000000, 2000000000ull, 1000000) == 0);
        assert(pf_throttle_wait_ns(5, 0, 0) == 0);
        char o[200];
        assert(pf_canon("/sdcard/Android/obb/p/x.obb", o, sizeof o) == 0 && !strcmp(o, "/data/media/0/Android/obb/p/x.obb"));
        assert(pf_canon("/data/user/0/p/f", o, sizeof o) == 0 && !strcmp(o, "/data/data/p/f"));
        char u[200];
        assert(pf_to_fuse("/data/media/0/Android/data/p/f", u, sizeof u) == 0 &&
               !strcmp(u, "/mnt/user/0/emulated/0/Android/data/p/f"));
        assert(pf_to_fuse("/data/data/p", u, sizeof u) == -1);
        assert(pf_rank_for_path("/data/app/~~a/p-b/lib/x86_64/libx.so") == 0);
        assert(pf_rank_for_path("/data/app/~~a/p-b/oat/x86_64/base.vdex") == 1);
        assert(pf_rank_for_path("/data/app/~~a/p-b/base.apk") == 2);
        assert(pf_rank_for_path("/data/data/p/files/a") == 3);
        assert(pf_rank_for_path("/mnt/user/0/emulated/0/Android/data/p/files/a") == 4);
        assert(pf_rank_for_path("/data/media/0/Android/obb/p/a.obb") == 5);
    }
    puts("selftest ok");
}

int main(int argc, char **argv) {
    if (argc < 2) return 2;
    const char *c = argv[1];
    size_t n;
    if (!strcmp(c, "selftest")) {
        selftest();
    } else if (!strcmp(c, "runs") && argc == 6) {
        char *s = slurp(stdin, &n);
        size_t np = 0;
        unsigned char *v = (unsigned char *)malloc(n + 1);
        for (size_t i = 0; i < n; i++)
            if (s[i] == '0' || s[i] == '1') v[np++] = (unsigned char)(s[i] - '0');
        pf_file f = {0};
        if (pf_runs_adaptive(&f, v, np, strtoull(argv[4], 0, 10), strtoull(argv[5], 0, 10), strtoull(argv[3], 0, 10),
                             strtoull(argv[2], 0, 10)))
            return 1;
        for (size_t i = 0; i < f.n; i++) printf("%" PRIu64 " %" PRIu64 "\n", f.r[i].off, f.r[i].len);
    } else if ((!strcmp(c, "limits") && argc == 4) || !strcmp(c, "roundtrip") || (!strcmp(c, "cut") && argc == 3)) {
        char *s = slurp(stdin, &n);
        pf_list l;
        pf_pstat st;
        if (pf_parse(s, n, &l, &st)) {
            printf("PARSE-FAIL version %d\n", st.version);
            return 0;
        }
        if (!strcmp(c, "limits")) pf_apply_limits(&l, strtoull(argv[2], 0, 10), strtoull(argv[3], 0, 10));
        if (!strcmp(c, "cut")) pf_budget_cut(&l, strtoull(argv[2], 0, 10));
        printf("# bad_blocks %zu bad_ranges %zu has_end %d end_mismatch %d\n", st.bad_blocks, st.bad_ranges, st.has_end,
               st.end_mismatch);
        pf_write(&l, stdout);
    } else if (!strcmp(c, "canon") && argc == 3) {
        char o[PF_MAXPATH];
        printf("%s\n", pf_canon(argv[2], o, sizeof o) ? "ERR" : o);
    } else if (!strcmp(c, "rank") && argc == 3) {
        printf("%d\n", pf_rank_for_path(argv[2]));
    } else if (!strcmp(c, "esc") && argc == 3) {
        char o[PF_MAXPATH * 3], b[PF_MAXPATH];
        if (pf_esc(argv[2], o, sizeof o) || pf_unesc(o, b, sizeof b) || strcmp(b, argv[2])) return 1;
        printf("%s\n", o);
    } else if (!strcmp(c, "throttle") && argc == 5) {
        printf("%" PRIu64 "\n", pf_throttle_wait_ns(strtoull(argv[2], 0, 10), strtoull(argv[3], 0, 10), strtoull(argv[4], 0, 10)));
    } else {
        return 2;
    }
    return 0;
}
