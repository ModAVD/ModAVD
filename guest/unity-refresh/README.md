# 可选 Unity 原生刷新率兼容开发组件

**简体中文** | [English](README.en.md)

本组件是独立构建的 Android 原生共享库，不是 ARM 转译桥、插帧器或默认应用注入器。仅用于操作者明确授权的隔离 Next 开发实例与测试应用；默认不安装、不启用。

## 原生接口

应用相关操作位于 `libmodavd_unity_refresh.modavdunity.so`。C ABI 只导出 `modavd_unity_apply_v1`、`modavd_unity_restore_v1`。调用方传入明确选择的 Android 包名、目标帧率和已加载的 IL2CPP 公开导出解析器地址，并在实际 `UnityMain` 线程调用。模块检查进程身份、线程、已知安全组件、解析器导出及 Unity 方法地址所属可执行 ELF 段。只调用具名的 Unity 目标帧率 getter/setter，不使用私有偏移或补丁。setter 不能读回目标时尝试回滚；恢复时保留应用自己更新的值。应用重启丢弃此次内存状态。不持续强制覆盖应用设置，不挂钩引擎代码。

自有应用可以作为 Unity 原生插件主动调用接口。另有手动开发加载器，仅用 Frida 标准接口连接用户选定的已运行进程、加载原生库及调用两个导出函数，不重复实现 Unity setter。要求开发库已通过合法方式暴露、已有明确授权的 root/调试能力、匹配的官方 Frida 客户端与服务端，以及已有的实例专用回环 ADB 转发。加载器不安装 Frida、不改应用或 root 设置、不改 APK、不绕过任何保护、不尝试替代加载手段。遇到已知安全组件或访问拒绝就结束实验；已知名称列表不能证明其他保护不存在。仅在应用所有者许可下使用。加载器未接入管理器、界面、启动流程或应用自动发现。该测试传输使用 Frida Process.runOnThread：在 UnityMain 上执行不等于与已知安全的 Unity Player Loop 回调同步，被挂起的线程可能持有引擎或加载器锁，调用可能死锁或导致测试应用崩溃。在安全帧边界（优先由自有应用回调触发）获得验证前，仅限开发实验，不得以此作为自动生产开关。出现卡死或崩溃时结束会话，正常重启可丢弃的测试应用。

## 离线构建与可选部署

在 Windows 使用 Android NDK r28c（28.2.13676358）与 PowerShell：

```powershell
./guest/unity-refresh/build.ps1 -Ndk <NDK目录> -OutDir <外部输出目录>
```

构建 x86_64 与 arm64-v8a 两种原生 Guest ABI，API 30+、16 KiB 对齐。输出位于 `libs/<abi>/`，哈希锁定在 `payload.SHA256SUMS.txt`。不提交二进制。若需在引擎发行包中显式选配此产物，见[可选打包说明](../../tools/pubrel/UNITY-REFRESH.md)。arm64 产物面向原生 ARM64 Android Guest，不代表在 x86 Guest 上转译 ARM 应用已兼容。当前 Next 的 ARM 转译桥不能自动将本库加载进原生 x86_64 应用。

授权开发镜像可以使用 Android 官方[设备制造商公开原生库命名空间机制](https://source.android.com/docs/core/permissions/namespaces_libraries)，增量提供 `/system/lib64/libmodavd_unity_refresh.modavdunity.so` 及 `/system/etc/public.libraries-modavdunity.txt`。目标 API 31 及以上应用必须在自己的 manifest 声明 `<uses-native-library>`；不修改他人应用 manifest、不改链接器命名空间或 SELinux 规避要求。未经修改的 Google Play 镜像原本没有这两个文件。合法开发镜像可按平台要求提供公开库标签及权限。可选归档构建器生成增量 [KernelSU 模块](https://kernelsu.org/guide/module.html)：

```text
python guest/unity-refresh/build-overlay.py --payload <输出>/libs --abi x86_64 --output <外部输出>/unity-refresh.zip
```

归档仅包含元数据、文件冲突及 ABI 检查、模块根目录的 LICENSE/NOTICE，以及上述两个挂载文件。如果安装的 KernelSU 版本采用元模块机制，则要求已有受支持的系统挂载元模块（如官方 meta-overlayfs）。本工具不会自行启用或安装元模块、挂载或开启 root。开发者明确选择可丢弃的测试实例后，可使用 ModAVD 已有 `ksu <i> module install <zip>`、`ksu <i> module remove modavd-unity-refresh` 流程。安装和移除需要实例重启，本工具不自动执行。任一公开库路径已经存在时模块拒绝安装；不替换共享镜像或既有系统文件。需在授权镜像验证文件标签及命名空间暴露，失败即停止。成功生成归档不等于实际 Guest 安装已经可用。

## 手动开发会话

可选加载器当前只支持已验证的 x86_64 服务端二进制，限制时长 1–300 秒，要求授权应用已运行、有唯一进程、只有一个安装 APK 且 SHA-256 已明确选择，Android 显示实际开启高刷新率。单独安装官方 Frida 17.32.1 客户端（见 `requirements.txt` 中锁定 SHA-256 的 Windows x64 wheel）及官方 Android 服务端。之前 QA 使用的官方 Android x86_64 服务端压缩包 SHA-256 为 `8f3ae0a4218fb02122ff5a193597d65c301538010ecceaa30b6e2a342c6dd2bb`，解压后为 `b1b2eadc628290ceec15b16b9baf02d18a907a0ca90f17351a05486a55111ec4`。本仓库不分发客户端或服务端。仅参考[Frida 官方开发文档](https://frida.re/docs/android/)中的常规授权调试功能，不采用隐藏工具或规避游戏安全的手段。Guest 服务端必须仅监听回环 27042 端口；加载器在连接前核对监听进程和其可执行文件 SHA-256。现有专用 ADB 转发必须将选中实例服务端映射到本机回环端口，结束后移除该转发和服务端。

```text
python guest/unity-refresh/loader.py --root <ModAVD根目录> --instance <测试实例编号> --package <授权应用> --apk-sha256 <选中APK哈希> --guest-library /system/lib64/libmodavd_unity_refresh.modavdunity.so --library-sha256 <产物哈希> --frida-port <已有回环端口> --fps 240 --seconds 30 --authorized-app
```

加载器不负责启动或关闭应用。AVD 不匹配、非本机专用转发、进程变化、APK/库哈希不符（库哈希也必须匹配源码锁定的 ABI 哈希）、SELinux 未强制、Unity 导出缺失或已知保护组件都拒绝继续。会话结束时尝试恢复；出现安全拒绝、进程退出或访问问题而无法验证恢复时，停止连接并正常重启选定测试应用。本库加载、应用重启时不会自动执行，每次进程重启需明确开启新会话。选择某一应用不代表授权操作无关应用。

## 测试与限制

```text
python -I -B guest/unity-refresh/tests/test_loader.py
python -I -B guest/unity-refresh/tests/test_overlay.py
node guest/unity-refresh/tests/test_loader.js
```

`tests/policy_test.cpp` 可将 `include/` 加入头文件目录，使用普通 C++17 编译测试。测试不访问模拟器。指定 NDK 在两个输出目录构建的原生产物字节完全一致；核对 ELF64 架构、SONAME、导出符号与 LOAD 对齐。尚未实机验证新原生库、归档或加载器。之前独立运行时实验中，未经修改的 Unity 游戏仅在初始协议界面出现 29.84 → 195.25 → 29.59 的实际 EGL FPS，Vulkan 与 SurfaceFlinger 一致；不证明本次新库已经生效，也不证明登录/战斗、所有引擎、ARM 转译或稳定 240FPS。目标接口可能缺失、不兼容或由应用重设。不可将目标值或显示刷新率当作应用实测渲染帧率。
