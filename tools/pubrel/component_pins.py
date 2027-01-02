"""Resolve component releases once, then use an exact, reusable input cache."""

import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import zipfile

RESOLVED_NAME = "components.resolved.json"
COMMIT = re.compile(r"[0-9a-f]{40}")
PIN_PATH = Path(__file__).with_name("config") / "components.json"
# The community interfaces: only in the full Windows package (ModAVD-<version>-win-x64-full.zip), never in the standard
# one. To add one: an entry here (key community_*), its repository in config/components.json and its license text as
# config/notice-community-*.txt. Its Release has <repository>-<version>-win-x64.zip with NOTICE and the AGPL-3.0 full text
# as LICENSE.
# prerelease: the suffix of its tags; own: its key in snapshot.json; files: path in the package -> path in that ZIP;
# tree: a folder taken whole, or None.
COMMUNITY = {
    "community_nuxtui": {
        "repository": "ModAVD-NuxtUI", "prerelease": "nuxtui", "own": "community", "tree": None,
        "files": {"ModAVD-NuxtUI(beta).exe": "ModAVD-NuxtUI(beta).exe", "LICENSES/ModAVD-NuxtUI-NOTICE.txt": "NOTICE"}},
    "community_flutter": {
        "repository": "ModAVD-FlutterUI", "prerelease": "flutterui", "own": "community_flutter", "tree": "ui/flutter/",
        "files": {"ModAVD-FlutterUI(beta).exe": "ModAVD.exe", "LICENSES/ModAVD-FlutterUI-NOTICE.txt": "NOTICE"}},
}
# Every frozen component table has these two; one registered later is missing from the tables frozen before.
FIRST_COMMUNITY = {"community_nuxtui", "community_flutter"}
REPOSITORIES = dict(
    manager="ModAVDManager", extras="ModAVDExtras", ime="ModAVDHostIME",
    digitalis="ModAVDDigitalis", kernelsu="ModAVDKernelSU", launcher="ModAVDLauncher", bridge="ModAVDBridge",
    installerx="ModAVDInstallerX", **{name: ui["repository"] for name, ui in COMMUNITY.items()},
)
VERSION = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
PRERELEASE = {name: ui["prerelease"] for name, ui in COMMUNITY.items()}
# A pattern is allowed only when the component owns an independent versionCode.
LAUNCHER_ASSET = re.compile(r"com\.modavd\.applist_([1-9][0-9]*)\.apk")
# Already-published releases from before the tag-derived versionCode.
LEGACY_LAUNCHER_CODES = {"1.3.0": 4, "1.4.0": 5}
INSTALLER_ASSET = re.compile(r"InstallerX-Revived-online-[0-9]+(?:\.[0-9]+){1,2}\.apk")
INSTALLER_TAG = re.compile(r"v?[0-9]{1,6}(?:\.[0-9]{1,6}){1,2}")
ARCHIVES = {name: ui["repository"] + "-{version}-win-x64.zip" for name, ui in COMMUNITY.items()}
DIRECT = {
    "extras": {
        "modavd_extras.dll": "extras/modavd_extras.dll",
        "external_renderer_ipc.dll": "mumu-shim/shell/sdk/external_renderer_ipc.dll",
    },
    "ime": {"modavd-ime.apk": "components/modavd-ime.apk"},
    "bridge": {
        "libmodavd_bridge.so": "sdk/emulator/resources/modavd/libmodavd_bridge.so",
        "libmodavd_gate.so": "sdk/emulator/resources/modavd/libmodavd_gate.so",
        "modavd_bridge.rc": "sdk/emulator/resources/modavd/modavd_bridge.rc",
        "modavd-prefetch": "sdk/emulator/resources/modavd/modavd-prefetch",
        "next-libmodavd_bridge.so": "sdk/emulator/engine-next/bridge-next/libmodavd_bridge.so",
        "libmodavd_gate_next.so": "sdk/emulator/engine-next/bridge-next/libmodavd_gate_next.so",
    },
}
INSTALLER_TARGET = "components/installerx-revived.apk"
INSTALLER_SOURCE = re.compile(r"InstallerX-Revived-([0-9.]+)-[0-9a-f]{12}\.tar\.gz")
APK_COMPS = {"ime", "launcher", "installerx"}
EXTERNAL_COMPONENTS = frozenset({*COMMUNITY, "installerx"})


def tag_key(name, tag):
    if not isinstance(tag, str):
        raise ValueError(f"{name}: expected a release tag, got {tag!r}")
    if match := VERSION.fullmatch(tag):
        return tuple(map(int, match.groups())) + (1, 0)
    if name == "installerx" and INSTALLER_TAG.fullmatch(tag):
        fields = [int(p) for p in tag.removeprefix("v").split(".")]
        return tuple(fields + [0] * (3 - len(fields))) + (1, 0)
    family = PRERELEASE.get(name)
    if family and (match := re.fullmatch(rf"(v[0-9]+\.[0-9]+\.[0-9]+)-{family}\.([1-9][0-9]*)", tag)):
        base = VERSION.fullmatch(match[1])
        if base:
            return tuple(map(int, base.groups())) + (0, int(match[2]))
    raise ValueError(f"{name}: unsupported release tag {tag!r}")


def read_table(path):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError(f"duplicate component table key: {key}")
            result[key] = value
        return result

    return json.loads(check_path(path).read_text(encoding="utf-8"), object_pairs_hook=pairs)


def load_pins(path=None):
    return parse_pins(read_table(PIN_PATH if path is None else path))


def parse_pins(data):
    validate_table(data, {"schema", "components", "sources"})
    if missing := set(REPOSITORIES) - set(data["components"]):
        raise ValueError(f"components.json: missing {', '.join(sorted(missing))}")
    for name, record in data["components"].items():
        if set(record) - {"repo", "tag"}:
            raise ValueError(f"components.json: unexpected fields for {name}")
        # Historical tables could explicitly omit a not-yet-released mirror.
        if record.get("tag") is not None:
            tag_key(name, record["tag"])
    return data


def component_names(names, *, historical=False):
    optional = set(COMMUNITY) - FIRST_COMMUNITY | ({"digitalis"} if historical else set())
    return set(REPOSITORIES) - optional <= set(names) <= set(REPOSITORIES)


def validate_table(data, fields, *, historical=False):
    if not isinstance(data, dict) or set(data) != fields or type(data["schema"]) is not int or data["schema"] != 1:
        raise ValueError("Invalid component table schema or fields")
    records, sources = data["components"], data["sources"]
    if not isinstance(records, dict) or not component_names(records, historical=historical):
        raise ValueError("Component table has missing or unknown names")
    if (not isinstance(sources, dict) or set(sources) != {"classic"}
            or not isinstance(sources["classic"], str) or not VERSION.fullmatch(sources["classic"])):
        raise ValueError("Component table sources.classic must be vX.Y.Z")
    for name, record in records.items():
        if not isinstance(record, dict) or record.get("repo") != f"ModAVD/{REPOSITORIES[name]}":
            raise ValueError(f"Component table: incorrect repository for {name}")


def parse_resolved(data, version=None, *, historical=False):
    validate_table(data, {"schema", "version", "components", "sources"}, historical=historical)
    actual = data["version"]
    if not isinstance(actual, str) or not VERSION.fullmatch("v" + actual) or (version is not None and actual != version):
        raise ValueError(f"Resolved component table is for {actual!r}, expected {version or 'X.Y.Z'}")
    for name, record in data["components"].items():
        if (set(record) - {"repo", "tag", "commit", "latest", "unusable"} or not isinstance(record.get("commit"), str)
                or not COMMIT.fullmatch(record["commit"])):
            raise ValueError(f"Resolved component table: invalid fields or tag commit for {name}")
        if "unusable" in record and (name not in COMMUNITY or "latest" not in record or not isinstance(record["unusable"], str)):
            raise ValueError(f"Resolved component table: only a community interface can have an unusable latest release, not {name}")
        tag_key(name, record.get("tag"))
        if "latest" in record:
            tag_key(name, record["latest"])
    return data


def eligible_tag(name, release):
    if release.get("draft") or (release.get("prerelease") and name not in PRERELEASE):
        return None
    tag = release.get("tag_name")
    try:
        tag_key(name, tag)  # ignores upstream-/ksu-src- and other non-component tags
    except ValueError:
        return None
    return tag


def latest_release(name, records):
    tags = {tag for release in records if (tag := eligible_tag(name, release))}
    return max(tags, key=lambda tag: (tag_key(name, tag), tag), default=None)


def release_list(repo):
    pages = json.loads(run("gh", "api", "--hostname", "github.com", "--paginate", "--slurp",
                           f"repos/{repo}/releases?per_page=100"))
    return [release for page in pages for release in page]


def github_tag_commit(repo, tag):
    def object_at(path):
        return json.loads(run("gh", "api", "--hostname", "github.com", f"repos/{repo}/git/{path}"))["object"]

    obj = object_at(f"ref/tags/{tag}")
    for _ in range(5):
        commit = obj.get("sha")
        if not isinstance(commit, str) or not COMMIT.fullmatch(commit):
            break
        if obj["type"] == "commit":
            return commit
        if obj["type"] != "tag":
            break
        obj = object_at(f"tags/{commit}")
    raise ValueError(f"{repo} {tag}: tag must resolve to a 40-hex commit")


def resolve_records(policy, names):
    selected = {}
    for name in names:
        configured = policy["components"][name]
        repo = configured["repo"]
        published = release_list(repo)
        latest = latest_release(name, published)
        if not latest:
            raise ValueError(f"{repo}: no eligible published component Release")
        fixed = configured.get("tag")
        if fixed and not any(eligible_tag(name, record) == fixed for record in published):
            raise ValueError(f"{repo}: override {fixed} is not an eligible published Release")
        selected[name] = {"repo": repo, "tag": fixed or latest}
        if fixed:
            selected[name]["latest"] = latest
    return selected


def usable_community(name, repo, published, misfit):
    """The newest release of a community interface that can go into the full package, as its record. They change their packages
    when they like, and that must not hold up ModAVD: an older one goes in again. misfit(name, pin) says why one cannot go in,
    or ""; it raises when it cannot tell, for example without a network."""
    tags = sorted({tag for release in published if (tag := eligible_tag(name, release))}, key=lambda tag: (tag_key(name, tag), tag), reverse=True)
    why = ""
    for tag in tags:
        reason = misfit(name, {"repo": repo, "tag": tag})
        if not reason:
            return {"repo": repo, "tag": tag, **({"latest": tags[0], "unusable": why} if why else {})}
        print(f"{repo} {tag}: 放不进 full 包：{reason}")
        why = why or reason
    raise ValueError(f"{repo}: none of its {len(tags)} releases can go into the full package; the latest: {why}")


def freeze_commits(records):
    return {name: {**record, "commit": github_tag_commit(record["repo"], record["tag"])}
            for name, record in records.items()}


def resolve(policy, version, misfit):
    """misfit: see usable_community. One that is fixed in components.json is taken as it is."""
    manager = resolve_records(policy, ("manager",))
    pin = manager["manager"]
    manager_platforms(pin["tag"], published_assets(pin["repo"], pin["tag"]))
    chosen = [n for n in COMMUNITY if not policy["components"][n].get("tag")]
    records = {**manager, **resolve_records(policy, (n for n in REPOSITORIES if n != "manager" and n not in chosen))}
    for name in chosen:
        repo = policy["components"][name]["repo"]
        records[name] = usable_community(name, repo, release_list(repo), misfit)
    return parse_resolved({"schema": 1, "version": version, "components": freeze_commits(records),
                           "sources": policy["sources"]}, version)


def report_overrides(records):
    for record in records.values():
        if "unusable" in record:
            print(f"{record['repo']}: 用 {record['tag']}，最新的 {record['latest']} 放不进 full 包")
        elif "latest" in record:
            print(f"{record['repo']}: 固定在 {record['tag']}，最新是 {record['latest']}")


def write_resolution(path, data):
    path = check_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".component-resolution-", dir=path.parent) as temp:
        target = Path(temp) / RESOLVED_NAME
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        target.replace(path)


def component_resolution(args, version=None, *, historical=False):
    path = getattr(args, "resolved_components", None)
    if not path and (offline := getattr(args, "components_dir", None)):
        path = Path(offline) / RESOLVED_NAME
    if not path:
        raise ValueError("Pass --resolved-components from resolve-components (or put components.resolved.json in --components-dir)")
    return parse_resolved(read_table(path), version, historical=historical)


MANAGER_PLATFORMS = ("win-x64", "macos-arm64", "linux-x64")
MANAGER_SUMS = "SHA256SUMS.txt"


def manager_asset(tag, platform):
    tag_key("manager", tag)
    if platform not in MANAGER_PLATFORMS:
        raise ValueError(f"Unknown manager platform {platform!r}")
    return f"ModAVDManager-{tag[1:]}-{platform}.zip"


def independent_manager(tag):
    # All published 0.x packages predate the independent component contract.
    return tag_key("manager", tag)[0] >= 1


def manager_platforms(tag, names):
    names = set(names)
    win = manager_asset(tag, "win-x64")
    if win not in names:
        raise ValueError(f"ModAVD/ModAVDManager {tag} lacks {win}")
    expected = {manager_asset(tag, p) for p in MANAGER_PLATFORMS}
    if independent_manager(tag) and (MANAGER_SUMS not in names or names - expected - {MANAGER_SUMS}):
        raise ValueError(f"ModAVD/ModAVDManager {tag}: incomplete or unexpected release attachments")
    return [p for p in MANAGER_PLATFORMS if manager_asset(tag, p) in names]


def manager_sums(path, tag):
    """The immutable release lists all successful platforms, not just this host."""
    if not 0 < path.stat().st_size <= 2048:
        raise ValueError(f"{MANAGER_SUMS}: invalid size")
    raw = path.read_bytes()
    if not raw or len(raw) > 2048 or not raw.endswith(b"\n") or b"\r" in raw:
        raise ValueError(f"{MANAGER_SUMS}: invalid size or line endings")
    rows = {}
    allowed = {manager_asset(tag, p) for p in MANAGER_PLATFORMS}
    for line in raw[:-1].decode("ascii").split("\n"):
        match = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9.-]+)", line)
        if not match or match[2] not in allowed or match[2] in rows:
            raise ValueError(f"{MANAGER_SUMS}: invalid, duplicate or wrong-version entry")
        rows[match[2]] = match[1]
    if list(rows) != sorted(rows):
        raise ValueError(f"{MANAGER_SUMS}: names are not sorted")
    manager_platforms(tag, set(rows) | {MANAGER_SUMS})
    return rows


def fetch_manager_platform(root, pin, platform, *, offline=False):
    """Fetch only one ZIP and its checksum list; verify cached bytes even offline."""
    if pin.get("repo") != "ModAVD/ModAVDManager" or not COMMIT.fullmatch(pin.get("commit") or ""):
        raise ValueError("Expected the frozen official manager repository and commit")
    tag = pin["tag"]
    asset = manager_asset(tag, platform)
    independent = independent_manager(tag)
    if not independent and platform != "win-x64":
        raise ValueError(f"{tag}: no independent manager was published for {platform}")
    names = (asset, MANAGER_SUMS) if independent else (asset,)
    listed = None
    if independent and not offline:
        listed = published_assets(pin["repo"], tag)
        manager_platforms(tag, listed)
    files = _named_assets(root, "manager", pin, names, offline=offline, listed=listed)
    if independent:
        sums = manager_sums(files[MANAGER_SUMS], tag)
        if listed is not None and set(sums) != listed - {MANAGER_SUMS}:
            raise ValueError(f"{tag}: published ZIPs differ from {MANAGER_SUMS}")
        expected = sums.get(asset)
        if not expected:
            raise ValueError(f"{tag}: manager was not published for {platform}")
        with files[asset].open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError(f"{asset} differs from {MANAGER_SUMS}")
    return files[asset]


def digitalis_outer_sum(file, name):
    if file.stat().st_size > 512:
        raise ValueError("Digitalis SHA256SUMS.txt is too large")
    match = re.fullmatch(rb"([0-9a-f]{64})  " + re.escape(name.encode("ascii")) + rb"\n", file.read_bytes())
    if not match:
        raise ValueError("Digitalis SHA256SUMS.txt must list the exact ZIP name and SHA-256")
    return match[1].decode("ascii")


def required_names(name, tag, dynamic=()):
    if name == "manager":
        return (manager_asset(tag, "win-x64"),)
    if name == "digitalis":
        tag_key(name, tag)
        return (f"modavd-digitalis-{tag[1:]}.zip", "SHA256SUMS.txt")
    if name in ARCHIVES:
        return (ARCHIVES[name].format(version=tag.removeprefix("v")),)
    if name in DIRECT:
        return tuple(dynamic) if name == "bridge" and dynamic else tuple(DIRECT[name])
    if name == "kernelsu":
        return tuple(dynamic)
    if name == "launcher":
        return (dynamic[0],) if len(dynamic) == 1 and LAUNCHER_ASSET.fullmatch(dynamic[0]) else ()
    if name == "installerx":
        if (len(dynamic) == 2 and INSTALLER_ASSET.fullmatch(dynamic[0])
                and (source := INSTALLER_SOURCE.fullmatch(dynamic[1])) and source[1] == tag.removeprefix("v")):
            return tuple(dynamic)
        return ()
    raise ValueError(f"Unknown component {name}")


def unique_match(names, pattern, context):
    matches = sorted(n for n in names if pattern.fullmatch(n))
    if len(matches) != 1:
        raise ValueError(f"{context}: expected exactly one matching asset, got {matches!r}")
    return matches[0]


def run(*cmd):
    result = subprocess.run(cmd, check=False, capture_output=True, text=True, encoding="utf-8", timeout=240)
    if result.returncode:
        raise ValueError(f"{cmd[0]} failed ({result.returncode}): {(result.stderr or result.stdout).strip()}")
    return result.stdout.strip()


def check_path(path):
    path = Path(path).absolute()
    for part in (path, *path.parents):
        if part.is_symlink() or getattr(part, "is_junction", lambda: False)():
            raise ValueError(f"Component cache uses a link: {part}")
    return path


def published_assets(repo, tag, *, with_digests=False):
    release = json.loads(run("gh", "api", "--hostname", "github.com", f"repos/{repo}/releases/tags/{tag}"))
    if release["tag_name"] != tag or release["draft"] or (repo in {"ModAVD/ModAVDManager", "ModAVD/ModAVDDigitalis"} and release.get("prerelease")):
        raise ValueError(f"{repo} {tag}: expected an exact published release")
    if with_digests:
        return {entry["name"]: entry.get("digest") for entry in release["assets"]}
    return {entry["name"] for entry in release["assets"]}


def ensure_assets(root, name, pin, *, dynamic=(), offline=False):
    """Reuse complete input directories. Fresh downloads publish only after verifying all requested names."""
    if name == "manager":
        path = fetch_manager_platform(root, pin, "win-x64", offline=offline)
        return {path.name: path}
    repo, tag = pin["repo"], pin["tag"]
    folder = check_path(Path(root) / name / tag)
    if name == "digitalis":
        names = required_names(name, tag)
        listed = None
        if not offline:
            digests = published_assets(repo, tag, with_digests=True)
            listed = set(digests)
            if listed != set(names):
                raise ValueError(f"{repo} {tag}: expected exactly {names}")
            for asset, value in digests.items():
                if not isinstance(value, str) or not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", value):
                    raise ValueError(f"Digitalis {asset}: missing or invalid GitHub digest. Delete the cache for {tag} and retry.")
        files = _named_assets(root, name, pin, names, offline=offline, listed=listed)
        actual = {}
        for asset in names[:1] if offline else names:
            with files[asset].open("rb") as stream:
                actual[asset] = hashlib.file_digest(stream, "sha256").hexdigest()
            if not offline and digests[asset].lower() != "sha256:" + actual[asset]:
                raise ValueError(f"Digitalis {asset}: GitHub digest mismatch. Delete the cache for {tag} and retry.")
        expected = digitalis_outer_sum(files[names[1]], names[0])
        if actual[names[0]] != expected:
            raise ValueError(f"Digitalis SHA256SUMS.txt: expected the exact ZIP name and SHA-256 for {tag}")
        return files
    if not dynamic and name in {"launcher", "installerx"}:
        pattern = LAUNCHER_ASSET if name == "launcher" else INSTALLER_ASSET
        descriptor = f"{repo} {tag}"
        present = [p.name for p in folder.iterdir()] if folder.is_dir() else []
        patterns = [pattern]
        if name == "installerx":
            patterns.append(INSTALLER_SOURCE)
        choices = present if offline or all(any(p.fullmatch(n) for n in present) for p in patterns) else published_assets(repo, tag)
        dynamic = tuple(unique_match(choices, p, descriptor) for p in patterns)
    return _named_assets(root, name, pin, required_names(name, tag, dynamic), offline=offline)


def _named_assets(root, name, pin, names, *, offline, listed=None):
    repo, tag = pin["repo"], pin["tag"]
    folder = check_path(Path(root) / name / tag)
    if not names or any(Path(asset).name != asset or not re.fullmatch(r"[A-Za-z0-9_.-]+", asset) for asset in names):
        raise ValueError(f"{repo} {tag}: missing or invalid required attachment names")
    missing = [asset for asset in names if not check_path(folder / asset).is_file() or (folder / asset).stat().st_size == 0]
    if missing and offline:
        raise FileNotFoundError(f"{repo} {tag}: offline attachments missing or empty: {', '.join(missing)}")
    if missing:
        if listed is None:
            listed = published_assets(repo, tag)
        if absent := sorted(set(names) - listed):
            raise FileNotFoundError(f"{repo} {tag}: release is missing {', '.join(absent)}")
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".download-", dir=folder) as temp:
            cmd = ["gh", "release", "download", tag, "--repo", f"github.com/{repo}", "--dir", temp]
            for asset in missing:
                cmd.extend(("--pattern", asset))
            run(*cmd)
            for asset in missing:
                if not (test := check_path(Path(temp) / asset)).is_file() or test.stat().st_size == 0:
                    raise FileNotFoundError(f"{repo} {tag}: download did not produce {asset}")
            for asset in missing:
                # The last writer may be another successful fetch of the same immutable attachment.
                (Path(temp) / asset).replace(folder / asset)
    return {asset: folder / asset for asset in names}


def source_checkout(root, name, pin, *, offline=False):
    """Fetch only the requested tag into a cache checkout, never into a maintainer checkout."""
    repo, tag = pin["repo"], pin["tag"]
    path = check_path(Path(root) / ".sources" / name / tag)
    if not (path / "HEAD").is_file() and not (path / ".git").exists():
        if offline:
            raise FileNotFoundError(f"{repo} {tag}: offline source checkout missing at .sources/{name}/{tag}")
        path.mkdir(parents=True, exist_ok=True)
        run("git", "init", "--bare", str(path))
    ref = f"refs/tags/{tag}"
    try:
        commit = run("git", "-C", str(path), "rev-parse", "--verify", f"{ref}^{{commit}}")
    except ValueError:
        if offline:
            raise ValueError(f"{repo}: offline source checkout lacks {tag}") from None
        run("git", "-C", str(path), "fetch", "--no-tags", f"https://github.com/{repo}.git", f"{ref}:{ref}")
        commit = run("git", "-C", str(path), "rev-parse", "--verify", f"{ref}^{{commit}}")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError(f"{repo} {tag}: unexpected object ID")
    if pin.get("commit") is not None and commit != pin["commit"]:
        raise ValueError(f"{repo} {tag}: cached or fetched tag commit differs from the release resolution")
    return path, commit


def input_root(args):
    supplied = getattr(args, "components_dir", None)
    cache = getattr(args, "component_cache", None)
    if supplied and cache:
        raise ValueError("Give either --components-dir or --component-cache")
    if supplied:
        return check_path(supplied), True
    if cache:
        return check_path(cache), False
    if not getattr(args, "output", None):
        raise ValueError("Give --output for the component cache or --components-dir for offline inputs")
    return check_path(Path(args.output) / "components"), False


def apk_code(version):
    major, minor, patch = (int(field) for field in version.split("."))
    if minor > 99 or patch > 99:
        raise ValueError("APK version fields would collide in versionCode")
    code = major * 10_000 + minor * 100 + patch
    if not 0 < code <= 2_100_000_000:
        raise ValueError("APK versionCode is outside Android's supported range")
    return code


def launcher_apk_code(version, filename):
    expected = LEGACY_LAUNCHER_CODES.get(version)
    if expected is None:
        expected = apk_code(version)
    name = LAUNCHER_ASSET.fullmatch(filename)
    if name is None or name[1] != str(expected):
        raise ValueError(f"Launcher {version}: attachment {filename!r} must use versionCode {expected}")
    return expected


def apk_manifest_version_code(apk):
    """Read only Android versionCode; preserved for InstallerX/older APKs."""
    return _apk_manifest_version(apk, read_name=False)[1]


def apk_manifest_version(apk):
    """Read Android (versionName, versionCode) from the compiled APK manifest."""
    return _apk_manifest_version(apk, read_name=True)


def _apk_manifest_version(apk, *, read_name):
    # Parse data only: no SDK tools, APK extraction, or code execution.
    with zipfile.ZipFile(apk) as archive:
        manifests = [entry for entry in archive.infolist() if entry.filename == "AndroidManifest.xml"]
        if len(manifests) != 1:
            raise ValueError(f"{Path(apk).name}: expected exactly one AndroidManifest.xml")
        info = manifests[0]
        if info.file_size < 8 or info.file_size > 1 << 20:
            raise ValueError(f"{Path(apk).name}: invalid AndroidManifest.xml size")
        data = archive.read(info)

    def chunk(offset, limit):
        if offset + 8 > limit:
            raise ValueError("Truncated Android manifest chunk")
        kind, header, size = struct.unpack_from("<HHI", data, offset)
        end = offset + size
        if header < 8 or size < header or end > limit:
            raise ValueError("Invalid Android manifest chunk extent")
        return kind, header, end

    kind, offset, limit = chunk(0, len(data))
    if kind != 3 or limit != len(data):
        raise ValueError("Expected compiled Android XML")
    pool = None
    while offset < limit:
        kind, header, end = chunk(offset, limit)
        if kind == 1:
            if pool is not None or header < 28:
                raise ValueError("Invalid Android manifest string pool")
            count, _, flags, start, _ = struct.unpack_from("<IIIII", data, offset + 8)
            start += offset
            table = offset + header
            if count > 32768 or table + count * 4 > start or start >= end:
                raise ValueError("Invalid Android manifest string pool offsets")
            pool = (count, table, start, end, flags & 0x100)
        elif kind == 0x102:
            if pool is None or header != 16 or offset + 36 > end:
                raise ValueError("Invalid Android manifest start element")
            pool_count, table, start, pool_end, utf8 = pool

            def string(index):
                if index == 0xFFFFFFFF:
                    return ""
                if index >= pool_count:
                    raise ValueError("Invalid Android manifest string reference")
                pos = start + struct.unpack_from("<I", data, table + index * 4)[0]
                if pos + 2 > pool_end:
                    raise ValueError("Invalid Android manifest string offset")
                if utf8:
                    def length8(at):
                        if at >= pool_end:
                            raise ValueError("Truncated Android manifest string length")
                        value = data[at]
                        if value < 128:
                            return value, at + 1
                        if at + 1 >= pool_end:
                            raise ValueError("Truncated Android manifest string length")
                        return (value & 127) * 256 + data[at + 1], at + 2
                    _, pos = length8(pos)
                    size, pos = length8(pos)
                    encoding, trailer = "utf-8", b"\0"
                else:
                    units = struct.unpack_from("<H", data, pos)[0]
                    pos += 2
                    if units & 0x8000:
                        if pos + 2 > pool_end:
                            raise ValueError("Truncated Android manifest string length")
                        units = (units & 0x7FFF) * 65536 + struct.unpack_from("<H", data, pos)[0]
                        pos += 2
                    size, encoding, trailer = units * 2, "utf-16-le", b"\0\0"
                if pos + size + len(trailer) > pool_end or data[pos + size:pos + size + len(trailer)] != trailer:
                    raise ValueError("Truncated Android manifest string")
                return data[pos:pos + size].decode(encoding)

            _, name, first, stride, count = struct.unpack_from("<IIHHH", data, offset + header)
            begin = offset + header + first
            if string(name) != "manifest" or first < 20 or stride < 20 or begin + count * stride > end:
                raise ValueError("Invalid Android manifest root")
            names, codes = [], []
            for at in range(begin, begin + count * stride, stride):
                namespace, attr, _, size, _, value_type, value = struct.unpack_from("<IIIHBBI", data, at)
                if string(namespace) != "http://schemas.android.com/apk/res/android":
                    continue
                attr_name = string(attr)
                if attr_name == "versionCode":
                    if size != 8 or value_type not in (0x10, 0x11) or not 0 < value <= 2_100_000_000:
                        raise ValueError("Unsupported Android versionCode value")
                    codes.append(value)
                elif read_name and attr_name == "versionName":
                    if size != 8 or value_type != 0x03 or not (version_name := string(value)):
                        raise ValueError("Unsupported Android versionName value")
                    names.append(version_name)
            if len(codes) != 1:
                raise ValueError("Expected exactly one Android versionCode")
            if read_name and len(names) != 1:
                raise ValueError("Expected exactly one Android versionName")
            return (names[0] if read_name else None, codes[0])
        offset = end
    raise ValueError("Missing Android manifest root")
