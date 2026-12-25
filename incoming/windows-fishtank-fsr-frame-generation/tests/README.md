# Windows Next 帧生成测试

基线：窗口 0.59.0 的源码锁 0aba71b44b8d15a803e894630f6d98ebcaded65f。

从官方 AMD FidelityFX SDK 2.4.0、Intel XeSS SDK 3.0.2、NVIDIA Streamline SDK 2.14.16 获取所需头文件与可再分发运行库，分别通过 MODAVD_HOST_FRAMEGEN_FSR_SDK_ROOT、MODAVD_HOST_FRAMEGEN_XESS_SDK_ROOT、MODAVD_HOST_FRAMEGEN_DLSS_SDK_ROOT 指定 SDK 根目录；FSR1 超分还需要 DXC。没有对应 SDK 的构建不编译该提供者。签名库与许可证应通过正式发布流程部署，本 PR 不分发二进制。

这两份 GoogleTest 测试放在补丁外，测试 FrameRing 的队列顺序、Fence 回收、停止竞态，以及 FPS HUD 使用实际提交计数和重置；编译时包含 aemu-ui-qt/src、GoogleTest、Qt Core/Gui（HUD 测试）。可临时将它们放到 aemu-ui-qt/test，再按仓库既有 android_add_test 方式注册。

本机从编译好的 Fishtank 运行 --host-fg-capabilities-json；在可用 GPU 上分别开启 FSR / XeSS / DLSS，比较原始 Android FPS、窗口实际呈现及桌面实际呈现；同时测试不同窗口尺寸、切换后台、触控以及关闭窗口。需要实机 GPU 和合法可再分发运行库，不以纯软件测试代替实际游戏帧率，也不承诺固定倍帧。

## 只有最终 RGB 时，会发生什么？

- **兼容显示：** W0 的 FSR 分离呈现器、FSR 交换链、XeSS 与旧 DLSS 路径只收到整张 RGB。0.5 深度、零运动向量描述静止的宿主显示平面，不是游戏相机、几何或物体运动。SDK 返回成功、产生额外呈现或 FPS 变高，都不能证明游戏提供了原生数据。FSR 的两条路径和 XeSS 会在初始化时标明 `game_inputs=0`；旧 DLSS 指明 `static_host_plane`。
- **认证输入：** W3 的 `frameRenderer` 只接受同一次呈现提供的颜色、深度、运动向量、相机参数和有效 GPU 围栏，不用 W0 的常量补齐。W3 0005 在严格输入模式（`MODAVD_HOST_REQUIRE_RENDERER_INPUT=1`）或 V3 QA 模式缺少匹配输入时，不对这张 RGB 提交 DLSS，继续显示原图。V3 独立诊断纹理不等于认证输入。
