"""Read the version-specific release record archive without extracting it to disk."""
from io import BytesIO
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError


REQUIRED = ("md", "assets.json", "SHA256SUMS.txt", "sources.SHA256SUMS.txt",
            "components.json", "issues.json", "changelog.json", "changelog-held.json")
LIMIT = 16 * 1024 * 1024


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
