# 构建 macOS 管理器

`build.py` 为 Apple Silicon 构建当前 Go CLI 与管理器 `.app`。Python 3.11+、Git、Go 启动器和 macOS SDK 是构建依赖；旧版目录模式的 Go 工具链固定为 `go1.26.5`，最低 macOS 版本为 13.0。不依赖 Swift/WKWebView，不修改系统的 Developer Directory。

独立管理器用正式 tag 和不可变的 Mac ZIP，见[组件模式](COMPONENT.md)（[English](COMPONENT.en.md)）。下面是仅用于旧版配套收据的目录模式。

```sh
ports/macos/manager/build.sh \
  --source /path/to/clean/ModAVDManager --revision 8502a1ab21f54d62b8475f2f4bd64a70b9311cf0 \
  --version 0.42.1 --build 0.42.0 --output /path/to/new/manager-dist
```

`--revision` 必须是精确的 40 位提交，`--source` 必须是该提交的干净 checkout。缺失源码时可克隆到一个新目录。已有 checkout 只读验证，不切分支、不打补丁、不清理修改。未跟踪文件及客体构建产物以外的 ignored 文件会被拒绝。构建输出必须是新的目录，且不能与源码互相包含。

构建和[装配](../README.md#准备-sdk-输入)使用同一份 Manager 源码。`--revision` 和 `--manager-revision` 要指向同一提交，其中应同时包含构建客体代理的 `internal/tools/macosproxyd` 和校验 SDK 的 `internal/tools/macossdk`。

构建从固定提交提取临时源码副本，由 Manager 自己的构建入口生成并校验 Linux ARM64、amd64 两份原始 ELF。CLI 和 `.app` 在同一临时副本里嵌入载荷。默认执行 `go test ./...` 和 `go vet ./...`。显式传入 `--skip-checks` 时仍运行 `TestProxyDaemon`，收据记录实际检查范围。

输出如下：

```text
manager-dist/
  tools/modavd
  tools/modavd-manager
  ModAVD.app/Contents/Info.plist
  ModAVD.app/Contents/MacOS/ModAVD
  LICENSE
  .modavd-manager-build.json
  SHA256SUMS.json
```

Manager 自身版本与协议取自该提交的 `internal/buildinfo`，不以 `-X` 改写。`CFBundleShortVersionString` 与该 Manager 版本一致；`CFBundleVersion` 使用整包版本。`--version` 与 `--build` 分别声明整包版本和核心构建号，可独立变化。旧核心使用 `--version X.Y.Z --build Y`，对应 `Pkg.BuildId=mas-Y`。构建收据 schema 3 分别记录包版本和 Manager 版本，还记录两种 ABI 的原始 ELF 文件名、字节数及 SHA256。

每个入口采用本地 ad-hoc 签名，`.app` 做严格 deep 校验。独立 Manager 入口和 `.app` 来自同一个构建二进制，分别按各自上下文签名；应用签名绑定其 Info.plist，签名后的字节可以不同。构建直接检查两种入口都嵌入本次生成的双 ABI 原始 ELF。收据包含签名前二进制摘要、精确提交/tree、工具链、包版本、双 ABI 客体摘要与最终文件摘要。构建前后再次确认源码状态，生成物只在仓外临时目录存在，成功后原子发布到新输出目录。检查失败会保留输入，不覆盖用户目录。

完整 SDK 装配见 [上一级说明](../README.md)。实际浏览器交互、实例生命周期、磁盘维护和更新恢复验收另行在隔离包上进行；构建收据不表示这些功能已通过实机验收，也不表示已完成 Developer ID 或公证。
