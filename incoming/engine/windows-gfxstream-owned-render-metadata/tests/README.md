# Capture-V4 宿主渲染输入与光流帧生成通道

本目录记录 Windows 宿主统一 **Capture-V4**（`modavd::capture_v4`）渲染输入管道的构建锁、校验文档与独立单元测试。

## 架构概览

- **单一统一协议（V4）**：全链路（`ModAVD.exe` / `modavd.exe` -> `emulator.exe` -> `qemu-system-x86_64.exe` -> `gfxstream_backend.dll` -> `fishtank.exe`）仅使用 `capture-v4-wire.h` 定义的认证 V4 协议（`Challenge` / `Proof` / `Ready` / `ReadyAck` 进程句柄钉扎握手 + 3 槽位共享资源与双向 fence 账本）。
- **免改 Guest 镜像通用 3D 捕获**：无需修改 Android 17 Guest 系统镜像、无需自定义 Guest HAL 或伴随 APK。
  - **Color**：Gfxstream 宿主合成帧（`RGBA8_UNORM`，自上而下 `W x H`）。
  - **Depth**：Gfxstream 从主 3D 渲染通道自动捕获真实深度附件（过滤阴影贴图与无深度写入通道，自动剥离 `TRANSIENT_ATTACHMENT` / `LAZILY_ALLOCATED` 以确保内容保留，推断 `Standard` / `Reversed` 深度约定并重采样至 `R32_FLOAT` `W x H`）。
  - **Motion Vectors**：Fishtank 宿主 GPU 通过 `VK_NV_optical_flow`（及纯 D3D12 HLSL 分层光流计算着色器回退）基于相邻 Color 帧与真实 Depth 估算 Streamline 所需的 `CurrentToPreviousPixels`（`R32G32_FLOAT`）运动矢量并检测场景切换（`sceneCut -> reset`）。
- **诚实回退（不伪造输入）**：当不存在有效 3D 深度通道时（例如 2D 桌面、设置界面），Gfxstream 不发送 V4 包，Fishtank 直接回退到原始 Qt RGB 呈现，绝不向 DLSS-SR / DLSS-G 喂入伪造恒定深度或全零运动矢量。

## 构建与校验

- **构建脚本**：`build-host-present-companions.ps1` 与 `host-present-build-lock.json` 锁定 Next 引擎（`gfxstream` / `qemu` / `goldfish`）、独立窗口（`fishtank`）及官方 NVIDIA Streamline SDK `2.14.16` 依赖（仓库本身不包含任何闭源 SDK 或二进制 DLL）。
- **独立单元测试（`v4_unit_tests/`）**：
  - `v4_wire_test.cpp`：验证 V4 协议握手状态机、2 资源（Color + Depth）`Bundle`/`Ack` 编解码、异常与损坏包拒绝及 3 槽位 `Ledger`。
  - `v4_math_test.cpp`：验证 `Standard` / `Reversed` 透视投影矩阵及 `sl::matrixFullInvert` 数值精度。
  - CI（`.github/workflows/guest-hal-qa.yml`）在 `ubuntu-24.04` 上运行 `scripts/checks.py metadata`、`scripts/privacy.py`、锁文件引用/哈希校验以及 `g++ -std=c++17` 线缆与投影数学验证。
