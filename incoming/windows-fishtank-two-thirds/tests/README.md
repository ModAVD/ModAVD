# Windows x64 画面缩放验证

在应用补丁的 QEMU 源码树运行。使用发布版的 Clang、同一份 WebRTC libyuv 头文件和已编译的静态库。以下命令在 Visual Studio x64 开发者 PowerShell 中执行，先将三个环境变量分别指向本测试目录、libyuv 的 include 目录和 webrtc-yuv 静态库文件。

```powershell
$src = "android/android-ui/modules/aemu-ui-qt/src"
clang-cl /nologo /std:c++17 /O2 /MD /EHsc "/I$src" "/I$env:YUV_INCLUDE" "$env:TEST_DIR/scale-test.cpp" "$src/android/skin/qt/frame-scaler.cpp" "$env:YUV_LIB" /Fe:scale-test.exe
if ($LASTEXITCODE -eq 0) { ./scale-test.exe }
```

对照组沿用原来的拆通道、逐平面双线性缩放和合并流程。仅适用于本测试使用的比例（大于一半且小于原尺寸）。检查每个输出字节，包括不透明度和行尾保护字节。小图及刻意错位的输入使用 libyuv 标量参考，避免将特定版本的窄行 SIMD 拆通道行为混入对比。大图与计时前恢复主机 SIMD。新路径的 SSE2 不受 libyuv CPU 标志控制。

每组预热 12 帧，再跑 10 轮交替顺序的 A/B，每轮每组 16 帧，报告 P50/P95。仅测 CPU 缩放；不含取帧、窗口合成或游戏运行，不代表实际帧率。主窗口 1:1、非精确比例及宽度不是 6 的倍数时不走新路径。
