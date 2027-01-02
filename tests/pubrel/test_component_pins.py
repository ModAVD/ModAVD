"""Pin-based packaging fixtures: no network or installed SDK needed."""
import base64
import contextlib
import csv
import hashlib
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
import zipfile

PUBREL = Path(__file__).resolve().parents[2] / "tools/pubrel"
sys.path.insert(0, str(PUBREL))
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


def compiled_manifest(version_name, version_code, *, utf8=True):
    """A minimal compiled Android XML manifest, not an installed app."""
    strings = ["manifest", "http://schemas.android.com/apk/res/android", "versionCode", "versionName",
               version_name or ""]
    values, offsets = b"", []
    for value in strings:
        offsets.append(len(values))
        if utf8:
            encoded = value.encode("utf-8")
            values += bytes([len(value), len(encoded)]) + encoded + b"\0"
        else:
            encoded = value.encode("utf-16-le")
            values += struct.pack("<H", len(encoded) // 2) + encoded + b"\0\0"
    values += b"\0" * (-len(values) % 4)
    start = 28 + len(offsets) * 4
    pool = (struct.pack("<HHIIIIII", 1, 28, start + len(values), len(offsets), 0,
                        0x100 if utf8 else 0, start, 0)
            + struct.pack(f"<{len(offsets)}I", *offsets) + values)
    attrs = [struct.pack("<IIIHBBI", 1, 2, 0xFFFFFFFF, 8, 0, 0x10, version_code)]
    if version_name is not None:
        attrs.append(struct.pack("<IIIHBBI", 1, 3, 0xFFFFFFFF, 8, 0, 0x03, 4))
    element = (struct.pack("<HHIII", 0x102, 16, 36 + 20 * len(attrs), 0, 0xFFFFFFFF)
               + struct.pack("<IIHHHHHH", 0xFFFFFFFF, 0, 20, 20, len(attrs), 0, 0, 0)
               + b"".join(attrs))
    return struct.pack("<HHI", 3, 8, 8 + len(pool) + len(element)) + pool + element


class Pins(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = pins.read_table(PUBREL / "fixtures" / "components.resolved.fixture.json")

    def apk_fixture(self, filename, version_name, version_code, *, utf8=True):
        apk = self.root / filename
        with zipfile.ZipFile(apk, "w") as archive:
            archive.writestr("AndroidManifest.xml", compiled_manifest(version_name, version_code, utf8=utf8))
        return apk

    def test_tagged_apk_reads_release_values_not_development_source(self):
        repo = self.root / "source"
        init(repo)
        save_file(repo, "launcher/AndroidManifest.xml", b'<manifest versionName="1.4.0" versionCode="5"/>')
        head = commit(repo, "development source placeholder")
        record = dict(repo=repo, commit=head, release_repo="ModAVD/ModAVDLauncher",
                      tag="v1.4.1", version="1.4.1")
        for utf8 in (False, True):
            with self.subTest(utf8=utf8):
                apk = self.apk_fixture("com.modavd.applist_10401.apk", "1.4.1", 10401, utf8=utf8)
                self.assertEqual(pins.apk_manifest_version(apk), ("1.4.1", 10401))
                with mock.patch.object(release, "git", side_effect=AssertionError("must not read source manifest")):
                    release.validate_tagged_apk(record, apk, pins.launcher_apk_code(record["version"], apk.name))

    def test_tagged_apk_rejects_mismatched_metadata(self):
        record = dict(release_repo="ModAVD/ModAVDHostIME", tag="v1.4.1", version="1.4.1")
        for name, code in (("1.1.0", 10401), ("1.4.1", 10100)):
            with self.subTest(name=name, code=code):
                apk = self.apk_fixture("modavd-ime.apk", name, code)
                with self.assertRaisesRegex(ValueError, "APK version metadata differs"):
                    release.validate_tagged_apk(record, apk, pins.apk_code(record["version"]))

    def test_legacy_launcher_code_and_code_only_installer(self):
        record = dict(release_repo="ModAVD/ModAVDLauncher", tag="v1.4.0", version="1.4.0")
        launcher = self.apk_fixture("com.modavd.applist_5.apk", "1.4.0", 5)
        release.validate_tagged_apk(record, launcher, pins.launcher_apk_code(record["version"], launcher.name))
        self.assertEqual(pins.launcher_apk_code("1.3.0", "com.modavd.applist_4.apk"), 4)
        with self.assertRaisesRegex(ValueError, "must use versionCode 10401"):
            pins.launcher_apk_code("1.4.1", launcher.name)
        with self.assertRaisesRegex(ValueError, "must use versionCode 5"):
            pins.launcher_apk_code("1.4.0", "com.modavd.applist_10400.apk")
        installer = self.apk_fixture("InstallerX-Revived-online-26.09.apk", None, 1553)
        self.assertEqual(pins.apk_manifest_version_code(installer), 1553)
        with self.assertRaisesRegex(ValueError, "exactly one Android versionName"):
            pins.apk_manifest_version(installer)

    def record(self, root, version=None, manager=None):
        data = self.data
        if version:
            data["version"] = version
        if manager:
            data["components"]["manager"]["tag"] = "v" + manager
        path = root / pins.RESOLVED_NAME
        pins.write_resolution(path, data)
        return path

    def test_expected_bundle_required_but_manager_version_is_independent(self):
        path = self.record(self.root, "0.56.1", "1.0.0")
        args = SimpleNamespace(build="0.55.0", version="0.56.1", resolved_components=path)
        with mock.patch.object(release, "public_sources") as tagged:
            release.checked_sources(args)
            tagged.assert_called_once_with(args)
            args.version = "0.56.2"
            with self.assertRaisesRegex(ValueError, "expected 0.56.2"):
                release.checked_sources(args)
            self.assertEqual(tagged.call_count, 1)

    def test_required_manager_pr_rejects_unmerged_or_missing_from_frozen_tag(self):
        path = self.root / "selection.json"
        pins.write_resolution(path, self.data)
        before = path.read_bytes()
        args = SimpleNamespace(output=str(path), version=self.data["version"], refresh_components=False,
                               components_dir=None, offline_components=False, resolved_components=None,
                               required_manager_pr=[42])
        merged = "c" * 40
        for state, status, ok in [(False, None, False), (True, "behind", False),
                                  (True, "identical", True), (True, "ahead", True)]:
            responses = [json.dumps({"merged_at": "now" if state else None, "merge_commit_sha": merged}),
                         json.dumps({"status": status})]
            with self.subTest(state=state,status=status), mock.patch.object(pins, "run", side_effect=responses) as gh:
                if ok:
                    release.resolve_components_command(args)
                else:
                    with self.assertRaisesRegex(ValueError, "ModAVDManager#42"):
                        release.resolve_components_command(args)
                self.assertEqual(path.read_bytes(), before)
                self.assertIn("repos/ModAVD/ModAVDManager/pulls/42", gh.call_args_list[0].args)
                self.assertEqual(gh.call_count, 2 if state else 1)
        args.offline_components = True
        with mock.patch.object(pins, "run", side_effect=AssertionError("network in offline mode")):
            with self.assertRaisesRegex(ValueError, "Offline.*ModAVDManager#42"):
                release.resolve_components_command(args)

    def test_manager_platform_downloads_and_rechecks_selected_zip_only(self):
        tag = "v1.0.0"
        pin = self.data["components"]["manager"]
        win, mac, linux = [pins.manager_asset(tag, p) for p in pins.MANAGER_PLATFORMS]
        sha = lambda data: hashlib.sha256(data).hexdigest()
        blobs = {win: b"win", mac: b"mac", linux: b"linux"}
        files = {**blobs, pins.MANAGER_SUMS: "".join(f"{sha(v)}  {k}\n" for k,v in sorted(blobs.items())).encode()}
        def download(*cmd):
            out = Path(cmd[cmd.index("--dir") + 1])
            for i, arg in enumerate(cmd):
                if arg == "--pattern":
                    (out / cmd[i+1]).write_bytes(files[cmd[i+1]])
        with mock.patch.object(pins, "published_assets", return_value=set(files)), mock.patch.object(pins,"run",side_effect=download):
            path = pins.fetch_manager_platform(self.root, pin, "win-x64")
            self.assertEqual({p.name for p in path.parent.iterdir()}, {win, pins.MANAGER_SUMS})
            self.assertEqual(pins.ensure_assets(self.root, "manager", pin, offline=True), {win: path})
            with self.assertRaisesRegex(FileNotFoundError, "offline attachments"):
                pins.fetch_manager_platform(self.root, pin, "macos-arm64", offline=True)
            pins.fetch_manager_platform(self.root, pin, "macos-arm64")
            self.assertFalse((path.parent / linux).exists())
        with mock.patch.object(pins, "published_assets", return_value=set(files) - {linux}):
            with self.assertRaisesRegex(ValueError, "published ZIPs differ"):
                pins.fetch_manager_platform(self.root, pin, "win-x64")
        for platform in ("macos-arm64", "linux-x64"):
            with self.assertRaisesRegex(ValueError, "no independent manager"):
                pins.fetch_manager_platform(self.root, {**pin, "tag": "v0.55.0"}, platform, offline=True)
        sums = path.parent / pins.MANAGER_SUMS
        with mock.patch.object(pins, "run", side_effect=AssertionError("network in offline mode")):
            path.write_bytes(b"bad")
            with self.assertRaisesRegex(ValueError, "differs from SHA256SUMS"):
                pins.fetch_manager_platform(self.root, pin, "win-x64", offline=True)
            path.write_bytes(blobs[win])
            for bad in [files[pins.MANAGER_SUMS] * 2, files[pins.MANAGER_SUMS].replace(b"1.0.0", b"2.0.0"), b"", b"bad", b"0"*64+b"  ../file.zip\n"]:
                with self.subTest(bad=bad[:8]), self.assertRaises((ValueError, FileNotFoundError)):
                    sums.write_bytes(bad)
                    pins.fetch_manager_platform(self.root, pin, "win-x64", offline=True)

    def test_inner_windows_manifest_has_exact_version_members_and_hashes(self):
        import io
        blobs = {n: n.encode() for n in ("ModAVD.exe","tools/modavd.exe","LICENSE","NOTICE","LICENSES/Go-LICENSE.txt")}
        expected = {n: hashlib.sha256(b).hexdigest() for n,b in blobs.items()}
        def check(m, hashes, extra=None):
            data = io.BytesIO()
            with zipfile.ZipFile(data, "w") as archive:
                for n,b in blobs.items():
                    archive.writestr(n,b)
                archive.writestr("modavd-manager.json", json.dumps({"version":m,"files":hashes}))
                if extra:
                    archive.writestr(extra, b"extra")
            with zipfile.ZipFile(data) as archive:
                release.verify_windows_manager(archive, "v1.0.0")
        check("1.0.0", expected)
        for vals in [("0.56.1",expected,None),("1.0.0",{**expected,"ModAVD.exe":"0"*64},None),
                     ("1.0.0",expected,"other")]:
            with self.subTest(case=vals[0:1]), self.assertRaises(ValueError):
                check(*vals)

    def test_digitalis_history_does_not_make_new_resolutions_optional(self):
        old = json.loads(json.dumps(self.data))
        del old["components"]["digitalis"]
        with self.assertRaisesRegex(ValueError, "missing or unknown"):
            pins.parse_resolved(old)
        self.assertNotIn("digitalis", pins.parse_resolved(old, historical=True)["components"])
        with mock.patch.object(release, "git", return_value="release/previous.components.json"), \
             mock.patch.object(release, "historic_json", return_value=old):
            self.assertNotIn("digitalis", release.previous_component_records(self.root, "v" + old["version"]))
        del old["components"]["bridge"]
        with self.assertRaisesRegex(ValueError, "missing or unknown"):
            pins.parse_resolved(old, historical=True)

    def test_digitalis_attachments(self):
        pin = self.data["components"]["digitalis"]
        names = pins.required_names("digitalis", pin["tag"])
        folder = self.root / "digitalis" / pin["tag"]
        path = save_file(folder, names[0], b"fixture")
        sums = save_file(folder, names[1], f"{release.sha(path)}  {path.name}\n".encode())
        with mock.patch.object(pins, "run", side_effect=AssertionError("network not allowed")):
            self.assertEqual(pins.ensure_assets(self.root, "digitalis", pin, offline=True), {path.name: path, sums.name: sums})
            sums.write_bytes(f"{'f' * 64}  {path.name}\n".encode())
            with self.assertRaisesRegex(ValueError, "exact ZIP name and SHA-256"):
                pins.ensure_assets(self.root, "digitalis", pin, offline=True)
        with mock.patch.object(pins, "published_assets", return_value=set(names) | {"another.zip"}):
            with self.assertRaisesRegex(ValueError, "expected exactly"):
                pins.ensure_assets(self.root, "digitalis", pin)

    def test_digitalis_online_digests(self):
        pin = self.data["components"]["digitalis"]
        name, check = pins.required_names("digitalis", pin["tag"])
        payload = b"published"
        data = {name: payload, check: f"{hashlib.sha256(payload).hexdigest()}  {name}\n".encode()}
        assets = [{"name": n, "digest": "sha256:" + hashlib.sha256(body).hexdigest()} for n, body in data.items()]

        def gh(*cmd):
            if cmd[:2] == ("gh", "api"):
                return json.dumps({"tag_name": pin["tag"], "draft": False, "assets": assets})
            self.assertEqual(cmd[:3], ("gh", "release", "download"))
            for n, body in data.items():
                save_file(Path(cmd[cmd.index("--dir") + 1]), n, body)

        with mock.patch.object(pins, "run", side_effect=gh):
            files = pins.ensure_assets(self.root, "digitalis", pin)
            self.assertEqual(pins.ensure_assets(self.root, "digitalis", pin), files)
            for asset in assets:
                digest = asset.pop("digest")
                with self.assertRaisesRegex(ValueError, asset["name"] + ".*Delete the cache"):
                    pins.ensure_assets(self.root, "digitalis", pin)
                asset["digest"] = digest
            files[check].write_bytes(data[check] + b"\n")
            with self.assertRaisesRegex(ValueError, check + ".*Delete the cache"):
                pins.ensure_assets(self.root, "digitalis", pin)
            files[name].write_bytes(b"replacement")
            files[check].write_bytes(f"{release.sha(files[name])}  {name}\n".encode())
            self.assertEqual(pins.ensure_assets(self.root, "digitalis", pin, offline=True), files)
            with self.assertRaisesRegex(ValueError, name + ".*Delete the cache"):
                pins.ensure_assets(self.root, "digitalis", pin)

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
              mock.patch.object(release, "component_inputs", return_value=({"digitalis": {}}, {"digitalis": {}}, {"manager": ("manager", "a" * 40)})),
              mock.patch.object(release, "inspect_digitalis") as checked_digitalis,
              mock.patch.object(release, "next_ksu_profile", return_value=profile) as selected,
              mock.patch.object(release, "ksu_input", wraps=release.ksu_input) as fetched):
            release.fetch_components(SimpleNamespace(component_cache=cache, next_engine="next.zip"))
            checked_digitalis.assert_called_once_with({}, {}, ("manager", "a" * 40))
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

    def test_community_interface_falls_back_to_the_newest_release_that_fits(self):
        name, repo = "community_flutter", "ModAVD/ModAVD-FlutterUI"
        published = [{"tag_name": tag, "prerelease": "-" in tag} for tag in
                     ("v0.61.1-flutterui.1", "v1.0.1", "v1.0.2", "v1.1.0", "package-linux-x64-v0.64.0")] + [{"tag_name": "v2.0.0", "draft": True}]
        asked = []

        def misfit(bad):
            def answer(key, pin):
                asked.append(pin["tag"])
                self.assertEqual((key, pin["repo"]), (name, repo))
                return bad.get(pin["tag"], "")
            return answer
        self.assertEqual(pins.usable_community(name, repo, published, misfit({})), {"repo": repo, "tag": "v1.1.0"})
        self.assertEqual(asked, ["v1.1.0"])   # nothing older is downloaded when the latest fits
        asked.clear()
        self.assertEqual(pins.usable_community(name, repo, published, misfit({"v1.1.0": "lacks ModAVD.exe", "v1.0.2": "no LICENSE"})),
                         {"repo": repo, "tag": "v1.0.1", "latest": "v1.1.0", "unusable": "lacks ModAVD.exe"})
        self.assertEqual(asked, ["v1.1.0", "v1.0.2", "v1.0.1"])
        with self.assertRaisesRegex(ValueError, "none of its 4 releases can go into the full package; the latest: broken"):
            pins.usable_community(name, repo, published, lambda *_: "broken")
        with self.assertRaisesRegex(ValueError, "API unavailable"):   # not knowing is no reason to take an older one
            pins.usable_community(name, repo, published, mock.Mock(side_effect=ValueError("API unavailable")))

    def test_resolve_asks_only_about_community_interfaces_that_are_not_fixed(self):
        policy, tags = pins.load_pins(), {name: pin["tag"] for name, pin in self.data["components"].items()}
        policy["components"]["community_nuxtui"]["tag"] = tags["community_nuxtui"]
        by_repo = {pin["repo"]: [{"tag_name": tags[name]}] for name, pin in policy["components"].items()}
        by_repo["ModAVD/ModAVD-FlutterUI"].append({"tag_name": "v99.0.0"})
        misfit = mock.Mock(side_effect=lambda name, pin: "other layout" if pin["tag"] == "v99.0.0" else "")
        with mock.patch.object(pins, "release_list", side_effect=by_repo.__getitem__), mock.patch.object(pins, "published_assets"), \
                mock.patch.object(pins, "manager_platforms"), mock.patch.object(pins, "github_tag_commit", return_value="a" * 40):
            got = pins.resolve(policy, "1.0.0", misfit)["components"]
        self.assertEqual(set(got), set(pins.REPOSITORIES))
        self.assertEqual([call.args[0] for call in misfit.call_args_list], ["community_flutter"] * 2)
        self.assertEqual(got["community_flutter"], {"repo": "ModAVD/ModAVD-FlutterUI", "tag": tags["community_flutter"], "commit": "a" * 40,
                                                    "latest": "v99.0.0", "unusable": "other layout"})
        self.assertNotIn("unusable", got["community_nuxtui"])
        self.data["components"]["manager"].update(latest="v99.0.0", unusable="x")
        with self.assertRaisesRegex(ValueError, "only a community interface"):
            pins.parse_resolved(self.data)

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
            imported = args.output
            args.components_dir = None
            args.resolved_components = imported
            args.output = path
            release.resolve_components_command(args)
            pins.write_resolution(imported, self.data)
            with self.assertRaisesRegex(ValueError, "existing component resolution differs"):
                release.resolve_components_command(args)
            self.assertEqual(path.read_bytes(), second)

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
        self.record(cache, "0.56.1", "1.2.0")
        args = SimpleNamespace(components_dir=cache, repository=root)
        with mock.patch.object(pins, "published_assets", side_effect=AssertionError("offline network call")):
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                sources = release.collect_sources(args, "0.56.1", "v1.0.0")
            self.assertIn("published platforms: not verified (offline); packaging win-x64", stdout.getvalue())
            names = sorted(pins.manager_asset("v1.2.0", p) for p in ("win-x64", "linux-x64"))
            save_file(cache, "manager/v1.2.0/SHA256SUMS.txt",
                      "".join(f"{'0' * 64}  {n}\n" for n in names).encode())
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                release.collect_sources(args, "0.56.1", "v1.0.0")
            self.assertIn("manager v1.0.0 -> v1.2.0; published platforms: win-x64, linux-x64; packaging win-x64",
                          stdout.getvalue())
        name, repo, head, prefix, version, previous_pin = next(row for row in sources if row[0] == "ModAVDManager")
        self.assertEqual((name, version, previous_pin), ("ModAVDManager", "1.2.0", "v1.0.0"))
        items, _ = release.new_fragments(repo, head, prefix, version, previous_pin=previous_pin)
        self.assertEqual([row[2] for row in items], ["Intermediate fix", "New fix"])

    def test_no_component_record_does_not_infer_from_policy(self):
        with mock.patch.object(release, "git", return_value="") as git:
            with self.assertRaisesRegex(ValueError, "missing 1.0.0.components.json"):
                release.previous_component_records(self.root, "v1.0.0")
            git.assert_called_once_with(self.root, "ls-tree", "v1.0.0", "--", "release/1.0.0.components.json")

    def test_components_held_back_warn_and_do_not_list_backward_changelog(self):
        cache = self.root / "cache"
        root = self.root / "modavd"
        init(root)
        previous = json.loads(json.dumps(self.data))
        previous["version"] = "0.54.1"
        previous["components"]["manager"]["tag"] = "v0.54.1"
        previous["components"]["launcher"]["tag"] = "v1.8.0"
        self.data["components"]["launcher"]["latest"] = "v1.8.0"
        save_file(root, "release/0.54.1.components.json", json.dumps(previous).encode())
        commit(root, "old package")
        fixture_git(root, "tag", "v0.54.1")
        self.record(cache)
        for name, pin in self.data["components"].items():
            if name not in pins.EXTERNAL_COMPONENTS and name != "launcher":
                repo = cache / ".sources" / name / pin["tag"]
                init(repo)
                save_file(repo, "README", b"real sources")
                actual = commit(repo, "sources")
                fixture_git(repo, "tag", pin["tag"])
                self.data["components"][name]["commit"] = actual
                previous["components"][name]["commit"] = actual
                if name == "manager":
                    fixture_git(repo, "tag", "v0.54.1")
        save_file(root, "release/0.54.1.components.json", json.dumps(previous).encode())
        commit(root, "with actual fixture commits")
        fixture_git(root, "tag", "-f", "v0.54.1")
        self.record(cache)
        changelog = self.root / "changelog.json"
        release.save(changelog, [])
        args = SimpleNamespace(components_dir=cache, repository=root, version="1.0.0", build="0.53.0",
                               changelog=changelog, note=None, min_automas="5.9.0-beta.1")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            release.collect_command(args)
        self.assertIn("WARNING: ModAVDLauncher: 暂缓在 v1.7.8", out.getvalue())
        fields = release.text_fields("1.0.0", "0.53.0", "37.2.10", changelog)
        self.assertIn("暂缓在 [v1.7.8](", fields["COMPONENT_UPDATES"])
        self.assertIn("held at [v1.7.8](", fields["COMPONENT_UPDATES_EN"])
        self.assertNotIn("v1.8.0 → v1.7.8", fields["COMPONENT_UPDATES"])

    def test_component_only_version_without_fragments_keeps_machine_changes_valid(self):
        changelog = self.root / "changelog.json"
        release.save(changelog, [])
        updates = {"installerx": {"from": "26.08", "to": "26.09", "items": {}}}
        entry = release.collect_changelog(changelog, "1.0.0", "0.53.0", {}, min_automas="5.9.0-beta.1",
                                          component_updates=updates)
        self.assertEqual(entry["changes"], {release.NOTE_CATEGORY: ["本版只有组件更新"]})
        fields = release.text_fields("1.0.0", "0.53.0", "37.2.10", changelog)
        self.assertIn("This release only updates components", fields["CHANGES_EN"])
        self.assertIn("26.08 → [26.09](", fields["COMPONENT_UPDATES"])
        self.assertNotIn("本版只有组件更新", fields["COMPONENT_UPDATES"])
        release.checks.check_announcement(release.render_notes({**fields, **release.SAMPLE_ASSETS}))

    def test_rerun_replaces_component_only_auto_note_but_preserves_manual_note(self):
        log = self.root / "rerun.json"
        release.save(log, [])
        updates = {"installerx": {"from": "26.08", "to": "26.09", "items": {}}}
        first = release.collect_changelog(log, "1.0.0", "0.53.0", {}, min_automas="5.9.0-beta.1",
                                          component_updates=updates)
        self.assertEqual(release.collect_changelog(log, "1.0.0", "0.53.0", {}, component_updates=updates), first)
        with self.assertRaisesRegex(ValueError, "Nothing to announce"):
            release.collect_changelog(log, "1.0.0", "0.53.0", {})
        # Simulate retaining hand-written notes alongside a previously generated line.
        first["changes"][release.NOTE_CATEGORY].append("手写说明")
        first["changes_en"]["Notes"].append("Hand-written note")
        release.save(log, [first])
        rerun = release.collect_changelog(log, "1.0.0", "0.53.0", {"修复": [("修复开机", "Fix startup")]},
                                          component_updates=updates)
        self.assertEqual(rerun["changes"], {"修复": ["修复开机"], release.NOTE_CATEGORY: ["手写说明"]})
        self.assertEqual(rerun["changes_en"], {"Fixed": ["Fix startup"], "Notes": ["Hand-written note"]})
        rendered = release.render_notes({**release.text_fields("1.0.0", "0.53.0", "37.2.10", log),
                                         **release.SAMPLE_ASSETS})
        self.assertIn("Fix startup", rendered)
        self.assertNotIn("This release only updates components", rendered)

    def test_english_component_only_section_has_one_blank_line_after_intro(self):
        log = self.root / "component-only-layout.json"
        release.save(log, [])
        updates = {"launcher": {"from": "v1.3.0", "to": "v1.4.0", "items": {"修复": [0]}}}
        release.collect_changelog(log, "1.0.0", "0.53.0", {"修复": [("修复菜单", "Fix the menu")]},
                                  min_automas="5.9.0-beta.1", component_updates=updates)
        rendered = release.render_notes({**release.text_fields("1.0.0", "0.53.0", "37.2.10", log),
                                         **release.SAMPLE_ASSETS})
        self.assertIn("(https://modavd.github.io/en/).\n\n## Component updates\n\n", rendered)
        self.assertIn("Fix the menu", rendered)

    def test_collection_uses_selected_manager_and_preserves_lookup_errors(self):
        path = self.record(self.root)
        args = SimpleNamespace(component_cache=self.root, resolved_components=path)
        with (mock.patch.object(pins, "source_checkout") as source,
              mock.patch.object(pins, "published_assets") as published):
            with self.assertRaisesRegex(ValueError, "expected 0.54.1"):
                release.collect_sources(args, "0.54.1", None)
            published.assert_not_called()
            published.side_effect = ValueError("API rate limit (HTTP 429)")
            with self.assertRaisesRegex(ValueError, "^API rate limit .*429\\)$"):
                release.collect_sources(args, "1.0.0", None)
            published.side_effect = None
            published.return_value = {"SHA256SUMS.txt"}
            with self.assertRaisesRegex(ValueError, "lacks ModAVDManager-1.0.0-win-x64.zip$"):
                release.collect_sources(args, "1.0.0", None)
            source.assert_not_called()
        with mock.patch.object(pins, "release_list", side_effect=ValueError("API unavailable")):
            with self.assertRaisesRegex(ValueError, "^API unavailable$"):
                pins.resolve(pins.load_pins(), "1.0.0", None)
        with mock.patch.object(pins, "release_list", return_value=[{"tag_name": "v0.54.1"}]), \
                mock.patch.object(pins, "published_assets", return_value=set()):
            with self.assertRaisesRegex(ValueError, "lacks ModAVDManager-0.54.1-win-x64.zip"):
                pins.resolve(pins.load_pins(), "1.0.0", None)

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
        self.assertIn("v1.2.0 → [v1.7.8](", upper)
        self.assertIn("新增 [v1.0.0](", upper)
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

    def test_community_updates_say_they_are_only_in_the_full_package(self):
        dest = self.root / "changelog.json"
        release.save(dest, [])
        updates = {"launcher": {"from": "v1.2.0", "to": "v1.7.8", "items": {}},
                   "community_flutter": {"from": "v0.55.0-flutterui.4", "to": "v0.60.0-flutterui.1", "items": {}}}
        release.collect_changelog(dest, "1.0.0", 41, {"修复": [("主仓修复", "Product fix")]}, component_updates=updates)
        text = release.render_notes({**release.text_fields("1.0.0", 41, "37.2.10", dest), **release.SAMPLE_ASSETS})
        machine, upper = text.split(release.checks.SEPARATOR)[0].split("\n", 1)
        self.assertRegex(upper, r"- \*\*社区 FlutterUI v0\.55\.0-flutterui\.4 → \[v0\.60\.0-flutterui\.1\]\(\S+\)\*\*（只在 full 包里）\n")
        self.assertRegex(text, r"- \*\*Community FlutterUI .*\*\* \(only in the -full package\)\n")
        self.assertEqual(text.count("（只在 full 包里）"), 1)
        self.assertNotIn("full", machine)
        release.checks.check_announcement(text, "v1.0.0", 41)

    def test_community_registry(self):
        """What the other tools rely on: release-chain.ps1 knows them by the prefix, the archive names by the repository."""
        self.assertLessEqual(pins.FIRST_COMMUNITY, set(pins.COMMUNITY))
        targets = [n for ui in pins.COMMUNITY.values() for n in ui["files"]]
        self.assertEqual(len(targets), len(set(targets)))
        for name, ui in pins.COMMUNITY.items():
            self.assertTrue(name.startswith("community_"))
            self.assertIn(f"LICENSES/{ui['repository']}-NOTICE.txt", ui["files"])
            self.assertTrue((PUBREL / "config" / f"notice-{name.replace('_', '-')}.txt").is_file())
        self.assertEqual(pins.required_names("community_nuxtui", "v0.45.0-nuxtui.3"), ("ModAVD-NuxtUI-0.45.0-nuxtui.3-win-x64.zip",))
        with mock.patch.dict(pins.COMMUNITY, community_third=pins.COMMUNITY["community_nuxtui"]), \
                mock.patch.dict(pins.REPOSITORIES, community_third="ModAVD-ThirdUI"):
            pins.parse_resolved(self.data)   # frozen before the third one was registered
            with self.assertRaisesRegex(ValueError, "components.json: missing community_third"):
                pins.load_pins()
            del self.data["components"]["community_nuxtui"]
            with self.assertRaisesRegex(ValueError, "missing or unknown names"):
                pins.parse_resolved(self.data, historical=True)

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
                 for name in ("manager", "extras", "ime", "launcher", "bridge", "kernelsu", "digitalis")}
        repos.update({name: {"source_checkout": str(source), "source_commit": rev}
                      for name in ("community", "community_flutter")})
        # Project license comes from the recorded package checkout.
        repos["modavd"] = {"repo": str(release.REPO), "commit": release.git(release.REPO, "rev-parse", "HEAD")}
        summary = release.own_sources(out, out, repos)
        import tarfile
        with tarfile.open(out / summary["file"], "r:xz") as archive:
            for folder in ("ModAVDManager", "ModAVDBridge", "ModAVDKernelSU", "ModAVDDigitalis", "ModAVD-NuxtUI", "ModAVD-FlutterUI"):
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
               "ime": {"version_code": 10100}, "bridge_next": {}}
        for path in release.MODAVD_FILES.values():
            save_file(tree, path, path.encode())
        # The same entry point stages a previously authenticated Digitalis ZIP in Windows Next packages.
        meta = {"manifest": {"url": "https://github.com/DigitalisX64/manifest", "commit": "a" * 40},
                "superproject": {"url": "https://android.googlesource.com/platform/superproject", "commit": "b" * 40}}
        meta["projects"] = {"translator": meta["manifest"]}
        member = "system/lib64/libberberis_arm64.so"
        runner = "system/bin/berberis_program_runner_binfmt_misc_arm64"
        content = b"fixture"
        sums = b"".join(f"{hashlib.sha256(content).hexdigest()}  {n}\n".encode() for n in (member, runner))
        selected = records["digitalis"]
        name, check = pins.required_names("digitalis", selected["tag"])
        folder = cache / "digitalis" / selected["tag"]
        folder.mkdir(parents=True)
        with zipfile.ZipFile(folder / name, "w") as archive:
            for n, data in {"SHA256SUMS": sums, member: content, runner: content, "LICENSE": b"license", "NOTICE": b"notice",
                            "MANIFEST.txt": b"fixture", "SOURCES.json": json.dumps(meta).encode()}.items():
                archive.writestr(n, data)
        save_file(folder, check, f"{release.sha(folder / name)}  {name}\n".encode())
        assets["digitalis"] = pins.ensure_assets(cache, "digitalis", selected, offline=True)
        with mock.patch.object(release, "git", return_value="package ksu"):
            own["digitalis"] = {**release.inspect_digitalis(assets["digitalis"], selected, ("fixture-manager", "e" * 40)),
                                "tag": selected["tag"]}
        release.stage_component_files(SimpleNamespace(next_only=False), own, tree, assets)
        self.assertEqual((tree / "components/modavd-ime.apk").read_bytes(), b"modavd-ime.apk")
        self.assertFalse((tree / release.NEXT_BRIDGE_DIR).exists())
        self.assertTrue((tree / "sdk/emulator/resources/modavd/modavd-prefetch").is_file())
        components = release.component_manifest(tree, own, records)
        # Selected and frozen like the others, but not a part of the package (ModAVD#781).
        self.assertLess(pins.FIRST_COMMUNITY, set(records))
        self.assertEqual(set(records) - set(components), {"kernelsu", *pins.FIRST_COMMUNITY})
        self.assertEqual(len(components["digitalis"]["files"]), 7)
        self.assertEqual(components["digitalis"]["files"][release.digitalis.DIRECTORY + "/" + member]["sha256"],
                         hashlib.sha256(content).hexdigest())
        self.assertEqual(components["launcher"]["version_code"], 4)
        self.assertEqual(components["ime"]["version"], "1.1.0")
        release.write_manifest(tree, {"version": "0.55.0", "build": "0.53.0", "upstream": "36.5.0",
                                      "min_automas": None, "components": components})
        manifest = release.load(tree / release.MANIFEST)
        self.assertEqual(manifest["components"]["ime"]["files"]["components/modavd-ime.apk"],
                         manifest["files"]["components/modavd-ime.apk"])
        release.checks.check_manifest(tree)
        digitalis = manifest["components"]["digitalis"]
        sums_path = release.digitalis.DIRECTORY + "/SHA256SUMS"
        self.assertEqual(digitalis["version"], selected["tag"].removeprefix("v"))
        self.assertEqual(digitalis["files"][sums_path]["sha256"], hashlib.sha256(sums).hexdigest())
        missing = dict(digitalis["files"])
        del missing[sums_path]
        package = dict(manifest["files"])
        del package[sums_path]
        with self.assertRaisesRegex(ValueError, "SHA256SUMS hash"):
            release.checks.check_component_manifest(
                {**manifest["components"], "digitalis": {**digitalis, "files": missing}}, package)
        bad = dict(manifest["components"])
        del bad["digitalis"]
        with self.assertRaisesRegex(ValueError, "must own exactly"):
            release.checks.check_component_manifest(bad, manifest["files"])
        # Up to 0.59.0 the one package listed both community interfaces; that form still passes, no other does.
        def listed(*names):
            files = {f"{n}.exe": {"size": 1, "sha256": "0" * 64} for n in names}
            release.checks.check_component_manifest(
                {**manifest["components"], **{n: {"repo": "ModAVD/ModAVD-UI", "version": "0.55.0-flutterui.4",
                                                  "files": {f"{n}.exe": files[f"{n}.exe"]}} for n in names}},
                {**manifest["files"], **files})
        listed("community_nuxtui", "community_flutter")
        for names in (["community_nuxtui"], ["community_flutter"], ["community_nuxtui", "community_flutter", "community_third"]):
            with self.subTest(names=names), self.assertRaisesRegex(ValueError, "component names differ"):
                listed(*names)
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
        self.data["version"] = data["version"] = "0.56.1"
        gh.file_bytes.return_value = json.dumps(self.data).encode()
        resolved = ci.release_component_record(gh, "ModAVD/ModAVD", "0.56.1", "b" * 40, data)
        self.assertEqual(resolved, self.data)
        gh.file_bytes.assert_called_once_with("ModAVD/ModAVD", "release/0.56.1.components.json", "b" * 40)
        data["components"]["launcher"] = "v9.9.9"
        with self.assertRaisesRegex(ValueError, "differs from"):
            ci.release_component_record(gh, "ModAVD/ModAVD", "0.56.1", "b" * 40, data)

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
