安卓还没开完时关闭模拟器窗口，会先同步数据，再由 Android init 关机，避免等框架关机超时。
Closing the emulator during Android boot now syncs guest data and asks init to shut down promptly.
