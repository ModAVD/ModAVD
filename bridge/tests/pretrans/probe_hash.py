# Copyright 2026 qiyinxi
# SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)
#
# FNV-1a 64 of translator byte ranges, addressed by ELF vaddr, for pt_probe.h.
#   python -I probe_hash.py <libndk_translation.so>... -- <vaddr>:<len> ...
# Prints one line per range with the hash in every file, and whether they agree.
import struct
import sys


def segments(data):
    phoff = struct.unpack_from('<Q', data, 32)[0]
    phnum = struct.unpack_from('<H', data, 56)[0]
    segs = []
    for i in range(phnum):
        t, f, off, va, pa, fsz, msz, al = struct.unpack_from('<IIQQQQQQ', data, phoff + i * 56)
        if t == 1:
            segs.append((va, off, fsz))
    return segs


def read(data, segs, vaddr, n):
    for va, off, fsz in segs:
        if va <= vaddr and vaddr + n <= va + fsz:
            return data[off + vaddr - va: off + vaddr - va + n]
    raise SystemExit('vaddr %x+%x not in a file-backed PT_LOAD' % (vaddr, n))


def fnv(b):
    h = 0xcbf29ce484222325
    for x in b:
        h ^= x
        h = (h * 0x100000001b3) & 0xffffffffffffffff
    return h


args = sys.argv[1:]
sep = args.index('--')
files, ranges = args[:sep], args[sep + 1:]
blobs = [open(f, 'rb').read() for f in files]
for r in ranges:
    va, n = (int(x, 16) for x in r.split(':'))
    hs = [fnv(read(b, segments(b), va, n)) for b in blobs]
    print('0x%x 0x%x 0x%016xull %s' % (va, n, hs[0], 'same' if len(set(hs)) == 1 else 'DIFFER ' + ' '.join('%016x' % h for h in hs)))
