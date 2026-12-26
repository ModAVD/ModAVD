"""Take the package that GitHub Actions assembled into a release: download it from its workflow run, unpack it into the
folder release.ps1 would have written, and check that it was made from what this release selected.

  fetch   the artifact of a run of package-windows.yml, checked against what GitHub says about the run. --run may also be
          an artifact that is already here (ZIP or folder); then nothing says where it is from, so release-chain.ps1 only
          allows that in a dry run. Prints one JSON object about it.
  import  restore the output folder (release/ and source/ are not uploaded, they are unpacked again from the packages)
          and compare what the package was made from with this release's own inputs.

A run does not tell its inputs, so logs/built-from.json does: the tools on main write it during the run. release-chain.ps1
calls both and repeats every check that follows assembly.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from types import SimpleNamespace
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import component_pins as pins
import release_tools as release

REPO = "ModAVD/ModAVD"
WORKFLOW = ".github/workflows/package-windows.yml"
OWNER = ".modavd-release.json"
BUILT_FROM = "logs/built-from.json"


def check_run(run, artifacts, name):
    """The one artifact `name` that the latest attempt of this run left. Everything here is GitHub's own statement."""
    want = {"repository": REPO, "head_repository": REPO, "path": WORKFLOW,
            "event": "workflow_dispatch", "head_branch": "main", "status": "completed", "conclusion": "success"}
    got = {**{key: run.get(key) for key in want}, "path": str(run.get("path")).split("@")[0],
           **{key: (run.get(key) or {}).get("full_name") for key in ("repository", "head_repository")}}
    for key, value in want.items():
        if got[key] != value:
            raise ValueError(f"Run {run.get('id')}: {key} is {got[key]!r}, expected {value!r}")
    if not re.fullmatch(r"[0-9a-f]{40}", str(run.get("head_sha"))):
        raise ValueError(f"Run {run.get('id')}: no commit")
    # Another attempt's artifact of the same name stays listed.
    found = [a for a in artifacts if a["name"] == name and a["created_at"] >= run["run_started_at"]]
    if len(found) != 1:
        raise ValueError(f"Run {run['id']} attempt {run['run_attempt']} has {len(found)} artifacts named {name}, expected one")
    if found[0].get("expired") or not re.fullmatch(r"sha256:[0-9a-f]{64}", str(found[0].get("digest"))):
        raise ValueError(f"Run {run['id']}: the artifact {name} has expired or has no digest; run the workflow again")
    return found[0]


def api(path):
    return json.loads(pins.run("gh", "api", "--hostname", "github.com", path))


def download(artifact, target):
    """gh writes the bytes to the file itself: the artifact is larger than the memory it should take."""
    part = target.with_name(target.name + ".part")
    with part.open("wb") as out:
        code = subprocess.run(["gh", "api", "--hostname", "github.com",
                               f"repos/{REPO}/actions/artifacts/{int(artifact['id'])}/zip"], stdout=out, check=False).returncode
    if code or "sha256:" + release.sha(part) != artifact["digest"]:
        raise ValueError(f"The downloaded artifact is not {artifact['digest']} (gh returned {code}); run the same command again")
    part.replace(target)


@contextmanager
def artifact_files(path):
    """({path below the output folder: opener}) of an artifact, a ZIP or a folder. The upload keeps the output folder's own
    name above its files or not, depending on what else is uploaded: the ownership marker says where it is."""
    path = Path(path)
    if path.is_dir():
        release.no_links(path)
        with_prefix = {p.relative_to(path).as_posix(): p for p in path.rglob("*") if p.is_file()}
        yield below_marker(with_prefix, lambda p: p.open("rb"))
        return
    with zipfile.ZipFile(path) as archive:
        yield below_marker(safe_members(archive), archive.open)


def below_marker(files, opener):
    markers = [name for name in files if name.rsplit("/", 1)[-1] == OWNER]
    if len(markers) != 1 or markers[0].count("/") > 1:
        raise ValueError(f"Not an artifact of a package: {len(markers)} files named {OWNER}")
    prefix = markers[0].removesuffix(OWNER)
    if outside := sorted(name for name in files if not name.startswith(prefix)):
        raise ValueError(f"The artifact has files outside its package folder: {', '.join(outside[:5])}")
    return {name[len(prefix):]: (lambda entry=entry: opener(entry)) for name, entry in files.items()}


def safe_members(archive, top=""):
    """{path below `top`: entry} of the files in a ZIP, with only paths that are written as they are read, on Windows too."""
    found, folded = {}, set()
    for info in archive.infolist():
        name = info.orig_filename
        if info.is_dir():
            continue
        release.safe_rel(name)
        if (info.external_attr >> 16) & 0o170000 not in (0, 0o100000) or info.flag_bits & 1:
            raise ValueError(f"Not a plain file: {name}")
        if any(not part or part in (".", "..") or part[-1] in ". " or re.search(r'[<>:"|?*\x00-\x1f]', part) for part in name.split("/")):
            raise ValueError(f"Unsafe path: {name!r}")
        if not name.startswith(top):
            raise ValueError(f"{name} is not below {top}")
        if name.lower() in folded:
            raise ValueError(f"Twice the same path: {name}")
        folded.add(name.lower())
        found[name[len(top):]] = info
    return found


def write_new(target, stream):
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as out:
        shutil.copyfileobj(stream, out, 1 << 20)


def unpack(archive, folder, top="", skip=()):
    with zipfile.ZipFile(archive) as z:
        for name, info in safe_members(z, top).items():
            if name not in skip:
                with z.open(info) as stream:
                    write_new(folder / name, stream)


def restore(path, output, version, build):
    """The output folder as release.ps1 leaves it, but for work/. The full package's folder has only what it adds."""
    output = Path(output)
    output.mkdir(parents=True)
    release.owned(SimpleNamespace(output=str(output), build=build), create=True)
    with artifact_files(path) as files:
        for name, stream in files.items():
            if name == OWNER:
                continue
            with stream() as source:
                write_new(output / name, source)
    data = release.load(output / "snapshot.json")
    if data.get("version") != version or data.get("packages") != release.release_records.release_packages(version):
        raise ValueError(f"The artifact is not the two Windows packages of {version}")
    standard = output / "release" / release.package_name(version)
    unpack(output / (standard.name + ".zip"), standard)
    unpack(output / (release.full_package_folder(output, data).name + ".zip"), release.full_package_folder(output, data),
           skip=set(release.map_files(standard)))
    unpack(output / f"ModAVD-{version}-sources.zip", output / "source", top=f"ModAVD-{version}-sources/")
    return data


def check_inputs(output, expected):
    """What the package was made from against this release's choice; the message names what differs."""
    built = release.load(Path(output) / BUILT_FROM)
    data = release.load(Path(output) / "snapshot.json")
    engine = (data.get("engine_next") or {}).get("artifact") or {}
    window = (data.get("window_runtime") or {}).get("archive") or {}
    got = {"version": data.get("version"), "build": data.get("build"), "content commit": built.get("content"),
           "Next-only": data.get("next_only"), "minimum updater": str(data.get("min_updater")).removeprefix("v"),
           "new engine": engine.get("sha256"), "window": window.get("sha256"),
           "component table": data.get("component_resolution_sha256")}
    if wrong := [f"{key}: the package has {got[key]}, this release {expected[key]}" for key in got if got[key] != expected[key]]:
        raise ValueError("The package from GitHub was made from something else. " + "; ".join(wrong))


def without_paths(own):
    """own of snapshot.json without the paths of the machine that assembled the package"""
    paths = {"repo", "archive_path", "source_checkout"}
    return {name: ({k: v for k, v in part.items() if k not in paths or (k == "repo" and str(v).startswith("ModAVD/"))}
                   if isinstance(part, dict) else part) for name, part in own.items()}


def adopt_components(output, args):
    """Work out the components again here, from their releases, and compare. The later steps read their sources, so the
    snapshot gets the checkouts of this machine."""
    path = Path(output) / "snapshot.json"
    data = release.load(path)
    own = json.loads(json.dumps(release.public_sources(args)))
    own["modavd"]["commit"] = args.content
    here, there = without_paths(own), without_paths(data["own"])
    if differ := sorted(name for name in here.keys() | there.keys() if here.get(name) != there.get(name)):
        raise ValueError(f"The package from GitHub has other components: {', '.join(differ)}")
    release.save(path, {**data, "own": own})


def fetch_command(args):
    folder = args.folder.absolute()
    if not re.fullmatch(r"[1-9][0-9]*", args.run):
        path = Path(args.run).absolute()
        about = {"run": "", "attempt": "", "tools": "", "path": str(path),
                 "digest": "sha256:" + release.sha(path) if path.is_file() else ""}
    else:
        # What was downloaded once is used again: the artifact is gone after some days.
        known = [(int(m[1]), path) for path in folder.glob(f"{args.run}-*.json")
                 if (m := re.fullmatch(rf"{args.run}-([1-9][0-9]*)\.json", path.name))]
        known.sort(key=lambda candidate: candidate[0])
        about = release.load(known[-1][1]) if known else None
        if not about or not Path(about["path"]).is_file() or "sha256:" + release.sha(about["path"]) != about["digest"]:
            run = api(f"repos/{REPO}/actions/runs/{args.run}")
            listed = api(f"repos/{REPO}/actions/runs/{args.run}/artifacts?per_page=100")["artifacts"]
            artifact = check_run(run, listed, release.package_name(args.version))
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"{args.run}-{run['run_attempt']}.zip"
            download(artifact, target)
            about = {"run": str(run["id"]), "attempt": str(run["run_attempt"]), "tools": run["head_sha"],
                     "digest": artifact["digest"], "path": str(target)}
            release.save(target.with_suffix(".json"), about)
    with artifact_files(about["path"]) as files:
        if BUILT_FROM not in files:
            raise ValueError(f"The artifact has no {BUILT_FROM}: it was assembled with older tools, run the workflow again")
        with files[BUILT_FROM]() as stream:
            built = json.loads(stream.read(1 << 20))
    if about["run"] and (built.get("run_id"), built.get("tools")) != (about["run"], about["tools"]):
        raise ValueError(f"{BUILT_FROM} is of run {built.get('run_id')} at {built.get('tools')}, not of run {about['run']} at {about['tools']}")
    if built.get("version") != args.version or any(not re.fullmatch(r"[0-9a-f]{40}", str(built.get(k))) for k in ("content", "tools")):
        raise ValueError(f"{BUILT_FROM} is for {built.get('version')!r}, not {args.version}, or names no commits")
    print(json.dumps({**about, "tools": built["tools"], "content": built["content"]}))


def import_command(args):
    args.build, args.next_only = release.normalize_build(args.build), True
    restore(args.path, args.output, args.version, args.build)
    check_inputs(args.output, {
        "version": args.version, "build": args.build, "content commit": args.content, "Next-only": True,
        "minimum updater": args.min_updater.removeprefix("v"), "new engine": release.sha(args.next_engine),
        "window": release.sha(args.window_archive), "component table": release.sha(args.resolved_components)})
    adopt_components(args.output, args)
    release.sync_manifests(Path(args.output) / "source", Path(args.repository))
    print(f"Package of {args.version} restored from {Path(args.path).name}: same content, engine, window and components")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("fetch")
    p.add_argument("--run", required=True, help="number of the workflow run, or an artifact that is already here")
    p.add_argument("--folder", required=True, type=Path, help="where downloads are kept")
    p.set_defaults(action=fetch_command)
    q = sub.add_parser("import")
    for name in ("path", "build", "content", "min-updater", "output", "repository", "component-cache",
                 "resolved-components", "next-engine", "window-archive"):
        q.add_argument("--" + name, required=True)
    q.add_argument("--protect", action="append", default=[])
    q.set_defaults(action=import_command)
    for command in (p, q):
        command.add_argument("--version", required=True)
    args = parser.parse_args()
    try:
        args.action(args)
    except (ValueError, OSError, KeyError, RuntimeError, zipfile.BadZipFile) as exc:
        print(f"ERROR [{args.command}]: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())