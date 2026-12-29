"""The public source of a rebuilt engine: the branch and the tag that each engine repository gets with a release.

  replay  put the patches that are new in this release on top of the source of the previous engine, in fresh clones, and hold the
          result against patches/series.json. Changes nothing on GitHub.
  push    create the branch and the tag in the four repositories. What is there already has to be the same commit.

The commits come out the same every time (fixed committer, dates of the patches), so a release that stopped halfway can be made
again, and what was pushed is recognized. release-chain.ps1 -Unattended replays before the release PR, release.yml replays again
and pushes after the merge. A release from the maintainer's computer uses the replay in release-chain.ps1.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_tools as release

# repository in patches/series.json: (name in the records, repository on GitHub, prefix of the branch, prefix of the tag)
ENGINE = {
    "hardware/generic/goldfish": ("goldfish", "ModAVD/ModAVDGoldfish", "", ""),
    "third_party/qemu": ("qemu11", "ModAVD/ModAVDQemu", "next/", "next-"),
    "hardware/google/gfxstream": ("gfxstream-next", "ModAVD/ModAVDGfxstream", "next/", "next-"),
    "third_party/libslirp": ("libslirp", "ModAVD/ModAVDLibslirp", "next/", "next-"),
}
SERIES, BASE = "patches/series.json", "patches/BASE.md"
COMMITTER = ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com")
LARGEST = 100 * 1024 * 1024   # GitHub refuses larger files
LOCAL = "这样的版本在维护者的电脑上发，见 RELEASING.md"


def github(repo):
    return f"https://github.com/{repo}"


def git(repo, *args, check=True, env=None, **options):
    options.setdefault("encoding", "utf-8")
    made = subprocess.run(["git", "-C", str(repo), "-c", "core.autocrlf=false", "-c", "core.longpaths=true", *map(str, args)],
                          capture_output=True, env=env, **options)
    if check and made.returncode:
        said = made.stderr if isinstance(made.stderr, str) else made.stderr.decode("utf-8", "replace")
        raise ValueError(f"git {args[0]} 在 {repo} 里返回 {made.returncode}：{said.strip()[-600:]}")
    return made


def text(repo, *args, **options):
    return git(repo, *args, **options).stdout.strip()


def groups(repo, commit):
    """{repository: entry} of the engine's patch groups at `commit`"""
    found = {}
    for entry in json.loads(git(repo, "show", f"{commit}:{SERIES}").stdout):
        if not re.match(r"(engine|next)/", entry["dir"]):
            continue
        if entry["repo"] not in ENGINE:
            raise ValueError(f"{SERIES} 里的 {entry['dir']} 是 {entry['repo']} 的，不知道它的源码推到哪里。{LOCAL}")
        if entry["repo"] in found:
            raise ValueError(f"{SERIES} 里 {entry['repo']} 有两个补丁组")
        found[entry["repo"]] = entry
    return found


def built_version(repo, commit):
    """The version that the engine of the release at `commit` was built for; a release that kept an engine has no source tags."""
    rows = release.next_engine_rows(git(repo, "show", f"{commit}:{BASE}").stdout)
    if not rows:
        raise ValueError(f"{commit} 的 {BASE} 里没有新引擎的版本表")
    return rows[0][1]


def patches(repo, commit, entry):
    """[(name, blob)] in the order in which they are applied"""
    listed = git(repo, "ls-tree", "-z", commit, f"patches/{entry['dir']}/").stdout.split("\0")
    found = sorted((path.rpartition("/")[2], meta.split()[2]) for meta, _, path in (line.partition("\t") for line in listed if line)
                   if path.endswith(".patch"))
    if len(found) != entry["count"]:
        raise ValueError(f"{commit} 的 patches/{entry['dir']} 有 {len(found)} 个补丁，{SERIES} 记的是 {entry['count']}")
    return found


def check_head(clone, head, entry, what):
    """`head` is the source that `entry` describes. Its commit is not compared: patches/series.json has the one of another replay."""
    tree = text(clone, "rev-parse", f"{head}^{{tree}}")
    if git(clone, "merge-base", "--is-ancestor", entry["base"], head, check=False).returncode:
        raise ValueError(f"{what} 不在基线 {entry['base'][:12]} 上")
    count = int(text(clone, "rev-list", "--count", f"{entry['base']}..{head}"))
    if (tree, count) != (entry["tree"], entry["count"]):
        raise ValueError(f"{what} 是 {count} 个补丁、树 {tree[:12]}，{SERIES} 记的是 {entry['count']} 个、{entry['tree'][:12]}")


def replay_one(repository, commit, previous, before, now, version, built, work, url):
    name, full, branch_prefix, tag_prefix = ENGINE[now["repo"]]
    if not before or (before["base"], before["dir"].partition("/")[2]) != (now["base"], now["dir"].partition("/")[2]):
        raise ValueError(f"{now['dir']} 换了基线或目录，或者是第一次带的，接不上上一版的源码。{LOCAL}")
    old, new = patches(repository, previous, before), patches(repository, commit, now)
    if new[:len(old)] != old:
        raise ValueError(f"{now['dir']} 里上一版带过的补丁改过、换过顺序或少了：新补丁只能加在后面。{LOCAL}")
    clone, tag = Path(work) / name, f"{tag_prefix}v{built}"
    clone.mkdir(parents=True)
    git(clone, "init", "-q")
    for key, value in (("core.autocrlf", "false"), ("core.symlinks", "true")):
        git(clone, "config", key, value)
    git(clone, "fetch", "-q", "--no-tags", url(full), f"+refs/tags/{tag}:refs/tags/{tag}")
    head = previous_head = text(clone, "rev-parse", f"refs/tags/{tag}^{{commit}}")
    check_head(clone, head, before, f"{full} 的 {tag}")
    if added := new[len(old):]:
        folder = Path(work) / f"{name}-patches"
        folder.mkdir()
        for file, blob in added:
            (folder / file).write_bytes(git(repository, "cat-file", "blob", blob, encoding=None).stdout)
        git(clone, "checkout", "-q", "--detach", head)
        # release-chain.ps1 has the identity and the date of the release commit in the environment
        env = {k: v for k, v in os.environ.items() if not re.match(r"GIT_(AUTHOR|COMMITTER)_", k)}
        git(clone, "am", "-q", "--keep-cr", "--committer-date-is-author-date", *(folder / file for file, _ in added),
            env={**env, "GIT_COMMITTER_NAME": COMMITTER[0], "GIT_COMMITTER_EMAIL": COMMITTER[1]})
        head = text(clone, "rev-parse", "HEAD")
        if re.search(r"^Co-authored-by:", git(clone, "log", "--format=%B", f"{previous_head}..{head}").stdout, re.M | re.I):
            raise ValueError(f"{name} 的新补丁里有 Co-authored-by")
        objects = git(clone, "rev-list", "--objects", head, f"^{previous_head}").stdout
        sizes = git(clone, "cat-file", "--batch-check=%(objecttype) %(objectsize) %(rest)", input=objects).stdout.splitlines()
        if big := [path for kind, size, path in (line.split(" ", 2) for line in sizes) if kind == "blob" and int(size) > LARGEST]:
            raise ValueError(f"{name} 有超过 GitHub 上限（100 MB）的文件：{'、'.join(big)}")
    check_head(clone, head, now, f"{name} 回放出来的源码")
    line = version.rpartition(".")[0]
    made = {"Name": name, "Repo": full, "Dir": now["dir"], "Head": head, "Prev": previous_head, "Branch": f"{branch_prefix}release/{line}",
            "Tag": f"{tag_prefix}v{version}", "PrevBranch": f"{branch_prefix}release/{built.rpartition('.')[0]}"}
    git(clone, "update-ref", f"refs/heads/{made['Branch']}", head)
    git(clone, "update-ref", f"refs/tags/{made['Tag']}", head)
    print(f"{name}：{tag} 上加 {len(added)} 个补丁，{made['Branch']} = {head[:12]}")
    return made


def replay(repository, commit, previous, version, work, url=github):
    """The entries for the publish plan, in the order of the records. `previous` is the tag of the release before this one."""
    before, now, built = groups(repository, previous), groups(repository, commit), built_version(repository, previous)
    if gone := before.keys() - now.keys():
        raise ValueError(f"上一版的补丁组 {'、'.join(sorted(gone))} 没有了。{LOCAL}")
    return [replay_one(repository, commit, previous, before.get(repo), now[repo], version, built, work, url) for repo in ENGINE if repo in now]


def remote(clone, address, made):
    """What the repository has under the two names: {reference: commit}"""
    names = (f"refs/heads/{made['Branch']}", f"refs/tags/{made['Tag']}")
    lines = git(clone, "ls-remote", address, *names).stdout.splitlines()
    return {ref: sha for sha, ref in (line.split("\t") for line in lines) if ref in names}


def push(entries, work, token, url=github):
    """Looks at all of them before the first one is changed. Only creates: a name with another commit stops the release."""
    # The token is only for git's own process, and the helper asks for it by its name, so it is in no command line.
    env = {**os.environ, "GH_TOKEN": token}
    helper = ("-c", "credential.https://github.com.helper=", "-c", "credential.https://github.com.helper=!gh auth git-credential")
    missing = []
    for made in entries:
        there = remote(Path(work) / made["Name"], url(made["Repo"]), made)
        if other := {ref: sha for ref, sha in there.items() if sha != made["Head"]}:
            raise ValueError(f"{made['Repo']} 已经有 {'、'.join(f'{ref}（{sha[:12]}）' for ref, sha in other.items())}，不是这一版的 {made['Head'][:12]}。"
                             "有人推过别的，要管理员看一下；这几个仓库都还没动")
        missing.append([ref for ref in (f"refs/heads/{made['Branch']}", f"refs/tags/{made['Tag']}") if ref not in there])
    for made, refs in zip(entries, missing):
        if not refs:
            print(f"{made['Repo']} 上已经有 {made['Branch']} 和 {made['Tag']}")
            continue
        clone, address = Path(work) / made["Name"], url(made["Repo"])
        sent = subprocess.run(["git", "-C", str(clone), *helper, "push", "-q", "--atomic", address, *(f"{ref}:{ref}" for ref in refs)],
                              capture_output=True, encoding="utf-8", env=env)
        if sent.returncode or remote(clone, address, made) != {f"refs/heads/{made['Branch']}": made["Head"], f"refs/tags/{made['Tag']}": made["Head"]}:
            raise ValueError(f"推不上 {made['Repo']}：{sent.stderr.strip()[-400:] or '推完再看，不是刚推的提交'}\n"
                             "应用没装到这个仓库，或者规则集不让它建分支、建 tag，就找管理员")
        print(f"{made['Repo']}：{made['Branch']}、{made['Tag']} = {made['Head'][:12]}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("replay")
    for name in ("repository", "commit", "previous", "version", "work", "output"):
        p.add_argument(f"--{name}", required=True)
    args = parser.parse_args(argv)
    try:
        release.save(args.output, replay(args.repository, args.commit, args.previous, args.version, args.work))
    except (ValueError, KeyError, OSError) as exc:
        print(f"引擎源码：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
