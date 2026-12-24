ModAVD · Linux x64

在可写的新目录解压，路径只用 ASCII 字符。普通用户运行 ./modavd-gui 打开
Flutter 管理器。桌面快捷方式可用 ./install-desktop.sh 安装，移动目录后重装。
请保留 ui/flutter 和 ui/fishtank，后者负责显示 Next 实例。无需另装 Flutter。

开机需要 KVM、GTK 3、显卡驱动和 X11 或 XWayland。请按 Google 的适用许可
另行准备下列组件，保留原目录结构和执行权限。不要把旧实例覆盖到新目录。

  sdk/emulator/             Linux Emulator 37.3.10，提供 qemu-img
  sdk/emulator/engine-next/ Preview 37.1.11 (17204250) 中 emulator/ 的内容
  sdk/platform-tools/       Android SDK Platform-Tools
  sdk/system-images/android-37.0/google_apis_playstore/x86_64/   Android 17

在本目录运行 ./modavd --root "$PWD" check 核对环境，确认后再新建实例。
使用管理器正常关机，关闭游戏窗口后 Android 仍可能在运行。

桌面打开目录需要 xdg-open。更新需要 Python 3.11 或更高版本。可在管理器
的设置中检查更新，核对新版后确认要关机的实例。手动更新请先核对官方
附件的 SHA-256，另解压到新目录，正常关机并退出管理器，在新目录执行
./update.sh "/旧安装目录"。之后仍从原目录启动。保留 sdk、avd 和配置。
仅支持带同格式清单的安装目录。更新前备份重要数据，更新时不要断电。
若回滚未完成，请勿重启。保留隐藏目录 .modavd-update-*，查看安装目录
中的 RECOVERY-*.txt，按说明恢复旧版。

Extract into a new writable directory with an ASCII path. Run ./modavd-gui
as your desktop user. The Flutter manager and Fishtank window are bundled.
Optionally run ./install-desktop.sh to add a desktop entry for this location.
Keep your old installation and instances separate.

Use KVM, GTK 3, working graphics drivers and X11 or XWayland. Obtain the
Google SDK components listed above separately under the applicable terms.
Keep their permissions and put the contents of the Preview emulator/ folder
directly in sdk/emulator/engine-next/. Check with ./modavd --root "$PWD" check
before creating an instance. Shut down Android from the manager.

Use xdg-open for desktop folders and Python 3.11+ for updates. Check for
updates in Settings, or verify the published SHA-256 and extract elsewhere.
For manual updates, shut down instances, exit the manager and run
./update.sh "/path/to/previous/install" from the new folder. Both installs
need a compatible manifest. Keep starting the manager from the old folder.
SDK, instances and configuration stay in place. Back up important data
first and keep power connected during installation.
If rollback fails, do not restart. Keep the hidden .modavd-update-* folder
and look for RECOVERY-*.txt in the installation folder for recovery steps.

See LICENSE, NOTICE, LICENSES/ and ui/flutter/data/flutter_assets/NOTICES.Z.
The Qt libraries in ui/fishtank/lib64/qt/ are dynamically linked. See the
matching linux-x64-sources.tar.gz for source and build details.
