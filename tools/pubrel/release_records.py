"""What a release publishes: its list of packages, and its record archive, read without extracting it to disk."""
from io import BytesIO
import re
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError


REQUIRED = ("md", "assets.json", "SHA256SUMS.txt", "sources.SHA256SUMS.txt",
            "components.json", "issues.json", "changelog.json", "changelog-held.json")
LIMIT = 16 * 1024 * 1024


# Up to this version a release had one package, with the community interfaces in it and in its manifest (ModAVD#781).
LAST_SINGLE_PACKAGE = (0, 59, 0)


def release_packages(version):
    """The packages of a new release, standard ones first. Every step after assembly reads this list from snapshot.json,
    later ones from assets.json. full: the standard package plus the community interfaces, on GitHub only."""
    return [{"file": f"ModAVD-{version}-win-x64{'-full' if full else ''}.zip", "platform": "win-x64", "full": full}
            for full in (False, True)]


def recorded_packages(version, assets):
    """The same list out of <version>.assets.json, checked. A release up to LAST_SINGLE_PACKAGE has no list."""
    single = tuple(map(int, version.split("."))) <= LAST_SINGLE_PACKAGE
    packages = [{"file": name, **{k: record.get(k) for k in ("platform", "full")}}
                for name, record in assets.items() if {"platform", "full"} & set(record)]
    if single and not packages:
        return release_packages(version)[:1]
    for p in packages:
        if (not re.fullmatch(r"(win|linux|macos)-(x64|arm64)", str(p["platform"])) or type(p["full"]) is not bool
                or p["file"] != f"ModAVD-{version}-{p['platform']}{'-full' if p['full'] else ''}.zip"):
            raise ValueError(f"{version}.assets.json: {p['file']} is not named after its platform and kind")
        if p["full"] and not any(q["platform"] == p["platform"] and not q["full"] for q in packages):
            raise ValueError(f"{version}.assets.json: {p['file']} without its standard package")
    # Another platform may miss a release; Windows always has both.
    if missing := [p["file"] for p in release_packages(version) if p["platform"] == "win-x64" and p not in packages]:
        raise ValueError(f"{version}.assets.json does not list {', '.join(missing)}")
    return sorted(packages, key=lambda p: (p["platform"], p["full"]))


def archive_name(version):
    return f"ModAVD-{version}-release-record.zip"


def read_archive(raw, version):
    required = {f"{version}.{suffix}" for suffix in REQUIRED}
    allowed = required | {f"{version}.engine-sources.json"}
    records = {}
    where = archive_name(version)
    try:
        with ZipFile(BytesIO(raw)) as archive:
            for info in archive.infolist():
                name = info.orig_filename
                where = name
                if name not in allowed:
                    raise ValueError(f"{archive_name(version)}: unexpected member {name!r}")
                if name in records:
                    raise ValueError(f"{archive_name(version)}: duplicate member {name!r}")
                if info.file_size > LIMIT:
                    raise ValueError(f"{archive_name(version)}: member {name!r} exceeds 16 MiB")
                data = archive.read(info)
                if len(data) != info.file_size:
                    raise ValueError(f"{archive_name(version)}: member {name!r} is not the size the archive declares")
                records[name] = data
    except (BadZipFile, EOFError, OSError, RuntimeError, UnicodeError, ZlibError) as exc:
        raise ValueError(f"{archive_name(version)}: cannot read {where!r}: {exc}") from exc
    if missing := required - records.keys():
        raise ValueError(f"{archive_name(version)}: missing {', '.join(sorted(missing))}")
    return records
