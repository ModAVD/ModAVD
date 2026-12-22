# Apple Silicon 管理器独立组件

**简体中文** | [English](COMPONENT.en.md)

`M` 是管理器版本，`B` 是模拟器整包版本，`build` 标识核心。同一份管理器可用于不同的整包和核心，不必重签。下文 `1.0.0`、`0.56.1`、`0.55.0` 都是示例，不表示已经发布。

## 从指定 tag 重建

使用 Apple Silicon Mac、Python 3.11+、macOS SDK 和管理器 `go.mod` 指定的 Go 工具链；最低目标系统为 macOS 13。准备两个独立的检出：含本地 tag 引用的干净管理器源码，以及该管理器提交中 `scripts/macos-builder.sha` 钉住的主仓构建器。输出放在两者之外，不能覆盖已有文件。

```sh
TAG=v1.0.0
M=1.0.0
REV=$(git -C "$MANAGER" rev-parse --verify "refs/tags/$TAG^{commit}")
python3 -B "$BUILDER/ports/macos/manager/build.py" \
  --component-tag "$TAG" --source "$MANAGER" --revision "$REV" \
  --output "$OUT/ModAVDManager-$M-macos-arm64.zip"
```

构建器先核 tag 和检出，再在**临时源码快照**中运行管理器自己的 `scripts/prepare_component_version.py` 写入 M，并在该快照重新生成资源以供跨平台测试；不更改 tag 检出。宿主启用 CGO；重新生成 Linux 客体 `arm64-v8a` 和 `x86_64` 两个代理，检查每个宿主程序均嵌入二者，执行原生 Go 测试和 vet，然后签名。双 ABI 指客体，Mac 宿主只支持 Apple Silicon。

ZIP 只含 `ModAVD.app`、`tools/modavd`、`tools/modavd-manager`、`LICENSE`、`NOTICE`、`.modavd-manager-build.json` 和 `SHA256SUMS.json`。schema 4 收据记录管理器 tag、M、commit/tree、构建器提交、协议、平台、Go、检查与签名状态，以及签名前二进制和客体摘要，不含 B 或核心 build。plist 的两个版本都为 M。构建器解到新目录，复核文件白名单、摘要、执行权限、纯 ARM64、部署目标、工具严格签名、应用 deep/strict 签名以及各入口回报的版本和协议。独立图形入口和 app 内入口分别签名，签后不要求字节相同。

**ad-hoc 签名只验证完整性**，不是 Developer ID、苹果公证或 Gatekeeper 发行验证，无需证书或凭据。整包 `release.py --distribution` 的检查不变，见[公开发行要求](../../../docs/macos/RELEASE.md#public-distribution)。

## 用冻结记录装配

复用 Windows 的 `components.resolved.json`：顶层 `version` 是 B，`components.manager` 钉住管理器和 SDK 核验工具对应的仓库、tag 和提交。缓存放 `manager/vM/ModAVDManager-M-macos-arm64.zip` 和同目录 `SHA256SUMS.txt`。即使不带可选 APK，也要核冻结记录、Mac 附件、传输 SHA-256、逐文件白名单、源码和签名。

```sh
python3 -B "$BUILDER/ports/macos/package.py" assemble \
  --manager-component --components-dir "$OFFLINE_CACHE" \
  --manager-source "$MANAGER" --manager-revision "$REV" \
  --emulator "$CORE" --profile custom --core-receipt "$CORE_RECEIPT" \
  --runtime-root "$SDK_ROOT" --version 0.56.1 --build 0.55.0 --output "$OUT/ModAVD"
python3 -B "$BUILDER/ports/macos/package.py" verify --output "$OUT/ModAVD"
```

`--components-dir` 完全离线；在线补缓存用 `--component-cache <目录> --resolved-components <冻结记录>`。本次 M 缺 Mac 附件就不发该平台，不找 latest、不换旧 tag、不拿 Windows 包。`--manager <目录>` 只用于旧 schema 3 收据，仍核对原来的 B、核心 build、plist 和管理器源码。

整包将 M 写入 `components.manager.version`，并在 `provenance/` 保存冻结附件身份和原始摘要。B 和核心 build 只在整包里写，装配不改 app 或重签。macOS 整包更新只认 `ModAVD-B-macos-arm64.zip`；管理器独立 ZIP 不是更新包，不带模拟器、SDK、镜像或用户数据。

## 不发版的预演

`python3 -B ports/macos/tests/test_manager_component.py -v` 运行可移植契约测试。在 Apple Silicon 上，`python3 -B ports/macos/tests/smoke.py --component --manager-source "$MANAGER" --gomodcache "$GOMODCACHE" --work-parent "$TMPDIR"` 只建**本地合成 tag**：临时仓库使用合成 SDK 夹具，若固定的旧源码尚无共享版本脚本，才加入测试用版本准备夹具。正式构建入口只构建一次 ZIP，再把相同的签名应用和工具装入两个 B，并验证旧收据、损坏输入和原生更新器拒绝管理器 ZIP。PR 中 `preview-…` 附件及哈希报告不是正式发版输入。
