#!/usr/bin/env python3
"""Exercise Manager fetch -> SDK receipts -> package -> release -> offline update on Apple Silicon."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from functools import partial
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import importlib.util
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import xml.etree.ElementTree as ET
import zipfile
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parents[1]
PORT = ROOT / "ports/macos"
VERSIONS = (("legacy", "0.39.2", 38), ("modern", "0.42.1", "0.42.0"))


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(path, algorithm="sha256"):
    with path.open("rb") as source:
        return hashlib.file_digest(source, algorithm).hexdigest()


def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2) + "\n")


def catalogue_sources(root, components):
    """Locate only production files with the archive pins reported by macossdk."""
    files = {p: p.read_text() for p in root.glob("*.go") if not p.name.endswith("_test.go")}
    selected = {}
    for item in components:
        pin = json.dumps(item["archive"]["sha256"])
        matches = [path for path, code in files.items() if pin in code]
        require(len(matches) == 1 and files[matches[0]].count(pin) == 1,
                f"Expected one archive pin for {item['id']}")
        selected[item["id"]] = matches[0]
    return selected, {path: files[path] for path in set(selected.values())}


@contextmanager
def fixture_mirror(directory):
    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            requests.append(self.path)
            super().do_GET()

    requests = []
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(directory))) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/", requests
        finally:
            server.shutdown()
            worker.join()


class Smoke:
    def __init__(self, work, manager_source, gomodcache=None):
        self.work = work
        self.manager_source = manager_source
        self.manager = work / "manager"
        self.repo = work / "modavd"
        self.port = self.repo / "ports/macos"
        self.tests = self.repo / "tests/macos"
        self.mirror = work / "mirror"
        home, tmp = work / "home", work / "tmp"
        for path in (home, tmp, self.manager, self.mirror):
            path.mkdir()
        self.env = os.environ.copy()
        if gomodcache is not None:
            self.env["GOMODCACHE"] = str(gomodcache)
        for key in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
            self.env.pop(key, None)
            self.env.pop(key.upper(), None)
        self.env.update(HOME=str(home), TMPDIR=str(tmp), GOCACHE=str(work / "gocache"), GOPATH=str(work / "gopath"),
                        GOPROXY="off", GOSUMDB="off", GOWORK="off", GOENV="off", GOFLAGS="", GOTOOLCHAIN="local",
                        PYTHONDONTWRITEBYTECODE="1", GIT_CONFIG_NOSYSTEM="1", NO_PROXY="127.0.0.1", MODAVD_LANG="zh-CN",
                        GOOS="darwin", GOARCH="arm64", CGO_ENABLED="1")

    def run(self, *args, cwd=None, reject=None, stdin=None, umask=0o022, timeout=600):
        result = subprocess.run([str(arg) for arg in args], cwd=cwd, env=self.env, text=True, capture_output=True,
                                input=stdin, timeout=timeout, umask=umask)
        text = result.stdout + result.stderr
        if reject is None:
            require(result.returncode == 0, f"Command failed: {args!r}\n{text[-5000:]}")
        else:
            require(result.returncode != 0 and reject in text, f"Expected rejection {reject!r}: {args!r}\n{text[-5000:]}")
        return result.stdout

    def snapshot(self):
        source_root = self.run("git", "-C", self.manager_source, "rev-parse", "--show-toplevel").strip()
        require(Path(source_root).resolve() == self.manager_source, "--manager-source must be the repo root")
        listing = self.run("git", "-C", self.manager_source, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
        for name in sorted(set(listing.rstrip("\0").split("\0"))):
            source = self.manager_source / name
            if not source.exists() and not source.is_symlink():
                continue
            require(source.is_file() and not source.is_symlink(), f"Unexpected Manager source entry: {name}")
            target = self.manager / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        # Mirror the source layout so the disposable tools and fixtures resolve independently.
        shutil.copytree(PORT, self.port)
        shutil.copytree(TESTS, self.tests)
        shutil.copy2(ROOT / "LICENSE", self.repo / "LICENSE")
        # The isolated macOS packager uses precisely the same component pins as Windows.
        source = ROOT / "tools/pubrel"
        destination = self.repo / "tools/pubrel"
        (destination / "config").mkdir(parents=True)
        shutil.copy2(source / "component_pins.py", destination)
        shutil.copy2(source / "config/components.json", destination / "config")
        self.catalogue = json.loads(self.run("go", "run", "./internal/tools/macossdk", "catalogue", cwd=self.manager))
        ids = {item["id"] for item in self.catalogue["components"]}
        require(ids == {"platform-tools", "system-image"}, f"Unexpected SDK components: {ids}")
        self.pin_files, self.catalogue_source = catalogue_sources(self.manager / "internal/root",
                                                                 self.catalogue["components"])
        for component in self.catalogue["components"]:
            license = component["license"]
            require(digest(PORT / "runtime/licenses" / (license["id"] + ".txt")) == license["sha256"],
                    "The checked-in license text has drifted from the Manager catalogue")
            if component["id"] == "system-image" and "catalogueRevision" in component:
                # Let Go resolve the fixture symbol. Its file name, literal syntax
                # and the catalogue functions' layout are not part of the contract.
                with tempfile.TemporaryDirectory(dir=self.manager) as helper:
                    path = Path(helper) / "main.go"
                    path.write_text('package main\nimport ("fmt"; "modavd/internal/testutil")\n'
                                    'func main() { fmt.Printf("%x", testutil.Play37Properties) }\n')
                    self.image_metadata = bytes.fromhex(self.run("go", "run", path, cwd=self.manager))
                require(hashlib.sha256(self.image_metadata).hexdigest() == component["keyHashes"]["source.properties"],
                        "Changed image metadata fixture")

    def sign(self, path, deep=False):
        # Sign inside out and reserve --deep for verification of the finished bundle.
        self.run("/usr/bin/codesign", "--force", "--digest-algorithm=sha256", "--sign", "-", path)
        flags = ("--deep",) if deep else ()
        self.run("/usr/bin/codesign", "--verify", *flags, "--strict", path)

    def sign_core(self, core):
        # A flat core bundle treats its top-level metadata as code.
        for name in ("NOTICE.txt", "NOTICE.csv", "source.properties"):
            self.sign(core / name)
        self.sign(core, deep=True)

    def fixture_executable(self):
        source = self.work / "fixture.c"
        source.write_text('#include <stdio.h>\nint main(void) { puts("SDK smoke fixture free-page-reporting"); return 0; }\n')
        executable = self.work / "fixture-arm64"
        self.run("/usr/bin/clang", "-arch", "arm64", "-o", executable, source)
        self.sign(executable)
        return executable

    def patch_sdk_catalogue(self, executable, slug):
        sources = self.catalogue_source.copy()
        license_documents = {}
        for item in self.catalogue["components"]:
            archive_path = self.mirror / item["archivePath"]
            archive_path.parent.mkdir(parents=True, exist_ok=True)
            files = {name: f"synthetic {slug} file {name}\n".encode() for name in item["requiredFiles"]}
            for name in item.get("executableFiles", []):
                files[name] = executable.read_bytes()
            if item["id"] == "system-image" and "catalogueRevision" in item:
                files["source.properties"] = self.image_metadata
            else:
                props = {"Pkg.Revision": item["revision"], **item.get("requiredProperties", {})}
                files["source.properties"] = "".join(f"{key}={value}\n" for key, value in props.items()).encode()
            with zipfile.ZipFile(archive_path, "w") as archive:
                for name, data in files.items():
                    entry = zipfile.ZipInfo(item["archiveRoot"] + "/" + name)
                    entry.create_system = 3
                    mode = 0o755 if name in item.get("executableFiles", []) else 0o644
                    entry.external_attr = (stat.S_IFREG | mode) << 16
                    archive.writestr(entry, data)

            license = item["license"]
            terms = f"Synthetic smoke-test terms for {item['id']}; this is not a Google SDK license.\n"
            document = license_documents.setdefault(license["manifest"], ET.Element("repository"))
            ET.SubElement(document, "license", id=license["id"]).text = terms
            (self.port / "runtime/licenses" / (license["id"] + ".txt")).write_text(terms)
            pins = item["archive"]
            replacements = {pins["sha1"]: digest(archive_path, "sha1"), pins["sha256"]: digest(archive_path),
                            license["sha256"]: hashlib.sha256(terms.encode()).hexdigest()}
            replacements.update({value: hashlib.sha256(files[name]).hexdigest() for name, value in item.get("keyHashes", {}).items()})
            source = self.pin_files[item["id"]]
            code = sources[source]
            for old, new in replacements.items():
                literal = json.dumps(old)
                require(code.count(literal) == 1, f"Could not locate catalogue fixture pin for {item['id']}")
                code = code.replace(literal, json.dumps(new))
            code, count = re.subn(rf"(\bSize\s*:\s*){pins['size']}\b", rf"\g<1>{archive_path.stat().st_size}", code)
            require(count == 1, f"Could not locate archive size for {item['id']}")
            sources[source] = code
        for name, document in license_documents.items():
            path = self.mirror / name
            path.parent.mkdir(parents=True, exist_ok=True)
            ET.ElementTree(document).write(path, encoding="utf-8")
        for path, data in sources.items():
            path.write_text(data)
        if slug == "legacy":
            self.run("git", "init", "--quiet", "--template=", cwd=self.manager)
        self.run("git", "add", ".", cwd=self.manager)
        self.run("git", "-c", "user.name=Local smoke fixture", "-c", "user.email=fixture@example.invalid", "commit",
                 "--quiet", "-m", "Synthetic SDK smoke-test snapshot", cwd=self.manager)
        self.revision = self.run("git", "rev-parse", "HEAD", cwd=self.manager).strip()

    def build(self, slug, version, build_id):
        output = self.work / f"manager-{slug}"
        self.run(sys.executable, self.port / "manager/build.py", "--source", self.manager,
                 "--revision", self.revision, "--version", version, "--build", build_id, "--output", output, "--skip-checks")
        receipt = json.loads((output / ".modavd-manager-build.json").read_text())
        require(receipt["checks"] == "proxy-daemon-only" and set(receipt["guestPayloads"]) == {"arm64-v8a", "x86_64"},
                "Both guest payloads must pass the Manager build smoke test")
        return output

    def fetch(self, cli, executable):
        emulator = self.runtime / "sdk/emulator/emulator"
        emulator.parent.mkdir(parents=True)
        shutil.copy2(executable, emulator)
        with fixture_mirror(self.mirror) as (mirror, requests):
            command = (cli, "--root", self.runtime, "components", "fetch", "--mirror-url", mirror)
            self.run(*command, stdin="n\n", reject="没有同意许可协议")
            require(not any(name.endswith(".zip") for name in requests), "Declining license downloaded component bytes")
            self.run(*command, "--accept-license")
            receipts = [self.runtime / "sdk" / item["destination"] / self.catalogue["receiptFile"]
                        for item in self.catalogue["components"]]
            before = [path.read_bytes() for path in receipts]
            self.run(*command, "--accept-license")
            require([path.read_bytes() for path in receipts] == before, "Skipping complete components changed the receipt")
        print(f"{self.runtime.name}: Manager fetch produced both SDK receipts; refusal and retry passed.", flush=True)

    def core_fixture(self, slug, build_id, executable, *, missing_hvf=None):
        core = self.work / f"core-{slug}"
        entitlement = self.work / "fixture-hvf.plist"
        entitlement.write_bytes(plistlib.dumps({"com.apple.security.hypervisor": True}))
        for name in ("emulator", "qemu-img", "qemu/darwin-aarch64/qemu-system-aarch64",
                     "qemu/darwin-aarch64/qemu-system-aarch64-headless"):
            target = core / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if slug == "modern" and name.endswith("-headless"):
                self.run("/usr/bin/clang", "-arch", "arm64", "-arch", "arm64e",
                         "-o", target, self.work / "fixture.c")
            else:
                shutil.copy2(executable, target)
            if name.startswith("qemu/") and missing_hvf != (name, "arm64"):
                self.run("/usr/bin/codesign", "--force", "--sign", "-", "--entitlements", entitlement, target)
            if missing_hvf == (name, "arm64e"):
                # Keep the entitled arm64 slice and add a separately signed slice without HVF.
                extra = self.work / "fixture-arm64e"
                self.run("/usr/bin/clang", "-arch", "arm64e", "-o", extra, self.work / "fixture.c")
                self.sign(extra)
                self.run("/usr/bin/lipo", "-create", target, extra, "-output", target)
        build = f"mas-{build_id}" if isinstance(build_id, int) else build_id
        (core / "source.properties").write_text(f"Pkg.BuildId={build}\nPkg.Revision=37.2.13\n")
        for name in ("NOTICE.txt", "NOTICE.csv"):
            (core / name).write_text("Synthetic signed core fixture.\n")
        resources = core / "Resources"
        resources.mkdir()
        # Minimal Java class resource with the same first four bytes as fat Mach-O.
        (resources / "X.class").write_bytes(bytes.fromhex(
            "cafebabe000000340005010001580700010100106a6176612f6c616e672f4f626a656374"
            "0700030021000200040000000000000000"))
        (resources / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "local.modavd.sdk-smoke",
            "CFBundleExecutable": "emulator", "CFBundlePackageType": "BNDL"}))
        link = resources / "linked-class"
        link.symlink_to("X.class")
        self.sign_core(core)
        receipt = core.with_suffix(".json")
        if slug in ("quick", "modern", "component"):
            self.core_receipt(core, build_id, receipt)
            return core, receipt
        files = {path.relative_to(core).as_posix(): digest(path)
                 for path in core.rglob("*") if path.is_file() and not path.is_symlink()}
        files[link.relative_to(core).as_posix()] = {
            "type": "symlink", "target": "X.class", "sha256": hashlib.sha256(b"X.class").hexdigest(),
        }
        write_json(receipt, {"source": {"fixture": "synthetic C executable"}, "files": files})
        if missing_hvf is None:
            self.release_module().assembler.verify_hypervisor(core)
        return core, receipt

    def core_receipt(self, core, build, receipt):
        # The revision is synthetic. No developer checkout or real build metadata is read.
        manifest, record = self.work / "fixture-manifest.xml", self.work / "fixture-build.txt"
        revision = digest(self.work / "fixture.c", "sha1")
        project = f'<project name="synthetic" path="external/qemu" revision="{revision}"/>'
        manifest.write_text(f'<manifest>{project}<project name="local/build-only" revision="{revision}"/></manifest>')
        record.write_text(f"Synthetic build in {self.work}")
        cmd = (sys.executable, self.port / "core.py", "--emulator", core, "--build", build,
               "--source-manifest", manifest, "--build-record", record)
        self.run(*cmd, "--output", receipt)
        self.run(*cmd, "--verify", receipt)
        self.run(*cmd, "--output", receipt, reject="Refusing to overwrite")
        self.run(*cmd, "--output", core / "invalid.json", reject="outside the core")
        self.run(*cmd[:-1], core / "source.properties", "--verify", receipt, reject="build records outside the core")
        raw = receipt.read_text()
        data = json.loads(raw)
        require(str(self.work) not in raw and data["source"]["projects"] == {"external/qemu": revision}
                and data["source"]["manifestSha256"] == digest(manifest)
                and data["source"]["buildRecordSha256"] == digest(record)
                and data["files"]["Resources/linked-class"]["type"] == "symlink"
                and data["files"]["emulator"]["mode"] & 0o100, "Incomplete core receipt")
        record.write_text("changed")
        self.run(*cmd, "--verify", receipt, reject="differs from the signed files or build inputs")
        manifest.write_text('<manifest><project name="synthetic" path="external/qemu" revision="main"/></manifest>')
        self.run(*cmd, "--verify", receipt, reject="pinned revision")
        manifest.write_text(f'<manifest>{project}<extend-project name="synthetic" revision="main"/></manifest>')
        self.run(*cmd, "--verify", receipt, reject="flattened repo manifest")
        print("Core receipt generation, verification, privacy and source drift checks passed.", flush=True)

    def assemble(self, manager, version, build_id, core, receipt, output, reject=None):
        self.run(sys.executable, self.port / "package.py", "assemble", "--runtime-root", self.runtime,
                 "--manager", manager, "--manager-source", self.manager, "--manager-revision", self.revision,
                 "--profile", "custom", "--emulator", core, "--core-receipt", receipt, "--version", version,
                 "--build", build_id, "--output", output, reject=reject)

    def reject_mutations(self, manager, version, build_id, core, receipt):
        sdk = self.runtime / "sdk"
        item = next(c for c in self.catalogue["components"] if c["id"] == "system-image")
        component = sdk / item["destination"]
        receipt_file = component / self.catalogue["receiptFile"]
        tools = next(c for c in self.catalogue["components"] if c["id"] == "platform-tools")
        tools_receipt = sdk / tools["destination"] / self.catalogue["receiptFile"]
        bad_receipt = json.loads(tools_receipt.read_text())
        bad_receipt["archive"]["sha256"] = "0" * 64
        no_consent = json.loads(receipt_file.read_text())
        no_consent["license"]["acceptedAt"] = "0001-01-01T00:00:00Z"
        terms = self.port / "runtime/licenses" / (item["license"]["id"] + ".txt")
        rejected_cases = (
            (component / "system.img", b"modified system image", "installed file inventory differs"),
            (tools_receipt, json.dumps(bad_receipt).encode(), "receipt does not match"),
            (receipt_file, json.dumps(no_consent).encode(), "receipt does not match"),
            (receipt_file, None, "read installer receipt"),
            (terms, b"changed synthetic terms\n", "bundled license text does not match"),
        )
        output = self.work / "rejected-package"
        for path, replacement, error in rejected_cases:
            original = path.read_bytes()
            try:
                if replacement is None:
                    path.unlink()
                else:
                    path.write_bytes(replacement)
                self.assemble(manager, version, build_id, core, receipt, output, reject=error)
                require(not output.exists(), "A rejected SDK was published")
            finally:
                path.write_bytes(original)
        print("Assembler rejected file tampering, wrong archive hash, missing consent, missing receipt and changed terms.", flush=True)

    def release(self, package, version, build_id):
        self.run(sys.executable, self.port / "package.py", "verify", "--output", package)
        inventory = package / "PACKAGE-MANIFEST.json"
        original = inventory.read_bytes()
        mismatch = json.loads(original)
        mismatch["core"]["receipt"]["source"] = {"changed": True}
        try:
            write_json(inventory, mismatch)
            self.run(sys.executable, self.port / "package.py", "verify", "--output", package,
                     reject="Core provenance differs")
        finally:
            inventory.write_bytes(original)
        archive = self.work / "assets" / f"ModAVD-{version}-macos-arm64.zip"
        self.run(sys.executable, self.port / "release.py", "--source", package, "--output", archive)
        catalogue = json.loads((package / "provenance/runtime/sdk-catalogue.json").read_text())
        manifest = json.loads((package / "PACKAGE-MANIFEST.json").read_text())
        for item in catalogue["components"]:
            relative = Path("sdk") / item["destination"] / catalogue["receiptFile"]
            require((package / relative).read_bytes() == (self.runtime / relative).read_bytes(), "SDK receipt was lost during assembly")
            require(relative.as_posix() not in manifest["files"], "Package inventory includes a local consent timestamp")
            require(manifest["sdkComponents"][item["id"]]["archiveSha256"] == item["archive"]["sha256"], "Package SDK summary differs from the catalogue")
        with zipfile.ZipFile(archive) as source:
            identity = json.loads(source.read("modavd-update-manifest.json"))
            require(type(identity["build"]) is type(build_id) and identity["build"] == build_id, "Release changed the build identifier")
            independent = ("sdk/platform-tools/", "sdk/system-images/")
            require(not any(path.startswith(independent) or path.endswith("-license.json") for path in source.namelist()),
                    "Update ZIP includes runtime SDK files or local license receipts")
            require(not any(path.startswith(independent) for path in manifest["files"]),
                    "Update inventory includes independently managed SDK files")
        if type(build_id) is int:
            self.check_release_guards(package)
        print(f"Build {build_id!r}: assembled, verified and released.", flush=True)
        return archive

    def release_module(self):
        spec = importlib.util.spec_from_file_location("modavd_release_smoke", self.port / "release.py")
        release = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(release)
        return release

    def reject_missing_hvf(self, manager, version, build_id, package, executable):
        assembler = self.release_module().assembler
        for guest, arch in ((assembler.QEMU[0], "arm64"), (assembler.QEMU[1], "arm64"),
                            (assembler.QEMU[1], "arm64e")):
            slug = f"missing-hvf-{Path(guest).name}-{arch}"
            core, receipt = self.core_fixture(slug, build_id, executable, missing_hvf=(guest, arch))
            error = f"Missing {arch.upper()} com.apple.security.hypervisor entitlement on {guest}\n"
            output = self.work / "rejected-core"
            self.assemble(manager, version, build_id, core, receipt, output, reject=error)

            # Keep the receipt and inventory valid so a stale digest cannot mask the entitlement failure.
            bad = self.work / slug
            shutil.copytree(package, bad, symlinks=True, ignore=shutil.ignore_patterns("emulator"))
            core.rename(bad / "sdk/emulator")
            manifest = json.loads((bad / assembler.MANIFEST).read_text())
            manifest["core"]["receipt"] = json.loads(receipt.read_bytes())
            write_json(bad / "provenance/core.json", manifest["core"])
            manifest["files"] = assembler.inventory(bad)
            write_json(bad / assembler.MANIFEST, manifest)

            self.run(sys.executable, self.port / "package.py", "verify", "--output", bad, reject=error)
            archive = self.work / "rejected" / f"ModAVD-{version}-macos-arm64.zip"
            self.run(sys.executable, self.port / "release.py", "--source", bad, "--output", archive, reject=error)
            require(not output.exists() and not archive.exists(), "An invalid core was published")
            print(f"Assembly, verification and release rejected missing hypervisor permission on {guest} ({arch}).", flush=True)

    def check_release_guards(self, package):
        release = self.release_module()
        signature = ("Authority=Developer ID Application: Fixture (ABCDE12345)\n"
                     "TeamIdentifier=ABCDE12345\nTimestamp=Dec 9, 2026 at 1:00:00 PM\n"
                     "CodeDirectory v=20500 size=100 flags=0x10000(runtime)\n")
        fixture = self.work / "runtime" / "fixture"
        with patch.object(release.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", signature)):
            require(release.distribution_team(fixture) == "ABCDE12345", "Valid distribution metadata was rejected")
        for details in (signature.replace("flags=0x10000(runtime)", "flags=0x0(none)") + f"Executable={fixture}\n",
                        signature.replace("Timestamp=", "Signed Time="),
                        signature.replace("Authority=", "Executable=/contains/Authority="),
                        signature.replace("TeamIdentifier=ABCDE12345", "TeamIdentifier=not set")):
            with patch.object(release.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", details)):
                try:
                    release.distribution_team(fixture)
                except RuntimeError:
                    continue
                raise RuntimeError("Invalid distribution signing metadata passed")

        for directory in (package / "sdk/emulator", package / "sdk/emulator/Resources"):
            xattrs = release.assembler.signature_xattrs
            with patch.object(release.assembler, "signature_xattrs",
                              side_effect=lambda path: {"com.apple.cs.CodeSignature": "Zn"} if path == directory else xattrs(path)):
                try:
                    release.collect(package)
                except RuntimeError as error:
                    require("目录级签名" in str(error), "Unexpected directory-signature failure")
                else:
                    raise RuntimeError("ZIP silently dropped a directory code signature")

        macho32 = self.work / "unsupported-macho"
        macho32.write_bytes(bytes.fromhex("cefaedfe") + b"\x00" * 28)
        try:
            release.assembler.macho(macho32)
        except RuntimeError as error:
            require("32-bit Mach-O" in str(error), "Unexpected unsupported architecture failure")
        else:
            raise RuntimeError("Mach-O scanner ignored a 32-bit Mach-O")
        print("Release guards rejected malformed signing metadata, directory signatures and 32-bit Mach-O.", flush=True)

    def update(self, installed, archive):
        user_file = installed / "avd/smoke-user-data"
        user_file.parent.mkdir()
        user_file.write_bytes(b"synthetic instance data")
        local_component = installed / "components/local-only-fixture"
        local_component.write_bytes(b"local component data")
        sdk_files = [path for item in self.catalogue["components"]
                     for path in (installed / "sdk" / item["destination"]).rglob("*") if path.is_file()]
        before = {path: digest(path) for path in sdk_files}
        command = (installed / "tools/modavd", "--root", installed, "--json", "update")
        link = installed / "sdk/emulator/Resources/linked-class"
        require(stat.S_IMODE(link.lstat().st_mode) == 0o755, "Producer link must use umask 022")
        self.run(*command, "prepare", "--package", archive, "--sha256", digest(archive), umask=0o077)
        result = json.loads(self.run(*command, "install", umask=0o077))
        require(stat.S_IMODE(link.lstat().st_mode) == 0o700 and os.readlink(link) == "X.class",
                "Updated link must keep its target and reflect installer umask 077")
        require(result["ok"] and result["data"]["updated"] and result["data"]["current_build"] == "0.42.0", "Native update did not install the target build")
        self.run(*command, "recover")
        installed_version = json.loads((installed / "modavd-manifest.json").read_text())["version"]
        require(installed_version == "0.42.1", "Native update did not install the independently versioned package")
        self.run(sys.executable, self.port / "package.py", "verify", "--output", installed)
        require({path: digest(path) for path in before} == before and user_file.read_bytes() == b"synthetic instance data",
                "Update changed the installed SDK receipts or instance data")
        require(local_component.read_bytes() == b"local component data", "Update changed a local-only component")
        print("Offline update verified across umasks and preserved SDK files, receipts, components and AVD data.", flush=True)

    def quick(self, executable):
        """Exercise real tools in a disposable checkout, without creating a package."""
        self.patch_sdk_catalogue(executable, "legacy")
        assembler = self.release_module().assembler
        core, receipt = self.core_fixture("quick", 38, executable)
        assembler.verify_receipt(core, json.loads(receipt.read_bytes())["files"])
        for path in assembler.entries(core):
            assembler.signature_xattrs(path)
        print("Synthetic core signatures, attributes and file receipt passed.", flush=True)
        assembler.manager_module().build_guest_payloads(self.manager, self.env)
        self.run("go", "test", "-count=1", "-run", "^TestProxyDaemon$", "./internal/guest", cwd=self.manager)
        cli = self.work / "tools" / "modavd"
        cli.parent.mkdir()
        self.run("go", "build", "-trimpath", "-buildvcs=false", "-o", cli, ".", cwd=self.manager)
        self.sign(cli)
        assembler.arm64_executable(cli)
        self.runtime = self.work / "runtime-quick"
        self.fetch(cli, executable)
        print("Signed ARM64 Manager CLI, both guest proxies and SDK receipts passed.", flush=True)

    def execute(self, quick=False, component=False, preview_dir=None):
        self.snapshot()
        executable = self.fixture_executable()
        if component:
            # Python -I omits the script directory from the import path.
            sys.path.insert(0, str(TESTS))
            import component_smoke
            return component_smoke.run(self, executable, preview_dir)
        if quick:
            return self.quick(executable)
        for slug, version, build_id in VERSIONS:
            self.patch_sdk_catalogue(executable, slug)
            self.runtime = self.work / f"runtime-{slug}"
            manager = self.build(slug, version, build_id)
            core, receipt = self.core_fixture(slug, build_id, executable)
            self.fetch(manager / "tools/modavd", executable)
            if slug == "legacy":
                self.reject_mutations(manager, version, build_id, core, receipt)
            if slug == "modern":
                bad = self.work / "mismatched-receipt.json"
                invalid = self.work / "mismatched-receipt-package"
                data = json.loads(receipt.read_bytes())
                write_json(bad, dict(data, buildId="mas-38"))
                self.assemble(manager, version, build_id, core, bad, invalid, reject="Core receipt source or build identity")
                del data["files"]["Resources/linked-class"]
                write_json(bad, data)
                self.assemble(manager, version, build_id, core, bad, invalid, reject="differs from the signed file map")
                require(not invalid.exists(), "A mismatched core receipt was published")
            output = self.work / f"package-{slug}"
            self.assemble(manager, version, build_id, core, receipt, output)
            if slug == "legacy":
                self.reject_missing_hvf(manager, version, build_id, output, executable)
            if slug == "modern":
                (output / "components/unpackaged-fixture").write_bytes(b"unpackaged component")
            archive = self.release(output, version, build_id)
            with zipfile.ZipFile(archive) as transport:
                require("components/unpackaged-fixture" not in transport.namelist(), "Update included an unowned component")
        for component in self.catalogue["components"]:
            path = Path("sdk") / component["destination"] / self.catalogue["receiptFile"]
            installer = json.loads((self.work / "package-legacy" / path).read_text())
            publisher = json.loads((self.work / "package-modern" / path).read_text())
            require(installer["files"] != publisher["files"], "Update fixtures must have different SDK files")
        self.update(self.work / "package-legacy", archive)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='Run from the Core repository root with a verified Go module cache.\n'
               '  python3 -B -I tests/macos/smoke.py --component \\\n'
               '    --manager-source "$MANAGER_SOURCE" --gomodcache "$GOMODCACHE"')
    parser.add_argument("--manager-source", type=Path, required=True, help="Local ModAVDManager checkout, including working edits")
    parser.add_argument("--work-parent", type=Path, help="Optional parent for the disposable smoke-test directory")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--quick", action="store_true", help="Test CLI, proxies and SDK fetch without packaging")
    mode.add_argument("--component", action="store_true", help="Build and assemble one frozen independent Manager into two full package fixtures")
    parser.add_argument("--preview-dir", type=Path, help="New directory for the component preview ZIP and verification evidence")

    parser.add_argument("--gomodcache", type=Path, help="Pre-populated Go module cache for the offline build")
    args = parser.parse_args()
    if args.preview_dir is not None and not args.component:
        parser.error("--preview-dir requires --component")
    if sys.version_info < (3, 11):
        parser.error("This smoke test requires Python 3.11 or later")
    if args.gomodcache is not None:
        if not args.gomodcache.is_dir():
            parser.error("--gomodcache must be an existing directory")
        args.gomodcache = args.gomodcache.resolve()
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.error("This smoke test requires Apple Silicon macOS")
    with tempfile.TemporaryDirectory(prefix="modavd-sdk-smoke-", dir=args.work_parent) as work:
        Smoke(Path(work).resolve(), args.manager_source.resolve(strict=True), args.gomodcache).execute(
            quick=args.quick, component=args.component, preview_dir=args.preview_dir)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
