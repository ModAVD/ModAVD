# Windows Next 帧生成测试

基线：0.59 窗口源码先叠加当前 main 的 `windows-next-macro-editor` 系列（本次验证的 base tree 对应提交 `c1ba6505`）。从该基线在窗口源码仓库依次 `git am --keep-cr` 本目录上一级的 `0001-*.patch`、`0002-*.patch`，不要套原 #806 的其余补丁。

从官方 AMD FidelityFX SDK 2.4.0、Intel XeSS SDK 3.0.2、NVIDIA Streamline SDK 2.14.16 获取所需头文件与可再分发运行库，分别通过 MODAVD_HOST_FRAMEGEN_FSR_SDK_ROOT、MODAVD_HOST_FRAMEGEN_XESS_SDK_ROOT、MODAVD_HOST_FRAMEGEN_DLSS_SDK_ROOT 指定 SDK 根目录；FSR1 超分还需要 DXC。没有对应 SDK 的构建不编译该提供者。签名库与许可证应通过正式发布流程部署，本 PR 不分发二进制。

这两份 GoogleTest 测试放在补丁外，测试 FrameRing 的队列顺序、Fence 回收、停止竞态，以及 FPS HUD 使用实际提交计数和重置；编译时包含 aemu-ui-qt/src、GoogleTest、Qt Core/Gui（HUD 测试）。可临时将它们放到 aemu-ui-qt/test，再按仓库既有 android_add_test 方式注册。

本机从编译好的 Fishtank 运行 --host-fg-capabilities-json；在可用 GPU 上分别开启 FSR / XeSS / DLSS，比较原始 Android FPS、窗口实际呈现及桌面实际呈现；同时测试不同窗口尺寸、切换后台、触控以及关闭窗口。需要实机 GPU 和合法可再分发运行库，不以纯软件测试代替实际游戏帧率，也不承诺固定倍帧。
