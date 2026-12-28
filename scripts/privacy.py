"""Fail-closed privacy scanner shared by release packaging and public CI.

Exceptions pin a complete printable string and either the file SHA-256 or the
exact upstream file path. New strings still fail; no surname-wide exemption.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import zipfile

# Only generic rules live in this file. Rules that name private identifiers
# (real name, private email, hostname, local directories) sit in a
# privacy-private-rules.json that never enters this repository: the maintainer
# points MODAVD_PRIVATE_RULES (or --private-rules, or use_rules()) at it.
# Public CI runs without them; the release entry point refuses to scan unless
# they were loaded.
PUBLIC_RULES = {
    # name: (pattern, UTF-16 prefilter prefixes)
    "user-path": (r"[a-z]:[\\/]+Users[\\/]+[^\\/\s\"'<>|]+", ["Users"]),
}
PRIVATE_RULES_ENV = "MODAVD_PRIVATE_RULES"
OWN_HOME = "own-home"


def load_rule_specs(private_file):
    """The public rules plus those in `private_file` (None: public rules only). A named file must exist."""
    specs = dict(PUBLIC_RULES)
    if private_file is None:
        return specs, False
    private_file = Path(private_file)
    if not private_file.is_file():
        raise FileNotFoundError(f"Private privacy rules not found: {private_file}")
    for name, spec in json.loads(private_file.read_text(encoding="utf-8"))["rules"].items():
        specs[name] = (spec["pattern"], spec["prefixes"])
    return specs, True


def own_home_rule(home=None):
    """A rule for the home folder of whoever runs this, for a computer that must not have the private rules. `user-path`
    finds C:\\Users\\<anybody> already, but reviewed upstream files are excused from it, and it wants a drive letter. This one
    is a rule of its own, so that no exception for another one covers it, and takes any spelling: /c/Users/<name>, doubled
    backslashes, %5C and %2F, the 8.3 name. Its own exceptions have to pin the file (allowed_exception). A home folder that
    cannot be told from other text is an error, not a rule that finds nothing."""
    home = Path(home or os.path.expanduser("~"))
    parts = home.parts[1:]
    if not home.is_absolute() or len(parts) < 2 or not all(part.isascii() for part in parts):
        raise ValueError(f"Cannot scan for this home folder: {home}")
    *above, name = parts
    short = re.sub(r"[ .]", "", name)[:6]
    # Only the one slash in front of the first folder: a leading + takes forever on a long row of slashes.
    slash = r"(?:[\\/]|%5C|%2F)"
    pattern = slash + (slash + "+").join(re.escape(part) for part in above) + slash + "+(?:" + re.escape(name) + "|" + re.escape(short) + "~[0-9])"
    return pattern + r"(?![a-z0-9_-])", [above[-1]]


def use_rules(private_file, own_home=False):
    """Build the matchers from the public rules plus `private_file` (None: public rules only) and own_home_rule()."""
    global RULE_SPECS, PRIVATE_RULES_LOADED, PRIVATE_RULES_FILE, RULES, ANY_RULE, ASCII_CANDIDATE, U16_CANDIDATE, UTF8_PREFIX, NEEDLES
    RULE_SPECS, PRIVATE_RULES_LOADED = load_rule_specs(private_file)
    if own_home:
        RULE_SPECS[OWN_HOME] = own_home_rule()
    PRIVATE_RULES_FILE = Path(private_file) if private_file is not None else None
    RULES = {name: re.compile(pattern, re.I) for name, (pattern, _) in RULE_SPECS.items()}
    ANY_RULE = re.compile("|".join(rx.pattern for rx in RULES.values()), re.I)
    ASCII_CANDIDATE = re.compile(ANY_RULE.pattern.encode("ascii"), re.I)
    # UTF-16 prefix prefilter; full matching still uses RULES on decoded printable strings.
    PREFIXES = [prefix for _, prefixes in RULE_SPECS.values() for prefix in prefixes]
    U16_CANDIDATE = re.compile(b"|".join(re.escape(s.encode("utf-16le")) for s in PREFIXES), re.I)
    UTF8_PREFIX = re.compile(b"|".join(re.escape(s.encode("ascii")) for s in PREFIXES), re.I)
    NEEDLES = [s.lower().encode(e) for s in PREFIXES for e in ["ascii", "utf-16le"]]


use_rules(os.environ.get(PRIVATE_RULES_ENV) or None)


def printable_end(data, pos, encoding):
    """Return the next complete printable character boundary, or None."""
    if encoding == "utf-8":
        first = data[pos]
        width = (1 if first < 0x80 else 2 if 0xc2 <= first <= 0xdf else
                 3 if 0xe0 <= first <= 0xef else 4 if 0xf0 <= first <= 0xf4 else 0)
    else:
        if pos + 2 > len(data):
            return None
        unit = int.from_bytes(data[pos:pos+2], "little")
        width = 4 if 0xd800 <= unit <= 0xdbff else 2
    if not width or pos + width > len(data):
        return None
    try:
        char = data[pos:pos+width].decode(encoding)
    except UnicodeDecodeError:
        return None
    return pos + width if char.isprintable() else None


def unicode_strings(data):
    # Keep legacy ASCII candidates and allowlist hashes. Add only strings
    # whose rule match contains non-ASCII text, using complete characters.
    # Keep UTF-16LE only; a BE pass would duplicate shifted ASCII LE strings.
    for rx, encoding, step in [(UTF8_PREFIX, "utf-8", 1), (U16_CANDIDATE, "utf-16le", 2)]:
        previous_end = [-1] * step
        for match in rx.finditer(data):
            lo, hi = match.span()
            alignment = lo % step
            if lo < previous_end[alignment]:
                continue
            while lo >= step:
                starts = [lo-step] if step == 2 else range(max(0, lo-4), lo)
                start = next((p for p in starts if printable_end(data, p, encoding) == lo), None)
                if start is None and step == 2 and lo >= 4:
                    start = lo-4 if printable_end(data, lo-4, encoding) == lo else None
                if start is None:
                    break
                lo = start
            while hi < len(data):
                end = printable_end(data, hi, encoding)
                if end is None:
                    break
                hi = end
            # Overlapping strings suppress only prefixes on the same UTF-16 alignment.
            previous_end[alignment] = hi
            text = data[lo:hi].decode(encoding)
            if any(any(ord(c) > 127 for c in match.group()) for match in ANY_RULE.finditer(text)):
                yield text


def strings(data):
    # Find candidate strings directly, without allocating every string in large executables.
    for rx, encoding, width in [(ASCII_CANDIDATE, "ascii", 1), (U16_CANDIDATE, "utf-16le", 2)]:
        seen = set()
        for match in rx.finditer(data):
            lo, hi = match.span()
            if width == 1:
                while lo > 0 and 32 <= data[lo-1] <= 126:
                    lo -= 1
                while hi < len(data) and 32 <= data[hi] <= 126:
                    hi += 1
            else:
                while lo >= 2 and data[lo-1] == 0 and 32 <= data[lo-2] <= 126:
                    lo -= 2
                while hi+1 < len(data) and data[hi+1] == 0 and 32 <= data[hi] <= 126:
                    hi += 2
            if (lo, hi) not in seen:
                seen.add((lo, hi))
                try:
                    yield data[lo:hi].decode(encoding)
                except UnicodeDecodeError:
                    # The ASCII bytes regex can swallow non-ASCII bytes.
                    # Preserve the printable prefix and report the full span
                    # even when its bytes are not valid Unicode.
                    end = lo
                    while end < hi and 32 <= data[end] <= 126:
                        end += 1
                    if end > lo:
                        yield data[lo:end].decode("ascii")
                    yield data[lo:hi].decode("latin-1")
    yield from unicode_strings(data)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return
    for line in text.splitlines():
        if any(ord(c) > 127 for c in line):
            yield line


ARCHIVE_SUFFIXES = (".tar", ".tar.xz", ".tar.gz", ".tar.bz2")
MAX_TAR_MEMBERS = 250_000
MAX_TAR_MEMBER_BYTES = 512 * 1024 * 1024
MAX_TAR_TOTAL_BYTES = 16 * 1024 * 1024 * 1024


# The source bundle of a package built elsewhere (linux-x64): it holds the archives of its projects as they are, so what
# is in those is scanned too, one level deep.
PLATFORM_SOURCES = re.compile(r"ModAVD-[0-9.]+-[a-z0-9-]+-sources\.tar\.gz")
# The macOS package, built elsewhere too, is a ZIP and is read like the tar.gz of the others. No other ZIP is: what is in
# the Windows packages is scanned as files.
PLATFORM_ZIP = re.compile(r"ModAVD-[0-9.]+-macos-[a-z0-9]+\.zip")


def is_source_archive(name):
    return name.endswith(ARCHIVE_SUFFIXES) or bool(PLATFORM_ZIP.fullmatch(name))


def read_allowlist(allowlist):
    rules = json.loads(Path(allowlist).read_text(encoding="utf-8"))
    return (
        {(e["file_sha256"], e["rule"], e["string_sha256"]) for e in rules["exceptions"]
         if "file_sha256" in e and "path" not in e},
        {(e["path"], e["rule"], e["string_sha256"]) for e in rules["exceptions"]
         if "path" in e and "file_sha256" not in e},
        {(e["archive"], e["archive_sha256"], e["member"], e["member_sha256"], e["rule"])
         for e in rules.get("immutable_archive_members", [])},
        {(e["path"], e["file_sha256"], e["rule"], e["string_sha256"]) for e in rules["exceptions"]
         if "path" in e and "file_sha256" in e},
    )


def allowed_exception(entry, rules, archive_name=None):
    by_file, by_path, by_archive, by_path_and_file = rules
    rule, string = entry["rule"], entry["string_sha256"]
    # A combined entry may never grant either of its weaker matches on its own.
    return ((entry["path"], entry["file_sha256"], rule, string) in by_path_and_file or
            (entry["file_sha256"], rule, string) in by_file or
            # Upstream files can name the home folder of a common account, but then in these very bytes only.
            (rule != OWN_HOME and (entry["path"], rule, string) in by_path) or
            (archive_name, entry.get("archive_sha256"), entry.get("archive_member"), entry["file_sha256"], rule) in by_archive)


def safe_archive_members(archive):
    """Yield only regular, bounded members from the tar stream; never follow links."""
    seen = set()
    total = 0
    for count, member in enumerate(archive, 1):
        if count > MAX_TAR_MEMBERS:
            raise ValueError("Source archive has too many members")
        name = member.name.removeprefix("./")
        if member.isdir():
            name = name.rstrip("/")
            if name in ("", "."):
                continue
        parts = name.split("/")
        if (not name or any(p in ("", ".", "..") for p in parts)
                or chr(92) in name or ":" in name or any(ord(c) < 32 for c in name)):
            raise ValueError("Unsafe source archive member path")
        if member.isdir() or member.issym() or member.islnk():
            continue
        if not member.isfile() or member.issparse():
            raise ValueError("Unsupported source archive member type")
        if name in seen or not 0 <= member.size <= MAX_TAR_MEMBER_BYTES:
            raise ValueError("Duplicate or oversized source archive member")
        total += member.size
        if total > MAX_TAR_TOTAL_BYTES:
            raise ValueError("Uncompressed source archive size exceeds the scan limit")
        seen.add(name)
        with archive.extractfile(member) as data:
            yield member.name, data.read()


def safe_zip_members(archive):
    """The same for a ZIP. A link in it is a file with the target as its content, which is read as well."""
    seen = set()
    total = 0
    for count, info in enumerate(archive.infolist(), 1):
        if count > MAX_TAR_MEMBERS:
            raise ValueError("Package has too many members")
        name = info.orig_filename
        if (any(p in ("", ".", "..") for p in name.removesuffix("/").split("/"))
                or chr(92) in name or ":" in name or any(ord(c) < 32 for c in name)):
            raise ValueError("Unsafe package member path")
        if info.is_dir():
            continue
        if name in seen or not 0 <= info.file_size <= MAX_TAR_MEMBER_BYTES:
            raise ValueError("Duplicate or oversized package member")
        total += info.file_size
        if total > MAX_TAR_TOTAL_BYTES:
            raise ValueError("Uncompressed package size exceeds the scan limit")
        seen.add(name)
        yield name, archive.read(info)


def archive_members(stream, name):
    if PLATFORM_ZIP.fullmatch(name):
        with zipfile.ZipFile(stream) as source:
            yield from safe_zip_members(source)
    else:
        with tarfile.open(fileobj=stream, mode="r|*") as source:
            yield from safe_archive_members(source)


def scan_files(files, allowlist):
    rules = read_allowlist(allowlist)
    names_with_archive_exceptions = {name for name, *_ in rules[2]}
    report = {"files_scanned": 0, "failures": [], "allowed": []}
    def archive(stream, name, shown, nested):
        """The members of an archive called `name`, reported as `shown`!member."""
        archive_sha = None
        if name in names_with_archive_exceptions:
            # Hash the original bytes of the same opened input before awarding
            # any member exception. A modified or renamed archive is still scanned.
            archive_sha = hashlib.file_digest(stream, "sha256").hexdigest()
            stream.seek(0)
        for member, data in archive_members(stream, name):
            blob(shown + "!" + member, data, name, archive_sha, member)
            if nested and member.endswith(ARCHIVE_SUFFIXES):
                try:
                    archive(io.BytesIO(data), member.rsplit("/", 1)[-1], shown + "!" + member, False)
                except (tarfile.TarError, OSError, EOFError, ValueError) as exc:
                    # Upstream tests carry broken archives. Its bytes as they are were scanned above.
                    print(f"Not read as an archive: {shown}!{member}: {exc}", flush=True)
    def blob(name, data, archive_name=None, archive_sha=None, archive_member=None):
        report["files_scanned"] += 1
        lower = data.lower()
        if not any(needle in lower for needle in NEEDLES):
            return
        file_sha = None
        logical_path = archive_member or name.split("!", 1)[-1]
        if logical_path.startswith("ModAVD-") and "/" in logical_path:
            logical_path = logical_path.split("/", 1)[1]
        seen = set()
        for string in strings(data):
            if not ANY_RULE.search(string):
                continue
            for rule, rx in RULES.items():
                if not rx.search(string):
                    continue
                digest = hashlib.sha256(string.encode("utf-8")).hexdigest()
                if (rule, digest) in seen:
                    continue
                seen.add((rule, digest))
                if file_sha is None:
                    file_sha = hashlib.sha256(data).hexdigest()
                entry = {"file": name, "path": logical_path, "rule": rule, "file_sha256": file_sha, "string_sha256": digest}
                if archive_sha:
                    entry.update(archive_sha256=archive_sha, archive_member=archive_member)
                if allowed_exception(entry, rules, archive_name):
                    report["allowed"].append(entry)
                else:
                    matches = list(rx.finditer(string))
                    entry["sample"] = " | ".join(string[max(0, m.start()-80):m.end()+120] for m in matches)
                    report["failures"].append(entry)
    for path, name in files:
        path = Path(path)
        if is_source_archive(name):
            print(f"Scanning source members: {name}", flush=True)
            with path.open("rb") as source:
                archive(source, name, name, bool(PLATFORM_SOURCES.fullmatch(name)))
        else:
            blob(name, path.read_bytes())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--allowlist", type=Path, default=Path(__file__).with_name("privacy-allowlist.json"))
    parser.add_argument("--report", type=Path)
    parser.add_argument("--private-rules", type=Path, help=f"private rules file (default: ${PRIVATE_RULES_ENV}, else none)")
    args = parser.parse_args()
    if args.private_rules:
        use_rules(args.private_rules)
    # CI scans tracked repository files, never .git internals or arbitrary local artifacts.
    names = subprocess.check_output(["git", "-C", str(args.root), "ls-files", "-z"]).decode("utf-8").split("\0")
    files = [(args.root / name, name) for name in names if name]
    report = scan_files(files, args.allowlist)
    if args.report:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    private = f"private rules {PRIVATE_RULES_FILE}" if PRIVATE_RULES_LOADED else "public rules only"
    print(f"Privacy: {report['files_scanned']} files; {len(report['allowed'])} allowed; {len(report['failures'])} failures ({private})")
    for item in report["failures"][:20]:
        print(f"  {item['file']}: {item['rule']}: {item['sample'][:120]}")
    return bool(report["failures"])


if __name__ == "__main__":
    sys.exit(main())
