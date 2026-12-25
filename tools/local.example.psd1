# 本机配置示例（tools\local.ps1 读它）。复制成同目录的 local.psd1 再填（local.psd1 不进 git），
# 或者放在仓库外、用环境变量 MODAVD_TOOLS_CONFIG 指过去。
# 留空（''、@()）就是没设：用到它的命令要你在命令行上给对应参数，否则报错。路径一律写绝对路径。
@{
    # ---- 共用
    # Python 3.12（只用标准库）。环境变量 MODAVD_PYTHON 优先；这里也空着就用 PATH 里的 python.exe
    Python         = ''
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
    # 模拟器源码树（EmuSrc）里各源码仓库停放的开发分支：release.ps1 预检的版本表列出它们比上一版多的提交；
    # 发布脚本发完一版会把源码树切到新的停放分支并改这里。例：@{ 'external/qemu' = 'mas/rel44'; 'hardware/google/gfxstream' = 'mas/rel44'; 'external/crashpad' = 'mas/module-version22' }
    AospParkBranches = @{}
    # 源码基准目录：SHA256SUMS-sources.txt、source\（以前发过的源码归档，含 Qt 6.5.3 的八份）和
    # next-sources\（新引擎的第三方源码，要放哪些文件见 tools\pubrel\NEXT-SOURCE-OFFER.md）。发版逐个核对哈希后复用
    Baseline       = ''
    # 7-Zip 的 7z.exe；空着就找 PATH，再找 Program Files 下的
    SevenZip       = ''
    # 本地回放源码仓库的目录，下面都是没有 remote 的克隆：窗口和经典引擎用 qemu\、gfxstream\、crashpad\，
    # 新引擎用 goldfish\、qemu11\、gfxstream-next\、libslirp\。release-chain.ps1 按这一版的补丁回放分支和 tag，发布脚本从这里推
    SrcRoot        = ''
    # 新引擎构建时的源码树根（emu-main-next 的检出，比如 E:\next\aosp；goldfish 在 hardware\generic\goldfish）：
    # release-chain.ps1 带 -NextEngine 时用它逐提交核对回放出的树；不带新引擎时不要求有这个键
    NextSrc        = ''
}
