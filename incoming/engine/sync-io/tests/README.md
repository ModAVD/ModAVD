# 新引擎的同步写入与完成通知回归测试

基准为 ModAVDQemu 的 `32e1eba0ac9f34776fec8699693e5ff01d35c7e4`。在临时检出的源码中按编号应用本主题的四个补丁。前三个可独立验证，第四个让单笔短写和刷盘在满足条件时省去一次完成回调调度。

- 线程池保持请求先进先出，优先唤醒刚空闲的线程。工作线程在锁内发布结果，事件循环取出一批完成项。取消同样入队，回调重入仍能取到剩余结果。
- qcow2 按脏位的变化维护计数。无需写回元数据时跳过扫描。写回失败不会清掉脏位，底层文件的刷盘保持原路径。
- POSIX 普通文件使用独立 I/O 线程、缓冲写入且长度不超过 32 KiB 时，可以直接调用原写函数。一次写入耗时达到 64 微秒或出错后，该文件在接下来的 250 毫秒里使用线程池。第一次慢写期间同一 I/O 线程仍可能等待。主循环、直接 I/O、专用异步后端和 Windows 文件路径保留原分派。
- 仅 virtio-blk 交出所有权的单笔写入和刷盘可同步回调。请求已经成功返回、没有其他在途操作、处于普通回调上下文且没有录制回放时才生效。失败及异步操作按原流程返回。设备仍按正常次序更新状态、已用环和中断。

补丁没有改变写缓存、FUA、屏障、错误策略或磁盘格式。若启动器已设置 `cache.no-flush=on`，来宾同步并不代表宿主已刷盘。性能测试应固定缓存配置，在另一组中用 `cache.no-flush=off` 独立验证。

## 直接驱动设备

需要开启 QTest 的 x86_64 系统模拟器、同目录的 `qemu-img` 和 `qemu-io`，以及对应固件目录。脚本只新建临时磁盘，通过标准输入输出驱动 PCI 队列。QMP 通过临时回环端口连接测试进程。请为整次运行设置外部超时。

```sh
python3 -B -I virtio_sync.py "$BUILD/qemu-system-x86_64" "$SRC/pc-bios"
python3 -B -I virtio_sync.py "$BUILD/qemu-system-x86_64" "$SRC/pc-bios" --iothread
```

Windows 原生使用 `.exe` 文件名。Linux 交叉验证时使用独立的 `WINEPREFIX`，传入 `.exe` 文件和 `--wine`。可同时传 `--iothread`。每次应有 18 个 `ok`，退出码为 0。

测试覆盖开启和关闭来宾写缓存两条路径。正常用例批量提交四笔不连续写入，跨过环尾，逐个核对完成项、状态、通知和落盘内容。故障用例在写入、刷盘、L2 表或引用计数块更新时注入一次立即或异步错误，要求来宾收到错误，重试后成功读回。qcow2 用例关闭设备后还会运行 `qemu-img check`，转换成普通镜像再读回。

## 统计调度次数

用带日志跟踪后端的原版和修改版各执行一次。也可去掉 `--iothread` 对照主循环，或给 Windows 可执行文件加 `--wine` 在隔离的 Wine 前缀里复查。使用 `--count-dispatch` 时只做计数，常规的 18 个用例仍需单独跑。

```sh
python3 -B -I virtio_sync.py "$BUILD/qemu-system-x86_64" "$SRC/pc-bios" --iothread --count-dispatch 128
```

命令先分配一个临时 qcow2 映射，打开设备并准备队列，再通过 QMP 启用跟踪。每次依次写 8 KiB 到不同的扇区并发起一次刷盘。每一步都等待完成状态和中断。所有请求结束后立即停用跟踪，关闭引擎并检查磁盘和每块数据。`cache.no-flush=off` 始终保持。

输出分别给出两种来宾写缓存配置的线程池提交次数、完成队列回调次数和设备完成总数。128 组必须收到 256 个成功完成，线程池提交与返回数量必须相等。`generic_cb_bh` 记录名为 `cb` 的一次性回调，包含 `replay_bh_schedule_oneshot_event` 使用的通用标签，不能当作某个函数独占的计数。该测试仅用于核对分派路径，不用于估算系统上下文切换、写入吞吐、掉电保护或游戏帧率。

## 确认写入后的异常退出

下面的命令只终止脚本为本次测试启动的 QTest 子进程。只能在原生环境使用，不能传 `--wine`。可叠加 `--iothread`。

```sh
python3 -B -I virtio_sync.py "$BUILD/qemu-system-x86_64" "$SRC/pc-bios" --check-abrupt
```

脚本创建独立的 8 MiB 合成底盘和 qcow2 写层。在 64 个不同簇各写 8 KiB。写缓存关闭时等最后一笔写入成功，开启时再发出刷盘并等成功，然后直接终止该进程。重新检查镜像、逐字节核对写层合成结果和底盘。它能发现进程异常退出后遗漏的已确认数据，无法模拟宿主突然断电或 SSD 缓存失效。

## 线程池与 QOS

`qemu-tests.diff` 是测试专用差异文件。可在测试用源码树中单独运行 `git apply`，其中只有两个 QEMU 测试文件。请勿将它加入引擎的发布补丁序列。

```sh
git -C "$SRC" apply "$TESTS/qemu-tests.diff"
ninja -C "$BUILD" tests/unit/test-thread-pool tests/qtest/qos-test qemu-system-x86_64 qemu-img
"$BUILD/tests/unit/test-thread-pool"
export QTEST_QEMU_BINARY="$BUILD/qemu-system-x86_64"
export QTEST_QEMU_IMG="$BUILD/qemu-img"
"$BUILD/tests/qtest/qos-test" -l
```

要求线程池 10 项通过。新增用例覆盖回调内提交、嵌套轮询、带负载缩容和有待启动或空闲线程时释放。按本机构建的列表用 `-p` 逐项执行 x86_64 PC 的 `virtio-blk-pci` 用例，含 `sync-flush`、`flush-fail-async`、`flush-fail-immediate`。确保固件路径可用，并核对实际执行数量。Wine 环境若缺少 QOS 所需的本地套接字支持，可运行上面的标准输入输出测试。

## 设备实测

请使用关机状态的同一数据盘快照，交替运行基准和修改版，每次重建私有写层。分别记录游戏冷启动、固定刷新率窗口下的帧间隔、同步延迟、应用写入吞吐和宿主换页。压测文件放在独立临时目录，写完逐块读回，关机后检查镜像。在 Linux、Windows、macOS 的原生加速器上分别确认，跨平台编译和模拟测试无法代替真实设备数据。
