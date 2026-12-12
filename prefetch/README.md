# 启动预读（modavd-prefetch）

**简体中文** | [English](README.en.md)

<!-- README.md 和 README.en.md 逐节对应：改了其中一份，请在同一个 PR 里把另一份也改了。 -->

冷开机后第一次启动游戏，比同一次开机里再启动一次慢：12-11 在明日方舟上量的是约 3.7 秒，其中约 2.2 秒在标题页出现之前，多读 200–300 MB（[ModAVD/ModAVD#509](https://github.com/ModAVD/ModAVD/issues/509)）。启动预读在开机后把游戏上一次启动读过的文件区间提前读进客体的页缓存。

**上机验证**：合并上机实测里程序在实例上跑通（回放默认的 `read` 方式 `--verify` 100 %，预读后冷开机到启动游戏前的读盘量由 109–181 MB 降到 50–80 MB）。录制的 A/B 单独收益还没单独量，上机怎么验见下面「上机验证」。

## 怎么接进来的

| 部分 | 在哪 | 做什么 |
| --- | --- | --- |
| 客体程序 `modavd-prefetch` | 本目录，NDK 编 | `record` / `replay` / `show`，见下 |
| 进包 | `tools\gate\stage-payload.ps1` | 和执行桥的三个文件一起放进 `sdk\emulator\resources\modavd\`，哈希固定在 `tools\gate\payload.SHA256SUMS.txt` |
| 推进实例、起守护 | ModAVDManager（`internal/emu/prefetch.go`、客体脚本 `modavd-prefetch.sh`） | 开机后按哈希推到 `/data/local/tmp/modavd-prefetch`；守护每次开机最多回放一份清单，游戏开着 2 分钟后没有清单就录一份；实例设置 `[guest] launch_prefetch`（`MODAVD_LAUNCH_PREFETCH`），默认开 |

自动预读由管理器选游戏、定读取上限。支持按启动目标预读的版本在 `start --launch` 指定应用时只用该应用的清单，没有可用清单就跳过。未指定应用时仍选最近玩过且有可用清单的游戏。小内存实例还会按开机时的内存压力减少或跳过预读。手动运行 `replay` 时仍以命令行参数为准。

和执行桥放在一起，是因为它也是用 NDK 编的客体程序，要和模拟器一起随包发、一起换；它不装进 system，管理器每次开机核对哈希，不同才推。

## 程序

```
modavd-prefetch record <包名> <清单文件> [选项]
modavd-prefetch replay <清单文件> [选项]
modavd-prefetch show   <清单文件>
```

都在客体里以 root 运行。

**record**（游戏跑过一阵、到过主页以后）：找游戏的文件：`/data/app/**/<包名>-*/`（APK、`lib/`、`oat/`）、`/data/data/<包名>`、`/data/media/0/Android/{data,obb}/<包名>`、`/data/dalvik-cache/*` 里名字带包名的，再加上游戏进程的 `/proc/<pid>/maps` 和打开的文件里路径含包名的。对每个文件只读共享 `mmap` 再 `mincore`，得到哪些页在页缓存里。`/data/media` 下的文件同时看 FUSE 视图 `/mnt/user/0/emulated/0/...`（游戏实际走的路径），清单里存 FUSE 路径。页连成区间，相隔不超过 16 页的一起读；一个文件区间太多就放宽间隙。

| 选项 | 默认 | 意思 |
| --- | --- | --- |
| `--max-total-mb` | 400 | 全部区间总量。超了先按文件的等级（`lib` 的 `.so` → oat / vdex / dex → APK → `/data/data` → `Android/data` → `obb`）、再按缓存占文件的比例排 |
| `--max-file-mb` | 256 | 单个文件上限 |
| `--max-ranges` | 4096 | 单个文件区间数上限 |
| `--gap-pages` | 16 | 起始合并间隙 |
| `--max-files` | 30000 | 最多看多少个候选文件 |
| `--max-map-mb` | 8192 | 更大的文件不看 |
| `--time-limit` | 60 | 秒，到时间就用已有的写清单 |
| `--no-fuse` `--no-proc` `--root <目录>` `--verbose` | | |

清单先写临时文件再改名，回放读不到半份。

**replay**：按清单顺序读。每个文件先核对：不在、大小变了、修改时间（含纳秒）变了就整个跳过。默认用 `pread` 读进缓冲区（`--method read`）。`readahead()` 和 `posix_fadvise()` 只是提示、不保证读进缓存：合并上机实测里默认的 `auto`（FUSE 路径 `pread`，其余 `readahead()`）读完 `--verify` 只有 49 %，全用 `read` 是 100 %，所以默认改成 `read`。`auto` 还能选。

读完按实际结果报：ead 方式按 pread 实际读到的字节记账，文件比清单短（读到文件尾）记一次短读。退出码 0 是计划的都读全了；4 是只读了一部分（到了 --deadline、被信号停下、读出错或短读）；5 是计划了却一个字节都没读到；3 是清单不能用。最后一行末尾写 complete / PARTIAL / NOTHING READ。

| 选项 | 默认 | 意思 |
| --- | --- | --- |
| `--threads` | 2 | 并发 |
| `--chunk-kb` | 4096 | 每次请求大小 |
| `--rate-mb-s` | 0（不限） | 限速 |
| `--max-mb` | 0（全部） | 最多读多少（按清单顺序截断） |
| `--keep-free-mb` | 0（关） | 只读进现在空着的内存：计划截到 MemFree 减这么多 |
| `--deadline` | 120 | 秒，到时间停 |
| `--method` | read | `read` / `auto` / `readahead` / `fadvise` |
| `--nice` `--ioprio` `--sched` | 10 / be7 / other | 优先级（virtio-blk 常用的调度器 none 上 ioprio 可能没效果，要压就用 `--rate-mb-s`） |
| `--verify` | 关 | 读完用 `mincore` 看这些区间有多少在缓存里 |
| `--dry-run` | 关 | 只核对文件，不读 |

最后打印一行汇总（读了多少文件、区间、MB，用时，跳过的数目），管理器的客体脚本靠它判断清单是不是过期了。

**清单格式**（文本，一行一条）：

```
MODAVD-PREFETCH 1
pkg <包名>
recorded <unix 秒>
page 4096
F <大小> <mtime 秒> <mtime 纳秒> <等级> <区间数> <转义后的路径>
<偏移> <长度>          （区间数行，字节，偏移升序）
...
END <文件数> <区间数> <总字节>
```

路径里 ≤0x20、0x7f 和 `%` 写成 `%XX`。魔数或版本不对整份拒绝；坏的块跳过，别的照用；没有 `END` 或数目对不上只打印警告。

## 编译和测试

```powershell
$env:ANDROID_NDK_ROOT = '<NDK r27c 的目录>'
pwsh -File prefetch\scripts\build-prefetch.ps1 [-OutDir <目录>] [-HostCc <gcc>]
pwsh -File prefetch\scripts\build-prefetch.ps1 -HostTests          # 只跑宿主测试，不要 NDK
```

- 先跑宿主测试：`tests\pfhost.c`（用宿主的 gcc 或 MinGW gcc 编）的内置断言；再跑 `tests\test_pfcore.py`：固定种子 400 组，`pfcore.h` 的 C 实现对一份独立写的 Python 实现，逐项比区间合并、上限裁剪、清单读写、回放截断、10 种损坏清单、路径归一、限速、转义。CI 在 Linux 上跑同一套。
- 再用 NDK 的 clang 编 x86_64、API 28：`-O2 -Wall -Wextra -Werror -fstack-protector-strong -D_FORTIFY_SOURCE=2`，再 `llvm-strip`。只依赖 bionic 的 `libc.so`、`libdl.so`。同一份源码在不同目录编出的字节相同。
- 产物默认在临时目录的 `modavd-prefetch\` 下，`tools\gate\stage-payload.ps1` 不给 `-Prefetch` 时就去那里找。重编过就跑一次 `stage-payload.ps1 -UpdateSums` 重新固定哈希。

## 上机验证

开着的实例上，先关掉管理器自己的守护（实例设置 `launch_prefetch = false` 再开机），用管理器里的客体脚本手动跑（`adb shell su 0 sh /data/local/tmp/modavd-prefetch.sh <命令>`）：

1. `record <包名> --verbose`（游戏刚玩过）：候选文件数、有缓存页的文件数、经 FUSE 视图读到的文件数、总 MB（明日方舟预计 250–450 MB，按 400 封顶）。有缓存页的文件数是 0 而游戏明明跑过，就是 `mincore` 在这个内核或这类文件上没用。
2. `replay <包名> --dry-run`：全部核对通过，跳过 0。
3. `drop-caches` 再 `replay <包名> --verify`：verify 应在 95 % 以上，`Cached` 的增量接近计划量（默认的 `read` 实测是 100 %）；再分别试 `--method auto` / `readahead` / `fadvise` 对照（`auto` 实测 49 %）。
4. 关机再开，`replay --dry-run` 应该没有跳过（应用目录名里的随机串重启不变）。
5. A/B：不预读和预读两组交替冷开机冷启动游戏，比标题页出现的时刻、到主页的时刻、读盘量和主缺页；再做一组开机后很快就开游戏的。判据：标题页早 1 秒以上、到主页早 1.5–2.5 秒；后半段（CPU 瓶颈）不该变；预读组不比对照组多换出。小内存（3 GB）实例也要做一遍。

## 已知的限制

- 只有 x86_64 客体（Windows 宿主）；arm64 客体要另编一份。
- `mincore` 看到的是「现在在缓存里」，不是「启动时读过」：录的是开机到录的那一刻游戏（和开机里别人）读过的，比启动头几秒多。管理器只在这次开机没回放过这个游戏时录。
- 不记读的先后顺序，顺序按等级启发。
- 收益上限是冷热启动差在标题页出现前的那约 2.2 秒；之后是 CPU 瓶颈，预读帮不上。宿主文件缓存也冷时没量过。

## 许可证

GNU Affero General Public License 第 3 版或更新版本（AGPL-3.0-or-later），全文见本目录的 [LICENSE](LICENSE)。Copyright 2026 qiyinxi。
