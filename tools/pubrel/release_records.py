"""What a release publishes: its list of packages, and its record archive, read without extracting it to disk."""
from io import BytesIO
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError


REQUIRED = ("md", "assets.json", "SHA256SUMS.txt", "sources.SHA256SUMS.txt",
            "components.json", "issues.json", "changelog.json", "changelog-held.json")
LIMIT = 16 * 1024 * 1024


# Up to this version a release had one package, with the community interfaces in it and in its manifest (ModAVD#781).
LAST_SINGLE_PACKAGE = (0, 59, 0)


WINDOWS = "win-x64"
# The package of every platform a release may carry, by extension. Those other than Windows are built elsewhere, by ports/<port>/,
# and taken in: desktop_package.py checks them. Another platform needs its check there and in the maintainer's publish script.
EXTENSIONS = {WINDOWS: ".zip", "linux-x64": ".tar.gz", "macos-arm64": ".zip"}
# The version inside a Linux or macOS package that is registered without one. Its file names have none at all. The run that
# assembles a release puts the release's version in (desktop_package.stamp). No release can have this number.
UNVERSIONED = "0.0.0"


def port(platform):
    """The folder of a platform's own files, below ports/ and tests/."""
    return platform.partition("-")[0]


def release_packages(version):
    """The Windows packages of a new release, standard ones first. Every step after assembly reads the package list from
    snapshot.json, later ones from assets.json. full: the standard package plus the community interfaces, on GitHub only."""
    return [{"file": f"ModAVD-{version}-win-x64{'-full' if full else ''}.zip", "platform": WINDOWS, "full": full}
            for full in (False, True)]


def platform_package(version, platform):
    """The one package of a platform other than Windows. It is built elsewhere and only taken in here."""
    if platform == WINDOWS or platform not in EXTENSIONS:
        raise ValueError(f"No single package for platform {platform!r}")
    return {"file": file_stem(version, platform) + EXTENSIONS[platform], "platform": platform, "full": False}


def file_stem(version, platform):
    return f"ModAVD-{platform}" if version == UNVERSIONED else f"ModAVD-{version}-{platform}"


def has_windows(packages):
    return any(p["platform"] == WINDOWS for p in packages)


def source_files(version, packages):
    """The source bundles that go with `packages`: one for the Windows packages, one for each other platform."""
    return [f"ModAVD-{version}-sources.zip"] * has_windows(packages) + [
        f"{file_stem(version, p['platform'])}-sources.tar.gz" for p in packages if p["platform"] != WINDOWS]


def release_files(version, packages):
    """Everything SHA256SUMS.txt lists, in table order: Windows with its sources, then each other platform with its own."""
    windows = [p for p in packages if p["platform"] == WINDOWS]
    names = [p["file"] for p in windows] + source_files(version, windows)
    for p in packages:
        if p["platform"] != WINDOWS:
            names += [p["file"], *source_files(version, [p])]
    return names


def check_packages(version, packages, where):
    """`packages` as a release after LAST_SINGLE_PACKAGE may have them: at least one platform; Windows always as the
    standard and the full package; any other platform with one package. Returns them in table order."""
    if not packages:
        raise ValueError(f"{where} lists no package")
    names = [p["file"] for p in packages]
    expected = []
    for platform in EXTENSIONS:
        if any(p["platform"] == platform for p in packages):
            expected += release_packages(version) if platform == WINDOWS else [platform_package(version, platform)]
    for p in packages:
        if type(p["full"]) is not bool or p not in expected or names.count(p["file"]) != 1:
            raise ValueError(f"{where}: {p['file']} is not named after its platform and kind")
    if missing := [p["file"] for p in expected if p not in packages]:
        raise ValueError(f"{where} does not list {', '.join(missing)}")
    return expected


def recorded_packages(version, assets):
    """The same list out of <version>.assets.json, checked. A release up to LAST_SINGLE_PACKAGE has no list."""
    single = tuple(map(int, version.split("."))) <= LAST_SINGLE_PACKAGE
    packages = [{"file": name, **{k: record.get(k) for k in ("platform", "full")}}
                for name, record in assets.items() if {"platform", "full"} & set(record)]
    if single and not packages:
        return release_packages(version)[:1]
    return check_packages(version, packages, f"{version}.assets.json")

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
