# 新引擎的第三方源码 / Third-party sources of the new engine

[简体中文](#简体中文) | [English](#english)

## 简体中文

新引擎用到的 FFmpeg、x264、GLib、7-Zip、SeaBIOS 和 iPXE 的源码，放在每个 [Release](https://github.com/ModAVD/ModAVD/releases) 的 `ModAVD-<版本>-sources.zip` 里。ZIP 里的 `SOURCES.txt` 写明每个文件是什么，`next-source-lock.json` 记着来源网址、大小和 SHA-256。后者就是本仓库的 [config/next-source-lock.json](config/next-source-lock.json)，下面叫登记表。

组织仓库里有相同文件的镜像：[ModAVDFFmpeg](https://github.com/ModAVD/ModAVDFFmpeg/releases)、[ModAVDx264](https://github.com/ModAVD/ModAVDx264/releases)、[ModAVD7Zip](https://github.com/ModAVD/ModAVD7Zip/releases)，SeaBIOS 和 iPXE 在 [ModAVDQemu](https://github.com/ModAVD/ModAVDQemu/releases)。

x264 用的是 AOSP 里的 Windows 预编译库。Google 没有记录它的源码修订号，这里提供同为 API 148 的 AOSP 快照，以及 AOSP 的补丁和构建脚本。

### 发版前准备

1. 按登记表 `assets` 里的网址下载每个文件。需要时可以用上面的镜像，内容相同。
2. 用登记表里的文件名存到 `<Baseline>/next-sources/`，`Baseline` 是[本机配置](../README.md#本机配置)里的源码基准目录。保存原始文件，不要解包或重新压缩。
3. 标着 `gitiles-base64` 的三个文件（`aosp-build-x264.sh`、`x264-snapshot-20170103-2245.tar.bz2`、`x264-snapshot-20170103-2245-patches.tar.xz`），网址返回的是 Base64 文本，解码后再保存。其中 `x264-snapshot-20170103-2245-patches.tar.xz` 的内容其实是未压缩的 tar，也原样保存，不要重打包。
4. 运行发版链。预检离线核对这些文件的大小和 SHA-256、引擎 ZIP 里的固件和键盘映射，以及构建清单 `thirdPartyInputs` 记录的依赖。有一项对不上就停。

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

## English

The sources of FFmpeg, x264, GLib, 7-Zip, SeaBIOS and iPXE as used by the new engine are in `ModAVD-<version>-sources.zip` of each [Release](https://github.com/ModAVD/ModAVD/releases). `SOURCES.txt` in that ZIP describes each file, and `next-source-lock.json` records the origin URLs, sizes and SHA-256 values. The latter is [config/next-source-lock.json](config/next-source-lock.json) in this repository, called the lock below.

The organization mirrors the same files: [ModAVDFFmpeg](https://github.com/ModAVD/ModAVDFFmpeg/releases), [ModAVDx264](https://github.com/ModAVD/ModAVDx264/releases) and [ModAVD7Zip](https://github.com/ModAVD/ModAVD7Zip/releases); SeaBIOS and iPXE are in [ModAVDQemu](https://github.com/ModAVD/ModAVDQemu/releases).

x264 is linked from the Windows prebuilt library in AOSP. Google did not record its source revision, so the AOSP snapshot with the same API version (148) is provided, together with AOSP's patch and build script.

### Before a release

1. Download every file from the URLs under `assets` in the lock. The mirrors above hold the same bytes and can be used instead.
2. Save them under their names in the lock to `<Baseline>/next-sources/`, where `Baseline` is the source baseline directory in the [local configuration](../README.en.md#local-configuration). Keep the original files; do not unpack or recompress them.
3. For the three files marked `gitiles-base64` (`aosp-build-x264.sh`, `x264-snapshot-20170103-2245.tar.bz2` and `x264-snapshot-20170103-2245-patches.tar.xz`), the URL returns Base64 text: decode it before saving. `x264-snapshot-20170103-2245-patches.tar.xz` is really an uncompressed tar; save it as it is and do not repack it.
4. Run the release chain. Preflight checks, offline, the sizes and SHA-256 values of these files, the firmware and keymaps in the engine ZIP, and the dependencies that the build manifest records under `thirdPartyInputs`. Any mismatch stops it.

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
