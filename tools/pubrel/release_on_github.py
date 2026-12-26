"""The steps of .github/workflows/release.yml around release-chain.ps1 -Unattended: a version that keeps the engine and the
window of the previous one, released on GitHub from the first step to the last.

  start       which version, and how far an earlier run of it got.
  inputs      (release-chain.ps1 calls it) engine, window and patches are those of the previous release, and something else is not.
  push        put the commit with the collected notes on release-prep/<version>.
  package     the run of package-windows.yml that assembled this commit; starts one when there is none.
  merge       wait for the checks of the release PR and merge it.
  draft       have release-draft.yml make the draft, unless it is there.
  publish     hold the draft against the records on the release branch, make the tag, publish, look again.
  follow      wait for what the published release starts: closing issues, Mirror 酱.
  merge-back  bring the release branch back to main.
  report      what was released, or where it stopped and how to go on.

Nothing is remembered between runs: each step looks at GitHub first, goes on from what this version already has there and stops
when it is something else. A published release is only ever read.

GH_TOKEN reads and starts workflows. RELEASE_TOKEN is the short-lived token of the release app and does the rest; it is only
there in the steps that write.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from types import SimpleNamespace
import urllib.error

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ci_package as package
import component_pins as pins
import draft_release as draft
import package_inputs as inputs
import release_ci as ci
import release_tools as release

REPO = package.REPO
OWNER = REPO.partition("/")[0]
ACTIONS = f"repos/{REPO}/actions"
CHECKS = ".github/workflows/check.yml"
FOLLOW = ("close-released-issues.yml", "mirrorchyan_release.yml", "mirrorchyan_release_note.yml")
# A release that keeps the engine and the window has all of these as the previous one left them.
SAME = ("patches", "manifests", "tools/build/window-source-lock.json", "tools/build/window-runtime-files.txt")
PACKAGE_RUN = re.compile(r"^Package-Run: ([1-9][0-9]*)[ \t]*$", re.M)
AGAIN = "处理完以后用同一个版本号再点一次 Run workflow，会从这里接着做"
LOCAL = "这样的版本在维护者的电脑上发，见 RELEASING.md"


class GitHub(ci.Api):
    def send(self, method, path, body):
        raw = self._call(method, path, body)[0]
        return json.loads(raw) if raw else None


def line_of(version):
    return f"release/{version.rpartition('.')[0]}"


def prep_of(version):
    return f"release-prep/{version}"


def git(repo, *args, check=True, **options):
    return subprocess.run(["git", "-C", str(repo), *args], check=check, capture_output=True, encoding="utf-8", **options)


def contains(gh, commit, ref):
    """Whether `ref` has `commit` in its history."""
    return gh.compare_status(REPO, commit, ref) in ("ahead", "identical")


def wait(check, minutes, what, pause=30):
    """The first true answer of `check`. GitHub failing for a moment does not end a wait."""
    until = time.monotonic() + minutes * 60
    while True:
        try:
            if found := check():
                return found
        except (urllib.error.URLError, TimeoutError):
            pass
        except RuntimeError as exc:
            if not re.search(r"HTTP 5\d\d", str(exc)):
                raise
        if time.monotonic() >= until:
            raise ValueError(f"等了 {minutes} 分钟，{what}还没好。{AGAIN}")
        time.sleep(pause)


# ---------------------------------------------------------------- start

def releases_of(gh, version):
    """Drafts are only listed for a token that may write."""
    return [r for r in gh.pages(f"repos/{REPO}/releases") if r["tag_name"] == f"v{version}"]


def finished(gh, tag, commit):
    made = gh.release_by_tag(REPO, tag)
    return bool(made) and not made["draft"] and contains(gh, commit, "main")


def pick_version(gh, tags, wanted):
    """The version to release and the one before it. `tags` is release_tags()."""
    order = sorted(tags, key=lambda t: tags[t][0])
    last = order[-1]
    if wanted and not ci.VERSION_RE.fullmatch(wanted):
        raise ValueError(f"版本号要写成 X.Y.Z：{wanted!r}")
    if wanted and f"v{wanted}" in tags:
        if f"v{wanted}" != last:
            raise ValueError(f"v{wanted} 早就发过了，最新的是 {last}")
        return wanted, order[-2]
    x, y, z = tags[last][0]
    if not finished(gh, last, tags[last][1]):
        raise ValueError(f"上一版 {last} 还没做完（没有公开，或者没有并回 main）：版本号填 {last[1:]} 先把它做完")
    if wanted and wanted != f"{x}.{y}.{z + 1}":
        raise ValueError(f"最新的版本是 {last}，这里只能发 {x}.{y}.{z + 1}。第一、二位要动的，{LOCAL}")
    return f"{x}.{y}.{z + 1}", last


def merged_pull(gh, version, login):
    """The merged release PR of this version, or None. Everybody with write access can merge into release/*, so it only counts
    when the app did it: the app merges nothing but what this workflow checked."""
    listed = gh.pages(f"repos/{REPO}/pulls?state=closed&head={OWNER}:{prep_of(version)}&base={line_of(version)}")
    merged = [gh.pull(REPO, p["number"]) for p in listed if p["merged_at"]]
    if not merged:
        return None
    if len(merged) > 1:
        raise ValueError(f"{version} 有 {len(merged)} 个合了的发版 PR（{'、'.join('#' + str(p['number']) for p in merged)}），要人看一下")
    pull = merged[0]
    where = f"发版 PR #{pull['number']}"
    if pull["merged_by"]["login"] != login:
        raise ValueError(f"{where} 不是这个工作流合的（合的是 {pull['merged_by']['login']}，应该是 {login}），不接着做；{LOCAL}")
    head, commit = pull["head"]["sha"], pull["merge_commit_sha"]
    if ci.reviewed_heads(pull["body"]) != [head]:
        raise ValueError(f"{where} 正文里的 Reviewed-Head 不是合进去的头 {head}")
    if gh.commit_tree(REPO, commit) != gh.commit_tree(REPO, head):
        raise ValueError(f"{where} 的合并提交和它的头内容不同，不发")
    if commit not in (gh.ref_commit(REPO, f"heads/{line_of(version)}"), gh.ref_commit(REPO, f"tags/v{version}")):
        raise ValueError(f"{where} 合了以后 {line_of(version)} 又进了提交：记录说的不是现在的内容，要人看一下")
    return pull


def start_command(args, gh, _):
    if not args.login:
        raise ValueError("没拿到发布用的应用的名字")
    version, previous = pick_version(gh, release.release_tags(args.repository), args.version)
    out = {"version": version, "previous": previous, "commit": "", "min-updater": "", "build": ""}
    if pull := merged_pull(gh, version, args.login):
        out["commit"] = pull["merge_commit_sha"]
        print(f"{version}：发版 PR #{pull['number']} 已经合了，从建草稿接着做")
    elif gh.ref_commit(REPO, f"tags/v{version}"):
        raise ValueError(f"v{version} 已经有 tag，却没有这个工作流合的发版 PR；它不是这样发的，不碰它")
    else:
        # Both stay what the previous release had; changing them is a decision for the maintainer's computer.
        history = Path(args.history)
        release.prepare_history(SimpleNamespace(repository=args.repository, version=version, output=str(history), offline_components=False))
        entry = release.load(history / previous / "changelog.json")[0]
        if entry["version"] != previous or entry.get("next_only") is not True or not entry.get("min_updater"):
            raise ValueError(f"{previous} 的更新内容里没有最低更新器版本，这里接不上；{LOCAL}")
        out |= {"min-updater": entry["min_updater"], "build": json.loads(inputs.PINS.read_text(encoding="utf-8"))["build"]}
        print(f"这一版是 {version}，上一版 {previous}")
    with open(args.output, "a", encoding="utf-8", newline="\n") as stream:
        stream.writelines(f"{key}={value}\n" for key, value in out.items())
    summary(f"## 发版 {version}\n")


# ---------------------------------------------------------------- inputs

def shown(repo, commit, path):
    found = git(repo, "show", f"{commit}:{path}", check=False)
    return None if found.returncode else found.stdout


def shipped_engine(repo, history, tag):
    """The SHA-256 of the engine that the release `tag` had, and the version of its window."""
    base, name = shown(repo, tag, "patches/BASE.md"), f"{tag[1:]}.engine-sources.json"
    attached = Path(history) / tag / name
    reused = attached.read_text(encoding="utf-8") if attached.is_file() else shown(repo, tag, f"release/{name}")
    engine = json.loads(reused)["artifact_sha256"] if reused else release.next_engine_rows(base)[0][2]
    # The lock is only changed for a window that is built again.
    return engine, json.loads(shown(repo, tag, "tools/build/window-source-lock.json"))["release_version"]


def changed_components(before, now):
    """[(repository, old tag, new tag)]"""
    return [(record["repo"], (before.get(name) or {}).get("tag"), record["tag"]) for name, record in now.items()
            if (before.get(name) or {}).get("commit") != record["commit"]]


def inputs_command(args, *_):
    repo, tag = args.repository, args.previous
    if moved := git(repo, "diff", "--name-only", tag, args.base, "--", *SAME).stdout.splitlines():
        raise ValueError(f"{line_of(args.version)} 上的补丁或窗口登记在 {tag} 以后变了（{'、'.join(moved[:5])}）。{LOCAL}")
    engine, window = shipped_engine(repo, args.history, tag)
    built = release.load(args.engine_manifest)["artifact"]["sha256"]
    if built != engine:
        raise ValueError(f"登记的新引擎（{built[:12]}）不是 {tag} 带的那份（{engine[:12]}）。换引擎的版本要上机回归，{LOCAL}")
    if (got := release.window_archive_version(args.window_manifest)) != window:
        raise ValueError(f"登记的窗口是 {got} 的，{tag} 带的是 {window} 的。换窗口的版本要上机回归，{LOCAL}")
    release.HISTORY = Path(args.history)
    now = pins.component_resolution(SimpleNamespace(resolved_components=args.components), args.version)["components"]
    components = changed_components(release.previous_component_records(repo, tag), now)
    files = git(repo, "diff", "--name-only", tag, args.base, "--", "package").stdout.splitlines()
    platforms = [p for p in args.platforms.split(",") if p]
    if not (components or files or platforms):
        raise ValueError(f"和 {tag} 比没有任何变化：组件都是上一版的，随包文件没改，也没有新登记的 Linux、macOS 包。没有可发的")
    lines = [f"- {name}：{old or '（新）'} → {new}" for name, old, new in components]
    lines += [f"- 随包文件改了 {len(files)} 个"] * bool(files) + [f"- 带 {'、'.join(platforms)} 的包"] * bool(platforms)
    print(f"引擎、窗口、补丁和 {tag} 相同。这一版换的：", *lines, sep="\n")
    summary(f"引擎、窗口、补丁沿用 {tag}。这一版换的：\n\n" + "\n".join(lines) + "\n")


# ---------------------------------------------------------------- push

def push_command(args, gh, _):
    branch, checkout = prep_of(args.version), args.checkout
    commit = git(checkout, "rev-parse", "HEAD").stdout.strip()
    there = gh.ref_commit(REPO, f"heads/{branch}")
    if there and not git(checkout, "merge-base", "--is-ancestor", commit, there, check=False).returncode:
        print(f"{branch} 上已经有 {commit}")
    else:
        # Never forced: a branch with other commits on it refuses this one.
        pushed = git(checkout, "push", "-q", "origin", f"HEAD:refs/heads/{branch}", check=False,
                     env={**os.environ, "GH_TOKEN": os.environ["RELEASE_TOKEN"]})
        if pushed.returncode:
            raise ValueError(f"推不上 {branch}：{pushed.stderr.strip()[-400:]}\n上面要是有别的提交（现在的头 {there or '没有'}），"
                             f"多半是 {line_of(args.version)} 前进了，或者有人推过：看一眼，没用就关掉它的 PR、删掉这条分支。{AGAIN}")
        print(f"{branch} = {commit}")
    with open(args.output, "a", encoding="utf-8", newline="\n") as stream:
        stream.write(f"content={commit}\n")


# ---------------------------------------------------------------- workflow runs

def runs_of(gh, workflow, event):
    return gh.get(f"{ACTIONS}/workflows/{workflow}/runs?event={event}&per_page=100")["workflow_runs"]


def dispatch(gh, workflow, title, values):
    """Start a workflow on main and return the number of the run."""
    before = max((r["id"] for r in runs_of(gh, workflow, "workflow_dispatch")), default=0)
    gh.send("POST", f"{ACTIONS}/workflows/{workflow}/dispatches", {"ref": "main", "inputs": values})
    run = wait(lambda: next((r for r in runs_of(gh, workflow, "workflow_dispatch") if r["id"] > before and r["display_title"] == title), None),
               10, f"{workflow} ", pause=5)
    print(f"触发了 {run['html_url']}")
    return run["id"]


def wait_run(gh, number, minutes, what):
    def done():
        run = gh.get(f"{ACTIONS}/runs/{int(number)}")
        return run if run["status"] == "completed" else None
    run = wait(done, minutes, what)
    if run["conclusion"] != "success":
        raise ValueError(f"{what}没成功（{run['conclusion']}）：{run['html_url']}")
    return run


def same_tools(repo, commit):
    """Whether the run at `commit` had these tools. release-chain.ps1 asks the same when it takes the package in."""
    return git(repo, "merge-base", "--is-ancestor", commit, "HEAD", check=False).returncode == 0 and all(
        git(repo, "rev-parse", f"{commit}:{path}").stdout == git(repo, "rev-parse", f"HEAD:{path}").stdout
        for path in ("scripts", "tools/pubrel", "tools/local.ps1"))


def packaged(gh, repo, version, content):
    """The first good run for this commit, else one that is still going. Always the first one: each run makes ZIPs with other
    hashes, and the records of one of them may be committed already."""
    runs = [r for r in runs_of(gh, Path(package.WORKFLOW).name, "workflow_dispatch")
            if r["display_title"] == f"Package for Windows {version} {content}" and r["head_branch"] == "main" and same_tools(repo, r["head_sha"])]
    for run in sorted(runs, key=lambda r: r["id"]):
        if run["conclusion"] == "success":
            try:
                package.check_run(run, gh.get(f"{ACTIONS}/runs/{run['id']}/artifacts?per_page=100")["artifacts"], package.records_name(version))
                return run["id"]
            except ValueError as exc:
                print(f"不用运行 {run['id']}：{exc}")
    return next((r["id"] for r in runs if r["status"] != "completed"), None)


def package_command(args, gh, _):
    version, content = args.version, args.content
    number = packaged(gh, args.repository, version, content)
    if number:
        print(f"这个提交已经有拼包的运行 {number}")
    else:
        number = dispatch(gh, Path(package.WORKFLOW).name, f"Package for Windows {version} {content}", {"version": version, "content": content})
    run = wait_run(gh, number, 90, "拼包")
    summary(f"拼包：[{number}]({run['html_url']})\n")
    with open(args.output, "a", encoding="utf-8", newline="\n") as stream:
        stream.write(f"run={number}\n")


# ---------------------------------------------------------------- pull requests

def open_pull(gh, head, base):
    found = gh.pages(f"repos/{REPO}/pulls?state=open&head={OWNER}:{head}&base={base}")
    if len(found) > 1:
        raise ValueError(f"{head} 到 {base} 开着 {len(found)} 个 PR，要人看一下")
    return found[0] if found else None


def wait_checks(gh, number, head, minutes=60):
    """All workflows of the pull request at this very commit passed. Not the check runs of the commit: a push to release/* runs the
    same checks without main."""
    def passed():
        pull = gh.pull(REPO, number)
        if pull["state"] != "open" or pull["head"]["sha"] != head:
            raise ValueError(f"PR #{number} 变了：现在是 {pull['state']}，头 {pull['head']['sha']}，应该是 {head}。有人动过它，看一眼。{AGAIN}")
        latest = {}
        for run in sorted(gh.get(f"{ACTIONS}/runs?event=pull_request&head_sha={head}&per_page=100")["workflow_runs"], key=lambda r: r["id"]):
            latest[run["path"].split("@")[0]] = run
        done = {path: run["conclusion"] for path, run in latest.items() if run["status"] == "completed"}
        if bad := [f"{latest[path]['html_url']}（{result}）" for path, result in done.items() if result not in ("success", "skipped", "neutral")]:
            raise ValueError(f"PR #{number} 的 CI 没过：{'、'.join(bad)}。是偶发的就在那次运行里点 Re-run failed jobs，过了以后再点一次 Run workflow")
        return CHECKS in latest and len(done) == len(latest)
    wait(passed, minutes, f"PR #{number} 的 CI ")


def merge_pull(read, write, number, head):
    """Merge with a merge commit, only at `head`. Returns the commit."""
    def known():
        pull = read.pull(REPO, number)
        return pull if pull["merged_at"] or pull["mergeable"] is not None else None
    pull = wait(known, 5, f"PR #{number} 能不能合", pause=5)
    if not pull["merged_at"]:
        if pull["mergeable"] is False:
            raise ValueError(f"PR #{number} 和 {pull['base']['ref']} 有冲突，要人在网页上或者本机解决。{AGAIN}")
        write.send("PUT", f"repos/{REPO}/pulls/{int(number)}/merge", {"merge_method": "merge", "sha": head})
        pull = wait(lambda: next((p for p in [read.pull(REPO, number)] if p["merged_at"]), None), 5, f"PR #{number} 的合并", pause=5)
    if pull["head"]["sha"] != head:
        raise ValueError(f"PR #{number} 合进去的是 {pull['head']['sha']}，不是 {head}")
    return pull["merge_commit_sha"]


def checked_pull(gh, version, head):
    pull = open_pull(gh, prep_of(version), line_of(version))
    if not pull or pull["head"]["sha"] != head:
        raise ValueError(f"{prep_of(version)} 的发版 PR 的头是 {pull and pull['head']['sha']}，不是刚做出来的 {head}：有人动过它，看一眼。{AGAIN}")
    if ci.reviewed_heads(pull["body"]) != [head]:
        raise ValueError(f"发版 PR #{pull['number']} 正文里的 Reviewed-Head 不是 {head}")
    if not contains(gh, gh.ref_commit(REPO, f"heads/{line_of(version)}"), head):
        raise ValueError(f"{line_of(version)} 在做这一版的时候进了提交：关掉 PR #{pull['number']}、删掉 {prep_of(version)}，再用同一个版本号点一次 Run workflow，会重新做")
    return pull


def checks_command(args, gh, _):
    head = git(args.checkout, "rev-parse", "HEAD").stdout.strip()
    pull = checked_pull(gh, args.version, head)
    summary(f"发版 PR：[#{pull['number']}]({pull['html_url']})\n")
    wait_checks(gh, pull["number"], head)
    print(f"PR #{pull['number']} 的 CI 全绿")


def merge_command(args, gh, write):
    head = git(args.checkout, "rev-parse", "HEAD").stdout.strip()
    pull = checked_pull(gh, args.version, head)
    commit = merge_pull(gh, write, pull["number"], head)
    if gh.commit_tree(REPO, commit) != gh.commit_tree(REPO, head):
        raise ValueError(f"合并提交 {commit} 和核过的头 {head} 内容不同，不发")
    print(f"PR #{pull['number']} 合进了 {line_of(args.version)}：{commit}")
    with open(args.output, "a", encoding="utf-8", newline="\n") as stream:
        stream.write(f"commit={commit}\n")


# ---------------------------------------------------------------- draft, publish

def package_run(gh, version, login):
    pull = merged_pull(gh, version, login)
    found = PACKAGE_RUN.findall((pull["body"] or "").replace("\r\n", "\n")) if pull else []
    if len(found) != 1:
        raise ValueError(f"发版 PR 的正文里没有唯一的 Package-Run，不知道 {version} 的包是哪次运行拼的")
    return found[0]


def draft_command(args, gh, write):
    version = args.version
    if made := releases_of(write, version):
        print(f"v{version} 已经有 {'草稿' if made[0]['draft'] else '公开的 Release'}，下一步核对它")
        return
    run = package_run(gh, version, args.login)
    number = dispatch(gh, "release-draft.yml", f"Release draft v{version}", {"version": version, "commit": args.commit, "run": run})
    try:
        wait_run(gh, number, 70, "建草稿")
    except ValueError as exc:
        raise ValueError(f"{exc}\n留下了建了一半的草稿就把它删掉。{AGAIN}") from None


def records(gh, version, commit):
    """What the release has to be, from the release branch: notes, {file: (bytes, sha256)}, components, issues."""
    def read(suffix):
        raw = gh.file_bytes(REPO, f"release/{version}.{suffix}", commit)
        if raw is None:
            raise ValueError(f"{commit[:12]} 上没有 release/{version}.{suffix}")
        return raw.decode("utf-8")
    notes = read("md")
    if "<!-- modavd:github-only -->" not in notes or "【" in notes:
        raise ValueError(f"release/{version}.md 没有分隔行，或者还有【】占位")
    files, packages = package.recorded_files(version, json.loads(read("assets.json")), read("SHA256SUMS.txt"), f"release/{version}.")
    if not ci.has_windows(packages):
        raise ValueError(f"release/{version}.assets.json 里没有 Windows 的包")
    issues = ci.load_issues(json.loads(read("issues.json")), version)
    components = ci.release_component_record(gh, REPO, version, commit, issues)
    if components is None:
        raise ValueError(f"{commit[:12]} 上没有 release/{version}.components.json")
    return notes, draft.upload_list(files)[1], components["components"], issues["issues"]


def check_components(gh, components):
    for name, record in components.items():
        repo, tag = record["repo"], record["tag"]
        made = gh.release_by_tag(repo, tag)
        if not made or pins.eligible_tag(name, made) != tag:
            raise ValueError(f"{repo} 的 {tag} 不是公开的正式 Release")
        if (at := gh.ref_commit(repo, f"tags/{tag}")) != record["commit"]:
            raise ValueError(f"{repo} 的 {tag} 指向 {at}，发版记录里是 {record['commit']}")


def publish_command(args, gh, write):
    version, commit = args.version, args.commit
    tag, branch = f"v{version}", line_of(version)
    notes, wanted, components, _ = records(gh, version, commit)
    made = releases_of(write, version)
    if len(made) != 1:
        raise ValueError(f"{tag} 有 {len(made)} 个 Release（含草稿），应该正好一个。{AGAIN}")
    made, there = made[0], gh.ref_commit(REPO, f"tags/{tag}")
    if there not in ("", commit):
        raise ValueError(f"{tag} 已经在 {there} 上，不是发版提交 {commit}")
    public = made["draft"] is False
    draft.check_draft(made, version, notes, wanted, public=public)
    if public:
        if not there:
            raise ValueError(f"{tag} 公开了却没有 tag")
        print(f"{made['html_url']} 已经公开，{len(wanted)} 个附件和发版记录一致")
        return
    check_components(gh, components)
    for name in FOLLOW:
        if gh.file_bytes(REPO, f".github/workflows/{name}", commit) is None:
            raise ValueError(f"{commit[:12]} 上没有 {name}：发布时不会触发它")
    if gh.get(f"repos/{REPO}/branches/{branch.replace('/', '%2F')}")["commit"]["sha"] != commit:
        raise ValueError(f"{branch} 的头不是发版提交 {commit}：合了以后又进了提交，要人看一下")
    if not there:
        write.send("POST", f"repos/{REPO}/git/refs", {"ref": f"refs/tags/{tag}", "sha": commit})
        if gh.ref_commit(REPO, f"tags/{tag}") != commit:
            raise ValueError(f"建完 {tag}，它不在 {commit} 上")
    write.send("PATCH", f"repos/{REPO}/releases/{int(made['id'])}", {"draft": False})
    after = wait(lambda: gh.release_by_tag(REPO, tag), 5, f"{tag} 的公开", pause=5)
    draft.check_draft(after, version, notes, wanted, public=True)
    if gh.ref_commit(REPO, f"tags/{tag}") != commit:
        raise ValueError(f"公开以后 {tag} 不在 {commit} 上了，马上到网页上看")
    print(f"公开了 {after['html_url']}，{len(wanted)} 个附件和发版记录一致")


# ---------------------------------------------------------------- after publishing

def follow_command(args, gh, _):
    tag, problems = f"v{args.version}", []

    def last_run(name):
        run = max((r for r in runs_of(gh, name, "release") if r["head_branch"] == tag), key=lambda r: r["id"], default=None)
        return run if run and run["status"] == "completed" else None

    for name in FOLLOW:
        try:
            run = wait(lambda: last_run(name), 45, f"{name} ")
            if run["conclusion"] == "success":
                print(f"{name} 成功：{run['html_url']}")
            else:
                problems.append(f"{name} 没成功（{run['conclusion']}）：{run['html_url']}，在那里点 Re-run failed jobs")
        except ValueError as exc:
            problems.append(str(exc))
    if problems:
        raise ValueError("版本已经公开，发布以后的事没做完：" + "；".join(problems))


def merge_back_command(args, gh, write):
    branch = line_of(args.version)
    if contains(gh, args.commit, "main"):
        print(f"{branch} 已经并回 main")
        return
    pull = open_pull(gh, branch, "main") or write.send("POST", f"repos/{REPO}/pulls", {
        "title": f"把 {branch} 并回 main（{args.version}）", "head": branch, "base": "main", "body": "Refs ModAVD/ModAVD#175"})
    number, head = pull["number"], pull["head"]["sha"]
    print(f"并回 main：{pull['html_url']}")
    # main may have moved on meanwhile; the checks run on the two together, and only a conflict needs somebody.
    # The app passes the merge queue, so what the queue would have made sure of is waited for here. Its token lasts an hour.
    wait_checks(gh, number, head, minutes=50)
    merge_pull(gh, write, number, head)
    if not contains(gh, args.commit, "main"):
        raise ValueError(f"PR #{number} 合了，main 里却没有 {args.commit}")
    print(f"PR #{number} 用合并提交合进了 main")


NEXT = {
    "identity": "拿不到发布用的应用的令牌：环境 release 里的 RELEASE_APP_ID、RELEASE_APP_PRIVATE_KEY 不对，或者应用没装在主仓。找仓库管理员。",
    "start": "看上面的报错。版本号不对就改了再点一次。",
    "prepare": "看这一步日志里「停在」那一行。要改组件、说明文件或登记表的，先合进 main 或发版分支。",
    "rehearse": "看这一步日志里「停在」那一行。",
    "push": "看 release-prep/<版本> 上是谁的提交。",
    "package": "看那次拼包运行的日志。不要在它上面点 Re-run：重拼出来的 ZIP 哈希不一样。",
    "pull-request": "看这一步日志里「停在」那一行。",
    "checks": "CI 没过就看是哪一项。",
    "merge": "看发版 PR 的页面写着为什么不能合。",
    "draft": "看建草稿那次运行的日志；留下了建了一半的草稿就删掉。",
    "publish": "先看 Release 页面是不是已经公开。公开了的不要改、不要删；没公开的草稿有问题就删掉草稿。",
    "follow": "版本已经公开了。到报错里写的那次运行点 Re-run failed jobs，它成功以后再点一次这个工作流确认。",
    "merge-back": "版本已经公开了，只差并回 main。有冲突就在那个 PR 里解决，用合并提交（不是 squash）合。",
}


def report_command(args, gh, _):
    steps = [s.split("=", 1) for s in args.steps]
    failed = next((name for name, result in steps if result in ("failure", "cancelled")), None if args.job == "success" else "identity")
    marks = {"success": "做了", "failure": "**停在这里**", "cancelled": "**停在这里**"}
    lines = ["", "| 步骤 | 结果 |", "| --- | --- |"] + [f"| {name} | {marks.get(result, '没做')} |" for name, result in steps]
    if failed:
        lines += ["", f"### 怎么接着做", "", NEXT[failed], "", "处理完以后用同一个版本号再点一次 Run workflow：做过的会核对后跳过，从停下的地方接着做。"]
    if args.dry_run:
        lines += ["", "这次是试跑：没有推分支，没有开 PR，没有发布。"]
    elif args.commit and args.version:
        _, wanted, components, issues = records(gh, args.version, args.commit)
        made, previous = gh.release_by_tag(REPO, f"v{args.version}"), ci.release_component_record(gh, REPO, args.previous[1:], gh.ref_commit(REPO, f"tags/{args.previous}"), None)
        lines += ["", f"### {'发布了' if made else '还没公开：'} ModAVD {args.version}", "", *([made["html_url"], ""] if made else []), *(f"- `{name}`" for name in wanted), "",
                  "组件：", "", *([f"- {repo}：{old or '（新）'} → {new}" for repo, old, new in changed_components((previous or {"components": {}})["components"], components)] or ["- 没换"]), "", "issue：", ""]
        kinds = {"close": "随这一版关", "comment": "补评论", "keep": "评论，不关", "hold": "留到以后"}
        for entry in issues:
            now = "已关" if gh.issue(REPO, entry["issue"])["state"] == "closed" else "开着"
            lines.append(f"- #{entry['issue']}（{kinds[entry['kind']]}，现在{now}）{'：' + ci.md(entry['note']) if entry['note'] else ''}")
        if not issues:
            lines.append("- 没有")
    summary("\n".join(lines) + "\n")


def summary(text):
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8", newline="\n") as stream:
            stream.write(text + "\n")


def main(argv=None, connect=GitHub):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    commands = {
        "start": (start_command, "version repository history login output"),
        "inputs": (inputs_command, "version repository base previous history engine-manifest window-manifest components platforms"),
        "push": (push_command, "version checkout output"),
        "package": (package_command, "version repository content output"),
        "checks": (checks_command, "version checkout"),
        "merge": (merge_command, "version checkout output"),
        "draft": (draft_command, "version commit login"),
        "publish": (publish_command, "version commit"),
        "follow": (follow_command, "version"),
        "merge-back": (merge_back_command, "version commit"),
        "report": (report_command, "version previous commit"),
    }
    writing = ("merge", "draft", "publish", "merge-back")
    for name, (action, options) in commands.items():
        p = sub.add_parser(name)
        p.set_defaults(action=action)
        for option in options.split():
            p.add_argument("--" + option, required=True)
        if name == "report":
            p.add_argument("--dry-run", action="store_true")
            p.add_argument("--job", required=True, help="status of the job so far")
            p.add_argument("steps", nargs="*", help="<step>=<outcome>")
    args = parser.parse_args(argv)
    try:
        if args.command not in ("start", "report") and not ci.VERSION_RE.fullmatch(args.version):
            raise ValueError(f"版本号要写成 X.Y.Z：{args.version!r}")
        if getattr(args, "commit", "") and not ci.SHA_RE.fullmatch(args.commit):
            raise ValueError(f"不是完整的提交号：{args.commit!r}")
        read = None if args.command == "inputs" else connect(os.environ.get("GH_TOKEN"))
        args.action(args, read, connect(os.environ.get("RELEASE_TOKEN")) if args.command in writing else None)
    except (ValueError, KeyError, TypeError, IndexError, OSError, RuntimeError, ci.NotFound, subprocess.CalledProcessError) as exc:
        text = f"{type(exc).__name__}: {exc}" if not isinstance(exc, (ValueError, RuntimeError)) else str(exc)
        print(f"停在 {args.command}：{text}", file=sys.stderr)
        summary(f"**停在 {args.command}**：{text}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
