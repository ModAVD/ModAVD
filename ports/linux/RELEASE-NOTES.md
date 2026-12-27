#### Linux x64

将整包解压到当前用户可写、路径只含 ASCII 字符的新目录，运行 `./modavd-gui`。整包带 Flutter 管理器、命令行和 Fishtank 独立窗口。主机需要 KVM、GTK 3、显卡驱动和 X11 或 XWayland。请按包内 `README.md` 的 Linux x64 说明单独准备 Android SDK 平台工具、模拟器、Next 引擎和 Android 17 系统镜像。在安装目录运行 `./modavd --root "$PWD" check` 检查环境。

Extract to a new writable directory with an ASCII-only path and run `./modavd-gui`. The package includes the Flutter manager, CLI and Fishtank window. The host needs KVM, GTK 3, graphics drivers and X11 or XWayland. Follow the Linux x64 section of `README.en.md` to install Android SDK Platform-Tools, the emulator, the Next engine and the Android 17 system image separately. Run `./modavd --root "$PWD" check` in the installation directory to check your setup.
