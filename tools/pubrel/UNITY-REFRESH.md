## 可选 Unity 刷新率开发插件

可选 Unity 原生开发插件：与 `-NextEngine` 一起向 `release.ps1` 或 `release-chain.ps1` 传入 `-UnityRefreshDir <目录>`。目录只能包含 `x86_64/libmodavd_unity_refresh.modavdunity.so` 与 `arm64-v8a/libmodavd_unity_refresh.modavdunity.so`，并与所选 ModAVD 源码提交中的 `guest/unity-refresh/payload.SHA256SUMS.txt` 一致。两个库在打包前后核对，公共库名单 `public.libraries-modavdunity.txt` 从同一个所选源码提交原样复制。三个文件的长度和 SHA-256 均写入整包清单 `modavd-manifest.json` 的顶层 `files` 映射以及 NOTICE，不作为独立版本的 `components` 项。发版快照记录源码提交与哈希，源码进入源码包。不传此参数就不带这两个库；这不会把插件装入或注入任何应用，不开启生产适配开关，也不证明游戏兼容。
