"""Pin-based packaging fixtures: no network or installed SDK needed."""
import contextlib
import csv
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import component_pins as pins
import pin_follow
import release_ci as ci
import release_tools as release


def fixture_git(path, *args):
    return subprocess.check_output(["git", "-C", str(path), *args], encoding="utf-8").strip()


def save_file(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def commit(path, message):
    fixture_git(path, "add", "-A")
    fixture_git(path, "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", message)
    return fixture_git(path, "rev-parse", "HEAD")


def init(path):
    path.mkdir(parents=True)
    fixture_git(path, "init", "-q")


class Pins(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = pins.load_pins()
        self.data["components"]["installerx"]["tag"] = "26.09"

    def test_manager_version_guard_runs_before_attachment_lookup(self):
        args = SimpleNamespace(build="0.53.0", version="0.54.1")
        with mock.patch.object(pins, "load_pins", return_value=self.data), mock.patch.object(release, "public_sources") as tagged:
            with self.assertRaisesRegex(ValueError, "release-component.ps1 -Repo ModAVDManager -Version 0.54.1"):
                release.checked_sources(args)
            tagged.assert_not_called()
            self.data["components"]["manager"]["tag"] = "v0.54.1"
            release.checked_sources(args)
            tagged.assert_called_once_with(args)

    def test_strict_pin_table_and_pending_installer(self):
        self.assertIn("launcher", pins.package_pins(self.data))
        for field in ("https://wrong.example/foo", "ModAVD/Other"):
            self.data["components"]["manager"]["repo"] = field
            with self.assertRaisesRegex(ValueError, "repository"):
                pins.parse_pins(self.data)
        self.data["components"]["manager"]["repo"] = "ModAVD/ModAVDManager"
        self.data["components"]["manager"]["tag"] = "../../main"
        with self.assertRaisesRegex(ValueError, "unsupported release tag"):
            pins.parse_pins(self.data)
        pending = pins.load_pins()
        pending["components"]["installerx"]["tag"] = None
        with self.assertRaisesRegex(ValueError, "Unresolved.*installerx"):
            pins.package_pins(pending)
        path = save_file(self.root, "dupe.json", b'{"schema":1,"schema":1}')
        with self.assertRaisesRegex(ValueError, "duplicate"):
            pins.load_pins(path)

    def test_offline_attachment_presence_and_non_empty(self):
        pin = self.data["components"]["extras"]
        folder = self.root / "extras" / pin["tag"]
        with mock.patch.object(pins, "run", side_effect=AssertionError("network not allowed")):
            with self.assertRaisesRegex(FileNotFoundError, "offline attachments"):
                pins.ensure_assets(self.root, "extras", pin, offline=True)
            a = save_file(folder, "modavd_extras.dll", b"extras")
            save_file(folder, "external_renderer_ipc.dll", b"")
            with self.assertRaisesRegex(FileNotFoundError, "external_renderer"):
                pins.ensure_assets(self.root, "extras", pin, offline=True)
            b = save_file(folder, "external_renderer_ipc.dll", b"shim")
            self.assertEqual(pins.ensure_assets(self.root, "extras", pin, offline=True), {a.name: a, b.name: b})
            self.assertEqual(pins.ensure_assets(self.root, "extras", pin), {a.name: a, b.name: b})

    def test_fetch_next_runtime_can_be_reused_offline(self):
        cache = self.root / "cache"
        upstream = {"repo": "tiann/KernelSU", "name": "ksud", "tag": "v3.3.2", "asset": "ksud-x86_64-linux-android"}
        custom = {"repo": release.KERNELSU_REPO, "name": "kernelsu.ko", "tag": "v1.0.0", "asset": "a17_kernelsu.ko"}
        paths = []
        for record, folder, data in ((upstream, "upstream-v3.3.2", b"daemon"), (custom, "v1.0.0", b"module")):
            record.update(size=len(data), sha256=hashlib.sha256(data).hexdigest())
            paths.append(save_file(cache / "kernelsu" / folder, record["asset"], data))
        profile = {"files": {"ksud": upstream, "kernelsu.ko": custom}}
        with (mock.patch.object(pins, "run", side_effect=AssertionError("not allowed in offline cache")),
              mock.patch.object(release, "component_inputs", return_value=({}, {}, {"manager": ("manager", "a" * 40)})),
              mock.patch.object(release, "next_ksu_profile", return_value=profile) as selected,
              mock.patch.object(release, "ksu_input", wraps=release.ksu_input) as fetched):
            release.fetch_components(SimpleNamespace(component_cache=cache, next_engine="next.zip"))
            selected.assert_called_once_with("manager", "a" * 40)
            self.assertEqual([call.args[1] for call in fetched.call_args_list], [upstream, custom])
            args = SimpleNamespace(components_dir=cache)
            self.assertEqual(release.ksu_input(args, upstream), paths[0])
            self.assertEqual(release.ksu_input(args, custom), paths[1])
            paths[1].write_bytes(b"bad")
            with self.assertRaisesRegex(ValueError, "KernelSU.*size differs"):
                release.ksu_input(args, custom)

    def test_only_newer_releases_and_single_pin_line(self):
        current = "v1.0.0"
        list_releases = [{"tag_name": tag, "prerelease": pre, "draft": draft} for tag, pre, draft in (
            ("v0.99.0", False, False), (current, False, False), ("upstream-v99.0.0", False, False),
            ("ksu-src-v99.0.0", False, False), ("v1.20.0", True, False), ("v1.21.0", False, True),
        )]
        self.assertIsNone(pin_follow.newer_tag("kernelsu", current, list_releases))
        list_releases.extend(({"tag_name": "v1.10.0"}, {"tag_name": "v1.9.9"}))
        self.assertEqual(pin_follow.newer_tag("kernelsu", current, list_releases), "v1.10.0")
        self.assertEqual(pin_follow.newer_tag("installerx", "26.09", [{"tag_name": "26.10"}]), "26.10")
        self.assertEqual(pin_follow.newer_tag("community_nuxtui", "v0.45.0-nuxtui.3",
                                              [{"tag_name": "v0.45.0-nuxtui.4", "prerelease": True}]),
                         "v0.45.0-nuxtui.4")
        text = pins.PIN_PATH.read_text(encoding="utf-8")
        new = pin_follow.updated_pin(text, "kernelsu", "v1.10.0")
        self.assertEqual(sum(a != b for a, b in zip(text.splitlines(), new.splitlines(), strict=True)), 1)
        self.assertEqual(json.loads(new)["components"]["manager"], json.loads(text)["components"]["manager"])

    def test_previous_package_pin_not_newest_component_tag(self):
        # The previous package pinned 1.0.0 while the new package deliberately skips a later component tag.
        root = self.root / "modavd"
        init(root)
        old_data = json.loads(json.dumps(self.data))
        old_data["components"]["manager"]["tag"] = "v1.0.0"
        self.data["components"]["manager"]["tag"] = "v1.2.0"
        save_file(root, "tools/pubrel/config/components.json", json.dumps(old_data).encode())
        commit(root, "prior product")
        fixture_git(root, "tag", "v0.55.0")
        cache = self.root / "offline"
        for name, pin in self.data["components"].items():
            repo = cache / ".sources" / name / pin["tag"]
            init(repo)
            save_file(repo, "changelog.d/old.fix.md", "旧修复\nOld fix\n".encode())
            commit(repo, "v1.0.0")
            if name == "manager":
                fixture_git(repo, "tag", "v1.0.0")
                save_file(repo, "changelog.d/middle.fix.md", "中间修复\nIntermediate fix\n".encode())
                commit(repo, "v1.1.0")
                fixture_git(repo, "tag", "v1.1.0")
                save_file(repo, "changelog.d/new.fix.md", "新修复\nNew fix\n".encode())
                commit(repo, "v1.2.0")
            fixture_git(repo, "tag", pin["tag"])
        args = SimpleNamespace(components_dir=cache, repository=root)
        with mock.patch.object(pins, "load_pins", return_value=self.data):
            sources = release.collect_sources(args, "0.55.1", "v0.55.0")
        name, repo, head, prefix, version, previous_pin = next(row for row in sources if row[0] == "ModAVDManager")
        self.assertEqual((name, version, previous_pin), ("ModAVDManager", "1.2.0", "v1.0.0"))
        items, _ = release.new_fragments(repo, head, prefix, version, previous_pin=previous_pin)
        self.assertEqual([row[2] for row in items], ["Intermediate fix", "New fix"])

    def test_tag_archive_is_from_pin_not_dirty_worktree(self):
        source = self.root / "archive-repo"
        init(source)
        save_file(source, "document.txt", b"frozen")
        rev = commit(source, "archive fixture")
        fixture_git(source, "tag", "v1.0.0")
        save_file(source, "document.txt", b"never ship this worktree edit")
        self.assertEqual(fixture_git(source, "show", f"{rev}:document.txt"), "frozen")
        out = self.root / "out"
        out.mkdir()
        repos = {name: {"repo": str(source), "commit": rev, "tag": "v1.0.0"}
                 for name in ("manager", "extras", "ime", "launcher", "bridge", "kernelsu")}
        repos.update({name: {"source_checkout": str(source), "source_commit": rev}
                      for name in ("community", "community_flutter")})
        # Project license is taken from the tested repository, not from component checkout.
        summary = release.own_sources(out, out, repos)
        import tarfile
        with tarfile.open(out / summary["file"], "r:xz") as archive:
            for folder in ("ModAVDManager", "ModAVDBridge", "ModAVDKernelSU", "ModAVD-NuxtUI", "ModAVD-FlutterUI"):
                self.assertEqual(archive.extractfile(f"modavd-src/{folder}/document.txt").read(), b"frozen")

    def test_assembly_paths_and_component_manifest(self):
        records = pins.package_pins(self.data)
        cache = self.root / "cache"
        assets = {}
        for name, files in pins.DIRECT.items():
            for asset in files:
                folder = cache / name / records[name]["tag"]
                save_file(folder, asset, asset.encode())
            assets[name] = pins.ensure_assets(cache, name, records[name], offline=True)
        for name, asset in (("launcher", "com.modavd.applist_4.apk"),
                            ("installerx", "InstallerX-Revived-online-26.09.apk")):
            folder = cache / name / records[name]["tag"]
            save_file(folder, asset, asset.encode())
            if name == "installerx":
                save_file(folder, "InstallerX-Revived-26.09-0123456789ab.tar.gz", b"source fixture")
            assets[name] = pins.ensure_assets(cache, name, records[name], offline=True)
        tree = self.root / "package"
        own = {"launcher": {"filename": "com.modavd.applist_4.apk", "version_code": 4},
               "installer": {"asset": "InstallerX-Revived-online-26.09.apk", "version_code": 91},
               "ime": {"version_code": 10100}, "bridge_next": {}, "community_flutter": {"files": {"ui/flutter/data/app.so": "x"}}}
        for path in (*release.MODAVD_FILES.values(), release.COMMUNITY_EXE, release.COMMUNITY_NOTICE, "ui/flutter/data/app.so"):
            save_file(tree, path, path.encode())
        release.stage_component_files(SimpleNamespace(next_only=False), own, tree, assets)
        self.assertEqual((tree / "components/modavd-ime.apk").read_bytes(), b"modavd-ime.apk")
        self.assertFalse((tree / release.NEXT_BRIDGE_DIR).exists())
        self.assertTrue((tree / "sdk/emulator/resources/modavd/modavd-prefetch").is_file())
        components = release.component_manifest(tree, own, records)
        self.assertEqual(components["launcher"]["version_code"], 4)
        self.assertEqual(components["ime"]["version"], "1.1.0")
        release.write_manifest(tree, {"version": "0.55.0", "build": "0.53.0", "upstream": "36.5.0",
                                      "min_automas": None, "components": components})
        manifest = release.load(tree / release.MANIFEST)
        self.assertEqual(manifest["components"]["ime"]["files"]["components/modavd-ime.apk"],
                         manifest["files"]["components/modavd-ime.apk"])
        manifest["components"]["launcher"]["files"]["components/modavd-ime.apk"] = manifest["files"]["components/modavd-ime.apk"]
        release.save(tree / release.MANIFEST, manifest)
        with self.assertRaisesRegex(ValueError, "component payload differs"):
            release.checks.check_manifest(tree)

    def test_component_issue_uses_selected_exact_tag_ancestry(self):
        selected = {name: pin["tag"] for name, pin in self.data["components"].items()}
        data = ci.load_issues({"version": "0.55.0", "manager": "1.0.0", "components": selected, "issues": []})
        mock_gh = mock.Mock()
        mock_gh.ref_commit = mock.Mock(return_value="f" * 40)
        tags = ci.component_tags(mock_gh, data)
        mock_gh.ref_commit.assert_any_call("ModAVD/ModAVDInstallerX", "tags/26.09")
        mock_gh.pull.return_value = {"merged_at": "2026-01-01T00:00:00Z", "merge_commit_sha": "a" * 40}
        mock_gh.compare_status.return_value = "ahead"
        self.assertEqual(ci.check_pr(mock_gh, "ModAVDLauncher#22", "b" * 40, tags, [], independent=True), "")
        mock_gh.compare_status.assert_called_once_with("ModAVD/ModAVDLauncher", "a" * 40, "f" * 40)
        mock_gh.compare_status.return_value = "behind"
        self.assertIn("不在 v1.3.0", ci.check_pr(mock_gh, "ModAVDLauncher#22", "b" * 40, tags, [], independent=True))


if __name__ == "__main__":
    unittest.main()
