# 已收录的补丁 / Patches taken in

ModAVD 对模拟器源码的改动，都是 `git format-patch` 的原样输出。

| 目录 | 是什么 |
|---|---|
| [`engine/`](engine/) | 引擎：goldfish 启动器、QEMU、gfxstream、libslirp |
| [`window/`](window/) | 窗口程序 fishtank，每个窗口版本一个目录 |
| `qemu/`、`gfxstream/`、`crashpad/` | 经典引擎，停在 0.53.0。编窗口程序时还要用 `gfxstream/` 和 `crashpad/` |

- PR 已经合并、还没收录的在 [`incoming/`](../incoming/README.md)，同样分 `engine/` 和 `window/`。
- 目前收录的只有 Windows 包用的补丁。Linux 和 macOS 用 Google 官方的引擎，不打补丁；Linux 的窗口补丁在 [`incoming/window/linux-next-fishtank/`](../incoming/window/linux-next-fishtank/)，打在 `qemu/0.53.0` 之上；macOS 的窗口是单独的程序，源码在 [`ports/macos/next-display/`](../ports/macos/next-display/)。
- 每组的 AOSP 基准、补丁数、许可证和主要改动见 [BASE.md](BASE.md)，单个补丁做了什么看补丁文件开头的说明，机器读的登记在 [series.json](series.json)。
- 这里由维护者收录，新补丁提到 `incoming/`。

---

ModAVD's changes to the emulator source, each the unchanged output of `git format-patch`.

| Directory | What it is |
|---|---|
| [`engine/`](engine/) | The engine: the goldfish launcher, QEMU, gfxstream, libslirp |
| [`window/`](window/) | The window program, fishtank, with one directory per window version |
| `qemu/`, `gfxstream/`, `crashpad/` | The Classic engine, frozen at 0.53.0. The window program is still built with `gfxstream/` and `crashpad/` |

- Patches whose PR is merged but which are not taken in yet are in [`incoming/`](../incoming/README.md), split into `engine/` and `window/` in the same way.
- Only patches used by the Windows package are taken in so far. Linux and macOS use Google's own engine without patches. The Linux window patches are in [`incoming/window/linux-next-fishtank/`](../incoming/window/linux-next-fishtank/) and apply on top of `qemu/0.53.0`. The macOS window is a separate program with its source in [`ports/macos/next-display/`](../ports/macos/next-display/).
- [BASE.md](BASE.md) (in Chinese) has the AOSP base, the number of patches, the license and the main changes of each group. What a single patch does is at the top of its file. [series.json](series.json) is the machine-readable register.
- The maintainer takes patches in. New ones go to `incoming/`.
