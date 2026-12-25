# Linux x64 桌面包

用户下载 `ModAVD-X.Y.Z-linux-x64.tar.gz` 后解压到自己的可写目录，启动
`./modavd-gui`。这个包带 FlutterUI、管理器、命令行和 Fishtank 窗口。
Android SDK、Next 引擎和系统镜像由用户单独准备，详见随包的
[README.txt](README.txt)。首次安装不要向现有目录覆盖解压。

## 从组件组装

使用 Linux x64 和 Python 3.11 以上版本。在独立的工作目录准备以下输入。

- 从 [FlutterUI 的 Release](https://github.com/ModAVD/ModAVD-FlutterUI/releases)
  选定 Linux x64 tar.gz，核对发布记录和 SHA256SUMS.txt，将审核过的摘要传入
  `FLUTTER_SHA256`。管理器组件可以独立编号。要在设置里更新，须选支持
  `modavd-linux-desktop-v1` 的 FlutterUI。旧版的桌面界面不认识更新协议。
- 用本次审核的 AOSP 提交和补丁构建可移动的独立窗口，`FISHTANK` 指到直接含
  `fishtank` 和 `lib64` 的目录。核对 Qt 平台插件、字体、相对库路径与许可证。
  `LICENSES` 只放本次组件和依赖对应的许可证、版权声明。保留 Flutter 生成的
  `NOTICES.Z`。不要从日常使用的安装目录打包。
- 在没有开发环境路径的干净机器上检查动态库解析并实测窗口。打包检查覆盖必要文件、
  ELF 架构、权限、库链接和 FlutterUI 摘要，不能替代运行时验收。

在仓库根目录运行，`VERSION` 用整包版本号 X.Y.Z，`ASSETS` 为新建的输出目录。

```sh
python3 -B -I ports/linux/package.py --version "$VERSION" \
  --flutter "$FLUTTER_ARCHIVE" --flutter-sha256 "$FLUTTER_SHA256" \
  --fishtank "$FISHTANK" --licenses "$LICENSES" \
  --output "$ASSETS/ModAVD-$VERSION-linux-x64.tar.gz"
python3 -B -I tests/linux/test_package.py
```

核对输出摘要，保留构建记录。将对应提交的 FlutterUI、Go 管理器、窗口代码与补丁、
第三方组件对应源码和许可证、构建脚本、依赖版本、组包输入摘要及本目录一起整理
到干净的源码目录。逐项核对可重建性和再分发许可，去掉本机路径、凭据、构建产物和
个人信息。在该目录外执行以下命令，确认归档能在另一台机器上重建，再按
[发版指南](../../RELEASING.md) 接入同一 Release。

```sh
tar -czf "$ASSETS/ModAVD-$VERSION-linux-x64-sources.tar.gz" -C "$SOURCES" .
```

## 升级和验收

设置中的检查更新只看主仓最近 30 条 GitHub Release 中带 Linux x64 整包的正式版。
先验证发布的附件大小和 SHA-256，再由本机的 `update.py` 验证下载、解包和核对新旧
文件清单。确认清单之外新开的实例会中止这次升级。管理器正常关闭确认的实例后退出，
更新程序在原目录替换文件并重新打开管理器。需要 `/usr/bin/python3` 3.11 以上版本。

离线升级时先用官方 SHA256SUMS.txt 验证新包，在另一个目录解压。关掉所有实例、
管理器和窗口，进入新目录运行 `./update.sh "/path/to/old"`。从原目录重新启动。
两种方法都要求旧目录有同格式清单，保留目录本身、SDK、实例、配置、日志和快捷方式。
独立组件或更早的试用包请先备份并单独安装，不能把 SDK 版本当作整包版本来升级。

发布前用可丢弃的工作区验收首装、打开目录、KVM 启动、窗口连接、同步关机、从上一版
升级及重启。验证错误摘要、旧包被修改、实例仍运行和取消操作时不会覆盖旧程序。安装
逐项保存旧文件，替换出错时尝试还原。断电或文件系统故障可能中断还原，操作前备份
重要数据，保留残留的 `.modavd-update-*/old` 以便恢复。
替换前在安装目录写入 `RECOVERY-*.txt`，标明备份位置和恢复步骤。更新成功或完整
回滚后自动删除。若回滚未完成或程序被强制终止，不要启动管理器或把新旧目录直接合并。
