# NextDisplay 原生窗口原型

本目录是 [Next 验收清单](../../../docs/macos/ModAVD-macOS-Next-Checks.md) §B3 的本地验证工具。只连接已启动的隔离 N11 实例，不查找 SDK、启动模拟器或调用 ADB。Manager 可显式绑定独立窗口。发行装配与公证仍需单独验证。

## 离线构建

在 Apple Silicon Mac 上，从仓库根目录使用 Command Line Tools、CMake 3.25+ 和 Ninja。实测版本为 CLT 27.2、Swift 6.4.2、CMake 3.31.10、Ninja 1.13.0。Metal 着色器在运行时编译。C、C++、Swift 和应用清单统一以 macOS 13.0 为最低部署版本。本机实测系统为 macOS 27.2，尚未在 macOS 13 上运行。

复用 N0b 已准备的本地输入。将 `ND_ARCHIVES` 指向下表六个源码归档所在目录，`ND_PROTO` 指向 N11 的 `emulator_controller.proto`。构建前按 [Offline.cmake](Offline.cmake) 中的 SHA-256 校验，构建过程不下载依赖。解包、适配 gRPC 的 CMake 规则、编译生成器和生成协议代码均在构建目录内完成。

| 文件名 | 上游源码版本 |
| --- | --- |
| `grpc.tar.gz` | gRPC 1.86.1 |
| `pb.tar.gz` | protobuf 35.1 |
| `absl.tar.gz` | Abseil 20260526.0 |
| `re2.tar.gz` | RE2 2025-11-05 |
| `cares.tar.gz` | c-ares 1.34.8 |
| `openssl.tar.gz` | OpenSSL 3.6.5 |

将 `BUILD` 设为仓库外的全新私有目录。c-ares 和 OpenSSL 在本地编为静态库。OpenSSL 使用系统 Perl 和 make。c-ares 使用兼容旧系统的管道实现，避免新 SDK 误选仅 macOS 27 提供的 `pipe2`。

```sh
umask 077
cmake -S ports/macos/next-display -B "$BUILD" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_OSX_SYSROOT="$(xcrun --sdk macosx --show-sdk-path)" \
  -DND_ARCHIVES="$ND_ARCHIVES" -DND_PROTO="$ND_PROTO"
cmake --build "$BUILD" --target NextDisplay -j 8
codesign --verify --deep --strict "$BUILD/NextDisplay.app"
BIN="$BUILD/NextDisplay.app/Contents/MacOS/NextDisplay"
otool -L "$BIN"
xcrun vtool -show-build "$BIN"
shasum -a 256 "$BIN" "$BUILD/generated/controller.pb"
```

CMake 为配置阶段和 Ninja 生成的构建命令固定归档时间与构建时间。C/C++ 使用 `-ffile-prefix-map`，Swift 使用 `-file-prefix-map`，OpenSSL 在单独目录使用相对源码路径。Swift 和 OpenSSL 使用所选的 `CMAKE_OSX_SYSROOT`。每次构建都用 [VerifyGenerated.cmake](VerifyGenerated.cmake) 对照 N0b 的五项 SHA-256，覆盖含依赖的描述符、两份 C++ 源码和两份头文件。生成命令与依赖版本见 [CMakeLists.txt](CMakeLists.txt) 和 [Offline.cmake](Offline.cmake)。复核可在另一个全新目录、同一 SDK 与工具链下重复构建并比较摘要。

产物为本机 ad-hoc 签名的 arm64 应用，第三方声明在包内 `Contents/Resources/Legal`。仅供本地验证。

## 连接和操作

### 独立会话

使用支持 [window_protocol=1](../../../tests/contracts/window/v1/README.md) 的 Manager。由 Manager 在完成无头启动和租约验证后通过 NSWorkspace 拉起窗口。安装时 `NextDisplay.app`、`ModAVD.app` 与 `tools/` 并列，控制端为 `tools/modavd`、`tools/modavd-manager` 或 Manager 应用。正式模式使用同团队 Developer ID。FlutterUI 只通过本地 HTTP API 请求开窗。

本地 ad-hoc 安装须先核对来源，确认四个程序都可信，再运行 `python3 -B -I ports/macos/next_display.py --root "$INSTALL"`。更新任一程序后，关闭所有窗口，重新核对来源，加 `--replace` 重新登记。不要随包分发配对文件。单独联调仍可将窗口放在 CLI 同级，设置 `MODAVD_NEXT_DISPLAY=NextDisplay.app` 和 `MODAVD_NEXT_PEER_MANIFEST` 私有双向签名清单短标签。

从外置卷验证程序可能触发 macOS 可移动卷访问确认，导致其他控制端接管超时。可把程序安装到当前用户内置盘上的 `~/Library/Application Support/ModAVD/Manager.noindex/Next`（0700），在仅存数据的工作区创建指向该目录的 `.modavd-manager.noindex` 目录链接。由 FlutterUI 解析链接，或使用内置盘上的 CLI 加 `--root` 指向外置数据。

`start <i> --window` 只在授权生效后返回。CLI 退出不影响窗口，再次启动会激活原窗口。`window <i> show|hide|detach` 可显示、隐藏或关闭，关窗保留客体。`stop <i>` 先尝试撤权，再走原有同步关机流程。配套 Manager 会核对 HostIME APK、验证输入法服务，再把当前会话的专用连接交给窗口。⌘I 切到文字输入后可以直接提交中文。未安装或未获授权时会显示提交失败，保留 ASCII 输入，不读取剪贴板。

### 窗口操作

菜单和状态随系统语言显示中文或英文。窗口变窄时，次要按钮收起，仍可使用“模拟器”菜单。

| 操作 | 方式 |
| --- | --- |
| 滑动、缩放 | 滚轮或触控板滚动映射为单指滑动。双指捏合或按住 Option 滚动可缩放。 |
| 按键映射 | ⌘K 后把指针移至画面中的目标位置，再按英文字母或数字。Esc 取消。最多同时绑定七个键，重复绑定可改位置。映射只保存在当前窗口，文字输入时暂停。 |
| 音量、旋转 | ⌘− 和 ⌘= 调整音量，⌘] 向右旋转模拟设备。内容是否转向由 Android 和应用决定。 |
| 截图 | ⌘S 从窗口当前的 RGBA 纹理生成 PNG。确认保存前不会写入文件。截图中没有工具栏、按键提示或桌面。 |
| 帧率 | ⇧⌘F 在当前窗口切换最近一秒由 Metal 呈现的新帧数。配套 Manager 的 `set <i> --show-window-fps on` 对下次新开窗口生效。静止画面可能是零。 |

### 原型入口

由可信的本地测试启动器核实目标进程与端口归属后，以 `--attach` 启动包内可执行文件。父进程把匿名管道接到标准输入，依次写入十进制端口和凭据原值，每行以 LF 结束。仅接受回环地址的测试端口 21002 和 21102。不要通过命令行、环境变量、文件或日志传递凭据。加上 `--supervised` 时，启动器保持写端打开，关闭写端产生 EOF 才请求窗口退出，普通字节不触发退出。受管启动仅在首次就绪之前报告连接错误或首帧超时。就绪后的重连状态由窗口显示。直接双击只显示未连接窗口。这些管道入口保留给原测试工具，独立会话使用另一套鉴权和保活流程。

- 连接时检查 `getStatus`，并要求无凭据和错误凭据的请求都返回未认证。画面通道上限为 12 MiB，控制通道为 1 MiB。
- 显示器 0 的 RGBA8888 图像从左上角开始，逐行紧密排列。每次重连以新流首帧建立序号基线。窗口按 backing 像素中心采样，剔除黑边后逆旋转到自然面板，顺时针 0°、90°、180°、270° 的枚举依次为 0、3、2、1。
- 1080 × 1920 使用原像素。若 `getDisplayConfigurations` 确认主面板为 1080 × 2400 或横向等价尺寸，则请求长边不超过 1920 的等比画面，允许缩放后的短边有不足一个像素的取整偏差，按实际返回尺寸呈现，输入还原到原面板。无法确认时请求原像素。单边至多 2400，总像素至多 2,592,000。
- 鼠标、映射按键和手势共用十个触点。松手、拖出画面、失焦、几何变化和不活动帧都会释放相关触点。按下 Command 时释放已按住的普通键，保留仍按下的 Shift、Option 和 Control。⌘R 重连，⌘0 适应画面，⌘[ 返回，⌘1 回主屏幕。
- 旧的 `--attach` 测试入口没有配套的 HostIME 通道。⌘I 切换按键和文字输入，预编辑留在本机，默认只提交可打印 ASCII。
- 只有同时配置 `ND_TESTING=ON` 和 `ND_EXPERIMENTAL_CLIPBOARD=ON` 才编入非 ASCII 剪贴板实验。N11 回读可能错误地返回空串，粘贴及清理可能覆盖客体原有内容。仅在允许丢弃剪贴板的隔离客体显式启用。
- 关窗只断开客户端。模拟器仍由原启动器在私有 ADB 端口先执行 `shell sync`，再执行 `emu kill`，并核查进程、端口与锁。

## 线程和所有权

[Bridge.h](Bridge.h) 是本机进程内 ABI。生命周期操作串行执行。触点与按键按顺序发送，文字和方向探测在另一条队列执行。重连和关闭先停止接受新输入，再异步等待释放与在途 RPC。主线程不阻塞等待清理。读帧通知在锁外执行，只唤醒主线程。回调上下文保留至 `nd_close` 返回，每次成功的 `nd_take` 都须配对一次 `nd_release`。调用方与库须使用一致的 `ND_TESTING` 定义。

## 验证

```sh
python3 -B -I tests/macos/test_next_display.py
cmake -S ports/macos/next-display -B "$BUILD" -DND_TESTING=ON
cmake --build "$BUILD" --target NextDisplay -j 8
"$BUILD/NextDisplay.app/Contents/MacOS/NextDisplay" --probe
"$BUILD/NextDisplay.app/Contents/MacOS/NextDisplay" --probe --fail-setup
```

macOS CI 对默认版和测试版做 Swift 类型检查，并运行[投影与回放测试](../../../tests/macos/test_next_display.py)。[B3.2 样例](../../../tests/contracts/window/v1/replay.json)的 31 个事件使用实际帧判定、投影和首帧时钟。独立进程测试运行真实监听器，以模拟的 gRPC 客户端核验双向身份、只读 FD、掉回执、等待首帧时的并发撤权、重连、心跳失效和同编号双根隔离。[清单](../../../tests/contracts/window/v1/manifest.json)记录引擎、协议版本与样例、协议和描述符的摘要。修改样例时先让接收端兼读新版。

[控制配置](../../../tests/contracts/window/v1/control.json)定义 CLI 与窗口的签名角色、N11 版本和输入锁前缀。构建从[摘要](../../../tests/contracts/window/v1/manifest.json)读取构建号、协议文件和描述符的 SHA-256。窗口超时只计入宿主清醒的时间。唤醒后若心跳流已断开，窗口仍会关闭，可用 `window <i> show` 重新连接。

将 `MANAGER` 指向配套 Manager 仓库，`BUILD` 指向本次构建目录。跨仓检查只读取对端的 JSON 契约与文档。Manager 的原生测试将契约与编译后的常量比对。`ND_DISPLAY_APP` 可选，用于核验实际窗口包的 Info.plist 和签名标识。

```sh
(cd "$MANAGER" && CGO_ENABLED=1 go test ./internal/displayproto)
ND_MANAGER_SOURCE="$MANAGER" ND_DISPLAY_APP="$BUILD/NextDisplay.app" \
  python3 -B -I tests/macos/test_next_display.py WindowManifestTests
```

`--probe` 需要可见桌面，使用合成帧，不连接客体。鼠标测试从窗口中的画布矩形生成事件，检查左上角按下、拖至右下角、松手以及拖出画布释放触点。事件位置独立于输入端的像素换算。探针还验证修饰键交叠按放、Command 快捷键释放、过期输入回调、纹理槽耗尽、分配失败和静态帧重绘次数上限，随后通过与连接模式相同的上传路径提交 44 帧。`--fail-setup` 注入初始化失败，预期报告 `metal_setup` 后正常退出。

测试构建还接受 `--lab`，通过同一管道在交接后逐行接收[固定测试指令](../../../tests/macos/NextDisplayLab.swift)，如 `status`、`begin`、`end`、`close`。指令不含行尾最多 80 个 UTF-8 字节，超出时报告 `command_too_long` 并继续监听。

每次 `begin` 对应一次 `end`。结束时立即冻结采样区间，再等待 250 ms 收齐区间内的上屏回调。测量中或等待回调时再次开始会报告 `measurement_busy`，没有进行中的测量时结束会报告 `not_measuring`。默认构建不编入这些入口。

## 早期隔离原型记录

以下数据来自本轮修改之前，中文提交使用当时开启的剪贴板实验。

实机隔离原型采用 N11 37.1.11、P37 和 37.3.10 工具，测试了设置页、中文预编辑与提交、四向点按与拖动（72/72）、重连（24/24 首序号非零）。1× 为物理屏，2× 为离屏投影加客体事件核对。原始帧与 ADB 的 RGB 差异集中于圆角和开孔，最远内缩 101 px，Metal 逐像素回读没有新增差异。

在 1280 × 720 的受控运动页上，每轮预热 30 秒、测量 120 秒。测试页上下两处的帧号一致，且 `MTLDrawable.presentedTime` 为有限正值，才将该不同内容计入帧率。窗口 CPU 按单核 100% 计算，内存取采样峰值。

| 轮次 | 呈现 fps | P95 ms | 窗口 CPU | phys_footprint MiB |
| --- | ---: | ---: | ---: | ---: |
| 1 | 59.989 | 20.836 | 8.706% | 95.376 |
| 2 | 59.714 | 20.836 | 8.825% | 105.032 |
| 3（源帧率不足） | 58.824 | 20.836 | 8.602% | 89.579 |
| 4 | 59.824 | 20.836 | 9.007% | 94.720 |

三轮源帧率充分的测量满足窗口预算，暂不引入 MMAP。第 2 轮仍出现 270.870 ms 的最长间隔，原因未定位。实际游戏、物理 2× 屏、手工选择系统输入法候选词、跨进程签名互验和分发公证均未验证。
