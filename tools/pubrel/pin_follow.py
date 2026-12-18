"""Follow published ModAVD component versions by proposing one pin-only PR per component."""

import argparse
import base64
import difflib
import json
from pathlib import Path
import subprocess
import sys
import urllib.parse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import component_pins as pins

REPO = "ModAVD/ModAVD"
OWNER = REPO.split("/", 1)[0]
PIN_FILE = "tools/pubrel/config/components.json"
BOT_AUTHOR = {"name": "github-actions[bot]", "email": "41898282+github-actions[bot]@users.noreply.github.com"}
# Both required checks (check and Workflow security (zizmor)) are jobs of this dispatchable workflow.
CHECK_WORKFLOW = "check.yml"


def newer_tag(name, current, releases):
    candidates = []
    for release in releases:
        if release.get("draft") or (release.get("prerelease") and name not in pins.PRERELEASE):
            continue
        tag = release.get("tag_name")
        try:
            order = pins.tag_key(name, tag)
        except ValueError:
            continue
        if current is None or order > pins.tag_key(name, current):
            candidates.append((order, tag))
    return max(candidates, default=(None, None))[1]


def updated_pin(text, name, tag):
    data = pins.parse_pins(json.loads(text))
    current = data["components"][name]["tag"]
    if current is not None and pins.tag_key(name, tag) <= pins.tag_key(name, current):
        raise ValueError(f"{name}: proposed tag is not newer")
    data["components"][name]["tag"] = tag
    lines = text.splitlines(keepends=True)
    tag_prefix = '      "tag": '
    for index, line in enumerate(lines):
        if line.strip() == f'"{name}": {{':
            if not lines[index + 2].startswith(tag_prefix):
                raise ValueError(f"{name}: expected the reviewed pin-table layout")
            lines[index + 2] = tag_prefix + json.dumps(tag) + "\n"
            break
    else:
        raise ValueError(f"{name}: cannot find pin entry")
    modified = "".join(lines)
    if pins.parse_pins(json.loads(modified)) != data:
        raise ValueError("Pin update touched the wrong field")
    delta = list(difflib.unified_diff(text.splitlines(), modified.splitlines()))
    if len([line for line in delta[2:] if line[:1] in "+-"]) != 2:
        raise ValueError("Pin update must change exactly one line")
    return modified


def api(endpoint, *, method="GET", body=None, paginate=False):
    cmd = ["gh", "api", "--hostname", "github.com", "--method", method, endpoint]
    if body is not None:
        cmd.extend(("--input", "-"))
    if paginate:
        cmd.extend(("--paginate", "--slurp"))
    result = subprocess.run(cmd, check=False, capture_output=True, encoding="utf-8", timeout=90,
                            input=json.dumps(body) if body is not None else None)
    if result.returncode:
        raise RuntimeError(f"GitHub API {method} {endpoint}: {result.stderr.strip()}")
    if not result.stdout.strip():
        return None   # successful DELETE/204
    decoded = json.loads(result.stdout)
    return [entry for page in decoded for entry in page] if paginate else decoded


def existing_bot_head(endpoints, head, base, name, tag):
    """Only reopen an Actions commit whose sole change is the intended pin bump from an ancestor of main."""
    commit = api(f"{endpoints}/git/commits/{head}")
    if commit["author"]["email"] != BOT_AUTHOR["email"] or len(commit["parents"]) != 1:
        return False
    parent = commit["parents"][0]["sha"]
    if parent != base and api(f"{endpoints}/compare/{parent}...{base}")["status"] not in {"ahead", "identical"}:
        return False
    files = api(f"{endpoints}/compare/{parent}...{head}")["files"]
    if [(file["filename"], file["status"]) for file in files] != [(PIN_FILE, "modified")]:
        return False

    def contents(ref):
        blob = api(f"{endpoints}/contents/{PIN_FILE}?ref={ref}")
        return base64.b64decode(blob["content"]).decode("utf-8")

    try:
        return updated_pin(contents(parent), name, tag) == contents(head)
    except ValueError:
        return False


def dispatch_checks(endpoints, branch, head):
    query = urllib.parse.urlencode({"branch": branch, "head_sha": head, "event": "workflow_dispatch", "per_page": 1})
    runs = api(f"{endpoints}/actions/workflows/{CHECK_WORKFLOW}/runs?{query}")["workflow_runs"]
    if any(run["head_sha"] == head for run in runs):
        return
    ref = api(f"{endpoints}/git/ref/heads/{branch}")
    if ref["object"]["sha"] != head:
        raise RuntimeError(f"{branch}: branch moved before required checks could be dispatched")
    subprocess.run(["gh", "workflow", "run", CHECK_WORKFLOW, "--ref", branch, "--repo", f"github.com/{REPO}"],
                   check=True, timeout=90)


def closed_main_proposals():
    return api(f"repos/{REPO}/pulls?state=closed&base=main&per_page=100", paginate=True)


def rejected_pin_ref(pr, branch):
    head = pr.get("head") or {}
    head_repo = head.get("repo") or {}
    base = pr.get("base") or {}
    base_repo = base.get("repo") or {}
    return (pr.get("state") == "closed" and "merged_at" in pr and pr["merged_at"] in (None, "")
            and head.get("ref") == branch and base.get("ref") == "main"
            and (head_repo.get("full_name") or "").casefold() == REPO.casefold()
            and ((head_repo.get("owner") or {}).get("login") or "").casefold() == OWNER.casefold()
            and (base_repo.get("full_name") or "").casefold() == REPO.casefold())


def create_proposal(name, tag, body, base):
    branch = f"pin/{name}-{tag}"
    endpoints = f"repos/{REPO}"

    def proposals(state, *, paginate=False):
        query = urllib.parse.urlencode({"state": state, "head": f"{OWNER}:{branch}", "base": "main", "per_page": 100})
        return api(f"{endpoints}/pulls?{query}", paginate=paginate)

    def branch_head():
        return next((ref["object"]["sha"] for ref in api(f"{endpoints}/git/matching-refs/heads/{branch}")
                     if ref["ref"] == f"refs/heads/{branch}"), None)

    # A rejected pin is a decision about the release/ref, even if its old PR's branch was deleted or recreated.
    # GitHub's head filter can miss historical PRs (e.g. microsoft/terminal#20992); fall back to the base's list.
    if (any(rejected_pin_ref(pr, branch) for pr in proposals("closed", paginate=True)) or
            any(rejected_pin_ref(pr, branch) for pr in closed_main_proposals())):
        print(f"{branch}: a prior PR for this pin was closed without merging; leaving it alone")
        return
    if opened := proposals("open"):
        print(f"{branch}: proposal already open")
        # A previous dispatch can fail even after the PR was created. Do not lose that check forever.
        head = opened[0]["head"]["sha"]
        if existing_bot_head(endpoints, head, base, name, tag):
            dispatch_checks(endpoints, branch, head)
        return
    message = f"组件钉值：{name} {tag}"
    commit = branch_head()
    created = commit is None
    if created:
        base_tree = api(f"{endpoints}/git/commits/{base}")["tree"]["sha"]
        tree = api(f"{endpoints}/git/trees", method="POST", body={"base_tree": base_tree, "tree": [
            {"path": PIN_FILE, "mode": "100644", "type": "blob", "content": body},
        ]})["sha"]
        commit = api(f"{endpoints}/git/commits", method="POST", body={
            "message": message, "tree": tree, "parents": [base], "author": BOT_AUTHOR,
        })["sha"]
        api(f"{endpoints}/git/refs", method="POST", body={"ref": f"refs/heads/{branch}", "sha": commit})
    elif not existing_bot_head(endpoints, commit, base, name, tag):
        print(f"{branch}: unrelated existing branch left unchanged", file=sys.stderr)
        return
    try:
        pr = api(f"{endpoints}/pulls", method="POST", body={
            "base": "main", "head": branch, "title": message,
            "body": "Refs ModAVD/ModAVD#732\n\n只更新一条组件 Release 钉值。合并前核对附件，并用候选整包做回归。",
        })
    except (KeyError, RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        recovery = ""
        if created:
            try:
                # On a lost response check first: GitHub may have created the PR, or the branch may have moved.
                if not proposals("open") and branch_head() == commit:
                    api(f"{endpoints}/git/refs/heads/{branch}", method="DELETE")
            except (KeyError, RuntimeError, ValueError, OSError, subprocess.SubprocessError) as rollback:
                recovery = f"; could not clean up the new branch: {rollback}"
        hint = ""
        if "not permitted to create or approve pull requests" in str(exc).lower():
            hint = '; repository setting "Allow GitHub Actions to create and approve pull requests" is disabled'
        raise RuntimeError(f"{branch}: could not open PR: {exc}{hint}{recovery}") from exc
    print(pr["html_url"])
    if pr["head"]["sha"] != commit:
        raise RuntimeError(f"{branch}: opened PR head differs from the intended pin commit")
    dispatch_checks(endpoints, branch, commit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Create pin-only PRs in the organization repository")
    args = parser.parse_args()
    base = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    text = pins.PIN_PATH.read_text(encoding="utf-8")
    data = pins.load_pins()
    failures = 0
    for name, pin in data["components"].items():
        try:
            releases = api(f"repos/{pin['repo']}/releases?per_page=100", paginate=True)
            if tag := newer_tag(name, pin["tag"], releases):
                print(f"{name}: {pin['tag']} -> {tag}")
                if args.apply:
                    create_proposal(name, tag, updated_pin(text, name, tag), base)
        except (KeyError, RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
            failures += 1
            print(f"{name}: {exc}", file=sys.stderr)
    return int(failures != 0)


if __name__ == "__main__":
    sys.exit(main())
