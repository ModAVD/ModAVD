# Unity 原生高刷兼容

**简体中文** | [English](README.en.md)

可选引擎组件仅在所选 Unity 应用自然解析并在 UnityMain 调用具名 setter 时提高目标帧率参数。原生代码校验进程、线程、可执行 ELF 归属、已知安全组件及获准的原始参数。不主动调用 Unity 解析器、getter 或 setter，不使用私有偏移、不遍历附加任意应用、不修改 APK、不挂载系统文件、不隐藏调试工具。

## 使用方式

系统高刷新率设置不变。高刷兼容可按实例开启，但自动会话必须匹配已经观察过的精确应用配置。普通用户选定正在运行的应用进行本地自测；引擎核对安装 APK、x86_64 Unity 与 IL2CPP 库指纹、前台状态和安全状态。自然调用请求已获准的参数（-1、30 或 60）时，才可将参数提高至配置目标，由已核验的当前 Android 渲染刷新率限制（配置范围 15–500 Hz，无人为 240 Hz 上限）。仅记录该版本实际观察到的 setter 路径。随包配置列表为空，未知或更新后的应用不会自动附加。具有匹配本地配置后，普通 Manager 应用启动动作可为该应用开启一次有界观察。本版本不自动监控从 Android 桌面直接启动的应用。

若没有出现符合条件的自然调用（例如解析结果已缓存），自测报告不支持，不因而主动调用 setter。访问拒绝或发现已知保护即跳过。停止兼容只停止之后的参数修改；应用当前目标可能保持不变，直至下一次自然 setter 或正常重启。结果是目标参数观察，**不是实测 FPS 或游戏兼容结论**。自测最多观察 30 秒；后续匹配的 Manager 启动最多观察 10 分钟，支持协作式取消及单独清理。解析已缓存或进程未就绪则不报告成功。

Manager 只负责配置、应用选择和显示状态；引擎负责原生库、配置匹配、私有认证的官方 Frida 传输和通过已有 Next 合法 root 能力清理。只为所选会话暂存校验过的服务端，或使用已有模块中完全匹配的校验资产。不默认启动特权守护进程，不加挂载模块、不更改 root 设置。官方运行时采用可选的组件本地获取方式，不默认下载。

## 构建与测试

```powershell
./guest/unity-refresh/build.ps1 -Ndk <ndk-r28c-directory> -OutDir <external-output-directory>
```

API 30+ x86_64、arm64-v8a 原生库具备 16 KiB LOAD 对齐，哈希见 `payload.SHA256SUMS.txt`；外部传输目前只支持 Next x86_64 API37。不提交已编译二进制。运行时和源码文件来源见[可选引擎打包说明](../../tools/pubrel/UNITY-REFRESH.md)。

```text
python -I -B guest/unity-refresh/tests/test_loader.py
python -I -B guest/unity-refresh/tests/test_cmodule_loader.py
node guest/unity-refresh/tests/test_cmodule_loader.js
```

C++17 原生策略夹具为 `tests/policy_test.cpp`；测试均离线。此前隔离 QA 的另一种直接调用原生 setter 的诊断证明 CModule 传输可行（自有应用 EGL 实际 59.48 → 206.08 → 60.00 FPS；原版游戏空闲界面目标 -1 → 240 → -1），但尚未验证新的自然调用路径。尚无通用游戏配置、实战 FPS 提升、ARM 转译、稳定 240 FPS 或打包运行时的端到端证据。提供用户选定应用的本地自测以收集证据，而非宣称普遍兼容。
