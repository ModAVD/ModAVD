"""Step 4 of publish-prebuilt.ps1: unpack the ZIP into a new folder and scan every file of it, with the manifest, the release
notes and the checksums, for private names and paths.

  python -B -I -X utf8 prebuilt_scan.py (--rules <private rules> | --public-rules-only) --scripts <scripts of the checkout>
      --archive <ZIP> --folder <new folder> [--inner <top folder in the ZIP/>] --place <where it is in the package/> [file ...]

With the public rules only, the home folder of whoever runs this is refused as well. The allowlist goes by the path in the
package, so the files of the ZIP are named below --place. Returns 0 only without failures.
"""
import argparse
import contextlib
import os
from pathlib import Path
import sys
import zipfile


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--rules")
    which.add_argument("--public-rules-only", action="store_true")
    for name in ("scripts", "archive", "folder", "place"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--inner", default="")
    parser.add_argument("files", nargs="*")
    args = parser.parse_args()
    # Only what the command line says counts, not what this computer happens to have configured.
    os.environ.pop("MODAVD_PRIVATE_RULES", None)
    sys.path.insert(0, args.scripts)
    import privacy
    if args.public_rules_only:
        privacy.use_rules(None, own_home=True)
    else:   # a release branch may still have a scanner that does not know own_home
        privacy.use_rules(args.rules)
    folder = Path(args.folder)
    folder.mkdir()
    with zipfile.ZipFile(args.archive) as archive:
        archive.extractall(folder)   # drops drives, leading slashes and .. from the paths
    unpacked = [p for p in sorted(folder.rglob("*")) if p.is_file()]
    if not unpacked:
        print("ZIP 是空的")
        return 2
    files = [(p, args.place + p.relative_to(folder).as_posix().removeprefix(args.inner)) for p in unpacked]
    with contextlib.redirect_stdout(sys.stderr):
        report = privacy.scan_files(files + [(p, Path(p).name) for p in args.files], Path(args.scripts) / "privacy-allowlist.json")
    for entry in report["failures"]:
        print(entry["file"], entry["rule"])
    print(f"{report['files_scanned']} 个文件，{len(report['failures'])} 失败")
    return 1 if report["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
