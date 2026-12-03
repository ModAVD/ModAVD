# 按键方案副本回归

使用 Windows、Qt 6、应用了本目录上方补丁的 QEMU 源码，以及带有 `keymap` 命令的 ModAVD CLI 或管理器。配置本目录的 CMake 项目时传入 `QEMU_SOURCE_DIR`、`MODAVD_CLI` 和 Qt 的 `CMAKE_PREFIX_PATH`，编译后运行 `ctest -C Release --output-on-failure`。

手动验收时，将 `MODAVD_KEYMAP_DOCUMENT` 设为独立实例文档的绝对路径，直接启动 Windows 带窗口模拟器。要让副本在下次启动时接管输入，选中方案，勾选「在副本中启用映射」，再点「另存副本」并选择新的 `.snapshot.json` 文件。取消勾选可保存停用副本。将同一环境变量改为副本路径，重新启动即可使用副本。独立运行时的「暂停／恢复」只影响当前会话。随包模拟器会使用包内的校验器，也可通过 `MODAVD_KEYMAP_CLI` 指定支持此格式的 ModAVD 可执行文件。

使用相同的 CMake 参数配置并运行 [编辑器测试](../editor/)，可验证从尚不存在的快照新建方案，分别另存启用及停用的副本。

托管实例保存失败时，「另存副本」导出 `.modavd-keymap.json` 交换文件。在管理器中导入后，草稿里的方案会获得新标识。目标实例保留当前方案、启用状态和提示设置。
