#!/usr/bin/env python3
"""Fetch, check, build and test the arm64 Darwin Goldfish release in a private workspace."""

from __future__ import annotations

import argparse
import concurrent.futures
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
import next_engine as engine
import package as pkg

MANIFEST = pkg.ROOT / "tools/build/next/emu-main-next.xml"
PATCH_DIR = pkg.ROOT / "patches/engine/goldfish/17124834"
GFX = "hardware/google/gfxstream"
GFX_PATCH = pkg.ROOT / "patches/engine/gfxstream/17124834/0018-vulkan-relax-seqno-ordering-on-host-pipeline-creation.patch"
GFX_TREE = "56a110858d9e68a17ef16c5b122225810462d979"
GOLD = "hardware/generic/goldfish"
GOLD_TREE = "75a40c076c48bf0a726cc7e474a7cbedf5370a9e"
COMMON = "prebuilts/android-emulator-build/common"
RUST = "third_party/rust/android-crates-io"
BAZEL = "5bcb76f9e94651f1eeec72243a69b03b4cd589c104611c583a59d4abbf9ea15a"
DARWIN = {
    "prebuilts/clang/host/darwin-x86": "69ae5a483849a40c0ac645dce6cd23a9819f0255",
    "prebuilts/python/darwin-x86": "eedef3652b548c30367ee72e126ce3756e22dcee",
}
# Only fetch the Darwin parts of the largest prebuilt trees.
SPARSE = {
    COMMON: ("/**/BUILD*", "/**/MODULE.bazel", "/**/*.bzl", "/**/MODULE.bazel.lock", "/**/WORKSPACE",
             "/netsim/proto/", "/*/darwin-aarch64/", "/*/darwin-arm64/", "/virtualscene/", "/skins/",
             "/webrtc/", "/**/LICENSE*", "/x264/", "/**/COPYING", "/**/NOTICE", "/**/*.txt",
             "/vulkan/linux-x86_64/lavapipe-bazel-deps/requirements*",
             "/vulkan/linux-x86_64/lavapipe-bazel-deps/python-prebuilt/*.py",
             "/vulkan/linux-x86_64/lavapipe-bazel-deps/README.md",
             "/vulkan/linux-x86_64/lavapipe-bazel-deps/llvm-prebuilt/*.py",
             "/vulkan/linux-x86_64/lavapipe-bazel-deps/llvm-prebuilt/llvm-config"),
    "prebuilts/studio/jdk": ("/BUILD*", "/jdk17/BUILD*", "/jdk17/mac-arm64/"),
    "prebuilts/android": ("/android-sdk/*", "!/android-sdk/linux/", "!/android-sdk/windows/"),
    "prebuilts/android-emulator-build/qt": ("/BUILD*", "/MODULE*", "/README-BAZEL.md"),
}
LINKS = {name: "toplevel." + name.lstrip(".") for name in
         ("MODULE.bazel", "MODULE.bazel.lock", ".bazelrc", ".bazelversion", "BUILD.bazel", "REPO.bazel")}
LINKS.update({"build/bzlmod": "bzlmod", "vendor.MODULE.bazel": "bzlmod/aosp.MODULE.bazel"})
TESTS = ("libs/shared_memory:shared_memory_test", "launcher/launch_qemu:share_vid_device_test",
         "plugin/display:video_share_test", "plugin/grpc/input:v1_input_translator_test",
         "telnet:legacy_console_bridge_test")


def projects():
    plan = {}
    for entry in ET.parse(MANIFEST).iter("extend-project"):
        path, name, revision = (entry.attrib[k] for k in ("path", "name", "revision"))
        if "windows-x86" in path or path == "tools/repohooks":
            continue
        if (path in plan or not re.fullmatch("[a-f0-9]{40}", revision) or
                any(not re.fullmatch("[a-zA-Z0-9_-][a-zA-Z0-9_/.-]*", x) or ".." in x for x in (path, name))):
            pkg.fail("Invalid AOSP manifest entry")
        plan[path] = (name, revision)
    if plan[GOLD][1] != engine.GOLDFISH or plan.keys() & DARWIN.keys():
        pkg.fail("Review Darwin pins before changing the build baseline")
    plan.update({p: ("platform/" + p, v) for p, v in DARWIN.items()})
    return plan


def git(repo, *args, data=None):
    cmd = ["git", "--no-optional-locks", "-c", "core.hooksPath=/dev/null", "-c", "http.version=HTTP/1.1", *args]
    return subprocess.run(cmd, cwd=repo, check=True, stdout=subprocess.PIPE, input=data, text=True).stdout.rstrip()


def clean(repo, path):
    if not (repo / ".git").exists() or Path(git(repo, "rev-parse", "--show-toplevel")).resolve() != repo:
        pkg.fail("Missing AOSP Git project " + path)
    changes = git(repo, "status", "--porcelain", "--untracked-files=all")
    if changes == " T crates/hound/LICENSE" and path == RUST:
        # The upstream link LICENSE -> license collides on case-insensitive APFS.
        f = repo / "crates/hound/LICENSE"
        if (not f.is_symlink() and f.samefile(f.with_name("license")) and
                git(repo, "hash-object", str(f)) == git(repo, "rev-parse", "HEAD:crates/hound/license") and
                git(repo, "show", "HEAD:crates/hound/LICENSE") == "license"):
            return
    if changes:
        pkg.fail("Dirty AOSP project " + path)


def checkout(source, path, name, rev):
    repo = source / path
    if repo.resolve() != repo:
        pkg.fail("Linked source directory " + path)
    if not repo.exists():
        repo.mkdir(parents=True)
        git(repo, "init", "--quiet")
        git(repo, "remote", "add", "origin", "https://android.googlesource.com/" + name)
    clean(repo, path)
    if not git(repo, "rev-parse", "--revs-only", "HEAD"):
        if git(repo, "remote", "get-url", "origin") != "https://android.googlesource.com/" + name:
            pkg.fail("Unexpected fetch remote for " + path)
        flags = []
        if path in SPARSE:
            git(repo, "config", "remote.origin.promisor", "true")
            git(repo, "config", "remote.origin.partialclonefilter", "blob:none")
            flags = ["--filter=blob:none"]
        git(repo, "fetch", "--depth=1", "--no-tags", *flags, "origin", rev)
        if flags:
            git(repo, "sparse-checkout", "set", "--no-cone", "--stdin", data="\n".join(SPARSE[path]) + "\n")
        git(repo, "checkout", "--quiet", "--detach", rev)
    if path == GFX and git(repo, "rev-parse", "HEAD") == rev:
        # The pinned revision has different test scaffolding. Use only the
        # decoder backport, which preserves sequencing on snapshot loads.
        if pkg.digest(GFX_PATCH) != "5f12e1a43246b308531fb770444697fecf37b6e06f1b9f3979acb77224c4dd0d":
            pkg.fail("Review the gfxstream decoder backport")
        git(repo, "-c", "user.name=ModAVD Build", "-c", "user.email=build@modavd.invalid",
            "-c", "commit.gpgsign=false", "am", "--keep-cr", "--include=host/vulkan/vk_decoder.cpp",
            str(GFX_PATCH))
    if path == GOLD and git(repo, "rev-parse", "HEAD") == rev:
        patches = []
        for n in engine.PATCHES:
            patch, = PATCH_DIR.glob(f"{n:04d}-*.patch")
            patches.append(str(patch))
        git(repo, "-c", "user.name=ModAVD Build", "-c", "user.email=build@modavd.invalid",
            "-c", "commit.gpgsign=false", "am", "--keep-cr", *patches)


def validate(source, fetch=False, jobs=4):
    plan = projects()
    if fetch:
        with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
            tasks = [pool.submit(checkout, source, path, *values) for path, values in plan.items()]
            for task in tasks:
                task.result()
    for path, (_, rev) in plan.items():
        repo = source / path
        if repo.resolve() != repo:
            pkg.fail("Linked AOSP project " + path)
        clean(repo, path)
        if path == GOLD:
            if (git(repo, "rev-parse", "HEAD^{tree}") != GOLD_TREE or
                    git(repo, "rev-parse", f"HEAD~{len(engine.PATCHES)}") != rev):
                pkg.fail("Unexpected Goldfish patch series")
        elif path == GFX:
            if git(repo, "rev-parse", "HEAD^{tree}") != GFX_TREE or git(repo, "rev-parse", "HEAD~1") != rev:
                pkg.fail("Unexpected gfxstream decoder")
        elif git(repo, "rev-parse", "HEAD") != rev:
            pkg.fail("Unexpected revision in " + path)
    for name, src in LINKS.items():
        path, target = source / name, source / "build/bazel" / src
        if fetch and not os.path.lexists(path):
            path.symlink_to(os.path.relpath(target, path.parent))
        if not path.is_symlink() or not target.exists() or path.resolve() != target.resolve():
            pkg.fail("Unexpected build/bazel link " + name)
    if (source / ".bazelversion").read_text().strip() != "9.3.3":
        pkg.fail("Unexpected Bazel release")


def overlay(source, target, relative, replacement):
    """Mirror directories via checked links and override just one leaf outside Git."""
    for part in Path(relative).parts:
        if target.is_symlink():
            pkg.fail("Linked build overlay directory")
        target.mkdir(exist_ok=True)
        entries = {p.name: p for p in source.iterdir() if p.name not in (part, ".git")}
        if {p.name for p in target.iterdir()} - {part} - entries.keys():
            pkg.fail("Unexpected files in build overlay")
        for key, original in entries.items():
            link = target / key
            if not os.path.lexists(link):
                link.symlink_to(original)
            if not link.is_symlink() or os.readlink(link) != str(original):
                pkg.fail("Unexpected overlay link " + key)
        source, target = source / part, target / part
    if not os.path.lexists(target):
        target.symlink_to(replacement)
    if not target.is_symlink() or os.readlink(target) != str(replacement):
        pkg.fail("Overlay replacement was modified")


def overlays(source, work):
    relative = "netsim/proto/netsim/startup.proto"
    replacement = source / "tools" / relative
    if (pkg.digest(source / COMMON / relative) != "8067c2d3c89892c95173a2dd5de66977dd1b9c6fdff5ed6e834c653fa1a63b5f" or
            pkg.digest(replacement) != "8b7d51d56bc50458abd83eab0d008938fdafc4e0bab85d150766be6a8a8cf1f6"):
        pkg.fail("Unexpected netsim startup.proto")
    common = work / "netsim-overlay"
    overlay(source / COMMON, common, relative, replacement)
    # Darwin PSHMNAMLEN is 31 including the leading '/'. The upstream test
    # fixture exceeds that limit at normal uptimes. Keep release sources intact.
    test = "emulator/plugin/display/video_share_test.cc"
    fixture = (source / GOLD / test).read_bytes()
    if fixture.count(b'"a8_share_test_"') != 1:
        pkg.fail("Review the shared-memory test fixture")
    small = work / "video_share_test.cc"
    content = fixture.replace(b'"a8_share_test_"', b'"mv_"')
    if not os.path.lexists(small):
        with small.open("xb") as f:
            f.write(content)
    if small.is_symlink() or not small.is_file() or small.read_bytes() != content:
        pkg.fail("Unexpected test fixture")
    tests = work / "goldfish-tests"
    overlay(source / GOLD, tests, test, small)
    return common, tests


def build(args):
    if platform.system() != "Darwin" or platform.machine() != "arm64" or pkg.digest(args.bazel) != BAZEL:
        pkg.fail("Use arm64 Darwin and the pinned bazel-9.3.3-darwin-arm64 binary")
    source, work = args.source.resolve(), args.work.resolve()
    if work.is_relative_to(source) or any(" " in str(p) for p in (source, work)):
        pkg.fail("Use a separate build directory and paths without spaces")
    work.mkdir(parents=True, exist_ok=True)
    validate(source)
    common, tests = overlays(source, work)
    bazel = [args.bazel.resolve(), "--nosystem_rc", "--nohome_rc", f"--output_user_root={work}/bazel-cache",
             "--host_jvm_args=-Xmx3600m", "--max_idle_secs=1000"]
    flags = ["--config=release", f"--jobs={args.jobs}", "--lockfile_mode=off",
             f"--repository_cache={work}/bazel-repos", "--config=aosp", "--stamp",
             "--embed_label=" + engine.BUILD, "--@goldfish//emulator:build_id=" + engine.BUILD,
             f"--override_repository=goldfish_prebuilts_common+={common}"]
    subprocess.run([*bazel, "test", *flags, "--test_output=errors", f"--override_repository=goldfish+={tests}",
                    *["@goldfish//emulator/" + t for t in TESTS]], cwd=source, check=True)
    subprocess.run([*bazel, "build", *flags, "@goldfish//emulator:release"], cwd=source, check=True)
    validate(source)
    archive = source / "bazel-bin/external/goldfish+/emulator" / f"sdk-repo-darwin_aarch64-emulator-{engine.BUILD}.zip"
    if not archive.resolve().is_relative_to((work / "bazel-cache").resolve()):
        pkg.fail("Unexpected Bazel output path")
    engine.stage(archive, args.output, args.build)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    fetch = sub.add_parser("fetch", help="Use a dedicated checkout. Resume only at clean pinned revisions.")
    check = sub.add_parser("check")
    run = sub.add_parser("build")
    for task in (fetch, check, run):
        task.add_argument("--source", type=Path, required=True)
    for task in (fetch, run):
        task.add_argument("--jobs", type=int, default=4, choices=range(1, 33))
    for option in ("work", "bazel", "output"):
        run.add_argument("--" + option, type=Path, required=True)
    run.add_argument("--build", required=True)
    args = parser.parse_args()
    if args.command == "build":
        engine.check_build(args.build)
        build(args)
    elif args.command == "check":
        validate(args.source.resolve())
    else:
        args.source.mkdir(exist_ok=True, parents=True)
        validate(args.source.resolve(), True, args.jobs)


if __name__ == "__main__":
    main()
