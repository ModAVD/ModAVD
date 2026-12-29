# Apple Silicon 上的 Next 无头测试包

**简体中文** | [English](NextHeadless.en.md)

这个入口用于 N2/N3 本机隔离验证。需要 Apple Silicon、HVF、macOS SDK、Go 1.26.5、Python 3.11+，以及保留扩展属性的本地磁盘。请为每个新根预留装配和客体磁盘空间，装配后还需至少 20 GiB 可用。请勿上传或分发测试根、下载归档、收据或客体数据。

## 准备输入并核对许可

从 Core 仓库根运行。先把以下环境变量设为绝对路径。

- `MANAGER` 指向配套的干净 Manager 检出，固定到核对过的提交。
- `ARCHIVES` 保存[四份原始 ZIP](../../ports/macos/next-headless.json)，按 URL 末尾的文件名存放。普通 SDK 37.3.10 提供工具，N11 37.1.11 是实际启动的引擎，另有 platform-tools 37.0.1 和 Android 17 Google Play ARM64 r08。
- `CATALOGS` 保存 [SDK 目录](https://dl.google.com/android/repository/repository2-3.xml)和 [Play 镜像目录](https://dl.google.com/android/repository/sys-img/google_apis_playstore/sys-img2-3.xml)，分别命名为 `sdk.xml` 和 `play.xml`。按包名检查渠道、版本和许可引用。N11 使用指定预览版。稳定版 SDK 工具、platform-tools 和系统镜像可以滚动到更高版本，版本中省略的次版本和修订号按零处理。目录仅提供许可，远端归档字段不参与选包。装配仍要求上列四份本地归档及其固定大小。四份 ZIP 和三份许可正文均按[固定 SHA-256](../../ports/macos/next-headless.json)验证。只将验证过的许可正文提供给本机 Manager。目标条目缺失、冲突或许可变更时请使用已核验的目录副本。

~~~sh
umask 077
STAGE=$(mktemp -d)
POOL="/private/tmp/modavd-next-$(id -u)"
mkdir -p -m 700 "$POOL"
# 每次复用这个池，只为新根更换子目录名。
R="$POOL/a"
CGO_ENABLED=1 go -C "$MANAGER" build -trimpath -o "$STAGE/modavd" .
CGO_ENABLED=1 go -C "$MANAGER" build -trimpath -o "$STAGE/macossdk" ./internal/tools/macossdk
python3 -B -I ports/macos/next_headless.py licenses --catalogs "$CATALOGS"
python3 -B -I ports/macos/next_headless.py plan > "$STAGE/accepted.json"
~~~

`licenses` 从本机目录提取并校验 android-sdk-license、android-sdk-preview-license 和 android-sdk-arm-dbt-license 的全文。`plan` 只输出空白模板。核对每行的包、版本、地址、摘要、许可和适用范围。仅在本人明确接受后，逐行填入实际确认时刻 `confirmed_at_utc`（ISO 8601 UTC，以 `Z` 结尾）。保留文件权限 0600。缺少确认或超出本机隔离范围时停止。N0a 收据不能直接复用。

## 装配与核验

~~~sh
python3 -B -I ports/macos/next_headless.py assemble \
  --output "$R" --archives "$ARCHIVES" --catalogs "$CATALOGS" \
  --manager "$STAGE/modavd" --sdk-tool "$STAGE/macossdk" --accepted "$STAGE/accepted.json"
python3 -B -I ports/macos/next_headless.py verify \
  --output "$R" --sdk-tool "$STAGE/macossdk" --accepted "$STAGE/accepted.json"
~~~

脚本校验私有副本，再用 `ditto` 解压。普通工具和 N11 保持在 `sdk/emulator` 与 `sdk/engine-next` 两个同级目录，嵌套会破坏资源签名。核对 Mach-O、arm64、HVF 权限及签名扩展属性。仅在许可检查通过后，让 Manager 从本机已核验归档安装 adb 和镜像，沙箱只允许连接提供两份许可清单的回环端口。再次显式指定 Next 补全时，两项均须跳过。**8/8/7/7** 是与另一次 SDK Manager 安装的对账结果。装配核对目录版本 8，通过 ZIP 的 SHA-256 间接确认包内属性版本 7，直接核对安装属性版本 7。原始 ZIP 不带 package.xml，Manager 仅在它存在时检查该文件。

同一用户的测试根放在同一私有 `POOL` 下。每次指定未存在的直接子目录，例如 `R="$POOL/b"`。装配器在目录锁下检查其他根的分配，逐个探测 100 个 IPv4 和可用的 IPv6 TCP 端口，探测后立即释放。启动前其他程序仍可能占用端口。`--port-base` 可指定 21000 到 49000 之间的整百值，已占用则失败。实例 5 保留。现有根不会自动改配。清单摘要覆盖 `tools`、`sdk`、`licenses` 与签名属性，不收集密钥、日志或客体数据。核验时使用同一份私有收据。

## 执行无头测试

~~~sh
next_test_manager() {
  env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin LANG=en_US.UTF-8 \
    HOME="$R/home" CFFIXED_USER_HOME="$R/home" TMPDIR="$R/tmp/" \
    "$R/tools/modavd" --root "$R" --json "$@"
}
next_test_manager check
next_test_manager components status --engine next
next_test_manager create --index 0 --cpu 4 --memory 4G --data-gb 16 --resolution 720 --timeout 300
next_test_manager start 0 --headless --timeout 240
next_test_manager status 0
next_test_manager stop 0
~~~

逐项确认成功。省略引擎参数和显式 `--engine next` 都选择 Next。新建自动完成一次无头初始化、同步和关机。启动超时先查状态，再用同一根的 `start` 接管。停止结果应为 `synced=true` 和 `method=emu_kill`。证据不足时保留现场，不删锁、不强杀。实例已停止后可再次运行 `verify`。

客体运行阶段可能访问外部服务。测试根关闭启动计数，启动器禁用指标及崩溃上报。手工检查只用本根 `mas-avd.json` 的 `scriptAdbServerPort` 和核实过的序列号，明确传 `-P` 和 `-s`，不使用 5037。两台私有服务可在实例停止后保留，清理目录前须确认没有活跃实例或客户端，且服务确实来自本根。详见[实机验收记录](ModAVD-macOS-Next-Checks.md#manager-headless)。
