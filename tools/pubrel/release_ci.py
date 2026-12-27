"""Release steps that run on GitHub Actions (ModAVD/ModAVD#134). Standard library only.

  verify-release  .github/workflows/verify-release.yml: the (draft) release's downloaded assets against
                  release/<version>.SHA256SUMS.txt on the release commit (which packages there have to be:
                  release/<version>.assets.json), the release notes against release/<version>.md,
                  the release commit on release/<X>.<Y>, and the release PR's merge commit having the same tree as the
                  head its body names on the Reviewed-Head line.
  close-issues    .github/workflows/close-released-issues.yml: after a release is published, go through
                  the issues.json attachment or release/<version>.issues.json on the tagged commit; for every issue whose fixing PRs are in this
                  release, close it (or comment), link the release, remove 0-pending-release. Issues that do not check
                  out are skipped and listed. Running it again does nothing more than what is still missing.
  issues-json     write release/<version>.issues.json (tools/pubrel/release-pr.ps1 calls it from the publish plan).
  reviewed-head   put the Reviewed-Head line into a release PR body file (tools/pubrel/release-pr.ps1).

The GitHub calls go through Api (REST, token from GH_TOKEN); the tests give the functions a fake with the same methods.
The checks of close-issues are the ones the maintainer's local publish script made in its step 7.
"""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import subprocess
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import component_pins as pins
from release_records import REQUIRED, archive_name, has_windows, read_archive, recorded_packages, release_files

OWNER = "ModAVD"
VERSION_RE = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
SHA_RE = re.compile(r"[0-9a-f]{40}")
# a fixing PR: "<repository>#<number>", or "<repository>@<commit>" when the commit itself is to be checked
PR_RE = re.compile(r"(ModAVD[A-Za-z0-9-]*)(?:#([1-9][0-9]*)|@([0-9a-f]{7,40}))")
# hold: the fix is not in this release yet (an incoming/ topic kept for the next rebuild): no comment, the issue keeps
# 0-pending-release so the next release checks it again. keep is for a release that did ship part of it: comment, open,
# label removed.
KINDS = ("close", "comment", "keep", "hold")
PENDING = "0-pending-release"
# the release PR body names the head that was reviewed on a line of its own, exactly once
REVIEWED_PREFIX = "Reviewed-Head: "
REVIEWED_RE = re.compile(r"^Reviewed-Head:[ \t]*(\S*)[ \t]*$", re.M)
# tool repositories: their PRs are not shipped in the package, merged is enough
TOOL_REPOS = ("ModAVDE2E",)
# components released with the package (ModAVD#341): a fix is in when its merge commit is in the component's tag of
# this release, v<components[key]> (ModAVDManager: v<manager>). A component that keeps an older tag in this release
# leaves its fixes for a later one.
LEGACY_COMPONENT_REPOS = {"ModAVDExtras": "extras", "ModAVDHostIME": "ime", "ModAVDKernelSU": "kernelsu"}
COMPONENT_REPOS = {repo: name for name, repo in pins.REPOSITORIES.items()}
EXTERNAL_COMPONENT_REPOS = {pins.REPOSITORIES[name] for name in pins.EXTERNAL_COMPONENTS}
# a component version as its tag names it after the v: X.Y.Z, or an older ModAVDKernelSU tag (3.3.1-a14-6.1)
TAG_VERSION_RE = re.compile(r"[0-9][0-9A-Za-z.-]{0,63}")
ISSUE_KEYS = ("issue", "prs", "kind", "note")


class NotFound(Exception):
    pass


class Api:
    """The few REST calls the two workflows need."""

    def __init__(self, token, base="https://api.github.com"):
        if not token:
            raise ValueError("GH_TOKEN is not set")
        self.token = token
        self.base = base.rstrip("/")

    def _call(self, method, url, body=None, accept="application/vnd.github+json"):
        if not url.startswith(self.base + "/"):
            url = f"{self.base}/{url}"
        headers = {"Accept": accept, "X-GitHub-Api-Version": "2022-11-28",
                   "User-Agent": "modavd-release-ci"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        # Asset downloads redirect to storage. Only the API request needs the token.
        request.add_unredirected_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return response.read(), response.headers
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise NotFound(f"{method} {url}: 404") from None
            raise RuntimeError(f"{method} {url}: HTTP {e.code} {e.read()[:300]!r}") from None

    def get(self, path):
        return json.loads(self._call("GET", path)[0])

    def pages(self, path):
        url = f"{path}{'&' if '?' in path else '?'}per_page=100"
        out = []
        while url:
            raw, headers = self._call("GET", url)
            out.extend(json.loads(raw))
            found = re.search(r'<([^>]+)>;\s*rel="next"', headers.get("Link") or "")
            url = found.group(1) if found else None
            # never send the token anywhere but the API
            if url and not url.startswith(self.base + "/"):
                raise RuntimeError(f"pagination left the API: {url}")
        return out

    def ref_commit(self, repo, ref):
        """The commit a ref ("tags/v0.42.0", "heads/release/0.42") points to, annotated tags peeled; '' if none."""
        try:
            obj = self.get(f"repos/{repo}/git/ref/{urllib.parse.quote(ref, safe='/')}")["object"]
        except NotFound:
            return ""
        for _ in range(5):
            if obj["type"] == "commit":
                return obj["sha"]
            if obj["type"] != "tag":
                raise ValueError(f"{repo} {ref} points to a {obj['type']}")
            obj = self.get(f"repos/{repo}/git/tags/{obj['sha']}")["object"]
        raise ValueError(f"{repo} {ref}: too many nested tags")

    def pull(self, repo, number):
        return self.get(f"repos/{repo}/pulls/{number}")

    def compare_status(self, repo, base, head):
        """'ahead' or 'identical' when base is an ancestor of head (or the same)."""
        return self.get(f"repos/{repo}/compare/{base}...{head}?per_page=1")["status"]

    def commit_tree(self, repo, sha):
        return self.get(f"repos/{repo}/git/commits/{sha}")["tree"]["sha"]

    def commit_sha(self, repo, ref):
        return self.get(f"repos/{repo}/commits/{ref}")["sha"]

    def main_commits_since(self, repo, since):
        return [(c["sha"], c["commit"]["message"].split("\n")[0]) for c in self.pages(f"repos/{repo}/commits?sha=main&since={since}")]

    def issue(self, repo, number):
        d = self.get(f"repos/{repo}/issues/{number}")
        return {"state": d["state"], "title": d.get("title") or "", "labels": [label["name"] for label in d.get("labels") or []]}

    def issue_comments(self, repo, number):
        return [c.get("body") or "" for c in self.pages(f"repos/{repo}/issues/{number}/comments")]

    def file_bytes(self, repo, path, ref):
        try:
            return self._call("GET", f"repos/{repo}/contents/{urllib.parse.quote(path)}?ref={ref}", accept="application/vnd.github.raw")[0]
        except NotFound:
            return None

    def asset_bytes(self, repo, asset):
        return self._call("GET", f"repos/{repo}/releases/assets/{int(asset['id'])}",
                          accept="application/octet-stream")[0]

    def release_by_tag(self, repo, tag):
        try:
            return self.get(f"repos/{repo}/releases/tags/{urllib.parse.quote(tag)}")
        except NotFound:
            return None

    def commit_pulls(self, repo, sha):
        return self.get(f"repos/{repo}/commits/{sha}/pulls")

    def pull_commits(self, repo, number):
        return [c["sha"] for c in self.pages(f"repos/{repo}/pulls/{number}/commits")]

    def comment(self, repo, number, body):
        self._call("POST", f"repos/{repo}/issues/{number}/comments", {"body": body})

    def close_issue(self, repo, number):
        self._call("PATCH", f"repos/{repo}/issues/{number}", {"state": "closed", "state_reason": "completed"})

    def remove_label(self, repo, number, label):
        try:
            self._call("DELETE", f"repos/{repo}/issues/{number}/labels/{urllib.parse.quote(label, safe='')}")
        except NotFound:
            pass   # already gone


# ---------------------------------------------------------------- release/<version>.issues.json

def load_issues(data, version=None):
    """Check release/<version>.issues.json:
    {"version": "0.42.0", "manager": "0.42.0", "components": {"extras": "0.42.0", "ime": "1.0.0", "kernelsu": "0.42.0"},
     "issues": [{"issue": 103, "prs": ["ModAVDManager#54"], "kind": "close", "note": ""}, ...]}
    components (optional, ModAVD#341): the version (tag v<it>) of each other component this release ships; a fix in
    ModAVDExtras, ModAVDHostIME or ModAVDKernelSU needs it.
    prs: "<repository>#<number>" or "<repository>@<commit>"; empty for an emulator source patch, then note says which.
    kind: close (close it and link the release), comment (already closed: comment only), keep (comment, leave it open),
    hold (no comment or closure, keep the pending label)."""
    if not isinstance(data, dict) or sorted(set(data) - {"components"}) != ["issues", "manager", "version"]:
        raise ValueError("issues.json must be an object with exactly version, manager, issues (and components)")
    components = data.get("components", {})
    if not isinstance(components, dict):
        raise ValueError("issues.json components must be an object")
    if "manager" in components:
        if not pins.component_names(components, historical=True):
            raise ValueError("issues.json components must record every selected tag")
        for key, tag in components.items():
            pins.tag_key(key, tag)
        if components["manager"] != "v" + str(data["manager"]):
            raise ValueError("issues.json manager identity disagrees with components.manager")
    elif set(components) - set(LEGACY_COMPONENT_REPOS.values()) or any(
            not isinstance(v, str) or not TAG_VERSION_RE.fullmatch(v) for v in components.values()):
        raise ValueError("issues.json legacy components must map extras, ime or kernelsu to unprefixed versions")
    if not isinstance(data["version"], str) or not VERSION_RE.fullmatch(data["version"]):
        raise ValueError(f"issues.json version is not X.Y.Z: {data['version']!r}")
    if version is not None and data["version"] != version:
        raise ValueError(f"issues.json is for {data['version']}, not {version}")
    if not isinstance(data["manager"], str) or not VERSION_RE.fullmatch(data["manager"]):
        raise ValueError(f"issues.json manager is not X.Y.Z: {data['manager']!r}")
    if not isinstance(data["issues"], list):
        raise ValueError("issues.json issues must be a list")
    seen = set()
    for e in data["issues"]:
        if not isinstance(e, dict) or sorted(e) != sorted(ISSUE_KEYS):
            raise ValueError(f"issues.json entry must have exactly {', '.join(ISSUE_KEYS)}: {e!r}")
        n = e["issue"]
        if type(n) is not int or n <= 0:
            raise ValueError(f"issues.json issue is not a positive number: {n!r}")
        if n in seen:
            raise ValueError(f"issues.json lists #{n} twice")
        seen.add(n)
        if e["kind"] not in KINDS:
            raise ValueError(f"issues.json #{n}: kind must be one of {', '.join(KINDS)}, not {e['kind']!r}")
        if not isinstance(e["note"], str):
            raise ValueError(f"issues.json #{n}: note must be a string")
        if not isinstance(e["prs"], list) or any(not isinstance(p, str) or not PR_RE.fullmatch(p) for p in e["prs"]):
            raise ValueError(f"issues.json #{n}: prs must be a list of <repository>#<number> or <repository>@<commit>: {e['prs']!r}")
        if len(set(e["prs"])) != len(e["prs"]):
            raise ValueError(f"issues.json #{n}: a PR is listed twice")
        if not e["prs"] and not e["note"].strip():
            raise ValueError(f"issues.json #{n}: no PR, so the note has to say which source patch fixes it")
        if e["kind"] == "keep" and not e["note"].strip():
            raise ValueError(f"issues.json #{n}: keep posts the note as the comment, so it cannot be empty")
    return data


def dump_issues(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


# ---------------------------------------------------------------- close-issues

def release_url(repo, tag):
    return f"https://github.com/{repo}/releases/tag/{tag}"


def resolve_main_commit(gh, repo, number, merged, merged_at):
    """The commit on main for a PR whose recorded merge commit is `merged`. When `merged` is not on main (main was
    rewritten, as on 11-04), the one commit on main whose title ends with " (#number)" and whose tree is `merged`'s.
    Returns (sha, '') or ('', why)."""
    status = gh.compare_status(repo, merged, "main")
    if status in ("ahead", "identical"):
        return merged, ""
    tree = gh.commit_tree(repo, merged)
    since = (datetime.fromisoformat(merged_at.replace("Z", "+00:00")) - timedelta(days=1)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    suffix = f" (#{number})"
    titled = [sha for sha, title in gh.main_commits_since(repo, since) if title.endswith(suffix)]
    same = [sha for sha in titled if gh.commit_tree(repo, sha) == tree]
    if len(same) == 1:
        return same[0], ""
    if len(same) > 1:
        why = f"main 上有 {len(same)} 个标题和树都对得上的提交（{'、'.join(s[:12] for s in same)}），人工核"
    elif titled:
        why = f"GitHub 记的合并提交 {merged[:12]} 不在 main 上（{status}），main 上标题对得上的 {'、'.join(s[:12] for s in titled)} 树不同，人工核"
    else:
        why = f"GitHub 记的合并提交 {merged[:12]} 不在 main 上（{status}），main 上也没有标题以「{suffix}」结尾的提交"
    return "", f"{repo}#{number}：{why}"


def component_tags(gh, data, resolution=None):
    """Use the package's recorded tag commit; keep the old issues.json reader for historical packages."""
    if resolution is not None:
        return {pins.REPOSITORIES[key]: (record["tag"], record["commit"])
                for key, record in resolution["components"].items() if key not in pins.EXTERNAL_COMPONENTS}
    components = data.get("components", {})
    independent = "manager" in components
    if independent:
        tags = {name: components[key] for name, key in COMPONENT_REPOS.items() if name not in EXTERNAL_COMPONENT_REPOS and key in components}
    else:
        tags = {"ModAVDManager": "v" + data["manager"]}
        tags.update({name: "v" + components[key] for name, key in LEGACY_COMPONENT_REPOS.items() if key in components})
    return {name: (tag, gh.ref_commit(f"{OWNER}/{name}", f"tags/{tag}")) for name, tag in tags.items()}


def check_pr(gh, key, release_commit, tags, notes, *, independent=False):
    """'' when the fix `key` is in this release, else why not. tags: component_tags."""
    m = PR_RE.fullmatch(key)
    if not m:
        return f"认不出的写法「{key}」"
    name = m.group(1)
    if name in EXTERNAL_COMPONENT_REPOS:
        return ""
    repo = f"{OWNER}/{name}"
    if name not in ("ModAVDManager", "ModAVD") + TOOL_REPOS + tuple(COMPONENT_REPOS):
        return f"不认识的仓库 {name}"
    if name in COMPONENT_REPOS and name not in tags:
        return f"issues.json 的 components 没写这一版带的 {name} 版本（{COMPONENT_REPOS[name]}）"
    if m.group(3):
        try:
            commit = gh.commit_sha(repo, m.group(3))
        except NotFound:
            return f"{key}：{repo} 里没有这个提交"
    else:
        number = int(m.group(2))
        try:
            pr = gh.pull(repo, number)
        except NotFound:
            return f"{key}：没有这个 PR"
        if not pr.get("merged_at") or not pr.get("merge_commit_sha"):
            return f"{key} 还没合（{pr.get('state')}）"
        if independent and name in COMPONENT_REPOS:
            commit = pr["merge_commit_sha"]
        elif name == "ModAVD" and gh.compare_status(repo, pr["merge_commit_sha"], release_commit) in ("ahead", "identical"):
            return ""   # merged into the release branch, which may not be back in main yet
        else:
            commit, why = resolve_main_commit(gh, repo, number, pr["merge_commit_sha"], pr["merged_at"])
            if not commit:
                return why
            if commit != pr["merge_commit_sha"]:
                notes.append(f"{key}：GitHub 记的合并提交 {pr['merge_commit_sha'][:12]} 不在 main 上，改按 main 上的 squash 提交 {commit[:12]} 核（标题以「 (#{number})」结尾、树相同）")
    if name in tags:
        tag, sha = tags[name]
        if not sha:
            return f"{repo} 还没有 {tag}"
        status = gh.compare_status(repo, commit, sha)
        return "" if status in ("ahead", "identical") else f"{key} 的合并提交 {commit[:12]} 不在 {tag} 里（{status}）"
    if name == "ModAVD":
        status = gh.compare_status(repo, commit, release_commit)
        return "" if status in ("ahead", "identical") else f"{key} 的合并提交 {commit[:12]} 不在这一版的发版提交里（{status}）"
    return ""   # a tool repository: not shipped in the package, merged is enough


def plan_issues(gh, repo, data, tag, release_commit, notes, *, resolution=None, windows=True):
    """What to do with each issue now. action: close / comment / done (the release link is already in a comment and
    nothing else is left) / skip (why says why). label: 0-pending-release is still on it and is to be removed.
    windows: the release has Windows packages; without them a PR on the release commit says nothing about being shipped."""
    url = release_url(repo, tag)
    tags = component_tags(gh, data, resolution)
    def fixing_refs(issue):
        return [key for key in issue["prs"] if PR_RE.fullmatch(key)[1] not in EXTERNAL_COMPONENT_REPOS]

    keys = sorted({k for e in data["issues"] for k in fixing_refs(e)})
    pr_why = {k: check_pr(gh, k, release_commit, tags, notes, independent="manager" in data.get("components", {})) for k in keys}
    plan = []
    for e in data["issues"]:
        issue = gh.issue(repo, e["issue"])
        closed = issue["state"] == "closed"
        posted = any(url in body for body in gh.issue_comments(repo, e["issue"]))
        if e["kind"] == "hold":
            plan.append({"issue": e["issue"], "title": issue["title"], "kind": e["kind"], "note": e["note"], "prs": e["prs"],
                         "state": issue["state"], "action": "skip", "why": "留到下一版：" + (e["note"].strip() or "修复还没进这一版"),
                         "posted": posted, "label": False})
            continue
        refs = fixing_refs(e)
        if e["prs"] and not windows:
            why = "这一版不带 Windows，写了 PR 的不关，等带 Windows 的版本再核"
        elif refs:
            why = "；".join(pr_why[k] for k in refs if pr_why[k])
        elif e["prs"]:
            why = "只有社区界面或 InstallerX 的引用，没有可核对的修复提交"
        else:
            why = "" if e["note"].strip() else "没写 PR，也不是写了说明的源码补丁"
        if why:
            action = "skip"
        elif posted and (closed or e["kind"] == "keep"):
            action = "done"
        elif closed or e["kind"] == "keep":
            action = "comment"
        elif e["kind"] == "close":
            action = "close"
        else:
            action, why = "skip", "还开着（以为合并时已经被 Fixes 关了），不动"
        plan.append({"issue": e["issue"], "title": issue["title"], "kind": e["kind"], "note": e["note"], "prs": e["prs"],
                     "state": issue["state"], "action": action, "why": why, "posted": posted,
                     "label": PENDING in issue["labels"] and action != "skip"})
    return plan


def comment_body(x, tag, url):
    note = f"\n\n{x['note']}" if x["note"] else ""
    if x["kind"] == "close":
        return f"随 ModAVD {tag} 发布：{url}{note}"
    if x["kind"] == "comment":
        return f"已随 ModAVD {tag} 发布：{url}{note}"
    return f"{x['note']}\n\n发布页：{url}"


def apply_plan(gh, repo, plan, tag):
    """Carry out the plan. An issue whose close or comment fails keeps its label, so a run again picks it up."""
    url = release_url(repo, tag)
    failures = []
    for x in plan:
        if x["action"] == "skip":
            continue
        try:
            if x["action"] == "close":
                if not x["posted"]:
                    gh.comment(repo, x["issue"], comment_body(x, tag, url))
                gh.close_issue(repo, x["issue"])
            elif x["action"] == "comment":
                gh.comment(repo, x["issue"], comment_body(x, tag, url))
            if x["label"]:
                gh.remove_label(repo, x["issue"], PENDING)
        except Exception as e:   # noqa: BLE001 - report and go on with the other issues
            failures.append(f"#{x['issue']}：{e}")
    return failures


ACTION_TEXT = {"close": "关掉，附发布链接", "comment": "补一条评论", "done": "已经做过", "skip": "跳过"}


def md(text):
    return str(text).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ").replace("<", "&lt;")


def issue_table(plan):
    rows = ["| issue | 修它的 PR | 做什么 | 原因 |", "| --- | --- | --- | --- |"]
    for x in plan:
        what = ACTION_TEXT[x["action"]] + ("，去掉 0-pending-release" if x["label"] else "")
        rows.append(f"| #{x['issue']} {md(x['title'])} | {md('、'.join(x['prs']) or '源码补丁')} | {what} | {md(x['why'])} |")
    return rows


def release_record(gh, repo, release, commit, version):
    """Choose one record source; fetch and validate a compact archive only once."""
    assets = {a["name"]: a for a in release.get("assets") or []}
    archive = archive_name(version)
    if archive in assets:
        return read_archive(gh.asset_bytes(repo, assets[archive]), version).__getitem__

    def read(name):
        if name in assets:
            return gh.asset_bytes(repo, assets[name])
        return gh.file_bytes(repo, "release/" + name, commit)
    return read


def release_component_record(gh, repo, version, commit, issues, read=None):
    path = f"release/{version}.components.json"
    if read is None:
        read = release_record(gh, repo, {}, commit, version)
    raw = read(f"{version}.components.json")
    if raw is None:
        return None  # Releases prepared before component resolutions went into the release commit.
    selection = pins.parse_resolved(json.loads(raw.decode("utf-8")), version, historical=True)
    tags = {key: rec["tag"] for key, rec in selection["components"].items()}
    if issues is not None and (issues.get("version") != version or issues.get("components") != tags
                               or "v" + str(issues.get("manager")) != tags["manager"]):
        raise ValueError(f"{path} differs from the issue plan's component versions")
    return selection


def close_issues(gh, repo, tag, dry_run=False):
    """Returns (exit code, summary lines)."""
    m = re.fullmatch(r"v(" + VERSION_RE.pattern + r")", tag or "")
    if not m:
        return 1, [f"tag 不是 vX.Y.Z：{tag!r}"]
    version = m.group(1)
    release = gh.release_by_tag(repo, tag)
    if not release or release.get("draft"):
        return 1, [f"{repo} 的 {tag} 还没发布，不动 issue"]
    commit = gh.ref_commit(repo, f"tags/{tag}")
    if not commit:
        return 1, [f"{repo} 没有 tag {tag}"]
    try:
        read = release_record(gh, repo, release, commit, version)
        raw = read(f"{version}.issues.json")
        if raw is None:
            return 1, [f"{tag}（{commit[:12]}）上没有 release/{version}.issues.json：发版 PR 要带上它（tools/pubrel/release-pr.ps1 生成）"]
        data = load_issues(json.loads(raw.decode("utf-8")), version)
        resolution = release_component_record(gh, repo, version, commit, data, read)
        # The first releases have no list of files; every one of them was for Windows.
        recorded = read(f"{version}.assets.json")
        windows = recorded is None or has_windows(recorded_packages(version, json.loads(recorded)))
    except (ValueError, UnicodeDecodeError, AttributeError) as e:
        return 1, [f"release/{version}.issues.json、assets.json 或组件记录不对：{e}"]
    notes = []
    plan = plan_issues(gh, repo, data, tag, commit, notes, resolution=resolution, windows=windows)
    lines = [f"## 关 issue：ModAVD {tag}", "", f"发版提交 `{commit}`，管理器 v{data['manager']}，发布页 {release_url(repo, tag)}", ""]
    lines += [f"- 注意：{md(n)}" for n in notes]
    lines += ["", "### 这次要做的", ""] + issue_table(plan)
    if dry_run:
        return 0, lines + ["", "（--dry-run：什么都没改）"]
    failures = apply_plan(gh, repo, plan, tag)
    after = plan_issues(gh, repo, data, tag, commit, [], resolution=resolution, windows=windows)
    left = [x for x in after if x["action"] in ("close", "comment") or x["label"]]
    skipped = [x for x in after if x["action"] == "skip"]
    lines += ["", "### 做完以后", ""] + issue_table(after)
    if failures:
        lines += ["", "### 失败", ""] + [f"- {md(f)}" for f in failures]
    if skipped:
        lines += ["", f"跳过 {len(skipped)} 个（核不过，留着 0-pending-release，下一版再核）：" + "、".join(f"#{x['issue']}" for x in skipped)]
    if left:
        lines += ["", "还没做完：" + "、".join(f"#{x['issue']}" for x in left) + "；重跑这个 workflow 会接着做"]
        return 1, lines
    return 0, lines


# ---------------------------------------------------------------- verify-release

def parse_sums(text):
    """'<sha256>  <name>' lines (sha256sum's '*' binary marker allowed) -> {name: sha256}."""
    out = {}
    for line in text.replace("\r\n", "\n").split("\n"):
        m = re.fullmatch(r"([0-9a-f]{64}) [ *](.+)", line)
        if m:
            if m.group(2) in out:
                raise ValueError(f"{m.group(2)} is listed twice")
            out[m.group(2)] = m.group(1)
    return out


def norm(text):
    """Release notes as compared: LF line ends, no trailing blanks, no trailing empty lines."""
    return "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").split("\n")).rstrip("\n")


def reviewed_heads(body):
    return REVIEWED_RE.findall((body or "").replace("\r\n", "\n"))


def check_attachment_target(version, commit):
    # The read-only workflow checks out main with full history. Tags may share a commit.
    tags = subprocess.check_output(["git", "tag", "--list", "v*", "--sort=-version:refname"], text=True)
    key = tuple(map(int, version.split(".")))
    previous = next((t for t in tags.splitlines() if VERSION_RE.fullmatch(t[1:])
                     and tuple(map(int, t[1:].split("."))) < key), None)
    if not previous or previous[1:].rsplit(".", 1)[0] != version.rsplit(".", 1)[0]:
        raise ValueError("附件发版必须沿用上一版的发版线")
    if subprocess.run(["git", "diff", "--quiet", previous, commit, "--", "package", "patches", "incoming",
                       "changelog.d", "manifests", "tools/build/window-source-lock.json",
                       "tools/build/window-runtime-files.txt"]).returncode:
        raise ValueError(f"{previous} 到 {commit[:12]} 的进包内容不一致或无法核对")


def verify_release(gh, repo, version, release, downloaded, sums_asset, records=None, packed=None):
    """Problems with a (draft) release, as a list of strings (empty = it may be published), and what was checked.
    release: the release as the API lists it; downloaded: sha256sum output of every downloaded asset;
    sums_asset: the bytes of the downloaded SHA256SUMS.txt asset (None if there was none)."""
    m = VERSION_RE.fullmatch(version or "")
    if not m:
        return [f"版本号不是 X.Y.Z：{version!r}"], []
    tag, branch, sums_name = f"v{version}", f"release/{m[1]}.{m[2]}", "SHA256SUMS.txt"
    problems, info = [], []
    if release.get("tag_name") != tag:
        problems.append(f"Release 的 tag 是 {release.get('tag_name')!r}，不是 {tag}")
    if release.get("name") != f"ModAVD {version}":
        problems.append(f"Release 的标题是 {release.get('name')!r}，不是「ModAVD {version}」")
    info.append(f"Release {'草稿' if release.get('draft') else '已发布'}：{release.get('html_url', '')}")

    # the release commit: what the draft targets (a commit, or the release branch when release.ps1 -DraftRelease made it)
    target = release.get("target_commitish") or ""
    tag_sha = gh.ref_commit(repo, f"tags/{tag}")
    branch_head = gh.ref_commit(repo, f"heads/{branch}")
    if not branch_head:
        return problems + [f"{repo} 没有 {branch}"], info
    if SHA_RE.fullmatch(target):
        commit = target
    elif target == branch:
        commit = tag_sha or branch_head
    else:
        return problems + [f"Release 的目标 {target!r} 既不是提交也不是 {branch}"], info
    if tag_sha and tag_sha != commit:
        problems.append(f"{tag} 已经在 {tag_sha[:12]} 上，不是 Release 的目标 {commit[:12]}")
    status = gh.compare_status(repo, commit, branch)
    if status not in ("ahead", "identical"):
        problems.append(f"发版提交 {commit[:12]} 不在 {branch} 上（{status}）")
    info.append(f"发版提交 `{commit}`（{branch} 的头 `{branch_head[:12]}`）")

    assets = {a["name"]: a for a in release.get("assets") or []}
    archive = archive_name(version)
    compact = archive in assets
    attached = compact or f"{version}.components.json" in assets
    if compact:
        if any(name.startswith(f"{version}.") for name in assets):
            return problems + [f"{archive} 不能和散件记录混用"], info
        if packed is None:
            return problems + [f"缺少下载的 {archive}"], info
        try:
            records = read_archive(packed, version)
        except ValueError as exc:
            return problems + [str(exc)], info
    elif attached:
        names = {f"{version}.{suffix}" for suffix in REQUIRED}
        if f"{version}.engine-sources.json" in assets:
            names.add(f"{version}.engine-sources.json")
        if not records or set(records) != names or not names <= assets.keys():
            return problems + ["发版附件记录不完整"], info
    if attached:
        if commit != branch_head:
            problems.append(f"附件发版的目标不是 {branch} 的头")
        try:
            check_attachment_target(version, commit)
        except ValueError as exc:
            problems.append(str(exc))

    def read_record(suffix):
        name = f"{version}.{suffix}"
        return records[name] if attached else gh.file_bytes(repo, "release/" + name, commit)

    try:
        # Legacy releases have no component record and retain their original release check.
        raw_record = read_record("components.json")
        record = pins.parse_resolved(json.loads(raw_record), version, historical=True) if raw_record is not None else None
        if record is not None:
            raw_issues = read_record("issues.json")
            if raw_issues is None:
                raise ValueError("missing issues.json for the component resolution")
            issue_data = load_issues(json.loads(raw_issues.decode("utf-8")), version)
            if issue_data.get("components") != {key: rec["tag"] for key, rec in record["components"].items()}:
                raise ValueError("component resolution differs from issues.json")
    except (ValueError, UnicodeDecodeError) as exc:
        problems.append(f"发版组件记录不对：{exc}")

    # assets against release/<version>.SHA256SUMS.txt on that commit
    sums_bytes = read_record("SHA256SUMS.txt")
    notes_bytes = read_record("md")
    if sums_bytes is None or notes_bytes is None:
        return problems + [f"{commit[:12]} 上没有 release/{version}.SHA256SUMS.txt 或 release/{version}.md"], info
    listed = parse_sums(sums_bytes.decode("utf-8"))
    try:
        recorded = json.loads(read_record("assets.json") or b"{}")
        packages = recorded_packages(version, recorded)
        zips = release_files(version, packages)
        if wrong := [name for name in zips if name in recorded and recorded[name]["sha256"] != listed.get(name)]:
            problems.append(f"release/{version}.assets.json 里 {', '.join(wrong)} 的哈希和校验表不一样")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        return problems + [f"这一版的包列表不对：{exc}"], info
    if not has_windows(packages):
        info.append("这一版不带 Windows 包：发布时要设 make_latest=false，旧管理器只看 Latest")
    if sorted(listed) != sorted(zips):
        problems.append(f"release/{version}.SHA256SUMS.txt 应该正好列 {'、'.join(zips)}：{', '.join(listed) or '一行都没有'}")
    # the SHA256SUMS.txt asset is the packaging output's (CRLF), the committed one is LF: compare the lines
    if sums_asset is None or parse_sums(sums_asset.decode("utf-8", "replace")) != listed:
        problems.append(f"附件 SHA256SUMS.txt 的内容和 {commit[:12]} 上的 release/{version}.SHA256SUMS.txt 不一样")
    expected = {**{name: listed.get(name) for name in zips},
                sums_name: hashlib.sha256(sums_asset).hexdigest() if sums_asset is not None else None}
    if compact:
        expected[archive] = hashlib.sha256(packed).hexdigest()
    elif attached:
        expected.update({name: hashlib.sha256(data).hexdigest() for name, data in records.items()})
    got = parse_sums(downloaded)
    if sorted(assets) != sorted(expected):
        problems.append(f"附件应该正好是 {', '.join(sorted(expected))}：现在是 {', '.join(sorted(assets)) or '没有'}")
    if sorted(got) != sorted(assets):
        problems.append(f"下载到的 {', '.join(sorted(got)) or '没有'} 和附件列表 {', '.join(sorted(assets)) or '没有'} 不一样")
    for name in sorted(expected):
        if name not in assets or name not in got:
            continue
        if not expected[name] or got[name] != expected[name]:
            where = "下载下来的 SHA256SUMS.txt 文件" if name == sums_name else "提交上的校验表"
            problems.append(f"附件 {name} 下载下来是 {got[name]}，{where}是 {expected[name] or '（没有）'}")
        digest = assets[name].get("digest")
        if (digest or (compact and name == archive)) and digest != f"sha256:{got[name]}":
            problems.append(f"附件 {name} 的 GitHub 摘要 {digest} 和下载下来的 {got[name]} 不一样")
        info.append(f"`{got[name]}`  {name}")
    if norm(release.get("body") or "") != norm(notes_bytes.decode("utf-8")):
        problems.append(f"Release 说明和 {commit[:12]} 上的 release/{version}.md 不一样")

    if attached:
        return problems, info

    # the release PR: merged into the release branch as this commit; the reviewed head named in its body has this tree
    prs = [p for p in gh.commit_pulls(repo, commit)
           if p.get("merged_at") and p.get("merge_commit_sha") == commit and (p.get("base") or {}).get("ref") == branch]
    if len(prs) != 1:
        problems.append(f"找不到正好一个合并成 {commit[:12]}、合进 {branch} 的发版 PR（找到 {len(prs)} 个）")
        return problems, info
    number = prs[0]["number"]
    body = gh.pull(repo, number).get("body") or ""
    heads = reviewed_heads(body)
    if len(heads) != 1 or not SHA_RE.fullmatch(heads[0]):
        problems.append(f"#{number} 的正文要正好有一行「{REVIEWED_PREFIX}<40 位提交>」（tools/pubrel/release-pr.ps1 -BodyFile 生成）：现在 {len(heads)} 行")
        return problems, info
    head = heads[0]
    if head not in gh.pull_commits(repo, number):
        problems.append(f"#{number} 写的审过的头 {head[:12]} 不是这个 PR 的提交")
    elif gh.commit_tree(repo, head) != gh.commit_tree(repo, commit):
        problems.append(f"#{number} 的合并提交 {commit[:12]} 的内容和审过的头 {head[:12]} 不一样（审过以后又进了改动？）")
    else:
        info.append(f"#{number} 的合并提交和审过的头 `{head[:12]}` 树相同")
    return problems, info


# ---------------------------------------------------------------- reviewed-head

def set_reviewed_head(text, head):
    """The PR body with exactly one Reviewed-Head line naming `head` (replacing any there, else appended)."""
    if not SHA_RE.fullmatch(head or ""):
        raise ValueError(f"reviewed head must be 40 lowercase hex digits: {head!r}")
    line = REVIEWED_PREFIX + head
    out, placed = [], False
    for old in text.replace("\r\n", "\n").split("\n"):
        if REVIEWED_RE.fullmatch(old):
            if not placed:
                out.append(line)
                placed = True
            continue
        out.append(old)
    text = "\n".join(out).rstrip("\n")
    if not placed:
        text += ("\n\n" if text.strip() else "") + line
    return text + "\n"


# ---------------------------------------------------------------- command line

def write_summary(path, lines):
    text = "\n".join(lines) + "\n"
    sys.stdout.write(text)
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)


def main(argv=None, gh=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")   # the summary is Chinese; Windows consoles are not UTF-8
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("verify-release")
    p.add_argument("--repo", required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--release-json", required=True, help="the release object as the API returns it")
    p.add_argument("--downloaded", required=True, help="sha256sum output of the downloaded assets")
    p.add_argument("--sums-asset", required=True, help="the downloaded SHA256SUMS.txt asset (may be missing)")
    p.add_argument("--summary", default="")
    p = sub.add_parser("close-issues")
    p.add_argument("--repo", required=True)
    p.add_argument("--tag", required=True)
    p.add_argument("--summary", default="")
    p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("issues-json")
    p.add_argument("--version", required=True)
    p.add_argument("--manager", required=True)
    p.add_argument("--components", default="", help="JSON object of the exact selected component tags")
    p.add_argument("--input", required=True, help="JSON list of {issue, prs, kind, note}")
    p.add_argument("--output", required=True)
    p = sub.add_parser("reviewed-head")
    p.add_argument("--body", required=True, help="PR body file, rewritten in place")
    p.add_argument("--head", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "issues-json":
            items = json.loads(Path(args.input).read_text(encoding="utf-8"))
            data = {"version": args.version, "manager": args.manager, "issues": items}
            if args.components:
                data = {"version": args.version, "manager": args.manager, "components": json.loads(args.components), "issues": items}
            data = load_issues(data)
            Path(args.output).parent.mkdir(parents=True, exist_ok=True)
            Path(args.output).write_bytes(dump_issues(data).encode("utf-8"))
            print(f"{args.output}: {len(data['issues'])} issues")
            return 0
        if args.command == "reviewed-head":
            path = Path(args.body)
            path.write_bytes(set_reviewed_head(path.read_text(encoding="utf-8"), args.head).encode("utf-8"))
            print(f"{path}: {REVIEWED_PREFIX}{args.head}")
            return 0
        gh = gh or Api(os.environ.get("GH_TOKEN", ""))
        if args.command == "close-issues":
            code, lines = close_issues(gh, args.repo, args.tag, args.dry_run)
            write_summary(args.summary, lines)
            return code
        release = json.loads(Path(args.release_json).read_text(encoding="utf-8"))
        downloaded = Path(args.downloaded).read_text(encoding="utf-8")
        sums_asset = Path(args.sums_asset).read_bytes() if Path(args.sums_asset).is_file() else None
        if not VERSION_RE.fullmatch(args.version):
            raise ValueError(f"版本号不是 X.Y.Z：{args.version!r}")
        directory = Path(args.release_json).parent
        archive = directory / archive_name(args.version)
        compact = any(a["name"] == archive.name for a in release.get("assets") or [])
        packed = archive.read_bytes() if compact and archive.is_file() else None
        records = None if compact else {p.name: p.read_bytes() for p in directory.glob(f"{args.version}.*") if p.is_file()}
        problems, info = verify_release(gh, args.repo, args.version, release, downloaded, sums_asset, records, packed)
        lines = [f"## 核对 ModAVD {args.version} 的 Release", ""] + [f"- {md(i)}" for i in info]
        if problems:
            lines += ["", "### 对不上，不能发布", ""] + [f"- {md(x)}" for x in problems]
        else:
            lines += ["", "附件、说明和目标提交核对通过，可以发布。"]
        write_summary(args.summary, lines)
        return 1 if problems else 0
    except Exception as e:   # noqa: BLE001
        print(f"ERROR [{args.command}]: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
