"""Public repository checks: patch replay, release metadata, byte preservation."""
import argparse
import email
import email.policy
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time

# Release notes from 0.32.1 on: a one-line machine-readable comment first, then the announcement that is
# synced to MirrorChyan and shown by AUTO-MAS, then this separator, then GitHub-only details.
MACHINE_PREFIX = "<!-- modavd: "
SEPARATOR = "<!-- modavd:github-only -->"
CATEGORIES = ("新增", "变更", "修复", "移除", "说明")
MACHINE_VERSIONS = 10
MAX_ANNOUNCEMENT_CHARS = 4000
MAX_MACHINE_CHARS = 8000
# What the release tools leave where only a person can fill in (the new rows release_tools.py adds to
# patches/BASE.md); the metadata check refuses it, so a release commit cannot go in unfilled.
PLACEHOLDER = "发布前填写"
MANIFEST = "modavd-manifest.json"
# Patch authors: the maintainer's public identity, or an outside contributor's GitHub noreply address, which
# CONTRIBUTING asks for and the export keeps. Any other address could be a private one, except the upstream author
# of a commit cherry-picked from upstream: they wrote it, so the export keeps them (see upstream_pick in
# tools/pubrel/release_tools.py for which local commits count), and its message names the upstream commit.
MAINTAINER = "qiyinxi <qiyinxi@foxmail.com>"
NOREPLY_AUTHOR = re.compile(r"[^<>\r\n]+ <(?:[0-9]+\+)?[A-Za-z0-9][A-Za-z0-9-]{0,38}@users\.noreply\.github\.com>")
# The line `git cherry-pick -x` appends.
UPSTREAM_PICK = re.compile(r"(?m)^\(cherry picked from commit [0-9a-f]{40}\)\r?$")
PLAIN_AUTHOR = re.compile(r"[^<>@\r\n]+ <[^<>@\s]+@[^<>@\s]+\.[^<>@\s]+>")
# The AOSP projects a patch series may be based on: platform/..., and the one the new engine takes from elsewhere
# (engine/libslirp, checked out at third_party/libslirp).
UPSTREAM_PROJECT = re.compile(r"platform/[a-zA-Z0-9_/-]+|trusty/external/qemu-libslirp")


def author_allowed(author, message=None):
    """With |message| (the commit's), an upstream author of a cherry-pick is allowed too.

    Patches and the replayed commits carry no trace of who committed them locally, so here the cherry-pick line is
    all there is to go on. Whether a commit really came from upstream (author is not its committer) is decided by the
    local export, and a maintainer identity that still got through is stopped by the release privacy scan's private
    rules."""
    if author == MAINTAINER or NOREPLY_AUTHOR.fullmatch(author):
        return True
    return (message is not None and bool(UPSTREAM_PICK.search(message)) and bool(PLAIN_AUTHOR.fullmatch(author))
            and am_keeps_name(author))


def commits_allowed(log):
    """`git log --format=%an <%ae>%x00%B%x01` output: every commit's author allowed for its own message, and no
    Co-authored-by anywhere."""
    entries = [e.lstrip("\r\n") for e in log.split("\x01")]
    pairs = [e.split("\x00", 1) for e in entries if e.strip()]
    return (all(len(p) == 2 and author_allowed(p[0], p[1]) for p in pairs)
            and not any(re.search(r"(?i)co-authored-by:", p[-1]) for p in pairs))


def am_keeps_name(author):
    """git am (mailinfo) replaces a name outside 3-60 bytes, or one with an @, by the address."""
    name = author.rsplit(" <", 1)[0]
    return 3 <= len(name.encode()) <= 60 and "@" not in name


def patch_mail(data):
    """The mail header of a git format-patch file; encoded or folded headers come back decoded."""
    return email.message_from_bytes(data.split(b"\n\n", 1)[0], policy=email.policy.default)


def patch_author(data):
    """`Name <address>` from the From: header of a git format-patch file."""
    sender = patch_mail(data)["From"]
    addresses = sender.addresses if sender else ()
    if len(addresses) != 1:
        raise ValueError("needs exactly one From: address")
    return f"{addresses[0].display_name} <{addresses[0].addr_spec}>"


# incoming/ is split like patches/: the engine's patches, and those of the window program.
INCOMING_KINDS = ("engine", "window")


def check_incoming(root):
    """incoming/<engine|window>/<topic>/*.patch are merged contributions waiting for the next release, which imports them
    with git am (authorship kept) and removes them. Tests may sit in <topic>/tests/, never in the patch. A topic name is
    used once in all of incoming/: release records from before the two folders name topics without them."""
    incoming = root / "incoming"
    topic = rf"(?P<kind>{'|'.join(INCOMING_KINDS)})/(?P<name>[a-z0-9][a-z0-9._-]*)"
    count, kinds = 0, {}
    for path in sorted(incoming.rglob("*")) if incoming.is_dir() else []:
        rel = path.relative_to(incoming).as_posix()
        if path.is_dir() or rel == "README.md" or re.fullmatch(topic + r"/tests/.+", rel):
            continue
        found = re.fullmatch(topic + r"/[^/]+\.patch", rel)
        if not found:
            raise ValueError(f"incoming/{rel}: only <topic>/*.patch and <topic>/tests/ under incoming/engine/ (the engine) "
                             "or incoming/window/ (the window program) belong here")
        if kinds.setdefault(found["name"], found["kind"]) != found["kind"]:
            raise ValueError(f"incoming/{rel}: incoming/{kinds[found['name']]}/ already has a topic of this name")
        data = path.read_bytes()
        message = re.split(rb"(?m)^---\r?$", data, maxsplit=1)[0]
        if not data.startswith(b"From ") or b"\ndiff --git " not in data or re.search(rb"(?im)^co-authored-by:", message):
            raise ValueError(f"incoming/{rel}: needs git format-patch output without Co-authored-by")
        author = patch_author(data)
        if not author_allowed(author) or not am_keeps_name(author):
            raise ValueError(f"incoming/{rel}: author must be a GitHub noreply address with a 3-60 byte name without @")
        count += 1
    return count


def version_key(value):
    """v<X>.<Y>.<Z> as numbers, for ordering. Up to 0.40 Y was the emulator build (Pkg.BuildId mas-Y) and Z the repack
    count; since then the version counts on its own and the build is only the "build" field next to it."""
    m = re.fullmatch(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", value if isinstance(value, str) else "")
    if not m:
        raise ValueError(f"Version must look like v0.33.0: {value!r}")
    return tuple(int(x) for x in m.groups())


def is_build(value):
    """The emulator build as the manifest, the machine line and changelog.json write it: up to 0.41 the number N of
    Pkg.BuildId mas-N, a positive integer (not a bool); from 0.42 the version the emulator was built for, the string
    "0.N.0", the same as Pkg.BuildId. Published releases keep their integers, so both stay valid."""
    if type(value) is int:
        return value >= 1
    return isinstance(value, str) and re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.0", value) is not None \
        and value != "0.0.0"


UPDATER_FIELDS = ("min_updater", "next_only")


def check_updater_fields(data):
    if "min_updater" in data:
        value = data["min_updater"]
        try:
            version_key("v" + value.removeprefix("v") if isinstance(value, str) else value)
        except ValueError as exc:
            raise ValueError(f"min_updater must look like v0.53.0 or 0.53.0: {value!r}") from exc
    if "next_only" in data and not isinstance(data["next_only"], bool):
        raise ValueError("next_only must be a boolean")


def check_min_automas(value):
    if value is not None and not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-(?:alpha|beta)\.[0-9]+)?", value if isinstance(value, str) else ""):
        raise ValueError(f"min_automas must be null or like 5.7.0 / 5.7.0-beta.5: {value!r}")


def check_changes(changes):
    """{"v0.33.0": {"修复": ["…"]}}: known categories, one-line items that cannot end an HTML comment."""
    if not isinstance(changes, dict) or not changes:
        raise ValueError("changes must be a non-empty object")
    for version, groups in changes.items():
        version_key(version)
        if not isinstance(groups, dict) or not groups or any(c not in CATEGORIES for c in groups):
            raise ValueError(f"{version}: categories must be among {CATEGORIES}")
        for items in groups.values():
            if not isinstance(items, list) or not items:
                raise ValueError(f"{version}: each category needs at least one item")
            for item in items:
                if not isinstance(item, str) or not item.strip() or "\n" in item or "\r" in item or "--" in item:
                    raise ValueError(f"{version}: items must be non-empty single lines without '--': {item!r}")


# changelog.d/<name>.<type>.md: two lines that tell users what a pull request changes, added by that pull request:
# Chinese first, then the same in English. The release tools collect the files added since the previous release into
# the release's 更新内容 (Chinese, above the separator, synced to MirrorChyan) and What's new (English, below it)
# (tools/pubrel/release_tools.py changelog-collect); the type is the category.
FRAGMENT_DIR = "changelog.d"
FRAGMENT_README = "README.md"
FRAGMENT_TYPES = {"feat": "新增", "fix": "修复", "change": "变更", "remove": "移除"}
FRAGMENT_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*\.(" + "|".join(FRAGMENT_TYPES) + r")\.md")
# An issue or pull request the line names itself, at its end: (#185), (ModAVD/ModAVDManager#168).
FRAGMENT_REF = re.compile(r"\s*[（(](?:ModAVD/[A-Za-z0-9]+)?#[1-9][0-9]*[)）]$")
MAX_FRAGMENT_CHARS = 60
MAX_FRAGMENT_EN_CHARS = 120
# Chinese characters and full-width punctuation: the first line needs some, the English line has none.
HAN = re.compile(r"[　-〿㐀-䶿一-鿿＀-￯]")


def fragment_first_line(data):
    """The first line of a changelog.d file as written (the Chinese one), for comparing with a released copy."""
    text = data.decode("utf-8-sig", "replace").strip()
    return text.splitlines()[0].strip() if text else ""


def fragment_item(name, data):
    """(category, Chinese line, English line) of the changelog.d file `name` with the bytes `data`: UTF-8, exactly two
    lines that cannot end an HTML comment, the first Chinese of at most MAX_FRAGMENT_CHARS, the second English of at most
    MAX_FRAGMENT_EN_CHARS (a reference at the end of a line not counted)."""
    where = f"{FRAGMENT_DIR}/{name}"
    m = FRAGMENT_NAME.fullmatch(name)
    if not m:
        raise ValueError(f"{where}: 文件名要是 <小写名字>.<{'|'.join(FRAGMENT_TYPES)}>.md / "
                         f"the name must be <lowercase-name>.<{'|'.join(FRAGMENT_TYPES)}>.md")
    try:
        text = data.decode("utf-8-sig").strip()
    except UnicodeDecodeError:
        raise ValueError(f"{where}: 不是 UTF-8 / not UTF-8") from None
    lines = [line.strip() for line in text.splitlines()]
    if len(lines) != 2 or not all(lines):
        raise ValueError(f"{where}: 要正好两行，第一行中文、第二行英文，中间不空行（现在 {len(lines)} 行） / "
                         f"needs exactly two lines, Chinese first, then English, no blank line between "
                         f"(it has {len(lines)})")
    zh, en = lines
    if not FRAGMENT_REF.search(zh):
        zh = zh.rstrip("。")
    if not FRAGMENT_REF.search(en):
        en = en.rstrip(".")
    for line, limit, number, label in [(zh, MAX_FRAGMENT_CHARS, 1, "中文 / Chinese"),
                                       (en, MAX_FRAGMENT_EN_CHARS, 2, "英文 / English")]:
        body = FRAGMENT_REF.sub("", line)
        if not body or "--" in line or len(body) > limit:
            raise ValueError(f"{where}: 第 {number} 行（{label}）不超过 {limit} 字、不能有 '--'（现在 {len(body)} 字） / "
                             f"line {number} ({label}) needs at most {limit} chars without '--' "
                             f"(it has {len(body)}): {line!r}")
    if not HAN.search(zh):
        raise ValueError(f"{where}: 第 1 行要写中文 / line 1 must be the Chinese line: {zh!r}")
    if HAN.search(en):
        raise ValueError(f"{where}: 第 2 行要写英文，不能有中文字符 / line 2 must be the English line, "
                         f"without Chinese characters: {en!r}")
    return FRAGMENT_TYPES[m[1]], zh, en


def check_fragments(root):
    """Every file of changelog.d (its README aside) is a valid fragment; returns how many there are."""
    folder = Path(root) / FRAGMENT_DIR
    count = 0
    for path in sorted(folder.iterdir()) if folder.is_dir() else []:
        if path.name != FRAGMENT_README:
            fragment_item(path.name, path.read_bytes())
            count += 1
    return count


def machine_line(data):
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if "--" in text:
        raise ValueError("Machine-readable line must not contain '--'")
    return MACHINE_PREFIX + text + " -->"


def check_announcement(text, version=None, build=None):
    """Machine line, separator and announcement size of 0.32.1+ release notes."""
    lines = text.splitlines()
    if lines and len(lines[0]) > MAX_MACHINE_CHARS:
        raise ValueError(f"Machine-readable line is {len(lines[0])} chars; keep it within {MAX_MACHINE_CHARS} "
                         f"(it carries the changes of the last {MACHINE_VERSIONS} versions)")
    m = re.fullmatch(re.escape(MACHINE_PREFIX) + r"(\{.*\}) -->", lines[0] if lines else "")
    if not m or "--" in m[1]:
        raise ValueError("First line must be a single machine-readable <!-- modavd: {...} --> comment")
    data = json.loads(m[1])
    if set(data).difference(UPDATER_FIELDS) != {"version", "build", "upstream", "min_automas", "changes"}:
        raise ValueError("Machine line needs version/build/upstream/min_automas/changes with optional min_updater/next_only")
    key = version_key(data["version"])
    if not is_build(data["build"]) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", str(data["upstream"])):
        raise ValueError("Machine line build/upstream invalid")
    check_min_automas(data["min_automas"])
    check_updater_fields(data)
    check_changes(data["changes"])
    keys = [version_key(v) for v in data["changes"]]
    if keys[0] != key or keys != sorted(set(keys), reverse=True) or len(keys) > MACHINE_VERSIONS:
        raise ValueError(f"changes must start with this version, newest first, at most {MACHINE_VERSIONS} versions")
    if (version is not None and data["version"] != version) or (build is not None and data["build"] != build):
        raise ValueError("Machine line version/build differ from this release")
    if lines.count(SEPARATOR) != 1:
        raise ValueError(f"Separator line {SEPARATOR} must appear exactly once")
    upper = "\n".join(lines[1:lines.index(SEPARATOR)])
    if len(upper) > MAX_ANNOUNCEMENT_CHARS:
        raise ValueError(f"Announcement above the separator is {len(upper)} chars; keep it within {MAX_ANNOUNCEMENT_CHARS}")
    if re.search(r"[0-9a-f]{64}", upper):
        raise ValueError("Checksums belong below the separator")
    return data



# Independent window runtime, aligned with Manager #491; NOTICE files come from its producer.
WINDOW_PATH = "window/fishtank.exe"
WINDOW_PREFIX = "sdk/emulator/window/"
WINDOW_DESCRIPTOR = "runtime-manifest.json"
# Manager #491 (root.MinEmulatorBuild); lockstep tested against its source snapshot.
WINDOW_NEXT_MIN_BUILD = (0, 25, 0)
WINDOW_BLOCKED_SUFFIXES = (".bat", ".cmd", ".com", ".scr", ".ps1", ".psm1", ".vbs", ".vbe",
                           ".js", ".jse", ".wsf", ".wsh", ".hta", ".msi", ".msp", ".lnk", ".url")
WINDOW_REQUIRED = frozenset({
    "LICENSES/NOTICE.csv",
    "LICENSES/NOTICE.txt",
    "MSVCP140.dll",
    "Qt6CoreAndroidEmu.dll",
    "Qt6GuiAndroidEmu.dll",
    "Qt6NetworkAndroidEmu.dll",
    "Qt6OpenGLAndroidEmu.dll",
    "Qt6PositioningAndroidEmu.dll",
    "Qt6QmlAndroidEmu.dll",
    "Qt6QmlModelsAndroidEmu.dll",
    "Qt6QuickAndroidEmu.dll",
    "Qt6QuickWidgetsAndroidEmu.dll",
    "Qt6SvgAndroidEmu.dll",
    "Qt6SvgWidgetsAndroidEmu.dll",
    "Qt6WebChannelAndroidEmu.dll",
    "Qt6WebEngineCoreAndroidEmu.dll",
    "Qt6WebEngineWidgetsAndroidEmu.dll",
    "Qt6WebSocketsAndroidEmu.dll",
    "Qt6WidgetsAndroidEmu.dll",
    "VCRUNTIME140.dll",
    "VCRUNTIME140_1.dll",
    "fishtank.exe",
    "libabseil_dll.dll",
    "lib/ca-bundle.pem",
    "lib64/gles_swiftshader/libEGL.dll",
    "lib64/gles_swiftshader/libGLES_CM.dll",
    "lib64/gles_swiftshader/libGLESv2.dll",
    "lib64/qt/bin/QtWebEngineProcess.exe",
    "lib64/qt/plugins/iconengines/qsvgiconAndroidEmu.dll",
    "lib64/qt/plugins/platforms/qwindowsAndroidEmu.dll",
    "lib64/qt/resources/icudtl.dat",
    "lib64/qt/resources/qtwebengine_devtools_resources.pak",
    "lib64/qt/resources/qtwebengine_resources.pak",
    "lib64/qt/resources/qtwebengine_resources_100p.pak",
    "lib64/qt/resources/qtwebengine_resources_200p.pak",
    "lib64/qt/translations/qtwebengine_locales/en-US.pak",
    "libandroid-emu-agents.dll",
    "libandroid-emu-base-logging.dll",
    "libandroid-emu-curl.dll",
    "libandroid-emu-metrics.dll",
    "libandroid-emu-protos.dll",
    "liblibprotobuf.dll",
    "msvcp140_1.dll",
    "msvcp140_2.dll",
})

def strict_json_pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Duplicate manifest key: {key!r}")
        result[key] = value
    return result


def check_window_paths(names):
    """Only unambiguous regular Windows paths under the component's private root."""
    files, dirs = set(), {}
    for name in names:
        parts = name.split("/")
        key = name.lower()
        for part in parts:
            if (not re.fullmatch(r"[A-Za-z0-9._+-]+", part) or part.endswith(".")
                    or re.fullmatch(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])", part.split(".")[0], re.I)):
                raise ValueError(f"Unsafe window archive path: {name!r}")
        if (key == WINDOW_DESCRIPTOR or parts[0].lower() in {"engine-next", "qemu", "window"}
                or parts[-1].lower() in {"source.properties", "build-info.json", "modavd-engine.json"}
                or key.endswith(WINDOW_BLOCKED_SUFFIXES)
                or (key.endswith(".exe") and key not in {"fishtank.exe", "lib64/qt/bin/qtwebengineprocess.exe"})):
            raise ValueError(f"Unexpected engine or old executable in window archive: {name!r}")
        if key in files:
            raise ValueError(f"Duplicate or case-conflicting window file: {name!r}")
        files.add(key)
        for i in range(1, len(parts)):
            folder = "/".join(parts[:i])
            if dirs.setdefault(folder.lower(), folder) != folder:
                raise ValueError(f"Case-conflicting window directory: {folder!r}")
    if files & dirs.keys():
        raise ValueError("Window archive has a file/directory conflict")


WINDOW_RUNTIME_PATH = Path(__file__).resolve().parents[1] / "tools/build/window-runtime-files.txt"


def window_runtime_files(*, canonical=True):
    """Exact reviewed Fishtank closure, with Windows names used on the wire.

    The raw CMake install spells three MSVC names in lowercase. The producer
    accepts those raw names before staging; consumers require canonical names.
    """
    listed = WINDOW_RUNTIME_PATH.read_text(encoding="utf-8").splitlines()
    check_window_paths(listed)
    if not listed or any(n.casefold().startswith("licenses/") for n in listed):
        raise ValueError("Window runtime inventory must be nonempty and separate from the licence files")
    spelling = {n.casefold(): n for n in WINDOW_REQUIRED}
    names = {spelling.get(n.casefold(), n) for n in listed}
    if (WINDOW_REQUIRED - {"LICENSES/NOTICE.txt", "LICENSES/NOTICE.csv"}) - names:
        raise ValueError("Window runtime inventory disagrees with the required window files")
    return names if canonical else set(listed)


def check_window_inventory(names):
    required = window_runtime_files()
    files = set(names)
    if missing := required - files:
        raise ValueError(f"Window manifest missing runtime inventory files: {sorted(missing)}")
    extra = files - required
    if invalid := {n for n in extra if not n.startswith("LICENSES/") or
                   (n != "LICENSES/window-source-lock.json" and not n.endswith((".txt", ".csv", ".md")))}:
        raise ValueError(f"Window manifest has files outside the runtime inventory and licence texts: {sorted(invalid)}")


def check_window_license_text(stream):
    """LICENSES/ is a text exception, not an alternate binary payload directory."""
    import codecs
    decode = codecs.getincrementaldecoder("utf-8-sig")()
    controls = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f]")
    try:
        while chunk := stream.read(64 * 1024):
            if controls.search(decode.decode(chunk)):
                raise ValueError("Window LICENSES member is not plain text")
        decode.decode(b"", final=True)
    except UnicodeError as exc:
        raise ValueError("Window LICENSES member is not UTF-8 text") from exc


WINDOW_FULL_LICENSES = frozenset({"LICENSES/GPL-2.0.txt", "LICENSES/GPL-3.0.txt", "LICENSES/LGPL-3.0.txt"})


def check_window_descriptor(data, version):
    if (not isinstance(data, dict) or set(data) != {"schema", "kind", "platform", "version", "archive", "source", "files"}
            or type(data["schema"]) is not int or data["schema"] != 1
            or data["kind"] != "standalone-window" or data["platform"] != "win-x64"
            or data["version"] != version):
        raise ValueError("Window manifest kind, platform, schema or release version differs")
    src = data["source"]
    if (not isinstance(src, dict) or set(src) != {"repo", "commit", "toolchain", "protocol"}
            or not isinstance(src["repo"], str)
            or not re.fullmatch(r"https://[A-Za-z0-9.-]+/[A-Za-z0-9_.\-/]+", src["repo"])
            or not isinstance(src["commit"], str) or not re.fullmatch(r"[a-f0-9]{40}", src["commit"])
            or any(not isinstance(src[k], str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._+/,:=-]{0,199}", src[k])
                   for k in ("toolchain", "protocol"))):
        raise ValueError("Window manifest needs pinned source, toolchain and protocol")
    archive, files = data["archive"], data["files"]
    def digest(item):
        return (isinstance(item, dict) and set(item) == {"size", "sha256"}
                and type(item["size"]) is int and item["size"] > 0
                and isinstance(item["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", item["sha256"]))
    if not digest(archive) or not isinstance(files, dict) or any(not digest(item) for item in files.values()):
        raise ValueError("Window manifest has an invalid size or SHA-256")
    check_window_paths(files)
    if missing := WINDOW_REQUIRED - files.keys():
        raise ValueError(f"Window manifest missing required files: {sorted(missing)}")
    check_window_inventory(files)
    if missing := WINDOW_FULL_LICENSES - files.keys():
        raise ValueError(f"Window manifest missing full license text: {sorted(missing)}")
    return files


WINDOW_REUSE_FIELDS = frozenset({"version", "tag", "commit", "package", "package_sha256"})


def window_reuse_version(reuse, data):
    """The version an explicitly reused independent window was built for: an earlier published release whose
    bundle (package, package_sha256 recorded at tag) shipped exactly these window files."""
    version = reuse.get("version") if isinstance(reuse, dict) else None
    if (not isinstance(reuse, dict) or set(reuse) != WINDOW_REUSE_FIELDS or not isinstance(version, str)
            or not re.fullmatch(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", version)
            or reuse["tag"] != "v" + version
            or not isinstance(reuse["commit"], str) or not re.fullmatch(r"[0-9a-f]{40}", reuse["commit"])
            or reuse["package"] != f"ModAVD-{version}-{data['platform']}.zip"
            or not isinstance(reuse["package_sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", reuse["package_sha256"])):
        raise ValueError("Window reuse marker needs the published version, tag, commit, package and package SHA-256")
    if version_key("v" + version) >= version_key(data["version"]):
        raise ValueError("A reused window must have been built for an earlier release than the package")
    return version


def check_standalone_window(tree, data, files):
    window = data.get("window") or {}
    standalone = {name: record for name, record in files.items() if name.lower().startswith(WINDOW_PREFIX)}
    if not standalone and window.get("file") != WINDOW_PATH:
        return  # old layout or no optional window
    if data["platform"] != "win-x64" or window.get("file") != WINDOW_PATH or not data.get("engine_next"):
        raise ValueError("Independent window needs explicit Windows manifest and Next engine")
    if any(n.lower() == "sdk/emulator/fishtank.exe" for n in files):
        raise ValueError("Independent window cannot coexist with the old window EXE")
    built = data["version"].removeprefix("v")
    if "reuse" in window:
        built = window_reuse_version(window["reuse"], data)
    entry = standalone.get(WINDOW_PREFIX + "fishtank.exe")
    if not entry or {k: v for k, v in window.items() if k != "reuse"} != {"file": WINDOW_PATH, **entry}:
        raise ValueError("Window file/size/SHA must identify the independent EXE")
    manifest = WINDOW_PREFIX + WINDOW_DESCRIPTOR
    path = tree / manifest
    if manifest not in standalone:
        raise ValueError("Missing embedded standalone window manifest")
    descriptor = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=strict_json_pairs)
    expected = check_window_descriptor(descriptor, built)
    if standalone != {**{WINDOW_PREFIX + n: r for n, r in expected.items()}, manifest: standalone[manifest]}:
        raise ValueError("Independent window package contents differ from its verified runtime manifest")
    for name in expected:
        if name.startswith("LICENSES/"):
            with (tree / WINDOW_PREFIX / name).open("rb") as stream:
                check_window_license_text(stream)
    # Same shared files the Manager requires on an explicitly Next-only input.
    shared = ("qemu-img.exe", "resources/modavd/modavd-prefetch")
    core = ("engine-next/emulator.exe", "engine-next/emulator-check.exe",
            "engine-next/bin/qemu-system-x86_64.exe", "engine-next/modavd-engine.json")
    prefix = "sdk/emulator/"
    if any(files.get(prefix + n, {}).get("size", 0) <= 0 for n in core + shared):
        raise ValueError("Independent window package lacks essential Next or shared runtime files")
    marker = json.loads((tree / prefix / core[-1]).read_text(encoding="utf-8-sig"), object_pairs_hook=strict_json_pairs)
    next_info = data["engine_next"]
    if (not isinstance(marker, dict) or marker.get("version") != next_info["version"] or marker.get("base_commit") != next_info["base_commit"]
            or not WINDOW_NEXT_MIN_BUILD <= version_key("v" + marker["version"]) <= version_key(data["version"])):
        raise ValueError("Standalone window package has a mismatched Next engine marker")
    sums = marker.get("sha256")
    if not isinstance(sums, dict):
        raise ValueError("Standalone window package lacks Next engine hashes")
    for n in (core[0], core[2]):
        rel = n.removeprefix("engine-next/")
        if sums.get(rel) != files[prefix + n]["sha256"]:
            raise ValueError("Standalone window package has a mismatched Next engine hash")
    # Reject a half-present classic runtime; the assembly path still checks the full SDK inventory.
    classic = ("emulator.exe", "source.properties", "qemu/windows-x86_64/qemu-system-x86_64.exe",
               "qemu/windows-x86_64/qemu-system-x86_64-headless.exe")
    if any(n.lower() in {prefix + classic[0], prefix + classic[1]} or n.lower().startswith(prefix + "qemu/")
           for n in files):
        if any(files.get(prefix + n, {}).get("size", 0) <= 0 for n in classic):
            raise ValueError("Independent window package has an incomplete classic runtime")


SDK_EMULATOR = "sdk/emulator/"
# Reviewed non-system PE import closure of the published 0.53.0 qemu-img. Manager launches the SDK-root
# executable directly: the identical lib64 copies and the independent window's private DLLs do not satisfy it.
# Review imports again if changing the pinned donor; do not rely on the host PATH or an installed VC redist.
NEXT_SHARED_DISK_TOOLS = (
    "qemu-img.exe", "libandroid-emu-base-logging.dll", "libabseil_dll.dll",
    "libglib2_windows_msvc-x86_64.dll", "msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll",
)
NEXT_SHARED_PREFETCH = "resources/modavd/modavd-prefetch"
NEXT_SHARED_FILES = (*NEXT_SHARED_DISK_TOOLS, NEXT_SHARED_PREFETCH)
QEMU_IMG_MANIFEST = "qemu-img.exe.manifest"
QEMU_IMG_MANIFEST_SHA256 = "2572d043c1fe388d215e7fbbe66b105f36397f27b7663eb61c4e73306cc641c4"


def needs_qemu_img_manifest(version):
    # Rebuilding a published package for the byte-for-byte PR comparison must keep the old file set.
    return version_key(version) > (0, 59, 1)


def check_next_only_update_policy(data, version):
    """The first supported updater must be newer than Classic 0.53.0, but available before this release."""
    if data.get("next_only") is not True or not data.get("min_updater"):
        raise ValueError("Next-only needs next_only: true and min_updater")
    check_updater_fields(data)
    minimum = version_key("v" + data["min_updater"].removeprefix("v"))
    if minimum <= version_key("v0.53.0"):
        raise ValueError("Next-only min_updater must be newer than 0.53.0")
    if minimum >= version_key(version):
        raise ValueError("Next-only min_updater must be strictly older than the package")


def check_next_only(data, files):
    if data["platform"] != "win-x64" or data.get("window", {}).get("file") != WINDOW_PATH or not data.get("engine_next"):
        raise ValueError("Next-only needs the Windows Next engine and a verified independent window")
    check_next_only_update_policy(data, data["version"])
    required = NEXT_SHARED_FILES
    if needs_qemu_img_manifest(data["version"]):
        required += (QEMU_IMG_MANIFEST,)
    if not all(files.get(SDK_EMULATOR + n, {}).get("size", 0) > 0 for n in required):
        raise ValueError("Next-only package lacks shared disk tools/runtime or prefetch")
    shared = {SDK_EMULATOR + n for n in (*required, "NOTICE.txt", "NOTICE.csv")}
    for rel in files:
        lower = rel.casefold()
        parts = lower.split("/")
        if "system-images" in parts:
            raise ValueError(f"Next-only package must not redistribute system images: {rel}")
        if lower.startswith(SDK_EMULATOR):
            if (rel not in shared and not rel.startswith((SDK_EMULATOR + "engine-next/", WINDOW_PREFIX))
                    or lower.startswith(SDK_EMULATOR + "engine-next/qemu/")):
                raise ValueError(f"Unexpected Classic or unmanaged SDK file in Next-only package: {rel}")
        elif (lower.startswith("sdk/") or parts[-1] in {"emulator.exe", "emulator-check.exe", "fishtank.exe"}
              or parts[-1].startswith("qemu-system-")):
            raise ValueError(f"Unexpected bundled SDK file in Next-only package: {rel}")


def check_component_manifest(components, files):
    expected = {"manager", "extras", "ime", "launcher", "bridge", "installerx"}
    prefix = "sdk/emulator/engine-next/digitalis/"
    payload = {rel for rel in files if rel.startswith(prefix)}
    if payload:
        expected.add("digitalis")
        entry = components.get("digitalis")
        if (not isinstance(entry, dict) or entry.get("repo") != "ModAVD/ModAVDDigitalis"
                or not isinstance(entry.get("files"), dict) or set(entry["files"]) != payload):
            raise ValueError("Manifest Digitalis component must own exactly its package directory")
        sums = entry["files"].get(prefix + "SHA256SUMS")
        if not isinstance(sums, dict) or not re.fullmatch(r"[0-9a-f]{64}", str(sums.get("sha256"))):
            raise ValueError("Manifest Digitalis component requires the SHA256SUMS hash")
    # Up to 0.59.0 the only package had the two community interfaces and lists both; the standard package has none, and
    # the full one keeps its manifest. Fixed names: one registered later never belongs in a manifest.
    if set(components) not in (expected, expected | {"community_nuxtui", "community_flutter"}):
        raise ValueError("Manifest component names differ from the Windows component schema")
    seen = set()
    for name, component in components.items():
        apk = name in {"ime", "launcher", "installerx"}
        keys = {"repo", "version", "files"} | ({"version_code"} if apk else set())
        if not isinstance(component, dict) or set(component) != keys:
            raise ValueError(f"Manifest {name}: invalid component fields")
        if not re.fullmatch(r"ModAVD/ModAVD[A-Za-z0-9-]+", str(component["repo"])):
            raise ValueError(f"Manifest {name}: invalid component repository")
        if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,2}(?:-[a-z]+\.[0-9]+)?", str(component["version"])):
            raise ValueError(f"Manifest {name}: invalid component version")
        if apk and (type(component["version_code"]) is not int or not 0 < component["version_code"] <= 2_100_000_000):
            raise ValueError(f"Manifest {name}: invalid APK versionCode")
        records = component["files"]
        if not isinstance(records, dict) or not records or seen.intersection(records) or any(
                rel not in files or files[rel] != record for rel, record in records.items()):
            raise ValueError(f"Manifest {name}: component payload differs from the package manifest")
        seen.update(records)


def check_manifest(tree):
    """modavd-manifest.json lists every other file of the package with its size and SHA-256."""
    tree = Path(tree)
    data = json.loads((tree / MANIFEST).read_text(encoding="utf-8"))
    fields = {"schema", "version", "build", "upstream", "platform", "min_automas", "files"}
    # Optional groups: a package that carries neither the new engine nor the window program has none
    # of these, and its manifest is exactly schema 1 as before.
    optional = {"engine_next", "window", "components"}
    if data.get("schema") != 1 or not fields <= set(data) or set(data) - fields - optional - set(UPDATER_FIELDS):
        raise ValueError("Manifest fields differ from schema 1")
    for key in optional & set(data):
        if not isinstance(data[key], dict) or not data[key]:
            raise ValueError(f"Manifest {key} must be a non-empty object")
    if "engine_next" in data:
        engine = data["engine_next"]
        if not {"version", "base_commit", "series", "artifact"} <= set(engine):
            raise ValueError("Manifest engine_next lacks version, base_commit, series or artifact")
        if not isinstance(engine["version"], str) or not re.fullmatch(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", engine["version"]):
            raise ValueError(f"Manifest engine_next version invalid: {engine['version']!r}")
        if not isinstance(engine["base_commit"], str) or not re.fullmatch(r"[0-9a-f]{40}", engine["base_commit"]):
            raise ValueError(f"Manifest engine_next base_commit invalid: {engine['base_commit']!r}")
        if not isinstance(engine["series"], list) or not isinstance(engine["artifact"], dict):
            raise ValueError("Manifest engine_next series must be a list and artifact an object")
    version_key(data["version"])
    if not is_build(data["build"]):
        raise ValueError(f"Manifest build must be a positive integer (Pkg.BuildId mas-N) or \"0.N.0\": {data['build']!r}")
    if not re.fullmatch(r"(?:win|linux)-(?:x64|arm64)", str(data["platform"])):
        raise ValueError(f"Manifest platform invalid: {data['platform']!r}")
    check_min_automas(data["min_automas"])
    actual = {}
    for p in tree.rglob("*"):
        rel = p.relative_to(tree).as_posix()
        if p.is_file() and rel != MANIFEST:
            with open(p, "rb") as f:
                actual[rel] = {"size": p.stat().st_size, "sha256": hashlib.file_digest(f, "sha256").hexdigest()}
    if data["files"] != actual:
        raise ValueError("Manifest file list differs from the package")
    if "components" in data:
        check_component_manifest(data["components"], actual)
    elif any(rel.startswith("sdk/emulator/engine-next/digitalis/") for rel in actual):
        raise ValueError("Manifest omits the Digitalis component")
    if (data["platform"] == "win-x64" and SDK_EMULATOR + "qemu-img.exe" in actual
            and needs_qemu_img_manifest(data["version"])):
        if actual.get(SDK_EMULATOR + QEMU_IMG_MANIFEST, {}).get("sha256") != QEMU_IMG_MANIFEST_SHA256:
            raise ValueError("Missing or changed qemu-img.exe.manifest for UTF-8 disk paths")
    check_standalone_window(tree, data, actual)
    if set(UPDATER_FIELDS) & data.keys():
        check_next_only(data, actual)
    return data


def git(repo, *args, strip=True):
    result = subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "core.longpaths=true", "-C", str(repo), *map(str, args)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
    if result.returncode:
        raise RuntimeError(f"git {' '.join(map(str, args[:4]))}: {result.stderr[-6000:]}")
    return result.stdout.strip() if strip else result.stdout


def check_notes(notes, sums, sizes=None, source_sums=None):
    text = Path(notes).read_text(encoding="utf-8-sig")
    known = re.search(r"(?ms)^## 已知问题\s*\n(.*?)(?=^## |\Z)", text)
    if known:
        for line in known[1].splitlines():
            if line.startswith("- ") and not re.search(r"https://github\.com/ModAVD/ModAVD/issues/[1-9][0-9]*", line):
                raise ValueError("Each known issue must link to a repository issue")
    hashes = {}
    checksum_lines = Path(sums).read_text(encoding="utf-8-sig").splitlines()
    if source_sums:
        checksum_lines += Path(source_sums).read_text(encoding="utf-8-sig").splitlines()
    for line in checksum_lines:
        m = re.fullmatch(r"([0-9a-f]{64})  ([^/\\]+)", line)
        if not m or m[2] in hashes:
            raise ValueError(f"Invalid/duplicate checksum line: {line}")
        hashes[m[2]] = m[1]
    rows = {}
    for line in text.splitlines():
        m = re.match(r"\| `([^`]+)` \| (.+?) \| `([0-9a-f]{64})` \|", line)
        if not m:
            continue
        if m[1] in rows:
            raise ValueError(f"Duplicate notes asset: {m[1]}")
        size = re.search(r"([0-9][0-9,]*) 字节", m[2])
        if not size or int(size[1].replace(",", "")) <= 0:
            raise ValueError(f"Missing positive byte size: {m[1]}")
        n = int(size[1].replace(",", ""))
        human = re.match(r"([0-9]+\.[0-9]) (KiB|MiB)", m[2])
        if human:
            unit = 1024 if human[2] == "KiB" else 1024**2
            if f"{n/unit:.1f}" != human[1]:
                raise ValueError(f"Human-readable size disagrees with bytes: {m[1]}")
        if sizes is not None and sizes.get(m[1]) != n:
            raise ValueError(f"Actual size differs: {m[1]}")
        rows[m[1]] = m[3]
    if not hashes or rows != hashes:
        raise ValueError("Release notes asset table differs from SHA256SUMS.txt")
    print(f"Release metadata OK: {Path(notes).name}, {len(rows)} assets")


def metadata(root):
    attrs = (root / ".gitattributes").read_text(encoding="utf-8-sig")
    if not re.search(r"(?m)^\*\.patch\s+-text\s*$", attrs):
        raise ValueError(".gitattributes must include *.patch -text")
    notes = sorted((root / "release").glob("*.md"))
    if not notes:
        raise ValueError("No release notes")
    for path in notes:
        # Historical releases each keep their own original published checksums.
        text = path.read_text(encoding="utf-8-sig")
        if text.startswith(MACHINE_PREFIX):
            data = check_announcement(text)
            if path.stem != data["version"][1:]:
                raise ValueError(f"{path.name}: file name differs from version {data['version']}")
        assets = json.loads(path.with_suffix(".assets.json").read_text(encoding="utf-8"))
        # Since 0.32.1 the notes list only the packages and the source ZIP; source members stay in <version>.sources.SHA256SUMS.txt.
        source_rows = None if text.startswith(MACHINE_PREFIX) else path.with_suffix(".sources.SHA256SUMS.txt")
        check_notes(path, path.with_suffix(".SHA256SUMS.txt"), {name: a["bytes"] for name, a in assets.items()}, source_rows)
        # The size manifest and both checksum files must also agree, independently of notes.
        lines = path.with_suffix(".SHA256SUMS.txt").read_text().splitlines() + path.with_suffix(".sources.SHA256SUMS.txt").read_text().splitlines()
        hashes = dict((line.split("  ")[1], line.split("  ")[0]) for line in lines)
        if hashes != {name: a["sha256"] for name, a in assets.items()}:
            raise ValueError("Size manifest hashes differ from checksum files")
    check_base(root)
    if count := check_fragments(root):
        print(f"Changelog fragments OK: {count}")
    if count := check_incoming(root):
        print(f"Incoming patches OK: {count}")


def check_base(root):
    """patches/BASE.md has no PLACEHOLDER left (see PLACEHOLDER)."""
    if PLACEHOLDER in (root / "patches/BASE.md").read_text(encoding="utf-8-sig"):
        raise ValueError(f"patches/BASE.md still contains 「{PLACEHOLDER}」: fill in the new rows (licenses, what changed)")


def check_base_row(base_text, s):
    """The one directory-table row of BASE.md for series.json entry `s` agrees with it."""
    base_rows = [line for line in base_text.splitlines() if f"`{s['dir']}`" in line and line.startswith("|")]
    if len(base_rows) != 1 or any(value not in base_rows[0] for value in [s["base"], s["head"], s["upstream"]]):
        raise ValueError(f"series.json and BASE.md differ: {s['dir']}")
    if int(base_rows[0].split("|")[4].strip()) != s["count"]:
        raise ValueError(f"series.json and BASE.md patch counts differ: {s['dir']}")


def check_platforms(s):
    """Every exported patch has a valid platform list."""
    platforms = s.get("platforms")
    allowed = {"windows", "macos", "linux", "all"}
    if not isinstance(platforms, list) or len(platforms) != int(s["count"]):
        raise ValueError(f"series.json platforms must have one entry per patch: {s['dir']}")
    if any(not isinstance(item, list) or not item or any(value not in allowed for value in item) for item in platforms):
        raise ValueError(f"Invalid patch platform: {s['dir']}")


def can_skip_replay(root, pr_head):
    """Allow only reviewed paths on a verified PR merge. Missing evidence always runs replay."""
    if not re.fullmatch(r"[0-9a-f]{40}", pr_head):
        return False
    try:
        parents = git(root, "rev-list", "--parents", "-1", "HEAD").split()
        if len(parents) != 3 or parents[2] != pr_head:
            return False
        diff = git(root, "diff", "--name-only", "--no-renames", "-z", "HEAD^1", "HEAD", "--", strip=False)
        paths = diff.split("\0")
    except (OSError, RuntimeError, UnicodeError):
        return False
    if paths.pop() or not paths:
        return False
    docs = {"README.md", "README.en.md", "RELEASING.md", "RELEASING.en.md", "THIRD_PARTY.md",
            "AGENTS.md", "AGENTS.en.md", "CONTRIBUTING.md", "CONTRIBUTING.en.md"}
    return all(p in docs or p.startswith(("docs/", "changelog.d/", "ports/macos/", "tests/macos/")) for p in paths)


def fetch_base(repo, project, commit):
    # Now and then android.googlesource.com answers a fetch with HTTP 500 or cuts it off: try three times in all.
    for pause in (15, 45, 0):
        try:
            return git(repo, "fetch", "--no-tags", "--depth=1", "https://android.googlesource.com/" + project, commit)
        except RuntimeError as e:
            if not pause:
                raise
            print(f"Fetching {project} failed, next try in {pause} s: {e}", file=sys.stderr, flush=True)
            time.sleep(pause)


def replay(root, work):
    if work.exists():
        raise ValueError("Replay workspace already exists; choose a fresh directory")
    work.mkdir(parents=True)
    series = json.loads((root / "patches/series.json").read_text(encoding="utf-8"))
    base_text = (root / "patches/BASE.md").read_text(encoding="utf-8")
    summary = []
    bases = {}
    for s in series:
        if not UPSTREAM_PROJECT.fullmatch(s["upstream"]) or any(not re.fullmatch(r"[0-9a-f]{40}", s[k]) for k in ["base", "head", "tree"]):
            raise ValueError("Invalid AOSP project/base")
        check_platforms(s)
        check_base_row(base_text, s)
        directory = s["dir"]
        # from 0.42 new series directories are named after the version (qemu/0.53.0): the second part may have dots,
        # but not start with one (so never . or ..). The engine's series sit one level down, under engine/
        # (engine/goldfish/17124834), apart from the classic ones; so do the window program's own groups, under
        # window/ (window/qemu/0.54.0).
        if not re.fullmatch(r"(?:engine/|window/)?[a-z0-9_-]+/[a-z0-9][a-z0-9_.-]*", directory):
            raise ValueError("Unsafe series directory")
        repo = work / directory.replace("/", "-")
        key = (s["upstream"], s["base"])
        if key in bases:
            # Share objects only within this run. Each series has its own index, HEAD and git am state.
            git(bases[key], "worktree", "add", "-q", "--detach", repo.resolve(), s["base"])
        else:
            repo.mkdir()
            git(repo, "init", "-q")
            git(repo, "config", "user.name", "qiyinxi")
            git(repo, "config", "user.email", "qiyinxi@foxmail.com")
            git(repo, "config", "gc.auto", "0")
            fetch_base(repo, s["upstream"], s["base"])
            git(repo, "checkout", "-q", "--detach", "FETCH_HEAD")
            bases[key] = repo
        patches = sorted((root / "patches" / directory).glob("*.patch"))
        if len(patches) != s["count"] or not patches:
            raise ValueError("Patch count differs")
        git(repo, "am", "--keep-cr", "-q", *patches)
        count = int(git(repo, "rev-list", "--count", s["base"] + "..HEAD"))
        tree = git(repo, "rev-parse", "HEAD^{tree}")
        if count != s["count"] or tree != s["tree"]:
            raise ValueError(f"Replayed count/tree differs: {directory}")
        if not commits_allowed(git(repo, "log", "--format=%an <%ae>%x00%B%x01", s["base"] + "..HEAD")):
            raise ValueError("Patch authors/trailers differ")
        summary.append({"series": directory, "commits": count, "tree": tree, "depth": 1})
        print(f"Clean AOSP shallow replay: {directory}: {count} patches; tree {tree}", flush=True)
    (work / "result.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"Replayed {len(summary)} series from {len(bases)} shallow fetches")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["metadata", "patches"])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--work", type=Path)
    parser.add_argument("--pr-head", default="", help="Allow skipping unrelated paths on this PR merge only")
    args = parser.parse_args()
    args.root = args.root.resolve()
    try:
        if args.command == "metadata":
            metadata(args.root)
        else:
            if args.work is None:
                parser.error("patches requires --work (a fresh directory)")
            if can_skip_replay(args.root, args.pr_head):
                print("Skipping patch replay: only documentation, changelog fragments or macOS port/tests changed")
            else:
                replay(args.root, args.work)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
