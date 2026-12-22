"""Build once, extract on macOS, and assemble two package versions from a frozen offline cache."""

import hashlib
import json
from pathlib import Path
import plistlib
import shutil
import stat
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
PORT = ROOT / "ports/macos"
sys.path.insert(0, str(PORT))
from manager import component


def require(result, message):
    if not result:
        raise RuntimeError(message)


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def reject(call, errors, message):
    try:
        call()
    except errors as error:
        require(message in str(error), f"Wrong rejection: {error}")
        return
    raise RuntimeError(f"Expected rejection: {message}")


def run(smoke, executable, preview_dir):
    tag = "v1.0.0"
    build = "0.55.0"
    baseline = smoke.run("git", "-C", smoke.manager_source, "rev-parse", "HEAD").strip()
    require(not smoke.run("git", "-C", smoke.manager_source, "status", "--porcelain").strip(),
            "Component preview requires a clean pinned Manager checkout")
    actual_builder = smoke.run("git", "-C", ROOT, "rev-parse", "HEAD").strip()
    (smoke.manager / "scripts/macos-builder.sha").write_text(actual_builder + "\n", encoding="ascii", newline="\n")
    helper = smoke.manager / "scripts/prepare_component_version.py"
    fixture_helper = not helper.is_file()
    if fixture_helper:
        shutil.copyfile(smoke.tests / "fixture_prepare_version.py", helper)
    # This synthetic commit pins tiny SDK/terms fixtures. It is not the reviewed upstream Manager commit.
    smoke.patch_sdk_catalogue(executable, "legacy")
    smoke.run("git", "tag", tag, smoke.revision, cwd=smoke.manager)
    assets = smoke.work / "cache/manager" / tag
    assets.mkdir(parents=True)
    cache = assets.parents[1]
    archive = assets / component.asset_name(tag)
    smoke.run(sys.executable, "-B", PORT / "manager/build.py", "--source", smoke.manager, "--revision", smoke.revision,
              "--component-tag", tag, "--output", archive, timeout=1800)
    require(not smoke.run("git", "status", "--porcelain", cwd=smoke.manager).strip(), "Component build modified Manager source")
    extracted = smoke.work / "fresh-zip"
    component.unpack(archive, extracted)
    assembler = smoke.release_module().assembler
    builder = assembler.manager_module()
    state = builder.source_state(smoke.manager, smoke.revision)
    receipt = component.verify(extracted, tag, state, builder, expected_builder=actual_builder, probe=True)
    hashes = {name: component.sha(extracted / name) for name in sorted(component.PROGRAMS | {component.PLIST})}
    release_digest = component.sha(archive)
    sums = assets / "SHA256SUMS.txt"
    win_line = hashlib.sha256(b"unrequested Windows fixture").hexdigest() + "  ModAVDManager-1.0.0-win-x64.zip\n"
    sums.write_text(release_digest + "  " + archive.name + "\n" + win_line, encoding="ascii", newline="\n")

    smoke.runtime = smoke.work / "runtime-component"
    smoke.fetch(extracted / component.CLI, executable)
    core, core_receipt = smoke.core_fixture("component", build, executable)
    records = assembler.pins.load_pins()
    for name, row in records["components"].items():
        row.update(tag=tag, commit=smoke.revision if name == "manager" else "1" * 40)

    def inputs(version, out, rev=None, fail=None):
        records["version"] = version
        write_json(cache / "components.resolved.json", records)
        smoke.run(sys.executable, smoke.port / "package.py", "assemble", "--manager-component",
                  "--components-dir", cache, "--manager-source", smoke.manager, "--manager-revision", rev or smoke.revision,
                  "--runtime-root", smoke.runtime, "--profile", "custom", "--emulator", core,
                  "--core-receipt", core_receipt, "--version", version, "--build", build, "--output", out, reject=fail)

    results = {}
    out = None
    for version in ("0.56.0", "0.56.1"):
        out = smoke.work / ("package-" + version)
        inputs(version, out)
        smoke.run(sys.executable, smoke.port / "package.py", "verify", "--output", out)
        ident = json.loads((out / "modavd-manifest.json").read_bytes())
        require(ident["version"] == version and ident["build"] == build and ident["components"]["manager"] == {
            "repo": "ModAVD/ModAVDManager", "version": tag[1:], "tag": tag, "commit": smoke.revision,
            "asset": archive.name, "sha256": release_digest}, "Package lost its frozen independent Manager identity")
        results[version] = {name: component.sha(out / name) for name in hashes}
        require(results[version] == hashes, "Assembly regenerated or re-signed Manager bytes")
    smoke.run(out / component.CLI, "--root", out, "--json", "update", "prepare", "--package", archive,
              "--sha256", release_digest, reject="缺少 macOS 更新清单")
    rejected = smoke.work / "must-not-exist"
    inputs("0.56.1", rejected, rev="2" * 40, fail="differs from the frozen Manager release")
    sums.write_text("0" * 64 + "  " + archive.name + "\n" + win_line, encoding="ascii", newline="\n")
    inputs("0.56.1", rejected, fail="differs from SHA256SUMS.txt")
    sums.write_text(win_line, encoding="ascii", newline="\n")
    archive.rename(assets / "held-aside.zip")
    try:
        inputs("0.56.1", rejected, fail=archive.name)
    finally:
        (assets / "held-aside.zip").rename(archive)
    require(not rejected.exists(), "A rejected Manager package was published")

    # Verify a legacy result with its original B; an attempted cross-B reuse must still fail.
    legacy = smoke.build("schema3-control", "0.56.0", build)
    smoke.assemble(legacy, "0.56.0", build, core, core_receipt, smoke.work / "legacy-control")
    smoke.assemble(legacy, "0.56.1", build, core, core_receipt, rejected, reject="exact source/platform/package identity")
    reject(lambda: component.check_metadata(extracted, receipt, "v1.0.1", state, builder), ValueError, "frozen tag")
    reject(lambda: component.check_metadata(extracted, {**receipt, "schema": 5}, tag, state, builder),
           ValueError, "schema 4")
    reject(lambda: component.check_metadata(extracted, {**receipt, "guestPayloads": {}}, tag, state, builder),
           RuntimeError, "both guest proxy ABIs")
    cli = extracted / component.CLI
    mode = stat.S_IMODE(cli.stat().st_mode)
    cli.chmod(0o644)
    reject(lambda: component.check_tree(extracted), ValueError, "permissions")
    cli.chmod(mode)
    plist = extracted / component.PLIST
    original = plist.read_bytes()
    info = plistlib.loads(original)
    info["CFBundleVersion"] = "0.56.1"
    plist.write_bytes(plistlib.dumps(info))
    reject(lambda: component.check_metadata(extracted, receipt, tag, state, builder), ValueError, "plist")
    # The unmodified applications in both installed B's remain valid. This isolated copy no longer is.
    reject(lambda: component.native(extracted, tag[1:], state["protocol"], probe=False), subprocess.CalledProcessError, "codesign")
    plist.write_bytes(original)
    component.verify(extracted, tag, state, builder, probe=True)
    proof = {"kind": "synthetic Mac assembly preview; not release input", "managerBaseline": baseline,
             "fixtureRevision": smoke.revision, "fixtureVersionHelper": fixture_helper, "builder": receipt["builderCommit"],
             "archive": archive.name, "sha256": release_digest, "build": build, "tag": tag, "unchanged": results}
    if preview_dir is not None:
        preview_dir.mkdir()
        shutil.copyfile(archive, preview_dir / archive.name)
        write_json(preview_dir / "preview-proof.json", proof)
    print(json.dumps(proof, indent=2), flush=True)
