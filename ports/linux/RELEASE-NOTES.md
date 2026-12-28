#### Linux x64

将整包解压到当前用户可写、路径只含 ASCII 字符的新目录，运行 `./modavd-gui`。整包带 Flutter 管理器、命令行和 Fishtank 独立窗口。主机需要 KVM、GTK 3、显卡驱动和 X11 或 XWayland。请按包内 `README.md` 的 Linux x64 说明单独准备 Android SDK 平台工具、模拟器、Next 引擎和 Android 17 系统镜像。在安装目录运行 `./modavd --root "$PWD" check` 检查环境。

整包自带 Digitalis 和 KernelSU。Android 17 x86_64 Google Play 实例默认优先使用 Digitalis，无法使用时回退到 Google 原生转译。首次安装模块时会自动多冷启动一次。**KernelSU 会让客体 ADB shell 获得 root，普通应用默认没有授权。** 要关闭 KernelSU 和 Digitalis，请在实例 `modavd.toml` 的 `[guest]` 下设 `next_kernelsu = "off"`，下次冷启动生效。

实例启用声音并冷启动后，点标题栏的扬声器打开安卓音量面板，在按钮上滚动鼠标滚轮调节音量。

独立管理器和没有整包更新功能的旧版需先手动安装整包。已有整包可在「应用设置 → 管理器更新」检查并安装主仓发布的新版。先保存游戏进度。更新保留 SDK、实例和配置，管理器重启后需自行打开实例。

Extract the Flutter manager, CLI and Fishtank window to a new writable directory with an ASCII-only path. Run `./modavd-gui`. You need KVM, GTK 3, graphics drivers and X11 or XWayland. Follow `README.en.md` to install Android SDK Platform-Tools, the emulator, Next engine and Android 17 image separately. Check with `./modavd --root "$PWD" check`.

Digitalis and KernelSU are included. Android 17 x86_64 Google Play instances prefer Digitalis and fall back to Google translation if needed. Initial setup takes one extra cold boot. **KernelSU gives the guest ADB shell root access. Apps have no grant by default.** To disable both, set `next_kernelsu = "off"` under `[guest]` in the instance’s `modavd.toml` and cold boot.

Enable sound and cold boot. Click the title bar speaker for Android’s volume panel or scroll over it to adjust volume.

Standalone managers and older builds without updates need a manual installation first. For newer releases from the main repository, go to App settings → Update manager → Check for updates → Download and install. Save your game first. Updates keep the SDK, instances and settings. Reopen instances after the manager restarts.
