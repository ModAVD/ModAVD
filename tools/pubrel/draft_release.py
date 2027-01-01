"""Make the draft release of a version on GitHub Actions (release-draft.yml), out of packages that are already on GitHub.

What goes in is decided by the records that the merged release PR left on release/<X.Y>: names, sizes, hashes and the text.
The Windows packages come from a run of package-windows.yml, those of other platforms from the release registered in
config/package-inputs.json, or from the same run when they were registered without a version. Nothing out of a package is run.
Publishing the draft stays with the maintainer's script, which compares it with the same records once more.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ci_package as ci
import package_inputs as inputs
import release_records as records
import release_tools as release

REPO = ci.REPO
SUMS = ci.SUMS
NUMBER = r"(?:0|[1-9][0-9]*)"
# X.Y.Z-beta.K, the version of a preview (preview_release.py). Everywhere else in these tools a version is X.Y.Z.
PREVIEW = re.compile(rf"({NUMBER}\.{NUMBER}\.{NUMBER})-beta\.([1-9][0-9]*)")


def gh(*args, **options):
    result = subprocess.run(["gh", *args], check=False, capture_output=True, **options)
    if result.returncode:
        raise ValueError(f"gh {args[0]} {args[1]} failed ({result.returncode}): {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout


def check_commit(version, commit):
    """The records count only as they are in the protected release branch; what was merged after them is for the next version. That does not say that anyone
    reviewed them: the maintainer's script compares with the release PR before it publishes."""
    branch = f"release/{version.rpartition('.')[0]}"
    protected = ci.api(f"repos/{REPO}/branches/{branch.replace('/', '%2F')}")["protected"]
    if protected is not True or ci.api(f"repos/{REPO}/compare/{commit}...{branch}?per_page=1")["status"] not in ("ahead", "identical"):
        raise ValueError(f"{commit} is not in the history of the protected branch {branch}")


def read_record(version, commit, suffix):
    return gh("api", "--hostname", "github.com", "-H", "Accept: application/vnd.github.raw+json",
              f"repos/{REPO}/contents/release/{version}.{suffix}?ref={commit}").decode("utf-8")


def no_release(version):
    listed = gh("api", "--hostname", "github.com", "--paginate", f"repos/{REPO}/releases?per_page=100",
                "--jq", ".[] | {id, tag_name, draft} | tojson").decode().splitlines()
    if found := [r for r in map(json.loads, listed) if r["tag_name"] == f"v{version}"]:
        raise ValueError(f"v{version} already has a release ({', '.join(str(r['id']) for r in found)}); "
                         "delete the draft first, a published one stays as it is")


def from_run(packages, assets):
    """Those of `packages` that the packaging run made: the Windows ones, and any that it gave the version of the release"""
    return [p for p in packages if p["platform"] == records.WINDOWS or "registered" in assets[p["file"]]]


def take_made(run_id, files, folder):
    """The files {name: (bytes, sha256)} out of the artifacts of the packaging run, one artifact each."""
    if not re.fullmatch(r"[1-9][0-9]*", run_id):
        raise ValueError("The Windows packages need the number of the package-windows.yml run")
    run, listed = ci.list_run(run_id)
    for name, (_, digest) in files.items():
        ci.take_file(run, listed, name, folder / name, digest)


def take_platform(version, platform, raw_pins, folder):
    """The finished package of another platform and its sources, from the release they are registered with."""
    _, parts = inputs.load_pins(raw_pins, version, platform)
    if "package" not in parts:
        raise ValueError(f"package-inputs.json registers no finished package for {platform}")
    inputs.download({"package": parts["package"]}, folder / platform)
    for path in (folder / platform / "package").iterdir():
        path.rename(folder / path.name)


def check_files(files, folder):
    for name, (size, digest) in files.items():
        path = folder / name
        if path.stat().st_size != size or release.sha(path) != digest:
            raise ValueError(f"{name} is not the file that the release PR recorded")
        print(f"ok {digest}  {name}", flush=True)


def upload_list(files):
    """SHA256SUMS.txt as it is uploaded, with the line ends that the release tools write on Windows, and {name: (bytes, sha256)}
    of everything a release has. `files` is the same without it."""
    sums = "".join(f"{digest}  {name}\r\n" for name, (_, digest) in files.items()).encode()
    return sums, {**files, SUMS: (len(sums), hashlib.sha256(sums).hexdigest())}


def normal(text):
    return "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").split("\n")).rstrip("\n")


def made_draft(version, attempts=4):
    """The one release that is there now. A list read right after making it may be behind."""
    for attempt in range(attempts):
        if attempt:
            time.sleep(5)
        found = [r for r in ci.api(f"repos/{REPO}/releases?per_page=30") if r["tag_name"] == f"v{version}"]
        if len(found) == 1 and all(a["digest"] for a in found[0]["assets"]):
            return found[0]
    raise ValueError(f"v{version} has {len(found)} releases after making the draft, expected one with all digests; "
                     "delete the draft and run the workflow again")


def differences(made, version, notes, wanted):
    """What of a release is not as recorded: name, notes, prerelease, files. `wanted` is {name: (bytes, sha256)}; GitHub has digests of its own.
    Only a preview is a pre-release: with one of the two wrong it would reach people who did not ask for it, or nobody."""
    got = {a["name"]: (a["size"], str(a["digest"]).removeprefix("sha256:")) for a in made["assets"]}
    same = {"name": made["name"] == f"ModAVD {version}", "notes": normal(made["body"] or "") == normal(notes),
            "prerelease": made["prerelease"] is bool(PREVIEW.fullmatch(version)), "files": got == wanted and len(made["assets"]) == len(wanted)}
    return [part for part, right in same.items() if not right]


def check_draft(draft, version, notes, wanted):
    wrong = differences(draft, version, notes, wanted)
    if draft["draft"] is not True or draft["tag_name"] != f"v{version}" or wrong:
        raise ValueError(f"The draft {draft['html_url']} is not what was uploaded ({', '.join(wrong) or 'tag or state'}); delete it and run the workflow again")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True)
    parser.add_argument("--commit", required=True, help="release commit: the merge commit of the release PR")
    parser.add_argument("--run", default="", help="run of package-windows.yml; leave empty for a release without Windows")
    parser.add_argument("--folder", required=True, type=Path, help="new folder for the downloads")
    args = parser.parse_args()
    version, commit, folder = args.version, args.commit, args.folder
    try:
        if not re.fullmatch(rf"{NUMBER}\.{NUMBER}\.{NUMBER}", version) or not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise ValueError("version is X.Y.Z and commit a full lowercase SHA")
        check_commit(version, commit)
        no_release(version)
        notes = read_record(version, commit, "md")
        assets = json.loads(read_record(version, commit, "assets.json"))
        files, packages = ci.recorded_files(version, assets, read_record(version, commit, SUMS), f"release/{version}.")
        folder.mkdir(parents=True)
        assembled = from_run(packages, assets)
        if assembled:
            take_made(args.run, {name: files[name] for name in records.release_files(version, assembled)}, folder)
        for package in packages:
            if package not in assembled:
                take_platform(version, package["platform"], inputs.PINS.read_text(encoding="utf-8"), folder)
        check_files(files, folder)
        sums, wanted = upload_list(files)
        (folder / SUMS).write_bytes(sums)
        (folder / "notes.md").write_text(notes, encoding="utf-8", newline="\n")
        # No --target: GitHub may refuse this token a commit whose workflows are not those of main. The maintainer's script
        # makes the tag on `commit` before it publishes, and then the target of the draft does not count.
        gh("release", "create", f"v{version}", "--repo", REPO, "--draft", "--title", f"ModAVD {version}",
           "--notes-file", str(folder / "notes.md"), *(str(folder / name) for name in wanted))
        made = made_draft(version)
        check_draft(made, version, notes, wanted)
        print(f"Draft of {version} with {len(wanted)} files: {made['html_url']}")
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, zipfile.BadZipFile) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())