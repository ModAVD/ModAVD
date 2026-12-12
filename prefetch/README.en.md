# Launch prefetch (modavd-prefetch)

[简体中文](README.md) | **English**

<!-- README.md and README.en.md match section by section: if you change one, change the other in the same PR. -->

The first start of a game after a cold boot is slower than a second start in the same boot: measured on Arknights on 12-11, about 3.7 seconds, about 2.2 seconds of it before the title page shows, with 200–300 MB more read from the disk ([ModAVD/ModAVD#509](https://github.com/ModAVD/ModAVD/issues/509)). The launch prefetch reads the file ranges the game read at its last start into the guest's page cache ahead of time, after a boot.

**Verified on an instance** in the combined on-instance run: the program works there (replay with the default `read` method gets 100 % on `--verify`, and the disk read from a cold boot until before the game starts dropped from 109–181 MB to 50–80 MB). The benefit of prefetch alone was not measured separately. How to verify it: see "Verifying on an instance" below.

## How it is wired in

| Part | Where | What it does |
| --- | --- | --- |
| Guest program `modavd-prefetch` | this folder, built with the NDK | `record` / `replay` / `show`, see below |
| Into the package | `tools\gate\stage-payload.ps1` | put into `sdk\emulator\resources\modavd\` together with the execution bridge's three files; its hash is pinned in `tools\gate\payload.SHA256SUMS.txt` |
| Into the instance, the daemon | ModAVDManager (`internal/emu/prefetch.go`, guest script `modavd-prefetch.sh`) | after a boot it is pushed to `/data/local/tmp/modavd-prefetch` when the hash differs; the daemon replays at most one manifest per boot and records one for a game that has run for 2 minutes without one; instance setting `[guest] launch_prefetch` (`MODAVD_LAUNCH_PREFETCH`), on by default |

The manager selects the game and sets the read limit for automatic prefetch. Versions with launch target support use only the app specified by `start --launch` and skip prefetch if it has no usable manifest. With no target, the manager selects the most recently played game with a usable manifest. On small instances, memory pressure at boot can reduce or prevent prefetch. Manual `replay` still uses the options you pass.

It sits with the execution bridge because it is also a guest program built with the NDK that has to ship and be replaced together with the emulator; it is not installed into system: the manager checks its hash at every boot and pushes it only when it differs.

## The program

```
modavd-prefetch record <package> <manifest> [options]
modavd-prefetch replay <manifest> [options]
modavd-prefetch show   <manifest>
```

All run as root in the guest.

**record** (once the game has run for a while and reached its home page): finds the game's files: `/data/app/**/<package>-*/` (APK, `lib/`, `oat/`), `/data/data/<package>`, `/data/media/0/Android/{data,obb}/<package>`, the files in `/data/dalvik-cache/*` whose name has the package in it, plus what the game's processes map (`/proc/<pid>/maps`) or have open with the package in the path. Each file is mapped read-only shared and asked with `mincore` which pages are in the page cache. Files under `/data/media` are also looked at through the FUSE view `/mnt/user/0/emulated/0/...` (the path the game actually uses), and the manifest keeps the FUSE path. Pages are joined into ranges, closing gaps of up to 16 pages; a file with too many ranges gets wider gaps.

| Option | Default | Meaning |
| --- | --- | --- |
| `--max-total-mb` | 400 | all ranges together. Above it, files are ordered by rank (`.so` in `lib` → oat / vdex / dex → APK → `/data/data` → `Android/data` → `obb`), then by how much of the file is cached |
| `--max-file-mb` | 256 | per file |
| `--max-ranges` | 4096 | ranges per file |
| `--gap-pages` | 16 | gap closed to begin with |
| `--max-files` | 30000 | candidate files looked at |
| `--max-map-mb` | 8192 | larger files are skipped |
| `--time-limit` | 60 | seconds; then the manifest is written with what there is |
| `--no-fuse` `--no-proc` `--root <dir>` `--verbose` | | |

The manifest is written to a temporary file and renamed, so a replay never reads half of one.

**replay**: reads the ranges in manifest order. Each file is checked first: one that is gone or whose size or modification time (with nanoseconds) changed is skipped as a whole. By default everything is read with `pread` into a buffer (`--method read`). `readahead()` and `posix_fadvise()` are only hints and do not guarantee the data ends up in the cache: in the combined on-instance run the former default, `auto` (`pread` for FUSE paths, `readahead()` for the rest), got only 49 % on `--verify`, while `read` for everything got 100 %, so the default is now `read`. `auto` can still be chosen.

The result is reported as it happened: with ead the byte count is what pread returned, and a file shorter than its ranges (end of file reached) counts as a short read. Exit status 0 means everything planned was read in full; 4 a partial replay (--deadline reached, stopped by a signal, a read error or a short read); 5 nothing read although something was planned; 3 an unusable manifest. The last line ends with complete / PARTIAL / NOTHING READ.

| Option | Default | Meaning |
| --- | --- | --- |
| `--threads` | 2 | concurrency |
| `--chunk-kb` | 4096 | size of one request |
| `--rate-mb-s` | 0 (no limit) | rate limit |
| `--max-mb` | 0 (all) | read at most this much (cut in manifest order) |
| `--keep-free-mb` | 0 (off) | only read into memory that is free now: the plan is cut to MemFree minus this |
| `--deadline` | 120 | seconds; then it stops |
| `--method` | read | `read` / `auto` / `readahead` / `fadvise` |
| `--nice` `--ioprio` `--sched` | 10 / be7 / other | priorities (ioprio may have no effect with the none scheduler virtio-blk usually has; use `--rate-mb-s` to hold it back) |
| `--verify` | off | after reading, ask `mincore` how much of those ranges is cached |
| `--dry-run` | off | check the files only, read nothing |

It ends with one summary line (files, ranges and MB read, time, how many were skipped), from which the manager's guest script tells whether the manifest is out of date.

**Manifest format** (text, one record per line):

```
MODAVD-PREFETCH 1
pkg <package>
recorded <unix seconds>
page 4096
F <size> <mtime s> <mtime ns> <rank> <ranges> <escaped path>
<offset> <length>       (one line per range, bytes, ascending offset)
...
END <files> <ranges> <total bytes>
```

Bytes ≤0x20, 0x7f and `%` in a path are written as `%XX`. A wrong magic or version rejects the whole file; a broken block is skipped and the rest used; a missing `END` or wrong counts only print a warning.

## Building and testing

```powershell
$env:ANDROID_NDK_ROOT = '<NDK r27c directory>'
pwsh -File prefetch\scripts\build-prefetch.ps1 [-OutDir <directory>] [-HostCc <gcc>]
pwsh -File prefetch\scripts\build-prefetch.ps1 -HostTests          # host tests only, no NDK
```

- The host tests run first: the built-in asserts of `tests\pfhost.c` (built with the host's gcc or MinGW gcc), then `tests\test_pfcore.py`: 400 fixed-seed cases, the C implementation in `pfcore.h` against an independently written Python one, comparing range merging, limits, manifest reading and writing, the replay cut, 10 kinds of damaged manifest, path normalisation, the rate limit and escaping. CI runs the same on Linux.
- Then NDK clang builds it for x86_64, API 28: `-O2 -Wall -Wextra -Werror -fstack-protector-strong -D_FORTIFY_SOURCE=2`, then `llvm-strip`. It needs only bionic's `libc.so` and `libdl.so`. The same source built in different folders gives the same bytes.
- The output goes to `modavd-prefetch\` in the temporary folder by default, where `tools\gate\stage-payload.ps1` looks when `-Prefetch` is not given. After a rebuild, run `stage-payload.ps1 -UpdateSums` once to pin the hash again.

## Verifying on an instance

On a running instance, turn the manager's own daemon off first (instance setting `launch_prefetch = false`, then boot), and run the manager's guest script by hand (`adb shell su 0 sh /data/local/tmp/modavd-prefetch.sh <command>`):

1. `record <package> --verbose` (right after playing): candidate files, files with cached pages, files read through the FUSE view, total MB (Arknights is expected at 250–450 MB, capped at 400). No files with cached pages although the game has run means `mincore` does not work on this kernel or this kind of file.
2. `replay <package> --dry-run`: every file passes, 0 skipped.
3. `drop-caches`, then `replay <package> --verify`: verify should be above 95 %, and `Cached` should grow by about the planned amount (the default `read` measured 100 %); then compare `--method auto` / `readahead` / `fadvise` (`auto` measured 49 %).
4. Shut down and boot again: `replay --dry-run` should skip nothing (the random parts of the app folder names stay the same across reboots).
5. A/B: cold boots alternating without and with the prefetch, then a cold start of the game; compare when the title page shows, when the home page is reached, the disk reads and the major faults; then a set that starts the game right after the boot. Criteria: the title page at least 1 s earlier, the home page 1.5–2.5 s earlier; the later part (CPU-bound) unchanged; no more swapped out than without. Repeat on a small (3 GB) instance.

## Known limits

- x86_64 guests only (Windows hosts); arm64 guests need a build of their own.
- `mincore` sees what is in the cache now, not what the start read: a recording holds what the game (and anything else in the boot) read up to that moment, more than the first seconds of the start. The manager records only in a boot that did not replay that game.
- The order of the reads is not recorded; it follows the ranks.
- The gain is at most the cold-warm difference before the title page, about 2.2 s; after that the start is CPU-bound and a prefetch cannot help. A cold host file cache has not been measured.

## License

GNU Affero General Public License, version 3 or later (AGPL-3.0-or-later); the full text is in [LICENSE](LICENSE) in this folder. Copyright 2026 qiyinxi.
