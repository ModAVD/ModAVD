#### Linux x64

将整包解压到当前用户可写、路径只含 ASCII 字符的新目录，运行 `./modavd-gui`。整包带 Flutter 管理器、命令行和 Fishtank 独立窗口。主机需要 KVM、GTK 3、显卡驱动和 X11 或 XWayland。请按包内 `README.md` 的 Linux x64 说明单独准备 Android SDK 平台工具、模拟器、Next 引擎和 Android 17 系统镜像。在安装目录运行 `./modavd --root "$PWD" check` 检查环境。

旧版和单独的 FlutterUI 预览包需先手动安装一次整包。主仓发布更高版本的 Linux x64 整包后，可在「应用设置 → 管理器更新」里点「检查更新」和「下载并安装」。请先保存游戏进度。更新保留 SDK、实例和配置，管理器重启后需自行打开实例。

Extract to a new writable directory with an ASCII-only path and run `./modavd-gui`. The package includes the Flutter manager, CLI and Fishtank window. The host needs KVM, GTK 3, graphics drivers and X11 or XWayland. Follow the Linux x64 section of `README.en.md` to install Android SDK Platform-Tools, the emulator, the Next engine and the Android 17 system image separately. Run `./modavd --root "$PWD" check` in the installation directory to check your setup.

If you have an older version or the standalone FlutterUI preview, install the full package manually once. When a newer Linux x64 package is available in the main repository’s releases, open App settings → Update manager, then select Check for updates and Download and install. Save your game first. The update keeps your SDK, instances and settings. Reopen your instances after the manager restarts.
