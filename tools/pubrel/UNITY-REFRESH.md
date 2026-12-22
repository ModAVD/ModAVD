## 可选 Unity 原生高帧率组件

Windows Next 常规发版从发版仓库的 HEAD 构建兼容组件，使用 Android NDK r28c（28.2.13676358，可配置 `UnityRefreshNdk`、`ANDROID_NDK_HOME` 或 `ANDROID_HOME`）。也可向 `release.ps1` 或 `release-chain.ps1` 传入离线预构建的 `-UnityRefreshDir <目录>`，或通过 `-NoUnityRefresh` 明确省略组件。发版不会下载可选用户运行时。输入只允许与所选提交的 `guest/unity-refresh/payload.SHA256SUMS.txt` 匹配的 x86_64 和 arm64-v8a 原生库。装配时同时复制并校验同一提交的主机控制器、兼容配置策略、运行时引导脚本和完整性清单。11 个文件均纳入发布快照、主清单、NOTICE 和对应源码包。不要向发布装配器提供 runtime 目录。

不重新分发 CPython 或 Frida 二进制。用户明确选择兼容性自测后，Manager 调用随包分发的 `bootstrap-runtime.ps1 -RuntimeDir <modavd-root>/cache/unity-refresh/py3.14.11-frida17.32.1/runtime` 下载官方原始 CPython 3.14.11 嵌入包（[官方发布](https://www.python.org/downloads/release/python-31411/)）、Frida 17.32.1 Windows wheel（[官方发布](https://pypi.org/project/frida/17.32.1/)）与 Android x86_64 server（[官方发布与标记源码](https://github.com/frida/frida/releases/tag/17.32.1)）。三份归档和组装后的完整文件哈希均固定，保留官方归档中的许可证。启动前用 `-VerifyOnly` 验证本地缓存，不下载或修改文件；`-CancelFile <路径>` 用于协作式取消。默认不获取运行时。

发布构建测试时，可使用三份固定原始归档，执行 `build_runtime.py <归档目录> <尚不存在的运行时目录>` 离线复现组装。引导脚本已有离线完整性和可复现组装测试；实际官方网络下载、引导及应用兼容性仍需用户明确自测，不作为已验证自动功能发布。
