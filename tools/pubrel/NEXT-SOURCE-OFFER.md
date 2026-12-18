# Next source offer / Next 源码登记

## Selected build inputs / 构建实际选中的依赖

A rebuilt Windows Next engine can have a different outer ZIP hash, but it must
keep the registered Goldfish base and exact shipped ROM/keymap bytes *and*
identify the same reviewed third-party build inputs. The build's
`thirdPartyInputs` records the selected FFmpeg source commit, Windows x264
module and build files, MSVC library and headers, and the 7-Zip module version,
registry source record and resolved patched/overlaid file tree. It also
records GLib's selected module version, module and source registry hashes,
and patched build file. The pinned GLib source archives are the exact files
already carried from the published v0.53.0 source offer: the GNOME 2.82.2
original and its AOSP registry/overlay/three-patch bundle. The source stage
checks those shared bytes in both layouts; no duplicate copy goes in
`next-sources/`. The build tool
reads the configured Bazel release graph and hashes the selected files; a
version declaration or an installed registry entry alone is not proof. The
published 0.53.0 engine predates those fields: only its already registered
exact ZIP SHA-256 and build version get that legacy allowance.

If the preflight lists a changed dependency, compare the candidate manifest to
`reviewed_build_inputs` in `config/next-source-lock.json`. Inspect the real
selected source, registry, patches and prebuilts; update the verified
corresponding archives, digest pins and notices as needed, then review and pin
the complete new profile. Don't copy over the old identifiers, re-pin the ZIP
only, or use the legacy path for a new build. The opaque x264 prebuilt hash
identifies the distributed input; it still does not prove the exact unpublished
Google prebuilt source revision. Its selected version/API and prebuilt digest
must agree with the separate source registration.

重编可以改变 ZIP 摘要，但 Goldfish 基准、ROM/键盘映射和实际选择的依赖仍要匹配源码锁。
不带标识的旧清单只接受已钉定的 0.53.0 成品。依赖改变时先核实新输入及对应源码、
规则补丁和许可证。GLib 原包与 AOSP 三补丁模块沿用 0.53.0 已公布的相同内容，不复制到 next-sources/。
复核后再更新 `reviewed_build_inputs` 与对应固定原件；不要手填旧标识。

## Windows Next 第三方对应源码登记

同时适用双引擎和 Next-only 整包，不改变 Classic-only 发版。使用
[config/next-source-lock.json](config/next-source-lock.json) 所列官方地址，
按 `assets` 表中的文件名把官方原始字节存到 `<Baseline>/next-sources/`；不要解包或重新压缩。
发版工具离线核 SHA-256、大小及 7-Zip Bazel 原件/补丁/覆盖的 SRI。引擎 ZIP
照常和构建清单逐字节核验；第三方源码按经过确认的 AOSP Goldfish 基准登记，
预检直接从引擎 ZIP 核整套 QEMU 固件/键表，来源阶段还会复核组包后的文件。
AOSP 基准、固件字节和实际选中依赖都相同的重编，不需要另登记 ZIP SHA-256 或 QEMU 补丁树。
基准变化时按当次锁核实际第三方输入；ROM 或键表变化时从已验证的 QEMU
源码/子模块和发布实物更新对应哈希及源码材料，再审阅锁后发版。最终
`SOURCES.txt`、源码锁和源码附件一起进入源码包；重新组包也会核暂存副本，
不会自动联网下载或找到“差不多”的旧版本。

x264 使用 AOSP archive 对应的 2017-01-03 源快照 **API 148**、单独的
clang-cl 补丁和历史构建脚本。AOSP Windows 预编译件未记录确切源码修订；
这些是同 API 版本的公开源码，不是该 MSVC 库的确切构建证明或逐字节复现保证。
不因这条不确定性阻断发版；登记的原包/补丁/脚本缺失或哈希不符仍拒绝。
锁注为 **gitiles-base64** 的三个官方地址返回 Gitiles TEXT，需要 Base64 解码后
以登记名保存原始字节再校验；补丁档虽然原名 `.tar.xz`，原件是未压缩 tar，
不要重打包。基准目录由维护者提前按官方原版 URL 或组织补充镜像准备；不从旧整包猜测或解压复制。

SOURCES 同时列出组织的 FFmpeg、7-Zip、Next 固件和 x264 镜像：只作补充获取入口，
上游地址、SHA-256 与离线门不变，不联网访问镜像或要求镜像在线。

## Corresponding third-party sources for Windows Next

Both dual-engine and Next-only releases use the same registration; the
Classic-only release path is unchanged. Download the unchanged files from the
official URLs in [config/next-source-lock.json](config/next-source-lock.json)
into `<Baseline>/next-sources/` using the filenames in the lock's `assets` table. Do not unpack
or repack them. The release tool verifies sizes, SHA-256 and the 7-Zip Bazel
download/patch/overlay SRI offline. Normal ZIP/build-manifest integrity checks
still apply. Source correspondence is matched to a reviewed AOSP Goldfish base
and the exact firmware/keymap bytes. Preflight checks those ZIP members before
assembly; the source stage checks the assembled files again. A rebuild over the
same AOSP base, firmware and selected build inputs does not require adding its ZIP digest
or QEMU patch tree to the source lock. For a different base, review the actual
source inputs again. For changed firmware, update and review the per-file pins
and corresponding sources using the confirmed QEMU source/submodule tree and
candidate bytes. The source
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
`.tar.xz` name; do not repack it. Prepare the baseline directory from pinned originals or verified optional organization mirrors, not by unpacking an earlier release.

SOURCES also lists the organization mirrors for FFmpeg, 7-Zip, Next firmware
and x264 as supplemental retrieval options. Original URLs and SHA-256 pins
remain authoritative; preflight and bundling do not contact the mirrors.
