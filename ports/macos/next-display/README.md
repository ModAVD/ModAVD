# NextDisplay 原生窗口原型

本目录是 [Next 验收清单](../../../docs/macos/ModAVD-macOS-Next-Checks.md) §B3 的本地验证工具。只连接已启动的隔离 N11 实例，不查找 SDK、启动模拟器或调用 ADB。当前未接入 Manager 和发行装配。

## 离线构建

在 Apple Silicon 的 macOS 27 上，从仓库根目录使用 Command Line Tools、CMake 3.25+ 和 Ninja。实测版本为 CLT 27.2、Swift 6.4.2、CMake 3.31.10、Ninja 1.13.0。Metal 着色器在运行时编译。部署下限暂定 27.0，与实测的 c-ares 1.34.8 和 OpenSSL 3.6.5 静态库一致。

复用 N0b 已准备的本地输入。将 `ND_ARCHIVES` 指向下表四个源码归档所在目录，`ND_PROTO` 指向 N11 的 `emulator_controller.proto`。构建前按 [Offline.cmake](Offline.cmake) 中的 SHA-256 校验，构建过程不下载依赖。解包、适配 gRPC 的 CMake 规则、编译生成器和生成协议代码均在构建目录内完成。

| 文件名 | 上游源码版本 |
| --- | --- |
| `grpc.tar.gz` | gRPC 1.86.1 |
| `pb.tar.gz` | protobuf 35.1 |
| `absl.tar.gz` | Abseil 20260526.0 |
| `re2.tar.gz` | RE2 2025-11-05 |

将 `BUILD` 设为仓库外的全新私有构建目录，`OPENSSL_ROOT` 设为 OpenSSL 安装前缀，`CARES_CMAKE` 设为含 `c-ares-config.cmake` 的目录。需要 `c-ares::cares_static` 和静态 OpenSSL。许可文件布局不同的环境可显式传入 `-DND_CARES_LICENSE` 和 `-DND_OPENSSL_LICENSE`。

```sh
umask 077
cmake -S ports/macos/next-display -B "$BUILD" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_OSX_SYSROOT="$(xcrun --sdk macosx --show-sdk-path)" \
  -DND_ARCHIVES="$ND_ARCHIVES" -DND_PROTO="$ND_PROTO" \
  -DOPENSSL_ROOT_DIR="$OPENSSL_ROOT" -Dc-ares_DIR="$CARES_CMAKE"
cmake --build "$BUILD" --target NextDisplay -j 8
codesign --verify --deep --strict "$BUILD/NextDisplay.app"
otool -L "$BUILD/NextDisplay.app/Contents/MacOS/NextDisplay"
```

产物为本机 ad-hoc 签名的 arm64 应用，第三方声明在包内 `Contents/Resources/Legal`。仅供本地验证。

## 连接和操作

由可信的本地测试启动器核实目标进程与端口归属后，以 `--attach` 启动包内可执行文件。父进程把匿名管道接到标准输入，依次写入十进制端口和凭据原值，每行以 LF 结束。仅接受回环地址的测试端口 21002 和 21102。不要通过命令行、环境变量、文件或日志传递凭据。加上 `--supervised` 时，启动器保持写端打开，关闭写端请求窗口退出。直接双击只显示未连接窗口。此处不包含私有启动器，也未实现发行环境的进程身份互验或心跳。

- 连接时检查 `getStatus`，并要求无凭据和错误凭据的请求都返回未认证。画面通道上限为 12 MiB，控制通道为 1 MiB。
- 显示器 0 的 RGBA8888 图像从左上角开始，逐行紧密排列。每次重连以新流首帧建立序号基线。窗口按 backing 像素中心采样，剔除黑边后逆旋转到自然面板，顺时针 0°、90°、180°、270° 的枚举依次为 0、3、2、1。
- 鼠标操作单个触点。松手、拖出画面、失焦、几何变化和不活动帧都会释放触点。⌘R 重连，⌘0 适应画面，⌘[ 返回，⌘1 回主屏幕。
- ⌘I 切换按键和文字输入。中文预编辑留在本机，提交时借用客体剪贴板和 Ctrl+V，随后尝试清空。检测到客体剪贴板非空时拒绝写入。N11 的回读可能为空，无法保证恢复原内容。只在无私有数据、允许覆盖剪贴板的测试客体使用。窗口不访问 Mac 剪贴板。
- 关窗只断开客户端。模拟器仍由原启动器在私有 ADB 端口先执行 `shell sync`，再执行 `emu kill`，并核查进程、端口与锁。

## 验证

```sh
python3 -B -I tests/macos/test_next_display.py
cmake -S ports/macos/next-display -B "$BUILD" -DND_TESTING=ON
cmake --build "$BUILD" --target NextDisplay -j 8
"$BUILD/NextDisplay.app/Contents/MacOS/NextDisplay" --probe
```

投影测试直接编译 [Projection.swift](Projection.swift)。`--probe` 需要可见桌面，使用合成帧，不连接客体。测试构建还接受 `--lab`，通过同一管道在交接后逐行接收[固定测试指令](../../../tests/macos/NextDisplayLab.swift)，如 `status`、`begin`、`end`、`close`。默认构建不编入这些入口。

实机隔离原型采用 N11 37.1.11、P37 和 37.3.10 工具，测试了设置页、中文预编辑与提交、四向点按与拖动（72/72）、重连（24/24 首序号非零）。1× 为物理屏，2× 为离屏投影加客体事件核对。原始帧与 ADB 的 RGB 差异集中于圆角和开孔，最远内缩 101 px，Metal 逐像素回读没有新增差异。

在 1280 × 720 的受控运动页上，每轮预热 30 秒、测量 120 秒。测试页上下两处的帧号一致，且 `MTLDrawable.presentedTime` 为有限正值，才将该不同内容计入帧率。窗口 CPU 按单核 100% 计算，内存取采样峰值。

| 轮次 | 呈现 fps | P95 ms | 窗口 CPU | phys_footprint MiB |
| --- | ---: | ---: | ---: | ---: |
| 1 | 59.989 | 20.836 | 8.706% | 95.376 |
| 2 | 59.714 | 20.836 | 8.825% | 105.032 |
| 3（源帧率不足） | 58.824 | 20.836 | 8.602% | 89.579 |
| 4 | 59.824 | 20.836 | 9.007% | 94.720 |

三轮源帧率充分的测量满足窗口预算，暂不引入 MMAP。第 2 轮仍出现 270.870 ms 的最长间隔，原因未定位。实际游戏、物理 2× 屏、手工选择系统输入法候选词、跨进程签名互验和分发公证均未验证。
