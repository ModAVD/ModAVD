#!/usr/bin/env python3
# Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later.
"""Differential test: pfcore.h (through the pfhost test program) against an independent Python implementation.

PFHOST=<pfhost program> python -I tests/test_pfcore.py [N cases]
(scripts/build-prefetch.ps1 builds pfhost and runs this; on Linux: gcc -std=gnu11 -o pfhost tests/pfhost.c)
"""
import os
import random
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
EXE = os.environ.get('PFHOST') or os.path.join(HERE, '..', 'out', 'pfhost.exe' if os.name == 'nt' else 'pfhost')
PAGE = 4096


def run(args, stdin=''):
    r = subprocess.run([EXE, *map(str, args)], input=stdin.encode('utf-8'), capture_output=True)
    if r.returncode != 0:
        raise SystemExit(f'pfhost {args} -> {r.returncode}: {r.stderr!r}')
    return r.stdout.decode('utf-8')


# ---------------- reference implementation ----------------
def ref_runs(vec, gap, page, size):
    out = []
    a = b = None
    for i, v in enumerate(vec):
        if not v:
            continue
        if a is not None and i - b <= gap:
            b = i + 1
            continue
        if a is not None:
            out.append((a, b))
        a, b = i, i + 1
    if a is not None:
        out.append((a, b))
    res = []
    for a, b in out:
        off, end = a * page, min(b * page, size)
        if end > off:
            res.append((off, end - off))
    return res


def ref_adaptive(vec, gap_start, maxr, page, size):
    gap = gap_start or 16
    while True:
        r = ref_runs(vec, gap, page, size)
        if maxr == 0 or len(r) <= maxr or gap >= len(vec):
            return r
        gap *= 4


def ref_trim(ranges, budget, page):
    if sum(l for _, l in ranges) <= budget:
        return list(ranges)
    order = sorted(range(len(ranges)), key=lambda i: (-ranges[i][1], ranges[i][0]))
    nl = [0] * len(ranges)
    rem = budget
    for i in order:
        if rem <= 0:
            break
        l = ranges[i][1]
        if l <= rem:
            nl[i] = l
            rem -= l
        else:
            cut = rem // page * page
            if cut:
                nl[i] = cut
                rem -= cut
    return [(ranges[i][0], nl[i]) for i in range(len(ranges)) if nl[i]]


def ref_limits(files, total, per_file, page=PAGE):
    def key(f):
        b = sum(l for _, l in f['r'])
        dens = b / f['size'] if f['size'] else 0.0
        return (f['rank'], -dens, f['path'].encode())
    files = sorted(files, key=key)
    rem = total
    out = []
    for f in files:
        b = per_file
        if total and (b == 0 or rem < b):
            b = rem
        r = f['r']
        if per_file or total:
            r = ref_trim(r, b, page)
        got = sum(l for _, l in r)
        if total:
            rem -= got
        if got:
            out.append({**f, 'r': r})
    return out


def esc(p):
    return ''.join('%%%02X' % c if c <= 0x20 or c == 0x7f or c == 0x25 else chr(c) for c in p.encode('latin-1'))


def manifest(files, end=True, pkg='p'):
    s = f'MODAVD-PREFETCH 1\npkg {pkg}\nrecorded 100\npage 4096\n'
    for f in files:
        s += f"F {f['size']} {f['ms']} {f['mn']} {f['rank']} {len(f['r'])} {esc(f['path'])}\n"
        for o, l in f['r']:
            s += f'{o} {l}\n'
    if end:
        nr = sum(len(f['r']) for f in files)
        nb = sum(l for f in files for _, l in f['r'])
        s += f'END {len(files)} {nr} {nb}\n'
    return s


def parse_out(text):
    lines = text.splitlines()
    files = []
    cur = None
    for ln in lines:
        if ln.startswith('F '):
            p = ln.split(' ', 6)
            cur = {'size': int(p[1]), 'ms': int(p[2]), 'mn': int(p[3]), 'rank': int(p[4]), 'path': p[6], 'r': []}
            files.append(cur)
        elif ln and ln[0].isdigit():
            o, l = ln.split()
            cur['r'].append((int(o), int(l)))
    return files


def unesc(p):
    out = bytearray()
    i = 0
    b = p.encode('latin-1')
    while i < len(b):
        if b[i] == 0x25:
            out.append(int(b[i + 1:i + 3], 16))
            i += 3
        else:
            out.append(b[i])
            i += 1
    return out.decode('latin-1')


def rand_path(rnd, rank):
    base = {0: '/data/app/~~x/p-y/lib/x86_64/', 1: '/data/app/~~x/p-y/oat/x86_64/', 2: '/data/app/~~x/p-y/',
            3: '/data/data/p/files/', 4: '/mnt/user/0/emulated/0/Android/data/p/files/', 5: '/data/media/0/Android/obb/p/'}[rank]
    name = ''.join(rnd.choice('abc _%.-') for _ in range(rnd.randint(1, 8)))
    return base + name + str(rnd.randint(0, 10**6))


def rand_files(rnd):
    files = []
    seen = set()
    for _ in range(rnd.randint(0, 12)):
        rank = rnd.randint(0, 5)
        p = rand_path(rnd, rank)
        if p in seen:
            continue
        seen.add(p)
        npg = rnd.randint(1, 300)
        size = npg * PAGE - rnd.randint(0, PAGE - 1)
        vec = [1 if rnd.random() < rnd.choice([0.05, 0.3, 0.9]) else 0 for _ in range(npg)]
        r = ref_runs(vec, rnd.choice([0, 3, 16]), PAGE, size)
        if not r:
            r = [(0, min(PAGE, size))]
        files.append({'path': p, 'size': size, 'ms': rnd.randint(0, 10**9), 'mn': rnd.randint(0, 999999999), 'rank': rank, 'r': r})
    return files


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    rnd = random.Random(1211)
    bad = 0
    # 1. runs / adaptive
    for _ in range(n):
        npg = rnd.randint(1, 400)
        size = npg * PAGE - rnd.randint(0, PAGE - 1)
        dens = rnd.choice([0.0, 0.02, 0.2, 0.7, 1.0])
        vec = [1 if rnd.random() < dens else 0 for _ in range(npg)]
        gap = rnd.choice([0, 1, 2, 16])
        maxr = rnd.choice([0, 1, 3, 20])
        got = [tuple(map(int, l.split())) for l in run(['runs', gap, maxr, PAGE, size], ''.join(map(str, vec))).splitlines()]
        want = ref_adaptive(vec, gap, maxr, PAGE, size)
        if got != want:
            bad += 1
            print('runs mismatch', vec, gap, maxr, got, want)
    # 2. limits + manifest roundtrip
    for _ in range(n):
        files = rand_files(rnd)
        total = rnd.choice([0, PAGE * 10, PAGE * 100, PAGE * 5000])
        pfile = rnd.choice([0, PAGE * 2, PAGE * 50])
        out = parse_out(run(['limits', total, pfile], manifest(files)))
        want = ref_limits(files, total, pfile)
        got = [{**f, 'path': unesc(f['path'])} for f in out]
        want = [{**f, 'path': f['path']} for f in want]
        if got != want:
            bad += 1
            print('limits mismatch', total, pfile)
            for g, w in zip(got, want):
                if g != w:
                    print(' got ', g, '\n want', w)
                    break
            print(len(got), len(want))
        tot = sum(l for f in got for _, l in f['r'])
        if total and tot > total:
            bad += 1
            print('limit exceeded', tot, total)
        if pfile and any(sum(l for _, l in f['r']) > pfile for f in got):
            bad += 1
            print('per-file limit exceeded')
        rt = run(['roundtrip'], manifest(files))
        if parse_out(rt) != [{**f, 'path': esc(f['path'])} for f in files]:
            bad += 1
            print('roundtrip mismatch')
    # 3. cut (replay budget) against reference
    for _ in range(n // 3):
        files = rand_files(rnd)
        cap = rnd.choice([0, PAGE, PAGE * 7, PAGE * 400])
        out = parse_out(run(['cut', cap], manifest(files)))
        rem = cap
        want = []
        for f in files:
            r = []
            for o, l in f['r']:
                if rem <= 0:
                    break
                if l > rem:
                    c = rem // PAGE * PAGE
                    if c == 0:
                        break
                    r.append((o, c))
                    rem -= c
                    break
                r.append((o, l))
                rem -= l
            if r:
                want.append({**f, 'r': r, 'path': esc(f['path'])})
        if out != want:
            bad += 1
            print('cut mismatch', cap)
    # 4. damaged manifests: never crash, keep what is whole
    files = [{'path': '/a/b', 'size': 8192, 'ms': 1, 'mn': 2, 'rank': 0, 'r': [(0, 4096), (4096, 4096)]},
             {'path': '/c d', 'size': 4096, 'ms': 1, 'mn': 2, 'rank': 1, 'r': [(0, 4096)]}]
    good = manifest(files)
    cases = {
        'cut off in the second block': (good[:good.index('F 4096')] + 'F 4096 1 2 1 1 /c%20', 1, False),
        'no END': (good[:good.index('END')], 2, False),
        'CRLF': (good.replace('\n', '\r\n'), 2, True),
        'range past the size': (good.replace('4096 4096\nF', '4096 9999\nF'), 2, True),  # first file keeps its first range
        'negative / junk numbers': (good.replace('F 8192 1 2 0 2', 'F x 1 2 0 2'), 1, True),
        'wrong magic': ('NOPE 1\n' + good, None, False),
        'other version': (good.replace('PREFETCH 1', 'PREFETCH 9'), None, False),
        'relative path': (good.replace('/a/b', 'a/b'), 1, True),
        'dotdot': (good.replace('/a/b', '/a/../b'), 1, True),
        'empty': ('', None, False),
    }
    for name, (text, nfiles, _) in cases.items():
        out = run(['roundtrip'], text)
        if nfiles is None:
            ok = out.startswith('PARSE-FAIL')
        else:
            ok = (not out.startswith('PARSE-FAIL')) and len(parse_out(out)) == nfiles
        if not ok:
            bad += 1
            print('damaged case failed:', name, repr(out[:200]))
    # 5. small functions
    for p, want in [('/sdcard/Android/obb/p/x', '/data/media/0/Android/obb/p/x'),
                    ('/storage/emulated/0/Android/data/p/f', '/data/media/0/Android/data/p/f'),
                    ('/mnt/user/0/emulated/0/a', '/data/media/0/a'), ('/data/user/0/p/f', '/data/data/p/f'),
                    ('/data/app/x', '/data/app/x'), ('/data/media/0/a', '/data/media/0/a')]:
        if run(['canon', p]).strip() != want:
            bad += 1
            print('canon', p)
    for b, e, rate, want in [(1000000, 0, 1000000, 1000000000), (1000000, 10**9, 1000000, 0), (3000000, 10**9, 1000000, 2 * 10**9), (5, 0, 0, 0)]:
        if int(run(['throttle', b, e, rate])) != want:
            bad += 1
            print('throttle', b, e, rate)
    if run(['esc', '/a b%c']).strip() != '/a%20b%25c':
        bad += 1
        print('esc')
    run(['selftest'])
    print('FAILED' if bad else 'OK', bad, 'mismatches')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
