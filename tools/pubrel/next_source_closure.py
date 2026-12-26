"""Offline, release-only verification of the reviewed Windows Next source offer."""
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile
import zipfile


LOCK_PATH = Path(__file__).resolve().parent / "config" / "next-source-lock.json"
LOCK_NAME = LOCK_PATH.name
BASELINE_DIR = "next-sources"
SOURCES_BEGIN = "[modavd-next-third-party-sources]"
SOURCES_END = "[/modavd-next-third-party-sources]"
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
SHA1 = re.compile(r"[0-9a-f]{40}\Z")
FILENAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\Z")
FIRMWARE_PATH = re.compile(r"(?:keymaps/)?[A-Za-z0-9][A-Za-z0-9_.-]*\Z")


def load_lock():
    def unique_pairs(pairs):
        result = {}
        folded = set()
        for key, value in pairs:
            if key.casefold() in folded:
                raise ValueError(f"Next source lock: duplicate key {key}")
            folded.add(key.casefold())
            result[key] = value
        return result

    lock = json.loads(LOCK_PATH.read_text(encoding="utf-8"), object_pairs_hook=unique_pairs)
    if lock.get("schema") != 1 or lock.get("platform") != "windows-x86_64":
        raise ValueError("Next source lock: expected Windows x86-64 schema 1")
    return lock


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checked_file(root, rel, record, message="missing or changed pinned file"):
    path = root / rel
    if (not path.is_file() or path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())
            or path.stat().st_size != record["size"] or sha256(path) != record["sha256"]):
        raise ValueError(f"Next source offer: {message}: {rel}")
    return path


def check_sevenzip_module(src, source):
    # Verify the original SRI and the contents of the fixed registry module as
    # well as the outer archive digest. Never extract members to paths.
    original = src / source["archive"]
    sri = "sha256-" + base64.b64encode(bytes.fromhex(sha256(original))).decode("ascii")
    with tarfile.open(src / source["module"], "r:gz") as tar:
        files = {}
        for info in tar.getmembers():
            if info.isdir():
                continue
            name = info.name
            if not re.fullmatch(r"(?:(?:overlay|patches)/)?[A-Za-z0-9_.-]+", name) or not info.isfile() or name in files:
                raise ValueError(f"Next source offer: invalid 7-Zip Bazel module member {name}")
            files[name] = hashlib.sha256(tar.extractfile(info).read()).digest()
        expected = source["members_sha256"]
        if {n: d.hex() for n, d in files.items()} != expected or sri != source["sri"]:
            raise ValueError("Next source offer: 7-Zip archive or registry module differs")
        payload = tar.extractfile("source.json").read()
    pin = json.loads(payload)
    declared = {f"{directory}/{name}": sri
                for field, directory in (("patches", "patches"), ("overlay", "overlay"))
                for name, sri in pin[field].items()}
    actual = {n: "sha256-" + base64.b64encode(files[n]).decode("ascii") for n in declared if n in files}
    if (sri != pin["integrity"] or pin["url"] != source["url"] or actual != declared
            or pin["strip_prefix"] != source["strip_prefix"] or pin["patch_strip"] != source["patch_strip"]
            or set(files) != set(declared) | {"source.json", "MODULE.bazel"}):
        raise ValueError("Next source offer: 7-Zip registry URL, SRI, patches or overlays differ")


def check_x264_registration(lock):
    x264 = lock["components"]["x264"]
    assets = lock["assets"]
    names = [x264.get(field) for field in ("source_archive", "patch_archive", "aosp_build_script")]
    if (x264.get("source_origin") != "aosp-archive" or x264.get("api_build") != 148
            or not SHA1.fullmatch(x264.get("archive_revision", "")) or
            not SHA1.fullmatch(x264.get("build_script_revision", "")) or len(set(names)) != len(names)
            or any(name not in assets for name in names)
            or not FILENAME.fullmatch(x264.get("snapshot_prefix", ""))):
        raise ValueError("Next source offer: no complete registered x264 API 148 archive and AOSP materials")
    return x264


def check_x264_snapshot(src, lock):
    x264 = check_x264_registration(lock)
    # The source offer records a verified API-148 snapshot, not an assertion
    # that its revision built the opaque AOSP Windows prebuilt.
    with tarfile.open(src / x264["source_archive"], "r:bz2") as tar:
        name = f"{x264['snapshot_prefix']}/x264.h"
        matches = [entry for entry in tar if entry.name == name]
        if len(matches) != 1 or not matches[0].isfile() or matches[0].size > 100_000:
            raise ValueError("Next source offer: missing or invalid x264 snapshot header")
        if not re.search(rb"(?m)^#define[ \t]+X264_BUILD[ \t]+148[ \t]*\r?$",
                         tar.extractfile(matches[0]).read()):
            raise ValueError("Next source offer: x264 snapshot header is not API build 148")


BUILD_INPUTS = "thirdPartyInputs"
BUILD_INPUT_SHAPES = {
    "ffmpeg": {"commit": SHA1},
    "x264": {"version": FILENAME, "module_sha256": SHA256, "build_sha256": SHA256,
             "prebuilt_sha256": SHA256, "headers_sha256": SHA256},
    "glib": {"version": FILENAME, "module_sha256": SHA256, "registry_source_sha256": SHA256,
             "resolved_build_sha256": SHA256},
    "sevenzip": {"version": FILENAME, "module_sha256": SHA256, "registry_source_sha256": SHA256,
                 "resolved_tree_sha256": SHA256},
}
UPDATE_INPUTS = ("Review the candidate and its corresponding source inputs, update next-source-lock.json "
                 "and its pinned originals if necessary; see tools/pubrel/NEXT-SOURCE-OFFER.md.")


def valid_build_inputs(inputs):
    if not isinstance(inputs, dict) or inputs.keys() != BUILD_INPUT_SHAPES.keys():
        return False
    for name, shape in BUILD_INPUT_SHAPES.items():
        group = inputs[name]
        if (not isinstance(group, dict) or group.keys() != shape.keys()
                or any(not isinstance(group[key], str) or not pattern.fullmatch(group[key])
                       for key, pattern in shape.items())):
            return False
    return True


def check_build_inputs(lock, info, base):
    expected = lock.get("reviewed_build_inputs")
    if not valid_build_inputs(expected):
        raise ValueError("Next source lock: malformed or incomplete reviewed third-party input identifiers")
    # Check both records even for the immutable old ZIP. The source payload
    # must still come from the registration for that historical Windows build.
    ff = lock["components"]["ffmpeg"]
    glib = lock["components"]["glib"]
    seven = lock["components"]["sevenzip"]
    x264 = lock["components"]["x264"]
    if (expected["x264"]["version"] != f"0.{x264['api_build']}"
            or expected["x264"]["prebuilt_sha256"] != x264.get("prebuilt_sha256")):
        raise ValueError("Next source lock: x264 build version/API or prebuilt hash disagrees with its source registration")
    if (expected["ffmpeg"]["commit"] != ff["aosp_commit"]
            or expected["sevenzip"]["version"] != seven["upstream_tag"]
            or expected["sevenzip"]["module_sha256"] != seven["members_sha256"]["MODULE.bazel"]
            or expected["sevenzip"]["registry_source_sha256"] != seven["members_sha256"]["source.json"]
            or any(expected["glib"][field] != glib.get(field) for field in BUILD_INPUT_SHAPES["glib"])):
        raise ValueError("Next source lock: reviewed build identifiers do not match the pinned source registration")
    if BUILD_INPUTS not in info:
        # An already released, byte-for-byte pinned engine predates provenance.
        # This is not a wildcard and doesn't excuse a malformed present field.
        reference = lock["aosp_source_bases"][base]
        pin = reference.get("reference_engine_zip_sha256")
        if (isinstance(pin, str) and SHA256.fullmatch(pin)
                and info["artifact"]["sha256"] == pin and info["version"] == reference.get("version")):
            return
        raise ValueError("Next source offer: engine lacks third-party input identifiers and is not the "
                         "exact registered legacy ZIP. Rebuild with current build-next.ps1. " + UPDATE_INPUTS)
    actual = info[BUILD_INPUTS]
    if not valid_build_inputs(actual):
        raise ValueError("Next source offer: malformed or incomplete third-party input identifiers. " + UPDATE_INPUTS)
    changed = [name for name, profile in expected.items() if actual[name] != profile]
    if changed:
        raise ValueError("Next source offer: selected third-party inputs changed: " + ", ".join(changed)
                         + ". " + UPDATE_INPUTS)


def check_engine_base(lock, info):
    check_x264_registration(lock)
    base = info.get("base_commit")
    if not isinstance(base, str) or not SHA1.fullmatch(base) or base not in lock["aosp_source_bases"]:
        raise ValueError("Next source offer: unregistered AOSP Goldfish base. Review the candidate's "
                         "dependency source inputs and update next-source-lock.json; see tools/pubrel/NEXT-SOURCE-OFFER.md.")
    check_build_inputs(lock, info, base)
    return base


def check_assets(src, lock):
    if not src.is_dir():
        raise ValueError("Next source offer: missing next-sources/ in the release baseline; see tools/pubrel/NEXT-SOURCE-OFFER.md")
    names = set(lock["assets"])
    if any(not FILENAME.fullmatch(name) for name in names) or len({n.casefold() for n in names}) != len(names):
        raise ValueError("Next source lock: invalid source asset path set")
    for name, record in sorted(lock["assets"].items()):
        checked_file(src, name, record)
    check_sevenzip_module(src, lock["components"]["sevenzip"])
    check_x264_snapshot(src, lock)


def glib_source_records(lock):
    glib = lock["components"]["glib"]
    records = (glib["archive"], glib["module"])
    names = [record["name"] for record in records]
    if (not re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", glib["shared_release"])
            or not FILENAME.fullmatch(glib["version"])
            or any(not FILENAME.fullmatch(name) for name in names)
            or len({n.casefold() for n in names}) != 2
            or {n.casefold() for n in names} & {n.casefold() for n in lock["assets"]}
            or any(not isinstance(r["size"], int) or not 0 < r["size"] <= 64 * 1024 * 1024
                   or not SHA256.fullmatch(r["sha256"]) for r in records)
            or glib["module"]["size"] > 1024 * 1024):
        raise ValueError("Next source lock: invalid or colliding shared GLib source registration")
    return glib, records


def check_glib_module(payload, glib):
    # The outer module archive and original tarball are already byte-pinned.
    # Read only the two small, known registry members, and connect its SRI
    # back to the shared GNOME original. Never extract archive paths.
    prefix = f"build/bazel/registry/modules/glib/{glib['version']}/"
    fields = {"MODULE.bazel": "module_sha256", "source.json": "registry_source_sha256"}
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:xz") as tar:
        for name, field in fields.items():
            matches = [member for member in tar.getmembers() if member.name == prefix + name]
            if len(matches) != 1 or not matches[0].isfile() or matches[0].size > 64 * 1024:
                raise ValueError(f"Next source offer: missing or invalid GLib registry member {name}")
            body = tar.extractfile(matches[0]).read()
            if hashlib.sha256(body).hexdigest() != glib[field]:
                raise ValueError(f"Next source offer: GLib registry member does not match its registration: {name}")
            if name == "source.json":
                pin = json.loads(body)
                sri = "sha256-" + base64.b64encode(bytes.fromhex(glib["archive"]["sha256"])).decode("ascii")
                if pin.get("integrity") != sri or pin.get("url") != glib["archive"]["url"]:
                    raise ValueError("Next source offer: GLib registry does not identify the pinned original archive")


def check_shared_glib_files(source, lock):
    glib, records = glib_source_records(lock)
    _, module = [checked_file(source, r["name"], r, message="missing or changed shared GLib source")
                 for r in records]
    check_glib_module(module.read_bytes(), glib)


def check_shared_glib_zip(archive, lock):
    # Next-only uses the original shared source ZIP. Its existing donor gate
    # checks the whole artifact; this checks the exact two carried members
    # against the GLib registration too.
    glib, records = glib_source_records(lock)
    prefix = f"ModAVD-{glib['shared_release']}-sources/"
    with zipfile.ZipFile(archive) as z:
        for record in records:
            name = prefix + record["name"]
            matches = [member for member in z.infolist() if member.orig_filename.casefold() == name.casefold()]
            if (len(matches) != 1 or matches[0].orig_filename != name or matches[0].is_dir()
                    or matches[0].file_size != record["size"]):
                raise ValueError(f"Next source offer: missing or invalid shared GLib ZIP member: {record['name']}")
            with z.open(matches[0]) as inp:
                if record is glib["module"]:
                    module = inp.read()
                    digest = hashlib.sha256(module).hexdigest()
                else:
                    digest = hashlib.file_digest(inp, "sha256").hexdigest()
            if digest != record["sha256"]:
                raise ValueError(f"Next source offer: changed shared GLib ZIP member: {record['name']}")
    check_glib_module(module, glib)


def checked_firmware_set(lock, actual):
    firmware = lock["firmware"]
    if any(not FIRMWARE_PATH.fullmatch(rel) for rel in firmware):
        raise ValueError("Next source lock: invalid firmware path")
    if actual != set(firmware):
        raise ValueError("Next source offer: shipped firmware/keymaps do not match the registered file set. "
                         "Review the candidate firmware and update next-source-lock.json; see tools/pubrel/NEXT-SOURCE-OFFER.md.")
    return firmware


def check_firmware(qemu_dir, lock):
    firmware = checked_firmware_set(lock, {p.relative_to(qemu_dir).as_posix()
                                           for p in qemu_dir.rglob("*") if p.is_file()})
    for rel, record in sorted(firmware.items()):
        checked_file(qemu_dir, rel, record, message="shipped firmware does not match; review candidate sources and update next-source-lock.json")


def check_firmware_zip(archive, lock):
    """Read only firmware entries from an engine ZIP already validated by next_engine_info."""
    prefix = "emulator/share/qemu/"
    with zipfile.ZipFile(archive) as z:
        members = {}
        for info in z.infolist():
            name = info.orig_filename
            if name.casefold().startswith(prefix) and not info.is_dir():
                rel = name[len(prefix):]
                if not name.startswith(prefix) or rel.casefold() in members:
                    raise ValueError("Next source offer: noncanonical or duplicate firmware ZIP entry")
                members[rel.casefold()] = info
        firmware = checked_firmware_set(lock, {i.orig_filename[len(prefix):] for i in members.values()})
        for rel, record in sorted(firmware.items()):
            entry = members[rel.casefold()]
            if entry.file_size == record["size"]:
                with z.open(entry) as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() == record["sha256"]:
                        continue
            raise ValueError(f"Next source offer: changed firmware {rel}; review the candidate's source "
                             "and update next-source-lock.json; see tools/pubrel/NEXT-SOURCE-OFFER.md.")


def check_prebuilt_programs_zip(archive, lock):
    """The registered netsim source is the one of the programs in this engine ZIP, also when an older engine is reused."""
    with zipfile.ZipFile(archive) as z:
        names = set(z.namelist())
        for rel, digest in lock["components"]["netsim"]["prebuilt_sha256"].items():
            name = "emulator/" + rel
            if name not in names or hashlib.sha256(z.read(name)).hexdigest() != digest:
                raise ValueError(f"Next source offer: {rel} is not the build whose source is registered; find its source commit "
                                 "and update next-source-lock.json; see tools/pubrel/NEXT-SOURCE-OFFER.md.")


def describe(lock, info):
    lines = ["", SOURCES_BEGIN, "Windows Next: corresponding third-party sources / 新引擎第三方对应源码",
             f"  Engine ZIP SHA-256: {info['artifact']['sha256']} (build integrity; not the source-profile key).",
             f"  Registered AOSP Goldfish base: {info['base_commit']}.",
             f"  Exact inputs, firmware file hashes, upstream commits, build recipes and licenses: {LOCK_NAME}."]
    if BUILD_INPUTS in info:
        lines.append("  Selected FFmpeg, Windows x264, GLib and 7-Zip inputs match the reviewed build profile.")
    else:
        lines.append("  This exact previously released ZIP predates build-input identifiers; its reviewed "
                     "legacy artifact SHA-256 is pinned in the lock.")
    lines.append("  FFmpeg and x264 (GPL-2.0-or-later) are linked statically into engine-next/lib/qemu/goldfish.dll, a "
                 "module of the new engine's QEMU. QEMU also contains files licensed under GPL-2.0 only, so QEMU "
                 "together with this module is distributed as a whole under version 2 of the GPL. See section 8 and "
                 "this section for source; the included upstream notices still govern individual components.")
    for component in lock["components"].values():
        lines.append(f"  {component['description']} ({component['spdx']})" if "spdx" in component
                     else f"  {component['description']}")
    lines.extend(f"  {name} SHA-256 {record['sha256']} — {record['url']}"
                 + {"gitiles-base64": " (decode Gitiles TEXT/Base64)",
                    "git-archive": f" (git archive of commit {record.get('git_commit')})"}.get(record.get("transport"), "")
                 for name, record in sorted(lock["assets"].items()))
    glib, shared = glib_source_records(lock)
    lines.append(f"  GLib: exact source artifacts retained from the v{glib['shared_release']} shared source offer:")
    lines.extend(f"    {r['name']} SHA-256 {r['sha256']} — {r['url']}" for r in shared)
    if mirrors := lock.get("supplemental_mirrors"):
        lines.append("  Optional organization mirrors (same pinned bytes; offline verification never fetches them):")
        lines.extend(f"    {mirror['label']}: {mirror['release']} ({', '.join(mirror['files'])})"
                     for mirror in mirrors)
    return "\n".join(lines + [SOURCES_END]) + "\n"


def replace_description(text, lock, info):
    # A reused baseline may contain this registration for an older artifact;
    # retain the other source descriptions but never advertise both as current.
    if SOURCES_BEGIN in text or SOURCES_END in text:
        a, start, tail = text.partition(SOURCES_BEGIN + "\n")
        _, end, b = tail.partition(SOURCES_END + "\n")
        if not start or not end or text.count(SOURCES_BEGIN) != 1 or text.count(SOURCES_END) != 1:
            raise ValueError("Next source offer: malformed previous SOURCES.txt registration")
        text = a + b
    return text.rstrip("\n") + "\n" + describe(lock, info)
