#!/usr/bin/env python3
"""Build an isolated, local-only Apple silicon Next test root from pinned inputs."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import datetime as dt
import errno
import fcntl
import hashlib
import http.server
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import package as pkg
from manager.component import need as require, unique_pairs as unique_object

PINS = json.loads((HERE / "next-headless.json").read_bytes())
SCOPE = "N2/N3 isolated local packaging and tests only"
MARKER = ".modavd-next-local.json"
CONFIG = "mas-avd.json"
SDK_ROUTE = "/repository2-3.xml"
PLAY_ROUTE = "/sys-img/google_apis_playstore/sys-img2-3.xml"
CATALOGS = {
    SDK_ROUTE: ("sdk.xml", "{http://schemas.android.com/sdk/android/repo/repository2/03}sdk-repository"),
    PLAY_ROUTE: ("play.xml", "{http://schemas.android.com/sdk/android/repo/sys-img2/03}sdk-sys-img"),
}
PROGRAMS = {"emulators;17204250": "engine-next", "emulator": "emulator"}
COMPONENTS = {"platform-tools": "platform-tools",
              "system-image": "system-images;android-37.0;google_apis_playstore;arm64-v8a"}


def read_file(path, limit=65536, *, private=False):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_size <= limit, f"Invalid file: {path.name}")
        if private:
            require(info.st_uid == os.geteuid() and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600,
                    "Use a private receipt file (0600)")
        data = stream.read(limit + 1)
        require(len(data) == info.st_size and info.st_ctime_ns == os.fstat(fd).st_ctime_ns,
                f"File changed while reading: {path.name}")
        return data


def read_json(path):
    return json.loads(read_file(path), object_pairs_hook=unique_object)


def write_json(path, obj):
    with path.open("x", encoding="utf-8") as out:
        json.dump(obj, out, indent=2, sort_keys=True)
        out.write("\n")
        out.flush()
        os.fsync(out.fileno())


def consent_plan():
    # A template only. Nothing in this command records or implies consent.
    return [dict({k: v for k, v in row.items() if k != "size"},
                 scope=SCOPE, confirmed_at_utc="") for row in PINS]


def check_consent(path, schema=2):
    data = read_file(path, private=True)
    rows = json.loads(data, object_pairs_hook=unique_object)
    expected = {item["package"]: item for item in consent_plan()}
    require(isinstance(rows, list) and len(rows) == len(expected), "Expected one consent per package")
    for row in rows:
        require(isinstance(row, dict) and isinstance(row.get("package"), str), "Invalid consent row")
        reference = expected.pop(row["package"], None)
        require(reference is not None, "Unexpected or duplicate package")
        when = row.get("confirmed_at_utc")
        require(isinstance(when, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z", when), "Explicit UTC consent time required")
        require(dt.datetime.fromisoformat(when) <= dt.datetime.now(dt.UTC), "Consent time is in the future")
        reference["confirmed_at_utc"] = when
        require(row == reference, "Package, URL, digest, license or local scope differs from the plan")
    if schema == 1:
        return hashlib.sha256(data).hexdigest()
    canonical = json.dumps(sorted(rows, key=lambda row: row["package"]), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def one(node, path):
    children = node.findall(path)
    require(len(children) == 1, f"Missing or ambiguous catalog field: {path}")
    return children[0]


def catalog_package(root, pin):
    # SDK and Preview can publish the same path on different channels.
    package = pin["package"]
    channel = "channel-2" if package.startswith("emulators;") else "channel-0"
    matches = [p for p in root.findall("remotePackage") if p.get("path") == package
               and one(p, "channelRef").get("ref") == channel]
    require(len(matches) == 1, f"Missing or ambiguous catalog package: {package}")
    entry, = matches
    require(one(entry, "uses-license").get("ref") == pin["license_id"], f"Wrong license: {package}")
    revision = one(entry, "revision")
    expected = pin["revision"].split(".")
    require([e.tag for e in revision] == ["major", "minor", "micro"][:len(expected)]
            and all(re.fullmatch(r"[0-9]{1,9}", e.text or "") for e in revision), f"Invalid revision: {package}")
    image = package == COMPONENTS["system-image"]
    arch = "aarch64" if package in PROGRAMS else None
    os_name = None if image else "macosx"
    choices = [a for a in one(entry, "archives").findall("archive")
               if a.findtext("host-os") == os_name and a.findtext("host-arch") == arch]
    require(len(choices) == 1, f"Missing or ambiguous archive: {package}")
    archive, = choices
    require(len(archive.findall("host-os")) == int(os_name is not None)
            and len(archive.findall("host-arch")) == int(arch is not None), f"Wrong host: {package}")
    complete = one(archive, "complete")
    url = one(complete, "url").text
    name = pin["url"].rsplit("/", 1)[-1]
    actual = [e.text for e in revision]
    if package == "platform-tools" and list(map(int, actual)) > list(map(int, expected)):
        # Google's moving stable slot no longer lists our offline 37.0.1.
        # Never substitute the newer ZIP or let it claim the old filename.
        require(url == f"platform-tools_r{'.'.join(actual)}-darwin.zip" and url != name
                and re.fullmatch(r"[1-9][0-9]{0,11}", one(complete, "size").text or ""),
                "Conflicting platform-tools archive")
        return
    require(actual == expected and url == name and one(complete, "size").text == str(pin["size"]),
            f"Catalog package changed: {package}")


def catalogs(directory):
    # Catalogs supply license text, never installation choices. Forward only
    # the exact, verified texts to the local mirror. No third-party XML is
    # reparsed by Manager. stage_inputs still checks every ZIP's SHA-256.
    result = {}
    for route, (name, tag) in CATALOGS.items():
        data = read_file(directory / name, 16 << 20)
        require(b"<!DOCTYPE" not in data and b"\0" not in data, f"Invalid catalog: {name}")
        try:
            root = ET.fromstring(data.decode("utf-8"))
        except (ET.ParseError, UnicodeError):
            raise ValueError(f"Invalid catalog: {name}") from None
        require(root.tag == tag, f"Wrong catalog: {name}")
        output = ET.Element(tag)
        seen = set()
        for pin in PINS:
            if (pin["package"] == COMPONENTS["system-image"]) != (route == PLAY_ROUTE):
                continue
            catalog_package(root, pin)
            key = pin["license_id"]
            if key not in seen:
                nodes = [el for el in root.iter() if el.tag.rsplit("}", 1)[-1] == "license" and el.get("id") == key]
                require(len(nodes) == 1 and nodes[0] in root and nodes[0].text and not len(nodes[0]),
                        f"Missing or ambiguous license: {key}")
                ET.SubElement(output, "license", id=key).text = nodes[0].text
                seen.add(key)
        result[route] = ET.tostring(output, encoding="utf-8")
    license_texts(result)
    return result


def license_texts(data):
    # Match Manager: trim outer whitespace and append one newline.
    result = {}
    for row in PINS:
        key = row["license_id"]
        if key not in result:
            source = PLAY_ROUTE if key == "android-sdk-arm-dbt-license" else SDK_ROUTE
            nodes = [el for el in ET.fromstring(data[source])
                     if el.tag.rsplit("}", 1)[-1] == "license" and el.get("id") == key]
            require(len(nodes) == 1 and nodes[0].text and not len(nodes[0]), f"Missing or ambiguous license: {key}")
            result[key] = (nodes[0].text.strip() + "\n").encode("utf-8")
        require(hashlib.sha256(result[key]).hexdigest() == row["license_sha256"], f"License text changed: {key}")
    return result


@contextmanager
def local_catalogs(data):
    # Serve only the two immutable license manifests to Manager's existing
    # installer. No filesystem routes, proxies, redirects or upstream requests.
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in data:
                self.send_error(404)
                return
            body = data[self.path]
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


def port_config(base):
    require(type(base) is int and 21000 <= base <= 49000 and base % 100 == 0, "Invalid test port base")
    return dict(portBase=base, adbServerPort=base + 50, scriptAdbServerPort=base + 49, shareDefaultAdbServer=False)


def private_dir(path):
    st = path.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid() and not st.st_mode & 0o077,
            f"Private directory required (0700): {path}")


def check_config(path, base):
    config = read_json(path)
    for key, value in port_config(base).items():
        require(type(config.get(key)) is type(value) and config[key] == value, f"Changed port or sharing setting: {key}")
    require(isinstance(config.get("instances"), dict) and "5" not in config["instances"], "Invalid instance map")
    require(not config.get("sdkRoot"), "External SDK is not supported for this isolated root")


def reserved_bases(pool):
    reserved = set()
    for other in pool.iterdir():
        if other.is_symlink() or not other.is_dir() or not os.path.lexists(other / MARKER):
            continue
        private_dir(other)
        base = read_json(other / MARKER)["portBase"]
        check_config(other / CONFIG, base)
        require(base not in reserved, "Existing test roots overlap")
        reserved.add(base)
    return reserved


def probe_block(base):
    # The pool lock serializes publication. Probe each socket separately so
    # a 100-port block also works with a small file descriptor limit.
    for port in range(base, base + 100):
        for family, addr in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):
            try:
                with socket.socket(family, socket.SOCK_STREAM) as sock:
                    if family == socket.AF_INET6:
                        sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                    sock.bind((addr, port))
            except OSError as error:
                if family == socket.AF_INET6 and error.errno in (
                        errno.EAFNOSUPPORT, errno.EPROTONOSUPPORT, errno.EADDRNOTAVAIL):
                    continue
                raise


@contextmanager
def allocation(pool, requested):
    """All test roots for this user live directly in one private pool."""
    private_dir(pool)
    fd = os.open(pool, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        used = reserved_bases(pool)
        for base in ([requested] if requested is not None else range(21200, 49001, 100)):
            plan = port_config(base)
            if base in used:
                continue
            try:
                probe_block(base)
            except OSError as error:
                if error.errno != errno.EADDRINUSE:
                    raise
                continue
            yield plan
            return
        raise ValueError("No unused port block available for this test root")
    finally:
        os.close(fd)


def failure_detail(result, root, executable):
    # Manager writes its --json failure envelope to stdout. Never print a
    # raw payload, partial data, arbitrary details or the sandbox command.
    fields = []
    if len(result.stdout) <= 1 << 20:
        try:
            obj = json.loads(result.stdout, object_pairs_hook=unique_object)
        except (ValueError, RecursionError):
            obj = None
        if isinstance(obj, dict) and obj.get("ok") is False and isinstance(obj.get("error"), dict):
            for key in ("code", "message", "advice"):
                value = obj["error"].get(key)
                if isinstance(value, str) and value.strip():
                    fields.append(value)
    if not fields and len(result.stderr) <= 1 << 20:
        fields.append(result.stderr.decode("utf-8", "replace"))
    # Replace longer paths first, including a tool inside the root and
    # paths containing spaces. Then flatten whitespace and control bytes.
    detail = " ".join(fields)
    paths = {}
    for path, label in ((executable, "<tool>"), (root, "<root>"), (executable.parent, "<tools>")):
        for value in (str(path), os.path.realpath(path)):
            if value not in ("/", "."):
                paths.setdefault(value, label)
    for value in sorted(paths, key=len, reverse=True):
        detail = detail.replace(value, paths[value])
    detail = " ".join("".join(c if c.isprintable() else " " for c in detail).split())
    detail = re.sub(r"(?i)(?:\b|(?<=_))(?:authorization|bearer|token|password|secret|api[_-]?key)\b.*", "<redacted>", detail)
    detail = re.sub(r"(?:https?://|/)[^\s]*", "<path>", detail)
    return detail.encode("utf-8")[:1024].decode("utf-8", "ignore") or "no usable error details"


def check_tool(path, label="SDK tool"):
    try:
        pkg.arm64_executable(path)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        raise ValueError(f"Expected an executable arm64 {label}") from None


def invoke(root, args, port=None):
    # Staging must work offline. Components fetch may contact its pinned
    # loopback catalog server only. Boot tests are a separate, explicit step.
    profile = '(version 1)(allow default)(deny network-outbound)(deny network-bind)'
    if port is not None:
        profile += f'(allow network-outbound (remote ip "localhost:{port}"))'
    profile += '(deny file-write* (require-all (require-not (subpath (param "ROOT"))) (require-not (subpath "/dev"))))'
    env = dict(PATH="/usr/bin:/bin:/usr/sbin:/sbin", LANG="en_US.UTF-8",
               HOME=str(root / "home"), CFFIXED_USER_HOME=str(root / "home"), TMPDIR=str(root / "tmp") + "/")
    executable = Path(args[0])
    label = "modavd" if executable == root / "tools/modavd" else "macossdk"
    try:
        result = subprocess.run(["/usr/bin/sandbox-exec", "-D", "ROOT=" + str(root), "-p", profile, *args],
                                cwd=root, env=env, capture_output=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError(f"Cannot run {label} during package validation ({type(error).__name__})") from None
    if result.returncode:
        detail = failure_detail(result, root, executable)
        raise ValueError(f"{label} failed during package validation (exit {result.returncode}): {detail}")
    return json.loads(result.stdout, object_pairs_hook=unique_object)


def verify_catalogue(catalogue):
    require(catalogue["platform"] == "macos-arm64" and type(catalogue["schema"]) is int and
            catalogue["schema"] == 1, "Wrong SDK contract")
    pins = {row["package"]: row for row in PINS}
    rows = catalogue["components"]
    require(len(rows) == 2 and {r["id"] for r in rows} == COMPONENTS.keys(), "Unexpected SDK component set")
    for row in rows:
        pin = pins[COMPONENTS[row["id"]]]
        require(row["archive"]["sha256"] == pin["sha256"] and row["archive"]["size"] == pin["size"]
                and row["license"]["id"] == pin["license_id"] and row["license"]["sha256"] == pin["license_sha256"]
                and row["archivePath"] == pin["url"].split("/repository/", 1)[1], "SDK and package pins differ")
        if row["id"] == "system-image":
            require(row["catalogueRevision"] == pin["revision"] and row["revision"] == "7" and
                    row["destination"] == pin["package"].replace(";", "/"),
                    "P37 requires catalog 8 and installed properties 7")
        else:
            require(row["revision"] == pin["revision"] and row["destination"] == "platform-tools",
                    "Unexpected platform tools")


def stage_inputs(root, temp, archives):
    for row in PINS:
        name = row["url"].rsplit("/", 1)[-1]
        source = archives / name
        st = source.lstat()
        require(stat.S_ISREG(st.st_mode) and st.st_size == row["size"], f"Missing or wrong-size input: {name}")
        target = PROGRAMS.get(row["package"])
        archive = (temp if target else root / "downloads") / name
        # Verify a private snapshot before ditto or Manager sees it.
        shutil.copyfile(source, archive, follow_symlinks=False)
        require(not archive.is_symlink() and pkg.digest(archive) == row["sha256"], f"Archive changed: {name}")
        if target:
            extracted = temp / ("unpack-" + target)
            subprocess.run(["/usr/bin/ditto", "-x", "-k", archive, extracted], check=True, timeout=180)
            require(list(extracted.iterdir()) == [extracted / "emulator"], "Unexpected emulator archive layout")
            pkg.rename_exclusive(extracted / "emulator", root / "sdk" / target)


def install_components(root, tool, data):
    verify_catalogue(invoke(root, [tool, "catalogue"]))
    with local_catalogs(data) as port:
        for extra in ([], ["--engine", "next"]):
            result = invoke(root, [root / "tools/modavd", "--root", root, "--json", "components", "fetch",
                                   "--mirror-url", f"http://127.0.0.1:{port}/", "--accept-license", *extra], port)
            rows = result["data"]["components"]
            require(result["ok"] and len(rows) == 2 and {r["id"] for r in rows} == COMPONENTS.keys()
                    and all(r["skipped"] is bool(extra) for r in rows), "Unexpected SDK install or reuse result")


def signatures(root):
    sdk = root / "sdk"
    for name, target in PROGRAMS.items():
        directory = sdk / target
        properties = pkg.properties(directory / "source.properties")
        pin = next(p for p in PINS if p["package"] == name)
        require(properties["Pkg.Path"] == name and properties["Pkg.Revision"] == pin["revision"],
                f"Program identity changed: {name}")
    wanted = pkg.SDK_37_3_SIGNATURE_XATTRS
    for file in ("LICENSE", "NOTICE.csv", "NOTICE.txt", "source.properties"):
        path = sdk / "emulator" / file
        actual = {k for k in pkg.list_xattrs(path) if k.startswith("com.apple.cs.")}
        require(actual == wanted and all(pkg.get_xattr(path, k) for k in wanted), f"Missing signed resource: {file}")
    for unit in ("tools", "sdk/emulator", "sdk/engine-next", "sdk/platform-tools"):
        pkg.verify_signatures(root / unit)
    for file in ("tools/modavd", "sdk/emulator/qemu-img", "sdk/engine-next/emulator-check", "sdk/platform-tools/adb"):
        pkg.arm64_executable(root / file)
    for name in ("emulator", "bin/qemu-system-aarch64"):
        path = sdk / "engine-next" / name
        pkg.arm64_executable(path)
        pkg.verify_hypervisor_slice(path, name, "arm64")


def inventory(root):
    """Fingerprint immutable files and sealed resources only. Exclude guest state, keys, logs and timestamps."""
    digest = hashlib.sha256()
    for name in ("tools", "sdk", "licenses"):
        unit = root / name
        require(not unit.is_symlink() and unit.is_dir(), f"Missing directory: {name}")
        for file in pkg.entries(unit):
            require(not file.is_symlink(), "Unexpected symlink in a pinned payload")
            attrs = {k: hashlib.sha256(pkg.get_xattr(file, k)).hexdigest()
                     for k in pkg.list_xattrs(file) if k.startswith("com.apple.cs.")}
            value = pkg.digest(file) if file.is_file() else "dir"
            record = [file.relative_to(root).as_posix(), file.stat().st_mode, value, attrs]
            digest.update(json.dumps(record, sort_keys=True).encode() + b"\n")
    return digest.hexdigest()


def validate(root, tool):
    for row in PINS:
        require(pkg.digest(root / "licenses" / (row["license_id"] + ".txt")) == row["license_sha256"],
                "Bundled license text changed")
    signatures(root)
    verify_catalogue(invoke(root, [tool, "catalogue"]))
    summary = invoke(root, [tool, "verify", root / "sdk", root / "licenses"])
    pins = {row["package"]: row for row in PINS}
    require(summary.keys() == COMPONENTS.keys(), "Missing component receipts")
    for key, name in COMPONENTS.items():
        require(summary[key]["archiveSha256"] == pins[name]["sha256"], "Receipt digest mismatch")


def assemble(args):
    output = args.output.absolute()
    require(not os.path.lexists(output), "Output already exists")
    private_dir(output.parent)
    output = output.parent.resolve(strict=True) / output.name
    accepted = check_consent(args.accepted)
    data = catalogs(args.catalogs)
    texts = license_texts(data)
    check_tool(args.manager, "Manager")
    check_tool(args.sdk_tool)
    pkg.space(output.parent, 9 * 1024**3)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".next-stage-") as directory:
        temp = Path(directory)
        root = temp / "root"
        for unit in ("tools", "sdk", "licenses", "downloads", "tmp", "home/Library/Application Support/ModAVD"):
            (root / unit).mkdir(mode=0o700, parents=True)
        write_json(root / "home/Library/Application Support/ModAVD/boot-count.json", {"enabled": False})
        try:
            shutil.copy2(args.manager, root / "tools/modavd")
        except OSError:
            raise ValueError("Cannot stage the Manager executable") from None
        for name, text in texts.items():
            (root / "licenses" / (name + ".txt")).write_bytes(text)
        stage_inputs(root, temp, args.archives)
        with allocation(output.parent, args.port_base) as plan:
            write_json(root / CONFIG, dict(plan, instances={}))
            install_components(root, args.sdk_tool, data)
            fingerprint = inventory(root)
            validate(root, args.sdk_tool)
            check_config(root / CONFIG, plan["portBase"])
            marker = dict(schema=2, scope=SCOPE, sources=PINS, inventory=fingerprint,
                          consentSHA256=accepted, portBase=plan["portBase"])
            write_json(root / MARKER, marker)
            pkg.space(output.parent)
            pkg.rename_exclusive(root, output)
    return marker["portBase"]


def verify(args):
    private_dir(args.output)
    root = args.output.resolve(strict=True)
    marker = read_json(root / MARKER)
    require(type(marker["schema"]) is int and marker["schema"] in (1, 2) and
            marker["scope"] == SCOPE and marker["sources"] == PINS and
            marker["consentSHA256"] == check_consent(args.accepted, marker["schema"]), "Wrong package or consent receipt")
    check_config(root / CONFIG, marker["portBase"])
    require(inventory(root) == marker["inventory"], "Immutable package content or signature changed")
    check_tool(args.sdk_tool)
    validate(root, args.sdk_tool)
    return marker["portBase"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("plan", help="Print the exact package plan with blank consent times")
    show = commands.add_parser("licenses", help="Print the three verified texts from the supplied local catalogs")
    show.add_argument("--catalogs", type=Path, required=True)
    build = commands.add_parser("assemble", help="Create a new local test root")
    check = commands.add_parser("verify", help="Recheck previously staged files without booting")
    for command in (build, check):
        for key in ("output", "sdk-tool", "accepted"):
            command.add_argument("--" + key, type=Path, required=True)
    for key in ("manager", "archives", "catalogs"):
        build.add_argument("--" + key, type=Path, required=True)
    build.add_argument("--port-base", type=int)
    args = parser.parse_args()
    if args.action == "plan":
        print(json.dumps(consent_plan(), indent=2))
        return
    if args.action == "licenses":
        for name, text in license_texts(catalogs(args.catalogs)).items():
            sys.stdout.buffer.write(name.encode() + b"\n" + text + b"\n")
        return
    require(sys.platform == "darwin" and platform.machine() == "arm64", "Native Apple silicon required")
    args.sdk_tool = args.sdk_tool.absolute()
    os.umask(0o077)
    base = assemble(args) if args.action == "assemble" else verify(args)
    print(json.dumps(dict(ok=True, scope=SCOPE, **port_config(base))))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, ET.ParseError, subprocess.SubprocessError) as error:
        sys.exit(f"Next package failed: {error}")
