"""Take the package that GitHub Actions assembled into a release, without its large files. The run of package-windows.yml
leaves one artifact for each package and for the source bundle, and a small one with the records: everything the later
steps read, laid out like the output folder of release.ps1. The packages stay on GitHub.

  record   in the workflow, before the upload: check the packages once more and write the records.
  fetch    the records of a run, checked against what GitHub says about the run. --run may also be records that are
           already here (ZIP or folder); then nothing says where they are from, so release-chain.ps1 only allows that in
           a dry run. Prints one JSON object about it.
  import   make the output folder from the records and compare what the package was made from with this release's inputs.
  check    the records in the output folder against each other, for a chain that goes on with it.
  package  download one file of the run, the standard package for the regression, and check it against the records.

A run does not tell its inputs, so logs/built-from.json does: the tools on main write it during the run. The hashes in the
records are held against the real files by release-draft.yml, which makes the draft release out of the other artifacts.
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
SUMS = "SHA256SUMS.txt"
# What is copied out of the output folder. The source archives, the packages and their unpacked folders stay behind.
RECORDS = (OWNER, "snapshot.json", SUMS, "release-assets.json", "release-notes.md", "removed-files.txt", "patches/BASE.md",
           "patches/series.json", f"source/{SUMS}", "source/SOURCES.txt", BUILT_FROM, "logs/incoming.json", "logs/patch-dirs.json",
           "logs/patch-series.json", "logs/privacy.json", "logs/verify-zip.json")
MORE_RECORDS = ("logs/*", "patches/**/*", "source/engine-sources.json", "source/manifest-*.xml", "platforms/*.json")


def records_name(version):
    """The artifact with the records. The others are named after their one file, without the extension."""
    return f"ModAVD-{version}-records"


def manifest_records(version):
    """The manifests of the standard and the full package, where the packages would have them unpacked"""
    return [f"release/{Path(p['file']).stem}/{release.MANIFEST}" for p in release.release_records.release_packages(version)]


def origin(run):
    """Where a run is from: the repositories, the workflow file and the branch"""
    return {**{key: (run.get(key) or {}).get("full_name") for key in ("repository", "head_repository")},
            "path": str(run.get("path")).split("@")[0], "head_branch": run.get("head_branch")}


WANTED = {"repository": REPO, "head_repository": REPO, "path": WORKFLOW, "event": "workflow_dispatch", "head_branch": "main"}


def check_run(run, artifacts, name):
    """The one artifact `name` that the latest attempt of this run left. Everything here is GitHub's own statement."""
    check_origin(run, {**WANTED, "status": "completed", "conclusion": "success"})
    # Another attempt's artifact of the same name stays listed.
    found = [a for a in artifacts if a["name"] == name and a["created_at"] >= run["run_started_at"]]
    if len(found) != 1:
        raise ValueError(f"Run {run['id']} attempt {run['run_attempt']} has {len(found)} artifacts named {name}, expected one")
    if not usable(found[0]):
        raise ValueError(f"Run {run['id']}: the artifact {name} has expired or has no digest; run the workflow again")
    return found[0]


def usable(artifact):
    return not artifact.get("expired") and bool(re.fullmatch(r"sha256:[0-9a-f]{64}", str(artifact.get("digest"))))


def check_origin(run, want=WANTED):
    got = {**{key: run.get(key) for key in want}, **origin(run)}
    for key, value in want.items():
        if got[key] != value:
            raise ValueError(f"Run {run.get('id')}: {key} is {got[key]!r}, expected {value!r}")
    if not re.fullmatch(r"[0-9a-f]{40}", str(run.get("head_sha"))):
        raise ValueError(f"Run {run.get('id')}: no commit")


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


def list_run(run_id):
    """The run and its artifacts, as GitHub has them"""
    return api(f"repos/{REPO}/actions/runs/{run_id}"), api(f"repos/{REPO}/actions/runs/{run_id}/artifacts?per_page=100")["artifacts"]


def take_file(run, listed, name, target, digest):
    """The file `name` with this SHA-256, alone in its artifact. Every attempt of a run assembles other files, and those of an earlier
    attempt stay: the hash says which one it is, whatever became of the run since."""
    check_origin(run)
    archive, seen = target.with_name(name + ".artifact.zip"), []
    for artifact in sorted((a for a in listed if a["name"] == Path(name).stem and usable(a)), key=lambda a: a["created_at"], reverse=True):
        download(artifact, archive)
        try:
            with zipfile.ZipFile(archive) as z:
                members = safe_members(z)
                if set(members) != {name}:
                    raise ValueError(f"The artifact {Path(name).stem} must hold {name} alone, it has {', '.join(sorted(members)[:5])}")
                with z.open(members[name]) as stream:
                    write_new(target, stream)
        finally:
            archive.unlink()
        seen.append(release.sha(target))
        if seen[-1] == digest:
            return
        target.unlink()
    raise ValueError(f"Run {run['id']} has no {name} with the recorded SHA-256 {digest}; it has {', '.join(seen) or 'none that has not expired'}. Before "
                     "the release PR is merged: start package-windows.yml anew (not Re-run), take in the new run and commit its records")


@contextmanager
def artifact_files(path):
    """{path below the output folder: opener} of the records, a ZIP or a folder"""
    path = Path(path)
    if path.is_dir():
        release.no_links(path)
        yield {p.relative_to(path).as_posix(): (lambda p=p: p.open("rb")) for p in path.rglob("*") if p.is_file()}
        return
    with zipfile.ZipFile(path) as archive:
        yield {name: (lambda info=info: archive.open(info)) for name, info in safe_members(archive).items()}


def safe_members(archive):
    """{path: entry} of the files in a ZIP, with only paths that are written as they are read, on Windows too."""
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
        if name.lower() in folded:
            raise ValueError(f"Twice the same path: {name}")
        folded.add(name.lower())
        found[name] = info
    return found


def write_new(target, stream):
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as out:
        shutil.copyfileobj(stream, out, 1 << 20)


def recorded_files(version, assets, sums_text, where=""):
    """{name: (bytes, sha256)} of every package and source bundle, and the packages. The two records must agree."""
    packages = release.release_records.recorded_packages(version, assets)
    names = release.release_records.release_files(version, packages)
    sums = release.parse_sums(sums_text, f"{where}{SUMS}")
    if set(sums) != set(names):
        raise ValueError(f"{where}{SUMS} lists {', '.join(sorted(sums))}, expected {', '.join(sorted(names))}")
    files = {}
    for name in sums:
        size, digest = assets[name].get("bytes"), assets[name].get("sha256")
        if digest != sums[name] or type(size) is not int or size <= 0:
            raise ValueError(f"The assets.json and SHA256SUMS.txt records differ for {name}")
        files[name] = (size, digest)
    return files, packages


def check_records(folder, version):
    """The records of the two Windows packages say the same thing everywhere: what verify-zip compared when the packages
    were unpacked, as far as it does not take the packages. Other platforms may have joined."""
    folder = Path(folder)
    manifests = manifest_records(version)
    if missing := [name for name in (*RECORDS, *manifests) if not (folder / name).is_file()]:
        raise ValueError(f"The records lack {', '.join(missing)}: not those of a package, or assembled with older tools; run the workflow again")
    data, assets = release.load(folder / "snapshot.json"), release.load(folder / "release-assets.json")
    files, packages = recorded_files(version, assets, (folder / SUMS).read_text(encoding="utf-8"))
    windows = [p for p in packages if p["platform"] == release.release_records.WINDOWS]
    if data.get("version") != version or data.get("packages") != packages or windows != release.release_records.release_packages(version):
        raise ValueError(f"The records are not of the two Windows packages of {version}")
    if release.read_sums(folder / f"source/{SUMS}") != {n: r["sha256"] for n, r in assets.items() if n not in files}:
        raise ValueError(f"release-assets.json and source/{SUMS} list different source files")
    release.checks.check_notes(folder / "release-notes.md", folder / SUMS, {n: size for n, (size, _) in files.items()})
    standard, full = ((folder / name).read_bytes() for name in manifests)
    if standard != full:
        raise ValueError(f"The full package has another {release.MANIFEST} than the standard one")
    manifest = json.loads(standard)
    expected = {"version": f"v{version}", "build": release.build_number(data["build"]),
                **{k: data.get(k) for k in ("upstream", "components", "engine_next", "window", "next_only", "min_updater")}}
    if differ := [k for k, value in expected.items() if manifest.get(k) != value]:
        raise ValueError(f"{release.MANIFEST} differs from the packing snapshot: {', '.join(differ)}")
    verified = release.load(folder / "logs/verify-zip.json")
    if verified.get("files") != len(manifest["files"]) + 1 or verified.get("hash_differences") != 0:
        raise ValueError(f"logs/verify-zip.json is not of the package with this {release.MANIFEST}")
    if release.load(folder / "logs/privacy.json")["failures"]:
        raise ValueError("logs/privacy.json has failures")


def restore(path, output, version, build):
    """The output folder with the records in it. The owner is this machine, not the runner."""
    output = Path(output)
    output.mkdir(parents=True)
    release.owned(SimpleNamespace(output=str(output), build=build), create=True)
    with artifact_files(path) as files:
        for name, stream in files.items():
            if name != OWNER:
                with stream() as source:
                    write_new(output / name, source)
    check_records(output, version)


def check_inputs(output, expected):
    """What the package was made from against this release's choice; the message names what differs."""
    built = release.load(Path(output) / BUILT_FROM)
    data = release.load(Path(output) / "snapshot.json")
    engine = (data.get("engine_next") or {}).get("artifact") or {}
    window = (data.get("window_runtime") or {}).get("archive") or {}
    got = {"version": data.get("version"), "build": data.get("build"), "content commit": built.get("content"),
           "Next-only": data.get("next_only"), "minimum updater": str(data.get("min_updater")).removeprefix("v"),
           "new engine": engine.get("sha256"), "window": window.get("sha256"),
           "component table": data.get("component_resolution_sha256"),
           "minor reason": data.get("minor_reason", ""), "major reason": data.get("major_reason", "")}
    if wrong := [f"{key}: the package has {got[key]}, this release {expected[key]}" for key in got if got[key] != expected[key]]:
        raise ValueError("The package from GitHub was made from something else. " + "; ".join(wrong))


def without_paths(own):
    """own of snapshot.json without the paths of the machine that assembled the package"""
    paths = {"repo", "archive_path", "source_checkout"}
    return {name: ({k: v for k, v in part.items() if k not in paths or (k == "repo" and str(v).startswith("ModAVD/"))}
                   if isinstance(part, dict) else part) for name, part in own.items()}


def check_components(output, args):
    """Work out the components again here, from their releases, and compare."""
    data = release.load(Path(output) / "snapshot.json")
    own = json.loads(json.dumps(release.public_sources(args)))
    own["modavd"]["commit"] = args.content
    here, there = without_paths(own), without_paths(data["own"])
    if differ := sorted(name for name in here.keys() | there.keys() if here.get(name) != there.get(name)):
        raise ValueError(f"The package from GitHub has other components: {', '.join(differ)}")


def record_command(args):
    """verify-zip (step 3 of release.ps1) compared the packages with their folders and each other. Nothing may have
    touched them since: hash what is uploaded now, and take the manifests out of these very files."""
    package, target, version = args.package, args.records, args.version
    files, _ = recorded_files(version, release.load(package / "release-assets.json"), (package / SUMS).read_text(encoding="utf-8"))
    stamped = {name: entry for path in package.glob("platforms/*.json") for name, entry in release.load(path)["files"].items()}
    for name, entry in stamped.items():
        if (package / name).stat().st_size != entry["bytes"] or release.sha(package / name) != entry["sha256"]:
            raise ValueError(f"{name} is not the file that platforms/ has the record of")
    for name, (size, digest) in files.items():
        if (package / name).stat().st_size != size or release.sha(package / name) != digest:
            raise ValueError(f"{name} is not the file that {SUMS} lists")
        with zipfile.ZipFile(package / name) as archive:
            safe_members(archive)
    target.mkdir(parents=True)
    for name in {*RECORDS, *(p.relative_to(package).as_posix() for glob in MORE_RECORDS for p in package.glob(glob) if p.is_file())}:
        if (package / name).is_file():   # check_records names what is missing
            release.copy(package / name, target / name)
    for name in manifest_records(version):
        with zipfile.ZipFile(package / (Path(name).parent.name + ".zip")) as archive, archive.open(release.MANIFEST) as stream:
            write_new(target / name, stream)
    check_records(target, version)
    size = sum(p.stat().st_size for p in target.rglob("*") if p.is_file())
    print(f"Records of {version}: {size:,} bytes; {len(files) + len(stamped)} files to upload have the recorded hashes")


def package_command(args):
    """One package of the run, for the regression. The records say which file it has to be."""
    names = release.release_records.release_files(args.version, release.release_records.release_packages(args.version))
    name = names[("standard", "full", "sources").index(args.which)]
    expected = release.read_sums(args.output / SUMS)[name]
    target = args.folder.absolute() / name
    if not target.is_file() or release.sha(target) != expected:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.unlink(missing_ok=True)
        take_file(*list_run(int(args.run)), name, target, expected)
    print(f"{expected}  {target}")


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
            run, listed = list_run(args.run)
            artifact = check_run(run, listed, records_name(args.version))
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"{args.run}-{run['run_attempt']}.zip"
            download(artifact, target)
            about = {"run": str(run["id"]), "attempt": str(run["run_attempt"]), "tools": run["head_sha"],
                     "digest": artifact["digest"], "path": str(target)}
            release.save(target.with_suffix(".json"), about)
    with artifact_files(about["path"]) as files:
        if BUILT_FROM not in files:
            raise ValueError(f"The artifact has no {BUILT_FROM}: not the records of a package, or assembled with older tools; run the workflow again")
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
        "window": release.sha(args.window_archive), "component table": release.sha(args.resolved_components),
        "minor reason": args.minor_reason.strip(), "major reason": args.major_reason.strip()})
    check_components(args.output, args)
    release.sync_manifests(Path(args.output) / "source", Path(args.repository))
    print(f"Package of {args.version} taken in from {Path(args.path).name}: same content, engine, window and components")


def check_command(args):
    check_records(args.output, args.version)
    print(f"Records of {args.version}: checksums, assets, announcement, manifests and snapshot agree")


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
    for name in ("minor-reason", "major-reason"):
        q.add_argument("--" + name, default="")
    q.add_argument("--protect", action="append", default=[])
    q.set_defaults(action=import_command)
    r = sub.add_parser("record")
    r.add_argument("--package", required=True, type=Path, help="output folder of release.ps1")
    r.add_argument("--records", required=True, type=Path, help="new folder")
    r.set_defaults(action=record_command)
    c = sub.add_parser("check")
    c.add_argument("--output", required=True, type=Path)
    c.set_defaults(action=check_command)
    d = sub.add_parser("package")
    d.add_argument("--run", required=True, type=int)
    d.add_argument("--output", required=True, type=Path, help="output folder with the records")
    d.add_argument("--folder", required=True, type=Path, help="where the package goes")
    d.add_argument("--which", choices=("standard", "full", "sources"), default="standard")
    d.set_defaults(action=package_command)
    for command in (p, q, r, c, d):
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