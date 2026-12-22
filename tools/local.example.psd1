# 本机配置示例（tools\local.ps1 读它）。复制成同目录的 local.psd1 再填（local.psd1 不进 git），
# 或者放在仓库外、用环境变量 MODAVD_TOOLS_CONFIG 指过去。
# 留空（''、@()）就是没设：用到它的命令要你在命令行上给对应参数，否则报错。路径一律写绝对路径。
@{
    # ---- 共用
    # Python 3.12（只用标准库）。环境变量 MODAVD_PYTHON 优先；这里也空着就用 PATH 里的 python.exe
    Python         = ''
    # Optional Unity compatibility build: Android NDK r28c (28.2.13676358).
    UnityRefreshNdk = ''
    # AOSP 模拟器源码树（repo 的根，下面有 external\qemu、hardware\google\gfxstream……）：编译、导出补丁、归档源码用
    EmuSrc         = ''
    # 临时输出的根目录：发版输出在 <TempRoot>\pubrel，编译日志在 <TempRoot>\build-sdk
    TempRoot       = ''
    # 输出目录和发版克隆绝不能落进去的目录（源码、备份、生产环境的根目录）。EmuSrc 和被打包的 SDK 总是算在内
    ProtectedRoots = @()
    # 写之前要求磁盘至少空出多少 GiB；不写就是 120（build-sdk.ps1 -WindowOnly 是 30）
    # MinFreeGB    = 120
    # build-sdk.ps1 -WindowOnly 的底子 SDK（经典引擎沿用它的，有 emulator\ 和 build-info.json）；空着就是 <EmuSrc>\sdk-0.53.0
    WindowBaseSdk  = ''

    # ---- 发版（tools\pubrel\release.ps1）
    # 私有隐私规则 privacy-private-rules.json（真名、私人邮箱、主机名、本机目录这类规则）：只放在本机、仓库外面，
    # 绝不提交。也可以用环境变量 MODAVD_PRIVATE_RULES。发版的隐私扫描没加载到它就停
    PrivateRules   = ''
    # 发版隐私扫描的缓存（文件哈希 → 上次扫过干净）：只在本机，不能在仓库和发版输出里。空着就是 <TempRoot>\pubrel\privacy-cache.json；
    # 扫描器或规则一变整个作废，release.ps1 -NoPrivacyCache 全部重扫；-DraftRelease（真要上传）那一轮不读缓存、全部重扫
    PrivacyCache   = ''
    # ModAVDManager、ModAVDHostIME、ModAVDExtras 的工作克隆（只读 tag，先 git fetch upstream --tags）
    ManagerRepo    = ''
    ImeRepo        = ''
    # 可选：release-chain.ps1 给输入法签名时带的 build-tools 36.1.0 目录和 android-36 的 android.jar（空着由 release-local.ps1 看 ANDROID_HOME）
    ImeBuildTools  = ''
    ImeAndroidJar  = ''
    # 输入法正式签名（release-chain.ps1 调 ModAVDHostIME 的 scripts\release-local.ps1 -SignOnly）：密钥库、别名、口令文件。
    # 都只在本机；空着时 release-chain.ps1 停在签名那一步，告诉你要配哪几个键
    ImeKeyStore    = ''
    ImeKeyAlias    = ''
    ImeKeyPassFile = ''
    ExtrasRepo     = ''
    # ModAVDKernelSU 的工作克隆：管理器钉的 KernelSU 模块按它的 tag 记进包，chain-components.ps1 看它 main 上的新提交
    KernelsuRepo   = ''
    # 模拟器源码树（EmuSrc）里各源码仓库停放的开发分支：release.ps1 预检的版本表列出它们比上一版多的提交；
    # 发布脚本发完一版会把源码树切到新的停放分支并改这里。例：@{ 'external/qemu' = 'mas/rel44'; 'hardware/google/gfxstream' = 'mas/rel44'; 'external/crashpad' = 'mas/module-version22' }
    AospParkBranches = @{}
    # 源码基准目录：没变的源码归档逐个核对冻结的哈希后复用（做法见 tools\pubrel\README.md「外部输入」）
    Baseline       = ''
    # 已审核的许可证目录（里面有 LICENSES\）
    LicensePackage = ''
    # 应用列表桌面：独立仓库的工作克隆（只读 config/launcher.json 固定的提交），以及已正式签名的 APK
    LauncherRepo   = ''
    # 随包的桌面 APK，放成 components\<文件名>；哈希固定在 tools\pubrel\config\components.SHA256SUMS.txt
    LauncherApk    = ''
    # 随包的应用安装器 APK（InstallerX-Revived），放成 components\installerx-revived.apk；哈希固定在 tools\pubrel\config\components.SHA256SUMS.txt
    InstallerApk   = ''
    # InstallerX-Revived 上游源码克隆（只读对应 tag，GPL-3.0 随包源码归档用；带 InstallerApk 时必填）
    InstallerRepo  = ''
    # 7-Zip 的 7z.exe；空着就找 PATH，再找 Program Files 下的
    SevenZip       = ''
    # 三个源码仓库（qemu、gfxstream、crashpad）本地回放的目录，下面是没有 remote 的 qemu\、gfxstream\、crashpad\：
    # release-chain.ps1 按这一版的补丁回放 release/<X>.<Y> 和 tag，发布脚本从这里推（清单的 SrcRoot）
    SrcRoot        = ''
    # 新引擎构建时的源码树根（emu-main-next 的检出，比如 E:\next\aosp；goldfish 在 hardware\generic\goldfish）：
    # release-chain.ps1 带 -NextEngine 时用它逐提交核对回放出的树；不带新引擎时不要求有这个键
    NextSrc        = ''

    # ---- arm64 执行桥载荷（tools\gate\stage-payload.ps1）
    # 已冻结的载荷目录，里面就是 libmodavd_bridge.so、libmodavd_gate.so、modavd_bridge.rc；给了就只认它
    GatePayload    = ''
    # 不给 GatePayload 时两个 .so 各自的位置；空着就是 bridge\scripts 编出来的默认位置（%TEMP%\modavd-nbbridge\……）
    BridgeSo       = ''
    GateSo         = ''
    # 新引擎整包的可选执行桥：只接受同一版本的两个 -Next 产物，不复用经典库。
    # 两项留空就不带。整包带上也不为实例自动开启。
    NextBridgeSo   = ''
    NextGateSo     = ''
    # 启动预读的客体程序 modavd-prefetch（不在 GatePayload 里时）；空着就是 prefetch\scripts 编出来的默认位置（%TEMP%\modavd-prefetch\）
    PrefetchBin    = ''
}
