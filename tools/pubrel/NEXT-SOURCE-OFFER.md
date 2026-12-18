# Next source offer / Next 源码登记

## Windows Next 第三方对应源码登记

同时适用双引擎和 Next-only 整包，不改变 Classic-only 发版。使用
[config/next-source-lock.json](config/next-source-lock.json) 所列官方地址，
按表中的文件名把官方原始字节存到 `<Baseline>/next-sources/`；不要解包或重新压缩。
发版工具离线核 SHA-256、大小及 7-Zip Bazel 原件/补丁/覆盖的 SRI，按候选
引擎 ZIP 哈希关联已审查的源码，并在来源阶段核整套 QEMU 固件/键表。最终
`SOURCES.txt`、源码锁和源码附件一起进入源码包；重新组包也会核暂存副本，
不会自动联网下载或找到“差不多”的旧版本。

**当前 Next 发版会停在 x264 0.148。** AOSP Windows Bazel 输入只提供预编译
`libx264.lib`、头和包装，不能证明对应的 x264 源提交/补丁/实际编译配置。
标记为已闭合前，需要核到这些材料及对应库哈希，或者换成能从同一份钉住的
源和配置重建的库，再按实际构建登记新的 Next ZIP。新的 build/firmware
需要重新核锁；不得用旧 Classic ROM 或任意 0.148 源当作对应素材。

## Corresponding third-party sources for Windows Next

Both dual-engine and Next-only releases use the same registration; the
Classic-only release path is unchanged. Download the unchanged files from the
official URLs in [config/next-source-lock.json](config/next-source-lock.json)
into `<Baseline>/next-sources/` using the filenames in the lock. Do not unpack
or repack them. The release tool verifies sizes, SHA-256 and the 7-Zip Bazel
download/patch/overlay SRI offline. It binds the source offer to the reviewed
engine ZIP digest and checks the exact shipped firmware/keymap set. The source
bundle includes the lock, `SOURCES.txt`, and the validated attachments. The
bundle step checks the staged copies again; the tool never downloads sources.

**The current Next release gate stops at x264 0.148.** The Windows AOSP Bazel
input pins a prebuilt `libx264.lib`, headers and a build wrapper, not the
corresponding x264 source commit, patches or compilation recipe. Either verify
those exact materials against the library or rebuild a replacement from a
reviewed source/configuration pin and register the resulting engine ZIP. New
engine builds and firmware require updated provenance. Neither a Classic ROM
nor an arbitrary x264 0.148 snapshot can stand in for the corresponding source.
