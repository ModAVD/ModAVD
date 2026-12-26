# Windows Next 内存测试

在 x64 Native Tools 命令行里，给 test_allocator.py 传入应用补丁后的 QEMU 源码目录。脚本用 MSVC 编译并运行单线程分配器测试，检查首次访问、DMA 跨块、保留区、释放后重新访问和快照固定。

在独立安装目录中使用同一个新编译的 QEMU。开机前在 qemu-system-x86_64.exe 旁创建空文件 modavd-lazy-ram.enabled 来启用，移走该文件恢复默认。这个开关作用于该安装目录下后续启动的所有实例。启用时核对日志里的 WHPX: lazy RAM active 和 balloon reporting negotiated。关闭时核对没有前一行。快照读写会让本次运行恢复完整提交。系统提交额度不足时，设备可能等待内存恢复。

用 Android NDK 的 x86_64-linux-android30-clang 加 -O2 编译 pressure.c。在新建的 Android 17 测试实例里用私有 ADB 端口推到 /data/local/tmp 并运行。它对 768 MiB 匿名内存每 4 KiB 写入一个数，读回核对十次，停两秒后释放。八秒后重复。输出三列分别是轮号、写入用时和单次读回用时，单位为毫秒。非零退出码表示失败。

保持实例配置一致，交替开关多轮。记录开机时间、桌面空闲、打开设置、写入、释放后和重新访问后的 QEMU 私有提交量、私有工作集与峰值。比较中位数并保留每轮数据。游戏帧时间和加载耗时需要在测试账号上另测。
