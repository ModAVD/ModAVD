# 新引擎的第三方源码 / Third-party sources of the new engine

[简体中文](#简体中文) | [English](#english)

## 简体中文

新引擎用到的 FFmpeg、x264、GLib、7-Zip、SeaBIOS、iPXE 和 netsim 的源码，放在每个 [Release](https://github.com/ModAVD/ModAVD/releases) 的 `ModAVD-<版本>-sources.zip` 里。ZIP 里的 `SOURCES.txt` 写明每个文件是什么，`next-source-lock.json` 记着来源网址、大小和 SHA-256。后者就是本仓库的 [config/next-source-lock.json](config/next-source-lock.json)，下面叫登记表。

组织仓库里有相同文件的镜像：[ModAVDFFmpeg](https://github.com/ModAVD/ModAVDFFmpeg/releases)、[ModAVDx264](https://github.com/ModAVD/ModAVDx264/releases)、[ModAVD7Zip](https://github.com/ModAVD/ModAVD7Zip/releases)，SeaBIOS 和 iPXE 在 [ModAVDQemu](https://github.com/ModAVD/ModAVDQemu/releases)。

x264 用的是 AOSP 里的 Windows 预编译库。Google 没有记录它的源码修订号，这里提供同为 API 148 的 AOSP 快照，以及 AOSP 的补丁和构建脚本。

`netsimd.exe` 和 `netsim.exe` 也是 AOSP 里的预编译文件，没有记源码提交。`netsimd.exe` 的版本号 1.0.34+17018400 和日志位置，只对得上 [platform/tools/netsim](https://android.googlesource.com/platform/tools/netsim) 的 `emu-main-dev` 分支上的提交 `a8d57243d843`；`netsim.exe` 是[同一次更新](https://android.googlesource.com/platform/prebuilts/android-emulator-build/common/+/2ab013f91213b9c18462a5ffa87c226428facbf8)放进来的。这里提供的就是这个提交，从 0.59.0 之后的版本开始带。`netsimd.exe` 静态链接的 GLib 也在源码包里。

### 发版前准备

1. 按登记表 `assets` 里的网址下载每个文件。需要时可以用上面的镜像，内容相同。
2. 用登记表里的文件名存到 `<Baseline>/next-sources/`，`Baseline` 是[本机配置](../README.md#本机配置)里的源码基准目录。保存原始文件，不要解包或重新压缩。
3. 标着 `gitiles-base64` 的三个文件（`aosp-build-x264.sh`、`x264-snapshot-20170103-2245.tar.bz2`、`x264-snapshot-20170103-2245-patches.tar.xz`），网址返回的是 Base64 文本，解码后再保存。其中 `x264-snapshot-20170103-2245-patches.tar.xz` 的内容其实是未压缩的 tar，也原样保存，不要重打包。
4. 标着 `git-archive` 的 `tools-netsim-a8d57243d843.tar` 不是下载来的，用 Git 从登记的提交生成，在哪台电脑上做字节都一样。`<Baseline>` 要写绝对路径：

   ```powershell
   git init netsim-src
   git -C netsim-src fetch --depth=1 https://android.googlesource.com/platform/tools/netsim a8d57243d8435528e7fa48a3ddab4f7b4e843db4
   git -C netsim-src -c core.autocrlf=false -c core.eol=lf -c core.attributesFile= -c tar.umask=0002 archive --format=tar --prefix=tools-netsim-a8d57243d843/ --output=<Baseline>/next-sources/tools-netsim-a8d57243d843.tar FETCH_HEAD
   ```

5. 运行发版链。预检离线核对这些文件的大小和 SHA-256、引擎 ZIP 里的固件和键盘映射，以及构建清单 `thirdPartyInputs` 记录的依赖。有一项对不上就停。

GLib 的两个文件取自 0.53.0 的源码包（发版参数 `-NextSharedSources`），不用放进 `next-sources/`。

### 依赖变了怎么改登记表

只重编引擎、依赖没变时，不用改登记表。

| 什么变了 | 改哪些字段 |
| --- | --- |
| FFmpeg、x264、GLib 或 7-Zip | `components` 里那一项，`assets` 里对应文件的网址、大小和 SHA-256，`reviewed_build_inputs` 里那一项（和构建清单的 `thirdPartyInputs` 一致） |
| 固件或键盘映射 | `firmware` 里逐个文件的大小和 SHA-256，`components.firmware` 的源码提交，`assets` 里的源码归档 |
| goldfish 的上游基准提交 | `aosp_source_bases` 里登记新基准 |
| 上面各项的许可证文本 | `notice_licenses` 和 `config/next-notice-licenses/` |

先核对实际选中的源码、补丁和许可证，再填新值。

### 引擎里多了库或程序

AOSP 的构建只把声明了许可证的模块写进引擎的 `notice.md`。其余的库和预编译文件登记在 [config/next-engine-libraries.json](config/next-engine-libraries.json)，许可证原文放在 `config/next-engine-licenses/`，打包时接到 `notice.md` 末尾。

给这个版本新编的引擎，预检会核对三样：每个 exe、dll 都登记过；构建清单 `linkedLibraries` 里每个程序链接的库都有声明；预编译文件还是写声明时的那一份。对不上就停下并列出名字，照名字改 `next-engine-libraries.json`：

| 是什么 | 改哪里 |
| --- | --- |
| `notice.md` 里有的库 | `covered`：Bazel 仓库名对应 `notice.md` 里的标题。先核对那一节写的确实是这个仓库的许可证 |
| `notice.md` 里没有的库、预编译文件 | `libraries` 加一项，许可证原文逐字节复制到 `config/next-engine-licenses/<仓库名>/`，`texts` 填 SHA-256；预编译文件再把自己的 SHA-256 填进 `prebuilt` |
| `libraries` 里已经有、又链接进别的程序的库 | 在那一项的 `files` 里加上这个程序 |
| `notice.md` 里不再有、引擎还在用的库 | 从 `covered` 移到 `libraries` |
| 换了版本的预编译文件 | 核对那一项的许可证、说明和原文，再更新 `prebuilt` 里的 SHA-256。netsim 还要在 `next-source-lock.json` 里换成对应的源码提交 |
| 新的、从源码编的程序 | `built`，并在 `build-next.ps1` 的 `$LinkedPrograms` 里加一行：Bazel 目标（不带 `@仓库//`）对应引擎里的路径 |
| 编译工具链、系统库 | `toolchain` |

只有头文件的库，以及某个库里许可证不同的个别文件，不在链接命令里，预检查不出来。补丁或新基准带进这类代码时，自己在 `libraries` 里加一项。

沿用旧引擎的版本也按当前这份 `next-engine-libraries.json` 写声明，预检不再核对。所以 `libraries`、`covered` 和 `prebuilt` 的改动，要和带新编引擎的那一版一起进。

## English

The sources of FFmpeg, x264, GLib, 7-Zip, SeaBIOS, iPXE and netsim as used by the new engine are in `ModAVD-<version>-sources.zip` of each [Release](https://github.com/ModAVD/ModAVD/releases). `SOURCES.txt` in that ZIP describes each file, and `next-source-lock.json` records the origin URLs, sizes and SHA-256 values. The latter is [config/next-source-lock.json](config/next-source-lock.json) in this repository, called the lock below.

The organization mirrors the same files: [ModAVDFFmpeg](https://github.com/ModAVD/ModAVDFFmpeg/releases), [ModAVDx264](https://github.com/ModAVD/ModAVDx264/releases) and [ModAVD7Zip](https://github.com/ModAVD/ModAVD7Zip/releases); SeaBIOS and iPXE are in [ModAVDQemu](https://github.com/ModAVD/ModAVDQemu/releases).

x264 is linked from the Windows prebuilt library in AOSP. Google did not record its source revision, so the AOSP snapshot with the same API version (148) is provided, together with AOSP's patch and build script.

`netsimd.exe` and `netsim.exe` are AOSP prebuilts without a recorded source commit, too. The version 1.0.34+17018400 and the log positions of `netsimd.exe` only fit commit `a8d57243d843` on the `emu-main-dev` branch of [platform/tools/netsim](https://android.googlesource.com/platform/tools/netsim); `netsim.exe` was added in [the same update](https://android.googlesource.com/platform/prebuilts/android-emulator-build/common/+/2ab013f91213b9c18462a5ffa87c226428facbf8). That commit is provided here, in releases after 0.59.0. The GLib linked statically into `netsimd.exe` is in the sources ZIP as well.

### Before a release

1. Download every file from the URLs under `assets` in the lock. The mirrors above hold the same bytes and can be used instead.
2. Save them under their names in the lock to `<Baseline>/next-sources/`, where `Baseline` is the source baseline directory in the [local configuration](../README.en.md#local-configuration). Keep the original files; do not unpack or recompress them.
3. For the three files marked `gitiles-base64` (`aosp-build-x264.sh`, `x264-snapshot-20170103-2245.tar.bz2` and `x264-snapshot-20170103-2245-patches.tar.xz`), the URL returns Base64 text: decode it before saving. `x264-snapshot-20170103-2245-patches.tar.xz` is really an uncompressed tar; save it as it is and do not repack it.
4. `tools-netsim-a8d57243d843.tar`, marked `git-archive`, is not a download. Make it with Git from the registered commit; the bytes are the same on every computer. Write `<Baseline>` as an absolute path:

   ```powershell
   git init netsim-src
   git -C netsim-src fetch --depth=1 https://android.googlesource.com/platform/tools/netsim a8d57243d8435528e7fa48a3ddab4f7b4e843db4
   git -C netsim-src -c core.autocrlf=false -c core.eol=lf -c core.attributesFile= -c tar.umask=0002 archive --format=tar --prefix=tools-netsim-a8d57243d843/ --output=<Baseline>/next-sources/tools-netsim-a8d57243d843.tar FETCH_HEAD
   ```

5. Run the release chain. Preflight checks, offline, the sizes and SHA-256 values of these files, the firmware and keymaps in the engine ZIP, and the dependencies that the build manifest records under `thirdPartyInputs`. Any mismatch stops it.

The two GLib files come from the 0.53.0 sources ZIP (release parameter `-NextSharedSources`) and do not go into `next-sources/`.

### Updating the lock when a dependency changes

A rebuild of the engine with the same dependencies needs no change to the lock.

| What changed | Fields to update |
| --- | --- |
| FFmpeg, x264, GLib or 7-Zip | Its entry under `components`, the URL, size and SHA-256 of its files under `assets`, and its entry under `reviewed_build_inputs` (the same values as `thirdPartyInputs` in the build manifest) |
| Firmware or keymaps | The size and SHA-256 of each file under `firmware`, the source commits under `components.firmware`, and the source archives under `assets` |
| The upstream base commit of goldfish | Register the new base under `aosp_source_bases` |
| The license text of any of these | `notice_licenses` and `config/next-notice-licenses/` |

Check the source, patches and licenses that were actually selected before entering new values.

### When the engine gains a library or a program

The AOSP build writes only modules that declare a license into the engine's `notice.md`. The other libraries and the prebuilt files are registered in [config/next-engine-libraries.json](config/next-engine-libraries.json), with the original license texts in `config/next-engine-licenses/`. Packaging appends them to `notice.md`.

For an engine built for the release, preflight checks three things: every exe and dll is registered; every library that a program links, as `linkedLibraries` in the build manifest records it, has a notice; and the prebuilt files are the ones their notices were written for. Otherwise it stops and names the item. Update `next-engine-libraries.json` for each name:

| What it is | What to change |
| --- | --- |
| A library that `notice.md` has | `covered`: the Bazel repository name and the heading in `notice.md`. First check that the section really gives the license of that repository |
| A library that `notice.md` does not have, or a prebuilt file | An entry in `libraries`, the original license text copied byte for byte to `config/next-engine-licenses/<repository>/`, and its SHA-256 under `texts`; for a prebuilt file also its own SHA-256 under `prebuilt` |
| A library that `libraries` has, now also linked into another program | Add the program to `files` of that entry |
| A library that the engine still uses but `notice.md` no longer has | Move it from `covered` to `libraries` |
| A prebuilt file in another version | Check the license, note and texts of its entry, then update its SHA-256 under `prebuilt`. For netsim also register the matching source commit in `next-source-lock.json` |
| A new program built from source | `built`, and a line in `$LinkedPrograms` of `build-next.ps1`: its Bazel target without `@repository//`, and its path in the engine |
| The compiler toolchain or system libraries | `toolchain` |

Header-only libraries, and files under another license inside a library, are on no link command, so preflight cannot find them. When a patch or a new base brings in such code, add an entry in `libraries` yourself.

A release that reuses an older engine also gets its notices from the current `next-engine-libraries.json`, and preflight does not check them. So merge changes to `libraries`, `covered` and `prebuilt` with the release that ships the rebuilt engine.
