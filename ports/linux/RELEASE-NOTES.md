#### Linux x64 · 0.64.0

Linux 整包与 Windows 同步到 **0.64.0**，管理器升级到 **1.13.0**，Digitalis 升级到 **1.2.6**。

- Digitalis 修复了部分 ARM64 游戏启动闪退、登录前卡住的问题，包括《阴阳师》国服和《蔚蓝档案》国服。
- 在会向 Android 提供 IBT 防护的电脑上，管理器默认跳过不兼容的 KernelSU 模块，改用 Google 转译，避免反复重启。
- 用命令行带窗口启动游戏时，管理器会先确认窗口已打开。加上 `--wait` 可以等到游戏退出。

Linux 实例窗口沿用 Fishtank 0.1.1。本次 Windows 新增的录制回放、循环宏和扩展按键暂未同步到 Linux。

升级前请保存进度，关闭并备份实例。已有 0.61.2 整包的用户可在正式发布后从管理器检查更新。首次安装请解压到路径只含 ASCII 字符的新目录，确保当前用户可写。需要 KVM、GTK 3、显卡驱动和 X11 或 XWayland。按包内 `README.md` 准备 SDK、Next 引擎和 Android 17 镜像，运行 `./modavd-gui`。

**KernelSU 启用后，客体 ADB shell 拥有 root 权限，普通应用默认没有授权。** 如需关闭 KernelSU 和 Digitalis，在实例 `modavd.toml` 的 `[guest]` 下设置 `next_kernelsu = "off"`，关机后再启动。

Linux and Windows share package version **0.64.0**, with Manager **1.13.0** and Digitalis **1.2.6**.

- Digitalis fixes startup crashes and sign-in hangs in some ARM64 games, including the mainland Chinese releases of Onmyoji and Blue Archive.
- When KVM exposes IBT to Android, the manager skips the incompatible KernelSU module by default and uses Google translation to prevent boot loops.
- When launching a game from the CLI with `--window --launch`, the manager checks that the window is open first. Add `--wait` to wait for the game to exit.

Linux keeps Fishtank 0.1.1. The new Windows recording and playback, looping macros and extra key mappings are unavailable on Linux.

Save your progress, shut down and back up your instances first. Users of 0.61.2 can check for updates in the manager after the official release. For a fresh install, extract to a new writable directory with an ASCII-only path. You need KVM, GTK 3, graphics drivers and X11 or XWayland. Follow `README.en.md` to install the SDK, Next engine and Android 17 image, then run `./modavd-gui`.

**KernelSU gives the guest ADB shell root access. Apps have no grant by default.** To disable both KernelSU and Digitalis, set `next_kernelsu = "off"` under `[guest]` in the instance’s `modavd.toml`, then cold boot.
