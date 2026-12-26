"""Make the draft release of a version on GitHub Actions (release-draft.yml), out of packages that are already on GitHub.

What goes in is decided by the records that the merged release PR left on release/<X.Y>: names, sizes, hashes and the text.
The Windows packages come from a run of package-windows.yml, those of other platforms from the release registered in
config/package-inputs.json. Nothing out of a package is run. Publishing the draft stays with the maintainer's script,
which compares it with the same records once more.
"""
import argparse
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
SUMS = "SHA256SUMS.txt"
NUMBER = r"(?:0|[1-9][0-9]*)"


def gh(*args, **options):
    result = subprocess.run(["gh", *args], check=False, capture_output=True, **options)
    if result.returncode:
        raise ValueError(f"gh {args[0]} {args[1]} failed ({result.returncode}): {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout


def check_commit(version, commit):
    """The records count only as they are at the head of the protected release branch. That does not say that anyone
    reviewed them: the maintainer's script compares with the release PR before it publishes."""
    branch = f"release/{version.rpartition('.')[0]}"
    data = ci.api(f"repos/{REPO}/branches/{branch.replace('/', '%2F')}")
    if data["commit"]["sha"] != commit or data["protected"] is not True:
        raise ValueError(f"{commit} is not the head of the protected branch {branch} ({data['commit']['sha']})")


def read_record(version, commit, suffix):
    return gh("api", "--hostname", "github.com", "-H", "Accept: application/vnd.github.raw+json",
              f"repos/{REPO}/contents/release/{version}.{suffix}?ref={commit}").decode("utf-8")


def expected_files(version, assets, sums_text):
    """{name: (bytes, sha256)} of every package and source bundle, and the packages. The two records must agree."""
    packages = records.recorded_packages(version, assets)
    names = records.release_files(version, packages)
    sums = release.parse_sums(sums_text, f"release/{version}.{SUMS}")
    if set(sums) != set(names):
        raise ValueError(f"release/{version}.{SUMS} lists {', '.join(sorted(sums))}, expected {', '.join(sorted(names))}")
    files = {}
    for name in sums:
        size, digest = assets[name].get("bytes"), assets[name].get("sha256")
        if digest != sums[name] or type(size) is not int or size <= 0:
            raise ValueError(f"release/{version}.assets.json and release/{version}.{SUMS} differ for {name}")
        files[name] = (size, digest)
    return files, packages


def no_release(version):
    listed = gh("api", "--hostname", "github.com", "--paginate", f"repos/{REPO}/releases?per_page=100",
                "--jq", ".[] | {id, tag_name, draft} | tojson").decode().splitlines()
    if found := [r for r in map(json.loads, listed) if r["tag_name"] == f"v{version}"]:
        raise ValueError(f"v{version} already has a release ({', '.join(str(r['id']) for r in found)}); "
                         "delete the draft first, a published one stays as it is")


def take_windows(version, run_id, names, folder):
    """The named files out of the artifact of the packaging run."""
    if not re.fullmatch(r"[1-9][0-9]*", run_id):
        raise ValueError("The Windows packages need the number of the package-windows.yml run")
    run = ci.api(f"repos/{REPO}/actions/runs/{run_id}")
    listed = ci.api(f"repos/{REPO}/actions/runs/{run_id}/artifacts?per_page=100")["artifacts"]
    archive = folder / "artifact.zip"
    ci.download(ci.check_run(run, listed, release.package_name(version)), archive)
    with ci.artifact_files(archive) as files:
        for name in names:
            if name not in files:
                raise ValueError(f"The artifact of run {run_id} has no {name}")
            with files[name]() as stream:
                ci.write_new(folder / name, stream)
    archive.unlink()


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


def check_draft(draft, version, notes, wanted):
    """What GitHub stored, by its own digests. `wanted` is {name: (bytes, sha256)}."""
    got = {a["name"]: (a["size"], str(a["digest"]).removeprefix("sha256:")) for a in draft["assets"]}
    if (draft["draft"] is not True or draft["name"] != f"ModAVD {version}" or normal(draft["body"]) != normal(notes)
            or got != wanted or len(draft["assets"]) != len(wanted)):
        raise ValueError(f"The draft {draft['html_url']} is not what was uploaded; delete it and run the workflow again")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True)
    parser.add_argument("--commit", required=True, help="head of release/<X.Y> after the release PR was merged")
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
        files, packages = expected_files(version, json.loads(read_record(version, commit, "assets.json")),
                                         read_record(version, commit, SUMS))
        folder.mkdir(parents=True)
        windows = [p for p in packages if p["platform"] == records.WINDOWS]
        if windows:
            take_windows(version, args.run, records.release_files(version, windows), folder)
        for package in packages:
            if package["platform"] != records.WINDOWS:
                take_platform(version, package["platform"], inputs.PINS.read_text(encoding="utf-8"), folder)
        check_files(files, folder)
        # The record with the line ends that the release tools give the uploaded file, which is written on Windows.
        sums = "".join(f"{digest}  {name}\r\n" for name, (_, digest) in files.items()).encode()
        (folder / SUMS).write_bytes(sums)
        (folder / "notes.md").write_text(notes, encoding="utf-8", newline="\n")
        wanted = {**files, SUMS: (len(sums), release.sha(folder / SUMS))}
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