#!/usr/bin/env python3
"""Build a pinned, clean ModAVDManager checkout into a new macOS ARM64 bundle."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
UPSTREAM = "https://github.com/ModAVD/ModAVDManager.git"
TOOLCHAIN = "go1.26.5"
RESERVE = 20 * 1024**3
RECEIPT = ".modavd-manager-build.json"
RECEIPT_SCHEMA = 3
PROXY_MACHINES = {"x86_64": 62, "arm64-v8a": 183}


def run(argv, *, cwd=None, env=None, capture=False, timeout=1200):
    print("+", " ".join(map(str, argv)), flush=True)
    return subprocess.run(list(map(str, argv)), cwd=cwd, env=env, check=True,
                          stdout=subprocess.PIPE if capture else None,
                          stderr=subprocess.PIPE if capture else None, text=True, timeout=timeout)


def space(path):
    while not path.exists():
        path = path.parent
    if shutil.disk_usage(path).free < RESERVE:
        raise RuntimeError("Build stopped: at least 20 GiB must remain free")


def digest(path):
    with path.open("rb") as incoming:
        return hashlib.file_digest(incoming, "sha256").hexdigest()


def version_string(value, field):
    match = re.fullmatch(r"v?(0|[1-9][0-9]{0,18})\.(0|[1-9][0-9]{0,18})\.(0|[1-9][0-9]{0,18})", value) if isinstance(value, str) else None
    if not match or not any(int(part) for part in match.groups()) or any(int(part) > (1 << 63) - 1 for part in match.groups()):
        raise RuntimeError(f"{field} must be a nonzero X.Y.Z version")
    return ".".join(match.groups())


def build_identity(build):
    if type(build) is int and 0 < build <= (1 << 31) - 1:
        return build
    if isinstance(build, str):
        return version_string(build, "--build")
    raise RuntimeError("--build must be X.Y.Z or a positive legacy integer up to 2147483647")


def package_identity(version, build):
    return version_string(version, "--version"), build_identity(build)


def build_arg(value):
    return int(value) if re.fullmatch(r"[0-9]+", value) else value


def core_build_id(build):
    return f"mas-{build}" if type(build) is int else build


def source_state(source, revision):
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise RuntimeError("--revision must be the full 40-character Manager commit SHA")
    def git(*args):
        return run(["git", "-C", source, *args], capture=True, timeout=30).stdout.strip()
    if git("rev-parse", "--show-toplevel") != str(source):
        raise RuntimeError("--source must be the checkout root")
    if git("rev-parse", "HEAD") != revision:
        raise RuntimeError("Manager HEAD differs from --revision; the checkout was not modified")
    if git("status", "--porcelain", "--untracked-files=all"):
        raise RuntimeError("Manager checkout must be clean; local changes were retained")
    ignored = git("ls-files", "--others", "--ignored", "--exclude-standard").splitlines()
    generated_guest_files = {
        "internal/guest/proxyd/modavd-proxyd",
        "internal/guest/proxyd/modavd-proxyd-arm64",
        "internal/guest/proxyd/modavd-proxyd.gz",
        "internal/guest/proxyd/modavd-proxyd-arm64.gz",
    }
    if any(path not in generated_guest_files for path in ignored):
        raise RuntimeError("Ignored build inputs exist outside generated guest payloads; choose a clean checkout")
    if not (source / "go.mod").read_text().startswith("module modavd\n"):
        raise RuntimeError("Not a ModAVDManager module")
    text = (source / "internal/buildinfo/buildinfo.go").read_text()
    match = re.search(r'^var Version = "([0-9]+\.[0-9]+\.[0-9]+)"$', text, re.M)
    protocol = re.search(r"^const Protocol = ([0-9]+)$", text, re.M)
    if not match or not protocol:
        raise RuntimeError("Cannot read Manager buildinfo version/protocol")
    return {"revision": revision, "tree": git("rev-parse", "HEAD^{tree}"),
            "managerVersion": match[1], "protocol": int(protocol[1])}


def prepare(source, revision):
    # Only a newly created clone is checked out. An existing checkout is read-only.
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise RuntimeError("--revision must be the full 40-character Manager commit SHA")
    if not source.exists():
        source.parent.mkdir(parents=True, exist_ok=True)
        run(["git", "clone", "--no-checkout", UPSTREAM, source])
        run(["git", "fetch", "--depth=1", "origin", revision], cwd=source)
        run(["git", "checkout", "--detach", revision], cwd=source)
    return source_state(source, revision)


def source_snapshot(source, revision, temporary):
    archive_path = temporary / "source.tar"
    snapshot = temporary / "source"
    run(["git", "-C", source, "archive", "--format=tar", "--output", archive_path, revision])
    snapshot.mkdir()
    run(["/usr/bin/tar", "-xf", archive_path, "-C", snapshot])
    archive_path.unlink()
    return snapshot


def validate_guest_receipts(payloads):
    if not isinstance(payloads, dict) or set(payloads) != set(PROXY_MACHINES):
        raise RuntimeError("Manager build requires receipts for both guest proxy ABIs")
    names = set()
    for abi, machine in PROXY_MACHINES.items():
        entry = payloads[abi]
        if (not isinstance(entry, dict) or entry.get("machine") != machine
                or type(entry.get("bytes")) is not int or not 20 <= entry["bytes"] <= 64 << 20
                or not isinstance(entry.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])
                or not isinstance(entry.get("filename"), str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", entry["filename"])
                or entry["filename"] in names):
            raise RuntimeError("Manager receipt has an invalid guest payload identity: " + abi)
        names.add(entry["filename"])


def build_guest_payloads(snapshot, env):
    helper = "./internal/tools/macosproxyd"
    if not (snapshot / helper / "main.go").is_file():
        raise RuntimeError("Select a Manager revision with its macosproxyd build entry point")
    try:
        result = run(["go", "run", helper], cwd=snapshot, env=env, capture=True)
    except subprocess.CalledProcessError as error:
        raise RuntimeError(error.stderr.strip() or "Manager guest payload build failed") from error
    payloads = json.loads(result.stdout)
    validate_guest_receipts(payloads)
    embedded = []
    for entry in payloads.values():
        path = snapshot / "internal/guest/proxyd" / entry["filename"]
        if path.stat().st_size != entry["bytes"]:
            raise RuntimeError("Manager guest proxy does not match its receipt: " + entry["filename"])
        binary = path.read_bytes()
        if hashlib.sha256(binary).hexdigest() != entry["sha256"]:
            raise RuntimeError("Manager guest proxy does not match its receipt: " + entry["filename"])
        embedded.append(binary)
    return payloads, embedded


def build_environment(developer_dir=None):
    env = os.environ.copy()
    env.update(GOTOOLCHAIN=TOOLCHAIN, GOOS="darwin", GOARCH="arm64", CGO_ENABLED="1",
               GOFLAGS="", GOENV="off", GOWORK="off", MACOSX_DEPLOYMENT_TARGET="13.0")
    if developer_dir is not None:
        env["DEVELOPER_DIR"] = str(developer_dir)
    return env


def submit_notary(archive, profile, env=None):
    result = run(["/usr/bin/xcrun", "notarytool", "submit", archive,
                  "--keychain-profile", profile, "--wait", "--output-format", "json"],
                 env=env, capture=True, timeout=1200)
    receipt = json.loads(result.stdout)
    if receipt.get("status") != "Accepted" or not receipt.get("id"):
        raise RuntimeError("Apple did not accept notarization: " + str(receipt.get("id", "unknown submission")))
    return receipt["id"]


def build(args):
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise RuntimeError("Build requires an Apple Silicon Mac and the macOS SDK")
    version, build_id = package_identity(args.version, args.build)
    if args.notary_profile and args.sign_identity == "-":
        raise RuntimeError("Notarization requires an explicit Developer ID Application signing identity")
    signing = ["/usr/bin/codesign", "--force", "--sign", args.sign_identity]
    if args.sign_identity != "-":
        signing += ["--options", "runtime", "--timestamp"]
    source = args.source
    space(source.parent)
    state = prepare(source, args.revision)
    output = args.output
    if os.path.lexists(output):
        raise RuntimeError("Output already exists; choose a new --output")
    if output.is_relative_to(source) or source.is_relative_to(output):
        raise RuntimeError("Source and output must not overlap")
    output.parent.mkdir(parents=True, exist_ok=True)
    space(output.parent)
    env = build_environment(args.developer_dir)
    # Everything is generated outside the source checkout, including go:embed inputs.
    with tempfile.TemporaryDirectory(prefix=".modavd-manager-", dir=output.parent) as directory:
        temporary = Path(directory)
        stage = temporary / "dist"
        tools = stage / "tools"
        tools.mkdir(parents=True)
        snapshot = source_snapshot(source, args.revision, temporary)
        payloads, embedded = build_guest_payloads(snapshot, env)
        if args.skip_checks:
            run(["go", "test", "-run", "^TestProxyDaemon$", "./internal/guest"], cwd=snapshot, env=env)
        else:
            run(["go", "test", "./..."], cwd=snapshot, env=env)
            run(["go", "vet", "./..."], cwd=snapshot, env=env)
        built_hashes = {}
        for name, package in (("modavd", "."), ("modavd-manager", "./cmd/modavd-gui")):
            space(output.parent)
            run(["go", "build", "-trimpath", "-buildvcs=false", "-ldflags=-s -w",
                 "-o", tools / name, package], cwd=snapshot, env=env)
            binary = (tools / name).read_bytes()
            if any(payload not in binary for payload in embedded):
                raise RuntimeError("Built host executable lacks a generated guest payload: " + name)
            built_hashes[name] = hashlib.sha256(binary).hexdigest()
            identifier = "org.modavd.cli" if name == "modavd" else "org.modavd.manager-cli"
            run([*signing, "--identifier", identifier, tools / name], env=env, timeout=120)
        contents = stage / "ModAVD.app/Contents"
        binaries = contents / "MacOS"
        binaries.mkdir(parents=True)
        shutil.copy2(tools / "modavd-manager", binaries / "ModAVD")
        info = {"CFBundleName": "ModAVD", "CFBundleDisplayName": "ModAVD", "CFBundleExecutable": "ModAVD",
                "CFBundleIdentifier": "org.modavd.manager", "CFBundlePackageType": "APPL",
                "CFBundleShortVersionString": state["managerVersion"], "CFBundleVersion": version,
                "LSMinimumSystemVersion": "13.0", "NSHighResolutionCapable": True}
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        run([*signing, stage / "ModAVD.app"], env=env, timeout=120)
        # Bundle signing binds Info.plist; the standalone entry keeps its own signature.
        run(["/usr/bin/codesign", "--verify", "--deep", "--strict", stage / "ModAVD.app"], timeout=60)
        for name in ("modavd", "modavd-manager"):
            run(["/usr/bin/codesign", "--verify", "--strict", tools / name], timeout=60)
        submission_id = None
        if args.notary_profile:
            submission = temporary / "notarize.zip"
            run(["/usr/bin/ditto", "-c", "-k", "--keepParent", stage, submission], env=env, timeout=120)
            submission_id = submit_notary(submission, args.notary_profile, env)
            run(["/usr/bin/xcrun", "stapler", "staple", stage / "ModAVD.app"], env=env, timeout=120)
            run(["/usr/bin/xcrun", "stapler", "validate", stage / "ModAVD.app"], env=env, timeout=120)
            run(["/usr/sbin/spctl", "--assess", "--type", "execute", stage / "ModAVD.app"], timeout=120)
        for name in ("LICENSE", "NOTICE"):
            if (source / name).is_file():
                shutil.copy2(source / name, stage / name)
        if source_state(source, args.revision) != state:
            raise RuntimeError("Manager source changed during the build")
        receipt = {"schema": RECEIPT_SCHEMA, "upstream": UPSTREAM, **state, "toolchain": TOOLCHAIN,
                   "platform": "macos-arm64", "version": version, "build": build_id,
                   "signature": "ad-hoc-integrity" if args.sign_identity == "-" else "identity-signed",
                   "appNotarized": submission_id is not None, "notarySubmission": submission_id, "checks": "proxy-daemon-only" if args.skip_checks else "test-and-vet",
                   "builtBinarySha256": built_hashes, "guestPayloads": payloads}
        (stage / RECEIPT).write_text(json.dumps(receipt, indent=2) + "\n")
        checksums = {p.relative_to(stage).as_posix(): digest(p) for p in sorted(stage.rglob("*")) if p.is_file()}
        (stage / "SHA256SUMS.json").write_text(json.dumps(checksums, indent=2) + "\n")
        space(output.parent)
        # Atomic, exclusive publication. Do not overwrite a path created during the build.
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        rename = libc.renamex_np
        rename.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
        rename.restype = ctypes.c_int
        if rename(os.fsencode(stage), os.fsencode(output), 4):
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error), str(output))
    print(json.dumps({"output": str(output), **receipt}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "build"), nargs="?", default="build")
    parser.add_argument("--source", type=Path, default=ROOT / ".macos-work/manager")
    parser.add_argument("--revision", required=True, help="Exact clean ModAVDManager commit; never a moving branch")
    parser.add_argument("--version", help="ModAVD package version X.Y.Z (Manager version comes from its buildinfo)")
    parser.add_argument("--build", type=build_arg, help="Full core version X.Y.Z, or legacy integer Y")
    parser.add_argument("--output", type=Path, default=ROOT / ".macos-work/manager-dist")
    parser.add_argument("--developer-dir", type=Path)
    parser.add_argument("--sign-identity", default="-", help="Explicit local codesign identity; default is ad hoc")
    parser.add_argument("--notary-profile", help="Explicit notarytool keychain profile; submits only when provided")
    parser.add_argument("--skip-checks", action="store_true", help="Skip the full suite; the guest proxy smoke test still runs")
    args = parser.parse_args()
    args.source = args.source.expanduser().resolve()
    args.output = Path(os.path.abspath(args.output.expanduser()))
    args.output = args.output.parent.resolve() / args.output.name
    if args.action == "prepare":
        prepare(args.source, args.revision)
    else:
        if args.version is None or args.build is None:
            parser.error("build requires --version and --build")
        build(args)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
