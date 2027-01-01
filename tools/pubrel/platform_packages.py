"""The finished Linux and macOS packages that config/package-inputs.json registers. A release takes them in without
downloading them: GitHub has their sizes and hashes, and desktop-package.yml checked them when they were registered.

  changed  the registered packages that --before did not have yet, all of them without it, as JSON for the job matrix of
           desktop-package.yml.
  record   write what a release has to know about the package of one platform. The Release it is registered with must have
           both files with the registered hashes, and the last check of this registration on main must have passed.
           --assets takes a folder with a package that is not registered instead, and checks it here: for a trial.

A package that is registered without a version goes into the next release, which puts its own version in. Only the run that
assembles the Windows packages does that, once, and keeps the files next to those; `record` can only name the registration.
  carried  the release that had the registered package already, or nothing. There is no point in having it downloaded again
           for a new number alone.
  stamp    put --version into every registered package that waits for a release. Leaves the files in --output, and what
           a release has to know about them in <output>/platforms/. --assets: one package that is not registered, for a trial.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(REPO_ROOT / "scripts")]
import checks
import ci_package as ci
import desktop_package as desktop
import package_inputs as inputs
import release_tools as release
from release_records import UNVERSIONED, WINDOWS

WORKFLOW = ".github/workflows/desktop-package.yml"
TABLE = "tools/pubrel/config/package-inputs.json"


def job_name(platform, version):
    """What desktop-package.yml calls the job that checks this package"""
    return f"{platform} {version}"


def registration(raw, platform):
    """What says which package it is; the inputs it is made from, registered next to it, do not matter here."""
    section = json.loads(raw, object_pairs_hook=checks.strict_json_pairs).get(platform)
    if not isinstance(section, dict) or "package" not in section:
        return None
    return {"version": section.get("version", UNVERSIONED), "package": section["package"]}


def git(*args, repo=None):
    return subprocess.run(["git", "-C", str(repo or REPO_ROOT), *args], check=False, capture_output=True, encoding="utf-8")


def table_at(commit):
    shown = git("show", f"{commit}:{TABLE}")
    if shown.returncode:
        raise ValueError(f"No {TABLE} at {commit}: {shown.stderr.strip()}")
    return shown.stdout


def changed(raw, before=None):
    found = []
    for platform in desktop.PLATFORMS:
        entry = registration(raw, platform)
        if entry and entry != (registration(before, platform) if before else None):
            inputs.load_pins(raw, entry["version"], platform)
            found.append({"platform": platform, "version": entry["version"]})
    return found


def published(pin):
    """{name: size and hash} of the registered files, as GitHub states them"""
    made = ci.api(f"repos/{pin['repo']}/releases/tags/{pin['tag']}")
    assets = {a["name"]: a for a in made["assets"]}
    if made["draft"] is not False:
        raise ValueError(f"{pin['repo']} {pin['tag']} is a draft")
    files = {}
    for name, digest in pin["files"].items():
        asset = assets.get(name)
        if not asset or asset.get("digest") != f"sha256:{digest}" or type(asset.get("size")) is not int or asset["size"] <= 0:
            raise ValueError(f"{pin['repo']} {pin['tag']} does not have {name} with the registered SHA-256 {digest}: "
                             f"{asset and asset.get('digest')}")
        files[name] = {"bytes": asset["size"], "sha256": digest}
    return files


def self_check(raw, platform):
    """The last check of this registration on main, which must have passed. A run counts for the commit it ran on, and that
    one has to be in the history of these tools and register the same package."""
    entry = registration(raw, platform)
    name = job_name(platform, entry["version"])
    again = f"gh workflow run {Path(WORKFLOW).name} --repo {ci.REPO} --ref main"
    for run in ci.api(f"repos/{ci.REPO}/actions/workflows/{Path(WORKFLOW).name}/runs?branch=main&per_page=100")["workflow_runs"]:
        if (ci.origin(run) != {"repository": ci.REPO, "head_repository": ci.REPO, "path": WORKFLOW, "head_branch": "main"}
                or run.get("event") not in ("push", "workflow_dispatch") or not re.fullmatch(r"[0-9a-f]{40}", str(run.get("head_sha")))
                or git("merge-base", "--is-ancestor", run["head_sha"], "HEAD").returncode
                or registration(table_at(run["head_sha"]), platform) != entry):
            continue
        for job in ci.api(f"repos/{ci.REPO}/actions/runs/{int(run['id'])}/jobs?per_page=100")["jobs"]:
            if job["name"] == name:
                if (job["status"], job["conclusion"]) != ("completed", "success"):
                    raise ValueError(f"The check of the registered {name} package did not pass ({job['conclusion'] or job['status']}): "
                                     f"{job['html_url']}; once that is solved: {again}")
                return job["html_url"]
    raise ValueError(f"The registered {name} package was never checked on main: {again}")


def carried(version, platform, files, repo):
    """The tag of the last release before `version` with a package of this platform, when that one was made from these registered
    files; else "". Each release says it in its record: release/<version>.assets.json, at the tag. A release that keeps its records as
    attachments has none there. It cannot have had such a package either: no run assembled it."""
    tags = release.release_tags(repo)
    for tag in sorted((t for t in tags if tags[t][0] < release.checks.version_key(f"v{version}")), key=lambda t: tags[t][0], reverse=True):
        shown = git("show", f"{tag}:release/{tag[1:]}.assets.json", repo=repo)
        for entry in json.loads(shown.stdout).values() if not shown.returncode else ():
            if entry.get("platform") == platform:
                return tag if entry.get("registered", {}).get("files") == files else ""
    return ""


def stamp(args):
    waiting = {}
    if args.assets:
        waiting[desktop.platform_of(UNVERSIONED, args.assets)] = None
    else:
        raw = inputs.PINS.read_text(encoding="utf-8")
        for platform in desktop.PLATFORMS:
            entry = registration(raw, platform)
            if entry and entry["version"] == UNVERSIONED:
                pin = inputs.load_pins(raw, UNVERSIONED, platform)[1]["package"]
                if tag := carried(args.version, platform, pin["files"], args.repository):
                    print(f"{platform}: {tag} had this package already, {args.version} goes without one")
                else:
                    waiting[platform] = pin
    for platform, pin in waiting.items():
        with tempfile.TemporaryDirectory(dir=args.output) as folder:
            source, made = args.assets or Path(folder) / "package", Path(folder) / "made"
            if pin:
                inputs.download({"package": pin}, Path(folder))
            about = desktop.stamp(args.version, source, made)
            for name in about["files"]:
                (made / name).replace(args.output / name)
        release.save(args.output / "platforms" / f"{platform}.json", {**about, "registered": pin or {"repo": "", "tag": "", "files": {}}})
        print(f"{platform}: {args.version} made from", f"{pin['repo']} {pin['tag']}" if pin else args.assets)
        for name, entry in about["files"].items():
            print(f"{entry['sha256']}  {name}  {entry['bytes']:,} bytes")


def record(args):
    if args.assets:
        platform, pin = desktop.platform_of(args.version, args.assets), {"repo": "", "tag": ""}
        files = {name: {"bytes": (args.assets / name).stat().st_size, "sha256": digest}
                 for name, digest in desktop.check(args.version, args.assets).items()}
        where = f"checked here, from {args.assets}"
    else:
        platform, raw = args.platform, inputs.PINS.read_text(encoding="utf-8")
        unversioned = (registration(raw, platform) or {}).get("version") == UNVERSIONED
        _, parts = inputs.load_pins(raw, UNVERSIONED if unversioned else args.version, platform)
        if platform == WINDOWS or "package" not in parts:
            raise ValueError(f"package-inputs.json registers no finished package for {platform}")
        pin = parts["package"]
        desktop.release_notes(platform)   # the announcement needs it, and the port may have changed it since the check
        files, where = published(pin), f"{pin['repo']} {pin['tag']}, checked by {self_check(raw, platform)}"
        if unversioned:
            release.save(args.output, {"platform": platform, "registered": pin})
            print(f"{platform}: {where}; registered without a version, the packaging run puts {args.version} in")
            return
    release.save(args.output, {"platform": platform, "repo": pin["repo"], "tag": pin["tag"], "files": files})
    print(f"{platform}: {where}")
    for name, entry in files.items():
        print(f"{entry['sha256']}  {name}  {entry['bytes']:,} bytes")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("changed")
    p.add_argument("--before", default="", help="commit to compare with")
    q = sub.add_parser("record")
    q.add_argument("--version", required=True)
    q.add_argument("--output", required=True, type=Path)
    which = q.add_mutually_exclusive_group(required=True)
    which.add_argument("--platform")
    which.add_argument("--assets", type=Path)
    c = sub.add_parser("carried")
    c.add_argument("--platform", required=True)
    s = sub.add_parser("stamp")
    s.add_argument("--output", required=True, type=Path, help="folder that is there already")
    s.add_argument("--assets", type=Path)
    for command in (c, s):
        command.add_argument("--version", required=True)
        command.add_argument("--repository", default=REPO_ROOT, type=Path, help="checkout with the release tags")
    args = parser.parse_args()
    try:
        if args.command == "changed":
            print(json.dumps(changed(inputs.PINS.read_text(encoding="utf-8"), table_at(args.before) if args.before else None)))
        elif args.command == "carried":
            pin = inputs.load_pins(inputs.PINS.read_text(encoding="utf-8"), UNVERSIONED, args.platform)[1]["package"]
            print(carried(args.version, args.platform, pin["files"], args.repository))
        else:
            {"record": record, "stamp": stamp}[args.command](args)
    except (ValueError, OSError, KeyError, TypeError, RuntimeError) as exc:
        print(f"ERROR [{args.command}]: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
