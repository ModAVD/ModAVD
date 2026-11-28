# 进程内链接器（实验）

把 ndk_translation 0.2.3 优化档区域之间的直接出口，从「读一次二级表槽再间接跳转」改成直接跳转。
代码编进伴生库 `libmodavd_gate.so`，**默认关**，只认 build-id `553ba82b76bb5a11fd1d67b2c7e01b75` 这一版转译层；
转译层是闭源二进制，这里只记偏移、挂它自己的 GOT 槽，不改它的文件。

还没有上机验证过，只做了宿主上的测试。不要在生产实例上打开。

## 开关

| 属性 | 取值 | 作用 |
|---|---|---|
| `modavd.chain` | 0 / 1，默认 0 | 总开关。zygote 启动时读一次：不是 1 就一个 GOT 槽都不动；进程启用时再读一次 |
| `modavd.chain.stage` | 0–3，默认 0 | 做到哪一步，见下。不是 0–3 的值一律当 0 |
| `modavd.chain.target` | 包名，逗号分隔 | 对哪些包启用（属性值最长 91 字节）。和执行桥的名单无关 |
| `modavd.chain.window_mb` | 32–2040，默认 1024 | 代码池窗口的大小（含顶部的桩区） |
| `modavd.chain.verify` | 0 / 1 | 校验模式：写完就解码核对、每秒抽查一批链接、链上的出口经每目标一份的垫片先把 rcx 装成非规范地址；zygote 启动时为 1 还会多挂两个只计数的替身 |
| `modavd.chain.stats_sec` | N，默认 0 | 每 N 秒往 logcat 打一行计数，标签 `modavd_chain`；0 不打 |
| `modavd.chain.disable` | 1 | 让正在跑的进程停用：所有出口指回桩，之后不再改写、不再链接；进程启动时是 1 就不启用 |

`modavd.chain` 和 `modavd.chain.verify` 是在 zygote 里决定装不装（装几个）替身的，所以改它们要重启 zygote（`setprop ctl.restart zygote`）才生效；其余属性在应用进程启动时读。

装之前除了 build-id，还核 18 处转译层代码（只记偏移和哈希）：替身依赖的结构偏移、kind 取值、栈上传的参数、实例地址、6 个函数的入口，以及二级表下标的三处口径（必须同为原版或同为 B2 补丁）。任何一处不符就不装。

进程启用时还要三样东西，缺了就降级并打一行：`MADV_WIPEONFORK`（没有就不建表、最多阶段 1）、转译层「翻译中 / 作废中」两个槽值（对不上最多阶段 1）、阶段 3 的 `membarrier(SYNC_CORE)`（注册不了而 CPU 不是 AMD 时最多阶段 2）。

## 四个阶段

| 阶段 | 做什么 | 写哪里 |
|---|---|---|
| 0 | 4 个替身原样转发并计数：翻译量、每个优化档区域的直接出口数、作废的次数和范围、代码池增长 | 只写自己的表 |
| 1 | 代码池的块从一段连续的窗口里顺序切出来（任意两处都在 rel32 以内），块写满后不降成只读 | 不写生成码 |
| 2 | 每个优化档区域在公开之前（槽还是「翻译中」或「作废中」时），把直接出口改写成「跳到桩」；桩按目标共用，内容就是原来那 12 个字节 | 还没公开的区域、桩区 |
| 3 | 目标的槽里是它的优化档代码时，出口直接跳过去；作废前先全部指回桩并让别的核串行化一次（membarrier SYNC_CORE），作废后槽没变的再链回去 | 已公开代码里 4 字节对齐的 rel32 |

低阶段不执行高阶段的任何写入。运行中遇到对不上的情况（绊线、校验失败、没经过 fork 保护的子进程、公开前代码已经能进）就整体停用，进程按「多一跳的原样行为」继续跑。持链接锁时屏蔽异步信号；fork 回调从不无限期等这把锁。

## 文件

- `chain_scan.*`：认出口点的规则（纯函数）。
- `chain_patch.*`：出口点改写前后的字节形态（纯函数）。
- `chain_window.h`：窗口的切块算术。
- `chain_config.h`：属性怎么解析、实际跑哪个阶段（纯函数）。
- `chain_probe.h`：安装前的转译层探针（偏移和哈希，纯函数）。
- `chain_lock.h`：链接锁和 fork 的状态机（按操作系统参数化，宿主上能测）。
- `chain_table.*`：目标表、出口点表，公开前 / 公开后 / 作废前 / 作废后四个操作，停用、校验。不调系统、不分配内存、不加锁。
- `chain_runtime.cc`：安卓这一侧——读属性、装 GOT 替身、四个替身、窗口、信号屏蔽、membarrier、日志。
- `chain_api.h`：伴生库和 shim 调用的入口。

依赖三条前提（写槽者是封闭集合、对齐 rel32 改写的跨核可见性、链接后 rcx 不再被读）的地方集中在 `chain_table.cc` 的三个函数里：`SlotHolds`、`PublishRel32`、`Chainer::LinkDest`。离线查证的结论是前两条成立、第三条在 AMD 上有手册明文；校验模式的 rcx 垫片是第三条的保险。

## 宿主测试

`bridge\tests\chain\` 下的测试只编上面那些不依赖安卓的文件，在任何有 C++17 编译器的机器上都能跑：

```powershell
pwsh -File bridge\tests\chain\run-host-tests.ps1 [-Cxx <g++ 或 clang++>] [-OutDir <目录>] [-DumpDir <真实转储的目录>] [-Translators 'stock=<so>;hint=<so>;b2=<so>']
```

不给 `-DumpDir` / `-Translators` 时，用真实转储、真实转译库文件的几项会标成 skipped；转储的格式见 `bridge\tests\chain\dump_data.h`。`chain_runtime.cc` 只能用 NDK 编，宿主测试测不到它（锁、fork、属性和探针的逻辑已经抽到上面几个头文件里测）。

## 构建

和伴生库一起编，脚本不变：`pwsh -File bridge\scripts\build-companion.ps1`。和伴生库其余部分一样，这些文件里不能用 `thread_local`。
