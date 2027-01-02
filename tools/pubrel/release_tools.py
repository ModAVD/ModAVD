"""Release helpers; stdlib only. Source checkouts are always read-only.

checks.py and privacy.py are the ones in scripts/ of this repository, the same files the public CI runs.
"""
import argparse
import csv
import datetime
import functools
import hashlib
import http.client
import io
import json
import lzma
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

HERE = Path(__file__).resolve().parent
# The ModAVD checkout these tools are in (tools/pubrel -> the repository root).
REPO = HERE.parents[1]
# The CLI binds package inputs to --repository. Code, policy and the scanner stay in this checkout.
HISTORY = None
sys.path.insert(0, str(REPO / "scripts"))
import checks
import window_source
# Python -I deliberately omits the script directory.
sys.path.insert(0, str(HERE))
import component_pins as pins
import digitalis_component as digitalis
import next_engine_notices as engine_notices
import release_records

IDENTITY = checks.MAINTAINER


def next_source_support():
    # Window-only and Classic tools do not need the Next source helper.
    import next_source_closure
    return next_source_closure


# Public version X.Y.Z. Up to 0.40 it was 0.<N>.<P> from the build mas<N> (P: repack count); since then the version is
# given on its own (--version, release.ps1 -Version) and the build is only recorded next to it ("build" in the manifest
# and the machine line). Without --version the old rule still applies: mas30 and mas32 were published as
# 37.2.10-masN, which counts as 0.N.0, so builds before this one can only be repackaged (P >= 1), e.g. mas32 -> 0.32.1.
FIRST_NEW_BUILD = 33
# The build ID: Pkg.BuildId=mas-<N> up to mas41; from the 0.42 rebuild on it is the version the emulator was built for,
# Pkg.BuildId=0.<N>.0, and the manifest, machine line and changelog.json write that string where they had N (the
# tools take -Build 0.<N>). Directories named after the build follow: sdk-0.53.0, patches/qemu/0.53.0,
# manifest-0.53.0.xml; the published masN ones keep their names.
LAST_LEGACY_BUILD = 41
# AUTO-MAS up to 5.8.0 checks Pkg.BuildId=mas-<N> (N >= 25) before it starts an instance and takes anything else for an
# outdated build, so it cannot start a 0.N.0 build; 5.9.0-beta.1 dropped that check (it runs everything through the
# modavd CLI). A release with a 0.N.0 build has to ask for at least that AUTO-MAS in min_automas.
FIRST_AUTOMAS_FOR_NEW_BUILD = "5.9.0-beta.1"
MANIFEST = "modavd-manifest.json"
# Binary packages carry the platform (a Linux build may follow); the source bundle does not.
PLATFORM = "win-x64"
# The guest half of the host input method channel (mas-35+), shipped as components/<this name>; the name never
# changes, MAS finds it by name. It goes in only when release.ps1 gets -ImeApk.
IME_APK = "modavd-ime.apk"
IME_MANIFEST = "ime/AndroidManifest.xml"
LAUNCHER_PACKAGE = "com.modavd.applist"
# Bundled guest package installer (InstallerX-Revived, ModAVD/ModAVD#294), shipped as components/<this name>; fixed
# name so upgrades replace it in place and the manager finds it by name.
INSTALLER_APK = "installerx-revived.apk"
# Pinned upstream release for INSTALLER_APK (GPL-3.0-only): the source bundle archives this exact tag/commit so every
# distributed binary is accompanied by its corresponding source (GPL-3.0 Section 6(d)).
# Path in ModAVDManager that deploys components/installerx-revived.apk into bridged guests.
# Every APK under components/, pinned by SHA-256 (see pinned_components).
# ModAVDExtras' capture library (LGPL-3.0-or-later, mas-39+): tools such as MAA load it from <ModAVD root>\extras\, so
# the path never changes. Every package carries it (release.ps1 -ExtrasDll): once shipped, a package without it would
# make the incremental update delete it on users' machines. Nothing about it is pinned here, as for the manager: its
# version is the one in CMakeLists.txt at the head of the release branch of the ModAVDExtras checkout (--extras-repo),
# or the tag whose checksums list it, and release/<version>.SHA256SUMS.txt at that commit must list the DLL as
# modavd_extras.dll; the source bundle archives that commit (see extras_release).
EXTRAS_DLL = "extras/modavd_extras.dll"
# How ModAVDExtras writes its version (its release workflow checks the tag against it).
# ModAVDExtras' MuMu compatibility shell external_renderer_ipc.dll, from the same ModAVDExtras commit as EXTRAS_DLL:
# MAA loads shell\sdk\external_renderer_ipc.dll under the MuMu path it is given, so users who run MAA on its own set
# that path to <ModAVD root>\mumu-shim (an interim measure until MAA / MaaFramework support ModAVD natively). Every
# package carries it with EXTRAS_DLL (-MumuShim); the same release/<version>.SHA256SUMS.txt lists it.
MUMU_SHIM = "mumu-shim/shell/sdk/external_renderer_ipc.dll"
# package path -> its name in ModAVDExtras' release/<version>.SHA256SUMS.txt
EXTRAS_FILES = {EXTRAS_DLL: "modavd_extras.dll", MUMU_SHIM: "external_renderer_ipc.dll"}
# The license texts the NOTICE entry of EXTRAS_DLL points to: SHA-256 with LF line endings of LICENSES/<name> in the
# license package (the texts from gnu.org; ModAVDExtras' own LICENSE / COPYING are the same licenses).
LGPL_TEXTS = {"LGPL-3.0.txt": "e3a994d82e644b03a792a930f574002658412f62407f5fee083f2555c5f23118",
              "GPL-3.0.txt": "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986"}
# What shipped after the P3 review of the NOTICE (see extend_texts): files added to entries already there, and the
# entries appended to Part 2 (NOTICE.txt / NOTICE.csv).
NOTICE_MORE_FILES = {
    "ModAVD program icon": ["(package root) ModAVD.exe"],  # named so by ICON_NOTICE_EDITS
    "ModAVD scripts and documents": ["(package root) tools/modavd-bridge.ps1"],
}
# Files the reviewed NOTICE still names but the package no longer ships: fetching the components, collecting a problem
# report and copying the system info are in the manager and tools/modavd.exe, and the batch files and scripts that did
# them are gone (ModAVD/ModAVD#45). The readme 说明.txt is gone too: the manager and the docs site say how to use it
# (the whole-root update deletes it from a root, as a file of the old manifest the new package lacks). Each is taken out
# of its entry, where it has to be exactly once.
NOTICE_GONE_FILES = {
    "ModAVD scripts and documents": ["(package root) tools/fetch-components.ps1", "(package root) tools/collect-info.ps1",
                                     "(package root) 补全组件.bat", "(package root) 收集问题信息.bat",
                                     "(package root) 说明.txt"],
}
NOTICE_ADDITIONS = HERE / "config/notice-additions.txt"
NOTICE_ADDITIONS_CSV = HERE / "config/notice-additions.csv"
# The reviewed µLauncher notice and its standalone MIT text. Only this entry can be replaced.
LEGACY_LAUNCHER_NOTICE = """Notices for file(s):
(package root) components/de.jrpie.android.launcher_57.apk
The notices is included for the library: uLauncher (µLauncher) 0.2.12

===========================================================
[ModAVD]
components/de.jrpie.android.launcher_57.apk is the unmodified µLauncher 0.2.12
APK as published on F-Droid (developer-signed build). It is installed into the
Android guest as a lightweight home screen. Its license follows. According to
its build files, the APK also contains AndroidX libraries, Material Components
for Android, the Kotlin standard library and kotlinx.serialization, which are
licensed under the Apache License 2.0 (full text in Part 3).

"""
LEGACY_LAUNCHER_ROW = ("uLauncher (µLauncher) 0.2.12,https://github.com/jrpie/Launcher/blob/0.2.12/LICENSE,MIT,"
                       "(package root) components/de.jrpie.android.launcher_57.apk,https://github.com/jrpie/Launcher,"
                       "Added by ModAVD: missing from the AOSP-generated notices.\n")
LEGACY_LAUNCHER_MIT = "3c6478b846c3ded0ec1cbf2399745bf098d196e756757e5b2245b69cc79a8d0b"
LAUNCHER_MIT = "31d2bdde09dfc4b04a16ff211e473c936029c1fd32c550f37e74269a7c91db42"
# The scripts entry of the reviewed NOTICE still speaks of batch files; the package has one .ps1 left
# (ModAVD/ModAVD#140). NOTICE.txt passages, each exactly once, and the entry's license name in NOTICE.csv.
SCRIPT_NOTICE_EDITS = [
    ("The scripts and batch files of ModAVD (the .ps1 and .bat files listed above):\n",
     "The scripts of ModAVD (the .ps1 files listed above):\n"),
    ("Source code: https://github.com/ModAVD/ModAVD/tree/main/package; the .ps1\nand .bat files listed above are "
     "themselves the source code.\n",
     "Source code: https://github.com/ModAVD/ModAVD/tree/main/package; the .ps1\nfiles listed above are themselves "
     "the source code.\n"),
    # and its documents are only the NOTICE now (说明.txt is in NOTICE_GONE_FILES)
    ("The documents of ModAVD (说明.txt, NOTICE.txt, NOTICE.csv):\n",
     "The documents of ModAVD (NOTICE.txt, NOTICE.csv):\n"),
]
SCRIPT_CSV_LICENSE = ("AGPL-3.0-or-later (scripts and batch files) / Apache-2.0 (documents)",
                      "AGPL-3.0-or-later (scripts) / Apache-2.0 (documents)")
# The program icon is ModAVD's own; the reviewed NOTICE called it fan art. Its passages that said so and what they say
# now, applied first in extend_texts, each old passage exactly once; in NOTICE.csv the entry gets ICON_ENTRY as its name
# and ICON_CSV_NOTE as its note.
ICON_ENTRY_OLD, ICON_ENTRY = "ModAVD program icon (fan art)", "ModAVD program icon"
ICON_NOTICE_EDITS = [
    (f'see "{ICON_ENTRY_OLD}" in Part 2.', f'see "{ICON_ENTRY}" in Part 2.'),
    (f"\nThe notices is included for the library: {ICON_ENTRY_OLD}\n",
     f"\nThe notices is included for the library: {ICON_ENTRY}\n"),
    ("ModAVD) is a fan-made image of the\ncharacter Eyjafjalla from the game Arknights. The character is copyright\n"
     "Shanghai Hypergryph Network Technology Co., Ltd. (Hypergryph).\n",
     "ModAVD) is ModAVD's own icon.\n"),
]
ICON_CSV_NOTE = ("Added by ModAVD: missing from the AOSP-generated notices. The program icon images are ModAVD's own icon; "
                 "not licensed under Apache-2.0, the GPL or any other license here.")
# The Go programs come from the ModAVDManager release ZIP (--manager), checked against release/<version>.SHA256SUMS.txt
# at tag v<version> of a ModAVDManager checkout (--manager-repo): path in the ZIP -> package path.
MODAVD_FILES = {"tools/modavd.exe": "tools/modavd.exe", "ModAVD.exe": "ModAVD.exe"}
# The community interfaces (pins.COMMUNITY, maintained by the community, not by ModAVD), taken as released. Only what the
# table names goes into the full package, next to the standard package's files; their own tools/modavd.exe,
# modavd-manager.json and LICENSE stay out (they would replace ModAVD's). Their license texts are this one file there.
COMMUNITY_NOTICE = "LICENSES/ModAVD-community-NOTICE.txt"
# The bundled script, read from package/ of the ModAVD release checkout (--repository) at its HEAD, where package/**
# is stored byte for byte (-text), into tools/. Up to 0.38.1 the package also had three batch files at its root and
# three more scripts; what they did is in the manager and tools/modavd.exe now (ModAVD/ModAVD#45).
PACKAGE_TOOLS = ["modavd-bridge.ps1"]
# ModAVD's programs go into OWN_SOURCES_NAME. Each public repository is archived under its own folder:
# ModAVDLauncher at its pinned commit, ModAVDManager at the tag of the shipped ZIP, ModAVDHostIME
# at the tag of the shipped APK, and ModAVDBridge at the tag of the shipped execution bridge and launch prefetch.
OWN_SOURCES_NAME = "modavd-src.tar.xz"
# Added at the root of modavd-src/ (archive name: path in this repository, read from its HEAD): the AGPL-3.0 full
# text and what in the archive is whose and where each part is published.
OWN_SOURCES_ROOT = {"LICENSE": "package/LICENSE", "NOTICE": "tools/pubrel/config/own-sources-NOTICE.txt"}
# The reviewed mas30 manifest: the template every later manifest is written from, and the old revisions that tell
# which source projects changed.
MANIFEST_MAS30 = REPO / "manifests/manifest-mas30.xml"
# The slim manifest of the window program fishtank.exe (ModAVD/ModAVD#576): the projects a window-only checkout keeps.
# A snapshot taken in such a checkout records the other projects of the mas30 template as omitted instead of failing
# on them; a project this manifest lists must be there.
WINDOW_MANIFEST = REPO / "manifests/window.xml"
# Window-only builds (build-sdk.ps1 -WindowOnly) keep the classic engine of an earlier SDK and record their own patch
# groups window/<qemu|gfxstream|crashpad>/<version>, replayed into the source repositories on window/release/<X>.<Y>
# with the tag window-v<version>.
WINDOW_PREFIX = "window/"
# SHA-256 of the AGPL-3.0 full text with LF line endings (the LICENSE file of AUTO-MAS, 34,523 bytes): the package's
# LICENSES/AGPL-3.0.txt (any line endings) and modavd-src/LICENSE (exactly) are this text.
AGPL_SHA256 = "0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0"
OWN_SOURCES_TEXT = """
6. ModAVD 自己的程序（各部分许可见 NOTICE）：
   {name}   下面各公开仓库对应版本的 git archive，原样。
     根目录的 LICENSE 是 AGPL-3.0 全文；NOTICE 说明哪些是 ModAVD 自己的、各部分的公开位置，以及例外和第三方部分
     （取自 AUTO-MAS 的测试参照、管理器图标、按 AOSP 头文件声明的结构体、NDK 的 libc++、Go 运行时）。
     ModAVDManager/         ModAVD.exe（管理器）和 tools\\modavd.exe（命令行、MCP）：ModAVDManager {manager_tag}
                            （提交 {manager_commit}），即它的 Release 附件 ModAVDManager-{manager_version}-win-x64.zip
                            的源码。Go {go}（固定 go.mod 的 toolchain、-trimpath）。{manager_rebuild}
                            https://github.com/ModAVD/ModAVDManager
{ime}{launcher}{extras}     ModAVDBridge/bridge/         arm64 执行桥（经典和新引擎）：ModAVDBridge {bridge_tag}（提交 {bridge_commit}）的
                            bridge/。libmodavd_bridge.so（nbshim/jni）、libmodavd_gate*.so（companion/jni）用
                            Android NDK r27c 的 ndk-build 按 jni 下的 Android.mk / Application.mk 编（bridge/scripts）；
                            modavd_bridge.rc 是原文件。https://github.com/ModAVD/ModAVDBridge/tree/{bridge_commit}/bridge
     ModAVDBridge/prefetch/       启动预读客体程序 modavd-prefetch：同一 ModAVDBridge 提交的 prefetch/，用 Android NDK r27c
                            的 clang 编（prefetch/scripts/build-prefetch.ps1，x86_64、API 28，只动态链接 bionic）。
                            https://github.com/ModAVD/ModAVDBridge/tree/{bridge_commit}/prefetch
   包里装执行桥的脚本（tools\\modavd-bridge.ps1）本身就是源码，随主包原样发出，不在这个归档里；
   取自 ModAVD 提交 {modavd_commit} 的 package/：https://github.com/ModAVD/ModAVD/tree/{modavd_commit}/package。
"""
OWN_SOURCES_IME_TEXT = """\
     ModAVDHostIME/         components\\modavd-ime.apk（宿主输入法 org.modavd.ime）：ModAVDHostIME {ime_tag}
                            （提交 {ime_commit}）。用 Android SDK build-tools 36.1.0 的 aapt2 / d8 / zipalign /
                            apksigner 和 platforms/android-36 的 android.jar 编（javac --release 17，
                            d8 --min-api 30）；签名用 ModAVD 的发布密钥，不在源码包里。
                            https://github.com/ModAVD/ModAVDHostIME
"""
OWN_SOURCES_LAUNCHER_TEXT = """\
     ModAVDLauncher/        components\\{filename}（应用列表桌面），版本 {version}，MIT 许可。
                            用仓库中的 build.ps1 编译，许可与上游来源见 LICENSE 和 NOTICE。
                            https://github.com/ModAVD/ModAVDLauncher/tree/{commit}
"""
OWN_SOURCES_EXTRAS_TEXT = """\
     ModAVDExtras/          extras\\modavd_extras.dll（截图库）{shim}：ModAVDExtras {extras_tag}（提交 {extras_commit}），即它的 Release 附件 modavd_extras.dll{shim_asset} 的源码。
                            按 LGPL-3.0-or-later 发布（不是 AGPL），全文是其中的 LICENSE（LGPL-3.0）和 COPYING（GPL-3.0），
                            另见其中的 NOTICE。用 CMake 和 MSVC 编（cmake -A x64，--config Release，/Brepro）。
                            https://github.com/ModAVD/ModAVDExtras
"""
# Section 8 of SOURCES.txt when the package carries the new engine: what is known about it from its
# own build manifest. The patched source repositories are named with it; unpatched gfxstream
# continues to name only its public upstream, and libslirp is only mentioned when it has a patch group.
ENGINE_NEXT_SOURCES_TEXT = """
8. 新引擎（emu-main-next，不在 AOSP 主清单里）：
   版本 {version}，goldfish 基线提交 {base_commit}，成品 {name}（SHA-256 {sha256}）。
   上游项目的公开基准（不是打完补丁的提交）：
{upstream}
   goldfish 启动器：ModAVD 的补丁在 patches/{goldfish_dir}/；打完补丁的完整源码在
   https://github.com/{source_repo} 的 {goldfish_branch} 分支。
   {qemu_patches}
   补丁系列（来自成品的 build-next-manifest.json，与本仓库 patches/series.json 的引擎补丁组逐项核对）：
   构建和发布分别回放，提交号可能不同，逐提交的树须一致。
{series}
   新引擎的源码归档不在随包的源码里：goldfish 的完整源码在 https://github.com/{source_repo} 的 {goldfish_branch} 分支，
   QEMU 11 的在 https://github.com/{qemu_repo} 的 {qemu_branch} 分支（标签 {qemu_tag}）；{gfxstream_source}{libslirp_source}
"""
# changelog-collect: this version's 更新内容 comes from the changelog.d files of the public repositories (see
# checks.fragment_item), one item each: the ones a repository has now and did not have at its previous release.
# (argument with the checkout, GitHub repository, what goes before #N in an item's reference, where the component
# writes its version: (file, pattern), as its release workflow checks the tag against it)
RELEASE_REPO = "ModAVD/ModAVD"
IME_VERSION_NAME_RE = r'android:versionName="([^"]*)"'
# Next to changelog.json: {"v0.45.0": {"ModAVD": ["262-installer.feat.md"]}}, the changelog.d files a release holds
# back (the feature is not in that release), by repository name of FRAGMENT_REPOS (ModAVD#354; new_fragments).
HELD_FILE = "changelog-held.json"
# Keep the per-repository lists as the full record read by the next release. Only this subset of ModAVD's
# list is automatic and must be recalculated on a rerun. Unmarked files (including legacy holds) are manual.
AUTO_HELD = "_auto_modavd"
# changelog-held.json, under a version: the "<repository>:<file name>" entries that version released on purpose (--unhold)
# although the previous version held them; without it a rerun would carry the hold over again
UNHELD = "_unheld"
NEXT_BRIDGE_FRAGMENT = "576-next-bridge-release.feat.md"
PACKAGE_INPUTS = "tools/pubrel/config/package-inputs.json"
COMPONENT_VERSION_RE = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
# ModAVDKernelSU: the module the manager downloads is pinned in its profile (tag, file, size, SHA-256); the repository
# has only main, and a release tag v0.N.P goes on a commit of main whose targets.json pins the same module.
KERNELSU_REPO = "ModAVD/ModAVDKernelSU"
KERNELSU_PROFILE_FILE = "internal/kernelsu/profile.go"
KERNELSU_CLASSIC_TARGET = "a14-api34-6.1"
KERNELSU_CLASSIC_KMI = "android14-6.1"
KERNELSU_URL_RE = r'(?m)^\s*OfficialLKMDownloadURL\s*=\s*"([^"\r\n]+)"[ \t]*\r?$'
KERNELSU_CLASSIC_VERSION_RE = r'(?m)^\s*ComponentVersion\s*=\s*"([0-9]+\.[0-9]+\.[0-9]+)"[ \t]*\r?$'
KERNELSU_DOWNLOAD_RE = re.compile(
    r"https://github\.com/(tiann/KernelSU|ModAVD/ModAVDKernelSU)/releases/download/"
    r"((?:upstream-)?v[0-9A-Za-z.-]+)/([A-Za-z0-9_-][A-Za-z0-9_.-]*)")
KERNELSU_SIZE_RE = r"(?m)^\s*OfficialLKMSize\s*=\s*([1-9][0-9]*)\s*$"
KERNELSU_SHA_RE = r'(?m)^\s*OfficialLKMSHA256\s*=\s*"([0-9a-f]{64})"'
# Written by hand (changelog-collect --note, with its English --note-en): what the user has to do for this version.
# Kept when collecting again.
NOTE_CATEGORY = "说明"
COMPONENT_ONLY_NOTE = ("本版只有组件更新", "This release only updates components")
# changelog.json keeps the English items next to the Chinese ones as "changes_en", under these names; they are
# rendered below the separator (What's new), so neither MirrorChyan nor the machine line carries them.
CATEGORY_EN = {"新增": "New", "变更": "Changed", "修复": "Fixed", "移除": "Removed", "说明": "Notes"}
# A squash merge's subject ends with the pull request: the item of a fragment refers to the one that added it.
PR_SUFFIX = re.compile(r"\(#([1-9][0-9]*)\)$")
# component-notes: the short release page of a component repository.
COMPONENT_REPOS = {"manager": ("ModAVDManager", "管理器和命令行", "manager and command line"),
                   "extras": ("ModAVDExtras", "截图库", "capture library"),
                   "ime": ("ModAVDHostIME", "宿主输入法", "host input method")}
PLACEHOLDER = checks.PLACEHOLDER
GIT_ENV = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_CONFIG_COUNT="2",
               GIT_CONFIG_KEY_0="core.autocrlf", GIT_CONFIG_VALUE_0="false",
               GIT_CONFIG_KEY_1="core.longpaths", GIT_CONFIG_VALUE_1="true")
# For "uncommitted changes?" only: the checkout's own line-ending settings. Under GIT_ENV's core.autocrlf=false a
# text file checked out with CRLF (core.autocrlf=true) counts as modified whenever git compares its content, which it
# does for every file of a fresh clone until the index is refreshed.
STATUS_ENV = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_CONFIG_COUNT="1",
                  GIT_CONFIG_KEY_0="core.longpaths", GIT_CONFIG_VALUE_0="true")


def run(*args, cwd=None, env=GIT_ENV):
    p = subprocess.run([str(a) for a in args], cwd=cwd, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode:
        raise RuntimeError(f"{args[0]} failed ({p.returncode}): {p.stderr.decode('utf-8', 'replace')[-6000:]}")
    return p.stdout


def git(repo, *args):
    return run("git", "-C", repo, "--no-optional-locks", *args).decode("utf-8").strip()


def changed(repo, *paths, untracked="all"):
    """`git status --porcelain` of `paths` (all of `repo` without any), with the checkout's own settings: empty when
    nothing there differs from HEAD."""
    return run("git", "-C", repo, "--no-optional-locks", "status", "--porcelain", f"--untracked-files={untracked}",
               "--", *paths, env=STATUS_ENV).decode("utf-8").strip()


def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, obj):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def safe_rel(value):
    p = Path(value)
    if not value or value.startswith("/") or p.is_absolute() or re.match(r"[A-Za-z]:", value) or "\\" in value or ".." in p.parts:
        raise ValueError(f"Unsafe relative path: {value}")
    return value


def copy(src, dst):
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def disk_budget(path, min_free_gb=120):
    """Free space before writing: by default a 100 GiB floor plus a 20 GiB reserve for this pipeline
    (release.ps1 -MinFreeGB / MinFreeGB in the local configuration changes it)."""
    probe = Path(path).absolute()
    while not probe.exists():
        probe = probe.parent
    free = shutil.disk_usage(probe).free
    if free < min_free_gb * 1024**3:
        raise RuntimeError(f"Need >={min_free_gb} GiB free before writing (-MinFreeGB), got {free / 1024**3:.1f}")


def inside(path, roots):
    """The first of `roots` that `path` is or lies under (links resolved, case-insensitive on Windows), else None."""
    p = Path(path).resolve()
    for root in roots or []:
        r = Path(root).resolve()
        if p == r or r in p.parents:
            return root
    return None


def no_links(path):
    p = Path(path).absolute()
    for part in (p, *p.parents):
        if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
            raise RuntimeError(f"Refusing linked output path: {part}")
    if p.exists():
        for root, dirs, files in os.walk(p, followlinks=False):
            for name in dirs + files:
                child = Path(root) / name
                if child.is_symlink() or (hasattr(child, "is_junction") and child.is_junction()):
                    raise RuntimeError(f"Refusing linked output entry: {child}")


def normalize_build(build):
    """The build as the tools name it (-Build / --build): legacy "mas<N>" as it is, or from 0.42 "0.<N>" / "0.<N>.0"
    written "0.<N>.0". The new form starts after mas41 (0.41.0); a nonzero last part is refused, since every rebuild
    of the emulator moves the middle number."""
    text = build or ""
    if re.fullmatch(r"mas[1-9][0-9]*", text) and int(text[3:]) <= LAST_LEGACY_BUILD:
        return text
    m = re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:\.0)?", text)
    if not m or (int(m[1]), int(m[2])) <= (0, LAST_LEGACY_BUILD):
        raise ValueError(f"Invalid build number {build!r}: masN up to mas{LAST_LEGACY_BUILD}, "
                         f"then 0.N or 0.N.0 from 0.{LAST_LEGACY_BUILD + 1}")
    return f"{int(m[1])}.{int(m[2])}.0"


def build_number(build):
    """The build as modavd-manifest.json, the machine line and changelog.json write it: mas41 -> 41 (an integer, as
    published up to 0.41), 0.42 / 0.42.0 -> "0.42.0" (the same as Pkg.BuildId)."""
    build = normalize_build(build)
    return int(build[3:]) if build.startswith("mas") else build


def pkg_build_id(number):
    """Pkg.BuildId of a build_number: 41 -> mas-41, "0.42.0" -> 0.42.0."""
    return f"mas-{number}" if type(number) is int else number


def check_sdk_build_id(sdk, number):
    """The SDK's emulator/source.properties says Pkg.BuildId of this build (mas-41, 0.42.0), nothing else."""
    props = (Path(sdk) / "emulator/source.properties").read_text(encoding="utf-8-sig")
    if not re.search(rf"(?m)^Pkg\.BuildId={re.escape(pkg_build_id(number))}[ \t\r]*$", props):
        raise ValueError(f"SDK Pkg.BuildId differs from requested release (want {pkg_build_id(number)})")


def release_version(build, patch):
    """mas33 + patch 0 -> 0.33.0; mas32 + patch 1 -> 0.32.1; 0.42 + patch 0 -> 0.42.0 (no leading v; the tag adds it)."""
    number = build_number(build)
    patch = int(patch or 0)
    if not 0 <= patch <= 999:
        raise ValueError("Patch must be 0-999")
    if type(number) is not int:
        major, minor, _ = number.split(".")
        return f"{major}.{minor}.{patch}"
    if number < FIRST_NEW_BUILD and patch < 1:
        raise ValueError(f"{build} was published as 37.2.10-{build} (= 0.{number}.0); repackage it with -Patch 1 or later")
    return f"0.{number}.{patch}"


def public_version(args):
    """The public version of this release (no leading v): --version when given, which leaves --patch out (a nonzero
    --patch with it is refused), else release_version(--build, --patch) as up to 0.40."""
    version = getattr(args, "version", None)
    if not version:
        return release_version(args.build, getattr(args, "patch", 0))
    checks.version_key("v" + version)
    if int(getattr(args, "patch", 0) or 0):
        raise ValueError("--version gives the whole version; leave --patch out (release.ps1 -Patch)")
    return version


def next_version(build, previous_tag, previous_build, minor_reason="", engine_rebuilt=False):
    """The minor version advances when the emulator is rebuilt: from 0.54 that is the new engine (`engine_rebuilt`;
    the classic engine stays at 0.53.0 and only its window program fishtank.exe is rebuilt), and still a classic
    rebuild (another --build) or an explicit reason. A release that only changes the window program, the manager or
    other components advances the patch version."""
    x, n, p = checks.version_key(previous_tag)
    if build_number(build) != previous_build or minor_reason.strip() or engine_rebuilt:
        return f"{x}.{n + 1}.0"
    return f"{x}.{n}.{p + 1}"


def engine_manifest_version(path):
    """The marker version build-next-manifest.json records for the new engine's ZIP (artifact.marker.version): the
    release the engine was built for. Reads the manifest only; preflight checks it against the ZIP."""
    manifest = load(path)
    marker = (manifest.get("artifact") or {}).get("marker") if isinstance(manifest, dict) else None
    version = marker.get("version") if isinstance(marker, dict) else None
    if not isinstance(version, str) or not re.fullmatch(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", version):
        raise ValueError(f"{path}: no artifact.marker.version (X.Y.Z) of the new engine")
    return version


def engine_rebuilt_since(engine_version, previous_tag):
    """Whether a new engine built as `engine_version` was built after the release `previous_tag` (v0.53.2): an
    engine built for a later version is this release's rebuild; one built for that release or earlier is reused."""
    return bool(engine_version) and checks.version_key("v" + engine_version) > checks.version_key(previous_tag)


def prepare_history(args):
    """Stage only the prior records needed by the chain. An API error is not a missing attachment."""
    repo = args.repository
    tag = previous_release_tag(repo, getattr(args, "version", None))
    if not tag:
        raise ValueError(f"{repo} has no release tag; fetch the tags first")
    root = Path(args.output) / tag
    root.mkdir(parents=True, exist_ok=True)
    version = tag[1:]
    names = {f"{version}.{suffix}" for suffix in ("components.json", "engine-sources.json",
                                                   "changelog.json", HELD_FILE)}
    if not args.offline_components:
        remote = ("--repo", "ModAVD/ModAVD")
        assets = json.loads(run("gh", "release", "view", tag, *remote, "--json", "assets"))["assets"]
        available = {a["name"] for a in assets}
        # Only the current Release decides which records exist, even on a retry.
        for name in names:
            (root / name).unlink(missing_ok=True)
        from release_records import archive_name, read_archive

        def download(name):
            return run("gh", "release", "download", tag, *remote, "--pattern", name, "--output", "-")

        archive = archive_name(version)
        if archive in available:
            records = read_archive(download(archive), version)
            for name in names & records.keys():
                (root / name).write_bytes(records[name])
        else:
            for name in sorted(names & available):
                (root / name).write_bytes(download(name))
    attached = (root / f"{version}.components.json").is_file()
    for name in ("changelog.json", HELD_FILE):
        attachment = root / f"{version}.{name}"
        if attachment.is_file():
            data = load(attachment)
        else:
            if attached:
                raise ValueError(f"{tag}: missing Release attachment {attachment.name}")
            marker = f"release/{version}.md"
            if not git(repo, "ls-tree", tag, "--", marker):
                raise ValueError(f"{tag}: no release record for this version (missing {marker})")
            path = "tools/pubrel/config/" + name
            if not git(repo, "ls-tree", tag, "--", path):
                raise ValueError(f"{tag}: missing {path}")
            data = historic_json(repo, tag, path)
        save(root / name, data)
    print(tag)


def previous_package(repo, changelog):
    """(tag, build) of the newest released ModAVD version: the highest release tag of the checkout `repo` and the build
    changelog.json records for it."""
    tags = release_tags(repo)
    tag = max(tags, key=lambda t: tags[t][0], default=None)
    if not tag:
        raise ValueError(f"{repo} has no release tag; fetch the tags first (git -C {repo} fetch upstream --tags)")
    entry = next((e for e in load(changelog) if e.get("version") == tag), None)
    if not entry:
        raise ValueError(f"changelog.json has no entry for {tag}, the newest release of {repo}")
    return tag, entry["build"]


def next_version_command(args):
    """Print the public version for --build, the optional --minor-reason and whether the new engine is rebuilt:
    --engine-rebuilt says so before it is built (chain-components.ps1 -EngineRebuilt), --next-engine-manifest reads it
    from the built engine (marker newer than the previous release = rebuilt; it must then be built as this version)."""
    repo = args.repository or str(REPO)
    tag, build = previous_package(repo, args.changelog or str(HERE / "config/changelog.json"))
    rebuilt = bool(getattr(args, "engine_rebuilt", False))
    marker = engine_manifest_version(args.next_engine_manifest) if getattr(args, "next_engine_manifest", None) else None
    if marker:
        rebuilt = rebuilt or engine_rebuilt_since(marker, tag)
    version = next_version(args.build, tag, build, args.minor_reason, rebuilt)
    if marker and engine_rebuilt_since(marker, tag) and marker != version:
        raise ValueError(f"新引擎成品是按 {marker} 编的，这一版按规矩是 {version}（新引擎重编进第二位）：用 build-next.ps1 -Version "
                         f"{version} 重编 / the new engine was built as {marker}, this release is {version}: rebuild it")
    print(version)


def package_name(version):
    """Stem of the standard package's ZIP and its folder below release/: ModAVD-0.33.0-win-x64."""
    return f"ModAVD-{version}-{PLATFORM}"


def sdk_upstream(sdk):
    props = (Path(sdk) / "emulator/source.properties").read_text(encoding="utf-8-sig")
    m = re.search(r"(?m)^Pkg\.Revision=(\d+\.\d+\.\d+)\s*$", props)
    if not m:
        raise ValueError("SDK source.properties has no x.y.z Pkg.Revision")
    return m[1]


def release_tags(repo):
    """{tag: (release order, commit)} of the release tags of `repo`: exactly v<X>.<Y>.<Z> (checks.version_key).
    Any other v* tag (ModAVD's legacy v37.2.10-mas32, a pre-release or other suffix) is no release here."""
    tags = {}
    for tag in git(repo, "for-each-ref", "--format=%(refname:strip=2)", "refs/tags/v*").splitlines():
        try:
            key = checks.version_key(tag)
        except ValueError:
            continue
        commit = git(repo, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}")
        tags[tag] = (key, commit)
    return tags


def release_version_check_command(args):
    """Use the packaging version policy against the last actual package before any component changes."""
    tag, build = previous_package(args.repository, args.changelog or str(HERE / "config/changelog.json"))
    version = args.version
    if checks.version_key("v" + version) <= checks.version_key(tag):
        raise ValueError(f"v{version} 已发布或比上一版 {tag} 早")
    marker = engine_manifest_version(args.next_engine_manifest) if args.next_engine_manifest else None
    if marker and engine_rebuilt_since(marker, tag) and marker != version:
        raise ValueError(f"新引擎成品是按 {marker} 编的，这一版是 {version}：请核对成品")
    entries = [{}, {"version": tag, "build": build}]
    problem = emulator_version_problem(version, build_number(args.build), entries, args.minor_reason, marker, args.major_reason)
    if problem:
        raise ValueError(problem)
    print(tag)


def previous_release(repo, commit, version=None):
    """The release tag that `commit` (a full commit id), released as `version`, is compared with: by version, not by
    ancestry. With squash merges only, a release commit made on release/<X>.<Y> never comes back to main, so the next
    release branch, cut from main, does not descend from it (ModAVD#277). It is the release tag (release_tags) of the
    highest version below `version`; when the version is not known (a component that writes none), the highest one
    that is not on `commit` itself. None without one.
    A release tag above the chosen one that is not on `commit` means `commit` is not the newest release of its
    repository: this version was already released from another commit, or a newer one exists. That is refused, so a
    wrong previous release is never compared against silently."""
    tags = release_tags(repo)
    if version is None:
        below = [t for t, (_, at) in tags.items() if at != commit]
    else:
        key = checks.version_key("v" + version)
        below = [t for t, (k, _) in tags.items() if k < key]
    since = max(below, key=lambda t: tags[t][0], default=None)
    floor = tags[since][0] if since else ()
    above = sorted((t for t, (k, at) in tags.items() if k > floor and at != commit), key=lambda t: tags[t][0])
    if above:
        raise ValueError(f"{repo}: {', '.join(above)} 比上一版 {since or '（没有）'} 新，却不在要汇总的提交 {commit[:12]} 上："
                         f"这一版已经从别的提交发过，或者已有更新的版本 / {', '.join(above)} is newer than the previous "
                         f"release {since or '(none)'} but not on the commit being collected ({commit[:12]}): this version "
                         f"was already released from another commit, or a newer one exists")
    return since


def previous_release_tag(repo, version):
    """The release tag before `version` in `repo` (release_tags), or None when there is none: by version, not by
    ancestry, like previous_release."""
    tags = release_tags(repo)
    if not version:
        return max(tags, key=lambda t: tags[t][0], default=None)
    key = checks.version_key("v" + version)
    below = [t for t, (k, _) in tags.items() if k < key]
    return max(below, key=lambda t: tags[t][0], default=None)


def check_next_engine_carried(repo, version, has_next_engine):
    """Once a release shipped the new engine, every later one must carry it: the package's incremental update
    follows its file list, so a release without it would delete it on users' machines. The previous release is
    read from its BASE.md at its tag (the same tags the version number comes from); without a previous release
    there is nothing to compare. There is no switch to skip this."""
    if not repo:
        return
    repo = Path(repo)
    previous = previous_release_tag(repo, version)
    if not previous:
        return
    try:
        text = git(repo, "show", f"{previous}:patches/BASE.md")
    except RuntimeError:
        return
    rows = next_engine_rows(text)
    if rows and has_next_engine:
        # A rebuild may prepend a row. Even when shipping a different engine, all rows already
        # published at the previous tag must survive intact, including their artifact hashes.
        # The folder column may have changed its name since (engine_dir).
        rows, current = ([[engine_dir(cell) for cell in row] for row in table] for table in
                         (rows, next_engine_rows((repo / "patches/BASE.md").read_text(encoding="utf-8-sig"))))
        if current != rows and not (current and current[0][1:2] == [version] and current[1:] == rows):
            raise ValueError(f"patches/BASE.md: new engine history differs from {previous}")
    elif rows:
        raise ValueError(
            f"上一版 {previous} 带了新引擎（patches/BASE.md 「新一代引擎」的版本表里有 {len(rows)} 行），这一版没给 "
            f"--next-engine：整包的增量更新按文件清单走，不带会在用户电脑上把新引擎删掉；发过新引擎以后每一版都要带，"
            f"没有跳过这条检查的开关 / {previous} shipped the new engine and this release does not: the incremental "
            f"update would delete it on users' machines; pass --next-engine and --next-engine-manifest")


def fragment_blobs(repo, ref):
    """{file name: blob id} of changelog.d at `ref`, its README aside; empty when the folder is not there."""
    try:
        listing = git(repo, "ls-tree", "-z", f"{ref}:{checks.FRAGMENT_DIR}")
    except RuntimeError:
        return {}
    blobs = {}
    for entry in filter(None, listing.split("\0")):
        meta, name = entry.split("\t", 1)
        if name != checks.FRAGMENT_README:
            blobs[name] = meta.split()[2]
    return blobs


def incoming_topic(path, keep=()):
    """The topic a path belongs to, engine/<topic> or window/<topic>, None when it is in none. A kept topic is found by its
    name alone and returned as `keep` has it: a commit may have it in the other folder, or directly in incoming/ as before
    those two folders. Names are not used twice (checks.check_incoming)."""
    parts = path.split("/")
    size = 3 if parts[1:2] and parts[1] in checks.INCOMING_KINDS else 2
    if parts[0] != "incoming" or len(parts) <= size:
        return None
    topic = "/".join(parts[1:size])
    return next((name for name in keep if topic_name(name) == topic_name(topic)), topic)


def topic_name(topic):
    """drag for engine/drag, window/drag and drag."""
    return topic.split("/", 1)[-1]


def kept_topics(paths, keep):
    """Topics a ModAVD PR depends on exclusively. The binary and source packages select individual
    files from package/. Ignore known non-shipping files, not e.g. every README: bridge/ and
    prefetch/ also ship as source trees. Treat unrecognized paths as potentially shipped."""
    topics = set()
    for path in paths:
        if (path.startswith((checks.FRAGMENT_DIR + "/", "docs/", ".github/", "scripts/", "assets/", "tests/"))
                or ("/" not in path and path.endswith(".md")) or path == "incoming/README.md"):
            continue
        if (path.startswith("package/") and path.removeprefix("package/") not in PACKAGE_TOOLS
                and path not in OWN_SOURCES_ROOT.values()):
            continue
        topic = incoming_topic(path, keep)
        if not topic or topic not in keep:
            return []
        topics.add(topic)
    return sorted(topics)


def other_platforms_only(repo, commit, paths):
    """The platforms other than Windows that a ModAVD change (its squash merge `commit` and the paths it changed) is for, when
    it concerns nothing else: it is out only with a release that has the package of one of them. Empty otherwise. In the
    table of registered files each platform has its own section. A commit that is not in `repo` leaves the table undecided:
    empty."""
    def table(ref):
        try:
            return json.loads(git(repo, "show", f"{ref}:{PACKAGE_INPUTS}"))
        except RuntimeError:
            return {}
    others = set(release_records.EXTENSIONS) - {release_records.WINDOWS}
    found = set()
    for path in paths:
        # tests/contracts/ has test data shared by the ports; the changes to the macOS window come with some
        if path.startswith((checks.FRAGMENT_DIR + "/", "docs/", ".github/", "tests/contracts/")) or ("/" not in path and path.endswith(".md")):
            continue
        if path == PACKAGE_INPUTS:
            before, after = table(f"{commit}^"), table(commit)
            concerned = {key for key in before.keys() | after.keys() if before.get(key) != after.get(key)}
        else:
            concerned = {p for p in others if path.startswith(tuple(f"{top}/{release_records.port(p)}/" for top in ("ports", "tests")))}
        if not concerned or not concerned <= others:
            return set()
        found |= concerned
    return found


def incoming_pr_command(args):
    """Find-Issues sends one JSON array of changed paths per page, including both sides of renames."""
    paths = [path for line in sys.stdin for path in json.loads(line)]
    if not paths:
        raise ValueError("No changed paths returned for the PR")
    print(json.dumps({"only_notes": all(p.startswith(checks.FRAGMENT_DIR + "/") for p in paths),
                      "topics": kept_topics(paths, args.keep_incoming),
                      "platforms": sorted(other_platforms_only(args.repository, args.commit, paths)) if args.commit else []}))


def fragment_add_history(commit, name):
    """Follow a current fragment's single-file renames back to its original addition."""
    return ("--follow", "--find-renames", "--diff-filter=A", commit, "--", f"{checks.FRAGMENT_DIR}/{name}")


def pull_request_author(repo, number):
    """The GitHub login of whoever opened pull request `number` of `repo`, None for a bot. Asked of GitHub: the squash commit
    often has an e-mail address that names nobody. A release does not stop for a missing credit: None with a warning then."""
    try:
        user = json.loads(pins.run("gh", "api", "--hostname", "github.com", f"repos/{repo}/pulls/{number}"))["user"]
        login, bot = user["login"], user["type"] == "Bot"
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as e:
        print(f"WARNING: {repo}#{number}: 查不到 PR 作者，公告里不写 / author not found, left out of the notes: {e}")
        return None
    # the notes take no "--" (checks.check_changes)
    return None if bot or "--" in login else login


def new_fragments(repo, commit, prefix, version=None, held=None, hold_for=None, *, keep_incoming=(),
                  hold_next_bridge=False, auto_held=None, previous_pin=..., platforms=None, author=None):
    """([(category, Chinese item, English item), ...] by file name, the previous release's tag or None) for the
    changelog.d files `commit` (released as `version`, None when not known) has and the previous release
    (previous_release) did not have. The items are the file's two lines; a line that names no issue or pull request
    itself gets the reference of the Chinese line, or else the pull request whose squash merge added the file, as
    `(<prefix>#N)`.
    author (pull request number -> GitHub login or None): credit whoever opened the pull request that added the file, in the
    reference of the English line, `(<prefix>#N, @login)`. Only GitHub shows that line; the Chinese one also goes to
    MirrorChyan and AUTO-MAS, where a login says nothing, and into the length-limited machine line.
    A file the previous release had is not announced again, so a later change takes a new name: one whose Chinese line
    differs from then is refused, like a file that is not a valid fragment. Its English line may be added or changed
    (files released when they had only the Chinese line got one later).
    With keep_incoming, hold_next_bridge or platforms (the ones this release has packages for: what is only for others waits),
    omit the corresponding new files and record them in auto_held.
    held ({"v0.45.0": [file name, ...]}, this repository's part of changelog-held.json, ModAVD#354): files a release
    held back (the feature is not in it). They stay in changelog.d on the release branch, so merging it back to main
    takes nothing away; this version leaves out the ones held for it, and a file the previous release held counts as
    new now (it was in that release's tree but not in its notes). hold_for: the ModAVD release tag whose held files
    are left out (default v<version>)."""
    held = held or {}
    hold_for = hold_for or ("v" + version if version else None)
    commit = git(repo, "rev-parse", "--verify", "--quiet", commit + "^{commit}")
    since = previous_release(repo, commit, version) if previous_pin is ... else previous_pin
    now, before = fragment_blobs(repo, commit), (fragment_blobs(repo, since) if since else {})
    for name in held.get(since, []) if since else []:
        before.pop(name, None)
    holding = set(held.get(hold_for, [])) if hold_for else set()
    blob = lambda name, ref: run("git", "-C", repo, "--no-optional-locks", "cat-file", "blob", ref[name])
    items, bad = [], []
    for name in sorted(now):
        if name in holding:
            continue
        if name in before:
            if before[name] != now[name] and checks.fragment_first_line(blob(name, before)) != checks.fragment_first_line(blob(name, now)):
                bad.append(f"{checks.FRAGMENT_DIR}/{name}: 中文那一行和已经发过的 {since} 不同，新的改动要另起一个文件 / "
                           f"its Chinese line differs from {since}, which already announced it: a new change takes a "
                           f"new file name")
            continue
        if hold_next_bridge and name == NEXT_BRIDGE_FRAGMENT:
            print(f"ModAVD: automatically held back {name} for {hold_for}: Next bridge opted out")
            if auto_held is not None:
                auto_held.add(name)
            continue
        # Follow single-file renames back to the original squash for both the hold and its PR credit.
        # The text may have been edited later, and a reference in it may name the issue, not the PR.
        history = fragment_add_history(commit, name)
        if keep_incoming or platforms is not None:
            added = git(repo, "log", "-1", "--format=%H", *history)
            paths = git(repo, "diff-tree", "--root", "--no-commit-id", "--name-only", "--no-renames", "-r", "-z", added).rstrip("\0").split("\0")
            topics = kept_topics(paths, keep_incoming)
            others = other_platforms_only(repo, added, paths) if platforms is not None else set()
            if topics or others and not others & set(platforms):
                print(f"ModAVD: automatically held back {name} for {hold_for}: "
                      + (", ".join(f"incoming/{t}" for t in topics) or f"this release has no package for {', '.join(sorted(others))}"))
                if auto_held is not None:
                    auto_held.add(name)
                continue
        try:
            category, zh, en = checks.fragment_item(name, blob(name, now))
        except ValueError as e:
            bad.append(str(e))
            continue
        ref = checks.FRAGMENT_REF.search(zh)
        added_by = PR_SUFFIX.search(git(repo, "log", "-1", "--format=%s", *history)) if author or not ref else None
        if ref:
            ref = ref[0].strip()
        elif added_by:
            ref = f"({prefix}#{added_by[1]})"
            zh += " " + ref
        if ref and not checks.FRAGMENT_REF.search(en):
            # the English notes write references with ASCII parentheses
            en += " " + ref.replace("（", "(").replace("）", ")")
        if author and added_by and (login := author(int(added_by[1]))):
            en = f"{en[:-1]}, @{login})"
        items.append((category, zh, en))
    if bad:
        raise ValueError(f"{repo}: " + "; ".join(bad))
    return items, since


def commits_without_fragment(repo, since, commit):
    """Subjects of the first-parent commits since the previous release that added no changelog.d file: what a person
    looks through for a change users see that nobody wrote a line for."""
    span = f"{since}..{commit}" if since else commit
    announced = set(git(repo, "log", "--first-parent", "--diff-filter=A", "--format=%H", span, "--", checks.FRAGMENT_DIR).split())
    lines = [line.split(" ", 1) for line in git(repo, "log", "--first-parent", "--format=%H %s", span).splitlines() if line]
    return [subject for commit_id, subject in lines if commit_id not in announced]


def collect_changelog(path, version, number, changes, notes=None, min_automas=..., notes_en=None, *,
                      min_updater=None, next_only=False, component_updates=None):
    """Writes this version's entry of changelog.json from `changes` ({category: [(Chinese, English), ...]}) and returns
    it. An entry that is already there is replaced, except for its hand-written NOTE_CATEGORY items (unless `notes`
    and `notes_en` give new ones, one English for each Chinese) and its min_automas (unless given); a new entry goes
    first and takes the previous version's min_automas."""
    entries = load(path)
    tag = "v" + version
    old = next((e for e in entries if e["version"] == tag), None)
    changes = {c: list(items) for c, items in changes.items() if items}
    if notes or notes_en:
        if len(notes or []) != len(notes_en or []):
            raise ValueError(f"每条 --note 要配一条 --note-en，顺序一样 / each --note needs its English --note-en, in the "
                             f"same order ({len(notes or [])} --note, {len(notes_en or [])} --note-en)")
        kept = list(zip(notes, notes_en))
    else:
        kept_zh = (old or {}).get("changes", {}).get(NOTE_CATEGORY) or []
        kept_en = (old or {}).get("changes_en", {}).get(CATEGORY_EN[NOTE_CATEGORY]) or []
        if len(kept_zh) != len(kept_en):
            raise ValueError(f"{tag} 已有的「{NOTE_CATEGORY}」没有英文：用 --note 和 --note-en 重新给 / the {tag} entry's "
                             f"{NOTE_CATEGORY} items have no English: give them again with --note and --note-en")
        # Re-evaluate the fallback against current fragments and components instead of preserving it as a manual note.
        kept = [pair for pair in zip(kept_zh, kept_en) if pair != COMPONENT_ONLY_NOTE]
    if kept:
        changes[NOTE_CATEGORY] = kept
    if not changes:
        # Machine consumers require a non-empty version map. A real, component-only change can have no fragments
        # (in particular, external projects), so record that limited fact rather than copying external notes.
        if not any(row.get("status") != "unknown" for row in (component_updates or {}).values()):
            raise ValueError(f"Nothing to announce for {tag}: no new {checks.FRAGMENT_DIR} file anywhere; add an item with --note")
        changes[NOTE_CATEGORY] = [COMPONENT_ONLY_NOTE]
    if min_automas is ...:
        min_automas = old["min_automas"] if old else (entries[0]["min_automas"] if entries else None)
    order = [c for c in checks.CATEGORIES if c in changes]
    entry = {"version": tag, "build": number, "min_automas": min_automas,
             "changes": {c: [zh for zh, _ in changes[c]] for c in order},
             "changes_en": {CATEGORY_EN[c]: [en for _, en in changes[c]] for c in order}}
    if component_updates:
        entry["component_updates"] = component_updates
    if min_updater not in (None, "none"):
        entry["min_updater"] = min_updater
    if next_only:
        entry["next_only"] = True
    entries = [entry if e is old else e for e in entries] if old else [entry] + entries
    # a version that does not belong first (a typo, an old one) is refused by the usual check: leave the file as it was
    original = Path(path).read_bytes()
    save(path, entries)
    try:
        read_changelog(path, version, number)
    except Exception:
        Path(path).write_bytes(original)
        raise
    return entry


def resolve_components_command(args):
    """Reuse a versioned resolution by default; replace it only after successful explicit refresh."""
    version = public_version(args)
    if not args.output:
        raise ValueError("resolve-components needs --output <components.resolved.json>")
    path = pins.check_path(args.output)
    old = pins.parse_resolved(pins.read_table(path), version, historical=args.refresh_components) if path.is_file() else None
    if args.refresh_components and (args.components_dir or args.resolved_components or args.offline_components):
        raise ValueError("Cannot refresh components from the network with a supplied table or offline inputs")
    reuse = old is not None and not args.refresh_components
    if reuse:
        data = old
        if args.resolved_components and pins.component_resolution(args, version) != data:
            raise ValueError(f"{path}: existing component resolution differs from --resolved-components; "
                             "use the saved table or a fresh work directory")
    elif args.resolved_components or args.components_dir:
        data = pins.component_resolution(args, version)
    else:
        if args.offline_components:
            raise ValueError("Offline component resolution needs a saved table or --components-dir")
        policy = pins.load_pins()
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".community-", dir=path.parent) as cache:
            data = pins.resolve(policy, version, lambda name, pin: community_misfit(cache, name, pin))
    for number in sorted(set(getattr(args, "required_manager_pr", None) or [])):
        if number < 1:
            raise ValueError(f"Invalid required manager PR number: {number}")
        if args.offline_components or args.components_dir:
            raise ValueError(f"Offline preflight cannot verify ModAVDManager#{number} against its official merged PR")
        manager = data["components"]["manager"]
        repo = manager["repo"]
        endpoint = f"repos/{repo}/pulls/{number}"
        pr = json.loads(pins.run("gh", "api", "--hostname", "github.com", endpoint))
        merged = pr.get("merge_commit_sha") or ""
        if not pr.get("merged_at") or not pins.COMMIT.fullmatch(merged):
            raise ValueError(f"ModAVDManager#{number} has not been merged into the selected {manager['tag']}")
        compare = f"repos/{repo}/compare/{merged}...{manager['commit']}?per_page=1"
        status = json.loads(pins.run("gh", "api", "--hostname", "github.com", compare)).get("status")
        if status not in {"ahead", "identical"}:
            raise ValueError(f"ModAVDManager#{number} is not in the selected {manager['tag']}; do not package it")
    if not reuse:
        pins.write_resolution(path, data)
    if args.refresh_components and old:
        for name, current in data["components"].items():
            before = old["components"].get(name)
            if before is None:
                print(f"{name}: newly selected {current['tag']} ({current['commit'][:12]})")
                continue
            if (before["tag"], before["commit"]) != (current["tag"], current["commit"]):
                print(f"{name}: {before['tag']} ({before['commit'][:12]}) -> {current['tag']} ({current['commit'][:12]})")
    pins.report_overrides(data["components"])
    print("Selected releases: " + ", ".join(f"{p['repo']} {p['tag']}" for p in data["components"].values()))


def previous_component_records(repo, before_tag):
    """Read the exact previous package record, not today's latest tags."""
    if not before_tag:
        return {}
    version = before_tag.removeprefix("v")
    name = f"{version}.components.json"
    attachment = HISTORY / before_tag / name if HISTORY else None
    if attachment and attachment.is_file():
        recorded = load(attachment)
    elif git(repo, "ls-tree", before_tag, "--", f"release/{name}"):
        recorded = historic_json(repo, before_tag, f"release/{name}")
    else:
        raise ValueError(f"{before_tag}: missing {name} in both Release assets and the tagged release/ directory")
    return pins.parse_resolved(recorded, version, historical=True)["components"]


def collect_sources(args, version, before_tag):
    """Return each component at its current commit and previous packaged version."""
    modavd = getattr(args, "repository", None) or str(REPO)
    sources = [("ModAVD", modavd, "HEAD", "", version, ...)]
    records = pins.component_resolution(args, version)["components"]
    previous = previous_component_records(modavd, before_tag)
    root, offline = pins.input_root(args)
    manager = records["manager"]
    tag = manager["tag"]
    if not offline:
        platforms = pins.manager_platforms(tag, pins.published_assets(manager["repo"], tag))
    elif not pins.independent_manager(tag):
        platforms = ["win-x64"]
    else:
        sums = pins.check_path(root / "manager" / tag / pins.MANAGER_SUMS)
        platforms = (pins.manager_platforms(tag, set(pins.manager_sums(sums, tag)) | {pins.MANAGER_SUMS})
                     if sums.is_file() else [])
    previous_tag = previous.get("manager", {}).get("tag", "none")
    reuse = " (reused)" if previous_tag == tag else ""
    print(f"Package {version}; manager {previous_tag} -> {tag}{reuse}; "
          f"published platforms: {', '.join(platforms) or 'not verified (offline)'}; packaging win-x64")
    args._component_previous = {}
    args._component_current = {name: pin["tag"] for name, pin in records.items()}
    args._component_status = {}
    for name, pin in records.items():
        old = previous.get(name, {})
        since = old.get("tag")
        args._component_previous[name] = since
        if since and pins.tag_key(name, pin["tag"]) < pins.tag_key(name, since):
            args._component_status[name] = "held_back"
        repo = commit = None
        if name not in pins.EXTERNAL_COMPONENTS and name not in args._component_status:
            repo, commit = pins.source_checkout(root, name, pin, offline=offline)
            if since and component_tag_here(args, repo, pin["repo"], since) != old["commit"]:
                raise ValueError(f"{pin['repo']}: prior package tag {since} no longer points at its recorded commit")
        sources.append((pins.REPOSITORIES[name], repo, commit, pin["repo"], pin["tag"].removeprefix("v"), since))
    return sources


def component_tag_here(args, repo, github_repo, tag):
    ref = f"refs/tags/{tag}"
    try:
        return git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}")
    except RuntimeError:
        if getattr(args, "components_dir", None):
            raise ValueError(f"{github_repo}: offline source cache lacks prior package pin {tag}") from None
        git(repo, "fetch", "--no-tags", f"https://github.com/{github_repo}.git", f"{ref}:{ref}")
        return git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}")


def collect_command(args):
    """`changelog-collect`: this version's 更新内容 from the new changelog.d files of the ModAVD checkout and of the
    component checkouts selected by the release resolution; --note adds a
    hand-written 说明 item (with its English --note-en), --min-automas sets the AUTO-MAS version.
    --hold leaves files out (changelog-held.json); files the previous release held by hand stay held until --unhold."""
    version = public_version(args)
    held_path = Path(args.changelog).with_name(HELD_FILE)
    held = load(held_path) if held_path.is_file() else {}
    tag = "v" + version
    previous = held.pop(tag, {})
    repos = ["ModAVD", *pins.REPOSITORIES.values()]

    def parse(items, option):
        """{(repository, file name)} of --hold / --unhold items, 'none' aside."""
        pairs = set()
        for item in items:
            if item == "none":
                continue
            repo_name, sep, file_name = item.partition(":")
            if not sep or repo_name not in repos or "/" in file_name or not file_name:
                raise ValueError(f"{option} 写成 <仓库>:<changelog.d 里的文件名>，仓库是 {', '.join(repos)}：{item} / "
                                 f"{option} takes <repository>:<file name in changelog.d>")
            pairs.add((repo_name, file_name))
        return pairs

    given = getattr(args, "hold", None) or []
    explicit = parse(given, "--hold")
    unhold = parse(getattr(args, "unhold", None) or [], "--unhold")
    if both := explicit & unhold:
        raise ValueError("同一个说明文件不能既 --hold 又 --unhold：" + ", ".join(f"{r}:{f}" for r, f in sorted(both))
                         + " / the same file cannot be both held and unheld")
    clear = "none" in given
    if given:
        holding = {}
        for repo_name, file_name in sorted(explicit):
            holding.setdefault(repo_name, []).append(file_name)
    else:
        holding = {k: v for k, v in previous.items() if k not in (AUTO_HELD, UNHELD)}
        prior_auto = set(previous.get(AUTO_HELD, []))
        if prior_auto:
            manual = sorted(set(holding.pop("ModAVD", [])) - prior_auto)
            if manual:
                holding["ModAVD"] = manual
    # A file the previous release held by hand and still has not announced stays held (ModAVD 0.54.1: the manager's
    # 576-next-keymap-live.fix.md, held in v0.54.0, came back unless held again). Files held only automatically
    # (-KeepIncoming, -NoNextBridge, -Platforms) are worked out again from this run's options instead. --unhold lets one go; that is
    # recorded under this version (UNHELD) so a rerun does not carry it over again. "none" holds nothing at all.
    unheld = set() if clear else (unhold | {tuple(i.split(":", 1)) for i in previous.get(UNHELD, [])}) - explicit
    carried = {}
    before_tag = previous_release_tag(getattr(args, "repository", None) or str(REPO), version)
    if not clear:
        prior = held.get(before_tag, {}) if before_tag else {}
        prior_auto = set(prior.get(AUTO_HELD, []))
        for repo_name, files in prior.items():
            if repo_name in repos:
                for file_name in files:
                    if not (repo_name == "ModAVD" and file_name in prior_auto):
                        carried.setdefault(repo_name, set()).add(file_name)
    held_now = {(r, f) for r, files in holding.items() for f in files} | {(r, f) for r, files in carried.items() for f in files}
    if stray := unhold - held_now - {tuple(i.split(":", 1)) for i in previous.get(UNHELD, [])}:
        raise ValueError("--unhold 的说明文件没有被扣下：" + ", ".join(f"{r}:{f}" for r, f in sorted(stray))
                         + " / --unhold names files that are not held")
    for repo_name, files in carried.items():
        keep_held = sorted(files - {f for r, f in unheld if r == repo_name})
        if keep_held:
            holding[repo_name] = sorted(set(holding.get(repo_name, [])) | set(keep_held))
            print(f"{repo_name}: still held from {before_tag} (changelog-held.json), let go with -Unhold "
                  f"{repo_name}:<file>: " + ", ".join(keep_held))
    for repo_name, file_name in sorted(unheld):
        if file_name in holding.get(repo_name, []):
            holding[repo_name] = [f for f in holding[repo_name] if f != file_name]
            if not holding[repo_name]:
                del holding[repo_name]
        print(f"{repo_name}: {file_name} is not held for {tag} (-Unhold)")
    holding = {k: holding[k] for k in sorted(holding)}
    automatic = set(getattr(args, "engine_hold", ()))
    if automatic:
        if automatic & {f for repo, f in unheld if repo == "ModAVD"}:
            raise ValueError("Cannot unhold a fragment for a patch absent from the reused engine")
        holding["ModAVD"] = sorted(set(holding.get("ModAVD", ())) | automatic)
        print("ModAVD: held back for reused engine: " + ", ".join(sorted(automatic)))
    keep = getattr(args, "keep_incoming", None) if "none" not in given else None
    changes, seen, updates = {}, {}, {}
    sources = collect_sources(args, version, before_tag)
    by_repo = {repo: name for name, repo in pins.REPOSITORIES.items()}
    author = functools.cache(pull_request_author) if getattr(args, "credit_authors", False) else None
    for name, repo, commit, prefix, released_as, previous_pin in sources:
        mine = {t: v[name] for t, v in held.items() if name in v} if name == "ModAVD" else {}
        if name != "ModAVD" and previous_pin and name in held.get(before_tag, {}):
            mine[previous_pin] = held[before_tag][name]
        if name in holding:
            mine[tag] = holding[name]
        component = by_repo.get(name)
        if repo is not None:
            seen[name] = set(fragment_blobs(repo, git(repo, "rev-parse", "--verify", "--quiet", commit + "^{commit}")))
        previous_component = getattr(args, "_component_previous", {}).get(component, previous_pin)
        # Production sources come from checked tags. The older function interface uses versions without v.
        selected = getattr(args, "_component_current", {}).get(component)
        if component and selected is None:
            selected = ("v" if component != "installerx" else "") + released_as
        update = None
        if component:
            if previous_component == selected:
                if any(repo_name == name for repo_name, _ in unhold):
                    raise ValueError(f"{name}: cannot announce a held component note without a new selected version")
                print(f"{name}: still {selected}; no component update")
                continue
            update = updates[component] = {"from": previous_component, "to": selected, "items": {}}
            if status := getattr(args, "_component_status", {}).get(component):
                update["status"] = status
                if status == "held_back":
                    print(f"WARNING: {name}: 暂缓在 {selected}（上一整包 {previous_component}）; "
                          f"held at {selected} (previous bundle used {previous_component})")
            if component in pins.EXTERNAL_COMPONENTS or repo is None:
                continue
        items, since = new_fragments(repo, commit, prefix, released_as, mine, tag,
                                     keep_incoming=keep if name == "ModAVD" else (),
                                     hold_next_bridge=name == "ModAVD" and getattr(args, "no_next_bridge", False),
                                     auto_held=automatic, previous_pin=previous_pin,
                                     platforms=getattr(args, "platforms", None) if name == "ModAVD" and "none" not in given else None,
                                     author=functools.partial(author, prefix or RELEASE_REPO) if author else None)
        if name == "ModAVD" and automatic:
            holding[name] = sorted(set(holding.get(name, [])) | automatic)
        if holding.get(name):
            print(f"{name}: held back for {tag} (changelog-held.json): " + ", ".join(holding[name]))
        for category, zh, en in items:
            group = changes.setdefault(category, [])
            if update is not None:
                update["items"].setdefault(category, []).append(len(group))
            group.append((zh, en))
        silent = commits_without_fragment(repo, since, commit)
        print(f"{name} since {since or 'the beginning'}: {len(items)} new {checks.FRAGMENT_DIR} files, "
              f"{len(silent)} commits without one" + "".join(f"\n    {subject}" for subject in silent[:30])
              + (f"\n    ... {len(silent) - 30} more" if len(silent) > 30 else ""))
    # A carried-over hold of a file that is gone from changelog.d ends here; one of a component this release does not
    # collect (not rebuilt) is kept for the next release that does.
    for repo_name, files in carried.items():
        for file_name in sorted(files):
            if (repo_name, file_name) in explicit or file_name not in holding.get(repo_name, []):
                continue
            if repo_name in seen and file_name not in seen[repo_name]:
                holding[repo_name] = [f for f in holding[repo_name] if f != file_name]
                if not holding[repo_name]:
                    del holding[repo_name]
                print(f"{repo_name}: {file_name} (held in {before_tag}) is no longer in {checks.FRAGMENT_DIR}, not held any more")
    missing = [f"{r}:{f}" for r, files in holding.items() for f in files
               if f not in seen.get(r, set()) and not (r not in seen and f in carried.get(r, ()))]
    if missing:
        raise ValueError(f"要不带的说明文件这一版没有（仓库没在汇总里，或文件名写错）：{', '.join(missing)} / held files that are "
                         f"not in this release: {', '.join(missing)}")
    known = ... if args.min_automas is None else (None if args.min_automas == "none" else args.min_automas)
    entry = collect_changelog(args.changelog, version, build_number(args.build), changes, args.note, known,
                              getattr(args, "note_en", None), min_updater=getattr(args, "min_updater", None),
                              next_only=getattr(args, "next_only", False), component_updates=updates)
    if automatic:
        holding[AUTO_HELD] = sorted(automatic)
    if unheld:
        holding[UNHELD] = sorted(f"{r}:{f}" for r, f in unheld)
    if holding != previous:
        if holding:
            held[tag] = holding
        if held:
            save(held_path, {k: held[k] for k in sorted(held, key=checks.version_key, reverse=True)})
        elif held_path.is_file():
            held_path.unlink()
    primary, updates = render_release_changes(entry)
    primary_en, updates_en = render_release_changes(entry, english=True)
    print("\n\n".join(filter(None, (f"{Path(args.changelog).name}: v{version}", primary, updates, primary_en, updates_en))))


def require_next_bridge_hold(args, entry):
    """For an explicit binary opt-out, check the prepared notes; package stages never edit the hold ledger."""
    if not getattr(args, "no_next_bridge", False):
        return
    repo = getattr(args, "repository", None)
    if not repo:
        raise ValueError("--no-next-bridge requires the release repository to verify the changelog hold")
    commit = git(repo, "rev-parse", "--verify", "HEAD^{commit}")
    fragment = NEXT_BRIDGE_FRAGMENT
    blob = fragment_blobs(repo, commit).get(fragment)
    if not blob:
        return
    held_path = Path(args.changelog).with_name(HELD_FILE)
    held = load(held_path) if held_path.is_file() else {}
    tag = entry["version"]
    prev = previous_release(repo, commit, tag.removeprefix("v"))
    pending = not prev or fragment not in fragment_blobs(repo, prev) or fragment in held.get(prev, {}).get("ModAVD", ())
    recorded = fragment in held.get(tag, {}).get("ModAVD", ())
    _, zh, en = checks.fragment_item(fragment, run("git", "-C", repo, "--no-optional-locks", "cat-file", "blob", blob))
    # The collector may append the fragment's PR reference. Check both languages, even if the ledger was edited alone.
    def says_it(section, text):
        return any(line == text or line.startswith((text + " (", text + " （"))
                   for items in entry.get(section, {}).values() for line in items)
    if (pending and not recorded) or says_it("changes", zh) or says_it("changes_en", en):
        raise ValueError(f"Next bridge opted out but {fragment} is not held in the prepared notes; "
                         "rerun collect-changelog.ps1 -NoNextBridge first")


def read_changelog(path, version, number):
    """Entries newest first, starting at the release being built; validated with the public checks. Each build is an
    emulator build number (up to 0.40 also the middle of the version, since then counted on its own); the release's
    own entry has the build being packaged."""
    entries = load(path)
    if not isinstance(entries, list):
        raise ValueError("changelog.json must be a list")
    seen = []
    for e in entries:
        if not isinstance(e, dict) or set(e) - {"changes_en", "component_updates", *checks.UPDATER_FIELDS} != {"version", "build", "min_automas", "changes"}:
            raise ValueError(f"changelog entry needs exactly version/build/min_automas/changes "
                             f"(optional changes_en/component_updates/min_updater/next_only): {e}")
        key = checks.version_key(e["version"])
        if not checks.is_build(e["build"]):
            raise ValueError(f"changelog build must be a positive integer (Pkg.BuildId mas-N) or \"0.N.0\": {e['version']}")
        if seen and key >= seen[-1]:
            raise ValueError("changelog.json must be sorted newest first without duplicates")
        seen.append(key)
        checks.check_min_automas(e["min_automas"])
        checks.check_updater_fields(e)
        checks.check_changes({e["version"]: e["changes"]})
        if "changes_en" in e:
            check_changes_en(e)
        if "component_updates" in e:
            component_note_indexes(e)
    versions = [e["version"] for e in entries]
    if "v" + version not in versions:
        raise ValueError(f"changelog.json has no entry for v{version}")
    current = entries[versions.index("v" + version)]
    if current["build"] != number:
        raise ValueError("changelog entry build differs from -Build")
    if type(number) is not int and (current["min_automas"] is None or
                                    automas_key(current["min_automas"]) < automas_key(FIRST_AUTOMAS_FOR_NEW_BUILD)):
        raise ValueError(f"v{version} has build {number} (Pkg.BuildId={number}), which AUTO-MAS before "
                         f"{FIRST_AUTOMAS_FOR_NEW_BUILD} refuses to start: min_automas must be at least "
                         f"{FIRST_AUTOMAS_FOR_NEW_BUILD} (collect-changelog.ps1 -MinAutoMas), not {current['min_automas']}")
    return entries[versions.index("v" + version):]


def check_changes_en(entry):
    """An entry's changes_en holds the English of its changes: the same categories under their CATEGORY_EN names, the
    same number of items in each, every item one non-empty line without '--'."""
    english = entry["changes_en"]
    want = {CATEGORY_EN[c]: len(items) for c, items in entry["changes"].items()}
    if not isinstance(english, dict) or {c: len(v) if isinstance(v, list) else -1 for c, v in english.items()} != want:
        raise ValueError(f"{entry['version']}: changes_en must have the English of every item of changes, by category "
                         f"{want}: {english!r}")
    for items in english.values():
        for item in items:
            if not isinstance(item, str) or not item.strip() or "\n" in item or "\r" in item or "--" in item:
                raise ValueError(f"{entry['version']}: English items must be non-empty single lines without '--': {item!r}")


def automas_key(value):
    """5.9.0-beta.1 -> (5, 9, 0, 1, 1) for ordering: alpha < beta < the release (the forms check_min_automas takes)."""
    checks.check_min_automas(value)
    m = re.fullmatch(r"([0-9]+)\.([0-9]+)\.([0-9]+)(?:-(alpha|beta)\.([0-9]+))?", value)
    stage = {"alpha": 0, "beta": 1, None: 2}[m[4]]
    return (int(m[1]), int(m[2]), int(m[3]), stage, int(m[5] or 0))


def read_sums(path):
    return parse_sums(Path(path).read_text(encoding="utf-8-sig"), path)


def parse_sums(text, where):
    result = {}
    for line in text.splitlines():
        m = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not m or m[2] in result:
            raise ValueError(f"Invalid/duplicate checksum line in {where}: {line}")
        safe_rel(m[2])
        result[m[2]] = m[1]
    if not result:
        raise ValueError("Empty checksums")
    return result


def baseline_sums(baseline):
    """Frozen per-source checksums also support the later sources.zip layout."""
    frozen = read_sums(HERE / "config/mas30.SHA256SUMS.txt")
    expected_sources = {n: h for n, h in frozen.items() if not n.endswith(".zip")}
    for name in ["SHA256SUMS-sources.txt", "SHA256SUMS-release-assets.txt"]:
        path = Path(baseline) / name
        if path.is_file():
            candidate = read_sums(path)
            if {n: h for n, h in candidate.items() if not n.endswith(".zip")} == expected_sources:
                for n, h in candidate.items():
                    if n.endswith(".zip") and frozen.get(n) != h:
                        raise ValueError("Unexpected main ZIP in source checksum inventory")
                return frozen
    raise ValueError("Baseline source checksum inventory differs from frozen mas30 reference")


def window_projects(path=None):
    """The project paths of the window program's slim manifest (manifests/window.xml)."""
    return {p.get("path") for p in ET.parse(path or WINDOW_MANIFEST).getroot().findall("project")}


def checkout_manifest(emu_src, window_manifest=None):
    """The mas30 template with every project's committed HEAD in `emu_src`, and the projects it does not have.

    A slim checkout (manifests/window.xml, tools/build/README.md) leaves out what only the classic engine itself
    needs: such a project is dropped from the manifest and returned as omitted, never given a revision it does not
    have. A project the window program needs (listed in manifests/window.xml) must be there; a project that is there
    must have its tracked changes committed."""
    manifest = ET.parse(MANIFEST_MAS30).getroot()
    needed = window_projects(window_manifest)
    omitted = []
    for proj in list(manifest.findall("project")):
        path = proj.get("path")
        repo = Path(emu_src) / safe_rel(path)
        if not repo.exists():
            if path in needed:
                raise RuntimeError(f"{path} is missing from {emu_src}: even a slim checkout needs it "
                                   "(manifests/window.xml lists it)")
            omitted.append(path)
            manifest.remove(proj)
            continue
        if changed(repo, untracked="no"):
            raise RuntimeError(f"Tracked source changes must be committed before building: {path}")
        proj.set("revision", git(repo, "rev-parse", "HEAD"))
    return manifest, sorted(omitted)


def snapshot_data(args):
    args.build = normalize_build(args.build)
    data = load(HERE / "config/mas30.json")
    if args.build == "mas30":
        raise ValueError("mas30 snapshot is frozen; choose a new build number")
    manifest, omitted = checkout_manifest(args.emu_src)
    if omitted:
        # The classic engine is only built and released from a full checkout: stop before an hour of building that
        # preflight would refuse anyway (ModAVD/ModAVD#667 review P3-4). A slim checkout builds the window program only.
        raise RuntimeError(f"{args.emu_src} is a slim checkout without {', '.join(omitted)}: the classic engine needs a full "
                           "checkout; for the window program use build-sdk.ps1 -WindowOnly（精简检出只能编窗口程序）")
    data["build"] = args.build
    data["manifest_xml"] = ET.tostring(manifest, encoding="unicode") + "\n"
    for series in data["series"]:
        series["head"] = git(Path(args.emu_src) / series["repo"], "rev-parse", "HEAD")
        series["dir"] = series["dir"].split("/")[0] + "/" + args.build
    # Release notes are written after the regression run, so they are read at release time, not frozen here.
    data.pop("changes", None)
    save(args.snapshot, data)
    print(f"Captured committed revisions for {len(manifest.findall('project'))} projects")


def window_snapshot_data(args):
    """build-sdk.ps1 -WindowOnly: the base SDK's snapshot (--base-snapshot, its build-info.json) unchanged, which still
    describes the classic engine the new SDK keeps, plus `window_build`: the version the window program is built for
    (--version), the slim checkout's manifest and a window/<name>/<version> patch group for each classic source
    repository whose HEAD moved on from the classic build (the new commits sit on top of it). With --fishtank the
    built fishtank.exe is recorded too; with --compare the result, fishtank aside, must equal that earlier capture
    (the sources did not change during the build). Writes --snapshot."""
    base = load(args.base_snapshot)
    if base.get("omitted"):
        raise ValueError(f"{args.base_snapshot}: the base SDK was built in a slim checkout; take a full classic SDK")
    base.pop("window_build", None)  # a window SDK as base: keep its classic engine, describe this window build
    version = args.version or ""
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", version):
        raise ValueError(f"--version must be the release X.Y.Z the window program is built for, not {version!r}")
    if checks.version_key("v" + version) <= checks.version_key("v" + build_number_text(base["build"])):
        raise ValueError(f"window version {version} must be newer than the classic build {base['build']}")
    manifest, omitted = checkout_manifest(args.emu_src)
    revisions = {p.get("path"): p.get("revision") for p in manifest.findall("project")}
    series = []
    for s in base["series"]:
        head = revisions[s["repo"]]
        if head == s["head"]:
            continue
        try:
            git(Path(args.emu_src) / safe_rel(s["repo"]), "merge-base", "--is-ancestor", s["head"], head)
        except RuntimeError:
            raise ValueError(f"{s['repo']}: HEAD {head[:12]} does not build on the classic {base['build']} head "
                             f"{s['head'][:12]}: a window-only build adds commits on top of the classic tree") from None
        name = s["dir"].split("/")[0]
        series.append({"repo": s["repo"], "upstream": s["upstream"], "base": s["base"], "head": head,
                       "dir": f"{WINDOW_PREFIX}{name}/{version}"})
    window = {"version": version, "manifest_xml": ET.tostring(manifest, encoding="unicode") + "\n", "series": series}
    if omitted:
        window["omitted"] = omitted
    if getattr(args, "compare", None):
        before = load(args.compare).get("window_build") or {}
        if {k: v for k, v in before.items() if k != "fishtank"} != window:
            raise ValueError("编译期间源码改变；拒绝标记 SDK / the sources changed during the build; refusing to mark the SDK")
    if getattr(args, "fishtank", None):
        exe = Path(args.fishtank)
        window["fishtank"] = {"file": WINDOW_PROGRAM, "size": exe.stat().st_size, "sha256": sha(exe)}
    save(args.snapshot, dict(base, window_build=window))
    print(f"Window {version} on classic {base['build']}: "
          + ("; ".join(f"{s['dir']} = {s['head'][:12]}" for s in series) or "no source change since the classic build")
          + (f"; {len(omitted)} projects not in this slim checkout" if omitted else ""))


def check_window_carried(repo):
    """Once a release shipped a window program built on its own (patches/BASE.md of the release checkout has the
    window program section), every later release must pack a window-only SDK too: the classic SDK it was built on
    still carries its own older fishtank.exe, and packing that would silently roll the window program back
    (ModAVD/ModAVD#667 review P2-1). Without a release checkout there is nothing to compare with."""
    if not repo:
        return
    base = Path(repo) / "patches/BASE.md"
    if base.is_file() and any(line.startswith(WINDOW_HEADING) for line in base.read_text(encoding="utf-8-sig").splitlines()):
        raise ValueError("patches/BASE.md 已经记了单独编的窗口程序，这个 SDK 却没有 window_build（不是 build-sdk.ps1 -WindowOnly 编的）："
                         "打进去的会是它自带的旧 fishtank.exe。用 -WindowOnly 编这一版的，或者用 -Sdk 指定已经发过的窗口 SDK / "
                         "BASE.md records a separately built window program but this SDK has no window_build: its own older "
                         "fishtank.exe would ship")


def build_number_text(build):
    """normalize_build as a version string: mas41 -> 0.41.0, 0.53.0 -> 0.53.0."""
    build = normalize_build(build)
    return f"0.{build[3:]}.0" if build.startswith("mas") else build


def window_rows(base_text):
    """The data rows of BASE.md's window program table, newest first ([] without one): [window version, directories...,
    fishtank.exe SHA-256]."""
    lines = base_text.replace("\r\n", "\n").split("\n")
    if not any(line.startswith(WINDOW_HEADING) for line in lines):
        return []
    start = next(i for i, line in enumerate(lines) if line.startswith(WINDOW_HEADING))
    head, end = base_table(lines[start:], "| 窗口版本 |")
    return [[c.strip("`") for c in base_cells(line)] for line in lines[start + head + 2:start + end]]


def check_window_build(data, sdk, version, repo=None):
    """preflight for an SDK from build-sdk.ps1 -WindowOnly: the snapshot's window_build matches the SDK's
    fishtank.exe, names this or an earlier release, and its window/ groups sit on the classic series' bases with
    heads from its own manifest. A window build for an earlier release is a reuse: its fishtank.exe must then be the
    one the newest released window build shipped (the first row of BASE.md's window table in the release checkout
    `repo`), or picking an older -w SDK with -Sdk would roll the window program back (ModAVD/ModAVD#667 review)."""
    window = data["window_build"]
    if checks.version_key("v" + window["version"]) > checks.version_key("v" + version):
        raise ValueError(f"window program built for {window['version']}, newer than this package's {version}")
    revisions = {p.get("path"): p.get("revision") for p in ET.fromstring(window["manifest_xml"]).findall("project")}
    classic = {s["repo"]: s for s in data["series"]}
    for s in window["series"]:
        c = classic.get(s["repo"])
        name = c["dir"].split("/")[0] if c else None
        if (not c or s["dir"] != f"{WINDOW_PREFIX}{name}/{window['version']}" or s["base"] != c["base"]
                or s["upstream"] != c["upstream"] or not re.fullmatch(r"[0-9a-f]{40}", s["head"])
                or revisions.get(s["repo"]) != s["head"]):
            raise ValueError(f"window patch group {s.get('dir')!r} disagrees with the classic series or its manifest")
    record = window.get("fishtank")
    exe = Path(sdk) / "emulator" / WINDOW_PROGRAM
    if not record or not exe.is_file() or sha(exe) != record["sha256"]:
        raise ValueError(f"{exe} is not the fishtank.exe the window build recorded (build-sdk.ps1 -WindowOnly)")
    base = Path(repo) / "patches/BASE.md" if repo else None
    if window["version"] != version and base and base.is_file():
        rows = window_rows(base.read_text(encoding="utf-8-sig"))
        if rows and rows[0][-1] != record["sha256"]:
            raise ValueError(f"这一版沿用为 {window['version']} 编的窗口程序（fishtank.exe {record['sha256'][:12]}），但最近发出去的窗口程序是 "
                             f"{rows[0][0]} 编的（{rows[0][-1][:12]}）：会把窗口程序退回旧版。用 build-sdk.ps1 -WindowOnly -Version {version} "
                             f"编这一版的，或者用 -Sdk 指到 {rows[0][0]} 那一份 / this release reuses the window program built for "
                             f"{window['version']}, but the newest released one was built for {rows[0][0]}: that would roll it back")


def checked_sources(args):
    # Check the frozen table belongs to this bundle before downloading; manager has its own version.
    pins.component_resolution(args, public_version(args))
    return public_sources(args)


def preflight(args):
    disk_budget(args.output, args.min_free_gb)
    no_links(args.output)
    next_only = getattr(args, "next_only", False)
    version = public_version(args)
    number = build_number(args.build)
    entries = read_changelog(args.changelog, version, number)
    if next_only:
        data = next_only_release_metadata(args, entries[0], version)
        next_only_source_registration(args, version)
        copy_next_shared(args)
        window_input = args.window_archive, args.window_manifest
    else:
        data = load(args.snapshot)
        require_dual_engine_policy(entries[0], data)
        if data["build"] != args.build:
            raise ValueError("Snapshot build does not match -Build")
        manifest = ET.fromstring(data.get("manifest_xml") or MANIFEST_MAS30.read_text(encoding="utf-8"))
        revisions = {p.get("path"): p.get("revision") for p in manifest.findall("project")}
        if {s["repo"] for s in data["series"]} != {"external/qemu", "hardware/google/gfxstream", "external/crashpad"}:
            raise ValueError("Expected exactly three patched source repositories")
        for s in data["series"]:
            safe_rel(s["dir"])
            if not re.fullmatch(r"[0-9a-f]{40}", s["base"]) or not re.fullmatch(r"[0-9a-f]{40}", s["head"]) or revisions.get(s["repo"]) != s["head"]:
                raise ValueError("Patch series and manifest revisions disagree")
        if data.get("omitted"):
            raise ValueError("The classic engine of this SDK was built in a slim checkout (without "
                             + ", ".join(data["omitted"]) + "); release a classic SDK from a full checkout, or a window-only "
                             "SDK (build-sdk.ps1 -WindowOnly) on top of one")
        check_sdk_build_id(args.sdk, number)
        window_input = standalone_window_args(args, data)
        if window_input:
            verified_window_registration(args.baseline, window_input, version, getattr(args, "window_source", None),
                                         output=args.output, published=getattr(args, "window_reuse_package", None),
                                         require_rebuilt=getattr(args, "require_rebuilt_engine", False))
        elif data.get("window_build"):
            check_window_build(data, args.sdk, version, getattr(args, "repository", None))
        else:
            check_window_carried(getattr(args, "repository", None))
    # The optional new engine is checked here too, before the long steps: its ZIP against the build
    # manifest, and the marker inside against this release's version.
    next_engine, next_engine_manifest = getattr(args, "next_engine", None), getattr(args, "next_engine_manifest", None)
    if bool(next_engine) != bool(next_engine_manifest):
        raise ValueError("--next-engine and --next-engine-manifest go together")
    engine_info = None
    if next_engine:
        repo = getattr(args, "repository", None)
        engine_info = next_engine_info(next_engine, next_engine_manifest, version,
                                       Path(repo) / "patches/series.json" if repo else None, repository=repo,
                                       require_rebuilt=getattr(args, "require_rebuilt_engine", False))
        if getattr(args, "verify_next_source_offer", False):
            _, lock = next_source_inputs(args.baseline, engine_info,
                                         shared_glib_zip=shared_glib_zip(args, getattr(args, "next_only", False)))
            next_source_support().check_firmware_zip(next_engine, lock)
            next_source_support().check_prebuilt_programs_zip(next_engine, lock)
    # Once a release shipped the new engine every later one must carry it, or the incremental update deletes it.
    check_next_engine_carried(getattr(args, "repository", None), version, bool(next_engine))
    upstream = engine_info["version"] if next_only else sdk_upstream(args.sdk)
    # reads and checks changelog.json, and the release notes' length limits (step 7 checks them again)
    budget = describe_budget(*notes_budget(version, number, upstream, args.changelog))
    baseline = Path(args.baseline)
    sums = baseline_sums(baseline)
    for name, expected in sums.items():
        if name.endswith(".zip"):
            continue
        src = baseline / "source" / name
        if sha(src) != expected:
            raise ValueError(f"Baseline asset hash differs: {name}")
    for name in ["LICENSES/NOTICE.txt", "LICENSES/NOTICE.csv"]:
        if not (Path(args.package) / name).is_file():
            raise FileNotFoundError(name)
    check_agpl(args.package)
    check_lgpl(args.package)
    check_gpl(args.package)
    # LICENSE comes from the recorded package commit. NOTICE belongs to the tool checkout.
    if changed(REPO, OWN_SOURCES_ROOT["NOTICE"]):
        raise ValueError("Uncommitted changes under " + OWN_SOURCES_ROOT["NOTICE"] + "; commit first")
    own = checked_sources(args)
    if next_only or window_input:
        require_window_manager(own)
    notice = package_licenses(args.package, own.get("launcher"), own)["NOTICE.txt"].decode("utf-8-sig")
    if profile := own.get("kernelsu_next"):
        for record in profile["files"].values():
            ksu_input(args, record)
    check_component_notice_preflight(notice, own)
    require_next_bridge_hold(args, entries[0])
    aosp = aosp_comparisons(args, data["series"], entries)
    enforce_package_version(args, version, number, entries, engine_info, aosp)
    extra_texts = ", LGPL-3.0 / GPL-3.0 full texts"
    print(f"Preflight OK: v{version} ({pkg_build_id(number)}, Emulator {upstream}), changes, changelog, release notes ({budget}), snapshot, baseline hashes, "
          f"AGPL-3.0 full text{extra_texts}, "
          "resolved components, disk budget, output path; "
          f"{describe_sources(own)}")


def tagged(repo, tag):
    """The commit of `tag` in a checkout of a public repository."""
    try:
        return git(repo, "rev-parse", "--verify", "--quiet", tag + "^{commit}")
    except RuntimeError:
        raise ValueError(f"{repo} has no tag {tag}; fetch the tags first (git -C {repo} fetch upstream --tags)") from None


def go_toolchain(gomod):
    """The toolchain line of a go.mod (go1.26.5): the only Go build.ps1 builds with, so the one the NOTICE names."""
    m = re.search(r"^toolchain\s+(go\S+)\s*$", gomod, re.M)
    if not m:
        raise ValueError("go.mod has no toolchain line")
    return m[1]


def community_release(key, zip_path, tag):
    """The release ZIP of a community interface (`key` in pins.COMMUNITY): safe to unpack, with every file its entry names
    and the AGPL-3.0 full text as LICENSE. Whether it works is not checked. Records where each file goes in the full
    package and its SHA-256, never private input paths."""
    ui, path = pins.COMMUNITY[key], Path(zip_path)
    if path.name != pins.required_names(key, tag)[0]:
        raise ValueError(f"{pins.REPOSITORIES[key]} {tag}: expected {pins.required_names(key, tag)[0]}, got {path.name}")
    with zipfile.ZipFile(path) as z:
        if sum(i.file_size for i in z.infolist()) > 512 << 20:
            raise ValueError(f"oversize {path.name}")
        seen, members = set(), {}
        for i in z.infolist():
            name = safe_rel(i.orig_filename).removesuffix("/")
            # Windows aliases, device names, alternate streams and file/directory collisions are not safe to copy.
            if (name.lower() in seen or (i.external_attr >> 16) & 0o170000 == 0o120000 or any(
                    not re.fullmatch(r"[a-zA-Z0-9_.+@()-]+", p) or p.endswith(".") or
                    re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)", p.split(".")[0]) for p in name.split("/"))):
                raise ValueError(f"{path.name}: unsafe or duplicate member {name}")
            seen.add(name.lower())
            if not i.is_dir():
                with z.open(i) as f:
                    members[name] = hashlib.file_digest(f, "sha256").hexdigest()
        if missing := {*ui["files"].values(), "LICENSE"} - members.keys():
            raise ValueError(f"{path.name} lacks {', '.join(sorted(missing))}")
        license_text = z.read("LICENSE")
        try:
            z.read("NOTICE").decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError(f"{path.name}: NOTICE is not UTF-8 text") from None
    if hashlib.sha256(license_text.replace(b"\r\n", b"\n")).hexdigest() != AGPL_SHA256:
        raise ValueError(f"{path.name}: LICENSE is not the AGPL-3.0 full text; its NOTICE entry here says AGPL-3.0-or-later")
    files = {rel: members[built] for rel, built in ui["files"].items()}
    if ui["tree"]:
        tree = {n: h for n, h in members.items() if n.startswith(ui["tree"])}
        if not tree:
            raise ValueError(f"{path.name} lacks {ui['tree']}")
        files.update(tree)
    folded = {n.lower() for n in files}
    if any(p.as_posix().lower() in folded for n in files for p in Path(n).parents):
        raise ValueError(f"{path.name}: file/directory collision")
    return {"repo": f"ModAVD/{pins.REPOSITORIES[key]}", "tag": tag, "zip": path.name, "zip_sha256": sha(path),
            "files": dict(sorted(files.items()))}


def community_misfit(root, key, pin):
    """Why this release of a community interface cannot go into the full package, or "". Downloads it below `root`; when that fails
    it raises, and nothing is said about the package."""
    repo, tag = pin["repo"], pin["tag"]
    name = pins.required_names(key, tag)[0]
    if name not in pins.published_assets(repo, tag):
        return f"no {name}"
    path = pins.ensure_assets(root, key, pin)[name]
    try:
        community_release(key, path, tag)
    except (ValueError, zipfile.BadZipFile) as exc:
        return str(exc)
    return ""


def community_parts(own):
    """(key in pins.COMMUNITY, what community_release recorded) of each community interface of this release."""
    return [(key, own[ui["own"]]) for key, ui in pins.COMMUNITY.items() if own.get(ui["own"])]


def community_notice(own):
    """COMMUNITY_NOTICE of the full package: config/notice-community-*.txt of each interface, naming its tag and files."""
    text = ""
    for key, part in community_parts(own):
        names = ["(package root) " + n for n in part["files"] if not n.startswith("LICENSES/")]
        block = (HERE / f"config/notice-{key.replace('_', '-')}.txt").read_text(encoding="utf-8")
        block = block.replace("{{TAG}}", part["tag"]).replace("{{FILES}}", "\n".join(names))
        if "{{" in block or not set(names) <= set(block.splitlines()):
            raise ValueError(f"{COMMUNITY_NOTICE} does not name every file of {part['repo']}")
        text += block.rstrip("\n") + "\n\n"
    return text


def in_full_package_only(rel):
    """Whether `rel` is one of the few paths the full package may have on top of the standard one."""
    rel = rel.lower()
    return rel == COMMUNITY_NOTICE.lower() or any(
        rel in {n.lower() for n in ui["files"]} or ui["tree"] and rel.startswith(ui["tree"].lower()) for ui in pins.COMMUNITY.values())


def stage_community(own, assets, dest):
    """What the full package has on top of the standard one, and nothing else, into `dest`. Checked again against the
    release that public_sources recorded."""
    for key, part in community_parts(own):
        archive = next(iter(assets[key].values()))
        if sha(archive) != part["zip_sha256"]:
            raise ValueError(f"{Path(archive).name} changed since it was checked")
        with zipfile.ZipFile(archive) as z:
            for rel, digest in part["files"].items():
                data = z.read(pins.COMMUNITY[key]["files"].get(rel, rel))
                if hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError(f"{rel} in {Path(archive).name} changed since it was checked")
                target = dest / safe_rel(rel)
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as out:
                    out.write(data)
    (dest / COMMUNITY_NOTICE).write_bytes(community_notice(own).encode("utf-8"))


def community_sources_text(own):
    """SOURCES.txt: where each community interface comes from."""
    text = ""
    for key, part in community_parts(own):
        ui = pins.COMMUNITY[key]
        files = [n for n in ui["files"] if not n.startswith("LICENSES/")] + ([ui["tree"]] if ui["tree"] else [])
        text += (f"\n社区版管理器，只在 full 包里 / Community manager (unofficial), only in the -full package: {', '.join(files)}\n"
                 f"  {part['repo']} {part['tag']} (AGPL-3.0-or-later); source: https://github.com/{part['repo']}/tree/{part['tag']}\n"
                 f"  {part['zip']} SHA-256 {part['zip_sha256']}; its command line is not packaged.\n")
    return text


def ksu_attachment(url, name, version, kmi, target, *, profile, legacy_custom_tag=None):
    source = KERNELSU_DOWNLOAD_RE.fullmatch(url)
    if not source:
        raise ValueError(f"{profile}: invalid DownloadURL for {name}")
    repo, tag, asset = source.groups()
    upstream_tag = "v" + version
    mirror_tag = "upstream-" + upstream_tag
    custom_asset = f"{target}_kernelsu-{upstream_tag}_kernelsu.ko"
    if ((repo, tag) == ("tiann/KernelSU", upstream_tag) or
            (repo, tag) == (KERNELSU_REPO, mirror_tag)):
        if name == "manager.apk":
            valid = re.fullmatch(rf"KernelSU_{re.escape(upstream_tag)}_[0-9]+-release\.apk", asset)
        else:
            valid = asset == {"ksuinit": "ksuinit-x86_64", "ksud": "ksud-x86_64-linux-android",
                              "kernelsu.ko": f"lkm-x86_64-{kmi}_kernelsu.ko"}[name]
    elif repo == KERNELSU_REPO and (COMPONENT_VERSION_RE.fullmatch(tag[1:]) or tag == legacy_custom_tag):
        valid = name == "kernelsu.ko" and asset == custom_asset
    else:
        raise ValueError(f"{profile}: unapproved KernelSU release tag/source for {name}: {repo} {tag}")
    if not valid:
        raise ValueError(f"{profile}: wrong KernelSU attachment for {name}: {asset}")
    return dict(name=name, url=url, repo=repo, tag=tag, asset=asset)


def custom_ksu_module(record):
    return record["repo"] == KERNELSU_REPO and not record["tag"].startswith("upstream-")


def ksu_cache_pin(record):
    tag = record["tag"] if record["repo"] == KERNELSU_REPO else "upstream-" + record["tag"]
    return {"repo": KERNELSU_REPO, "tag": tag}


def parse_classic_ksu(text):
    """Read the Android 14 LKM pin; the classic SDK embeds no other files from this profile."""
    url, size, digest, version = (re.findall(p, text) for p in (KERNELSU_URL_RE, KERNELSU_SIZE_RE, KERNELSU_SHA_RE,
                                                               KERNELSU_CLASSIC_VERSION_RE))
    if not all(len(field) == 1 for field in (url, size, digest, version)):
        raise ValueError(f"{KERNELSU_PROFILE_FILE}: expected exactly one WindowsX64API34Profile LKM pin "
                         "(ComponentVersion / OfficialLKMDownloadURL / OfficialLKMSize / OfficialLKMSHA256)")
    version, = version
    record = ksu_attachment(url[0], "kernelsu.ko", version, KERNELSU_CLASSIC_KMI, KERNELSU_CLASSIC_TARGET,
                            profile="WindowsX64API34Profile", legacy_custom_tag=f"v{version}-a14-6.1")
    return dict(record, version=version, size=int(size[0]), sha256=digest[0])


def classic_ksu_profile(manager_repo, manager_commit):
    """Return the Classic LKM record for the selected Manager tag, or None before KernelSU."""
    try:
        text = git(manager_repo, "show", f"{manager_commit}:{KERNELSU_PROFILE_FILE}")
    except RuntimeError:
        return None
    return parse_classic_ksu(text)


NEXT_KSU_TARGET = "a17-api37-6.12"
NEXT_KSU_REQUIRED = {"ksuinit", "ksud", "kernelsu.ko"}
NEXT_KSU_NAMES = NEXT_KSU_REQUIRED | {"manager.apk"}
NEXT_KSU_PROFILE = "WindowsX64API37Profile"
# Read only the manager's literal profile. Match the entire initializer and each entry, so a change
# to Go expressions or the file list requires review. The captured spans also delimit freeze edits.
NEXT_KSU_HEADER = re.compile(
    r'(?m)^var\s+WindowsX64API37Profile\s*=\s*Profile\s*\{\s*'
    r'Version:\s*"([0-9]+\.[0-9]+\.[0-9]+)",\s*KMI:\s*"(android[0-9]+-[0-9]+\.[0-9]+)",\s*'
    r'Files:\s*\[\]File\s*\{\s*')
NEXT_KSU_ENTRY = re.compile(
    r'\{\s*Name:\s*"(?P<name>[^"]+)",\s*(?:(?P<role>IsLKM|IsManager):\s*true,\s*)?'
    r'Size:\s*(?P<size>[1-9][0-9]*),\s*SHA256:\s*"(?P<sha256>[0-9a-f]{64})",\s*'
    r'DownloadURL:\s*(?P<url>(?:nextURL\s*\+\s*)?"[^"\r\n]+")\s*,?\s*\}\s*,?\s*')


def parse_next_ksu(text):
    """Return the snapshot record and the match for the module entry, never executing manager code."""
    headers = list(NEXT_KSU_HEADER.finditer(text))
    if len(headers) != 1:
        raise ValueError(f"{KERNELSU_PROFILE_FILE}: expected one literal {NEXT_KSU_PROFILE}")
    header, = headers
    version, kmi = header.groups()
    pos = header.end()
    files = {}
    module = None
    prefixes = re.findall(r'(?m)^const\s+nextURL\s*=\s*"([^"\r\n]+)"[ \t]*\r?$', text)
    while entry := NEXT_KSU_ENTRY.match(text, pos):
        pos = entry.end()
        name, role, size, digest, expr = entry.groups()
        if role != {"kernelsu.ko": "IsLKM", "manager.apk": "IsManager"}.get(name):
            raise ValueError(f"{NEXT_KSU_PROFILE}: incorrect role for {name}")
        if name not in NEXT_KSU_NAMES or name in files:
            raise ValueError(f"{NEXT_KSU_PROFILE}: unexpected or repeated file {name}")
        url = expr.split('"')[1]
        if expr.startswith("nextURL"):
            if len(prefixes) != 1:
                raise ValueError(f"{NEXT_KSU_PROFILE}: {name} needs exactly one nextURL")
            url = prefixes[0] + url
        record = ksu_attachment(url, name, version, kmi, NEXT_KSU_TARGET, profile=NEXT_KSU_PROFILE)
        files[name] = dict(record, size=int(size), sha256=digest)
        if name == "kernelsu.ko":
            module = entry
    if missing := NEXT_KSU_REQUIRED - files.keys():
        raise ValueError(f"{NEXT_KSU_PROFILE}: missing or invalid {', '.join(sorted(missing))}")
    if not re.match(r"\}\s*,?\s*\}[ \t]*(?:\r?\n|$)", text[pos:]):
        raise ValueError(f"{NEXT_KSU_PROFILE}: unexpected fields or files")
    return dict(version=version, kmi=kmi, directory=f"sdk/emulator/{ENGINE_NEXT}/kernelsu/{version}/{kmi}", files=files), module


def next_ksu_profile(repo, commit, *, optional=False):
    text = git(repo, "show", f"{commit}:{KERNELSU_PROFILE_FILE}")
    if optional and not re.search(r"(?m)^var\s+WindowsX64API37Profile\b", text):
        return None
    return parse_next_ksu(text)[0]


def next_ksu_pin(profile):
    if profile:
        ko = profile["files"]["kernelsu.ko"]
        if custom_ksu_module(ko):
            return ko["tag"], ko["asset"], ko["size"], ko["sha256"]


def kernelsu_target_pin(repo, commit, file, profile=None):
    """(lkm_size, lkm_sha256) that targets.json at `commit` pins for the module named `file`; None when no target names it
    or its pin is still null (not verified on a device)."""
    try:
        targets = json.loads(git(repo, "show", f"{commit}:targets.json"))["targets"]
    except (RuntimeError, ValueError, KeyError, TypeError):
        raise ValueError(f"{repo}: no readable targets.json at {commit[:12]}") from None
    for t in targets:
        asset = f"{t.get('id')}_kernelsu-{t.get('ksu_version')}_kernelsu.ko"
        if profile and t.get("id") != NEXT_KSU_TARGET:
            continue
        if not profile and asset != file:
            continue
        if t.get("lkm_size") is None or t.get("lkm_sha256") is None:
            return None
        if profile:
            if asset != file or t.get("kmi", profile["kmi"]) != profile["kmi"]:
                raise ValueError(f"{NEXT_KSU_TARGET}: targets.json version or KMI differs from {NEXT_KSU_PROFILE}")
            if type(t["lkm_size"]) is not int or t["lkm_size"] <= 0 or not re.fullmatch(r"[a-f0-9]{64}", str(t["lkm_sha256"])):
                raise ValueError(f"{NEXT_KSU_TARGET}: invalid kernelsu.ko size or SHA-256 in targets.json")
        return int(t["lkm_size"]), t["lkm_sha256"]
    return None


def checked_ksu_release(manager, repo, pin, profile=None):
    tag, file, size, digest = pin
    if not repo:
        raise ValueError(f"ModAVDManager {manager['tag']} pins the KernelSU module of {KERNELSU_REPO} {tag}, but no "
                         "checkout of that repository was prepared for it")
    commit = git(repo, "rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}")
    is_tagged = True
    # the old tags (v3.3.1-a14-6.1) were made by hand before targets.json pinned the release build; v0.N.P ones by its
    # release workflow, which checks the build against targets.json at the tag
    if COMPONENT_VERSION_RE.fullmatch(tag[1:]) and kernelsu_target_pin(repo, commit, file, profile) != (size, digest):
        raise ValueError(f"{repo}: targets.json at {tag} ({commit[:12]}) does not pin "
                         f"{file} as the manager does ({size} bytes, {digest}): pin the same module on both sides")
    return {"repo": str(Path(repo).resolve()), "version": tag[1:], "tag": tag, "commit": commit, "tagged": is_tagged,
            "file": file, "size": size, "sha256": digest}


def latest_release(tags):
    """The newest tag in the mapping returned by release_tags, or None."""
    return max(tags, key=lambda t: tags[t][0], default=None)


def emulator_version_problem(version, number, entries, minor_reason="", engine_version=None, major_reason=""):
    """Check against the previous changelog entry. Explicit reasons request the exact next major or minor. A rebuilt
    emulator advances the minor version: the classic one (another build number) or, from 0.54, the new engine
    (`engine_version`, its marker, newer than the previous release). Otherwise only the patch version moves."""
    major = major_reason.strip()
    if major and minor_reason.strip():
        return "不能同时给 -MajorReason 和 -MinorReason"
    if len(entries) < 2:
        return "-MajorReason 需要上一版来核对主版本进位" if major else ""
    prev = entries[1]
    pv, now = checks.version_key(prev["version"]), checks.version_key("v" + version)
    if major:
        expected = (pv[0] + 1, 0, 0)
        if now != expected:
            return f"给了 -MajorReason，版本号必须从 {prev['version']} 进到 v{expected[0]}.0.0：v{version} 不对"
        return ""
    if now[0] != pv[0]:
        return f"从 {prev['version']} 改主版本号须给 -MajorReason，只允许主版本加一、次版本和修订号归零：v{version} 不对"
    engine = engine_rebuilt_since(engine_version, prev["version"])
    if minor_reason.strip():
        if now != (pv[0], pv[1] + 1, 0):
            return (f"给了 -MinorReason，版本号要从 {prev['version']} 进到 v{pv[0]}.{pv[1] + 1}.0：v{version} 不对")
    elif number != prev["build"]:
        if now[:2] <= pv[:2] or now[2] != 0:
            return (f"模拟器重编了（构建 {number}，上一版 {prev['version']} 是 {prev['build']}），版本号要进第二位、第三位归零："
                    f"v{version} 不对")
    elif engine:
        if now[:2] <= pv[:2] or now[2] != 0:
            return (f"新引擎重编了（成品按 {engine_version} 编，上一版是 {prev['version']}），版本号要进第二位、第三位归零："
                    f"v{version} 不对")
    elif now[:2] != pv[:2] or now[2] <= pv[2]:
        return (f"模拟器没重编（经典构建和上一版 {prev['version']} 一样是 {number}，新引擎也没重编），版本号只动第三位："
                f"v{version} 不对")
    return ""


# Classic source repositories in the component table.
AOSP_REPOS = ("external/qemu", "hardware/google/gfxstream", "external/crashpad")


def aosp_comparisons(args, series, entries):
    """Use the verified SDK snapshot, not mutable checkout branches, for a rebuilt emulator.
    For a repack, keep the advisory about changes on the parked branches. Compare against
    the previous *build* manifest: series.json has many groups per repository, including
    older releases and possibly a prior export of the very build we are checking."""
    parks, emu_src = getattr(args, "aosp_park", None) or [], getattr(args, "emu_src", None)
    if not parks or not emu_src or len(entries) < 2:
        return []
    repo = release_repository(args.repository, getattr(args, "protect", None))
    previous = entries[1]["build"]
    build = f"mas{previous}" if type(previous) is int else previous
    manifest = Path(repo) / "manifests" / f"manifest-{build}.xml"
    try:
        published = {p.get("path"): p.get("revision") for p in ET.parse(manifest).findall("project")}
    except (OSError, ET.ParseError):
        published = {}  # A missing baseline must not invent a commit count or block a release.
    built = {s["repo"]: s["head"] for s in series} if previous != entries[0]["build"] else {}
    out = []
    for item in parks:
        name, _, branch = item.partition("=")
        if name not in AOSP_REPOS or not branch:
            raise ValueError(f"--aosp-park takes <repo>=<branch> for one of {', '.join(AOSP_REPOS)}: {item!r}")
        out.append({"repo": name, "path": str(Path(emu_src) / safe_rel(name)), "branch": branch,
                    "head": built[name] if built else None, "since": published.get(name)})
    return out


def subject_lines(subjects, indent="      ", most=10):
    return [indent + s for s in subjects[:most]] + ([f"{indent}……还有 {len(subjects) - most} 个"] if len(subjects) > most else [])


# ---------------------------------------------------------------- chain-components (ModAVD#341)
# Each component the package ships: the GitHub repository and the file its version is written in.
# ModAVDKernelSU writes none: its tag goes on main, and the manager's profile pins the module.


# Scripts each component repository carries as a byte-for-byte copy of ModAVD main's (its CI "Shared scripts are
# ModAVD's" job fails otherwise; 0.44.1 hit it three times on the release branches, ModAVD#354).
SHARED_SCRIPTS = ("scripts/privacy.py",)


def verify_windows_manager(archive, tag):
    """Validate all inner file digests for independent ZIPs before copying executables."""
    if not pins.independent_manager(tag):
        return
    files = {"ModAVD.exe", "tools/modavd.exe", "LICENSE", "NOTICE", "LICENSES/Go-LICENSE.txt"}
    manifest = "modavd-manager.json"
    members = archive.infolist()
    if len(members) != len(files) + 1 or {m.filename for m in members} != files | {manifest}:
        raise ValueError("Unexpected, missing or duplicate file in Windows manager ZIP")
    if archive.getinfo(manifest).file_size > 8192:
        raise ValueError("Manager manifest is too large")
    def unique(items):
        if len(dict(items)) != len(items):
            raise ValueError("Duplicate manager manifest field")
        return dict(items)
    obj = json.loads(archive.read(manifest), object_pairs_hook=unique)
    if (not isinstance(obj, dict) or set(obj) != {"version", "files"} or obj["version"] != tag[1:] or
            not isinstance(obj["files"], dict) or obj["files"].keys() != files):
        raise ValueError(f"Windows manager manifest does not describe {tag} and its exact files")
    for name in sorted(files):
        with archive.open(name) as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != obj["files"][name]:
                raise ValueError(f"Windows manager manifest digest differs for {name}")


def public_sources(args):
    records, assets, sources = component_inputs(args)
    own = {}
    keys = ["manager", "ime", "extras", "launcher", "bridge", "kernelsu"]
    if getattr(args, "next_engine", None):
        keys.append("digitalis")
    for key in keys:
        pin = records[key]
        path, commit = sources[key]
        own[key] = {"repo": str(path), "release_repo": pin["repo"], "commit": commit,
                    "tag": pin["tag"], "tagged": True, "version": pin["tag"].removeprefix("v")}
    manager = own["manager"]
    if "digitalis" in own:
        own["digitalis"].update(inspect_digitalis(assets["digitalis"], records["digitalis"], sources["manager"]))
    manager["go"] = go_toolchain(git(manager["repo"], "show", f"{manager['commit']}:go.mod"))
    with zipfile.ZipFile(next(iter(assets["manager"].values()))) as archive:
        verify_windows_manager(archive, manager["tag"])
        for name in MODAVD_FILES:
            matches = [info for info in archive.infolist() if info.filename.casefold() == name.casefold()]
            if len(matches) != 1 or matches[0].filename != name or matches[0].file_size <= 0:
                raise ValueError(f"Manager release must contain one non-empty {name}")
    filename, path = next(iter(assets["launcher"].items()))
    launcher = own["launcher"]
    launcher.update(filename=filename, version_code=pins.launcher_apk_code(launcher["version"], filename),
                    size=path.stat().st_size, sha256=sha(path))
    validate_tagged_apk(launcher, path, launcher["version_code"])
    ime = own["ime"]
    ime["version_code"] = pins.apk_code(ime["version"])
    validate_tagged_apk(ime, assets["ime"]["modavd-ime.apk"], ime["version_code"])
    own["extras"]["files"] = {rel: sha(assets["extras"][name]) for name, rel in pins.DIRECT["extras"].items()}

    installer_pin = records["installerx"]
    apk = next(path for name, path in assets["installerx"].items() if pins.INSTALLER_ASSET.fullmatch(name))
    version = installer_pin["tag"].removeprefix("v")
    source = next(path for name, path in assets["installerx"].items() if pins.INSTALLER_SOURCE.fullmatch(name))
    if apk.name != f"InstallerX-Revived-online-{version}.apk":
        raise ValueError(f"{installer_pin['repo']}: InstallerX APK name does not match the pinned tag")
    own["installer"] = dict(repo=installer_pin["repo"], url=f"https://github.com/{installer_pin['repo']}",
                            tag=installer_pin["tag"], version=version, asset=apk.name,
                            version_code=pins.apk_manifest_version_code(apk),
                            archive=source.name, archive_path=str(source))
    for key, ui in pins.COMMUNITY.items():
        if key in records:
            source, commit = sources[key]
            own[ui["own"]] = {**community_release(key, next(iter(assets[key].values())), records[key]["tag"]),
                              "source_checkout": str(source), "source_commit": commit}
    if getattr(args, "next_engine", None):
        profile = next_ksu_profile(manager["repo"], manager["commit"])
        own["kernelsu_next"] = profile
        if module := next_ksu_pin(profile):
            path, commit = sources["kernelsu_next_module"]
            own["kernelsu_next_module"] = checked_ksu_release(manager, path, module, profile)
    elif getattr(args, "kernelsu_next_dir", None):
        raise ValueError("--kernelsu-next-dir requires --next-engine")
    if classic := classic_ksu_profile(manager["repo"], manager["commit"]):
        path, commit = sources["kernelsu_classic"]
        # The profile remains the runtime pin, independently of the packaging table's current KernelSU tag.
        if custom_ksu_module(classic):
            pin = tuple(classic[key] for key in ("tag", "asset", "size", "sha256"))
            own["kernelsu_classic"] = checked_ksu_release(manager, path, pin)
        else:
            own["kernelsu_classic"] = {"repo": str(path), "version": classic["version"],
                                      "tag": ksu_cache_pin(classic)["tag"], "commit": commit, "tagged": True,
                                      "file": classic["asset"], "size": classic["size"], "sha256": classic["sha256"]}

    repo = release_repository(args.repository, getattr(args, "protect", None))
    if changed(repo, "package"):
        raise ValueError(f"{repo}: uncommitted changes under package/; the package takes it from HEAD")
    commit = git(repo, "rev-parse", "HEAD")
    for rel in ("package/" + n for n in PACKAGE_TOOLS):
        git(repo, "cat-file", "-e", f"{commit}:{rel}")
    own["modavd"] = {"repo": str(repo), "commit": commit}
    if getattr(args, "next_engine", None) and not getattr(args, "no_next_bridge", False):
        own["bridge_next"] = {
            Path(rel).name: {"size": assets["bridge"][name].stat().st_size, "sha256": sha(assets["bridge"][name])}
            for name, rel in pins.DIRECT["bridge"].items() if rel.startswith(NEXT_BRIDGE_DIR + "/")
        }
    return own


def validate_tagged_apk(record, apk, version_code):
    # The tagged source manifest may intentionally retain a development version.
    version_name, actual_code = pins.apk_manifest_version(apk)
    if version_name != record["version"] or actual_code != version_code:
        raise ValueError(f"{record['release_repo']} {record['tag']}: APK version metadata differs from the tag "
                         f"or expected version code (got {version_name!r}/{actual_code}, "
                         f"expected {record['version']!r}/{version_code})")


def selected_digitalis_digest(manager):
    repo, commit = manager
    if not git(repo, "ls-tree", commit, "--", digitalis.MANAGER_SOURCE):
        return None
    return digitalis.manager_digest(git(repo, "show", f"{commit}:{digitalis.MANAGER_SOURCE}"))


def inspect_digitalis(files, pin, manager):
    name, sums = pins.required_names("digitalis", pin["tag"])
    expected = pins.digitalis_outer_sum(files[sums], name)
    with digitalis.checked_zip(files[name], expected) as archive:
        return {"zip_sha256": expected, **digitalis.inspect(archive, selected_digitalis_digest(manager))}


def component_inputs(args):
    if getattr(args, "_component_inputs", None) is not None:
        return args._component_inputs
    root, offline = pins.input_root(args)
    records = pins.component_resolution(args, getattr(args, "version", None))["components"]
    assets, sources = {}, {}
    need_digitalis = bool(getattr(args, "next_engine", None) or getattr(args, "_fetch_all_components", False))
    for name in records:
        if name == "digitalis" and not need_digitalis:
            continue
        sources[name] = pins.source_checkout(root, name, records[name], offline=offline)

    manager, commit = sources["manager"]
    if classic := classic_ksu_profile(manager, commit):
        if not custom_ksu_module(classic):
            verify_classic_stock_module(args, classic)
        sources["kernelsu_classic"] = pins.source_checkout(root, "kernelsu", ksu_cache_pin(classic), offline=offline)
    if getattr(args, "next_engine", None):
        profile = next_ksu_profile(manager, commit)
        if module := next_ksu_pin(profile):
            tag, asset, *_ = module
            sources["kernelsu_next_module"] = pins.source_checkout(
                root, "kernelsu", {"repo": KERNELSU_REPO, "tag": tag}, offline=offline)
    # Validate that the selected KernelSU component release exists, with all declared module assets.
    ksu_repo, ksu_commit = sources["kernelsu"]
    targets = json.loads(git(ksu_repo, "show", f"{ksu_commit}:targets.json"))["targets"]
    ksu_assets = tuple(f"{t['id']}_kernelsu-{t['ksu_version']}_kernelsu.ko"
                       for t in targets if t.get("lkm_sha256") and t.get("lkm_size"))
    for name, pin in records.items():
        if name == "digitalis" and not need_digitalis:
            continue
        required = ()
        if name == "kernelsu":
            required = ksu_assets
        elif name == "bridge" and not getattr(args, "_fetch_all_components", False):
            has_next = bool(getattr(args, "next_engine", None)) and not getattr(args, "no_next_bridge", False)
            has_classic = not getattr(args, "next_only", False)
            required = tuple(asset for asset, path in pins.DIRECT["bridge"].items()
                             if (asset == "modavd-prefetch" or (f"/{ENGINE_NEXT}/" in path and has_next) or
                                 (f"/{ENGINE_NEXT}/" not in path and has_classic)))
        assets[name] = pins.ensure_assets(root, name, pin, offline=offline, dynamic=required)
    args._component_inputs = records, assets, sources
    return args._component_inputs


def fetch_components(args):
    args._fetch_all_components = True
    records, assets, sources = component_inputs(args)
    inspect_digitalis(assets["digitalis"], records["digitalis"], sources["manager"])
    if getattr(args, "next_engine", None):
        repo, commit = sources["manager"]
        for record in next_ksu_profile(repo, commit)["files"].values():
            ksu_input(args, record)
    print("Resolved component attachments and exact tagged sources are available")


def describe_sources(own):
    fields = [f"{key} {part['tag']}" for key, part in own.items()
              if key not in {"kernelsu_next", "kernelsu_classic", "kernelsu_next_module", "bridge_next", "modavd"}
              and part and "tag" in part]
    if profile := own.get("kernelsu_next"):
        fields.append(f"bundled KernelSU v{profile['version']} ({profile['kmi']})")
    fields.append(f"ModAVD package/ at {own['modavd']['commit'][:12]}")
    return ", ".join(fields)


def enforce_package_version(args, version, number, entries, engine, aosp):
    # Product version policy is independent of the selected component upgrades.
    if problem := emulator_version_problem(
            version, number, entries, getattr(args, "minor_reason", ""), engine["version"] if engine else None,
            getattr(args, "major_reason", "")):
        raise ValueError(problem)
    if "v" + version in release_tags(args.repository):
        raise ValueError(f"ModAVD 已经有 tag v{version}：这一版发过了")
    for group in aosp:
        head, since = group["head"], group["since"]
        if head and since:
            print(f"AOSP {group['repo']}: {head[:12]} (baseline {since[:12]})")


def check_agpl(package):
    """ModAVD's own programs and scripts are AGPL-3.0-or-later, so the license package must carry the full text as
    LICENSES/AGPL-3.0.txt (the NOTICE points there). Line endings do not matter (the P3 texts are CRLF)."""
    path = Path(package) / "LICENSES/AGPL-3.0.txt"
    if not path.is_file():
        raise FileNotFoundError(f"{path} is missing: ModAVD's own programs are AGPL-3.0-or-later and the NOTICE points "
                                "to this full text; use a license package that has it (-Package)")
    got = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    if got != AGPL_SHA256:
        raise ValueError(f"{path} is not the AGPL-3.0 full text: SHA-256 with LF line endings is {got}, expected {AGPL_SHA256}")


def check_lgpl(package):
    """The extras DLL is LGPL-3.0-or-later, and its NOTICE entry points to LICENSES/LGPL-3.0.txt and the GPL-3.0 it
    supplements, LICENSES/GPL-3.0.txt: the license package must carry both, as LGPL_TEXTS (any line endings)."""
    for name, expected in LGPL_TEXTS.items():
        path = Path(package) / "LICENSES" / name
        if not path.is_file():
            raise FileNotFoundError(f"{path} is missing: {EXTRAS_DLL} is LGPL-3.0-or-later and its NOTICE entry points to "
                                    "LICENSES/LGPL-3.0.txt and LICENSES/GPL-3.0.txt; use a license package that has them (-Package)")
        got = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        if got != expected:
            raise ValueError(f"{path} is not the {name[:-4]} full text: SHA-256 with LF line endings is {got}, expected {expected}")


def check_gpl(package):
    """INSTALLER_APK is GPL-3.0-only, and its NOTICE entry points to LICENSES/GPL-3.0.txt: the license package must
    carry it with the pinned content (any line endings), even when EXTRAS_DLL is not shipped."""
    name = "GPL-3.0.txt"
    expected = LGPL_TEXTS[name]
    path = Path(package) / "LICENSES" / name
    if not path.is_file():
        raise FileNotFoundError(f"{path} is missing: components/{INSTALLER_APK} is GPL-3.0-only and its NOTICE entry "
                                "points to LICENSES/GPL-3.0.txt; use a license package that has it (-Package)")
    got = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    if got != expected:
        raise ValueError(f"{path} is not the GPL-3.0 full text: SHA-256 with LF line endings is {got}, expected {expected}")


# The reviewed SDK packaging policy: sdk-inventory.csv is the base file set (every file required);
# sdk-inventory-optional.csv adds named groups that are either complete or absent. A package without
# the new engine and without the window program has exactly the base set.
SDK_INVENTORY = HERE / "config/sdk-inventory.csv"
SDK_INVENTORY_OPTIONAL = HERE / "config/sdk-inventory-optional.csv"
# Optional new engine (ModAVD/ModAVD#576): the built sdk-repo-windows-emulator-developer.zip and its
# build-next-manifest.json; the ZIP's emulator/ layer goes under sdk/emulator/engine-next. The marker
# inside names the engine's own files by their path below that directory.
ENGINE_NEXT = "engine-next"
ENGINE_MARKER = "modavd-engine.json"
ENGINE_MARKER_FILES = ("emulator.exe", "bin/qemu-system-x86_64.exe")
# The module of the new engine's QEMU that FFmpeg and x264 are linked into statically. qemu-system-x86_64.exe loads it
# and contains neither.
ENGINE_CODEC_FILE = "lib/qemu/goldfish.dll"
# The public repositories of the new engine's source: the patched goldfish (full source of a release on
# its release/<version> branch) and QEMU 11 (on next/release/<X>.<Y>, tag next-v<version>).
# Named here once (SOURCES.txt and the release notes both use them).
NEXT_ENGINE_SOURCE_REPO = "ModAVD/ModAVDGoldfish"
NEXT_ENGINE_QEMU_REPO = "ModAVD/ModAVDQemu"
NEXT_ENGINE_GFXSTREAM_REPO = "ModAVD/ModAVDGfxstream"
# Only needed by a release whose engine has an engine/libslirp group.
NEXT_ENGINE_LIBSLIRP_REPO = "ModAVD/ModAVDLibslirp"
# Paths in the build tree are not AOSP project names. There is one public branch per patched checkout.
NEXT_PATCH_REPOS = {"goldfish": "hardware/generic/goldfish", "qemu": "third_party/qemu",
                    "gfxstream": "hardware/google/gfxstream", "libslirp": "third_party/libslirp"}
# The engine's patch groups are patches/engine/<project>/<baseline>. Up to the 0.59 releases that folder was called next/.
# Their tags, their release branch and the manifests of the engines built then still say so, and these tools work on all of
# them: compare names with engine_dir, and use a name as it is written to find the files.
ENGINE_PREFIX = "engine/"
OLD_ENGINE_PREFIX = "next/"
# The upstream entries name public base commits. QEMU and gfxstream are always there, whether or not they also have
# patches; build-next.ps1 lists libslirp only when it has a patch group.
NEXT_UPSTREAM_PROJECTS = {"qemu": "platform/external/qemu",
                          "gfxstream": "platform/hardware/google/gfxstream",
                          "libslirp": "trusty/external/qemu-libslirp"}
NEXT_UPSTREAM_REQUIRED = ("qemu", "gfxstream")


def engine_dir(directory):
    """The folder of an engine patch group under its present name, for comparing: next/qemu/1 is engine/qemu/1."""
    directory = str(directory or "")
    if directory.startswith(OLD_ENGINE_PREFIX):
        return ENGINE_PREFIX + directory.removeprefix(OLD_ENGINE_PREFIX)
    return directory


def is_engine_group(record):
    return engine_dir(record["dir"]).startswith(ENGINE_PREFIX)


def next_engine_branch(version):
    """The ModAVDQemu branch holding QEMU 11 for a release: next/release/<X>.<Y> (the version's first two parts)."""
    return "next/" + next_engine_goldfish_branch(version)


def next_engine_goldfish_branch(version):
    """The ModAVDGoldfish branch holding the patched goldfish for a release: release/<X>.<Y>, the same name the classic
    source repositories use (the version's first two parts, not the whole version)."""
    major, minor, _ = checks.version_key(f"v{version}")
    return f"release/{major}.{minor}"


def next_engine_tag(version):
    """The ModAVDQemu tag holding QEMU 11 for a release: next-v<version>."""
    return "next-v" + str(version)
# Optional window program of the classic engine, at the SDK root.
WINDOW_PROGRAM = "fishtank.exe"
# This checkout's planned patch series; its engine/ groups are the new engine's. A stock-only or partly
# replayed build can still produce a ZIP and marker with the right hashes, so the build manifest is
# checked against these too.
PATCH_SERIES = REPO / "patches/series.json"


def inventory_policy(rows, optional_rows=()):
    """The SDK file set as the reviewed policy: base files (all required) and named optional groups
    (each either complete or absent)."""
    base = {r["文件"] for r in rows}
    groups = {}
    for r in optional_rows:
        group, name = (r.get("组") or "").strip(), (r.get("文件") or "").strip()
        if not group or not name:
            raise ValueError("sdk-inventory-optional.csv: every row needs a group and a file")
        safe_rel(name)
        if name in base:
            raise ValueError(f"sdk-inventory-optional.csv: {name} is already in sdk-inventory.csv")
        groups.setdefault(group, set()).add(name)
    for group, files in groups.items():
        if len(files) != len({f.casefold() for f in files}):
            raise ValueError(f"optional group {group} has names that differ only in case")
    return base, groups


def check_inventory(actual, base, groups):
    """The SDK tree is exactly `base`, plus optional groups that are either there completely or not
    at all. Returns the groups that are present."""
    actual = set(actual)
    present = {}
    for group, files in sorted(groups.items()):
        got = actual & files
        if got and got != files:
            raise ValueError(f"SDK inventory: optional group {group} is incomplete; "
                             f"missing={sorted(files - got)}, present={sorted(got)}")
        if got:
            present[group] = files
    allowed = base | {f for files in present.values() for f in files}
    if actual != allowed:
        raise ValueError(f"SDK inventory changed; review packaging policy first. "
                         f"Missing={sorted(allowed - actual)}, added={sorted(actual - allowed)}")
    return present


def read_inventory(path=SDK_INVENTORY, optional_path=SDK_INVENTORY_OPTIONAL):
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    with Path(optional_path).open(encoding="utf-8-sig", newline="") as f:
        optional = list(csv.DictReader(f))
    base, groups = inventory_policy(rows, optional)
    return base, groups, {r["文件"]: r for r in rows + optional}


def next_series(path=None):
    """The new engine's planned groups in this checkout's patches/series.json (dir engine/...), as
    {dir, repo, base, patches, tree}. Its build manifest has to agree with these."""
    path = Path(PATCH_SERIES if path is None else path)
    return next_series_rows(load(path), path)


def next_series_rows(data, path):
    if not isinstance(data, list):
        raise ValueError(f"{path}: patch series must be a list")
    rows = []
    seen = set()
    for s in data:
        if not isinstance(s, dict):
            raise ValueError(f"{path}: every series entry must be an object")
        directory = str(s.get("dir") or "")
        if not directory.lower().startswith((ENGINE_PREFIX, OLD_ENGINE_PREFIX)):
            continue
        group = re.fullmatch(r"engine/([^/]+)/[A-Za-z0-9][A-Za-z0-9_.-]*", engine_dir(directory))
        repo = NEXT_PATCH_REPOS.get(group[1]) if group else None
        if not repo or ".." in directory:
            raise ValueError(f"{path}: unknown engine/ patch group {directory!r}")
        if s.get("repo") != repo:
            raise ValueError(f"{path}: {directory} needs repo {repo}, got {s.get('repo')!r}")
        if repo in seen:
            raise ValueError(f"{path}: multiple engine/ patch groups for {repo}")
        if (type(s.get("count")) is not int or s["count"] < 1
                or any(not re.fullmatch(r"[0-9a-f]{40}", str(s.get(key))) for key in ("base", "tree"))):
            raise ValueError(f"{path}: invalid base, tree or count for {directory}")
        seen.add(repo)
        rows.append({k: s.get(v) for k, v in
                     (("dir", "dir"), ("repo", "repo"), ("base", "base"), ("patches", "count"), ("tree", "tree"))})
    if not rows:
        raise ValueError(f"{path}: no engine/ series: the new engine has no planned patch groups")
    if NEXT_PATCH_REPOS["goldfish"] not in seen:
        raise ValueError(f"{path}: missing engine/goldfish/ patch group")
    return rows


def next_upstream_commits(upstream):
    """The new engine build manifest's upstream list as [{"name", "path", "commit"}]: every path a safe relative
    path and every base commit 40 lowercase hex digits. QEMU and gfxstream are required; keep other projects too."""
    if not isinstance(upstream, list):
        raise ValueError("new engine manifest: upstream must be a list of {name, path, commit}")
    seen = {}
    for entry in upstream:
        if not isinstance(entry, dict):
            raise ValueError("new engine manifest: every upstream entry must be an object")
        name, path, commit = entry.get("name"), entry.get("path"), entry.get("commit")
        if not isinstance(name, str) or not name:
            raise ValueError("new engine manifest: every upstream entry needs a name")
        if name in seen:
            raise ValueError(f"new engine manifest: upstream names {name} twice")
        if not isinstance(path, str) or not path:
            raise ValueError(f"new engine manifest: upstream {name} has no path")
        try:
            safe_rel(path)
        except ValueError:
            raise ValueError(f"new engine manifest: upstream {name} has an unsafe path: {path!r}") from None
        if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise ValueError(f"new engine manifest: upstream {name} commit {commit!r} is not 40 lowercase hex digits")
        seen[name] = {"name": name, "path": path, "commit": commit}
    missing = [name for name in NEXT_UPSTREAM_REQUIRED if name not in seen]
    if missing:
        raise ValueError(f"new engine manifest: upstream is missing {', '.join(missing)}")
    return list(seen.values())


def next_upstream(info, name):
    """The upstream entry `name` of a checked new engine info (next_engine_info)."""
    for entry in info.get("upstream") or []:
        if entry.get("name") == name:
            return entry
    raise ValueError(f"new engine manifest: no upstream {name}")


def next_goldfish_dir(info):
    """The folder of the new engine's goldfish series, engine/goldfish/<AOSP build number> (next/goldfish/... when it was
    released under the old name)."""
    for group in info.get("series") or []:
        directory = str(group.get("dir") or "")
        if re.fullmatch(r"engine/goldfish/[^/]+", engine_dir(directory)):
            return directory
    raise ValueError("new engine manifest: no engine/goldfish/<baseline> patch group")


class NextSeriesMismatch(ValueError):
    """The build recorded different patch groups from the current registration."""


def check_next_series(groups, series_path=None, *, planned=None):
    """The new engine manifest's groups must be this checkout's planned engine/ series: every group replayed,
    and directory, repository, base, patch count and tree after replay equal (as a set). Returns the groups as
    recorded in the manifests, with the folder names of the planned series (where their patches are). Used by the package itself and by the release chain before it reuses an old
    package, so both go by the same comparison."""
    series = []
    for g in groups or []:
        if not isinstance(g, dict):
            raise ValueError("new engine manifest: groups must be objects")
        if g.get("replayed") is not True:
            raise ValueError(f"new engine manifest: group {g.get('dir')!r} was not replayed "
                             "(replayed is not true): its patches are not in the artifact")
        series.append({k: g[k] for k in ("repo", "dir", "base", "patches", "tree", "head") if k in g})
    planned = next_series(series_path) if planned is None else planned
    folders = {engine_dir(g["dir"]): g["dir"] for g in planned}
    for g in series:
        if "dir" in g:
            g["dir"] = folders.get(engine_dir(g["dir"]), g["dir"])
    # A build's replay commits need not have the same committer or timestamp as the exported series.
    built_rows = [{k: v for k, v in g.items() if k != "head"} for g in series]
    if (any(type(g.get("patches")) is not int for g in built_rows)
            or sorted(built_rows, key=lambda g: str(g.get("dir"))) != sorted(planned, key=lambda g: g["dir"])):
        raise NextSeriesMismatch("new engine manifest: its patch series does not match this repository's "
                         "patches/series.json engine/ groups: "
                         f"built {built_rows}, planned {planned}: the artifact was not built from the current patch series")
    # Legacy goldfish-only manifests can omit head. Never invent a build commit from series.json.
    patched_optional = any(g["repo"] != NEXT_PATCH_REPOS["goldfish"] for g in series)
    for group in series:
        if not patched_optional and "head" not in group:
            continue
        head = group.get("head")
        if not isinstance(head, str) or not re.fullmatch(r"[0-9a-f]{40}", head) or head == group["base"]:
            raise ValueError(f"new engine manifest: {group['dir']} needs a valid replay head different from its base")
    return series


def next_component_base(engine, name):
    """Check an optional patch group's public upstream base, not its replayed head."""
    upstream = next_upstream(engine, name)
    group = next((g for g in engine["series"] if g["repo"] == NEXT_PATCH_REPOS[name]), None)
    if group and (upstream["path"] != group["repo"] or upstream["commit"] != group["base"]):
        raise ValueError(f"new engine manifest: upstream {name} must match the repo and base of {group['dir']}")
    return upstream["commit"]


def next_qemu_base(engine):
    """The BASE.md QEMU column is public upstream, never a local replay commit."""
    return next_component_base(engine, "qemu")


def next_engine_columns(engine):
    """The five stable columns after the release label in the original six-column table."""
    return [engine["version"], engine["artifact"]["sha256"], next_goldfish_dir(engine),
            next_qemu_base(engine), next_component_base(engine, "gfxstream")]


def same_engine_columns(recorded, columns):
    """Whether a BASE.md row is this engine's, whichever name its patch folder had when either was written."""
    return [engine_dir(c) for c in recorded] == [engine_dir(c) for c in columns]


def engine_members(archive):
    """The new engine ZIP's emulator/ layer as {casefolded relative path: relative path}: safe paths
    below emulator/, no duplicate (NTFS ignores case), no android.exe at any level, and no file entry
    that is also a directory of another entry."""
    members = {}
    with zipfile.ZipFile(archive) as z:
        for e in z.infolist():
            path = e.orig_filename
            safe_rel(path)
            if path == "emulator":
                continue
            if not path.startswith("emulator/"):
                raise ValueError(f"new engine ZIP: entry outside emulator/: {path}")
            rel = path[len("emulator/"):]
            if rel.split("/")[0].rstrip(" .").casefold() == "digitalis":
                raise ValueError("new engine ZIP: digitalis is reserved for its bundled component")
            if not rel or e.is_dir():
                continue
            rel = safe_rel(rel)
            key = rel.casefold()
            if key in members:
                raise ValueError(f"new engine ZIP: duplicate entry: {rel}")
            members[key] = rel
            if rel.rsplit("/", 1)[-1].casefold() == "android.exe":
                raise ValueError(f"new engine ZIP: android.exe must not be shipped: {path}")
    for rel in members.values():
        parts = rel.split("/")
        for i in range(1, len(parts)):
            if "/".join(parts[:i]).casefold() in members:
                raise ValueError(f"new engine ZIP: {rel} is inside another file entry")
    return members


def load_next_build_manifest(path):
    def unique_fields(pairs):
        result = {}
        names = set()
        for key, value in pairs:
            folded = key.casefold()
            if folded in names or key != {"thirdpartyinputs": "thirdPartyInputs",
                                          "linkedlibraries": "linkedLibraries"}.get(folded, key):
                raise ValueError(f"new engine manifest: duplicate or noncanonical field {key!r}")
            names.add(folded)
            result[key] = value
        return result
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields)


def next_engine_info(archive, manifest_path, version, series_path=None, base_md=None, *,
                     repository=None, require_rebuilt=False):
    """Check the new engine's built ZIP against its build manifest, the marker inside it and this
    checkout's planned engine/ patch series, and return the metadata the package manifests record.
    The marker version may be older than the package's when this release reuses the engine built for an
    earlier one; then patches/BASE.md's new engine table must already record that build and the ZIP's
    SHA-256. Writes nothing."""
    archive = Path(archive)
    if not archive.is_file():
        raise FileNotFoundError(archive)
    manifest = load_next_build_manifest(manifest_path)
    if not isinstance(manifest, dict):
        raise ValueError(f"{manifest_path}: not a JSON object")
    schema = manifest.get("schema")
    if schema != 2:
        raise ValueError(f"new engine manifest: schema {schema!r} is not 2: rebuild it with the current build-next.ps1"
                         "（用现在的 build-next.ps1 重新出一份）")
    artifact = manifest.get("artifact")
    if not isinstance(artifact, dict):
        raise ValueError(f"{manifest_path}: no artifact object")
    stock_only = manifest.get("stockOnly")
    if not isinstance(stock_only, bool):
        raise ValueError("new engine manifest: stockOnly must be true or false")
    if stock_only:
        raise ValueError("new engine manifest: stockOnly is true: this is the stock-only control build, "
                         "not an engine with this release's patches")
    upstream = next_upstream_commits(manifest.get("upstream"))
    size, digest = artifact.get("size"), artifact.get("sha256")
    if not isinstance(size, int) or isinstance(size, bool) or size < 0:
        raise ValueError("new engine manifest: artifact.size must be a byte count")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("new engine manifest: artifact.sha256 must be a lowercase SHA-256")
    got_size = archive.stat().st_size
    if got_size != size:
        raise ValueError(f"{archive.name}: {got_size} bytes, the build manifest says {size}")
    got = sha(archive)
    if got != digest:
        raise ValueError(f"{archive.name}: SHA-256 {got} differs from the build manifest's {digest}")
    members = engine_members(archive)
    if any(rel.split("/")[0].rstrip(" .").casefold() == "bridge-next" for rel in members):
        raise ValueError("new engine ZIP: bridge-next is reserved for the manager-pinned pair")
    marker_name = members.get(ENGINE_MARKER.casefold())
    if not marker_name:
        raise ValueError(f"new engine ZIP: no {ENGINE_MARKER} marker")
    marker_meta = artifact.get("marker")
    recorded = marker_meta.get("path") if isinstance(marker_meta, dict) else None
    if recorded and recorded != "emulator/" + marker_name:
        raise ValueError(f"new engine manifest: marker path {recorded!r} is not emulator/{marker_name}")
    with zipfile.ZipFile(archive) as z:
        marker = json.loads(z.read("emulator/" + marker_name).decode("utf-8-sig"))
        if not isinstance(marker, dict):
            raise ValueError("new engine marker must be a JSON object")
        marker_version = marker.get("version")
        if not isinstance(marker_version, str) or not re.fullmatch(
                r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", marker_version):
            raise ValueError(f"new engine marker: bad version {marker_version!r}")
        if not isinstance(marker_meta, dict) or marker_meta.get("version") != marker_version:
            raise ValueError(f"new engine manifest: artifact.marker.version must match the ZIP marker ({marker_version})")
        # Versions compare as numbers (0.51.10 is newer than 0.51.9), not as strings.
        marker_key, package_key = checks.version_key("v" + marker_version), checks.version_key("v" + version)
        if marker_key > package_key:
            raise ValueError(f"new engine marker version {marker_version} is newer than this package's {version}: "
                             "an engine cannot be built for a later release than the one shipping it")
        if require_rebuilt and marker_key < package_key:
            raise ValueError(f"--require-rebuilt-engine: Next {marker_version} was not rebuilt for {version}")
        # Reuse requires a published row. A rerun of the original release must match its row too.
        if base_md is None and series_path:
            base_md = Path(series_path).parent / "BASE.md"
        recorded = next_engine_row(Path(base_md).read_text(encoding="utf-8-sig"), marker_version) if base_md else None
        if marker_key < package_key and not recorded:
            if not base_md:
                raise ValueError(f"new engine marker version {marker_version} is older than this package's {version}: "
                                 "reusing it needs patches/BASE.md to check it against what was released")
            raise ValueError(f"new engine marker version {marker_version} is older than this package's {version}, "
                             f"but patches/BASE.md has no row for an engine built as {marker_version}: "
                             "it is not a released build; rebuild the engine for this release")
        if recorded and recorded[2] != digest:
            raise ValueError(f"new engine {archive.name}: SHA-256 {digest} is not the one patches/BASE.md records "
                             f"for the engine built as {marker_version} ({recorded[2]}): "
                             "the artifact is not the released one; rebuild the engine")
        base_commit = marker.get("base_commit")
        if not isinstance(base_commit, str) or not re.fullmatch(r"[0-9a-f]{40}", base_commit):
            raise ValueError(f"new engine marker: base_commit {base_commit!r} is not a 40-digit commit")
        hashes = marker.get("sha256")
        if not isinstance(hashes, dict):
            raise ValueError("new engine marker: no sha256 object")
        for rel in ENGINE_MARKER_FILES:
            want = hashes.get(rel)
            if not isinstance(want, str) or not re.fullmatch(r"[0-9a-f]{64}", want):
                raise ValueError(f"new engine marker: no lowercase SHA-256 for {rel}")
            name = members.get(rel.casefold())
            if not name:
                raise ValueError(f"new engine ZIP: {rel} is missing (named in the marker)")
            with z.open("emulator/" + name) as f:
                got = hashlib.file_digest(f, "sha256").hexdigest()
            if got != want:
                raise ValueError(f"new engine {rel}: SHA-256 {got} differs from the marker's {want}")
    reuse = None
    try:
        series = check_next_series(manifest.get("groups"), series_path)
    except NextSeriesMismatch as exc:
        if marker_key == package_key:
            raise
        if not repository:
            raise ValueError(f"{exc}：补丁系列变了，要重编 / the patch series changed, so the old engine cannot be "
                             f"reused: rebuild it for {version}") from None
        reuse, series = historical_next_sources(Path(repository), version, marker_version, digest, manifest.get("groups"))
    if (repository and not reuse and marker_key < package_key
            and any(g["repo"] == NEXT_PATCH_REPOS["qemu"] for g in series)):   # without, that release has no record to go by
        # Nothing moved, but it is an engine of an earlier release all the same: name the source tags that release made. This
        # one makes none.
        reuse, series = historical_next_sources(Path(repository), version, marker_version, digest, manifest.get("groups"))
    info = {"version": marker_version, "base_commit": base_commit, "series": series, "upstream": upstream,
            "artifact": {"name": artifact.get("name"), "size": size, "sha256": digest}}
    if reuse:
        info["reuse"] = {key: reuse[key] for key in ("tag", "commit")}
    if "thirdPartyInputs" in manifest:
        info["thirdPartyInputs"] = manifest["thirdPartyInputs"]
    # An engine that is already released was checked then: one reused by this release, or the same release packaged again to
    # compare it (package-from-releases.ps1 -Rebuild), which this checkout's BASE.md records with its hash.
    history = REPO / "patches/BASE.md"
    row = next_engine_row(history.read_text(encoding="utf-8-sig"), marker_version) if history.is_file() else None
    if marker_key == package_key and not (row and row[2] == digest):
        engine_notices.check_engine(archive, members, manifest, engine_notices.load_registry())
    goldfish = next(g for g in series if g["repo"] == NEXT_PATCH_REPOS["goldfish"])
    if goldfish["base"] != base_commit:
        raise ValueError("new engine marker: base_commit does not match the goldfish base")
    columns = next_engine_columns(info)
    # libslirp has no column of its own in that table
    if any(g["repo"] == NEXT_PATCH_REPOS["libslirp"] for g in series):
        next_component_base(info, "libslirp")
    if recorded and not same_engine_columns(recorded[1:], columns):
        raise ValueError(f"patches/BASE.md: the new engine row for {marker_version} does not match the build sources")
    return info



def historic_json(repo, commit, file):
    return json.loads(run("git", "-C", repo, "--no-optional-locks", "show", f"{commit}:{file}").decode("utf-8-sig"))


def historical_next_sources(repo, version, built, digest, groups):
    """Select a complete published artifact match by release tag, never by a newer working-tree file."""
    low, high = checks.version_key("v" + built), checks.version_key("v" + version)
    # Later repacks can share this commit without publishing their own source tags.
    tags = sorted(release_tags(repo).items(), key=lambda item: item[1][0])
    for tag, (key, commit) in tags:
        if not low <= key < high:
            continue
        # A release that reused these bytes did not publish new source tags.
        reused_record = "release/" + tag.removeprefix("v") + ".engine-sources.json"
        if (HISTORY and (HISTORY / tag / Path(reused_record).name).is_file()
                or git(repo, "ls-tree", commit, "--", reused_record)):
            continue
        try:
            base = git(repo, "show", f"{commit}:patches/BASE.md")
            row = next_engine_row(base, built)
            if not row or row[2] != digest:
                continue
            records = historic_json(repo, commit, "patches/series.json")
            validated = check_next_series(groups, planned=next_series_rows(records, commit))
        except (RuntimeError, ValueError):
            continue
        if not any(group["repo"] == NEXT_PATCH_REPOS["qemu"] for group in validated):
            raise ValueError(f"{tag}: reused Next source needs the published QEMU patch group")
        return {"tag": tag, "commit": commit}, validated
    raise ValueError(f"Next {built}: no earlier released tag records this exact artifact and all its patch groups; "
                     f"fetch the official release history or rebuild for {version}")


def historical_patch_files(repo, commit, record):
    """Old mailboxes, byte for byte from the pinned release commit, including mode/count checks."""
    directory = "patches/" + safe_rel(record["dir"])
    entries = git(repo, "ls-tree", "-z", f"{commit}:{directory}").split("\0")
    result = {}
    for entry in entries:
        header, _, name = entry.partition("\t")
        if not name.endswith(".patch"):
            continue
        blob = header.split()[-1]
        result[f"{directory}/{name}"] = run("git", "-C", repo, "--no-optional-locks", "cat-file", "blob", blob)
    if len(result) != record["count"]:
        raise ValueError(f"{commit}:{directory}: expected {record['count']} patches, found {len(result)}")
    return dict(sorted(result.items()))


def published_engine_selection(engine, repo):
    """Read the exact groups from the commit already selected at preflight."""
    records = historic_json(repo, engine["reuse"]["commit"], "patches/series.json")
    return [r for r in records if is_engine_group(r)]


def reused_engine_registration(out, repo):
    data = load(out / "snapshot.json")
    if not (engine := data.get("engine_next")) or not engine.get("reuse"):
        return None
    records = published_engine_selection(engine, repo)
    return {"build": engine["version"], "artifact_sha256": engine["artifact"]["sha256"],
            **engine["reuse"], "series": records}


def archive_reused_engine_sources(out, dest, repo):
    registration = reused_engine_registration(out, repo)
    if registration is None:
        return
    path = dest / "engine-sources.json"
    path.write_text(json.dumps(registration, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    payload = {}
    for record in registration["series"]:
        payload.update(historical_patch_files(repo, registration["commit"], record))
    payload["patches/series.json"] = (json.dumps(registration["series"], ensure_ascii=False, indent=2) + "\n").encode()
    archive = dest / "reused-next-patches.zip"
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as z:
        for name, blob in sorted(payload.items()):
            # Fixed member timestamps/mode, including on Windows.
            entry = zipfile.ZipInfo(name)
            entry.external_attr = 0o100644 << 16
            z.writestr(entry, blob, compress_type=zipfile.ZIP_DEFLATED)
    print(f"Reused Next source registration {registration['tag']}: "
          + ", ".join(f"{r['dir']} = {r['count']} patches" for r in registration["series"]))
    return {"file": archive.name, "action": "reused", "sha256": sha(archive)}


def deferred_patch_context(repo, omitted, explicit=()):
    """Associate each missing mailbox with its addition commit, fragments, and fixed issues."""
    manual = {value.split(":", 1)[1] for value in explicit if value.startswith("ModAVD:")}
    fragments = fragment_blobs(repo, "HEAD")
    result = []
    for path, patch in sorted(omitted.items()):
        # The commit that wrote the patch, not the one that moved patches/next/ to patches/engine/.
        old = path.replace(f"patches/{ENGINE_PREFIX}", f"patches/{OLD_ENGINE_PREFIX}", 1)
        commit = git(repo, "log", "-1", "--find-renames=100%", "--diff-filter=A", "--format=%H", "HEAD", "--", path, old)
        subject = git(repo, "show", "-s", "--format=%s", commit)
        message = git(repo, "show", "-s", "--format=%B", commit)
        paths = git(repo, "diff-tree", "--root", "--no-commit-id", "--name-only", "--no-renames",
                    "--diff-filter=A", "-r", "-z", commit).split("\0")
        added = {p.removeprefix("changelog.d/") for p in paths
                 if p.startswith("changelog.d/") and p != "changelog.d/README.md"}
        unresolved = added - fragments.keys() - manual
        if unresolved:
            required = ", ".join(f"-Hold ModAVD:{name}" for name in sorted(unresolved))
            raise ValueError(f"不能确定沿用成品未带补丁 {path} 的更新说明；核对后显式指定 {required} / "
                             "Confirm the named deferred fragments with -Hold")
        notes = added & fragments.keys()
        # Match repository-qualified issue refs in both the patch mail and its introducing merge message.
        refs = {int(n) for n in re.findall(r"(?i)\bModAVD/ModAVD#([1-9][0-9]*)\b",
                                          message + "\n" + patch.decode("utf-8", "replace").split("\n---", 1)[0])}
        pr = PR_SUFFIX.search(subject)
        result.append({"path": path, "pr": int(pr[1]) if pr else None, "issues": sorted(refs), "fragments": sorted(notes)})
    return result


def omitted_by_reuse(repo, commit, prior_records, current_records):
    old = {}
    for record in prior_records:
        old.setdefault(record["repo"], set()).update(patch_identity(blob)
            for blob in historical_patch_files(repo, commit, record).values())
    head = git(repo, "rev-parse", "HEAD")
    return {name: blob for record in current_records
            for name, blob in historical_patch_files(repo, head, record).items()
            if patch_identity(blob) not in old.get(record["repo"], ())}


def next_reuse_plan(args):
    """Machine-readable pre-changelog plan from the real Next ZIP."""
    repo = Path(args.repository)
    current = load(repo / "patches/series.json")
    engine = next_engine_info(args.next_engine, args.next_engine_manifest, args.version,
                              repo / "patches/series.json", repository=repo,
                              require_rebuilt=args.require_rebuilt_engine)
    plan = {}
    if "reuse" in engine:
        records = published_engine_selection(engine, repo)
        omitted = omitted_by_reuse(repo, engine["reuse"]["commit"], records,
                                   [r for r in current if is_engine_group(r)])
        plan = dict(version=engine["version"], **engine["reuse"],
                    omitted=deferred_patch_context(repo, omitted, args.hold))
    print(json.dumps(plan, ensure_ascii=False))


def next_engine_series(args):
    """Recheck the artifact and its source series before accepting a cached package."""
    if not (args.next_engine and args.next_engine_manifest and args.version and args.repository):
        raise ValueError("next-engine-series needs --next-engine, --next-engine-manifest, --version and --repository")
    repo = Path(args.repository)
    next_engine_info(args.next_engine, args.next_engine_manifest, args.version,
                     repo / "patches/series.json", repository=repo,
                     require_rebuilt=getattr(args, "require_rebuilt_engine", False))


def place_next_engine(archive, manifest_path, version, emulator, series_path=None, *, repository=None,
                      require_rebuilt=False):
    """Validate the new engine and extract the ZIP's emulator/ layer into <emulator>/engine-next,
    all of it or none of it. Returns the metadata next_engine_info recorded."""
    info = next_engine_info(archive, manifest_path, version, series_path, repository=repository,
                            require_rebuilt=require_rebuilt)
    target = Path(emulator) / ENGINE_NEXT
    if target.exists():
        raise ValueError(f"{target} already exists")
    tmp = target.with_name(target.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    try:
        with zipfile.ZipFile(archive) as z:
            for e in z.infolist():
                rel = e.orig_filename[len("emulator/"):]
                if e.is_dir() or not rel:
                    continue
                dst = tmp / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                with z.open(e) as src, open(dst, "wb") as f:
                    shutil.copyfileobj(src, f)
        tmp.rename(target)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return info



WINDOW_LAYOUT_MANAGER = "68d8ea3ddaa15859e201b8b48fd73d0f4f86d8a8"


def standalone_window_args(args, snapshot):
    archive = getattr(args, "window_archive", None)
    manifest = getattr(args, "window_manifest", None)
    if bool(archive) != bool(manifest):
        raise ValueError("--window-archive and --window-manifest go together")
    if not archive:
        if getattr(args, "window_source", None):
            raise ValueError("--window-source only goes with an independent window archive and manifest")
        if getattr(args, "window_reuse_package", None):
            raise ValueError("--window-reuse-package only goes with an independent window archive and manifest")
        return None
    if not getattr(args, "version", None):
        raise ValueError(f"Independent window requires an explicit numeric release version (--version); "
                         f"see {window_source.LOCK_GUIDE}")
    if not getattr(args, "next_engine", None) or not getattr(args, "next_engine_manifest", None):
        raise ValueError("Independent window requires a checked Next engine")
    if snapshot.get("window_build"):
        raise ValueError("Do not combine a WindowOnly SDK snapshot with an independent window archive")
    return archive, manifest


def require_window_manager(own):
    manager = own["manager"]
    try:
        git(manager["repo"], "merge-base", "--is-ancestor", WINDOW_LAYOUT_MANAGER, manager["commit"])
    except RuntimeError as err:
        raise ValueError("Independent window needs a bundled Manager containing ModAVDManager#491") from err


WINDOW_SOURCE_LOCK = REPO / "tools/build/window-source-lock.json"
WINDOW_SOURCE_MEMBER = "LICENSES/window-source-lock.json"
WINDOW_SOURCES_BASELINE = REPO / "release/0.53.0.sources.SHA256SUMS.txt"
WINDOW_QT_SOURCE_OFFER = "https://github.com/ModAVD/ModAVDQt/releases/tag/v6.5.3"
WINDOW_QT_SOURCE_SUMS = "https://github.com/ModAVD/ModAVDQt/releases/download/v6.5.3/SHA256SUMS.txt"
WINDOW_QT_UPSTREAM = "https://download.qt.io/archive/qt/6.5/6.5.3/submodules/"
WINDOW_QT_MODULES = ("qtbase", "qtdeclarative", "qtimageformats", "qtpositioning",
                     "qtsvg", "qtwebchannel", "qtwebengine", "qtwebsockets")


VERSION_PATTERN = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
# What defines the independent window besides its patch groups: a reused archive needs all of it unchanged since the
# release that built it (paths relative to the release content checkout).
WINDOW_DEFINITION = ("tools/build/window-source-lock.json", "manifests/window.xml", "tools/build/window-runtime-files.txt")
WINDOW_REUSE_OPTION = "--window-reuse-package (release-chain.ps1 / release.ps1 -WindowReusePackage)"


def window_rebuild_hint(version):
    return f"rebuild the window for {version}; see {window_source.LOCK_GUIDE}"


def window_archive_version(manifest):
    """The release an independent window archive was built for (its runtime manifest's version), None when the
    manifest cannot say; the full descriptor check happens later either way."""
    try:
        descriptor = json.loads(Path(manifest).read_bytes().decode("utf-8-sig"), object_pairs_hook=checks.strict_json_pairs)
    except (OSError, UnicodeError, ValueError):
        return None
    version = descriptor.get("version") if isinstance(descriptor, dict) else None
    return version if isinstance(version, str) and re.fullmatch(VERSION_PATTERN, version) else None


def window_built_version(registration, version):
    """The version the registered window was built for: `version` itself, or the earlier release it is reused from."""
    reuse = (registration or {}).get("reuse")
    return reuse["version"] if reuse else version


def window_blobs_at(repo, ref, rel):
    """{path: blob id} of the files at or below `rel` in commit `ref` ({} when it has none)."""
    listing = run("git", "-C", repo, "--no-optional-locks", "ls-tree", "-r", "-z", "--full-tree", ref, "--", rel)
    blobs = {}
    for entry in filter(None, listing.decode("utf-8").split("\0")):
        header, _, path = entry.partition("\t")
        if path != rel and not path.startswith(rel + "/"):
            continue
        _, kind, blob = header.split()
        if kind != "blob":
            raise ValueError(f"{ref}:{path} is not a regular file")
        blobs[path] = blob
    return blobs


def window_blobs_here(content, rel):
    """{path: blob id} of the files at or below `rel` in the content checkout, as `git add` would store them (the
    checkout's own line-ending settings); untracked and ignored files count too."""
    target = content / safe_rel(rel)
    no_links(target)
    files = [target] if target.is_file() else sorted(p for p in target.rglob("*") if p.is_file()) if target.is_dir() else []
    names = [p.relative_to(content).as_posix() for p in files]
    if not names:
        return {}
    blobs = run("git", "-C", content, "--no-optional-locks", "hash-object", "--", *names, env=STATUS_ENV).decode().split()
    if len(blobs) != len(names):
        raise RuntimeError(f"git hash-object returned {len(blobs)} ids for {len(names)} files under {rel}")
    return dict(zip(names, blobs))


def window_registration_groups(lock, series):
    """The patch directories that define the window: every window/ group and the groups the lock names."""
    named = {p["patch_group"] for p in (lock or {}).get("projects", ()) if isinstance(p, dict) and p.get("patch_group")}
    return {entry.get("dir") for entry in series if str(entry.get("dir", "")).startswith(WINDOW_PREFIX)} | named


def window_reuse_registration(content, built, version):
    """An independent window built for the earlier release `built` may ship in `version` only as released: `vbuilt`
    is a release tag here whose release/<built>.SHA256SUMS.txt names the published bundle ZIP; nothing that defines
    the window (lock, window.xml, runtime file list, window/ and locked patch groups with their series.json entries)
    changed since that tag; and no release between them shipped another window. Returns the reuse record; the bundle
    ZIP itself is checked against it by check_published_window. Reads local Git objects only."""
    def refuse(problem):
        raise ValueError(f"Independent window built for {built} cannot be reused in {version}: {problem}; "
                         f"{window_rebuild_hint(version)}")

    low, high = checks.version_key("v" + built), checks.version_key("v" + version)
    if low > high:
        raise ValueError(f"Independent window archive was built for {built}, newer than this package's {version}: "
                         "a window cannot be built for a later release than the one shipping it")
    if low == high:
        raise ValueError(f"Independent window built for {version} is not a reuse")
    tags = release_tags(content)
    tag = "v" + built
    if tag not in tags:
        refuse(f"{tag} is not a published ModAVD release tag in {content} (fetch the tags: git fetch upstream --tags)")
    commit = tags[tag][1]

    def released(rel):
        try:
            return run("git", "-C", content, "--no-optional-locks", "show", f"{commit}:{rel}").decode("utf-8-sig")
        except RuntimeError:
            refuse(f"{tag} has no {rel}")

    # 2. Released as `built`: the tag records the published bundle ZIP (check_published_window reads its copy).
    package = package_name(built) + ".zip"
    record = f"release/{built}.SHA256SUMS.txt"
    published = parse_sums(released(record), f"{tag}:{record}")
    if package not in published:
        refuse(f"{tag}:{record} does not list {package}")
    # 3. Nothing that defines the window changed since it was released.
    series_rel = "patches/series.json"
    then = json.loads(released(series_rel))
    now = load(content / series_rel)
    then_lock = json.loads(released(WINDOW_DEFINITION[0]))
    groups = window_registration_groups(then_lock, then) | window_registration_groups(load(content / WINDOW_DEFINITION[0]), now)
    for rel in WINDOW_DEFINITION + tuple("patches/" + safe_rel(g) for g in sorted(groups)):
        if window_blobs_at(content, commit, rel) != window_blobs_here(content, rel):
            refuse(f"{rel} changed since {tag}")
    if [e for e in then if e.get("dir") in groups] != [e for e in now if e.get("dir") in groups]:
        refuse(f"the series.json entries of {', '.join(sorted(groups))} changed since {tag}")
    # A patch group registered after `built` for a project the window patches (window/ or Classic-named, as
    # window_source.check_reused_groups reads them) would be silently left out of the reused build.
    for record in then_lock.get("projects", ()):
        family = window_source.PATCH_ROOTS.get(record.get("path"))
        for entry in now if family else ():
            found = re.fullmatch(rf"(?:window/)?{re.escape(family)}/(?P<version>{VERSION_PATTERN})", str(entry.get("dir", "")))
            if entry.get("repo") == record["path"] and found and low < checks.version_key("v" + found["version"]) <= high:
                refuse(f"patch group {entry['dir']} was registered after {built}")
    # 4. The newest released window: no release after `built` shipped another one (mirrors check_window_build).
    lock_blobs = window_blobs_at(content, commit, WINDOW_DEFINITION[0])
    for later, (key, at) in sorted(tags.items(), key=lambda item: item[1][0]):
        if not low < key < high:
            continue
        if window_blobs_at(content, at, WINDOW_DEFINITION[0]) != lock_blobs:
            refuse(f"{later} was released with another window source lock: reusing the {built} window would roll the "
                   "window back")
        try:
            rows = window_rows(git(content, "show", f"{at}:patches/BASE.md"))
        except RuntimeError:
            rows = []
        if rows and checks.version_key("v" + rows[0][0]) > low:
            refuse(f"{later} shipped the window built for {rows[0][0]}: reusing {built} would roll the window back")
    rows = window_rows((content / "patches/BASE.md").read_text(encoding="utf-8-sig"))
    if rows and checks.version_key("v" + rows[0][0]) > low:
        refuse(f"patches/BASE.md records a newer window built for {rows[0][0]}: reusing {built} would roll it back")
    return {"version": built, "tag": tag, "commit": commit, "package": package, "package_sha256": published[package]}


def check_published_window(package, manifest, reuse):
    """The reused archive is the window the release reuse["tag"] shipped: `package` is the local copy of its
    published bundle ZIP (the SHA-256 recorded at the tag), whose modavd-manifest.json lists exactly this archive's
    files and this runtime manifest under sdk/emulator/window/ and names its fishtank.exe as the window."""
    tag, built = reuse["tag"], reuse["version"]
    if not package:
        raise ValueError(f"Independent window built for {built}: reusing it needs the published {reuse['package']} of "
                         f"{tag} ({WINDOW_REUSE_OPTION}); otherwise {window_rebuild_hint('this release')}")
    package = Path(package)
    no_links(package)
    if package.name != reuse["package"] or not package.is_file():
        raise ValueError(f"{WINDOW_REUSE_OPTION} must be the published {reuse['package']} of {tag}, not {package}")
    raw = Path(manifest).read_bytes()
    descriptor = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=checks.strict_json_pairs)
    expected = {checks.WINDOW_PREFIX + name: record for name, record in descriptor["files"].items()}
    expected[checks.WINDOW_PREFIX + checks.WINDOW_DESCRIPTOR] = {"size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
    with package.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != reuse["package_sha256"]:
            raise ValueError(f"{package.name}: SHA-256 differs from release/{built}.SHA256SUMS.txt at {tag}: "
                             f"not the published bundle; {window_rebuild_hint('this release')}")
        stream.seek(0)
        try:
            with zipfile.ZipFile(stream) as z:
                shipped = json.loads(z.read(MANIFEST).decode("utf-8-sig"), object_pairs_hook=checks.strict_json_pairs)
                files = shipped.get("files") if isinstance(shipped, dict) else None
                window = ({n: r for n, r in files.items() if n.lower().startswith(checks.WINDOW_PREFIX)}
                          if isinstance(files, dict) else None)
                member = z.read(checks.WINDOW_PREFIX + checks.WINDOW_DESCRIPTOR)
        except (KeyError, zipfile.BadZipFile, UnicodeError, ValueError) as exc:
            raise ValueError(f"{package.name} of {tag} has no readable {MANIFEST} and window runtime manifest: "
                             f"{window_rebuild_hint('this release')}") from exc
    if (not isinstance(shipped, dict) or shipped.get("version") != tag or window != expected or member != raw
            or shipped.get("window") != {"file": checks.WINDOW_PATH, **descriptor["files"][WINDOW_PROGRAM]}):
        raise ValueError(f"Independent window archive is not the window {tag} published in {package.name}: "
                         f"{window_rebuild_hint('this release')}")


def check_window_reuse_request(built, version, published, require_rebuilt):
    """Before any registration: a window built for another release than `version` ships only as an explicit,
    verified reuse of an earlier published one."""
    if checks.version_key("v" + built) > checks.version_key("v" + version):
        raise ValueError(f"Independent window archive was built for {built}, newer than this package's {version}: "
                         "a window cannot be built for a later release than the one shipping it")
    if require_rebuilt:
        raise ValueError(f"--require-rebuilt-engine: the independent window was built for {built}, not rebuilt for "
                         f"{version}; {window_rebuild_hint(version)}")
    if not published:
        raise ValueError(f"Independent window archive was built for {built}, not {version}: {window_rebuild_hint(version)}; "
                         f"or, to ship the released {built} window unchanged, pass its published "
                         f"{package_name(built)}.zip as {WINDOW_REUSE_OPTION}")


def window_registration(baseline, version, source, *, built=None):
    """Verify the claimed release and checkout before trusting the official Qt baseline. With `built` (an earlier
    release the window archive was built for), the registration is that release's, verified as reused."""
    # The patch groups and window manifest belong to the same content checkout.
    patches = WINDOW_MANIFEST.parents[1] / "patches"
    base = patches / "BASE.md"
    reuse = None
    if built is not None and built != version:
        reuse = window_reuse_registration(WINDOW_MANIFEST.parents[1], built, version)
        version = built
    lock, records = window_source.read_lock(WINDOW_SOURCE_LOCK.read_bytes(), WINDOW_MANIFEST.read_bytes(),
                                           version, base.read_text(encoding="utf-8"))
    series = load(patches / "series.json")
    window_source.check_reused_groups(records, series, version)
    for path in window_source.PATCH_ROOTS:
        record = records[path]
        group = record["patch_group"]
        matched = [entry for entry in series if entry["dir"] == group]
        if (len(matched) != 1 or matched[0].get("repo") != path or matched[0].get("tree") != record["tree"]
                or not (patches / group).is_dir()):
            raise ValueError(f"Independent window patch/source registration differs: {path} ({group}); "
                             f"see {window_source.LOCK_GUIDE}")
    if not baseline:
        raise ValueError("Independent window needs the registered Qt source baseline (--baseline)")
    baseline = Path(baseline)
    expected = read_sums(WINDOW_SOURCES_BASELINE)
    frozen = baseline_sums(baseline)
    qt = {}
    for module in WINDOW_QT_MODULES:
        name = f"{module}-everywhere-src-6.5.3.tar.xz"
        want = expected.get(name)
        if not want or frozen.get(name) != want:
            raise ValueError(f"Independent window source registration has no pinned Qt asset: {name}")
        asset = baseline / "source" / name
        no_links(asset)
        if not asset.is_file() or sha(asset) != want:
            raise ValueError(f"Independent window Qt source is missing or differs from the registered hash: {name}")
        qt[name] = want
    window_source.verify_objects(source, lock, records)
    result = {"lock": lock, "qt_6_5_3": qt}
    if reuse:
        result["reuse"] = reuse
    return result


def verified_window_registration(baseline, pair, version, source, *, output=None, published=None, require_rebuilt=False):
    """The registration of the window archive `pair` for package `version`. An archive built for an earlier release
    is accepted only as an explicit reuse (`published`: the local copy of that release's bundle ZIP)."""
    window_source.check_output_inputs(output, *pair, source, published)
    built = window_archive_version(pair[1])
    reused = (isinstance(version, str) and re.fullmatch(VERSION_PATTERN, version) is not None
              and built is not None and built != version)
    if reused:
        check_window_reuse_request(built, version, published, require_rebuilt)
    elif published:
        raise ValueError(f"{WINDOW_REUSE_OPTION} is only for a window built for an earlier release; this archive was "
                         f"built for {built or version}")
    registration = window_registration(baseline, version, source, built=built if reused else None)
    checked_window_archive(*pair, built if reused else version, registration=registration)
    if reused:
        check_published_window(published, pair[1], registration["reuse"])
    return registration


def window_source_check(args):
    if not args.window_archive or not args.window_manifest:
        raise ValueError("--window-archive and --window-manifest go together")
    verified_window_registration(args.baseline, (args.window_archive, args.window_manifest), args.version,
                                 args.window_source, output=args.output,
                                 published=getattr(args, "window_reuse_package", None),
                                 require_rebuilt=getattr(args, "require_rebuilt_engine", False))
    print("registered")


def check_registered_window(data, registration):
    window_source.check_version(registration["lock"], data["version"])
    qemu = next(p for p in registration["lock"]["projects"] if p["path"] == window_source.QEMU)
    if data["source"]["repo"] != qemu["repo"] or data["source"]["commit"] != qemu["commit"]:
        raise ValueError("Independent window source repo/commit differs from the registered lock")
    record = data["files"].get(WINDOW_SOURCE_MEMBER, {})
    if not 0 < record.get("size", 0) <= 64 * 1024:
        raise ValueError("Independent window source registration lock is missing or too large in the archive")


def check_window_source_member(inp, registration):
    raw = inp.read(64 * 1024 + 1)
    if len(raw) > 64 * 1024:
        raise ValueError("Independent window archive source lock is too large")
    actual = json.loads(raw, object_pairs_hook=checks.strict_json_pairs)
    # JSON formatting may differ, but bool/int equality in Python is not identity.
    if json.dumps(actual, sort_keys=True) != json.dumps(registration["lock"], sort_keys=True):
        count = len(registration["lock"]["projects"])
        raise ValueError(f"Independent window archive source lock differs from the registered {count}-project lock; "
                         f"see {window_source.LOCK_GUIDE}")
    inp.seek(0)


def checked_window_archive(archive, manifest, version, stage=None, *, registration):
    """Stream through the pinned archive, never use ZIP extraction paths."""
    if registration is None:
        raise ValueError("Independent window requires verified source registration")
    raw = Path(manifest).read_bytes()
    descriptor = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=checks.strict_json_pairs)
    if version is None:
        version = descriptor.get("version") if isinstance(descriptor, dict) else None
        if not isinstance(version, str) or not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", version):
            raise ValueError("Invalid independent window manifest version")
    files = checks.check_window_descriptor(descriptor, version)
    check_registered_window(descriptor, registration)
    with Path(archive).open("rb") as stream:
        if (os.fstat(stream.fileno()).st_size != descriptor["archive"]["size"]
                or hashlib.file_digest(stream, "sha256").hexdigest() != descriptor["archive"]["sha256"]):
            raise ValueError("Independent window ZIP size or SHA-256 differs")
        stream.seek(0)
        with zipfile.ZipFile(stream) as z:
            entries = z.infolist()
            if any(e.is_dir() for e in entries):
                raise ValueError("Independent window ZIP contains a directory entry")
            if any(e.flag_bits & 1 for e in entries):
                raise ValueError("Independent window ZIP contains an encrypted entry")
            names = [e.orig_filename for e in entries]
            checks.check_window_paths(names)
            if set(names) != files.keys():
                raise ValueError("Independent window ZIP file list differs from manifest")
            for entry in entries:
                name = entry.orig_filename
                want = files[name]
                mode = stat.S_IFMT(entry.external_attr >> 16)
                if (entry.is_dir() or entry.external_attr & 0x410 or mode not in (0, stat.S_IFREG)
                        or entry.flag_bits & 1 or entry.file_size != want["size"]):
                    raise ValueError(f"Independent window ZIP member is not a regular file of the declared size: {name}")
                with z.open(entry) as inp:
                    if name == WINDOW_SOURCE_MEMBER:
                        check_window_source_member(inp, registration)
                    elif name.startswith("LICENSES/"):
                        checks.check_window_license_text(inp)
                        inp.seek(0)
                        if name == "LICENSES/GPL-2.0.txt":
                            window_source.check_copying(inp, registration["lock"])
                        elif name == "LICENSES/NOTICE.csv":
                            window_source.check_notice(inp, names)
                        inp.seek(0)
                    if stage is None:
                        digest = hashlib.file_digest(inp, "sha256").hexdigest()
                    else:
                        target = stage / name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        h = hashlib.sha256()
                        with target.open("xb") as out:
                            while chunk := inp.read(1 << 20):
                                h.update(chunk)
                                out.write(chunk)
                        digest = h.hexdigest()
                if digest != want["sha256"]:
                    raise ValueError(f"Independent window file SHA-256 differs: {name}")
    if stage is not None:
        (stage / checks.WINDOW_DESCRIPTOR).write_bytes(raw)
    return {"file": checks.WINDOW_PATH, **files[WINDOW_PROGRAM]}, {
        "archive": descriptor["archive"], "manifest_sha256": hashlib.sha256(raw).hexdigest(),
    }


def place_window_archive(archive, manifest, version, emulator, *, registration):
    if registration is None:
        raise ValueError("Independent window requires verified source registration")
    target = emulator / "window"
    no_links(target)
    if target.exists() or (emulator / WINDOW_PROGRAM).exists():
        raise ValueError("Independent window output collides with an existing window")
    with tempfile.TemporaryDirectory(prefix=".window-stage-", dir=emulator) as tmp:
        stage = Path(tmp) / "window"
        stage.mkdir()
        window, runtime = checked_window_archive(archive, manifest, window_built_version(registration, version), stage,
                                                 registration=registration)
        stage.rename(target)
    if reuse := registration.get("reuse"):
        # The package manifest says which published release this unchanged window comes from (checks.py).
        window = {**window, "reuse": dict(reuse)}
        print(f"Independent window: reused unchanged from {reuse['tag']} (built for {reuse['version']}; "
              f"{reuse['package']} SHA-256 {reuse['package_sha256']})")
    return window, runtime


def standalone_window_notices(dest):
    folder = dest / "LICENSES"
    txt = folder / "NOTICE.txt"
    original = txt.read_text(encoding="utf-8-sig")
    lines = [line for line in original.splitlines() if line != "./" + WINDOW_PROGRAM]
    names = ["./window/" + p.relative_to(dest / "sdk/emulator/window").as_posix()
             for p in sorted((dest / "sdk/emulator/window").rglob("*")) if p.is_file()]
    lines += ["", "Independent Fishtank window runtime:",
              "See ./window/LICENSES/NOTICE.txt and NOTICE.csv for the producer's license texts and attributions.",
              "The paired runtime-manifest.json records the source revision, toolchain and protocol.", "", *names]
    txt.write_text("\n".join(lines) + "\n", encoding="utf-8")
    table = folder / "NOTICE.csv"
    rows = list(csv.reader(io.StringIO(table.read_text(encoding="utf-8-sig"))))
    column = rows[0].index("Binaries using the license")
    for row in rows[1:]:
        row[column] = " ".join(x for x in row[column].split(" ") if x != "./" + WINDOW_PROGRAM)
    rows.append(["Independent Fishtank window runtime", "./window/LICENSES/NOTICE.txt",
                 "See producer notices", " ".join(names), "",
                 "Producer license texts and attributions: ./window/LICENSES/NOTICE.txt and NOTICE.csv"])
    table.write_text(render_csv(rows), encoding="utf-8")


def next_only_notices(dest):
    """Prune file references to the omitted SDK, not the reviewed license texts themselves."""
    root = dest / "sdk/emulator"
    notice = dest / "LICENSES/NOTICE.txt"
    rows = (notice.read_text(encoding="utf-8-sig")).splitlines()
    rows = [line for line in rows if not line.startswith("./") or (root / line[2:]).is_file()]
    notice.write_text("\n".join(rows) + "\n", encoding="utf-8")
    table = dest / "LICENSES/NOTICE.csv"
    rows = list(csv.reader(io.StringIO(table.read_text(encoding="utf-8-sig"))))
    column = rows[0].index("Binaries using the license")
    for row in rows[1:]:
        row[column] = " ".join(
            item for item in row[column].split(" ")
            if not item.startswith("./") or (root / item[2:]).is_file()
        )
    table.write_text(render_csv(rows), encoding="utf-8")


def place_qemu_img_manifest(emulator, version):
    # This is a package-owned addition, not an input from the Classic SDK or the frozen donor ZIP.
    if checks.needs_qemu_img_manifest("v" + version):
        copy(HERE / "config" / checks.QEMU_IMG_MANIFEST, emulator / checks.QEMU_IMG_MANIFEST)


def copy_sdk(sdk, dest, version, next_engine=None, next_engine_manifest=None, series_path=None,
             inventory=SDK_INVENTORY, optional_inventory=SDK_INVENTORY_OPTIONAL, *, window_input=None,
             window_registration=None, repository=None, require_rebuilt=False):
    """Check the classic engine against the reviewed inventory (base + optional groups), copy what
    ships to <dest>/sdk/emulator, then add the optional new engine from its ZIP. Returns
    (excluded files, metadata for the manifests); a group is either complete or not there at all."""
    sdk, dest = Path(sdk), Path(dest)
    base, groups, rows = read_inventory(inventory, optional_inventory)
    managed_payload = {rel.removeprefix("sdk/emulator/") for rel in pins.DIRECT["bridge"].values()
                       if rel.startswith("sdk/emulator/resources/")}
    # Ignore bundled copies in older SDKs; their published bytes now come only from the bridge pin.
    base -= managed_payload
    actual = {p.relative_to(sdk).as_posix() for p in sdk.rglob("*") if p.is_file()} - managed_payload
    independent = groups.pop("standalone-window", set())
    check_inventory(actual, base, groups)
    if window_input:
        if window_registration is None:
            raise ValueError("Independent window requires verified source registration")
        if not (next_engine and next_engine_manifest):
            raise ValueError("Independent window needs the Next ZIP and manifest")
        if independent != {"window/" + rel for rel in checks.WINDOW_REQUIRED}:
            raise ValueError("Independent window inventory disagrees with the required runtime")
    removed, meta = [], {}
    for rel in sorted(actual):
        row = rows[rel]
        if (window_input and rel == WINDOW_PROGRAM) or "建议拿掉" in row["结论"] or "可选拿掉" in row["结论"]:
            removed.append(rel)
            continue
        copy(sdk / rel, dest / "sdk/emulator" / rel)
        if rel == WINDOW_PROGRAM:
            meta["window"] = {"file": WINDOW_PROGRAM, "size": (sdk / rel).stat().st_size, "sha256": sha(sdk / rel)}
    if "qemu-img.exe" in actual:
        place_qemu_img_manifest(dest / "sdk/emulator", version)
    if bool(next_engine) != bool(next_engine_manifest):
        raise ValueError("--next-engine and --next-engine-manifest go together")
    if next_engine:
        meta["engine_next"] = place_next_engine(next_engine, next_engine_manifest, version,
                                               dest / "sdk/emulator", series_path, repository=repository,
                                               require_rebuilt=require_rebuilt)
    if window_input:
        meta["window"], meta["window_runtime"] = place_window_archive(
            *window_input, version, dest / "sdk/emulator", registration=window_registration)
    return removed, meta


# Carry the shared disk tool from its checksum-pinned published release. The corresponding source asset is
# required too. A new Classic SDK, its launcher and its build-info snapshot are not inputs to this path.
NEXT_SHARED_RELEASE = "0.53.0"
NEXT_SHARED_ZIP = f"ModAVD-{NEXT_SHARED_RELEASE}-win-x64.zip"
NEXT_SHARED_SOURCES = f"ModAVD-{NEXT_SHARED_RELEASE}-sources.zip"


def next_shared_checksums():
    return read_sums(REPO / "release" / f"{NEXT_SHARED_RELEASE}.SHA256SUMS.txt")


def inspect_published_zip(stream, filename):
    """Check the official asset, using the same open stream for subsequent extraction."""
    expected = next_shared_checksums()[filename]
    if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
        raise ValueError(f"{filename}: SHA-256 differs from the reviewed v{NEXT_SHARED_RELEASE} asset")
    stream.seek(0)
    return zipfile.ZipFile(stream)


def copy_next_shared(args, emulator=None):
    """Copy the shared disk tool and DLLs without importing any Classic or old payload files."""
    with Path(args.next_shared_sources).open("rb") as stream, inspect_published_zip(stream, NEXT_SHARED_SOURCES):
        pass
    with Path(args.next_shared_runtime).open("rb") as stream, inspect_published_zip(stream, NEXT_SHARED_ZIP) as z:
        records = json.loads(z.read(MANIFEST), object_pairs_hook=checks.strict_json_pairs)
        files = records["files"]
        for rel in checks.NEXT_SHARED_DISK_TOOLS:
            member = checks.SDK_EMULATOR + rel
            try:
                info = z.getinfo(member)
            except KeyError as exc:
                raise ValueError(f"Next-only: reviewed donor lacks {member}") from exc
            expected = files.get(member, {})
            if info.is_dir() or info.file_size <= 0 or info.file_size != expected.get("size"):
                raise ValueError(f"Next-only: reviewed donor lacks {member}")
            with z.open(info) as inp:
                if emulator is None:
                    digest = hashlib.file_digest(inp, "sha256").hexdigest()
                else:
                    dest = emulator / rel
                    with dest.open("xb") as target:
                        shutil.copyfileobj(inp, target)
                    digest = sha(dest)
            if digest != expected.get("sha256"):
                raise ValueError(f"Next-only: {member} differs from the donor's manifest")


def next_only_source_registration(args, version=None):
    """Require reviewed inputs and use the registered E33 source gate."""
    if getattr(args, "sdk", None) or getattr(args, "snapshot", None):
        raise ValueError("--next-only does not take a Classic SDK or build-info snapshot")
    explicit_version = getattr(args, "version", None)
    if not explicit_version:
        raise ValueError(f"Independent window requires an explicit numeric release version (--version); "
                         f"see {window_source.LOCK_GUIDE}")
    source = getattr(args, "window_source", None)
    if not source or not Path(source).is_dir():
        raise ValueError("--next-only needs the retained independent window checkout (--window-source)")
    required = ("next_shared_runtime", "next_shared_sources", "next_engine",
                "next_engine_manifest", "window_archive", "window_manifest")
    optional = ("window_reuse_package",) if getattr(args, "window_reuse_package", None) else ()
    for key in required + optional:
        value = getattr(args, key, None)
        if not value or not Path(value).is_file():
            raise ValueError(f"--next-only needs an existing --{key.replace('_', '-')}")
        no_links(value)
        if getattr(args, "output", None) and inside(value, [args.output]):
            raise ValueError(f"--{key.replace('_', '-')} must be outside the output directory")
    return verified_window_registration(args.baseline, (args.window_archive, args.window_manifest),
                                        version or explicit_version, source, output=getattr(args, "output", None),
                                        published=getattr(args, "window_reuse_package", None),
                                        require_rebuilt=getattr(args, "require_rebuilt_engine", False))


def next_only_input_check(args):
    next_only_source_registration(args, args.version)
    copy_next_shared(args)
    print("verified")


def require_published_dual_updater(minimum):
    # The Manager tells users with Classic instances to replace sdk/emulator with this
    # bridge release. Do not allow Next-only bridge versions until that advice is changed.
    tag = "v" + minimum.removeprefix("v")
    asset_name = package_name(tag[1:]) + ".zip"
    try:
        info = json.loads(run("gh", "release", "view", tag, "--repo", "github.com/" + RELEASE_REPO,
                              "--json", "tagName,isDraft,isPrerelease,publishedAt,body,assets"),
                          object_pairs_hook=checks.strict_json_pairs)
        if (not isinstance(info, dict) or info.get("tagName") != tag or info.get("isDraft") is not False
                or not isinstance(info.get("publishedAt"), str) or not info["publishedAt"].strip()):
            raise ValueError("the exact official release is not published")
        if info.get("isPrerelease") is True:
            raise ValueError("the official release is a prerelease; use a stable bridge release")
        if info.get("isPrerelease") is not False:
            raise ValueError("the official release does not provide a valid prerelease status")
        assets = info.get("assets")
        if not isinstance(assets, list) or not all(isinstance(a, dict) for a in assets):
            raise ValueError("invalid release asset listing")
        full = [a for a in assets if a.get("name") == asset_name]
        if (len(full) != 1 or full[0].get("state") != "uploaded" or type(full[0].get("size")) is not int
                or full[0]["size"] <= 0):
            raise ValueError(f"expected one uploaded full Windows package named {asset_name}")
        body = info.get("body")
        if not isinstance(body, str):
            raise ValueError("missing release notes")
        try:
            notes = checks.check_announcement(body, version=tag)
            # Do not let duplicate next_only/version keys silently replace one another.
            first_line = body.splitlines()[0]
            json.loads(first_line[len(checks.MACHINE_PREFIX):-4], object_pairs_hook=checks.strict_json_pairs)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError):
            raise ValueError("the official release notes lack a valid, unambiguous machine-readable line") from None
        if notes.get("next_only") is True:
            raise ValueError("the published full package is Next-only")
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        # Keep child-process stderr and arbitrary release text out of the publish diagnostic.
        detail = "published release lookup failed" if isinstance(exc, (OSError, RuntimeError)) else str(exc)
        raise ValueError(f"Next-only min_updater {tag} must point to a published dual-engine full package: "
                         f"{detail}") from None


def next_only_min_updater_check(args):
    """The release-chain step 0 policy check, before any stage with side effects."""
    if not args.version:
        raise ValueError("Next-only minimum updater verification requires --version")
    checks.check_next_only_update_policy({"next_only": True, "min_updater": args.min_updater},
                                         "v" + args.version)
    require_published_dual_updater(args.min_updater)
    print("verified")


def next_only_release_metadata(args, current, version):
    if current.get("next_only") is not True or not current.get("min_updater"):
        raise ValueError("A Next-only package needs next_only: true and min_updater in its changelog; "
                         "collect with -NextOnly -MinUpdater <version> first")
    checks.check_next_only_update_policy(current, "v" + version)
    require_published_dual_updater(current["min_updater"])
    return {"build": args.build, "series": [], "next_only": True, "min_updater": current["min_updater"]}


def require_dual_engine_policy(current, snapshot):
    """The notes must not announce any Next-only policy for a package assembled with Classic."""
    if "next_only" in current or "next_only" in snapshot:
        raise ValueError("Dual-engine packaging cannot use next_only in the current changelog or snapshot; "
                         "use dual-engine release inputs and changelog, or explicitly select -NextOnly")


def place_next_only_sdk(args, dest, version, registration, data):
    emulator = Path(dest) / "sdk/emulator"
    emulator.mkdir(parents=True)
    copy_next_shared(args, emulator)
    place_qemu_img_manifest(emulator, version)
    _, assets, _ = component_inputs(args)
    copy(assets["bridge"]["modavd-prefetch"], emulator / checks.NEXT_SHARED_PREFETCH)
    series = Path(args.repository) / "patches/series.json"
    engine = place_next_engine(args.next_engine, args.next_engine_manifest, version, emulator, series,
                               repository=args.repository,
                               require_rebuilt=getattr(args, "require_rebuilt_engine", False))
    window, runtime = place_window_archive(args.window_archive, args.window_manifest, version, emulator,
                                           registration=registration)
    entries = {checks.SDK_EMULATOR + p.relative_to(emulator).as_posix(): {"size": p.stat().st_size}
               for p in emulator.rglob("*") if p.is_file()}
    checks.check_next_only({**data, "version": "v" + version, "platform": PLATFORM,
                            "engine_next": engine, "window": window}, entries)
    return {"engine_next": engine, "window": window, "window_runtime": runtime, "window_sources": registration}


def owned(args, create=False):
    no_links(args.output)
    marker = Path(args.output) / ".modavd-release.json"
    expected = {"owner": "modavd-release-v1", "path": str(Path(args.output).resolve()), "build": args.build}
    if create:
        save(marker, expected)
    elif load(marker) != expected:
        raise ValueError("Output ownership marker differs; refusing deletion")


# tiann/KernelSU kernel/LICENSE at v3.3.2, also ModAVDKernelSU LICENSES/GPL-2.0-only.txt.
KSU_GPL2 = "GPL-2.0-only.txt"
KSU_LICENSES = {KSU_GPL2: "8177f97513213526df2cf6184d8ff986c675afb514d4e68a404010521b880643",
                "GPL-3.0.txt": LGPL_TEXTS["GPL-3.0.txt"]}


def check_ksu_licenses(files):
    for name, digest in KSU_LICENSES.items():
        if name not in files:
            raise FileNotFoundError(f"KernelSU: missing LICENSES/{name}")
        if hashlib.sha256(files[name].replace(b"\r\n", b"\n")).hexdigest() != digest:
            raise ValueError(f"KernelSU: incorrect full license text in LICENSES/{name}")


def ksu_sources(profile):
    source = f"https://github.com/tiann/KernelSU/tree/v{profile['version']}"
    ko = profile["files"]["kernelsu.ko"]
    if custom_ksu_module(ko):
        fork = f"https://github.com/{KERNELSU_REPO}/tree/{ko['tag']}"
        return source, f"Module build and targets.json: {fork}\nPatches: {fork}/patches"
    return source, f"Unmodified upstream module: {ko['url']}"


def ksu_sources_text(profile):
    source, module = ksu_sources(profile)
    text = f"\nKernelSU (ksuinit, ksud, kernelsu.ko): {source}\n{module}\n"
    if "manager.apk" in profile["files"]:
        text += f"KernelSU Manager (manager.apk): {source}/manager/\n"
    return text


def ksu_notices(profile):
    source, module = ksu_sources(profile)
    directory = profile["directory"].removeprefix("sdk/emulator/")

    def render(ext):
        template = (HERE / f"config/notice-kernelsu-next.{ext}").read_text(encoding="utf-8")
        if "manager.apk" in profile["files"]:
            extra = (HERE / f"config/notice-kernelsu-manager.{ext}").read_text(encoding="utf-8")
            if ext == "csv":
                header, extra = extra.split("\n", 1)
                if header != template.split("\n", 1)[0]:
                    raise ValueError("config/notice-kernelsu-manager.csv: header differs from notice-kernelsu-next.csv")
            else:
                extra = "\n" + extra
            template += extra
        return template.format(directory=directory, source=source, version=profile["version"],
                               module=module if ext == "txt" else module.replace("\n", " "))

    return render("txt"), render("csv")


def check_ksu_file(path, record):
    if not path.is_file():
        raise FileNotFoundError(f"KernelSU: missing {path}")
    if path.stat().st_size != record["size"]:
        raise ValueError(f"KernelSU: {path} size differs (expected {record['size']} bytes)")
    if sha(path) != record["sha256"]:
        raise ValueError(f"KernelSU: {path} SHA-256 differs (expected {record['sha256']})")


def ksu_input(args, record, *, allow_next_dir=True):
    local = getattr(args, "kernelsu_next_dir", None) if allow_next_dir else None
    if local:
        path = pins.check_path(Path(local) / record["name"])
    else:
        root, offline = pins.input_root(args)
        # Explicit historical fixture overrides remain valid. A cache populated by
        # fetch-components is also a complete, transport-independent offline input.
        override = pins.check_path(root / "kernelsu-profile" / record["tag"] / record["asset"]) if offline else None
        if override is not None and override.is_file():
            path = override
        else:
            path = pins.ensure_assets(root, "kernelsu", ksu_cache_pin(record),
                                      dynamic=(record["asset"],), offline=offline)[record["asset"]]
    # The pinned Manager profile protects the bytes its installed runtime consumes.
    check_ksu_file(path, record)
    return path


def verify_classic_stock_module(args, record):
    try:
        return ksu_input(args, record, allow_next_dir=False)
    except (FileNotFoundError, ValueError) as exc:
        if not isinstance(exc, FileNotFoundError) and "HTTP 404" not in str(exc):
            raise
        pin = ksu_cache_pin(record)
        cache = "（离线缓存缺失时先补齐缓存）" if getattr(args, "components_dir", None) else ""
        raise ValueError(f"{exc}; Classic stock KernelSU LKM 必须来自 {pin['repo']} {pin['tag']} 的原附件 "
                         f"{record['asset']}：镜像没有时请先镜像该附件{cache}，不使用别的模块代替。") from None


NEXT_BRIDGE_DIR = f"sdk/emulator/{ENGINE_NEXT}/bridge-next"
NEXT_BRIDGE_NAMES = ("libmodavd_bridge.so", "libmodavd_gate_next.so")


def check_next_bridge_file(path, record):
    if path.is_symlink() or not path.is_file() or path.stat().st_size != record["size"] or sha(path) != record["sha256"]:
        raise ValueError(f"Next bridge: missing, linked, or wrong size/SHA-256: {path.name}")


def fill_bridge_source(text, bridge):
    return text.replace("{{BRIDGE_TAG}}", bridge["tag"]).replace("{{BRIDGE_COMMIT}}", bridge["commit"])


def bridge_notices(bridge):
    return tuple(fill_bridge_source((HERE / f"config/notice-bridge-next.{ext}").read_text(encoding="utf-8"), bridge)
                 for ext in ("txt", "csv"))


def check_bundled_digitalis(tree, own):
    part = own.get("digitalis")
    wanted = selected_digitalis_digest((own["manager"]["repo"], own["manager"]["commit"])) if part else None
    digitalis.verify_tree(tree, part, wanted)
    if part:
        txt, row = digitalis.notices(part)
        for folder in ("LICENSES", "sdk/emulator"):
            notice = (tree / folder / "NOTICE.txt").read_text(encoding="utf-8-sig")
            rows = csv.reader(io.StringIO((tree / folder / "NOTICE.csv").read_text(encoding="utf-8-sig")))
            if txt.rstrip() not in notice or row not in rows:
                raise ValueError(f"{folder}: missing Digitalis attribution")


def check_bundled_bridge(tree, own):
    path = tree / NEXT_BRIDGE_DIR
    if not (profile := own.get("bridge_next")):
        if path.exists() or path.is_symlink():
            raise ValueError("Next bridge: undeclared package files")
        return
    if set(profile) != set(NEXT_BRIDGE_NAMES):
        raise ValueError("snapshot.json: own.bridge_next must describe exactly two files")
    if (path.is_symlink() or not path.is_dir() or
            {p.name for p in path.iterdir()} != set(NEXT_BRIDGE_NAMES)):
        raise ValueError("Next bridge: expected exactly two files")
    for name, record in profile.items():
        check_next_bridge_file(path / name, record)
    txt, table = bridge_notices(own["bridge"])
    rows = list(csv.reader(io.StringIO(table)))[1:]
    for folder in ("LICENSES", "sdk/emulator"):
        notice = (tree / folder / "NOTICE.txt").read_text(encoding="utf-8-sig")
        csv_rows = list(csv.reader(io.StringIO((tree / folder / "NOTICE.csv").read_text(encoding="utf-8-sig"))))
        if txt.rstrip() not in notice or not all(row in csv_rows for row in rows):
            raise ValueError(f"{folder}: missing Next bridge notices")


def check_bundled_ksu(tree, own):
    manager = own["manager"]
    profile = next_ksu_profile(manager["repo"], manager["commit"])
    if profile != own.get("kernelsu_next"):
        raise ValueError(f"snapshot.json: own.kernelsu_next differs from {NEXT_KSU_PROFILE}")
    directory = tree / profile["directory"]
    if "manager.apk" not in profile["files"] and (directory / "manager.apk").exists():
        raise ValueError("KernelSU: manager.apk not declared by the manager profile")
    for name, record in profile["files"].items():
        check_ksu_file(directory / name, record)
    licenses = tree / "LICENSES"
    check_ksu_licenses({n: (licenses / n).read_bytes() for n in KSU_LICENSES})
    txt, csv_text = ksu_notices(profile)
    if txt.strip() not in (licenses / "NOTICE.txt").read_text(encoding="utf-8-sig"):
        raise ValueError("KernelSU: missing or incorrect NOTICE.txt entry")
    rows = list(csv.reader(io.StringIO((licenses / "NOTICE.csv").read_text(encoding="utf-8-sig"))))
    if any(row not in rows for row in list(csv.reader(io.StringIO(csv_text)))[1:]):
        raise ValueError("KernelSU: missing or incorrect NOTICE.csv entry")


def assemble(args):
    out = Path(args.output)
    next_only = getattr(args, "next_only", False)
    version = public_version(args)
    number = build_number(args.build)
    current = read_changelog(args.changelog, version, number)[0]
    if next_only:
        data = next_only_release_metadata(args, current, version)
    else:
        data = load(args.snapshot)
        require_dual_engine_policy(current, data)
    require_next_bridge_hold(args, current)
    own = checked_sources(args)
    reason = getattr(args, "minor_reason", "").strip()
    if reason:
        print(f"进第二位的理由：{reason}")
    major_reason = getattr(args, "major_reason", "").strip()
    if major_reason:
        print(f"进主版本的理由：{major_reason}")
    if next_only:
        no_links(out)
        registration = next_only_source_registration(args, version)
        require_window_manager(own)
        window_input = args.window_archive, args.window_manifest
        dest = out / "release" / package_name(version)
        if dest.exists():
            raise ValueError(f"{dest} already exists; use a clean owned output")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".next-only-", dir=dest.parent) as tmp:
            stage = Path(tmp) / "sdk"
            optional = place_next_only_sdk(args, stage, version, registration, data)
            stage.rename(dest)
        data.update(version=version, patch=checks.version_key("v" + version)[2],
                    upstream=optional["engine_next"]["version"], min_automas=current["min_automas"], own=own,
                    packages=release_records.release_packages(version), **optional)
        if reason:
            data["minor_reason"] = reason
        if major_reason:
            data["major_reason"] = major_reason
        save(out / "snapshot.json", data)
        removed, name = [], package_name(version)
    else:
        window_input = standalone_window_args(args, data)
        registration = (verified_window_registration(args.baseline, window_input, version,
                                                     getattr(args, "window_source", None), output=out,
                                                     published=getattr(args, "window_reuse_package", None),
                                                     require_rebuilt=getattr(args, "require_rebuilt_engine", False))
                        if window_input else None)
        if registration is not None:
            require_window_manager(own)
            data["window_sources"] = registration
        # Later steps take the public version and the public sources from the output copy of the snapshot.
        data.update(version=version, patch=checks.version_key("v" + version)[2], upstream=sdk_upstream(args.sdk), min_automas=current["min_automas"],
                    own=own, packages=release_records.release_packages(version))
        if reason:
            data["minor_reason"] = reason
        if major_reason:
            data["major_reason"] = major_reason
        save(out / "snapshot.json", data)
        sdk = Path(args.sdk) / "emulator"
        name = package_name(version)
        dest = out / "release" / name
        repo = getattr(args, "repository", None)
        removed, optional = copy_sdk(sdk, dest, version, getattr(args, "next_engine", None),
                                     getattr(args, "next_engine_manifest", None),
                                     Path(repo) / "patches/series.json" if repo else None,
                                     repository=repo, require_rebuilt=getattr(args, "require_rebuilt_engine", False),
                                     **({"window_input": window_input, "window_registration": registration} if window_input else {}))
        if optional:
            data.update(optional)
            # The snapshot later steps read carries what the optional groups added, as the manifest does.
            save(out / "snapshot.json", data)
    (out / "removed-files.txt").write_text("\n".join(sorted(removed)) + "\n", encoding="utf-8")
    records, assets, _ = component_inputs(args)
    copy_public_files(own, next(iter(assets["manager"].values())), dest)
    stage_component_files(args, own, dest, assets)
    (dest / "LICENSES").mkdir(exist_ok=True)
    profile = own.get("kernelsu_next")
    if profile:
        for name, record in profile["files"].items():
            copy(ksu_input(args, record), dest / profile["directory"] / name)
    for filename, content in package_licenses(args.package, own.get("launcher"), own).items():
        (dest / "LICENSES" / filename).write_bytes(content)
    # The reviewed P3 texts say "37.2.10-mas30": the folder name becomes ModAVD-<version>-<platform>, the product
    # name the new version; the build ID and manifest names become this build's (mas-41 / manifest-mas41.xml, from
    # 0.42 0.42.0 / manifest-0.42.0.xml).
    for text in (dest / "LICENSES").glob("NOTICE.*"):
        content = text.read_text(encoding="utf-8-sig").replace("ModAVD-37.2.10-mas30", name).replace("37.2.10-mas30", version)
        content = content.replace("mas-30", pkg_build_id(number)).replace("mas30", args.build)
        text.write_text(content, encoding="utf-8")
    extend_texts(dest, own["manager"]["go"], kernelsu=profile, bridge=own.get("bridge_next"), bridge_source=own["bridge"],
                 digitalis_part=own.get("digitalis"))
    if profile:
        check_bundled_ksu(dest, own)
    if window_input:
        standalone_window_notices(dest)
    if next_only:
        next_only_notices(dest)
    check_notice_coverage(dest)
    for name0 in ["NOTICE.txt", "NOTICE.csv"]:
        copy(dest / "LICENSES" / name0, dest / "sdk/emulator" / name0)
    check_bundled_bridge(dest, own)
    check_bundled_digitalis(dest, own)
    data["components"] = component_manifest(dest, own, records, next_only=next_only)
    resolution = getattr(args, "resolved_components", None)
    if not resolution and getattr(args, "components_dir", None):
        resolution = Path(args.components_dir) / pins.RESOLVED_NAME
    if resolution:
        data["component_resolution_sha256"] = sha(resolution)
    save(out / "snapshot.json", data)
    write_manifest(dest, data)
    # The full package is this finished tree plus the files staged here, so its manifest is the same file.
    stage_community(own, assets, full_package_folder(out, data))
    print(f"Assembled {sum(p.is_file() for p in dest.rglob('*'))} files including {MANIFEST}; excluded {len(removed)}; "
          f"{describe_sources(own)}")


def check_component_notice_preflight(notice, own):
    names = {line.removeprefix("(package root) ") for text in [notice, NOTICE_ADDITIONS.read_text(encoding="utf-8")]
             for line in text.splitlines() if line.startswith("(package root) ")}
    for rel in component_package_files(own):
        if not rel.startswith(("sdk/", "LICENSES/")) and rel not in names:
            raise ValueError(f"LICENSES/NOTICE.txt has no entry for {rel}")
    community_notice(own)


def component_package_files(own):
    return [*MODAVD_FILES.values(), *pins.DIRECT["extras"].values(), *pins.DIRECT["ime"].values(),
            "components/" + own["launcher"]["filename"], pins.INSTALLER_TARGET]


def bridge_payload_paths(own, *, next_only):
    for asset, rel in pins.DIRECT["bridge"].items():
        if rel.startswith(NEXT_BRIDGE_DIR + "/"):
            if not own.get("bridge_next"):
                continue
        elif next_only and asset != "modavd-prefetch":
            continue
        yield asset, rel


def stage_component_files(args, own, dest, assets):
    if part := own.get("digitalis"):
        name, _ = pins.required_names("digitalis", part["tag"])
        digitalis.stage(assets["digitalis"][name], part, dest)
    groups = {name: pins.DIRECT[name] for name in ("extras", "ime")}
    groups["launcher"] = {own["launcher"]["filename"]: "components/" + own["launcher"]["filename"]}
    groups["installerx"] = {own["installer"]["asset"]: pins.INSTALLER_TARGET}
    groups["bridge"] = dict(bridge_payload_paths(own, next_only=getattr(args, "next_only", False)))
    for group, files in groups.items():
        for name, rel in files.items():
            target = dest / rel
            if target.exists() or target.is_symlink():
                # Next-only staging copied prefetch before checking the required runtime layout.
                if not (getattr(args, "next_only", False) and rel == "sdk/emulator/" + checks.NEXT_SHARED_PREFETCH
                        and target.is_file() and not target.is_symlink() and sha(target) == sha(assets[group][name])):
                    raise ValueError(f"Component payload destination is occupied: {rel}")
            else:
                copy(assets[group][name], target)
            if group == "bridge" and rel.startswith(NEXT_BRIDGE_DIR + "/"):
                check_next_bridge_file(target, own["bridge_next"][Path(rel).name])


def component_manifest(dest, own, records, *, next_only=False):
    """The runtime manifest associates exact shipped bytes with their release's provenance."""
    files = {
        "manager": tuple(MODAVD_FILES.values()), "extras": tuple(pins.DIRECT["extras"].values()),
        "ime": tuple(pins.DIRECT["ime"].values()), "launcher": ("components/" + own["launcher"]["filename"],),
        "bridge": tuple(rel for _, rel in bridge_payload_paths(own, next_only=next_only)),
        "installerx": (pins.INSTALLER_TARGET,),
    }
    if part := own.get("digitalis"):
        files["digitalis"] = tuple(f"{digitalis.DIRECTORY}/{name}" for name in part["files"])
    version_codes = {name: own["installer" if name == "installerx" else name]["version_code"] for name in pins.APK_COMPS}
    manifest = {}
    for name, paths in files.items():
        record = records[name]
        entry = {"repo": record["repo"], "version": record["tag"].removeprefix("v"), "files": {}}
        if name in version_codes:
            entry["version_code"] = version_codes[name]
        for rel in sorted(paths):
            path = dest / safe_rel(rel)
            entry["files"][rel] = {"size": path.stat().st_size, "sha256": sha(path)}
        manifest[name] = entry
    return manifest


def copy_public_files(own, manager, dest):
    """Into the package tree `dest`: the bundled script, byte for byte from package/ at the recorded ModAVD commit,
    and the programs from the manager ZIP (both checked by public_sources)."""
    scripts = {"tools/" + n: n for n in PACKAGE_TOOLS}
    for rel, name in scripts.items():
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        (dest / rel).write_bytes(run("git", "-C", own["modavd"]["repo"], "--no-optional-locks", "cat-file", "blob",
                                     f"{own['modavd']['commit']}:package/{name}"))
    with zipfile.ZipFile(manager) as z:
        for built, rel in MODAVD_FILES.items():
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            (dest / rel).write_bytes(z.read(built))

def package_licenses(package, launcher, own=None):
    """Prepare the same LICENSES for preflight and assembly without editing the reviewed input package."""
    files = {f.name: f.read_bytes() for f in (Path(package) / "LICENSES").iterdir() if f.is_file()}
    if (own or {}).get("kernelsu_next"):
        if KSU_GPL2 not in files:
            source = own.get("kernelsu_next_module") or own["kernelsu"]
            files[KSU_GPL2] = run("git", "-C", source["repo"], "cat-file", "blob",
                                  f"{source['commit']}:LICENSES/{KSU_GPL2}")
        check_ksu_licenses(files)
    if not launcher:
        return files

    def normalized(name):
        return files[name].decode("utf-8-sig").replace("\r\n", "\n")

    mit = git(launcher["repo"], "show", f"{launcher['commit']}:LICENSE").replace("\r\n", "\n") + "\n"
    if hashlib.sha256(mit.encode()).hexdigest() != LAUNCHER_MIT:
        raise ValueError("ModAVDLauncher LICENSE changed: review the MIT notice before packaging")
    apk = launcher["filename"]
    title = "ModAVD app list launcher " + launcher["version"]
    url = "https://github.com/ModAVD/ModAVDLauncher"
    upstream = "https://github.com/alexeygrigorev/android-app-list"
    license_name = "app-list-LICENSE.txt"
    entry = f"""Notices for file(s):
(package root) components/{apk}
The notices is included for the library: {title}

===========================================================
[ModAVD]
components/{apk} is the home screen for ModAVD's Android
guest. It displays a grid of apps over a background drawn by the launcher.
It uses only the Android SDK and contains no third-party libraries.
Source code: {url}
Based on android-app-list by Alexey Grigorev:
{upstream}
The MIT license follows and is also in LICENSES\\{license_name}.

{mit}"""
    row = render_csv([[title, url + "/blob/main/LICENSE", "MIT", "(package root) components/" + apk, url,
                       f"Based on {upstream}. Uses only the Android SDK. Full license text in LICENSES\\{license_name}."]])
    text, table = normalized("NOTICE.txt"), normalized("NOTICE.csv")
    legacy = "uLauncher-LICENSE.txt"
    if legacy in files:
        old = normalized(legacy)
        if license_name in files or hashlib.sha256(old.encode()).hexdigest() != LEGACY_LAUNCHER_MIT:
            raise ValueError(f"Unexpected or mixed launcher licenses in LICENSES/{legacy}")
        old_entry = LEGACY_LAUNCHER_NOTICE + old
        if text.count(old_entry) != 1 or table.count(LEGACY_LAUNCHER_ROW) != 1:
            raise ValueError("Expected exactly one reviewed µLauncher entry in NOTICE.txt and NOTICE.csv")
        text = text.replace(old_entry, entry)
        table = table.replace(LEGACY_LAUNCHER_ROW, row)
        del files[legacy]
        files[license_name] = mit.replace("\n", "\r\n").encode()
    elif license_name not in files or normalized(license_name) != mit:
        raise ValueError(f"Missing or incorrect LICENSES/{license_name}")
    # Also validate inputs whose launcher notice was already updated by the package maintainer.
    for name, content, expected in (("NOTICE.txt", text, entry), ("NOTICE.csv", table, row)):
        if (content.count(expected) != 1 or content.count("(package root) components/com.modavd.applist_") != 1
                or "de.jrpie.android.launcher" in content):
            raise ValueError(f"{name}: expected exactly one matching ModAVDLauncher entry and no µLauncher")
        files[name] = content.encode()
    return files


def render_csv(rows):
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)  # as p3/gen_notice.py wrote it
    return buf.getvalue()


def next_distribution_notices(dest):
    """Add package NOTICE entries and bundle verbatim license texts for shipped Next files."""
    engine = dest / "sdk/emulator" / ENGINE_NEXT
    if not (engine / ENGINE_MARKER_FILES[1]).is_file():
        return "", []
    if not (engine / ENGINE_CODEC_FILE).is_file():
        raise ValueError(f"New engine: {ENGINE_CODEC_FILE} is missing; find the file FFmpeg and x264 are linked into "
                         "and update ENGINE_CODEC_FILE, package/LICENSES/NOTICE.txt and THIRD_PARTY.md")
    next_sources = next_source_support()
    lock = next_sources.load_lock()
    firmware = lock["components"]["firmware"]
    offer = "https://github.com/ModAVD/ModAVD/blob/main/tools/pubrel/NEXT-SOURCE-OFFER.md"
    entries = [
        ("Windows Next QEMU (FFmpeg and x264 linked)", "GPL-2.0-or-later", (ENGINE_CODEC_FILE,),
         "https://www.gnu.org/licenses/old-licenses/gpl-2.0.html", offer, ("FFmpeg-x264-GPL-2.0.txt",),
         "FFmpeg, built with its GPL parts and libx264, and x264 are linked statically into this module of the new "
         "engine's QEMU. Both are licensed under GPL-2.0-or-later. QEMU also contains files licensed under GPL-2.0 "
         "only, so QEMU together with this module is distributed as a whole under version 2 of the GPL. "
         "See SOURCES.txt sections for Next and its third-party sources. Individual upstream notices remain applicable."),
    ]
    for name, key, license_name, license_files, link in (
        ("SeaBIOS 1.17.0", "seabios", "LGPL-3.0 (SeaBIOS)", ("SeaBIOS-LGPL-3.0.txt", "SeaBIOS-GPL-3.0.txt"),
         "https://www.gnu.org/licenses/lgpl-3.0.html"),
        ("iPXE EFI ROMs", "ipxe", "GPL-2.0 with applicable UBDL and file-specific terms",
         ("iPXE-GPL-2.0.txt", "iPXE-UBDL.txt"), "https://ipxe.org/licence"),
    ):
        files = tuple("share/qemu/" + n for n, record in lock["firmware"].items()
                      if record["source"] == key and (engine / "share/qemu" / n).is_file())
        if files:
            component = firmware[key]
            entries.append((name, license_name, files, link, component["upstream"], license_files,
                            f"Source commit: {component['commit']}. See the applicable license texts."))
    txt, md, rows = [], [], []
    for name, license_name, files, link, source, license_files, note in entries:
        for filename in license_files:
            checked = next_sources.checked_file(HERE / "config/next-notice-licenses", filename, lock["notice_licenses"][filename])
            content = checked.read_bytes()
            target = dest / "LICENSES" / filename
            if target.exists():
                if target.read_bytes() != content:
                    raise ValueError(f"Next license text would overwrite a different file: {filename}")
            else:
                target.write_bytes(content)
        file_list = [f"./{ENGINE_NEXT}/{n}" for n in files]
        references = " ".join(f"LICENSES/{n}" for n in license_files)
        txt.extend(["", "Notices for file(s):", *file_list, f"The notices is included for the library: {name}",
                    f"License: {license_name}; full texts: {references}.", f"Source: {source}", note, ""])
        md.extend([f"### {name}", "", "Files: " + ", ".join(f"`{n}`" for n in files) + ".", "", note, "", "License texts: " +
                   ", ".join(f"[{n}](../../../LICENSES/{n})" for n in license_files) + ".", "", f"Source: {source}", ""])
        rows.append([name, link, license_name, " ".join(file_list), source, f"{note} Full texts: {references}."])
    notice = engine / "notice.md"
    original = notice.read_text(encoding="utf-8-sig") if notice.is_file() else "# Open Source Software Notices\n"
    heading = "## ModAVD Windows Next distribution"
    if heading in original:
        raise ValueError("Next engine notice already contains the package distribution section")
    libraries = engine_notices.render(original, engine, engine_notices.load_registry())
    notice.write_text(original.rstrip() + "\n\n" + heading + "\n\n" + "\n".join(md) + "\n" + libraries, encoding="utf-8")
    return "\n".join(txt) + "\n", rows


def extend_texts(dest, go, kernelsu=None, bridge=None, *, bridge_source, digitalis_part=None):
    """Bring the P3-reviewed NOTICE.txt / NOTICE.csv up to what this package ships: ICON_NOTICE_EDITS
    (and the icon entry's name and note in NOTICE.csv), SCRIPT_NOTICE_EDITS (and SCRIPT_CSV_LICENSE), NOTICE_GONE_FILES out of their entries, NOTICE_MORE_FILES into entries already there, config/notice-additions.* at the end of Part 2
    (`go`: the Go version the manager was built with). Every anchor has to be there exactly once."""
    def fill(text):
        return fill_bridge_source(text.replace("{{GO_VERSION}}", go), bridge_source)
    path = dest / "LICENSES/NOTICE.txt"
    text = path.read_text(encoding="utf-8-sig")
    for old, new in ICON_NOTICE_EDITS + SCRIPT_NOTICE_EDITS:
        if text.count(old) != 1:
            raise ValueError(f"NOTICE.txt: the passage {old.strip().splitlines()[0]!r} not found exactly once")
        text = text.replace(old, new)
    for lib, files in NOTICE_GONE_FILES.items():
        anchor = f"\nThe notices is included for the library: {lib}\n"
        if text.count(anchor) != 1:
            raise ValueError(f"NOTICE.txt: entry {lib!r} not found exactly once")
        for name in files:
            # the entry's own file list: from its "Notices for file(s):" line to its anchor
            end = text.index(anchor)
            start = text.rfind("\nNotices for file(s):\n", 0, end)
            line = f"\n{name}\n"
            if start < 0 or text.count(line) != 1 or not start < text.index(line) < end:
                raise ValueError(f"NOTICE.txt: {name!r} not found exactly once in entry {lib!r}")
            text = text.replace(line, "\n")
    for lib, files in NOTICE_MORE_FILES.items():
        anchor = f"\nThe notices is included for the library: {lib}\n"
        if text.count(anchor) != 1:
            raise ValueError(f"NOTICE.txt: entry {lib!r} not found exactly once")
        text = text.replace(anchor, "\n" + "\n".join(files) + anchor)
    part3 = list(re.finditer(r"^#{20,}\n# PART 3\. ", text, re.M))
    if len(part3) != 1:
        raise ValueError("NOTICE.txt: the Part 3 heading not found exactly once")
    additions = fill(NOTICE_ADDITIONS.read_text(encoding="utf-8")).rstrip("\n") + "\n\n"
    if kernelsu:
        ksu_txt, ksu_csv = ksu_notices(kernelsu)
        additions += ksu_txt.rstrip("\n") + "\n\n"
    if bridge:
        bridge_txt, bridge_csv = bridge_notices(bridge_source)
        additions += bridge_txt.rstrip("\n") + "\n\n"
    next_txt, next_rows = next_distribution_notices(dest)
    if digitalis_part:
        digitalis_txt, digitalis_row = digitalis.notices(digitalis_part)
        additions += digitalis_txt.rstrip("\n") + "\n\n"
        next_rows.append(digitalis_row)
    path.write_text(text[:part3[0].start()] + additions + next_txt + text[part3[0].start():], encoding="utf-8")

    path = dest / "LICENSES/NOTICE.csv"
    original = path.read_text(encoding="utf-8-sig")
    rows = list(csv.reader(io.StringIO(original)))
    if render_csv(rows) != original:
        raise ValueError("NOTICE.csv does not read back the way it was written; refusing to rewrite it")
    name_col, files_col = rows[0].index("External Library Name"), rows[0].index("Binaries using the license")
    hits = [r for r in rows[1:] if r[name_col] == ICON_ENTRY_OLD]
    if len(hits) != 1:
        raise ValueError(f"NOTICE.csv: entry {ICON_ENTRY_OLD!r} not found exactly once")
    hits[0][name_col], hits[0][rows[0].index("ModAVD note")] = ICON_ENTRY, ICON_CSV_NOTE
    license_col = rows[0].index("License Name")
    hits = [r for r in rows[1:] if r[license_col] == SCRIPT_CSV_LICENSE[0]]
    if len(hits) != 1:
        raise ValueError(f"NOTICE.csv: license {SCRIPT_CSV_LICENSE[0]!r} not found exactly once")
    hits[0][license_col] = SCRIPT_CSV_LICENSE[1]
    for lib, files in NOTICE_GONE_FILES.items():
        hits = [r for r in rows[1:] if r[name_col] == lib]
        if len(hits) != 1:
            raise ValueError(f"NOTICE.csv: entry {lib!r} not found exactly once")
        # the field is the names joined by single spaces, and a "(package root) <path>" name has a space of its own
        field = " " + hits[0][files_col] + " "
        for name in files:
            if field.count(f" {name} ") != 1:
                raise ValueError(f"NOTICE.csv: {name!r} not found exactly once in entry {lib!r}")
            field = field.replace(f" {name} ", " ")
        hits[0][files_col] = field[1:-1]
    for lib, files in NOTICE_MORE_FILES.items():
        hits = [r for r in rows[1:] if r[name_col] == lib]
        if len(hits) != 1:
            raise ValueError(f"NOTICE.csv: entry {lib!r} not found exactly once")
        hits[0][files_col] += " " + " ".join(files)
    added = list(csv.reader(io.StringIO(fill(NOTICE_ADDITIONS_CSV.read_text(encoding="utf-8")))))
    if added[0] != rows[0]:
        raise ValueError("config/notice-additions.csv: header differs from NOTICE.csv")
    if kernelsu:
        more = list(csv.reader(io.StringIO(ksu_csv)))
        if more[0] != rows[0]:
            raise ValueError("config/notice-kernelsu-next.csv: header differs from NOTICE.csv")
        added += more[1:]
    if bridge:
        more = list(csv.reader(io.StringIO(bridge_csv)))
        if more[0] != rows[0]:
            raise ValueError("config/notice-bridge-next.csv: header differs from NOTICE.csv")
        added += more[1:]
    path.write_text(render_csv(rows + added[1:] + next_rows), encoding="utf-8")


def check_notice_coverage(dest):
    """NOTICE.txt names files outside sdk/ as "(package root) <path>" and bundled ModAVD resources and
    KernelSU files as "./<path>" relative to sdk/emulator/. License texts are excepted. The other
    way round, every "(package root) <path>" is a file of the package. Runs before the manifest exists."""
    notice = (dest / "LICENSES/NOTICE.txt").read_text(encoding="utf-8-sig")
    named = set(re.findall(r"^\(package root\) (.+)$", notice, re.M))
    named_sdk = set(re.findall(r"^\./(.+)$", notice, re.M))
    gone = sorted(n for n in named if not (Path(dest) / n).is_file())
    if gone:
        raise ValueError("LICENSES/NOTICE.txt names files the package does not have: " + ", ".join(gone))
    missing = []
    for p in sorted(Path(dest).rglob("*")):
        rel = p.relative_to(dest).as_posix()
        if not p.is_file() or rel == MANIFEST or (rel.startswith("LICENSES/") and rel not in ("LICENSES/NOTICE.txt", "LICENSES/NOTICE.csv")):
            continue
        if rel.startswith("sdk/"):
            sub = rel.removeprefix("sdk/emulator/")
            if sub.startswith(("resources/modavd/", f"{ENGINE_NEXT}/kernelsu/", f"{ENGINE_NEXT}/bridge-next/", f"{ENGINE_NEXT}/digitalis/", "window/")) and sub not in named_sdk:
                missing.append(rel)
        elif rel not in named:
            missing.append(rel)
    if missing:
        raise ValueError("LICENSES/NOTICE.txt has no entry for: " + ", ".join(missing))


def write_manifest(tree, data):
    """Per-file size and SHA-256 of the package; the updater checks the installed result against it."""
    files = {}
    for p in sorted(Path(tree).rglob("*")):
        rel = p.relative_to(tree).as_posix()
        if p.is_file() and rel != MANIFEST:
            files[rel] = {"size": p.stat().st_size, "sha256": sha(p)}
    manifest = {"schema": 1, "version": "v" + data["version"], "build": build_number(data["build"]),
                "upstream": data["upstream"], "platform": PLATFORM, "min_automas": data["min_automas"], "files": files}
    # Optional groups: absent from a package that does not carry them, so its manifest is as before.
    for key in ("engine_next", "window", "components"):
        if data.get(key):
            manifest[key] = data[key]
    if data.get("next_only"):
        manifest.update(next_only=True, min_updater=data["min_updater"])
    save(Path(tree) / MANIFEST, manifest)
    checks.check_manifest(tree)


def map_files(root):
    return {p.relative_to(root).as_posix(): sha(p) for p in root.rglob("*") if p.is_file()}


def release_repository(value, protected=()):
    """The ModAVD release checkout, refused inside any of `protected` (source, backup and production
    locations: --protect, which release.ps1 fills from -EmuSrc, -Sdk and ProtectedRoots of the local configuration)."""
    repo = Path(value).resolve()
    hit = inside(repo, protected)
    if hit:
        raise ValueError(f"Refusing manifest writes in source, backup or production locations ({hit})")
    if not (repo / ".git").exists() or not (repo / "patches/BASE.md").is_file():
        raise ValueError("Repository must be an existing ModAVD checkout with patches/BASE.md")
    if "ModAVD" not in (repo / "README.md").read_text(encoding="utf-8-sig"):
        raise ValueError("Repository README does not identify ModAVD")
    return repo


def zip_members(archive, prefix):
    """SHA-256 of every file entry, keyed by its path below `prefix` ("" for a ZIP without a top-level folder)."""
    got = {}
    with zipfile.ZipFile(archive) as z:
        for e in z.infolist():
            # ZipInfo.filename normalizes backslashes on Windows; orig_filename preserves raw separators.
            path = e.orig_filename
            safe_rel(path)
            if not path.startswith(prefix):
                raise ValueError(f"Wrong ZIP top level: {path}")
            if any(ord(c) > 127 for c in path) and not e.flag_bits & 0x800:
                raise ValueError(f"UTF-8 flag missing: {path}")
            if e.is_dir():
                continue
            rel = path[len(prefix):]
            if rel in got:
                raise ValueError(f"Duplicate ZIP entry: {path}")
            with z.open(e) as f:
                got[rel] = hashlib.file_digest(f, "sha256").hexdigest()
    return got


def full_package_folder(out, data):
    """Where assemble puts what the full package has on top of the standard one. Below release/, so that the privacy scan
    reads it like the standard package's folder."""
    return Path(out) / "release" / Path(next(p["file"] for p in data["packages"] if p["full"])).stem


def differing(expected, got):
    return ", ".join(sorted(path for path in expected.keys() | got.keys() if expected.get(path) != got.get(path))[:10])


def verify_standard_zip(out, data):
    """The standard package: its ZIP against its folder, the manifest, the notices, no trace of a community interface.
    Returns {path: SHA-256} of its files."""
    name = package_name(data["version"])
    tree = out / "release" / name
    if data.get("engine_next") or (tree / "sdk/emulator" / ENGINE_NEXT).exists():
        check_bundled_ksu(tree, data["own"])
    check_bundled_bridge(tree, data.get("own") or {})
    check_bundled_digitalis(tree, data.get("own") or {})
    expected = map_files(tree)
    if extra := sorted(filter(in_full_package_only, expected)):
        raise ValueError(f"{name}: only the full package may have {', '.join(extra[:10])}")
    for rel in (MANIFEST, *(f"{folder}/NOTICE.{ext}" for folder in ("LICENSES", "sdk/emulator") for ext in ("txt", "csv"))):
        if rel in expected and (named := [ui["repository"] for ui in pins.COMMUNITY.values()
                                          if ui["repository"] in (tree / rel).read_text(encoding="utf-8-sig")]):
            raise ValueError(f"{name}: {rel} names {', '.join(named)}, which only the full package has")
    removed = (out / "removed-files.txt").read_text(encoding="utf-8").splitlines()
    # The package root is the ModAVD root (no versioned top-level folder): MirrorChyan diffs files by path.
    archive = out / (name + ".zip")
    got = zip_members(archive, "")
    if expected != got:
        raise ValueError(f"{archive.name}: file set or contents differ from release directory (a top-level folder is not allowed): "
                         + differing(expected, got))
    if any("sdk/emulator/" + r in got for r in removed):
        raise ValueError(f"{archive.name}: excluded SDK file is present")
    verified = checks.check_manifest(tree)
    if verified.get("components") != data.get("components"):
        raise ValueError("ZIP component manifest differs from the packing snapshot")
    if (verified.get("next_only"), verified.get("min_updater")) != (data.get("next_only"), data.get("min_updater")):
        raise ValueError("ZIP update policy differs from packing snapshot")
    if (verified.get("window", {}).get("file") == checks.WINDOW_PATH) != bool(data.get("window_runtime")):
        raise ValueError("Independent window package layout differs from packing snapshot")
    if runtime := data.get("window_runtime"):
        path = tree / checks.WINDOW_PREFIX / checks.WINDOW_DESCRIPTOR
        if (sha(path) != runtime["manifest_sha256"]
                or load(path)["archive"] != runtime["archive"] or data["window"] != verified.get("window")):
            raise ValueError("Independent window archive identity differs from packing snapshot")
        check_notice_coverage(tree)
    print(f"ZIP verified: {len(expected)} files at the package root; slash paths; UTF-8 flags; excluded files absent; manifest matches")
    return expected


def verify_full_zip(out, data, standard):
    """The full package: exactly the `standard` files (so also the same manifest, byte for byte) plus the files of the
    selected community releases and their notice. Nothing else of the community may be in it."""
    folder = full_package_folder(out, data)
    archive = out / (folder.name + ".zip")
    community = {COMMUNITY_NOTICE: hashlib.sha256(community_notice(data["own"]).encode("utf-8")).hexdigest()}
    for _, part in community_parts(data["own"]):
        community.update(part["files"])
    if outside := sorted(n for n in community if not in_full_package_only(n)):
        raise ValueError(f"{archive.name}: not registered for the full package: {', '.join(outside[:10])}")
    if {n.lower() for n in community} & {n.lower() for n in standard}:
        raise ValueError(f"{archive.name}: a community file would replace one of the standard package")
    if (staged := map_files(folder)) != community:
        raise ValueError(f"{folder.name}: files differ from the selected community releases: {differing(community, staged)}")
    expected, got = {**standard, **community}, zip_members(archive, "")
    if expected != got:
        raise ValueError(f"{archive.name} is not the standard package plus the community files: {differing(expected, got)}")
    print(f"ZIP verified: {archive.name} is the standard package plus {len(community)} community files")
    return len(community)


def verify_zip(args):
    out = Path(args.output)
    data = load(out / "snapshot.json")
    standard = verify_standard_zip(out, data)
    community = verify_full_zip(out, data, standard)
    excluded = len((out / "removed-files.txt").read_text(encoding="utf-8").splitlines())
    save(out / "logs/verify-zip.json", {"files": len(standard), "full_package_adds": community, "hash_differences": 0, "excluded": excluded, "utf8": True, "top_level_folder": False})


def full_package(args):
    """Add the staged community files to a copy of the standard ZIP, once that ZIP is verified."""
    out = Path(args.output)
    data = load(out / "snapshot.json")
    verify_standard_zip(out, data)
    folder = full_package_folder(out, data)
    archive = out / (folder.name + ".zip")
    if archive.exists():
        raise ValueError(f"{archive} already exists; use a clean owned output")
    shutil.copyfile(out / (package_name(data["version"]) + ".zip"), archive)
    run(args.sevenzip, "a", "-tzip", "-mcu=on", "-mx=6", "-mmt=8", archive.resolve(), "*", cwd=folder)


def patch_header(header, keep):
    """One format-patch header with Co-authored-by trailers dropped and the From: header written as IDENTITY,
    unless |keep| (an outside contributor's noreply authorship, published as is)."""
    lines, mail, in_from = [], True, False
    for line in header.split(b"\n"):
        if mail and in_from and line[:1] in (b" ", b"\t"):
            # The rest of a folded (long or encoded) From: header.
            if keep:
                lines.append(line)
            continue
        in_from = mail and line.startswith(b"From: ")
        mail = mail and line.strip() != b""
        if in_from and not keep:
            line = b"From: " + IDENTITY.encode()
        elif re.search(rb"(?i)^co-authored-by:|noreply@anthropic\.com", line):
            continue
        lines.append(line)
    return re.sub(rb"\n{3,}$", b"\n\n", b"\n".join(lines))


def upstream_pick(repo, commit):
    """Someone else's commit taken with `git cherry-pick -x`: its message names the upstream commit, and its author
    is not whoever committed it here. The maintainer's own cherry-picks (author = committer) are not."""
    message = git(repo, "log", "-1", "--format=%B", commit)
    author_email, committer_email = git(repo, "log", "-1", "--format=%ae%n%ce", commit).split("\n")
    return bool(checks.UPSTREAM_PICK.search(message)) and author_email.strip().lower() != committer_email.strip().lower()


def patch_platforms(path):
    """Classify one exported patch from the files it changes."""
    text = path.read_text(encoding="utf-8", errors="replace")
    paths = []
    for match in re.finditer(r"^diff --git a/(.*?) b/(.*?)$", text, re.MULTILINE):
        paths.extend(match.groups())
    found = set()
    for changed in paths:
        name = changed.lower()
        if any(part in name for part in ("win32", "windows", "whpx", "wgl", "winres")):
            found.add("windows")
        if any(part in name for part in ("darwin", "macos", "hvf")):
            found.add("macos")
        if "linux-user" in name:
            found.add("linux")
    return sorted(found) or ["all"]


PLATFORM_ORDER = ("windows", "all", "macos", "linux")


def platform_summary(platforms):
    """The 平台 cell of a BASE.md directory row: each platform of the series' patches once, in a fixed order
    (patches/BASE.md「平台判断和待实测」: a series with both is `windows / all`), not the order the patches name them."""
    found = {p for item in platforms for p in item}
    rank = {p: i for i, p in enumerate(PLATFORM_ORDER)}
    return " / ".join(sorted(found, key=lambda p: (rank.get(p, len(rank)), p)))


def write_patch_records(out, published, records, text, attachments):
    if attachments:
        old_records, old_text, repo = published
        if records != old_records or text != old_text:
            raise ValueError("新增补丁或 BASE.md 登记，换新工作目录加 -RequireReleasePr 走发版 PR")
        for name in ("series.json", "BASE.md"):
            copy(repo / "patches" / name, out / "patches" / name)
    else:
        save(out / "patches/series.json", records)
        (out / "patches/BASE.md").write_text(text, encoding="utf-8", newline="\n")


def export_patches(args):
    out = Path(args.output)
    data = load(out / "snapshot.json")
    attachments = getattr(args, "attachment_release", False)
    if data.get("next_only"):
        # The independent window descriptor already verifies its published AOSP source. Update the checked
        # Next engine row, but do not claim a new Classic build, copy or replay an imaginary Classic series.
        published = published_patches(data)
        records, text, _ = published
        lines = text.split("\n")
        merge_next_engine_version(lines, data["engine_next"], data["version"])
        write_patch_records(out, published, records, "\n".join(lines), attachments)
        save(out / "logs/patch-dirs.json", {})
        save(out / "logs/patch-series.json", [])
        return
    series_log = []
    # A window-only SDK (build-sdk.ps1 -WindowOnly) adds its window/ groups to the classic ones it keeps.
    for series in data["series"] + list((data.get("window_build") or {}).get("series") or []):
        repo = Path(args.emu_src) / safe_rel(series["repo"])
        base, head = series["base"], series["head"]
        git(repo, "merge-base", "--is-ancestor", base, head)
        raw = out / "work/raw" / safe_rel(series["dir"])
        dest = out / "patches" / safe_rel(series["dir"])
        raw.mkdir(parents=True)
        dest.mkdir(parents=True)
        git(repo, "format-patch", "--no-signature", "-o", str(raw), f"{base}..{head}")
        files = sorted(raw.glob("*.patch"))
        originals = git(repo, "rev-list", "--reverse", f"{base}..{head}").splitlines()
        if len(files) != len(originals) or not files:
            raise ValueError("Nonlinear or empty patch series")
        authors = []
        for f, commit in zip(files, originals):
            # Outside contributors keep their GitHub noreply authorship, and upstream authors keep theirs on a
            # commit cherry-picked from upstream; any other identity in the local branches (other addresses,
            # worker accounts, the maintainer's own cherry-picks) is published as IDENTITY.
            original = git(repo, "log", "-1", "--format=%an <%ae>", commit)
            upstream = upstream_pick(repo, commit)
            keep = bool(checks.NOREPLY_AUTHOR.fullmatch(original)) or upstream
            if keep and not checks.am_keeps_name(original):
                raise ValueError(f"{commit}: git am would drop the author name; amend it to 3-60 bytes without @")
            if upstream and not checks.author_allowed(original, git(repo, "log", "-1", "--format=%B", commit)):
                raise ValueError(f"{commit}: cherry-picked upstream author {original!r} cannot be published as is")
            authors.append(original if keep else IDENTITY)
            payload = f.read_bytes()
            separator = re.search(rb"(?m)^---\r?$", payload)
            if not separator:
                raise ValueError(f"Missing patch separator: {f.name}")
            header, diff = payload[:separator.start()], payload[separator.start():]
            header = patch_header(header, keep)
            mail = header.split(b"\n\n", 1)[0]
            if keep:
                author = b"<" + original.rsplit("<", 1)[1].encode() in mail
            else:
                author = re.search(rb"(?m)^From: " + re.escape(IDENTITY.encode()) + rb"$", mail)
            if len(re.findall(rb"(?m)^From: ", mail)) != 1 or not author or re.search(rb"(?i)co-authored-by:", header):
                raise ValueError(f"Patch author/trailer check failed: {f.name}")
            (dest / f.name).write_bytes(header + diff)
        platforms = [patch_platforms(f) for f in files]
        entry = dict(series, count=len(files), platforms=platforms, tree=git(repo, "rev-parse", head + "^{tree}"),
                     trees=[git(repo, "rev-parse", c + "^{tree}") for c in originals], authors=authors,
                     path="patches/" + series["dir"])
        series_log.append(entry)
        print(f"Exported {series['dir']}: {len(files)} patches")
    published = published_patches(data)
    if published:
        # The release checkout gets its own series.json and BASE.md back with this release added, not replaced by a
        # summary of this build (0.38.0 lost the older rows and the license section that way). A series that is
        # already published keeps its directory: its export moves out of patches/, so only new directories are
        # there to copy into the checkout.
        records, text, dirs = merge_patch_records(series_log, *published, out, data["version"], build_number(data["build"]),
                                                  engine=data.get("engine_next"), window=data.get("window_build"),
                                                  record_repack=not attachments)
        for s in series_log:
            if not dirs[series_key(s)]["new"]:
                moved = out / "work/patches-reused" / safe_rel(s["dir"])
                moved.parent.mkdir(parents=True, exist_ok=True)
                (out / s["path"]).rename(moved)
                s["path"] = moved.relative_to(out).as_posix()
        for d in sorted((out / "patches").iterdir()):
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
        write_patch_records(out, published, records, text, attachments)
        save(out / "logs/patch-dirs.json", dirs)
        print("Patch directories: " + "; ".join(f"{r} -> {d['dir']} ({'new' if d['new'] else 'already published'})"
                                                 for r, d in dirs.items()))
        save(out / "logs/patch-series.json", series_log)
        return
    save(out / "patches/series.json", [{k: v for k, v in s.items() if k not in ("trees", "authors", "path")} for s in series_log])
    save(out / "logs/patch-series.json", series_log)
    if data["build"] == "mas30":
        copy(HERE / "config/BASE-mas30.md", out / "patches/BASE.md")
    else:
        lines = [f"# ModAVD {data['build']} 补丁", "", "按文件名顺序 git am --keep-cr；代码补丁许可证按所改文件的文件头。",
                 "图片和图标的版权与授权限制见仓库 README；不因代码的许可证而获得图片授权。新增补丁的许可证须在发版前逐项复核。", "",
                 "| 目录 | AOSP 仓库 | 基准 | 补丁数 | 平台 | 原分支头 |", "| --- | --- | --- | --- | --- | --- |"]
        lines += [f"| `{s['dir']}` | `{s['upstream']}` | `{s['base']}` | {s['count']} | {platform_summary(s['platforms'])} | `{s['head']}` |" for s in series_log]
        (out / "patches/BASE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def export_dir(out, s):
    """Where a series of logs/patch-series.json was exported: patches/<dir>, or work/patches-reused/<dir> for one
    that is already published (older logs have no path)."""
    return Path(out) / s.get("path", "patches/" + s["dir"])


def published_patches(data):
    """patches/series.json and BASE.md of the release checkout that step 1 recorded in the snapshot (own.modavd.repo),
    with its path; None without one (mas30, or a direct call)."""
    repo = ((data.get("own") or {}).get("modavd") or {}).get("repo")
    if not repo or data["build"] == "mas30":
        return None
    repo = Path(repo)
    return load(repo / "patches/series.json"), (repo / "patches/BASE.md").read_text(encoding="utf-8-sig"), repo


def reexport_candidate(args):
    """Withdraw only the unshipped patch export of this release, with a forward commit.
    Reverse the recorded export's own diff on top of current HEAD, not the previous tag's whole patches tree.
    That keeps unrelated release-branch changes (such as new incoming topics) and lets the normal exporter
    regenerate the directory rows, notes and license placeholders against the original baseline.
    """
    repo = release_repository(args.repository, getattr(args, "protect", None))
    build, version = normalize_build(args.build), public_version(args)
    data = load(args.snapshot)
    if data["build"] != build:
        raise ValueError("Snapshot build does not match -Build")
    series = data["series"]
    groups = {r: r.rsplit("/", 1)[1] + "/" + build for r in AOSP_REPOS}
    if len(series) != len(groups) or {s["repo"]: s["dir"] for s in series} != groups:
        raise ValueError("Snapshot must name the three classic series for this build")
    manifest = ET.fromstring(data["manifest_xml"])
    revisions = {p.get("path"): p.get("revision") for p in manifest.findall("project")}
    for s in series:
        if (not all(re.fullmatch(r"[0-9a-f]{40}", s[k]) for k in ("base", "head"))
                or revisions.get(s["repo"]) != s["head"]):
            raise ValueError("Patch series and manifest revisions disagree")

    index = "patches/series.json"
    base = "patches/BASE.md"
    head = git(repo, "rev-parse", "HEAD")
    current = json.loads(git(repo, "show", f"{head}:{index}"))
    by_dir = {p["dir"]: p for p in current}
    old = [by_dir[s["dir"]] for s in series if s["dir"] in by_dir]
    if not old:
        return
    # Compare every group in the build row, including reused directories. Only the directories
    # named for this build belong to the candidate and can be withdrawn below.
    number = build_number(build)
    lines = git(repo, "show", f"{head}:{base}").splitlines()
    _, row = classic_build_row(lines, f"`Pkg.BuildId={pkg_build_id(number)}`")
    dirs = base_cells(lines[row])[1:] if row is not None else []
    candidate_dirs = {s["dir"] for s in old}
    if len(dirs) != len(groups) or not candidate_dirs.issubset(dirs) or any(d not in by_dir for d in dirs):
        raise ValueError(f"{base}: missing or inconsistent patch directories for {build}")
    previous = {p["repo"]: (p["base"], p["head"]) for p in (by_dir[d] for d in dirs)}
    if previous.keys() != groups.keys():
        raise ValueError(f"{base}: expected the three classic series for {build}")
    if previous == {s["repo"]: (s["base"], s["head"]) for s in series}:
        return
    if changed(repo) or git(repo, "branch", "--show-current") != f"release-prep/{version}":
        raise ValueError(f"Re-export requires a clean release-prep/{version} worktree; no patches were changed")
    # Same-build package releases must never replace a previously published build. Refuse even a stale
    # candidate if its directories have since appeared on one of the known upstream branches.
    build_version = f"0.{number}.0" if type(number) is int else number
    if build_version != version or git(repo, "tag", "--list", "v" + version):
        raise ValueError(f"Refusing to replace patches of published or reused build {build_version}")
    refs = git(repo, "for-each-ref", "--format=%(refname)", "refs/remotes/upstream/main",
               "refs/remotes/upstream/release/" + version.rsplit(".", 1)[0]).splitlines()
    if not refs:
        raise ValueError("Cannot verify the original release branch; fetch upstream before re-exporting")
    for ref in refs:
        if any(s["dir"] in candidate_dirs for s in json.loads(git(repo, "show", f"{ref}:{index}"))):
            raise ValueError(f"Refusing to replace patch directories already on {ref}")

    # The chain may have also made later commits for notes only. Find the latest first-parent
    # commit by this version's release-commit stage that actually updated the series index.
    title = f"发版：ModAVD {version} 补丁系列和发版文件"
    history = git(repo, "log", "--first-parent", "--full-history", "--fixed-strings",
                  "--grep=" + title, "--format=%H", "--", index).splitlines()
    export = next((h for h in history if git(repo, "show", "-s", "--format=%s", h) == title), None)
    if not export:
        raise ValueError(f"No recorded patch export for {version}; review {index} before re-exporting")
    parents = git(repo, "rev-list", "--parents", "-n", "1", export).split()
    if len(parents) != 2:
        raise ValueError("The previous candidate export is not a single release commit")
    parent = parents[1]
    before = json.loads(git(repo, "show", f"{parent}:{index}"))
    after = json.loads(git(repo, "show", f"{export}:{index}"))
    added = after[:len(old)]
    if ({s["dir"]: s for s in added} != {s["dir"]: s for s in old} or after[len(old):] != before
            or any(s["dir"] in candidate_dirs for s in before)):
        raise ValueError("The previous candidate export did not just add these directories")
    patch_dirs = ["patches/" + d for d in sorted(candidate_dirs)]
    names = git(repo, "diff", "--name-only", "--no-renames", parent, export, "--", "patches").splitlines()
    for path in names:
        if path not in (index, base) and (Path(path).parent.as_posix() not in patch_dirs or not path.endswith(".patch")):
            raise ValueError(f"The previous candidate export also changed unrelated path {path}")
    if not (index in names and base in names) or any(
            git(repo, "ls-tree", "-r", "--name-only", parent, "--", p) or
            len(git(repo, "ls-tree", "-r", "--name-only", export, "--", p).splitlines()) != int(by_dir[p.removeprefix("patches/")]["count"])
            for p in patch_dirs):
        raise ValueError("The previous candidate directory tree is incomplete or already existed")
    if git(repo, "diff", "--name-only", export, "HEAD", "--", *patch_dirs):
        raise ValueError("Candidate patches have since been edited; review before re-exporting")

    paths = [base, index, *patch_dirs]
    no_links(repo / "patches")
    patch = run("git", "-C", repo, "diff", "--binary", "--full-index", "--no-ext-diff", "--no-textconv", "--no-renames",
                parent, export, "--", *paths)
    for var in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
        git(repo, "var", var)
    apply_args = ["git", "-C", repo, "apply", "--reverse", "--index", "--whitespace=nowarn"]
    try:
        # --index requires the working and index copies to agree; --check refuses overlaps with later edits.
        subprocess.run([str(x) for x in [*apply_args, "--check"]], input=patch, env=STATUS_ENV,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    except subprocess.CalledProcessError:
        raise ValueError("The previous export overlaps newer patch metadata; inspect it before re-exporting") from None
    if changed(repo) or git(repo, "rev-parse", "HEAD") != head:
        raise ValueError("Release worktree changed during re-export verification")
    subprocess.run([str(x) for x in apply_args], input=patch, env=STATUS_ENV, check=True)
    try:
        run("git", "-C", repo, "commit", "-q", "-m", f"发版：撤回 {version} 上一次候选的补丁导出",
            "--", *paths, env=STATUS_ENV)
    except (RuntimeError, OSError) as exc:
        try:
            run("git", "-C", repo, "reset", "-q", "--hard", head, env=STATUS_ENV)
        except (RuntimeError, OSError) as reset_error:
            raise RuntimeError(f"Failed to commit candidate withdrawal: {exc}\n"
                               f"Reset to {head} also failed; inspect the index and worktree: {reset_error}") from reset_error
        raise RuntimeError(f"Failed to commit candidate withdrawal; restored index and worktree to {head}: {exc}") from exc
    if git(repo, "rev-parse", "HEAD^") != head or changed(repo):
        raise ValueError("Re-export rollback commit or worktree differs from the checked state")
    print(f"Restored patch export baseline for the unpublished {version} candidate ({export[:12]}); re-exporting")


def leading_same(new_files, old_files):
    """How many patches at the start of two series are the same change (git patch-id), whatever their numbers."""
    n = 0
    for a, b in zip(new_files, old_files):
        if patch_identity(a.read_bytes()) != patch_identity(b.read_bytes()):
            break
        n += 1
    return n


NEXT_ENGINE_HEADING = "## 新一代引擎"


def base_cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def base_table(lines, header):
    """Index of the header row and of the first line after the table."""
    starts = [i for i, line in enumerate(lines) if line.startswith(header)]
    if len(starts) != 1 or starts[0] + 1 >= len(lines) or not lines[starts[0] + 1].startswith("| --- "):
        raise ValueError(f"patches/BASE.md: no single table starting with {header!r}")
    end = starts[0] + 2
    while end < len(lines) and lines[end].startswith("|"):
        end += 1
    return starts[0], end


def classic_build_row(lines, build_id):
    """The classic version table header and the row for this build, if already exported."""
    head, end = base_table(lines, "| 版本 |")
    rows = [i for i in range(head + 2, end) if build_id in base_cells(lines[i])[0]]
    if len(rows) > 1:
        raise ValueError(f"patches/BASE.md: more than one version row for {build_id}")
    return head, rows[0] if rows else None


def next_engine_bounds(lines):
    """(start, end) of the new engine section of BASE.md, or None: from its heading to the next heading."""
    starts = [i for i, line in enumerate(lines) if line.startswith(NEXT_ENGINE_HEADING)]
    if not starts:
        return None
    start = starts[0]
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return start, end


def next_engine_table(lines):
    """(header index, first line after it) of the new engine's own version table in BASE.md, or None."""
    bounds = next_engine_bounds(lines)
    if not bounds:
        return None
    start, end = bounds
    header = next((i for i in range(start, end)
                   if lines[i].startswith("|") and base_cells(lines[i])[0] in ("版本", "新引擎版本")), None)
    if header is None:
        return None
    if header + 1 >= len(lines) or not lines[header + 1].startswith("| --- "):
        raise ValueError("patches/BASE.md: the new engine version table has no header separator")
    stop = header + 2
    while stop < end and lines[stop].startswith("|"):
        stop += 1
    return header, stop


def next_engine_rows(base_text):
    """The data rows of the new engine version table in BASE.md (empty without one): a release that carried the
    engine has one, and a later release without it would delete it from users' machines."""
    lines = base_text.replace("\r\n", "\n").split("\n")
    found = next_engine_table(lines)
    if not found:
        return []
    header, stop = found
    return [base_cells(line) for line in lines[header + 2:stop]]


def next_engine_row(base_text, built):
    """Look up the marker version in the built-version column. Older labels include a classic Pkg.BuildId."""
    rows = [row for row in next_engine_rows(base_text) if row[1:2] == [built]]
    if len(rows) > 1:
        raise ValueError(f"patches/BASE.md: more than one new engine row for {built}")
    if rows and len(rows[0]) != 6:
        raise ValueError(f"patches/BASE.md: invalid new engine row for {built}")
    return rows[0] if rows else None


def merge_next_engine_version(lines, engine, version):
    """Prepend one row per new engine build. Reuse and reruns only verify the existing row."""
    bounds = next_engine_bounds(lines)
    if not bounds:
        raise ValueError("patches/BASE.md: no 「新一代引擎」 section to record the new engine in")
    start, end = bounds
    built = engine["version"]
    want = next_engine_columns(engine)
    row = next_engine_row("\n".join(lines), built)
    if row:
        if not same_engine_columns(row[1:], want):
            raise ValueError(f"patches/BASE.md: the new engine row for {built} names {row[1:]}, this build exports {want}")
        return
    if built != version:
        raise ValueError(f"patches/BASE.md: no row for an engine built as {built} to reuse in {version}")
    new_row = f"| {version} | " + " | ".join(want) + " |"
    table = next_engine_table(lines)
    if table:
        lines.insert(table[0] + 2, new_row)
    else:
        # right after the section's first paragraph
        at = start + 1
        while at < end and not lines[at].strip():
            at += 1
        while at < end and lines[at].strip() and not lines[at].startswith(("|", "- ")):
            at += 1
        lines[at:at] = ["", "| 新引擎版本 | 编成品的版本 | 成品 SHA-256 | goldfish 补丁目录 | QEMU 提交 | gfxstream 提交 |",
                        "| --- | --- | --- | --- | --- | --- |", new_row]
    # Once there is a row, the section no longer says the engine was never released.
    start, end = next_engine_bounds(lines)
    for i in range(start, end):
        lines[i] = re.sub(r"还没有随哪个版本发布[^。]*。", "", lines[i])


def sync_next_engine(args):
    """Apply just the new engine row to the release worktree, preserving hand-filled license notes.
    Check against the package export even when the chain reused a cached package."""
    out = Path(args.output)
    snapshot = load(out / "snapshot.json")
    path = Path(args.repository) / "patches/BASE.md"
    before = path.read_text(encoding="utf-8-sig")
    lines = before.split("\n")
    merge_next_engine_version(lines, snapshot["engine_next"], snapshot["version"])
    after = "\n".join(lines)
    exported = (out / "patches/BASE.md").read_text(encoding="utf-8-sig")
    if next_engine_rows(after) != next_engine_rows(exported):
        raise ValueError("patches/BASE.md: new engine history differs from the package export")
    if after != before:
        if getattr(args, "attachment_release", False):
            raise ValueError("patches/BASE.md: new engine registration requires a release PR")
        path.write_text(after, encoding="utf-8", newline="\n")


def series_key(s):
    """The logs/patch-dirs.json key of an exported series: its repository, prefixed window: for a window/ group (a
    window-only build has both the classic group it keeps and its own for the same repository)."""
    return ("window:" if s["dir"].startswith(WINDOW_PREFIX) else "") + s["repo"]


WINDOW_HEADING = "## 窗口程序"


def merge_window_version(lines, window, classic, wdirs, columns):
    """Add the window build's row to BASE.md's window program table (making the section the first time): the window
    version, for each classic column the window/ group of that repository or the classic directory it keeps, and the
    SHA-256 of fishtank.exe. An existing row for the same window version must say the same."""
    names = {d["dir"].split("/")[0]: d["dir"] for d in classic.values()}
    for d in wdirs.values():
        names[d["dir"].split("/")[1]] = d["dir"]
    # plain directory names like the classic version table: a backticked name is the directory table's own row (checks.py)
    cells = [names[c.lower()] for c in columns]
    row = f"| {window['version']} | " + " | ".join(cells) + f" | `{window['fishtank']['sha256']}` |"
    starts = [i for i, line in enumerate(lines) if line.startswith(WINDOW_HEADING)]
    if not starts:
        at = next((i for i, line in enumerate(lines) if line.startswith(NEXT_ENGINE_HEADING)), len(lines))
        block = [WINDOW_HEADING, "",
                 "0.54 起经典引擎本体不再重编，沿用 0.53.0 的 SDK，每版只重编窗口程序 fishtank.exe（`tools/build/build-sdk.ps1 "
                 "-WindowOnly`）。窗口自己的补丁组在 `window/<仓库>/<版本>`，回放进源码仓库的 `window/release/<X>.<Y>` 分支和 "
                 "`window-v<版本>` 标签；这一版没动的仓库沿用经典目录。",
                 "", "| 窗口版本 | " + " | ".join(columns) + " | fishtank.exe SHA-256 |",
                 "| --- | " + " | ".join("---" for _ in columns) + " | --- |", row, ""]
        if at < len(lines) and at and lines[at - 1].strip():
            block.insert(0, "")
        lines[at:at] = block
        return
    start = starts[0]
    head, end = base_table(lines[start:], "| 窗口版本 |")
    head, end = head + start, end + start
    same = [i for i in range(head + 2, end) if base_cells(lines[i])[0] == window["version"]]
    if same:
        if lines[same[0]].strip() != row:
            raise ValueError(f"patches/BASE.md: the window row for {window['version']} says {lines[same[0]].strip()}, "
                             f"this build exports {row}")
        return
    lines.insert(head + 2, row)


def merge_patch_records(series_log, published, base_text, repo, out, version, number, engine=None, window=None, *, record_repack=True):
    """series.json and BASE.md for the release checkout: the published ones with this release added.

    A series with the repository, base and head of a published one is that series: it keeps the published directory
    and adds nothing. Any other is a new directory: its series.json entry goes first, and BASE.md gets a row in the
    version table, a row in the directory table and a line in the notes under it. What only a person can say (the
    licenses of the new patches, what they do) is left as PLACEHOLDER, which the public metadata check refuses, so
    the release commit cannot go in unfilled. Running it again on its own output adds nothing.
    With `engine` (the checked new engine info), a row is added to the new engine's own version table too.
    With `window` (window_build of a window-only SDK), its window/ groups are new directories like the classic ones
    (rows and notes, keyed window:<repo>), and the window program table gets its row.
    Returns (series.json, BASE.md, {series_key: {"dir", "new"}})."""
    by_key = {(p["repo"], p["base"], p["head"]): p for p in published}
    dirs, new = {}, []
    for s in series_log:
        key = series_key(s)
        old = by_key.get((s["repo"], s["base"], s["head"]))
        if old:
            if (old["count"], old["tree"]) != (s["count"], s["tree"]):
                raise ValueError(f"patches/{old['dir']} is published with the base and head of {s['repo']} but another "
                                 f"count or tree; check series.json")
            dirs[key] = {"dir": old["dir"], "new": False}
            continue
        if any(p["dir"] == s["dir"] for p in published):
            raise ValueError(f"patches/{s['dir']} is already in series.json with another base or head; a stale copy of "
                             f"an earlier run? Restore patches/series.json and BASE.md from main first")
        dirs[key] = {"dir": s["dir"], "new": True}
        new.append({k: v for k, v in s.items() if k not in ("trees", "authors", "path")})
    classic = {k: d for k, d in dirs.items() if not k.startswith("window:")}
    wdirs = {k: d for k, d in dirs.items() if k.startswith("window:")}
    window_log = [s for s in series_log if s["dir"].startswith(WINDOW_PREFIX)]
    series_log = [s for s in series_log if not s["dir"].startswith(WINDOW_PREFIX)]
    lines = base_text.replace("\r\n", "\n").split("\n")

    # version table: | 版本 | qemu | gfxstream | Crashpad |, newest first
    build_id = f"`Pkg.BuildId={pkg_build_id(number)}`"
    head, row_index = classic_build_row(lines, build_id)
    columns = base_cells(lines[head])[1:]
    by_column = {d["dir"].split("/")[0]: d["dir"] for d in classic.values()}
    if sorted(c.lower() for c in columns) != sorted(by_column):
        raise ValueError(f"patches/BASE.md: version table columns {columns} differ from the series {sorted(by_column)}")
    want = [by_column[c.lower()] for c in columns]
    # The rows are keyed by the build, not by the version: one build can be published under several versions (a
    # repack, or since 0.41 a release that changes only what is around the emulator, e.g. 0.41.0 on mas-40).
    # Only the first export of a build describes it: a rerun, or another version of a published build, adds no notes.
    first = row_index is None
    if row_index is not None:
        row = base_cells(lines[row_index])
        if row[1:] != want:
            raise ValueError(f"patches/BASE.md: the row for {build_id} names {row[1:]}, this build exports {want}")
        # the version as a whole (0.4.0 is not in 0.40.0)
        if record_repack and not re.search(rf"(?<![0-9.]){re.escape(version)}(?![0-9])", row[0]):
            # another version of a published build: 0.37.0（`Pkg.BuildId=mas-37`；0.37.1 相同）
            row[0] = re.sub(r"）$", f"；{version} 相同）", row[0]) if row[0].endswith("）") else f"{row[0]}（{version} 相同）"
            lines[row_index] = "| " + " | ".join(row) + " |"
    else:
        lines.insert(head + 2, f"| {version}（{build_id}） | " + " | ".join(want) + " |")

    # directory table: | 目录 | AOSP 仓库 | 基准 | 补丁数 | [平台 |] 回放后的树 | 许可证 |, grouped by repository, newest
    # first (the 平台 column is there since ModAVD/ModAVD#266)
    head, end = base_table(lines, "| 目录 |")
    with_platform = "平台" in base_cells(lines[head])
    for s in reversed(new):
        if any(f"`{s['dir']}`" in line for line in lines[head + 2:end]):
            continue
        group = s["dir"].split("/")[0] + "/"
        at = next((i for i in range(head + 2, end) if base_cells(lines[i])[0].startswith("`" + group)), end)
        platform = f" {platform_summary(s['platforms'])} |" if with_platform else ""
        lines.insert(at, f"| `{s['dir']}` | `{s['upstream']}` | `{s['base']}` | {s['count']} |{platform} `{s['head']}` | "
                         f"{PLACEHOLDER}：按所改文件的文件头逐个归许可证，写法照下面几行 |")
        end += 1

    # notes: newest first. The list starts at its first note about a directory (- `qemu/0.53.0` 的 …) or about a
    # version (- 0.53.0 的 Crashpad 补丁…), wherever it is after the directory table: since ModAVD/ModAVD#266 a section
    # with a bullet list of its own (## 平台判断和待实测) stands between them. A list without such a note has to be
    # right under the table.
    head, end = base_table(lines, "| 目录 |")
    known = {f"- `{p['dir']}` 的 " for p in published} | {f"- `{s['dir']}` 的 " for s in new}
    version_note = re.compile(r"- \S+ 的 (?:" + "|".join(map(re.escape, columns)) + r") 补丁")
    at = next((i for i in range(end, len(lines))
               if any(lines[i].startswith(k) for k in known) or version_note.match(lines[i])), None)
    if at is None:
        at = end
        while at < len(lines) and not lines[at].strip():
            at += 1
    if at >= len(lines) or not lines[at].startswith("- "):
        raise ValueError("patches/BASE.md: no bullet list under the directory table")
    names = dict(zip((c.lower() for c in columns), columns))
    notes = []
    extended = {}   # repo -> number of its first new patch, for a new series that continues the previous one
    for s in series_log:
        d = dirs[s["repo"]]
        if d["new"]:
            if any(line.startswith(f"- `{d['dir']}` 的 ") for line in lines):
                continue
            previous = next((p for p in published if p["repo"] == s["repo"]), None)
            same = 0
            if previous:
                same = leading_same(sorted(export_dir(out, s).glob("*.patch")),
                                    sorted((repo / "patches" / safe_rel(previous["dir"])).glob("*.patch")))
            if same == s["count"]:
                what = f"全部 {s['count']} 个与 `{previous['dir']}` 是同一批提交（补丁文件头里的序号不同）"
            elif same:
                what = (f"0001–{same:04d} 与 `{previous['dir']}` 是同一批提交（补丁文件头里的序号不同），"
                        f"{same + 1:04d}–{s['count']:04d} 是 {pkg_build_id(number)} 新增的：{PLACEHOLDER}（新增的补丁各做了什么）")
                extended[s["repo"]] = same + 1
            else:
                what = f"0001–{s['count']:04d} 都是 {pkg_build_id(number)} 的：{PLACEHOLDER}（和已发布的目录有什么不同）"
            notes.append(f"- `{d['dir']}` 的 {what}。")
        else:
            name = names[d["dir"].split("/")[0]]
            # d["dir"] == s["dir"]: this build's own directory, recorded by an earlier run
            if not first or d["dir"] == s["dir"] or any(line.startswith(f"- {version} 的 {name} 补丁") for line in lines):
                continue
            notes.append(f"- {version} 的 {name} 补丁和已发布的 `{d['dir']}` 是同一批提交（基准、分支头都相同），沿用这个目录；"
                         f"{pkg_build_id(number)} 清单注释里写的也是这个目录。")
    for s in window_log:
        d = dirs[series_key(s)]
        if not d["new"] or any(line.startswith(f"- `{d['dir']}` 的 ") for line in lines):
            continue
        # the newest published window group of the repository, else its classic one (new entries go first)
        previous = (next((p for p in published if p["repo"] == s["repo"] and p["dir"].startswith(WINDOW_PREFIX)), None)
                    or next((p for p in published if p["repo"] == s["repo"]
                             and not is_engine_group(p) and not p["dir"].startswith(WINDOW_PREFIX)), None))
        same = 0
        if previous:
            same = leading_same(sorted(export_dir(out, s).glob("*.patch")),
                                sorted((repo / "patches" / safe_rel(previous["dir"])).glob("*.patch")))
        if previous and same == s["count"]:
            what = f"全部 {s['count']} 个与 `{previous['dir']}` 是同一批提交（补丁文件头里的序号不同）"
        elif same:
            what = (f"0001–{same:04d} 与 `{previous['dir']}` 是同一批提交（补丁文件头里的序号不同），"
                    f"{same + 1:04d}–{s['count']:04d} 是窗口程序 {window['version']} 新增的：{PLACEHOLDER}（新增的补丁各做了什么）")
        else:
            what = f"0001–{s['count']:04d} 都是窗口程序 {window['version']} 的：{PLACEHOLDER}（和已发布的目录有什么不同）"
        notes.append(f"- `{d['dir']}` 的 {what}；经典引擎本体沿用 {pkg_build_id(number)}，只重编 fishtank.exe。")
    lines[at:at] = notes
    if window and window.get("fishtank"):
        merge_window_version(lines, window, classic, wdirs, columns)
    if engine:
        merge_next_engine_version(lines, engine, version)
    text = "\n".join(lines)
    # The qemu license section names, for each range of patches, the commit whose file headers it was read from, and
    # ends with a replay example of the newest qemu series. Both follow mechanically from a new qemu series that adds
    # patches to the previous one; the license table itself stays for a person (see the directory row's PLACEHOLDER).
    for s in new:
        if not s["dir"].startswith("qemu/") or s["repo"] not in extended:
            continue
        first_new = extended[s["repo"]]
        text = re.sub(r"(这张表是按编译时提交上各文件开头的许可证声明逐个归出来的（[^\n]*?)）。",
                      lambda m: f"{m[1]}，{first_new:04d}–{s['count']:04d} 按 `{s['head'][:8]}`）。", text, count=1)
        replay = [(r"回放示例（以 (?:mas-\d+|\d+\.\d+\.0) 的 qemu 为例）", f"回放示例（以 {pkg_build_id(number)} 的 qemu 为例）"),
                  (r"git checkout -b \S+ [0-9a-f]{40}", f"git checkout -b {s['dir'].split('/')[1]} {s['base']}"),
                  (r"git am --keep-cr \.\./patches/qemu/[^/\s]+/\*\.patch", f"git am --keep-cr ../patches/{s['dir']}/*.patch")]
        if all(len(re.findall(pattern, text)) == 1 for pattern, _ in replay):
            for pattern, value in replay:
                text = re.sub(pattern, lambda m: value, text)
    return new + published, text, dirs


def patch_identity(data):
    """`git patch-id --stable` of one patch file: the diff only, without headers or line numbers."""
    p = subprocess.run(["git", "patch-id", "--stable"], input=data, env=GIT_ENV, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode or not p.stdout.split():
        raise RuntimeError("git patch-id failed: " + p.stderr.decode("utf-8", "replace")[-2000:])
    return p.stdout.split()[0].decode()


def patch_subject(data):
    return re.sub(r"^\[PATCH[^\]]*\]\s*", "", str(checks.patch_mail(data)["Subject"] or "")).strip()


def incoming_patch(path):
    data = path.read_bytes()
    return patch_identity(data), checks.patch_author(data), patch_subject(data)


def registered_incoming_groups(snapshot, repo, next_only):
    """Select the registered source groups of the optional artifacts checked at assembly."""
    engine = snapshot.get("engine_next")
    window = snapshot.get("window_sources")
    if (next_only and engine is None) or ((next_only or snapshot.get("window_runtime")) and window is None):
        raise ValueError("Incoming: assembled package is missing its checked engine or independent window registration")
    if engine is None and window is None:
        return [], []
    records = load(repo / "patches/series.json")
    selected, reused_rows = set(), []
    if next_only or engine is not None:
        series = engine["series"]
        built_rows = [{k: v for k, v in g.items() if k != "head"} for g in series]
        if engine.get("reuse"):
            reused_rows = [dict(r, source_commit=engine["reuse"]["commit"])
                           for r in published_engine_selection(engine, repo)]
        else:
            if sorted(built_rows, key=lambda g: g["dir"]) != sorted(next_series(repo / "patches/series.json"),
                                                                    key=lambda g: g["dir"]):
                raise ValueError("Incoming: engine patch groups differ from the release checkout")
            selected.update(g["dir"] for g in series)
    if next_only or window is not None:
        lock = window["lock"]
        # A reused window keeps the registration (lock and groups) of the release it was built for.
        version = window_built_version(window, snapshot["version"])
        window_source.check_version(lock, version)
        projects = [p for p in lock["projects"] if p["path"] in window_source.PATCH_ROOTS]
        if (len(projects) != len(window_source.PATCH_ROOTS)
                or {p["path"] for p in projects} != window_source.PATCH_ROOTS.keys()):
            raise ValueError("Incoming: incomplete independent window patch registration")
        base_text = (repo / "patches/BASE.md").read_text(encoding="utf-8-sig")
        window_source.check_reused_groups({p["path"]: p for p in projects}, records, version)
        for p in projects:
            window_source.check_patch_group(p, p["path"], version, base_text)
            group = p["patch_group"]
            chosen = [r for r in records if r["dir"] == group]
            if len(chosen) != 1 or chosen[0]["repo"] != p["path"] or chosen[0]["tree"] != p["tree"]:
                raise ValueError(f"Incoming: window group {group} differs from the release checkout")
            selected.add(group)
    active = [r for r in records if r["dir"] in selected] + reused_rows
    # Only Next-only omits Classic as a package role. On the dual route a missing Classic topic still fails unless
    # explicitly held, even when that patch was found in an older, non-exported Classic series.
    classic = [p for r in records if next_only and r["dir"] not in selected
               and r["dir"].split("/")[0] in window_source.PATCH_ROOTS.values()
               for p in (repo / "patches" / safe_rel(r["dir"])).glob("*.patch")]
    return active, classic


def incoming_groups(snapshot, repo, next_only, out=None):
    if next_only and snapshot.get("next_only") is not True:
        raise ValueError("Next-only incoming needs the assembled Next-only snapshot")
    registered, classic = registered_incoming_groups(snapshot, repo, next_only)

    exported, exported_by_group = [], {}
    if not next_only:
        # A published export may have an alias in its snapshot. The export's directory map records its real
        # registered name, which matters when the independent window explicitly reuses that source group.
        dirs_file = out / "logs/patch-dirs.json"
        dirs = load(dirs_file) if registered and dirs_file.is_file() else {}
        for s in load(out / "logs/patch-series.json"):
            patches = [(f"{s['dir']}/{p.name}", *incoming_patch(p))
                       for p in sorted(export_dir(out, s).glob("*.patch"))]
            exported.extend(patches)
            group = dirs.get(series_key(s), {}).get("dir", s["dir"]) if dirs else s["dir"]
            exported_by_group.setdefault(group, []).append([entry[1:] for entry in patches])

    for row in registered:
        group = row["dir"]
        if commit := row.get("source_commit"):
            patches = [(f"{group}/{Path(name).name}", patch_identity(blob), checks.patch_author(blob), patch_subject(blob))
                       for name, blob in historical_patch_files(repo, commit, row).items()]
        else:
            path = repo / "patches" / safe_rel(group)
            no_links(path)
            files = sorted(path.glob("*.patch"))
            if not files or len(files) != row["count"]:
                raise ValueError(f"Incoming: missing patches in selected group {group}")
            patches = []
            for p in files:
                no_links(p)
                patches.append((f"{group}/{p.name}", *incoming_patch(p)))
        if group in exported_by_group:
            expected = [entry[1:] for entry in patches]
            if any(got != expected for got in exported_by_group[group]):
                raise ValueError(f"Incoming: exported and registered patches differ for {group}")
            # One selected source group seen via two artifacts is not two matches. Different source groups still
            # contribute distinct entries so an incoming patch present in both remains ambiguous.
            continue
        exported.extend(patches)
    return exported, classic

def incoming_classic_pairs(paths, subjects):
    """Look for positive Classic evidence, not merely an absent match in the shipped series.
    Read only headers for noncandidates, and require the stable diff ID before classifying a topic."""
    pairs = set()
    for path in paths:
        with path.open("rb") as f:
            headers = []
            for line in f:
                if not line.strip():
                    break
                headers.append(line)
        subject = patch_subject(b"".join(headers))
        if subject in subjects:
            pairs.add((subject, patch_identity(path.read_bytes())))
    return pairs


def incoming_group_hint(repo, topic, snapshot):
    """Conservative advice only: do not infer a target from the topic name or generic QEMU paths."""
    paths = []
    for patch in sorted(topic.glob("*.patch")):
        result = subprocess.run(["git", "-C", str(repo), "apply", "--numstat", "-z", "--", str(patch)],
                                env=GIT_ENV, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.returncode:
            return "unknown; inspect the patch paths"
        for record in result.stdout.rstrip(b"\0").split(b"\0"):
            fields = record.split(b"\t", 2)
            if len(fields) != 3 or not fields[2]:
                return "unknown; inspect the patch paths"
            paths.append(fields[2])
    if paths and all(p.startswith(b"android/android-ui/") for p in paths):
        # The independent window can use a differently named registered group, e.g. the 0.53 legacy lock.
        lock = (snapshot.get("window_sources") or {}).get("lock") or {}
        group = next((p["patch_group"] for p in lock.get("projects", ())
                      if p["path"] == window_source.QEMU and p.get("patch_group")), None)
        if group:
            return f"window QEMU group ({group})"
        version = snapshot.get("version")
        if not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
            version = "<this release>"
        return f"window QEMU group (window/qemu/{version}; inferred from version)"
    if (paths and all(p == b"BUILD.bazel" or p.startswith((b"google/build/", b"platform/BUILD.windows-")) for p in paths)
            and any(p.startswith(b"google/build/") for p in paths)
            and any(p.startswith(b"platform/BUILD.windows-") for p in paths)):
        engine = snapshot.get("engine_next") or {}
        group = next((g["dir"] for g in engine.get("series", ()) if g["repo"] == NEXT_PATCH_REPOS["qemu"]),
                     "engine/qemu/<this release's registered group>")
        return f"Next QEMU group ({group})"
    return "unknown; inspect the patch paths"


def incoming_topics(repo):
    """{engine/<topic> or window/<topic>: its folder}, in that order. A release branch from before those two folders has its
    topics directly in incoming/: they keep their plain name. That main has none is up to checks.check_incoming."""
    root = repo / "incoming"
    folders = [d for kind in checks.INCOMING_KINDS for d in sorted((root / kind).glob("*"))]
    folders += [d for d in sorted(root.glob("*")) if d.name not in checks.INCOMING_KINDS]
    return {d.relative_to(root).as_posix(): d for d in folders if d.is_dir()}


def is_kept(topic, keep):
    """Whether --keep-incoming names this topic, by the same rule as incoming_topic."""
    return topic_name(topic) in map(topic_name, keep)


def incoming_plan(repo, exported, classic, keep, snapshot=None):
    """Check all topics before removing anything; also used before the release chain writes its changelog."""
    log, missing, done, candidates = [], [], [], []
    topics, failed = incoming_topics(repo), set()
    for name, topic in topics.items():
        if is_kept(name, keep):
            log.append({"topic": name, "kept": True})
            continue
        patches = sorted(topic.glob("*.patch"))
        if not patches:
            missing.append(name + "/ (no patches)")
            failed.add(name)
        matched, unmatched = [], []
        for p in patches:
            ident, author, subject = incoming_patch(p)
            hits = [(e[0], "patch-id") for e in exported if e[1] == ident]
            hits = hits or [(e[0], "author+subject") for e in exported if (e[2], e[3]) == (author, subject)]
            if len(hits) != 1:
                unmatched.append((p.name, ident, subject, bool(hits)))
            else:
                matched.append({"topic": name, "patch": p.name, "in": hits[0][0], "matched_by": hits[0][1]})
        if classic and unmatched and not matched and not any(ambiguous for _, _, _, ambiguous in unmatched):
            candidates.append((name, unmatched))
        else:
            missing.extend(f"{name}/{file}" for file, _, _, _ in unmatched)
            failed.update([name] if unmatched else [])
            log.extend(matched)
            done.append(topic)
    if candidates:
        classic_pairs = incoming_classic_pairs(classic, {subject for _, patches in candidates
                                                          for _, _, subject, _ in patches})
        for topic, patches in candidates:
            absent = [file for file, ident, subject, _ in patches if (subject, ident) not in classic_pairs]
            if absent:
                missing.extend(f"{topic}/{file}" for file in absent)
                failed.add(topic)
            else:
                log.append({"topic": topic, "kept": True, "reason": "classic-series-not-shipped"})
    if missing:
        hints = "; ".join(f"{topic} -> {incoming_group_hint(repo, topics[topic], snapshot or {})}" for topic in sorted(failed))
        raise ValueError(f"Merged incoming patches not found exactly once in the new series (import them, or pass "
                         f"--keep-incoming <topic>): {missing}. Import group hints: {hints}")
    return log, done


INCOMING_REFS = re.compile(r"(?i)\bRefs(?:[ \t]+|[ \t]*[:：][ \t]*)ModAVD/ModAVD#[0-9]+\b")


def classic_hold_context(repo, topic):
    """Find associated fragments and PRs at the commits that introduced this topic's patches."""
    # The commits that wrote the patches: with every folder the topic may have been in, a move is a rename and not one of
    # them.
    commits = git(repo, "log", "--find-renames=100%", "--diff-filter=A", "--format=%H", "HEAD", "--",
                  *(f":(glob)incoming/{folder}{topic_name(topic)}/*.patch"
                    for folder in ("", *(kind + "/" for kind in checks.INCOMING_KINDS)))).splitlines()
    fragments, prs, refs = set(), set(), False
    missing_fragments = set()
    for commit in commits:
        subject = git(repo, "show", "-s", "--format=%s", commit)
        if pr := PR_SUFFIX.search(subject):
            prs.add(int(pr[1]))
        refs |= bool(INCOMING_REFS.search(git(repo, "show", "-s", "--format=%B", commit)))
        paths = git(repo, "diff-tree", "--root", "--no-commit-id", "--name-only", "--no-renames",
                    "-r", "-z", commit).split("\0")
        for path in paths:
            if path.startswith(checks.FRAGMENT_DIR + "/") and path != f"{checks.FRAGMENT_DIR}/{checks.FRAGMENT_README}":
                if (repo / path).is_file():
                    fragments.add(path)
                else:
                    missing_fragments.add(path)
    if missing_fragments:
        # Ask Git for the original path as well as the commit, so one recoverable rename cannot excuse an
        # unrelated, completely rewritten fragment from the same commit.
        for name in fragment_blobs(repo, "HEAD"):
            path = f"{checks.FRAGMENT_DIR}/{name}"
            if path in fragments:
                continue
            history = git(repo, "log", "-1", "--format=%H", "--name-only",
                          *fragment_add_history("HEAD", name))
            lines = [line for line in history.splitlines() if line]
            if lines and lines[0] in commits:
                fragments.add(path)
                missing_fragments.difference_update(lines[1:])
    context = {"topic": topic, "fragments": sorted(fragments), "prs": sorted(prs), "refs": refs}
    if missing_fragments:
        context["unresolved_fragments"] = sorted(missing_fragments)
    return context


def next_only_incoming_plan(args):
    """Read-only plan from the actual artifact inputs, using the same validation and matcher as Step 4."""
    repo = release_repository(args.repository, getattr(args, "protect", None))
    engine = next_engine_info(args.next_engine, args.next_engine_manifest, args.version, repo / "patches/series.json",
                              repository=repo, require_rebuilt=getattr(args, "require_rebuilt_engine", False))
    window = verified_window_registration(args.baseline, (args.window_archive, args.window_manifest),
                                          args.version, args.window_source,
                                          published=getattr(args, "window_reuse_package", None),
                                          require_rebuilt=getattr(args, "require_rebuilt_engine", False))
    snapshot = {"next_only": True, "engine_next": engine, "version": args.version, "window_sources": window}
    exported, classic = incoming_groups(snapshot, repo, True)
    planned, _ = incoming_plan(repo, exported, classic, set(args.keep_incoming or []), snapshot)
    print(json.dumps([classic_hold_context(repo, e["topic"]) for e in planned
                      if e.get("reason") == "classic-series-not-shipped"], ensure_ascii=False))


def incoming(args):
    """Check every topic against the shipped series before removing any of them."""
    out = Path(args.output)
    repo = release_repository(args.repository, getattr(args, "protect", None))
    keep = set(args.keep_incoming or [])
    next_only = getattr(args, "next_only", False)
    snapshot_file = out / "snapshot.json"
    snapshot = load(snapshot_file) if next_only or snapshot_file.is_file() else {}
    exported, classic = incoming_groups(snapshot, repo, next_only, out)
    log, done = incoming_plan(repo, exported, classic, keep, snapshot)
    contexts = [classic_hold_context(repo, e["topic"]) for e in log if e.get("reason") == "classic-series-not-shipped"]
    unresolved = [p for c in contexts for p in c.get("unresolved_fragments", ())]
    unexpected = [c["topic"] for c in contexts if getattr(args, "require_planned_incoming", False)
                  or c["fragments"] or c.get("unresolved_fragments")]
    if unexpected:
        detail = (f" Cannot trace missing changelog fragments: {unresolved}. Review the replacement notes; "
                  "pass -Hold ModAVD:<file> to collect-changelog.ps1 for any still describing the unshipped fix."
                  if unresolved else "")
        raise ValueError(f"Classic-only incoming topics need an explicit hold in the release notes: {unexpected}; "
                         "collect the changelog and run packaging again with --keep-incoming for the same topics."
                         + detail)
    for topic in done:
        # Keep the checkout's own line-ending settings (STATUS_ENV); real local changes still stop git rm (no -f).
        run("git", "-C", repo, "--no-optional-locks", "rm", "-r", "-q", "--", topic.relative_to(repo).as_posix(),
            env=STATUS_ENV)
    save(out / "logs/incoming.json", log)
    save(out / "logs/incoming-author-subject.json", [e for e in log if e.get("matched_by") == "author+subject"])
    kept = [e["topic"] for e in log if e.get("kept")]
    print(f"Incoming: {len(done)} topics found in the new series and removed from the repository; kept {kept or 'none'}")

def replay(args):
    out = Path(args.output)
    summaries = []
    for s in load(out / "logs/patch-series.json"):
        work = out / "work/replay" / s["dir"].replace("/", "-")
        work.mkdir(parents=True)
        repo = Path(args.emu_src) / s["repo"]
        objects = git(repo, "rev-parse", "--path-format=absolute", "--git-path", "objects")
        git(work, "init", "-q")
        (work / ".git/objects/info/alternates").write_text(Path(objects).as_posix() + "\n", encoding="utf-8", newline="\n")
        git(work, "config", "user.name", "qiyinxi")
        git(work, "config", "user.email", "qiyinxi@foxmail.com")
        git(work, "config", "gc.auto", "0")
        git(work, "config", "maintenance.auto", "false")
        git(work, "checkout", "-q", "--detach", s["base"])
        files = sorted(export_dir(out, s).glob("*.patch"))
        git(work, "am", "--keep-cr", "-q", *files)
        commits = git(work, "rev-list", "--reverse", s["base"] + "..HEAD").splitlines()
        trees = [git(work, "rev-parse", c + "^{tree}") for c in commits]
        authors = git(work, "log", "--reverse", "--format=%an <%ae>", s["base"] + "..HEAD").splitlines()
        # Each author is checked against its own message: an upstream author only on an upstream cherry-pick.
        log = git(work, "log", "--format=%an <%ae>%x00%B%x01", s["base"] + "..HEAD")
        if trees != s["trees"] or authors != s["authors"] or not checks.commits_allowed(log):
            raise ValueError(f"Replayed trees/authors/trailers differ: {s['dir']}")
        summaries.append({"series": s["dir"], "commits": len(commits), "tree_mismatches": 0, "authors": sorted(set(authors))})
        print(f"Replayed {s['dir']}: {len(commits)} commits, every tree equal")
    save(out / "logs/patch-replay.json", summaries)


def copy_next_shared_sources(archive, dest):
    """Carry the reviewed source inputs of the retained qemu-img/runtime. Source-only provenance is separate
    from the binary package; don't publish the donor build's Classic runtime or overwrite its historical metadata."""
    origin = read_sums(REPO / "release" / f"{NEXT_SHARED_RELEASE}.sources.SHA256SUMS.txt")
    prefix = NEXT_SHARED_SOURCES.removesuffix(".zip") + "/"
    renamed = {"SOURCES.txt": "shared-runtime-SOURCES.txt",
               "manifest-aosp-base.xml": "shared-runtime-aosp-base.xml",
               f"manifest-{NEXT_SHARED_RELEASE}.xml": "shared-runtime-classic-inputs.xml"}
    summary = []
    with Path(archive).open("rb") as stream, inspect_published_zip(stream, NEXT_SHARED_SOURCES) as z:
        names = [entry.orig_filename for entry in z.infolist() if not entry.is_dir()]
        if len(set(names)) != len(names) or set(names) != {prefix + n for n in (*origin, "SHA256SUMS.txt")}:
            raise ValueError("Shared Next runtime source archive differs from the published source inventory")
        for name, digest in sorted(origin.items()):
            # These are to be regenerated from the *current* candidate's component sources instead.
            if name == OWN_SOURCES_NAME or name.startswith("InstallerX-Revived-"):
                continue
            safe_rel(name)
            if "/" in name:
                raise ValueError("Unexpected subdirectory in the reviewed shared runtime source inventory")
            key = renamed.get(name, name)
            with z.open(prefix + name) as inp, (dest / key).open("xb") as target:
                shutil.copyfileobj(inp, target)
            if sha(dest / key) != digest:
                raise ValueError(f"Shared runtime source member hash differs: {name}")
            summary.append({"file": key, "action": "reused", "sha256": digest})
    return summary


def next_only_sources(out, dest, data, args):
    registration = data.get("window_sources")
    if not registration or window_registration(
            args.baseline, data["version"], getattr(args, "window_source", None),
            built=window_built_version(registration, None)) != registration:
        raise ValueError("Independent window source registration is absent or changed; cannot bundle Next-only sources")
    disk_budget(dest, args.min_free_gb)
    summary = copy_next_shared_sources(args.next_shared_sources, dest)
    qt = registration["qt_6_5_3"]
    if {n: sha(dest / n) for n in qt} != qt:
        raise ValueError("Independent window Qt source hashes differ from the frozen baseline")
    lock = dest / "window-source-lock.json"
    save(lock, registration["lock"])
    summary.append({"file": lock.name, "action": "registered", "sha256": sha(lock)})
    own = data["own"]
    summary.append(own_sources(out, dest, own))
    text = (f"ModAVD {data['version']}: Windows Next-only / 仅新引擎。\n"
            f"Shared Windows disk tools (qemu-img and its runtime DLLs): official ModAVD v{NEXT_SHARED_RELEASE}; "
            "see shared-runtime-SOURCES.txt, the two shared-runtime XML records and the retained source archives. "
            "The original Classic launcher and QEMU runtime are not in the Windows package.\n"
            + own_sources_text(own) + window_sources_text(registration)
            + engine_next_sources_text(data["engine_next"], version=data["version"]))
    if installer := own.get("installer"):
        summary.append(installer_sources(out, dest, installer))
        text += installer_sources_text(installer)
    if profile := own.get("kernelsu_next"):
        text += ksu_sources_text(profile)
    if own.get("bridge_next"):
        text += "\nNext arm64 bridge: ModAVDBridge/bridge in modavd-src.tar.xz; build both libraries with -Next.\n"
    text += community_sources_text(own)
    (dest / "SOURCES.txt").write_text(text, encoding="utf-8")
    save(out / "logs/source-assets.json", summary)
    print(f"Next-only sources: {len(summary)} verified shared and current sources; no Classic build export")


def sources(args):
    out = Path(args.output)
    data = load(out / "snapshot.json")
    baseline = Path(args.baseline)
    runtime, window = data.get("window_runtime"), data.get("window_sources")
    if bool(runtime) != bool(window) or (window and window != window_registration(
            baseline, data["version"], getattr(args, "window_source", None),
            built=window_built_version(window, None))):
        raise ValueError("Independent window source registration differs from the assembled package")
    dest = out / "source"
    dest.mkdir()
    if data.get("next_only"):
        next_only_sources(out, dest, data, args)
        return
    old_manifest = ET.parse(MANIFEST_MAS30).getroot()
    new_text = data.get("manifest_xml") or MANIFEST_MAS30.read_text(encoding="utf-8")
    new_manifest = ET.fromstring(new_text)
    old = {p.get("path"): p.get("revision") for p in old_manifest.findall("project")}
    new = {p.get("path"): p.get("revision") for p in new_manifest.findall("project")}
    source_projects = (HERE / "config/source-projects.txt").read_text(encoding="utf-8-sig").splitlines()
    source_projects = [p for p in source_projects if p and not p.startswith("#")]
    # Changes to prebuilts invalidate their source correspondence. Fail closed until the new bundle is reviewed.
    supported = set(source_projects) | {s["repo"] for s in data["series"]}
    unsupported = [p for p in old if old[p] != new.get(p) and p not in supported]
    if unsupported:
        raise ValueError(f"Other manifest projects changed; review prebuilt source attachments first: {unsupported}")
    replaced = {p.replace("/", "-") + "-" + old[p][:12] + ".tar.xz" for p in source_projects if new[p] != old[p]}
    installer = (data.get("own") or {}).get("installer")
    community = community_sources_text(data.get("own") or {})
    summary = []
    sums = baseline_sums(baseline)
    for name, expected in sums.items():
        if name.endswith(".zip") or name in replaced:
            continue
        if data["build"] != "mas30" and name in {"manifest-mas30.xml", "manifest-aosp-base.xml", "SOURCES.txt"}:
            continue
        if data["build"] == "mas30" and (installer or community) and name == "SOURCES.txt":
            if sha(baseline / "source" / name) != expected:
                raise ValueError(f"Reused source hash differs: {name}")
            continue
        copy(baseline / "source" / name, dest / name)
        if sha(dest / name) != expected:
            raise ValueError(f"Reused source hash differs: {name}")
        summary.append({"file": name, "action": "reused", "sha256": expected})
    for project in source_projects:
        if old[project] == new[project]:
            continue
        disk_budget(out, args.min_free_gb)
        rev = new[project]
        name = project.replace("/", "-") + "-" + rev[:12] + ".tar.xz"
        tar = out / "work" / (name[:-3])
        repo = Path(args.emu_src) / project
        git(repo, "archive", "--format=tar", "--prefix=" + project + "/", "-o", str(tar), rev)
        with open(tar, "rb") as src, lzma.open(dest / name, "wb", preset=6) as target:
            shutil.copyfileobj(src, target)
        summary.append({"file": name, "action": "archived", "revision": rev, "sha256": sha(dest / name)})
    if data["build"] != "mas30":
        # this build's own series (patches/series.json is the release checkout's, all versions); the manifests describe
        # the classic engine, so a window-only build's window/ groups are left to patches/ and the source repositories
        series = [{k: v for k, v in s.items() if k not in ("trees", "authors", "path")} for s in load(out / "logs/patch-series.json")
                  if not s["dir"].startswith(WINDOW_PREFIX)]
        published_series = load(Path(data["own"]["modavd"]["repo"]) / "patches/series.json")
        (dest / ("manifest-" + data["build"] + ".xml")).write_text(
            annotated_manifest(MANIFEST_MAS30.read_text(encoding="utf-8"), new_manifest, data["build"], series,
                               data["upstream"], published_series),
            encoding="utf-8")
        base = ET.fromstring(new_text)
        for p in base.findall("project"):
            for s in data["series"]:
                if p.get("path") == s["repo"]:
                    p.set("revision", s["base"])
        (dest / "manifest-aosp-base.xml").write_text(
            annotated_manifest((baseline / "source/manifest-aosp-base.xml").read_text(encoding="utf-8-sig"), base,
                               data["build"], series, data["upstream"], published_series),
            encoding="utf-8")
        # Reusing a build does not regenerate the manifest just to change its header date.
        for manifest in dest.glob("manifest-*.xml"):
            original = Path(data["own"]["modavd"]["repo"]) / "manifests" / manifest.name
            if original.is_file():
                old_text = original.read_text(encoding="utf-8")
                new_text = manifest.read_text(encoding="utf-8")
                date = r"\d{4}-\d{2}-\d{2} 生成"
                if re.sub(date, "", old_text, count=1) == re.sub(date, "", new_text, count=1):
                    shutil.copyfile(original, manifest)
        text = (baseline / "source/SOURCES.txt").read_text(encoding="utf-8-sig")
        # "ModAVD-37.2.10-mas30.zip" is the main ZIP name, which is now ModAVD-<version>-<platform>.zip.
        text = text.replace("ModAVD-37.2.10-mas30", package_name(data["version"])).replace("37.2.10-mas30", data["version"])
        text = text.replace("mas-30", pkg_build_id(build_number(data["build"]))).replace("mas30", data["build"])
        for p in source_projects:
            text = text.replace(p.replace("/", "-") + "-" + old[p][:12], p.replace("/", "-") + "-" + new[p][:12])
        summary.append(own_sources(out, dest, data["own"]))
        text = text.rstrip("\n") + "\n" + own_sources_text(data["own"])
        (dest / "SOURCES.txt").write_text(text, encoding="utf-8")
    if installer:
        summary.append(installer_sources(out, dest, installer))
        sources_txt = dest / "SOURCES.txt"
        base_text = (sources_txt if sources_txt.is_file() else baseline / "source/SOURCES.txt").read_text(encoding="utf-8-sig")
        section = 7 if data["build"] != "mas30" else 6
        sources_txt.write_text(base_text.rstrip("\n") + "\n" + installer_sources_text(installer, section=section), encoding="utf-8")
    if data.get("engine_next"):
        sources_txt = dest / "SOURCES.txt"
        base_text = (sources_txt if sources_txt.is_file() else baseline / "source/SOURCES.txt").read_text(encoding="utf-8-sig")
        section = engine_next_sources_text(data["engine_next"], version=data["version"])
        if profile := data.get("own", {}).get("kernelsu_next"):
            section += ksu_sources_text(profile)
        if data.get("own", {}).get("bridge_next"):
            section += "\nNext arm64 bridge: ModAVDBridge/bridge in modavd-src.tar.xz; build both libraries with -Next.\n"
        sources_txt.write_text(base_text.rstrip("\n") + "\n" + section, encoding="utf-8")
    if window:
        present = {a["file"]: a["sha256"] for a in summary}
        if any(present.get(name) != digest for name, digest in window["qt_6_5_3"].items()):
            raise ValueError("Independent window source bundle is missing a registered Qt source asset")
        save(dest / "window-source-lock.json", window["lock"])
        summary.append({"file": "window-source-lock.json", "action": "registered",
                        "sha256": sha(dest / "window-source-lock.json")})
        sources_txt = dest / "SOURCES.txt"
        first = (sources_txt if sources_txt.is_file() else baseline / "source/SOURCES.txt").read_text(encoding="utf-8-sig")
        sources_txt.write_text(first.rstrip("\n") + "\n" + window_sources_text(window), encoding="utf-8")
    if community:
        sources_txt = dest / "SOURCES.txt"
        base_text = (sources_txt if sources_txt.is_file() else baseline / "source/SOURCES.txt").read_text(encoding="utf-8-sig")
        sources_txt.write_text(base_text.rstrip("\n") + "\n" + community, encoding="utf-8")
    save(out / "logs/source-assets.json", summary)
    print(f"Source assets: reused {sum(s['action']=='reused' for s in summary)}, archived {sum(s['action']=='archived' for s in summary)}")


def window_sources_text(window):
    lock = window["lock"]
    def replay_line(p):
        reused = (f"; unchanged from {p['reuse']['from_release']} (no new patches)" if "reuse" in p else "")
        return f"  {p['repo']} @ {p['commit']}: patches/{p['patch_group']}/; tree {p['tree']}{reused}"
    replay = "\n".join(replay_line(p) for p in lock["projects"] if "patch_group" in p)
    count = len(lock["projects"])
    qt = "\n".join(f"  {digest}  {name}" for name, digest in window["qt_6_5_3"].items())
    reuse = window.get("reuse")
    reused = (f"  Reused unchanged from ModAVD {reuse['tag']} (tag commit {reuse['commit']}): the window built for "
              f"{reuse['version']}, byte-identical to the one in its published {reuse['package']} (SHA-256 "
              f"{reuse['package_sha256']}). Its sources below are the ones published with {reuse['tag']}; "
              "this release adds no window source branch, tag or patch group.\n") if reuse else ""
    return ("\n独立窗口 / Independent Fishtank window (sdk/emulator/window/)\n"
            f"  Release lock: {lock['release_version']}; window-source-lock.json lists {count} public project URLs and commits.\n"
            f"{reused}"
            f"  ModAVD public manifests/window.xml @ {lock['manifest_commit']}; SHA-256 {lock['manifest_sha256']} (LF).\n"
            "  Patched public sources (patches and original licences: patches/BASE.md in the ModAVD repository):\n"
            f"{replay}\n"
            "  Qt 6.5.3, including WebEngine: the same eight official module source tarballs as 0.53.0,\n"
            "  shipped in this source bundle, matching the published 0.53.0 source checksums.\n"
            f"  Upstream Qt Project source: {WINDOW_QT_UPSTREAM}\n"
            f"  ModAVD source mirror (unmodified upstream tarballs): {WINDOW_QT_SOURCE_OFFER}\n"
            f"  Mirror checksum file: {WINDOW_QT_SOURCE_SUMS}\n"
            f"{qt}\n"
            "  Rebuild (pinned Repo manifest, sparse checkout, Fishtank build and packaging):\n"
            "  https://github.com/ModAVD/ModAVD/blob/main/tools/build/README.en.md#independent-fishtank-archive-e33\n"
            "  This records the release source convention; it is not a reconstruction of the exact\n"
            "  upstream Qt Windows CI inputs. Refer to sdk/emulator/window/LICENSES for licences and notices.\n")


def own_sources_text(own):
    """Section 6 of SOURCES.txt: what modavd-src holds and which public version each part is."""
    m, ime, extras = own["manager"], own["ime"], own.get("extras")
    shim = bool(extras) and MUMU_SHIM in extras.get("files", {})
    text = OWN_SOURCES_TEXT.format(
        name=OWN_SOURCES_NAME, manager_tag=m["tag"], manager_commit=m["commit"][:12], manager_version=m["version"], go=m["go"],
        manager_rebuild=("按该 tag 的组件发布说明，在临时源码副本注入所选管理器版本、运行 go generate ./cmd/modavd-gui，再用 build.ps1 编译。"
                         if pins.independent_manager(m["tag"]) else "用该 tag 自带的 build.ps1 编译。"),
        modavd_commit=own["modavd"]["commit"], bridge_tag=own["bridge"]["tag"], bridge_commit=own["bridge"]["commit"],
        ime=OWN_SOURCES_IME_TEXT.format(ime_tag=ime["tag"], ime_commit=ime["commit"][:12]) if ime else "",
        launcher=OWN_SOURCES_LAUNCHER_TEXT.format(**own["launcher"]) if own.get("launcher") else "",
        extras=OWN_SOURCES_EXTRAS_TEXT.format(
            extras_tag=extras["tag"], extras_commit=extras["commit"][:12],
            shim="和 mumu-shim\\shell\\sdk\\external_renderer_ipc.dll（MuMu 兼容外壳）" if shim else "",
            shim_asset="、external_renderer_ipc.dll" if shim else "")
        if extras else "")
    if part := own.get("digitalis"):
        text += (f"\nDigitalis translator: modavd-src/ModAVDDigitalis at {part['tag']} ({part['commit']}). "
                 f"The component's {digitalis.DIRECTORY}/SOURCES.json records upstream source and AOSP image identities.\n")
        for key, (url, commit) in sorted(part["upstream"].items()):
            text += f"  {key}: {url} @ {commit}\n"
    return text


def own_sources(out, dest, own):
    """OWN_SOURCES_NAME into dest: OWN_SOURCES_ROOT (LICENSE, NOTICE) from this repository's HEAD at the root of
    modavd-src/, then the public repositories as published, each under its own folder (see OWN_SOURCES_NAME).
    Reproducible: git archive stamps every entry with its commit time and fixed owner and modes, the root files get
    the newest of those commit times, the parts go in a fixed order, xz at a fixed preset."""
    if changed(REPO, OWN_SOURCES_ROOT["NOTICE"]):
        raise ValueError("Commit the source NOTICE before packaging")
    tools_commit = git(REPO, "rev-parse", "HEAD")
    parts = [("ModAVDManager", own["manager"]["repo"], own["manager"]["commit"], [])]
    if own["ime"]:
        parts.append(("ModAVDHostIME", own["ime"]["repo"], own["ime"]["commit"], []))
    if own.get("launcher"):
        parts.append(("ModAVDLauncher", own["launcher"]["repo"], own["launcher"]["commit"], []))
    if own.get("extras"):
        parts.append(("ModAVDExtras", own["extras"]["repo"], own["extras"]["commit"], []))
    for key in ("bridge", "kernelsu", "digitalis"):
        if key == "digitalis" and key not in own:
            continue
        part = own[key]
        parts.append((pins.REPOSITORIES[key], part["repo"], part["commit"], []))
    for key, part in community_parts(own):
        parts.append((pins.REPOSITORIES[key], part["source_checkout"], part["source_commit"], []))
    if (next_module := own.get("kernelsu_next_module")) and next_module["commit"] != own["kernelsu"]["commit"]:
        parts.append(("ModAVDKernelSU-NextModule", next_module["repo"], next_module["commit"], []))
    work = out / "work/modavd-src"
    work.mkdir(parents=True, exist_ok=True)
    for folder, path, commit, paths in parts:
        git(path, "archive", "--format=tar", f"--prefix=modavd-src/{folder}/", "-o", str(work / f"{folder}.tar"), commit,
            *(["--", *paths] if paths else []))
    mtime = max(int(git(path, "show", "-s", "--format=%ct", commit)) for _, path, commit, _ in parts)
    tar = work / OWN_SOURCES_NAME[:-3]
    with tarfile.open(tar, "w", format=tarfile.PAX_FORMAT) as target:
        for entry, path in OWN_SOURCES_ROOT.items():
            repo, rev = ((own["modavd"]["repo"], own["modavd"]["commit"]) if entry == "LICENSE"
                         else (REPO, tools_commit))
            blob = run("git", "-C", repo, "--no-optional-locks", "cat-file", "blob", f"{rev}:{path}")
            if entry == "LICENSE" and hashlib.sha256(blob).hexdigest() != AGPL_SHA256:
                raise ValueError(f"{path} at {rev[:12]} is not the AGPL-3.0 full text with LF line endings")
            info = tarfile.TarInfo("modavd-src/" + entry)
            info.size, info.mtime, info.mode, info.uname, info.gname = len(blob), mtime, 0o644, "root", "root"
            target.addfile(info, io.BytesIO(blob))
        for folder, *_ in parts:
            with tarfile.open(work / f"{folder}.tar") as source:
                for member in source:
                    target.addfile(member, source.extractfile(member) if member.isfile() else None)
    with open(tar, "rb") as src, lzma.open(dest / OWN_SOURCES_NAME, "wb", preset=6) as target:
        shutil.copyfileobj(src, target)
    return {"file": OWN_SOURCES_NAME, "action": "archived", "revisions": {folder: commit for folder, _, commit, _ in parts},
            "sha256": sha(dest / OWN_SOURCES_NAME)}


def installer_sources_text(info, section=7):
    return (f"\n{section}. InstallerX-Revived: {info['asset']} is mirrored with corresponding GPL-3.0 source.\n"
            f"   {info['url']}/releases/tag/{info['tag']} — source archive: {info['archive']}\n")


def engine_next_sources_text(info, version=None):
    """Section 8 of SOURCES.txt: the new engine's version, baseline and artifact, its upstream
    projects (QEMU, gfxstream, patched libslirp) with their bases, the patch directories and public source
    repositories, and the patch series. `version` is the package's (the QEMU source branch and tag
    follow the release, not the engine's own build)."""
    version = version or info["version"]
    reuse = info.get("reuse")
    if reuse:
        version = reuse["tag"].removeprefix("v")
    qemu = next((g for g in info["series"] if g["repo"] == NEXT_PATCH_REPOS["qemu"]), None)
    gfxstream = next((g for g in info["series"] if g["repo"] == NEXT_PATCH_REPOS["gfxstream"]), None)
    libslirp = next((g for g in info["series"] if g["repo"] == NEXT_PATCH_REPOS["libslirp"]), None)
    if reuse:
        qemu_patches = f"QEMU 11：沿用的 ModAVD 补丁在 reused-next-patches.zip 内的 patches/{qemu['dir']}/。"
    else:
        qemu_patches = f"QEMU 11：ModAVD 的补丁在 patches/{qemu['dir']}/。" if qemu else "QEMU 11：没有 ModAVD 补丁，照上游提交用。"
    if gfxstream:
        next_component_base(info, "gfxstream")
        where = "沿用的 ModAVD 补丁在 reused-next-patches.zip 内的" if reuse else "补丁在"
        gfxstream_source = (f"gfxstream {where} patches/{gfxstream['dir']}/，"
                            f"完整源码在 https://github.com/{NEXT_ENGINE_GFXSTREAM_REPO} 的 "
                            f"{next_engine_branch(version)} 分支（标签 {next_engine_tag(version)}）。")
    else:
        gfxstream_source = "gfxstream 没有 ModAVD 补丁，照上游提交用。"
    libslirp_source = ""
    if libslirp:
        next_component_base(info, "libslirp")
        where = "沿用的 ModAVD 补丁在 reused-next-patches.zip 内的" if reuse else "补丁在"
        ref = "" if reuse else f"{next_engine_branch(version)} 分支，"
        libslirp_source = (f"\n   libslirp {where} patches/{libslirp['dir']}/，"
                           f"完整源码在 https://github.com/{NEXT_ENGINE_LIBSLIRP_REPO} 的 {ref}标签 {next_engine_tag(version)}。"
                           "许可证是 BSD-3-Clause，部分文件是 MIT，见源码里的 COPYRIGHT 和各文件的文件头。")
    series = "\n".join(
        f"      {g['dir']}：{g['repo']}，基准 {g['base']}，{g['patches']} 个补丁，"
        + (f"构建时的头 {g['head']}，" if g.get("head") else "") + f"回放后的树 {g['tree']}"
        for g in info["series"])
    upstream = "\n".join(
        "   {name}：上游项目 {where}，提交 {commit}。".format(
            name="QEMU" if e["name"] == "qemu" else e["name"],
            where=NEXT_UPSTREAM_PROJECTS.get(e["name"], "(不在 AOSP 主清单里)"),
            commit=e["commit"])
        for e in info["upstream"])
    text = ENGINE_NEXT_SOURCES_TEXT.format(version=info["version"], base_commit=info["base_commit"],
                                          name=info["artifact"].get("name") or "?",
                                          sha256=info["artifact"]["sha256"], upstream=upstream,
                                          goldfish_dir=next_goldfish_dir(info), source_repo=NEXT_ENGINE_SOURCE_REPO,
                                          goldfish_branch=next_engine_goldfish_branch(version), qemu_repo=NEXT_ENGINE_QEMU_REPO,
                                          qemu_branch=next_engine_branch(version), qemu_tag=next_engine_tag(version),
                                          qemu_patches=qemu_patches, gfxstream_source=gfxstream_source,
                                          libslirp_source=libslirp_source, series=series)
    if not reuse:
        return text
    # Never point the corresponding-source offer at an advancing branch or this release’s unbuilt patches.
    return (text.replace(f"{next_engine_goldfish_branch(version)} 分支", f"标签 {reuse['tag']}")
            .replace(f"{next_engine_branch(version)} 分支（标签 {next_engine_tag(version)}）",
                     f"标签 {next_engine_tag(version)}")
            .replace("与本仓库 patches/series.json 的引擎补丁组逐项核对",
                     f"与上一发行标签 {reuse['tag']} 的引擎补丁组逐项核对")
            + f"   沿用 {info['version']} 成品 / Reused {info['version']} build. "
              "The exact patch group record and mailboxes are in engine-sources.json and reused-next-patches.zip.\n")


def installer_sources(out, dest, info):
    """Use the corresponding-source attachment from the same mirror release as the APK."""
    source = pins.check_path(info["archive_path"])
    name = safe_rel(info["archive"])
    with tarfile.open(source, "r:*") as archive:
        if not any(member.isfile() for member in archive):
            raise ValueError("InstallerX mirrored source attachment is empty")
    copy(source, dest / name)
    return {"file": name, "action": "mirrored", "tag": info["tag"], "sha256": sha(dest / name)}


def manifest_shape(root):
    return [(e.tag, sorted(e.attrib.items()), [(c.tag, sorted(c.attrib.items())) for c in e]) for e in root]


def annotated_manifest(template, expected, build, series, upstream, published_series):
    """Rewrite a reviewed mas30 manifest so its comments survive; fail closed unless it parses to `expected`."""
    text = template.replace("mas-30", pkg_build_id(build_number(build))).replace("emulator 37.2.10", "emulator " + upstream)
    text, n = re.subn(r"\d{4}-\d{2}-\d{2} 生成", datetime.date.today().isoformat() + " 生成", text)
    if n != 1:
        raise ValueError("Manifest header date not found")
    # Unchanged series keep their published directory, even when the snapshot exports them under this build.
    published = {(s["repo"], s["base"], s["head"]): s["dir"] for s in published_series}
    for s in series:
        directory = published.get((s["repo"], s["base"], s["head"]), s["dir"])
        text, n = re.subn(rf"(<!-- {re.escape(s['repo'])}：AOSP 基准 )[0-9a-f]{{40}}，本地分支 \S+ = 基准 \+ \d+ 个提交，HEAD [0-9a-f]{{40}} -->",
                          lambda m: f"{m[1]}{s['base']}，补丁系列 patches/{directory} = 基准 + {s['count']} 个提交，HEAD {s['head']} -->", text)
        if n != 1:
            raise ValueError(f"Manifest comment for {s['repo']} not found")
    for p in expected.findall("project"):
        text, n = re.subn(rf'(<project [^>]*path="{re.escape(p.get("path"))}"[^>]*revision=")[0-9a-f]{{40}}"',
                          lambda m: f'{m[1]}{p.get("revision")}"', text)
        if n != 1:
            raise ValueError(f"Manifest project {p.get('path')} not found once")
    if manifest_shape(ET.fromstring(text.encode("utf-8"))) != manifest_shape(expected):
        raise ValueError("Annotated manifest differs from the generated one")
    return text


def release_assets(out):
    """The packages (no top-level folder in the Windows ones) and the source bundles, in table order."""
    data = load(Path(out) / "snapshot.json")
    return [Path(out) / name for name in release_records.release_files(data["version"], data["packages"])]


# What release-assets.json also has about a package that got its version in the packaging run (platform_packages.py stamp): the files
# it was made from, as they are registered, and the versions of its components.
MADE_FROM = ("registered", "components")


def save_checksums(out, assets):
    """SHA256SUMS.txt and release-assets.json from {file name: its size and hash}, packages and source bundles first."""
    data = load(Path(out) / "snapshot.json")
    names = release_records.release_files(data["version"], data["packages"])
    (Path(out) / "SHA256SUMS.txt").write_text("".join(f"{assets[n]['sha256']}  {n}\n" for n in sorted(names)), encoding="utf-8")
    # release_records.recorded_packages reads the package list back from here
    packages = {p["file"]: {"platform": p["platform"], "full": p["full"]} for p in data["packages"]}
    save(Path(out) / "release-assets.json", {n: {"bytes": r["bytes"], "sha256": r["sha256"], **packages.get(n, {}), **{k: r[k] for k in MADE_FROM if k in r}}
                                             for n, r in assets.items()})


def sums(args):
    out = Path(args.output)
    assets = release_assets(out)
    if sorted(p for p in out.glob("ModAVD-*") if p.is_file()) != sorted(assets):
        raise ValueError("Expected exactly these packages and sources: " + ", ".join(p.name for p in assets))
    files = [p for p in (out / "source").iterdir() if p.name != "SHA256SUMS.txt"]
    records = {p.name: {"bytes": p.stat().st_size, "sha256": sha(p)} for p in [*assets, *files]}
    if read_sums(out / "source/SHA256SUMS.txt") != {p.name: records[p.name]["sha256"] for p in files}:
        raise ValueError("Internal source checksums differ")
    save_checksums(out, records)
    print(f"Checksums: {len(assets)} outer assets, {len(files)} inner source files")


def sync_manifests(source, repo):
    for p in Path(source).glob("manifest-*.xml"):
        target = Path(repo) / "manifests" / p.name
        if not target.exists() or sha(target) != sha(p):
            copy(p, target)


def bundle(args):
    out = Path(args.output)
    data = load(out / "snapshot.json")
    name = "ModAVD-" + data["version"] + "-sources"
    source = out / "source"
    if engine := data.get("engine_next"):
        next_sources = next_source_support()
        lock = next_sources.load_lock()
        next_sources.check_engine_base(lock, engine)
        check_staged_next_firmware(out, data["version"], lock)
        no_links(source)
        if load(source / next_sources.LOCK_NAME) != lock:
            raise ValueError("Next source offer: staged lock does not match the reviewed registration")
        next_sources.check_assets(source, lock)
        next_sources.check_shared_glib_files(source, lock)
        if next_sources.describe(lock, engine) not in (source / "SOURCES.txt").read_text(encoding="utf-8"):
            raise ValueError("Next source offer: staged SOURCES.txt is missing the registered Next sources")
    files = sorted(source.iterdir())
    (source / "SHA256SUMS.txt").write_text("".join(f"{sha(p)}  {p.name}\n" for p in files), encoding="utf-8")
    stage = out / "work/source-bundle" / name
    stage.mkdir(parents=True)
    for p in source.iterdir():
        copy(p, stage / p.name)
    archive = out / (name + ".zip")
    run(args.sevenzip, "a", "-tzip", "-mx0", "-mcu=on", archive, name, cwd=stage.parent)
    got = {}
    with zipfile.ZipFile(archive) as z:
        for e in z.infolist():
            safe_rel(e.orig_filename)
            if not e.orig_filename.startswith(name + "/") or (any(ord(c)>127 for c in e.orig_filename) and not e.flag_bits & 0x800):
                raise ValueError("Invalid source ZIP path/encoding")
            if e.is_dir():
                continue
            if e.compress_type != zipfile.ZIP_STORED or e.filename in got:
                raise ValueError("Source ZIP must store each file exactly once")
            with z.open(e) as f:
                got[e.filename[len(name)+1:]] = hashlib.file_digest(f, "sha256").hexdigest()
    if got != map_files(source):
        raise ValueError("Source bundle members differ")
    sync_manifests(source, release_repository(args.repository, args.protect))
    print(f"Stored source bundle: {len(files)} source files + internal SHA256SUMS.txt; manifests synchronized")


def render_changes(changes):
    """One `### 分类` block per category, in the fixed category order."""
    blocks = []
    for category in checks.CATEGORIES:
        if category in changes:
            blocks.append(f"### {category}\n\n" + "\n".join("- " + item for item in changes[category]))
    return "\n\n".join(blocks)


def render_changes_en(changes_en):
    """What's new: one `### Category` block per category of changes_en, in the fixed category order."""
    blocks = []
    for category in checks.CATEGORIES:
        name = CATEGORY_EN[category]
        if name in changes_en:
            blocks.append(f"### {name}\n\n" + "\n".join("- " + item for item in changes_en[name]))
    return "\n\n".join(blocks)


COMPONENT_LABELS = {
    "manager": ("管理器", "Manager"), "extras": ("截图库", "Capture library"),
    "ime": ("宿主输入法", "Host input method"), "launcher": ("应用列表桌面", "App list launcher"),
    "kernelsu": ("KernelSU 模块", "KernelSU modules"), "bridge": ("执行桥", "Execution bridge"),
    "digitalis": ("Digitalis 转译层", "Digitalis translator"),
    "installerx": ("InstallerX-Revived", "InstallerX-Revived"),
    **{name: tuple(f"{word} {ui['repository'].removeprefix('ModAVD-')}" for word in ("社区", "Community"))
       for name, ui in pins.COMMUNITY.items()},
}


def component_note_indexes(entry):
    updates = entry.get("component_updates", {})
    if not isinstance(updates, dict) or set(updates) - set(COMPONENT_LABELS):
        raise ValueError("Invalid component_updates names")
    claimed = {}
    for name, update in updates.items():
        if (not isinstance(update, dict) or set(update) - {"status"} != {"from", "to", "items"}
                or not isinstance(update["items"], dict)):
            raise ValueError(f"{name}: invalid component update fields")
        status = update.get("status")
        if "status" in update and (status not in ("split", "unknown", "held_back")
                or (status == "held_back") != (update["from"] is not None)
                or (status == "split" and name != "bridge")
                or (status in ("unknown", "held_back") and update["items"])):
            raise ValueError(f"{name}: invalid component update status")
        pins.tag_key(name, update["to"])
        if update["from"] is not None:
            pins.tag_key(name, update["from"])
            if update["from"] == update["to"]:
                raise ValueError(f"{name}: unchanged component in announcement")
        for category, positions in update["items"].items():
            length = len(entry["changes"].get(category, []))
            used = claimed.setdefault(category, set())
            if not isinstance(positions, list):
                raise ValueError(f"{name}: invalid component note indexes")
            for pos in positions:
                if type(pos) is not int or pos < 0 or pos >= length or pos in used:
                    raise ValueError(f"{name}: component note index is duplicate or outside the changelog")
                used.add(pos)
    if updates and "changes_en" not in entry:
        raise ValueError("Component updates need bilingual release notes")
    return claimed


def render_release_changes(entry, english=False):
    """Group component fragments for people; the machine comment still consumes every original item."""
    hidden = component_note_indexes(entry)
    get = (lambda c: entry["changes_en"][CATEGORY_EN[c]]) if english else entry["changes"].__getitem__
    product = {}
    for category in entry["changes"]:
        remaining = [item for index, item in enumerate(get(category)) if index not in hidden.get(category, ())]
        if remaining:
            product[CATEGORY_EN[category] if english else category] = remaining
    blocks = []
    for name, update in entry.get("component_updates", {}).items():
        label = COMPONENT_LABELS[name][int(english)]
        previous, status = update["from"], update.get("status")
        # The bundled version itself links to that component's Release page.
        current = f"[{update['to']}](https://github.com/ModAVD/{pins.REPOSITORIES[name]}/releases/tag/{update['to']})"
        if status == "split":
            version = (f"split from ModAVD, first standalone release {current}" if english
                       else f"从主仓拆出，首个独立版本 {current}")
        elif status == "unknown":
            version = current
        elif status == "held_back":
            version = (f"held at {current} (previous bundle: {previous})" if english
                       else f"暂缓在 {current}（上一整包：{previous}）")
        elif previous:
            version = f"{previous} → {current}"
        else:
            version = f"New: {current}" if english else f"新增 {current}"
        only = ("" if name not in pins.COMMUNITY else " (only in the -full package)" if english else "（只在 full 包里）")
        blocks.append(f"- **{label} {version}**{only}")
        for category in checks.CATEGORIES:
            for index in update["items"].get(category, ()):
                blocks.append(f"  - {get(category)[index]}")
    if blocks:
        heading = "Component updates" if english else "组件更新"
        return (render_changes_en(product) if english else render_changes(product),
                f"## {heading}\n\n" + "\n".join(blocks))
    return (render_changes_en(product) if english else render_changes(product)), ""


def text_fields(version, number, upstream, changelog, *, log=None):
    """Render the bundle identity for readers; preserve the updater's complete machine record."""
    if log is None:
        log = read_changelog(changelog, version, number)
    if "changes_en" not in log[0]:
        raise ValueError(f"changelog.json: v{version} 没有英文条目（changes_en），重新跑 collect-changelog.ps1 / the v{version} "
                         f"entry has no English items (changes_en): collect it again with collect-changelog.ps1")
    machine = {"version": "v" + version, "build": number, "upstream": upstream, "min_automas": log[0]["min_automas"]}
    machine.update({k: log[0][k] for k in checks.UPDATER_FIELDS if k in log[0]})
    # Newest first, as many versions as fit: up to MACHINE_VERSIONS, the oldest dropped while the line is over
    # MAX_MACHINE_CHARS (0.45.0: ten versions came to 8264). Only this version alone being too long is left over.
    for count in range(min(checks.MACHINE_VERSIONS, len(log)), 0, -1):
        machine["changes"] = {e["version"]: e["changes"] for e in log[:count]}
        line = checks.machine_line(machine)
        if len(line) <= checks.MAX_MACHINE_CHARS:
            break
    changes, updates = render_release_changes(log[0])
    changes_en, updates_en = render_release_changes(log[0], english=True)
    return {"MACHINE": line, "VERSION": version,
            "PRODUCT_CHANGES": "\n\n## 更新内容\n\n" + changes if changes else "",
            "COMPONENT_UPDATES": ("\n\n" + updates) if updates else "",
            "CHANGES_EN": ("\n\n## What's new\n\n" + changes_en) if changes_en else "",
            "COMPONENT_UPDATES_EN": ("\n\n" + updates_en) if updates_en else ""}


def render_notes(fields, *, windows=True):
    name = "release-notes.template.md" if windows else "release-notes.platforms.template.md"
    text = (HERE / name).read_text(encoding="utf-8")
    for key, value in {"PLATFORM_NOTES": "", **fields}.items():
        text = text.replace("{{" + key + "}}", value)
    if "{{" in text:
        raise ValueError("Unfilled template variable")
    return text


# A rendered asset row is this long whatever the file: name, size and hash all sit below the separator.
SAMPLE_ASSETS = {"PACKAGE_ROWS": "| `ModAVD-0.0.0-win-x64.zip` | 1 字节 | `" + "0" * 64 + "` |",
                 "SOURCE_COUNT": "1", "SOURCE_BYTES": "1"}


def notes_budget(version, number, upstream, changelog):
    """How long the two limited parts of the release notes will be, from the texts alone: the machine-readable first
    line (MAX_MACHINE_CHARS) and the announcement above the separator (MAX_ANNOUNCEMENT_CHARS). Neither depends on the
    assets, so preflight and `notes-budget` tell before packaging, instead of step 7 after it (0.38.0: 9157 and 4532).
    Raises with both numbers when one is over; returns (machine, announcement)."""
    text = render_notes({**text_fields(version, number, upstream, changelog), **SAMPLE_ASSETS})
    lines = text.splitlines()
    machine = len(lines[0])
    upper = len("\n".join(lines[1:lines.index(checks.SEPARATOR)])) if checks.SEPARATOR in lines else 0
    over = []
    if machine > checks.MAX_MACHINE_CHARS:
        over.append(f"the machine-readable line would be {machine} chars, limit {checks.MAX_MACHINE_CHARS} even with this "
                    f"version's changelog.json items alone: shorten them at their issues and collect again")
    if upper > checks.MAX_ANNOUNCEMENT_CHARS:
        over.append(f"the announcement above the separator would be {upper} chars, limit {checks.MAX_ANNOUNCEMENT_CHARS} "
                    f"(this version's changelog.json items: shorten them at their issues and collect again)")
    if over:
        raise ValueError("Release notes too long: " + "; ".join(over))
    checks.check_announcement(text, "v" + version, number)
    return machine, upper


def describe_budget(machine, upper):
    near = [name for name, n, limit in [("machine line", machine, checks.MAX_MACHINE_CHARS),
                                        ("announcement", upper, checks.MAX_ANNOUNCEMENT_CHARS)] if n > 0.9 * limit]
    return (f"machine line {machine}/{checks.MAX_MACHINE_CHARS}, announcement {upper}/{checks.MAX_ANNOUNCEMENT_CHARS} chars"
            + (f" (WARNING: {' and '.join(near)} over 90% of the limit)" if near else ""))


def notes_budget_command(args):
    """`notes-budget`: the lengths, once changelog.json has this version's entry (no SDK or output needed)."""
    version = public_version(args)
    upstream =sdk_upstream(args.sdk) if args.sdk else "99.99.99"
    machine, upper = notes_budget(version, build_number(args.build), upstream, args.changelog)
    print(f"Release notes v{version}: {describe_budget(machine, upper)}"
          + ("" if args.sdk else "; upstream version assumed 99.99.99 (pass --sdk for the real one)"))


def platform_notes(version, packages, records):
    """The part of the announcement for each platform other than Windows, which its port writes itself. A package that was registered
    without a version can have older components than the Windows ones, so their versions come first."""
    import desktop_package as desktop
    text, others = "", [p for p in packages if p["platform"] != release_records.WINDOWS]
    for package in others:
        title = desktop.PLATFORMS[package["platform"]]["title"]
        name, (sources,) = title.split()[0], release_records.source_files(version, [package])
        text += f"\n### {title}\n\n"
        if found := records[package["file"]].get("components"):
            text += "这个包里的" + "，".join(f"{zh}是 {found[key]}" for key, zh in (("manager", "管理器"), ("digitalis", "Digitalis ")) if key in found) + "。\n"
            text += "This package has " + " and ".join(f"{en} {found[key]}" for key, en in (("manager", "Manager"), ("digitalis", "Digitalis")) if key in found) + ".\n\n"
        text += f"{desktop.release_notes(package['platform'])}\n\n"
        if release_records.has_windows(packages):
            last = package is others[-1]
            text += (f"{name} 包的源码在 `{sources}`{'；本页其余的包内容和源码说明针对 Windows 的包' if last else ''}。\n"
                     f"The sources of the {name} package are in `{sources}`"
                     f"{'; the other descriptions here are about the Windows packages' if last else ''}.\n")
        else:
            text += f"源码 / Sources: `{sources}`\n"
    return text


def notes(args):
    """The announcement. Sizes and hashes come from release-assets.json: the files need not be here."""
    out = Path(args.output)
    data = load(out / "snapshot.json")
    version, number = data["version"], build_number(data["build"])
    log = read_changelog(args.changelog, version, number)
    if data.get("next_only") is True:
        checks.check_next_only_update_policy(data, "v" + version)
        if log[0].get("next_only") is not True or log[0].get("min_updater") != data["min_updater"]:
            raise ValueError("Release notes update policy differs from the Next-only package")
    else:
        require_dual_engine_policy(log[0], data)
    windows, records = release_records.has_windows(data["packages"]), load(out / "release-assets.json")
    files = release_records.release_files(version, data["packages"])
    source_sizes = [r["bytes"] for name, r in records.items() if name not in files]
    fields = {**text_fields(version, number, data["upstream"], args.changelog, log=log),
              "PACKAGE_ROWS": "\n".join(f"| `{n}` | {records[n]['bytes']:,} 字节 | `{records[n]['sha256']}` |" for n in files),
              "PLATFORM_NOTES": platform_notes(version, data["packages"], records),
              "SOURCE_COUNT": str(len(source_sizes)), "SOURCE_BYTES": f"{sum(source_sizes):,}"}
    text = render_notes(fields, windows=windows)
    (out / "release-notes.md").write_text(text, encoding="utf-8")
    checks.check_notes(out / "release-notes.md", out / "SHA256SUMS.txt", {n: records[n]["bytes"] for n in files})
    checks.check_announcement(text, "v" + version, number)
    print("Release notes generated; announcement, checksums and asset sizes checked")


def platforms(args):
    """Put the records of other platforms' finished packages (platform_packages.py, one --platform-record for each) into this
    release's, and take out those of an earlier run; then write the checksums and the announcement anew. The packages
    themselves stay where they were published, and the Windows ones are not touched. One that was registered without a version
    is among the files of the packaging run, and its record with the other ones of that run."""
    out = Path(args.output)
    data, assets = load(out / "snapshot.json"), load(out / "release-assets.json")
    version, windows = data["version"], [p for p in data["packages"] if p["platform"] == release_records.WINDOWS]
    packages, others, origins = list(windows), {}, {}
    for path in args.platform_record or []:
        record = load(path)
        package = release_records.platform_package(version, record["platform"])
        if "files" not in record:
            made = out / "platforms" / f"{record['platform']}.json"
            if not made.is_file() or load(made)["registered"] != record["registered"]:
                raise ValueError(f"The packaging run did not put the version into the {record['platform']} package that is registered now. Assemble "
                                 "the packages again on GitHub, or register the package with its version")
            record = load(made)
        if package in packages:
            raise ValueError(f"--platform-record has two records for {package['platform']}")
        if set(record["files"]) != set(release_records.release_files(version, [package])):
            raise ValueError(f"{path} is not the record of {package['file']} and its sources")
        packages.append(package)
        others.update(record["files"])
        others[package["file"]] = {**others[package["file"]], **{k: record[k] for k in MADE_FROM if k in record}}
        origins[package["platform"]] = {k: record.get("registered", record)[k] for k in ("repo", "tag")}
    packages.sort(key=lambda p: list(release_records.EXTENSIONS).index(p["platform"]))
    if not packages:
        raise ValueError("A release without a Windows package needs --platform-record")
    earlier = release_records.release_files(version, data["packages"])
    inner = {name: record for name, record in assets.items() if name not in earlier}
    save(out / "snapshot.json", {**data, "packages": packages})
    known = {**assets, **others}
    save_checksums(out, {**{name: known[name] for name in release_records.release_files(version, packages)}, **inner})
    save(out / "logs/platforms.json", origins)   # where the publish script finds what it has to upload itself
    notes(args)


def platforms_only(args):
    """The output folder of a release without a Windows package, up to its packages, which `platforms` adds. Nothing of
    what the Windows packages are made from may have changed since the previous release (release-chain.ps1 checks it), so
    the patch records are the release branch's own, and what the previous one recorded about its engine is carried on."""
    out, repo = Path(args.output), Path(args.repository)
    version = public_version(args)
    rows = next_engine_rows((repo / "patches/BASE.md").read_text(encoding="utf-8-sig"))
    if not rows:
        raise ValueError("patches/BASE.md has no new engine to name in the machine-readable line")
    for name in ("series.json", "BASE.md"):
        copy(repo / "patches" / name, out / "patches" / name)
    save(out / "logs/patch-dirs.json", {})
    source, previous = out / "source", previous_release_tag(repo, version)
    source.mkdir()
    (source / "SOURCES.txt").write_text(f"ModAVD {version}: every package of this release has its sources in the archive "
                                        "of the same name ending in -sources.tar.gz.\n", encoding="utf-8")
    record = f"{previous.removeprefix('v')}.engine-sources.json"
    if (attached := HISTORY / previous / record).is_file():
        copy(attached, source / "engine-sources.json")
    elif git(repo, "ls-tree", previous, "--", f"release/{record}"):
        (source / "engine-sources.json").write_bytes(run("git", "-C", repo, "show", f"{previous}:release/{record}"))
    (source / "SHA256SUMS.txt").write_text("".join(f"{sha(p)}  {p.name}\n" for p in sorted(source.iterdir())), encoding="utf-8")
    save(out / "release-assets.json", {p.name: {"bytes": p.stat().st_size, "sha256": sha(p)}
                                       for p in sorted(source.iterdir()) if p.name != "SHA256SUMS.txt"})
    save(out / "snapshot.json", {"build": args.build, "version": version, "upstream": rows[0][1], "packages": [],
                                 "component_resolution_sha256": sha(args.resolved_components)})


def privacy_release(args):
    import privacy
    # The private rules never enter this repository: --private-rules (release.ps1 -PrivateRules), else MODAVD_PRIVATE_RULES.
    public_only = getattr(args, "public_rules_only", False)
    if public_only and (args.private_rules or privacy.PRIVATE_RULES_LOADED):
        raise ValueError("--public-rules-only with private rules loaded: the report would not say what was scanned")
    if args.private_rules:
        privacy.use_rules(args.private_rules)
    if not public_only and not privacy.PRIVATE_RULES_LOADED:
        raise ValueError(f"Private privacy rules not loaded (release.ps1 -PrivateRules, PrivateRules in the local "
                         f"configuration, or {privacy.PRIVATE_RULES_ENV}); refusing to scan with the public rules only")
    own_home = getattr(args, "own_home", False)
    if own_home:
        privacy.use_rules(privacy.PRIVATE_RULES_FILE, own_home=True)
    out = Path(args.output)
    files = []
    for scope in ["release", "patches", "source"]:
        for p in sorted((out / scope).rglob("*")):
            if p.is_file():
                # ZIPs already verified against release directory; archive members are scanned here.
                files.append((p, p.relative_to(out / scope).as_posix()))
    for name in ["SHA256SUMS.txt", "release-assets.json", "release-notes.md"]:
        files.append((out / name, name))
    # Packages of other platforms are not downloaded. One that is here all the same (an output from before, or somebody put
    # it here) is read as it is.
    files += [(p, p.name) for p in sorted(out.glob("ModAVD-*")) if privacy.is_source_archive(p.name)]
    allowlist = REPO / "scripts/privacy-allowlist.json"
    cache = getattr(args, "privacy_cache", None)
    if cache:
        # outside the output (-Force deletes it) and outside the checkouts (it would be committed)
        hit = inside(cache, [out, REPO] + ([args.repository] if getattr(args, "repository", None) else []))
        if hit:
            raise ValueError(f"The privacy cache must live outside the release output and the checkouts: {cache} is in {hit}")
        # the run that uploads (release.ps1 -DraftRelease) scans everything and only refreshes the cache
        report = cached_privacy_scan(privacy, files, allowlist, Path(cache),
                                     write_only=bool(getattr(args, "privacy_cache_write_only", False)))
    else:
        report = privacy.scan_files(files, allowlist)
    if public_only:
        report["rules"] = "public"
    if own_home:
        report["own_home"] = True
    save(out / "logs/privacy.json", report)
    from_cache = (f" ({report['cache']['hits']} files from the cache {cache}{', ' + report['cache']['note'] if report['cache']['note'] else ''}; "
                  f"{report['cache']['scanned']} scanned)" if cache else " (no cache)")
    print(f"Privacy: {report['files_scanned']} files/members{from_cache}, {len(report['allowed'])} reviewed exceptions, "
          f"{len(report['failures'])} failures", flush=True)
    if report["failures"]:
        raise ValueError("Privacy failures; see logs/privacy.json")


PRIVACY_CACHE_VERSION = 2


def privacy_fingerprint(privacy):
    """What a cached "clean" verdict depends on besides the file itself: the scanner's code, the rules it ran with
    (public and private), and the Python and Unicode versions (what counts as printable, and so which strings are
    checked, comes from the Unicode database). Any of them changing drops the whole cache. The allowlist is not in it:
    a cached entry keeps the exceptions it relied on, and a hit checks each against the current allowlist (adding
    exceptions never turns a clean file into a failing one; removing one sends the files that used it back to the
    scanner)."""
    import unicodedata
    h = hashlib.sha256(Path(privacy.__file__).read_bytes())
    h.update(json.dumps(privacy.RULE_SPECS, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    h.update(json.dumps([list(sys.version_info[:2]), unicodedata.unidata_version]).encode("utf-8"))
    return h.hexdigest()


PRIVACY_ALLOWED_FIELDS = ("member", "path", "rule", "file_sha256", "string_sha256")


def privacy_entry_ok(entry):
    """An entry as cached_privacy_scan writes it. Anything else is dropped and its file scanned again."""
    return (isinstance(entry, dict) and type(entry.get("files")) is int and entry["files"] >= 1
            and isinstance(entry.get("allowed"), list)
            and all(isinstance(a, dict) and all(isinstance(a.get(k), str) for k in PRIVACY_ALLOWED_FIELDS)
                    and all(k not in a or isinstance(a[k], str) for k in ("archive_sha256", "archive_member"))
                    for a in entry["allowed"]))


def privacy_key(path, name):
    """The file's SHA-256 and where an exception by path would look, as privacy.scan_files computes it: the name
    without the ModAVD-<version>-<platform>/ folder of the package (so an unchanged file of the last release hits).
    An archive is checked member by member under the member names, so only its content counts."""
    from privacy import is_source_archive

    digest = sha(path)
    if is_source_archive(name):
        return digest + "\t!archive"
    logical = name.split("!", 1)[-1]
    if logical.startswith("ModAVD-") and "/" in logical:
        logical = logical.split("/", 1)[1]
    return digest + "\t" + logical


def cached_privacy_scan(privacy, files, allowlist, cache_path, write_only=False):
    """privacy.scan_files(files, allowlist), without scanning again what the cache at `cache_path` (this machine only)
    already found clean: same content at the same logical path (an archive: same content), same scanner and rules,
    and every exception the file needed still in the allowlist. Only clean results are kept; a file with a failure is
    scanned every time. The cache is rewritten with this run's entries only, so it follows the latest release.
    An entry that is not shaped as written here is dropped (its file is scanned again).
    write_only: do not read the cache, scan everything, then write it (the run that uploads: a "clean" entry written by
    hand, or by a bug, must not decide what is published).
    The report is privacy.scan_files's, with the cached files' counts and exceptions put back, plus a "cache" entry."""
    fingerprint = privacy_fingerprint(privacy)
    entries, note = {}, ""
    if write_only:
        note = "not read (upload run), everything scanned"
    elif cache_path.is_file():
        try:
            cached = load(cache_path)
            if not isinstance(cached, dict):
                raise ValueError("not an object")
            if cached.get("version") == PRIVACY_CACHE_VERSION and cached.get("fingerprint") == fingerprint:
                if not isinstance(cached.get("entries"), dict):
                    raise ValueError("entries is not an object")
                entries = {k: v for k, v in cached["entries"].items() if privacy_entry_ok(v)}
                dropped = len(cached["entries"]) - len(entries)
                if dropped:
                    note = f"{dropped} malformed entries dropped"
            else:
                note = "scanner or rules changed, cache dropped"
        except (ValueError, KeyError, TypeError, AttributeError):
            note = "cache unreadable, dropped"
    rules = privacy.read_allowlist(allowlist)
    report = {"files_scanned": 0, "failures": [], "allowed": []}
    fresh, todo = {}, []
    for path, name in files:
        key = privacy_key(path, name)
        entry = entries.get(key)
        if entry is not None and all(privacy.allowed_exception(a, rules, name) for a in entry["allowed"]):
            report["files_scanned"] += entry["files"]
            report["allowed"] += [{"file": name + a["member"], **{k: v for k, v in a.items() if k != "member"}} for a in entry["allowed"]]
            fresh[key] = entry
        else:
            todo.append((path, name, key))
    # plain files in one pass; each archive on its own, so its member count and exceptions stay its own
    batches = [[t for t in todo if not privacy.is_source_archive(t[1])]] + [[t] for t in todo if privacy.is_source_archive(t[1])]
    for batch in [b for b in batches if b]:
        sub = privacy.scan_files([(p, n) for p, n, _ in batch], allowlist)
        for k in ["failures", "allowed"]:
            report[k] += sub[k]
        report["files_scanned"] += sub["files_scanned"]
        for path, name, key in batch:
            archive = privacy.is_source_archive(name)
            mine = (lambda e: e["file"].startswith(name + "!")) if archive else (lambda e: e["file"] == name)
            if any(mine(e) for e in sub["failures"]):
                continue
            fresh[key] = {"files": sub["files_scanned"] if archive else 1,
                          "allowed": [{"member": e["file"][len(name):],
                                       **{k: e[k] for k in ("path", "rule", "file_sha256", "string_sha256",
                                                            "archive_sha256", "archive_member") if k in e}}
                                      for e in sub["allowed"] if mine(e)]}
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    temp = cache_path.with_name(cache_path.name + ".tmp")
    save(temp, {"version": PRIVACY_CACHE_VERSION, "fingerprint": fingerprint, "entries": fresh})
    os.replace(temp, cache_path)
    report["cache"] = {"file": str(cache_path), "hits": len(files) - len(todo), "scanned": len(todo), "note": note}
    return report


def shared_glib_zip(args, next_only):
    if not next_only:
        return None
    archive = getattr(args, "next_shared_sources", None)
    if not archive:
        raise ValueError("Next source offer: Next-only needs the v0.53.0 shared source ZIP for GLib")
    no_links(archive)
    return archive


def next_source_inputs(baseline, engine, *, shared_glib_zip=None):
    next_sources = next_source_support()
    lock = next_sources.load_lock()
    next_sources.check_engine_base(lock, engine)
    if not baseline:
        raise ValueError("Next source offer requires --baseline with next-sources/; see tools/pubrel/NEXT-SOURCE-OFFER.md")
    src = Path(baseline) / next_sources.BASELINE_DIR
    no_links(src)
    next_sources.check_assets(src, lock)
    if shared_glib_zip:
        next_sources.check_shared_glib_zip(shared_glib_zip, lock)
    else:
        shared = Path(baseline) / "source"
        no_links(shared)
        next_sources.check_shared_glib_files(shared, lock)
    return src, lock


def release_preflight(args):
    # The actual engine build manifest and ZIP are verified first by the existing
    # preflight. Source correspondence adds the base and shipped ROM byte check.
    args.verify_next_source_offer = True
    preflight(args)


def check_staged_next_firmware(out, version, lock):
    qemu = out / "release" / package_name(version) / "sdk/emulator/engine-next/share/qemu"
    no_links(qemu)
    next_source_support().check_firmware(qemu, lock)


def release_sources(args):
    # This is the common source stage for dual and Next-only releases. Wrap the
    # baseline writer so an early return in either layout cannot drop the offer.
    out = Path(args.output)
    data = load(out / "snapshot.json")
    engine = data.get("engine_next")
    if not engine:
        sources(args)
        return
    next_sources = next_source_support()
    src, lock = next_source_inputs(args.baseline, engine,
                                   shared_glib_zip=shared_glib_zip(args, data.get("next_only")))
    check_staged_next_firmware(out, data["version"], lock)
    sources(args)
    dest = out / "source"
    next_sources.check_shared_glib_files(dest, lock)
    summary_path = out / "logs/source-assets.json"
    summary = load(summary_path)
    for name, record in sorted(lock["assets"].items()):
        target = dest / name
        if target.exists() or target.is_symlink():
            raise ValueError(f"Next source offer filename collides with baseline: {name}")
        copy(src / name, target)
        next_sources.checked_file(dest, name, record)
        summary.append({"file": name, "action": "registered-next-source", "sha256": record["sha256"]})
    lock_path = dest / next_sources.LOCK_NAME
    if lock_path.exists() or lock_path.is_symlink():
        raise ValueError("Next source offer lock collides with baseline")
    save(lock_path, lock)
    summary.append({"file": lock_path.name, "action": "registered-next-source", "sha256": sha(lock_path)})
    if engine.get("reuse"):
        summary.append(archive_reused_engine_sources(out, dest, Path(data["own"]["modavd"]["repo"])))
    save(summary_path, summary)
    sources_txt = dest / "SOURCES.txt"
    text = next_sources.replace_description(sources_txt.read_text(encoding="utf-8-sig"), lock, engine)
    sources_txt.write_text(text, encoding="utf-8")


def main():
    global HISTORY, MANIFEST_MAS30, WINDOW_MANIFEST, WINDOW_SOURCE_LOCK, PATCH_SERIES
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare-history", "snapshot", "window-snapshot", "preflight", "own", "check-owned",
                                            "assemble", "full-package", "verify-zip", "patches", "replay", "incoming", "sources",
                                            "bundle", "sums", "notes", "notes-budget", "privacy-release",
                                            "changelog-collect", "incoming-pr", "next-version", "release-version-check",
                                            "next-engine-series", "next-reuse-plan", "sync-next-engine", "reexport-candidate",
                                            "window-source-check", "next-only-input-check", "next-only-min-updater-check",
                                            "next-only-incoming-plan", "fetch-components", "resolve-components",
                                            "platforms", "platforms-only"])
    for name in ("history", "components-dir", "component-cache", "resolved-components", "build", "sdk", "snapshot", "baseline", "package", "output",
                 "emu-src", "sevenzip", "repository", "private-rules", "privacy-cache", "next-engine",
                 "next-engine-manifest", "kernelsu-next-dir", "window-archive", "window-manifest", "window-source",
                 "window-reuse-package",
                 "next-shared-runtime", "next-shared-sources", "min-automas", "min-updater", "base-snapshot",
                 "fishtank", "compare"):
        parser.add_argument("--" + name)
    parser.add_argument("--required-manager-pr", action="append", type=int,
                        help="Require a merged official manager PR to be in the frozen tag before packaging")
    parser.add_argument("--refresh-components", action="store_true")
    parser.add_argument("--offline-components", action="store_true")
    parser.add_argument("--attachment-release", action="store_true")
    parser.add_argument("--next-only", action="store_true")
    parser.add_argument("--no-next-bridge", action="store_true", help="Explicitly omit the optional Next bridge and hold its release fragment")
    parser.add_argument("--platforms", type=lambda text: text.split(","),
                        help="changelog-collect: the platforms this release has packages for; hold the notes that are only for others")
    parser.add_argument("--platform-record", action="append",
                        help="platforms: record of another platform's package, from platform_packages.py; repeatable")
    parser.add_argument("--commit", help="incoming-pr: the PR's merge commit, to read what it registers")
    # changelog-collect: a hand-written 说明 item (what the user has to do for this version); repeatable
    parser.add_argument("--note", action="append", default=[])
    # changelog-collect: the English of each --note, in the same order
    parser.add_argument("--note-en", action="append", default=[])
    parser.add_argument("--credit-authors", action="store_true",
                        help="changelog-collect: name the author of each item's pull request in the English notes (asks GitHub)")
    # changelog-collect: <repository>:<changelog.d file> this release holds back (ModAVD#354); "none" clears; repeatable
    parser.add_argument("--hold", action="append", default=[])
    # changelog-collect: <repository>:<changelog.d file> the previous release held that this one announces after all
    # (held files carry over by default); repeatable
    parser.add_argument("--unhold", action="append", default=[])
    # the public version X.Y.Z (release.ps1 -Version); without it 0.<N>.<--patch> from --build (masN or 0.N)
    parser.add_argument("--version")
    parser.add_argument("--minor-reason", default="", help="Reason to advance the minor version without a rebuild")
    parser.add_argument("--major-reason", default="", help="Reason for an explicitly selected next major version")
    # next-version: the new engine is rebuilt for this release (advances the minor version, like a rebuilt emulator)
    parser.add_argument("--engine-rebuilt", action="store_true")
    parser.add_argument("--require-rebuilt-engine", action="store_true")
    parser.add_argument("--engine-hold", action="append", default=[])
    parser.add_argument("--keep-incoming", action="append", default=[])
    parser.add_argument("--require-planned-incoming", action="store_true")
    # preflight: <repo>=<branch>, the parked development branch of each emulator source repository (AospParkBranches)
    parser.add_argument("--aosp-park", action="append", default=[])
    # privacy-release with --privacy-cache: scan everything and only write the cache (release.ps1 -DraftRelease)
    parser.add_argument("--privacy-cache-write-only", action="store_true")
    # privacy-release on GitHub Actions, where the private rules must not be; logs/privacy.json records it
    parser.add_argument("--public-rules-only", action="store_true")
    # privacy-release: also refuse the home folder of whoever runs this
    parser.add_argument("--own-home", action="store_true")
    # Directories the release checkout must not be in (source trees, backups, production); repeatable.
    parser.add_argument("--protect", action="append", default=[])
    parser.add_argument("--min-free-gb", type=int, default=120)
    parser.add_argument("--patch", type=int, default=0)
    parser.add_argument("--changelog", default=str(HERE / "config/changelog.json"))
    args = parser.parse_args()
    content = Path(args.repository).resolve() if args.repository else REPO
    MANIFEST_MAS30 = content / "manifests/manifest-mas30.xml"
    WINDOW_MANIFEST = content / "manifests/window.xml"
    WINDOW_SOURCE_LOCK = content / "tools/build/window-source-lock.json"
    checks.WINDOW_RUNTIME_PATH = content / "tools/build/window-runtime-files.txt"
    PATCH_SERIES = content / "patches/series.json"
    HISTORY = Path(args.history) if args.history else None
    args.package = args.package or str(content / "package")
    commands = {"prepare-history": prepare_history, "resolve-components": resolve_components_command, "fetch-components": fetch_components, "snapshot": snapshot_data, "window-snapshot": window_snapshot_data,
                "preflight": release_preflight, "own": lambda a: owned(a, True), "check-owned": owned,
                "assemble": assemble, "full-package": full_package, "verify-zip": verify_zip, "patches": export_patches, "replay": replay,
                "incoming": incoming, "sources": release_sources, "bundle": bundle, "sums": sums, "notes": notes,
                "notes-budget": notes_budget_command, "privacy-release": privacy_release, "changelog-collect": collect_command,
                "incoming-pr": incoming_pr_command, "next-version": next_version_command,
                "release-version-check": release_version_check_command, "next-engine-series": next_engine_series,
                "next-reuse-plan": next_reuse_plan,
                "sync-next-engine": sync_next_engine, "reexport-candidate": reexport_candidate,
                "window-source-check": window_source_check, "next-only-input-check": next_only_input_check,
                "next-only-min-updater-check": next_only_min_updater_check, "next-only-incoming-plan": next_only_incoming_plan,
                "platforms": platforms, "platforms-only": platforms_only}
    try:
        # -Build 0.42 and 0.42.0 are the same build: every command, the snapshot and the ownership marker see 0.42.0
        if args.build is not None:
            args.build = normalize_build(args.build)
        commands[args.command](args)
    except Exception as e:
        print(f"ERROR [{args.command}]: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
