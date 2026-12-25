# Windows x64 同机对照（4 轮完成）

**简体中文** | [English](RESULTS.en.md)

[构建方法](README.md) · [逐次汇总](windows-samples.csv) · [#299 上机记录](https://github.com/ModAVD/ModAVD/issues/299#issuecomment-7657445596)

2026-12-12 至 13 日，Windows 11 x64、WHPX、Ryzen AI MAX+ 395、32 个逻辑处理器。
四组均确认使用 Radeon 8060S 硬件渲染（驱动 32.0.32029.2010）。实例为 4 核、1280×720、240 dpi、60 Hz，无头、无快照。

## 比较了什么

| CSV 组名 | 实测配置 |
| --- | --- |
| `release` | ModAVD 0.49.0 正式包，API 34 r14，管理器初始化、默认执行桥，使用该版随附的轻量桌面 |
| `stock` | 从公开源构建的新引擎 37.1.11-internal-developer，原始 Google APIs x86_64 37.0 r08，客体蓝牙开 |
| `setup` | 在 stock 上复用主要初始化和启动设置，增加 Windows 空闲页回收、数据盘直写和本地诊断策略 |
| `tuned` | 在 setup 上再移植 WHPX 时钟、Windows 协程栈和文件读写、图形内存池、短轮询与选择性纹理转码等优化，无头模式省去虚拟声卡 |

后三组直接用新引擎和 API 37。3 GiB 同时传 `-memory 3072 -lowram`。各组各档用独立数据盘，
每次都核对客体 SDK、`MemTotal`、渲染设备和应用 ABI。未把经典引擎搭配 API 37 的诊断组合列入发布方案。

setup 和 tuned 均按[管理器的首次开机逻辑](https://github.com/ModAVD/ModAVDManager/blob/3e78b687ed7486ff0fbe3e1f21d77b92e1acf162/internal/emu/firstboot.go#L52-L90)
关闭客体蓝牙、停用 21 个预装应用、配置同一轻量桌面。使用 WHPX、批量更新 Vulkan 描述符、`acpi_idle` 和
`tsc`，启用空闲页上报，核对 `/data` 实际父盘为 write through。未移植旧镜像的二进制补丁和执行桥。

对照 [0.49.0 的补丁系列](https://github.com/ModAVD/ModAVD/blob/63ddda722d3afd460bef90eed1f1f3bcdaf1bd92/patches/BASE.md)，
gfxstream 的第 1、2、14、15、17、23、24、52、54、87、91、92 条能按原补丁顺序叠入实验源码。
应用成功不保证运行时会用到。例如 Windows 的 Bazel 目标用的是空实现的 CPU 纹理解码器。
时钟、空闲页回收、大块缓冲和按纹理选择 BC3 等改动按新接口适配。旧版终末地第 19 条修复仍需独立处理。

实验构建只在独立副本中使用。三份本机 ZIP 的 SHA-256 可区分构建，即使启动器显示的版本一样。

| 组 | SHA-256 |
| --- | --- |
| stock | `f429af54a1a1377aff3fdf125590cade517ec2772c6c1464bb8e8f1013407af0` |
| setup | `396f8955b2f20747ab3ceb4b2b024f034c41153312167ab0aea948a811ce4e98` |
| tuned | `0ffcca4c73b56a2153d6c9cc06db4536b6a7430d7c1f448c441ffcdc6d7e19cf` |

## 每组 4 次的中位数

| 客体 GiB | 组 | 桌面核数 | 绘制核数 | 绘制 FPS | 绘制私有提交 MiB | 绘制工作集 MiB | 退出后工作集 MiB |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 3 | release | 0.146 | 0.493 | 60.00 | 4403 | 2949 | 2894 |
| 3 | stock | 1.183 | 1.407 | 60.00 | 4401 | 3679 | 3581 |
| 3 | setup | 0.189 | 0.455 | 60.00 | 4381 | 3479 | 3407 |
| 3 | tuned | 0.259 | 0.484 | 60.00 | 3639 | 3378 | 3312 |
| 6 | release | 0.160 | 0.548 | 60.00 | 7471 | 3007 | 2957 |
| 6 | stock | 1.215 | 1.443 | 59.90 | 7467 | 4337 | 4253 |
| 6 | setup | 0.246 | 0.447 | 60.00 | 7421 | 3664 | 3587 |
| 6 | tuned | 0.335 | 0.497 | 60.00 | 6715 | 3553 | 3482 |

- 同为 3 GiB，tuned 比 stock 少约 762 MiB 私有提交和 302 MiB 工作集。
  比 release 少约 764 MiB 私有提交，但工作集仍多约 428 MiB，停止应用后多约 418 MiB。
- tuned 从 6 GiB 降到 3 GiB，私有提交少约 3076 MiB，工作集少约 176 MiB。
  两项反映提交量和驻留量，不能相加。3 GiB 也不限制宿主进程的总用量。
- 6 GiB 的绘制工作集波动明显。stock 为 4295.0–6098.5 MiB，tuned 为 3475.4–5755.1 MiB。
  第 3 轮三种 API 37 配置在桌面时就已升高，私有提交未同步升高。原因待查，保留该轮。
  表中是多项改动一起使用的结果，不能据此分配每个补丁的贡献。

## 测量和限制

每轮每档内按不同顺序串行冷启动，保留实例数据，不清 Windows 文件缓存。桌面观察 15 秒，
用同一个自制 arm64-v8a GLES 应用交叉检查应用、adb 和 gRPC 读回的四色图，再运行动态片元着色器场景。
预热 4 秒，测 24 秒，停止该应用后再看 30 秒。32 次均在首次取色时通过。退出后再次确认系统服务仍在。

- QEMU 核数是进程 CPU 时间增量除以实际经过时间，1 表示占满一个逻辑核。
  CSV 的 `host_cpu_pct` 是绘制时整机 CPU 占用率。内存按秒采样，每阶段取中位数，退出后取第 26–30 秒。
  只统计 QEMU 进程，不另加管理器、启动器或显存。先求每次的数值，再跨轮取中位数。差额用未取整的中位数算。
- 应用每 30 帧记一次单调时钟。CSV 的 `draw_fps` 可由 `frames × 1,000,000,000 / elapsed_ns` 复核。
  简单场景接近刷新率上限，无法据此预测真实游戏的性能或卡死率。
- 另外用两种 ABI 的合成 ASTC 纹理比较 stock 和 tuned。两种内存档位合计 104 个用例、26,358,744 个采样点无不符。
  1024×1024 的 ASTC 4×4 sRGB 样本经选择性 BC3 转码，单图 Vulkan 内存需求减少 3 MiB，同尺寸 UNORM 不变。
  这些是纯色分块，未评估一般贴图的有损压缩画质。
- 未验证真实游戏、管理器的新实例流程、实际 MAA、窗口和异常断电安全。正式包的启动返回值还包括管理器设置，
  因此不把它和直接启动到客体开机标记的时间放在一起比较。

## 3 GiB 的内存分项和短轮询

[独立复测的逐次汇总](windows-memory.csv)中，`series=spin` 的九次冷启动与前 32 次分开计。
正式包为参照。另两组在同一台已初始化的 API 37 实例上，用同一个诊断版启动器，在图形命令队列空闲时分别短轮询 0 和 200 微秒。
该启动器只增加开关传递，QEMU 和 gfxstream 二进制摘要与 tuned 一致。已逐次核对生效日志，三组轮换顺序各跑三次。
正式包的轮询值没有单独测量，CSV 对应位置留空。

| 组 | 桌面核数 | 绘制核数 | 绘制 FPS | 绘制工作集 | 3 GiB 区域驻留 | 其余驻留 | 退出后工作集 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| release | 0.151 | 0.473 | 60.00 | 2929 | 2307 | 607 | 2878 |
| spin0 | 0.195 | 0.491 | 60.00 | 3273 | 2887 | 377 | 3216 |
| spin200 | 0.235 | 0.506 | 60.00 | 3311 | 2914 | 397 | 3252 |

内存单位为 MiB。另在绘制采样结束、应用仍运行时，使用
[VirtualQueryEx](https://learn.microsoft.com/windows/win32/api/memoryapi/nf-memoryapi-virtualqueryex) 和
[QueryWorkingSetEx](https://learn.microsoft.com/windows/win32/api/psapi/nf-psapi-queryworkingsetex)
核对本次 QEMU 进程的区域大小和页面驻留状态。每次都只有一个大小为 3072 MiB 的私有分配，表中按它估计客体 RAM 的驻留量。
“其余驻留”用该时刻的工作集减去这块区域的驻留量。两项是单点采样，且各列独立取中位数，合计不一定等于绘制阶段的中位数。

spin200 在这块区域内比正式包多驻留约 607 MiB，其余部分反而少约 210 MiB。关掉短轮询后，
桌面 CPU 中位数少约 0.04 核，两组各轮有重叠。短轮询不能解释主要的驻留差距。

停止应用后，从 `/proc/buddyinfo` 按阶数汇总空闲块。当前设置 `page_reporting_order=9`，4 KiB 页对应 2 MiB 的最小上报块。
release 和 spin200 的 不小于 2 MiB 的空闲块总量中位数分别为 760 和 154 MiB。这给出了进一步试验上报粒度的依据。
spin0 第一次没有采集空闲块分布，相关字段留空。

## 空闲页上报的最小块

[逐次汇总](windows-memory.csv) 中 `series=page` 又做了九次冷启动。沿用同一台 3 GiB API 37 实例，
固定图形短轮询为 200 微秒，每档三次，轮换顺序。只调整客体的
[page_reporting_order](https://github.com/torvalds/linux/blob/v6.12/mm/page_reporting.c#L259)，
核对实际页大小、参数读回和 Windows 回收日志。order9、order4、order2 分别对应 2 MiB、64 KiB、16 KiB。
表中内存单位为 MiB，采样方法同上。

| 组 | 桌面核数 | 绘制核数 | 绘制 FPS | 绘制工作集 | 3 GiB 区域驻留 | 其余驻留 | 退出后工作集 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| order9 | 0.205 | 0.480 | 59.96 | 3302 | 2903 | 399 | 3251 |
| order4 | 0.531 | 0.536 | 50.35 | 3010 | 2608 | 401 | 2924 |
| order2 | 0.971 | 1.072 | 14.18 | 2926 | 2459 | 399 | 2714 |

64 KiB 组比 2 MiB 组少约 292 MiB 绘制工作集，但三轮帧率都低于 53 FPS。
16 KiB 组再少约 83 MiB，三轮都低于 16 FPS。私有提交中位数只差约 6 MiB。
应用按每 30 帧的时间戳计数，卡顿时前后两个计数点的跨度可能超过宿主的 24 秒采样窗。
不建议在此配置上默认持续使用这两种小块。

## 限制回收发生的时机

[逐次汇总](windows-memory.csv) 的 `series=policy` 另做 12 次冷启动，每组 3 次。
沿用同一台 3 GiB API 37 试验机、同一套程序和 200 微秒短轮询。`report_order` 和 `min_block_kib`
记桌面阶段的配置。桌面采样结束后、进入测试应用前执行下表所列的动作，再等 2.5 秒。
这段时间不计入随后测得的应用 FPS。各项内存单位为 MiB。

- base9 一直用 2 MiB，steady6 一直用 256 KiB。
- start4 在桌面阶段用 64 KiB，进入应用前改回 2 MiB。
- compact9 一直用 2 MiB，进入应用前仅在测试客体内请求一次
  [内存规整](https://docs.kernel.org/6.12/admin-guide/sysctl/vm.html#compact-memory)，未清页缓存、未修改 Windows 设置。

| 组 | 桌面核数 | 绘制核数 | 绘制 FPS | 绘制工作集 | 3 GiB 区域驻留 | 其余驻留 | 退出后工作集 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| base9 | 0.184 | 0.456 | 60.00 | 3335 | 2956 | 389 | 3281 |
| steady6 | 0.283 | 0.462 | 59.24 | 3196 | 2814 | 387 | 3132 |
| start4 | 0.576 | 0.439 | 60.00 | 3111 | 2730 | 381 | 3058 |
| compact9 | 0.215 | 0.462 | 60.00 | 2711 | 2325 | 386 | 2652 |

compact9 比 base9 少约 624 MiB 绘制工作集。两组都约 60 FPS，其他区域的驻留量接近。
compact9 三次规整分别花了 2.12、1.27、1.26 秒（`action_ms` 含 adb 往返）。
不小于 2 MiB 的空闲块总量中位数从规整前的 190 MiB 变为停止应用后的 744 MiB。
这项试验用到了客体权限，且会增加启动阶段的等待。未在游戏运行中执行，未设为默认值。
`draw_report_order` 是切换后的读回值。

## 3 GiB 实例上的 ARM64 前台分配

[六次压力测试](windows-pressure.csv)单独计数。使用与主表 tuned 相同的 API 37 试验盘，最小上报块保持 2 MiB。
不规整与规整一次各三次冷启动，按先后、后先、先后交替。应用启动前执行对应动作，再等 7 秒，读取工作集。
自制 arm64-v8a 应用保持前台绘制，原生线程按 64 MiB 分段写入，最多 1 GiB。可用内存不足时会少分配或提前结束。

本轮每次都完整写入 1 GiB，持有约 24 秒，按 64 位字逐个校验，无不符。
每次在持有期核对 60 个流式截图样本，系统服务保持运行。表内是三次中位数，内存单位 MiB。
启动前和持有中为单点采样，持有期 FPS 取约 10 秒，不包含内存填充与读回。
释放应用内存、停止并卸载测试应用后，再取第 26–30 秒的工作集中位数。

| 设置 | 启动前工作集 | 持有中工作集 | 结束后工作集 | 持有中私有提交 | 持有期 FPS |
| --- | ---: | ---: | ---: | ---: | ---: |
| 不规整 | 3269 | 3504 | 3239 | 3628 | 60.00 |
| 规整一次 | 2887 | 3527 | 2876 | 3649 | 60.01 |

单次规整把应用启动前的工作集降低约 382 MiB，应用退出后仍低约 364 MiB。
持有 1 GiB 时两组的工作集都在 3500 MiB 左右，规整组没有减少。
规整操作的耗时中位数为 1.23 秒，之后应用写满 1 GiB 的耗时中位数也从 1.13 秒升到 2.26 秒。
这个代价对首次加载很重要，不应只按桌面内存选择默认值。测试没有使用实际游戏资源。

## 合并优化版的功能复核

- **渲染和退出**。3 和 6 GiB 分别用 x86_64、arm64-v8a 的自制应用创建 Vulkan 交换链。
  每个组合各呈现 600 帧并验证图案。另在呈现中停止自制应用共 12 次，Activity 服务一直可用，system_server 进程未换。
- **暂停恢复**。在 3 GiB 实例请求暂停 1、2、3 秒，分别恢复。宿主经过时间减客体运行时间增量约为 1.06、2.06、3.05 秒。
  恢复后时钟源仍为 tsc，四色图和流式截图通过。未验证快照。
- **截图**。独立转换程序用 gRPC MMAP 取图、交换颜色通道并写入测试共享内存。3 轮各发布 240 帧，
  ModAVDExtras 和 MuMu 兼容接口分别读回 1435、1408 个样本，全帧校验均无不符。
  允许重复读取，兼容接口也不带帧号。尚未接入实际 MAA。
- **数据盘**。3 GiB 实例的 `/data` 父盘为 vdc，缓存模式为 write through。
  以 4 KiB 到 1 MiB 的 4709 次混合缓冲写和直接写生成 1 GiB 测试文件。
  同步后和正常关机再冷启动后读回的 SHA-256 均为
  `d09f955ea6448e89a6537e25bdc68932f07aef49e574c6bc17fc96298d5aa77e`，与宿主独立计算值一致。
- **客体模块**。原始和合并优化构建都记录了 `test_meminit` 被内核禁止，`snd_aloop` 和 `vkms` 在加载器的禁用列表中，
  随后 `dlkm_loader` 报告加载未完成。两台客体都能开机，Activity 服务可用。
  [启动器源码](https://android.googlesource.com/platform/hardware/generic/goldfish/+/e5796de409e8e612fa969f313ceabb4a9ea61d93/emulator/launcher/launch_qemu/kernel_device.cc#40)
  对 API 34–37 显式设置了 `module_blacklist=test_meminit`。本次保留原策略，未断定这条告警对所有场景都无影响。

## 在新引擎上核对 API 37 的 3 GiB 配置

迁移目标是直接用新引擎搭配 API 37。经典引擎跑 API 37 仅作对照。
用新的测试实例和独立数据盘，不要把新引擎指向日常实例。按[仓库约定](../../../AGENTS.md)使用测试根的私有 adb 端口，关机前先同步。

Windows 上新旧引擎分盘、分端口后，仍可能共用实例发现目录。实测新引擎退出时，
仍在线的经典无头实例丢失了 `pid_*.ini`，进程和 adb 连接都还在。
可以先导出、同步并正常关闭旧测试实例，再启动新版。需要同时运行时，只给新引擎进程设置独立的
`LOCALAPPDATA`，并确认两边的发现目录确实不同。不要修改系统或用户的全局环境变量。

官方预览包 `emulators;16969890` 配 Google APIs x86_64 的 `37.0_r08` 镜像，实测只传 `-memory 3072`
会升到 4096 MiB。只设 `hw.ramSize=3072` 并传 `-lowram` 也会升到 4096 MiB。
同时传 `-memory 3072 -lowram` 后，QEMU 收到 `-m 3072`，客体 `/proc/meminfo` 的 `MemTotal`
从约 4,006,000 KiB 降到约 3,040,000 KiB，`hardware-qemu.ini` 却仍写 4096。
[写硬件配置](https://android.googlesource.com/platform/hardware/generic/goldfish/+/e5796de409e8e612fa969f313ceabb4a9ea61d93/emulator/libs/hardware_config/memory_config.cc#244)
和[生成 QEMU 参数](https://android.googlesource.com/platform/hardware/generic/goldfish/+/e5796de409e8e612fa969f313ceabb4a9ea61d93/emulator/launcher/launch_qemu/memory_device.cc#46)
是两步。换构建后分别核对启动参数和客体实测值，再正常关机、冷启动复核。
3 GiB 指客体内存。宿主进程的私有提交和工作集要单独量。

本次自编的 `37.1.11-internal-developer` 用同一对参数也能以 3 GiB 启动。
启动器会验证临时目录的所有者。如果日志指出父目录不受信任，给该进程的 `ANDROID_TMP`
指定工作区内由当前用户拥有的全新专用路径，让启动器自行创建。不要放宽共享目录的权限。

## 做同机对照前

固定测试用的 adb 路径和实例的私有端口。记录引擎构建号、镜像修订、实际 Vulkan 设备和客体初始化状态。
本次用 4 核、720p、60 Hz，无头、无快照。保留各自的数据盘，按组轮换冷启动。
管理器的启动返回值包含开机设置，直接启动只计到 `sys.boot_completed=1`，两者不能直接相减。

和正式包比 CPU 时，先核对客体蓝牙状态。[管理器的首次开机设置](https://github.com/ModAVD/ModAVDManager/blob/3e78b687ed7486ff0fbe3e1f21d77b92e1acf162/internal/emu/firstboot.go#L81-L90)
会关闭客体蓝牙。此次自编包用 `-no-netsim` 时，原始镜像开着蓝牙，蓝牙服务在桌面就占约一个逻辑核。
在隔离的测试实例上复用这项设置后，同步、正常关机再冷启动测量。刚关闭蓝牙时，这个开销可能仍在。

- **音频**。此版本的[启动器](https://android.googlesource.com/platform/hardware/generic/goldfish/+/e5796de409e8e612fa969f313ceabb4a9ea61d93/emulator/launcher/launch_qemu/audio_device.cc#48)
  在 `-audio none` 下仍启用混音。`-no-audio` 会停用混音，但仍创建虚拟声卡。
- **画面**。先确认客体已唤醒，再用已知图案交叉检查应用、adb 和 gRPC 读回。
  [getScreenshot](https://android.googlesource.com/platform/hardware/generic/goldfish/+/e5796de409e8e612fa969f313ceabb4a9ea61d93/emulator/plugin/grpc/services/emulator_controller_methods/display_service.cc#638)
  可能在没有首帧时返回 `UNAVAILABLE`。单独记录这种情况、全黑图和像素不符。尺寸和帧号正常也可能是黑屏。
- **内存**。分别采样桌面、固定负载和停止测试应用后的 QEMU 工作集和私有提交，按阶段取中位数。
  这两项不能相加。先用同一镜像核对初始化的影响，再评估宿主优化。
  验证 Windows 空闲页上报时，用同一候选包里的管理器和重编的 QEMU 11，在同一台机器上对照关闭和开启上报的结果。
  确认开启组确实收到客体上报，分阶段记录 QEMU 的私有工作集（`Working Set - Private`）和私有提交量（`Private Bytes`）。
