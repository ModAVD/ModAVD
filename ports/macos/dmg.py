#!/usr/bin/env python3
"""Package a Developer ID build of ModAVD-Mac-UI. Never upload a GitHub release."""

import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import package
import privacy
import release
from manager import build

APP_ID = "org.modavd.manager.mac"
CONTROL = package.ROOT / "tests/contracts/window/v1/control.json"
NOTICES = ("LICENSE", "NOTICE", "Manager-LICENSE.txt", "Manager-NOTICE.txt",
           "Rust-Dependencies.txt", "Go-Dependencies.txt")


def run(*args):
    subprocess.run(args, check=True, capture_output=True, timeout=300)


def verify_role(path, role, team):
    # Same certificate requirements as the NextDisplay and Manager handshake.
    requirement = ('anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists'
                   ' and certificate leaf[field.1.2.840.113635.100.6.1.13] exists'
                   f' and certificate leaf[subject.OU] = "{team}" and identifier "{role}"')
    run("/usr/bin/codesign", "--verify", "--strict", "-R=" + requirement, path)


def bundle_info(bundle, identifier, executable):
    info = plistlib.loads((bundle / "Contents/Info.plist").read_bytes())
    if (not isinstance(info, dict) or info.get("CFBundleIdentifier") != identifier
            or info.get("CFBundleExecutable") != executable or info.get("CFBundlePackageType") != "APPL"
            or info.get("LSMinimumSystemVersion") != "13.0"):
        raise RuntimeError("Expected the Mac-UI distribution bundle for " + identifier)
    return info


def check_app(app, team):
    files = []
    for entry in package.entries(app):
        if entry.is_symlink() or entry.name == ".next-session":
            raise RuntimeError("Unexpected link or development binding in ModAVD.app")
        if entry.is_file():
            files.append((entry, entry.relative_to(app.parent).as_posix()))
    contents = app / "Contents"
    macos = contents / "MacOS"
    resources = contents / "Resources"
    display = macos / "NextDisplay.app"
    control = json.loads(CONTROL.read_text(encoding="utf-8"))
    info = bundle_info(app, APP_ID, "modavd-macos")
    display_info = bundle_info(display, control["display_identifier"], "NextDisplay")
    if (info.get("ModAVDLocalBuild") is not False or (resources / "Tools").exists()
            or "ModAVDLocalBuildNumber" in display_info):
        raise RuntimeError("Expected a distribution build of ModAVD-Mac-UI")
    # Mac-UI records its bundled Manager version independently of the release tag.
    version = build.version_string(info.get("CFBundleShortVersionString"), "Manager version")
    if info.get("CFBundleVersion") != version:
        raise RuntimeError("Inconsistent Manager version")
    for name in NOTICES:
        if not (resources / name).is_file() or not (resources / name).stat().st_size:
            raise RuntimeError("Missing bundled notice: " + name)
    if not any((display / "Contents/Resources/Legal").glob("*.txt")):
        raise RuntimeError("Missing NextDisplay notices")
    for binary, signed, role in (
        (macos / "modavd-macos", app, APP_ID),
        (macos / "modavd", macos / "modavd", control["cli_identifier"]),
        (display / "Contents/MacOS/NextDisplay", display, control["display_identifier"]),
    ):
        package.arm64_executable(binary)
        verify_role(signed, role, team)
        if release.distribution_team(signed) != team:
            raise RuntimeError("The app, CLI and NextDisplay must share the DMG signing team")
    # Scan the signed bytes that will go into the image. Never log matched strings.
    report = privacy.scan_files(files, package.ROOT / "scripts/privacy-allowlist.json")
    if report["failures"]:
        raise RuntimeError(f"Staged app failed the privacy scan ({len(report['failures'])} matches)")
    return version, report["files_scanned"]


def create(app, version, output, identity, notary_profile=None):
    signer = re.fullmatch(r"Developer ID Application: .+ \(([A-Z0-9]{10})\)", identity)
    if not signer:
        raise RuntimeError("Supply a full Developer ID Application identity including its Team ID")
    if notary_profile is not None and not notary_profile.strip():
        raise RuntimeError("An explicit notary profile cannot be blank")
    if notary_profile and not privacy.PRIVATE_RULES_LOADED:
        raise RuntimeError(f"Set {privacy.PRIVATE_RULES_ENV} to the private scan rules before notarization")
    app = Path(app).expanduser()
    if app.name != "ModAVD.app" or app.is_symlink() or not app.is_dir():
        raise RuntimeError("Pass the ModAVD.app directory produced by ModAVD-Mac-UI")
    app = app.resolve(strict=True)
    if os.path.lexists(app.parent / ".next-session"):
        raise RuntimeError("Use a release build directory without a development binding")
    output = Path(output).expanduser().absolute()
    suffix = "" if notary_profile else "-preview"
    expected = f"ModAVD-{version}-macos-arm64{suffix}.dmg"
    if build.version_string(version, "--version") != version or output.name != expected:
        raise RuntimeError("Expected X.Y.Z and output filename " + expected)
    if os.path.lexists(output) or output.resolve().is_relative_to(app):
        raise RuntimeError("Choose an unused output path outside the app")

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".modavd-dmg-") as work:
        stage = Path(work) / "volume"
        stage.mkdir()
        # Verify the private copy that hdiutil will actually read. Never sign over the app.
        run("/usr/bin/ditto", app, stage / app.name)
        manager_version, scanned = check_app(stage / app.name, signer[1])
        (stage / "Applications").symlink_to("/Applications")
        image = Path(work) / expected
        run("/usr/bin/hdiutil", "create", "-volname", "ModAVD", "-format", "UDZO", "-srcfolder", stage, image)
        run("/usr/bin/codesign", "--sign", identity, "--identifier", APP_ID + ".dmg",
            "--timestamp" if notary_profile else "--timestamp=none", image)
        verify_role(image, APP_ID + ".dmg", signer[1])
        submission = None
        if notary_profile:
            # The shared helper logs its command, including the keychain profile.
            with contextlib.redirect_stdout(io.StringIO()):
                submission = build.submit_notary(image, notary_profile)
            run("/usr/bin/xcrun", "stapler", "staple", image)
            run("/usr/bin/xcrun", "stapler", "validate", image)
            run("/usr/sbin/spctl", "--assess", "--type", "open", "--context", "context:primary-signature", image)
        run("/usr/bin/hdiutil", "verify", image)
        result = {"output": str(output), "version": version, "managerVersion": manager_version,
                  "platform": package.PLATFORM, "sha256": package.digest(image), "bytes": image.stat().st_size,
                  "privacy": {"filesScanned": scanned, "privateRules": privacy.PRIVATE_RULES_LOADED},
                  "profile": "distribution" if notary_profile else "local-preview",
                  "notarySubmission": submission, "published": False}
        os.link(image, output)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", required=True, type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--identity", required=True, help="Full Developer ID Application identity")
    parser.add_argument("--notary-profile", help="Submit the signed DMG to Apple with this keychain profile "
                                                 "(requires MODAVD_PRIVATE_RULES). Omit for a local -preview.dmg only.")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.exit(1, "DMG creation requires macOS.\n")
    try:
        print(json.dumps(create(**vars(args)), ensure_ascii=False, indent=2))
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"DMG creation failed at {Path(error.cmd[0]).name}.\n")
    except (OSError, ValueError, RuntimeError, plistlib.InvalidFileException) as error:
        parser.exit(1, f"DMG creation failed: {error}\n")


if __name__ == "__main__":
    main()
