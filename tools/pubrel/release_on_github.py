"""The steps of .github/workflows/release.yml around release-chain.ps1 -Unattended: a version released on GitHub from the first step
to the last. With an engine or a window that was built again it takes two runs, each with its own
approval: the first ends with an open release PR and its package, somebody tests that package and writes the result into the PR, and
the second goes on from there with the same package.

  start       which version, and how far an earlier run of it got.
  inputs      (release-chain.ps1 calls it) engine, window and patches are those of the previous release or built for this one, and
              something is new.
  show        what would be released, for the person who approves it; prints one line of JSON with what was shown.
  agree       after the approval: it is still the same.
  tested      the same for a release PR that was tested: takes its head and its packaging run instead of making them.
  push        put the commit with the collected notes on release-prep/<version>.
  package     the run of package-windows.yml that assembled this commit; starts one when there is none.
  hand-over   end of the first run with a new engine or window: what to test, and how to write the result down.
  merge       wait for the checks of the release PR and merge it.
  sources     with a new engine: its source, to the four repositories that have it (engine_sources.py).
  draft       have release-draft.yml make the draft, unless it is there.
  publish     hold the draft against the records on the release branch, make the tag, publish, look again.
  follow      wait for what the published release starts: closing issues, Mirror 酱.
  merge-back  bring the release branch back to main.
  report      what was released, or where it stopped and how to go on.

Nothing is remembered between runs: each step looks at GitHub first, goes on from what this version already has there and stops
when it is something else. A published release is only ever read. Whatever can be wrong is looked for before the release PR is
merged: a merge cannot be taken back.

GH_TOKEN reads and starts workflows. RELEASE_TOKEN is the short-lived token of the release app and does the rest; it is only
there in the steps that write. In the step `sources` it is one for the four engine repositories and nothing else.
"""
import argparse
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import zipfile
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ci_package as package
import component_pins as pins
import draft_release as draft
import engine_sources as sources
import package_inputs as inputs
import release_ci as ci
import release_tools as release

REPO = package.REPO
OWNER = REPO.partition("/")[0]
ACTIONS = f"repos/{REPO}/actions"
ACTIONS_PAGE = f"https://github.com/{REPO}/actions"
CHECKS = ".github/workflows/check.yml"
FOLLOW = ("close-released-issues.yml", "mirrorchyan_release.yml", "mirrorchyan_release_note.yml")
# A release that keeps the engine and the window has all of these as the previous one left them.
LOCK = "tools/build/window-source-lock.json"
SAME = ("patches", "manifests", LOCK, "tools/build/window-runtime-files.txt")
# Of these a new window changes the first four and a new engine its patches; of the last two only what is about them.
WINDOW = ("patches/window/", "manifests/window.xml", LOCK, "tools/build/window-runtime-files.txt")
ENGINE = ("patches/engine/",)
SERIES, BASE = "patches/series.json", "patches/BASE.md"
# Tools that make no difference to a package or its records may change while a release is made.
TOOLS = ("scripts", "tools/pubrel", "tools/local.ps1", package.WORKFLOW, ":(exclude,glob)**/test[_-]*", ":(exclude)tools/pubrel/fixtures",
         ":(exclude)tools/pubrel/README*.md")
PACKAGE_RUN = re.compile(r"^Package-Run: ([1-9][0-9]*)[ \t]*$", re.M)
# The result of the test, in the text of the release PR. It counts for one head and one attempt of one packaging run.
REGRESSION = re.compile(r"^Regression:[ \t]*(.*?)[ \t]*$", re.M)
RESULT = re.compile(r"(pending|https://github\.com/ModAVD/[A-Za-z0-9._/#?=&-]+) head=([0-9a-f]{40}) run=([1-9][0-9]*) attempt=([1-9][0-9]*)")
AGAIN = "处理完以后用同一个版本号再点一次 Run workflow"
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
        except (OSError, http.client.HTTPException):   # refused, reset, broken off halfway, timed out
            pass
        except RuntimeError as exc:
            if not re.search(r"HTTP (5\d\d|429)|HTTP 403 .*rate limit", str(exc), re.I | re.S):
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


def by_hand(version):
    return f"是在电脑上发的，先把 {line_of(version)} 用合并提交并回 main（不是 squash，不走合并队列），再点下一版"


def new_engine(version):
    """The second number goes up for a new engine and for nothing else here, and release-chain.ps1 refuses a new engine without it."""
    return version.endswith(".0")


def registered_engine():
    """The version that the engine registered on main was built for"""
    tag = json.loads(inputs.PINS.read_text(encoding="utf-8"))["win-x64"]["engine"]["tag"]
    made = re.fullmatch(r"engine-win-x64-v([0-9]+\.[0-9]+\.[0-9]+)(-r[0-9]+)?", tag)
    if not made:
        raise ValueError(f"登记表里新引擎的 tag 认不出：{tag}")
    return made[1]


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
        if (made := gh.release_by_tag(REPO, last)) and not made["draft"]:
            raise ValueError(f"上一版 {last} 还没做完：已经公开，还没并回 main。是这个工作流发的，版本号填 {last[1:]} 接着做；{by_hand(last[1:])}")
        raise ValueError(f"上一版 {last} 还没做完：还没公开。版本号填 {last[1:]} 先把它做完")
    after, line = f"{x}.{y}.{z + 1}", f"{x}.{y + 1}.0"
    if registered_engine() == line:
        if wanted and wanted != line:
            raise ValueError(f"最新的版本是 {last}，登记表里的新引擎是为 {line} 编的，这里只能发 {line}。先要发 {after} 的，{LOCAL}")
        return line, last
    if wanted == line:
        raise ValueError(f"第二位加一是给重编了引擎的版本用的，登记表里还没有为 {line} 编的引擎：先上传、登记。没重编引擎也要动第二位的，{LOCAL}")
    if wanted and wanted != after:
        raise ValueError(f"最新的版本是 {last}，这里只能发 {after}。第一、二位要动的，{LOCAL}")
    return after, last


def ci_state(gh, pull):
    """(finished, [what failed]) of the workflows of this pull request at its head. Not the check runs of the commit: a push to release/*
    runs the same checks without main, and anybody can open another pull request with the same commit from a fork."""
    latest = {}
    for run in sorted(gh.get(f"{ACTIONS}/runs?event=pull_request&head_sha={pull['head']['sha']}&per_page=100")["workflow_runs"], key=lambda r: r["id"]):
        # GitHub lists every open pull request of the branch here, not the one that started the run: with another one open this cannot tell
        # their runs apart, and a merged one is not listed.
        numbers = [p["number"] for p in run.get("pull_requests") or []]
        if ((run.get("head_repository") or {}).get("full_name") == REPO and run["head_branch"] == pull["head"]["ref"]
                and (pull["merged_at"] or not numbers or pull["number"] in numbers)):
            latest[run["path"].split("@")[0]] = run
    done = {path: run["conclusion"] for path, run in latest.items() if run["status"] == "completed"}
    bad = [f"{latest[path]['html_url']}（{result}）" for path, result in done.items() if result not in ("success", "skipped", "neutral")]
    return CHECKS in latest and len(done) == len(latest), bad


def package_run(pull):
    found = PACKAGE_RUN.findall((pull["body"] or "").replace("\r\n", "\n"))
    if len(found) != 1:
        raise ValueError(f"发版 PR #{pull['number']} 的正文里应该正好有一行 Package-Run: <运行号>，有 {len(found)} 行")
    return found[0]


def files_left(gh, version, number):
    """Whether the run may still have all its packages: one that was run again keeps those of the first attempt as well."""
    try:
        listed = gh.get(f"{ACTIONS}/runs/{int(number)}/artifacts?per_page=100")["artifacts"]
    except ci.NotFound:
        return False   # deleted
    names = release.release_records.release_files(version, release.release_records.release_packages(version))
    return all(any(a["name"] == Path(name).stem and not a["expired"] for a in listed) for name in names)


def own_records(gh, version, head, before):
    """Whether the pull request itself brought the records of the package. Only the app and the admins push release-prep/*, so then they
    are the workflow's. Records that were in the release branch `before` can be anybody's."""
    path = f"release/{version}.{draft.SUMS}"
    return gh.file_bytes(REPO, path, head) not in (None, gh.file_bytes(REPO, path, before))


def new_window(gh, version, commit):
    """Whether `commit` has a window that was built for this version, so that somebody has to test it. The source lock says so, which is
    in the protected branch; what the pull request says about it does not count."""
    raw = gh.file_bytes(REPO, LOCK, commit)
    if raw is None:
        raise ValueError(f"{commit[:12]} 上没有 {LOCK}，看不出窗口是哪一版编的")
    return json.loads(raw)["release_version"] == version


def to_test(gh, version, commit):
    """Whether somebody has to test this version on a device before it is released"""
    return new_engine(version) or new_window(gh, version, commit)


def result_line(head, number, attempt, link="<回归结果的链接>"):
    return f"Regression: {link} head={head} run={number} attempt={attempt}"


class PackageRerun(ValueError):
    """Do not suggest a replacement result until the packaging attempt is clear."""


def tested_plan(pull, number, attempt=None):
    """The result that goes with this PR head and packaging run. After merge keep the recorded attempt."""
    head = pull["head"]["sha"]
    how = (f"到发版 PR #{pull['number']} 的正文里，把 Regression 那一行写成 `{result_line(head, number, attempt or 1)}`（只留一行，"
           "链接要在 https://github.com/ModAVD/ 下面，比如这个 PR 里写结果的那条评论）")
    found = REGRESSION.findall((pull["body"] or "").replace("\r\n", "\n"))
    made = RESULT.fullmatch(found[0]) if len(found) == 1 else None
    if attempt and int(attempt) > 1:
        # The first successful package can itself be a retry. Distinguish its pending line from an earlier attempt.
        if found and (not made or made.groups()[1:3] != (head, str(number))):
            raise PackageRerun(f"拼包运行 {number} 重跑过，先核对发版 PR #{pull['number']} 的 Regression 行和原来的拼包记录，不要改运行次数")
        if not made or int(made[4]) < int(attempt):
            raise PackageRerun(f"有人在拼包的运行 {number} 上点了 Re-run，现在是第 {attempt} 次。关掉发版 PR #{pull['number']}、删掉它的分支，会重新做，要重新回归")
    if len(found) != 1:
        raise ValueError(f"发版 PR #{pull['number']} 的正文里应该正好有一行回归结果，有 {len(found)} 行。{how}")
    if not made or made[1] == "pending":
        raise ValueError(f"这一版换了引擎或窗口，还没有回归结果。先回归拼好的包，过了再{how}")
    link, *of = made.groups()
    if of[0] != head:
        raise ValueError(f"发版 PR #{pull['number']} 里的回归结果是 {of[0][:12]} 的，现在的头是 {head[:12]}：按现在的包重新回归，过了再{how}")
    if of[1] != str(number) or (attempt and of[2] != str(attempt)):
        raise ValueError(f"发版 PR #{pull['number']} 里的回归结果是拼包运行 {of[1]} 第 {of[2]} 次的，这一版用的是 {number}"
                         f"{f' 第 {attempt} 次' if attempt else ''}：按现在的包重新回归，过了再{how}")
    return {"head": head, "run": of[1], "attempt": of[2], "regression": link}


def merged_pull(gh, version):
    """(the merged release PR that this version goes on from or None, what is wrong with a merged one that does not count). Who merged it
    does not matter: everything the workflow checks before it merges is checked here.
    Three kinds do not count before there is a tag, and the version is made anew on top of them: the pull request did not bring the
    records; the release branch moved at the very moment of the merge, so the records are not of what is there now; the package is
    gone from GitHub before a draft was made of it. Deleting the packaging run is the way out of anything else that is wrong with it."""
    listed = gh.pages(f"repos/{REPO}/pulls?state=closed&head={OWNER}:{prep_of(version)}&base={line_of(version)}")
    merged = sorted((gh.pull(REPO, p["number"]) for p in listed if p["merged_at"]), key=lambda p: p["number"])
    if not merged:
        return None, ""
    # An earlier one can only be one that did not count.
    pull, tagged = merged[-1], gh.ref_commit(REPO, f"tags/v{version}")
    where, head, commit = f"发版 PR #{pull['number']}", pull["head"]["sha"], pull["merge_commit_sha"]
    def void(why):
        print(f"{where} 合了但不算：{why}。按现在的内容重新做 {version}")
        return None, f"发版 PR [#{pull['number']}]({pull['html_url']}) 合了但不算（{why}）"

    if not contains(gh, commit, line_of(version)):
        raise ValueError(f"{where} 的合并提交 {commit} 不在 {line_of(version)} 上")
    if not tagged and not own_records(gh, version, head, gh.get(f"repos/{REPO}/git/commits/{commit}")["parents"][0]["sha"]):
        return void("它没有带进发版记录，不是这个工作流做完的")
    if pull["head"]["repo"]["full_name"] != REPO or ci.reviewed_heads(pull["body"]) != [head]:
        raise ValueError(f"{where} 正文里的 Reviewed-Head 不是合进去的头 {head}。核过它的 CI 和内容没问题，就把那一行改对。{AGAIN}")
    if not tagged and gh.commit_tree(REPO, commit) != gh.commit_tree(REPO, head):
        return void(f"合并的那一刻 {line_of(version)} 进了别的提交")
    if gh.commit_tree(REPO, commit) != gh.commit_tree(REPO, head) or tagged not in ("", commit):
        raise ValueError(f"v{version} 在 {tagged} 上，和 {where} 对不上，要人看一下")
    number = package_run(pull)
    if not tagged:
        if not files_left(gh, version, number):
            return void(f"拼包的运行 {number} 里已经没有那几个文件")
        finished, bad = ci_state(gh, pull)
        if bad or not finished:
            raise ValueError(f"{where} 已经合了，它的 CI {'没过：' + '、'.join(bad) if bad else '还没跑完'}。等它全绿（偶发的点 Re-run failed jobs）。{AGAIN}。"
                             f"真修不好的，先在 {line_of(version)} 上修，再把拼包的运行 {number} 整个删掉，再点一次会重新做")
        if to_test(gh, version, commit):
            try:
                tested_plan(pull, number)
            except ValueError as exc:
                raise ValueError(f"{where} 没等回归就合了。{exc}。{AGAIN}。回归不过的，先在 {line_of(version)} 上修，再把拼包的运行 {number} 整个删掉") from None
    records(gh, version, commit)
    return pull, ""


def made_pull(gh, version):
    """(release PR, packaging run, attempt) of a version with a new engine or window that is made and waits for its test or for the second
    approval; None when it still has to be made. Nothing is made again after that, so it does not matter what main has become."""
    pull = open_pull(gh, prep_of(version), line_of(version))
    if not pull:
        return None
    head, base, where = pull["head"]["sha"], gh.ref_commit(REPO, f"heads/{line_of(version)}"), f"发版 PR #{pull['number']}"
    if not to_test(gh, version, head) or not own_records(gh, version, head, base) or ci.reviewed_heads(pull["body"]) != [head]:
        return None   # it stopped before the pull request was finished
    number, anew = package_run(pull), f"关掉 {where}、删掉 {prep_of(version)}。{AGAIN}，会重新做，要重新回归"
    on_top(gh, version, head)
    if not files_left(gh, version, number):
        raise ValueError(f"拼包的运行 {number} 里已经没有那几个文件（只留 30 天）：{anew}")
    run = gh.get(f"{ACTIONS}/runs/{int(number)}")
    package.check_origin(run)
    made = re.fullmatch(rf"Package for Windows {re.escape(version)} ([0-9a-f]{{40}})", run["display_title"])
    if not made or not contains(gh, made[1], head):
        raise ValueError(f"{where} 写的 Package-Run {number} 不是拼这一版的：有人改过正文。改回原来的运行号，或者{anew}")
    return pull, number, str(run["run_attempt"])


def start_command(args, gh, _):
    version, previous = pick_version(gh, release.release_tags(args.repository), args.version)
    args.version = version   # what goes wrong from here on names it
    with open(args.output, "a", encoding="utf-8", newline="\n") as stream:
        stream.write(f"version={version}\nprevious={previous}\n")
    out = {"commit": "", "min-updater": "", "build": "", "gate": "", "engine": str(new_engine(version)).lower()}
    pull, _ = merged_pull(gh, version)
    if pull:
        out["commit"] = pull["merge_commit_sha"]
        print(f"{version}：发版 PR #{pull['number']} 已经合了，从建草稿接着做")
    elif gh.ref_commit(REPO, f"tags/v{version}"):
        raise ValueError(f"v{version} 已经有 tag，却没有这个工作流的发版 PR，不在这里接着做。它{by_hand(version)}；已经并回的直接点下一版")
    else:
        # Both stay what the previous release had; changing them is a decision for the maintainer's computer.
        history = Path(args.history)
        release.prepare_history(SimpleNamespace(repository=args.repository, version=version, output=str(history), offline_components=False))
        # A version without Windows has none of its own.
        entry = next((e for e in release.load(history / previous / "changelog.json") if e.get("next_only") is True and e.get("min_updater")), None)
        if not entry:
            raise ValueError(f"{previous} 的更新内容里没有最低更新器版本，这里接不上；{LOCAL}")
        out |= {"min-updater": entry["min_updater"], "build": json.loads(inputs.PINS.read_text(encoding="utf-8"))["build"]}
        print(f"这一版是 {version}，上一版 {previous}")
        if made := made_pull(gh, version):
            pull, number, attempt = made
            try:
                print(f"发版 PR #{pull['number']} 回归过了：{tested_plan(pull, number, attempt)['regression']}")
            except PackageRerun as exc:
                raise ValueError(f"{exc}。{AGAIN}") from None
            except ValueError as exc:
                summary("\n".join(hand_over_lines(gh, version, *made)) + "\n")
                raise ValueError(f"{exc}。{AGAIN}") from None
            out["gate"] = "ready"
        elif new_engine(version) or (base := gh.ref_commit(REPO, f"heads/{line_of(version)}")) and new_window(gh, version, base):
            out["gate"] = "make"
            print(f"{'引擎' if new_engine(version) else '窗口'}是为这一版编的：这次只做到发版 PR，回归以后再点一次")
    with open(args.output, "a", encoding="utf-8", newline="\n") as stream:
        stream.writelines(f"{key}={value}\n" for key, value in out.items())


# ---------------------------------------------------------------- inputs

def shown(repo, commit, path):
    found = git(repo, "show", f"{commit}:{path}", check=False)
    return None if found.returncode else found.stdout


def windows_tag(gh, repo, tag):
    """`tag`, or the last release before it that had a Windows package."""
    tags = release.release_tags(repo)
    for candidate in sorted((t for t in tags if tags[t][0] <= tags[tag][0]), key=lambda t: tags[t][0], reverse=True):
        made = gh.release_by_tag(REPO, candidate)
        if made and any(re.search(r"-win-x64\.zip$", a["name"]) for a in made["assets"]):
            return candidate, made
    raise ValueError(f"{tag} 和以前的版本都没有 Windows 的包")


def shipped_engine(gh, repo, tag, made):
    """The SHA-256 of the engine that the release `tag` had, and the version of its window."""
    base, name = shown(repo, tag, "patches/BASE.md"), f"{tag[1:]}.engine-sources.json"
    try:
        reused = ci.release_record(gh, REPO, made, tag, tag[1:])(name)
    except KeyError:
        reused = None   # a record archive without it
    engine = json.loads(reused)["artifact_sha256"] if reused else release.next_engine_rows(base)[0][2]
    # The lock is only changed for a window that is built again.
    return engine, json.loads(shown(repo, tag, "tools/build/window-source-lock.json"))["release_version"]


def changed_components(before, now):
    """[(repository, old tag, new tag)]"""
    return [(record["repo"], (before.get(name) or {}).get("tag"), record["tag"]) for name, record in now.items()
            if (before.get(name) or {}).get("commit") != record["commit"]]


def unexplained(repo, tag, base, moved, engine, window):
    """What of the changed files `moved` does not come with a new `engine` or `window`: patches of the other one, the shared ones, their
    registration"""
    if not engine and not window:
        return moved
    mine = ENGINE * engine + WINDOW * window
    left = [path for path in moved if not path.startswith(mine) and path not in (SERIES, BASE)]
    # A release from before 0.60 has the engine's groups under next/.
    apart = ("engine/", "next/") * engine + ("window/",) * window
    groups = lambda at: [g for g in json.loads(shown(repo, at, SERIES)) if not g["dir"].startswith(apart)]
    if SERIES in moved and groups(tag) != groups(base):
        left.append(SERIES)
    if BASE in moved and release.next_engine_rows(shown(repo, tag, BASE)) != release.next_engine_rows(shown(repo, base, BASE)):
        left.append(BASE)
    return left


def inputs_command(args, gh, _):
    repo, tag = args.repository, args.previous
    engine, window = shipped_engine(gh, repo, *windows_tag(gh, repo, tag))
    got, built = release.window_archive_version(args.window_manifest), release.load(args.engine_manifest)["artifact"]
    fresh = new_engine(args.version)
    if fresh and (built["marker"]["version"] != args.version or built["sha256"] == engine):
        raise ValueError(f"第二位加一的版本要带为它重编的引擎，登记的是为 {built['marker']['version']} 编的（{built['sha256'][:12]}）。{LOCAL}")
    # Built for this version, and locked for it: `start` only looks at the lock, and what it takes for an old window is not tested.
    rebuilt = got == args.version != window and json.loads(shown(repo, args.base, LOCK))["release_version"] == got
    moved = git(repo, "diff", "--name-only", tag, args.base, "--", *SAME).stdout.splitlines()
    if moved := unexplained(repo, tag, args.base, moved, fresh, rebuilt):
        raise ValueError(f"{line_of(args.version)} 上的补丁或窗口登记在 {tag} 以后变了（{'、'.join(moved[:5])}）。{LOCAL}")
    if not fresh and built["sha256"] != engine:
        raise ValueError(f"登记的新引擎（{built['sha256'][:12]}）不是 {tag} 带的那份（{engine[:12]}）。重编了引擎的版本，第二位要加一")
    if got != window and not rebuilt:
        raise ValueError(f"登记的窗口是 {got} 的，{tag} 带的是 {window} 的。换窗口的版本，窗口和 {line_of(args.version)} 上的窗口源码锁都要是为 {args.version} 编的")
    release.HISTORY = Path(args.history)
    now = pins.component_resolution(SimpleNamespace(resolved_components=args.components), args.version)["components"]
    components = changed_components(release.previous_component_records(repo, tag), now)   # a version without Windows copies the table
    files = git(repo, "diff", "--name-only", tag, args.base, "--", "package").stdout.splitlines()
    platforms = [p for p in args.platforms.split(",") if p]
    if not (components or files or platforms or rebuilt or fresh):
        raise ValueError(f"和 {tag} 比没有任何变化：组件都是上一版的，随包文件没改，也没有新登记的 Linux、macOS 包。没有可发的")
    before = sources.built_version(repo, tag) if fresh else ""
    print("；".join([f"引擎从 {before} 换到 {args.version}" if fresh else f"引擎和它的补丁和 {tag} 相同", f"窗口从 {window} 换到 {got}" if rebuilt else f"窗口还是 {window} 的"]))
    release.save(args.output, {"components": components, "files": files, "platforms": platforms, "engine": built["sha256"], "window": got,
                               **({"window_before": window} if rebuilt else {}), **({"engine_before": before} if fresh else {})})


# ---------------------------------------------------------------- show, agree

def previous_components(gh, tag):
    """The component table of an earlier release, wherever it keeps its records"""
    commit, version = gh.ref_commit(REPO, f"tags/{tag}"), tag[1:]
    read = ci.release_record(gh, REPO, gh.release_by_tag(REPO, tag) or {}, commit, version)
    try:
        return (ci.release_component_record(gh, REPO, version, commit, None, read) or {"components": {}})["components"]
    except KeyError:
        return {}   # a record archive without it


def pushed_head(gh, version):
    """The head of release-prep/<version>, unless it is in the release branch already: that one did not count."""
    head = gh.ref_commit(REPO, f"heads/{prep_of(version)}")
    return "" if head and contains(gh, head, line_of(version)) else head


def check_fits(gh, repo, checkout, version, content):
    """What an earlier run pushed has to be the beginning of what this one makes, or the approval would be for nothing."""
    head = pushed_head(gh, version)
    if not head:
        return ""
    pull = open_pull(gh, prep_of(version), line_of(version))
    fits = git(checkout, "merge-base", "--is-ancestor", content, head, check=False).returncode == 0
    if fits and head != content:   # its records are of one packaging run
        run, named = packaged(gh, repo, version, content), PACKAGE_RUN.findall(pull["body"].replace("\r\n", "\n")) if pull and pull["body"] else []
        fits = run is not None and named in ([], [str(run)])   # release-chain.ps1 writes the text anew
    if not fits:
        raise ValueError(f"上次推的 {prep_of(version)} 接不上了：{line_of(version)} 或 main 上的发版工具后来变过，或者拼包的运行没了。"
                         f"关掉它的发版 PR（有的话）、删掉这条分支，再点一次 Run workflow，会重新做")
    return head


def issues_settled(checkout, version, head, base):
    """Whether the list of issues at the pushed `head` is of this time. A merge that did not count left its records in the release branch."""
    sums = f"release/{version}.{draft.SUMS}"
    return (shown(checkout, head, sums) not in (None, shown(checkout, base, sums))
            and shown(checkout, head, f"release/{version}.issues.json") is not None)


def progress(gh, version, pull, void, public):
    """How far this version got, and what is left."""
    rest = ["推更新内容和组件表", "拼包", "开发版 PR", "等 CI、合并", "建草稿", "建 tag、公开", "并回 main", "等关 issue 和 Mirror 酱"]
    tag = gh.ref_commit(REPO, f"tags/v{version}")
    if public and tag and contains(gh, tag, "main"):
        return "已经公开，也并回了 main", rest[7:]
    if public:
        return "已经公开，还没并回 main", rest[6:]
    if tag:
        return "tag 建了，还没公开：尽快接着做完，这时有 Write 的人能在网页上把草稿公开", rest[5:]
    if pull:
        return f"发版 PR [#{pull['number']}]({pull['html_url']}) 合了，还没公开", rest[4:]
    if opened := open_pull(gh, prep_of(version), line_of(version)):
        return f"发版 PR [#{opened['number']}]({opened['html_url']}) 开着", rest[3:]
    if pushed_head(gh, version):
        return f"推过 `{prep_of(version)}`", rest[1:]
    return void and f"{void}，全部重新做，组件重新选过", rest


def base_of(checkout, version):
    """The head of the release branch that release-chain.ps1 went on from. The first version of a line starts from main; its branch is
    made by `push`."""
    for branch in (line_of(version), "main"):
        if head := git(checkout, "rev-parse", "--verify", "--quiet", f"refs/remotes/upstream/{branch}^{{commit}}", check=False).stdout.strip():
            return head
    raise ValueError("本地没有 upstream/main")


def newer_components(chosen):
    """[(repository, chosen tag, latest tag)] of a table that was chosen some time ago"""
    now = pins.resolve_records(pins.load_pins(), chosen)
    return [(record["repo"], record["tag"], now[name]["tag"]) for name, record in chosen.items() if now[name]["tag"] != record["tag"]]


def community_files(table):
    """{repository: digest of its package}. These two can still be replaced under the same tag, so the approval is for this very file."""
    found = {}
    for name in sorted(set(pins.COMMUNITY) & set(table)):
        repo, tag = table[name]["repo"], table[name]["tag"]
        asset = pins.required_names(name, tag)[0]
        digest = pins.published_assets(repo, tag, with_digests=True).get(asset)
        if not digest:
            raise ValueError(f"{repo} {tag} 没有 {asset}，或者 GitHub 没给它的哈希")
        found[repo] = digest
    return found


def platform_records(work):
    """{platform: {repo, tag, files}} of the registered Linux and macOS packages that release-chain.ps1 takes in"""
    found = {}
    for platform in release.load(work / "inputs.json")["platforms"]:
        record = release.load(work / "platforms" / f"{platform}.json")
        found[platform] = record.get("registered") or {"repo": record["repo"], "tag": record["tag"], "files": {n: e["sha256"] for n, e in record["files"].items()}}
    return found


def approved(content, base, table, platforms):
    """What `agree` compares"""
    return {"content": content, "base": base, "components": {r["repo"]: r["tag"] for r in table.values()},
            "latest": {r["repo"]: r["latest"] for r in table.values() if "latest" in r}, "community": community_files(table), "platforms": platforms}


def some(names, limit=30):
    return [f"- {ci.md(name)}" for name in names[:limit]] + [f"- ……一共 {len(names)} 个，只列了前 {limit} 个"] * (len(names) > limit)


def compare_link(before, after):
    return f"https://github.com/{REPO}/compare/{before}...{after}"


def issue_lines(entries, state=lambda _: ""):
    kinds = {"close": "随这一版关", "comment": "补评论", "keep": "评论，不关", "hold": "留着，不关"}
    lines = [f"- #{e['issue']}（{kinds[e['kind']]}{state(e['issue'])}）：{ci.md('；'.join(filter(None, ('、'.join(e['prs']), e['note']))))}" for e in entries]
    return lines or ["- 没有"]


def window_before(gh, tag):
    return json.loads(gh.file_bytes(REPO, LOCK, gh.ref_commit(REPO, f"tags/{tag}")))["release_version"]


def engine_before(gh, tag):
    return release.next_engine_rows(gh.file_bytes(REPO, BASE, gh.ref_commit(REPO, f"tags/{tag}")).decode("utf-8"))[0][1]


def built_again(engine, window, version):
    """What was built for this version, from the versions before; None is what was not"""
    return "，".join(f"{name}从 {before} 换到 {version}" for name, before in (("引擎", engine), ("窗口", window)) if before)


def own_notes(entry):
    """Whether the notes say something about ModAVD itself, not only about its components"""
    return bool(release.render_release_changes(entry)[0].strip())


def is_public(gh, version):
    published = gh.release_by_tag(REPO, f"v{version}")
    return bool(published and not published["draft"])


def show_command(args, gh, _):
    version, tag, work = args.version, args.previous, Path(args.work)
    pull, void = merged_pull(gh, version)
    made, waits = None if pull else made_pull(gh, version), False
    settled = bool(made)   # the list of issues
    if not pull and not made:
        content = git(work / "ModAVD", "rev-parse", "HEAD").stdout.strip()
        head = check_fits(gh, args.repository, work / "ModAVD", version, content)
        settled = bool(head) and issues_settled(work / "ModAVD", version, head, base_of(work / "ModAVD", version))
    public = is_public(gh, version)
    where, rest = progress(gh, version, pull, void, public)
    if new_engine(version) and "建草稿" in rest:
        rest.insert(rest.index("建草稿"), "推引擎源码")
    lines = [f"## 要发的版本：{version}", ""]
    if where:
        lines += [f"**这一版做到一半：{where}。** 下面是它要发的内容。", ""]
    if pull or made:
        commit = pull["merge_commit_sha"] if pull else made[0]["head"]["sha"]
        notes, wanted, components, issues = records(gh, version, commit)
        plan = {"version": version, **({"commit": commit} if pull else tested_plan(*made))}
        changed = changed_components(previous_components(gh, tag), components)
        window = []
        if not public and to_test(gh, version, commit):
            if pull:
                plan.update(tested_plan(pull, package_run(pull)))
            number = plan["run"]
            changed_from = built_again(new_engine(version) and engine_before(gh, tag), new_window(gh, version, commit) and window_before(gh, tag), version)
            window = ["", f"**{changed_from}。** 回归结果：{plan['regression']}", "",
                      f"批准的是拼包运行 {number} 的这几个文件：", "", *(f"- `{name}`：`{digest}`" for name, (_, digest) in wanted.items())]
        lines += [f"{'发版提交' if pull else '发版 PR 的头'} `{commit}`，上一版 {tag}，[之间的改动]({compare_link(tag, commit)})。", *window, "", "### 组件", "", *([f"- {n}：{old or '（新）'} → {new}" for n, old, new in changed] or ["- 没换"]),
                  "", "### issue", "", *issue_lines(issues), "", "### 发布说明", "", notes.split("\n", 1)[1].replace("<!-- modavd:github-only -->\n", "").replace("<", "&lt;")]
        if args.dry_run:
            lines += ["", f"**试跑：发版 PR {'已经合了' if pull else '已经做好了'}，没有可验的。** 要接着发，去掉「试跑」再点一次。"]
    else:
        checkout, about = work / "ModAVD", release.load(work / "inputs.json")
        base = base_of(checkout, version)
        table = pins.component_resolution(SimpleNamespace(resolved_components=work / "components.resolved.json"), version)["components"]
        plan = {"version": version, **approved(content, base, table, platform_records(work))}
        entry = release.load(checkout / "tools/pubrel/config/changelog.json")[0]
        held = {repo: names for repo, names in release.load(checkout / "tools/pubrel/config/changelog-held.json").get(f"v{version}", {}).items()
                if not repo.startswith("_") and names}
        commits = [f"- `{sha}` {ci.md(subject)}（{ci.md(author)}）" for sha, subject, author in (
            zip(*[iter(git(checkout, "log", "-z", "--format=%h%x00%s%x00%an", f"{tag}..{base}").stdout.split("\0"))] * 3))]
        issues = [{key.lower(): value for key, value in e.items()} for e in release.load(work / "issues.planned.json")]
        waits = "window_before" in about or "engine_before" in about
        kept = [f"引擎沿用 `{about['engine'][:12]}`，"] * ("engine_before" not in about) + [f"窗口沿用 {about['window']} 的，"] * ("window_before" not in about)
        lines += [f"上一版 {tag}。{''.join(kept)}**{built_again(about.get('engine_before'), about.get('window_before'), version)}，要上机回归**。" if waits else
                  f"上一版 {tag}。引擎沿用 `{about['engine'][:12]}`，窗口沿用 {about['window']} 的，补丁不变，所以不上机回归。", "",
                  "### 组件", "", *([f"- {n}：{old or '（新）'} → {new}" for n, old, new in about["components"]] or ["- 没换"]),
                  *(f"- **{r['repo']} 用 {r['tag']}，最新的 {r['latest']} 放不进 full 包**：{ci.md(r['unusable'])}" if "unusable" in r else
                    f"- {r['repo']} 钉在 {r['tag']}，最新是 {r['latest']}" for r in table.values() if r.get("latest", r["tag"]) != r["tag"])]
        if (work / "components.pushed.json").is_file():
            newer = newer_components(table)
            lines += ["", f"组件{'和 issue 名单' if settled else ''}沿用上次推到 `{prep_of(version)}` 的。要换就关掉它的发版 PR、删掉这条分支，再点一次 Run workflow。",
                      *([f"- **{n} 已经有 {new}，这一版带的还是 {old}**" for n, old, new in newer])]
        for platform, record in plan["platforms"].items():
            stamped = release.release_records.platform_package(version, platform)["file"] not in record["files"]
            lines += [f"- 带 {platform} 的包，取自 {record['repo']} {record['tag']}{f'，登记时没写版本，拼包时盖上 {version}' if stamped else ''}：",
                      *(f"  - `{name}`：`{digest}`" for name, digest in record["files"].items())]
        lines += [
                  "", "社区界面的附件（只进 full 包，批准的就是这一份）：", "", *(f"- {repo}：`{digest}`" for repo, digest in plan["community"].items()),
                  "", f"### {line_of(version)} 从 {tag} 以来的提交", "", f"现在的头 `{base}`，[全部改动]({compare_link(tag, base)})。", "", *(commits or ["- 没有"]),
                  "", f"### 改了的随包文件：{len(about['files'])} 个", "", *(some(about["files"]) or ["- 没有"]),
                  "", "### 更新内容", "", *(["**引擎或窗口重编了，下面却没有本体的更新内容，只有组件的。** 用户看得见的改动要在 `changelog.d/` 有说明：漏了就先别批准，"
                                            f"补进 {line_of(version)}（还没有这条分支就补进 main）再点一次。", ""] if waits and not own_notes(entry) else []),
                  *(re.sub(r"^#+ ", "#### ", "\n".join(map(ci.md, part.strip().split("\n"))), flags=re.M) + "\n" for english in (False, True)
                                       for part in release.render_release_changes(entry, english) if part.strip()),
                  "", "### 扣下、不公布的说明", "", *([f"- {repo}：{ci.md('、'.join(names))}" for repo, names in held.items()] or ["- 没有"]),
                  "", "### issue", "", *issue_lines(issues), "",
                  "只和别的平台有关的组件说明、没写进说明的手动操作，工作流看不出来：上面读一遍，不对就先别批准。"]
    if not args.dry_run:
        tools = os.environ.get("GITHUB_SHA", "")
        if waits:
            rest = [*rest[:rest.index("等 CI、合并")], "等 CI", "停下，等回归"]
        lines += ["", "### 批准以后", "", "依次：" + " → ".join(rest) + "。",
                  *(["", "这次批准只做到发版 PR，不合并、不发布。回归过了，在发版 PR 里写上结果，用同一个版本号再点一次、再批准一次，才接着发。"] if waits else []),
                  "", f"批准也等于放行这次运行的发版代码：main 的 `{tools}`，[和 {tag} 比改了什么]({compare_link(tag, tools)})。",
                  "", "组件、发版分支或更新内容在批准前又变了，会停下，要重新点一次。"
                  + ("" if pull or settled else "issue 名单在开发版 PR 时再定一次，可能和上面的不同。")]
    summary("\n".join(lines) + "\n")
    print(json.dumps(plan, ensure_ascii=False))
    with open(args.output, "a", encoding="utf-8", newline="\n") as stream:
        stream.write(f"plan={json.dumps(plan)}\n")


def approval(args, plan):
    """Only this job's tested and merge steps share the runner's temporary work folder."""
    return {"workflow": os.environ["GITHUB_RUN_ID"], "workflow_attempt": os.environ["GITHUB_RUN_ATTEMPT"],
            "version": args.version, **plan}


def tested_command(args, gh, _):
    """Instead of `agree` when the release PR is there already: it is the one that was approved, with the same package and the same
    result. Leaves a checkout of its head, which is what the later steps go by."""
    plan, made = json.loads(os.environ["PLAN"]), made_pull(gh, args.version)
    if "head" not in plan or "commit" in plan or not made:
        raise ValueError(f"批准的时候发版 PR {'等着合' if 'head' in plan else '还没做好'}，现在{'做好了' if made else '不是了'}。看一眼它。{AGAIN}，看过新的内容再批准")
    if plan.get("version") != args.version:
        raise ValueError(f"批准的版本不是 {args.version}。{AGAIN}")
    now = tested_plan(*made)
    if wrong := [f"{text}从 {plan[key]} 变成 {now[key]}" for key, text in (("head", "头"), ("run", "拼包的运行"), ("attempt", "运行的次数"), ("regression", "回归结果"))
                 if plan[key] != now[key]]:
        raise ValueError(f"发版 PR 和批准时看到的不一样了：{'；'.join(wrong)}。{AGAIN}，看过新的内容再批准")
    git(args.repository, "fetch", "-q", "upstream", now["head"])
    git(args.repository, "worktree", "add", "-q", "--detach", str(Path(args.checkout).absolute()), now["head"])
    with (Path(args.checkout).parent / "tested.json").open("x", encoding="utf-8") as receipt:
        json.dump(approval(args, now), receipt)
    with open(args.output, "a", encoding="utf-8", newline="\n") as stream:
        stream.write(f"run={now['run']}\nattempt={now['attempt']}\n")
    print(f"和批准时看到的一样：{now['head']}，回归结果 {now['regression']}")


def agree_command(args, gh, _):
    """The approval was for what `show` showed. Everything was made again since, so compare."""
    plan = json.loads(os.environ["PLAN"])
    if "head" in plan and "commit" not in plan and not args.commit:
        raise ValueError(f"批准的时候发版 PR 等着合，现在要重新做。看一眼它。{AGAIN}")
    if args.commit or "commit" in plan:
        if args.commit != plan.get("commit"):
            raise ValueError(f"批准的时候发版 PR {'合在 ' + plan['commit'] if 'commit' in plan else '还没合'}，现在{'合在 ' + args.commit if args.commit else '要重新做'}。看一眼它。{AGAIN}")
        if not is_public(gh, args.version) and to_test(gh, args.version, args.commit):
            pull, _ = merged_pull(gh, args.version)
            if not pull or plan != {"version": args.version, "commit": pull["merge_commit_sha"], **tested_plan(pull, package_run(pull))}:
                raise ValueError(f"已合并的发版 PR、拼包运行或回归结果和批准时不同。{AGAIN}，看过新的内容再批准")
        return
    checkout = Path(args.work) / "ModAVD"
    table = pins.component_resolution(SimpleNamespace(resolved_components=Path(args.work) / "components.resolved.json"), args.version)["components"]
    now = approved(git(checkout, "rev-parse", "HEAD").stdout.strip(), base_of(checkout, args.version), table, platform_records(Path(args.work)))
    if all(plan[key] == value for key, value in now.items()):
        print(f"和批准时看到的一样：{now['content']}")
        return

    def changed(key):
        return [(repo, plan[key].get(repo), now[key].get(repo)) for repo in sorted(plan[key].keys() | now[key].keys()) if plan[key].get(repo) != now[key].get(repo)]
    why = [f"{repo} 从 {old} 变成 {new}" for repo, old, new in changed("components")]
    why += [f"{repo} 用的是 {now['components'].get(repo)}，它的最新版从 {old or '（没记）'} 变成 {new or '（没记）'}" for repo, old, new in changed("latest")]
    why += [f"{repo} 的附件被换过：{old} 变成 {new}" for repo, old, new in changed("community") if plan["components"].get(repo) == now["components"].get(repo)]
    why += [f"{platform} 的包{'这次不带了' if new is None else '现在要带' if old is None else '换了登记'}" for platform, old, new in changed("platforms")]
    why += [f"{line_of(args.version)} 从 {plan['base'][:12]} 前进到 {now['base'][:12]}"] * (now["base"] != plan["base"])
    raise ValueError(f"和批准时看到的不一样了：{'；'.join(why) or '更新内容或扣下的说明变了'}。还什么都没推。{AGAIN}，看过新的内容再批准")


# ---------------------------------------------------------------- push

def push_command(args, gh, write):
    branch, checkout = prep_of(args.version), args.checkout
    commit = git(checkout, "rev-parse", "HEAD").stdout.strip()
    if not gh.ref_commit(REPO, f"heads/{line_of(args.version)}"):
        # The first version of a line. `agree` has just compared this commit with what was approved.
        base = base_of(checkout, args.version)
        write.send("POST", f"repos/{REPO}/git/refs", {"ref": f"refs/heads/{line_of(args.version)}", "sha": base})
        if (made := gh.ref_commit(REPO, f"heads/{line_of(args.version)}")) != base:
            raise ValueError(f"刚建的 {line_of(args.version)} 在 {made or '（没有）'} 上，不是 {base}：有人动过它，看一眼。{AGAIN}")
        print(f"建了 {line_of(args.version)}，从 main 的 {base} 开始")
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
    made = gh.send("POST", f"{ACTIONS}/workflows/{workflow}/dispatches", {"ref": "main", "inputs": values, "return_run_details": True}) or {}
    if number := made.get("workflow_run_id"):
        print(f"触发了 {made.get('html_url') or number}")
        return number
    run = wait(lambda: next((r for r in runs_of(gh, workflow, "workflow_dispatch")
                             if r["id"] > before and r["display_title"] == title and r["head_branch"] == "main"), None), 10, f"{workflow} ", pause=5)
    print(f"触发了 {run['html_url']}")
    return run["id"]


def wait_run(gh, number, minutes, what):
    def done():
        try:
            run = gh.get(f"{ACTIONS}/runs/{int(number)}")
        except ci.NotFound:   # GitHub gives out the number of a new run a few seconds before it can be read
            return None
        return run if run["status"] == "completed" else None
    run = wait(done, minutes, what)
    if run["conclusion"] != "success":
        raise ValueError(f"{what}没成功（{run['conclusion']}）：{run['html_url']}")
    return run


def same_tools(repo, commit):
    """Whether the run at `commit` had these tools. release-chain.ps1 asks the same when it takes the package in. The run is on what main
    was when it started, which may be later than what is checked out here."""
    return (git(repo, "merge-base", "--is-ancestor", commit, "refs/remotes/upstream/main", check=False).returncode == 0
            and git(repo, "diff", "--quiet", commit, "HEAD", "--", *TOOLS, check=False).returncode == 0)


def packaged(gh, repo, version, content):
    """The first good run for this commit, else one that is still going. Always the first one: each run makes ZIPs with other
    hashes, and the records of one of them may be committed already."""
    git(repo, "fetch", "-q", "upstream", "+refs/heads/main:refs/remotes/upstream/main")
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
        stream.write(f"run={number}\nattempt={run['run_attempt']}\n")


# ---------------------------------------------------------------- pull requests

def open_pull(gh, head, base):
    found = gh.pages(f"repos/{REPO}/pulls?state=open&head={OWNER}:{head}&base={base}")
    if len(found) > 1:
        raise ValueError(f"{head} 到 {base} 开着 {len(found)} 个 PR，要人看一下")
    return found[0] if found else None


def wait_checks(gh, number, head, minutes=60):
    def passed():
        pull = gh.pull(REPO, number)
        if pull["state"] == "open" and pull["base"]["ref"] == "main" and pull["head"]["sha"] != head:
            raise ValueError(f"等 CI 的时候 {pull['head']['ref']} 又进了提交。{AGAIN}，会带上它")
        if pull["state"] != "open" or pull["head"]["sha"] != head:
            raise ValueError(f"PR #{number} 变了：现在是 {pull['state']}，头 {pull['head']['sha']}，应该是 {head}。有人动过它，看一眼。{AGAIN}")
        if pull["mergeable"] is False:   # GitHub runs nothing for it then
            raise ValueError(conflict(pull))
        finished, bad = ci_state(gh, pull)
        if bad:
            raise ValueError(f"PR #{number} 的 CI 没过：{'、'.join(bad)}。是偶发的就在那次运行里点 Re-run failed jobs，不要自己合并。{AGAIN}")
        return finished
    wait(passed, minutes, f"PR #{number} 的 CI ")


def conflict(pull):
    base, head = pull["base"]["ref"], pull["head"]["ref"]
    if base != "main":
        return f"PR #{pull['number']} 和 {base} 有冲突：关掉它、删掉 {head}。{AGAIN}，会重新做"
    return (f"PR #{pull['number']} 和 main 有冲突。不要在它的网页上解决，那会把 main 混进 {head}。从 main 开一条新分支，把 {head} 合进去、解决冲突，"
            f"开 PR 到 main，由管理员用合并提交合（不是 squash，不走合并队列）。{AGAIN}")


def merge_pull(read, write, number, head, last_look=lambda: None, *, require_open=False):
    """Merge with a merge commit, only at `head`. Returns the commit."""
    def known():
        pull = read.pull(REPO, number)
        return pull if pull["merged_at"] or pull["mergeable"] is not None else None
    pull = wait(known, 5, f"PR #{number} 能不能合", pause=5)
    if require_open and pull["merged_at"]:
        raise ValueError(f"等的时候发版 PR #{number} 已经合了。{AGAIN}，核对合并后的内容和回归结果再批准")
    if not pull["merged_at"]:
        if pull["mergeable"] is False:
            raise ValueError(conflict(pull))
        last_look()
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
    on_top(gh, version, head)
    return pull


def on_top(gh, version, head):
    if not contains(gh, gh.ref_commit(REPO, f"heads/{line_of(version)}"), head):
        raise ValueError(f"{line_of(version)} 在做这一版的时候进了提交：关掉发版 PR、删掉 {prep_of(version)}。{AGAIN}，会重新做")


def check_window_package(version, run, listed, wanted, assembled):
    """Compare the packaging run's own records with the approved commit, independently of both lines in the PR. `assembled`: the files
    that are from this run."""
    artifact = package.check_run(run, listed, package.records_name(version))
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "records.zip"
        package.download(artifact, path)
        try:
            with package.artifact_files(path) as files:
                with files[draft.SUMS]() as stream:
                    sums = release.parse_sums(stream.read().decode("utf-8"), draft.SUMS)
                for name in (name for name in files if name.startswith("platforms/")):
                    with files[name]() as stream:
                        sums |= {made: entry["sha256"] for made, entry in json.loads(stream.read())["files"].items()}
        except zipfile.BadZipFile as exc:
            raise ValueError(f"读不了拼包运行 {run['id']} 的记录：{exc}") from None
    for name in assembled:
        if sums.get(name) != wanted[name][1]:
            raise ValueError(f"拼包运行 {run['id']} 的 {name} 和发版 PR 里的 SHA-256 不同。核对 Package-Run 和 Regression，改回原来的运行。{AGAIN}")


def assembled_files(gh, version, commit):
    """The files of this release that the packaging run made: those for Windows, and the packages that it gave their version"""
    assets = json.loads(gh.file_bytes(REPO, f"release/{version}.assets.json", commit))
    made = draft.from_run(release.release_records.recorded_packages(version, assets), assets)
    return release.release_records.release_files(version, made)


def check_platforms(gh, version, wanted, assembled):
    """The draft will take only the other platforms in this release, using the then-current registration on main. What is `assembled`
    does not come from there any more: a package for the next release may be registered already."""
    records = release.release_records
    raw = None
    for platform in records.EXTENSIONS:
        if platform == records.WINDOWS:
            continue
        item = records.platform_package(version, platform)
        if item["file"] not in wanted or item["file"] in assembled:
            continue
        if raw is None:
            raw = gh.file_bytes(REPO, "tools/pubrel/config/package-inputs.json", "main")
            if raw is None:
                raise ValueError("main 上没有 tools/pubrel/config/package-inputs.json")
        try:
            _, parts = inputs.load_pins(raw.decode("utf-8"), version, platform)
        except inputs.PlatformVersionMismatch:
            raise ValueError(f"main 上 package-inputs.json 登记的 {platform} 版本和发版 PR 的 {version} 不同。核对并恢复原登记。{AGAIN}") from None
        files = parts.get("package", {}).get("files", {})
        for name in records.release_files(version, [item]):
            if files.get(name) != wanted[name][1]:
                raise ValueError(f"main 上 package-inputs.json 登记的 {name} 和发版 PR 里的 SHA-256 不同。核对并恢复原登记。{AGAIN}")


def check_before_merge(gh, version, pull, number, attempt, tested=True):
    """Check the release inputs and return a tested window's files, and those of its packaging run, for the last check against main."""
    head = pull["head"]["sha"]
    _, wanted, components, _ = records(gh, version, head)
    check_components(gh, components)
    check_workflows(gh, head)
    if package_run(pull) != str(number):
        raise ValueError(f"发版 PR #{pull['number']} 写的 Package-Run 是 {package_run(pull)}，这次认领的是 {number}：有人改过正文")
    run = gh.get(f"{ACTIONS}/runs/{int(number)}")
    if str(run["run_attempt"]) != str(attempt):
        raise ValueError(f"有人在拼包的运行 {number} 上点了 Re-run，现在是第 {run['run_attempt']} 次。关掉发版 PR #{pull['number']}、删掉 {prep_of(version)}。{AGAIN}，会重新做")
    listed = gh.get(f"{ACTIONS}/runs/{int(number)}/artifacts?per_page=100")["artifacts"]
    assembled = assembled_files(gh, version, head)
    for name in assembled:
        package.check_run(run, listed, Path(name).stem)
    if tested and to_test(gh, version, head):
        tested_plan(pull, number, attempt)
        check_window_package(version, run, listed, wanted, assembled)
        return wanted, assembled


def checks_command(args, gh, _):
    head = git(args.checkout, "rev-parse", "HEAD").stdout.strip()
    pull = checked_pull(gh, args.version, head)
    summary(f"发版 PR：[#{pull['number']}]({pull['html_url']})\n")
    wait_checks(gh, pull["number"], head)
    print(f"PR #{pull['number']} 的 CI 全绿")


CHECKLIST = ("安卓 17 新建实例、开机、正常关机", "独立窗口：缩放、全屏、转屏、最小化再恢复，这一版窗口改动涉及的地方", "按键映射、宿主输入法", "登录后的游戏主流程",
             "从上一版用更新器升上来", "full 包另外解压，两款社区界面都能打开")


ENGINE_CHECKLIST = ("连着几次冷启动、正常关机、重启安卓，两台同时开", "画面、声音、录屏、联网，这一版引擎补丁涉及的地方",
                    "帧率、处理器和内存占用，和上一版在同一台电脑上比", "NVIDIA、AMD 显卡各一台，测不到的写明")


def hand_over_lines(gh, version, pull, number, attempt):
    """For the person who tests"""
    head = pull["head"]["sha"]
    _, wanted, _, _ = records(gh, version, head)
    standard, full, _ = release.release_records.release_files(version, release.release_records.release_packages(version))
    get = lambda name: f"gh run download {number} --repo {REPO} --name {Path(name).stem} --dir modavd-{version}"
    what = "和".join(["引擎"] * new_engine(version) + ["窗口"] * new_window(gh, version, head))
    return ["", f"### {version} 换了{what}，等回归", "", f"发版 PR [#{pull['number']}]({pull['html_url']})，头 `{head}`；包在[拼包运行 {number}]({ACTIONS_PAGE}/runs/{number})里，只留 30 天。",
            "", "1. 下载标准包，核对 SHA-256：", "", "```powershell", get(standard), f"(Get-FileHash modavd-{version}/{standard}).Hash", "```", "",
            f"   - `{standard}`：`{wanted[standard][1]}`", f"   - `{full}`：`{wanted[full][1]}`（下载时把名字换成 `{Path(full).stem}`）", "",
            "2. 上机回归这个包，至少核：", "", *(f"   - {item}" for item in CHECKLIST + ENGINE_CHECKLIST * new_engine(version)), "",
            "3. 过了，把结果写成发版 PR 里的一条评论，再把 PR 正文里 `Regression:` 那一行的 `pending` 换成这条评论的链接，后面的不动：", "",
            "```text", result_line(head, number, attempt), "```", "",
            f"4. 重新点 Run workflow，版本号填 {version}，再批准一次。用的就是这个包，不重新拼。", "",
            f"想先给别人试，可以拿这个包[发一个预览版](https://github.com/{REPO}/blob/main/RELEASING.md#预览版)，版本号填 {version}-beta.1。", "",
            f"没过：关掉发版 PR、删掉 `{prep_of(version)}`，换好{what}再从头发。PR 不要自己合。"]


def hand_over_command(args, gh, _):
    pull = checked_pull(gh, args.version, git(args.checkout, "rev-parse", "HEAD").stdout.strip())
    check_before_merge(gh, args.version, pull, args.run, args.attempt, tested=False)
    summary("\n".join(hand_over_lines(gh, args.version, pull, args.run, args.attempt)) + "\n")
    print(f"发版 PR #{pull['number']} 做好了，等回归")


def merge_command(args, gh, write):
    head = git(args.checkout, "rev-parse", "HEAD").stdout.strip()
    pull = checked_pull(gh, args.version, head)
    window_files = check_before_merge(gh, args.version, pull, args.run, args.attempt)

    def last_look():
        if not window_files:
            return on_top(gh, args.version, head)
        # The PR body and the registrations on main can still change while waiting for GitHub to decide mergeability.
        check_platforms(gh, args.version, *window_files)
        run = gh.get(f"{ACTIONS}/runs/{int(args.run)}")
        latest = checked_pull(gh, args.version, head)
        now = tested_plan(latest, args.run, str(run["run_attempt"]))
        receipt = Path(args.checkout).parent / "tested.json"
        if (latest["number"] != pull["number"] or package_run(latest) != str(args.run)
                or not receipt.is_file() or release.load(receipt) != approval(args, now)):
            raise ValueError(f"找不到本次运行的批准记录，或发版 PR 的头、拼包运行、回归结果和批准时不同。{AGAIN}，看过新的内容再批准")

    commit = merge_pull(gh, write, pull["number"], head, last_look, require_open=bool(window_files))
    if gh.commit_tree(REPO, commit) != gh.commit_tree(REPO, head):
        raise ValueError(f"合并的那一刻 {line_of(args.version)} 进了别的提交，这次合并不算。{AGAIN}，会按现在的内容重新做")
    print(f"PR #{pull['number']} 合进了 {line_of(args.version)}：{commit}")
    with open(args.output, "a", encoding="utf-8", newline="\n") as stream:
        stream.write(f"commit={commit}\n")


# ---------------------------------------------------------------- sources of the engine

def sources_command(args, gh, _):
    """After the merge, because until then the engine may still be replaced; before the draft, because the notes name these places."""
    if not new_engine(args.version):
        raise ValueError(f"{args.version} 没有重编引擎，不推引擎源码")
    git(args.repository, "fetch", "-q", "upstream", args.commit)
    made = sources.replay(args.repository, args.commit, args.previous, args.version, args.work)
    sources.push(made, args.work, os.environ["RELEASE_TOKEN"])
    summary("引擎源码：\n\n" + "\n".join(f"- {m['Repo']}：`{m['Branch']}`、`{m['Tag']}`，`{m['Head'][:12]}`" for m in made) + "\n")


# ---------------------------------------------------------------- draft, publish

def draft_command(args, gh, write):
    version = args.version
    if made := releases_of(write, version):
        print(f"v{version} 已经有 {'草稿' if made[0]['draft'] else '公开的 Release'}，下一步核对它")
        return
    (pull, _), title = merged_pull(gh, version), f"Release draft v{version}"
    if not pull or pull["merge_commit_sha"] != args.commit:
        raise ValueError(f"{args.commit} 不是这一版发版 PR 的合并提交了。{AGAIN}")
    # One that an earlier run started may still be at it.
    number = next((r["id"] for r in runs_of(gh, "release-draft.yml", "workflow_dispatch")
                   if r["display_title"] == title and r["head_branch"] == "main" and r["status"] != "completed"), None)
    number = number or dispatch(gh, "release-draft.yml", title, {"version": version, "commit": args.commit, "run": package_run(pull)})
    try:
        wait_run(gh, number, 70, "建草稿")
    except ValueError as exc:
        first = f"先找管理员删掉 v{version} 这个还没公开的 tag，再" if gh.ref_commit(REPO, f"tags/v{version}") else ""
        raise ValueError(f"{exc}\n留下了建了一半的草稿就把它删掉。Linux 或 macOS 包和源码的哈希对不上，先核对 main 的 package-inputs.json，恢复原登记后重试，不要删拼包运行。"
                         f"只有确认 Windows 的包或源码、或者拼包时才盖上版本的包在原运行里找不到了，才{first}把拼包的运行 {package_run(pull)} 整个删掉："
                         f"会重新拼、再开一个发版 PR。{AGAIN}") from None


def records(gh, version, commit):
    """What the release has to be, from the release branch: notes, {file: (bytes, sha256)}, components, issues."""
    def read(suffix):
        raw = gh.file_bytes(REPO, f"release/{version}.{suffix}", commit)
        if raw is None:
            raise ValueError(f"{commit[:12]} 上没有 release/{version}.{suffix}")
        return raw.decode("utf-8")
    notes = read("md")
    if "<!-- modavd:github-only -->" not in notes:
        raise ValueError(f"release/{version}.md 没有 <!-- modavd:github-only --> 分隔行")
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


def check_workflows(gh, commit):
    for name in FOLLOW:
        if gh.file_bytes(REPO, f".github/workflows/{name}", commit) is None:
            raise ValueError(f"{commit[:12]} 上没有 {name}：发布时不会触发它。先把它放进发版分支")


def publish_command(args, gh, write):
    version, commit = args.version, args.commit
    tag = f"v{version}"
    notes, wanted, components, _ = records(gh, version, commit)
    made = releases_of(write, version)
    if len(made) != 1:
        raise ValueError(f"{tag} 有 {len(made)} 个 Release（含草稿），应该正好一个。{AGAIN}")
    made, there = made[0], gh.ref_commit(REPO, f"tags/{tag}")
    if there not in ("", commit):
        raise ValueError(f"{tag} 已经在 {there} 上，不是发版提交 {commit}")
    if made["draft"] is False:
        if not there:
            raise ValueError(f"{tag} 公开了却没有 tag")
        check_public(gh, args, made, notes, wanted)
        return
    draft.check_draft(made, version, notes, wanted)
    check_components(gh, components)
    check_workflows(gh, commit)
    if not contains(gh, commit, line_of(version)):
        raise ValueError(f"发版提交 {commit} 不在 {line_of(version)} 上")
    if not there:
        created = write.send("POST", f"repos/{REPO}/git/refs", {"ref": f"refs/tags/{tag}", "sha": commit})
        if created["object"]["sha"] != commit:
            raise ValueError(f"建完 {tag}，它在 {created['object']['sha']} 上，不是 {commit}")
    # Everybody with write access can change a draft. Nothing comes between the last look and publishing.
    path = f"repos/{REPO}/releases/{int(made['id'])}"
    draft.check_draft(wait(lambda: write.get(path), 5, "重新取草稿", pause=5), version, notes, wanted)
    write.send("PATCH", path, {"tag_name": tag, "name": f"ModAVD {version}", "body": notes, "draft": False, "prerelease": False})
    check_public(gh, args, wait(lambda: gh.release_by_tag(REPO, tag), 5, f"{tag} 的公开", pause=5), notes, wanted)


def check_public(gh, args, made, notes, wanted):
    """What users get now. The files and the tag have to be right; somebody may have changed the text since, which is said and left alone."""
    tag, commit = f"v{args.version}", args.commit
    if (at := gh.ref_commit(REPO, f"tags/{tag}")) != commit:
        raise ValueError(f"{tag} 已经公开，tag 却在 {at} 上，不是发版提交 {commit}：马上到网页上看")
    with open(args.output, "a", encoding="utf-8", newline="\n") as stream:
        stream.write("public=true\n")   # so that it is merged back whatever else is wrong
    wrong = draft.differences(made, args.version, notes, wanted)
    if "files" in wrong:
        raise ValueError(f"**公开的附件和发版记录不一样，有人在公开前后换过。** 先到 {ACTIONS_PAGE} 取消 mirrorchyan_release 和 mirrorchyan_release_note 这两次运行，"
                         f"别让它们传到 Mirror 酱，再找管理员看 {made['html_url']}。这个版本号不能再用，修好以后发下一版")
    print(f"{made['html_url']} 公开了，{len(wanted)} 个附件和发版记录一致")
    remarks = []
    if edited := [text for part, text in (("name", "标题"), ("notes", "说明")) if part in wrong]:
        remarks.append(f"公开的 Release 的{'、'.join(edited)}和发版记录不一样，有人改过。不影响发布，没有动它")
    if "prerelease" in wrong:
        remarks.append(f"公开的 Release 被标成了「预发布」，这样不算最新版，旧的管理器查不到更新：到 {made['html_url']} 编辑，取消勾选 Set as a pre-release")
    for text in remarks:
        print(text)
        summary(f"注意：{text}\n")


# ---------------------------------------------------------------- after publishing

def started(gh, tag, names):
    """Wait for the workflows that publishing `tag` started. Returns what went wrong."""
    problems = []

    def last_run(name):
        run = max((r for r in runs_of(gh, name, "release") if r["head_branch"] == tag), key=lambda r: r["id"], default=None)
        return run if run and run["status"] == "completed" else None

    for name in names:
        try:
            run = wait(lambda: last_run(name), 45, f"{name} ")
            if run["conclusion"] == "success":
                print(f"{name} 成功：{run['html_url']}")
            else:
                problems.append(f"{name} 没成功（{run['conclusion']}）：{run['html_url']}，在那里点 Re-run failed jobs")
        except ValueError as exc:
            problems.append(str(exc))
    return problems


def follow_command(args, gh, _):
    if problems := started(gh, f"v{args.version}", FOLLOW):
        raise ValueError("版本已经公开，发布以后的事没做完：" + "；".join(problems))


def merge_back_command(args, gh, write):
    branch = line_of(args.version)
    if contains(gh, args.commit, "main"):
        print(f"{branch} 已经并回 main")
        return
    if not gh.release_by_tag(REPO, f"v{args.version}") or gh.ref_commit(REPO, f"tags/v{args.version}") != args.commit:
        raise ValueError(f"v{args.version} 还没公开，或者 tag 不在 {args.commit} 上，不并回 main")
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


FROZEN = ("组件在推了 release-prep/<版本> 以后就定了，issue 名单在开了发版 PR 以后定。要换组件：发版 PR 还没合的，关掉它、删掉那条分支，再点一次；"
          "已经合了、还没建 tag 的，把拼包的那次运行整个删掉，再点一次；已经建了草稿的，先把草稿也删掉。")
NEXT = {
    "identity": "拿不到发布用的应用的令牌：环境 release 里的 RELEASE_APP_ID、RELEASE_APP_PRIVATE_KEY 不对，或者应用没装在主仓。找仓库管理员。",
    "engine-identity": "拿不到引擎源码仓库的令牌：应用没装在 ModAVDGoldfish、ModAVDQemu、ModAVDGfxstream、ModAVDLibslirp 上，或者没有 Contents、Workflows 的写权限。找仓库管理员。",
    "start": "看上面的报错。版本号不对就改对再点。",
    "prepare": "看这一步日志里「停在」那一行。要改说明文件、登记表或钉住的组件，先合进 main 或发版分支；release-prep/<版本> 已经推过的，还要删掉那条分支。" + FROZEN,
    "show": "看上面的报错。",
    "rehearse": "看这一步日志的最后几行。",
    "agree": "什么都还没推。",
    "tested": "发版 PR 还没合。",
    "push": "看 release-prep/<版本> 上是谁的提交。",
    "package": "看那次拼包运行的日志。不要在它上面点 Re-run：重拼出来的 ZIP 哈希不一样。" + FROZEN,
    "pull-request": "看这一步日志里「停在」那一行。",
    "checks": "CI 没过就看是哪一项，偶发的在那次运行里点 Re-run failed jobs。绿了也不要自己合并，回来点这个工作流。为它改过发版分支或 main 上的发版工具的，先关掉发版 PR、删掉 release-prep/<版本>。",
    "hand-over": "看上面的报错。发版 PR 还没合。",
    "merge": "先看发版 PR 合了没有。没合的，照上面的报错做，或者关掉它、删掉 release-prep/<版本> 重来；已经合了的，直接再点一次。",
    "sources": "发版 PR 已经合了。应用推不了引擎的源码仓库，就找管理员把它装上去；说接不上、对不上的，核对 patches/ 和上一版的源码 tag。",
    "draft": "看建草稿那次运行的日志；留下了建了一半的草稿就删掉。",
    "publish": "先看 Release 页面是不是已经公开。公开了的附件不要改、Release 不要删。没公开的，草稿有问题就删掉草稿；tag 建了却没公开时，尽快接着点完：这时有 Write 的人能把草稿公开。",
    "follow": "版本已经公开了。到报错里写的那次运行点 Re-run failed jobs，它成功以后再点一次这个工作流确认。",
    "merge-back": "版本已经公开了，只差并回 main，不并回就发不了下一版。照上面的报错做。",
}


def released_lines(args, gh):
    notes, wanted, components, issues = records(gh, args.version, args.commit)
    made = gh.release_by_tag(REPO, f"v{args.version}")
    changed = changed_components(previous_components(gh, args.previous), components)
    if not made:
        title = f"还没公开：ModAVD {args.version}"
    elif "files" in draft.differences(made, args.version, notes, wanted):
        title = f"ModAVD {args.version} 公开的附件和发版记录不一样，先别当它发好了"
    else:
        title = f"发布了 ModAVD {args.version}"
    return ["", f"### {title}", "", *([made["html_url"], ""] if made else []), *(f"- `{name}`" for name in wanted), "", "组件：", "",
            *([f"- {repo}：{old or '（新）'} → {new}" for repo, old, new in changed] or ["- 没换"]), "", "issue：", "",
            *issue_lines(issues, lambda n: "，现在" + ("已关" if gh.issue(REPO, n)["state"] == "closed" else "开着"))]


def report_command(args, gh, _):
    steps = [s.split("=", 1) for s in args.steps]
    steps = [(name, result) for name, result in steps if name not in ("tested", "hand-over", "engine-identity", "sources") or result != "skipped"]   # only with a new engine or window
    if ("hand-over", "success") in steps:
        steps = [(name, result) for name, result in steps if result != "skipped"]   # the rest is for the next run
    failed = [name for name, result in steps if result in ("failure", "cancelled")]   # after publishing one does not stop the other
    marks = {"success": "做了", "failure": "**停在这里**", "cancelled": "**停在这里**"}
    lines = ["", "| 步骤 | 结果 |", "| --- | --- |"] + [f"| {name} | {marks.get(result, '没做')} |" for name, result in steps]
    if args.job != "success":
        again = "改好以后再点一次 Run workflow，**仍然勾「试跑」**：不勾就是真发。" if args.dry_run else (
            "处理完以后用同一个版本号再点一次 Run workflow，再批准一次：做过的会核对后跳过，从停下的地方接着做。不要点这次运行的 Re-run，那会用旧的工具。")
        lines += ["", "### 怎么接着做", "", *([NEXT[name] for name in failed] or ["看上面标红的那一步的日志。"]), "", again]
    if args.dry_run:
        lines += ["", "这次是试跑，什么都没推、没发。没有验到的：取应用的令牌、推分支、触发另外两个工作流、合并、建 tag、公开、并回 main。"]
    elif args.commit and args.version:
        try:
            lines += released_lines(args, gh)
        except (ValueError, KeyError, OSError, RuntimeError, http.client.HTTPException, ci.NotFound) as exc:
            lines += ["", f"读不出 {args.version} 的发版记录：{exc}"]
    summary(numbered("\n".join(lines), args.version) + "\n")


def numbered(text, version):
    """Which version `the same version` is"""
    return text.replace("同一个版本号", f"同一个版本号（{version}）") if version else text


def summary(text):
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8", newline="\n") as stream:
            stream.write(text + "\n")


def main(argv=None, connect=GitHub):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    commands = {
        "start": (start_command, "version repository history output"),
        "inputs": (inputs_command, "version repository base previous history engine-manifest window-manifest components platforms output"),
        "show": (show_command, "version previous repository work output"),
        "agree": (agree_command, "version commit work"),
        "tested": (tested_command, "version repository checkout output"),
        "push": (push_command, "version checkout output"),
        "package": (package_command, "version repository content output"),
        "checks": (checks_command, "version checkout"),
        "hand-over": (hand_over_command, "version checkout run attempt"),
        "merge": (merge_command, "version checkout run attempt output"),
        "sources": (sources_command, "version previous commit repository work"),
        "draft": (draft_command, "version commit"),
        "publish": (publish_command, "version commit output"),
        "follow": (follow_command, "version"),
        "merge-back": (merge_back_command, "version commit"),
        "report": (report_command, "version previous commit"),
    }
    writing = ("push", "merge", "draft", "publish", "merge-back")
    for name, (action, options) in commands.items():
        p = sub.add_parser(name)
        p.set_defaults(action=action)
        for option in options.split():
            p.add_argument("--" + option, required=True)
        if name in ("show", "report"):
            p.add_argument("--dry-run", action="store_true")
        if name == "report":
            p.add_argument("--job", required=True, help="status of the job so far")
            p.add_argument("steps", nargs="*", help="<step>=<outcome>")
    args = parser.parse_args(argv)
    try:
        if args.command not in ("start", "report") and not ci.VERSION_RE.fullmatch(args.version):
            raise ValueError(f"版本号要写成 X.Y.Z：{args.version!r}")
        if getattr(args, "commit", "") and not ci.SHA_RE.fullmatch(args.commit):
            raise ValueError(f"不是完整的提交号：{args.commit!r}")
        args.action(args, connect(os.environ.get("GH_TOKEN")), connect(os.environ.get("RELEASE_TOKEN")) if args.command in writing else None)
    except (ValueError, KeyError, TypeError, IndexError, OSError, RuntimeError, http.client.HTTPException, ci.NotFound, subprocess.CalledProcessError) as exc:
        text = f"{type(exc).__name__}: {exc}" if not isinstance(exc, (ValueError, RuntimeError)) else str(exc)
        text = numbered(text, args.version)
        print(f"停在 {args.command}：{text}", file=sys.stderr)
        summary(f"**停在 {args.command}**：{text}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
