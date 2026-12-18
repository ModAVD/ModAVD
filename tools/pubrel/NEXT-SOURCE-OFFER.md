# Next source offer / Next 源码登记

## Windows Next 第三方对应源码登记

同时适用双引擎和 Next-only 整包，不改变 Classic-only 发版。使用
[config/next-source-lock.json](config/next-source-lock.json) 所列官方地址，
按表中的文件名把官方原始字节存到 `<Baseline>/next-sources/`；不要解包或重新压缩。
发版工具离线核 SHA-256、大小及 7-Zip Bazel 原件/补丁/覆盖的 SRI，按候选
引擎 ZIP 哈希关联已审查的源码，并在来源阶段核整套 QEMU 固件/键表。最终
`SOURCES.txt`、源码锁和源码附件一起进入源码包；重新组包也会核暂存副本，
不会自动联网下载或找到“差不多”的旧版本。

x264 使用 AOSP archive 对应的 2017-01-03 源快照 **API 148**、单独的
clang-cl 补丁和历史构建脚本。AOSP Windows 预编译件未记录确切源码修订；
这些是同 API 版本的公开源码，不是该 MSVC 库的确切构建证明或逐字节复现保证。
不因这条不确定性阻断发版；登记的原包/补丁/脚本缺失或哈希不符仍拒绝。
锁注为 **gitiles-base64** 的三个官方地址返回 Gitiles TEXT，需要 Base64 解码后
以登记名保存原始字节再校验；补丁档虽然原名 `.tar.xz`，原件是未压缩 tar，
不要重打包。新引擎 ZIP 与实际固件仍须核对可用的登记。

SOURCES 同时列出组织的 FFmpeg、7-Zip、Next 固件和 x264 镜像：只作补充获取入口，
上游地址、SHA-256 与离线门不变，不联网访问镜像或要求镜像在线。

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

x264 uses the official 2017-01-03 AOSP archive snapshot (**API 148**),
its separate clang-cl patch and historical build script. The Windows AOSP
prebuilt does not record its exact source revision. The offered source has
the same API version; it is not proof of the exact MSVC library's build
inputs or a bit-identical rebuild. This uncertainty alone does not block
release. Missing or mismatched registered snapshot, patch or script still
does. For the three Gitiles URLs marked **gitiles-base64**, decode the
returned TEXT/Base64 bytes before saving each file under its registered
name. The AOSP patch file is an uncompressed tar under its original
`.tar.xz` name; do not repack it. New engine ZIPs and firmware still need a
verified registration.

SOURCES also lists the organization mirrors for FFmpeg, 7-Zip, Next firmware
and x264 as supplemental retrieval options. Original URLs and SHA-256 pins
remain authoritative; preflight and bundling do not contact the mirrors.
