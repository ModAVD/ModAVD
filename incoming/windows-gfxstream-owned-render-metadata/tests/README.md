# 私有自有渲染器图形元数据通道（QA）

此补丁的宿主端基于 Next Gfxstream 源树 `399efbb3d8e907944712e57de1d0d0587019928d`。构建时显式设置 `--define=modavd_owned_qa_win32_bridge=1` 才会启用私有传输。在普通构建/未绑定授权接收进程时能力值为 0，普通显示、非特殊调试标签和 SDK 缺失时的路径保持原有行为。

## 正规构建与依赖

- 引擎项目：此目录上层的 Gfxstream format-patch 供维护者按 incoming 规则导入；配套窗口项目为同一 PR 的 windows-fishtank-fsr-frame-generation。宿主组件必须来自匹配的同一发布线。官方 Streamline SDK 2.14.16 及其签名运行时由运营者合法安装，仓库不包含 SDK 或 DLL。
- Guest：测试中的 `mesa-owned-qa-tag-forward-v1.patch` 基于 Mesa `7de9416c5f8ec8154978f99d0f22e876f67684fe`。需完整对应 AOSP 源码和可构建的自有 userdebug/eng 镜像，在该树中用 `build-guest-qa.sh` 验证、构建 `vulkan.ranchu` 与镜像。**不要**覆盖现有签名的 Google Play vendor.img。ModAVD 的 Windows 引擎、窗口发布链并不负责 Android vendor 镜像，此脚本是独立、显式的 QA 构建入口。
- 构建独立接收器：在 MSVC x64 开发者 PowerShell 中执行 `build-receiver.ps1 -QemuSource <已应用依赖补丁的qemu源码根> -StreamlineSdk <官方SDK根> -Output <全新输出目录>`。它使用实际 Fishtank 私有接收代码与官方 Streamline provider，不是正式窗口替代品。接收器由自有 QA launcher 使用继承的私有管道/进程句柄启动。
- 渲染器样例使用 Vulkan 真正绘制 color/depth/MV/valid/alpha 附件；`owned-render-shaders.h` 由两个随附 GLSL shader 生成。使用 Android NDK x86_64/API28 构建样例；仅在自有未含用户应用数据的 QA 镜像运行。显式 role + frameId + fence 提交完成后，对照 guest 全平面 readback、宿主 renderer 私有绑定、`HOST_OWNED_QA_DLSS V2 evaluate`、`MODAVD_QA_WIN32_DLSS ... outcome=1` 与 `MODAVD_OWNED_QA_RECEIVER ... present=1` 四帧一一核验。任何缺失都判失败。

## 数据与边界

- 语义由自有 renderer 明确提交，而不是根据纹理格式猜测。真正 D32 深度、当前到上一帧的未抖动 pixel-space motion、抖动、场景重置、曝光、HUD/有效性等字段由同帧 GPU 附件和 fence 约束，host 完成同设备、布局、格式、访问权限和资源租约检查。此版本 72 字节固定自有 fixture 协议，不是通用公开游戏 API。
- 现有 stock Android 17 Google Play Vulkan 驱动的 debug tag 入口是 guest-local no-op；旧 GPU 实测自有 app 四帧的 guest 输出没有传到 host。单独 host DLL 或 Fishtank 更新不解决 stock 驱动这一限制；普通游戏没有必然暴露可识别的 motion、jitter 或对应最终合成的深度。
- 已实际验证：V3 宿主 Windows Gfxstream完整构建（V2增量cache）；V2 private receiver 链接；guest Vulkan 样例/Shader 构建；guest forwarding source/wire单测以及 host capset/资源协议检查。**尚未编出匹配 guest vendor 驱动镜像，未完成 V3 guest→host→DLSS 真正端到端，未证明普通游戏可使用游戏原生向量，不提供游戏性能数字。** 不把静态/单元测试假称运行验证。
