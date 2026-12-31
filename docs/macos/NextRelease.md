# Apple Silicon 上的 Next 构建与更新

[English](NextRelease.en.md) · [窗口构建](../../ports/macos/next-display/README.md) · [更新归档](RELEASE.md)

本流程生成 `custom-next` 本地验证包，使用自编 Goldfish、NextDisplay、Manager、ModAVDExtras 和可选的 ModAVDHostIME。在干净机器上首次运行前仍需核对签名和系统提示。默认使用本机临时签名，未公证。面向公众分发须另行处理许可证、Developer ID、加固运行时和公证。请勿把个人信任登记文件、密钥、SDK 的许可收据、实例或 Android 账号装进归档。

## 1. 准备引擎

在仓库根目录使用 Python 3.11 或更新版本、Apple Silicon macOS SDK、Git 和固定版本的 Bazel。为 AOSP 检出目录 `SRC`、构建缓存 `WORK`、新输出目录的父目录 `OUT` 选择独立的无空格路径。另设 `BAZEL` 为可信的 bazel-9.3.3-darwin-arm64 可执行文件，`VERSION`、`BUILD` 为整包和引擎的三段式版本号。引擎版本不能高于整包版本。

```sh
python3 -B -I ports/macos/next_build.py fetch --source "$SRC" --jobs 2
python3 -B -I ports/macos/next_build.py check --source "$SRC"
python3 -B -I ports/macos/next_build.py build --source "$SRC" --work "$WORK" \
  --bazel "$BAZEL" --build "$BUILD" --output "$OUT/engine-next" --jobs 2
```

`fetch` 会联网并检出固定提交。它只适用于专用源码目录。后续构建仍可能需要下载 Bazel 依赖。检查项包括 AOSP manifest、Darwin 预编译工具、Goldfish 补丁顺序、gfxstream 解码器回移和最终源码树。构建时在工作目录覆盖 netsim 协议文件。仅在测试时缩短共享内存名称，适配 Darwin 长度限制。五组测试覆盖共享内存、共享画面、输入与控制台。打包阶段只给 arm64 QEMU 加 hypervisor 权限，验证签名并写入引擎收据。

## 2. 装配程序

将 `MANAGER` 指向干净的 Manager 检出，`REV` 设为核对过的完整提交。按窗口文档构建 `DISPLAY` 指向的 NextDisplay.app。用 CMake 构建 ModAVDExtras v5，将 `EXTRAS_LIB` 指向其 arm64 动态库的暂存副本。将 `EXTRAS_SRC` 和 `IME_SRC` 分别指向两份源码，`IME` 指向自己签名的 APK。在后续更新中保留同一个 Android 签名密钥。

```sh
python3 -B -I ports/macos/manager/build.py build --source "$MANAGER" --revision "$REV" \
  --version "$VERSION" --build "$BUILD" --ime-apk "$IME" --output "$OUT/manager"
codesign --force --sign - --timestamp=none --identifier org.modavd.extras "$EXTRAS_LIB"
python3 -B -I ports/macos/next_package.py assemble --output "$OUT/ModAVD" \
  --version "$VERSION" --build "$BUILD" --manager "$OUT/manager" \
  --manager-source "$MANAGER" --manager-revision "$REV" --engine "$OUT/engine-next" \
  --display "$DISPLAY" --extras "$EXTRAS_LIB" --extras-source "$EXTRAS_SRC" \
  --ime "$IME" --ime-source "$IME_SRC"
python3 -B -I ports/macos/next_package.py verify "$OUT/ModAVD"
python3 -B -I ports/macos/release.py --source "$OUT/ModAVD" \
  --output "$OUT/ModAVD-$VERSION-macos-arm64.zip"
```

省略输入法时一并去掉 `--ime-apk`、`--ime` 和 `--ime-source`。发布的独立 Manager 组件须额外传入 `--manager-tag` 并核对冻结提交。装配器要求完整测试和 vet 收据。它会比对 Manager 的程序、许可证与收据，检查库的角色和 HostIME 摘要，拒绝符号链接、可疑权限和额外工具。新版本应使用对应源码验证登记脚本。

## 3. 首次运行和更新

先核对完整归档的可信摘要。新工作区要单独准备已有许可的 Google SDK 工具 37.3.10，放在 `sdk/emulator`，与 `sdk/engine-next` 并列。使用 `tools/modavd components fetch --engine next` 前请先阅读许可，按需安装平台工具和 Android 17 Google Play arm64-v8a 镜像。不要把个人工作区打进程序包。

在确认来源的本机 ad-hoc 安装根目录执行 `python3 -B -I tools/register-next.py --root .`。CLI、两个 HTTP Manager 入口、NextDisplay 和动态库会按实际安装路径登记。安装路径或签名改变时，关闭所有实例与窗口，重新核对程序，再加 `--replace` 登记。配套的同团队正式签名由程序自行验证。分离数据和程序目录时，在程序目录登记，按窗口文档设置工作区链接。

FlutterUI 选择可信工作区后可直接启动。命令行可用 `tools/modavd start 0 --window --launch PACKAGE --wait` 验证窗口就绪后启动应用，`tools/modavd --json list --extras` 检查共享画面来源。只有自编引擎、可信库、活跃实例相互匹配时才应使用共享画面。MaaFramework 导出的连接目录属于本机私有数据。切换工作区、替换实例或更换 SDK 后要重新导出。

更新前备份工作区，关闭管理器、调度器和实例。在兼容的整包根目录用 `tools/modavd update prepare --package "$ZIP" --sha256 "$SHA"` 检查归档，再运行同参数的 `update install`。检查 `update status`、引擎版本及实例列表。异常中断时按发行指南检查 `update recover`。更新只替换列入清单的程序单元，保留本地 SDK 工具、平台工具、系统镜像、配置、日志和虚拟磁盘。分离部署时请单独维护程序安装目录，避免把更新安装到数据目录。
