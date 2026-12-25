# ModAVD 补丁

ModAVD 在 AOSP `emu-main-dev` 上改了三个仓库。每个目录是该仓库从 AOSP 基准到编译时分支头的完整 `git format-patch` 输出，按文件名顺序用 `git am --keep-cr` 回放。各版本用的目录：
`series.json` 的 `platforms` 按补丁文件名排序，一项对应一个补丁；取值是 `windows`、`macos`、`linux` 或 `all`。目录表的「平台」是这一列的汇总。
新一代引擎（`emu-main-next`）的补丁在 `next/` 下，基准和回放办法见文末「新一代引擎」一节，和下面经典引擎的各组互不相干。


| 版本 | qemu | gfxstream | Crashpad |
| --- | --- | --- | --- |
| 0.53.0（`Pkg.BuildId=0.53.0`） | qemu/0.53.0 | gfxstream/0.53.0 | crashpad/module-version22 |
| 0.51.0（`Pkg.BuildId=0.51.0`） | qemu/0.51.0 | gfxstream/0.50.0 | crashpad/module-version22 |
| 0.50.0（`Pkg.BuildId=0.50.0`） | qemu/0.50.0 | gfxstream/0.50.0 | crashpad/module-version22 |
| 0.49.0（`Pkg.BuildId=0.49.0`） | qemu/0.49.0 | gfxstream/0.44.0 | crashpad/module-version22 |
| 0.48.0（`Pkg.BuildId=0.48.0`） | qemu/0.48.0 | gfxstream/0.44.0 | crashpad/module-version22 |
| 0.47.0（`Pkg.BuildId=0.47.0`） | qemu/0.47.0 | gfxstream/0.44.0 | crashpad/module-version22 |
| 0.46.0（`Pkg.BuildId=0.46.0`） | qemu/0.46.0 | gfxstream/0.44.0 | crashpad/module-version22 |
| 0.45.0（`Pkg.BuildId=0.45.0`） | qemu/0.45.0 | gfxstream/0.44.0 | crashpad/module-version22 |
| 0.44.0（`Pkg.BuildId=0.44.0`；0.44.1 相同） | qemu/0.44.0 | gfxstream/0.44.0 | crashpad/module-version22 |
| 0.43.0（`Pkg.BuildId=0.43.0`） | qemu/0.43.0 | gfxstream/0.42.0 | crashpad/module-version22 |
| 0.42.0（`Pkg.BuildId=0.42.0`） | qemu/0.42.0 | gfxstream/0.42.0 | crashpad/module-version22 |
| 0.41.0（`Pkg.BuildId=mas-41`） | qemu/mas41 | gfxstream/mas41 | crashpad/module-version22 |
| 0.40.0（`Pkg.BuildId=mas-40`） | qemu/mas40 | gfxstream/mas38 | crashpad/module-version22 |
| 0.39.0（`Pkg.BuildId=mas-39`；0.39.1 相同） | qemu/mas39 | gfxstream/mas38 | crashpad/module-version22 |
| 0.38.0（`Pkg.BuildId=mas-38`；0.38.1、0.38.2 相同） | qemu/mas38 | gfxstream/mas38 | crashpad/module-version22 |
| 0.37.0（`Pkg.BuildId=mas-37`；0.37.1 相同） | qemu/mas37 | gfxstream/mas37 | crashpad/module-version22 |
| 0.36.0（`Pkg.BuildId=mas-36`） | qemu/mas36 | gfxstream/mas35 | crashpad/module-version22 |
| 0.35.0（`Pkg.BuildId=mas-35`） | qemu/mas35 | gfxstream/mas35 | crashpad/module-version22 |
| 37.2.10-mas32（`Pkg.BuildId=mas-32`；0.32.1 相同） | qemu/mas32 | gfxstream/fixq28 | crashpad/module-version22 |
| 37.2.10-mas30（`Pkg.BuildId=mas-30`） | qemu/fixq30 | gfxstream/fixq28 | crashpad/module-version22 |

| 目录 | AOSP 仓库 | 基准（AOSP 公开提交） | 补丁数 | 平台 | 回放后的树 = 编译时分支头 | 许可证 |
| --- | --- | --- | --- | --- | --- | --- |
| `qemu/0.53.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 194 | windows / all | `46d6199d5a37e570ccf12e0ff0f68d35b20ff8ff` | 按所改文件，见下文：100 个 GPL-2.0，48 个 Apache-2.0，46 个两者都有；0055、0120 里的图片另见下文 |
| `qemu/0.51.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 187 | windows / all | `9600156de312ea416edf6599599bc6ddabdd2a85` | 按所改文件，见下文：100 个 GPL-2.0，45 个 Apache-2.0，42 个两者都有；0055、0120 里的图片另见下文 |
| `qemu/0.50.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 174 | windows / all | `0bb4740bed7f55216dc7e5a681f33d7fe9efe54f` | 按所改文件，见下文：98 个 GPL-2.0，42 个 Apache-2.0，34 个两者都有；0055、0120 里的图片另见下文 |
| `qemu/0.49.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 163 | windows / all | `9e27e869f6b621540f3356965654d0f7e8ed8ca4` | 按所改文件，见下文：96 个 GPL-2.0，37 个 Apache-2.0，30 个两者都有；0055、0120 里的图片另见下文 |
| `qemu/0.48.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 162 | windows / all | `f577914eed041d61b7d47df466af68f2a66a5109` | 按所改文件，见下文：96 个 GPL-2.0，36 个 Apache-2.0，30 个两者都有；0055、0120 里的图片另见下文 |
| `qemu/0.47.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 160 | windows / all | `46794c87038faf944eb7dc0273278ecc159051e9` | 按所改文件，见下文：96 个 GPL-2.0，34 个 Apache-2.0，30 个两者都有；0055、0120 里的图片另见下文 |
| `qemu/0.46.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 153 | windows / all | `6421548c3ed57aa7166db3f215b4e3608f350f88` | 按所改文件，见下文：96 个 GPL-2.0，31 个 Apache-2.0，26 个两者都有；0055、0120 里的图片另见下文 |
| `qemu/0.45.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 149 | windows / all | `6d2413f65d87349e54c6ddb40565e98b1430d5b9` | 按所改文件，见下文：93 个 GPL-2.0，30 个 Apache-2.0，26 个两者都有；0055、0120 里的图片另见下文 |
| `qemu/0.44.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 137 | windows / all | `209af5edbbb2bbf72c102ba17608ac13c018aab4` | 按所改文件，见下文：87 个 GPL-2.0，27 个 Apache-2.0，23 个两者都有；0055、0120 里的图片另见下文 |
| `qemu/0.43.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 116 | windows / all | `30139c404f59c9f312292466c2fc5fcc65efeae0` | 按所改文件，见下文：73 个 GPL-2.0，24 个 Apache-2.0，19 个两者都有；0055 里的图片另见下文 |
| `qemu/0.42.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 110 | windows / all | `0bb19e599a66c71d0ffbbbdadad52c1c12c9c5b1` | 按所改文件，见下文：73 个 GPL-2.0，23 个 Apache-2.0，14 个两者都有；0055 里的图片另见下文 |
| `qemu/mas41` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 105 | windows / all | `60c619f9ecfe01ccde23907b04d92bdb3fb7643e` | 按所改文件，见下文：73 个 GPL-2.0，20 个 Apache-2.0，12 个两者都有；0055 里的图片另见下文 |
| `qemu/mas40` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 101 | windows / all | `5d99d72b2b08f35249d66d929ee4277accd533f7` | 按所改文件，见下文：71 个 GPL-2.0，19 个 Apache-2.0，11 个两者都有；0055 里的图片另见下文 |
| `qemu/mas39` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 98 | windows / all | `ac8b73bd8bb327cf875f4570d0c644825bc16eef` | 按所改文件，见下文：71 个 GPL-2.0，18 个 Apache-2.0，9 个两者都有；0055 里的图片另见下文 |
| `qemu/mas38` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 95 | windows / all | `caab5653c46bdf480a5eb1dac15816bd00014711` | 按所改文件，见下文：68 个 GPL-2.0，18 个 Apache-2.0，9 个两者都有；0055 里的图片另见下文 |
| `qemu/mas37` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 80 | windows / all | `3419edeb1ee3f69c4a12c4215aba032d3bee4c57` | 按所改文件，见下文：60 个 GPL-2.0，14 个 Apache-2.0，6 个两者都有；0055 里的图片另见下文 |
| `qemu/mas36` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 65 | windows / all | `a46fc099df1403d982c601f2f53329e8332a2f6a` | 按所改文件，见下文：46 个 GPL-2.0，13 个 Apache-2.0，6 个两者都有；0055 里的图片另见下文 |
| `qemu/mas35` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 60 | windows / all | `a1e36334f096ce5268a7df2b750f1a4a09b83c52` | 按所改文件，见下文：43 个 GPL-2.0，11 个 Apache-2.0，6 个两者都有；0055 里的图片另见下文 |
| `qemu/mas32` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 57 | windows / all | `bc694d86d778732785a75364479fc03fad0250bc` | 按所改文件，见下文：42 个 GPL-2.0，11 个 Apache-2.0，4 个两者都有；0055 里的图片另见下文 |
| `qemu/fixq30` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 55 | windows / all | `5aedc70819651ef386cef810afa6c2be3c028467` | 按所改文件，见下文：40 个 GPL-2.0，11 个 Apache-2.0，4 个两者都有；0055 里的图片另见下文 |
| `gfxstream/0.53.0` | `platform/hardware/google/gfxstream` | `04d0287b04f72d908c621a919fa2ea5c563b1a66` | 117 | windows / all | `0b2a56cca37d7f0d5c397dfe774491e2b9bcd3e7` | Apache-2.0（0107、0112 重新生成的 `Etc2RGB8_2D.inl`、`Etc2RGBA8_2D.inl` 和几个着色器源文件没有文件头，按仓库 `LICENSE` 属 Apache-2.0） |
| `gfxstream/0.50.0` | `platform/hardware/google/gfxstream` | `04d0287b04f72d908c621a919fa2ea5c563b1a66` | 114 | windows / all | `88bf49bccc53688557110a87a6ae8bcbba469d6c` | Apache-2.0（0107、0112 重新生成的 `Etc2RGB8_2D.inl`、`Etc2RGBA8_2D.inl` 和几个着色器源文件没有文件头，按仓库 `LICENSE` 属 Apache-2.0） |
| `gfxstream/0.44.0` | `platform/hardware/google/gfxstream` | `04d0287b04f72d908c621a919fa2ea5c563b1a66` | 104 | windows / all | `dd2cde1fa0f908f72a3d4dce6402a77780555985` | Apache-2.0 |
| `gfxstream/0.42.0` | `platform/hardware/google/gfxstream` | `04d0287b04f72d908c621a919fa2ea5c563b1a66` | 45 | windows / all | `baf0fd5600360307fe799083118d214dadf1b4be` | Apache-2.0 |
| `gfxstream/mas41` | `platform/hardware/google/gfxstream` | `04d0287b04f72d908c621a919fa2ea5c563b1a66` | 43 | windows / all | `32813e91da98b992967b78496b895f69e96a4bf3` | Apache-2.0 |
| `gfxstream/mas38` | `platform/hardware/google/gfxstream` | `04d0287b04f72d908c621a919fa2ea5c563b1a66` | 42 | windows / all | `eb1565574a7ab64457ae0f6794ad0cb6a8b76726` | Apache-2.0 |
| `gfxstream/mas37` | `platform/hardware/google/gfxstream` | `04d0287b04f72d908c621a919fa2ea5c563b1a66` | 25 | windows / all | `2afcb7b95a3011a3858ce0b813b215e0be21c1be` | Apache-2.0 |
| `gfxstream/mas35` | `platform/hardware/google/gfxstream` | `04d0287b04f72d908c621a919fa2ea5c563b1a66` | 23 | windows / all | `28437bb6c4b3fdef705d1919813467af465a718d` | Apache-2.0 |
| `gfxstream/fixq28` | `platform/hardware/google/gfxstream` | `04d0287b04f72d908c621a919fa2ea5c563b1a66` | 22 | windows / all | `d027890c4799a8537ce1e981fec784a99a269ade` | Apache-2.0 |
| `crashpad/module-version22` | `platform/external/crashpad` | `dd7db6790d73210abaef36a04f2a2bd52cf22b89` | 1 | windows | `377d2d398368c38d43f4ecbca084c89a68c10530` | Apache-2.0 |
| `window/qemu/0.59.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 247 | windows / all | `0aba71b44b8d15a803e894630f6d98ebcaded65f` | 0.58.0 的 222 份补丁，加拖放、快捷设置、转屏、滚轮、第二批性能、输入法核对、F11 全屏和关窗收尾共 25 份；保留原作者和许可证 |
| `window/qemu/0.58.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 222 | windows / all | `4afb2ca186ca0a5f4e83e121dc2f8941133ffa3b` | 0.56.0 的 209 份补丁，加按键映射修复 6 份、新标题栏 3 份、窗口性能 4 份；保留原作者和许可证 |
| `window/qemu/0.56.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 209 | windows / all | `18e9acf7eb071c51fc0ef6a37422844adc0d02ca` | 0.55.0 的 208 份补丁加标题栏音量与媒体静音；保留原作者和许可证 |
| `window/qemu/0.55.0` | `platform/external/qemu` | `f0c183f1cc7456ecd6f3607f2f47893768ae4334` | 208 | windows / all | `add40401fcce55cd0fe899549ac25807bc77ba61` | 原 194 份加 14 份 Windows 窗口补丁；保留逐件原许可证和作者 |


## 平台判断和待实测

补丁平台按实际改动的文件标注。Windows 专用改动标为 `windows`，明确跨平台的改动标为 `all`；同一系列同时含两类时，目录表汇总为 `windows / all`。

以下判断仍需在对应平台实测后确认，先保留在清单中：
- QEMU 的 0035（气球空闲页上报）：非 Windows 走 QEMU 原有的 madvise 路径，HVF 下内存是否真的还给系统要测。
- QEMU 的 0060（宿主输入法的窗口文字模式）：本地事件过滤要补别的平台的实现。
- QEMU 的 0042、0043（CUDA 媒体解码）：只在有 CUDA 的平台上有意义。
- gfxstream 中涉及 Vulkan、GuestVulkanOnly 或 Vulkan 内存分配的补丁，先按 `all` 记录；mac 上底层是 MoltenVK，留待对应平台回归。

以后的补丁照现有习惯用标题前缀标平台：Windows 专用的用 `whpx:`、`file-win32:` 这类，mac 专用的用 `hvf:`、`macos:`；`incoming/<主题>` 的主题名也带上平台。

- `qemu/0.53.0` 的 0001–0187 与 `qemu/0.51.0` 是同一批提交（补丁文件头里的序号不同），0188–0194 是 0.53.0 新增的，0188–0193 来自外部贡献者的 `incoming/` 补丁（收录自 `incoming/windows-keymap-sequence-drag`、`windows-socket-inheritance`、`fishtank-exit-on-engine-stop`、`fishtank-rotate-adb-port`、`fishtank-ime-peer-verify`、`windows-fishtank-app-tabs`，保留原作者）：按键映射编辑器里没选中的连续点按只在首个点按位置显示键名，点它选中对应步骤，拖动时预览落点、松开鼠标再写进草稿（ModAVD/ModAVD#483）（0188），Windows 上屏幕方向监听器连续三次准备不了子进程的句柄继承列表就停止监听，不再每 5 秒起一个注定失败的进程，普通的 adb 断开照旧重连，用户按旋转按钮保存方向时每次照常试一次（ModAVD/ModAVD#535）（0189），新引擎的窗口程序 fishtank 按发现文件打开引擎进程句柄，引擎进程一退出就自行干净退出，不再等管理器 10 秒后按 PID 强杀；独立窗口的退出由新的 `DecoupledExitPolicy` 仲裁，非主动退出只认引擎进程确实退出，主动关机保留原有的 gRPC 通道探活兜底（ModAVD/ModAVD#598）（0190），旋转、音量按钮和屏幕方向监听统一按 `-adb-server-port`、`ANDROID_ADB_SERVER_PORT` 解析私有 adb 服务器端口并给 adb 命令带上 `-P`，只给了 `-adb-server-port` 启动的 fishtank 标题栏按钮不再变灰，明确给出不可用的端口或默认的 5037 时不退回环境变量（ModAVD/ModAVD#622）（0191），fishtank 和客体输入法握手时，先经同一个私有 adb 服务器用 root 核对 `@modavd_ime` 抽象套接字的所有者都是 `org.modavd.ime`，核不过、没有 root 或超时就关掉连接，不把宿主输入的文字发给它（ModAVD/ModAVD#600）（0192），Windows 上新引擎的 fishtank 窗口加应用标签：按实例和私有 adb 端口监听 Android 任务（30 秒兜底），用应用的真实图标切换、关闭应用，标题栏仍显示实例名，经典引擎的窗口不变（ModAVD/ModAVD#609）（0193）；0194 由维护者做（收录自 `incoming/windows-adb-unicode-temp`）：Windows 上临时目录和 adb 探测用的临时文件按 UTF-8 / 宽字符路径建，用户名或 TMP、TEMP 含中文时模拟器和窗口程序不再误报找不到 adb（ModAVD/ModAVD#648）。
- `gfxstream/0.53.0` 的 0001–0114 与 `gfxstream/0.50.0` 是同一批提交（补丁文件头里的序号不同），0115–0117 是 0.53.0 新增的，来自外部贡献者的补丁（收录自 `incoming/gfxstream-astc-capabilities`、`gfxstream-lazy-buffer`、`gfxstream-display-memory`，保留原作者）：没有 BC3 备选格式的 ASTC 和 ETC2 模拟压缩纹理也走同一组 32 位、64 位格式能力限制，64 位结果保留高位、照旧按支持的扩展筛选（0115），带初值的 GLES 缓冲区宿主副本分配后立即写满，不再先清零，没有初值的照旧推迟分配（0116），共享颜色缓冲新建的图像导入成功、却没法用帧缓冲清零时改成逐行上传零值，不读内容未定义的原图，两种初始化都失败才放弃共享（0117）（ModAVD/ModAVD#555）。
- 0.53.0 的 Crashpad 补丁和已发布的 `crashpad/module-version22` 是同一批提交（基准、分支头都相同），沿用这个目录；0.53.0 清单注释里写的也是这个目录。
- `qemu/0.51.0` 的 0001–0174 与 `qemu/0.50.0` 是同一批提交（补丁文件头里的序号不同），0175–0187 是 0.51.0 新增的，都是维护者为新引擎（ModAVD/ModAVD#576）的窗口程序 fishtank 和窗口关机路径做的：引擎退出后窗口立即结束关机等待（0175）；安全关机时把整条客体命令作为一个参数交给 `adb shell`，Windows 上 `sync && getprop …` 不再被宿主命令行拆开（0176）；关机路径显式指定 adb 服务器端口（0177）；fishtank 的 gRPC 服务端口默认由系统分配（0178），只监听本机回环地址（0180）；没有 adb 端口退出时如实说明引擎仍在运行（0179）；窗口缩小显示时用滤波缩放，不再取最近邻（0181）；窗口按自己的大小缩放客体画面再 1:1 画出（0182）；窗口初始大小按客体像素 1:1，不再按屏幕密度缩到三分之二（0183），新开窗口按它要出现的那块屏幕的密度算初始大小（0184）；主窗口用共享内存取原尺寸画面（0185）；首次显示前按保存位置选定窗口所在的屏幕（0186）；经实例专用的 adb 长连接接入客体里的宿主输入法（0187）。
- 0.51.0 的 gfxstream 补丁和已发布的 `gfxstream/0.50.0` 是同一批提交（基准、分支头都相同），沿用这个目录；0.51.0 清单注释里写的也是这个目录。
- 0.51.0 的 Crashpad 补丁和已发布的 `crashpad/module-version22` 是同一批提交（基准、分支头都相同），沿用这个目录；0.51.0 清单注释里写的也是这个目录。
- `qemu/0.50.0` 的 0001–0163 与 `qemu/0.49.0` 是同一批提交（补丁文件头里的序号不同），0164–0174 是 0.50.0 新增的，其中 0164–0173 来自外部贡献者和维护者的 `incoming/` 补丁（收录自 `incoming/virtio-blk-discard-alignment`、`windows-socket-inheritance`、`windows-portrait-first-window`、`windows-keymap-tap-hints`、`windows-graphics-pools`、`windows-keymap-output-capabilities`、`adb-startup`、`windows-gpu-startup`，保留原作者）：virtio-blk 按设备配置把磁盘回收粒度（discard_sector_alignment）报告给客体，粒度没给、为零或不是逻辑块大小的整数倍时沿用逻辑块大小，旧数据盘和没开 discard 的设备照旧（ModAVD/ModAVD#408）（0164），Windows 上创建套接字时禁止子进程继承并保留重叠 I/O，接受连接后先清掉继承标志，覆盖 ADB、控制台和 QEMU 的套接字入口，避免子进程拖住已关闭的连接（ModAVD/ModAVD#400）（0165），保存屏幕方向的进程和监听屏幕方向的 adb 只继承标准句柄（ModAVD/ModAVD#400）（0166），竖屏实例从第一次显示窗口起就竖排：开机动画在实例的横向画布里保持正立，窗口和标题栏按保存的方向和目标显示器的可用区域摆放，开机时可用快捷键缩放，安卓首次报告竖屏时只调整框内画面（ModAVD/ModAVD#421）（0167），按键映射里没选中的单次宏在第一个点按位置显示按键，选中后显示各点按的编号（ModAVD/ModAVD#483）（0168），环形缓冲区冷启动时先映射 1 MiB、手动保存时补零，共享的图形缓冲池按首个小请求和剩余预算分配，降低提交内存（ModAVD/ModAVD#404）（0169），支持把 Android Escape 映射到按键，并向窗口按键映射报告输出能力，多键同时按住时松开最后一个才释放（0170），开机时每个候选 adb 路径只探测一次协议版本，找不到匹配服务端的版本时取第一个最高版本（ModAVD/ModAVD#537）（0171），显卡信息一致时先用 DXGI 枚举适配器来缩短开机探测，远程会话、混合显卡和查询失败仍走 D3D9（ModAVD/ModAVD#537）（0172），补小竖窗和非整数缩放时最小比例例外的单元测试（ModAVD/ModAVD#421）（0173）；0174 是维护者自己的补丁：模拟器窗口标题栏去掉截图按钮，Ctrl+S 照旧截图，没存上时在窗口的消息层提示，完整工具栏照旧保留截图按钮（ModAVD/ModAVD#551）。
- `gfxstream/0.50.0` 的 0001–0104 与 `gfxstream/0.44.0` 是同一批提交（补丁文件头里的序号不同），0105–0114 是 0.50.0 新增的，来自外部贡献者的补丁（收录自 `incoming/windows-gfxstream-readback`、`gfxstream-etc2`、`gfxstream-lazy-buffer`、`gfxstream-display-memory`、`gfxstream-astc-capabilities`，保留原作者）：Windows 上拷贝 1080p 及以上的画面时，回读线程和线程池任务分段处理，线程池忙时回读线程独自拷完（ModAVD/ModAVD#485）（0105），带窗口时先提交主屏回读、再把画面交给窗口，避免映射出的像素混入前几帧（ModAVD/ModAVD#485）（0106），重新生成两条二维 ETC2 解码管线的着色器，减少显存占用（ModAVD/ModAVD#404）（0107），没有初值的 GLES 缓冲区等到需要时再分配宿主副本（ModAVD/ModAVD#254）（0108），快速复制颜色缓冲时只保留主纹理（ModAVD/ModAVD#404）（0109），原生呈现时只给需要 CPU 回读的交换链图像分配中转缓冲（ModAVD/ModAVD#404）（0110），统一缓冲区宿主副本的分配和释放（ModAVD/ModAVD#254）（0111），解码着色器构建脚本改用实际的源文件和输出名称（ModAVD/ModAVD#404）（0112），共享颜色缓冲先在显卡上清零、按需分配 Vulkan 暂存区（ModAVD/ModAVD#404）（0113），按宿主能力报告 ASTC 格式特性，区分自动回退和显式设置（0114）。
- 0.50.0 的 Crashpad 补丁和已发布的 `crashpad/module-version22` 是同一批提交（基准、分支头都相同），沿用这个目录；0.50.0 清单注释里写的也是这个目录。
- `qemu/0.49.0` 的 0001–0162 与 `qemu/0.48.0` 是同一批提交（补丁文件头里的序号不同），0163 是 0.49.0 新增的，来自外部贡献者的补丁（收录自 `incoming/windows-keymap-sequence-editor`，保留原作者）：按键映射编辑器里能在模拟器画面上新建和编辑连续点按，逐步取点，插入点按或等待，调整每步时长和顺序、重新取点、移除步骤，选中时在画面上标出各步的位置，步数和总时长的上限照旧（最多 64 步、总时长不超过 60 秒），方案里的连续点按不合法时提示删掉这个控件或改正方案（ModAVD/ModAVD#402）（0163）。
- 0.49.0 的 gfxstream 补丁和已发布的 `gfxstream/0.44.0` 是同一批提交（基准、分支头都相同），沿用这个目录；0.49.0 清单注释里写的也是这个目录。
- 0.49.0 的 Crashpad 补丁和已发布的 `crashpad/module-version22` 是同一批提交（基准、分支头都相同），沿用这个目录；0.49.0 清单注释里写的也是这个目录。
- `qemu/0.48.0` 的 0001–0160 与 `qemu/0.47.0` 是同一批提交（补丁文件头里的序号不同），0161–0162 是 0.48.0 新增的，来自外部贡献者的两个补丁（收录自 `incoming/boot-cancel-shutdown`、`incoming/windows-keymap-sequence`，保留原作者）：安卓还没开机完成时关闭模拟器窗口，先同步、再由 init 关机，不再等安卓框架的电源服务、到 35 秒超时才退出；已经开机完成或读不到开机状态时照旧请安卓框架关机（ModAVD/ModAVD#399）（0161），按键映射加单次宏：一个按键按顺序点按多个位置，步骤之间可以等待，最多 64 步、总时长不超过 60 秒，编辑器里显示为「连续点按」（ModAVD/ModAVD#402）（0162）。
- 0.48.0 的 gfxstream 补丁和已发布的 `gfxstream/0.44.0` 是同一批提交（基准、分支头都相同），沿用这个目录；0.48.0 清单注释里写的也是这个目录。
- 0.48.0 的 Crashpad 补丁和已发布的 `crashpad/module-version22` 是同一批提交（基准、分支头都相同），沿用这个目录；0.48.0 清单注释里写的也是这个目录。
- `qemu/0.47.0` 的 0001–0153 与 `qemu/0.46.0` 是同一批提交（补丁文件头里的序号不同），0154–0160 是 0.47.0 新增的：带窗口的实例在模拟器进程里按实例的按键方案把键盘、鼠标变成客体的触点、摇杆和返回 / Home，触点归属和焦点都在模拟器里处理（ModAVD/ModAVD#405）（0154），精简标题栏加按键映射按钮，在游戏画面上放置、拖动控件，录入键鼠组合，编辑器带草稿、撤销重做、保存并启用和可调透明度的鼠标穿透提示（0155），方案存不回实例时另存成独立快照，并能恢复草稿里的方案（0156），导入的雷电方向盘保留它自己的动作，普通摇杆照旧即时移动（0157），另存独立快照时可以选在副本里启用映射（0158），运行提示跟着客体画面移动、缩放，在 GPU 原生子窗口上面也看得见，编辑器出错后能找回没存的改动（0159），共享内存截图默认改在渲染线程上同步拷贝，复制线程在 0.46.0 回归里仍漏过约 0.2 % 的撕裂帧，同步拷贝 3601 次截图一次都没有，`ANDROID_EMU_SHM_SYNC_COPY=0` 退回复制线程，开机日志写用的是哪种（ModAVD/ModAVD#431）（0160）。
- 0.47.0 的 gfxstream 补丁和已发布的 `gfxstream/0.44.0` 是同一批提交（基准、分支头都相同），沿用这个目录；0.47.0 清单注释里写的也是这个目录。
- 0.47.0 的 Crashpad 补丁和已发布的 `crashpad/module-version22` 是同一批提交（基准、分支头都相同），沿用这个目录；0.47.0 清单注释里写的也是这个目录。
- `qemu/0.46.0` 的 0001–0149 与 `qemu/0.45.0` 是同一批提交（补丁文件头里的序号不同），0150–0153 是 0.46.0 新增的：共享内存截图的帧号改成 seqlock 序号，写像素前变奇数、写完像素和时间戳再变偶数，共享内存帧头的 `fps` 最高位置 1 表示按这种方式写，截图库据此认出正在写的帧、不再读到撕裂的帧，帧头 24 字节布局不变（ModAVD/ModAVD#431）（0150），WHPX 在 CPUID 0x80000007 里给客体报不变 TSC，客体不再退回 hpet 时钟源，`ANDROID_EMU_WHPX_INVTSC=0` 关掉（ModAVD/ModAVD#439）（0151），宿主的 WHPX 提供不变 TSC、分区却没开时打开它，开机日志写是哪种情况（ModAVD/ModAVD#439）（0152），Windows 10 上也保留 XSAVE，客体能用 AVX，开机日志写 `WHPX: keeping XSAVE enabled`，`ANDROID_EMU_WHPX_KEEP_XSAVE=0` 关掉（ModAVD/ModAVD#439）（0153）。
- 0.46.0 的 gfxstream 补丁和已发布的 `gfxstream/0.44.0` 是同一批提交（基准、分支头都相同），沿用这个目录；0.46.0 清单注释里写的也是这个目录。
- 0.46.0 的 Crashpad 补丁和已发布的 `crashpad/module-version22` 是同一批提交（基准、分支头都相同），沿用这个目录；0.46.0 清单注释里写的也是这个目录。
- `qemu/0.45.0` 的 0001–0137 与 `qemu/0.44.0` 是同一批提交（补丁文件头里的序号不同），0138–0149 是 0.45.0 新增的：模拟器窗口跟着客体的显示方向转，应用用 `screenOrientation` 要求横屏时窗口转成横的、回到桌面再转回来（ModAVD/ModAVD#387）（0138），精简标题栏点旋转按钮以后把新方向存回实例的设置（ModAVD/ModAVD#384）（0139），开机时精简窗口的标题栏一直露出、窗口按钮保留，截图、旋转、返回、桌面这几个安卓操作暂时灰显、到安卓开机完成才可用（ModAVD/ModAVD#330、ModAVD/ModAVD#387）（0140），精简标题栏跟着管理器的浅色 / 深色主题变（`MODAVD_THEME`），关闭按钮悬停变红（ModAVD/ModAVD#386）（0141），默认不再显示按 Ctrl 出现的两指提示（设置里的开关还在）（ModAVD/ModAVD#340）（0142），`MODAVD_KEEP_GUEST_TIMEZONE=1` 时开机不再给客体发 `qemu.timezone`，用户在安卓里选的时区保留到下次开机（ModAVD/ModAVD#372）（0143），监视客体显示方向的 adb 子进程只继承标准输入输出，不再带着模拟器的 adb 端口套接字副本、让 `adb root` 永远等不到设备断开（ModAVD/ModAVD#387）（0144），虚拟盘删文件后能缩小（ModAVD/ModAVD#2）：从 QEMU 4.0 回移 virtio-blk 的 DISCARD / WRITE_ZEROES，给 /data 打开 discard（0145），Windows 上对虚拟盘文件的 discard 改成打洞，让宿主磁盘占用真的下降（0146），只在 /data 的覆盖层是 qcow2 v3 时才开 discard，旧的 v2 覆盖层不开，免得 trim 过的块读回穿透到底盘（0147），卡死检测默认只记录、不再结束进程：每个进程在单独线程里存一份不崩的转储，线程恢复时记一行并重新开始检测，`ANDROID_EMU_HANG_CRASH=1` 退回崩溃行为，`ANDROID_EMU_HANG_DUMP=0` 不存转储（ModAVD/ModAVD#352）（0148），Windows 上编译卡死检测的单元测试（0149）。
- 0.45.0 的 gfxstream 补丁和已发布的 `gfxstream/0.44.0` 是同一批提交（基准、分支头都相同），沿用这个目录；0.45.0 清单注释里写的也是这个目录。
- 0.45.0 的 Crashpad 补丁和已发布的 `crashpad/module-version22` 是同一批提交（基准、分支头都相同），沿用这个目录；0.45.0 清单注释里写的也是这个目录。
- `qemu/0.44.0` 的 0001–0116 与 `qemu/0.43.0` 是同一批提交（补丁文件头里的序号不同），0117–0137 是 0.44.0 新增的：无头实例（以及带 `-no-window` 的）主循环的唤醒事件不再由几个模拟器共用，一台正常关机以后其余无头实例的主线程不再空转（ModAVD/ModAVD#296）（0117），销毁图形上下文时消费端的通道满了也不再阻塞持着全局锁的 vCPU 线程（ModAVD/ModAVD#297）（0118），Windows 上块 I/O 线程池的空闲线程不再退出，NVIDIA OpenGL 驱动每退出一个线程会留下 72 KiB 的堆，进程提交的内存不再越涨越多（ModAVD/ModAVD#257）（0119），模拟器窗口和任务栏的图标换成 ModAVD 的角色头像（ModAVD/ModAVD#283）（0120），来自外部贡献者的两个补丁（收录自 `incoming/249-rotate-window-geometry`、`incoming/250-uia-window-name`，保留原作者）：精简窗口反复旋转时窗口不再每转一次缩 1–2 像素、位置不再漂移（ModAVD/ModAVD#249）（0121），精简窗口最小化时无障碍名称也用实例标题，不再变成 Emulator（ModAVD/ModAVD#250）（0122），为降内存（ModAVD/ModAVD#254）：Windows 上协程栈按需提交（0123），截图共享内存的逐帧拷贝挪到单独的线程、每分钟记一行拷贝统计（0124、0125），`GpuFrameBridge` 的两份整帧缓冲用到时才分配（0126），WHPX 上按需提交客体内存的原型，默认关、由 `ANDROID_EMU_LAZY_RAM` 打开（ModAVD/ModAVD#254）（0127–0137：客体只报告为空闲的块不提交，宿主拒绝提交时不在锁里、不在 vCPU 上等，让内核整块读写客体内存的路径先全部提交，异常处理遇到提交后又出错的访问时放弃，宿主侧线程等到 30 秒、60 秒时记日志，模拟宿主拒绝提交的测试开关，统计行、退出时的统计行）。
- `gfxstream/0.44.0` 的 0001–0045 与 `gfxstream/0.42.0` 是同一批提交（补丁文件头里的序号不同），0046–0104 是 0.44.0 新增的：ASG 消费端读完以后先自旋一会儿再睡，客体少发唤醒通知，默认 200 微秒、`ANDROID_EMU_ASG_AWAKE_SPIN_US=0` 关掉（ModAVD/ModAVD#285）（0046、0051），销毁消费端时等不到 Exit 的 RingStream 也能停下、消费端通道满了不再阻塞，并补了 RingStream 的单元测试（ModAVD/ModAVD#297）（0047–0050），为降内存（ModAVD/ModAVD#254）：Windows 上线程栈只保留不提交（0052），读回画面分步计时、记帧间隔（0053），拷贝和读回重叠以后下一次拷最新的一帧（0054），异步读回时不再分配回调用的整帧缓冲（0055），从上游 gfxstream 回移的 29 个提交（ModAVD/ModAVD#41）（0056–0084）：Vulkan、GLES 解码器的一批输入校验、边界检查和溢出修复，过滤上报的设备扩展和结构体，几处线程、锁和对象生命周期的修复，以及上游的编译和测试修复；其中 0083、0084 只摘了一部分，作者写维护者、说明里留着上游提交号，其余保留原作者，流缓冲和内存池（ModAVD/ModAVD#254）：收过大包以后 ReadBuffer 缩回去，BumpPool 的大块分配单独 malloc，空闲的 ASTC CPU 解码上下文释放掉，大的流缓冲记日志、每分钟记一行内存统计，大包接连来时留着大缓冲，以及审查后的几处跟进修复（0085–0093），GPU 模拟 ASTC 时按图片决定转不转成 BC3（ModAVD/ModAVD#254）（0094–0104）：`ANDROID_EMU_VK_ASTC_BC3=2` 只把单层 2D、普通采样的 ASTC sRGB 图片转成 BC3，其余照旧 RGBA8，转码着色器的读取限制在本 mip 层内，先查宿主显卡支持的特性、缺了就用 RGBA8，每分钟记一行 BC3 / RGBA8 的统计，加了编码算法的离线测试；默认就是 2，`=0` 退回全用 RGBA8。
- 0.44.0 的 Crashpad 补丁和已发布的 `crashpad/module-version22` 是同一批提交（基准、分支头都相同），沿用这个目录；0.44.0 清单注释里写的也是这个目录。
- `qemu/0.43.0` 的 0001–0110 与 `qemu/0.42.0` 是同一批提交（补丁文件头里的序号不同），0111–0116 是 0.43.0 新增的：最大化 / 还原按钮点过以后悬停高亮会消掉（ModAVD/ModAVD#214）（0111），精简窗口的标题栏加旋转按钮，在横屏和竖屏之间切换，窗口跟着转（ModAVD/ModAVD#225）（0112），开机时按 `hw.initialOrientation` 写回客体的 `user_rotation`、点 × 关机前先复位，按钮以初始方向为基准（0113），安卓开机完成前旋转按钮置灰，点击先写客体的 `user_rotation`、写成了才转窗口（0114），实例没有 `skin.name` 时自动生成的同尺寸皮肤保留 config 里的方向，竖屏实例的窗口一开始就是竖的（ModAVD/ModAVD#247）（0115），竖屏实例开机动画期间窗口先横着、动画结束再转成竖的，开机动画不再侧着（0116）。
- 0.43.0 的 gfxstream 补丁和已发布的 `gfxstream/0.42.0` 是同一批提交（基准、分支头都相同），沿用这个目录；0.43.0 清单注释里写的也是这个目录。
- 0.43.0 的 Crashpad 补丁和已发布的 `crashpad/module-version22` 是同一批提交（基准、分支头都相同），沿用这个目录；0.43.0 清单注释里写的也是这个目录。
- `qemu/0.42.0` 的 0001–0105 与 `qemu/mas41` 是同一批提交（补丁文件头里的序号不同），0106–0110 是 0.42.0 新增的：精简窗口的标题栏加截图按钮（存到图片文件夹，ModAVD/ModAVD#231）和音量按钮（只在开了声音时有，ModAVD/ModAVD#226）（0106），找到的 adb 协议版本都一样时不再每发一条命令都去问 adb server（0107），设媒体音量改走 `su`（0108），音量按钮改成唤起安卓系统自己的音量面板、不改音量，去掉 0106 自己画的音量条（0109），标题栏按钮去掉悬停提示、只留无障碍名称（0110）。
- `gfxstream/0.42.0` 的 0001–0043 与 `gfxstream/mas41` 是同一批提交（补丁文件头里的序号不同），0044–0045 是 0.42.0 新增的，来自外部贡献者的 ModAVD/ModAVD#209（收录自 `incoming/208-screenshot-cleanup`，保留原作者）：图形资源创建、释放失败时照样回收并分开记日志，补上截图读回的统计日志（0044），上下文绑定失败时只释放 CPU 侧的对象、不在别的上下文里删 GL 对象（0045）（ModAVD/ModAVD#208）。
- 0.42.0 的 Crashpad 补丁和已发布的 `crashpad/module-version22` 是同一批提交（基准、分支头都相同），沿用这个目录；0.42.0 清单注释里写的也是这个目录。
- `qemu/mas41` 的 0001–0101 与 `qemu/mas40` 是同一批提交（补丁文件头里的序号不同），0102–0105 是 mas-41 新增的：控制台命令 `event key <linux 键码> <0|1>`，按下、抬起模拟器键盘上的一个键（0102），截图共享没开起来时不再去注销没登记过的回调（0103），`screenrecord webrtc start` 失败时控制台回 KO、不让调用方空等（0104），精简窗口的标题栏加最大化 / 还原按钮（0105）。
- `gfxstream/mas41` 的 0001–0042 与 `gfxstream/mas38` 是同一批提交（补丁文件头里的序号不同），0043 是 mas-41 新增的：去掉一个 display 的回读回调时，这个 display 没登记过回调或回读线程没起来就直接返回，不再等一个不会来的应答（0043）。
- 0.41.0 的 Crashpad 补丁和已发布的 `crashpad/module-version22` 是同一批提交（基准、分支头都相同），沿用这个目录；mas-41 清单注释里写的也是这个目录。
- `qemu/mas40` 的 0001–0098 与 `qemu/mas39` 是同一批提交（补丁文件头里的序号不同），0099–0101 是 mas-40 新增的：带窗口的实例点标题栏就激活窗口、回到最前（0099），放开系统的最大化和贴边吸附、比例对不上时画面居中留黑边（0100），无头实例在 Windows 注销、重启、关机时先 sync、再让安卓关机，带窗口和无头共用抽出来的安全关机流程（0101）。
- 0.40.0 的 gfxstream 补丁和已发布的 `gfxstream/mas38` 是同一批提交（基准、分支头都相同），沿用这个目录；mas-40 清单注释里写的也是这个目录。
- 0.40.0 的 Crashpad 补丁和已发布的 `crashpad/module-version22` 是同一批提交（基准、分支头都相同），沿用这个目录；mas-40 清单注释里写的也是这个目录。
- `qemu/mas39` 的 0001–0095 与 `qemu/mas38` 是同一批提交（补丁文件头里的序号不同），0096–0098 是 mas-39 新增的：不用永久 cache 时，临时 cache 的同名 `.qcow2` 写层也登记进退出清理、正常退出时删掉（0096），Windows 上首尾相接的多段读写用原缓冲区一次读写、不复制（0097），`block/file-win32.c` 里那段说明跟着 0097 改写（0098）。
- 0.39.0 的 gfxstream 补丁和已发布的 `gfxstream/mas38` 是同一批提交（基准、分支头都相同），沿用这个目录；mas-39 清单注释里写的也是这个目录。
- 0.39.0 的 Crashpad 补丁和已发布的 `crashpad/module-version22` 是同一批提交（基准、分支头都相同），沿用这个目录；mas-39 清单注释里写的也是这个目录。
- `qemu/mas38` 的 0001–0080 与 `qemu/mas37` 是同一批提交（补丁文件头里的序号不同），0081–0095 是 mas-38 新增的：点 × 走安卓自己的关机，以及 Windows 结束会话、实例暂停时的关机处理（0081–0084），窗口标题用实例名、精简窗口自画标题栏（0085–0088），打开 gfxstream 的 ASTC / ETC2 模拟（0089），WC 内存默认按 cached 分配（0090），FAT32 / exFAT 首次建盘按实际需要检查空间（0091），媒体解码四处修复（0092–0095）。
- `gfxstream/mas38` 的 0001–0025 与 `gfxstream/mas37` 是同一批提交，0026–0042 是 mas-38 新增的上游 gfxstream 同步：按进程回收 GL 对象、死掉的客体进程不再让宿主一直等栅栏和信号量、ASTC / ETC2 在 sync2 屏障和仅传输队列上生效、WC 内存改用上游写法及其前置，以及几处小修复；从上游摘过来的提交保留原作者。
- 0.38.0 的 Crashpad 补丁与 0.37.0 逐字节相同，沿用 `crashpad/module-version22`；mas-38 清单注释里写的也是这个目录。
- `qemu/mas37` 的 0001–0065 与 `qemu/mas36` 是同一批提交（补丁文件头里的序号不同；0061 的邮件头少了 MIME 那几行，回放出来的提交相同），0066–0080 是 mas-37 新增的：`block/file-win32.c` 非缓存读写保持对齐、读出错如实报错（0066），数据盘转 qcow2 失败时保留原来的 ext4 照常开机（0067），宿主输入法一次提交整段送入（0068），精简工具栏和点 × 安全关机（0069–0080）。
- `gfxstream/mas37` 的 0001–0023 与 `gfxstream/mas35` 是同一批提交，0024、0025 是 mas-37 新增的：暂存缓冲按逻辑容量判断够不够用、同步读回画面失败时如实上报。
- 0.37.0 的 Crashpad 补丁与 0.36.0 相同（只差补丁文件头里的序号），沿用 `crashpad/module-version22`；mas-37 清单注释里写的 `patches/crashpad/mas37` 就是这个目录。
- `qemu/mas36` 的 0001–0060 与 `qemu/mas35` 是同一批提交（补丁文件头里的序号不同），0061–0065 是 mas-36 新增的：新建数据盘的 inode 数封顶、有开机标记 `modavd-writable-system` 时按可写系统镜像开机、数据盘改大不清数据、resize inode 按在线扩容的要求排布、`aio-win32` 注销句柄时不再读空指针。
- 0.36.0 的 gfxstream、Crashpad 补丁与 0.35.0 逐字节相同，沿用 `gfxstream/mas35`、`crashpad/module-version22`；两份 mas-36 清单的注释里写的 `patches/gfxstream/mas36`、`patches/crashpad/mas36` 就是这两个目录。
- `qemu/mas35` 的 0001–0057 与 `qemu/mas32` 是同一批提交（补丁文件头里的序号不同），0058–0060 是 mas-35 新增的宿主输入法：goldfish pipe 服务 `modavd_ime`、控制台命令 `ime`、窗口文字模式。
- `gfxstream/mas35` 的 0001–0022 与 `gfxstream/fixq28` 是同一批提交，0023 是 mas-35 新增的：暂存缓冲按需增长。
- `qemu/mas32` 的 0001–0055 与 `qemu/fixq30` 是同一批提交（补丁文件头里的序号不同），0056、0057 是 mas-32 新增的。
- 其余项目的确切提交见源码包里的 `manifest-aosp-base.xml`（全是 AOSP 公开提交）与 `manifest-<版本>.xml`（编译时各项目的 HEAD），本仓库的 `manifests/` 里也有。
- 「回放后的树」一栏是分支头提交的编号，它本身不在公开服务器上；回放后每个提交的树（`git rev-parse HEAD^{tree}`）与原分支逐个相同。
- qemu 补丁里有 CRLF 文件（`whp-dispatch.h` 等），`git am` 必须带 `--keep-cr`。
- 标题以 `MAS local:` / `MAS experiment:` 开头的是只给本项目用的改动（诊断日志、零外连、崩溃转储只留本机等），其余多为通用修复。
- 补丁作者是维护者 `qiyinxi <qiyinxi@foxmail.com>`、外部贡献者的 GitHub noreply 地址，以及从上游 gfxstream 摘过来的提交保留的原作者。

## qemu 补丁的许可证

每个补丁按它所改文件的许可证发布，与上游文件头一致：

- 改 QEMU 本体文件的（`target/`、`hw/`、`util/`、`slirp/`、`block/`、`exec.c`、`cpus.c` 等），按 GPL-2.0，与 QEMU 整体相同。其中几个文件自己带 MIT / BSD 文件头（`util/main-loop.c`、`util/oslib-win32.c`、`os-win32.c`、`cpus.c`、`hw/i386/pc.c`、`block/file-win32.c`、`slirp/*`、`util/coroutine-win32.c`、`migration/ram.c`），`exec.c` 带 LGPL 文件头，这些文件头保留不变。
- 改 `android/`、`android-qemu2-glue/` 下文件的，跟着该文件的文件头：带 GPL-2.0 文件头的按 GPL-2.0（这两个目录里有不少这样的文件），带 Apache-2.0 文件头的按 Apache License 2.0。没有文件头的文件按仓库 `LICENSE` 的说法，是 GPL-2.0 或更新版本。

| 许可证 | 补丁 |
| --- | --- |
| Apache-2.0 | 0002、0003、0008、0012、0036、0038、0042、0043、0050、0051、0052；mas36–0.53.0：0061、0064（只改 `android/third_party/ext4_utils/src/` 下的 `make_ext4fs.c`、`indirect.c`）；mas37–0.53.0：0068（只改 `ModavdImePipe.h`、`ModavdImePipe.cpp`）；mas38–0.53.0：0092–0095（只改 `android/emu/media/src/android/emulation/` 下的 `MediaVpxDecoderGeneric`、`MediaH264Decoder*`、`MediaHevcDecoderDefault`、`MediaTexturePool`、`MediaVpxDecoder`、`MediaSnapshotState`）；mas40–0.53.0：0099（只改 `windows-lean-frame.cpp`）；mas41–0.53.0：0103（只改 `VideoFrameSharer.cpp`、`VideoFrameSharer.h`）；0.42.0–0.53.0：0107（只改 `adb/interface` 下的 `TestAdbInterface.h`、`AdbInterface.cpp`、`AdbInterface_unittest.cpp`），0108（只改 `lean-title-bar-logic.cpp` 及其单元测试），0110（只改 `lean-title-bar.cpp`、`lean-title-bar.h`）；0.43.0–0.53.0：0111（只改 `windows-lean-frame`、`lean-window-frame` 及其单元测试）；0.44.0–0.53.0：0118（只改 `address_space_graphics.cpp`），0125（只改 `LatestFrameCopier.h`、`VideoFrameSharer.cpp`），0126（只改 `GpuFrameBridge.cpp`）；0.45.0–0.53.0：0139、0144（只改带 Apache-2.0 文件头的 `lean-rotate`、`lean-display-rotation`），0148（只改 `android/emu/crashreport/` 下带 Apache-2.0 文件头的 `CrashReporter`、`HangDetector` 及其单元测试）；0.46.0–0.53.0：0150（只改 `VideoFrameSharer.cpp`、`VideoFrameSharer.h`）；0.47.0–0.53.0：0156（只改带 Apache-2.0 文件头的 `modavd-keymap-editor.cpp`、`modavd-keymap-save.cpp`、`modavd-keymap-save.h`），0158（只改 `modavd-keymap-editor.cpp`），0160（只改 `LatestFrameCopier.h`、`VideoFrameSharer.cpp`、`VideoFrameSharer.h`）；0.48.0–0.53.0：0161（只改带 Apache-2.0 文件头的 `safe-shutdown.cpp` 及其单元测试），0162（只改带 Apache-2.0 文件头的 `modavd-keymap-editor.cpp`、`modavd-keymap.cpp`、`modavd-keymap.h`）；0.49.0–0.53.0：0163（只改带 Apache-2.0 文件头的 `modavd-keymap-editor.cpp`、`modavd-keymap.cpp`、`modavd-keymap.h`）；0.50.0–0.53.0：0166（只改带 Apache-2.0 文件头的 `lean-rotate`、`lean-display-rotation`），0168（只改 `modavd-keymap-editor.cpp`），0169（只改 `address_space_graphics.cpp`、`address_space_shared_slots_host_memory_allocator.cpp`），0171（只改 `AdbInterface.cpp`），0173（只改 `lean-window-frame_unittest.cpp`）；0.51.0–0.53.0：0176（只改带 Apache-2.0 文件头的 `safe-shutdown.cpp` 及其单元测试），0178（只改带 Apache-2.0 文件头的 fishtank `main.cpp`、`FishtankGrpcServer.cpp`），0180（只改 `FishtankGrpcServer.cpp`）；0.53.0：0188（只改带 Apache-2.0 文件头的 `modavd-keymap-editor.cpp`），0189（只改带 Apache-2.0 文件头的 `lean-display-rotation.cpp`），0192（只改带 Apache-2.0 文件头的 fishtank `ime_agent` 及其单元测试） |
| 两者都有，按文件分 | 0005、0014（`EmulatorService.cpp` 为 Apache-2.0，`SharedMemory_win32.cpp` 为 GPL-2.0）；0016（`android-qemu2-glue/netsim/libslirp_driver.cpp` 为 Apache-2.0，`util/main-loop.c` 为 GPL-2.0）；0039（`CrashSytemInit.cpp` 为 Apache-2.0，`CrashUploadTool.cpp`、`CrashUploader.cpp` 为 GPL-2.0）；mas35–0.53.0：0058（新文件 `ModavdImePipe.h`、`ModavdImePipe.cpp` 为 Apache-2.0，`qemu-setup.cpp` 为 GPL-2.0，`android/emu/hardware/CMakeLists.txt` 没有文件头），0060（`native-event-filter-factory.cpp` 为 Apache-2.0，`emulator-qt-window`、`emulator-container`、`tool-window`、`shortcut-key-store` 为 GPL-2.0）；mas38–0.53.0：0083（`native-event-filter-factory.cpp` 为 Apache-2.0，`emulator-qt-window`、`tool-window` 为 GPL-2.0），0086（新文件 `lean-title-bar`、`windows-lean-frame`、`instance-window-title`、`lean-window-frame` 及其单元测试为 Apache-2.0，`emulator-qt-window`、`emulator-container`、`tool-window`、`windows-native-window`、`winsys-qt.cpp`、`winsys-headless.cpp`、`emulator-window.c`、`skin/window.c`、`skin/winsys.h` 为 GPL-2.0，两个 `CMakeLists.txt` 没有文件头），0088（`emulator-container.cpp` 为 GPL-2.0，`windows-lean-frame`、`lean-window-frame` 及其单元测试为 Apache-2.0）；mas40–0.53.0：0100（`emulator-container`、`emulator-qt-window`、`tool-window.cpp` 为 GPL-2.0，`windows-lean-frame`、`lean-window-frame` 及其单元测试为 Apache-2.0），0101（新文件 `emulator-safe-shutdown`、`headless-session-end.cpp`、`safe-shutdown` 及其单元测试为 Apache-2.0，`winsys-headless.cpp`、`emulator-qt-window` 为 GPL-2.0，三个 `CMakeLists.txt` 没有文件头）；mas41–0.53.0：0105（`emulator-container`、`tool-window.cpp`、`resources.qrc` 为 GPL-2.0，`lean-title-bar`、`windows-lean-frame`、`lean-window-frame` 及其单元测试为 Apache-2.0，两个新图标 `ic_window_maximize_white_48dp.svg`、`ic_window_restore_white_48dp.svg` 没有文件头）；0.42.0–0.53.0：0106（`emulator-qt-window`、`tool-window.cpp`、`aemu-ui-widgets` 的 `common.cpp`、`resources.qrc` 为 GPL-2.0，`lean-title-bar`、新文件 `lean-volume`、`lean-title-bar-logic` 及其单元测试为 Apache-2.0，两个 `CMakeLists.txt` 和新图标 `ic_volume_off_lean_16px.svg` 没有文件头，图标在 0109 又删掉了），0109（`resources.qrc` 为 GPL-2.0，`lean-title-bar`、`lean-volume`、`lean-title-bar-logic` 及其单元测试为 Apache-2.0，另删掉 0106 加的图标）；0.43.0–0.53.0：0112（`emulator-qt-window`、`tool-window` 为 GPL-2.0，`lean-rotate`（新文件）、`lean-title-bar`、`lean-title-bar-logic`、`lean-window-frame` 及其单元测试为 Apache-2.0，`aemu-ui-qt` 的 `CMakeLists.txt` 没有文件头），0113（`emulator-qt-window`、`tool-window.cpp` 为 GPL-2.0，`lean-rotate`、`lean-title-bar-logic`、`safe-shutdown` 及其单元测试为 Apache-2.0），0114（`tool-window` 为 GPL-2.0，`lean-rotate`、`lean-title-bar-logic` 及其单元测试为 Apache-2.0），0115（`skin/user-config.c` 为 GPL-2.0，新文件 `magic-skin-orientation.h` 和 `lean-title-bar-logic` 的单元测试为 Apache-2.0），0116（`emulator-qt-window.cpp`、`skin/user-config.c`、`skin/user-config.h` 为 GPL-2.0，`lean-rotate`、`lean-title-bar-logic`、`magic-skin-orientation.h` 及单元测试为 Apache-2.0）；0.44.0–0.53.0：0121（`emulator-container.cpp`、`emulator-qt-window` 为 GPL-2.0，`lean-window-frame` 及其单元测试为 Apache-2.0），0124（`main-common-ui.c` 为 GPL-2.0，`GpuFrameBridge.cpp`、`screen-recorder`、`VideoFrameSharer` 和新文件 `LatestFrameCopier.h` 为 Apache-2.0），0129（`include/qemu/osdep.h`、`target/i386/whpx-all.c`、`util/oslib-win32.c` 和没有文件头的新文件 `util/lazy-ram-win32.inc.c` 属 QEMU 本体，按 GPL-2.0，`android-qemu2-glue/qemu-setup.cpp` 为 Apache-2.0），0130（`exec.c`、`include/qemu/osdep.h`、`migration/ram.c`、`util/lazy-ram-win32.inc.c` 属 QEMU 本体，按 GPL-2.0，`android-qemu2-glue/qemu-vm-operations-impl.cpp` 为 Apache-2.0）；0.45.0–0.53.0：0138（`emulator-qt-window`、`tool-window` 为 GPL-2.0，新文件 `lean-display-rotation` 为 Apache-2.0，`aemu-ui-qt` 的 `CMakeLists.txt` 没有文件头），0140（`emulator-container.cpp`、`emulator-qt-window` 为 GPL-2.0，`lean-title-bar`、`native-event-filter-factory.cpp`、新文件 `windows-boot-cover` 为 Apache-2.0，`CMakeLists.txt` 没有文件头），0141（`emulator-container.cpp`、`resources.qrc` 为 GPL-2.0，`lean-title-bar`、`windows-lean-frame`、`lean-title-bar-logic` 及其单元测试为 Apache-2.0，两个浅色图标 `ic_window_maximize_678_48dp.svg`、`ic_window_restore_678_48dp.svg` 没有文件头）；0.47.0–0.53.0：0154（`emulator-qt-window`、`winsys-qt.cpp`、`winsys-headless.cpp`、`winsys.h`、`ui.c`、`event.h`、`generic-event.cpp`、`keyboard.c` 为 GPL-2.0，`android-qemu2-glue/qemu-setup.cpp`、`multitouch-screen.c`、`native-event-filter-factory.cpp` 为 Apache-2.0，新文件 `modavd-keymap.cpp`、`modavd-keymap.h` 和 `aemu-ui-qt` 的 `CMakeLists.txt` 没有文件头，按仓库 `LICENSE` 属 GPL-2.0 或更新版本），0155（`tool-window.cpp` 为 GPL-2.0，`lean-title-bar` 和新文件 `modavd-keymap-capture`、`modavd-keymap-editor`、`modavd-keymap-save` 为 Apache-2.0，`CMakeLists.txt` 没有文件头），0157（`modavd-keymap-editor.cpp` 为 Apache-2.0，没有文件头的 `modavd-keymap.cpp`、`modavd-keymap.h` 按 GPL-2.0 或更新版本），0159（`emulator-qt-window` 为 GPL-2.0，`modavd-keymap-editor.cpp`、`modavd-keymap-save.cpp` 为 Apache-2.0，没有文件头的 `modavd-keymap.cpp`、`modavd-keymap.h` 按 GPL-2.0 或更新版本）；0.50.0–0.53.0：0167（`winsys-headless.cpp`、`winsys-qt.cpp`、`emulator-container.cpp`、`emulator-qt-window`、`winsys.h`、`window.c` 为 GPL-2.0，`lean-display-rotation.cpp`、`lean-title-bar.cpp`、`lean-window-frame` 为 Apache-2.0），0170（`qemu-user-event-agent-impl.c`、`event.h`、`generic-event.cpp`、`emulator-container.cpp`、`emulator-qt-window`、`ui.c` 为 GPL-2.0，`AgentLogger.cpp`、`user_event_agent.h`、`modavd-keymap-editor.cpp`、`modavd-keymap-save`、`modavd-keymap` 为 Apache-2.0，`hw/input/ps2.c`、`ps2-keymap.h` 带 MIT 文件头，`ui/input.c`、`include/ui/input.h` 没有文件头，这四个是 QEMU 本体文件，按 GPL-2.0），0172（`NativeGpuInfo_windows.cpp`、`android/emu/feature/CMakeLists.txt` 为 Apache-2.0，`emu-windows-libs.cmake` 没有文件头，按仓库 `LICENSE` 属 GPL-2.0 或更新版本），0174（`emulator-qt-window.cpp`、`tool-window.cpp` 为 GPL-2.0，`lean-title-bar`、`lean-title-bar-logic` 及其单元测试为 Apache-2.0）；0.51.0–0.53.0：0175（`EmulatorGrcpClient.h`、`EmulatorGrpcClient.cpp` 为 Apache-2.0，`emulator-qt-window` 为 GPL-2.0），0177（`emulator-qt-window.cpp` 为 GPL-2.0，`safe-shutdown` 及其单元测试为 Apache-2.0，没有文件头的 `cmdline-options.h`、`help.c` 按仓库 `LICENSE` 属 GPL-2.0 或更新版本），0179（`emulator-qt-window.cpp` 为 GPL-2.0，`safe-shutdown` 及其单元测试为 Apache-2.0），0181（新文件 `frame-scaler` 及其单元测试为 Apache-2.0，`aemu-ui-qt` 的 `CMakeLists.txt` 没有文件头），0182（`emulator-qt-window`、`multi-display-widget` 为 GPL-2.0，新文件 `guest-screen-image` 为 Apache-2.0，`aemu-ui-qt` 的 `CMakeLists.txt` 没有文件头），0183（`skin/window.c` 为 GPL-2.0，新文件 `initial-window-scale` 及其单元测试为 Apache-2.0，`aemu-ui-window` 的 `CMakeLists.txt` 没有文件头），0185（`emulator-qt-window` 为 GPL-2.0，fishtank `main.cpp`、`SharedMemoryRenderer`、`SharedStreamEmulator` 及其单元测试为 Apache-2.0），0187（`emulator-qt-window` 为 GPL-2.0，fishtank `main.cpp`、新文件 `ime_agent` 及其单元测试、`host-ime-transport.h` 为 Apache-2.0，fishtank 的 `CMakeLists.txt` 没有文件头）；0.53.0：0190（`emulator-container.cpp`、`emulator-qt-window`、`telephony-controller`、`grpc-telephony-controller.cpp`、`telephony-page.cpp` 为 GPL-2.0，fishtank `main.cpp`、`SharedStreamEmulator` 及其单元测试、新文件 `engine_watcher`、`decoupled-exit-policy.h` 及其单元测试为 Apache-2.0，两个 `CMakeLists.txt` 没有文件头），0191（`emulator-qt-window`、`tool-window.cpp` 为 GPL-2.0，`lean-rotate`、`lean-volume`、`lean-title-bar-logic` 及其单元测试为 Apache-2.0），0193（`emulator-container.cpp` 为 GPL-2.0，fishtank `main.cpp`、新目录 `app-tabs/` 下的源码（含 `ModavdAppMetadata.java`、`generate.sh`）、`lean-title-bar`、`windows-lean-frame`、`lean-window-frame` 及其单元测试为 Apache-2.0，fishtank 的 `CMakeLists.txt` 和由 `generate.sh` 生成的 `modavd-app-metadata.inc` 没有文件头），0194（`android/base/system/System.cpp` 为 Apache-2.0，`android/utils/file_io.cpp`、`tempfile.c`、`tempfile.h` 为 GPL-2.0） |
| GPL-2.0 | 其余的：qemu/fixq30 有 40 个，qemu/mas32 有 42 个（含 0055 的代码部分，见下；0056、0057 只改 `block/file-win32.c`），qemu/mas35 有 43 个（多出的 0059 只改 `console.cpp`），qemu/mas36 有 46 个（又多出 0062 `main-common.c`、0063 `android-qemu2-glue/main.cpp`、0065 `util/aio-win32.c`），qemu/mas37 有 60 个（又多出 0066 `block/file-win32.c`、0067 `android-qemu2-glue/main.cpp`，以及 0069–0080，只改 `android/android-ui/modules/aemu-ui-qt/src/android/skin/qt/` 下带 GPL-2.0 文件头的 `emulator-qt-window`、`emulator-container`、`tool-window`、`windows-native-window`），qemu/mas38 有 68 个（又多出 0081、0082、0084、0087 只改 `skin/qt/` 下带 GPL-2.0 文件头的 `emulator-qt-window`、`emulator-container`，0085 `emulator-window.c`，0089、0090 `android/android-emu/android/opengles.cpp`，0091 `android-qemu2-glue/main.cpp`），qemu/mas39 有 71 个（又多出 0096 只改 `android-qemu2-glue/main.cpp` 和带 GPL-2.0 文件头的 `android/android-emu-base/android/utils/tempfile.c`、`tempfile.h`，0097、0098 只改 `block/file-win32.c`），qemu/mas40 也是 71 个（新增的 0099–0101 都不只改 GPL-2.0 文件），qemu/mas41 有 73 个（又多出 0102、0104，只改 `android/android-emu/android/console.cpp`），qemu/0.42.0 也是 73 个（新增的 0106–0110 都不只改 GPL-2.0 文件），qemu/0.43.0 也是 73 个（新增的 0111–0116 都不只改 GPL-2.0 文件），qemu/0.44.0 有 87 个（又多出 0117 只改带 GPL-2.0 文件头的 `winsys-headless.cpp`、`winsys-qt.cpp`，0119 `util/thread-pool.c`，0120 的代码部分（`icons.h`，见下），0122 `emulator-container.cpp`，0123 `util/coroutine-win32.c`，0127、0128、0131–0137 只改 QEMU 本体的 `exec.c`、`include/qemu/osdep.h`、`target/i386/whpx-all.c`、`hw/virtio/virtio-balloon.c`、`util/oslib-win32.c` 和没有文件头的新文件 `util/lazy-ram-win32.inc.c`），qemu/0.45.0 有 93 个（又多出 0142 `settings-page.cpp`、`emulator-qt-window`，0143 `android/android-emu/android/qemu-setup.cpp`，0145 `hw/block/virtio-blk.c`、`include/hw/virtio/virtio-blk.h`、`include/standard-headers/linux/virtio_blk.h` 和 `android-qemu2-glue/main.cpp`，0146 `block/file-win32.c`，0147 `android-qemu2-glue/main.cpp`，0149 只改没有文件头的 `android/emu/crashreport/CMakeLists.txt`，按仓库 `LICENSE` 属 GPL-2.0 或更新版本；0142、0143 改的文件都带 GPL-2.0 文件头），qemu/0.46.0 有 96 个（又多出 0151–0153，只改 QEMU 本体的 `target/i386/whpx-all.c`），qemu/0.47.0 也是 96 个（新增的 0154–0160 都不只改 GPL-2.0 文件），qemu/0.48.0 也是 96 个（新增的 0161、0162 只改 Apache-2.0 文件），qemu/0.49.0 也是 96 个（新增的 0163 只改 Apache-2.0 文件），qemu/0.50.0 有 98 个（又多出 0164 只改 QEMU 本体的 `hw/block/virtio-blk.c`，0165 只改带 GPL-2.0 文件头的 `SocketUtils.cpp`、`socket-win32.h`、`sockets.c` 和 QEMU 本体的 `util/oslib-win32.c`），qemu/0.51.0 有 100 个（又多出 0184、0186，只改带 GPL-2.0 文件头的 `emulator-qt-window.cpp`），qemu/0.53.0 也是 100 个（新增的 0188–0194 都不只改 GPL-2.0 文件） |

这张表是按编译时提交上各文件开头的许可证声明逐个归出来的（0001–0054 按 `fac53907`，0055 按 `5aedc708`，0056–0057 按 `bc694d86`，0058–0060 按 `a1e36334`，0061–0065 按 `a46fc099`，0066–0080 按 `3419edeb`，0081–0095 按 `caab5653`，0096–0098 按 `ac8b73bd`，0099–0101 按 `5d99d72b`，0102–0105 按 `60c619f9`，0106–0110 按 `0bb19e59`，0111–0116 按 `30139c40`，0117–0137 按 `209af5ed`，0138–0149 按 `6d2413f6`，0150–0153 按 `6421548c`，0154–0160 按 `46794c87`，0161–0162 按 `f577914e`，0163–0163 按 `9e27e869`，0164–0174 按 `0bb4740b`，0175–0187 按 `9600156d`，0188–0194 按 `46d6199d`）。

**0055（换成 ModAVD 图标）**：改的是顶层 `CMakeLists.txt`（没有文件头，按仓库 `LICENSE` 属 GPL-2.0 或更新版本）和 `android/android-ui/modules/aemu-ui-window/include/android/icons.h`（GPL-2.0 文件头），这些代码改动按 GPL-2.0。补丁里的图片——`android/images/emulator_icon.ico`、`emulator_icon_32/128/256.png`，以及 `icons.h` 里由这些图片转成的数据——是 ModAVD 自己的图标；**这些图片不随 GPL-2.0 或 Apache-2.0 授权**，见仓库 README 的「图标与美术」。

**0120（换成 ModAVD 的角色头像，ModAVD/ModAVD#283）**：改的是 `android/android-ui/modules/aemu-ui-window/include/android/icons.h`（GPL-2.0 文件头），代码改动按 GPL-2.0。补丁里的图片——`android/images/emulator_icon.ico`、`emulator_icon_32/128/256.png`，以及 `icons.h` 里由这些图片转成的数据——是 ModAVD 自己的图标；**这些图片不随 GPL-2.0 或 Apache-2.0 授权**，见仓库 README 的「图标与美术」。

回放示例（以 0.53.0 的 qemu 为例）：

```sh
git clone https://android.googlesource.com/platform/external/qemu
cd qemu
git checkout -b 0.53.0 f0c183f1cc7456ecd6f3607f2f47893768ae4334
git am --keep-cr ../patches/qemu/0.53.0/*.patch
```

## 新一代引擎（`patches/next/`）

新一代引擎（AOSP `emu-main-next`：goldfish 启动器 + QEMU 11 + gfxstream，ModAVD/ModAVD#299）的补丁放在 `next/<项目>/<目录>/`，和上面经典引擎的 `qemu/`、`gfxstream/`、`crashpad/` 互不相干：基准不同、各自回放，经典各组的目录和说明不因它变。

| 新引擎版本 | 编成品的版本 | 成品 SHA-256 | goldfish 补丁目录 | QEMU 提交 | gfxstream 提交 |
| --- | --- | --- | --- | --- | --- |
| 0.59.0 | 0.59.0 | c2e98af47f59e5e17c5f00e7e0e34887f0b04b43980a96d97dc4d762a3cd53bf | next/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |
| 0.58.0 | 0.58.0 | c373352edc50b152cb33435e8ee0f837d810fc2b511440536a464cf116b77821 | next/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |
| 0.57.0 | 0.57.0 | ff799f166f60e115823fc46d6d0587cb8b5c0db43204838c03a4217238b1afe6 | next/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |
| 0.55.0 | 0.55.0 | a51af9de20e505826339ed007325dac4c84f461522b4269c57962a9f61c77ac9 | next/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |
| 0.54.0 | 0.54.0 | ff15d48a7efcb95ed41f02b0e3c5dcc421f92bda9208d3232cfb250a35ea7eef | next/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |
| 0.53.0 | 0.53.0 | 584659f2b13aee91d333cc47b10277d58ec735b77e64f3be5113f2fec7ade9a4 | next/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |
| 0.51.0（`Pkg.BuildId=0.51.0`） | 0.51.0 | a97ed8ce180dd82b5a741b9b950b41e4813a8c3e2948f26b73c1d545008e6262 | next/goldfish/17124834 | e5999e05bcf002fbb49efe65942849d55b71488a | 5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942 |

各项目都钉在同一个上游快照上（goldfish、QEMU 是 AOSP 构建 17124834 的快照，gfxstream 和 libslirp 是和它搭配的那个提交），目录名就用这个构建号：

| 项目 | AOSP 仓库 | 基准（AOSP 公开提交） | 补丁目录 |
| --- | --- | --- | --- |
| goldfish（启动器） | `platform/hardware/generic/goldfish` | `e5796de409e8e612fa969f313ceabb4a9ea61d93` | 见下表 |
| QEMU | `platform/external/qemu` | `e5999e05bcf002fbb49efe65942849d55b71488a` | 见下表（0.51.0 仍用未打补丁的基准） |
| gfxstream | `platform/hardware/google/gfxstream` | `5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942` | 见下表 |
| libslirp | `trusty/external/qemu-libslirp` | `aca0267c92fed933999178c601435759e69c027e` | 见下表 |

QEMU 用的 libslirp 也有补丁，放在 `next/libslirp/<目录>/`，源码树路径是 `third_party/libslirp`，AOSP 仓库是 `trusty/external/qemu-libslirp`；它的许可证看各文件的文件头，多数是 BSD-3-Clause，少数是 MIT。

有补丁的目录登记在 `series.json`（`dir` 以 `next/` 开头），和经典各组一样由 `scripts/checks.py patches` 浅取基准回放、核对补丁数和树：

| 目录（新一代引擎） | AOSP 仓库 | 基准（AOSP 公开提交） | 补丁数 | 平台 | 回放后的树 = 本地分支头 | 许可证 |
| --- | --- | --- | --- | --- | --- | --- |
| `next/goldfish/17124834` | `platform/hardware/generic/goldfish` | `e5796de409e8e612fa969f313ceabb4a9ea61d93` | 28 | windows / all | `ac76c03f0fe1cd4cbc2b940247ba35fc9a0c0c18` | 原 12 份及新增安卓画面呈现计数、空白数据盘 inode 修复，逐件保留原许可证和作者；新增安全回退受限的 ReBAR 隐藏与环境传递；新增默认 200 微秒的 ASG 唤醒自旋及诊断开关；新增只在显式 2 时透传的 ASTC 安全档和诊断变量；透传两个流内存回收退出开关；透传 Windows 线程栈提交退出开关；透传按需图形内存统计开关；新增 vCPU 定时器生命周期、卡死只报告不结束、Windows 会话结束时同步关机、WHPX 和网络开关传递；窗口画面改用两块共享缓冲区，识别对话框遮罩要兼容的镜像，首次建盘写失败时停下并不留残缺文件 |
| `next/qemu/17124834` | `platform/external/qemu` | `e5999e05bcf002fbb49efe65942849d55b71488a` | 15 | windows | `fbd417a1247c98be529f0ace10b505cd29b1f86f` | 原 3 份及新增 Windows 进程图标、WHPX 客体重启修复，逐件保留原许可证和作者；新增 WHPX 不变 TSC、XSAVE 和暂停计时，主循环网络轮询，磁盘读写和协程栈；标准输入读到结尾就结束线程 |
| `next/gfxstream/17124834` | `platform/hardware/google/gfxstream` | `5c1c8f9ab5ee9e3fb1a92ab1827f4a1aeb379942` | 24 | windows / all | `c9b5981b88c0994f9f3edde03fd0092057b77e64` | Apache-2.0；新增安全回退受限的 ReBAR 隐藏与环境传递；新增默认 200 微秒的 ASG 唤醒自旋及诊断开关；统一模拟压缩格式 32/64 位用途限制；显式开启 ASG 统计时将启动与汇总写入默认日志，关闭自旋的对照也统计通知；安全档按图像决定是否转 BC3，默认关闭；按当版源码重建两个 ETC2 二维解码着色器；修正 ASTC 汇总档位为对外的 0 / 2；大包后回收读缓冲和流池；连续大包保温；Windows 显式线程栈改为预留，保留原可用大小；按需每分钟记录图形流内存，计入命令流池；新增原生呈现不留回读缓冲、客体进程中途被杀时结束流等待；新增上游的四处修复：空信号量数组、线程退出时先执行完命令、卡住的进程不挡后续清理、编译管线不挡其他线程；新增上游的两处修复：交换链图像的命令缓冲池、读回前转回队列归属；合成时按客体交出的布局接手画面；还原对话框遮罩的透明度，NVIDIA 显卡上推迟分配图像内存、先导入再交还 |
| `next/libslirp/17124834` | `trusty/external/qemu-libslirp` | `aca0267c92fed933999178c601435759e69c027e` | 5 | windows / all | `eec8fbe6f118dc3ce0bf1207ece9636b0ca50eaa` | BSD-3-Clause / MIT，另有一个 Apache-2.0 文件头的 `BUILD.bazel` |

`next/goldfish/17124834` 收这几类改动：
- 隐私（0001–0004，标题以 `MAS local:` 开头，平台 `all`）：启动器不再下载远端特性开关（0001）、不再检查更新（0002）、不再上传使用统计，也不读 Android Studio 的统计授权（0003，`-metrics-to-console`、`-metrics-to-file` 照旧写本地），不再上传崩溃报告，`crashreport --upload` 直接报错（0004）。
- 数据盘直写（0005，平台 `windows`）：WHPX 下名为 `userdata` 的 qcow2 设备对客体报告为直写盘、不许客体再开写缓存，客体的刷新请求照旧落到 qcow2 文件；别的盘和 KVM、HVF 不变。带单元测试。
- 截图共享内存（0006，平台 `all`）：实现 `-share-vid`，把 0 号显示屏的画面写进和经典引擎同名、同格式的共享内存 `videmulator<控制台端口>`（24 字节头加一个紧排的 BGRA 平面），随包的截图库不用改就能取图。带单元测试；在 Windows 上机验证过（1280×720、1920×1080 的静止画面和 `adb screencap` 逐像素对比 0 不符，模拟器重启后能重连）。
- 控制台触控（0007，平台 `all`）：控制台 `event send` 发来的多点触控事件（`EV_ABS` 的 `ABS_MT_*` 和随后的 `EV_SYN`）按原顺序、原值送到 0 号显示屏的触控设备。以前 `event send` 只处理按键，触控事件回 `OK` 但没有发出去，随包截图库的点击、滑动因此到不了客体（ModAVD/ModAVD#594）。别的事件类型照旧不转发，丢弃时记一条警告；名字表补上 `ABS_MT_*`。带单元测试；在 Windows 上机验证过（随包截图库、MaaFramework、MaaCore 的点击和滑动都落到客体，连点 20 次不丢、不乱序）。
- 数据盘回收（0008，平台 `all`）：名为 `userdata` 的 qcow2 设备把客体的 discard 透传给 qcow2，别的盘不变。带单元测试。Windows（WHPX）上机对照过：手动回收并关机整理后覆盖层约 6.5 GB → 5.5 GB，保留文件重启后哈希不变；其他加速器未实测。
- 数据盘刷盘（0009，平台 `windows`，ModAVD/ModAVD#593）：WHPX 下 `userdata` 仍向客体报告直写，保留 0008 的 `discard=unmap`。qcow2 保持 `cache.no-flush=off`，只给文件子节点加 `file.cache.no-flush=on`。普通写成功返回前，QEMU 11 仍把数据和改过的映射交给 Windows，只是不再等文件刷到盘上。单独强杀进程不会清掉系统缓存；宿主死机或断电仍可能丢失已同步的数据和元数据。带单元测试，未上机验证。
- 数据盘扩容（0010，平台 `all`，ModAVD/ModAVD#576）：建盘时按双重间接块的槽位总数排列 resize inode 的预留项，按实际用到的最高槽计算该 inode 的大小，不改变预留数量。以 16 GiB 数据盘为例，1023 个预留块依次放在槽 1–1023，槽 0 留空。仅重编后的新引擎新建的盘生效，已有盘不变。未上机验证。
- 返回键松开（0011，平台 `all`，ModAVD/ModAVD#576）：Next 的 Virtio 键盘只保留暂停期间未送达的返回键松开，恢复后先送，再接受后续同键按下；即使新写入改走 goldfish-events，旧松开也只回到原键盘路径。输入流持键归属及其他键不变。带自动连发、快照重置与切换输入路径的单元测试。
- Vulkan 叠加层（0012，平台 `windows`，ModAVD/ModAVD#676）：新引擎启动器把六个 Windows 叠加层禁用开关按原值传给 QEMU，未设置或空值不新增；其它环境仍隔离。本改动未上机。
- vCPU 定时器（0022，平台 `all`，ModAVD/ModAVD#821）：给 vCPU 循环排的每一次执行都带着自己的定时器，做完才释放；以前定时器可能先被释放。
- 卡死检测（0023，平台 `all`，ModAVD/ModAVD#821）：线程 30–45 秒没反应时只写日志、留一份转储（每个进程最多一份），继续运行；恢复时再记一条。以前直接结束模拟器，电脑整体卡住半分钟就会丢掉安卓还没写完的数据。退出途中卡住的，从退出算起过一到两分钟仍没反应才结束进程。`ANDROID_EMU_HANG_CRASH=1` 恢复原来的做法，`ANDROID_EMU_HANG_DUMP=0` 不给卡死留转储。带单元测试。
- Windows 会话结束（0024，平台 `windows`，ModAVD/ModAVD#821）：启动器建一个隐藏窗口，Windows 注销、重启或关机时先让客体同步、再让安卓关机，最多等 3 秒。`ANDROID_EMU_SESSION_END=0` 关闭。带单元测试。
- 开关传递（0025，平台 `windows`，ModAVD/ModAVD#821）：把 `ANDROID_EMU_WHPX_INVTSC`、`ANDROID_EMU_WHPX_KEEP_XSAVE`、`ANDROID_EMU_SLIRP_TCP_KEEPALIVE` 按原值传给 QEMU。带单元测试。
- 窗口画面共享内存（0026，平台 `windows`，ModAVD/ModAVD#847）：给支持的窗口留两块缓冲区，窗口读一块时只写另一块，转屏时不会读到下一帧；旧窗口照旧用一块。
- 对话框遮罩（0027，平台 `windows`，ModAVD/ModAVD#846）：按 vbmeta 摘要和只读 vendor 镜像认出合成器把透明度减半的那一版镜像，给宿主打一个标记，配合 `next/gfxstream/17124834` 的 0022。
- 首次建盘（0028，平台 `all`，ModAVD/ModAVD#867）：写块、跳过空洞、设长度、关闭文件时的错误逐层返回，建盘失败就停下；Windows 上先写同目录的临时文件，成功后再改名，不覆盖已有的盘。

许可证按所改文件的文件头：0001、0002 只改 Apache-2.0 文件头的 `main_lib.cc`；0003 改 Apache-2.0 文件头的 `main_lib.cc`、`configure_metrics_writer.h`，以及没有文件头的 `help.cc`、`cmdline_options.h`（goldfish 仓库根目录没有 `LICENSE`）；0004 改 GPL-2.0 文件头的 `crash_uploader.cc`，Apache-2.0 文件头的 `crashreport.cc`、`main_lib.cc`；0005 改 Apache-2.0 文件头的 `disk_drive.cc`，GPL-2.0 文件头的 `disk_drive_test.cc`；0006 新增和修改的源文件都是 Apache-2.0 文件头，另改四个没有文件头的 `BUILD.bazel`；0007 改的源文件都是 Apache-2.0 文件头，另改一个没有文件头的 `DESIGN.md`；0008、0009 改 Apache-2.0 文件头的 `disk_drive.cc`，GPL-2.0 文件头的 `disk_drive_test.cc`；0010 只改 Apache-2.0 文件头的 `third_party/ext4_utils/indirect.c`；0011 新增和修改的源文件都是 Apache-2.0 文件头，另改一个没有文件头的 `BUILD.bazel`。0012 只改 Apache-2.0 文件头的 `env_passthrough_device.cc` 和 `env_passthrough_device_test.cc`。0022–0025 新增和修改的源文件都是 Apache-2.0 文件头，另改没有文件头的 `BUILD.bazel` 和说明文档。0026–0028 改的源文件都是 Apache-2.0 文件头，另改没有文件头的 `BUILD.bazel`。

`next/qemu/17124834` 的 0001（Windows，ModAVD/ModAVD#651）让 x86 WHPX 在缺少可选接口时仍能启动，必要时退回软件 APIC。

0002（Windows，ModAVD/ModAVD#254）只处理气球设备上报的空闲页。QEMU 11 已有上报队列，但 Windows 没有 `madvise`。对自有的私有匿名内存，优先用 `DiscardVirtualMemory`，失败时用 `MEM_RESET` 加 `VirtualUnlock`；协商了零填充值时只移出工作集，非零填充值仍跳过。不解除内存提交，不改变迁移和普通气球充放气的丢页语义。R2 实机测试证实客体已上报空闲页，QEMU 也执行了 discard。客体释放内存后 30 秒内，QEMU 私有工作集下降约 356 MiB，提交量没有下降。更长时间的结果仍在补测。

0002 所改的 `hw/virtio/virtio-balloon.c` 和 `include/hw/virtio/virtio-balloon.h` 是 GPL-2.0-only，`include/qemu/osdep.h` 是 GPL-2.0-or-later，`util/oslib-win32.c` 是 MIT。

0003（Windows，ModAVD/ModAVD#718）在后台处理空闲页回收，不在 QEMU 主锁里逐段回收；回收完成后才归还队列描述符，已在处理的请求会在设备重置、迁移以及 WHPX 解除本批内存块映射前收尾；无关内存变更不等待。按每约 1 GiB 上报在默认模拟器日志汇总回收耗时以及非完成回调的主锁等待。改动的气球设备源文件及 `include/system/memory.h` 为 GPL-2.0-only，`system/physmem.c` 为 LGPL-2.1-or-later。

0006–0014（Windows，ModAVD/ModAVD#821）是经典引擎修过、新引擎还没有的改动：
- WHPX 时钟（0006–0008）：运行中同步寄存器时不再改写客体的 TSC；向客体报告不变 TSC（CPUID 0x80000007），虚拟化层支持但没给分区打开时替它打开。`ANDROID_EMU_WHPX_INVTSC=0` 不报告。日志里有一行 `WHPX: invariant TSC: …` 写明结果。
- XSAVE（0009）：Windows 10 上不再关掉 XSAVE，客体能用 AVX。`ANDROID_EMU_WHPX_KEEP_XSAVE=0` 在 Windows 10 上恢复原来的做法。
- 暂停（0010）：暂停虚拟机时客体的 TSC 和虚拟时钟一起停、一起走。
- 网络轮询（0011）：主循环在 Windows 上用 `WSAPoll()` 查所有 slirp 套接字，不再只查前 64 个；被拒绝的连接能报上来。带单元测试 `main_loop_win32_test`。
- 磁盘（0012、0013）：读失败时返回错误，不再当成读到全零；内存里相邻的片段合成一次调用，不超过 64 KiB 的零碎请求经过一个缓冲区一次写完。
- 协程栈（0014）：1 MiB 的协程栈用到多少提交多少，不再一开始就整块提交。

这几份改的 `target/i386/whpx/whpx-all.c`、`include/system/whpx-internal.h` 和新增的 `google/tests/main_loop_win32_test.c` 是 GPL-2.0-or-later，`util/main-loop.c`、`block/file-win32.c`、`util/coroutine-windows.c` 是 MIT，另改没有文件头的 `BUILD.bazel`、`google/build/BUILD.common`。

0015（Windows，ModAVD/ModAVD#837）：标准输入接的是空设备或文件时，读到结尾就结束读取线程，以前会一直空转、占满一个 CPU 核。移除标准输入设备时，由主线程取消等待并关闭句柄。

`next/gfxstream/17124834` 的 0003（Windows，ModAVD/ModAVD#754）只加诊断日志：开机时在默认模拟器日志里逐行记下宿主 Vulkan 显卡（名称、厂商和设备编号、驱动版本、Vulkan 版本、是否选中）；宿主拼合的图层组合变化时，记下各层和输出图像的格式、尺寸、tiling、用途和导入导出方式，同一组合每分钟只记一次，至少隔 1 秒，每分钟最多 120 行，超出的只计数。不改选卡、特性开关和建图像的方式。改的文件都是 Apache-2.0 文件头。

0013（ModAVD/ModAVD#821）：交换链图像由宿主直接呈现时，不再给每张图像分配读回用的暂存缓冲；要读回的路径不变。0014（ModAVD/ModAVD#821、ModAVD/ModAVD#297）：客体进程在大块传输中途被杀时，读流的线程能看到退出请求并结束等待。以前后台清理线程会一直等它，之后关闭的应用不再释放资源，重启安卓或读快照时主循环也会卡住。两份都带单元测试，改的文件是 Apache-2.0 文件头。

0015–0018 从上游 gfxstream 摘来（ModAVD/ModAVD#41），保留原作者和原说明（0018 只拿了一部分，作者写维护者，说明里留着原作者和上游提交号），和上游不同的地方写在各份的 `[ModAVD backport: …]` 里：
- 0015：应用提交时没带时间线信号量数值数组（规范允许）时，宿主不再访问空指针，不再整个崩溃。
- 0016：应用的一个线程退出时，先让它已经发来的命令执行完（最多 5 秒）再停，同进程的其他线程不会一直等一个被跳过的序号。客体进程已经死掉、或者等的途中死掉的，马上强停，不等满 5 秒；这一处是我们加的，和 0014 配合。
- 0017：清理一个死掉的进程时最多先等 2 秒，等不到就排到队尾重试，最多 11 次，不再挡住后面所有进程的清理。仍不退出的记错误日志、转为待回收：等渲染线程真的退出或关机时补做一次清理，这期间保存和读取快照会报失败，重启安卓照常继续、记一条警告。上游到这一步会直接丢掉清理、却算作完成，这一处是我们改的。
- 0018：宿主编译 Vulkan 管线时，同进程的其他线程不用再排队等。等序号的线程等久了改为短睡；Windows 上最短也要睡约 0.5 毫秒，所以先自旋这么久再睡，这一处是我们加的。

四份都带单元测试，改的文件是 Apache-2.0 文件头。

0019、0020 也从上游 gfxstream 摘来（ModAVD/ModAVD#41；0019 只拿了一部分，作者写维护者，说明里留着原作者和上游提交号），处理交换链图像在客体和宿主之间的交接：
- 0019：交还、取回交换链图像用的命令缓冲改成池，上一次提交没跑完的不再重录。只拿了这一个提交，没有带上游在它前面的设备丢失系列：非 Android 宿主上设备丢失最终仍会结束进程，那个系列对桌面模拟器用处不大，冲突却很多。
- 0020：宿主读回图像前，先把归属从外部队列转回来，读完再交还；没有绑定窗口时，拼合结果照样交还。分配或映射显存失败时，日志记成错误并带上大小和内存类型。

两份都带单元测试，改的文件是 Apache-2.0 文件头。AMD 显卡上单个图层花屏（ModAVD/ModAVD#754、ModAVD/ModAVD#814）在加上这两份以后仍能复现，不是由它们修复的。

0021（ModAVD/ModAVD#754、ModAVD/ModAVD#814）修的就是这种花屏：客体把画面交出来时的图像布局和队列归属，在命令提交时交给宿主，宿主按它接手、用完原样还回。以前宿主不知道布局，从「未定义」转换，AMD 驱动会丢弃画面内容。带单元测试，改的文件是 Apache-2.0 文件头。

0022（Windows，ModAVD/ModAVD#846）：在启动器标记的镜像上，还原对话框背后全屏黑色遮罩的透明度，背景不再过暗。0023、0024（Windows，ModAVD/ModAVD#850）：NVIDIA 显卡上，图像的内存推迟到第一次真正用到时再分配；安卓原生缓冲区第一次导入时，先导入外部内存再等所有权转移。用来减缓进程专用显存读数的异常增长，读数仍会涨。改的文件是 Apache-2.0 文件头。

`next/libslirp/17124834`（ModAVD/ModAVD#821）：非阻塞连接失败时把结果告诉客体，不再等到超时（0001，Windows）；不能用原始 ICMP 时改走 UDP 的 ping 最多留 64 个、10 秒没回就关（0002）；客体发起的 TCP 连接空闲 3 秒后开始探测、每秒一次、5 次没回就断开（宿主转发进来的不动），`ANDROID_EMU_SLIRP_TCP_KEEPALIVE=空闲,间隔,次数` 可以改，`0` 关闭（0003，Windows）；客体的接收缓冲满时遇到连接错误不再去读，直接重置客体的连接，免得主循环空转、断掉的下载看起来像正常结束（0004）；0005 是 Windows 上的套接字测试 `winsocktest`。改的源文件是 BSD-3-Clause，`src/slirp.c` 是 MIT，`BUILD.bazel` 是 Apache-2.0。

「回放后的树」一栏是本地分支头的提交编号，它不在公开服务器上；核对时比的是树：回放后的树（`git rev-parse HEAD^{tree}`）和这个提交的树相同。

回放示例：

```sh
git init goldfish && cd goldfish
git fetch --depth 1 https://android.googlesource.com/platform/hardware/generic/goldfish e5796de409e8e612fa969f313ceabb4a9ea61d93
git checkout -b next FETCH_HEAD
git am --keep-cr ../patches/next/goldfish/17124834/*.patch

cd ..
git init qemu11 && cd qemu11
git fetch --depth 1 https://android.googlesource.com/platform/external/qemu e5999e05bcf002fbb49efe65942849d55b71488a
git checkout -b next FETCH_HEAD
git am --keep-cr ../patches/next/qemu/17124834/*.patch

cd ..
git init libslirp && cd libslirp
git fetch --depth 1 https://android.googlesource.com/trusty/external/qemu-libslirp aca0267c92fed933999178c601435759e69c027e
git checkout -b next FETCH_HEAD
git am --keep-cr ../patches/next/libslirp/17124834/*.patch
```

## Windows 0.55.0 独立窗口

独立窗口沿用已核的 0.53.0 gfxstream 和 0.51.0 Crashpad 补丁组，它们的锁定树没有新补丁。Windows 包不消费 Linux 独立窗口主题。

## Windows 0.56.0 独立窗口

窗口源码按 `window/qemu/0.56.0` 回放，共 209 份补丁。gfxstream 和 Crashpad 没有新补丁，仍用 0.53.0 和 0.51.0 的锁定树。Linux 独立窗口不在 Windows 组内。

## Windows 0.58.0 独立窗口

窗口源码按 `window/qemu/0.58.0` 回放，共 222 份补丁：0210–0215 是按键映射面板和宏的修复，0216–0218 重做标题栏、应用标签和面板外观（ModAVD/ModAVD#832），0219–0222 减少输入等待、绘制占用和最小化后的开销（ModAVD/ModAVD#838）。gfxstream 和 Crashpad 没有新补丁，仍用 0.53.0 和 0.51.0 的锁定树。Linux 独立窗口不在 Windows 组内。

## Windows 0.59.0 独立窗口

窗口源码按 `window/qemu/0.59.0` 回放，共 247 份补丁：0223 拖放 APK 走私有 adb 端口、认大写 `.APK`（ModAVD/ModAVD#853），0224 三点菜单里的快捷设置（ModAVD/ModAVD#854），0225 竖屏打开横屏应用时画面和点击一起转正（ModAVD/ModAVD#847），0226 滚轮（ModAVD/ModAVD#862），0227–0243 放大、看不见、启动和拖动时更省 CPU（ModAVD/ModAVD#859），0244 打字前逐个核对输入法连接（ModAVD/ModAVD#836），0245、0246 F11 全屏（ModAVD/ModAVD#854），0247 超时或关窗时结束等待设备的 adb 客户端（ModAVD/ModAVD#876）。gfxstream 和 Crashpad 没有新补丁，仍用 0.53.0 和 0.51.0 的锁定树。Linux 独立窗口不在 Windows 组内。
