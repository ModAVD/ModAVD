# 编经典引擎和窗口程序

**简体中文** | [English](README.en.md)

<!-- README.md 和 README.en.md 逐节对应：改了其中一份，请在同一个 PR 里把另一份也改了。 -->

这里是从 AOSP 模拟器源码树编 ModAVD 的经典引擎 SDK 和窗口程序 `fishtank.exe` 的脚本。新一代引擎的构建在 [`next/`](next/README.md)。

| 文件 | 做什么 |
| --- | --- |
| `build-sdk.ps1` | 增量编出 `sdk-0.N.0`；`-WindowOnly` 只编窗口程序，见下面 |
| `fishtank.py` | 把 `fishtank.exe` 放进 SDK 并检查它导入的 DLL；`build` 子命令只编、只装 `fishtank` 一个目标 |
| `window-sparse.ps1` | 精简检出：Qt、common、clang 三个预编译项目只检出 Windows 要的部分 |
| `test_fishtank.py` | `fishtank.py` 的离线测试（CI 跑） |

发版流程里怎么用这些产物见 [tools/pubrel/README.md](../pubrel/README.md)「构建」。

## 0.54 起：经典引擎不再重编，只编窗口程序

新建实例只用新引擎以后，经典引擎（安卓 14）本体固定在 0.53.0，不再重编；新引擎的窗口程序 `fishtank.exe` 仍从经典源码树编。所以：

- 每版只重编 `fishtank.exe`：`build-sdk.ps1 -WindowOnly -Version <这一版>`。它只跑 CMake 配置、只编只装 `fishtank` 一个目标（全编的约 4 成命令），把底子 SDK（默认 `<EmuSrc>\sdk-0.53.0`）复制成 `sdk-0.53.0-w<版本>`，换上新的 `fishtank.exe`，`Pkg.BuildId` 保持 0.53.0。
- `fishtank.exe` 运行时用的是底子 SDK 里的 Qt、`libandroid-emu-*`、protobuf、abseil 等 DLL。所以新编出来的 exe 导入的每个非系统 DLL 都要和底子里的是同一份代码（除了链接时间戳逐字节相同：同样的代码重新链接只差这几处），`fishtank.py install --require-same-dlls` 会逐个比，不同就停：说明这次改动动到了共享库，只换 exe 会和旁边的 DLL 对不上。
- 版本号：新引擎重编进第二位；只换窗口、管理器、组件进第三位（[ModAVD#667](https://github.com/ModAVD/ModAVD/pull/667)）。
- 源码树只要编窗口要的部分，用精简清单 [`manifests/window.xml`](../../manifests/window.xml) 加 `window-sparse.ps1`。

## 精简源码检出

完整的 AOSP 模拟器检出（`emu-main-dev`，depth=1）要下载约 32 GB、展开约 64 GB，编完 `objs` 和 `dist` 再加 50 GB 以上。只编窗口时用精简检出：

| | 下载 | 展开 |
| --- | ---: | ---: |
| 完整检出 | 约 32 GB | 约 64 GB |
| `manifests/window.xml` | 约 7.4 GB | 约 33 GB |
| 再加 `window-sparse.ps1` | 约 7.4 GB（git 对象不变） | 约 7 GB |

数字是 0.53.0 那份检出量出来的（GiB）。只编 `fishtank`：第一次编译的 `objs` 约 10 GB，不再有 `dist`；底子 SDK `sdk-0.53.0` 约 1.1 GiB，每版再复制一份。重新从头编经典引擎（正常不再需要）：完整检出展开约 64 GB，编一次带调试信息约 45 GB。

`window.xml` 从 `manifest-0.53.0.xml` 来，去掉了经典引擎本体才用的 jdk、deqp、adt-infra、archive、mesa3d、mesa、mesa-deps、tools/emulator、system-images；`external/qemu` 的 CMake 配置要整棵树，配置阶段读到的小项目都留着。qemu、gfxstream、crashpad 直接取组织源码仓库 [ModAVDQemu](https://github.com/ModAVD/ModAVDQemu)、[ModAVDGfxstream](https://github.com/ModAVD/ModAVDGfxstream)、[ModAVDCrashpad](https://github.com/ModAVD/ModAVDCrashpad) 的 `release/0.53`，已经按 `patches/` 回放好，不用自己回放。

```powershell
# 新检出（目录名尽量短：Windows 没开长路径时源码树里最深的路径接近 260 个字符）
mkdir E:\aosp; cd E:\aosp
repo init -u https://github.com/ModAVD/ModAVD -b main -m manifests/window.xml --depth=1
repo sync -c -j8 --no-tags --no-clone-bundle
# Qt、common、clang 只留 Windows 要的（在 ModAVD 的克隆里跑；-Disable 恢复完整检出）
pwsh -NoProfile -File <ModAVD 克隆>\tools\build\window-sparse.ps1 -Root E:\aosp
```

`window-sparse.ps1` 只改这三个项目自己的稀疏检出设置（git 非 cone 模式），`repo sync` 之后还在：

- Qt：根目录的文件、`deps\`、`windows_msvc-x86_64\`（约 3.2 GB，完整约 16.8 GB）；
- common：去掉各库下的 `linux*`、`darwin*` 子目录（约 0.8 GB，完整约 9.1 GB）；
- clang：根目录的文件、`toolchain-prebuilts\` 和 `external/qemu/android/build/toolchains.json` 指定的版本（约 0.9 GB，完整约 4.8 GB）。

已有的完整检出也可以原地变成精简检出：在 `.repo\local_manifests\` 里用 `<remove-project>` 去掉上面那几个项目（`repo sync` 就不会拉回来），删掉它们的工作区和 `.repo\projects`、`.repo\project-objects` 里对应的目录，再跑 `window-sparse.ps1`。精简检出只能编窗口：`-WindowOnly` 的源码快照把没有的项目记成 `omitted`，不会给它们编一个提交号；完整构建（不带 `-WindowOnly`）的快照在精简检出里第一步就停，不会白编一个多小时的经典引擎。

**按 `window.xml` 新拉的检出只给开发者自己编着试，发版用的 `-WindowOnly` 在它上面跑不通。** qemu、gfxstream、crashpad 取的是组织仓库回放出来的 `release/0.53`（`depth=1`），提交号和 `sdk-0.53.0` 的 `build-info.json` 里记的原始 `mas/*` 头不同，`window-snapshot` 要求新头建在经典构建头之上，这一步就会停；导出补丁也拿不到基准提交。发版要在保留 `mas/*` 历史的维护者源码树上原地精简（上一段）。

## 要装的东西

- Visual Studio 2022 Build Tools（`toolchains.json` 要求 17 以上）：「使用 C++ 的桌面开发」，含 MSVC v143（0.53.0 用的是 14.44）、C++ ATL（链接要 `atls.lib`）；DIA SDK 随 Build Tools 带。
- Windows SDK 10.0.26100。
- Python 3.12（`cmake.py` 和 CMake 用 PATH 里的；`build-sdk.ps1` 按 `-Python`、`MODAVD_PYTHON`、本机配置 `Python` 找）。
- Git 2.27 以上（`sparse-checkout`）、repo、PowerShell 7。
- 编译器 clang（`clang-r596125`）、CMake、ninja 都在源码树的 `prebuilts\` 里，不用另装。
- 底子 SDK：维护者用 `<EmuSrc>\sdk-0.53.0`（带 `build-info.json`）。只想自己编来试的开发者，用装好的 ModAVD 0.53.0 及以后版本根目录下的 `sdk\emulator` 做运行环境（见下）。

## 只编窗口

发版用（维护者）：

```powershell
pwsh -NoProfile -File tools/build/build-sdk.ps1 -WindowOnly -Version 0.54.0 -WhatIf
```

去掉 `-WhatIf` 才会实际编。`-Build` 不用给，取底子 SDK 的构建号（给了就要一样）；`-BaseSdk` 默认本机配置 `WindowBaseSdk`，再是 `<EmuSrc>\sdk-0.53.0`；`-MinFreeGB` 默认 30。步骤：

1. `release_tools.py window-snapshot` 取源码快照：底子 SDK 的 `build-info.json` 原样（它描述沿用的经典引擎），加上 `window_build`（版本、精简检出的清单、比经典构建头前进了的仓库各一组 `window/<仓库>/<版本>` 补丁）。新头要建在经典构建头之上，否则停。
2. `cmake.py` 只配置（编译、打包等任务都关掉），`fishtank.py build` 用源码树自己的编译环境跑 `cmake --build objs --target fishtank` 和 `cmake --install objs --component fishtank`。
3. 再取一次快照，和编之前的比，源码变了就停。
4. 复制底子 SDK 的 `emulator\` 到 `sdk-0.53.0-w<版本>\emulator\`，`fishtank.py install --require-same-dlls` 换上新 exe 并比 DLL。
5. 写 `build-info.json`（带 `fishtank.exe` 的哈希），放执行桥载荷（同普通构建）。

开发者自己编来试（不发版、不要快照）：

```powershell
cd E:\aosp\external\qemu
# clean、removeleftover 一定要关：clean 默认会删掉整个 --out（这里就是 objs 增量编译缓存）
python android\build\python\cmake.py --out E:\aosp\objs --task-disable clean --task-disable removeleftover --task-disable compile --task-disable distribution --task-disable prebuilts --task-disable ctest --task-disable emugentest --task-disable genentriestest --task-disable coveragereport --task-disable packagesamples --task-disable zipintegrationtests --task-disable integrationtest
python <ModAVD 克隆>\tools\build\fishtank.py build --aosp E:\aosp --objs E:\aosp\objs
# 编出来的在 E:\aosp\objs\distribution-fishtank\fishtank\fishtank.exe。和 ModAVD 0.53.0 起的 sdk\emulator 比 DLL：
python <ModAVD 克隆>\tools\build\fishtank.py install --objs E:\aosp\objs --engine <ModAVD 根目录的副本>\sdk\emulator --require-same-dlls
```

`install` 会覆盖目标里的 `fishtank.exe`：对着 ModAVD 根目录的副本做，不要直接改正在用的那份。

## 完整构建（经典引擎本体）

```powershell
pwsh -NoProfile -File tools/build/build-sdk.ps1 -Build 0.42 -WhatIf
```

要完整检出。参数和步骤见 [tools/pubrel/README.md](../pubrel/README.md)「构建」。0.54 起正常不再走这条。

## 独立 Fishtank 归档（E33）

出独立 Windows 窗口包时，用 [`window-source-lock.json`](window-source-lock.json) 记录的确切公开 ModAVD 清单提交，
新建短路径检出；不要复制经典 SDK 或现成的 `objs`。按上文精简构建只做配置并运行 `fishtank.py build`，
不运行把 EXE 复制到经典 SDK 的 `install`。Windows 上要让 Git 取出真正的工具别名符号链接（仅对检出进程设
`core.symlinks=true`，配置前核实），并纳入锁定的 Windows 项目。按锁定清单的 repohooks 分支提示取仓库，不改清单、不换提交。

```powershell
python -I tools/build/package-window.py --source <精简根> --install <精简根>/objs/distribution-fishtank/fishtank --licenses <窗口许可目录> --output <新输出目录> --version <登记的发版版本> --toolchain "<实际工具链>" --protocol "<已核实协议>"
```

出包脚本核清单和锁中每个干净的公开项目头（包含原来指向组织分支的三个头），检查窗口 EXE 的直接 DLL，
并检查**完整**的安装文件集，含 Qt WebEngine 的两处资源。ZIP 使用发版校验要求的 Windows 文件名。许可目录
要有窗口专用的 `NOTICE.txt`、`NOTICE.csv`，Qt 对应的 `LGPL-3.0.txt`、`GPL-3.0.txt` 全文，及锁定 QEMU
检出 `external/qemu/COPYING` 的全文（作 `GPL-2.0.txt`），以及适用的第三方许可文本。附 QEMU 的 GPL-2.0
不改变 Fishtank 自有 Apache-2.0 源文件的许可。产出 ZIP 和 schema 1 清单，记 ZIP 和逐文件的大小、SHA-256；ZIP 另含
**构建输入**锁表。多件、漏件或路径不安全都会停止。出包器核生效清单和 Repo 同步项目清单，只允许锁定的
项目集合。NOTICE.csv 的「Binaries using the license」列须逐个列出 Qt DLL 和 lib64/qt/ 的文件，
而不是只在其他列提到。保留本轮精简检出供发版离线核 Git 对象。

发版预检另核配套源码：八份 Qt 6.5.3 官方 tarball 必须和 0.53.0 的公开校验和一致，归档锁必须对上
登记过的公开源码。源码 ZIP 会附项目锁表及 `SOURCES.txt` 的独立窗口段落。这是沿用已有的源码包做法，
不声称还原 Qt 的 Windows CI 输入。发版工具离线核本机基准文件，镜像链接用于取得源码、不是联网校验。正式包
使用审核过的窗口专用许可。经典引擎和更新器不变。

### 新版本换锁

1. 由维护者把本版窗口补丁从公开基准回放到 ModAVDQemu 的 `release/<版本>` 分支，并推送可公开取得的提交。若 gfxstream 或 Crashpad 本版也有改动，同样回放到各自的公开源码仓库。
2. 在 `patches/series.json`、`patches/BASE.md` 和补丁目录登记 `window/qemu/<版本>`；本版改动过的 gfxstream、Crashpad 分别登记 `window/gfxstream/<版本>`、`window/crashpad/<版本>`。
3. 更新 `window-source-lock.json` 的 `release_version`、各项目的 `commit`、`tree`、`patch_group`，以及确有变化时的公开 `manifest_commit`、`manifest_sha256` 和 `qemu_copying_sha256`。若 gfxstream 或 Crashpad 本版无新补丁，保留以前已登记的组和树，显式填写 `"reuse": {"from_release": "0.53.0", "no_new_patches": true}`（版本填实际沿用值）。工具核来源版本比本版早、补丁组属于该版本、登记树等于锁定提交的树；不能给新补丁套沿用标记。
4. 按锁重新检出一个精简树，以 `repo init -m manifests/window.xml` 选清单，确保本机有全部锁定的 Git 对象。不要复用带 `local_manifests` 的 AOSP 工作树或旧 `objs`。用这次检出重新编，再用 `package-window.py --source <精简根> --version <版本>` 及上述其余参数出归档。遇到缺对象按提示重取明确的锁定提交，不另选修订、不关闭检查。
5. 发版同时带本版归档和清单、明确的 `-Version` 及指向这次保留检出的 `-WindowSource`。不可复用旧版归档或只改标签。
