# 可选 Unity 原生高帧率兼容开发组件

**简体中文** | [English](README.en.md)

本组件是独立构建的 Android 原生动态库，面向开发者的可选功能，不是 ARM 转译桥、插帧器或默认应用注入器。默认不安装、不启动、不启用任何组件。

## 原生接口

应用专用操作由 `libmodavd_unity_refresh.modavdunity.so` 实现，C ABI 仅导出 `modavd_unity_apply_v1` 与 `modavd_unity_restore_v1`。调用方需在实际 UnityMain 线程上提供明确选定的包名和已加载 IL2CPP 的导出解析器。库验证进程身份、线程、已知安全组件，以及解析器和 Unity getter/setter 的可执行 ELF 归属。仅调用具名的 Unity 目标帧率接口，不使用偏移量或补丁；恢复原始目标或保留应用更新设置的目标。重启应用即丢弃内存会话，不持续覆盖应用设置或挂钩引擎代码。

有合作开发者的应用可在自己的 Unity 原生插件与安全帧边界显式调用 C ABI。手动 CModule 传输通过 Frida 文档所载的 [二进制 CModule API](https://frida.re/docs/javascript-api/#cmodule)，在用户授权的开发会话中加载同一原生 ELF；无需 Guest 公共库、文件系统挂载、链接器变更或 SELinux 变更。如果 API 拒绝，不尝试替代映射。另见 [Frida 17.25 ELF 映射器](https://frida.re/news/2026/10/30/frida-17-25-0-released/)。

## 构建与可选引擎包

在 Windows 上使用 Android NDK r28c (28.2.13676358) 和 PowerShell：

```powershell
./guest/unity-refresh/build.ps1 -Ndk <ndk-directory> -OutDir <external-output-directory>
```

API 30+ x86_64 与 arm64-v8a 输出均具备 16 KiB LOAD 对齐，固定哈希见 `payload.SHA256SUMS.txt`。不提交二进制。可选发布组装会[打包原生载荷和源码锁定的宿主传输脚本](../../tools/pubrel/UNITY-REFRESH.md)，不会安装 Guest 组件或 Frida。arm64 库面向原生 ARM64 Android 开发 Guest，不代表 Android-on-x86 的 ARM 转译兼容已经验证；当前外部传输仅支持 Next x86_64 API 37。

## 明确授权的开发者会话（无需 Guest 挂载）

只在可弃置、自有开发实例中使用：明确选定已运行应用，获得应用方授权，使用官方匹配的 Frida 客户端/服务端 (17.32.1)、已有合法 root/调试能力及独立的 Manager 私有 ADB 转发。在用户选定、可信的 Python 环境中使用 `pip install --require-hashes -r requirements.txt` 安装客户端，以在安装时校验固定 wheel 哈希。运行时仅校验已安装客户端的版本与服务端实际可执行文件哈希；控制器不重新校验整个已安装客户端环境。此前 QA 使用的官方 Android x86_64 服务端归档 SHA-256 为 `8f3ae0a4218fb02122ff5a193597d65c301538010ecceaa30b6e2a342c6dd2bb`，解压后为 `b1b2eadc628290ceec15b16b9baf02d18a907a0ca90f17351a05486a55111ec4`。不随包分发官方 Frida 二进制。通过受支持的 root 能力启动已核验服务端，仅绑定 Guest 回环端口 27042，使用新生成的认证令牌；宿主会话通过环境变量 `MODAVD_FRIDA_TOKEN` 接收相同的 32 字节令牌（64 位小写十六进制，不写日志或回执）。将控制器及已核验的相邻依赖放在会话私有目录，环境变量 `MODAVD_FRIDA_CANCEL` 指定该目录下初始不存在的 `cancel` 哨兵文件绝对路径。创建该文件可请求协作式取消。结束后清理会话专属服务端及转发。只按[官方 Frida 开发文档](https://frida.re/docs/android/)进行正常授权调试；遇到安全限制即停止，不隐藏、不规避。

自有可调试应用必须显式导出自己拥有的原生帧边界函数，并在 UnityMain 执行。传输验证安装 APK 精确哈希、所选进程、前台应用、模块归属、具名导出回调及可执行地址。默认以下命令只映射后释放；添加 `--apply` 才明确请求一次有界会话：

```text
python loader-cmodule.py --root <modavd-root> --instance <test-index> --package <authorized-app> --apk-sha256 <selected-digest> --native-library <pinned-x86-library> --frida-port <existing-loopback-port> --fps 240 --seconds 15 --authorized-app --owned-boundary-module <app-owned-library.so> --owned-boundary-symbol <app-owned-frame-callback> [--apply]
```

若没有自有回调，另行授权的可弃置开发诊断可将两个帧边界参数替换为 `--experimental-async-unity-main --activity <exactfullyqualified.ForegroundActivity>`。这**不是**已知安全的 Player Loop 回调：Frida Process.runOnThread 可能在 UnityMain 持有引擎或加载器锁时暂停线程，导致死锁或崩溃。异步模式明确限制目标会话时长最多 30 秒（自有回调 60 秒，另有有界的准备及恢复调用），并要求指定 Activity 始终在前台。这只是名义停留时间，不是应用设置保持修改状态的绝对时限：准备和恢复调用、阻塞的原生回调或传输断开均可能使恢复无法及时完成。哨兵在附加/修改前和停留期间检查，但协作式取消不是 Guest 看门狗。卸载脚本、断开连接或关闭服务端均无法保证恢复已经变更的目标。授权或状态检查拒绝后不重试；无法取得有效恢复回执时，停止实验并正常重启可弃置应用。不自动杀死应用，也不在脚本卸载期间尝试不安全的回调。不得将其作为自动生产兼容功能开放。加载器不启动应用、不搜索任意目标、不自动更改帧率，不会重新附加到重启的进程。

检查 JSON 回执：`probe` 必须确认 mapped/disposed；`applied.code=0` 代表目标 setter 往返校验成功，`code=1` 代表未变；`restored.code=0` 为恢复原始值、`code=1` 为未修改、`code=2` 为保留应用选择的新值；恢复成功必须有 `disposed=true`。这些是目标值而**非实测 FPS**。加载器校验精确 PID、APK 哈希、前台 Activity、应用模块、活动显示、SELinux Enforcing、已知安全组件（不穷尽）及专用私有回环转发。身份变化、访问拒绝、发现保护、调用卡住或无法确认恢复时，停止操作，必要时正常重启可弃置测试应用。不得修改 APK、安全策略、隐藏或使用备用规避路径。

## 旧公共库挂载实验（不推荐）

Android 的[厂商公共库机制](https://source.android.com/docs/core/permissions/namespaces_libraries)支持在适当的开发镜像中添加系统库和公共名单。目标 API 31+ 的应用需自行声明本库。现有 Next Google Play Guest 未提供这些文件。之前隔离测试中，官方 KernelSU OverlayFS 依赖接受了模块归档，但文件没有实际进入 system 或 zygote 命名空间；两个实验组件已卸载。因此不依赖此方式。保留的 `build-overlay.py` 与 `loader.py` 公共库入口仅用于旧离线/开发实验，不是推荐传输方式。可选引擎包中的 `loader.py` 只是供 `loader-cmodule.py` 导入的共享校验模块；旧公共库 `loader.js` 及挂载归档构建器仅在源码检出目录提供。不得为使其运行而覆盖链接器命名空间、放松安全策略、安装未受支持的挂载模块或修改其他应用的 Manifest。

## 测试及已知限制

```text
python -I -B guest/unity-refresh/tests/test_loader.py
python -I -B guest/unity-refresh/tests/test_overlay.py
python -I -B guest/unity-refresh/tests/test_cmodule_loader.py
node guest/unity-refresh/tests/test_loader.js
node guest/unity-refresh/tests/test_cmodule_loader.js
```

C++17 策略测试夹具位于 `tests/policy_test.cpp`。这些测试均不访问模拟器。此前 API 37 x86_64 QA 实测：原生 ELF 通过官方 CModule 传输，在自有应用安全帧边界运行，EGL 实际约 59.48 → 206.08 → 60.00 FPS，Vulkan / SurfaceFlinger 相符并确认释放。另一项有界、未修改的原版 Unity 应用初始协议界面测试接受了相同的原生 ELF，目标 setter -1 → 240 → -1；当时 Surface 空闲，**不能证明实际 FPS 提升**。较早的直接运行时诊断曾在渲染中的初始界面实测约 29.84 → 195.25 → 29.59 FPS，当时尚未使用此原生传输。新的通用控制器、认证服务端、发布打包和 Manager 编排目前只有离线测试。尚无证据验证登录/战斗场景兼容性、所有环境下异步调用安全、所有引擎、ARM 转译或稳定 240 FPS；目标 API 可能缺失、不兼容或之后被应用重设。
