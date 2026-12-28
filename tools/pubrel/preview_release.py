"""The steps of .github/workflows/preview.yml: publish X.Y.Z-beta.K, a preview of a release that is assembled but not tested yet.

  make      take the packages of X.Y.Z out of their run of package-windows.yml, give them the preview's version and make a draft.
  publish   after the approval: hold the draft against what `make` left, make the tag, publish it as a pre-release, look again and
            wait for Mirror 酱.

A preview is not assembled on its own. It is the very package that waits for its test, and only the version in modavd-manifest.json
and the names of the files are other ones. So nothing has to be compared when the preview turns out well: the release is that
package. release.yml publishes it as it is once the result of the test is written into the release PR.

Everything else stays with the release: a preview has no release PR and no records in the repository, closes no issue, is not merged
back and uses up no release note. release_tools.release_tags() does not take its tag for a release.

GH_TOKEN reads and makes the draft. RELEASE_TOKEN is the short-lived token of the release app, for the tag and for publishing.
"""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "scripts")]
import checks
import ci_package as package
import compare_package as compare
import draft_release as draft
import release_ci as ci
import release_on_github as steps
import release_records as records
import release_tools as release

REPO = package.REPO
MANIFEST = release.MANIFEST
CLI = "tools/modavd.exe"
# The key under which the manager saves the update channel. A manager without it cannot tell which preview is installed.
CHANNEL_KEY = b"updateChannel"
MIRROR = ("mirrorchyan_release.yml", "mirrorchyan_release_note.yml")
ENGINE_REPOS = {release.NEXT_PATCH_REPOS[name]: repo for name, repo in (
    ("goldfish", release.NEXT_ENGINE_SOURCE_REPO), ("qemu", release.NEXT_ENGINE_QEMU_REPO),
    ("gfxstream", release.NEXT_ENGINE_GFXSTREAM_REPO), ("libslirp", release.NEXT_ENGINE_LIBSLIRP_REPO))}
RERUN = "在这次运行里点 Re-run failed jobs"


def split(version):
    """(X.Y.Z, K) of X.Y.Z-beta.K"""
    found = draft.PREVIEW.fullmatch(version)
    if not found:
        raise ValueError(f"预览版的版本号要写成 X.Y.Z-beta.K，K 从 1 起：{version!r}")
    return found[1], int(found[2])


# ---------------------------------------------------------------- what to take

def check_version(gh, repository, version):
    """X.Y.Z is still to come, and this preview is newer than the ones there are."""
    base, number = split(version)
    tags = release.release_tags(repository)
    last = max(tags, key=lambda t: tags[t][0])
    if checks.version_key(f"v{base}") <= tags[last][0]:
        raise ValueError(f"{last} 已经发布，{base} 不能再发预览版")
    listed = gh.pages(f"repos/{REPO}/releases")
    if made := next((r for r in listed if r["tag_name"] == f"v{version}"), None):
        raise ValueError(f"v{version} 已经{'有草稿，先删掉它再点' if made['draft'] else '公开了，预览版的号不能再用，往后加一'}：{made['html_url']}")
    if gh.ref_commit(REPO, f"tags/v{version}"):
        raise ValueError(f"v{version} 的 tag 已经有了，往后加一")
    others = [split(tag)[1] for r in listed if draft.PREVIEW.fullmatch(tag := r["tag_name"][1:]) and split(tag)[0] == base]
    if others and max(others) > number:
        raise ValueError(f"{base} 已经有 beta.{max(others)}，这一版要比它大")
    return base


def find_run(gh, base, number):
    """The packaging run to take: the given one, else that of the release PR made by release.yml."""
    if number:
        return number
    pull = steps.open_pull(gh, steps.prep_of(base), steps.line_of(base))
    if not pull:
        raise ValueError(f"没有开着的 {steps.prep_of(base)} 发版 PR，要填拼包运行的编号（Package for Windows {base} 那次）")
    return steps.package_run(pull)


def take_records(gh, base, number, folder):
    """The run, its artifacts and its records, checked as release-chain.ps1 does when it takes a package in."""
    run = gh.get(f"{steps.ACTIONS}/runs/{int(number)}")
    listed = gh.get(f"{steps.ACTIONS}/runs/{int(number)}/artifacts?per_page=100")["artifacts"]
    artifact = package.check_run(run, listed, package.records_name(base))
    archive = folder / "records.zip"
    package.download(artifact, archive)
    with package.artifact_files(archive) as files:
        for name, stream in files.items():
            with stream() as source:
                package.write_new(folder / "records" / name, source)
    package.check_records(folder / "records", base)
    built = release.load(folder / "records" / package.BUILT_FROM)
    if (built.get("version"), built.get("run_id"), built.get("tools")) != (base, str(run["id"]), run["head_sha"]):
        raise ValueError(f"拼包运行 {number} 的记录是 {built.get('version')} 的，运行 {built.get('run_id')}，和它自己对不上")
    return run, listed, built["content"]


def check_content(gh, base, version, content):
    """The tag goes on the commit that the package was made from. Only the release app and admins push release-prep/*, and release/* is
    protected, so a commit in one of them has not come from just anybody."""
    branches = (steps.prep_of(base), steps.prep_of(version), steps.line_of(base))
    for branch in branches:
        if gh.ref_commit(REPO, f"heads/{branch}") and within(gh, content, branch):
            break
    else:
        raise ValueError(f"拼包用的提交 {content} 不在主仓的 {'、'.join(branches)} 上。由管理员推上去再点："
                         f"git push https://github.com/{REPO}.git {content}:refs/heads/{steps.prep_of(version)}")
    if missing := [name for name in MIRROR if gh.file_bytes(REPO, f".github/workflows/{name}", content) is None]:
        raise ValueError(f"{content[:12]} 上没有 {'、'.join(missing)}，发布时不会同步到 Mirror 酱")


def within(gh, commit, ref):
    try:
        return steps.contains(gh, commit, ref)
    except ci.NotFound:   # the repository does not have the commit
        return False


def engine_sources(gh, snapshot, content):
    """[(repository, base commit, patch folder, patches)] of an engine that was built for this release. The branches and tags which
    SOURCES.txt names for it are pushed with the release; until then its source is a public commit and the patches."""
    engine = snapshot["engine_next"]
    if engine.get("reuse"):
        return []
    found = []
    for group in engine["series"]:
        repo, base, folder = ENGINE_REPOS[group["repo"]], group["base"], f"patches/{group['dir']}"
        try:
            gh.commit_tree(repo, base)
            there = [f["name"] for f in gh.get(f"repos/{REPO}/contents/{folder}?ref={content}") if f["name"].endswith(".patch")]
        except ci.NotFound as exc:
            raise ValueError(f"新引擎的源码还没公开：{repo} 的 {base} 或 {content[:12]} 上的 {folder}（{exc}）") from None
        if len(there) != group["patches"]:
            raise ValueError(f"{content[:12]} 上的 {folder} 有 {len(there)} 个补丁，编引擎用的是 {group['patches']} 个")
        found.append((repo, base, folder, group["patches"]))
    return found


# ---------------------------------------------------------------- the packages

def seven_zip():
    found = shutil.which("7z") or shutil.which("7z", path=os.path.join(os.environ.get("ProgramFiles", ""), "7-Zip"))
    if not found:
        raise ValueError("找不到 7-Zip（7z）")
    return found


def preview_manifest(raw, base, version):
    """modavd-manifest.json with the version of the preview, otherwise the same bytes"""
    old, new = f'"version": "v{base}"'.encode(), f'"version": "v{version}"'.encode()
    if raw.count(old) != 1:
        raise ValueError(f"{MANIFEST} 里应该正好有一处 {old.decode()}，有 {raw.count(old)} 处")
    made = raw.replace(old, new)
    if json.loads(made.decode("utf-8-sig")) != {**json.loads(raw.decode("utf-8-sig")), "version": f"v{version}"}:
        raise ValueError(f"{MANIFEST} 除了版本号还有别的不同")
    return made


def relabel(source, target, base, version):
    """The package `source` as `target`, with the preview's version in its manifest. 7-Zip carries the other files over as they are
    packed; all of them are compared afterwards."""
    with zipfile.ZipFile(source) as archive:
        raw = archive.read(MANIFEST)
        if CHANNEL_KEY not in archive.read(CLI):
            raise ValueError(f"{source.name} 里的管理器还不支持更新通道，装上以后认不出自己是预览版：换上支持的管理器重新拼包")
    shutil.copyfile(source, target)
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        (Path(folder) / MANIFEST).write_bytes(preview_manifest(raw, base, version))
        done = subprocess.run([seven_zip(), "u", "-tzip", "-mcu=on", "-mx=6", str(target.absolute()), MANIFEST], cwd=folder, check=False,
                              capture_output=True)
    if done.returncode:
        raise ValueError(f"7-Zip 返回 {done.returncode}：{done.stdout.decode('utf-8', 'replace')[-400:]}")
    if (differ := compare.differences(compare.members(target), compare.members(source))) != [f"different  {MANIFEST}"]:
        raise ValueError(f"{target.name} 和 {source.name} 不只差 {MANIFEST}：{'、'.join(differ[:5]) or '完全相同'}")
    if packed(target) != packed(source):
        raise ValueError(f"{target.name} 里别的文件被重新压缩过")


def packed(path):
    """How every file but the manifest is stored"""
    with zipfile.ZipFile(path) as archive:
        return {i.filename: (i.CRC, i.compress_size, i.compress_type, i.flag_bits, i.external_attr, i.date_time)
                for i in archive.infolist() if i.filename != MANIFEST}


def make_files(run, listed, base, version, wanted, folder):
    """The files of the preview, {name: (bytes, sha256)}: the two packages with their new manifest, the sources as they are"""
    taken, made = folder / "taken", folder / "upload"
    taken.mkdir()
    made.mkdir()
    files = {}
    names = lambda v: records.release_files(v, records.release_packages(v))
    for old, new in zip(names(base), names(version)):
        package.take_file(run, listed, old, taken / old, wanted[old][1])
        if old.endswith("-sources.zip"):
            (taken / old).replace(made / new)
        else:
            relabel(taken / old, made / new, base, version)
            (taken / old).unlink()   # the runner's disk is small
        files[new] = ((made / new).stat().st_size, release.sha(made / new))
        print(f"{old} -> {new}  {files[new][1]}", flush=True)
    return files


# ---------------------------------------------------------------- the notes

def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"发布说明里应该正好有一处「{old}」，有 {text.count(old)} 处")
    return text.replace(old, new)


def preview_notes(text, base, version, before, files, content, number, sources):
    """The notes of the release for its preview. `before` and `files` are {name: (bytes, sha256)} of the release and the preview."""
    text = text.replace("\r\n", "\n")
    data = checks.check_announcement(text, f"v{base}")
    changes = {f"v{version}" if name == f"v{base}" else name: items for name, items in data["changes"].items()}
    while len(line := checks.machine_line({**data, "version": f"v{version}", "changes": changes})) > checks.MAX_MACHINE_CHARS:
        if len(changes) == 1:
            raise ValueError(f"机读行有 {len(line)} 个字符，最多 {checks.MAX_MACHINE_CHARS}")
        changes.popitem()   # the oldest version
    body = text.split("\n", 1)[1]
    body = once(body, f"ModAVD 模拟器 {base}\n", f"ModAVD 模拟器 {version}\n\n"
                f"**这是 {base} 的预览版，可能还没做完上机回归。** 更新前请备份重要数据，{base} 正式版发布后可以直接更新过去。"
                "在管理器「设置」的「更新通道」选「预览版」可以收到；没有这个设置的旧管理器，请把预览版解压到新的文件夹使用。\n")
    body = once(body, f"ModAVD Emulator {base}\n", f"ModAVD Emulator {version}\n\n"
                f"**This is a preview of {base} and may not be fully tested on real computers yet.** Back up important data before you update. "
                f"You can update from it to the {base} release directly. To get previews, choose Preview under Update channel in the manager's "
                "Settings; with an older manager that has no such setting, unpack the preview into a new folder.\n")
    body = body.replace(f"ModAVD-{base}-", f"ModAVD-{version}-").replace(f"/blob/v{base}/", f"/blob/v{version}/")
    for (_, digest), (name, (size, now)) in zip(before.values(), files.items()):
        row = re.compile(rf"^\| `{re.escape(name)}` \| [0-9,]+ 字节 \| `{digest}` \|$", re.M)
        if len(row.findall(body)) != 1:
            raise ValueError(f"发布说明的文件表里没有 {name} 那一行")
        body = row.sub(f"| `{name}` | {size:,} 字节 | `{now}` |", body)
    old = list(before)
    body = body.rstrip("\n") + (
        "\n\n## 这份预览版\n\n"
        f"取自[拼包运行 {number}]({steps.ACTIONS_PAGE}/runs/{number})拼好的 {base}，提交 `{content}`。两个包只改了 `{MANIFEST}` 里的版本号，"
        f"其余文件逐个相同；源码包就是 `{old[-1]}`，只改了文件名。改之前的 SHA-256：\n\n"
        + "".join(f"- `{name}`：`{digest}`\n" for name, (_, digest) in before.items()))
    if sources:
        body += ("\n`SOURCES.txt` 里写的新引擎源码分支和标签，到正式版发布时才推。这份引擎的源码是下面的公开提交加上本仓库里的补丁 / "
                 "The branches and tags that `SOURCES.txt` names for the new engine are pushed with the release. "
                 "Until then its source is these public commits plus the patches in this repository:\n\n"
                 + "".join(f"- [{repo}](https://github.com/{repo}/commit/{commit}) `{commit}` + [{folder}](https://github.com/{REPO}/tree/v{version}/{folder})"
                           f"（{count}）\n" for repo, commit, folder, count in sources))
    return f"{line}\n{body}"


# ---------------------------------------------------------------- make

def digest_of(notes):
    return hashlib.sha256(draft.normal(notes).encode("utf-8")).hexdigest()


def make_command(args, gh, _):
    version, folder = args.version, args.folder.absolute()
    base = check_version(gh, args.repository, version)
    number = find_run(gh, base, args.run)
    folder.mkdir(parents=True)
    run, listed, content = take_records(gh, base, number, folder)
    check_content(gh, base, version, content)
    snapshot = release.load(folder / "records/snapshot.json")
    sources = engine_sources(gh, snapshot, content)
    wanted, packages = package.recorded_files(base, release.load(folder / "records/release-assets.json"),
                                              (folder / "records" / package.SUMS).read_text(encoding="utf-8"))
    before = {name: wanted[name] for name in records.release_files(base, [p for p in packages if p["platform"] == records.WINDOWS])}
    files = make_files(run, listed, base, version, before, folder)
    notes = preview_notes((folder / "records/release-notes.md").read_text(encoding="utf-8"), base, version, before, files, content, number, sources)
    sums, upload = draft.upload_list(files)
    (folder / "upload" / package.SUMS).write_bytes(sums)
    (folder / "notes.md").write_text(notes, encoding="utf-8", newline="\n")
    plan = {"version": version, "content": content, "files": upload, "notes": digest_of(notes)}
    engine = snapshot["engine_next"]
    lines = [f"## 要发的预览版：{version}", "",
             f"取自[拼包运行 {number}]({run['html_url']})的 {base}，提交 `{content}`。只改了清单里的版本号和文件名，别的文件都核过，没有变。", "",
             f"引擎 {engine['version']}{'（沿用）' if engine.get('reuse') else '（这一版编的）'}，"
             f"窗口{'沿用 ' + snapshot['window']['reuse']['version'] + ' 的' if snapshot['window'].get('reuse') else '是这一版编的'}。", "",
             "| 文件 | 大小 | SHA-256 |", "| --- | --- | --- |", *(f"| `{n}` | {size:,} | `{digest}` |" for n, (size, digest) in upload.items()), "",
             "发成 GitHub 的 pre-release，不标 Latest；Mirror 酱只进测试通道。不关 issue，不并回 main。公开以后附件和版本号都不能改，有问题就发下一个 beta。"]
    if args.dry_run:
        lines += ["", "**试跑：没有建草稿，什么都没发。**"]
    else:
        draft.gh("release", "create", f"v{version}", "--repo", REPO, "--draft", "--prerelease", "--title", f"ModAVD {version}",
                 "--notes-file", str(folder / "notes.md"), *(str(folder / "upload" / name) for name in upload))
        made = draft.made_draft(version)
        draft.check_draft(made, version, notes, upload)
        lines += ["", f"草稿：{made['html_url']}（只有维护者看得到）。把说明读一遍，没问题就批准；不发就删掉它。"]
    steps.summary("\n".join(lines) + "\n")
    print("\n".join(lines))
    with open(args.output, "a", encoding="utf-8", newline="\n") as stream:
        stream.write(f"plan={json.dumps(plan)}\n")


# ---------------------------------------------------------------- publish

def publish_command(args, gh, write):
    """Can be run again: what is done already is checked and left alone."""
    plan = json.loads(os.environ["PLAN"])
    version, content = plan["version"], plan["content"]
    base, tag, wanted = split(version)[0], f"v{version}", {name: tuple(entry) for name, entry in plan["files"].items()}
    if gh.ref_commit(REPO, f"tags/v{base}"):
        raise ValueError(f"{base} 正式版已经有 tag 了，不再发它的预览版。删掉 {tag} 的草稿")
    made = steps.releases_of(write, version)
    if len(made) != 1:
        raise ValueError(f"{tag} 有 {len(made)} 个 Release（含草稿），应该正好一个")
    made, there = made[0], gh.ref_commit(REPO, f"tags/{tag}")
    if there not in ("", content):
        raise ValueError(f"{tag} 已经在 {there} 上，不是 {content}")
    path = f"repos/{REPO}/releases/{int(made['id'])}"
    if made["draft"]:
        check_content(gh, base, version, content)
        check_same(made, version, wanted, plan["notes"], True)
        if not there:
            created = write.send("POST", f"repos/{REPO}/git/refs", {"ref": f"refs/tags/{tag}", "sha": content})
            if created["object"]["sha"] != content:
                raise ValueError(f"建完 {tag}，它在 {created['object']['sha']} 上，不是 {content}")
        # Everybody with write access can change a draft. Nothing comes between the last look and publishing.
        check_same(steps.wait(lambda: write.get(path), 5, "重新取草稿", pause=5), version, wanted, plan["notes"], True)
        write.send("PATCH", path, {"tag_name": tag, "draft": False, "prerelease": True, "make_latest": "false"})
    made = steps.wait(lambda: gh.release_by_tag(REPO, tag), 5, f"{tag} 的公开", pause=5)
    if (at := gh.ref_commit(REPO, f"tags/{tag}")) != content:
        raise ValueError(f"{tag} 已经公开，tag 却在 {at} 上，不是 {content}：马上到网页上看")
    check_same(made, version, wanted, plan["notes"], False)
    if gh.get(f"repos/{REPO}/releases/latest")["tag_name"] == tag:
        raise ValueError(f"{tag} 被标成了 Latest，旧管理器会把它当正式版：到 {made['html_url']} 取消")
    steps.summary(f"发布了预览版 [ModAVD {version}]({made['html_url']})。\n")
    print(f"{made['html_url']} 公开了，{len(wanted)} 个附件和批准的一致")
    if problems := steps.started(gh, tag, MIRROR):
        raise ValueError("预览版已经公开，同步到 Mirror 酱没做完：" + "；".join(problems))


def check_same(made, version, wanted, notes, is_draft):
    """`made` is what was approved, still a draft or not any more"""
    wrong = draft.differences(made, version, made["body"] or "", wanted) + ["notes"] * (digest_of(made["body"] or "") != notes)
    if made["draft"] is not is_draft:
        wrong.append("draft")
    if wrong:
        raise ValueError(f"{made['html_url']} 和批准时看到的不一样（{'、'.join(wrong)}），有人动过它。"
                         + ("删掉这个草稿，重新点一次 Run workflow" if is_draft else "先到 Actions 里取消 Mirror 酱的两次同步，再找管理员看"))


def main(argv=None, connect=steps.GitHub):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("make")
    p.add_argument("--version", required=True, help="X.Y.Z-beta.K")
    p.add_argument("--run", default="", help="run of package-windows.yml that assembled X.Y.Z; default: that of its open release PR")
    p.add_argument("--repository", required=True, help="checkout with the release tags")
    p.add_argument("--folder", required=True, type=Path, help="new folder for the downloads; the files are left in upload/")
    p.add_argument("--output", required=True, help="GITHUB_OUTPUT")
    p.add_argument("--dry-run", action="store_true", help="make the files, not the draft")
    p.set_defaults(action=make_command)
    p = sub.add_parser("publish")
    p.set_defaults(action=publish_command)
    args = parser.parse_args(argv)
    try:
        if getattr(args, "run", "") and not re.fullmatch(r"[1-9][0-9]*", args.run):
            raise ValueError(f"拼包运行的编号不对：{args.run!r}")
        args.action(args, connect(os.environ.get("GH_TOKEN")), connect(os.environ.get("RELEASE_TOKEN")) if args.command == "publish" else None)
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, http.client.HTTPException, ci.NotFound, zipfile.BadZipFile) as exc:
        text = str(exc) if isinstance(exc, (ValueError, RuntimeError)) else f"{type(exc).__name__}: {exc}"
        text = text.replace(steps.AGAIN, RERUN)
        print(f"停在 {args.command}：{text}", file=sys.stderr)
        steps.summary(f"**停在 {args.command}**：{text}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
