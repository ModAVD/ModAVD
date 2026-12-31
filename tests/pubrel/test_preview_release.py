"""Publishing a preview against a GitHub that is not there. The packages are small ZIPs, 7-Zip is the real one."""
import contextlib
import hashlib
import io
import itertools
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[2]
PUBREL = ROOT / "tools/pubrel"
sys.path[:0] = [str(PUBREL), str(ROOT / "scripts")]
import checks
import draft_release as draft
import preview_release as preview
import release_ci as ci
import release_records as records
import release_tools as release

BASE, VERSION, CONTENT, MAIN = "0.62.0", "0.62.0-beta.1", "c" * 40, "d" * 40
NAMES = records.release_files(BASE, records.release_packages(BASE))
MANIFEST = json.dumps({"schema": 1, "version": f"v{BASE}", "build": "0.53.0", "engine_next": {"version": BASE}, "files": {}}, indent=2).replace("\n", "\r\n")
SERIES = [{"repo": repo, "dir": f"engine/{name}/1", "base": str(i) * 40, "patches": 2} for i, (name, repo) in enumerate(release.NEXT_PATCH_REPOS.items(), 1)]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def zipped(files):
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return raw.getvalue()


def package_files(more=(), channel=True):
    return {"modavd-manifest.json": MANIFEST, "说明.txt": "说明" * 50, "tools/modavd.exe": b"MZ" + b"\0" * 5000 + (b"updateChannel" if channel else b""),
            "sdk/emulator/a.bin": bytes(range(256)) * 40, **dict(more)}


def notes_of(files):
    changes = {f"v0.{62 - n}.0": {"修复": [f"第 {n} 版修好了 (#5)"]} for n in range(3)}
    machine = {"version": f"v{BASE}", "build": "0.53.0", "upstream": "0.62.0", "min_automas": "5.9.0", "min_updater": "0.54.0", "next_only": True, "changes": changes}
    rows = "\n".join(f"| `{name}` | {len(data):,} 字节 | `{sha(data)}` |" for name, data in files.items())
    fields = {"MACHINE": checks.machine_line(machine), "VERSION": BASE, "PRODUCT_CHANGES": "\n\n## 更新内容\n\n- 修好了", "COMPONENT_UPDATES": "",
              "CHANGES_EN": "", "COMPONENT_UPDATES_EN": "", "PACKAGE_ROWS": rows, "SOURCE_COUNT": "1", "SOURCE_BYTES": "1"}
    return release.render_notes(fields)


class Hub:
    """GitHub, with the finished packaging run 77 of 0.62.0 and its open release PR"""

    def __init__(self, channel=True, reuse=None):
        common = package_files(channel=channel)
        self.files = dict(zip(NAMES, (zipped(common), zipped({**common, "ui/community.exe": b"ui"}), zipped({"sources/SOURCES.txt": b"next-v0.62.0"}))))
        kind = {p["file"]: {"platform": p["platform"], "full": p["full"]} for p in records.release_packages(BASE)}
        assets = {n: {"bytes": len(d), "sha256": sha(d), **kind.get(n, {})} for n, d in self.files.items()}
        self.built = {"version": BASE, "content": CONTENT, "tools": MAIN, "run_id": "77", "run_attempt": "1"}
        self.recorded = {"release-assets.json": json.dumps(assets), "release-notes.md": notes_of(self.files), "logs/built-from.json": self.built,
                         "SHA256SUMS.txt": "".join(f"{sha(d)}  {n}\n" for n, d in self.files.items()),
                         "snapshot.json": json.dumps({"engine_next": {"version": BASE, "series": SERIES, "reuse": reuse}, "window": {}})}
        self.run = {"id": 77, "run_attempt": 1, "run_started_at": "2027-01-01T10:00:00Z", "repository": {"full_name": preview.REPO}, "html_url": "https://example.invalid/77",
                    "head_repository": {"full_name": preview.REPO}, "path": ".github/workflows/package-windows.yml", "event": "workflow_dispatch",
                    "head_branch": "main", "status": "completed", "conclusion": "success", "head_sha": MAIN}
        self.pull = {"number": 5, "body": "x\nPackage-Run: 77\n"}
        self.refs = {"tags/v0.61.0": "a" * 40, "heads/release-prep/0.62.0": CONTENT}
        self.workflows, self.patches, self.public_sources = set(preview.MIRROR), 2, True
        self.releases, self.latest, self.sent, self.mirror = [], "v0.61.0", [], "success"
        self.tagging = lambda: None

    def zip_of(self, name):
        if name == f"ModAVD-{BASE}-records":
            return zipped({n: json.dumps(d) if isinstance(d, dict) else d for n, d in self.recorded.items()})
        return next(zipped({n: d}) for n, d in self.files.items() if Path(n).stem == name)

    def download(self, artifact, target):
        target.write_bytes(self.zip_of(artifact["name"]))

    def create(self, *args, **_):
        assert args[:3] == ("release", "create", f"v{VERSION}") and {"--draft", "--prerelease"} <= set(args), args
        at = args.index("--notes-file")
        self.uploaded = {Path(p).name: Path(p).read_bytes() for p in args[at + 2:]}
        self.releases.append({"id": 9, "tag_name": f"v{VERSION}", "draft": True, "prerelease": True, "name": args[args.index("--title") + 1],
                              "body": Path(args[at + 1]).read_text(encoding="utf-8").replace("\n", "\r\n"), "html_url": "https://example.invalid/9",
                              "assets": [{"name": n, "size": len(d), "digest": "sha256:" + sha(d)} for n, d in self.uploaded.items()]})
        return b""


class Client(preview.steps.GitHub):
    hub = None

    def __init__(self, token):
        self.token = token
        assert token in ("actions", "app"), token

    def get(self, path):
        hub, path = self.hub, path.removeprefix(f"repos/{preview.REPO}/")
        if path == "actions/runs/77":
            return hub.run
        if path == "actions/runs/77/artifacts?per_page=100":
            return {"artifacts": [{"id": 1, "name": n, "created_at": "2027-01-01T10:09:00Z", "expired": False, "digest": "sha256:" + "0" * 64}
                                  for n in (f"ModAVD-{BASE}-records", *(Path(f).stem for f in NAMES))]}
        if path.startswith("contents/patches/engine/"):
            return [{"name": f"{i}.patch"} for i in range(hub.patches)] + [{"name": "README.md"}]
        if path == "releases/9" and self.token == "app":
            return hub.releases[0]
        if path == "releases/latest":
            return {"tag_name": hub.latest}
        if path.startswith("actions/workflows/"):
            name = path.split("/")[2]
            return {"workflow_runs": [{"id": 90, "head_branch": f"v{VERSION}", "status": "completed", "conclusion": hub.mirror, "html_url": f"https://example.invalid/{name}"}]
                    if hub.releases and not hub.releases[0]["draft"] else []}
        raise AssertionError(path)

    def pages(self, path):
        if path.endswith("/releases"):
            return self.hub.releases
        assert path.endswith("pulls?state=open&head=ModAVD:release-prep/0.62.0&base=release/0.62"), path
        return [self.hub.pull] if self.hub.pull else []

    def ref_commit(self, repo, ref):
        return self.hub.refs.get(ref, "")

    def commit_tree(self, repo, commit):
        if not self.hub.public_sources:
            raise ci.NotFound(commit)
        return "t" * 40

    def compare_status(self, repo, base, head):
        at = self.hub.refs[f"heads/{head}"]
        return "identical" if at == base else "diverged"

    def file_bytes(self, repo, path, ref):
        return b"x" if Path(path).name in self.hub.workflows else None

    def release_by_tag(self, repo, tag):
        return next((r for r in self.hub.releases if r["tag_name"] == tag and not r["draft"]), None)

    def send(self, method, path, body):
        hub, path = self.hub, path.removeprefix(f"repos/{preview.REPO}/")
        assert self.token == "app", "GITHUB_TOKEN cannot write"
        hub.sent.append((method, path))
        if (method, path) == ("POST", "git/refs"):
            hub.refs[body["ref"].removeprefix("refs/")] = body["sha"]
            hub.tagging()
            return {"object": {"sha": body["sha"]}}
        assert (method, path) == ("PATCH", "releases/9") and hub.refs[f"tags/v{VERSION}"], path
        assert body == {"tag_name": f"v{VERSION}", "draft": False, "prerelease": True, "make_latest": "false"}, body
        hub.releases[0].update(draft=False, prerelease=True)


class Preview(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def use(self, **options):
        self.hub, clock = Hub(**options), itertools.count(0, 60)
        for patcher in (mock.patch.object(Client, "hub", self.hub), mock.patch.object(preview.package, "download", self.hub.download),
                        mock.patch.object(preview.package, "check_records"), mock.patch.object(draft, "gh", self.hub.create),
                        mock.patch.object(draft.ci, "api", lambda _: self.hub.releases),
                        mock.patch.object(release, "release_tags", lambda _: {"v0.60.0": ((0, 60, 0), "9" * 40), "v0.61.0": ((0, 61, 0), "a" * 40)}),
                        mock.patch.object(preview.steps, "time", SimpleNamespace(sleep=lambda _: None, monotonic=lambda: next(clock))),
                        mock.patch.dict(os.environ, {"GH_TOKEN": "actions", "RELEASE_TOKEN": "app", "GITHUB_STEP_SUMMARY": str(self.root / "summary.md")})):
            patcher.start()
            self.addCleanup(patcher.stop)
        return self.hub

    def call(self, *args, fails=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = preview.main(args, connect=Client)
        self.said = out.getvalue()
        self.assertEqual(code, 1 if fails else 0, self.said)
        if fails:
            self.assertRegex(self.said, fails)

    def make(self, *more, version=VERSION, **options):
        folder, output = self.root / f"work-{len(list(self.root.iterdir()))}", self.root / "output.txt"
        output.unlink(missing_ok=True)
        self.call("make", f"--version={version}", "--repository", ".", "--folder", str(folder), "--output", str(output), *more, **options)
        self.folder = folder
        if output.is_file():
            self.plan = output.read_text(encoding="utf-8").strip().removeprefix("plan=")

    def publish(self, **options):
        with mock.patch.dict(os.environ, {"PLAN": self.plan}):
            self.call("publish", **options)

    def read(self, name, member):
        with zipfile.ZipFile(io.BytesIO(self.hub.uploaded[name])) as archive:
            return archive.read(member)

    def test_from_the_tested_package_to_the_preview(self):
        hub = self.use()
        self.make()
        standard, full, sources = records.release_files(VERSION, records.release_packages(VERSION))
        self.assertEqual(set(hub.uploaded), {standard, full, sources, "SHA256SUMS.txt"})
        self.assertEqual(hub.uploaded[sources], hub.files[NAMES[2]], "the sources are the same file")
        for old, new in zip(NAMES[:2], (standard, full)):
            before, after = (preview.compare.members(io_path(self.root, data)) for data in (hub.files[old], hub.uploaded[new]))
            self.assertEqual(preview.compare.differences(after, before), ["different  modavd-manifest.json"])
            self.assertEqual(self.read(new, "modavd-manifest.json").decode(), MANIFEST.replace(f'"v{BASE}"', f'"v{VERSION}"'))
        self.assertEqual([(m, p) for m, p in hub.sent], [], "nothing but the draft before the approval")

        notes = hub.releases[0]["body"].replace("\r\n", "\n")
        machine = json.loads(notes.split("\n")[0].removeprefix(checks.MACHINE_PREFIX).removesuffix(" -->"))
        self.assertEqual((machine["version"], list(machine["changes"]), machine["min_updater"]), (f"v{VERSION}", [f"v{VERSION}", "v0.61.0", "v0.60.0"], "0.54.0"))
        upper = notes.split(checks.SEPARATOR)[0]
        self.assertIn(f"ModAVD 模拟器 {VERSION}\n\n**这是 {BASE} 的预览版", upper)
        self.assertNotIn("SHA", upper)
        for name in (standard, full, sources):
            data = hub.uploaded[name]
            self.assertIn(f"| `{name}` | {len(data):,} 字节 | `{sha(data)}` |", notes)
        self.assertIn(f"- `{NAMES[0]}`：`{sha(hub.files[NAMES[0]])}`", notes)
        self.assertIn(f"/blob/v{VERSION}/patches/BASE.md", notes)
        for name, repo in preview.ENGINE_REPOS.items():
            self.assertIn(f"https://github.com/{repo}/commit/", notes)

        self.publish()
        self.assertEqual(hub.sent, [("POST", "git/refs"), ("PATCH", "releases/9")])
        self.assertEqual(hub.refs[f"tags/v{VERSION}"], CONTENT)
        self.assertEqual((hub.releases[0]["draft"], hub.releases[0]["prerelease"]), (False, True))
        self.publish()   # run again: looks, and changes nothing
        self.assertEqual(len(hub.sent), 2)

    def test_reused_engine_needs_no_source_note(self):
        hub = self.use(reuse={"tag": "v0.61.0"})
        self.make()
        self.assertNotIn("正式版发布时才推", hub.releases[0]["body"])

    def test_dry_run_leaves_the_files_and_no_draft(self):
        hub = self.use()
        self.make("--dry-run")
        self.assertEqual(hub.releases, [])
        self.assertEqual(len(list((self.folder / "upload").iterdir())), 4)
        self.assertIn("试跑", (self.root / "summary.md").read_text(encoding="utf-8"))

    def test_which_versions(self):
        hub = self.use()
        for version in ("0.62.0", "0.62.0-beta", "0.62.0-beta.0", "0.62.0-beta.01", "0.62.0-rc.1", "v0.62.0-beta.1"):
            self.make(version=version, fails="X.Y.Z-beta.K")
        for version in ("0.61.0-beta.1", "0.60.5-beta.1"):
            self.make(version=version, fails="v0.61.0 已经发布")
        there = {"id": 1, "name": "x", "html_url": "https://example.invalid/r"}
        hub.releases = [{**there, "tag_name": "v0.62.0-beta.3", "draft": False}, {**there, "tag_name": "v0.62.0-beta.1", "draft": True},
                        {**there, "tag_name": "v0.63.0-beta.9", "draft": False}]
        self.make(version="0.62.0-beta.1", fails="有草稿")
        self.make(version="0.62.0-beta.3", fails="公开了")
        self.make(version="0.62.0-beta.2", fails="已经有 beta.3")
        hub.releases, hub.refs[f"tags/v{VERSION}"] = [], CONTENT
        self.make(fails="tag 已经有了")

    def test_what_the_package_has_to_be(self):
        def refuse(message, change, **options):
            hub = self.use(**options)
            change(hub)
            self.make(fails=message)
            self.assertEqual((hub.releases, hub.sent), ([], []))
        nothing = lambda hub: None
        refuse("还不支持更新通道", nothing, channel=False)
        refuse("要填拼包运行的编号", lambda hub: setattr(hub, "pull", None))
        refuse("conclusion", lambda hub: hub.run.update(conclusion="failure"))
        refuse("head_branch", lambda hub: hub.run.update(head_branch="someone"))
        refuse("对不上", lambda hub: hub.built.update(version="0.62.1"))
        refuse("对不上", lambda hub: hub.built.update(run_id="78"))
        refuse("由管理员推上去", lambda hub: hub.refs.update({"heads/release-prep/0.62.0": "e" * 40}))
        refuse("不会同步到 Mirror 酱", lambda hub: hub.workflows.clear())
        refuse("源码还没公开", lambda hub: setattr(hub, "public_sources", False))
        refuse("有 1 个补丁", lambda hub: setattr(hub, "patches", 1))
        refuse("no ModAVD-0.62.0-win-x64.zip with the recorded", lambda hub: hub.files.update({NAMES[0]: zipped({"a": b"b"})}))
        refuse("应该正好有一处", lambda hub: hub.recorded.update({"release-notes.md": hub.recorded["release-notes.md"].replace("ModAVD Emulator", "ModAVD")}))

    def test_an_engine_version_from_another_place_is_taken_by_its_run(self):
        hub = self.use()
        hub.pull, hub.refs = None, {f"heads/release-prep/{VERSION}": CONTENT}
        self.make("--run=77")
        self.assertEqual(len(hub.releases), 1)
        self.make("--run=x", fails="编号不对")

    def test_nothing_else_may_change_in_a_package(self):
        self.use()
        source, target = self.root / "a.zip", self.root / "b.zip"
        source.write_bytes(self.hub.files[NAMES[0]])
        run = preview.subprocess.run

        def also(argv, **options):
            done = run(argv, **options)
            with zipfile.ZipFile(target, "a") as archive:
                archive.writestr("extra.txt", "x")
            return done
        with mock.patch.object(preview.subprocess, "run", also), self.assertRaisesRegex(ValueError, "不只差"):
            preview.relabel(source, target, BASE, VERSION)
        with self.assertRaisesRegex(ValueError, "有 2 处"):
            preview.preview_manifest(f'{{"version": "v{BASE}", "a": {{"version": "v{BASE}"}}}}'.encode(), BASE, VERSION)

    def test_the_machine_line_stays_within_its_limit(self):
        files = {n: b"x" for n in NAMES}
        text, sized = notes_of(files), {n: (1, sha(b"x")) for n in NAMES}
        new = {n.replace(BASE, VERSION): entry for n, entry in sized.items()}
        with mock.patch.object(checks, "MAX_MACHINE_CHARS", len(text.split("\n")[0])):
            made = preview.preview_notes(text, BASE, VERSION, sized, new, CONTENT, "77", [])
        self.assertIn("v0.61.0", made.split("\n")[0])
        self.assertNotIn("v0.60.0", made.split("\n")[0])

    def test_a_draft_somebody_changed_is_not_published(self):
        changes = {"notes": lambda r: r.update(body=r["body"] + "x"), "name": lambda r: r.update(name="ModAVD"), "prerelease": lambda r: r.update(prerelease=False),
                   "files": lambda r: r["assets"][0].update(digest="sha256:" + "0" * 64)}
        for what, change in changes.items():
            with self.subTest(what):
                hub = self.use()
                self.make()
                change(hub.releases[0])
                self.publish(fails=what)
                self.assertEqual(hub.sent, [])
        hub = self.use()
        self.make()
        hub.tagging = lambda: changes["files"](hub.releases[0])
        self.publish(fails="有人动过它")
        self.assertEqual(hub.sent, [("POST", "git/refs")])

    def test_it_goes_on_where_it_stopped(self):
        hub = self.use()
        self.make()
        hub.refs[f"tags/v{VERSION}"] = CONTENT   # the tag was made, then it stopped
        self.publish()
        self.assertEqual(hub.sent, [("PATCH", "releases/9")])
        hub = self.use()
        self.make()
        hub.mirror = "failure"
        self.publish(fails="Re-run failed jobs")
        hub.mirror = "success"
        self.publish()

    def test_not_after_the_release_and_never_the_latest(self):
        hub = self.use()
        self.make()
        hub.refs["tags/v0.62.0"] = CONTENT
        self.publish(fails="正式版已经有 tag")
        self.assertEqual(hub.sent, [])
        del hub.refs["tags/v0.62.0"]
        hub.refs[f"tags/v{VERSION}"] = "e" * 40
        self.publish(fails="不是 c")
        del hub.refs[f"tags/v{VERSION}"]
        hub.latest = f"v{VERSION}"
        self.publish(fails="Latest")

    def test_real_notes_of_a_release(self):
        """The notes in the repository, so that a change of the template shows here"""
        def assets_of(base):
            path = ROOT / f"release/{base}.assets.json"
            return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        # the last one with the two Windows packages
        newest = max((p for p in (ROOT / "release").glob("*.md") if f"ModAVD-{p.stem}-win-x64-full.zip" in assets_of(p.stem)), key=lambda p: checks.version_key(f"v{p.stem}"))
        base = newest.stem
        assets = assets_of(base)
        names = records.release_files(base, records.release_packages(base))
        before = {n: (assets[n]["bytes"], assets[n]["sha256"]) for n in names}
        files = {n.replace(base, f"{base}-beta.1"): (size + 7, "f" * 64) for n, (size, _) in before.items()}
        made = preview.preview_notes(newest.read_text(encoding="utf-8"), base, f"{base}-beta.1", before, files, CONTENT, "77", [])
        self.assertEqual(made.count("f" * 64), 3)
        self.assertEqual(made.count(checks.SEPARATOR), 1)

    def test_only_a_preview_is_a_pre_release(self):
        for version, marked, right in ((BASE, False, True), (BASE, True, False), (VERSION, True, True), (VERSION, False, False)):
            made = {"name": f"ModAVD {version}", "body": "x", "prerelease": marked, "assets": []}
            self.assertEqual("prerelease" not in draft.differences(made, version, "x", {}), right, (version, marked))

    def test_workflows(self):
        folder = ROOT / ".github/workflows"
        closing, mirror = ((folder / name).read_text(encoding="utf-8") for name in ("close-released-issues.yml", preview.MIRROR[0]))
        self.assertIn("!github.event.release.prerelease", closing)
        self.assertIn("test(\"^ModAVD-.*-(win-x64|mas[0-9]+)\\\\.zip$\")", mirror)   # takes the name of a preview as well
        text = (folder / "preview.yml").read_text(encoding="utf-8")
        make, publish = text.split("\n  publish:\n")
        self.assertNotIn("RELEASE_APP", make)
        self.assertIn("environment: release", publish)


def io_path(folder, data):
    path = Path(folder) / f"{sha(data)}.zip"
    path.write_bytes(data)
    return path


if __name__ == "__main__":
    unittest.main()
