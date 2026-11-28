# KernelSU LKM 构建脚本（`tools/ksu-lkm/`）

为 ModAVD 所使用的 Android 模拟器系统镜像编译精确匹配的 KernelSU 可加载内核模块（`kernelsu.ko`）。

## 为什么需要自编 `kernelsu.ko`

ModAVD（Windows x64）当前使用的官方镜像为 `system-images;android-34;google_apis;x86_64` r14，其内置内核版本为：

```text
6.1.23-android14-4-00257-g7e35917775b8-ab9964412
```

该内核开启了 `CONFIG_MODVERSIONS=y` 和 `CONFIG_CFI_CLANG=y`（未开启 `CONFIG_MODULE_SIG_FORCE`）。KernelSU 官方 Release 中的通用 `lkm-x86_64-android14-6.1_kernelsu.ko`（`vermagic=6.1.166`）在该内核上会被 x86 模块加载器以 `Skipping invalid relocation target, existing value is nonzero for type 1` 拒载，且该内核缺少 6.9+ 才合入的 `x64_sys_call`。

本目录下的脚本与工作流（`.github/workflows/build-ksu-lkm.yml`）在标准 GitHub Actions `ubuntu-24.04` runner 上：

1. 通过 HTTP Range 仅从 Google 官方镜像归档中取出 `kernel-ranchu` 并校验版本与哈希；
2. 按 `ci.android.com` 构建清单取得对应的 `android.googlesource.com/kernel/common` 精确提交源码；
3. 在 `ghcr.io/ylarod/ddk-min` 容器中以 `kernel-ranchu` 的 `IKCONFIG` 编译 `tiann/KernelSU` 内核模块（应用 `patches/` 中两个 x86_64 6.1 兼容补丁）；
4. 输出 `a14-api34-6.1_kernelsu-<tag>_kernelsu.ko` 及 `SHA256SUMS.txt`。

`ksuinit-x86_64`、`ksud-x86_64-linux-android` 与 KernelSU Manager APK 均直接使用 `tiann/KernelSU` 官方 Release 的未修改产物，不在本处重新编译。

## 许可证与致谢

- 本目录的构建脚本与配置按 Apache License 2.0 发布；
- `patches/` 下针对 `tiann/KernelSU` 内核代码的补丁按 `GPL-2.0-only` 发布，参考了 [imkamaran/avd-kernelsu-x86_64-MultiSU](https://github.com/imkamaran/avd-kernelsu-x86_64-MultiSU) 的 x86_64 AVD LKM 构建方式。
