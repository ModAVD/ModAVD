"""Follow published ModAVD component versions by proposing one pin-only PR per component."""

import argparse
import difflib
import json
from pathlib import Path
import subprocess
import sys
import urllib.parse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import component_pins as pins

REPO = "ModAVD/ModAVD"
PIN_FILE = "tools/pubrel/config/components.json"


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
    decoded = json.loads(result.stdout)
    return [entry for page in decoded for entry in page] if paginate else decoded


def create_proposal(name, tag, body, base):
    branch = f"pin/{name}-{tag}"
    query = urllib.parse.urlencode({"state": "open", "head": f"ModAVD:{branch}", "base": "main"})
    endpoints = f"repos/{REPO}"
    if api(f"{endpoints}/pulls?{query}"):
        print(f"{branch}: proposal already open")
        return
    # A branch that already exists without an open PR could be a deliberately closed proposal. Never rewrite it.
    if any(
            x["ref"] == f"refs/heads/{branch}" for x in api(f"{endpoints}/git/matching-refs/heads/{branch}")):
        print(f"{branch}: existing branch left unchanged")
        return
    base_tree = api(f"{endpoints}/git/commits/{base}")["tree"]["sha"]
    tree = api(f"{endpoints}/git/trees", method="POST", body={"base_tree": base_tree, "tree": [
        {"path": PIN_FILE, "mode": "100644", "type": "blob", "content": body},
    ]})["sha"]
    message = f"组件钉值：{name} {tag}"
    commit = api(f"{endpoints}/git/commits", method="POST", body={
        "message": message, "tree": tree, "parents": [base],
        "author": {"name": "github-actions[bot]", "email": "41898282+github-actions[bot]@users.noreply.github.com"},
    })["sha"]
    api(f"{endpoints}/git/refs", method="POST", body={"ref": f"refs/heads/{branch}", "sha": commit})
    pr = api(f"{endpoints}/pulls", method="POST", body={
        "base": "main", "head": branch, "title": message,
        "body": "Refs ModAVD/ModAVD#732\n\n只更新一条组件 Release 钉值。合并前核对附件，并用候选整包做回归。",
    })
    print(pr["html_url"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Create pin-only PRs in the organization repository")
    args = parser.parse_args()
    base = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    text = pins.PIN_PATH.read_text(encoding="utf-8")
    data = pins.load_pins()
    for name, pin in data["components"].items():
        releases = api(f"repos/{pin['repo']}/releases?per_page=100", paginate=True)
        if tag := newer_tag(name, pin["tag"], releases):
            print(f"{name}: {pin['tag']} -> {tag}")
            if args.apply:
                create_proposal(name, tag, updated_pin(text, name, tag), base)


if __name__ == "__main__":
    main()
