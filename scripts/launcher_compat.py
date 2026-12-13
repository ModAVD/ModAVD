"""Verify that the packaged Manager recognizes the exact launcher shipped alongside it."""

import json
import re


def check_launcher_constants(root_go, revision, *, package, filename, version, version_code, size):
    expected = {"LauncherPackage": package, "LauncherAPKName": filename,
                "LauncherVersion": version, "LauncherVersionCode": version_code, "LauncherAPKSize": size}
    for key, value in expected.items():
        literal = re.escape(json.dumps(value))
        if not re.search(rf"(?m)^[ \t]*(?:const[ \t]+)?{key}[ \t]*=[ \t]*{literal}[ \t]*(?://.*)?$", root_go):
            raise ValueError(f"ModAVDManager {revision[:12]}: {key} must match {value!r} for ModAVDLauncher")
