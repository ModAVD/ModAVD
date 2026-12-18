"""Independent component release pins and an isolated, reusable input cache."""

import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import zipfile

PIN_PATH = Path(__file__).with_name("config") / "components.json"
REPOSITORIES = dict(
    manager="ModAVDManager", extras="ModAVDExtras", ime="ModAVDHostIME",
    kernelsu="ModAVDKernelSU", launcher="ModAVDLauncher", bridge="ModAVDBridge",
    installerx="ModAVDInstallerX", community_nuxtui="ModAVD-NuxtUI",
    community_flutter="ModAVD-FlutterUI",
)
VERSION = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
PRERELEASE = dict(community_nuxtui="nuxtui", community_flutter="flutterui")
# A pattern is allowed only when the component owns an independent versionCode.
LAUNCHER_ASSET = re.compile(r"com\.modavd\.applist_([1-9][0-9]*)\.apk")
INSTALLER_ASSET = re.compile(r"InstallerX-Revived-online-[0-9]+(?:\.[0-9]+){1,2}\.apk")
INSTALLER_TAG = re.compile(r"v?[0-9]{1,6}(?:\.[0-9]{1,6}){1,2}")
ARCHIVES = {
    "manager": "ModAVDManager-{version}-win-x64.zip",
    "community_nuxtui": "ModAVD-NuxtUI-{version}-win-x64.zip",
    "community_flutter": "ModAVD-FlutterUI-{version}-win-x64.zip",
}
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
EXTERNAL_COMPONENTS = frozenset({"community_nuxtui", "community_flutter", "installerx"})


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


def load_pins(path=None):
    path = PIN_PATH if path is None else path
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError(f"duplicate pin table key: {key}")
            result[key] = value
        return result

    return parse_pins(json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=pairs))


def parse_pins(data):
    if not isinstance(data, dict) or set(data) != {"schema", "components", "sources"} or type(data["schema"]) is not int or data["schema"] != 1:
        raise ValueError("components.json: expected schema 1, components and sources")
    records, sources = data["components"], data["sources"]
    if not isinstance(records, dict) or set(records) != set(REPOSITORIES):
        raise ValueError("components.json: missing or unknown component name")
    if not isinstance(sources, dict) or set(sources) != {"classic"} or not isinstance(sources["classic"], str) or not VERSION.fullmatch(sources["classic"]):
        raise ValueError("components.json: sources.classic must be vX.Y.Z")
    for name, record in records.items():
        if not isinstance(record, dict) or set(record) != {"repo", "tag"} or record["repo"] != f"ModAVD/{REPOSITORIES[name]}":
            raise ValueError(f"components.json: incorrect repository or fields for {name}")
        # The InstallerX initial mirror tag has not yet been selected. Do not silently drop it.
        if name != "installerx" or record["tag"] is not None:
            tag_key(name, record["tag"])
    return data


def manager_release_hint(version):
    return f"先用 release-component.ps1 -Repo ModAVDManager -Version {version} 发管理器"


def require_manager_version(data, version):
    tag = data["components"]["manager"]["tag"]
    if tag != f"v{version}":
        raise ValueError(
            f"ModAVDManager pin {tag} must equal package version v{version}; "
            + manager_release_hint(version))
    return tag


def package_pins(data):
    records = data["components"]
    pending = [name for name, pin in records.items() if not pin["tag"]]
    if pending:
        raise ValueError("Unresolved component release pin(s): " + ", ".join(pending) + "; set the approved mirror tag first")
    return records


def required_names(name, tag, dynamic=()):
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


def published_assets(repo, tag):
    release = json.loads(run("gh", "api", f"repos/{repo}/releases/tags/{tag}"))
    if release["tag_name"] != tag or release["draft"]:
        raise ValueError(f"{repo} {tag}: expected an exact published release")
    return {entry["name"] for entry in release["assets"]}


def ensure_assets(root, name, pin, *, dynamic=(), offline=False):
    """Reuse complete input directories. Fresh downloads publish only after verifying all requested names."""
    repo, tag = pin["repo"], pin["tag"]
    folder = check_path(Path(root) / name / tag)
    if not dynamic and name in {"launcher", "installerx"}:
        pattern = LAUNCHER_ASSET if name == "launcher" else INSTALLER_ASSET
        descriptor = f"{repo} {tag}"
        present = [p.name for p in folder.iterdir()] if folder.is_dir() else []
        patterns = [pattern]
        if name == "installerx":
            patterns.append(INSTALLER_SOURCE)
        choices = present if offline or all(any(p.fullmatch(n) for n in present) for p in patterns) else published_assets(repo, tag)
        dynamic = tuple(unique_match(choices, p, descriptor) for p in patterns)
    names = required_names(name, tag, dynamic)
    if not names or any(Path(asset).name != asset or not re.fullmatch(r"[A-Za-z0-9_.-]+", asset) for asset in names):
        raise ValueError(f"{repo} {tag}: missing or invalid required attachment names")
    missing = [asset for asset in names if not check_path(folder / asset).is_file() or (folder / asset).stat().st_size == 0]
    if missing and offline:
        raise FileNotFoundError(f"{repo} {tag}: offline attachments missing or empty: {', '.join(missing)}")
    if missing:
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
        raise ValueError("IME version fields would collide in versionCode")
    code = major * 10_000 + minor * 100 + patch
    if not 0 < code <= 2_100_000_000:
        raise ValueError("IME versionCode is outside Android's supported range")
    return code


def apk_manifest_version_code(apk):
    """Read the Android versionCode attribute from an APK's compiled XML; no SDK tools or code execution."""
    with zipfile.ZipFile(apk) as archive:
        info = archive.getinfo("AndroidManifest.xml")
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
            versions = []
            for at in range(begin, begin + count * stride, stride):
                namespace, attr, _, size, _, value_type, value = struct.unpack_from("<IIIHBBI", data, at)
                if string(namespace) == "http://schemas.android.com/apk/res/android" and string(attr) == "versionCode":
                    if size != 8 or value_type not in (0x10, 0x11) or not 0 < value <= 2_100_000_000:
                        raise ValueError("Unsupported Android versionCode value")
                    versions.append(value)
            if len(versions) != 1:
                raise ValueError("Expected exactly one Android versionCode")
            return versions[0]
        offset = end
    raise ValueError("Missing Android manifest root")
