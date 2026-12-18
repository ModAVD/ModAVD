"""Pin-based packaging fixtures: no network or installed SDK needed."""
import base64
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
        self.data = pins.read_table(Path(__file__).with_name("fixtures") / "components.resolved.fixture.json")

    def record(self, root, version=None):
        data = self.data
        if version:
            data["version"] = version
            data["components"]["manager"]["tag"] = "v" + version
        path = root / pins.RESOLVED_NAME
        pins.write_resolution(path, data)
        return path

    def test_manager_version_guard_runs_before_attachment_lookup(self):
        args = SimpleNamespace(build="0.53.0", version="1.0.0", resolved_components=self.record(self.root))
        with mock.patch.object(release, "public_sources") as tagged:
            self.data["components"]["manager"]["tag"] = "v0.54.1"
            self.record(self.root)
            with self.assertRaisesRegex(ValueError, "release-component.ps1 -Repo ModAVDManager -Version 1.0.0"):
                release.checked_sources(args)
            tagged.assert_not_called()
            self.record(self.root, "1.0.0")
            release.checked_sources(args)
            tagged.assert_called_once_with(args)

    def test_strict_override_and_resolved_tables(self):
        policy = pins.load_pins()
        self.assertTrue(all("tag" not in pin for pin in policy["components"].values()))
        for field in ("https://wrong.example/foo", "ModAVD/Other"):
            policy["components"]["manager"]["repo"] = field
            with self.assertRaisesRegex(ValueError, "repository"):
                pins.parse_pins(policy)
        policy["components"]["manager"]["repo"] = "ModAVD/ModAVDManager"
        policy["components"]["manager"]["tag"] = "../../main"
        with self.assertRaisesRegex(ValueError, "unsupported release tag"):
            pins.parse_pins(policy)
        self.data["components"]["installerx"]["commit"] = "branch-name"
        with self.assertRaisesRegex(ValueError, "tag commit"):
            pins.parse_resolved(self.data)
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

    def test_latest_ignores_drafts_prereleases_and_non_component_tags(self):
        releases = [{"tag_name": tag, "prerelease": pre, "draft": draft} for tag, pre, draft in (
            ("v1.9.9", False, False), ("v1.10.0", False, False), ("upstream-v99.0.0", False, False),
            ("ksu-src-v99.0.0", False, False), ("v1.20.0", True, False), ("v1.21.0", False, True),
        )]
        self.assertEqual(pins.latest_release("kernelsu", releases), "v1.10.0")
        self.assertEqual(pins.latest_release("installerx", [{"tag_name": "26.09"}, {"tag_name": "26.10"}]), "26.10")
        self.assertEqual(pins.latest_release("community_nuxtui", [
            {"tag_name": "v0.45.0-nuxtui.4", "prerelease": True}]), "v0.45.0-nuxtui.4")
        policy = pins.load_pins()
        policy["components"]["kernelsu"]["tag"] = "v1.9.9"
        with mock.patch.object(pins, "release_list", return_value=releases):
            self.assertEqual(pins.resolve_records(policy, ["kernelsu"])["kernelsu"], {
                "repo": "ModAVD/ModAVDKernelSU", "tag": "v1.9.9", "latest": "v1.10.0",
            })
            policy["components"]["kernelsu"]["tag"] = "v1.21.0"
            with self.assertRaisesRegex(ValueError, "not an eligible published Release"):
                pins.resolve_records(policy, ["kernelsu"])

    def test_resolution_reused_until_explicit_refresh(self):
        path = self.root / pins.RESOLVED_NAME
        args = SimpleNamespace(output=path, build="0.53.0", version="1.0.0", repository=None,
                               refresh_components=False, components_dir=None, resolved_components=None,
                               offline_components=False)
        new = json.loads(json.dumps(self.data))
        new["components"]["launcher"].update(tag="v1.8.0", commit="a" * 40)
        with mock.patch.object(pins, "resolve", side_effect=[self.data, new, ValueError("lookup failed")]) as remote:
            release.resolve_components_command(args)
            self.assertEqual(pins.component_resolution(SimpleNamespace(resolved_components=path)), self.data)
            first = path.read_bytes()
            release.resolve_components_command(args)
            self.assertEqual(path.read_bytes(), first)
            remote.assert_called_once()
            args.refresh_components = True
            release.resolve_components_command(args)
            self.assertEqual(pins.component_resolution(SimpleNamespace(resolved_components=path)), new)
            second = path.read_bytes()
            with self.assertRaisesRegex(ValueError, "lookup failed"):
                release.resolve_components_command(args)
            self.assertEqual(path.read_bytes(), second)
            args.components_dir = self.root
            with self.assertRaisesRegex(ValueError, "Cannot refresh"):
                release.resolve_components_command(args)
        with mock.patch.object(pins, "resolve", side_effect=AssertionError("network not allowed")):
            args.refresh_components = False
            args.output = self.root / "import" / pins.RESOLVED_NAME
            release.resolve_components_command(args)
            self.assertEqual(args.output.read_bytes(), second)

    def test_github_tag_verified_as_a_commit_and_peels_annotated_tags(self):
        with mock.patch.object(pins, "run", side_effect=[
            json.dumps({"object": {"type": "tag", "sha": "a" * 40}}),
            json.dumps({"object": {"type": "commit", "sha": "b" * 40}}),
        ]) as read:
            self.assertEqual(pins.github_tag_commit("ModAVD/ModAVDBridge", "v1.0.0"), "b" * 40)
            self.assertTrue(read.call_args_list[0].args[-1].endswith("/git/ref/tags/v1.0.0"))
            self.assertTrue(read.call_args_list[1].args[-1].endswith("/git/tags/" + "a" * 40))
        with mock.patch.object(pins, "run", return_value=json.dumps({"object": {"type": "blob", "sha": "a" * 40}})):
            with self.assertRaisesRegex(ValueError, "tag must resolve"):
                pins.github_tag_commit("ModAVD/ModAVDBridge", "v1.0.0")

    def test_current_tag_commit_cannot_drift_in_offline_cache(self):
        cache = self.root / "cache"
        rec = self.data["components"]["manager"]
        checkout = cache / ".sources" / "manager" / rec["tag"]
        init(checkout)
        save_file(checkout, "body", b"fixture")
        actual = commit(checkout, "tag commit")
        fixture_git(checkout, "tag", rec["tag"])
        self.assertNotEqual(actual, rec["commit"])
        with self.assertRaisesRegex(ValueError, "tag commit differs"):
            pins.source_checkout(cache, "manager", rec, offline=True)

    def test_previous_package_record_not_newest_component_tag(self):
        cache = self.root / "offline"
        self.data["components"]["manager"]["tag"] = "v1.2.0"
        old = json.loads(json.dumps(self.data))
        old["version"] = "1.0.0"
        for name, pin in self.data["components"].items():
            repo = cache / ".sources" / name / pin["tag"]
            init(repo)
            save_file(repo, "changelog.d/old.fix.md", "旧修复\nOld fix\n".encode())
            first = commit(repo, "v1.0.0")
            if name == "manager":
                fixture_git(repo, "tag", "v1.0.0")
                old["components"][name].update(tag="v1.0.0", commit=first)
                save_file(repo, "changelog.d/middle.fix.md", "中间修复\nIntermediate fix\n".encode())
                commit(repo, "v1.1.0")
                fixture_git(repo, "tag", "v1.1.0")
                save_file(repo, "changelog.d/new.fix.md", "新修复\nNew fix\n".encode())
                pin["commit"] = commit(repo, "v1.2.0")
            else:
                pin["commit"] = first
                old["components"][name]["commit"] = first
            fixture_git(repo, "tag", pin["tag"])
        root = self.root / "modavd"
        init(root)
        save_file(root, "release/1.0.0.components.json", json.dumps(old).encode())
        commit(root, "prior product")
        fixture_git(root, "tag", "v1.0.0")
        self.record(cache, "1.2.0")
        args = SimpleNamespace(components_dir=cache, repository=root)
        sources = release.collect_sources(args, "1.2.0", "v1.0.0")
        name, repo, head, prefix, version, previous_pin = next(row for row in sources if row[0] == "ModAVDManager")
        self.assertEqual((name, version, previous_pin), ("ModAVDManager", "1.2.0", "v1.0.0"))
        items, _ = release.new_fragments(repo, head, prefix, version, previous_pin=previous_pin)
        self.assertEqual([row[2] for row in items], ["Intermediate fix", "New fix"])

    def test_collection_legacy_fallback_keeps_old_tag_and_marks_new_component(self):
        root = self.root / "product"
        init(root)
        save_file(root, "README", b"legacy package, not a component pins table")
        commit(root, "old package")
        fixture_git(root, "tag", "v0.54.1")
        cache = self.root / "offline"
        for name, pin in self.data["components"].items():
            repo = cache / ".sources" / name / pin["tag"]
            init(repo)
            save_file(repo, "changelog.d/old.fix.md", "旧修复\nOld fix\n".encode())
            commit(repo, "legacy note")
            if name not in pins.EXTERNAL_COMPONENTS:
                fixture_git(repo, "tag", "v0.54.1")
            save_file(repo, "changelog.d/new.fix.md", f"新修复\nNew from {name}\n".encode())
            pin["commit"] = commit(repo, "new note")
            fixture_git(repo, "tag", pin["tag"])
        self.record(cache)
        args = SimpleNamespace(components_dir=cache, repository=root)
        sources = release.collect_sources(args, "1.0.0", "v0.54.1")
        self.assertEqual(args._component_previous["manager"], "v0.54.1")
        self.assertIsNone(args._component_previous["installerx"])
        for name, repo, commit_id, prefix, version, previous_pin in sources[1:]:
            items, _ = release.new_fragments(repo, commit_id, prefix, version, previous_pin=previous_pin)
            self.assertTrue(any(x[2].startswith("New from ") for x in items))

    def test_collection_reports_missing_manager_release_before_source_fetch(self):
        path = self.record(self.root)
        args = SimpleNamespace(component_cache=self.root, resolved_components=path)
        with (mock.patch.object(pins, "source_checkout") as source,
              mock.patch.object(pins, "published_assets") as published):
            with self.assertRaisesRegex(ValueError, "expected 0.54.1"):
                release.collect_sources(args, "0.54.1", None)
            published.assert_not_called()
            published.side_effect = ValueError("Not Found (HTTP 404)")
            with self.assertRaisesRegex(ValueError, "Not Found.*release-component.ps1 -Repo ModAVDManager -Version 1.0.0"):
                release.collect_sources(args, "1.0.0", None)
            published.side_effect = None
            published.return_value = {"SHA256SUMS.txt"}
            with self.assertRaisesRegex(ValueError, "lacks ModAVDManager-1.0.0-win-x64.zip.*release-component.ps1"):
                release.collect_sources(args, "1.0.0", None)
            source.assert_not_called()

    def test_release_notes_component_section_and_machine_comment(self):
        zh, en, kind = "主仓修复", "Product fix", "修复"
        dest = self.root / "changelog.json"
        release.save(dest, [])
        change = ("桌面修复", "Launcher fix")
        new = ("预读新增", "New prefetch")
        updates = {
            "launcher": {"from": "v1.2.0", "to": "v1.7.8", "items": {kind: [1]}},
            "bridge": {"from": None, "to": "v1.0.0", "items": {kind: [2]}},
        }
        entry = release.collect_changelog(dest, "1.0.0", 41, {kind: [(zh, en), change, new]},
                                          component_updates=updates)
        self.assertEqual(entry["changes"][kind], [zh, change[0], new[0]])
        fields = release.text_fields("1.0.0", 41, "37.2.10", dest)
        text = release.render_notes({**fields, **release.SAMPLE_ASSETS})
        upper, lower = text.split(release.checks.SEPARATOR)
        self.assertIn("## 组件更新", upper)
        self.assertIn("v1.2.0 → v1.7.8", upper)
        self.assertIn("新增 v1.0.0", upper)
        self.assertIn("ModAVDLauncher/releases/tag/v1.7.8", upper)
        self.assertEqual("\n".join(upper.splitlines()[1:]).count(change[0]), 1)
        self.assertEqual(lower.count(change[1]), 1)
        self.assertIn("## Component updates", lower)
        machine = release.checks.check_announcement(text, "v1.0.0", 41)
        self.assertEqual(machine["changes"]["v1.0.0"][kind], [zh, change[0], new[0]])
        release.collect_changelog(dest, "1.0.0", 41, {kind: [(zh, en)]})
        fields = release.text_fields("1.0.0", 41, "37.2.10", dest)
        self.assertEqual(fields["COMPONENT_UPDATES"], "")
        self.assertEqual(fields["COMPONENT_UPDATES_EN"], "")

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
        records = pins.parse_resolved(self.data)["components"]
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
        tags = ci.component_tags(mock_gh, data, self.data)
        mock_gh.ref_commit.assert_not_called()
        self.assertNotIn("ModAVDInstallerX", tags)
        self.assertNotIn("ModAVD-NuxtUI", tags)
        self.assertNotIn("ModAVD-FlutterUI", tags)
        mock_gh.pull.return_value = {"merged_at": "2026-01-01T00:00:00Z", "merge_commit_sha": "a" * 40}
        mock_gh.compare_status.return_value = "ahead"
        self.assertEqual(ci.check_pr(mock_gh, "ModAVDLauncher#22", "b" * 40, tags, [], independent=True), "")
        mock_gh.compare_status.assert_called_once_with("ModAVD/ModAVDLauncher", "a" * 40, self.data["components"]["launcher"]["commit"])
        mock_gh.compare_status.return_value = "behind"
        self.assertIn("不在 " + selected["launcher"], ci.check_pr(mock_gh, "ModAVDLauncher#22", "b" * 40, tags, [], independent=True))

    def test_release_ci_reads_record_from_release_commit(self):
        selected = {name: pin["tag"] for name, pin in self.data["components"].items()}
        data = ci.load_issues({"version": "1.0.0", "manager": "1.0.0", "components": selected, "issues": []})
        gh = mock.Mock()
        gh.file_bytes.return_value = json.dumps(self.data).encode()
        resolved = ci.release_component_record(gh, "ModAVD/ModAVD", "1.0.0", "b" * 40, data)
        self.assertEqual(resolved, self.data)
        gh.file_bytes.assert_called_once_with("ModAVD/ModAVD", "release/1.0.0.components.json", "b" * 40)
        data["components"]["launcher"] = "v9.9.9"
        with self.assertRaisesRegex(ValueError, "differs from"):
            ci.release_component_record(gh, "ModAVD/ModAVD", "1.0.0", "b" * 40, data)

    def test_external_issue_references_neither_block_nor_prove_a_fix(self):
        selected = {name: pin["tag"] for name, pin in self.data["components"].items()}
        vendor = ["ModAVDInstallerX#9", "ModAVD-NuxtUI#10", "ModAVD-FlutterUI#11"]
        refs = [{"issue": n, "prs": pr, "kind": "close", "note": ""} for n, pr in enumerate(
            (["ModAVDLauncher#22", *vendor], vendor), start=1)]
        data = ci.load_issues({"version": "0.55.0", "manager": "1.0.0", "components": selected, "issues": refs})
        gh = mock.Mock()
        gh.ref_commit.return_value = "f" * 40
        gh.pull.return_value = {"merged_at": "2026-01-01T00:00:00Z", "merge_commit_sha": "a" * 40}
        gh.compare_status.return_value = "ahead"
        gh.issue.return_value = {"state": "open", "title": "fixture", "labels": [ci.PENDING]}
        gh.issue_comments.return_value = []
        plan = ci.plan_issues(gh, "ModAVD/ModAVD", data, "v0.55.0", "b" * 40, [])
        self.assertEqual([row["action"] for row in plan], ["close", "skip"])
        self.assertEqual(plan[0]["prs"], refs[0]["prs"])
        gh.pull.assert_called_once_with("ModAVD/ModAVDLauncher", 22)

    def test_bridge_source_text_uses_tagged_archive_not_modavd_checkout(self):
        bridge = {"tag": "v1.2.3", "commit": "b" * 40}
        manager = {"tag": "v1.0.0", "version": "1.0.0", "commit": "c" * 40, "go": "go1.27.0"}
        text = release.own_sources_text({"modavd": {"commit": "a" * 40}, "bridge": bridge, "manager": manager, "ime": None})
        self.assertIn(f"ModAVDBridge v1.2.3（提交 {bridge['commit']}）", text)
        for folder in ("bridge", "prefetch"):
            self.assertIn(f"ModAVDBridge/{folder}/", text)
            self.assertIn(f"/ModAVD/ModAVDBridge/tree/{bridge['commit']}/{folder}", text)
        self.assertNotIn("ModAVD/bridge", text)


if __name__ == "__main__":
    unittest.main()
