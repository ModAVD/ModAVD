"""Focused failure-path checks. Run with --work pointing to a new task temp dir."""
import argparse
import contextlib
import gzip
import hashlib
import importlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
from types import SimpleNamespace
import unittest
import warnings
from unittest import mock
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[2]
PUBREL = ROOT / "tools/pubrel"
sys.path[:0] = [str(PUBREL), str(ROOT / "scripts")]
import checks
import next_engine_notices as engine_notices
import next_source_closure as next_sources
import privacy
import window_source
import release_tools as release


def collect_fixture(args, component_sources=()):
    """Mock only source selection; these tests exercise changelog policy with explicit tagged fixtures."""
    def sources(namespace, version, previous):
        return [("ModAVD", namespace.repository, "HEAD", "", version, ...), *component_sources]

    with mock.patch.object(release, "collect_sources", side_effect=sources):
        release.collect_command(args)


WORK = None
# Stand-ins for the maintainer's private rules (which never enter this repository): made-up names, so this file
# passes the real rules too.
TEST_RULES = {"rules": {"realname": {"pattern": "Qwerzy|Plonkett", "prefixes": ["Qwerzy", "Plonkett"]}}}


WINDOW_COPYING_FIXTURE = b"synthetic complete COPYING, line 1\nline 2\n"
BRIDGE_SOURCE = {"tag": "v1.2.3", "commit": "b" * 40}


def extend_fixture_notices(*args, **kwargs):
    release.extend_texts(*args, **kwargs, bridge_source=BRIDGE_SOURCE)


def _window_test_registration(version="0.50.0"):
    # Transport-only fixtures use synthetic content. Stage 0 and sources below
    # instead exercise local Git objects and a version-matched registration.
    lock = release.load(release.WINDOW_SOURCE_LOCK)
    lock.update(release_version=version, qemu_copying_sha256=window_source.digest_lf(WINDOW_COPYING_FIXTURE))
    return {"lock": lock}


def window_fixture_notice(names):
    return ("Library,Binaries using the license\nQt," + " ".join("./" + name for name in sorted(names)) + "\n").encode()


def published_window_bundle(path, archive, manifest, *, version=None, window=None, extra=None, runtime=None):
    """Stand-in for a published bundle ZIP: its modavd-manifest.json and sdk/emulator/window/ part only."""
    raw = Path(manifest).read_bytes()
    descriptor = json.loads(raw)
    with zipfile.ZipFile(archive) as z:
        members = {checks.WINDOW_PREFIX + name: z.read(name) for name in descriptor["files"]}
    members[checks.WINDOW_PREFIX + checks.WINDOW_DESCRIPTOR] = raw if runtime is None else runtime
    files = {n: {"size": len(b), "sha256": hashlib.sha256(b).hexdigest()} for n, b in members.items()}
    files.update(extra or {})
    shipped = {"schema": 1, "version": version or "v" + descriptor["version"], "files": files,
               "window": window or {"file": checks.WINDOW_PATH, **descriptor["files"]["fishtank.exe"]}}
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(release.MANIFEST, json.dumps(shipped))
        for name, body in members.items():
            z.writestr(name, body)


def fixture_commit(repo, files):
    repo.mkdir(parents=True, exist_ok=True)
    def run(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], stderr=subprocess.PIPE).decode().strip()
    if not (repo / ".git").is_dir():
        run("init", "-q")
        run("config", "core.autocrlf", "false")
    for name, data in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    run("add", "--", *files.keys())
    run("-c", "user.name=Window Fixture", "-c", "user.email=window-fixture@users.noreply.github.com",
        "-c", "commit.gpgsign=false", "commit", "-qm", "offline window provenance fixture")
    return run("rev-parse", "HEAD"), run("rev-parse", "HEAD^{tree}")


def synthetic_window_source_baseline(root):
    """Exercise real ZIP, CLI and Git validation, using only synthetic source objects and payload bytes."""
    fixture, baseline, source = root / "tool", root / "baseline", root / "window-source"
    for name in ("tools/local.ps1", "tools/pubrel/release-chain.ps1", "tools/pubrel/release.ps1", "tools/pubrel/release_tools.py",
                 "tools/pubrel/config/qemu-img.exe.manifest",
                 "tools/pubrel/config/source-projects.txt", "tools/pubrel/config/components.json", "tools/pubrel/config/package-inputs.json", "tools/pubrel/component_pins.py", "tools/pubrel/release_records.py",
                 "tools/pubrel/digitalis_component.py", "tools/pubrel/next_engine_notices.py",
                 "scripts/window_source.py",
                 "scripts/checks.py", "scripts/privacy.py", "scripts/privacy-allowlist.json", "scripts/launcher_compat.py", "manifests/window.xml", "patches/BASE.md",
                 "patches/series.json", "tools/build/window-source-lock.json", "tools/build/window-runtime-files.txt"):
        target = fixture / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(release.REPO / name, target)
    manifest_path = fixture / "manifests/window.xml"
    manifest_xml = ET.parse(manifest_path).getroot()
    projects = {p.get("path"): p for p in manifest_xml.findall("project")}
    lock_path = fixture / "tools/build/window-source-lock.json"
    lock = release.load(lock_path)
    lock.update(release_version="1.0.0", qemu_copying_sha256=window_source.digest_lf(WINDOW_COPYING_FIXTURE))
    series_file = fixture / "patches/series.json"
    series = release.load(series_file)
    for record in lock["projects"]:
        path = record["path"]
        if path not in window_source.PATCH_ROOTS:
            continue
        files = {"fixture.txt": ("synthetic " + path).encode()}
        if path == window_source.QEMU:
            files["COPYING"] = WINDOW_COPYING_FIXTURE
        record["commit"], record["tree"] = fixture_commit(source / path, files)
        # Bind the public fixture's patched projects to the same synthetic commits
        # as the lock and checkout, not to the shipping manifest's real revisions.
        projects[path].set("revision", record["commit"])
        registered = next(entry for entry in series if entry["dir"] == record["patch_group"])
        family = window_source.PATCH_ROOTS[path]
        if family == "crashpad":
            record["reuse"] = {"from_release": "0.53.0", "no_new_patches": True}
        else:
            record.pop("reuse", None)
            record["patch_group"] = f"window/{family}/{lock['release_version']}"
            registered["dir"] = record["patch_group"]
        registered["tree"] = record["tree"]
        (fixture / "patches" / record["patch_group"]).mkdir(parents=True)
    manifest = ET.tostring(manifest_xml, encoding="utf-8", xml_declaration=True)
    manifest_path.write_bytes(manifest)
    lock["manifest_commit"], _ = fixture_commit(source / ".repo/manifests", {"manifests/window.xml": manifest})
    lock["manifest_sha256"] = window_source.digest_lf(manifest)
    release.save(lock_path, lock)
    release.save(series_file, series)
    (baseline / "source").mkdir(parents=True)
    (fixture / "tools/pubrel/config").mkdir(exist_ok=True)
    (fixture / "release").mkdir()
    frozen = {}
    for module in release.WINDOW_QT_MODULES:
        name = f"{module}-everywhere-src-6.5.3.tar.xz"
        path = baseline / "source" / name
        path.write_bytes(("local synthetic source fixture: " + name).encode())
        frozen[name] = release.sha(path)
    sources = baseline / "source/SOURCES.txt"
    sources.write_text("Synthetic source inventory\n", encoding="utf8")
    frozen[sources.name] = release.sha(sources)
    sums = "".join(f"{value}  {name}\n" for name, value in sorted(frozen.items()))
    for path in (baseline / "SHA256SUMS-sources.txt", fixture / "release/0.53.0.sources.SHA256SUMS.txt",
                 fixture / "tools/pubrel/config/mas30.SHA256SUMS.txt"):
        path.write_text(sums, encoding="utf-8")
    return fixture, baseline, source, lock


class PullRequestAuthors(unittest.TestCase):
    def test_login_bot_and_failures(self):
        def asked(answer):
            out = io.StringIO()
            with mock.patch.object(release.pins, "run", **answer) as run, contextlib.redirect_stdout(out):
                login = release.pull_request_author("ModAVD/ModAVDManager", 168)
            run.assert_called_once_with("gh", "api", "--hostname", "github.com", "repos/ModAVD/ModAVDManager/pulls/168")
            return login, out.getvalue()
        user = lambda login, kind="User": {"return_value": json.dumps({"user": {"login": login, "type": kind}})}
        self.assertEqual(asked(user("some-one")), ("some-one", ""))
        self.assertEqual(asked(user("dependabot[bot]", "Bot")), (None, ""))
        self.assertEqual(asked(user("old--name")), (None, ""))
        # a deleted account, no network, no gh, no answer: the release goes on without the name
        for answer in ({"return_value": '{"user": null}'}, {"return_value": "not json"}, {"side_effect": ValueError("gh failed (1)")},
                       {"side_effect": FileNotFoundError("gh")}, {"side_effect": subprocess.TimeoutExpired("gh", 240)}):
            login, said = asked(answer)
            self.assertIsNone(login)
            self.assertIn("WARNING: ModAVD/ModAVDManager#168", said)


class ReleaseChecks(unittest.TestCase):
    def folder(self):
        p = WORK / self._testMethodName
        p.mkdir(parents=True)
        return p

    @contextlib.contextmanager
    def private_rules(self, rules=TEST_RULES):
        """Scan with the public rules plus `rules`, as privacy.py does with the maintainer's file; restore afterwards."""
        path = WORK / f"{self._testMethodName}.rules.json"
        path.write_text(json.dumps(rules), encoding="utf-8")
        previous = privacy.PRIVATE_RULES_FILE
        privacy.use_rules(path)
        try:
            yield path
        finally:
            privacy.use_rules(previous)

    def digitalis_zip(self, root, mutate=None, *, payloads=None):
        if payloads is None:
            payloads = {"system/lib64/libberberis_arm64.so": b"synthetic component",
                        "system/bin/berberis_program_runner_binfmt_misc_arm64": b"runner"}
        sums = b"".join(f"{hashlib.sha256(body).hexdigest()}  {name}\n".encode() for name, body in payloads.items())
        src = {"url": "https://github.com/DigitalisX64/fixture", "commit": "a" * 40}
        docs = json.dumps({"manifest": src, "superproject": src, "projects": {"translator": src}}).encode()
        files = [("SHA256SUMS", sums), *payloads.items(), ("LICENSE", b"fixture license"),
                 ("NOTICE", b"fixture notice"), ("MANIFEST.txt", b"fixture manifest"), ("SOURCES.json", docs)]
        with zipfile.ZipFile(root / "modavd-digitalis-1.0.0.zip", "w", zipfile.ZIP_DEFLATED) as archive, warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            for name, body in (mutate(files) if mutate else files):
                archive.writestr(name, body)
        return root / "modavd-digitalis-1.0.0.zip", hashlib.sha256(sums).hexdigest()

    def test_digitalis_manager_limits(self):
        root = self.folder()
        lib = "system/lib64/libberberis_arm64.so"
        runner = "system/bin/berberis_program_runner_binfmt_misc_arm64"

        def inspect(payloads):
            path, _ = self.digitalis_zip(root, payloads=payloads)
            with zipfile.ZipFile(path) as archive:
                release.digitalis.inspect(archive, None)

        for only in (lib, runner):
            with self.subTest(only=only), self.assertRaisesRegex(ValueError, "missing required"):
                inspect({only: b"x"})
        payloads = {lib: b"x", runner: b"y", "system/lib64/LIBBERBERIS_ARM64.so": b"z"}
        with self.assertRaisesRegex(ValueError, "duplicate or conflicting"):
            inspect(payloads)
        inspect({lib: b"x" * ((32 << 20) - 1), runner: b"y"})
        with self.assertRaisesRegex(ValueError, "32 MiB"):
            inspect({lib: b"x" * (32 << 20), runner: b"y"})

        # Each row adds 64 hex digits, two spaces and LF to its path length.
        payloads = {lib: b"x", runner: b"y"}
        payloads.update({f"system/{i:03d}": b"x" for i in range(208)})
        remaining = (16 << 10) - sum(67 + len(n) for n in payloads)
        last = "system/" + "z" * (remaining - 67 - len("system/"))
        payloads[last] = b"x"
        inspect(payloads)
        payloads[last + "z"] = payloads.pop(last)
        with self.assertRaisesRegex(ValueError, "16 KiB"):
            inspect(payloads)

    def test_digitalis_manager_declarations(self):
        manager = ("fixture-manager", "c" * 40)
        digest = "a" * 64
        valid = f'const DigitalisDigest = "{digest}"'
        invalid = 'DigitalisDigest = "short"'
        for source in (invalid, valid + "\n" + valid, valid + "\n" + invalid,
                       "DigitalisDigest = other", f'const (DigitalisDigest = "{digest}")'):
            with self.subTest(source=source), mock.patch.object(release, "git", return_value=source):
                with self.assertRaisesRegex(ValueError, "exactly one literal DigitalisDigest"):
                    release.selected_digitalis_digest(manager)
        with mock.patch.object(release, "git", return_value=""):
            self.assertIsNone(release.selected_digitalis_digest(manager))
        with mock.patch.object(release, "git", return_value=valid):
            self.assertEqual(release.selected_digitalis_digest(manager), digest)

    def test_digitalis_stage_manifest_notice_and_independent_manager_pin(self):
        root = self.folder()
        archive, wanted = self.digitalis_zip(root)
        pin = {"repo": "ModAVD/ModAVDDigitalis", "tag": "v1.0.0", "commit": "b" * 40}
        manager = ("fixture-manager", "c" * 40)
        sums = root / "SHA256SUMS.txt"
        sums.write_bytes(f"{release.sha(archive)}  {archive.name}\n".encode())
        assets = {archive.name: archive, sums.name: sums}
        with mock.patch.object(release, "git", return_value=f'\tDigitalisDigest = "{wanted}"'):
            pinned = release.inspect_digitalis(assets, pin, manager)
        with mock.patch.object(release, "git", return_value='const DigitalisDigest = "' + "0" * 64 + '"'):
            with self.assertRaisesRegex(ValueError, "differs from selected manager"):
                release.inspect_digitalis(assets, pin, manager)
        with mock.patch.object(release, "git", return_value="package ksu\n// DigitalisDigest removed") as show:
            profile = release.inspect_digitalis(assets, pin, manager)
            self.assertEqual(profile["digest"], wanted)
            self.assertEqual(profile, pinned)
            show.assert_any_call(manager[0], "show", f"{manager[1]}:internal/emu/ksu/digitalis.go")
            profile.update(tag=pin["tag"], release_repo=pin["repo"], commit=pin["commit"])
            own = {"digitalis": profile, "manager": {"repo": manager[0], "commit": manager[1]}}
            tree = root / "stage"
            release.digitalis.stage(archive, profile, tree)
            with zipfile.ZipFile(archive) as source:
                for name in source.namelist():
                    self.assertEqual((tree / release.digitalis.DIRECTORY / name).read_bytes(), source.read(name))
            with self.assertRaisesRegex(ValueError, "occupied"):
                release.digitalis.stage(archive, profile, tree)
            txt, row = release.digitalis.notices(profile)
            for folder in ["LICENSES", "sdk/emulator"]:
                dst = tree / folder
                dst.mkdir(parents=True, exist_ok=True)
                (dst / "NOTICE.txt").write_text(txt, encoding="utf-8")
                (dst / "NOTICE.csv").write_text(release.render_csv([row]), encoding="utf-8")
            release.check_bundled_digitalis(tree, own)
            staged_sums = tree / release.digitalis.DIRECTORY / "SHA256SUMS"
            original = staged_sums.read_bytes()
            staged_sums.write_bytes(original + b"\n")
            with self.assertRaisesRegex(ValueError, "SHA256SUMS differs from preflight"):
                release.check_bundled_digitalis(tree, own)
            staged_sums.write_bytes(original)
            archive.write_bytes(archive.read_bytes() + b"changed container")
            with self.assertRaisesRegex(ValueError, "release ZIP SHA-256 differs"):
                release.digitalis.stage(archive, profile, root / "other-stage")
            (tree / release.digitalis.DIRECTORY / "LICENSE").write_text("wrong", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "staged files differ"):
                release.check_bundled_digitalis(tree, own)

    def test_digitalis_refuses_missing_extra_alias_and_wrong_hash(self):
        root = self.folder()
        lib = "system/lib64/libberberis_arm64.so"
        link = zipfile.ZipInfo(lib)
        link.create_system, link.external_attr = 3, 0o120777 << 16
        replace = lambda key, new: lambda files: [(n, v) if n != key else new for n, v in files]
        for label, fn in [
            ("missing payload", lambda fs: fs[:1] + fs[2:]),
            ("missing sources", lambda fs: fs[:-1]),
            ("unlisted", lambda fs: fs + [("system/lib64/unlisted", b"data")]),
            ("duplicate", lambda fs: fs + [fs[1]]),
            ("case collision", lambda fs: fs + [("system/LIB64/other", b"data")]),
            ("outside", lambda fs: fs + [("../outside", b"data")]),
            ("link", replace(lib, (link, b"target"))),
            ("wrong inner hash", replace(lib, (lib, b"wrong"))),
        ]:
            with self.subTest(case=label):
                path, _ = self.digitalis_zip(root, fn)
                with zipfile.ZipFile(path) as archive, self.assertRaises(ValueError):
                    release.digitalis.inspect(archive, None)
        path, actual = self.digitalis_zip(root)
        with zipfile.ZipFile(path) as archive, self.assertRaisesRegex(ValueError, f"{actual}.*{'0' * 64}"):
            release.digitalis.inspect(archive, "0" * 64)

    def test_digitalis_directory_reserved_even_when_empty(self):
        root = self.folder()
        for entry in ("digitalis/", "Digitalis/system/lib64/foo.so"):
            with self.subTest(entry=entry):
                path = root / "engine.zip"
                with zipfile.ZipFile(path, "w") as archive:
                    archive.writestr("emulator/" + entry, b"")
                with self.assertRaisesRegex(ValueError, "digitalis is reserved"):
                    release.engine_members(path)

    def test_next_source_release_branches_accept_major(self):
        for version, line in (("0.54.0", "0.54"), ("1.0.0", "1.0"), ("1.12.3", "1.12")):
            with self.subTest(version=version):
                self.assertEqual(release.next_engine_branch(version), f"next/release/{line}")
                self.assertEqual(release.next_engine_goldfish_branch(version), f"release/{line}")
        for bad in ("1.0", "01.0.0", "1.00.0", "1.0.0-rc", "1.0.0\n"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                release.next_engine_branch(bad)

    def test_goldfish_hunks_keep_blank_context(self):
        # git am accepts a missing space on an empty context line (goldfish 0010).
        # Check the diff, not mail headers or the optional format-patch signature.
        patches = sorted((release.REPO / "patches/engine/goldfish").glob("*/*.patch"))
        self.assertTrue(patches)
        for patch in patches:
            diff = patch.read_bytes().partition(b"\ndiff --git ")[2]
            self.assertIsNone(re.search(rb"(?m)^\r?\n(?=[ +\-])", diff), patch.name)

    def test_patch_platforms_from_changed_paths(self):
        root = self.folder()
        windows = root / "windows.patch"
        windows.write_text("diff --git a/block/file-win32.c b/block/file-win32.c\n", encoding="utf-8")
        generic = root / "generic.patch"
        generic.write_text("diff --git a/ui/console.c b/ui/console.c\n", encoding="utf-8")
        self.assertEqual(release.patch_platforms(windows), ["windows"])
        self.assertEqual(release.patch_platforms(generic), ["all"])

    def test_platform_summary_in_fixed_order(self):
        """patches/BASE.md writes a series with both kinds as `windows / all`, whichever patch comes first (the
        0.44.0 gfxstream series starts with an `all` patch and came out as `all / windows`)."""
        self.assertEqual(release.platform_summary([["all"], ["windows"], ["all"]]), "windows / all")
        self.assertEqual(release.platform_summary([["windows"], ["all"]]), "windows / all")
        self.assertEqual(release.platform_summary([["linux"], ["macos"], ["all"], ["windows", "macos"]]),
                         "windows / all / macos / linux")
        self.assertEqual(release.platform_summary([["all"], ["all"]]), "all")
        self.assertEqual(release.platform_summary([["windows"]]), "windows")

    def test_relative_paths_cannot_escape(self):
        for value in ["../other", "a/../../other", "C:/source", "/source", "a\\other"]:
            with self.assertRaises(ValueError):
                release.safe_rel(value)

    def test_release_checkout_refused_in_protected_roots(self):
        root = self.folder()
        source, backup = root / "src", root / "backup"
        for p in [source / "external/qemu", backup]:
            p.mkdir(parents=True)
        self.commit_files(root / "pub", {"README.md": b"# ModAVD\n", "patches/BASE.md": b"x\n"})
        protected = [str(source), str(backup)]
        self.assertEqual(release.release_repository(root / "pub", protected), (root / "pub").resolve())
        for value in [source, source / "external/qemu", backup]:
            with self.assertRaisesRegex(ValueError, "source, backup or production"):
                release.release_repository(value, protected)
        self.assertEqual(release.inside(source / "a/b", protected), str(source))
        self.assertIsNone(release.inside(root / "src2", protected))
        if sys.platform == "win32":
            # drive roots and case: NTFS ignores case
            self.assertEqual(release.inside(str(source).upper(), protected), str(source))
            self.assertTrue(release.inside(source, [source.anchor]))

    def test_uncommitted_check_uses_the_checkouts_line_endings(self):
        """A clone made with core.autocrlf=true has its text files in CRLF. Until its index is refreshed git compares
        their content, and under GIT_ENV's core.autocrlf=false each of them would count as modified."""
        root = self.folder()
        notice_rel = "tools/pubrel/config/own-sources-NOTICE.txt"
        self.commit_files(root / "pub", {notice_rel: b"line one\nline two\n", "package/LICENSE": b"text\n",
                                         ".gitattributes": b"package/** -text\n"})
        clone = root / "clone"
        release.run("git", "-c", "core.autocrlf=true", "clone", "-q", "-c", "core.autocrlf=true", root / "pub", clone,
                    env=release.STATUS_ENV)
        notice = clone / notice_rel
        self.assertIn(b"\r\n", notice.read_bytes())
        # make git compare the content instead of trusting the index, as it does for a fresh clone
        later = notice.stat().st_mtime + 60
        os.utime(notice, (later, later))
        self.assertTrue(release.git(clone, "status", "--porcelain", "--", notice_rel))
        self.assertEqual(release.changed(clone, notice_rel, "package/LICENSE"), "")
        # real changes are still reported
        notice.write_bytes(notice.read_bytes() + b"more\r\n")
        self.assertIn("own-sources-NOTICE.txt", release.changed(clone, notice_rel))
        (clone / "package/new.ps1").write_bytes(b"x")
        self.assertIn("package/new.ps1", release.changed(clone, "package"))

    def test_force_requires_exact_ownership(self):
        path = self.folder()
        args = SimpleNamespace(output=str(path), build="mas30")
        with self.assertRaises(FileNotFoundError):
            release.owned(args)
        release.owned(args, True)
        release.owned(args)
        with self.assertRaises(ValueError):
            release.owned(SimpleNamespace(output=str(path), build="mas31"))

    def test_privacy_blocks_ascii_unicode_and_archive_members(self):
        path = self.folder()
        allow = path / "allow.json"
        allow.write_text('{"exceptions": []}', encoding="utf-8")
        # Construct sensitive examples so the public repository can scan this test file too.
        person = "Qwer" + "zy"
        payload = (("C:" + chr(92) + "Users" + chr(92) + "localperson" + chr(92) + "文档") + "\n" + person).encode("utf-8")
        (path / "plain").write_bytes(payload)
        (path / "wide").write_bytes(person.encode("utf-16le"))
        with tarfile.open(path / "source.tar.xz", "w:xz") as tar:
            info = tarfile.TarInfo("upstream/author.txt")
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
        with self.private_rules():
            report = privacy.scan_files([(path / n, n) for n in ["plain", "wide", "source.tar.xz"]], allow)
        self.assertEqual(report["files_scanned"], 3)
        self.assertTrue(any(e["file"] == "wide" and e["rule"] == "realname" for e in report["failures"]))
        self.assertTrue(any("!" in e["file"] and e["rule"] == "user-path" for e in report["failures"]))

    def test_privacy_bzip2_members_are_scanned_without_extracting_links_or_traversal(self):
        root = self.folder()
        allow = root / "allowlist.json"
        release.save(allow, {"exceptions": []})
        data = b"Copyright Qwerzy"
        archive = root / "fixture.tar.bz2"
        with self.private_rules():
            with tarfile.open(archive, "w:bz2") as tar:
                member = tarfile.TarInfo("safe/upstream.txt")
                member.size = len(data)
                tar.addfile(member, io.BytesIO(data))
                link = tarfile.TarInfo("safe/link")
                link.type = tarfile.SYMTYPE
                link.linkname = "../outside"
                tar.addfile(link)
            report = privacy.scan_files([(archive, archive.name)], allow)
            self.assertEqual(report["files_scanned"], 1)
            self.assertEqual([e["path"] for e in report["failures"]], ["safe/upstream.txt"])
            with tarfile.open(archive, "w:bz2") as tar:
                member = tarfile.TarInfo("../outside.txt")
                member.size = len(data)
                tar.addfile(member, io.BytesIO(data))
            with self.assertRaisesRegex(ValueError, "Unsafe source archive member path"):
                privacy.scan_files([(archive, archive.name)], allow)
            self.assertFalse((root.parent / "outside.txt").exists())

    def test_privacy_immutable_archive_exception_is_bound_to_path_and_both_digests(self):
        root = self.folder()
        target = root / "upstream.tar.bz2"
        filename, member = target.name, "original/upstream.txt"
        data = b"Copyright Qwerzy"
        def make(extra):
            with tarfile.open(target, "w:bz2") as tar:
                for name, payload in ((member, data), ("original/unrelated.txt", extra)):
                    info = tarfile.TarInfo(name)
                    info.size = len(payload)
                    tar.addfile(info, io.BytesIO(payload))

        make(b"unaltered")
        expected = {"archive": filename, "archive_sha256": release.sha(target), "member": member,
                    "rule": "realname", "member_sha256": hashlib.sha256(data).hexdigest()}
        allow = root / "allowlist.json"
        release.save(allow, {"exceptions": [], "immutable_archive_members": [expected]})
        cache = root / "cache.json"
        with self.private_rules():
            # Correct parent file name and both hashes; the optional cache must also retain that identity.
            first = release.cached_privacy_scan(privacy, [(target, filename)], allow, cache)
            self.assertEqual((len(first["allowed"]), len(first["failures"])), (1, 0))
            second = release.cached_privacy_scan(privacy, [(target, filename)], allow, cache)
            self.assertEqual(second["cache"]["hits"], 1)
            renamed = release.cached_privacy_scan(privacy, [(target, "renamed.tar.bz2")], allow, cache)
            self.assertEqual((len(renamed["allowed"]), len(renamed["failures"])), (0, 1))
            # Expect no exception even if the originally matched member itself is unchanged,
            # but another member in its parent archive is replaced.
            make(b"modified!")
            changed = privacy.scan_files([(target, filename)], allow)
            self.assertEqual((len(changed["allowed"]), len(changed["failures"])), (0, 1))
            # An exact parent hash with the wrong expected member hash must equally fail closed.
            expected["archive_sha256"], expected["member_sha256"] = release.sha(target), "f" * 64
            release.save(allow, {"exceptions": [], "immutable_archive_members": [expected]})
            changed = privacy.scan_files([(target, filename)], allow)
            self.assertEqual((len(changed["allowed"]), len(changed["failures"])), (0, 1))

    def test_next_distribution_notices_copy_the_pinned_full_texts(self):
        root = self.folder()
        license_root = root / "LICENSES"
        license_root.mkdir()
        engine = root / "sdk/emulator/engine-next"
        (engine / "bin").mkdir(parents=True)
        (engine / "share/qemu").mkdir(parents=True)
        (engine / "bin/qemu-system-x86_64.exe").write_bytes(b"synthetic executable")
        # FFmpeg and x264 are in this module, not in the executable: an engine without it must not get the entry
        with self.assertRaisesRegex(ValueError, "lib/qemu/goldfish.dll is missing"):
            release.next_distribution_notices(root)
        (engine / "lib/qemu").mkdir(parents=True)
        (engine / "lib/qemu/goldfish.dll").write_bytes(b"synthetic module")
        for rel in ("bios.bin", "efi-virtio.rom"):
            (engine / "share/qemu" / rel).write_bytes(b"synthetic ROM")
        libraries = engine_notices.load_registry()
        for rel in {f for entry in libraries["libraries"] for f in entry["files"]}:
            (engine / rel).parent.mkdir(parents=True, exist_ok=True)
            if not (engine / rel).exists():
                (engine / rel).write_bytes(b"synthetic program")
        (engine / "notice.md").write_text("Original license notices\n\n" + "".join(
            f"## {h}\n\n" for h in sorted(set(libraries["covered"].values()))), encoding="utf-8")
        text, rows = release.next_distribution_notices(root)
        codec = text[:text.index("The notices is included for the library: SeaBIOS")]
        self.assertIn("./engine-next/lib/qemu/goldfish.dll\n", codec)
        self.assertNotIn("qemu-system-x86_64.exe", codec)
        self.assertIn("distributed as a whole under version 2 of the GPL", codec)
        self.assertEqual(rows[0][3], "./engine-next/lib/qemu/goldfish.dll")
        self.assertEqual([r[0] for r in rows], ["Windows Next QEMU (FFmpeg and x264 linked)", "SeaBIOS 1.17.0", "iPXE EFI ROMs"])
        self.assertIn("./engine-next/share/qemu/bios.bin", text)
        self.assertIn("./engine-next/share/qemu/efi-virtio.rom", text)
        self.assertNotIn("vgabios-virtio.bin", text)
        notice = (engine / "notice.md").read_text(encoding="utf-8")
        for name, pinned in next_sources.load_lock()["notice_licenses"].items():
            self.assertIn("../../../LICENSES/" + name, notice)
            self.assertEqual(release.sha(license_root / name), pinned["sha256"])
        self.assertIn("Original license notices", notice)
        self.assertIn("### Windows Next QEMU (FFmpeg and x264 linked)\n\nFiles: `lib/qemu/goldfish.dll`.\n", notice)
        self.assertIn("Files: `share/qemu/bios.bin`.", notice)

    def test_engine_library_notices_cover_every_program_and_linked_library(self):
        root = self.folder()
        texts, engine = root / "texts", root / "engine"
        (texts / "alpha").mkdir(parents=True)
        (texts / "beta").mkdir()
        (texts / "alpha/LICENSE").write_bytes(b"Shared text\r\n```inner```\r\n")
        (texts / "beta/COPYING").write_bytes(b"Shared text\r\n```inner```\r\n")
        (texts / "beta/NOTICE").write_bytes(b"Beta notice\n")
        digest = lambda rel: hashlib.sha256((texts / rel).read_bytes()).hexdigest()
        alpha = {"name": "Alpha", "repo": "alpha", "license": "MIT", "source": "https://example.org/alpha",
                 "files": ["emulator.exe"], "texts": {"alpha/LICENSE": digest("alpha/LICENSE")}}
        beta = {"name": "beta", "repo": "beta", "license": "Apache-2.0", "source": "https://example.org/beta", "note": "Prebuilt.",
                "files": ["lib64/beta.dll"], "texts": {t: digest(t) for t in ("beta/COPYING", "beta/NOTICE")}}
        data = {"schema": 1, "built": ["emulator.exe", "lib64/emulator.exe"], "covered": {"zlib": "zlib+", "png": "libpng"},
                "toolchain": {"rules": "Bazel rules"}, "libraries": [beta, alpha],
                "prebuilt": {"lib64/beta.dll": hashlib.sha256(b"beta").hexdigest()}}

        def load(**changes):
            release.save(root / "registry.json", {**data, **changes})
            return engine_notices.load_registry(root / "registry.json", texts)
        registry = load()
        for broken, message in (
                ({"schema": 2}, "schema 2"), ({"built": ["../emulator.exe"]}, "built is not a list"),
                ({"libraries": []}, "needs exactly"), ({"libraries": [alpha, alpha, beta]}, "registered twice"),
                ({"covered": {"alpha": "alpha"}}, "registered twice"),
                ({"libraries": [alpha], "prebuilt": {}}, "Unregistered license texts: beta/COPYING, beta/NOTICE"),
                ({"libraries": [beta, {**alpha, "texts": {"alpha/LICENSE": "0" * 64}}]}, "differs from its registered"),
                ({"libraries": [beta, {**alpha, "texts": {"alpha/gone": "0" * 64}}]}, "alpha/gone is missing"),
                ({"prebuilt": {"lib64/beta.dll": "0"}}, "prebuilt is not"), ({"prebuilt": {"new.dll": "0" * 64}}, "prebuilt is not"),
                ({"libraries": [beta, {**alpha, "source": "http://example.org"}]}, "an https source")):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                load(**broken)

        engine_notices.check_programs(["emulator.exe", "lib64/Beta.dll", "notice.md"], registry)
        with self.assertRaisesRegex(ValueError, "without a registered license notice: lib64/new.dll"):
            engine_notices.check_programs(["emulator.exe", "lib64/new.dll"], registry)
        # lib64/emulator.exe is a copy: one record is enough for both
        members = ["Emulator.exe", "lib64/emulator.exe", "lib64/beta.dll"]
        engine_notices.check_linked({"emulator.exe": ["alpha", "rules", "zlib"]}, members, registry)
        for linked, message in (({"emulator.exe": ["gamma"]}, "gamma in emulator.exe"), ({"emulator.exe": ["beta"]}, "beta in emulator.exe"),
                                ({"other.exe": ["zlib"]}, "does not have Emulator.exe, lib64/emulator.exe"),
                                ({"emulator.exe": []}, "no repositories"), ([], "rebuild the engine"), (None, "rebuild the engine")):
            with self.subTest(linked=linked), self.assertRaisesRegex(ValueError, message):
                engine_notices.check_linked(linked, members, registry)

        original = "# Notices\n\n## zlib+\r\n\ntext\n"
        engine_notices.check_notice(original, {"emulator.exe": ["zlib", "alpha"]}, registry)  # png is not linked
        with self.assertRaisesRegex(ValueError, "links png, but its notice.md no longer has the section"):
            engine_notices.check_notice(original, {"emulator.exe": ["zlib", "png"]}, registry)
        engine.mkdir()
        (engine / "emulator.exe").write_bytes(b"program")
        section = engine_notices.render(original, engine, registry, texts)
        self.assertIn("### Alpha", section)
        self.assertNotIn("beta", section)  # this engine does not have beta.dll
        (engine / "lib64").mkdir()
        (engine / "lib64/beta.dll").write_bytes(b"program")
        section = engine_notices.render(original, engine, registry, texts)
        self.assertLess(section.index("### Alpha"), section.index("### beta"))
        self.assertIn("Files: `lib64/beta.dll`.\n\nLicense: Apache-2.0. Texts: beta/COPYING, beta/NOTICE.\n\nSource: https://example.org/beta\n\nPrebuilt.\n", section)
        self.assertIn("#### alpha/LICENSE, beta/COPYING\n\n````text\nShared text\n```inner```\n````\n", section)
        self.assertEqual(section.count("Shared text"), 1)
        both = load(libraries=[alpha, {**beta, "texts": {**beta["texts"], **alpha["texts"]}}])
        self.assertIn("#### alpha/LICENSE, beta/COPYING\n", engine_notices.render(original, engine, both, texts))  # each name once
        with self.assertRaisesRegex(ValueError, "already has the section"):
            engine_notices.render(original + section, engine, registry, texts)

    def test_privacy_ascii_fallback_keeps_odd_length_usernames(self):
        path = self.folder()
        file, allow = path / "binary", path / "allow.json"
        allow.write_text('{"exceptions": []}', encoding="utf-8")
        for user in ["a", "ab", "abc"]:
            text = " C:" + chr(92) + "Users" + chr(92) + user
            with self.subTest(user=user):
                file.write_bytes(text.encode() + b"\x00\x90")
                report = privacy.scan_files([(file, file.name)], allow)
                self.assertIn(hashlib.sha256(text.encode()).hexdigest(),
                              [e["string_sha256"] for e in report["failures"]])

    def test_privacy_unicode_users_in_binary_at_both_alignments(self):
        path = self.folder()
        file, allow = path / "binary", path / "allow.json"
        allow.write_text('{"exceptions": []}', encoding="utf-8")
        for user in ["张三", "éclair", "🚀", "𝄞", "محمد", "A张三"]:
            text = "C:" + chr(92) + "Users" + chr(92) + user + chr(92) + "project"
            for encoding in ["utf-8", "utf-16le"]:
                for prefix in [b"\x00\x00", b"\x90\x00\x00", b"\xff\xfe"]:
                    with self.subTest(user=user, encoding=encoding, prefix=prefix):
                        file.write_bytes(prefix + text.encode(encoding) + b"\x00\x00\xfe")
                        report = privacy.scan_files([(file, file.name)], allow)
                        self.assertTrue(any(user in e["sample"] for e in report["failures"]))

    def test_privacy_gbk_usernames_in_binary_are_reported(self):
        path = self.folder()
        file, allow = path / "binary", path / "allow.json"
        allow.write_text('{"exceptions": []}', encoding="utf-8")
        for user in ["张三", "A张三"]:
            for suffix in ["", chr(92) + "project"]:
                text = "C:" + chr(92) + "Users" + chr(92) + user + suffix
                data = text.encode("gbk")
                with self.subTest(user=user, suffix=suffix):
                    file.write_bytes(b"\x90\x00" + data + b"\x00\xff")
                    report = privacy.scan_files([(file, file.name)], allow)
                    self.assertTrue(any(e["rule"] == "user-path" and data.decode("latin-1") in e["sample"]
                                        for e in report["failures"]))

    def test_privacy_invalid_unicode_sequences_bound_candidates(self):
        text = "C:" + chr(92) + "Users" + chr(92) + "张三" + chr(92) + "project"
        boundaries = {
            "utf-8": [(b"\xff", b"\xff"), (b"\x80", b"\xc0\xaf"),
                      (b"\xed\xa0\x80", b"\xf4\x90\x80\x80"), (b"\xe2\x82", b"\xe2\x82"),
                      (b"\x01", b"\xc2\x80")],
            "utf-16le": [(b"\x00\xd8", b"\x00\xdc"), (b"\xff\xfe", b"\x00\x00"),
                         (b"\x00\x00", b"\x80\x00"), (b"\x00\x00", b"\x00\xd8"),
                         (b"\x00\x00", b"\xff")],
        }
        for encoding, cases in boundaries.items():
            for prefix, suffix in cases:
                with self.subTest(encoding=encoding, prefix=prefix, suffix=suffix):
                    candidates = list(privacy.strings(prefix + text.encode(encoding) + suffix))
                    self.assertIn(text, candidates)
                    self.assertFalse(any("\ufffd" in candidate for candidate in candidates))

    def test_privacy_ascii_boundaries_and_allowlist_digests_stay_exact(self):
        path = self.folder()
        file, allow = path / "binary", path / "allow.json"
        text = "prefix C:" + chr(92) + "Users" + chr(92) + "Example" + chr(92) + "project tail"
        for encoding in ["ascii", "utf-16le"]:
            with self.subTest(encoding=encoding):
                data = b"\x00\xff\x01\x00" + text.encode(encoding) + b"\x00\x00\xff"
                file.write_bytes(data)
                allow.write_text('{"exceptions": []}', encoding="utf-8")
                report = privacy.scan_files([(file, file.name)], allow)
                expected = {"file": file.name, "path": file.name, "rule": "user-path",
                            "file_sha256": hashlib.sha256(data).hexdigest(),
                            "string_sha256": hashlib.sha256(text.encode()).hexdigest(), "sample": text}
                self.assertEqual(report["failures"], [expected])
                allow.write_text(json.dumps({"exceptions": [expected]}), encoding="utf-8")
                allowed = privacy.scan_files([(file, file.name)], allow)
                self.assertEqual(allowed["failures"], [])
                self.assertEqual(allowed["allowed"], [{k: v for k, v in expected.items() if k != "sample"}])

    def test_privacy_path_and_file_exception_requires_all_four_fields(self):
        path = self.folder()
        target, allow, cache = path / "sample", path / "allow.json", path / "cache.json"
        destination = "sdk/emulator/window/lib/sample.pem"
        text = "synthetic path C:" + chr(92) + "Users" + chr(92) + "Example" + chr(92) + "test end"
        original = text.encode("ascii") + b"\x00"
        target.write_bytes(original)

        def config(exceptions):
            allow.write_text(json.dumps({"exceptions": exceptions}), encoding="utf-8")

        config([])
        report = privacy.scan_files([(target, destination)], allow)
        failure, = report["failures"]
        record = {k: failure[k] for k in ("path", "file_sha256", "rule", "string_sha256")}
        config([record])
        report = release.cached_privacy_scan(privacy, [(target, destination)], allow, cache)
        self.assertEqual(len(report["allowed"]), 1)
        self.assertEqual(report["failures"], [])

        renamed = release.cached_privacy_scan(privacy, [(target, destination + ".other")], allow, cache)
        self.assertEqual(len(renamed["failures"]), 1)
        self.assertEqual(renamed["allowed"], [])

        target.write_bytes(original + b"unrelated edit\n")
        modified = release.cached_privacy_scan(privacy, [(target, destination)], allow, cache)
        self.assertEqual(len(modified["failures"]), 1)
        self.assertEqual(modified["failures"][0]["string_sha256"], record["string_sha256"])

        target.write_bytes(original)
        for key, wrong in (("rule", "email"), ("string_sha256", "0" * 64)):
            with self.subTest(field=key):
                config([dict(record, **{key: wrong})])
                result = release.cached_privacy_scan(privacy, [(target, destination)], allow, cache)
                self.assertEqual(len(result["failures"]), 1)
                self.assertEqual(result["allowed"], [])

    def test_privacy_utf16_prefix_on_other_alignment_does_not_hide_path(self):
        path = self.folder()
        file, allow = path / "binary", path / "allow.json"
        allow.write_text('{"exceptions": []}', encoding="utf-8")
        text = "C:" + chr(92) + "Users" + chr(92) + "张三"
        # The odd-offset prefix can decode across the even-offset path as unrelated printable code points.
        file.write_bytes(b"\x90" + "Users".encode("utf-16le") + b"\x00" + text.encode("utf-16le") + b"\x00\x00")
        report = privacy.scan_files([(file, file.name)], allow)
        self.assertTrue(any(text in e["sample"] for e in report["failures"]))

    def test_privacy_utf8_prefixes_follow_rule_changes(self):
        self.folder()
        for prefix in ["Token:", "Marker:"]:
            rules = {"rules": {"token": {"pattern": re.escape(prefix) + r"[^\s\x00]+", "prefixes": [prefix]}}}
            text = prefix + "张三"
            data = b"\xff\x00" + text.encode() + b"\x00\xfe"
            with self.subTest(prefix=prefix), self.private_rules(rules):
                self.assertIn(text, list(privacy.strings(data)))
            self.assertNotIn(text, list(privacy.strings(data)))

    def test_privacy_unicode_allowlist_matches_complete_string(self):
        path = self.folder()
        file, allow = path / "binary", path / "allow.json"
        text = "C:" + chr(92) + "Users" + chr(92) + "张三"
        for encoding in ["utf-8", "utf-16le"]:
            with self.subTest(encoding=encoding):
                file.write_bytes(b"\x00\x00" + text.encode(encoding) + b"\x00\x00")
                allow.write_text('{"exceptions": []}', encoding="utf-8")
                report = privacy.scan_files([(file, file.name)], allow)
                self.assertTrue(report["failures"])
                entries = [{k: v for k, v in e.items() if k != "file_sha256"} for e in report["failures"]]
                allow.write_text(json.dumps({"exceptions": entries}), encoding="utf-8")
                self.assertEqual(privacy.scan_files([(file, file.name)], allow)["failures"], [])
                file.write_bytes(b"\x00\x00" + (text + "x").encode(encoding) + b"\x00\x00")
                self.assertTrue(privacy.scan_files([(file, file.name)], allow)["failures"])

    def test_private_rules_loaded_from_outside_or_release_scan_stops(self):
        """The private rules come from a file outside the repository (--private-rules / MODAVD_PRIVATE_RULES); a
        named file that is missing is an error, and the release scan refuses to run with the public rules only."""
        path = self.folder()
        out = path / "out"
        for scope in ["release", "patches", "source"]:
            (out / scope).mkdir(parents=True)
        (out / "release/notes.txt").write_text("Third Party " + "Plon" + "kett", encoding="utf-8")
        for name in ["SHA256SUMS.txt", "release-assets.json", "release-notes.md"]:
            (out / name).write_text("x\n", encoding="utf-8")
        args = SimpleNamespace(output=str(out), private_rules=None)
        previous, env = privacy.PRIVATE_RULES_FILE, os.environ.get(privacy.PRIVATE_RULES_ENV)
        try:
            privacy.use_rules(None)
            self.assertFalse(privacy.PRIVATE_RULES_LOADED)
            with self.assertRaisesRegex(ValueError, "not loaded"):
                release.privacy_release(args)
            self.assertFalse((out / "logs/privacy.json").exists())
            with self.assertRaises(FileNotFoundError):
                privacy.use_rules(path / "missing.json")
            rules = path / "elsewhere/private-rules.json"
            rules.parent.mkdir()
            rules.write_text(json.dumps(TEST_RULES), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Privacy failures"):
                release.privacy_release(SimpleNamespace(output=str(out), private_rules=str(rules)))
            self.assertTrue(privacy.PRIVATE_RULES_LOADED)
            self.assertEqual(release.load(out / "logs/privacy.json")["failures"][0]["rule"], "realname")
            # the environment variable is read on import
            privacy.use_rules(None)
            os.environ[privacy.PRIVATE_RULES_ENV] = str(rules)
            importlib.reload(privacy)
            self.assertEqual((privacy.PRIVATE_RULES_LOADED, privacy.PRIVATE_RULES_FILE), (True, rules))
        finally:
            if env is None:
                os.environ.pop(privacy.PRIVATE_RULES_ENV, None)
            else:
                os.environ[privacy.PRIVATE_RULES_ENV] = env
            privacy.use_rules(previous)

    def cache_fixture(self, path, version):
        """A release-like file list: two package files (one with a reviewed exception by path), an archive (one member
        with a reviewed exception by file hash) and release notes with a real failure. Returns (files, allowlist)."""
        user = "C:" + chr(92) + "Users" + chr(92) + "localperson"
        person = "Qwer" + "zy"
        package = path / version / f"ModAVD-{version}-win-x64"
        for rel, data in {"sdk/a.dll": b"\x00nothing to see\x00", "sdk/b.dll": (user + "\n").encode()}.items():
            (package / rel).parent.mkdir(parents=True, exist_ok=True)
            (package / rel).write_bytes(data)
        (path / version / "release-notes.md").write_text(f"written by {person}\n", encoding="utf-8")
        member = (user + chr(92) + "build\n").encode()
        archive = path / "source.tar.xz"
        if not archive.exists():
            with tarfile.open(archive, "w:xz") as tar:
                for name, data in [("upstream/clean.txt", b"clean\n"), ("upstream/built.txt", member)]:
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
        digest = lambda s: hashlib.sha256(s.encode()).hexdigest()
        allow = path / "allow.json"
        if not allow.exists():
            allow.write_text(json.dumps({"exceptions": [
                {"path": "sdk/b.dll", "rule": "user-path", "string_sha256": digest(user)},
                {"file_sha256": hashlib.sha256(member).hexdigest(), "rule": "user-path", "string_sha256": digest(user + chr(92) + "build")}]}),
                encoding="utf-8")
        files = [(package / "sdk/a.dll", f"ModAVD-{version}-win-x64/sdk/a.dll"), (package / "sdk/b.dll", f"ModAVD-{version}-win-x64/sdk/b.dll"),
                 (archive, "source.tar.xz"), (path / version / "release-notes.md", "release-notes.md")]
        return files, allow

    def scan_counting(self, files, allow, cache, write_only=False):
        """cached_privacy_scan, recording which files went to privacy.scan_files."""
        scanned = []
        real = privacy.scan_files
        def spy(batch, allowlist):
            scanned.extend(name for _, name in batch)
            return real(batch, allowlist)
        with mock.patch.object(privacy, "scan_files", spy):
            report = release.cached_privacy_scan(privacy, files, allow, cache, write_only=write_only)
        return report, scanned

    @staticmethod
    def without_version(report):
        strip = lambda e: {**e, "file": re.sub(r"^ModAVD-[^/]+/", "", e["file"])}
        return (report["files_scanned"], sorted(json.dumps(strip(e), sort_keys=True) for e in report["allowed"]),
                sorted(json.dumps(strip(e), sort_keys=True) for e in report["failures"]))

    def test_privacy_cache_skips_unchanged_clean_files(self):
        """0.38.0 scanned 380 763 files and members several times. The release scan now skips what the last one found
        clean and what has not changed since; the report is the same as a full scan's."""
        path = self.folder()
        cache = path / "cache/release.json"
        with self.private_rules():
            files, allow = self.cache_fixture(path, "0.38.0")
            full = privacy.scan_files([(p, n) for p, n in files], allow)
            first, scanned = self.scan_counting(files, allow, cache)
            self.assertEqual(sorted(scanned), sorted(n for _, n in files))
            self.assertEqual(self.without_version(first), self.without_version(full))
            self.assertEqual(full["files_scanned"], 5)
            self.assertEqual([e["file"] for e in full["failures"]], ["release-notes.md"])
            self.assertEqual(len(full["allowed"]), 2)
            # the next release: same files under the new package folder; only the one with a failure is scanned again
            files, _ = self.cache_fixture(path, "0.39.0")
            second, scanned = self.scan_counting(files, allow, cache)
            self.assertEqual(scanned, ["release-notes.md"])
            self.assertEqual(self.without_version(second), self.without_version(full))
            self.assertEqual(second["cache"]["hits"], 3)
            self.assertEqual(sorted(e["file"] for e in second["allowed"]), ["ModAVD-0.39.0-win-x64/sdk/b.dll", "source.tar.xz!upstream/built.txt"])
            # a changed file is scanned again
            files[0][0].write_bytes(b"\x00changed\x00")
            _, scanned = self.scan_counting(files, allow, cache)
            self.assertEqual(sorted(scanned), sorted([files[0][1], "release-notes.md"]))
            # an exception taken out of the allowlist: the file that used it is scanned again, and fails
            rules = json.loads(allow.read_text(encoding="utf-8"))
            narrowed = path / "allow-narrowed.json"
            narrowed.write_text(json.dumps({"exceptions": rules["exceptions"][1:]}), encoding="utf-8")
            third, scanned = self.scan_counting(files, narrowed, cache)
            self.assertEqual(sorted(scanned), sorted([files[1][1], "release-notes.md"]))
            self.assertIn(files[1][1], [e["file"] for e in third["failures"]])
            # different rules drop the whole cache
            with self.private_rules({"rules": {"realname": {"pattern": "Plonkett", "prefixes": ["Plonkett"]}}}):
                fourth, scanned = self.scan_counting(files, allow, cache)
            self.assertEqual(sorted(scanned), sorted(n for _, n in files))
            self.assertIn("changed", fourth["cache"]["note"])
            # an unreadable cache is dropped too
            cache.write_text("{not json", encoding="utf-8")
            fifth, scanned = self.scan_counting(files, allow, cache)
            self.assertEqual(sorted(scanned), sorted(n for _, n in files))
            self.assertIn("unreadable", fifth["cache"]["note"])
            # a changed scanner drops it as well: its code is part of the fingerprint
            changed = path / "privacy.py"
            changed.write_bytes(Path(privacy.__file__).read_bytes() + b"\n# fixed a miss\n")
            other = SimpleNamespace(__file__=str(changed), RULE_SPECS=privacy.RULE_SPECS)
            self.assertNotEqual(release.privacy_fingerprint(other), release.privacy_fingerprint(privacy))
            self.assertEqual(release.privacy_fingerprint(SimpleNamespace(__file__=privacy.__file__, RULE_SPECS=dict(privacy.RULE_SPECS))),
                             release.privacy_fingerprint(privacy))

    def test_privacy_release_cache_stays_outside_output_and_checkout(self):
        path = self.folder()
        out = path / "out"
        for scope in ["release", "patches", "source"]:
            (out / scope).mkdir(parents=True)
        for name in ["SHA256SUMS.txt", "release-assets.json", "release-notes.md"]:
            (out / name).write_text("x\n", encoding="utf-8")
        with self.private_rules() as rules:
            for bad in [out / "privacy-cache.json", release.REPO / "privacy-cache.json"]:
                with self.assertRaisesRegex(ValueError, "outside the release output"):
                    release.privacy_release(SimpleNamespace(output=str(out), private_rules=str(rules), privacy_cache=str(bad)))
            release.privacy_release(SimpleNamespace(output=str(out), private_rules=str(rules), privacy_cache=str(path / "cache.json")))
            self.assertEqual(release.load(out / "logs/privacy.json")["cache"]["scanned"], 3)
            release.privacy_release(SimpleNamespace(output=str(out), private_rules=str(rules), privacy_cache=str(path / "cache.json")))
            self.assertEqual(release.load(out / "logs/privacy.json")["cache"]["hits"], 3)
            # the run that uploads (release.ps1 -DraftRelease passes --privacy-cache-write-only) scans everything again,
            # and still leaves a cache the next run hits
            release.privacy_release(SimpleNamespace(output=str(out), private_rules=str(rules), privacy_cache=str(path / "cache.json"),
                                                    privacy_cache_write_only=True))
            report = release.load(out / "logs/privacy.json")["cache"]
            self.assertEqual((report["hits"], report["scanned"]), (0, 3))
            self.assertIn("upload", report["note"])
            release.privacy_release(SimpleNamespace(output=str(out), private_rules=str(rules), privacy_cache=str(path / "cache.json")))
            self.assertEqual(release.load(out / "logs/privacy.json")["cache"]["hits"], 3)

    def test_privacy_cache_is_not_trusted_by_the_upload_run(self):
        """A "clean" entry written in the cache's own format (by hand, or by a bug in the cache) skips a file that
        fails. Every run but the one that uploads accepts that (the cache is this machine's own input); the upload run
        does not read the cache at all."""
        path = self.folder()
        cache = path / "cache.json"
        with self.private_rules():
            files, allow = self.cache_fixture(path, "0.38.0")
            self.scan_counting(files, allow, cache)
            data = release.load(cache)
            notes = [(p, n) for p, n in files if n == "release-notes.md"][0]
            key = release.privacy_key(*notes)
            self.assertNotIn(key, data["entries"])
            data["entries"][key] = {"files": 1, "allowed": []}
            cache.write_text(json.dumps(data), encoding="utf-8")
            forged, scanned = self.scan_counting(files, allow, cache)
            self.assertEqual((scanned, forged["failures"]), ([], []))
            upload, scanned = self.scan_counting(files, allow, cache, write_only=True)
            self.assertEqual(sorted(scanned), sorted(n for _, n in files))
            self.assertEqual([e["file"] for e in upload["failures"]], ["release-notes.md"])
            self.assertEqual(upload["cache"]["hits"], 0)
            # the upload run rewrote the cache from its own scan: the forged entry is gone, the clean ones are back
            self.assertNotIn(key, release.load(cache)["entries"])
            _, scanned = self.scan_counting(files, allow, cache)
            self.assertEqual(scanned, ["release-notes.md"])
        # release.ps1 passes the flag with -DraftRelease, inside step 8; and the command line takes it
        ps = (PUBREL / "release.ps1").read_text(encoding="utf-8")
        step8 = ps[ps.index("Step 8 "):ps.index("\nif ($DraftRelease) {", ps.index("Step 8 "))]
        self.assertRegex(step8, r"if \(\$DraftRelease -and \$PrivacyCache\) \{ \$cacheArgs \+= '--privacy-cache-write-only' \}")
        self.assertLess(step8.index("--privacy-cache-write-only"), step8.index("Run-Python"))
        seen = []
        for argv, want in [(["--privacy-cache-write-only"], True), ([], False)]:
            with mock.patch.object(release, "privacy_release", seen.append), \
                    mock.patch.object(sys, "argv", ["release_tools.py", "privacy-release", "--output", str(path)] + argv):
                self.assertEqual(release.main(), 0)
            self.assertIs(seen[-1].privacy_cache_write_only, want)

    def test_privacy_cache_drops_malformed_entries(self):
        """An entry not shaped as the cache writes it is dropped and its file scanned again; the step does not fail."""
        path = self.folder()
        cache = path / "cache.json"
        with self.private_rules():
            files, allow = self.cache_fixture(path, "0.38.0")
            self.scan_counting(files, allow, cache)
            data = release.load(cache)
            keys = {n: release.privacy_key(p, n) for p, n in files}
            b = keys[files[1][1]]
            self.assertEqual(sorted(data["entries"]), sorted([keys[files[0][1]], b, keys["source.tar.xz"]]))
            good = data["entries"][b]
            member = good["allowed"][0]
            for bad in ["clean", {"allowed": []}, {"files": "1", "allowed": []}, {"files": True, "allowed": []}, {"files": 0, "allowed": []},
                        {"files": 1}, {"files": 1, "allowed": "none"}, {"files": 1, "allowed": ["x"]},
                        {"files": 1, "allowed": [{k: v for k, v in member.items() if k != "member"}]},
                        {"files": 1, "allowed": [{**member, "path": None}]}]:
                data["entries"][b] = bad
                cache.write_text(json.dumps(data), encoding="utf-8")
                report, scanned = self.scan_counting(files, allow, cache)
                self.assertEqual(sorted(scanned), sorted([files[1][1], "release-notes.md"]), bad)
                self.assertIn("1 malformed", report["cache"]["note"], bad)
                self.assertEqual(report["cache"]["hits"], 2, bad)
                self.assertEqual(release.load(cache)["entries"][b], good, bad)
            # entries that are not an object at all: the whole cache is dropped, still no failure of the step
            data["entries"] = [["k", "v"]]
            cache.write_text(json.dumps(data), encoding="utf-8")
            report, scanned = self.scan_counting(files, allow, cache)
            self.assertEqual(sorted(scanned), sorted(n for _, n in files))
            self.assertIn("unreadable", report["cache"]["note"])

    def test_privacy_cache_key_keeps_the_path(self):
        """An exception by path covers that path only: the same content moved elsewhere is scanned again and fails."""
        path = self.folder()
        cache = path / "cache.json"
        with self.private_rules():
            files, allow = self.cache_fixture(path, "0.38.0")
            self.scan_counting(files, allow, cache)
            moved = files[1][0].with_name("c.dll")
            moved.write_bytes(files[1][0].read_bytes())
            files = [files[0], (moved, files[1][1].replace("b.dll", "c.dll"))] + files[2:]
            report, scanned = self.scan_counting(files, allow, cache)
            self.assertIn(files[1][1], scanned)
            self.assertIn(files[1][1], [e["file"] for e in report["failures"]])

    def test_privacy_fingerprint_follows_python_and_unicode(self):
        """What isprintable() accepts comes from the Unicode database: a new Python can change which strings are checked."""
        import unicodedata
        base = release.privacy_fingerprint(privacy)
        with mock.patch.object(unicodedata, "unidata_version", "1.0.0"):
            self.assertNotEqual(release.privacy_fingerprint(privacy), base)
        major, minor, micro = sys.version_info[:3]
        with mock.patch.object(sys, "version_info", (major, minor + 1, 0)):
            self.assertNotEqual(release.privacy_fingerprint(privacy), base)
        with mock.patch.object(sys, "version_info", (major, minor, micro + 1)):
            self.assertEqual(release.privacy_fingerprint(privacy), base)

    def test_allowlist_does_not_allow_modified_file(self):
        path = self.folder()
        allow = path / "allow.json"
        allow.write_text('{"exceptions": []}', encoding="utf-8")
        file = path / "author.txt"
        file.write_text("Third Party " + "Plon" + "kett", encoding="utf-8")
        with self.private_rules():
            first = privacy.scan_files([(file, file.name)], allow)
            entry = {k: first["failures"][0][k] for k in ["file_sha256", "rule", "string_sha256"]}
            allow.write_text(json.dumps({"exceptions": [entry]}), encoding="utf-8")
            self.assertFalse(privacy.scan_files([(file, file.name)], allow)["failures"])
            file.write_bytes(file.read_bytes() + b"\nextra")
            self.assertTrue(privacy.scan_files([(file, file.name)], allow)["failures"])

    def test_notes_reject_wrong_hash_size_duplicate_and_missing(self):
        path = self.folder()
        sums = path / "SHA256SUMS.txt"
        sums.write_text("a" * 64 + "  main.zip\n", encoding="utf-8")
        notes = path / "notes.md"
        row = "| `main.zip` | 1,024 字节 | `" + "a" * 64 + "` |\n"
        notes.write_text(row, encoding="utf-8")
        checks.check_notes(notes, sums, {"main.zip": 1024})
        for bad in [row.replace("a" * 64, "b" * 64), row.replace("1,024", "1,025"), row + row, ""]:
            notes.write_text(bad, encoding="utf-8")
            with self.assertRaises(ValueError):
                checks.check_notes(notes, sums, {"main.zip": 1024})

    def test_scoped_allowlist_allows_only_same_upstream_line(self):
        path = self.folder()
        allow = path / "allow.json"
        allow.write_text('{"exceptions": []}', encoding="utf-8")
        file = path / "author.txt"
        file.write_text("Third Party " + "Plon" + "kett", encoding="utf-8")
        with self.private_rules():
            first = privacy.scan_files([(file, file.name)], allow)
            entry = {k: first["failures"][0][k] for k in ["path", "rule", "string_sha256"]}
            allow.write_text(json.dumps({"exceptions": [entry]}), encoding="utf-8")
            file.write_bytes(file.read_bytes() + b"\nunrelated edit")
            self.assertFalse(privacy.scan_files([(file, file.name)], allow)["failures"])
            file.write_bytes(file.read_bytes() + ("\nQwer" + "zy").encode())
            self.assertTrue(privacy.scan_files([(file, file.name)], allow)["failures"])
            self.assertTrue(privacy.scan_files([(file, "different-path")], allow)["failures"])

    def package(self, path):
        """A tiny release tree with its manifest and the community files next to it, as assemble leaves them."""
        assets, own = self.community_inputs(path / "inputs")
        data = {"build": "mas33", "version": "0.33.0", "upstream": "37.2.10", "min_automas": "5.7.0", "own": own,
                "packages": release.release_records.release_packages("0.33.0")}
        release.save(path / "snapshot.json", data)
        tree = path / "release/ModAVD-0.33.0-win-x64"
        (tree / "sdk/emulator").mkdir(parents=True)
        (tree / "sdk/emulator/data").write_bytes(b"correct")
        release.write_manifest(tree, data)
        (path / "removed-files.txt").write_text("excluded\n", encoding="utf-8")
        release.stage_community(own, assets, release.full_package_folder(path, data))
        return tree

    def write_full_zip(self, out):
        """`release_tools.py full-package`, with Python in the place of 7-Zip (not on every CI machine)."""
        def add(program, *args, cwd):
            self.assertEqual((program, args[0], args[-1]), ("7z", "a", "*"))
            with zipfile.ZipFile(args[-2], "a") as z:
                for p in sorted(Path(cwd).rglob("*")):
                    if p.is_file():
                        z.write(p, p.relative_to(cwd).as_posix())
        with mock.patch.object(release, "run", side_effect=add):
            release.full_package(SimpleNamespace(output=str(out), sevenzip="7z"))

    def write_zip(self, archive, tree, prefix, override=None, raw_names=None):
        with zipfile.ZipFile(archive, "w") as z:
            for p in sorted(tree.rglob("*")):
                if p.is_file():
                    rel = p.relative_to(tree).as_posix()
                    info = zipfile.ZipInfo(prefix + rel)
                    # ZipInfo normalizes native separators on Windows; set raw names after construction.
                    info.filename = (raw_names or {}).get(rel, info.filename)
                    z.writestr(info, (override or {}).get(rel, p.read_bytes()))

    def test_zip_rejects_backslash_top_folder_and_content_mismatch(self):
        path = self.folder()
        tree = self.package(path)
        main = path / "ModAVD-0.33.0-win-x64.zip"
        self.write_zip(main, tree, "")
        self.write_full_zip(path)
        release.verify_zip(SimpleNamespace(output=str(path)))
        # A versioned top-level folder would make every MirrorChyan diff a full package.
        for bad in [lambda: self.write_zip(main, tree, "", raw_names={"sdk/emulator/data": "sdk\\emulator/data"}),
                    lambda: self.write_zip(main, tree, "", {"sdk/emulator/data": b"wrong"}),
                    lambda: self.write_zip(main, tree, "ModAVD-0.33.0-win-x64/")]:
            bad()
            with self.assertRaises(ValueError):
                release.verify_zip(SimpleNamespace(output=str(path)))

    def test_full_package_is_the_standard_one_plus_the_registered_files(self):
        """ModAVD#781: nothing but the files of the selected community releases and their notice on top, the same manifest."""
        path = self.folder()
        tree = self.package(path)
        data = release.load(path / "snapshot.json")
        standard, full = (path / p["file"] for p in data["packages"])
        self.assertEqual([p.name for p in (standard, full)], ["ModAVD-0.33.0-win-x64.zip", "ModAVD-0.33.0-win-x64-full.zip"])
        self.write_zip(standard, tree, "")
        args = SimpleNamespace(output=str(path))
        with self.assertRaises(FileNotFoundError):   # one of the two is missing
            release.verify_zip(args)
        self.write_full_zip(path)
        release.verify_zip(args)
        with zipfile.ZipFile(standard) as a, zipfile.ZipFile(full) as b:
            self.assertEqual(a.read(release.MANIFEST), b.read(release.MANIFEST))
            extra = {n: b.read(n) for n in set(b.namelist()) - set(a.namelist())}
            self.assertEqual({n: b.read(n) for n in a.namelist()}, {n: a.read(n) for n in a.namelist()})
        self.assertEqual(sorted(extra), ["LICENSES/ModAVD-FlutterUI-NOTICE.txt", "LICENSES/ModAVD-NuxtUI-NOTICE.txt",
                                         "LICENSES/ModAVD-community-NOTICE.txt", "ModAVD-FlutterUI(beta).exe",
                                         "ModAVD-NuxtUI(beta).exe", "ui/flutter/data/app.so", "ui/flutter/flutter_windows.dll"])
        self.assertEqual(extra["ModAVD-FlutterUI(beta).exe"], b"community_flutter ModAVD.exe")
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.write_full_zip(path)

        folder = release.full_package_folder(path, data)
        good = full.read_bytes()
        def rewrite(change):
            with zipfile.ZipFile(io.BytesIO(good)) as z:
                files = {n: z.read(n) for n in z.namelist()}
            change(files)
            with zipfile.ZipFile(full, "w") as z:
                for name, body in files.items():
                    z.writestr(name, body)
        for name, change in {
                "ModAVD-NuxtUI(beta).exe": lambda f: f.pop("ModAVD-NuxtUI(beta).exe"),
                "ui/flutter/data/app.so": lambda f: f.update({"ui/flutter/data/app.so": b"other build"}),
                "tools/modavd-extra.exe": lambda f: f.update({"tools/modavd-extra.exe": b"x"}),
                "UI/flutter/data/app.so": lambda f: f.update({"UI/flutter/data/app.so": b"x"}),
                "sdk/emulator/data": lambda f: f.update({"sdk/emulator/data": b"wrong"}),
                release.MANIFEST: lambda f: f.update({release.MANIFEST: f[release.MANIFEST] + b"\n"}),
                release.COMMUNITY_NOTICE: lambda f: f.update({release.COMMUNITY_NOTICE: b"other"})}.items():
            with self.subTest(changed=name):
                rewrite(change)
                with self.assertRaisesRegex(ValueError, "is not the standard package plus.*" + re.escape(name)):
                    release.verify_zip(args)
        full.write_bytes(good)
        release.verify_zip(args)
        # The folder the ZIP is made from (and the privacy scan reads) is held to the same releases.
        (folder / "ui/flutter/new.dll").write_bytes(b"x")
        with self.assertRaisesRegex(ValueError, "differ from the selected community releases.*ui/flutter/new.dll"):
            release.verify_zip(args)
        (folder / "ui/flutter/new.dll").unlink()
        for files, error in (({"sdk/emulator/Data": "0" * 64}, "not registered"), ({"ui/flutter/x": "0" * 64}, "differ from")):
            with self.subTest(files=files):
                own = {**data["own"], "community": {**data["own"]["community"], "files": {**data["own"]["community"]["files"], **files}}}
                release.save(path / "snapshot.json", {**data, "own": own})
                with self.assertRaisesRegex(ValueError, error):
                    release.verify_zip(args)

    def test_standard_package_has_no_trace_of_a_community_interface(self):
        path = self.folder()
        tree = self.package(path)
        main = path / "ModAVD-0.33.0-win-x64.zip"
        data = release.load(path / "snapshot.json")
        self.write_zip(main, tree, "")
        self.assertIn("sdk/emulator/data", release.verify_standard_zip(path, data))
        for rel, body, error in (("ModAVD-NuxtUI(beta).exe", b"x", "only the full package may have"),
                                 ("modavd-flutterui(BETA).exe", b"x", "only the full package may have"),
                                 ("ui/Flutter/x.dll", b"x", "only the full package may have"),
                                 ("LICENSES/ModAVD-NuxtUI-NOTICE.txt", b"x", "only the full package may have"),
                                 (release.COMMUNITY_NOTICE, b"x", "only the full package may have"),
                                 ("LICENSES/NOTICE.txt", b"ModAVD-NuxtUI community manager", "NOTICE.txt names ModAVD-NuxtUI"),
                                 ("LICENSES/NOTICE.csv", b"ModAVD-FlutterUI", "NOTICE.csv names ModAVD-FlutterUI"),
                                 ("sdk/emulator/NOTICE.txt", b"ModAVD-FlutterUI", "emulator/NOTICE.txt names")):
            with self.subTest(rel=rel):
                (tree / rel).parent.mkdir(parents=True, exist_ok=True)
                (tree / rel).write_bytes(body)
                release.write_manifest(tree, data)
                self.write_zip(main, tree, "")
                with self.assertRaisesRegex(ValueError, error):
                    release.verify_standard_zip(path, data)
                with self.assertRaisesRegex(ValueError, error):   # so no full package is made from it either
                    self.write_full_zip(path)
                self.assertFalse((path / "ModAVD-0.33.0-win-x64-full.zip").exists())
                (tree / rel).unlink()

    def test_records_list_every_package(self):
        path = self.folder()
        tree = self.package(path)
        args = SimpleNamespace(output=str(path), changelog=str(path / "changelog.json"))
        (path / "source").mkdir()
        (path / "source/a.tar").write_bytes(b"source")
        (path / "source/SHA256SUMS.txt").write_text(self.sums_line("a.tar", b"source"), encoding="utf-8")
        (path / "ModAVD-0.33.0-sources.zip").write_bytes(b"sources")
        self.write_zip(path / "ModAVD-0.33.0-win-x64.zip", tree, "")
        with self.assertRaisesRegex(ValueError, "exactly these packages and sources: .*-win-x64-full.zip"):
            release.sums(args)
        self.write_full_zip(path)
        (path / "ModAVD-0.33.0-linux-x64.zip").write_bytes(b"not in the list")
        with self.assertRaisesRegex(ValueError, "exactly these packages"):
            release.sums(args)
        (path / "ModAVD-0.33.0-linux-x64.zip").unlink()
        release.sums(args)
        assets = release.load(path / "release-assets.json")
        self.assertEqual({n: (r["platform"], r["full"]) for n, r in assets.items() if "platform" in r},
                         {"ModAVD-0.33.0-win-x64.zip": ("win-x64", False), "ModAVD-0.33.0-win-x64-full.zip": ("win-x64", True)})
        packages = release.load(path / "snapshot.json")["packages"]
        self.assertEqual(release.release_records.recorded_packages("0.33.0", assets), packages)
        self.assertEqual(set(release.read_sums(path / "SHA256SUMS.txt")), {p["file"] for p in packages} | {"ModAVD-0.33.0-sources.zip"})
        release.save(path / "changelog.json", [{"version": "v0.33.0", "build": 33, "min_automas": "5.7.0", "changes": {"修复": ["一处"]},
                                                "changes_en": {"Fixed": ["one"]}}])
        release.notes(args)
        text = (path / "release-notes.md").read_text(encoding="utf-8")
        rows = re.findall(r"(?m)^\| `([^`]+)` \|", text)
        self.assertEqual(rows, [*(p["file"] for p in packages), "ModAVD-0.33.0-sources.zip"])
        self.assertIn("不用社区界面就下标准包", text)
        # An updater before ModAVDManager 1.1.0 (package 0.56.0) deletes them with the old manifest's other files.
        self.assertIn("从 0.56.0 及以后的版本更新，已有的社区界面原样留着；从更早的版本更新会被移除", text)
        self.assertNotIn("full 包", text.split(checks.SEPARATOR)[0])

    PORT_NOTES = {"linux": "解压后运行 `./modavd-gui`。\n\nUnpack it and run `./modavd-gui`.\n", "macos": "把 ModAVD 拖进应用程序。\n\nMove ModAVD to Applications.\n"}

    def platform_output(self, windows, platforms=("linux-x64",)):
        """An output folder up to its announcement, the record of each platform's package, and the arguments."""
        path = self.folder() / ("windows" if windows else "linux")
        out, assets = path / "out", [path / f"{platform}.json" for platform in platforms]
        path.mkdir(parents=True)
        repo = path / "repo"
        self.commit_files(repo, {"patches/series.json": b"[]\n", "patches/BASE.md": self.next_engine_base(
            path, "| 0.32.0 | 0.32.0 | " + "0" * 64 + " | engine/goldfish/1 | " + self.qemu_base() + " | " + self.gfxstream_base() + " |").read_bytes(),
                                 "release/0.32.0.engine-sources.json": b'{"tag": "v0.31.0"}\n'}, "v0.32.0")
        args = SimpleNamespace(output=str(out), changelog=str(path / "changelog.json"), platform_record=list(map(str, assets)), build="0.53.0", version="0.33.0",
                               patch=0, repository=str(repo), resolved_components=str(PUBREL / "fixtures/components.resolved.fixture.json"))
        release.save(args.changelog, [{"version": "v0.33.0", "build": 33 if windows else "0.53.0",
                                       "min_automas": "5.7.0" if windows else "5.9.0-beta.1",
                                       "changes": {"修复": ["一处"]}, "changes_en": {"Fixed": ["one"]}}])
        if windows:
            tree = self.package(out)
            (out / "source").mkdir()
            (out / "source/a.txt").write_bytes(b"source")
            (out / "source/SHA256SUMS.txt").write_text(self.sums_line("a.txt", b"source"), encoding="utf-8")
            (out / "ModAVD-0.33.0-sources.zip").write_bytes(b"sources")
            self.write_zip(out / "ModAVD-0.33.0-win-x64.zip", tree, "")
            self.write_full_zip(out)
            release.sums(args)
            release.notes(args)
        for platform, path in zip(platforms, assets):
            names = release.release_records.release_files("0.33.0", [release.release_records.platform_package("0.33.0", platform)])
            release.save(path, {"platform": platform, "repo": "ModAVD/ModAVDPrebuilts", "tag": f"package-{platform}-v0.33.0",
                                "files": {n: {"bytes": 1000 + i, "sha256": hashlib.sha256(n.encode()).hexdigest()} for i, n in enumerate(names)}})
        return out, assets, args

    @contextlib.contextmanager
    def port_notes(self):
        import desktop_package
        root = WORK / f"{self._testMethodName}-notes"
        for port, text in self.PORT_NOTES.items():
            path = root / "ports" / port / "RELEASE-NOTES.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        with mock.patch.object(desktop_package, "REPO", root):
            yield

    def test_linux_package_joins_the_windows_ones_and_leaves_again(self):
        out, (record,), args = self.platform_output(True)
        published = ("SHA256SUMS.txt", "release-assets.json", "release-notes.md")

        def state():
            return {p.name: p.read_bytes() for p in out.iterdir() if p.is_file()}
        windows = state()
        with self.port_notes():
            release.platforms(args)
            both = state()
            release.platforms(args)
            self.assertEqual(state(), both)
            files = [*(p["file"] for p in release.release_records.release_packages("0.33.0")), "ModAVD-0.33.0-sources.zip",
                     "ModAVD-0.33.0-linux-x64.tar.gz", "ModAVD-0.33.0-linux-x64-sources.tar.gz"]
            text = both["release-notes.md"].decode("utf-8")
            self.assertEqual(re.findall(r"(?m)^\| `([^`]+)` \|", text), files)
            self.assertEqual(set(release.read_sums(out / "SHA256SUMS.txt")), set(files))
            records = json.loads(both["release-assets.json"])
            self.assertEqual([p["file"] for p in release.release_records.recorded_packages("0.33.0", records)], files[:2] + files[3:4])
            self.assertNotIn("platform", records[files[4]])
            self.assertIn("### Linux x64\n\n解压后运行 `./modavd-gui`。", text.replace("\r\n", "\n"))
            self.assertNotIn("Linux", text.split(checks.SEPARATOR)[0])
            for name in windows.keys() - {*published, "snapshot.json"}:
                self.assertEqual(both[name], windows[name])
            self.assertEqual(release.load(out / "logs/platforms.json"),
                             {"linux-x64": {"repo": "ModAVD/ModAVDPrebuilts", "tag": "package-linux-x64-v0.33.0"}})
            # Another build of the Linux package replaces the first one.
            data = release.load(record)
            data["files"][files[3]] = {"bytes": 7, "sha256": "7" * 64}
            release.save(record, data)
            release.platforms(args)
            self.assertEqual(release.read_sums(out / "SHA256SUMS.txt")[files[3]], "7" * 64)
            self.assertIn(f"| `{files[3]}` | 7 字节 | `{'7' * 64}` |", (out / "release-notes.md").read_text(encoding="utf-8"))
            args.platform_record = None
            release.platforms(args)
            self.assertEqual(state(), windows)   # byte for byte what a release for Windows alone publishes
            args.platform_record = [str(record)]
            for name in ("ModAVD-0.33.1-linux-x64.tar.gz", "ModAVD-0.33.0-win-x64.zip"):
                release.save(record, {**data, "files": {**data["files"], name: {"bytes": 1, "sha256": "1" * 64}}})
                with self.assertRaisesRegex(ValueError, "is not the record of ModAVD-0.33.0-linux-x64.tar.gz"):
                    release.platforms(args)
            self.assertEqual(state(), windows)

    def test_linux_package_that_got_its_version_in_the_packaging_run(self):
        """What is taken in names the registration only. The files, and the components to announce, are in the records of the run."""
        out, (record,), args = self.platform_output(True)
        made = release.load(record)
        registered = {"repo": made.pop("repo"), "tag": made.pop("tag"), "files": {"ModAVD-linux-x64.tar.gz": "1" * 64, "ModAVD-linux-x64-sources.tar.gz": "2" * 64}}
        made |= {"registered": registered, "components": {"manager": "1.13.0", "digitalis": "1.2.6"}}
        release.save(record, {"platform": "linux-x64", "registered": registered})
        with self.port_notes():
            for there in (None, {**made, "registered": {**registered, "files": {}}}):   # not assembled there, or from another registration
                if there:
                    release.save(out / "platforms/linux-x64.json", there)
                with self.assertRaisesRegex(ValueError, "did not put the version into the linux-x64 package that is registered now"):
                    release.platforms(args)
            release.save(out / "platforms/linux-x64.json", made)
            release.platforms(args)
            release.platforms(args)
            name = "ModAVD-0.33.0-linux-x64.tar.gz"
            assets = release.load(out / "release-assets.json")
            self.assertEqual(assets[name], {**made["files"][name], "platform": "linux-x64", "full": False, "registered": registered, "components": made["components"]})
            self.assertEqual(set(assets["ModAVD-0.33.0-linux-x64-sources.tar.gz"]), {"bytes", "sha256"})
            self.assertEqual(release.release_records.recorded_packages("0.33.0", assets)[2]["file"], name)
            self.assertEqual(release.load(out / "logs/platforms.json"), {"linux-x64": {k: registered[k] for k in ("repo", "tag")}})
            text = (out / "release-notes.md").read_text(encoding="utf-8")
            self.assertIn("### Linux x64\n\n这个包里的管理器是 1.13.0，Digitalis 是 1.2.6。\nThis package has Manager 1.13.0 and Digitalis 1.2.6.\n\n解压后运行", text)
            release.save(out / "platforms/linux-x64.json", {**made, "components": {"manager": "1.13.0"}})
            release.platforms(args)
            self.assertIn("这个包里的管理器是 1.13.0。\nThis package has Manager 1.13.0.\n\n解压后运行", (out / "release-notes.md").read_text(encoding="utf-8"))

    def test_every_combination_of_platforms(self):
        """Windows with neither, either or both of the others: the table, the checksums, the records and the announcement
        follow, and what is not in this release is gone from its records."""
        out, (linux, mac), args = self.platform_output(True, ("linux-x64", "macos-arm64"))
        windows = [*(p["file"] for p in release.release_records.release_packages("0.33.0")), "ModAVD-0.33.0-sources.zip"]
        files = {str(linux): ["ModAVD-0.33.0-linux-x64.tar.gz", "ModAVD-0.33.0-linux-x64-sources.tar.gz"],
                 str(mac): ["ModAVD-0.33.0-macos-arm64.zip", "ModAVD-0.33.0-macos-arm64-sources.tar.gz"]}
        headings = {str(linux): "### Linux x64\n\n" + self.PORT_NOTES["linux"], str(mac): "### macOS arm64\n\n" + self.PORT_NOTES["macos"]}
        with self.port_notes():
            for folders in ([str(mac)], [str(mac), str(linux)], [str(linux)], [], [str(linux), str(mac)], None):
                args.platform_record = folders
                release.platforms(args)
                chosen = [f for f in files if f in (folders or [])]   # Linux first, whatever the order of the folders
                names = windows + [n for f in chosen for n in files[f]]
                text = (out / "release-notes.md").read_text(encoding="utf-8")
                with self.subTest(folders=folders):
                    self.assertEqual(re.findall(r"(?m)^\| `([^`]+)` \|", text), names)
                    self.assertEqual(set(release.read_sums(out / "SHA256SUMS.txt")), set(names))
                    self.assertEqual({p.name for p in out.glob("ModAVD-*")}, set(windows))   # the others stay on GitHub
                    self.assertEqual([p["file"] for p in release.release_records.recorded_packages("0.33.0", release.load(out / "release-assets.json"))],
                                     windows[:2] + [files[f][0] for f in chosen])
                    self.assertEqual([h in text for h in headings.values()], [f in chosen for f in headings])
                    self.assertEqual(text.count("本页其余的包内容和源码说明针对 Windows 的包"), bool(chosen))
                    self.assertNotRegex(text.split(checks.SEPARATOR)[0], "Linux|macOS")
            args.platform_record = [str(mac), str(mac)]
            with self.assertRaisesRegex(ValueError, "two records for macos-arm64"):
                release.platforms(args)

    def test_release_without_windows(self):
        out, (assets,), args = self.platform_output(False)
        with mock.patch.object(release, "HISTORY", out.parent / "history"), self.port_notes():
            release.platforms_only(args)
            data = release.load(out / "snapshot.json")
            self.assertEqual((data["packages"], data["upstream"], data["component_resolution_sha256"]),
                             ([], "0.32.0", release.sha(args.resolved_components)))
            self.assertEqual((out / "patches/series.json").read_bytes(), b"[]\n")
            self.assertEqual(release.load(out / "source/engine-sources.json"), {"tag": "v0.31.0"})
            args.platform_record = None
            with self.assertRaisesRegex(ValueError, "needs --platform-record"):
                release.platforms(args)
            args.platform_record = [str(assets)]
            release.platforms(args)
        text = (out / "release-notes.md").read_text(encoding="utf-8")
        files = ["ModAVD-0.33.0-linux-x64.tar.gz", "ModAVD-0.33.0-linux-x64-sources.tar.gz"]
        self.assertEqual(re.findall(r"(?m)^\| `([^`]+)` \|", text), files)
        self.assertEqual(list(release.read_sums(out / "SHA256SUMS.txt")), sorted(files))
        for absent in ("win-x64", "Mirror酱", ".zip", "右键"):
            self.assertNotIn(absent, text)
        self.assertIn("没有 Windows 的更新", text)
        self.assertEqual(checks.check_announcement(text, "v0.33.0", "0.53.0")["upstream"], "0.32.0")

    def check_macos_without_windows(self, platforms):
        out, _, args = self.platform_output(False, platforms)
        with mock.patch.object(release, "HISTORY", out.parent / "history"), self.port_notes():
            release.platforms_only(args)
            release.platforms(args)
        text = (out / "release-notes.md").read_text(encoding="utf-8")
        packages = [release.release_records.platform_package("0.33.0", p) for p in platforms]
        self.assertEqual(re.findall(r"(?m)^\| `([^`]+)` \|", text), release.release_records.release_files("0.33.0", packages))
        self.assertEqual(release.release_records.recorded_packages("0.33.0", release.load(out / "release-assets.json")), packages)
        self.assertIn("### macOS arm64\n\n" + self.PORT_NOTES["macos"], text)
        self.assertIn("源码 / Sources: `ModAVD-0.33.0-macos-arm64-sources.tar.gz`", text)
        self.assertEqual("### Linux x64" in text, "linux-x64" in platforms)
        self.assertNotIn("win-x64", text)
        self.assertIn("没有 Windows 的更新", text)

    def test_release_for_macos_alone(self):
        self.check_macos_without_windows(["macos-arm64"])

    def test_release_for_linux_and_macos(self):
        self.check_macos_without_windows(["linux-x64", "macos-arm64"])

    def test_archives_inside_archives_are_scanned(self):
        """What may stay in one is recognised as in an archive of its own."""
        path = self.folder()

        def archive(name, member, content, mode):
            with tarfile.open(name, mode) as tar:
                info = tarfile.TarInfo(member)
                info.size = len(content)
                tar.addfile(info, io.BytesIO(content))
        archive(path / "up.tar.xz", "up/AUTHORS", b"Plon" + b"kett", "w:xz")
        outer = path / "ModAVD-0.33.0-linux-x64-sources.tar.gz"
        archive(outer, "src/up.tar.xz", (path / "up.tar.xz").read_bytes(), "w:gz")
        allow, cache, files = path / "allow.json", path / "cache.json", [(outer, outer.name)]
        release.save(allow, {"exceptions": []})
        with self.private_rules():
            entry = release.cached_privacy_scan(privacy, files, allow, cache)["failures"][0]
            self.assertEqual((entry["file"], entry["path"]), (f"{outer.name}!src/up.tar.xz!up/AUTHORS", "up/AUTHORS"))
            release.save(allow, {"exceptions": [{k: entry[k] for k in ("path", "rule", "string_sha256")}]})
            for hits in (0, 1):
                report = release.cached_privacy_scan(privacy, files, allow, cache)
                self.assertEqual((report["failures"], len(report["allowed"]), report["files_scanned"], report["cache"]["hits"]), ([], 1, 2, hits))

    def test_privacy_scan_reads_the_community_files(self):
        path = self.folder()
        self.package(path)
        for name in ("patches/a", "source/a", "SHA256SUMS.txt", "release-assets.json", "release-notes.md"):
            (path / name).parent.mkdir(exist_ok=True)
            (path / name).write_text("x\n", encoding="utf-8")
        with self.private_rules() as rules:
            args = SimpleNamespace(output=str(path), private_rules=str(rules))
            release.privacy_release(args)
            (path / "release/ModAVD-0.33.0-win-x64-full/ui/flutter/data/app.so").write_bytes(b"Third Party Plon" + b"kett")
            with self.assertRaisesRegex(ValueError, "Privacy failures"):
                release.privacy_release(args)
        self.assertIn("-full/ui/flutter/data/app.so", release.load(path / "logs/privacy.json")["failures"][0]["file"])

    def test_manifest_covers_every_file_exactly(self):
        path = self.folder()
        tree = self.package(path)
        manifest = checks.check_manifest(tree)
        self.assertEqual((manifest["version"], manifest["platform"]), ("v0.33.0", "win-x64"))
        (tree / "extra").write_bytes(b"new")
        with self.assertRaises(ValueError):
            checks.check_manifest(tree)
        (tree / "extra").unlink()
        (tree / "sdk/emulator/data").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            checks.check_manifest(tree)

    def test_manifest_build_is_not_the_version(self):
        """Since 0.41 the version counts on its own: 0.41.0 can be mas-40. The build only has to be a build number."""
        path = self.folder()
        tree = self.package(path)
        manifest = tree / release.MANIFEST
        for version, build in [("0.41.0", "mas40"), ("0.42.0", "mas41"), ("0.41.1", "mas40"), ("0.40.0", "mas40")]:
            release.write_manifest(tree, {"build": build, "version": version, "upstream": "37.2.10", "min_automas": "5.7.0"})
            data = checks.check_manifest(tree)
            self.assertEqual((data["version"], data["build"]), ("v" + version, int(build[3:])))
        # from 0.42 the build is written as the version it was built for, the same string as Pkg.BuildId
        for version, build in [("0.42.0", "0.42"), ("0.42.3", "0.42.0")]:
            release.write_manifest(tree, {"build": build, "version": version, "upstream": "37.2.10", "min_automas": "5.7.0"})
            data = checks.check_manifest(tree)
            self.assertEqual((data["version"], data["build"]), ("v" + version, "0.42.0"))
        good = release.load(manifest)
        for field, value in [("build", 0), ("build", "40"), ("build", True), ("build", None), ("version", "0.41.0"),
                             ("version", "v0.41"), ("build", "0.42"), ("build", "v0.42.0"), ("build", "mas-42")]:
            release.save(manifest, {**good, field: value})
            with self.assertRaises(ValueError):
                checks.check_manifest(tree)

    def qemu_base(self):
        return next((g["base"] for g in release.next_series() if g["repo"] == "third_party/qemu"), "1" * 40)

    def gfxstream_base(self):
        return next((g["base"] for g in release.next_series() if g["repo"] == "hardware/google/gfxstream"), "2" * 40)

    def libslirp_upstream(self):
        """The upstream entry build-next.ps1 adds when this checkout has a engine/libslirp group."""
        return [{"name": "libslirp", "path": g["repo"], "commit": g["base"]}
                for g in release.next_series() if g["repo"] == "third_party/libslirp"]

    def engine_artifact(self, root, version="0.50.0", files=None, marker=None, with_marker=True,
                        groups=None, stock_only=False, upstream=None):
        """A small stand-in for the new engine's built ZIP (the emulator/ layer) and its build-next-manifest.json
        (schema 2: each group's head and the upstream commits). Its groups are this checkout's planned engine/
        series unless `groups` gives others."""
        files = {"emulator.exe": b"next-emulator", "bin/qemu-system-x86_64.exe": b"next-qemu",
                 "lib/qemu/gfxstream_backend.dll": b"extra"} if files is None else dict(files)
        if groups is None:
            groups = [{**g, "replayed": True, "head": "c" * 40} for g in release.next_series()]
        if marker is None:
            base = next((g["base"] for g in groups if g.get("repo") == "hardware/generic/goldfish"), "b" * 40)
            marker = {"version": version, "base_commit": base,
                      "sha256": {n: hashlib.sha256(d).hexdigest() for n, d in files.items() if n in release.ENGINE_MARKER_FILES}}
        entries = dict(files)
        libraries = engine_notices.load_registry()
        entries.setdefault("notice.md", "".join(f"## {h}\n" for h in sorted(set(libraries["covered"].values()))).encode())
        if with_marker:
            entries[release.ENGINE_MARKER] = json.dumps(marker).encode()
        zip_name = "sdk-repo-windows-emulator-developer.zip"
        archive = root / zip_name
        with zipfile.ZipFile(archive, "w") as z:
            for name, data in entries.items():
                z.writestr("emulator/" + name, data)
        if upstream is None:
            upstream = [{"name": "qemu", "path": "third_party/qemu", "commit": self.qemu_base()},
                        {"name": "gfxstream", "path": "hardware/google/gfxstream", "commit": self.gfxstream_base()},
                        *self.libslirp_upstream()]
        manifest = {"schema": 2, "engine": "emu-main-next", "stockOnly": stock_only, "groups": groups,
                    "upstream": upstream, "linkedLibraries": {f: ["zlib"] for f in libraries["built"] if f in files},
                    "artifact": {"name": zip_name, "size": archive.stat().st_size, "sha256": release.sha(archive),
                                 "removedEntries": ["bin/android.exe"],
                                 "marker": {"path": "emulator/" + release.ENGINE_MARKER, "version": version}}}
        path = root / "build-next-manifest.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        return archive, path

    def sdk_fixture(self, root, window=False):
        """A tiny classic engine tree and the policy files that describe it (one optional window group)."""
        sdk = root / "sdk"
        files = {"emulator.exe": b"classic", "lib/x.dll": b"x", "resources/modavd/libmodavd_bridge.so": b"bridge"}
        if window:
            files["fishtank.exe"] = b"window"
        for rel, data in files.items():
            (sdk / rel).parent.mkdir(parents=True, exist_ok=True)
            (sdk / rel).write_bytes(data)
        payload = root / "payload.SHA256SUMS.txt"
        payload.write_text(hashlib.sha256(b"bridge").hexdigest() + "  resources/modavd/libmodavd_bridge.so\n", encoding="utf-8")
        inventory = root / "inventory.csv"
        inventory.write_text('"文件","结论"\n' + "".join(f'"{n}","可以发"\n' for n in
                                                       ["emulator.exe", "lib/x.dll", "resources/modavd/libmodavd_bridge.so"]),
                             encoding="utf-8-sig")
        optional = root / "optional.csv"
        optional.write_text('"组","文件","结论"\n"window","fishtank.exe","可以发"\n', encoding="utf-8-sig")
        return sdk, inventory, optional, payload

    def test_next_ksu_profile_and_cache(self):
        root = self.folder()
        text = next_profile_go()
        profile, _ = release.parse_next_ksu(text)
        self.assertEqual(profile["directory"], "sdk/emulator/engine-next/kernelsu/3.3.2/android16-6.12")
        self.assertIsNone(release.next_ksu_pin(profile))
        apk = next(line for line in text.splitlines(True) if 'Name: "manager.apk"' in line)
        for bad in [text.replace(apk, apk * 2), text.replace(apk, apk.replace('"manager.apk", IsManager: true', '"unknown"')),
                    text.replace(apk, apk.replace("Size: 7", "Size: len(x)")),
                    text.replace("IsManager: true, ", ""), text.replace("32767-release.apk", "32767-debug.apk"),
                    text.replace('"ksud"', '"ksuinit"'), text.replace("android16", "../android16"),
                    text.replace("nextURL +", "other +"), text.replace("github.com", "example.org"),
                    text.replace("v3.3.2/", "v3.3.1/"), text.replace("Size: 4", "Size: len(x)")]:
            with self.assertRaisesRegex(ValueError, "WindowsX64API37Profile"):
                release.parse_next_ksu(bad)
        args = SimpleNamespace(output=root / "release")
        record = profile["files"]["ksuinit"]
        path = root / "ksuinit"
        path.write_bytes(b"oops")
        with mock.patch.object(release.pins, "ensure_assets", return_value={record["asset"]: path}) as fetch:
            with self.assertRaisesRegex(ValueError, "ksuinit.*SHA-256"):
                release.ksu_input(args, record)
            path.write_bytes(b"init")
            self.assertEqual(release.ksu_input(args, record), path)
            self.assertEqual(fetch.call_args.args[2],
                             {"repo": release.KERNELSU_REPO, "tag": "upstream-v3.3.2"})
            self.assertEqual(fetch.call_args.kwargs["dynamic"], ("ksuinit-x86_64",))
            path.write_bytes(b"bad")
            with self.assertRaisesRegex(ValueError, "ksuinit.*size"):
                release.ksu_input(args, record)

    def test_manager_ksu_profile_accepts_mirror_and_historical_sources(self):
        old = next_profile_go()
        direct = release.parse_next_ksu(old)[0]
        mirror_url = "https://github.com/ModAVD/ModAVDKernelSU/releases/download/upstream-v3.3.2/"
        old_url = "https://github.com/tiann/KernelSU/releases/download/v3.3.2/"
        mirrored_text = old.replace(old_url, mirror_url)
        mirror = release.parse_next_ksu(mirrored_text)[0]
        stock_lkm = "lkm-x86_64-android16-6.12_kernelsu.ko"
        self.assertIsNone(release.next_ksu_pin(mirror))
        self.assertIn(mirror_url, release.ksu_sources(mirror)[1])
        custom_text = mirrored_text.replace(f'nextURL + "{stock_lkm}"',
            f'"https://github.com/ModAVD/ModAVDKernelSU/releases/download/v1.0.0/{NEXT_KSU_FILE}"')
        current = release.parse_next_ksu(custom_text)[0]
        self.assertEqual(release.next_ksu_pin(current)[:2], ("v1.0.0", NEXT_KSU_FILE))
        self.assertIn("/tree/v1.0.0", release.ksu_sources(current)[1])
        root = self.folder() / "cache"
        for name, old_file in direct["files"].items():
            path = Path("kernelsu") / "upstream-v3.3.2" / old_file["asset"]
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(NEXT_KSU_BYTES[name])
            with mock.patch.object(release.pins, "run", side_effect=AssertionError("offline")):
                args = SimpleNamespace(components_dir=root)
                self.assertEqual(release.ksu_input(args, old_file), target)
                self.assertEqual(release.ksu_input(args, mirror["files"][name]), target)
                target.write_bytes(b"?" * target.stat().st_size)
                with self.assertRaisesRegex(ValueError, "SHA-256 differs"):
                    release.ksu_input(args, mirror["files"][name])

        stable_repo = "https://github.com/ModAVD/ModAVDKernelSU/releases/download/"
        for bad in [
                mirrored_text.replace("upstream-v3.3.2", "upstream-v3.3.1"),
                mirrored_text.replace("upstream-v3.3.2/", "v3.3.2/"),
                mirrored_text.replace("ModAVD/ModAVDKernelSU", "tiann/KernelSU"),
                mirrored_text.replace("ksuinit-x86_64", "ksuinit-aarch64"),
                mirrored_text.replace("ksud-x86_64-linux-android", "ksuinit-x86_64"),
                mirrored_text.replace(stock_lkm, NEXT_KSU_FILE),
                mirrored_text.replace(stock_lkm, stock_lkm + "?raw=true"),
                mirrored_text.replace("KernelSU_v3.3.2_", "KernelSU_v3.3.1_"),
                old.replace(stock_lkm, stock_lkm.replace("android16-6.12", "android17-6.18")),
                custom_text.replace(stable_repo + "v1.0.0", stable_repo + "v1.0.0-rc"),
                custom_text.replace(NEXT_KSU_FILE, KSU_FILE),
        ]:
            with self.subTest(candidate=bad.splitlines()[-3:]), self.assertRaisesRegex(ValueError, "WindowsX64API37Profile"):
                release.parse_next_ksu(bad)

    def test_classic_ksu_pin_accepts_only_reviewed_target_and_mirror(self):
        classic = profile_go("v1.0.0", 100, KSU_OLD).decode()
        stock = "lkm-x86_64-android14-6.1_kernelsu.ko"
        direct = classic.replace("ModAVD/ModAVDKernelSU", "tiann/KernelSU").replace(f"v1.0.0/{KSU_FILE}", f"v3.3.1/{stock}")
        mirror = classic.replace(f"v1.0.0/{KSU_FILE}", f"upstream-v3.3.1/{stock}")
        for source in (classic, classic.replace("v1.0.0/", "v3.3.1-a14-6.1/")):
            self.assertTrue(release.custom_ksu_module(release.parse_classic_ksu(source)))
        for source in (direct, mirror):
            record = release.parse_classic_ksu(source)
            self.assertEqual((record["size"], record["sha256"]), (100, KSU_OLD))
            self.assertFalse(release.custom_ksu_module(record))
            self.assertEqual(release.ksu_cache_pin(record), {"repo": release.KERNELSU_REPO, "tag": "upstream-v3.3.1"})
        for bad in [
                classic.replace(KSU_FILE, NEXT_KSU_FILE), classic.replace("v1.0.0/", "v1.0.0-test/"),
                mirror.replace("upstream-v3.3.1", "upstream-v3.3.2"), mirror.replace(stock, KSU_FILE),
                direct.replace("https://github.com/", "https://github.com.example.invalid/"),
                direct.replace(stock, "ksuinit-x86_64"), direct.replace(KSU_OLD, "0" * 63),
                classic.replace(" = 100", " = 0"),
        ]:
            with self.subTest(candidate=bad), self.assertRaisesRegex(ValueError, "WindowsX64API34Profile"):
                release.parse_classic_ksu(bad)

    def test_classic_stock_module_missing_mirror_has_clear_next_step(self):
        custom = profile_go("v1.0.0", 100, KSU_OLD).decode()
        stock = "lkm-x86_64-android14-6.1_kernelsu.ko"
        module = release.parse_classic_ksu(custom.replace(f"v1.0.0/{KSU_FILE}", f"upstream-v3.3.1/{stock}"))
        online = SimpleNamespace(component_cache=self.folder())
        offline = SimpleNamespace(components_dir=online.component_cache)
        for args, failure in ((online, FileNotFoundError("missing attachment")),
                              (online, ValueError("gh: Not Found (HTTP 404)")),
                              (offline, FileNotFoundError("offline attachments missing"))):
            with (mock.patch.object(release.pins, "ensure_assets", side_effect=failure),
                  self.assertRaisesRegex(ValueError, r"upstream-v3\.3\.1.*lkm-x86_64-android14-6\.1.*先镜像该附件")):
                release.verify_classic_stock_module(args, module)
        with (mock.patch.object(release.pins, "ensure_assets", side_effect=ValueError("SHA-256 differs")),
              self.assertRaisesRegex(ValueError, "^SHA-256 differs$")):
            release.verify_classic_stock_module(online, module)

    def test_next_ksu_notice_coverage(self):
        tree = self.folder()
        profile, _ = release.parse_next_ksu(next_profile_go())
        directory = tree / profile["directory"]
        directory.mkdir(parents=True)
        for name, blob in NEXT_KSU_BYTES.items():
            (directory / name).write_bytes(blob)
        notice = tree / "LICENSES/NOTICE.txt"
        notice.parent.mkdir()
        text = "(package root) LICENSES/NOTICE.txt\n" + release.ksu_notices(profile)[0]
        notice.write_text(text, encoding="utf-8")
        release.check_notice_coverage(tree)
        for name in NEXT_KSU_BYTES:
            with self.subTest(name=name):
                rel = (directory / name).relative_to(tree).as_posix()
                entry = "./" + rel.removeprefix("sdk/emulator/") + "\n"
                self.assertIn(entry, text)
                notice.write_text(text.replace(entry, ""), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "has no entry for: " + re.escape(rel) + "$"):
                    release.check_notice_coverage(tree)





    def test_next_bridge_requires_two_inputs_and_reserves_engine_path(self):
        root = self.folder()
        archive, manifest = self.engine_artifact(root, files={
            "emulator.exe": b"a", "bin/qemu-system-x86_64.exe": b"b", "Bridge-Next/unexpected": b"c"})
        with self.assertRaisesRegex(ValueError, "reserved"):
            release.next_engine_info(archive, manifest, "0.50.0")




    def test_next_bridge_rejects_undeclared_files_in_package(self):
        tree = self.folder()
        own = {}
        release.check_bundled_bridge(tree, own)
        target = tree / release.NEXT_BRIDGE_DIR
        target.mkdir(parents=True)
        (target / release.NEXT_BRIDGE_NAMES[0]).write_bytes(b"undeclared shim")
        with self.assertRaisesRegex(ValueError, "undeclared package files"):
            release.check_bundled_bridge(tree, own)






    def test_next_bridge_notice_identifies_llvm_directly(self):
        for notice in release.bridge_notices(BRIDGE_SOURCE):
            self.assertIn("Apache-2.0 WITH LLVM-exception", notice)
            self.assertIn("https://llvm.org/LICENSE.txt", notice)
            self.assertIn(f"https://github.com/ModAVD/ModAVDBridge/tree/{BRIDGE_SOURCE['commit']}/bridge", notice)
            self.assertNotIn("classic bridge", notice)
            self.assertNotIn("resources/modavd", notice)

    def test_optional_groups_absent_or_complete(self):
        root = self.folder()
        sdk, inventory, optional, payload = self.sdk_fixture(root)
        dest = root / "release"
        removed, meta = release.copy_sdk(sdk, dest, "0.50.0", inventory=inventory,
                                         optional_inventory=optional)
        self.assertEqual((removed, meta), ([], {}))
        self.assertEqual(sorted(p.relative_to(dest / "sdk/emulator").as_posix()
                                for p in (dest / "sdk/emulator").rglob("*") if p.is_file()),
                         ["emulator.exe", "lib/x.dll"])
        # the window program is an optional group: present, it is copied and recorded
        (sdk / "fishtank.exe").write_bytes(b"window")
        dest = root / "release-window"
        removed, meta = release.copy_sdk(sdk, dest, "0.50.0", inventory=inventory,
                                         optional_inventory=optional)
        self.assertEqual(meta["window"], {"file": "fishtank.exe", "size": 6,
                                          "sha256": hashlib.sha256(b"window").hexdigest()})
        self.assertEqual((dest / "sdk/emulator/fishtank.exe").read_bytes(), b"window")
        # the new engine goes in with its ZIP, and only with it
        archive, manifest = self.engine_artifact(root)
        dest = root / "release-engine"
        removed, meta = release.copy_sdk(sdk, dest, "0.50.0", next_engine=archive, next_engine_manifest=manifest,
                                         inventory=inventory, optional_inventory=optional)
        self.assertEqual(meta["engine_next"]["version"], "0.50.0")
        self.assertTrue((dest / "sdk/emulator/engine-next/emulator.exe").is_file())
        with self.assertRaisesRegex(ValueError, "go together"):
            release.copy_sdk(sdk, root / "release-half", "0.50.0", next_engine=archive,
                             inventory=inventory, optional_inventory=optional)
        self.assertFalse((root / "release-half/sdk/emulator/engine-next").exists())



    def test_independent_window_inventory_matches_pinned_manager_required_files(self):
        contract = release.load(PUBREL / "fixtures/manager-491-window.json")
        _, groups, _ = release.read_inventory()
        expected = set(contract["required"])
        self.assertEqual(contract["commit"], release.WINDOW_LAYOUT_MANAGER)
        self.assertEqual(checks.WINDOW_NEXT_MIN_BUILD, checks.version_key("v" + contract["min_emulator_build"]))
        self.assertEqual(checks.WINDOW_REQUIRED - {"LICENSES/NOTICE.txt", "LICENSES/NOTICE.csv"}, expected)
        self.assertEqual(groups["standalone-window"], {"window/" + file for file in checks.WINDOW_REQUIRED})

    def test_classic_default_optional_inventory_excludes_independent_window_group(self):
        root = self.folder()
        sdk, inventory, _, payload = self.sdk_fixture(root, window=True)
        tree = root / "classic"
        self.assertIn("standalone-window", release.read_inventory()[1])
        removed, meta = release.copy_sdk(sdk, tree, "0.50.0", inventory=inventory)
        self.assertEqual(removed, [])
        self.assertEqual(meta["window"]["file"], "fishtank.exe")
        self.assertTrue((tree / "sdk/emulator/fishtank.exe").is_file())
        self.assertFalse((tree / "sdk/emulator/window").exists())

    def test_independent_window_rejects_missing_manager_abseil_dll(self):
        root = self.folder()
        archive, producer, _ = self.standalone_window_fixture(
            root, entries=lambda files: {n: b for n, b in files.items() if n != "libabseil_dll.dll"})
        with self.assertRaisesRegex(ValueError, r"missing required files: .*libabseil_dll[.]dll"):
            release.checked_window_archive(archive, producer, "0.50.0", registration=_window_test_registration())

    def test_independent_window_zip_requires_exact_regular_unencrypted_members(self):
        root = self.folder()
        archive, manifest, descriptor = self.standalone_window_fixture(root)
        def test_archive(entries, message):
            with warnings.catch_warnings(), zipfile.ZipFile(archive, "w") as z:
                warnings.simplefilter("ignore", UserWarning)
                for n, body in entries:
                    z.writestr(n, body)
            descriptor["archive"] = {"size": archive.stat().st_size, "sha256": release.sha(archive)}
            release.save(manifest, descriptor)
            with self.assertRaisesRegex(ValueError, message):
                release.checked_window_archive(archive, manifest, "0.50.0", registration=_window_test_registration())
        with zipfile.ZipFile(archive) as original:
            entries = [(n, original.read(n)) for n in descriptor["files"]]
        for variant, error in [(entries + [("unexpected.dat", b"extra")], "file list differs"),
                               (entries[1:], "file list differs"),
                               (entries + [("directory/", b"")], "directory entry"),
                               (entries + [entries[0]], "Duplicate or case-conflicting")]:
            with self.subTest(error=error):
                test_archive(variant, error)
        archive, manifest, _ = self.standalone_window_fixture(root)
        real_infolist = zipfile.ZipFile.infolist
        def encrypted_flag(z):
            items = real_infolist(z)
            items[0].flag_bits |= 1
            return items
        # Exercise handling of the parsed flag, not a password or a real encrypted artifact.
        with mock.patch.object(zipfile.ZipFile, "infolist", encrypted_flag), \
             self.assertRaisesRegex(ValueError, "encrypted entry"):
            release.checked_window_archive(archive, manifest, "0.50.0", registration=_window_test_registration())

    def test_independent_window_manager_ancestor_checks_fail_closed(self):
        own = {"manager": {"repo": "fixture", "commit": "c" * 40}}
        with mock.patch.object(release, "git", return_value="") as git_call:
            release.require_window_manager(own)
            git_call.assert_called_once_with("fixture", "merge-base", "--is-ancestor",
                                             release.WINDOW_LAYOUT_MANAGER, "c" * 40)
        with mock.patch.object(release, "git", side_effect=RuntimeError("not an ancestor")), \
             self.assertRaisesRegex(ValueError, "Manager containing ModAVDManager#491"):
            release.require_window_manager(own)

    def standalone_window_fixture(self, root, entries=None, version="0.50.0", *, lock=None):
        lock = _window_test_registration(version)["lock"] if lock is None else lock
        qemu = next(item for item in lock["projects"] if item["path"] == "external/qemu")
        contents = {n: ("fixture " + n).encode() for n in sorted(checks.window_runtime_files() | checks.WINDOW_REQUIRED | checks.WINDOW_FULL_LICENSES)}
        contents["LICENSES/GPL-2.0.txt"] = WINDOW_COPYING_FIXTURE
        contents["LICENSES/NOTICE.csv"] = window_fixture_notice(n for n in contents if not n.startswith("LICENSES/"))
        contents[release.WINDOW_SOURCE_MEMBER] = json.dumps(lock).encode()
        if entries is not None:
            contents = entries(contents)
        archive = root / "window-runtime.zip"
        with zipfile.ZipFile(archive, "w") as z:
            for n, body in contents.items():
                z.writestr(n, body)
        descriptor = {"schema": 1, "kind": "standalone-window", "platform": "win-x64", "version": version,
                      "source": {"repo": qemu["repo"], "commit": qemu["commit"],
                                 "toolchain": "clang 20", "protocol": "emulator gRPC 1"},
                      "archive": {"size": archive.stat().st_size, "sha256": release.sha(archive)},
                      "files": {n: {"size": len(body), "sha256": hashlib.sha256(body).hexdigest()}
                                for n, body in contents.items()}}
        manifest = root / "window-runtime.json"
        release.save(manifest, descriptor)
        return archive, manifest, descriptor

    def test_independent_window_source_cli_requires_all_assets_and_exact_lock(self):
        root = self.folder()
        fixture, baseline, source, lock = synthetic_window_source_baseline(root)
        qemu = next(p for p in lock["projects"] if p["path"] == "external/qemu")
        cli = [sys.executable, "-B", "-I", "-X", "utf8", str(fixture / "tools/pubrel/release_tools.py"),
               "window-source-check", "--baseline", str(baseline)]
        version = lock["release_version"]

        def run(wanted_lock=lock, source_commit=qemu["commit"], extra=None, requested=version, src=source):
            archive, manifest, descriptor = self.standalone_window_fixture(
                root, lambda items: {**items, release.WINDOW_SOURCE_MEMBER: json.dumps(wanted_lock).encode(), **(extra or {})},
                version=version)
            descriptor["source"].update(repo=qemu["repo"], commit=source_commit)
            release.save(manifest, descriptor)
            inputs = ["--window-archive", str(archive), "--window-manifest", str(manifest)]
            if requested is not None:
                inputs += ["--version", requested]
            if src is not None:
                inputs += ["--window-source", str(src)]
            return subprocess.run(cli + inputs, text=True, encoding="utf-8", capture_output=True, check=False)

        p = run()
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "registered"), p.stderr)
        edited = json.loads(json.dumps(lock))
        edited["projects"][-1]["commit"] = "1" * 40
        p = run(edited)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("archive source lock differs", p.stderr)
        p = run(source_commit="1" * 40)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("source repo/commit differs", p.stderr)
        p = run(extra={"Qt6MultimediaAndroidEmu.dll": b"fixture extra module"})
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("outside the runtime inventory", p.stderr)
        for kwargs, error in (
                ({"requested": None}, "explicit numeric release version"),
                # Without the published bundle an older archive is never relabelled: rebuild, or reuse explicitly.
                ({"requested": "1.0.1"}, "was built for 1.0.0, not 1.0.1: rebuild the window for 1.0.1"),
                ({"requested": "0.99.0"}, "newer than this package's 0.99.0"),
                ({"src": None}, "requires the locked checkout"),
                ({"extra": {"LICENSES/GPL-2.0.txt": b"truncated text but correct manifest hash"}}, "pinned QEMU full license"),
                ({"extra": {"LICENSES/NOTICE.csv": b"Library,Binaries using the license\nQt,./Qt6CoreAndroidEmu.dll\n"}},
                 "NOTICE.csv is missing Qt paths")):
            with self.subTest(error=error):
                p = run(**kwargs)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn(error, p.stderr)
        lock_file = fixture / "tools/build/window-source-lock.json"
        group = qemu["patch_group"]
        qemu["patch_group"] = "qemu/0.53.0"
        release.save(lock_file, lock)
        p = run()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("patch group", p.stderr)
        self.assertIn(window_source.LOCK_GUIDE, p.stderr)
        qemu["patch_group"] = group
        release.save(lock_file, lock)
        manifest_path = fixture / "manifests/window.xml"
        original = manifest_path.read_bytes()
        manifest_path.write_bytes(original + b"\n<!-- altered public manifest -->")
        p = run()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("window.xml SHA-256 differs", p.stderr)
        manifest_path.write_bytes(original)
        pinned_commit = qemu["commit"]
        qemu["commit"] = "1" * 40
        release.save(lock_file, lock)
        p = run(source_commit=qemu["commit"])
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("differs from the public manifest: external/qemu", p.stderr)
        qemu["commit"] = pinned_commit
        release.save(lock_file, lock)
        official_manifest_commit = lock["manifest_commit"]
        lock["manifest_commit"], _ = fixture_commit(source / ".repo/manifests",
                                                    {"manifests/window.xml": original + b"\n<!-- wrong Git blob -->"})
        release.save(lock_file, lock)
        p = run()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("window.xml Git blob differs", p.stderr)
        release.git(source / ".repo/manifests", "switch", "--detach", official_manifest_commit)
        lock["manifest_commit"] = official_manifest_commit
        tree_file = fixture / "patches/series.json"
        series = release.load(tree_file)
        group_record = next(s for s in series if s["dir"] == group)
        original_tree = qemu["tree"]
        qemu["tree"] = group_record["tree"] = "b" * 40
        release.save(lock_file, lock)
        release.save(tree_file, series)
        p = run()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("locked commit tree differs", p.stderr)
        qemu["tree"] = group_record["tree"] = original_tree
        release.save(lock_file, lock)
        release.save(tree_file, series)
        # Force a genuine missing local Git object without hitting a remote.
        path = source / qemu["path"] / ".git/objects" / original_tree[:2] / original_tree[2:]
        parked = path.with_suffix(".fixture-parked")
        path.rename(parked)
        try:
            p = run()
            self.assertNotEqual(p.returncode, 0)
            self.assertIn(qemu["commit"], p.stderr)
            self.assertIn("re-check out that exact commit", p.stderr)
            self.assertIn(window_source.LOCK_GUIDE, p.stderr)
            self.assertNotIn("exit status", p.stderr)
        finally:
            parked.rename(path)
        target = baseline / "source/qtwebengine-everywhere-src-6.5.3.tar.xz"
        valid = target.read_bytes()
        target.unlink()
        for restore in (False, True):
            if restore:
                target.write_bytes(valid + b"altered")
            p = run()
            self.assertNotEqual(p.returncode, 0)
            self.assertIn(f"Qt source is missing or differs from the registered hash: {target.name}", p.stderr)
        target.write_bytes(valid)
        # A forged local inventory is not an alternative authority.
        inventory = baseline / "SHA256SUMS-sources.txt"
        inventory.write_text(inventory.read_text().replace(release.sha(target), "1" * 64), encoding="utf-8")
        p = run()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("differs from frozen mas30 reference", p.stderr)


    def test_independent_window_dependency_groups_require_a_version_or_proven_reuse(self):
        root = self.folder()
        fixture, baseline, source, lock = synthetic_window_source_baseline(root)
        lock_path = fixture / "tools/build/window-source-lock.json"
        series_path = fixture / "patches/series.json"
        base_path = fixture / "patches/BASE.md"
        gfx = next(p for p in lock["projects"] if p["path"] == "hardware/google/gfxstream")
        crashpad = next(p for p in lock["projects"] if p["path"] == "external/crashpad")
        version = lock["release_version"]
        with mock.patch.multiple(release, REPO=fixture, HERE=fixture / "tools/pubrel",
                                 WINDOW_SOURCES_BASELINE=fixture / "release/0.53.0.sources.SHA256SUMS.txt",
                                 WINDOW_SOURCE_LOCK=lock_path, WINDOW_MANIFEST=fixture / "manifests/window.xml"):
            self.assertEqual(release.window_registration(baseline, version, source)["lock"], lock)
            for record, edit in [
                (gfx, {"patch_group": "gfxstream/0.53.0"}),
                (gfx, {"patch_group": "gfxstream/0.53.0", "reuse": {"from_release": "0.51.0", "no_new_patches": True}}),
                (gfx, {"patch_group": "gfxstream/0.53.0", "reuse": {"from_release": "0.53.0", "no_new_patches": False}}),
                (crashpad, {"reuse": {"from_release": version, "no_new_patches": True}}),
                (crashpad, {"reuse": {"from_release": "0.53.0", "no_new_patches": "true"}}),
                (crashpad, {"reuse": None}),
            ]:
                original = record.copy()
                record.update(edit)
                release.save(lock_path, lock)
                with self.subTest(edit=edit), self.assertRaisesRegex(ValueError, "patch group.*no new patches"):
                    release.window_registration(baseline, version, source)
                record.clear()
                record.update(original)
            old_group = gfx["patch_group"]
            # A previously published independent window group is also eligible.
            prior_group = "window/gfxstream/0.99.0"
            gfx.update(patch_group=prior_group, reuse={"from_release": "0.99.0", "no_new_patches": True})
            series = release.load(series_path)
            next(entry for entry in series if entry["dir"] == old_group)["dir"] = prior_group
            (fixture / "patches" / prior_group).mkdir(parents=True)
            release.save(series_path, series)
            release.save(lock_path, lock)
            verified = release.window_registration(baseline, version, source)
            self.assertEqual(verified["lock"], lock)
            self.assertIn("unchanged from 0.99.0 (no new patches)", release.window_sources_text(verified))
            # For a Classic-named group, BASE.md must map the exact prior release.
            old_base = base_path.read_text(encoding="utf-8")
            base_path.write_text(old_base.replace("| crashpad/module-version22 |", "| crashpad/other-group |"),
                                 encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "crashpad patch group"):
                release.window_registration(baseline, version, source)


    def test_independent_window_reuse_rejects_newer_same_repository_groups(self):
        root = self.folder()
        fixture, baseline, source, lock = synthetic_window_source_baseline(root)
        qemu = next(p for p in lock["projects"] if p["path"] == window_source.QEMU)
        gfx = next(p for p in lock["projects"] if p["path"] == "hardware/google/gfxstream")
        gfx.update(patch_group="gfxstream/0.53.0", reuse={"from_release": "0.53.0", "no_new_patches": True})
        lock_path = fixture / "tools/build/window-source-lock.json"
        series_path = fixture / "patches/series.json"
        release.save(lock_path, lock)
        series = release.load(series_path)
        current = next(p for p in series if p["dir"] == "window/gfxstream/1.0.0")
        base = [p for p in series if p != current] + [{**current, "dir": gfx["patch_group"]}]
        (fixture / "patches" / gfx["patch_group"]).mkdir(parents=True)
        archive, descriptor, data = self.standalone_window_fixture(
            root, lambda files: {**files, release.WINDOW_SOURCE_MEMBER: json.dumps(lock).encode()}, version=lock["release_version"])
        data["source"].update(repo=qemu["repo"], commit=qemu["commit"])
        release.save(descriptor, data)
        cli = [sys.executable, "-B", "-I", str(fixture / "tools/pubrel/release_tools.py"), "window-source-check",
               "--version", "1.0.0", "--window-source", str(source), "--baseline", str(baseline),
               "--window-archive", str(archive), "--window-manifest", str(descriptor)]

        def run(records):
            release.save(series_path, records)
            return subprocess.run(cli, text=True, encoding="utf-8", capture_output=True, check=False)

        for newer in ("window/gfxstream/1.0.0", "gfxstream/0.54.0", "window/gfxstream/0.99.0"):
            with self.subTest(newer=newer):
                p = run(base + [{**current, "dir": newer}])
                self.assertNotEqual(p.returncode, 0)
                self.assertIn("newer registered patch group(s)", p.stderr)
                self.assertIn(newer, p.stderr)
        p = run(base + [{**current, "dir": "window/gfxstream/1.0.1"},
                        {**current, "dir": "gfxstream/0.50.0"},
                        {**current, "repo": "external/not-gfxstream"}])
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "registered"), p.stderr)

    def window_reuse_fixture(self, root):
        """A content checkout whose release tag v1.0.0 registered and published the synthetic window: the archive,
        the published bundle ZIP (only its window part and modavd-manifest.json) and release/1.0.0.SHA256SUMS.txt."""
        fixture, baseline, source, lock = synthetic_window_source_baseline(root)
        archive, manifest, descriptor = self.standalone_window_fixture(root, version="1.0.0", lock=lock)
        published = root / "published" / "ModAVD-1.0.0-win-x64.zip"
        published_window_bundle(published, archive, manifest)
        def run_git(*args):
            return subprocess.check_output(
                ["git", "-C", str(fixture), "-c", "user.name=Window Fixture", "-c",
                 "user.email=window-fixture@users.noreply.github.com", "-c", "commit.gpgsign=false", *args],
                stderr=subprocess.PIPE).decode().strip()
        run_git("init", "-q")
        run_git("config", "core.autocrlf", "false")
        run_git("add", "-A")
        run_git("commit", "-qm", "window registered for 1.0.0")
        unrecorded = run_git("rev-parse", "HEAD")
        (fixture / "release/1.0.0.SHA256SUMS.txt").write_text(
            f"{release.sha(published)}  {published.name}\n{'0' * 64}  ModAVD-1.0.0-sources.zip\n", encoding="utf-8")
        run_git("add", "-A")
        run_git("commit", "-qm", "release records for 1.0.0")
        run_git("tag", "v1.0.0")
        return SimpleNamespace(fixture=fixture, baseline=baseline, source=source, lock=lock, archive=archive,
                               manifest=manifest, descriptor=descriptor, published=published, git=run_git,
                               unrecorded=unrecorded)

    def test_independent_window_reuse_needs_the_published_unchanged_newest_window(self):
        root = self.folder()
        f = self.window_reuse_fixture(root)
        cli = [sys.executable, "-B", "-I", "-X", "utf8", str(f.fixture / "tools/pubrel/release_tools.py"),
               "window-source-check", "--baseline", str(f.baseline), "--window-source", str(f.source),
               "--window-archive", str(f.archive), "--window-manifest", str(f.manifest)]

        def run(version="1.0.1", package=f.published, *extra):
            command = cli + ["--version", version] + (["--window-reuse-package", str(package)] if package else []) + list(extra)
            return subprocess.run(command, text=True, encoding="utf-8", capture_output=True, check=False)

        def refused(pattern, *args, **kwargs):
            p = run(*args, **kwargs)
            self.assertNotEqual(p.returncode, 0, p.stdout)
            self.assertRegex(p.stderr, pattern)
            return p

        # Accepted: published as v1.0.0, nothing changed since, no newer window released.
        p = run()
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "registered"), p.stderr)
        p = run("1.0.0", None)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "registered"), p.stderr)
        # 1. and 5.: newer windows, a reuse marker on a rebuilt window, and must-rebuild releases.
        refused("newer than this package's 0.99.0", "0.99.0")
        refused("only for a window built for an earlier release", "1.0.0")
        refused("require-rebuilt-engine.*rebuild the window for 1.0.1", "1.0.1", f.published, "--require-rebuilt-engine")
        refused("built for 1.0.0, not 1.0.1: rebuild the window for 1.0.1.*--window-reuse-package", "1.0.1", None)
        # 2. Released as 1.0.0: the tag, its checksum record and the exact published ZIP.
        f.git("tag", "-d", "v1.0.0")
        refused("v1.0.0 is not a published ModAVD release tag.*rebuild the window for 1.0.1")
        f.git("tag", "v1.0.0", f.unrecorded)
        refused("v1.0.0 has no release/1.0.0.SHA256SUMS.txt")
        f.git("tag", "-f", "v1.0.0", "HEAD")
        other = root / "copy" / f.published.name
        other.parent.mkdir()
        other.write_bytes(f.published.read_bytes() + b"\0")
        refused("SHA-256 differs from release/1.0.0.SHA256SUMS.txt at v1.0.0", "1.0.1", other)
        renamed = root / "copy" / "ModAVD-1.0.0-win-x64-copy.zip"
        shutil.copyfile(f.published, renamed)
        refused("must be the published ModAVD-1.0.0-win-x64.zip of v1.0.0", "1.0.1", renamed)
        refused("must be the published ModAVD-1.0.0-win-x64.zip", "1.0.1", root / "missing" / f.published.name)
        # 3. Nothing that defines the window changed since v1.0.0.
        qemu_group = next(p for p in f.lock["projects"] if p["path"] == window_source.QEMU)["patch_group"]
        for rel, edit in (("tools/build/window-source-lock.json", lambda b: b + b"\n"),
                          ("manifests/window.xml", lambda b: b + b"<!-- edited -->"),
                          ("tools/build/window-runtime-files.txt", lambda b: b + b"\n"),
                          (f"patches/{qemu_group}/0001-new.patch", lambda b: b"new window patch\n")):
            path = f.fixture / rel
            before = path.read_bytes() if path.exists() else None
            path.write_bytes(edit(before or b""))
            try:
                with self.subTest(changed=rel):
                    refused(re.escape(f"{rel.rsplit('/', 1)[0] if rel.endswith('.patch') else rel} changed since v1.0.0"))
            finally:
                path.write_bytes(before) if before is not None else path.unlink()
        series_path = f.fixture / "patches/series.json"
        original_series = series_path.read_bytes()
        series = release.load(series_path)
        next(s for s in series if s["dir"] == qemu_group)["count"] = 99
        release.save(series_path, series)
        refused("series.json entries of .* changed since v1.0.0")
        series_path.write_bytes(original_series)
        series = release.load(series_path)
        gfx_group = next(p for p in f.lock["projects"] if p["path"] == "hardware/google/gfxstream")["patch_group"]
        series.append({**next(s for s in series if s["dir"] == gfx_group), "dir": "gfxstream/1.0.1"})
        release.save(series_path, series)
        refused("patch group gfxstream/1.0.1 was registered after 1.0.0")
        series_path.write_bytes(original_series)
        # 4. The newest released window: a later release with another lock, or a newer window row, is a rollback.
        lock_path = f.fixture / "tools/build/window-source-lock.json"
        original_lock = lock_path.read_bytes()
        lock_path.write_bytes(original_lock + b"\n")
        f.git("commit", "-qam", "1.0.1 rotates the window lock")
        f.git("tag", "v1.0.1")
        lock_path.write_bytes(original_lock)
        f.git("commit", "-qam", "lock moved back")
        refused("v1.0.1 was released with another window source lock.*roll the window back", "1.0.2")
        f.git("tag", "-d", "v1.0.1")
        p = run("1.0.2")
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "registered"), p.stderr)
        base_path = f.fixture / "patches/BASE.md"
        original_base = base_path.read_bytes()
        base_path.write_text(original_base.decode("utf-8") + "\n## 窗口程序\n\n| 窗口版本 | qemu | gfxstream | Crashpad | fishtank.exe SHA-256 |\n"
                             "| --- | --- | --- | --- | --- |\n| 1.0.1 | window/qemu/1.0.1 | gfxstream/0.53.0 | crashpad/x | `"
                             + "a" * 64 + "` |\n", encoding="utf-8")
        refused("newer window built for 1.0.1.*roll it back", "1.0.2")
        base_path.write_bytes(original_base)

    def test_independent_window_reuse_compares_the_published_window_files(self):
        root = self.folder()
        archive, manifest, descriptor = self.standalone_window_fixture(root)
        good = root / "good" / "ModAVD-0.50.0-win-x64.zip"
        published_window_bundle(good, archive, manifest)
        reuse = {"version": "0.50.0", "tag": "v0.50.0", "commit": "c" * 40, "package": good.name,
                 "package_sha256": release.sha(good)}
        release.check_published_window(good, manifest, reuse)
        fishtank = descriptor["files"]["fishtank.exe"]
        for name, change in (("another fishtank.exe", {"window": {"file": checks.WINDOW_PATH, **fishtank, "size": 1}}),
                             ("another version", {"version": "v0.50.1"}),
                             ("an extra window file", {"extra": {checks.WINDOW_PREFIX + "extra.dll": {"size": 1, "sha256": "1" * 64}}}),
                             ("another runtime manifest", {"runtime": b"{}"})):
            with self.subTest(published=name):
                bad = root / name.replace(" ", "-") / good.name
                published_window_bundle(bad, archive, manifest, **change)
                with self.assertRaisesRegex(ValueError, "is not the window v0.50.0 published"):
                    release.check_published_window(bad, manifest, {**reuse, "package_sha256": release.sha(bad)})
        with self.assertRaisesRegex(ValueError, "needs the published ModAVD-0.50.0-win-x64.zip"):
            release.check_published_window(None, manifest, reuse)

    def test_independent_window_reuse_registration_flows_to_sources_and_incoming(self):
        root = self.folder()
        f = self.window_reuse_fixture(root)
        out = root / "output"
        (out / "logs").mkdir(parents=True)
        with mock.patch.multiple(release, REPO=f.fixture, HERE=f.fixture / "tools/pubrel",
                                 WINDOW_SOURCES_BASELINE=f.fixture / "release/0.53.0.sources.SHA256SUMS.txt",
                                 WINDOW_SOURCE_LOCK=f.fixture / "tools/build/window-source-lock.json",
                                 WINDOW_MANIFEST=f.fixture / "manifests/window.xml"):
            plain = release.window_registration(f.baseline, "1.0.0", f.source)
            self.assertNotIn("reuse", plain)
            registration = release.verified_window_registration(
                f.baseline, (f.archive, f.manifest), "1.0.1", f.source, published=f.published)
            self.assertEqual({k: v for k, v in registration.items() if k != "reuse"}, plain)
            commit = f.git("rev-parse", "v1.0.0^{commit}")
            self.assertEqual(registration["reuse"], {"version": "1.0.0", "tag": "v1.0.0", "commit": commit,
                                                     "package": f.published.name,
                                                     "package_sha256": release.sha(f.published)})
            self.assertEqual(release.window_registration(f.baseline, "1.0.1", f.source, built="1.0.0"), registration)
            text = release.window_sources_text(registration)
            self.assertIn("Release lock: 1.0.0", text)
            self.assertIn(f"Reused unchanged from ModAVD v1.0.0 (tag commit {commit})", text)
            self.assertIn("adds no window source branch, tag or patch group", text)
            self.assertNotIn("Reused unchanged", release.window_sources_text(plain))
            # The package carries the reuse marker next to the unchanged window entry.
            emulator = root / "package/sdk/emulator"
            emulator.mkdir(parents=True)
            window, runtime = release.place_window_archive(f.archive, f.manifest, "1.0.1", emulator,
                                                           registration=registration)
            self.assertEqual(window, {"file": checks.WINDOW_PATH, **f.descriptor["files"]["fishtank.exe"],
                                      "reuse": registration["reuse"]})
            self.assertEqual(runtime["manifest_sha256"], release.sha(f.manifest))
            # Incoming selects the groups registered for 1.0.0, not a guessed 1.0.1 group.
            snapshot = {"version": "1.0.1", "window_runtime": runtime, "window_sources": registration}
            active, _ = release.registered_incoming_groups(snapshot, f.fixture, False)
            locked = {p["patch_group"] for p in f.lock["projects"] if p.get("patch_group")}
            self.assertEqual({r["dir"] for r in active}, locked)
            # The sources step recomputes the same reuse registration from the tag, without the ZIP.
            release.save(out / "snapshot.json", {"build": "mas30", "series": [], **snapshot})
            release.sources(SimpleNamespace(output=out, baseline=f.baseline, min_free_gb=0, window_source=f.source))
            self.assertIn("Reused unchanged from ModAVD v1.0.0", (out / "source/SOURCES.txt").read_text(encoding="utf-8"))
            self.assertEqual(release.load(out / "source/window-source-lock.json"), f.lock)

    def test_independent_window_output_guard_rejects_link_alias_and_accepts_sibling(self):
        root = self.folder()
        output = root / "package"
        sibling = root / "package-input"
        for folder in (output, sibling):
            folder.mkdir()
        source = sibling / "source"
        source.mkdir()
        manifest = sibling / "manifest.json"
        manifest.write_bytes(b"synthetic manifest")
        archive = output / "archive.zip"
        archive.write_bytes(b"synthetic archive")
        alias = root / "outside-name.zip"
        try:
            alias.symlink_to(archive)
        except OSError as exc:
            self.skipTest(f"native link creation unavailable: {exc}")
        with self.assertRaisesRegex(ValueError, r"WindowArchive.*linked path"):
            window_source.check_output_inputs(output, alias, manifest, source)
        sibling_archive = sibling / archive.name
        sibling_archive.write_bytes(archive.read_bytes())
        window_source.check_output_inputs(output, sibling_archive, manifest, source)
        self.assertEqual(archive.read_bytes(), b"synthetic archive")
        self.assertTrue(alias.is_symlink())

    def test_independent_window_sources_keeps_verified_qt_assets_and_lock(self):
        root = self.folder()
        fixture, baseline, source, lock = synthetic_window_source_baseline(root)
        out = root / "output"
        out.mkdir()
        (out / "logs").mkdir()
        with mock.patch.multiple(release, REPO=fixture, HERE=fixture / "tools/pubrel",
                                WINDOW_SOURCES_BASELINE=fixture / "release/0.53.0.sources.SHA256SUMS.txt",
                                WINDOW_SOURCE_LOCK=fixture / "tools/build/window-source-lock.json",
                                WINDOW_MANIFEST=fixture / "manifests/window.xml"):
            registration = release.window_registration(baseline, lock["release_version"], source)
            snapshot = {"build": "mas30", "version": lock["release_version"], "series": [], "window_runtime": {"archive": "fixture"},
                        "window_sources": registration}
            release.save(out / "snapshot.json", snapshot)
            release.sources(SimpleNamespace(output=out, baseline=baseline, min_free_gb=0, window_source=source))
            src = out / "source"
            self.assertEqual(release.load(src / "window-source-lock.json"), registration["lock"])
            described = (src / "SOURCES.txt").read_text(encoding="utf-8")
            self.assertIn("Independent Fishtank window", described)
            for name, digest in registration["qt_6_5_3"].items():
                self.assertIn(f"{digest}  {name}", described)
                self.assertEqual(release.sha(src / name), digest)
            self.assertIn("patches/window/qemu/1.0.0/", described)
            self.assertIn(f"lists {len(lock['projects'])} public project URLs", described)
            self.assertIn("unchanged from 0.53.0 (no new patches)", described)
            self.assertIn(release.WINDOW_QT_SOURCE_OFFER, described)
            self.assertIn(release.WINDOW_QT_SOURCE_SUMS, described)
            self.assertIn(release.WINDOW_QT_UPSTREAM, described)
            self.assertIn("tools/build/README.en.md#independent-fishtank-archive-e33", described)
            self.assertIn("not a reconstruction", described)
            different = root / "wrong-snapshot"
            different.mkdir()
            release.save(different / "snapshot.json", {**snapshot, "window_sources": None})
            with self.assertRaisesRegex(ValueError, "differs from the assembled package"):
                release.sources(SimpleNamespace(output=different, baseline=baseline, min_free_gb=0))
            self.assertFalse((different / "source").exists())


    def assert_qemu_img_manifest(self, tree, data):
        path = tree / "sdk/emulator/qemu-img.exe.manifest"
        original = path.read_bytes()
        self.assertEqual(original, (PUBREL / "config/qemu-img.exe.manifest").read_bytes())
        code_page = ET.fromstring(original).find(".//{http://schemas.microsoft.com/SMI/2019/WindowsSettings}activeCodePage")
        self.assertEqual(code_page.text, "UTF-8")
        # Recalculate the package checksums as well. A self-consistent package is not sufficient.
        path.unlink()
        with self.assertRaisesRegex(ValueError, "qemu-img.exe.manifest"):
            release.write_manifest(tree, data)
        path.write_bytes(original.replace(b">UTF-8<", b">Legacy<"))
        with self.assertRaisesRegex(ValueError, "qemu-img.exe.manifest"):
            release.write_manifest(tree, data)
        path.write_bytes(original)
        release.write_manifest(tree, data)

    def test_dual_sdk_disk_tool_manifest_and_historical_rebuild(self):
        root = self.folder()
        sdk, inventory, optional, _ = self.sdk_fixture(root)
        (sdk / "qemu-img.exe").write_bytes(b"shared")
        with inventory.open("a", encoding="utf-8") as f:
            f.write('"qemu-img.exe","可以发"\n')
        for version in ("0.59.1", "0.59.2"):
            tree = root / version
            engine = self.engine_artifact(root, version=version)
            _, meta = release.copy_sdk(sdk, tree, version, *engine, inventory=inventory,
                                       optional_inventory=optional)
            data = {"version": version, "build": "0.53.0", "upstream": "37.2.10", "min_automas": "5.9.0-beta.1", **meta}
            self.assertFalse((sdk / "qemu-img.exe.manifest").exists())
            self.assertEqual((tree / "sdk/emulator/qemu-img.exe").read_bytes(), b"shared")
            if version == "0.59.1":
                self.assertFalse((tree / "sdk/emulator/qemu-img.exe.manifest").exists())
                release.write_manifest(tree, data)
            else:
                self.assert_qemu_img_manifest(tree, data)

    def test_independent_window_dual_sdk_and_next_only_manifest(self):
        root = self.folder()
        sdk, inventory, optional, payload = self.sdk_fixture(root, window=True)
        runtime = {"qemu-img.exe": b"shared", "resources/modavd/modavd-prefetch": b"shared"}
        classic = {"source.properties": b"Pkg.BuildId=0.50.0",
                   "qemu/windows-x86_64/qemu-system-x86_64.exe": b"fixture",
                   "qemu/windows-x86_64/qemu-system-x86_64-headless.exe": b"fixture"}
        for n, raw in (runtime | classic).items():
            f = sdk / n
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(raw)
        with inventory.open("a", encoding="utf-8") as f:
            f.writelines(f'"{n}","可以发"\n' for n in runtime | classic)
        optional.write_bytes(release.SDK_INVENTORY_OPTIONAL.read_bytes())
        engine = self.engine_artifact(root, files={"emulator.exe": b"next", "emulator-check.exe": b"check",
                                                   "bin/qemu-system-x86_64.exe": b"qemu"})
        archive, producer, descriptor = self.standalone_window_fixture(root)
        tree = root / "dual"
        removed, meta = release.copy_sdk(sdk, tree, "0.50.0", *engine, inventory=inventory,
                                         optional_inventory=optional,
                                         window_input=(archive, producer), window_registration=_window_test_registration())
        prefetch_asset = tree / "sdk/emulator" / checks.NEXT_SHARED_PREFETCH
        prefetch_asset.parent.mkdir(parents=True, exist_ok=True)
        prefetch_asset.write_bytes(runtime[checks.NEXT_SHARED_PREFETCH])
        self.assertIn("fishtank.exe", removed)
        self.assertTrue((sdk / "fishtank.exe").is_file())
        self.assertFalse((tree / "sdk/emulator/fishtank.exe").exists())
        self.assertEqual(meta["window"], {"file": checks.WINDOW_PATH, **descriptor["files"]["fishtank.exe"]})
        data = {"version": "0.50.0", "build": "0.50.0", "upstream": "37.2.10", "min_automas": "5.9.0-beta.1", **meta}
        release.write_manifest(tree, data)
        self.assertEqual(checks.check_manifest(tree)["window"], meta["window"])
        self.assertFalse((tree / "sdk/emulator/qemu-img.exe.manifest").exists())
        # The same window reused from the published 0.50.0 bundle: the unchanged entry plus an explicit marker.
        marker = {"version": "0.50.0", "tag": "v0.50.0", "commit": "c" * 40,
                  "package": "ModAVD-0.50.0-win-x64.zip", "package_sha256": "d" * 64}
        reused = {**data, "version": "0.50.1", "window": {**meta["window"], "reuse": marker}}
        release.write_manifest(tree, reused)
        self.assertEqual(checks.check_manifest(tree)["window"]["reuse"], marker)
        for bad, error in (({**marker, "version": "0.50.1", "tag": "v0.50.1", "package": "ModAVD-0.50.1-win-x64.zip"},
                            "earlier release"),
                           ({**marker, "tag": "v0.49.0"}, "reuse marker"),
                           ({k: v for k, v in marker.items() if k != "commit"}, "reuse marker")):
            with self.subTest(marker=bad), self.assertRaisesRegex(ValueError, error):
                release.write_manifest(tree, {**reused, "window": {**meta["window"], "reuse": bad}})
        # Without the marker a 0.50.0 window never passes as a 0.50.1 one.
        with self.assertRaisesRegex(ValueError, "release version differs"):
            release.write_manifest(tree, {**data, "version": "0.50.1"})
        release.write_manifest(tree, data)
        # Recheck package ZIP and snapshot provenance, not only the extraction helper.
        out = root / "out"
        name = release.package_name(data["version"])
        packaged = out / "release" / name
        packaged.parent.mkdir(parents=True)
        shutil.copytree(tree, packaged)
        notice = packaged / "LICENSES"
        notice.mkdir()
        (notice / "NOTICE.txt").write_text("(package root) LICENSES/NOTICE.txt\n"
                                          "(package root) LICENSES/NOTICE.csv\n"
                                          "./resources/modavd/libmodavd_bridge.so\n"
                                          "./resources/modavd/modavd-prefetch\n./fishtank.exe\n", encoding="utf8")
        (notice / "NOTICE.csv").write_text((release.NOTICE_ADDITIONS_CSV).read_text(encoding="utf8").splitlines()[0]
                                           + "\n", encoding="utf8")
        release.standalone_window_notices(packaged)
        self.assertNotIn("\n./fishtank.exe\n", (notice / "NOTICE.txt").read_text(encoding="utf8"))
        release.write_manifest(packaged, data)
        release.save(out / "snapshot.json", {**data, "own": {}})
        (out / "removed-files.txt").write_text("fishtank.exe\n", encoding="utf8")
        self.write_zip(out / (name + ".zip"), packaged, "")
        with mock.patch.object(release, "check_bundled_ksu"):
            release.verify_standard_zip(out, release.load(out / "snapshot.json"))
            with self.assertRaisesRegex(ValueError, "identity differs"):
                release.verify_standard_zip(out, {**data, "own": {}, "window_runtime": {
                    **data["window_runtime"], "manifest_sha256": "1" * 64}})
        (tree / "sdk/emulator/source.properties").unlink()
        with self.assertRaisesRegex(ValueError, "incomplete classic runtime"):
            release.write_manifest(tree, data)
        # A *verification fixture*, not permission to assemble or publish a Next-only package.
        for n in ("emulator.exe", *[n for n in classic if n != "source.properties"]):
            (tree / "sdk/emulator" / n).unlink()
        release.write_manifest(tree, data)
        self.assertEqual(checks.check_manifest(tree)["window"], meta["window"])
        marker_path = tree / "sdk/emulator/engine-next/modavd-engine.json"
        original = release.load(marker_path)
        for patch, error in (({"version": "0.49.0"}, "mismatched Next engine marker"),
                             ({"base_commit": "1" * 40}, "mismatched Next engine marker"),
                             ({"sha256": {**original["sha256"], "emulator.exe": "1" * 64}},
                              "mismatched Next engine hash")):
            with self.subTest(patch=patch):
                release.save(marker_path, {**original, **patch})
                with self.assertRaisesRegex(ValueError, error):
                    release.write_manifest(tree, data)
        release.save(marker_path, {**original, "version": "0.24.0"})
        with self.assertRaisesRegex(ValueError, "mismatched Next engine marker"):
            release.write_manifest(tree, {**data, "engine_next": {**data["engine_next"], "version": "0.24.0"}})
        release.save(marker_path, original)
        shared = tree / "sdk/emulator/qemu-img.exe"
        shared.unlink()
        with self.assertRaisesRegex(ValueError, "essential Next or shared"):
            release.write_manifest(tree, data)
        shared.write_bytes(runtime["qemu-img.exe"])
        with self.assertRaisesRegex(ValueError, "explicit Windows manifest"):
            release.write_manifest(tree, {k: v for k, v in data.items() if k != "window"})
        (tree / checks.WINDOW_PREFIX / "fishtank.exe").write_bytes(b"wrong")
        with self.assertRaisesRegex(ValueError, "contents differ"):
            release.write_manifest(tree, {**data, "window": {"file": checks.WINDOW_PATH, "size": 5,
                                                            "sha256": hashlib.sha256(b"wrong").hexdigest()}})

    @contextlib.contextmanager
    def next_only_fixture(self, root):
        runtime = root / release.NEXT_SHARED_ZIP
        members = {checks.SDK_EMULATOR + n: ("fixture " + n).encode() for n in checks.NEXT_SHARED_DISK_TOOLS}
        # The signed-off donor contains Classic, but extraction has a strict positive list.
        for n in ("emulator.exe", "fishtank.exe", "source.properties", "qemu/windows-x86_64/qemu-system-x86_64.exe"):
            members[checks.SDK_EMULATOR + n] = b"donor-only Classic"
        with zipfile.ZipFile(runtime, "w") as z:
            for n, body in members.items():
                z.writestr(n, body)
            z.writestr(release.MANIFEST, json.dumps({"files": {
                n: {"size": len(body), "sha256": hashlib.sha256(body).hexdigest()} for n, body in members.items()}}))
        source = root / release.NEXT_SHARED_SOURCES
        with zipfile.ZipFile(source, "w") as z:
            z.writestr("source-fixture", b"proof")
        prefetch = root / "prefetch"
        prefetch.write_bytes(b"fixture prefetch")
        pins = root / "payload.SHA256SUMS.txt"
        pins.write_text(f"{release.sha(prefetch)}  {checks.NEXT_SHARED_PREFETCH}\n", encoding="utf-8")
        repo = root / "repo"
        (repo / "patches").mkdir(parents=True)
        shutil.copyfile(release.PATCH_SERIES, repo / "patches/series.json")
        (repo / "patches/BASE.md").write_text("# Test only\n", encoding="utf-8")
        engine, manifest = self.engine_artifact(root, version="1.0.0", files={"emulator.exe": b"next", "emulator-check.exe": b"check",
                                                          "bin/qemu-system-x86_64.exe": b"qemu"})
        authority, baseline, checkout, lock = synthetic_window_source_baseline(root / "registered")
        window, descriptor, _ = self.standalone_window_fixture(root, version="1.0.0", lock=lock)
        args = SimpleNamespace(next_only=True, build="1.0.0", version="1.0.0", repository=repo,
                               next_shared_runtime=runtime, next_shared_sources=source, prefetch=prefetch,
                               next_engine=engine, next_engine_manifest=manifest, window_archive=window,
                               window_manifest=descriptor, window_source=checkout, baseline=baseline,
                               output=root / "release-out")
        current = {"next_only": True, "min_updater": "v0.54.0", "min_automas": "5.9.0-beta.1"}
        with mock.patch.multiple(release, REPO=authority, HERE=authority / "tools/pubrel",
                                 WINDOW_SOURCES_BASELINE=authority / "release/0.53.0.sources.SHA256SUMS.txt",
                                 WINDOW_SOURCE_LOCK=authority / "tools/build/window-source-lock.json",
                                 WINDOW_MANIFEST=authority / "manifests/window.xml",
                                 next_shared_checksums=mock.DEFAULT,
                                 require_published_dual_updater=mock.DEFAULT) as patched:
            patched["next_shared_checksums"].return_value = {
                runtime.name: release.sha(runtime), source.name: release.sha(source)}
            registration = release.window_registration(args.baseline, args.version, args.window_source)
            self.assertEqual(registration["lock"], lock)
            self.assertEqual(len(registration["lock"]["projects"]), 53)
            self.assertEqual(len(registration["qt_6_5_3"]), 8)
            yield args, current, registration

    def pin_next_only_cli_fixture(self, args):
        authority = release.REPO
        sums = authority / "release" / f"{release.NEXT_SHARED_RELEASE}.SHA256SUMS.txt"
        sums.write_text("".join(f"{release.sha(p)}  {p.name}\n"
                                for p in (args.next_shared_runtime, args.next_shared_sources)), encoding="utf-8")

    def test_next_only_input_cli_uses_merged_window_registration(self):
        root = self.folder()
        with self.next_only_fixture(root) as (args, _, registration):
            self.pin_next_only_cli_fixture(args)
            authority = release.REPO
            command = [sys.executable, "-B", "-I", "-X", "utf8", str(authority / "tools/pubrel/release_tools.py"),
                       "next-only-input-check", "--version", args.version, "--baseline", str(args.baseline)]
            for name in ("next_shared_runtime", "next_shared_sources", "next_engine",
                         "next_engine_manifest", "window_archive", "window_manifest", "window_source"):
                command.extend(("--" + name.replace("_", "-"), str(getattr(args, name))))
            result = subprocess.run(command, capture_output=True, encoding="utf-8", timeout=15)
            self.assertEqual((result.returncode, result.stdout.strip()), (0, "verified"), result.stderr)
            for flag, expected in (("--version", "explicit numeric release version"),
                                   ("--window-source", "retained independent window checkout")):
                i = command.index(flag)
                rejected = subprocess.run(command[:i] + command[i + 2:], capture_output=True,
                                          encoding="utf-8", timeout=15)
                self.assertNotEqual(rejected.returncode, 0)
                self.assertIn(expected, rejected.stderr)
                self.assertFalse(args.output.exists())
            # The exact pinned window source lock must match, even with an otherwise valid descriptor.
            lock = registration["lock"]
            self.assertEqual(len(lock["projects"]), 53)
            record = release.load(args.window_manifest)
            record["source"]["commit"] = "1" * 40
            release.save(args.window_manifest, record)
            result = subprocess.run(command, capture_output=True, encoding="utf-8", timeout=15)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("source repo/commit differs", result.stderr)
            self.assertFalse(args.output.exists())

    def test_next_only_assemble_and_zip_without_classic_snapshot_or_tree(self):
        root = self.folder()
        with self.next_only_fixture(root) as (args, current, registration):
            community, own = self.community_inputs(root / "community")
            for path in (PUBREL / "config").glob("notice-community-*.txt"):
                shutil.copyfile(path, release.HERE / "config" / path.name)

            def licenses(*_):
                return {"NOTICE.txt": b"(package root) LICENSES/NOTICE.txt\n"
                                      b"(package root) LICENSES/NOTICE.csv\n"
                                      b"./resources/modavd/modavd-prefetch\n./emulator.exe\n",
                        "NOTICE.csv": release.NOTICE_ADDITIONS_CSV.read_bytes().splitlines()[0] + b"\n"}

            # External component trust and the E33 source gate use synthetic stand-ins. Engine/ZIP/member hashes,
            # scope, notices, actual root layout and update manifest all use the real production checks.
            with (mock.patch.object(release, "read_changelog", return_value=[current]),
                  mock.patch.object(release, "checked_sources", return_value={
                      "manager": {"go": "go-fixture", "tag": "v0.50.0"}, "ime": None,
                      "modavd": {"commit": "f" * 40}, "bridge": BRIDGE_SOURCE, **own}),
                  mock.patch.object(release, "require_window_manager"),
                  mock.patch.object(release, "copy_public_files"),
                  mock.patch.object(release, "stage_component_files"),
                  mock.patch.object(release, "component_manifest", return_value=None),
                  mock.patch.object(release, "component_inputs", return_value=({}, {
                      "manager": {"fake.zip": "unused"}, **community, "bridge": {"modavd-prefetch": args.prefetch},
                  }, {})),
                  mock.patch.object(release, "package_licenses", side_effect=licenses),
                  mock.patch.object(release, "extend_texts")):
                args.manager = args.package = args.changelog = None
                # Preflight validates reasons; here check their propagation into the private snapshot only.
                args.major_reason = "  fixture major reason  "
                release.assemble(args)
            name = release.package_name(args.version)
            tree = args.output / "release" / name
            manifest = checks.check_manifest(tree)
            snapshot = release.load(args.output / "snapshot.json")
            self.assertTrue(manifest["next_only"])
            self.assertEqual(snapshot["major_reason"], "fixture major reason")
            self.assertNotIn("major_reason", manifest)
            self.assertEqual(manifest["min_updater"], current["min_updater"])
            self.assertEqual(manifest["window"]["file"], checks.WINDOW_PATH)
            self.assertEqual(snapshot["window_sources"], registration)
            self.assertEqual(snapshot["series"], [])
            sdk = tree / "sdk/emulator"
            self.assertEqual({p.name for p in sdk.iterdir() if p.is_file()},
                             {*[n for n in checks.NEXT_SHARED_FILES if "/" not in n], "NOTICE.txt", "NOTICE.csv",
                              "qemu-img.exe.manifest"})
            self.assertTrue((sdk / checks.NEXT_SHARED_PREFETCH).is_file())
            self.assertNotIn("./emulator.exe", (tree / "LICENSES/NOTICE.txt").read_text(encoding="utf-8"))
            self.assertEqual(snapshot["packages"], release.release_records.release_packages("1.0.0"))
            self.assertFalse([n for n in release.map_files(tree) if release.in_full_package_only(n)])
            self.write_zip(args.output / (name + ".zip"), tree, "")
            with mock.patch.object(release, "check_bundled_ksu"):
                self.write_full_zip(args.output)
                release.verify_zip(args)
                release.save(args.output / "snapshot.json", {**snapshot, "min_updater": "0.54.1"})
                with self.assertRaisesRegex(ValueError, "policy differs"):
                    release.verify_zip(args)

    def test_next_only_preflight_requires_the_published_dual_bridge(self):
        def published(extra=None, **changes):
            tag = "v0.54.0"
            machine = {"version": tag, "build": "0.54.0", "upstream": "36.5.0", "min_automas": None,
                       "changes": {tag: {"修复": ["fixture"]}}, **(extra or {})}
            body = checks.machine_line(machine) + "\nSynthetic control\n" + checks.SEPARATOR + "\n"
            return {"tagName": tag, "isDraft": False, "isPrerelease": False, "publishedAt": "2026-01-01T00:00:00Z",
                    "assets": [{"name": "ModAVD-0.54.0-win-x64.zip", "state": "uploaded", "size": 42}],
                    "body": body, **changes}

        current = {"next_only": True, "min_updater": "0.54.0"}
        root = self.folder()
        args = SimpleNamespace(next_only=True, build="1.0", version="1.0.0", changelog=None,
                               output=Path(root) / "not-created", min_free_gb=0)
        for info, failure in (
            (published(), None),
            (published({"next_only": False}), None),
            (published({"next_only": True}), "is Next-only"),
            (FileNotFoundError("gh unavailable"), "lookup failed"),
            (RuntimeError("remote release not found"), "lookup failed"),
            (published(isDraft=True), "not published"),
            (published(isPrerelease=True), "is a prerelease"),
            (published(isPrerelease=None), "valid prerelease status"),
            (published(tagName="v0.54.1"), "not published"),
            (published(publishedAt=None), "not published"),
            (published(assets=[]), "full Windows package"),
            (published(assets=[{"name": "ModAVD-0.54.0-win-x64.zip", "state": "starter", "size": 42}]),
             "full Windows package"),
            (published(body="plain announcement"), "machine-readable line"),
            (published(body=published()["body"].replace('{"version"', '{"next_only":true,"next_only":false,"version"')),
             "unambiguous"),
            (published({"next_only": "false"}), "machine-readable line"),
            (published({"version": "v0.54.1"}), "machine-readable line"),
        ):
            with (self.subTest(failure=failure, info=info),
                  mock.patch.object(release, "read_changelog", return_value=[current]),
                  mock.patch.object(release, "next_only_source_registration",
                                    side_effect=ValueError("reached the subsequent source gate")) as following,
                  mock.patch.object(release, "run") as remote):
                if isinstance(info, Exception):
                    remote.side_effect = info
                else:
                    remote.return_value = json.dumps(info).encode()
                with self.assertRaisesRegex(ValueError, failure or "subsequent source gate"):
                    release.preflight(args)
                remote.assert_called_once_with("gh", "release", "view", "v0.54.0", "--repo", "github.com/ModAVD/ModAVD",
                                               "--json", "tagName,isDraft,isPrerelease,publishedAt,body,assets")
                self.assertEqual(following.called, failure is None)
                self.assertFalse(args.output.exists())

    def test_dual_preflight_does_not_query_the_minimum_release(self):
        args = SimpleNamespace(next_only=False, build="0.54", version="0.54.0", changelog=None,
                               snapshot=None, output=self.folder(), min_free_gb=0)
        with (mock.patch.object(release, "read_changelog", return_value=[{"min_updater": "0.53.0"}]),
              mock.patch.object(release, "load", return_value={"build": "mismatch"}),
              mock.patch.object(release, "run", side_effect=AssertionError("network forbidden")) as remote):
            with self.assertRaisesRegex(ValueError, "Snapshot build does not match"):
                release.preflight(args)
            remote.assert_not_called()

    def test_next_only_rejects_extra_classic_missing_next_or_window(self):
        root = self.folder()
        with self.next_only_fixture(root) as (args, current, registration):
            data = release.next_only_release_metadata(args, current, args.version)
            dest = root / "candidate"
            with mock.patch.object(release, "component_inputs", return_value=({}, {
                    "bridge": {"modavd-prefetch": args.prefetch}}, {})):
                meta = release.place_next_only_sdk(args, dest, args.version, registration, data)
            data.update(version=args.version, upstream=args.version, min_automas=current["min_automas"], **meta)
            sdk = dest / "sdk/emulator"
            self.assert_qemu_img_manifest(dest, data)
            for name in ("emulator.exe", "source.properties", "qemu/windows-x86_64/qemu-system-x86_64.exe",
                         "engine-next/qemu/classic.exe", "sdk/system-images/android-34/google_apis/x86_64/system.img",
                         "unmanaged.dll", "outside/emulator.exe", "outside/qemu-system-x86_64.exe"):
                path = (dest if name.startswith(("sdk/", "outside/")) else sdk) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"foreign fixture")
                with self.subTest(extra=name), self.assertRaises(ValueError):
                    release.write_manifest(dest, data)
                path.unlink()
            for name in ("engine-next/emulator-check.exe", "engine-next/modavd-engine.json", "window/fishtank.exe",
                         "window/runtime-manifest.json", "qemu-img.exe", "libglib2_windows_msvc-x86_64.dll",
                         "libandroid-emu-base-logging.dll", "libabseil_dll.dll", "vcruntime140_1.dll"):
                with self.subTest(missing=name):
                    p = sdk / name
                    contents = p.read_bytes()
                    p.unlink()
                    with self.assertRaises(ValueError):
                        release.write_manifest(dest, data)
                    p.write_bytes(contents)
            args.sdk = root / "classic"
            with self.assertRaisesRegex(ValueError, "does not take a Classic SDK"):
                release.next_only_source_registration(args)
            args.sdk = None
            args.window_archive = None
            with self.assertRaisesRegex(ValueError, "--window-archive"):
                release.next_only_source_registration(args)
            with self.assertRaisesRegex(ValueError, "min_updater"):
                release.next_only_release_metadata(args, {**current, "min_updater": None}, args.version)
            for minimum, message in (("0.52.0", "newer than 0.53"), ("v0.53.0", "newer than 0.53"),
                                     ("1.0.0", "strictly older"), ("v1.0.1", "strictly older")):
                with self.subTest(minimum=minimum):
                    with self.assertRaisesRegex(ValueError, message):
                        release.next_only_release_metadata(args, {**current, "min_updater": minimum}, args.version)
                    with self.assertRaisesRegex(ValueError, message):
                        release.write_manifest(dest, {**data, "min_updater": minimum})
            with self.assertRaisesRegex(ValueError, "needs next_only: true"):
                checks.check_next_only({**data, "version": "v" + args.version, "platform": "win-x64",
                                        "next_only": False}, {})
            with self.assertRaisesRegex(ValueError, "needs next_only: true"):
                release.next_only_release_metadata(args, {**current, "next_only": False}, args.version)
            adjacent = checks.SDK_EMULATOR + "libabseil_dll.dll"
            with zipfile.ZipFile(args.next_shared_runtime) as z:
                members = {n: z.read(n) for n in z.namelist()}
            body = members.pop(adjacent)
            members[checks.SDK_EMULATOR + "lib64/libabseil_dll.dll"] = body
            with zipfile.ZipFile(args.next_shared_runtime, "w") as z:
                for n, content in members.items():
                    z.writestr(n, content)
            with mock.patch.object(release, "next_shared_checksums", return_value={
                    release.NEXT_SHARED_ZIP: release.sha(args.next_shared_runtime),
                    release.NEXT_SHARED_SOURCES: release.sha(args.next_shared_sources)}):
                with self.assertRaisesRegex(ValueError, "donor lacks sdk/emulator/libabseil_dll.dll"):
                    release.copy_next_shared(args)

    def test_next_only_pins_shared_source_inventory_and_qt(self):
        root = self.folder()
        archive = root / release.NEXT_SHARED_SOURCES
        prefix = archive.stem + "/"
        qt = "qtbase-everywhere-src-6.5.3.tar.xz"
        members = {qt: b"mock Qt source", "SOURCES.txt": b"mock donor sources",
                   "manifest-0.53.0.xml": b"<manifest />", "modavd-src.tar.xz": b"old ModAVD sources"}
        sums = {n: hashlib.sha256(body).hexdigest() for n, body in members.items()}
        reference = root / "release" / "0.53.0.sources.SHA256SUMS.txt"
        reference.parent.mkdir()
        reference.write_text("".join(f"{digest}  {n}\n" for n, digest in sums.items()), encoding="utf-8")

        def fixture(extra=""):
            with zipfile.ZipFile(archive, "w") as z:
                for n, body in members.items():
                    z.writestr(prefix + n, body)
                z.writestr(prefix + "SHA256SUMS.txt", reference.read_bytes())
                if extra:
                    z.writestr(prefix + extra, b"stray source")
            return {archive.name: release.sha(archive)}

        data = {"version": "1.0.0", "engine_next": {}, "own": {}, "window_sources": {
            "lock": {"projects": []}, "qt_6_5_3": {qt: sums[qt]}}}
        args = SimpleNamespace(next_shared_sources=archive, baseline=root, min_free_gb=23)
        out = root / "candidate"
        (out / "logs").mkdir(parents=True)
        dest = out / "source"
        dest.mkdir()
        trusted = fixture()
        with (mock.patch.object(release, "REPO", root),
              mock.patch.object(release, "next_shared_checksums", return_value=trusted),
              mock.patch.object(release, "window_registration", return_value=data["window_sources"]),
              mock.patch.object(release, "window_sources_text", return_value="Mock E33 source notice\n"),
              mock.patch.object(release, "own_sources", return_value={}),
              mock.patch.object(release, "own_sources_text", return_value="Mock release source notice\n"),
              mock.patch.object(release, "engine_next_sources_text", return_value="Mock Next source notice\n"),
              mock.patch.object(release, "disk_budget", side_effect=[RuntimeError("space guard"), None]) as budget):
            with self.assertRaisesRegex(RuntimeError, "space guard"):
                release.next_only_sources(out, dest, data, args)
            self.assertEqual(list(dest.iterdir()), [])
            release.next_only_sources(out, dest, data, args)
            self.assertEqual(budget.call_args_list, [mock.call(dest, 23), mock.call(dest, 23)])
        self.assertEqual(release.sha(dest / qt), sums[qt])
        self.assertEqual((dest / "shared-runtime-SOURCES.txt").read_bytes(), members["SOURCES.txt"])
        self.assertEqual((dest / "shared-runtime-classic-inputs.xml").read_bytes(), members["manifest-0.53.0.xml"])
        self.assertFalse((dest / "modavd-src.tar.xz").exists())
        self.assertEqual(release.load(dest / "window-source-lock.json"), data["window_sources"]["lock"])
        self.assertIn("Mock E33 source notice", (dest / "SOURCES.txt").read_text(encoding="utf-8"))
        self.assertIn({"file": "window-source-lock.json", "action": "registered",
                       "sha256": release.sha(dest / "window-source-lock.json")},
                      release.load(out / "logs/source-assets.json"))
        # Wrong outer digest and out-of-scope members fail separately, without trusting the contents' claims.
        rogue = fixture("rogue.tar.xz")
        with mock.patch.object(release, "next_shared_checksums", return_value=trusted):
            with self.assertRaisesRegex(ValueError, "SHA-256 differs"):
                release.copy_next_shared_sources(archive, root)
        with (mock.patch.object(release, "REPO", root),
              mock.patch.object(release, "next_shared_checksums", return_value=rogue)):
            with self.assertRaisesRegex(ValueError, "source inventory"):
                release.copy_next_shared_sources(archive, root)

    def test_dual_engine_rejects_next_only_changelog_or_snapshot_before_writes(self):
        root = self.folder()
        snapshot = root / "snapshot.json"
        series = [{"repo": r, "dir": r, "base": "a" * 40, "head": "b" * 40} for r in release.AOSP_REPOS]
        projects = "".join(f'<project path="{r}" revision="{"b" * 40}"/>' for r in release.AOSP_REPOS)
        old = {"build": "0.54.0", "version": "0.54.0", "series": series,
               "manifest_xml": f"<manifest>{projects}</manifest>"}
        sdk = root / "sdk"
        (sdk / "emulator").mkdir(parents=True)
        (sdk / "emulator/source.properties").write_text("Pkg.BuildId=0.54.0\n", encoding="utf-8")
        args = SimpleNamespace(next_only=False, build="0.54.0", version="0.54.0", snapshot=snapshot,
                               sdk=sdk, output=root / "output", changelog=root / "changelog.json", min_free_gb=0)
        current = {"version": "v0.54.0", "build": "0.54.0", "min_automas": "5.9.0-beta.1", "changes": {"修复": ["夹具说明"]},
                   "min_updater": "v0.53.0"}
        for entry, sdk_record in (({**current, "next_only": True}, old), ({**current, "next_only": False}, old),
                                  (current, {**old, "next_only": True}), (current, {**old, "next_only": False})):
            with self.subTest(entry=entry, snapshot=sdk_record), mock.patch.object(release, "checked_sources") as trust:
                release.save(snapshot, sdk_record)
                release.save(args.changelog, [entry])
                for cmd in (release.preflight, release.assemble):
                    with self.assertRaisesRegex(ValueError, "Dual-engine packaging cannot use next_only"):
                        cmd(args)
                self.assertFalse(args.output.exists())
                trust.assert_not_called()
        release.save(args.changelog, [current])
        release.require_dual_engine_policy(release.read_changelog(args.changelog, args.version, args.build)[0], old)
        # Protect the separate notes command even if somebody changes the changelog after assembly.
        args.output.mkdir()
        release.save(args.output / "snapshot.json", old)
        release.save(args.changelog, [{**current, "next_only": True}])
        with self.assertRaisesRegex(ValueError, "Dual-engine packaging cannot use next_only"):
            release.notes(args)
        self.assertFalse((args.output / "release-notes.md").exists())

    @unittest.skipUnless(shutil.which("pwsh"), "release chain runs on PowerShell")
    def test_next_only_chain_fails_before_writing_worktree(self):
        root = self.folder()
        work = root / "no worktree"
        command = ["pwsh", "-NoProfile", "-File", str(PUBREL / "release-chain.ps1"),
                   "-Build", "1.0", "-Version", "1.0.0", "-WorkRoot", str(work)]
        for flags, problem in [
                (["-NextOnly"], "requires -MinUpdater"),
                (["-NextOnly", "-MinUpdater", "0.99.0", "-NextEngine", str(root / "engine.zip")], "requires Next engine and window archive pairs"),
                (["-NextOnly", "-PackageRun", "7", "-MinUpdater", "0.99.0", "-WindowSource", str(root)], "requires Next engine and window archive pairs"),
                (["-WithoutWindows", "-NextOnly"], "-WithoutWindows"),
                (["-WithoutWindows", "-PackageRun", "7"], "-WithoutWindows"),
                (["-WithoutWindows", "-Note", "x"], "-NoteEn"),
                (["-DesktopAssets", str(root)], "-DryRun"),
                (["-NextOnly", "-MinUpdater", "v0.53.0"], "must be newer than 0.53.0"),
                (["-NextOnly", "-MinUpdater", "1.0.0"], "must be strictly older"),
                (["-NextOnly", "-Sdk", str(root)], "does not use a Classic"),
                (["-NextSharedRuntime", str(root / "payload")], "require -NextOnly")]:
            with self.subTest(flags=flags):
                p = subprocess.run(command + flags, capture_output=True, encoding="utf-8", errors="replace", timeout=15)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn(problem, p.stdout + p.stderr)
                self.assertFalse(work.exists())

    @unittest.skipUnless(shutil.which("pwsh"), "release chain runs on PowerShell")
    def test_next_only_chain_forwards_version_and_window_checkout_to_startup_gate(self):
        root = self.folder()
        work = root / "no worktree"
        with self.next_only_fixture(root) as (args, _, _):
            self.pin_next_only_cli_fixture(args)
            config = root / "local.psd1"
            config.write_text("@{ Baseline = '" + str(args.baseline).replace("'", "''") + "' }\n", encoding="utf-8")
            log = root / "query-log.txt"
            fixture = root / "published-release.json"
            # Inject the transport at the exact Python subprocess boundary, not on PATH
            # (Windows may choose a real gh.exe ahead of a test .cmd shim).
            startup_tool = release.HERE / "release_tools.py"
            startup_tool.rename(startup_tool.with_name("release_tools_fixture.py"))
            startup_tool.write_text(
                "import os, sys\n"
                "from pathlib import Path\n"
                "sys.path.insert(0, str(Path(__file__).parent))\n"
                "import release_tools_fixture as tool\n"
                "real_run = tool.run\n"
                "def offline_run(*args, **kwargs):\n"
                "    if args[0] != 'gh':\n"
                "        return real_run(*args, **kwargs)\n"
                "    assert args == ('gh', 'release', 'view', 'v0.54.0', '--repo', 'github.com/ModAVD/ModAVD', "
                "'--json', 'tagName,isDraft,isPrerelease,publishedAt,body,assets'), args\n"
                "    with Path(os.environ['DOT118_QUERY_LOG']).open('a') as log:\n"
                "        print('queried', file=log)\n"
                "    return Path(os.environ['DOT118_RELEASE_DATA']).read_bytes()\n"
                "tool.run = offline_run\n"
                "code = tool.main()\n"
                "if sys.argv[1] == 'next-only-min-updater-check' and code == 0:\n"
                "    print('benign minimum policy warning', file=sys.stderr)\n"
                "    if os.environ.get('DOT118_FORCE_NONZERO') == '1':\n"
                "        sys.exit(23)\n"
                "sys.exit(code)\n", encoding="ascii")
            env = {**os.environ, "MODAVD_TOOLS_CONFIG": str(config), "GH_HOST": "fixture.invalid",
                   "DOT118_QUERY_LOG": str(log), "DOT118_RELEASE_DATA": str(fixture)}
            machine = {"version": "v0.54.0", "build": "0.54.0", "upstream": "36.5.0", "min_automas": None,
                       "changes": {"v0.54.0": {"修复": ["fixture"]}}}
            official = {"tagName": "v0.54.0", "isDraft": False, "isPrerelease": False,
                        "publishedAt": "2026-01-01T00:00:00Z",
                        "body": checks.machine_line(machine) + "\nSynthetic control\n" + checks.SEPARATOR,
                        "assets": [{"name": "ModAVD-0.54.0-win-x64.zip", "state": "uploaded", "size": 42}]}
            command = ["pwsh", "-NoProfile", "-File", str(release.HERE / "release-chain.ps1"),
                       "-Build", "1.0", "-Version", args.version, "-WorkRoot", str(work),
                       "-NextOnly", "-MinUpdater", "0.54.0", "-Python", sys.executable]
            for flag, member in (("NextSharedRuntime", "next_shared_runtime"),
                                 ("NextSharedSources", "next_shared_sources"),
                                 ("NextEngine", "next_engine"), ("NextEngineManifest", "next_engine_manifest"),
                                 ("WindowArchive", "window_archive"), ("WindowManifest", "window_manifest")):
                command.extend(("-" + flag, str(getattr(args, member))))
            source = ["-WindowSource", str(args.window_source)]
            for extra, metadata, force_nonzero, expected, calls in (
                ([], None, False, "explicit -Version and -WindowSource", 0),
                (source, None, False, "published release lookup failed", 1),
                (source, {**official, "isPrerelease": True}, False, "is a prerelease", 1),
                (source, official, False, "No SrcRoot:", 1),
                (source, official, True, "minimum updater preflight failed (exit 23", 1),
            ):
                if log.exists():
                    log.unlink()
                if metadata is not None:
                    fixture.write_text(json.dumps(metadata), encoding="ascii")
                run_env = {**env, "DOT118_FORCE_NONZERO": "1" if force_nonzero else "0"}
                result = subprocess.run(command + extra, env=run_env, capture_output=True, encoding="utf-8",
                                        errors="replace", timeout=25)
                self.assertNotEqual(result.returncode, 0)
                # PowerShell's concise view wraps and colorizes diagnostics according to the host width.
                plain = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", result.stdout + result.stderr)
                plain = re.sub(r"\n[ \t]*\|[ \t]+", " ", plain)
                self.assertIn(expected, " ".join(plain.split()))
                self.assertEqual(len(log.read_text().splitlines()) if log.exists() else 0, calls)
                if metadata == official:
                    self.assertIn("benign minimum policy warning", result.stderr)
                    self.assertNotIn("benign minimum policy warning", result.stdout)
                if metadata is None or metadata.get("isPrerelease") or force_nonzero:
                    self.assertNotIn("No SrcRoot:", plain)
                self.assertFalse(work.exists())
                self.assertFalse(args.output.exists())

    def test_independent_window_zip_rejects_bad_manifests(self):
        root = self.folder()
        archive, manifest, descriptor = self.standalone_window_fixture(root)
        release.checked_window_archive(archive, manifest, "0.50.0", registration=_window_test_registration())
        with self.assertRaisesRegex(ValueError, "release version"):
            release.checked_window_archive(archive, manifest, "0.50.1", registration=_window_test_registration())
        for expect, broken in (("ZIP size or SHA", {**descriptor, "archive": {**descriptor["archive"], "sha256": "0"*64}}),
                               ("required files", {**descriptor, "files": {n:r for n,r in descriptor["files"].items()
                                                                          if "QtWebEngineProcess" not in n}}),
                               ("file SHA", {**descriptor, "files": {**descriptor["files"], "fishtank.exe":
                                                                   {**descriptor["files"]["fishtank.exe"], "sha256": "0"*64}}})):
            with self.subTest(expect=expect):
                release.save(manifest, broken)
                with self.assertRaisesRegex(ValueError, expect):
                    release.checked_window_archive(archive, manifest, "0.50.0", registration=_window_test_registration())
        release.save(manifest, descriptor)
        staged = root / "emulator"
        staged.mkdir()
        (staged / "fishtank.exe").write_bytes(b"legacy")
        with self.assertRaisesRegex(ValueError, "collides"):
            release.place_window_archive(archive, manifest, "0.50.0", staged, registration=_window_test_registration())
        self.assertFalse((staged / "window").exists())

    def test_independent_window_rejects_ambiguous_names_and_nonregular_members(self):
        for names in (["aux.txt"], ["/ignored"], ["ignored//child"], ["ignored/./child"],
                      ["Foo.dll", "foo.dll"], ["lib/a.dll", "Lib/b.dll"], ["lib", "lib/a.dll"],
                      ["emulator.exe"], ["nested/fishtank.exe"], ["source.properties"],
                      ["helper.BAT"], ["lib/tool.scr"], ["helper.cmd"], ["helper.ps1"], ["viewer.vbs"]):
            with self.subTest(names=names), self.assertRaises(ValueError):
                checks.check_window_paths(names)
        root = self.folder()
        archive, manifest, descriptor = self.standalone_window_fixture(root)
        with zipfile.ZipFile(archive) as z:
            bodies = {n: z.read(n) for n in descriptor["files"]}
        with zipfile.ZipFile(archive, "w") as z:
            for n, content in bodies.items():
                item = zipfile.ZipInfo(n)
                if n == "fishtank.exe":
                    item.create_system = 3
                    item.external_attr = 0o120777 << 16
                z.writestr(item, content)
        descriptor["archive"] = {"size": archive.stat().st_size, "sha256": release.sha(archive)}
        release.save(manifest, descriptor)
        with self.assertRaisesRegex(ValueError, "not a regular file"):
            release.checked_window_archive(archive, manifest, "0.50.0", registration=_window_test_registration())

    def test_registered_runtime_rejects_extra_missing_and_disguised_dlls(self):
        root = self.folder()
        for index, (edit, expected) in enumerate((
            (lambda f: {**f, "Qt6LocationAndroidEmu.dll": b"synthetic extra DLL"}, "outside the runtime inventory"),
            (lambda f: {**f, "LICENSES/Qt6LocationAndroidEmu.dll": b"synthetic extra DLL"}, "outside the runtime inventory"),
            (lambda f: {**f, "LICENSES/extra.txt": b"MZ\0synthetic extra DLL"}, "not plain text"),
            (lambda f: {n: b for n, b in f.items() if n != "lib64/qt/bin/qtwebengine_locales/am.pak"}, "missing runtime inventory"),
            (lambda f: {("msvcp140.dll" if n == "MSVCP140.dll" else n): b for n, b in f.items()}, "missing required"),
        )):
            with self.subTest(expected=expected):
                folder = root / str(index)
                folder.mkdir()
                archive, manifest, _ = self.standalone_window_fixture(folder, entries=edit)
                with self.assertRaisesRegex(ValueError, expected):
                    release.checked_window_archive(archive, manifest, "0.50.0", registration=_window_test_registration())
        archive, manifest, _ = self.standalone_window_fixture(root)
        with self.assertRaisesRegex(ValueError, "verified source registration"):
            release.checked_window_archive(archive, manifest, "0.50.0", registration=None)
        with self.assertRaisesRegex(ValueError, "verified source registration"):
            release.place_window_archive(archive, manifest, "0.50.0", root / "emulator", registration=None)
        self.assertFalse((root / "emulator").exists())

    def test_runtime_qt_libraries_plugins_and_helper_map_to_registered_source_modules(self):
        modules = {
            "qtbase": {"Qt6CoreAndroidEmu.dll", "Qt6GuiAndroidEmu.dll", "Qt6NetworkAndroidEmu.dll",
                       "Qt6OpenGLAndroidEmu.dll", "Qt6WidgetsAndroidEmu.dll",
                       "qwindowsAndroidEmu.dll", "qgifAndroidEmu.dll", "qicoAndroidEmu.dll",
                       "qjpegAndroidEmu.dll"},
            "qtdeclarative": {"Qt6QmlAndroidEmu.dll", "Qt6QmlModelsAndroidEmu.dll",
                              "Qt6QuickAndroidEmu.dll", "Qt6QuickWidgetsAndroidEmu.dll"},
            "qtimageformats": {"qicnsAndroidEmu.dll", "qtgaAndroidEmu.dll", "qtiffAndroidEmu.dll",
                               "qwbmpAndroidEmu.dll", "qwebpAndroidEmu.dll"},
            "qtpositioning": {"Qt6PositioningAndroidEmu.dll"},
            "qtsvg": {"Qt6SvgAndroidEmu.dll", "Qt6SvgWidgetsAndroidEmu.dll", "qsvgAndroidEmu.dll",
                      "qsvgiconAndroidEmu.dll"},
            "qtwebchannel": {"Qt6WebChannelAndroidEmu.dll"},
            "qtwebengine": {"Qt6WebEngineCoreAndroidEmu.dll", "Qt6WebEngineWidgetsAndroidEmu.dll",
                            "QtWebEngineProcess.exe"},
            "qtwebsockets": {"Qt6WebSocketsAndroidEmu.dll"},
        }
        self.assertEqual(set(modules), set(release.WINDOW_QT_MODULES))
        pairs = [n for names in modules.values() for n in names]
        self.assertEqual(len(set(pairs)), len(pairs))
        actual = {name.rsplit("/", 1)[-1] for name in checks.window_runtime_files()
                  if re.search(r"(?:^|/)Qt6[^/]+[.]dll$", name, re.I)
                  or (name.startswith("lib64/qt/") and name.lower().endswith((".dll", ".exe")))}
        self.assertEqual(actual, set(pairs))


    def test_independent_window_arguments_are_fail_closed(self):
        self.assertIsNone(release.standalone_window_args(SimpleNamespace(), {}))
        valid = {"version": "1.0.0", "window_archive": "zip", "window_manifest": "json", "next_engine": "next",
                 "next_engine_manifest": "next-json", "window_source": "checkout"}
        for kw, snapshot, error in (({"window_archive": "zip"}, {}, "go together"),
                                    ({"window_source": "checkout"}, {}, "only goes with"),
                                    ({"window_reuse_package": "ModAVD-0.9.0-win-x64.zip"}, {}, "reuse-package only goes with"),
                                    ({**valid, "version": None}, {}, "explicit numeric release version"),
                                    ({**valid, "next_engine": None}, {}, "checked Next engine"),
                                    (valid, {"window_build": True}, "Do not combine")):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                release.standalone_window_args(SimpleNamespace(**kw), snapshot)
        self.assertEqual(release.standalone_window_args(SimpleNamespace(**valid), {}), ("zip", "json"))

    def test_next_only_forwards_the_window_reuse_inputs(self):
        root = self.folder()
        names = ("next_shared_runtime", "next_shared_sources", "next_engine", "next_engine_manifest",
                 "window_archive", "window_manifest", "window_reuse_package")
        for name in names:
            (root / name).write_bytes(b"fixture")
        args = SimpleNamespace(version="1.0.1", window_source=root, baseline="baseline", output=root / "out",
                               require_rebuilt_engine=True, **{name: root / name for name in names})
        with mock.patch.object(release, "verified_window_registration", return_value={"lock": {}}) as verify:
            release.next_only_source_registration(args, "1.0.1")
        self.assertEqual(verify.call_args.kwargs["published"], root / "window_reuse_package")
        self.assertIs(verify.call_args.kwargs["require_rebuilt"], True)
        (root / "window_reuse_package").unlink()
        with self.assertRaisesRegex(ValueError, "existing --window-reuse-package"):
            release.next_only_source_registration(args, "1.0.1")

    def test_optional_group_half_set_is_rejected(self):
        root = self.folder()
        sdk, inventory, optional, payload = self.sdk_fixture(root, window=True)
        optional.write_text('"组","文件","结论"\n"window","fishtank.exe","可以发"\n'
                            '"window","fishtank-helper.dll","可以发"\n', encoding="utf-8-sig")
        with self.assertRaisesRegex(ValueError, "optional group window is incomplete"):
            release.copy_sdk(sdk, root / "release", "0.50.0", inventory=inventory,
                             optional_inventory=optional)
        # a file outside the policy is still an error
        with self.assertRaisesRegex(ValueError, "inventory changed"):
            release.check_inventory({"emulator.exe", "other.exe"}, {"emulator.exe"}, {})

    def test_reused_next_selects_historical_tree_and_defers_only_unshipped_patch(self):
        def patch(label):
            return (f"From: Example <example@example.invalid>\nSubject: [PATCH] {label}\n\n"
                    f"---\ndiff --git a/test b/test\n--- a/test\n+++ b/test\n@@ -1 +1 @@\n-a\n+{label}\n").encode()

        root = self.folder()
        release.git(root, "init", "-q")
        release.git(root, "config", "user.name", "Fixture")
        release.git(root, "config", "user.email", "fixture@example.invalid")
        gold = {"dir": "engine/goldfish/42", "repo": "hardware/generic/goldfish", "base": "a" * 40,
                "head": "b" * 40, "count": 1, "tree": "c" * 40}
        qemu = {"dir": "engine/qemu/42", "repo": "third_party/qemu", "base": "1" * 40,
                "head": "2" * 40, "count": 2, "tree": "3" * 40}
        record_path = root / "patches/series.json"
        for record in (gold, qemu):
            folder = root / "patches" / record["dir"]
            folder.mkdir(parents=True)
            for n in range(1, record["count"] + 1):
                (folder / f"{n:04d}.patch").write_bytes(patch(folder.parent.name + str(n)))
        release.save(record_path, [gold, qemu])
        upstream = [{"name": "qemu", "path": qemu["repo"], "commit": qemu["base"]},
                    {"name": "gfxstream", "path": "hardware/google/gfxstream", "commit": "4" * 40}]
        groups = [dict(g, replayed=True, head="8" * 40) for g in release.next_series(record_path)]
        archive, manifest = self.engine_artifact(root, groups=groups, upstream=upstream)
        base = self.next_engine_base(root)
        same = release.next_engine_info(archive, manifest, "0.50.0", record_path, base, repository=root)
        self.assertNotIn("reuse", same)
        lines = base.read_text("utf-8").splitlines()
        release.merge_next_engine_version(lines, same, "0.50.0")
        base.write_text("\n".join(lines), encoding="utf-8")
        (root / "patches/BASE.md").write_text(base.read_text("utf-8"), encoding="utf-8")
        release.git(root, "add", "patches")
        release.git(root, "commit", "-qm", "published historical sources")
        release.git(root, "tag", "v0.50.0")
        previous = release.git(root, "rev-parse", "HEAD")
        extra = root / "patches" / qemu["dir"] / "0003.patch"
        extra.write_bytes(patch("new"))
        changes = root / "changelog.d"
        changes.mkdir()
        (changes / "718-deferred.fix.md").write_text("变更\nDeferred fix\n", encoding="utf-8")
        future = dict(qemu, count=3, tree="9" * 40)
        release.save(record_path, [gold, future])
        release.git(root, "add", "patches", "changelog.d")
        release.git(root, "commit", "-qm", "Defer unseen patch (#727)", "-m", "Refs ModAVD/ModAVD#718")
        with self.assertRaisesRegex(ValueError, "does not match"):
            release.next_engine_info(archive, manifest, "0.50.0", record_path, base, repository=root)
        with self.assertRaisesRegex(ValueError, "require-rebuilt-engine"):
            release.next_engine_info(archive, manifest, "0.50.1", record_path, base, repository=root, require_rebuilt=True)
        reused = release.next_engine_info(archive, manifest, "0.50.1", record_path, base, repository=root)
        self.assertEqual(reused["reuse"], {"tag":"v0.50.0", "commit":previous})
        self.assertIn("next-v0.50.0", release.engine_next_sources_text(reused, "0.50.1"))
        out = root / "out"
        src = out / "source"
        src.mkdir(parents=True)
        release.save(out / "snapshot.json", {"engine_next": reused})
        release.archive_reused_engine_sources(out, src, root)
        with zipfile.ZipFile(src / "reused-next-patches.zip") as z:
            self.assertNotIn(extra.relative_to(root).as_posix(), z.namelist())
            rows = json.loads(z.read("patches/series.json"))
            self.assertEqual([(r["repo"], r["count"], r["tree"]) for r in rows],
                             [(gold["repo"], 1, gold["tree"]), (qemu["repo"], 2, qemu["tree"])])
        with mock.patch("builtins.print") as printed:
            release.next_reuse_plan(SimpleNamespace(repository=root, version="0.50.1", next_engine=archive,
                next_engine_manifest=manifest, require_rebuilt_engine=False, hold=[]))
        plan = json.loads(printed.call_args.args[0])
        self.assertEqual(plan["omitted"], [{"path": extra.relative_to(root).as_posix(), "pr": 727,
                                          "issues": [718], "fragments": ["718-deferred.fix.md"]}])
        release.git(root, "tag", "-d", "v0.50.0")
        with self.assertRaisesRegex(ValueError, "no earlier released tag"):
            release.next_engine_info(archive, manifest, "0.50.1", record_path, base, repository=root)

    def test_component_notice_preflight_keeps_the_two_notices_apart(self):
        _, community = self.community_inputs(self.folder())
        own = {"launcher": {"filename": "test.apk"}, **community}
        files = [p for p in release.component_package_files(own) if not p.startswith(("sdk/", "LICENSES/"))]
        self.assertFalse(list(filter(release.in_full_package_only, files)))
        base = "\n".join("(package root) " + f for f in files)
        release.check_component_notice_preflight(base, own)
        with self.assertRaisesRegex(ValueError, "no entry for components/test.apk"):
            release.check_component_notice_preflight(base.replace("components/test.apk", "components/test.apk.bak"), own)
        with mock.patch.object(Path, "read_text", return_value="(package root) other.exe\n"):
            with self.assertRaisesRegex(ValueError, "does not name every file of ModAVD/ModAVD-NuxtUI"):
                release.community_notice(own)

    def test_new_engine_zip_is_checked_and_extracted(self):
        root = self.folder()
        archive, manifest = self.engine_artifact(root)
        info = release.next_engine_info(archive, manifest, "0.50.0")
        self.assertEqual(info["version"], "0.50.0")
        base = next(g["base"] for g in release.next_series() if g["repo"] == "hardware/generic/goldfish")
        self.assertEqual(info["base_commit"], base)
        self.assertEqual(info["series"], [{**g, "head": "c" * 40} for g in release.next_series()])
        sources = release.engine_next_sources_text(info)
        self.assertIn("基线提交 " + base, sources)
        self.assertIn(info["series"][0]["dir"], sources)
        emulator = root / "release/sdk/emulator"
        release.place_next_engine(archive, manifest, "0.50.0", emulator)
        target = emulator / "engine-next"
        self.assertEqual((target / "emulator.exe").read_bytes(), b"next-emulator")
        self.assertEqual((target / "bin/qemu-system-x86_64.exe").read_bytes(), b"next-qemu")
        self.assertTrue((target / release.ENGINE_MARKER).is_file())

    def test_new_engine_programs_and_linked_libraries_need_license_notices(self):
        root = self.folder()
        programs = {"emulator.exe": b"e", "bin/qemu-system-x86_64.exe": b"q"}
        archive, manifest = self.engine_artifact(root, files={**programs, "lib64/new.dll": b"n"})
        with self.assertRaisesRegex(ValueError, "without a registered license notice: lib64/new.dll"):
            release.next_engine_info(archive, manifest, "0.50.0")
        archive, manifest = self.engine_artifact(root, files={**programs, "notice.md": b"# Notices\n"})
        with self.assertRaisesRegex(ValueError, "links zlib, but its notice.md no longer has the section"):
            release.next_engine_info(archive, manifest, "0.50.0")
        archive, manifest = self.engine_artifact(root, files={**programs, "bin/netsimd.exe": b"another build"})
        with self.assertRaisesRegex(ValueError, "other builds of bin/netsimd.exe"):
            release.next_engine_info(archive, manifest, "0.50.0")
        archive, manifest = self.engine_artifact(root, files=programs)
        release.next_engine_info(archive, manifest, "0.50.0")
        data = release.load(manifest)
        for linked, message in (({**data["linkedLibraries"], "emulator.exe": ["grpc", "newlib"]}, "newlib in emulator.exe"),
                                ({"emulator.exe": ["zlib"]}, "does not have bin/qemu-system-x86_64.exe"), (None, "rebuild the engine")):
            release.save(manifest, {**data, "linkedLibraries": linked})
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                release.next_engine_info(archive, manifest, "0.50.0")
        del data["linkedLibraries"]
        release.save(manifest, data)
        with self.assertRaisesRegex(ValueError, "rebuild the engine"):
            release.next_engine_info(archive, manifest, "0.50.0")
        release.save(manifest, {**data, "linkedlibraries": {}})
        with self.assertRaisesRegex(ValueError, "noncanonical field 'linkedlibraries'"):
            release.next_engine_info(archive, manifest, "0.50.0")

    def test_netsim_source_belongs_to_the_shipped_programs(self):
        lock, registry = next_sources.load_lock(), engine_notices.load_registry()
        netsim = lock["components"]["netsim"]
        asset = lock["assets"][netsim["source_archive"]]
        self.assertEqual(netsim["prebuilt_sha256"], {f: registry["prebuilt"][f] for f in ("bin/netsim.exe", "bin/netsimd.exe")})
        self.assertEqual((asset["transport"], asset["url"], asset["git_commit"]), ("git-archive", netsim["aosp_repo"], netsim["aosp_commit"]))
        note = next(e["note"] for e in registry["libraries"] if e["repo"] == "netsim")
        self.assertIn(f"`{netsim['source_archive']}`", note)
        info = {"artifact": {"sha256": "1" * 64}, "base_commit": "2" * 40}
        self.assertIn(f"{asset['url']} (git archive of commit {netsim['aosp_commit']})\n", next_sources.describe(lock, info))

        engine = self.folder() / "engine.zip"
        programs = {"bin/netsim.exe": b"client", "bin/netsimd.exe": b"daemon"}
        fixture = {"components": {"netsim": {"prebuilt_sha256": {n: hashlib.sha256(d).hexdigest() for n, d in programs.items()}}}}
        for files, good in ((programs, True), ({**programs, "bin/netsimd.exe": b"other"}, False), ({"bin/netsimd.exe": b"daemon"}, False)):
            with zipfile.ZipFile(engine, "w") as z:
                for name, data in files.items():
                    z.writestr("emulator/" + name, data)
            with self.subTest(files=files), contextlib.nullcontext() if good else self.assertRaisesRegex(ValueError, "whose source is registered"):
                next_sources.check_prebuilt_programs_zip(engine, fixture)

    def test_released_engine_is_packaged_again_without_a_license_check(self):
        root = self.folder()
        archive, manifest = self.engine_artifact(root)
        data = release.load(manifest)
        del data["linkedLibraries"]
        release.save(manifest, data)
        (root / "patches").mkdir()

        def package_again(digest):
            row = (f"| 0.50.0 | 0.50.0 | {digest} | engine/goldfish/17124834 | " + self.qemu_base() + " | "
                   + self.gfxstream_base() + " |")
            (root / "patches/BASE.md").write_bytes(self.next_engine_base(root, row).read_bytes())
            with mock.patch.object(release, "REPO", root):
                return release.next_engine_info(archive, manifest, "0.50.0")["version"]
        self.assertEqual(package_again(release.sha(archive)), "0.50.0")
        with self.assertRaisesRegex(ValueError, "rebuild the engine with the current build-next.ps1"):
            package_again("0" * 64)

    def test_new_engine_zip_hash_must_match_the_manifest(self):
        root = self.folder()
        archive, manifest = self.engine_artifact(root)
        data = release.load(manifest)
        data["artifact"]["size"] += 1
        release.save(manifest, data)
        with self.assertRaisesRegex(ValueError, "bytes, the build manifest says"):
            release.next_engine_info(archive, manifest, "0.50.0")
        data["artifact"]["size"] -= 1
        data["artifact"]["sha256"] = "0" * 64
        release.save(manifest, data)
        with self.assertRaisesRegex(ValueError, "SHA-256 .* differs"):
            release.next_engine_info(archive, manifest, "0.50.0")

    def test_new_engine_rejects_android_exe_at_any_level(self):
        root = self.folder()
        archive, manifest = self.engine_artifact(root, files={"emulator.exe": b"e", "bin/qemu-system-x86_64.exe": b"q",
                                                              "bin/android.exe": b"hub"})
        with self.assertRaisesRegex(ValueError, "android.exe"):
            release.next_engine_info(archive, manifest, "0.50.0")

    def test_new_engine_marker_must_name_its_files_with_their_hashes(self):
        root = self.folder()
        files = {"emulator.exe": b"e", "bin/qemu-system-x86_64.exe": b"q"}
        good = {n: hashlib.sha256(d).hexdigest() for n, d in files.items()}
        for marker, pattern in [({"version": "0.50.0", "base_commit": "b" * 40, "sha256": {"emulator.exe": good["emulator.exe"]}},
                                 "bin/qemu-system-x86_64.exe"),
                                ({"version": "0.50.0", "base_commit": "b" * 40,
                                  "sha256": {**good, "bin/qemu-system-x86_64.exe": "0" * 64}}, "differs from the marker"),
                                ({"version": "0.50.0", "base_commit": "b" * 40,
                                  "sha256": {**good, "emulator.exe": "A" * 64}}, "lowercase SHA-256")]:
            archive, manifest = self.engine_artifact(root, files=files, marker=marker)
            with self.assertRaisesRegex(ValueError, pattern):
                release.next_engine_info(archive, manifest, "0.50.0")
        # no marker at all is a half set
        archive, manifest = self.engine_artifact(root, files=files, with_marker=False)
        with self.assertRaisesRegex(ValueError, "no modavd-engine.json marker"):
            release.next_engine_info(archive, manifest, "0.50.0")

    def test_new_engine_marker_version_must_be_this_release(self):
        root = self.folder()
        # newer than the package: an engine cannot be built for a later release than the one shipping it
        archive, manifest = self.engine_artifact(root, version="0.51.0")
        with self.assertRaisesRegex(ValueError, "newer than this package's 0.50.0"):
            release.next_engine_info(archive, manifest, "0.50.0")
        data = release.load(manifest)
        data["artifact"]["marker"]["version"] = "0.50.0"
        release.save(manifest, data)
        with self.assertRaisesRegex(ValueError, "artifact.marker.version"):
            release.next_engine_info(archive, manifest, "0.51.0")
        # older without a BASE.md to check it against: refused, not silently accepted
        archive, manifest = self.engine_artifact(root, version="0.49.0")
        with self.assertRaisesRegex(ValueError, "reusing it needs patches/BASE.md"):
            release.next_engine_info(archive, manifest, "0.50.0")

    def next_engine_base(self, root, *rows):
        """A BASE.md with the new engine's version table (one row per string)."""
        path = root / "BASE.md"
        path.write_text("## 新一代引擎\n\n"
                        "| 新引擎版本 | 编成品的版本 | 成品 SHA-256 | goldfish 补丁目录 | QEMU 提交 | gfxstream 提交 |\n"
                        "| --- | --- | --- | --- | --- | --- |\n" + "".join(r + "\n" for r in rows), encoding="utf-8")
        return path

    def test_new_engine_reuse_must_be_the_released_artifact(self):
        """A marker older than the package is a reused engine: only the artifact that earlier release shipped,
        as BASE.md records it (built version and ZIP SHA-256), may be reused."""
        root = self.folder()
        archive, manifest = self.engine_artifact(root, version="0.49.0")
        digest = release.sha(archive)

        def row(sha256, built="0.49.0"):
            return (f"| 0.49.0（`Pkg.BuildId=0.49.0`） | {built} | {sha256} | engine/goldfish/17124834 | "
                    + self.qemu_base() + " | " + self.gfxstream_base() + " |")

        info = release.next_engine_info(archive, manifest, "0.50.0", base_md=self.next_engine_base(root, row(digest)))
        self.assertEqual((info["version"], info["artifact"]["sha256"]), ("0.49.0", digest))
        # its licenses were checked when it was released: a manifest without linkedLibraries is fine here
        data = release.load(manifest)
        del data["linkedLibraries"]
        release.save(manifest, data)
        release.next_engine_info(archive, manifest, "0.50.0", base_md=self.next_engine_base(root, row(digest)))
        # the table has no row for that build
        with self.assertRaisesRegex(ValueError, "no row for an engine built as 0.49.0"):
            release.next_engine_info(archive, manifest, "0.50.0",
                                     base_md=self.next_engine_base(root, row(digest, built="0.48.0")))
        # a row for it, but the artifact hash is another
        with self.assertRaisesRegex(ValueError, "not the one patches/BASE.md records"):
            release.next_engine_info(archive, manifest, "0.50.0", base_md=self.next_engine_base(root, row("0" * 64)))
        # A conflicting duplicate must not make an otherwise wrong hash acceptable.
        with self.assertRaisesRegex(ValueError, "more than one new engine row"):
            release.next_engine_info(archive, manifest, "0.50.0",
                                     base_md=self.next_engine_base(root, row("0" * 64), row(digest)))
        # the patch series changed: the old engine cannot be reused
        groups = [{**g, "replayed": True, "head": "c" * 40} for g in release.next_series()]
        groups[0]["patches"] = int(groups[0]["patches"]) + 1
        archive, manifest = self.engine_artifact(root, version="0.49.0", groups=groups)
        with self.assertRaisesRegex(ValueError, "补丁系列变了，要重编"):
            release.next_engine_info(archive, manifest, "0.50.0",
                                     base_md=self.next_engine_base(root, row(release.sha(archive))))

    def test_new_engine_versions_compare_as_numbers(self):
        """0.51.10 is newer than 0.51.9: the reuse decision is by version number, not by string."""
        root = self.folder()
        archive, manifest = self.engine_artifact(root, version="0.51.9")
        digest = release.sha(archive)
        base = self.next_engine_base(root, f"| 0.51.9（`Pkg.BuildId=0.51.9`） | 0.51.9 | {digest} | engine/goldfish/17124834 | "
                                          + self.qemu_base() + " | " + self.gfxstream_base() + " |")
        self.assertEqual(release.next_engine_info(archive, manifest, "0.51.10", base_md=base)["version"], "0.51.9")
        archive, manifest = self.engine_artifact(root, version="0.51.10")
        with self.assertRaisesRegex(ValueError, "newer than this package's 0.51.9"):
            release.next_engine_info(archive, manifest, "0.51.9")

    def test_new_engine_rejects_the_stock_only_control_build(self):
        """-StockOnly builds the unpatched upstream engine with a correct ZIP and marker: it must not ship."""
        root = self.folder()
        archive, manifest = self.engine_artifact(root, stock_only=True)
        with self.assertRaisesRegex(ValueError, "stock-only control build"):
            release.next_engine_info(archive, manifest, "0.50.0")
        data = release.load(manifest)
        data["stockOnly"] = "false"
        release.save(manifest, data)
        with self.assertRaisesRegex(ValueError, "stockOnly must be true or false"):
            release.next_engine_info(archive, manifest, "0.50.0")

    def test_new_engine_rejects_a_group_that_was_not_replayed(self):
        root = self.folder()
        planned = release.next_series()
        for groups in ([{**g, "replayed": False} for g in planned], planned):
            archive, manifest = self.engine_artifact(root, groups=groups)
            with self.assertRaisesRegex(ValueError, "was not replayed"):
                release.next_engine_info(archive, manifest, "0.50.0")

    def test_engine_published_under_the_old_folder_name(self):
        """Up to 0.59.1 patches/engine/ was patches/next/: an engine of that time is found in its tag, its source offer names the
        folder it was published in, and moving the folder is not what introduced a patch."""
        root = self.folder()
        patch = lambda name: (f"From {'0' * 40} Mon Sep 17 00:00:00 2001\nFrom: Fixture <fixture@example.invalid>\nSubject: [PATCH] {name}\n\n"
                              f"---\ndiff --git a/{name} b/{name}\nnew file mode 100644\n--- /dev/null\n+++ b/{name}\n@@ -0,0 +1 @@\n+{name}\n").encode()
        gold = {"dir": "next/goldfish/42", "repo": "hardware/generic/goldfish", "base": "a" * 40, "head": "b" * 40, "count": 1, "tree": "c" * 40}
        qemu = {"dir": "next/qemu/42", "repo": "third_party/qemu", "base": "1" * 40, "head": "2" * 40, "count": 1, "tree": "3" * 40}
        record_path = root / "patches/series.json"
        self.commit_files(root, {"patches/next/goldfish/42/0001.patch": patch("gold"), "patches/next/qemu/42/0001.patch": patch("qemu"),
                                 "patches/series.json": json.dumps([gold, qemu]).encode()})
        groups = [dict(g, replayed=True, head="8" * 40) for g in release.next_series(record_path)]
        self.assertEqual([g["dir"] for g in groups], [gold["dir"], qemu["dir"]])
        archive, manifest = self.engine_artifact(root, groups=groups, upstream=[
            {"name": "qemu", "path": qemu["repo"], "commit": qemu["base"]},
            {"name": "gfxstream", "path": "hardware/google/gfxstream", "commit": "4" * 40}])
        base = self.next_engine_base(root)
        lines = base.read_text("utf-8").splitlines()
        release.merge_next_engine_version(lines, release.next_engine_info(archive, manifest, "0.50.0", record_path, base, repository=root), "0.50.0")
        row = next(line for line in lines if line.startswith("| 0.50.0 "))
        self.assertIn("| next/goldfish/42 |", row)
        self.commit_files(root, {"patches/BASE.md": "\n".join(lines).encode()}, "v0.50.0")
        self.commit_files(root, {"patches/next/qemu/42/0002.patch": patch("later"), "changelog.d/later.fix.md": "以后\nLater\n".encode()},
                          message="Later (#7)")

        # The folder is renamed; the later patch waits for the next engine build.
        now = [dict(gold, dir="engine/goldfish/42"), dict(qemu, dir="engine/qemu/42", count=2, tree="9" * 40)]
        release.git(root, "mv", "patches/next", "patches/engine")
        self.commit_files(root, {"patches/series.json": json.dumps(now).encode(),
                                 "patches/BASE.md": "\n".join(lines).replace("next/goldfish", "engine/goldfish").encode()}, message="Folders (#8)")
        base = root / "patches/BASE.md"
        reused = release.next_engine_info(archive, manifest, "0.50.1", record_path, base, repository=root)
        self.assertEqual(reused["reuse"]["tag"], "v0.50.0")
        self.assertEqual([g["dir"] for g in reused["series"]], [gold["dir"], qemu["dir"]])
        self.assertIn("reused-next-patches.zip 内的 patches/next/qemu/42/", release.engine_next_sources_text(reused, "0.50.1"))
        out = root / "out"
        (out / "source").mkdir(parents=True)
        release.save(out / "snapshot.json", {"engine_next": reused})
        release.archive_reused_engine_sources(out, out / "source", root)
        with zipfile.ZipFile(out / "source/reused-next-patches.zip") as z:
            self.assertEqual(sorted(z.namelist()), ["patches/next/goldfish/42/0001.patch", "patches/next/qemu/42/0001.patch", "patches/series.json"])
        with mock.patch("builtins.print") as printed:
            release.next_reuse_plan(SimpleNamespace(repository=root, version="0.50.1", next_engine=archive,
                                                    next_engine_manifest=manifest, require_rebuilt_engine=False, hold=[]))
        self.assertEqual(json.loads(printed.call_args.args[0])["omitted"],
                         [{"path": "patches/engine/qemu/42/0002.patch", "pr": 7, "issues": [], "fragments": ["later.fix.md"]}])

        # The same groups under the new name: still the engine of 0.50.0, whose source tags the offer names, and nothing is left out.
        release.save(record_path, [now[0], dict(qemu, dir="engine/qemu/42")])
        release.git(root, "rm", "-q", "patches/engine/qemu/42/0002.patch")
        self.commit_files(root, {}, message="Without the later patch (#9)")
        unmoved = release.next_engine_info(archive, manifest, "0.50.1", record_path, base, repository=root)
        self.assertEqual(unmoved["reuse"]["tag"], "v0.50.0")
        with mock.patch("builtins.print") as printed:
            release.next_reuse_plan(SimpleNamespace(repository=root, version="0.50.1", next_engine=archive,
                                                    next_engine_manifest=manifest, require_rebuilt_engine=False, hold=[]))
        self.assertEqual(json.loads(printed.call_args.args[0])["omitted"], [])

        # Without a repository to look into, the row and the offer name the folder of this checkout.
        same = release.next_engine_info(archive, manifest, "0.50.1", record_path, base)
        self.assertNotIn("reuse", same)
        self.assertEqual([g["dir"] for g in same["series"]], ["engine/goldfish/42", "engine/qemu/42"])
        self.assertIn("patches/engine/goldfish/42/", release.engine_next_sources_text(same, "0.50.1"))
        lines = base.read_text("utf-8").splitlines()
        release.merge_next_engine_version(lines, same, "0.50.1")
        self.assertEqual("\n".join(lines), base.read_text("utf-8"))

    def test_new_engine_series_must_be_the_planned_next_series(self):
        """A correct ZIP hash is not enough: the groups recorded by the build must be patches/series.json's engine/ ones."""
        root = self.folder()
        planned = release.next_series()
        for field, value in [("dir", "engine/other"), ("repo", "external/qemu"), ("base", "0" * 40),
                             ("patches", int(planned[0]["patches"]) + 1), ("tree", "0" * 40)]:
            groups = [{**g, "replayed": True} for g in planned]
            groups[0][field] = value
            archive, manifest = self.engine_artifact(root, groups=groups)
            with self.assertRaisesRegex(ValueError, "does not match this repository's", msg=field):
                release.next_engine_info(archive, manifest, "0.50.0")
        # a group nobody planned, and a planned group left out
        for groups in (planned + [{**planned[0], "dir": "engine/unplanned"}], planned[1:]):
            archive, manifest = self.engine_artifact(root, groups=[{**g, "replayed": True} for g in groups])
            with self.assertRaisesRegex(ValueError, "does not match this repository's"):
                release.next_engine_info(archive, manifest, "0.50.0")

    def test_next_qemu_build_and_legacy_provenance(self):
        """Two separate checkouts, two build heads; the old goldfish-only series still works on its own."""
        root = self.folder()
        (root / "patches").mkdir()
        path = root / "patches/series.json"
        goldfish = {"dir": "engine/goldfish/42", "repo": "hardware/generic/goldfish", "base": "a" * 40,
                    "head": "b" * 40, "count": 2, "tree": "c" * 40}
        qemu = {"dir": "engine/qemu/42", "repo": "third_party/qemu", "base": "1" * 40,
                "head": "2" * 40, "count": 1, "tree": "3" * 40}
        upstream = [{"name": "qemu", "path": qemu["repo"], "commit": qemu["base"]},
                    {"name": "gfxstream", "path": "hardware/google/gfxstream", "commit": "4" * 40}]
        release.save(path, [goldfish, qemu])
        # Manifest order may differ, as may the head IDs (build and release each run git am).
        groups = [{**g, "replayed": True, "head": head} for g, head in zip(reversed(release.next_series(path)),
                                                                          ["d" * 40, "e" * 40])]
        archive, manifest = self.engine_artifact(root, groups=groups, upstream=upstream)
        args = SimpleNamespace(next_engine_manifest=manifest, next_engine=archive, version="0.50.0", repository=root)
        base = self.next_engine_base(root)
        self.next_engine_base(root / "patches")
        release.next_engine_series(args)
        info = release.next_engine_info(archive, manifest, "0.50.0", path, base)
        self.assertEqual(info["upstream"], upstream)
        self.assertEqual(info["series"], [{k: v for k, v in g.items() if k != "replayed"} for g in groups])
        lines = base.read_text(encoding="utf-8").splitlines()
        release.merge_next_engine_version(lines, info, "0.50.0")
        recorded = "\n".join(lines)
        self.assertEqual(release.next_engine_row(recorded, "0.50.0")[3:],
                         [goldfish["dir"], qemu["base"], upstream[1]["commit"]])
        base.write_text(recorded, encoding="utf-8")
        self.assertEqual(release.next_engine_info(archive, manifest, "0.50.1", path, base), info)
        base.write_text(recorded.replace(qemu["base"], groups[0]["head"]), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "new engine row"):
            release.next_engine_info(archive, manifest, "0.50.1", path, base)
        text = release.engine_next_sources_text(info, "0.50.1")
        for part in ["patches/engine/qemu/42/", qemu["base"], groups[0]["head"], qemu["tree"], "next-v0.50.1"]:
            self.assertIn(part, text)
        self.assertNotIn("QEMU 11：没有", text)

        good = release.load(manifest)
        for change, error in [
                ({"upstream": [{**upstream[0], "commit": groups[0]["head"]}, upstream[1]]}, "upstream qemu"),
                ({"upstream": [{**upstream[0], "path": "external/qemu"}, upstream[1]]}, "upstream qemu"),
                ({"groups": [{**groups[0], "repo": "external/qemu"}, groups[1]]}, "does not match"),
                ({"groups": [{**groups[0], "head": qemu["base"]}, groups[1]]}, "replay head"),
                ({"groups": [{**groups[0], "head": "short"}, groups[1]]}, "replay head"),
                ({"groups": [{k: v for k, v in groups[0].items() if k != "head"}, groups[1]]}, "replay head"),
                ({"groups": [groups[0], groups[0]]}, "does not match")]:
            release.save(manifest, {**good, **change})
            with self.assertRaisesRegex(ValueError, error):
                release.next_engine_series(args)
            with self.assertRaisesRegex(ValueError, error):
                release.next_engine_info(archive, manifest, "0.50.0", path, self.next_engine_base(root))

        release.save(path, [goldfish])
        for with_head in (False, True):
            legacy = dict(groups[1])
            if not with_head:
                del legacy["head"]
            archive, manifest = self.engine_artifact(root, groups=[legacy], upstream=upstream)
            info = release.next_engine_info(archive, manifest, "0.50.0", path, base)
            self.assertEqual("head" in info["series"][0], with_head)
            self.assertEqual(release.next_qemu_base(info), qemu["base"])
            text = release.engine_next_sources_text(info)
            self.assertIn("QEMU 11：没有 ModAVD 补丁", text)
            self.assertNotIn("engine/qemu/", text)
            # Never silently reuse an unpatched legacy build after adding the QEMU series.
            release.save(path, [goldfish, qemu])
            with self.assertRaisesRegex(ValueError, "does not match"):
                release.next_engine_series(args)
            release.save(path, [goldfish])

    def test_next_gfxstream_optional_provenance(self):
        root = self.folder()
        (root / "patches").mkdir()
        path = root / "patches/series.json"
        goldfish = {"dir": "engine/goldfish/42", "repo": "hardware/generic/goldfish",
                    "base": "a" * 40, "count": 1, "tree": "b" * 40}
        gfx = {"dir": "engine/gfxstream/42", "repo": "hardware/google/gfxstream",
               "base": "c" * 40, "count": 1, "tree": "d" * 40}
        upstream = [{"name": "qemu", "path": "third_party/qemu", "commit": "1" * 40},
                    {"name": "gfxstream", "path": gfx["repo"], "commit": gfx["base"]}]
        release.save(path, [goldfish, gfx])
        groups = [{**g, "replayed": True, "head": "e" * 40} for g in release.next_series(path)]
        archive, manifest = self.engine_artifact(root, groups=groups, upstream=upstream)
        args = SimpleNamespace(next_engine_manifest=manifest, next_engine=archive, version="0.50.0", repository=root)
        # next_engine_series reads patches/BASE.md next to series.json
        base = self.next_engine_base(root / "patches")
        release.next_engine_series(args)
        info = release.next_engine_info(archive, manifest, "0.50.0", path, base)
        self.assertEqual(release.next_engine_columns(info)[-1], gfx["base"])
        # A reused engine names the old tags, not the advancing branch, for the gfxstream source too
        qemu_row = {"dir": "engine/qemu/42", "repo": "third_party/qemu", "base": "1" * 40, "patches": 1, "tree": "9" * 40}
        reused = release.engine_next_sources_text({**info, "series": [*info["series"], qemu_row],
                                                   "reuse": {"tag": "v0.50.0", "commit": "f" * 40}}, "0.50.1")
        self.assertIn("reused-next-patches.zip 内的 patches/engine/gfxstream/42/", reused)
        self.assertNotIn("ModAVDGfxstream 的 next/release", reused)
        note = release.engine_next_sources_text(info, "0.50.1")
        for part in ("patches/engine/gfxstream/42/", "github.com/ModAVD/ModAVDGfxstream",
                     "next/release/0.50", "next-v0.50.1", groups[-1]["head"]):
            self.assertIn(part, note)
        self.assertNotIn("gfxstream 没有 ModAVD 补丁", note)
        good = release.load(manifest)
        for changes, reason in [
            ({"groups": groups[:-1]}, "does not match"),
            ({"groups": [groups[0], {**groups[-1], "head": gfx["base"]}]}, "valid replay head"),
            ({"upstream": [upstream[0], {**upstream[1], "commit": groups[-1]["head"]}]}, "upstream gfxstream"),
        ]:
            release.save(manifest, {**good, **changes})
            with self.assertRaisesRegex(ValueError, reason):
                release.next_engine_series(args)
            with self.assertRaisesRegex(ValueError, reason):
                release.next_engine_info(archive, manifest, "0.50.0", path, base)
        release.save(path, [goldfish])
        legacy = {**good, "groups": [{**groups[0]}]}
        del legacy["groups"][0]["head"]
        release.save(manifest, legacy)
        release.next_engine_series(args)
        old = release.next_engine_info(archive, manifest, "0.50.0", path, base)
        self.assertIn("gfxstream 没有 ModAVD 补丁", release.engine_next_sources_text(old))

    def test_next_libslirp_optional_provenance(self):
        root = self.folder()
        (root / "patches").mkdir()
        path = root / "patches/series.json"
        goldfish = {"dir": "engine/goldfish/42", "repo": "hardware/generic/goldfish",
                    "base": "a" * 40, "count": 1, "tree": "b" * 40}
        slirp = {"dir": "engine/libslirp/42", "repo": "third_party/libslirp",
                 "base": "c" * 40, "count": 2, "tree": "d" * 40}
        two = [{"name": "qemu", "path": "third_party/qemu", "commit": "1" * 40},
               {"name": "gfxstream", "path": "hardware/google/gfxstream", "commit": "2" * 40}]
        upstream = [*two, {"name": "libslirp", "path": slirp["repo"], "commit": slirp["base"]}]
        release.save(path, [goldfish, slirp])
        groups = [{**g, "replayed": True, "head": "e" * 40} for g in release.next_series(path)]
        archive, manifest = self.engine_artifact(root, groups=groups, upstream=upstream)
        base = self.next_engine_base(root / "patches")
        info = release.next_engine_info(archive, manifest, "0.50.0", path, base)
        self.assertEqual(info["upstream"], upstream)
        # the version table keeps its columns: libslirp is in the directory table only
        self.assertEqual(release.next_engine_columns(info)[2:], [goldfish["dir"], "1" * 40, "2" * 40])
        text = release.engine_next_sources_text(info, "0.50.1")
        for part in ("libslirp：上游项目 trusty/external/qemu-libslirp，提交 " + slirp["base"],
                     "libslirp 补丁在 patches/engine/libslirp/42/，完整源码在 https://github.com/ModAVD/ModAVDLibslirp 的 "
                     "next/release/0.50 分支，标签 next-v0.50.1。", "BSD-3-Clause", "COPYRIGHT", slirp["tree"], groups[-1]["head"]):
            self.assertIn(part, text)
        # a reused engine names the old tag and the carried mailboxes
        qemu_row = {"dir": "engine/qemu/42", "repo": "third_party/qemu", "base": "1" * 40, "patches": 1, "tree": "9" * 40}
        reused = release.engine_next_sources_text({**info, "series": [*info["series"], qemu_row],
                                                   "reuse": {"tag": "v0.50.0", "commit": "f" * 40}}, "0.50.1")
        self.assertIn("libslirp 沿用的 ModAVD 补丁在 reused-next-patches.zip 内的 patches/engine/libslirp/42/，"
                      "完整源码在 https://github.com/ModAVD/ModAVDLibslirp 的 标签 next-v0.50.0。", reused)

        good = release.load(manifest)
        args = SimpleNamespace(next_engine_manifest=manifest, next_engine=archive, version="0.50.0", repository=root)
        release.next_engine_series(args)
        for changes, reason in [
            ({"groups": groups[:-1]}, "does not match"),
            ({"groups": [groups[0], {**groups[-1], "head": slirp["base"]}]}, "valid replay head"),
            ({"upstream": two}, "no upstream libslirp"),
            ({"upstream": [*two, {**upstream[-1], "commit": groups[-1]["head"]}]}, "upstream libslirp"),
            ({"upstream": [*two, {**upstream[-1], "path": "external/libslirp"}]}, "upstream libslirp"),
        ]:
            release.save(manifest, {**good, **changes})
            with self.assertRaisesRegex(ValueError, reason):
                release.next_engine_series(args)
        # without the group nothing in the metadata or SOURCES.txt names libslirp
        release.save(path, [goldfish])
        release.save(manifest, {**good, "groups": groups[:1], "upstream": two})
        info = release.next_engine_info(archive, manifest, "0.50.0", path, base)
        self.assertNotIn("libslirp", json.dumps(info) + release.engine_next_sources_text(info))

    def test_next_series_rejects_unknown_or_ambiguous_destinations(self):
        path = self.folder() / "series.json"
        valid = {"dir": "engine/goldfish/1", "repo": "hardware/generic/goldfish", "base": "a" * 40,
                 "count": 1, "tree": "b" * 40}
        for change, error in [({"dir": "engine/other/1", "repo": "third_party/other"}, "unknown engine/"),
                              ({"dir": "engine/qemu/1"}, "needs repo third_party/qemu"),
                              ({"dir": "engine/libslirp/1", "repo": "external/libslirp"}, "needs repo third_party/libslirp"),
                              ({"dir": "engine/goldfish/2"}, "multiple engine/")]:
            release.save(path, [valid, {**valid, **change}])
            with self.assertRaisesRegex(ValueError, error):
                release.next_series(path)

    def test_next_engine_series_check_alone(self):
        """The release chain's reuse check checks the exact artifact and the registered groups."""
        root = self.folder()
        (root / "patches").mkdir()
        row = {"dir": "engine/goldfish/1", "repo": "hardware/generic/goldfish", "base": "a" * 40, "count": 5, "tree": "b" * 40}
        release.save(root / "patches/series.json", [{"dir": "qemu/0.50.0", "repo": "external/qemu", "base": "a" * 40,
                                                    "count": 9, "tree": "a" * 40}, row])
        group = {k: row[k] for k in ("dir", "repo", "base", "tree")}
        archive, manifest = self.engine_artifact(root, groups=[{**group, "patches": 5, "replayed": True}])
        self.next_engine_base(root / "patches")
        good = release.load(manifest)
        args = SimpleNamespace(next_engine_manifest=manifest, next_engine=archive, version="0.50.0", repository=root)
        for groups, ok in [([{**group, "patches": 5, "replayed": True}], True),
                           ([{**group, "patches": 6, "replayed": True}], False),
                           ([{**group, "patches": 5, "tree": "c" * 40, "replayed": True}], False),
                           ([{**group, "patches": 5, "replayed": False}], False),
                           ([], False)]:
            release.save(manifest, {**good, "groups": groups})
            if ok:
                release.next_engine_series(args)
            else:
                with self.assertRaises(ValueError, msg=groups):
                    release.next_engine_series(args)
        # schema 1 has no group heads and no upstream commits: never read it
        manifest.write_text(json.dumps({"schema": 1, "groups": [{**group, "patches": 5, "replayed": True}]}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "schema 1 is not 2"):
            release.next_engine_series(args)
        manifest.write_text("[]", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "not a JSON object"):
            release.next_engine_series(args)

    def test_new_engine_manifest_must_be_schema_2(self):
        """Only what the current build-next.ps1 writes (schema 2) is read: schema 1 has no group heads and no
        upstream commits, so it cannot say what the engine was built from."""
        root = self.folder()
        archive, manifest = self.engine_artifact(root)
        good = release.load(manifest)
        for schema in (1, None, "2", 3):
            data = dict(good)
            if schema is None:
                data.pop("schema", None)
            else:
                data["schema"] = schema
            release.save(manifest, data)
            with self.assertRaisesRegex(ValueError, "schema .* is not 2", msg=schema):
                release.next_engine_info(archive, manifest, "0.50.0")
        release.save(manifest, {**good, "schema": 1})
        with self.assertRaisesRegex(ValueError, "build-next.ps1"):
            release.next_engine_info(archive, manifest, "0.50.0")

    def test_new_engine_manifest_needs_qemu_and_gfxstream_upstream(self):
        root = self.folder()
        archive, manifest = self.engine_artifact(root)
        good = release.load(manifest)
        qemu = {"name": "qemu", "path": "third_party/qemu", "commit": self.qemu_base()}
        gfx = {"name": "gfxstream", "path": "hardware/google/gfxstream", "commit": self.gfxstream_base()}
        for upstream, pattern in [
            (None, "upstream must be a list"),
            ("qemu", "upstream must be a list"),
            ([], "upstream is missing qemu, gfxstream"),
            ([qemu], "upstream is missing gfxstream"),
            ([gfx], "upstream is missing qemu"),
            ([qemu, qemu, gfx], "names qemu twice"),
        ]:
            release.save(manifest, {**good, "upstream": upstream})
            with self.assertRaisesRegex(ValueError, pattern, msg=upstream):
                release.next_engine_info(archive, manifest, "0.50.0")
        for entry, pattern in [
            ("qemu", "every upstream entry must be an object"),
            ({"name": "", "path": "external/qemu", "commit": "1" * 40}, "needs a name"),
            ({"name": "qemu", "path": "", "commit": "1" * 40}, "has no path"),
            ({"name": "qemu", "path": "../qemu", "commit": "1" * 40}, "unsafe path"),
            ({"name": "qemu", "path": "external/qemu", "commit": "A" * 40}, "40 lowercase hex"),
            ({"name": "qemu", "path": "external/qemu", "commit": "1" * 39}, "40 lowercase hex"),
            ({"name": "qemu", "path": "external/qemu"}, "40 lowercase hex"),
        ]:
            release.save(manifest, {**good, "upstream": [entry, gfx]})
            with self.assertRaisesRegex(ValueError, pattern, msg=entry):
                release.next_engine_info(archive, manifest, "0.50.0")
        # another upstream project besides the two is kept as given
        other = {"name": "mesa", "path": "external/mesa", "commit": "3" * 40}
        upstream = [qemu, gfx, *self.libslirp_upstream(), other]
        release.save(manifest, {**good, "upstream": upstream})
        info = release.next_engine_info(archive, manifest, "0.50.0")
        self.assertEqual(info["upstream"], upstream)

    def test_package_manifest_carries_the_new_engine_upstream(self):
        """modavd-manifest.json's engine_next keeps the build manifest's upstream entries (name, path, commit):
        the release script checks QEMU 11's commit against it."""
        root = self.folder()
        archive, manifest = self.engine_artifact(root)
        info = release.next_engine_info(archive, manifest, "0.50.0")
        tree = root / "tree"
        tree.mkdir()
        (tree / "emulator.exe").write_bytes(b"e")
        data = {"version": "0.50.0", "build": "0.50.0", "upstream": "37.2.10", "min_automas": "5.9.0-beta.1",
                "engine_next": info}
        release.write_manifest(tree, data)
        written = release.load(tree / release.MANIFEST)["engine_next"]
        self.assertEqual(written["upstream"], info["upstream"])
        self.assertEqual(written["series"], info["series"])
        self.assertTrue(all(g["head"] == "c" * 40 for g in written["series"]))
        self.assertEqual([e["name"] for e in written["upstream"]],
                         ["qemu", "gfxstream"] + [e["name"] for e in self.libslirp_upstream()])
        (tree / release.MANIFEST).unlink()
        release.write_manifest(tree, {k: v for k, v in data.items() if k != "engine_next"})
        self.assertNotIn("engine_next", release.load(tree / release.MANIFEST))

    def test_new_engine_sources_text_names_provenance(self):
        root = self.folder()
        archive, manifest = self.engine_artifact(root)
        info = release.next_engine_info(archive, manifest, "0.50.0")
        text = release.engine_next_sources_text(info, version="0.50.0")
        for part in ["版本 0.50.0", "基线提交 " + info["base_commit"],
                     "QEMU：上游项目 platform/external/qemu，提交 " + self.qemu_base(),
                     "gfxstream：上游项目 platform/hardware/google/gfxstream，提交 " + self.gfxstream_base(),
                     "https://github.com/ModAVD/ModAVDQemu 的 next/release/0.50 分支（标签 next-v0.50.0）",
                     "patches/engine/goldfish/17124834/",
                     "https://github.com/ModAVD/ModAVDGoldfish 的 release/0.50 分支"]:
            self.assertIn(part, text)
        # the goldfish branch is the one the release chain replays (release/<0.N>), never named by the whole version
        self.assertNotIn("release/0.50.0", text)
        self.assertNotIn("还没确定", text)
        self.assertNotIn("还没有随包提供", text)
        # a reuse release names this release's QEMU branch, not the engine's own build
        archive, manifest = self.engine_artifact(root, version="0.49.0")
        base = self.next_engine_base(root, f"| 0.49.0（`Pkg.BuildId=0.49.0`） | 0.49.0 | {release.sha(archive)} | "
                                          "engine/goldfish/17124834 | " + self.qemu_base() + " | " + self.gfxstream_base() + " |")
        info = release.next_engine_info(archive, manifest, "0.50.0", base_md=base)
        text = release.engine_next_sources_text(info, version="0.50.0")
        self.assertIn("版本 0.49.0", text)
        self.assertIn("next/release/0.50 分支（标签 next-v0.50.0）", text)
        # a patch release of the same minor version, and the next minor version, name their own branch
        text = release.engine_next_sources_text(info, version="0.52.3")
        self.assertIn("ModAVDGoldfish 的 release/0.52 分支", text)
        self.assertNotIn("release/0.52.3", text)

    def test_next_only_sources_use_real_major_release_branches(self):
        root = self.folder()
        archive, manifest = self.engine_artifact(root, version="1.0.0")
        info = release.next_engine_info(archive, manifest, "1.0.0")
        text = release.engine_next_sources_text(info, version="1.0.0")
        self.assertIn("ModAVDGoldfish 的 release/1.0 分支", text)
        self.assertIn("ModAVDQemu 的 next/release/1.0 分支（标签 next-v1.0.0）", text)
        self.assertNotIn("release/0.0", text)

    def test_visible_bundle_heading_with_historical_independent_and_reused_manager(self):
        for version, build, changed, note in (("0.55.0", "0.53.0", False, False),
                ("0.55.1", "0.53.0", True, True), ("0.56.1", "0.55.0", False, False)):
            with self.subTest(version=version):
                changes = {"说明": ["升级前先备份"]} if note else {"修复": ["修正显示"]}
                en = {"Notes": ["Back up before upgrading"]} if note else {"Fixed": ["Correct the display"]}
                entry = {"version": "v"+version, "build": build, "min_automas": None,
                         "changes": changes, "changes_en": en}
                entry["min_updater"] = "0.54.0"
                if changed:
                    changes["修复"] = ["修正管理器窗口"]
                    en["Fixed"] = ["Fix the manager window"]
                    entry["component_updates"] = {"manager": {"from": "v0.55.0", "to": "v1.0.0",
                            "items": {"修复": [0]}}}
                fields = release.text_fields(version, build, "37.2.10", None, log=[entry])
                text = release.render_notes({**fields, **release.SAMPLE_ASSETS})
                mirror, english = text.split(checks.SEPARATOR)
                self.assertEqual(mirror.splitlines()[1], f"ModAVD 模拟器 {version}")
                self.assertEqual(english.strip().splitlines()[0], f"ModAVD Emulator {version}")
                self.assertNotIn("AOSP emu-main-next", text)
                self.assertNotIn("旧引擎沿用", text)
                self.assertEqual("## 组件更新" in mirror, changed)
                self.assertEqual("## Component updates" in english, changed)
                self.assertEqual("升级前先备份" in "\n".join(mirror.splitlines()[1:]), note)
                # Same frozen input, byte-for-byte identical legacy updater header.
                legacy = checks.machine_line({"version": "v"+version, "build": build, "upstream":"37.2.10",
                    "min_automas": None, "min_updater": "0.54.0", "changes": {"v"+version: changes}})
                self.assertEqual(text.splitlines()[0], legacy)

    def test_base_md_records_the_new_engine_version(self):
        """The new engine has its own version table in its section: version -> goldfish patch directory, QEMU and
        gfxstream commits. The classic engine's version table and columns stay as they are."""
        root = self.folder()
        old = {"repo": "external/qemu", "upstream": "platform/external/qemu", "base": "a" * 40, "head": "b" * 40,
               "dir": "qemu/0.50.0", "count": 2, "tree": "c" * 40}
        s = {**old, "head": "d" * 40, "dir": "qemu/0.51.0", "count": 3, "tree": "e" * 40,
             "trees": [], "authors": [], "path": "patches/qemu/0.51.0"}
        engine = {"version": "0.51.0", "base_commit": "f" * 40,
                  "series": [{"repo": "hardware/generic/goldfish", "dir": "engine/goldfish/17124834",
                              "base": "f" * 40, "patches": 6, "tree": "0" * 40}],
                  "upstream": [{"name": "qemu", "path": "external/qemu", "commit": "1" * 40},
                               {"name": "gfxstream", "path": "hardware/google/gfxstream", "commit": "2" * 40}],
                  "artifact": {"name": "sdk.zip", "size": 1, "sha256": "3" * 64}}
        next_section = ("## 新一代引擎（`patches/engine/`）\n\n"
                        "新一代引擎的说明。还没有随哪个版本发布，所以上面的版本表里没有它。\n\n"
                        "三个项目都钉在同一个上游快照上。\n\n"
                        "| 项目 | AOSP 仓库 | 基准 | 补丁目录 |\n| --- | --- | --- | --- |\n"
                        "| goldfish（启动器） | `platform/hardware/generic/goldfish` | `" + "f" * 40 + "` | 见下表 |\n\n"
                        "- 第一版的说明。\n")
        base_md = ("# ModAVD 补丁\n\n"
                   "| 版本 | qemu |\n| --- | --- |\n"
                   "| 0.50.0（`Pkg.BuildId=0.50.0`） | qemu/0.50.0 |\n\n"
                   "| 目录 | AOSP 仓库 | 基准 | 补丁数 | 回放后的树 | 许可证 |\n| --- | --- | --- | --- | --- | --- |\n"
                   f"| `qemu/0.50.0` | `platform/external/qemu` | `{'a' * 40}` | 2 | `{'b' * 40}` | GPL-2.0 |\n\n"
                   "- `qemu/0.50.0` 的说明。\n\n" + next_section)
        number = release.build_number("0.51")
        with mock.patch.object(release, "leading_same", return_value=0):
            records, text, _ = release.merge_patch_records([s], [old], base_md, root, root, "0.51.0", number, engine=engine)
        row = ("| 0.51.0 | 0.51.0 | " + "3" * 64 + " | engine/goldfish/17124834 | "
               + "1" * 40 + " | " + "2" * 40 + " |")
        after = text[text.index("## 新一代引擎"):]
        self.assertIn("| 新引擎版本 | 编成品的版本 | 成品 SHA-256 | goldfish 补丁目录 | QEMU 提交 | gfxstream 提交 |", after)
        self.assertIn(row, after)
        self.assertNotIn("还没有随哪个版本发布", text)
        self.assertIn("| 0.51.0（`Pkg.BuildId=0.51.0`） | qemu/0.51.0 |", text)
        self.assertIn("三个项目都钉在同一个上游快照上。", after)
        self.assertIn("- 第一版的说明。", after)
        # A repack adds a classic alias but never edits the historical new engine row.
        legacy = row.replace("| 0.51.0 |", "| 0.51.0（`Pkg.BuildId=0.51.0`） |", 1)
        text = text.replace(row, legacy)
        with mock.patch.object(release, "leading_same", return_value=0):
            _, text2, _ = release.merge_patch_records([s], records, text, root, root, "0.51.1", number, engine=engine)
        self.assertEqual(text2[text2.index("## 新一代引擎"):], text[text.index("## 新一代引擎"):])
        self.assertIn("| 0.51.0（`Pkg.BuildId=0.51.0`；0.51.1 相同） | qemu/0.51.0 |", text2)
        # without the engine the new engine's section is not touched at all
        with mock.patch.object(release, "leading_same", return_value=0):
            _, text3, _ = release.merge_patch_records([s], records, text2, root, root, "0.51.2", number)
        self.assertEqual(text3[text3.index("## 新一代引擎"):], text2[text2.index("## 新一代引擎"):])
        # the same build with other upstream commits is refused, not silently rewritten
        other = {**engine, "upstream": [{**engine["upstream"][0], "commit": "9" * 40}, engine["upstream"][1]]}
        with self.assertRaisesRegex(ValueError, "new engine row"):
            release.merge_patch_records([s], records, text, root, root, "0.51.1", number, engine=other)

        # Same classic SDK again, but this time the new engine was rebuilt for the patch release.
        archive, manifest = self.engine_artifact(root, version="0.51.2")
        rebuilt = release.next_engine_info(archive, manifest, "0.51.2")
        _, updated, dirs = release.merge_patch_records([s], records, text2, root, root, "0.51.2", number, engine=rebuilt)
        self.assertFalse(dirs[s["repo"]]["new"])
        self.assertIn("0.51.2 相同） | qemu/0.51.0 |", updated)
        self.assertIn(legacy, updated)
        rows = release.next_engine_rows(updated)
        self.assertEqual([r[1:3] for r in rows], [["0.51.2", release.sha(archive)], ["0.51.0", "3" * 64]])
        self.assertNotIn("Pkg.BuildId=0.51.0", rows[0][0])
        _, again, _ = release.merge_patch_records([s], records, updated, root, root, "0.51.2", number, engine=rebuilt)
        self.assertEqual(again, updated)
        wrong = updated.replace(release.sha(archive), "3" * 64)
        with self.assertRaisesRegex(ValueError, "new engine row for 0.51.2"):
            release.merge_patch_records([s], records, wrong, root, root, "0.51.2", number, engine=rebuilt)
        base = root / "BASE.md"
        base.write_text(updated, encoding="utf-8")
        self.assertEqual(release.next_engine_info(archive, manifest, "0.51.3", base_md=base), rebuilt)
        base.write_text(wrong, encoding="utf-8")
        for version in ("0.51.2", "0.51.3"):
            with self.assertRaisesRegex(ValueError, "SHA-256 .* built as 0.51.2"):
                release.next_engine_info(archive, manifest, version, base_md=base)

    def test_next_engine_history_survives_release_commit_and_cached_rerun(self):
        root = self.folder()
        repo, out = root / "pub", root / "export"
        old = "| 0.51.0（`Pkg.BuildId=0.51.0`） | 0.51.0 | " + "3" * 64 + " | engine/goldfish/1 | a | b |"
        before = self.next_engine_base(root, old).read_text(encoding="utf-8")
        self.commit_files(repo, {"patches/BASE.md": before.encode()}, "v0.51.1")
        archive, manifest = self.engine_artifact(root, version="0.51.2")
        engine = release.next_engine_info(archive, manifest, "0.51.2")
        (out / "patches").mkdir(parents=True)
        release.save(out / "snapshot.json", {"version": "0.51.2", "engine_next": engine})
        lines = before.split("\n")
        release.merge_next_engine_version(lines, engine, "0.51.2")
        exported = "\n".join(lines)
        (out / "patches/BASE.md").write_text(exported, encoding="utf-8")
        path = repo / "patches/BASE.md"
        note = "\n已填的许可证说明。\n"
        path.write_text(before + note, encoding="utf-8")
        args = SimpleNamespace(repository=repo, output=out)
        for _ in range(2):
            release.check_next_engine_carried(repo, "0.51.2", True)
            release.sync_next_engine(args)
            self.assertEqual(path.read_text(encoding="utf-8"), exported + note)
        # The previous tag may be from when patches/engine/ was patches/next/: only the name differs, not the history.
        self.commit_files(repo, {"patches/BASE.md": before.replace("engine/goldfish", "next/goldfish").encode()}, "v0.51.1-old")
        with mock.patch.object(release, "previous_release_tag", return_value="v0.51.1-old"):
            for text in (before, exported):
                path.write_text(text, encoding="utf-8")
                release.check_next_engine_carried(repo, "0.51.2", True)
            path.write_text(exported.replace("3" * 64, "4" * 64), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "history differs from v0.51.1-old"):
                release.check_next_engine_carried(repo, "0.51.2", True)
        for changed in (old.replace("3" * 64, "4" * 64), old.replace(" | a |", " | c |"), ""):
            path.write_text(exported.replace(old, changed), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "history differs from v0.51.1"):
                release.check_next_engine_carried(repo, "0.51.2", True)
            with self.assertRaisesRegex(ValueError, "history differs from the package export"):
                release.sync_next_engine(args)

    def test_next_engine_must_be_carried_after_it_shipped(self):
        """The incremental update follows the file list: a release after one that shipped the new engine must
        ship it too. The previous release's BASE.md at its tag decides; no previous release never blocks."""
        root = self.folder()
        repo = root / "pub"
        self.commit_files(repo, {"README.md": b"# ModAVD\n", "patches/BASE.md": "## 新一代引擎\n\n说明。\n".encode()})
        release.check_next_engine_carried(repo, "0.51.0", False)   # no previous release
        release.check_next_engine_carried(repo, "0.51.0", True)
        release.git(repo, "tag", "v0.50.0")
        release.check_next_engine_carried(repo, "0.51.0", False)   # previous release had no engine
        table = ("## 新一代引擎\n\n说明。\n\n| 新引擎版本 | goldfish 补丁目录 | QEMU 提交 | gfxstream 提交 |\n"
                 "| --- | --- | --- | --- |\n| 0.50.0（`Pkg.BuildId=0.50.0`） | engine/goldfish/17124834 | "
                 + "1" * 40 + " | " + "2" * 40 + " |\n")
        self.commit_files(repo, {"patches/BASE.md": table.encode()})
        release.git(repo, "tag", "v0.50.1")
        with self.assertRaisesRegex(ValueError, "增量更新"):
            release.check_next_engine_carried(repo, "0.51.0", False)
        release.check_next_engine_carried(repo, "0.51.0", True)    # carrying it again is fine
        release.check_next_engine_carried(repo, "0.50.1", False)   # compared with v0.50.0, which had none
        # a table with only its header does not count as shipped
        self.commit_files(repo, {"patches/BASE.md": "## 新一代引擎\n\n| 新引擎版本 | a | b | c |\n| --- | --- | --- | --- |\n".encode()})
        release.git(repo, "tag", "v0.50.2")
        release.check_next_engine_carried(repo, "0.51.0", False)

    def test_manifest_records_optional_groups_only_when_present(self):
        path = self.folder()
        tree = self.package(path)
        self.assertEqual(set(checks.check_manifest(tree)),
                         {"schema", "version", "build", "upstream", "platform", "min_automas", "files"})
        data = release.load(path / "snapshot.json")
        data["engine_next"] = {"version": "0.50.0", "base_commit": "b" * 40,
                               "series": [{"repo": "hardware/generic/goldfish", "dir": "engine/goldfish/17124834",
                                           "base": "e" * 40, "patches": 5, "tree": "f" * 40}],
                               "artifact": {"name": "sdk-repo-windows-emulator-developer.zip", "size": 1, "sha256": "c" * 64}}
        data["window"] = {"file": "fishtank.exe", "size": 1, "sha256": "d" * 64}
        release.write_manifest(tree, data)
        got = checks.check_manifest(tree)
        self.assertEqual((got["engine_next"], got["window"]), (data["engine_next"], data["window"]))
        for bad in [{"engine_next": {"version": "0.50.0"}},
                    {"engine_next": {**data["engine_next"], "version": "v0.50.0"}},
                    {"engine_next": {**data["engine_next"], "base_commit": "B" * 40}},
                    {"window": "fishtank.exe"}, {"window": {}}, {"unknown": {}}]:
            release.save(tree / release.MANIFEST, {**got, **bad})
            with self.assertRaises(ValueError, msg=bad):
                checks.check_manifest(tree)



    def notice_tree(self, tree):
        """A package tree at `tree` with reviewed-style NOTICE.txt / NOTICE.csv and the files they name, as extend_texts
        gets it. Returns (notice, rows, gone): the NOTICE.txt text, the NOTICE.csv rows, the files it no longer ships."""
        sep = "=" * 59
        def entry(lib, files, body="body"):
            return "\n".join([sep, "Notices for file(s):", *files, f"The notices is included for the library: {lib}", "", sep, body, "", ""])
        # the reviewed NOTICE calls the icon fan art, in Part 1 and in its own entry (ICON_NOTICE_EDITS)
        icon_ref, _ = release.ICON_NOTICE_EDITS[0]
        icon_body = "The icon (from qemu as changed by\n" + release.ICON_NOTICE_EDITS[2][0] + "\nNot licensed."
        # the reviewed texts still name the batch files and scripts the package no longer ships (NOTICE_GONE_FILES)
        gone = ["tools/fetch-components.ps1", "tools/collect-info.ps1", "补全组件.bat", "收集问题信息.bat", "说明.txt"]
        icon_files, script_files = ["./emulator.exe"], [*(f"(package root) {n}" for n in gone),
                                                         "(package root) LICENSES/NOTICE.txt", "(package root) LICENSES/NOTICE.csv"]
        # and its scripts entry speaks of batch files (SCRIPT_NOTICE_EDITS)
        script_body = "".join(old for old, _ in release.SCRIPT_NOTICE_EDITS)
        notice = ("header: " + icon_ref + "\n\n" + entry(release.ICON_ENTRY_OLD, icon_files, icon_body) +
                  entry("ModAVD scripts and documents", script_files, script_body) + "#" * 79 + "\n# PART 3. Full license texts\n")
        (tree / "LICENSES").mkdir()
        (tree / "LICENSES/NOTICE.txt").write_text(notice, encoding="utf-8")
        rows = [["External Library Name", "Link to License", "License Name", "Binaries using the license", "URL", "ModAVD note"],
                [release.ICON_ENTRY_OLD, "", "Not licensed (see text)", " ".join(icon_files), "", "a, quoted note"],
                ["ModAVD scripts and documents", "", release.SCRIPT_CSV_LICENSE[0],
                 " ".join(script_files), "", ""]]
        (tree / "LICENSES/NOTICE.csv").write_text(release.render_csv(rows), encoding="utf-8")
        (tree / "LICENSES/Apache-2.0.txt").write_text("license text", encoding="utf-8")
        shipped = [*release.MODAVD_FILES.values(), "tools/modavd-bridge.ps1", release.EXTRAS_DLL, release.MUMU_SHIM,
                   "components/" + release.INSTALLER_APK,
                   "sdk/emulator/emulator.exe", *(f"sdk/emulator/resources/modavd/{n}" for n in
                                                  ["libmodavd_bridge.so", "libmodavd_gate.so", "modavd_bridge.rc",
                                                   "modavd-prefetch"])]
        for rel in shipped:
            (tree / rel).parent.mkdir(parents=True, exist_ok=True)
            (tree / rel).write_bytes(b"x")
        return notice, rows, gone

    def test_launcher_licenses(self):
        root = self.folder()
        dest = root / "tree"
        dest.mkdir()
        text, rows, _ = self.notice_tree(dest)
        old, new = "MIT License\n\nOld launcher\n", "MIT License\n\nApp list\n"
        repo = root / "launcher"
        self.commit_files(repo, {"LICENSE": new.encode()})
        launcher = {"repo": str(repo), "commit": release.git(repo, "rev-parse", "HEAD"),
                    "filename": "com.modavd.applist_2.apk", "version": "1.1.0"}
        (repo / "LICENSE").write_bytes(b"not the committed license")
        # Stand-ins for the two reviewed full license texts. Keep the actual P3 entry and CSV row.
        with mock.patch.multiple(release, LEGACY_LAUNCHER_MIT=hashlib.sha256(old.encode()).hexdigest(),
                                 LAUNCHER_MIT=hashlib.sha256(new.encode()).hexdigest()):
            source = root / "template/LICENSES"
            source.mkdir(parents=True)
            before = "=" * 59 + "\n" + release.LEGACY_LAUNCHER_NOTICE + old + "\n"
            original = {"NOTICE.txt": before + text, "NOTICE.csv": release.render_csv(rows) + release.LEGACY_LAUNCHER_ROW,
                        "uLauncher-LICENSE.txt": old, "Apache-2.0.txt": "abc\n"}
            for name, value in original.items():
                (source / name).write_bytes(value.replace("\n", "\r\n").encode())
            files = release.package_licenses(source.parent, launcher)
            self.assertEqual(files["app-list-LICENSE.txt"], new.replace("\n", "\r\n").encode())
            self.assertNotIn("uLauncher-LICENSE.txt", files)
            self.assertEqual(files["Apache-2.0.txt"], b"abc\r\n")
            self.assertTrue(files["NOTICE.txt"].decode().endswith(text))
            self.assertTrue(files["NOTICE.csv"].decode().startswith(release.render_csv(rows)))
            for name in ("NOTICE.txt", "NOTICE.csv"):
                self.assertIn(b"github.com/ModAVD/ModAVDLauncher", files[name])
                self.assertIn(b"ModAVD app list launcher 1.1.0", files[name])
                self.assertNotIn(b"jrpie", files[name])
            self.assertIn(new.encode(), files["NOTICE.txt"])
            for name, value in files.items():
                (dest / "LICENSES" / name).write_bytes(value)
            self.assertEqual(release.package_licenses(dest, launcher), files)
            (dest / "components" / launcher["filename"]).write_bytes(b"apk")
            extend_fixture_notices(dest, "go1.26.5")
            release.check_notice_coverage(dest)
            # Missing/extra entries, mixed license sets and an unreviewed upstream change all stop packaging.
            for name, bad in [("NOTICE.txt", text), ("NOTICE.csv", original["NOTICE.csv"] + release.LEGACY_LAUNCHER_ROW),
                              ("uLauncher-LICENSE.txt", "altered"), ("app-list-LICENSE.txt", new)]:
                path = source / name
                path.write_bytes(bad.encode())
                with self.assertRaises(ValueError):
                    release.package_licenses(source.parent, launcher)
                if name in original:
                    path.write_bytes(original[name].encode())
            with mock.patch.object(release, "LAUNCHER_MIT", "0" * 64), self.assertRaisesRegex(ValueError, "LICENSE changed"):
                release.package_licenses(dest, launcher)

    def test_texts_extended_and_every_package_file_named(self):
        tree = self.folder()
        notice, rows, gone = self.notice_tree(tree)
        # the reviewed NOTICE names files this package does not have
        with self.assertRaisesRegex(ValueError, "does not have: tools/collect-info.ps1, tools/fetch-components.ps1, 收集问题信息.bat, 补全组件.bat, 说明.txt$"):
            release.check_notice_coverage(tree)
        for rel in gone:
            (tree / rel).write_bytes(b"x")
        with self.assertRaisesRegex(ValueError, "no entry for: .*ModAVD.exe.*libmodavd_bridge.so.*tools/modavd.exe") as caught:
            release.check_notice_coverage(tree)
        self.assertIn("extras/modavd_extras.dll", str(caught.exception))
        self.assertIn("mumu-shim/shell/sdk/external_renderer_ipc.dll", str(caught.exception))
        self.assertIn("sdk/emulator/resources/modavd/modavd-prefetch", str(caught.exception))
        for rel in gone:
            (tree / rel).unlink()
        extend_fixture_notices(tree, "go1.26.5")
        release.check_notice_coverage(tree)
        text = (tree / "LICENSES/NOTICE.txt").read_text(encoding="utf-8")
        self.assertIn("(package root) ModAVD.exe\nThe notices is included for the library: ModAVD program icon\n", text)
        self.assertIn('header: see "ModAVD program icon" in Part 2.\n', text)
        self.assertIn("as changed by\nModAVD) is ModAVD's own icon.\n\nNot licensed.", text)
        for old in ["fan art", "Eyjafjalla", "Hypergryph", "batch files", ".bat files"]:
            self.assertNotIn(old, text)
        for _, new in release.SCRIPT_NOTICE_EDITS:
            self.assertEqual(text.count(new), 1)
        self.assertIn("Go go1.26.5 (runtime and standard library)", text)
        self.assertLess(text.index("ModAVD arm64 execution bridge"), text.index("# PART 3."))
        self.assertLess(text.index("ModAVD launch prefetch (modavd-prefetch)"), text.index("# PART 3."))
        # the extras DLL: its own entry, LGPL-3.0-or-later with both texts it needs
        extras = text[text.index("(package root) extras/modavd_extras.dll\n"):text.index("(package root) mumu-shim/")]
        shim = text[text.index("(package root) mumu-shim/shell/sdk/external_renderer_ipc.dll\n"):text.index("(package root) components/installerx-revived.apk\n")]
        installer_notice = text[text.index("(package root) components/installerx-revived.apk\n"):text.index("# PART 3.")]
        for part in ["ModAVDExtras capture library", "GNU Lesser General Public License", "LICENSES\\LGPL-3.0.txt",
                     "LICENSES\\GPL-3.0.txt", "https://github.com/ModAVD/ModAVDExtras", "ModAVDExtras in modavd-src.tar.xz"]:
            self.assertIn(part, extras)
        # the MuMu shell: an entry of its own, the same license and source
        for part in ["The notices is included for the library: ModAVDExtras MuMu compatibility shell (external_renderer_ipc.dll)",
                     "no\ncode from MuMu or MaaCore", "GNU Lesser General Public License", "LICENSES\\LGPL-3.0.txt",
                     "LICENSES\\GPL-3.0.txt", "https://github.com/ModAVD/ModAVDExtras", "ModAVDExtras in modavd-src.tar.xz"]:
            self.assertIn(part, shim)
        for part in ["InstallerX Revived 26.09", "GNU General Public License", "LICENSES\\GPL-3.0.txt",
                     "https://github.com/wxxsfxyzm/InstallerX-Revived", "InstallerX-Revived-26.09-816ea54141c4.tar.gz"]:
            self.assertIn(part, installer_notice)
        self.assertEqual(text.count("(package root) mumu-shim/shell/sdk/external_renderer_ipc.dll\n"), 1)
        self.assertEqual(text.count("(package root) components/installerx-revived.apk\n"), 1)
        self.assertNotIn("{{", text)
        csv_rows = list(release.csv.reader(io.StringIO((tree / "LICENSES/NOTICE.csv").read_text(encoding="utf-8"))))
        self.assertEqual([csv_rows[1][0], csv_rows[1][5]], [release.ICON_ENTRY, release.ICON_CSV_NOTE])
        self.assertEqual(csv_rows[2][2], release.SCRIPT_CSV_LICENSE[1])
        self.assertTrue(csv_rows[1][3].endswith("(package root) ModAVD.exe"))
        self.assertEqual(len(csv_rows), 10)
        for row in csv_rows[1:]:
            self.assertEqual(len(row), len(csv_rows[0]))
        self.assertEqual(csv_rows[4][2:4], ["AGPL-3.0-or-later", "./resources/modavd/modavd-prefetch"])
        self.assertIn(f"ModAVDBridge {BRIDGE_SOURCE['tag']} (commit {BRIDGE_SOURCE['commit']})", text)
        self.assertIn("ModAVDBridge/prefetch in modavd-src.tar.xz", text)
        self.assertTrue(csv_rows[4][4].endswith(f"/{BRIDGE_SOURCE['commit']}/prefetch"))
        self.assertEqual(csv_rows[7][2:4], ["LGPL-3.0-or-later", "(package root) extras/modavd_extras.dll"])
        self.assertNotIn("说明", text)
        self.assertEqual(csv_rows[8][2:4], ["LGPL-3.0-or-later", "(package root) mumu-shim/shell/sdk/external_renderer_ipc.dll"])
        self.assertEqual(csv_rows[9][2:4], ["GPL-3.0-only", "(package root) components/installerx-revived.apk"])
        # the files that are gone are out of the entry, in both texts; the rest of it stays in order
        for name in gone:
            self.assertNotIn(name, text)
            self.assertNotIn(name, csv_rows[2][3])
        self.assertIn("Notices for file(s):\n(package root) LICENSES/NOTICE.txt\n", text)
        self.assertIn("(package root) LICENSES/NOTICE.csv\n(package root) tools/modavd-bridge.ps1\nThe notices", text)
        self.assertEqual(csv_rows[2][3], "(package root) LICENSES/NOTICE.txt "
                                         "(package root) LICENSES/NOTICE.csv (package root) tools/modavd-bridge.ps1")
        # an icon passage missing or twice in NOTICE.txt, or the icon entry missing from NOTICE.csv: refuse
        (tree / "LICENSES/NOTICE.csv").write_text(release.render_csv(rows), encoding="utf-8")
        for old, _ in release.ICON_NOTICE_EDITS:
            for broken in [notice.replace(old, "\n"), notice + old]:
                (tree / "LICENSES/NOTICE.txt").write_text(broken, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "NOTICE.txt: the passage " + re.escape(repr(old.strip().splitlines()[0]))):
                    extend_fixture_notices(tree, "go1.26.5")
        (tree / "LICENSES/NOTICE.txt").write_text(notice, encoding="utf-8")
        rows_icon = [list(r) for r in rows]
        rows_icon[1][0] = release.ICON_ENTRY
        (tree / "LICENSES/NOTICE.csv").write_text(release.render_csv(rows_icon), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "NOTICE.csv: entry 'ModAVD program icon \\(fan art\\)'"):
            extend_fixture_notices(tree, "go1.26.5")
        # a file to take out that the reviewed texts do not name (any more): refuse rather than guess, in either text
        (tree / "LICENSES/NOTICE.csv").write_text(release.render_csv(rows), encoding="utf-8")
        (tree / "LICENSES/NOTICE.txt").write_text(notice.replace("(package root) tools/collect-info.ps1\n", ""), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "NOTICE.txt.*collect-info.ps1"):
            extend_fixture_notices(tree, "go1.26.5")
        (tree / "LICENSES/NOTICE.txt").write_text(notice, encoding="utf-8")
        rows_gone = [list(r) for r in rows]
        rows_gone[2][3] = rows_gone[2][3].replace(" (package root) tools/collect-info.ps1", "")
        (tree / "LICENSES/NOTICE.csv").write_text(release.render_csv(rows_gone), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "NOTICE.csv.*collect-info.ps1"):
            extend_fixture_notices(tree, "go1.26.5")
        (tree / "LICENSES/NOTICE.txt").write_text(notice, encoding="utf-8")
        (tree / "LICENSES/NOTICE.csv").write_text(release.render_csv(rows), encoding="utf-8")
        # an entry the texts were reviewed with is gone: refuse rather than guess
        (tree / "LICENSES/NOTICE.txt").write_text(notice.replace("ModAVD scripts and documents", "Scripts"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "ModAVD scripts and documents"):
            extend_fixture_notices(tree, "go1.26.5")
        # from good texts again: a file nobody listed
        for rel, data in [("LICENSES/NOTICE.txt", notice), ("LICENSES/NOTICE.csv", release.render_csv(rows))]:
            (tree / rel).write_text(data, encoding="utf-8")
        extend_fixture_notices(tree, "go1.26.5")
        release.check_notice_coverage(tree)
        (tree / "tools/new.ps1").write_bytes(b"x")
        with self.assertRaisesRegex(ValueError, "no entry for: tools/new.ps1$"):
            release.check_notice_coverage(tree)
        # a listed file the package does not have
        (tree / "tools/new.ps1").unlink()
        extended = (tree / "LICENSES/NOTICE.txt").read_text(encoding="utf-8")
        (tree / "LICENSES/NOTICE.txt").write_text(extended.replace("(package root) LICENSES/NOTICE.txt\n", "(package root) LICENSES/NOTICE.txt\n(package root) tools/old.ps1\n"),
                                                  encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "does not have: tools/old.ps1$"):
            release.check_notice_coverage(tree)

    def test_community_texts_are_a_file_of_their_own(self):
        """The two notices that used to be in NOTICE.txt / NOTICE.csv: neither of them has a trace of it any more, and
        LICENSES/ModAVD-community-NOTICE.txt names each release, its files and where its source is."""
        root = self.folder()
        self.notice_tree(root)
        extend_fixture_notices(root, "go1.26.5")
        release.check_notice_coverage(root)
        _, own = self.community_inputs(root / "inputs")
        text = release.community_notice(own)
        self.assertNotIn("{{", text)
        self.assertNotIn("entry above", text)   # there is nothing above it any more
        for key, ui in release.pins.COMMUNITY.items():
            part = own[ui["own"]]
            for ext in ("txt", "csv"):
                self.assertNotIn(ui["repository"], (root / f"LICENSES/NOTICE.{ext}").read_text(encoding="utf-8"))
            for expected in [f"{ui['repository']} community manager {part['tag']} (", f"https://github.com/ModAVD/{ui['repository']}",
                             "GNU Affero General Public License" if key == "community_nuxtui" else "AGPL-3.0-or-later",
                             f"LICENSES\\{ui['repository']}-NOTICE.txt",
                             *(f"(package root) {n}\n" for n in part["files"] if not n.startswith("LICENSES/"))]:
                self.assertIn(expected, text)

    def community_zip(self, root, key, tag, extra=None):
        """A small release asset of a registered community interface, as its release builds it: every file its entry names,
        its own copy of the command line, LICENSE, NOTICE. `extra`: more members, or None as content to leave one out."""
        ui = release.pins.COMMUNITY[key]
        root.mkdir(parents=True, exist_ok=True)
        files = {**{n: f"{key} {n}".encode() for n in ui["files"].values()}, "tools/modavd.exe": b"cli-community",
                 "modavd-manager.json": b"{}", "LICENSE": (ROOT / "package/LICENSE").read_bytes(), "ui/other.exe": b"no"}
        if ui["tree"]:
            files.update({ui["tree"] + "flutter_windows.dll": b"engine", ui["tree"] + "data/app.so": b"app"})
        path = root / f"{ui['repository']}-{tag[1:]}-win-x64.zip"
        with zipfile.ZipFile(path, "w") as z:
            for name, data in {**files, **(extra or {})}.items():
                if data is not None:
                    z.writestr(name, data)
        return path

    def community_inputs(self, root):
        """(assets, own): what component_inputs and public_sources give for every registered community interface."""
        assets, own = {}, {}
        for key, ui in release.pins.COMMUNITY.items():
            tag = f"v0.52.0-{ui['prerelease']}.1"
            path = self.community_zip(root / key, key, tag)
            assets[key], own[ui["own"]] = {path.name: path}, release.community_release(key, path, tag)
        return assets, own

    def test_community_release_takes_any_runtime_file(self):
        """Whether it works is not checked: unknown fonts and a NOTICES.Z that is not gzip are packaged as they are."""
        a = "ui/flutter/data/flutter_assets/"
        extra = {a + "packages/fluent_ui/fonts/SegoeIcons.ttf": b"unreviewed", a + "NOTICES.Z": b"not gzip"}
        tag = "v0.52.0-flutterui.1"
        path = self.community_zip(self.folder(), "community_flutter", tag, extra)
        info = release.community_release("community_flutter", path, tag)
        self.assertEqual({k: info[k] for k in ("repo", "tag", "zip", "zip_sha256")},
                         {"repo": "ModAVD/ModAVD-FlutterUI", "tag": tag, "zip": path.name, "zip_sha256": release.sha(path)})
        self.assertEqual(set(info["files"]), {*extra, "ModAVD-FlutterUI(beta).exe", "LICENSES/ModAVD-FlutterUI-NOTICE.txt",
                                              "ui/flutter/flutter_windows.dll", "ui/flutter/data/app.so"})
        self.assertEqual(info["files"]["ModAVD-FlutterUI(beta).exe"], hashlib.sha256(b"community_flutter ModAVD.exe").hexdigest())
        # a plain release version too
        release.community_release("community_nuxtui", self.community_zip(path.parent, "community_nuxtui", "v0.46.0"), "v0.46.0")

    def test_community_release_rejects_unsafe_or_incomplete_zip(self):
        root = self.folder()
        agpl = (release.REPO / "package/LICENSE").read_bytes()
        cases = [("community_flutter", {name: value}, error) for name, value, error in [
            ("ModAVD.exe", None, "lacks ModAVD.exe"), ("NOTICE", None, "lacks NOTICE"), ("LICENSE", None, "lacks LICENSE"),
            ("ui/flutter/../../ModAVD.exe", b"x", "Unsafe"), ("ui/flutter/con.txt", b"x", "unsafe"),
            ("ui/flutter/Data/APP.SO", b"x", "duplicate"), ("ui/flutter/data", b"x", "collision"),
            ("ui/flutter/data:a", b"x", "unsafe")]]
        cases += [("community_flutter", {"ui/flutter/flutter_windows.dll": None, "ui/flutter/data/app.so": None}, "lacks ui/flutter/"),
                  ("community_nuxtui", {"ModAVD-NuxtUI(beta).exe": None}, r"lacks ModAVD-NuxtUI\(beta\)\.exe"),
                  ("community_nuxtui", {"LICENSE": b"MIT License\n"}, "LICENSE is not the AGPL-3.0 full text"),
                  ("community_nuxtui", {"NOTICE": b"\xff\xfe"}, "NOTICE is not UTF-8")]
        for i, (key, extra, error) in enumerate(cases):
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, error):
                release.community_release(key, self.community_zip(root / str(i), key, "v0.52.0", extra), "v0.52.0")
        path = self.community_zip(root / "crlf", "community_nuxtui", "v0.52.0", {"LICENSE": agpl.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")})
        release.community_release("community_nuxtui", path, "v0.52.0")
        with self.assertRaisesRegex(ValueError, "expected ModAVD-NuxtUI-0.53.0-win-x64.zip"):
            release.community_release("community_nuxtui", path, "v0.53.0")

    def test_community_misfit_tells_a_wrong_package_from_a_failed_download(self):
        key, tag = "community_flutter", "v1.0.0"
        pin, name = {"repo": "ModAVD/ModAVD-FlutterUI", "tag": tag}, "ModAVD-FlutterUI-1.0.0-win-x64.zip"
        root = self.folder()
        with mock.patch.object(release.pins, "published_assets", return_value={name}) as listed, mock.patch.object(release.pins, "ensure_assets") as got:
            for i, (extra, why) in enumerate((({}, ""), ({"ModAVD.exe": None}, f"{name} lacks ModAVD.exe"))):
                got.return_value = {name: self.community_zip(root / str(i), key, tag, extra)}
                self.assertEqual(release.community_misfit(root, key, pin), why)
            (root / "broken.zip").write_bytes(b"not a zip")
            got.return_value = {name: root / "broken.zip"}
            self.assertIn("expected " + name, release.community_misfit(root, key, pin))
            (root / name).write_bytes(b"not a zip")
            got.return_value = {name: root / name}
            self.assertIn("not a zip file", release.community_misfit(root, key, pin))
            got.side_effect = ValueError("gh failed (1): timeout")
            with self.assertRaisesRegex(ValueError, "timeout"):
                release.community_misfit(root, key, pin)
            got.reset_mock()
            listed.return_value = {"ModAVD-PrismUI-1.0.0-win-x64.zip"}
            self.assertEqual(release.community_misfit(root, key, pin), f"no {name}")
            got.assert_not_called()

    def test_only_registered_community_files_are_staged(self):
        """tools/modavd.exe stays ModAVD's own, modavd-manager.json and LICENSE stay out, and nothing is written into the
        standard package's folder."""
        root = self.folder()
        manager = root / "manager.zip"
        with zipfile.ZipFile(manager, "w") as archive:
            archive.writestr("ModAVD.exe", b"manager")
            archive.writestr("tools/modavd.exe", b"cli")
        assets, own = self.community_inputs(root / "inputs")
        own["modavd"] = {"repo": str(release.REPO), "commit": release.git(release.REPO, "rev-parse", "HEAD")}
        release.copy_public_files(own, manager, root / "standard")
        self.assertEqual(sorted(release.map_files(root / "standard")), ["ModAVD.exe", "tools/modavd-bridge.ps1", "tools/modavd.exe"])
        release.stage_community(own, assets, root / "full")
        self.assertEqual({n: h for n, h in release.map_files(root / "full").items() if n != release.COMMUNITY_NOTICE},
                         {**own["community"]["files"], **own["community_flutter"]["files"]})
        # the ZIP replaced after it was checked: refused
        path = self.community_zip(root / "inputs/community_nuxtui", "community_nuxtui", own["community"]["tag"],
                                  {"ModAVD-NuxtUI(beta).exe": b"other"})
        with self.assertRaisesRegex(ValueError, re.escape(path.name) + " changed since it was checked"):
            release.stage_community(own, assets, root / "changed")

    def test_another_community_interface_needs_only_its_entry_and_texts(self):
        """Register a third one in a copy of the tools: every step after that is the unchanged code."""
        root = self.folder()
        tools = root / "repo/tools/pubrel"
        shutil.copytree(ROOT / "scripts", root / "repo/scripts", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(PUBREL, tools, ignore=shutil.ignore_patterns("__pycache__", "test*"))
        source = (tools / "component_pins.py").read_text(encoding="utf-8")
        mark = "}\n# Every frozen component table"
        self.assertEqual(source.count(mark), 1)
        (tools / "component_pins.py").write_text(source.replace(mark, """    "community_third": {
        "repository": "ModAVD-ThirdUI", "prerelease": "thirdui", "own": "community_third", "tree": "ui/third/",
        "files": {"ModAVD-ThirdUI(beta).exe": "ModAVD.exe", "LICENSES/ModAVD-ThirdUI-NOTICE.txt": "NOTICE"}},
""" + mark), encoding="utf-8")
        policy = release.load(tools / "config/components.json")
        policy["components"]["community_third"] = {"repo": "ModAVD/ModAVD-ThirdUI"}
        release.save(tools / "config/components.json", policy)
        (tools / "config/notice-community-third.txt").write_text("Notices for file(s):\n{{FILES}}\nThirdUI {{TAG}}\n", encoding="utf-8")
        package = self.package(root / "out")
        self.write_zip(root / "out/ModAVD-0.33.0-win-x64.zip", package, "")
        tag = "v0.60.0-thirdui.2"
        with zipfile.ZipFile(root / f"ModAVD-ThirdUI-{tag[1:]}-win-x64.zip", "w") as z:
            for name, body in {"ModAVD.exe": b"third", "NOTICE": b"n", "LICENSE": (release.REPO / "package/LICENSE").read_bytes(),
                               "ui/third/a.dll": b"a"}.items():
                z.writestr(name, body)
        shutil.rmtree(root / "out/release/ModAVD-0.33.0-win-x64-full")
        script = root / "use.py"
        script.write_text("""
import json, shutil, sys, zipfile
from pathlib import Path
root, tag = Path(sys.argv[1]), sys.argv[2]
sys.path[:0] = [str(root / "repo/tools/pubrel"), str(root / "repo/scripts")]
import component_pins as pins, release_tools as release
pins.load_pins()
frozen = pins.read_table(root / "repo/tools/pubrel/fixtures/components.resolved.fixture.json")
pins.parse_resolved(frozen)   # a table frozen before it was registered still reads
out = root / "out"
data = release.load(out / "snapshot.json")
assets = {key: {p.name: p for p in (out / "inputs" / key).iterdir()} for key in pins.COMMUNITY if key != "community_third"}
path = root / pins.required_names("community_third", tag)[0]
assets["community_third"] = {path.name: path}
data["own"]["community_third"] = release.community_release("community_third", path, tag)
release.save(out / "snapshot.json", data)
folder = release.full_package_folder(out, data)
release.stage_community(data["own"], assets, folder)
full = out / (folder.name + ".zip")
shutil.copyfile(out / "ModAVD-0.33.0-win-x64.zip", full)
with zipfile.ZipFile(full, "a") as z:
    for p in folder.rglob("*"):
        if p.is_file():
            z.write(p, p.relative_to(folder).as_posix())
release.verify_zip(release.argparse.Namespace(output=str(out)))
assert "ModAVD-ThirdUI(beta).exe, ui/third/" in release.community_sources_text(data["own"])
print(json.dumps([sorted(release.map_files(folder)), release.COMPONENT_LABELS["community_third"]]))
""", encoding="utf-8")
        result = subprocess.run([sys.executable, "-B", "-I", "-X", "utf8", str(script), str(root), tag], capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        files, label = json.loads(result.stdout.splitlines()[-1])
        self.assertLess({"ModAVD-ThirdUI(beta).exe", "ui/third/a.dll", "LICENSES/ModAVD-ThirdUI-NOTICE.txt", "ModAVD-NuxtUI(beta).exe"}, set(files))
        self.assertEqual(label, ["社区 ThirdUI", "Community ThirdUI"])

    def test_license_package_needs_agpl_full_text(self):
        package = self.folder()
        with self.assertRaisesRegex(FileNotFoundError, "AGPL-3.0.txt"):
            release.check_agpl(package)
        text = (release.REPO / "package/LICENSE").read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(hashlib.sha256(text).hexdigest(), release.AGPL_SHA256)
        (package / "LICENSES").mkdir()
        # the reviewed P3 texts are CRLF: the hash is taken with LF line endings
        (package / "LICENSES/AGPL-3.0.txt").write_bytes(text.replace(b"\n", b"\r\n"))
        release.check_agpl(package)
        (package / "LICENSES/AGPL-3.0.txt").write_bytes(text + b"\nextra")
        with self.assertRaisesRegex(ValueError, "not the AGPL-3.0 full text"):
            release.check_agpl(package)

    def test_license_package_needs_lgpl_and_gpl_texts_for_extras(self):
        """The extras DLL is LGPL-3.0-or-later: its NOTICE entry points to LICENSES/LGPL-3.0.txt and LICENSES/GPL-3.0.txt,
        so the license package must have both, with the pinned contents (any line endings)."""
        package = self.folder()
        self.assertEqual(sorted(release.LGPL_TEXTS), ["GPL-3.0.txt", "LGPL-3.0.txt"])
        with self.assertRaisesRegex(FileNotFoundError, "LGPL-3.0.txt is missing"):
            release.check_lgpl(package)
        (package / "LICENSES").mkdir()
        texts = {"LGPL-3.0.txt": b"lesser\n", "GPL-3.0.txt": b"general\n"}
        with mock.patch.dict(release.LGPL_TEXTS, {n: hashlib.sha256(t).hexdigest() for n, t in texts.items()}):
            (package / "LICENSES/LGPL-3.0.txt").write_bytes(texts["LGPL-3.0.txt"].replace(b"\n", b"\r\n"))
            with self.assertRaisesRegex(FileNotFoundError, r"[\\/]GPL-3\.0\.txt is missing"):
                release.check_lgpl(package)
            (package / "LICENSES/GPL-3.0.txt").write_bytes(texts["GPL-3.0.txt"])
            release.check_lgpl(package)
            (package / "LICENSES/GPL-3.0.txt").write_bytes(b"GPL-2.0\n")
            with self.assertRaisesRegex(ValueError, "not the GPL-3.0 full text"):
                release.check_lgpl(package)
            (package / "LICENSES/GPL-3.0.txt").write_bytes(texts["GPL-3.0.txt"])
            (package / "LICENSES/LGPL-3.0.txt").write_bytes(b"LGPL-2.1\n")
            with self.assertRaisesRegex(ValueError, "not the LGPL-3.0 full text"):
                release.check_lgpl(package)

    def test_license_package_needs_gpl_text_for_installer(self):
        """InstallerX-Revived is GPL-3.0-only: check_gpl enforces LICENSES/GPL-3.0.txt even without EXTRAS_DLL."""
        package = self.folder()
        with self.assertRaisesRegex(FileNotFoundError, r"GPL-3\.0\.txt is missing"):
            release.check_gpl(package)
        (package / "LICENSES").mkdir()
        text = b"gpl3-full\n"
        with mock.patch.dict(release.LGPL_TEXTS, {"GPL-3.0.txt": hashlib.sha256(text).hexdigest()}):
            (package / "LICENSES/GPL-3.0.txt").write_bytes(text.replace(b"\n", b"\r\n"))
            release.check_gpl(package)
            (package / "LICENSES/GPL-3.0.txt").write_bytes(b"wrong\n")
            with self.assertRaisesRegex(ValueError, "not the GPL-3.0 full text"):
                release.check_gpl(package)



    @staticmethod
    def commit_files(repo, files, tag=None, message="x"):
        for rel, data in files.items():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_bytes(data)
        if not (repo / ".git").exists():
            release.git(repo, "init", "-q")
        release.git(repo, "add", "-A")
        release.git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", message)
        if tag:
            release.git(repo, "tag", tag)

    @staticmethod
    def sums_line(name, data):
        return f"{hashlib.sha256(data).hexdigest()}  {name}\n"

    def test_versions(self):
        self.assertEqual(release.release_version("mas33", 0), "0.33.0")
        self.assertEqual(release.release_version("mas40", 2), "0.40.2")
        # mas32 was published as 37.2.10-mas32 (= 0.32.0): only a repackage is allowed
        self.assertEqual(release.release_version("mas32", 1), "0.32.1")
        for build, patch in [("mas32", 0), ("mas33", 1000), ("33", 0)]:
            with self.assertRaises(ValueError):
                release.release_version(build, patch)
        self.assertGreater(checks.version_key("v0.100.0"), checks.version_key("v0.99.0"))
        self.assertGreater(checks.version_key("v0.33.0"), checks.version_key("v0.32.1"))
        for bad in ["0.33.0", "v37.2.10-mas32", "v0.33", "v00.33.0"]:
            with self.assertRaises(ValueError):
                checks.version_key(bad)
        # since 0.41 the version is given on its own (--version); without it the old rule from --build and --patch
        version = lambda build, patch=0, given=None: release.public_version(SimpleNamespace(build=build, patch=patch, version=given))
        self.assertEqual(version("mas40", given="0.41.0"), "0.41.0")
        self.assertEqual(version("mas41", given="0.42.0"), "0.42.0")
        self.assertEqual(version("mas40", given="0.41.1"), "0.41.1")
        # --version is not checked against the build at all, also below FIRST_NEW_BUILD
        self.assertEqual(version("mas32", given="0.41.0"), "0.41.0")
        self.assertEqual(version("mas40"), "0.40.0")
        self.assertEqual(version("mas40", 2), "0.40.2")
        self.assertEqual(release.public_version(SimpleNamespace(build="mas39", patch=0)), "0.39.0")
        for given, patch in [("0.41.0", 1), ("v0.41.0", 0), ("0.41", 0), ("0.041.0", 0), ("0.41.0-rc1", 0)]:
            with self.assertRaises(ValueError):
                version("mas40", patch, given)
        for good in [1, 40, 1000, "0.42.0", "0.100.0", "1.0.0"]:
            self.assertTrue(checks.is_build(good))
        for bad in [0, -1, "40", 40.0, True, None, "0.42", "0.42.1", "v0.42.0", "mas-42", "0.042.0", "0.0.0", "0.42.0 "]:
            self.assertFalse(checks.is_build(bad))

    def test_build_ids(self):
        """Up to mas41 the build is masN (Pkg.BuildId mas-N, the integer N in the manifest); from 0.42 it is the
        version the emulator was built for, -Build 0.N, Pkg.BuildId and the manifest's "build" both 0.N.0."""
        for given, name, number, build_id in [("mas41", "mas41", 41, "mas-41"), ("mas30", "mas30", 30, "mas-30"),
                                              ("0.42", "0.42.0", "0.42.0", "0.42.0"), ("0.42.0", "0.42.0", "0.42.0", "0.42.0"),
                                              ("0.100", "0.100.0", "0.100.0", "0.100.0"), ("1.0", "1.0.0", "1.0.0", "1.0.0")]:
            self.assertEqual(release.normalize_build(given), name)
            self.assertEqual(release.build_number(given), number)
            self.assertEqual(release.pkg_build_id(release.build_number(given)), build_id)
            self.assertTrue(checks.is_build(number))
        for bad in ["0.41", "0.41.0", "0.33", "0.42.1", "0.042", "v0.42", "mas-42", "mas0", "mas42", "42", "", None,
                    "0.42.0.0"]:
            with self.assertRaises(ValueError):
                release.normalize_build(bad)
        # without --version the version still follows the build: 0.42 -> 0.42.<patch>, and 0.42.0 itself is new
        self.assertEqual(release.release_version("0.42", 0), "0.42.0")
        self.assertEqual(release.release_version("0.42.0", 3), "0.42.3")
        self.assertEqual(release.public_version(SimpleNamespace(build="0.42.0", patch=0, version="0.42.0")), "0.42.0")
        # preflight: the SDK's Pkg.BuildId is this build's, written the same way
        sdk = self.folder()
        props = sdk / "emulator/source.properties"
        props.parent.mkdir(parents=True)
        for text, number, ok in [("Pkg.BuildId=0.42.0\r\n", "0.42.0", True), ("Pkg.BuildId=mas-41\n", 41, True),
                                 ("Pkg.BuildId=mas-42\n", "0.42.0", False), ("Pkg.BuildId=0.42.0\n", 42, False),
                                 ("Pkg.BuildId=0.42.0.1\n", "0.42.0", False), ("Pkg.BuildId=0.42\n", "0.42.0", False),
                                 ("Pkg.BuildId=0x42x0\n", "0.42.0", False), ("Pkg.BuildId=mas-410\n", 41, False)]:
            props.write_text("Pkg.Revision=37.2.10\n" + text, encoding="utf-8", newline="")
            if ok:
                release.check_sdk_build_id(sdk, number)
            else:
                with self.assertRaisesRegex(ValueError, "Pkg.BuildId differs"):
                    release.check_sdk_build_id(sdk, number)

    def test_annotated_manifest_of_a_version_build(self):
        """manifest-0.42.0.xml: the header names Pkg.BuildId 0.42.0 instead of mas-N."""
        s = {"repo": "external/example", "base": "a" * 40, "head": "b" * 40, "dir": "example/0.42.0", "count": 1}
        template = (f'<!-- mas-30 emulator 37.2.10 2026-10-01 生成 -->\n<manifest>\n'
                    f"  <!-- {s['repo']}：AOSP 基准 {'0' * 40}，本地分支 old = 基准 + 1 个提交，HEAD {'1' * 40} -->\n"
                    f'  <project path="{s["repo"]}" revision="{"1" * 40}"/>\n</manifest>\n')
        expected = ET.fromstring(template)
        expected.find("project").set("revision", s["head"])
        text = release.annotated_manifest(template, expected, "0.42.0", [s], "37.2.10", [])
        self.assertTrue(text.startswith("<!-- 0.42.0 emulator 37.2.10 "))
        self.assertIn("补丁系列 patches/example/0.42.0 = 基准 + 1 个提交", text)
        self.assertNotIn("mas-", text)

    def annotated_series(self, series, recorded):
        template = '<!-- mas-30 emulator 37.2.10 2026-10-01 生成 -->\n<manifest>\n'
        for s in series:
            template += (f"  <!-- {s['repo']}：AOSP 基准 {'0' * 40}，本地分支 old = 基准 + 1 个提交，HEAD {'1' * 40} -->\n"
                         f'  <project path="{s["repo"]}" revision="{"1" * 40}"/>\n')
        template += '</manifest>\n'
        expected = ET.fromstring(template)
        for p, s in zip(expected.findall("project"), series):
            p.set("revision", s["head"])
        original = json.dumps([series, recorded], sort_keys=True)
        text = release.annotated_manifest(template, expected, "mas36", series, "37.2.10", recorded)
        self.assertEqual(json.dumps([series, recorded], sort_keys=True), original)
        self.assertEqual(release.manifest_shape(ET.fromstring(text)), release.manifest_shape(expected))
        return text

    def test_annotated_manifest_reuses_recorded_directory(self):
        s = {"repo": "external/example", "base": "a" * 40, "head": "b" * 40, "dir": "example/mas36", "count": 2}
        recorded = [{**s, "head": "c" * 40, "dir": "example/mas37"}, {**s, "dir": "example/mas35"}]
        text = self.annotated_series([s], recorded)
        self.assertIn("补丁系列 patches/example/mas35 = 基准 + 2 个提交", text)
        self.assertNotIn("patches/example/mas36", text)
        self.assertNotIn("patches/example/mas37", text)

    def test_annotated_manifest_uses_new_directory(self):
        s = {"repo": "external/example", "base": "a" * 40, "head": "b" * 40, "dir": "example/mas36", "count": 3}
        # Neither a different base nor a different repository identifies this series, even with the same HEAD.
        recorded = [{**s, "base": "c" * 40, "dir": "example/mas35"},
                    {**s, "repo": "external/other", "dir": "other/mas35"}]
        text = self.annotated_series([s], recorded)
        self.assertIn("补丁系列 patches/example/mas36 = 基准 + 3 个提交", text)

    def test_annotated_manifest_mixed_directories_match_series_json(self):
        series = [{"repo": f"external/{name}", "base": "a" * 40, "head": head * 40,
                   "dir": name + "/mas36", "count": 1} for name, head in [("one", "b"), ("two", "c"), ("three", "d")]]
        recorded = [{**s, "dir": directory} for s, directory in
                    zip(series, ["one/mas36", "two/mas35", "three/module-version22"])]
        text = self.annotated_series(series, recorded)
        comments = dict(re.findall(r"<!-- (\S+)：AOSP 基准 [0-9a-f]{40}，补丁系列 patches/(\S+) =", text))
        self.assertEqual(comments, {s["repo"]: s["dir"] for s in recorded})

    def test_sources_uses_release_checkout_patch_directories(self):
        root = self.folder()
        tools, repo, baseline, out = [root / name for name in ["tools", "pub", "baseline", "out"]]
        s = {"repo": "external/example", "base": "a" * 40, "head": "b" * 40, "dir": "example/mas36", "count": 1}
        release.save(tools / "patches/series.json", [{**s, "dir": "example/mas34"}])
        release.save(repo / "patches/series.json", [{**s, "dir": "example/mas35"}])
        # this build's own series come from the export log; patches/series.json is the checkout's, every version
        release.save(out / "logs/patch-series.json", [{**s, "tree": "c" * 40, "trees": ["c" * 40], "authors": [], "path": "patches/" + s["dir"]}])
        release.save(out / "patches/series.json", [{**s, "dir": "example/mas33"}, {**s, "dir": "example/mas35"}])
        template = (f'<!-- mas-30 emulator 37.2.10 2026-10-01 生成 -->\n<manifest>\n'
                    f'  <!-- {s["repo"]}：AOSP 基准 {s["base"]}，本地分支 old = 基准 + 1 个提交，HEAD {s["head"]} -->\n'
                    f'  <project path="{s["repo"]}" revision="{s["base"]}"/>\n</manifest>\n')
        manifest = root / "manifest-mas30.xml"
        manifest.write_text(template, encoding="utf-8")
        expected = ET.fromstring(template)
        expected.find("project").set("revision", s["head"])
        release.save(out / "snapshot.json", {"build": "mas36", "version": "0.36.0", "upstream": "37.2.10", "series": [s],
                                             "manifest_xml": ET.tostring(expected, encoding="unicode"),
                                             "own": {"modavd": {"repo": str(repo)},
                                                     "community_flutter": {"repo": "ModAVD/ModAVD-FlutterUI", "tag": "v1-beta",
                                                                           "zip": "flutter.zip", "zip_sha256": "9" * 64}}})
        (tools / "config").mkdir()
        (tools / "config/source-projects.txt").write_text("", encoding="utf-8")
        (baseline / "source").mkdir(parents=True)
        (baseline / "source/manifest-aosp-base.xml").write_text(template, encoding="utf-8")
        (baseline / "source/SOURCES.txt").write_text("sources\n", encoding="utf-8")
        payload = baseline / "source/unchanged.tar.xz"
        payload.write_bytes(b"unchanged source archive")
        sums = release.sha(payload) + "  unchanged.tar.xz\n"
        (tools / "config/mas30.SHA256SUMS.txt").write_text(sums, encoding="utf-8")
        (baseline / "SHA256SUMS-sources.txt").write_text(sums, encoding="utf-8")
        with (mock.patch.object(release, "REPO", tools), mock.patch.object(release, "HERE", tools),
              mock.patch.object(release, "MANIFEST_MAS30", manifest),
              mock.patch.object(release, "own_sources", return_value={"action": "reused"}),
              mock.patch.object(release, "own_sources_text", return_value="")):
            release.sources(SimpleNamespace(output=str(out), baseline=str(baseline)))
        sources = (out / "source/SOURCES.txt").read_text(encoding="utf-8")
        for part in ("ModAVD/ModAVD-FlutterUI/tree/v1-beta", "ModAVD-FlutterUI(beta).exe, ui/flutter/", "only in the -full package",
                     "flutter.zip", "9" * 64):
            self.assertIn(part, sources)
        for name, revision in [("manifest-mas36.xml", s["head"]), ("manifest-aosp-base.xml", s["base"])]:
            text = (out / "source" / name).read_text(encoding="utf-8")
            self.assertIn("补丁系列 patches/example/mas35 =", text)
            self.assertNotIn("patches/example/mas34", text)
            self.assertNotIn("patches/example/mas36", text)
            self.assertEqual(ET.fromstring(text).find("project").get("revision"), revision)
        self.assertEqual(release.sha(out / "source/unchanged.tar.xz"), release.sha(payload))


    def test_annotated_manifest_classic_release(self):
        root = self.folder()
        published = release.REPO / "manifests/manifest-0.53.0.xml"
        expected = ET.fromstring(published.read_bytes())
        revisions = {p.get("path"): p.get("revision") for p in expected.findall("project")}
        recorded = release.load(release.REPO / "patches/series.json")
        # Reconstruct the committed build input. snapshot_data gives every series the current build's directory.
        series = []
        for s in release.load(PUBREL / "config/mas30.json")["series"]:
            actual = next(r for r in recorded if (r["repo"], r["base"], r["head"]) ==
                          (s["repo"], s["base"], revisions[s["repo"]]))
            series.append({**actual, "dir": s["dir"].split("/")[0] + "/0.53.0"})
        tracked = [published, release.REPO / "patches/series.json"]
        tracked += sorted((release.REPO / "release").glob("0.53.0.*"))
        patches = []
        for s in series:
            actual = next(r for r in recorded if (r["repo"], r["base"], r["head"]) == (s["repo"], s["base"], s["head"]))
            files = sorted((release.REPO / "patches" / actual["dir"]).glob("*.patch"))
            self.assertEqual(len(files), s["count"])
            patches += files
        tracked += patches
        before = {str(p): release.sha(p) for p in tracked}
        template = release.MANIFEST_MAS30.read_text(encoding="utf-8")
        base = ET.fromstring(published.read_bytes())
        for p in base.findall("project"):
            for s in series:
                if p.get("path") == s["repo"]:
                    p.set("revision", s["base"])
        manifests = [("manifest-0.53.0.xml", expected), ("manifest-aosp-base.xml", base)]
        directories = {s["repo"]: s["dir"] for s in recorded if any(
            (s["repo"], s["base"], s["head"]) == (r["repo"], r["base"], r["head"]) for r in series)}
        self.assertEqual(directories, {"external/qemu": "qemu/0.53.0", "hardware/google/gfxstream": "gfxstream/0.53.0",
                                       "external/crashpad": "crashpad/module-version22"})
        for name, tree in manifests:
            text = release.annotated_manifest(template, tree, "0.53.0", series, "37.2.10", recorded)
            (root / name).write_text(text, encoding="utf-8")
            comments = dict(re.findall(r"<!-- (\S+)：AOSP 基准 [0-9a-f]{40}，补丁系列 patches/(\S+) =", text))
            self.assertEqual(comments, directories)
            for directory in comments.values():
                self.assertTrue((release.REPO / "patches" / directory).is_dir(), directory)
            self.assertEqual(release.manifest_shape(ET.fromstring(text)), release.manifest_shape(tree))
            if name == published.name:
                normalize = lambda value: re.sub(r"\d{4}-\d{2}-\d{2}(?= 生成)|(?<=补丁系列 patches/)\S+", "", value)
                self.assertEqual(normalize(text), normalize(published.read_text(encoding="utf-8")))
        self.assertEqual({str(p): release.sha(p) for p in tracked}, before)
        release.save(root / "comparison.json", {"directories": directories, "patches_unchanged": len(patches),
                                               "published_files_unchanged": len(tracked) - len(patches),
                                               "project_revisions_unchanged": len(revisions),
                                               "published_manifest_sha256": release.sha(published),
                                               "regenerated_sha256": {name: release.sha(root / name) for name, _ in manifests}})

    def test_patch_export_keeps_only_noreply_contributors(self):
        # A non-ASCII name makes format-patch fold the encoded From: header over several lines.
        contributor = "贡献者" * 5 + " Example <12345+example-user@users.noreply.github.com>"
        for author in [checks.MAINTAINER, contributor, "B <b@users.noreply.github.com>"]:
            self.assertTrue(checks.author_allowed(author), author)
        for author in ["B <b@example.com>", "worker <w@localhost>", "B <1+b@users.noreply.github.com.example>",
                       "<1+b@users.noreply.github.com>", "B\n <1+b@users.noreply.github.com>"]:
            self.assertFalse(checks.author_allowed(author), author)
        root = self.folder()
        repo = root / "src"
        repo.mkdir()
        git = lambda *a: release.git(repo, *a)
        git("init", "-q")
        git("config", "user.name", "本地" * 20)
        git("config", "user.email", "worker@localhost")
        for n, (message, author) in enumerate([("base", None),
                                               ("local change\n\nDetails.\nFrom: a body line\n\nCo-authored-by: S <s@example.com>", None),
                                               ("outside fix", contributor)]):
            (repo / "f.txt").write_text(f"{n}\n", encoding="utf-8")
            git("add", "f.txt")
            git("commit", "-q", "-m", message, *(["--author", author] if author else []))
            if n == 0:
                base = git("rev-parse", "HEAD")
        out = root / "out"
        release.save(out / "snapshot.json", {"build": "mas37", "series": [
            {"repo": "src", "dir": "test/one", "base": base, "head": git("rev-parse", "HEAD"), "upstream": "platform/test"}]})
        args = SimpleNamespace(output=str(out), emu_src=str(root))
        release.export_patches(args)
        release.replay(args)
        self.assertEqual(release.load(out / "logs/patch-series.json")[0]["authors"], [checks.MAINTAINER, contributor])
        self.assertEqual(release.load(out / "logs/patch-replay.json")[0]["authors"], sorted([checks.MAINTAINER, contributor]))
        self.assertNotIn("authors", release.load(out / "patches/series.json")[0])
        local, outside = [p.read_bytes() for p in sorted((out / "patches/test/one").glob("*.patch"))]
        self.assertIn(b"\nFrom: " + checks.MAINTAINER.encode() + b"\n", local)
        self.assertNotIn(b"localhost", local)
        self.assertNotIn(b"=?UTF-8?", local.split(b"\n\n", 1)[0])
        self.assertNotIn(b"Co-authored-by", local)
        self.assertIn(b"\nFrom: a body line\n", local)
        self.assertIn(b"<12345+example-user@users.noreply.github.com>", outside)
        # git am would publish a name over 60 bytes as the bare address: refuse before exporting.
        git("commit", "-q", "--amend", "--no-edit", "--author", "贡献者" * 6 + " Example <12345+example-user@users.noreply.github.com>")
        release.save(root / "out2/snapshot.json", {"build": "mas37", "series": [
            {"repo": "src", "dir": "test/one", "base": base, "head": git("rev-parse", "HEAD"), "upstream": "platform/test"}]})
        with self.assertRaises(ValueError):
            release.export_patches(SimpleNamespace(output=str(root / "out2"), emu_src=str(root)))

    def test_patch_export_keeps_upstream_cherry_pick_authors(self):
        upstream = "Upstream Dev <dev@example.org>"
        pick = "(cherry picked from commit " + "a" * 40 + ")"
        self.assertTrue(checks.author_allowed(upstream, f"upstream fix\n\nChange-Id: I1\n{pick}\n"))
        for author, message in [(upstream, None), (upstream, "manual port\n"),
                                (upstream, "x\n\n(cherry picked from commit abc)\n"), (upstream, f"x\n\nsee {pick}\n"),
                                ("Upstream Dev <dev@localhost>", f"x\n\n{pick}\n"), ("U <dev@example.org>", f"x\n\n{pick}\n"),
                                ("<dev@example.org>", f"x\n\n{pick}\n"), ("A <b@c.d> <e@f.g>", f"x\n\n{pick}\n")]:
            self.assertFalse(checks.author_allowed(author, message), (author, message))
        entry = lambda author, message: f"{author}\x00{message}\x01\n"
        self.assertTrue(checks.commits_allowed(entry(upstream, f"fix\n\n{pick}\n") + entry(checks.MAINTAINER, "local\n")))
        self.assertFalse(checks.commits_allowed(entry(upstream, "fix\n") + entry(checks.MAINTAINER, f"local\n\n{pick}\n")))
        self.assertFalse(checks.commits_allowed(entry(checks.MAINTAINER, "local\n\nCo-authored-by: S <s@example.com>\n")))
        root = self.folder()
        repo = root / "src"
        repo.mkdir()
        git = lambda *a: release.git(repo, *a)
        git("init", "-q")
        git("config", "user.name", "Local Worker")
        git("config", "user.email", "worker@localhost")
        commits = [("base", None),
                   (f"upstream fix\n\nChange-Id: I1\n{pick}", upstream),           # someone else's, picked: kept
                   (f"own change taken from another branch\n\n{pick}", None),     # the maintainer's own pick: IDENTITY
                   ("upstream fix ported by hand", upstream)]                      # no pick line: IDENTITY
        for n, (message, author) in enumerate(commits):
            (repo / "f.txt").write_text(f"{n}\n", encoding="utf-8")
            git("add", "f.txt")
            git("commit", "-q", "-m", message, *(["--author", author] if author else []))
            if n == 0:
                base = git("rev-parse", "HEAD")
        out = root / "out"
        release.save(out / "snapshot.json", {"build": "mas38", "series": [
            {"repo": "src", "dir": "test/one", "base": base, "head": git("rev-parse", "HEAD"), "upstream": "platform/test"}]})
        args = SimpleNamespace(output=str(out), emu_src=str(root))
        release.export_patches(args)
        release.replay(args)
        self.assertEqual(release.load(out / "logs/patch-series.json")[0]["authors"],
                         [upstream, checks.MAINTAINER, checks.MAINTAINER])
        self.assertEqual(release.load(out / "logs/patch-replay.json")[0]["authors"], sorted([checks.MAINTAINER, upstream]))
        picked, own, ported = [p.read_bytes() for p in sorted((out / "patches/test/one").glob("*.patch"))]
        self.assertIn(b"\nFrom: " + upstream.encode() + b"\n", picked)
        for data in (own, ported):
            self.assertIn(b"\nFrom: " + checks.MAINTAINER.encode() + b"\n", data)
            self.assertNotIn(b"localhost", data.split(b"\n\n", 1)[0])
        self.assertNotIn(b"dev@example.org", ported)
        # The replay checks each author against its own message: the hand port under the upstream author fails,
        # even when the recorded author list agrees.
        log = release.load(out / "logs/patch-series.json")
        log[0]["authors"][2] = upstream
        release.save(out / "logs/patch-series.json", log)
        ported_path = sorted((out / "patches/test/one").glob("*.patch"))[2]
        ported_path.write_bytes(ported.replace(b"\nFrom: " + checks.MAINTAINER.encode() + b"\n", b"\nFrom: " + upstream.encode() + b"\n"))
        # Move the first replay aside: git leaves its objects read-only, which rmtree cannot delete on Windows.
        (out / "work/replay").rename(out / "work/replay-first")
        with self.assertRaises(ValueError):
            release.replay(args)
        # An upstream author git am would mangle, or one with a local address, stops the export.
        for bad in ["dev@example.org <dev@example.org>", "Upstream Dev <dev@localhost>"]:
            git("commit", "-q", "--amend", "--no-edit", "--author", bad)
            git("commit", "-q", "--amend", "-m", f"upstream fix ported by hand\n\n{pick}")
            dest = root / ("out-" + hashlib.sha256(bad.encode()).hexdigest()[:8])
            release.save(dest / "snapshot.json", {"build": "mas38", "series": [
                {"repo": "src", "dir": "test/one", "base": base, "head": git("rev-parse", "HEAD"), "upstream": "platform/test"}]})
            with self.assertRaises(ValueError):
                release.export_patches(SimpleNamespace(output=str(dest), emu_src=str(root)))

    def published_checkout(self, root):
        """Two source repositories and a release checkout that published them as 0.38.0: one/mas38 (2 patches) and
        two/v22 (1 patch). Returns (snapshot series for a mas39 build, checkout); one gets a third commit, two stays."""
        commits = {"one": ["base", "fix a", "fix b"], "two": ["base", "fix c"]}
        bases = {}
        for name, messages in commits.items():
            for n, message in enumerate(messages):
                self.commit_patch(root / name, f"{name}.txt", f"{n}\n", message, checks.MAINTAINER)
                if n == 0:
                    bases[name] = release.git(root / name, "rev-parse", "HEAD")
        series = lambda dirs: [{"repo": name, "dir": dirs[name], "base": bases[name], "head": release.git(root / name, "rev-parse", "HEAD"),
                                "upstream": f"platform/{name}"} for name in commits]
        out38 = root / "out38"
        release.save(out38 / "snapshot.json", {"build": "mas38", "series": series({"one": "one/mas38", "two": "two/mas38"})})
        release.export_patches(SimpleNamespace(output=str(out38), emu_src=str(root)))
        published = release.load(out38 / "patches/series.json")
        published[1]["dir"] = "two/v22"
        rows = "\n".join(f"| `{s['dir']}` | `{s['upstream']}` | `{s['base']}` | {s['count']} | `{s['head']}` | Apache-2.0 |" for s in published)
        base_md = ("# ModAVD 补丁\n\n各版本用的目录：\n\n| 版本 | one | two |\n| --- | --- | --- |\n"
                   "| 0.38.0（`Pkg.BuildId=mas-38`） | one/mas38 | two/v22 |\n\n"
                   "| 目录 | AOSP 仓库 | 基准（AOSP 公开提交） | 补丁数 | 回放后的树 = 编译时分支头 | 许可证 |\n"
                   "| --- | --- | --- | --- | --- | --- |\n" + rows + "\n\n"
                   "- `one/mas38` 的 0001–0002 是 mas-38 的。\n- 其余说明。\n\n## 许可证\n\n正文。\n")
        files = {"README.md": b"# ModAVD\n", "patches/BASE.md": base_md.encode(),
                 "patches/series.json": (json.dumps(published, ensure_ascii=False, indent=2) + "\n").encode()}
        for old, new in [("one/mas38", "one/mas38"), ("two/mas38", "two/v22")]:
            for p in sorted((out38 / "patches" / old).glob("*.patch")):
                files[f"patches/{new}/{p.name}"] = p.read_bytes()
        self.commit_files(root / "pub", files)
        self.commit_patch(root / "one", "one.txt", "3\n", "fix d", checks.MAINTAINER)
        return series({"one": "one/mas39", "two": "two/mas39"}), root / "pub"

    def export_into(self, root, name, series, checkout, version="0.39.0"):
        out = root / name
        release.save(out / "snapshot.json", {"build": "mas39", "version": version, "series": series,
                                             "own": {"modavd": {"repo": str(checkout)}}})
        release.export_patches(SimpleNamespace(output=str(out), emu_src=str(root)))
        return out

    def test_patch_records_add_to_the_published_ones(self):
        """0.38.0: the release commit took the export's own short BASE.md and series.json, which dropped every older
        row and the license section, and exported the unchanged Crashpad series again as crashpad/mas38."""
        root = self.folder()
        series, checkout = self.published_checkout(root)
        published = release.load(checkout / "patches/series.json")
        before = (checkout / "patches/BASE.md").read_text(encoding="utf-8")
        out = self.export_into(root, "out", series, checkout)
        records = release.load(out / "patches/series.json")
        self.assertEqual([s["dir"] for s in records], ["one/mas39", "one/mas38", "two/v22"])
        self.assertEqual(records[1:], published)
        self.assertEqual((records[0]["count"], records[0]["head"]), (3, series[0]["head"]))
        self.assertNotIn("path", records[0])
        self.assertEqual(release.load(out / "logs/patch-dirs.json"),
                         {"one": {"dir": "one/mas39", "new": True}, "two": {"dir": "two/v22", "new": False}})
        # only the new directory is left to copy; the unchanged series was exported for the replay, elsewhere
        self.assertEqual(sorted(p.relative_to(out / "patches").as_posix() for p in (out / "patches").rglob("*") if p.is_dir()),
                         ["one", "one/mas39"])
        self.assertEqual(len(list((out / "work/patches-reused/two/mas39").glob("*.patch"))), 1)
        log = release.load(out / "logs/patch-series.json")
        self.assertEqual([s["path"] for s in log], ["patches/one/mas39", "work/patches-reused/two/mas39"])
        text = (out / "patches/BASE.md").read_text(encoding="utf-8")
        lines = text.split("\n")
        # nothing published is lost or moved: the old text is the new one with lines added
        remaining = iter(lines)
        self.assertTrue(all(line in remaining for line in before.split("\n")))
        self.assertEqual(lines[lines.index("| --- | --- | --- |") + 1], "| 0.39.0（`Pkg.BuildId=mas-39`） | one/mas39 | two/v22 |")
        row = next(i for i, line in enumerate(lines) if line.startswith("| `one/mas39` |"))
        self.assertTrue(lines[row + 1].startswith("| `one/mas38` |"))
        self.assertIn(release.PLACEHOLDER, lines[row])
        self.assertIn("- `one/mas39` 的 0001–0002 与 `one/mas38` 是同一批提交（补丁文件头里的序号不同），0003–0003 是 mas-39 新增的："
                      + release.PLACEHOLDER, text)
        self.assertIn("- 0.39.0 的 two 补丁和已发布的 `two/v22` 是同一批提交（基准、分支头都相同），沿用这个目录", text)
        self.assertLess(text.index("- `one/mas39` 的"), text.index("- `one/mas38` 的"))
        for s in records:
            checks.check_base_row(text, s)
        # the public check refuses it until the new rows are filled in
        (root / "filled/patches").mkdir(parents=True)
        (root / "filled/patches/BASE.md").write_text(text, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, release.PLACEHOLDER):
            checks.check_base(root / "filled")
        (root / "filled/patches/BASE.md").write_text(text.replace(release.PLACEHOLDER, "Apache-2.0"), encoding="utf-8")
        checks.check_base(root / "filled")
        # the release commit took them; running again on that adds nothing
        files = {"patches/BASE.md": text.replace(release.PLACEHOLDER, "已填").encode(),
                 "patches/series.json": (out / "patches/series.json").read_bytes()}
        for p in sorted((out / "patches/one/mas39").glob("*.patch")):
            files[f"patches/one/mas39/{p.name}"] = p.read_bytes()
        self.commit_files(checkout, files)
        again = self.export_into(root, "again", series, checkout)
        self.assertEqual(release.load(again / "patches/series.json"), records)
        self.assertEqual((again / "patches/BASE.md").read_text(encoding="utf-8"), text.replace(release.PLACEHOLDER, "已填"))
        self.assertEqual(release.load(again / "logs/patch-dirs.json"),
                         {"one": {"dir": "one/mas39", "new": False}, "two": {"dir": "two/v22", "new": False}})
        # a repack of the same build only names its version in that row
        repack = self.export_into(root, "repack", series, checkout, "0.39.1")
        repacked = (repack / "patches/BASE.md").read_text(encoding="utf-8")
        self.assertIn("| 0.39.0（`Pkg.BuildId=mas-39`；0.39.1 相同） | one/mas39 | two/v22 |", repacked)
        self.assertEqual(repacked.replace("；0.39.1 相同", ""), (again / "patches/BASE.md").read_text(encoding="utf-8"))
        self.assertEqual(release.load(repack / "patches/series.json"), records)
        # since 0.41 a version of its own can ship a published build (0.41.0 on mas-40): the row is found by the
        # build, not by the middle of the version, and only names the version
        later = self.export_into(root, "later", series, checkout, "0.41.0")
        text_later = (later / "patches/BASE.md").read_text(encoding="utf-8")
        self.assertIn("| 0.39.0（`Pkg.BuildId=mas-39`；0.41.0 相同） | one/mas39 | two/v22 |", text_later)
        self.assertEqual(text_later.replace("；0.41.0 相同", ""), (again / "patches/BASE.md").read_text(encoding="utf-8"))
        self.assertEqual(release.load(later / "logs/patch-dirs.json"),
                         {"one": {"dir": "one/mas39", "new": False}, "two": {"dir": "two/v22", "new": False}})
        # the version is matched whole: 0.39.1 is not named by 0.39.10, and 0.39.0 by itself adds nothing
        self.commit_files(checkout, {"patches/BASE.md": text_later.replace("；0.41.0 相同", "；0.39.10 相同").encode()})
        self.assertIn("；0.39.10 相同；0.39.1 相同）", (self.export_into(root, "whole", series, checkout, "0.39.1")
                                                      / "patches/BASE.md").read_text(encoding="utf-8"))
        self.assertNotIn("0.39.0 相同", (self.export_into(root, "same", series, checkout, "0.39.0")
                                       / "patches/BASE.md").read_text(encoding="utf-8"))

    def test_reexport_unpublished_candidate(self):
        root = self.folder()
        checkout, src = root / "release", root / "src"
        version, earlier = "0.53.0", "0.51.0"
        title = f"发版：ModAVD {version} 补丁系列和发版文件"
        metadata = ("patches/BASE.md", "patches/series.json")
        self.commit_files(checkout, {"README.md": b"ModAVD\n", ".gitattributes": b"*.patch -text\n"})
        # This fixture also exercises ordinary git commits (revert and the tool's forward commit),
        # so supply an identity in this temporary checkout rather than using global Git config.
        release.git(checkout, "config", "user.name", "Test")
        release.git(checkout, "config", "user.email", "test@example.com")
        release.git(checkout, "checkout", "-q", "-b", f"release-prep/{version}")
        current = []
        for repo in release.AOSP_REPOS:
            group = repo.rsplit("/", 1)[1]
            self.commit_files(src / repo, {"a": b"base\n"}, message="upstream " + group)
            base = release.git(src / repo, "rev-parse", "HEAD")
            self.commit_files(src / repo, {"a": b"shipped\n"}, message="not this version")
            current.append({"repo": repo, "dir": group + "/" + earlier, "upstream": "platform/" + repo, "base": base,
                            "head": release.git(src / repo, "rev-parse", "HEAD")})

        def snapshot(series, build=version, owner=True):
            xml = "".join(f'<project path="{s["repo"]}" revision="{s["head"]}"/>' for s in series)
            return {"build": build, "version": build, "series": series, "manifest_xml": f"<manifest>{xml}</manifest>",
                    **({"own": {"modavd": {"repo": str(checkout)}}} if owner else {})}

        def export(name, data):
            out = root / name
            release.save(out / "snapshot.json", data)
            release.export_patches(SimpleNamespace(output=out, emu_src=src))
            return out

        def record(out, message):
            files = {f: (out / f).read_bytes() for f in metadata}
            files.update({p.relative_to(out).as_posix(): p.read_bytes() for p in (out / "patches").rglob("*.patch")})
            self.commit_files(checkout, files, message=message)

        shipped = export("shipped", snapshot(current, earlier, owner=False))
        published = release.load(shipped / metadata[1])
        # Include the directory notes and unrelated new-engine section of BASE.md, not just series.json.
        base_md = ("# BASE\n\n| 版本 | qemu | gfxstream | Crashpad |\n| --- | --- | --- | --- |\n"
                   f"| {earlier}（§Pkg.BuildId={earlier}§） | qemu/{earlier} | gfxstream/{earlier} | crashpad/{earlier} |\n\n"
                   "| 目录 | AOSP 仓库 | 基准 | 补丁数 | 平台 | 原分支头 | 许可证 |\n| --- | --- | --- | --- | --- | --- | --- |\n"
                   + "\n".join(f"| §{s['dir']}§ | §{s['upstream']}§ | §{s['base']}§ | {s['count']} | all | §{s['head']}§ | license |"
                               for s in published)
                   + f"\n\n- §qemu/{earlier}§ 的已发布记录。\n\n## 新一代引擎\n\nKeep this section.\n").replace("§", chr(96))
        (shipped / metadata[0]).write_text(base_md, encoding="utf-8", newline="\n")
        record(shipped, "published baseline")
        upstream = f"refs/remotes/upstream/release/{version.rsplit('.', 1)[0]}"
        release.git(checkout, "update-ref", upstream, "HEAD")
        for r in release.AOSP_REPOS[:2]:
            self.commit_files(src / r, {"a": b"first candidate\n"}, message="first candidate")
        candidate_series = [{**s, "dir": s["dir"].replace(earlier, version),
                             "head": release.git(src / s["repo"], "rev-parse", "HEAD")} for s in current]
        first = export("first", snapshot(candidate_series))
        path = first / metadata[0]
        path.write_text(path.read_text(encoding="utf-8").replace(release.PLACEHOLDER, "已核旧候选资料"),
                        encoding="utf-8", newline="\n")
        # A first export records qemu + gfxstream but reuses crashpad. Later non-export changes must survive.
        record(first, title)
        candidate = release.git(checkout, "rev-parse", "HEAD")
        candidate_dir = f"patches/qemu/{version}"
        self.assertTrue((checkout / candidate_dir).is_dir())
        self.commit_files(checkout, {"release/0.53.0.md": b"notes edited on the release branch\n",
                                    "incoming/merged/README.md": b"keep\n"}, message=title)
        before = release.git(checkout, "rev-parse", "HEAD")

        def prepare(series):
            path = root / "sdk.json"
            release.save(path, snapshot(series))
            return release.reexport_candidate(SimpleNamespace(repository=checkout, build=version, version=version,
                                                               snapshot=path))

        prepare(candidate_series)  # same SDK revisions: don't create a restoration commit
        self.assertEqual(release.git(checkout, "rev-parse", "HEAD"), before)
        qemu = release.AOSP_REPOS[0]
        self.commit_files(src / qemu, {"a": b"recompiled candidate\n"}, message="new upstream fix")
        rebuilt = [{**s, "head": release.git(src / s["repo"], "rev-parse", "HEAD")} for s in candidate_series]
        with self.assertRaisesRegex(ValueError, "already in series.json"):
            export("stale", snapshot(rebuilt))
        # A published candidate or an upstream directory can't be withdrawn, even if the package version matches.
        release.git(checkout, "tag", "v" + version)
        with self.assertRaisesRegex(ValueError, "published or reused"):
            prepare(rebuilt)
        release.git(checkout, "tag", "-d", "v" + version)
        release.git(checkout, "update-ref", upstream, candidate)
        with self.assertRaisesRegex(ValueError, "already on"):
            prepare(rebuilt)
        release.git(checkout, "update-ref", upstream, "HEAD~2")
        # Refuse local additions without changing metadata, index, or history.
        dirty = checkout / "manual-note.txt"
        dirty.write_text("not a release file", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "requires a clean"):
            prepare(rebuilt)
        self.assertEqual(release.git(checkout, "rev-parse", "HEAD"), before)
        self.assertTrue(dirty.is_file() and (checkout / candidate_dir).is_dir())
        dirty.unlink()
        # A committed edit in the old range makes the reverse patch refuse rather than discarding it.
        old_text = (checkout / metadata[0]).read_text(encoding="utf-8")
        changed_text = old_text.replace("已核旧候选资料", "单独手改的说明", 1)
        self.assertNotEqual(changed_text, old_text)
        self.commit_files(checkout, {metadata[0]: changed_text.encode()}, message="edit the old candidate range")
        edited = release.git(checkout, "rev-parse", "HEAD")
        with self.assertRaisesRegex(ValueError, "overlaps newer patch metadata"):
            prepare(rebuilt)
        self.assertEqual(release.git(checkout, "rev-parse", "HEAD"), edited)
        self.assertFalse(release.changed(checkout))
        self.assertEqual((checkout / metadata[0]).read_text(encoding="utf-8"), changed_text)
        release.git(checkout, "revert", "--no-edit", "HEAD")
        before = release.git(checkout, "rev-parse", "HEAD")

        # Reject the commit after the reverse apply has removed the candidate patches.
        hook = root / "hooks/pre-commit"
        hook.parent.mkdir()
        hook.write_bytes(b"#!/bin/sh\ngit diff --cached --quiet || echo 'reject staged withdrawal' >&2\nexit 1\n")
        hook.chmod(0o755)
        release.git(checkout, "config", "core.hooksPath", str(hook.parent))
        with self.assertRaisesRegex(RuntimeError, f"restored index and worktree to {before}: .*reject staged withdrawal"):
            prepare(rebuilt)
        hook.unlink()
        self.assertEqual(release.git(checkout, "rev-parse", "HEAD"), before)
        self.assertFalse(release.changed(checkout))
        self.assertTrue((checkout / candidate_dir).is_dir())

        prepare(rebuilt)
        restored = release.git(checkout, "rev-parse", "HEAD")
        self.assertEqual(release.git(checkout, "rev-parse", "HEAD^"), before)
        self.assertFalse((checkout / candidate_dir).exists())
        self.assertEqual(release.load(checkout / metadata[1]), published)
        self.assertEqual((checkout / metadata[0]).read_text(encoding="utf-8"), base_md)
        self.assertTrue((checkout / "release/0.53.0.md").is_file() and (checkout / "incoming/merged/README.md").is_file())
        self.assertFalse(release.changed(checkout))
        prepare(rebuilt)
        self.assertEqual(release.git(checkout, "rev-parse", "HEAD"), restored)

        again = export("new", snapshot(rebuilt))
        rows = release.load(again / metadata[1])
        self.assertEqual(rows[0]["head"], rebuilt[0]["head"])
        self.assertEqual(rows[0]["count"], 3)
        self.assertEqual(rows[2:], published)
        new_md = (again / metadata[0]).read_text(encoding="utf-8")
        self.assertIn(release.PLACEHOLDER, new_md)
        self.assertNotIn("已核旧候选资料", new_md)
        self.assertIn("Keep this section.", new_md)
        self.assertTrue((again / candidate_dir).is_dir())

        # Only Crashpad changes this time. The previous candidate reused its published directory.
        record(again, title)
        before = release.git(checkout, "rev-parse", "HEAD")
        crashpad = "external/crashpad"
        self.assertEqual(release.load(again / "logs/patch-dirs.json")[crashpad],
                         {"dir": f"crashpad/{earlier}", "new": False})
        self.commit_files(src / crashpad, {"a": b"crashpad fix\n"}, message="fix crashpad")
        fixed = [dict(s, head=release.git(src / crashpad, "rev-parse", "HEAD")) if s["repo"] == crashpad else s
                 for s in rebuilt]
        with self.assertRaisesRegex(ValueError, "the row for .* names"):
            export("stale-crashpad", snapshot(fixed))
        prepare(fixed)
        self.assertEqual(release.git(checkout, "rev-parse", "HEAD^"), before)
        self.assertEqual(release.git(checkout, "diff", "--name-only", upstream, "HEAD", "--", "patches"), "")
        updated = export("new-crashpad", snapshot(fixed))
        self.assertEqual(release.load(updated / "logs/patch-dirs.json")[crashpad],
                         {"dir": f"crashpad/{version}", "new": True})
        self.assertEqual(release.load(updated / metadata[1])[3:], published)
        record(updated, title)
        head = release.git(checkout, "rev-parse", "HEAD")
        prepare(fixed)
        self.assertEqual(release.git(checkout, "rev-parse", "HEAD"), head)
        self.assertFalse(release.changed(checkout))

    def test_patch_records_update_the_qemu_license_section(self):
        """A new qemu series that continues the previous one: the license section's list of commits and the replay
        example follow (0.38.0 did both by hand)."""
        old = {"repo": "external/qemu", "upstream": "platform/external/qemu", "base": "a" * 40, "head": "b" * 40,
               "dir": "qemu/mas38", "count": 2, "tree": "c" * 40}
        s = {**old, "head": "d" * 40, "dir": "qemu/mas39", "count": 3, "tree": "e" * 40, "trees": [], "authors": [], "path": "patches/qemu/mas39"}
        base_md = ("| 版本 | qemu |\n| --- | --- |\n| 0.38.0（`Pkg.BuildId=mas-38`） | qemu/mas38 |\n\n"
                   "| 目录 | AOSP 仓库 | 基准 | 补丁数 | 分支头 | 许可证 |\n| --- | --- | --- | --- | --- | --- |\n"
                   f"| `qemu/mas38` | `platform/external/qemu` | `{'a' * 40}` | 2 | `{'b' * 40}` | GPL-2.0 |\n\n- 说明。\n\n"
                   "## qemu 补丁的许可证\n\n这张表是按编译时提交上各文件开头的许可证声明逐个归出来的（0001–0002 按 `bbbbbbbb`）。\n\n"
                   "回放示例（以 mas-38 的 qemu 为例）：\n\n```sh\ngit checkout -b mas38 " + "a" * 40 +
                   "\ngit am --keep-cr ../patches/qemu/mas38/*.patch\n```\n")
        root = self.folder()
        with mock.patch.object(release, "leading_same", return_value=2):
            records, text, dirs = release.merge_patch_records([s], [old], base_md, root, root, "0.39.0", 39)
        self.assertIn("（0001–0002 按 `bbbbbbbb`，0003–0003 按 `dddddddd`）。", text)
        self.assertIn("回放示例（以 mas-39 的 qemu 为例）：", text)
        self.assertIn("git checkout -b mas39 " + "a" * 40 + "\ngit am --keep-cr ../patches/qemu/mas39/*.patch\n", text)
        self.assertEqual([r["dir"] for r in records], ["qemu/mas39", "qemu/mas38"])
        # a series that starts over (nothing in common with the previous one) leaves both for a person
        with mock.patch.object(release, "leading_same", return_value=0):
            _, text, _ = release.merge_patch_records([s], [old], base_md, root, root, "0.39.0", 39)
        self.assertIn("（0001–0002 按 `bbbbbbbb`）。", text)
        self.assertIn("回放示例（以 mas-38 的 qemu 为例）：", text)

    def test_patch_records_of_a_version_build(self):
        """0.42 on: the version row says Pkg.BuildId=0.42.0, the new directory is qemu/0.42.0 under the published
        qemu/mas41, and the replay example follows; a later version of the same build finds that row again."""
        old = {"repo": "external/qemu", "upstream": "platform/external/qemu", "base": "a" * 40, "head": "b" * 40,
               "dir": "qemu/mas41", "count": 2, "tree": "c" * 40}
        s = {**old, "head": "d" * 40, "dir": "qemu/0.42.0", "count": 3, "tree": "e" * 40, "trees": [], "authors": [],
             "path": "patches/qemu/0.42.0"}
        base_md = ("| 版本 | qemu |\n| --- | --- |\n| 0.41.0（`Pkg.BuildId=mas-41`；0.41.1 相同） | qemu/mas41 |\n\n"
                   "| 目录 | AOSP 仓库 | 基准 | 补丁数 | 分支头 | 许可证 |\n| --- | --- | --- | --- | --- | --- |\n"
                   f"| `qemu/mas41` | `platform/external/qemu` | `{'a' * 40}` | 2 | `{'b' * 40}` | GPL-2.0 |\n\n- 说明。\n\n"
                   "## qemu 补丁的许可证\n\n这张表是按编译时提交上各文件开头的许可证声明逐个归出来的（0001–0002 按 `bbbbbbbb`）。\n\n"
                   "回放示例（以 mas-41 的 qemu 为例）：\n\n```sh\ngit checkout -b mas41 " + "a" * 40 +
                   "\ngit am --keep-cr ../patches/qemu/mas41/*.patch\n```\n")
        root = self.folder()
        number = release.build_number("0.42")
        with mock.patch.object(release, "leading_same", return_value=2):
            records, text, dirs = release.merge_patch_records([s], [old], base_md, root, root, "0.42.0", number)
        lines = text.split("\n")
        self.assertEqual(lines[2], "| 0.42.0（`Pkg.BuildId=0.42.0`） | qemu/0.42.0 |")
        self.assertEqual(lines[3], "| 0.41.0（`Pkg.BuildId=mas-41`；0.41.1 相同） | qemu/mas41 |")
        self.assertIn("0003–0003 是 0.42.0 新增的：", text)
        self.assertIn("回放示例（以 0.42.0 的 qemu 为例）：", text)
        self.assertIn("git checkout -b 0.42.0 " + "a" * 40 + "\ngit am --keep-cr ../patches/qemu/0.42.0/*.patch\n", text)
        self.assertEqual([r["dir"] for r in records], ["qemu/0.42.0", "qemu/mas41"])
        self.assertEqual(dirs, {"external/qemu": {"dir": "qemu/0.42.0", "new": True}})
        # 0.42.1 on the same emulator: the same row, nothing new; the replay example of 0.42.0 is found again
        recorded = [{k: v for k, v in r.items()} for r in records]
        with mock.patch.object(release, "leading_same", return_value=2):
            records2, text2, dirs2 = release.merge_patch_records([s], recorded, text, root, root, "0.42.1", number)
        self.assertIn("| 0.42.0（`Pkg.BuildId=0.42.0`；0.42.1 相同） | qemu/0.42.0 |", text2)
        self.assertEqual(text2.count("Pkg.BuildId=0.42.0"), 1)
        self.assertEqual(dirs2, {"external/qemu": {"dir": "qemu/0.42.0", "new": False}})

    def test_patch_records_with_the_platform_column_and_section(self):
        """Since ModAVD/ModAVD#266 the directory table has a 平台 column and a section with a bullet list of its own
        stands between it and the notes (0.44.0 stopped on both): the new row gets the 平台 cell, and the notes go to
        the top of the notes list, not to the section's list."""
        old = {"repo": "external/qemu", "upstream": "platform/external/qemu", "base": "a" * 40, "head": "b" * 40,
               "dir": "qemu/0.43.0", "count": 2, "tree": "c" * 40, "platforms": [["windows"], ["all"]]}
        s = {**old, "head": "d" * 40, "dir": "qemu/0.44.0", "count": 3, "tree": "e" * 40,
             "platforms": [["windows"], ["all"], ["macos"]], "trees": [], "authors": [], "path": "patches/qemu/0.44.0"}
        section = ("## 平台判断和待实测\n\n补丁平台按实际改动的文件标注。\n\n以下判断仍需实测：\n"
                   "- QEMU 的 0001（某项）：要测。\n- gfxstream 中涉及 Vulkan 的补丁先按 `all` 记录。\n\n以后的补丁照现有习惯标平台。\n\n")
        base_md = ("| 版本 | qemu |\n| --- | --- |\n| 0.43.0（`Pkg.BuildId=0.43.0`） | qemu/0.43.0 |\n\n"
                   "| 目录 | AOSP 仓库 | 基准 | 补丁数 | 平台 | 分支头 | 许可证 |\n| --- | --- | --- | --- | --- | --- | --- |\n"
                   f"| `qemu/0.43.0` | `platform/external/qemu` | `{'a' * 40}` | 2 | windows / all | `{'b' * 40}` | GPL-2.0 |\n\n\n"
                   + section + "- `qemu/0.43.0` 的 0001–0002 是 0.43.0 的。\n- 其余说明。\n\n## qemu 补丁的许可证\n\n正文。\n")
        root = self.folder()
        number = release.build_number("0.44")
        with mock.patch.object(release, "leading_same", return_value=2):
            records, text, dirs = release.merge_patch_records([s], [old], base_md, root, root, "0.44.0", number)
        lines = text.split("\n")
        release_cells = lambda line: [c.strip() for c in line.strip().strip("|").split("|")]
        row = next(line for line in lines if line.startswith("| `qemu/0.44.0` |"))
        self.assertEqual(len(release_cells(row)), 7)
        self.assertEqual(release_cells(row)[3:6], ["3", "windows / all / macos", "`" + "d" * 40 + "`"])
        self.assertIn(release.PLACEHOLDER, release_cells(row)[6])
        checks.check_base_row(text, records[0])
        checks.check_base_row(text, records[1])
        # the section is kept as it was, and the new note heads the notes list after it
        self.assertIn(section, text)
        note = "- `qemu/0.44.0` 的 0001–0002 与 `qemu/0.43.0` 是同一批提交"
        self.assertEqual(lines[lines.index("- `qemu/0.43.0` 的 0001–0002 是 0.43.0 的。") - 1][:len(note)], note)
        self.assertLess(text.index("以后的补丁照现有习惯标平台。"), text.index(note))
        # running again on its own output adds nothing
        with mock.patch.object(release, "leading_same", return_value=2):
            _, text2, _ = release.merge_patch_records([s], records, text, root, root, "0.44.0", number)
        self.assertEqual(text2, text)

    def test_patch_records_refuse_a_stale_directory(self):
        root = self.folder()
        series, checkout = self.published_checkout(root)
        stale = release.load(checkout / "patches/series.json")
        stale.insert(0, {**stale[0], "dir": "one/mas39", "head": "f" * 40, "count": 7})
        self.commit_files(checkout, {"patches/series.json": (json.dumps(stale, ensure_ascii=False, indent=2) + "\n").encode()})
        with self.assertRaisesRegex(ValueError, "already in series.json"):
            self.export_into(root, "out", series, checkout)
        # a published series whose base and head match but whose count or tree does not is refused too
        broken = release.load(checkout / "patches/series.json")[1:]
        broken[1]["tree"] = "0" * 40
        self.commit_files(checkout, {"patches/series.json": (json.dumps(broken, ensure_ascii=False, indent=2) + "\n").encode()})
        with self.assertRaisesRegex(ValueError, "another count or tree"):
            self.export_into(root, "out2", series, checkout)

    CONTRIBUTOR = "A Contributor <12345+example-user@users.noreply.github.com>"

    def commit_patch(self, repo, name, content, message, author):
        """Commit `content` to `name` in a fresh-or-existing repo and return that commit's format-patch bytes."""
        git = lambda *a: release.git(repo, *a)
        if not (repo / ".git").exists():
            repo.mkdir(parents=True, exist_ok=True)
            git("init", "-q")
            git("config", "user.name", "Local Worker")
            git("config", "user.email", "worker@localhost")
        (repo / name).write_text(content, encoding="utf-8")
        git("add", name)
        git("commit", "-q", "-m", message, "--author", author)
        return release.run("git", "-C", repo, "format-patch", "-1", "--stdout")

    def test_incoming_layout_and_authors(self):
        root = self.folder()
        good = self.commit_patch(root / "src", "f.txt", "1\n", "outside fix", self.CONTRIBUTOR)
        def check(files):
            repo = root / f"repo{len(list(root.glob('repo*')))}"
            for rel, data in files.items():
                (repo / rel).parent.mkdir(parents=True, exist_ok=True)
                (repo / rel).write_bytes(data)
            return checks.check_incoming(repo)
        self.assertEqual(check({"incoming/README.md": b"x", "incoming/engine/fix-a/0001-fix.patch": good,
                                "incoming/engine/fix-a/tests/probe.py": b"x"}), 1)
        self.assertEqual(check({}), 0)
        bad = [{"incoming/engine/fix-a/notes.txt": b"x"},
               {"incoming/0001-fix.patch": good},
               {"incoming/engine/fix-a/0001-fix.patch": b"not a patch"},
               {"incoming/engine/fix-a/0001-fix.patch": self.commit_patch(root / "src", "f.txt", "2\n", "local", "W <w@localhost>")},
               {"incoming/engine/fix-a/0001-fix.patch": self.commit_patch(root / "src", "f.txt", "3\n", "x\n\nCo-authored-by: S <s@example.com>", self.CONTRIBUTOR)},
               {"incoming/engine/fix-a/0001-fix.patch": self.commit_patch(root / "src", "f.txt", "4\n", "x", "名" * 21 + " <1+b@users.noreply.github.com>")}]
        for files in bad:
            with self.assertRaises(ValueError, msg=str(list(files))):
                check(files)

        # The two folders: the engine's topics and the window program's
        self.assertEqual(check({"incoming/engine/fix-a/0001-fix.patch": good, "incoming/window/fix-b/0001-fix.patch": good,
                                "incoming/window/fix-b/tests/probe.py": b"x"}), 2)
        for files, error in (({"incoming/fix-a/0001-fix.patch": good}, "incoming/engine/"),
                             ({"incoming/fix-a/tests/probe.py": b"x"}, "incoming/window/"),
                             ({"incoming/linux/fix-a/0001-fix.patch": good}, "belong here"),
                             ({"incoming/engine/fix-a/0001-fix.patch": good, "incoming/window/fix-a/0001-fix.patch": good},
                              "incoming/engine/ already has a topic of this name")):
            with self.assertRaisesRegex(ValueError, error):
                check(files)

    def test_incoming_found_in_series_and_removed(self):
        root = self.folder()
        src = root / "src"
        first = self.commit_patch(src, "f.txt", "0\n", "base", "Local Worker <worker@localhost>")
        base = release.git(src, "rev-parse", "HEAD")
        outside = self.commit_patch(src, "f.txt", "1\n", "outside fix", self.CONTRIBUTOR)
        self.commit_patch(src, "g.txt", "a\nb\nc\n", "second fix", self.CONTRIBUTOR)
        # The merged copy of "second fix" was made against other context, as if the import needed a rebase.
        rebased = self.commit_patch(root / "other", "g.txt", "z\nb\n", "second fix", self.CONTRIBUTOR)
        never = self.commit_patch(root / "other", "h.txt", "1\n", "never imported", self.CONTRIBUTOR)
        out = root / "out"
        release.save(out / "snapshot.json", {"build": "mas37", "series": [
            {"repo": "src", "dir": "test/one", "base": base, "head": release.git(src, "rev-parse", "HEAD"), "upstream": "platform/test"}]})
        release.export_patches(SimpleNamespace(output=str(out), emu_src=str(root)))
        pub = root / "pub"
        for rel, data in {"README.md": b"# ModAVD\n", "patches/BASE.md": b"x\n", "incoming/engine/fix-a/0001-fix.patch": outside,
                          "incoming/engine/fix-b/0001-fix.patch": rebased, "incoming/engine/fix-b/tests/probe.py": b"x",
                          "incoming/engine/fix-c/0001-fix.patch": never}.items():
            (pub / rel).parent.mkdir(parents=True, exist_ok=True)
            (pub / rel).write_bytes(data)
        release.git(pub, "init", "-q")
        release.git(pub, "add", "-A")
        release.git(pub, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "merged")
        args = SimpleNamespace(output=str(out), repository=str(pub), keep_incoming=[])
        with self.assertRaises(ValueError):
            release.incoming(args)
        self.assertTrue((pub / "incoming/engine/fix-a").exists())
        release.incoming(SimpleNamespace(output=str(out), repository=str(pub), keep_incoming=["engine/fix-c"]))
        log = {e["topic"]: e for e in release.load(out / "logs/incoming.json")}
        self.assertEqual((log["engine/fix-a"]["matched_by"], log["engine/fix-b"]["matched_by"]), ("patch-id", "author+subject"))
        self.assertTrue(log["engine/fix-c"]["kept"])
        self.assertEqual(release.load(out / "logs/incoming-author-subject.json"), [log["engine/fix-b"]])
        self.assertEqual([p.relative_to(pub).as_posix() for p in (pub / "incoming").glob("*/*")], ["incoming/engine/fix-c"])
        self.assertEqual(sorted(release.git(pub, "diff", "--cached", "--name-only").splitlines()),
                         ["incoming/engine/fix-a/0001-fix.patch", "incoming/engine/fix-b/0001-fix.patch", "incoming/engine/fix-b/tests/probe.py"])

    def next_incoming_fixture(self, root, *, missing=False, duplicate=False, classic_fragment=False):
        pub, src, out = root / "pub", root / "src", root / "out"
        classic = self.commit_patch(src, "classic.txt", "classic\n", "classic topic", self.CONTRIBUTOR)
        engine = self.commit_patch(src, "engine.txt", "engine\n", "engine topic", self.CONTRIBUTOR)
        window = self.commit_patch(src, "window.txt", "window\n", "window topic", self.CONTRIBUTOR)
        other = self.commit_patch(src, "other.txt", "other\n", "unselected topic", self.CONTRIBUTOR)
        goldfish = {"dir": "engine/goldfish/17124834", "repo": release.NEXT_PATCH_REPOS["goldfish"],
                    "base": "a" * 40, "tree": "b" * 40, "count": 1}
        classic_group = {"dir": "qemu/0.53.0", "repo": window_source.QEMU, "tree": "c" * 40, "count": 1}
        records = [goldfish, classic_group]
        files = {"README.md": b"# ModAVD\n", "patches/BASE.md": release.PATCH_SERIES.with_name("BASE.md").read_bytes(),
                 f"patches/{goldfish['dir']}/0001-engine.patch": engine,
                 f"patches/{classic_group['dir']}/0001-classic.patch": classic,
                 "incoming/engine/classic-only/0001-classic.patch": classic,
                 "incoming/engine/fix-engine/0001-engine.patch": engine,
                 "incoming/window/fix-window/0001-window.patch": window}
        projects = []
        for path, family in window_source.PATCH_ROOTS.items():
            group = f"window/{family}/1.0.0"
            reuse = {}
            if family == "gfxstream" and not duplicate:
                group = "gfxstream/0.53.0"
                reuse = {"reuse": {"from_release": "0.53.0", "no_new_patches": True}}
            record = {"dir": group, "repo": path, "tree": "d" * 40, "count": 1}
            records.append(record)
            projects.append({"path": path, "tree": record["tree"], "patch_group": group, **reuse})
            patch = (other if missing else window) if path == window_source.QEMU else (
                engine if duplicate and family == "gfxstream" else
                self.commit_patch(src, f"{family}.txt", "selected\n", family, self.CONTRIBUTOR))
            files[f"patches/{group}/0001-{family}.patch"] = patch
            if reuse:
                files["incoming/window/window-reuse/0001-gfxstream.patch"] = patch
        # A registered, unselected window group must never discharge an incoming requirement.
        records.append({"dir": "window/qemu/0.54.0", "repo": window_source.QEMU, "tree": "e" * 40, "count": 1})
        files["patches/window/qemu/0.54.0/0001-window.patch"] = window
        files["patches/series.json"] = json.dumps(records).encode()
        if classic_fragment:
            fragment = "changelog.d/hold-classic.fix.md"
            # Intro with only the Classic topic and its fragment; the rest of the package comes later.
            self.commit_files(pub, {"incoming/engine/classic-only/0001-classic.patch":
                                    files.pop("incoming/engine/classic-only/0001-classic.patch"),
                                    fragment: "推迟的经典修复\nDeferred Classic fix\n".encode()},
                              message="Fixture classic (#123)\n\nRefs ModAVD/ModAVD#129")
        self.commit_files(pub, files)
        engine_info = {"version": "1.0.0", "series": [{k: v for k, v in goldfish.items() if k != "count"} | {"patches": 1}],
                       "artifact": {"sha256": "1" * 64},
                       "upstream": [{"name": "qemu", "commit": "2" * 40},
                                    {"name": "gfxstream", "commit": "3" * 40}]}
        release.save(out / "snapshot.json", {"build": "0.53.0", "version": "1.0.0", "series": [], "next_only": True,
                                              "engine_next": engine_info,
                                              "window_sources": {"lock": {"release_version": "1.0.0", "projects": projects}},
                                              "own": {"modavd": {"repo": str(pub)}}})
        return pub, src, out

    def run_incoming_stage(self, root, repo, out, *, next_only, emu_src=None, keep=(), cwd=None):
        """Invoke the production Step 4 block and its Python CLI, without executing other release stages."""
        wrapper = root / "stage.ps1"
        wrapper.write_text("""
param([string]$Release, [string]$Python, [string]$Repository, [string]$Output,
      [string]$Mode, [string]$EmuSrc, [string]$Kept)
$ErrorActionPreference = 'Stop'
$NextOnly = $Mode -eq 'next'
$KeepIncoming = @($Kept -split ',' | Where-Object { $_ })
$protectArgs = @()
$common = @('--output', $Output)
$helper = Join-Path (Split-Path -Parent $Release) 'release_tools.py'
$ast = [Management.Automation.Language.Parser]::ParseFile($Release, [ref]$null, [ref]$null)
foreach ($f in $ast.FindAll({
    param($n)
    $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -in 'Step', 'Run-Python'
}, $true)) { . ([scriptblock]::Create($f.Extent.Text)) }
$stage = $ast.Find({
    param($n)
    $n -is [Management.Automation.Language.CommandAst] -and $n.GetCommandName() -eq 'Step' -and
    $n.CommandElements[1].Extent.Text -eq '4'
}, $true)
if (-not $stage) { throw 'No release Step 4' }
& ([scriptblock]::Create($stage.Extent.Text))
""", encoding="utf-8")
        args = [shutil.which("pwsh"), "-NoProfile", "-File", str(wrapper), "-Release", str(PUBREL / "release.ps1"),
                "-Python", sys.executable, "-Repository", str(repo), "-Output", str(out),
                "-Mode", "next" if next_only else "dual"]
        if emu_src is not None:
            args += ["-EmuSrc", str(emu_src)]
        if keep:
            args += ["-Kept", ",".join(keep)]
        return subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              encoding="utf-8", errors="replace", timeout=60)

    @unittest.skipUnless(shutil.which("pwsh"), "needs pwsh")
    def test_incoming_next_only_step_checks_actual_groups_and_keeps_classic(self):
        root = self.folder()
        pub, _, out = self.next_incoming_fixture(root)
        got = self.run_incoming_stage(root, pub, out, next_only=True)
        self.assertEqual(got.returncode, 0, got.stdout)
        self.assertEqual(release.load(out / "logs/patch-series.json"), [])
        self.assertEqual(release.load(out / "logs/patch-replay.json"), [])
        log = {e["topic"]: e for e in release.load(out / "logs/incoming.json")}
        self.assertEqual(log["engine/classic-only"], {"topic": "engine/classic-only", "kept": True,
                                                      "reason": "classic-series-not-shipped"})
        self.assertEqual(log["window/fix-window"]["in"], "window/qemu/1.0.0/0001-qemu.patch")
        self.assertEqual(log["engine/fix-engine"]["in"], "engine/goldfish/17124834/0001-engine.patch")
        self.assertEqual(log["window/window-reuse"]["in"], "gfxstream/0.53.0/0001-gfxstream.patch")
        self.assertEqual(release.git(pub, "diff", "--cached", "--name-only").splitlines(),
                         ["incoming/engine/fix-engine/0001-engine.patch", "incoming/window/fix-window/0001-window.patch",
                          "incoming/window/window-reuse/0001-gfxstream.patch"])
        self.assertTrue((pub / "incoming/engine/classic-only/0001-classic.patch").is_file())

    @unittest.skipUnless(shutil.which("pwsh"), "needs pwsh")
    def test_incoming_next_only_step_rejects_missing_or_ambiguous_selected_topic(self):
        root = self.folder()
        for case, flags, expected in (("missing", {"missing": True}, "window/fix-window/0001-window.patch"),
                                      ("duplicate", {"duplicate": True}, "engine/fix-engine/0001-engine.patch")):
            with self.subTest(case=case):
                sub = root / case
                pub, _, out = self.next_incoming_fixture(sub, **flags)
                got = self.run_incoming_stage(sub, pub, out, next_only=True)
                self.assertNotEqual(got.returncode, 0, got.stdout)
                self.assertIn("Merged incoming patches not found exactly once", got.stdout)
                self.assertIn(expected, got.stdout)
                self.assertFalse((out / "logs/incoming.json").exists())
                self.assertEqual(release.git(pub, "status", "--porcelain"), "")

    @unittest.skipUnless(shutil.which("pwsh"), "needs pwsh")
    def test_incoming_non_next_only_step_still_rejects_unexported_topic(self):
        root = self.folder()
        pub, src, out = self.next_incoming_fixture(root)
        base = release.git(src, "rev-list", "--max-parents=0", "HEAD")
        # Only the Classic SDK export (ending at the second commit) counts on the unchanged dual route.
        head = release.git(src, "rev-list", "--reverse", "HEAD").splitlines()[1]
        release.save(out / "snapshot.json", {"build": "0.53.0",
            "series": [{"repo": "src", "dir": "qemu/0.53.0", "base": base, "head": head, "upstream": "platform/test"}]})
        got = self.run_incoming_stage(root, pub, out, next_only=False, emu_src=root)
        self.assertNotEqual(got.returncode, 0, got.stdout)
        self.assertIn("Replayed qemu/0.53.0: 1 commits, every tree equal", got.stdout)
        self.assertIn("Merged incoming patches not found exactly once", got.stdout)
        self.assertIn("window/fix-window/0001-window.patch", got.stdout)
        self.assertEqual(release.git(pub, "status", "--porcelain"), "")

    @unittest.skipUnless(shutil.which("pwsh"), "needs pwsh")
    def test_incoming_next_only_rejects_cross_paired_classic_patches(self):
        root = self.folder()
        pub, src, out = self.next_incoming_fixture(root)
        old = (pub / "incoming/engine/classic-only/0001-classic.patch").read_bytes()
        new = self.commit_patch(src, "classic-second.txt", "second\n", "another classic title", self.CONTRIBUTOR)
        first_id_wrong_title = old.replace(b"Subject: [PATCH] classic topic", b"Subject: [PATCH] another classic title")
        self.assertNotEqual(first_id_wrong_title, old)
        self.assertEqual(release.patch_identity(first_id_wrong_title), release.patch_identity(old))
        group = "patches/qemu/0.53.0"
        self.commit_files(pub, {f"{group}/0001-classic.patch": first_id_wrong_title,
                                f"{group}/0002-classic.patch": new,
                                "incoming/engine/classic-only/0002-classic.patch": new})
        got = self.run_incoming_stage(root, pub, out, next_only=True)
        self.assertNotEqual(got.returncode, 0, got.stdout)
        self.assertIn("classic-only/0001-classic.patch", got.stdout)
        self.assertEqual(release.git(pub, "status", "--porcelain"), "")
        self.assertFalse((out / "logs/incoming.json").exists())

    @unittest.skipUnless(shutil.which("pwsh"), "needs pwsh")
    def test_incoming_next_only_with_linked_fragment_requires_explicit_hold(self):
        root = self.folder()
        pub, _, out = self.next_incoming_fixture(root, classic_fragment=True)
        original = release.git(pub, "status", "--porcelain")
        got = self.run_incoming_stage(root, pub, out, next_only=True)
        self.assertNotEqual(got.returncode, 0, got.stdout)
        self.assertIn("Classic-only incoming topics need an explicit hold", got.stdout)
        self.assertIn("classic-only", got.stdout)
        self.assertEqual(release.git(pub, "status", "--porcelain"), original)
        self.assertFalse((out / "logs/incoming.json").exists())

        # Retrying the incoming command on the same verified assembly isolates the explicit hold behavior.
        args = SimpleNamespace(output=out, repository=pub, next_only=True, keep_incoming=["engine/classic-only"],
                               require_planned_incoming=True)
        release.incoming(args)
        log = {e["topic"]: e for e in release.load(out / "logs/incoming.json")}
        self.assertEqual(log["engine/classic-only"], {"topic": "engine/classic-only", "kept": True})
        self.assertTrue((pub / "incoming/engine/classic-only/0001-classic.patch").is_file())
        changes, _ = release.new_fragments(pub, "HEAD", "ModAVD/ModAVD", version="1.0.0",
                                          keep_incoming={"engine/classic-only"})
        self.assertEqual(changes, [])

    @unittest.skipUnless(shutil.which("pwsh"), "needs pwsh")
    def test_incoming_next_only_standalone_rejects_renamed_classic_fragment(self):
        root = self.folder()
        pub, _, out = self.next_incoming_fixture(root, classic_fragment=True)
        old, renamed = "changelog.d/hold-classic.fix.md", "changelog.d/moved-classic.fix.md"
        release.git(pub, "mv", old, renamed)
        self.commit_files(pub, {}, message="Rename fragment (#124)")
        self.assertFalse((pub / old).exists())
        self.commit_files(pub, {"changelog.d/shipped.fix.md": "照常发布的修复\nShipped fix\n".encode()})
        log, cfg = root / "changelog.json", root / "local.psd1"
        release.save(log, [])
        cfg.write_text("@{}\n", encoding="utf-8")
        env = os.environ | {"MODAVD_TOOLS_CONFIG": str(cfg), "GIT_ALLOW_PROTOCOL": "file"}
        cache = root / "pinned"
        empty = root / "empty-source"
        selection = release.load(PUBREL / "fixtures/components.resolved.fixture.json")
        selected = selection["components"]
        self.commit_files(empty, {"README.md": b"empty component changelog fixture"})
        for rec in selected.values():
            rec["commit"] = release.git(empty, "rev-parse", "HEAD")
        release.save(cache / release.pins.RESOLVED_NAME, selection)
        for tag in {rec["tag"] for rec in selected.values()}:
            release.git(empty, "tag", tag)
        for name, rec in selected.items():
            repo = cache / ".sources" / name / rec["tag"]
            repo.parent.mkdir(parents=True, exist_ok=True)
            release.run("git", "clone", "-q", "--shared", str(empty), str(repo))

        collect = [shutil.which("pwsh"), "-NoProfile", "-File", str(PUBREL / "collect-changelog.ps1"),
                   "-Build", "0.53", "-Version", "1.0.0", "-Repository", str(pub), "-Python", sys.executable,
                   "-Changelog", str(log), "-ComponentsDir", str(cache), "-NextOnly", "-MinUpdater", "0.54.0", "-MinAutoMas", "5.9.0-beta.1"]

        def collect_notes(*extra):
            got = subprocess.run(collect + list(extra), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 encoding="utf-8", errors="replace", timeout=60)
            self.assertEqual(got.returncode, 0, got.stdout)
            fixed = release.load(log)[0]["changes_en"]["Fixed"]
            self.assertTrue(any("Shipped fix" in note for note in fixed), fixed)
            return fixed

        self.assertTrue(any("Deferred Classic fix" in note for note in collect_notes()))
        got = self.run_incoming_stage(root, pub, out, next_only=True)
        self.assertNotEqual(got.returncode, 0, got.stdout)
        self.assertIn("Classic-only incoming topics need an explicit hold", got.stdout)
        self.assertIn("classic-only", got.stdout)
        self.assertEqual(release.git(pub, "status", "--porcelain"), "")
        self.assertFalse((out / "logs/incoming.json").exists())

        self.assertFalse(any("Deferred Classic fix" in note for note in collect_notes("-KeepIncoming", "engine/classic-only")))
        got = self.run_incoming_stage(root, pub, out, next_only=True, keep=("engine/classic-only",))
        self.assertEqual(got.returncode, 0, got.stdout)
        holds = {e["topic"]: e for e in release.load(out / "logs/incoming.json")}
        self.assertEqual(holds["engine/classic-only"], {"topic": "engine/classic-only", "kept": True})
        self.assertTrue((pub / "incoming/engine/classic-only/0001-classic.patch").is_file())
        self.assertTrue((pub / renamed).is_file())

    @unittest.skipUnless(shutil.which("pwsh"), "needs pwsh")
    def test_incoming_next_only_standalone_stops_when_renamed_note_is_rewritten(self):
        root = self.folder()
        pub, _, out = self.next_incoming_fixture(root, classic_fragment=True)
        old, renamed = "changelog.d/hold-classic.fix.md", "changelog.d/rewritten.fix.md"
        release.git(pub, "rm", old)
        self.commit_files(pub, {renamed: "另一种写法，保留这条修复\nA complete rewrite about the same repair\n".encode()})
        self.assertIn("A complete rewrite", release.new_fragments(pub, "HEAD", "", "1.0.0")[0][0][2])
        got = self.run_incoming_stage(root, pub, out, next_only=True)
        self.assertNotEqual(got.returncode, 0, got.stdout)
        self.assertIn("Cannot trace missing changelog fragments", got.stdout)
        self.assertIn(old, got.stdout)
        self.assertIn("--keep-incoming", got.stdout)
        self.assertEqual(release.git(pub, "status", "--porcelain"), "")
        self.assertFalse((out / "logs/incoming.json").exists())
        # Explicit is still actionable; an unlinked replacement must be held separately in collection.
        got = self.run_incoming_stage(root, pub, out, next_only=True, keep=("engine/classic-only",))
        self.assertEqual(got.returncode, 0, got.stdout)
        self.assertTrue((pub / "incoming/engine/classic-only/0001-classic.patch").is_file())

    def test_incoming_next_only_rejects_the_hold_plan_changing_between_stages(self):
        root = self.folder()
        pub, _, out = self.next_incoming_fixture(root)
        args = SimpleNamespace(output=out, repository=pub, next_only=True, keep_incoming=[],
                               require_planned_incoming=True)
        with self.assertRaisesRegex(ValueError, "Classic-only incoming topics need an explicit hold.*classic-only"):
            release.incoming(args)
        self.assertEqual(release.git(pub, "status", "--porcelain"), "")
        self.assertFalse((out / "logs/incoming.json").exists())

    def test_next_only_incoming_plan_reads_metadata_without_modifying_checkout(self):
        root = self.folder()
        pub, _, out = self.next_incoming_fixture(root, classic_fragment=True)
        snapshot = release.load(out / "snapshot.json")
        args = SimpleNamespace(repository=pub, version="1.0.0", next_engine="fixture.zip",
                               next_engine_manifest="fixture.json", baseline="fixture",
                               window_archive="window.zip", window_manifest="window.json",
                               window_source="window-source", keep_incoming=[])
        got = io.StringIO()
        with (mock.patch.object(release, "next_engine_info", return_value=snapshot["engine_next"]),
              mock.patch.object(release, "verified_window_registration", return_value=snapshot["window_sources"]),
              contextlib.redirect_stdout(got)):
            release.next_only_incoming_plan(args)
        self.assertEqual(json.loads(got.getvalue()), [{"topic": "engine/classic-only",
                          "fragments": ["changelog.d/hold-classic.fix.md"], "prs": [123], "refs": True}])
        self.assertEqual(release.git(pub, "status", "--porcelain"), "")
        self.assertFalse((out / "logs/incoming.json").exists())

    def dual_incoming_fixture(self, root, *, missing=False):
        pub, src, out = self.next_incoming_fixture(root, missing=missing)
        data = release.load(out / "snapshot.json")
        data.pop("next_only")
        data.pop("own")  # Real export/replay, without updating an unrelated historical release ledger.
        data["series"] = []
        for source, group in (("classic-sdk", "qemu/0.53.0"), ("gfx-sdk", "gfxstream/0.53.0")):
            work = root / source
            self.commit_patch(work, "fixture-base.txt", "base\n", "base", self.CONTRIBUTOR)
            patch = next((pub / "patches" / group).glob("*.patch"))
            base = release.git(work, "rev-parse", "HEAD")
            release.git(work, "am", "--keep-cr", patch)
            data["series"].append({"repo": source, "dir": group, "base": base,
                                   "head": release.git(work, "rev-parse", "HEAD"), "upstream": "platform/test"})

        # An actually selected Next QEMU group (rather than a known but nonselected patch directory).
        icon = self.commit_patch(src, "icon.txt", "icon\n", "Next taskbar icon", self.CONTRIBUTOR)
        group = "engine/qemu/17124834"
        row = {"dir": group, "repo": release.NEXT_PATCH_REPOS["qemu"], "base": "2" * 40, "tree": "6" * 40}
        series = release.load(pub / "patches/series.json") + [row | {"count": 1}]
        self.commit_files(pub, {f"patches/{group}/0001-icon.patch": icon,
                                "incoming/engine/next-qemu-icon/0001-icon.patch": icon,
                                "patches/series.json": json.dumps(series).encode()})
        data["engine_next"]["series"].append(row | {"patches": 1})
        release.save(out / "snapshot.json", data)
        return pub, out

    @unittest.skipUnless(shutil.which("pwsh"), "needs pwsh")
    def test_incoming_dual_step_uses_exported_engine_and_locked_window_groups(self):
        root = self.folder()
        pub, out = self.dual_incoming_fixture(root)
        got = self.run_incoming_stage(root, pub, out, next_only=False, emu_src=root)
        self.assertEqual(got.returncode, 0, got.stdout)
        self.assertIn("Replayed qemu/0.53.0: 1 commits, every tree equal", got.stdout)
        log = {e["topic"]: e for e in release.load(out / "logs/incoming.json")}
        self.assertEqual(log["engine/classic-only"]["in"], "qemu/0.53.0/0001-classic-topic.patch")
        self.assertEqual(log["engine/fix-engine"]["in"], "engine/goldfish/17124834/0001-engine.patch")
        self.assertEqual(log["engine/next-qemu-icon"]["in"], "engine/qemu/17124834/0001-icon.patch")
        self.assertEqual(log["window/fix-window"]["in"], "window/qemu/1.0.0/0001-qemu.patch")
        # This source group is both a Classic export and a window input. It is not an ambiguous two-match.
        self.assertEqual(log["window/window-reuse"]["in"], "gfxstream/0.53.0/0001-gfxstream.patch")
        self.assertEqual(release.load(out / "logs/incoming-author-subject.json"), [])
        self.assertEqual(sorted(release.git(pub, "diff", "--cached", "--name-only").splitlines()),
                         ["incoming/engine/classic-only/0001-classic.patch", "incoming/engine/fix-engine/0001-engine.patch",
                          "incoming/engine/next-qemu-icon/0001-icon.patch", "incoming/window/fix-window/0001-window.patch",
                          "incoming/window/window-reuse/0001-gfxstream.patch"])

    @unittest.skipUnless(shutil.which("pwsh"), "needs pwsh")
    def test_incoming_dual_step_rejects_unselected_window_and_preserves_a_hold(self):
        root = self.folder()
        for case, keep in (("reject", ()), ("hold", ("window/fix-window",))):
            with self.subTest(case=case):
                sub = root / case
                pub, out = self.dual_incoming_fixture(sub, missing=True)
                got = self.run_incoming_stage(sub, pub, out, next_only=False, emu_src=sub, keep=keep)
                self.assertTrue((pub / "incoming/window/fix-window/0001-window.patch").is_file())
                if keep:
                    self.assertEqual(got.returncode, 0, got.stdout)
                    log = {e["topic"]: e for e in release.load(out / "logs/incoming.json")}
                    self.assertEqual(log["window/fix-window"], {"topic": "window/fix-window", "kept": True})
                    self.assertFalse((pub / "incoming/engine/fix-engine").exists())
                else:
                    self.assertNotEqual(got.returncode, 0, got.stdout)
                    self.assertIn("window/fix-window/0001-window.patch", got.stdout)
                    self.assertEqual(release.git(pub, "status", "--porcelain"), "")
                    self.assertFalse((out / "logs/incoming.json").exists())
                    self.assertFalse((out / "logs/incoming-author-subject.json").exists())

    @unittest.skipUnless(shutil.which("pwsh"), "needs pwsh")
    def test_incoming_dual_errors_point_to_known_groups_without_guessing_unknowns(self):
        root = self.folder()
        pub, out = self.dual_incoming_fixture(root)
        src = root / "src"
        self.commit_files(src, {"BUILD.bazel": b"next\n", "google/build/branding.ico": b"fixture\n",
                                "platform/BUILD.windows-x86_64": b"icon\n"}, message="Next QEMU example")
        icon = release.run("git", "-C", src, "format-patch", "-1", "--stdout")
        self.commit_files(src, {"android/android-ui/apps/fishtank/fixture.cpp": b"1\n"}, message="Fishtank example")
        window = release.run("git", "-C", src, "format-patch", "-1", "--stdout")
        self.commit_files(src, {"shared/example.txt": b"1\n"}, message="ambiguous path")
        unknown = release.run("git", "-C", src, "format-patch", "-1", "--stdout")
        self.commit_files(pub, {"incoming/engine/branding/0001.patch": icon, "incoming/window/input/0001.patch": window,
                                "incoming/engine/windows-next-qemu-misleading-name/0001.patch": unknown})
        subdir = pub / "incoming"
        got = self.run_incoming_stage(root, pub, out, next_only=False, emu_src=root, cwd=subdir)
        self.assertNotEqual(got.returncode, 0, got.stdout)
        self.assertIn("branding -> Next QEMU group (engine/qemu/17124834)", got.stdout)
        self.assertIn("input -> window QEMU group (window/qemu/1.0.0)", got.stdout)
        self.assertIn("windows-next-qemu-misleading-name -> unknown; inspect the patch paths", got.stdout)
        self.assertEqual(release.git(pub, "status", "--porcelain"), "")
        self.assertFalse((out / "logs/incoming.json").exists())

    @unittest.skipUnless(shutil.which("pwsh"), "needs pwsh")
    def test_incoming_window_error_prefers_legacy_lock_to_package_version_guess(self):
        root = self.folder()
        pub, out = self.dual_incoming_fixture(root)
        src = root / "src"
        self.commit_files(src, {"android/android-ui/apps/fishtank/extra.cpp": b"1\n"}, message="Window example")
        patch = release.run("git", "-C", src, "format-patch", "-1", "--stdout")
        series = release.load(pub / "patches/series.json")
        old_crashpad = next(r for r in series if r["dir"] == "window/crashpad/1.0.0")
        crashpad = old_crashpad | {"dir": "window/crashpad/0.53.0"}
        self.commit_files(pub, {"incoming/window/window-extra/0001.patch": patch,
                                "patches/series.json": json.dumps(series + [crashpad]).encode(),
                                f"patches/{crashpad['dir']}/0001-crashpad.patch":
                                    (pub / "patches/window/crashpad/1.0.0/0001-crashpad.patch").read_bytes()})
        snapshot = release.load(out / "snapshot.json")
        snapshot["version"] = "0.53.0"
        lock = snapshot["window_sources"]["lock"]
        lock["release_version"] = "0.53.0"
        groups = {"qemu": "qemu/0.53.0", "gfxstream": "gfxstream/0.53.0", "crashpad": crashpad["dir"]}
        for project in lock["projects"]:
            group = groups[window_source.PATCH_ROOTS[project["path"]]]
            project.update(patch_group=group, tree=next(r["tree"] for r in series + [crashpad] if r["dir"] == group))
            project.pop("reuse", None)
        release.save(out / "snapshot.json", snapshot)
        got = self.run_incoming_stage(root, pub, out, next_only=False, emu_src=root)
        self.assertNotEqual(got.returncode, 0, got.stdout)
        self.assertIn("window-extra -> window QEMU group (qemu/0.53.0)", got.stdout)
        self.assertNotIn("window-extra -> window QEMU group (window/qemu/0.53.0", got.stdout)
        self.assertEqual(release.git(pub, "status", "--porcelain"), "")
        self.assertFalse((out / "logs/incoming.json").exists())
        self.assertEqual(release.incoming_group_hint(pub, pub / "incoming/window/window-extra", {"version": "0.53.0"}),
                         "window QEMU group (window/qemu/0.53.0; inferred from version)")

    def test_incoming_dual_does_not_count_an_export_alias_as_a_second_group(self):
        root = self.folder()
        pub, out = self.dual_incoming_fixture(root)
        snapshot = release.load(out / "snapshot.json")
        group = "gfxstream/0.53.0"
        rel = "work/patches-reused/gfxstream/retained"
        copy = out / rel / "0001-gfxstream.patch"
        copy.parent.mkdir(parents=True)
        copy.write_bytes((pub / "patches" / group / copy.name).read_bytes())
        release.save(out / "logs/patch-series.json", [{"repo": "src", "dir": "gfxstream/retained", "path": rel}])
        release.save(out / "logs/patch-dirs.json", {"src": {"dir": group, "new": False}})
        exported, _ = release.incoming_groups(snapshot, pub, False, out)
        ids = [row[0] for row in exported if row[1] == release.patch_identity(copy.read_bytes())]
        self.assertEqual(ids, ["gfxstream/retained/0001-gfxstream.patch"])
        copy.write_bytes((pub / "incoming/engine/fix-engine/0001-engine.patch").read_bytes())
        with self.assertRaisesRegex(ValueError, "exported and registered patches differ"):
            release.incoming_groups(snapshot, pub, False, out)

    def test_incoming_removed_from_crlf_checkout(self):
        """0.38.0: the release checkout was cloned with core.autocrlf=true, so the text files of a topic other than
        its patches (*.patch -text) were CRLF in the work tree. git rm under GIT_ENV's core.autocrlf=false took them
        for local modifications and refused; the removal must use the checkout's own line-ending settings."""
        root = self.folder()
        src = root / "src"
        self.commit_patch(src, "f.txt", "0\n", "base", "Local Worker <worker@localhost>")
        base = release.git(src, "rev-parse", "HEAD")
        outside = self.commit_patch(src, "f.txt", "1\n", "outside fix", self.CONTRIBUTOR)
        out = root / "out"
        release.save(out / "snapshot.json", {"build": "mas39", "series": [
            {"repo": "src", "dir": "test/one", "base": base, "head": release.git(src, "rev-parse", "HEAD"), "upstream": "platform/test"}]})
        release.export_patches(SimpleNamespace(output=str(out), emu_src=str(root)))
        self.commit_files(root / "pub", {".gitattributes": b"*.patch -text\n", "README.md": b"# ModAVD\n", "patches/BASE.md": b"x\n",
                                         "incoming/engine/fix-a/0001-fix.patch": outside,
                                         "incoming/engine/fix-a/tests/probe.py": b"line one\nline two\n"})
        clone = root / "clone"
        release.run("git", "-c", "core.autocrlf=true", "clone", "-q", "-c", "core.autocrlf=true", root / "pub", clone,
                    env=release.STATUS_ENV)
        probe = clone / "incoming/engine/fix-a/tests/probe.py"
        self.assertIn(b"\r\n", probe.read_bytes())
        # make git compare the content instead of trusting the index, as it does for a fresh clone
        later = probe.stat().st_mtime + 60
        os.utime(probe, (later, later))
        release.incoming(SimpleNamespace(output=str(out), repository=str(clone), keep_incoming=[]))
        self.assertFalse((clone / "incoming/engine/fix-a").exists())
        self.assertEqual(sorted(release.git(clone, "diff", "--cached", "--name-only").splitlines()),
                         ["incoming/engine/fix-a/0001-fix.patch", "incoming/engine/fix-a/tests/probe.py"])
        # a real local change still stops the removal
        self.commit_files(root / "pub2", {".gitattributes": b"*.patch -text\n", "README.md": b"# ModAVD\n", "patches/BASE.md": b"x\n",
                                          "incoming/engine/fix-a/0001-fix.patch": outside,
                                          "incoming/engine/fix-a/tests/probe.py": b"line one\n"})
        changed_clone = root / "clone2"
        release.run("git", "-c", "core.autocrlf=true", "clone", "-q", "-c", "core.autocrlf=true", root / "pub2", changed_clone,
                    env=release.STATUS_ENV)
        (changed_clone / "incoming/engine/fix-a/tests/probe.py").write_bytes(b"edited by hand\r\n")
        with self.assertRaisesRegex(RuntimeError, "local modifications"):
            release.incoming(SimpleNamespace(output=str(out), repository=str(changed_clone), keep_incoming=[]))
        self.assertTrue((changed_clone / "incoming/engine/fix-a/tests/probe.py").exists())

    def notes_text(self, changes=None, upper="## 更新内容\n\n- x", version="v0.33.0", build=None, **extra):
        build = checks.version_key(version)[1] if build is None else build
        data = {"version": version, "build": build, "upstream": "37.2.10", "min_automas": "5.7.0",
                "changes": changes or {version: {"修复": ["修好一处"]}, "v0.32.0": {"变更": ["读写更快"]}}}
        data.update(extra)
        return checks.machine_line(data) + "\n" + upper + "\n\n" + checks.SEPARATOR + "\n\n## 下载\n"

    def test_updater_fields(self):
        for extra in ({"min_updater": "0.53.0"}, {"next_only": False}, {"min_updater": "v0.53.0", "next_only": True}):
            machine = checks.check_announcement(self.notes_text(**extra))
            self.assertEqual({k: machine[k] for k in extra}, extra)
        for extra in ({"min_updater": None}, {"min_updater": 53}, {"min_updater": "v0.53"}, {"min_updater": "none"},
                      {"next_only": 1}, {"next_only": "true"}, {"next_only": None}, {"unknown": True}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                checks.check_announcement(self.notes_text(**extra))

    def test_collect_updater_fields(self):
        log = self.folder() / "changelog.json"
        release.save(log, [])
        guards = {"min_updater": "v0.38.0", "next_only": True}

        def collect(build, expected, **options):
            version = f"0.{build}.0"
            release.collect_changelog(log, version, build, {"修复": [("修好一处", "Fixed one thing")]}, **options)
            fields = release.text_fields(version, build, "37.2.10", log)
            machine = checks.check_announcement(release.render_notes({**fields, **release.SAMPLE_ASSETS}))
            for data in (release.load(log)[0], machine):
                self.assertEqual({k: data[k] for k in guards if k in data}, expected)

        collect(39, guards, **guards)
        collect(40, {})
        collect(40, guards, **guards)
        collect(40, {})
        collect(40, {"next_only": True}, min_updater="none", next_only=True)
        collect(40, {"min_updater": "0.39.0"}, min_updater="0.39.0")
        with self.assertRaisesRegex(ValueError, "min_updater"):
            collect(40, {}, min_updater="0.39")

    def test_announcement_checks(self):
        checks.check_announcement(self.notes_text(), "v0.33.0", 33)
        bad = [
            self.notes_text().replace(checks.SEPARATOR, ""),
            self.notes_text() + checks.SEPARATOR + "\n",
            self.notes_text(upper="x" * (checks.MAX_ANNOUNCEMENT_CHARS + 1)),
            self.notes_text(upper="| `a.zip` | 1 字节 | `" + "a" * 64 + "` |"),
            self.notes_text(changes={"v0.32.0": {"变更": ["a"]}, "v0.33.0": {"修复": ["b"]}}),
            self.notes_text(changes={"v0.33.0": {"其他": ["b"]}}),
            "\n" + self.notes_text(),
        ]
        for text in bad:
            with self.assertRaises(ValueError):
                checks.check_announcement(text)
        with self.assertRaises(ValueError):
            checks.check_announcement(self.notes_text(), "v0.34.0", 34)
        # since 0.41 the build is not the middle of the version
        for version, build in [("v0.41.0", 40), ("v0.42.0", 41), ("v0.41.1", 40)]:
            text = self.notes_text(changes={version: {"修复": ["a"]}, "v0.40.0": {"修复": ["b"]}}, version=version, build=build)
            self.assertEqual(checks.check_announcement(text, version, build)["build"], build)
            with self.assertRaises(ValueError):
                checks.check_announcement(text, version, build + 1)
        for build in [0, -1, "40", True, 40.0, "0.42", "mas-42", "0.42.1"]:
            with self.assertRaises(ValueError):
                checks.check_announcement(self.notes_text(changes={"v0.41.0": {"修复": ["a"]}}, version="v0.41.0", build=build))
        with self.assertRaises(ValueError):
            checks.machine_line({"changes": {"v0.33.0": {"修复": ["a -- b"]}}})
        # from 0.42 the build is the version the emulator was built for, as a string; integer 42 is another build
        text = self.notes_text(changes={"v0.42.0": {"修复": ["a"]}, "v0.41.1": {"修复": ["b"]}}, version="v0.42.0", build="0.42.0")
        self.assertIn('"build":"0.42.0"', text.split("\n")[0])
        self.assertEqual(checks.check_announcement(text, "v0.42.0", "0.42.0")["build"], "0.42.0")
        with self.assertRaises(ValueError):
            checks.check_announcement(text, "v0.42.0", 42)

    def test_changelog_mixes_both_build_forms(self):
        """changelog.json keeps the published integers next to the new strings; this version's entry must carry the
        build being packaged in its own form."""
        changelog = self.folder() / "changelog.json"
        entry = lambda v, b, m="5.7.0": {"version": v, "build": b, "min_automas": m, "changes": {"修复": ["修好一处"]}}
        release.save(changelog, [entry("v0.42.0", "0.42.0", "5.9.0-beta.1"), entry("v0.41.1", 41), entry("v0.41.0", 41)])
        self.assertEqual([e["build"] for e in release.read_changelog(changelog, "0.42.0", release.build_number("0.42"))],
                         ["0.42.0", 41, 41])
        # AUTO-MAS 5.8.0 reads Pkg.BuildId as mas-N before it starts an instance: a 0.N.0 build has to ask for a newer one
        for minimum, ok in [("5.7.0", False), (None, False), ("5.8.0", False), ("5.9.0-alpha.3", False),
                            ("5.9.0-beta.1", True), ("5.9.0-beta.2", True), ("5.9.0", True), ("6.0.0", True)]:
            release.save(changelog, [entry("v0.42.0", "0.42.0", minimum), entry("v0.41.1", 41)])
            if ok:
                release.read_changelog(changelog, "0.42.0", "0.42.0")
            else:
                with self.assertRaisesRegex(ValueError, "min_automas must be at least 5.9.0-beta.1"):
                    release.read_changelog(changelog, "0.42.0", "0.42.0")
        release.save(changelog, [entry("v0.42.0", "0.42.0", "5.9.0"), entry("v0.41.1", 41), entry("v0.41.0", 41)])
        self.assertEqual(len(release.read_changelog(changelog, "0.41.1", 41)), 2)
        with self.assertRaisesRegex(ValueError, "differs from -Build"):
            release.read_changelog(changelog, "0.42.0", 42)
        release.save(changelog, [entry("v0.42.0", "0.42"), entry("v0.41.1", 41)])
        with self.assertRaisesRegex(ValueError, "0.N.0"):
            release.read_changelog(changelog, "0.42.0", "0.42.0")
        machine = release.text_fields("0.41.1", 41, "37.2.10", self.write_changelog_for_fields(changelog))["MACHINE"]
        self.assertIn('"build":41', machine)

    def write_changelog_for_fields(self, changelog):
        release.save(changelog, [{"version": "v0.41.1", "build": 41, "min_automas": "5.7.0", "changes": {"修复": ["x"]},
                                  "changes_en": {"Fixed": ["x"]}}])
        return changelog

    def test_notes_budget_before_packaging(self):
        """0.38.0: the machine line (9157) and the announcement (4532) were over their limits, which only step 7 said,
        after packaging. preflight and notes-budget measure them from changelog.json alone."""
        path = self.folder()
        changelog = path / "changelog.json"
        entry = lambda b, item, en="Fixed one thing": {"version": f"v0.{b}.0", "build": b, "min_automas": None,
                                                       "changes": {"修复": [item]}, "changes_en": {"Fixed": [en]}}
        release.save(changelog, [entry(39, "修好一处")] + [entry(b, "旧版") for b in range(38, 29, -1)])
        machine, upper = release.notes_budget("0.39.0", 39, "37.2.10", changelog)
        fields = release.text_fields("0.39.0", 39, "37.2.10", changelog)
        self.assertEqual(machine, len(fields["MACHINE"]))
        self.assertLess(upper, 600)
        # the same numbers step 7 would measure: the asset rows only sit below the separator
        text = release.render_notes({**fields, **release.SAMPLE_ASSETS})
        self.assertEqual(checks.check_announcement(text, "v0.39.0", 39)["version"], "v0.39.0")
        rendered = text.split("\n")
        self.assertEqual((machine, upper), (len(rendered[0]), sum(len(line) + 1 for line in rendered[1:rendered.index(checks.SEPARATOR)]) - 1))
        self.assertNotIn("WARNING", release.describe_budget(machine, upper))
        self.assertIn("WARNING: announcement", release.describe_budget(machine, 3700))
        # the English goes below the separator only: MirrorChyan, AUTO-MAS and the machine line see Chinese alone, and
        # however long it is, the announcement's length stays the same
        above, below = text.split(checks.SEPARATOR)
        self.assertNotIn("Fixed one thing", above)
        self.assertEqual(below.strip().splitlines()[0], "ModAVD Emulator 0.39.0")
        self.assertIn("\n### Fixed\n\n- Fixed one thing\n\n## 下载\n", below)
        self.assertLess(below.index("## What's new"), below.index("## 下载"))
        release.save(changelog, [entry(39, "修好一处", "long " * 1000)] + [entry(b, "旧版") for b in range(38, 29, -1)])
        self.assertEqual(release.notes_budget("0.39.0", 39, "37.2.10", changelog), (machine, upper))
        # this version's entry needs its English; older entries (released before it existed) do not
        release.save(changelog, [{k: v for k, v in entry(39, "修好一处").items() if k != "changes_en"}, entry(38, "旧版")])
        with self.assertRaisesRegex(ValueError, "no English items"):
            release.notes_budget("0.39.0", 39, "37.2.10", changelog)
        release.save(changelog, [entry(39, "修好一处")] + [{k: v for k, v in entry(38, "旧版").items() if k != "changes_en"}])
        release.notes_budget("0.39.0", 39, "37.2.10", changelog)
        # this version's items count in both; older ones only in the machine line
        release.save(changelog, [entry(39, "长" * 3990)] + [entry(b, "旧版") for b in range(38, 29, -1)])
        with self.assertRaisesRegex(ValueError, r"announcement above the separator would be \d+ chars, limit 4000"):
            release.notes_budget("0.39.0", 39, "37.2.10", changelog)
        # 0.45.0: older versions that no longer fit are left out of the machine line, newest kept, never more than ten
        release.save(changelog, [entry(39, "修好一处")] + [entry(b, "旧" * 900) for b in range(38, 29, -1)])
        machine, _ = release.notes_budget("0.39.0", 39, "37.2.10", changelog)
        self.assertLessEqual(machine, 8000)
        fields = release.text_fields("0.39.0", 39, "37.2.10", changelog)
        kept = list(checks.check_announcement(release.render_notes({**fields, **release.SAMPLE_ASSETS}), "v0.39.0", 39)["changes"])
        self.assertEqual(kept, [f"v0.{b}.0" for b in range(39, 39 - len(kept), -1)])
        self.assertTrue(1 < len(kept) < 10)
        release.save(changelog, [entry(39, "修好一处")] + [entry(b, "旧版") for b in range(38, 25, -1)])
        fields = release.text_fields("0.39.0", 39, "37.2.10", changelog)
        self.assertEqual(len(checks.check_announcement(release.render_notes({**fields, **release.SAMPLE_ASSETS}))["changes"]), 10)
        # only this version alone over the limit stops it
        release.save(changelog, [entry(39, "长" * 8000)] + [entry(38, "旧版")])
        with self.assertRaisesRegex(ValueError, r"machine-readable line would be \d+ chars, limit 8000 even with this version"):
            release.notes_budget("0.39.0", 39, "37.2.10", changelog)
        with self.assertRaisesRegex(ValueError, r"Machine-readable line is \d+ chars"):
            checks.check_announcement(release.render_notes({**release.text_fields("0.39.0", 39, "37.2.10", changelog),
                                                            **release.SAMPLE_ASSETS}))
        # the command needs no SDK or output directory
        release.save(changelog, [entry(39, "修好一处")])
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            release.notes_budget_command(SimpleNamespace(build="mas39", patch=0, sdk=None, changelog=str(changelog)))
        self.assertRegex(printed.getvalue(), r"v0\.39\.0: machine line \d+/8000, announcement \d+/4000")
        # the version is given on its own: 0.40.2 repackages the same emulator as 0.40.0 (build 40)
        release.save(changelog, [{**entry(40, "修好一处"), "version": "v0.40.2", "min_automas": "5.7.0"}, entry(40, "旧版"), entry(39, "旧版")])
        fields = release.text_fields("0.40.2", 40, "37.2.10", changelog)
        self.assertEqual(fields["VERSION"], "0.40.2")
        text = release.render_notes({**fields, **release.SAMPLE_ASSETS})
        upper = text.split("<!-- modavd:github-only -->")[0].split("\n", 1)[1]
        self.assertEqual(upper.splitlines()[:3], ["ModAVD 模拟器 0.40.2", "", "安装、升级和反馈见[文档站](https://modavd.github.io/)。"])
        self.assertNotIn("mas", upper)
        # that line and 更新内容 are the whole announcement: nothing else is written for a release
        self.assertEqual(re.findall(r"(?m)^## .*$", upper), ["## 更新内容"])
        for gone in ["## 怎么更新", "## AUTO-MAS 版本", "## 已知问题", "发布前回归"]:
            self.assertNotIn(gone, text)
        self.assertEqual(checks.check_announcement(text, "v0.40.2", 40)["build"], 40)
        release.notes_budget("0.40.2", 40, "37.2.10", changelog)
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            release.notes_budget_command(SimpleNamespace(build="mas40", patch=0, version="0.40.2", sdk=None, changelog=str(changelog)))
        self.assertRegex(printed.getvalue(), r"v0\.40\.2: machine line")
        with self.assertRaisesRegex(ValueError, "differs from -Build"):
            release.notes_budget_command(SimpleNamespace(build="mas41", patch=0, version="0.40.2", sdk=None, changelog=str(changelog)))

    def test_changelog_collected_from_fragments(self):
        """This version's 更新内容 is one line per changelog.d file the repositories gained since their previous
        release; an item refers to the pull request that added its file."""
        root = self.folder()
        git = release.git
        def commit(repo, files, message, tag=None):
            repo.mkdir(exist_ok=True)
            for rel, text in files.items():
                (repo / rel).parent.mkdir(parents=True, exist_ok=True)
                (repo / rel).write_bytes(text.encode("utf-8"))
            if not (repo / ".git").exists():
                git(repo, "init", "-q")
            git(repo, "add", "-A")
            git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", message)
            if tag:
                git(repo, "tag", tag)
            return git(repo, "rev-parse", "HEAD")
        # one file: the type is the category, the text two lines for users, Chinese then English
        en = "\nStarting no longer hangs after raising the resolution"
        self.assertEqual(checks.fragment_item("210-resize_crash.fix.md", "﻿调高分辨率后开机不再卡死退出。\r\nStarting no "
                                              "longer hangs after raising the resolution.\r\n".encode("utf-8")),
                         ("修复", "调高分辨率后开机不再卡死退出", "Starting no longer hangs after raising the resolution"))
        self.assertEqual(checks.fragment_item("a.feat.md", ("长" * 60 + " (#185)\n" + "e" * 120 + " (#185)").encode("utf-8")),
                         ("新增", "长" * 60 + " (#185)", "e" * 120 + " (#185)"))
        self.assertEqual(checks.fragment_item("a.remove.md", ("不再带说明.txt（ModAVD/ModAVDManager#12）" + en).encode("utf-8"))[0], "移除")
        for name, data in [("Bad.fix.md", "修好\nfixed"), ("a.docs.md", "修好\nfixed"), ("a.fix.txt", "修好\nfixed"), ("a.fix.md", ""),
                           ("a.fix.md", "修 -- 好\nfixed"), ("a.fix.md", "修好\nfixed -- now"), ("a.fix.md", "长" * 61 + en),
                           ("a.fix.md", "三\n行\nthree"), ("a.fix.md", "修好\n\nfixed"), ("a.fix.md", "修好\n。"),
                           # the English line is required, at most 120 chars, and in English; the Chinese one comes first
                           ("a.fix.md", "调高分辨率后开机不再卡死退出\n"), ("a.fix.md", "修好\n" + "e" * 121),
                           ("a.fix.md", "修好\n修好了"), ("a.fix.md", "Fixed\n修好"), ("a.fix.md", "Fixed\nFixed"),
                           ("a.fix.md", b"\xff\xfe")]:
            with self.assertRaises(ValueError, msg=(name, data)):
                checks.fragment_item(name, data if isinstance(data, bytes) else data.encode("utf-8"))
        with self.assertRaisesRegex(ValueError, r"changelog\.d/a\.fix\.md: 要正好两行.*needs exactly two lines"):
            checks.fragment_item("a.fix.md", "调高分辨率后开机不再卡死退出".encode("utf-8"))
        with self.assertRaisesRegex(ValueError, r"changelog\.d/a\.fix\.md: 第 2 行.* line 2 \(英文 / English\) needs at most 120"):
            checks.fragment_item("a.fix.md", ("修好\n" + "e" * 121).encode("utf-8"))
        # a repository: what it has now and did not have at its previous release (the nearest tag below)
        mgr = root / "manager"
        # released with one Chinese line only (before 0.44): its English line may be added later
        commit(mgr, {"changelog.d/README.md": "怎么写", "changelog.d/old.fix.md": "上一版修的\n"}, "上一版 (#1)", tag="v0.41.0")
        commit(mgr, {"changelog.d/210-resize.fix.md": "调高分辨率后开机不再卡死退出。\nStarting no longer hangs after raising the resolution.\n"},
               "开机前查出谁拿着截图共享内存 (#168)")
        commit(mgr, {"changelog.d/tray.feat.md": "双击托盘图标隐藏或显示管理器窗口 (#188)\nDouble-click the tray icon to hide or show the manager\n",
                     "main.go": "x"}, "托盘双击 (#170)")
        commit(mgr, {"main_test.go": "x"}, "test: 慢的机器上不再偶尔失败 (#171)")
        commit(mgr, {"changelog.d/old.fix.md": "上一版修的\nFixed in the previous release\n"}, "补上英文 (#172)")
        head = commit(mgr, {"changelog.d/direct.change.md": "没起名的实例显示 emu-N\nAn instance without a name shows as emu-N (#5)",
                            "internal/buildinfo/buildinfo.go": 'package buildinfo\n\nvar Version = "0.41.1"\n'},
                      "直接提交的改动")
        items, since = release.new_fragments(mgr, "HEAD", "ModAVD/ModAVDManager")
        self.assertEqual(since, "v0.41.0")
        # by file name; the pull request that added the file, unless the line names an issue itself or there is none;
        # the English line takes the Chinese line's reference unless it names its own
        self.assertEqual(items, [("修复", "调高分辨率后开机不再卡死退出 (ModAVD/ModAVDManager#168)",
                                  "Starting no longer hangs after raising the resolution (ModAVD/ModAVDManager#168)"),
                                 ("变更", "没起名的实例显示 emu-N", "An instance without a name shows as emu-N (#5)"),
                                 ("新增", "双击托盘图标隐藏或显示管理器窗口 (#188)", "Double-click the tray icon to hide or show the manager (#188)")])
        # with the authors: whoever opened the pull request that added the file, also when the line names an issue (#188 is
        # one, its pull request is #170); in the English line only; nobody for a direct commit
        asked = []
        credited, _ = release.new_fragments(mgr, "HEAD", "ModAVD/ModAVDManager",
                                            author=lambda number: asked.append(number) or {168: "some-one"}.get(number))
        self.assertEqual(asked, [168, 170])
        self.assertEqual([zh for _, zh, _ in credited], [zh for _, zh, _ in items])
        self.assertEqual([en for _, _, en in credited],
                         ["Starting no longer hangs after raising the resolution (ModAVD/ModAVDManager#168, @some-one)",
                          items[1][2], items[2][2]])
        self.assertEqual(release.commits_without_fragment(mgr, since, head),
                         ["补上英文 (#172)", "test: 慢的机器上不再偶尔失败 (#171)"])
        self.assertEqual(checks.check_fragments(mgr), 4)
        # without a release yet everything there is new; without the folder there is nothing
        fresh = root / "fresh"
        commit(fresh, {"changelog.d/a.remove.md": "不再带说明.txt（#3）\nNo more readme text file"}, "x (#5)")
        self.assertEqual(release.new_fragments(fresh, "HEAD", ""), ([("移除", "不再带说明.txt（#3）", "No more readme text file (#3)")], None))
        bare = root / "bare"
        commit(bare, {"a.txt": "x"}, "x")
        self.assertEqual(release.new_fragments(bare, "HEAD", ""), ([], None))
        self.assertEqual(checks.check_fragments(bare), 0)

        # the command: the ModAVD checkout at HEAD and the selected component source
        pub = root / "pub"
        commit(pub, {"changelog.d/README.md": "怎么写"}, "上一版", tag="v0.41.0")
        commit(pub, {"changelog.d/185-maximize.feat.md": "带窗口的实例：标题栏加回最大化 / 还原按钮 (#185)\n"
                                                         "Windowed instances: the title bar has the maximize / restore button again"},
               "发版：补丁 (#211)")
        log = root / "changelog.json"
        old = {"version": "v0.41.0", "build": 41, "min_automas": "5.7.0", "changes": {"修复": ["旧版"]}}
        release.save(log, [old])
        def collect(version, *, include_manager=True, **more):
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                collect_fixture(SimpleNamespace(**{"build": "mas41", "patch": 0, "version": version, "changelog": str(log),
                                                           "repository": str(pub), "note": [], "note_en": [],
                                                           "min_automas": None, **more}),
                                [("ModAVDManager", mgr, head, "ModAVD/ModAVDManager", version, "v0.41.0")]
                                if include_manager else [])
            return printed.getvalue()
        said = collect("0.41.1")
        changes = {"新增": ["带窗口的实例：标题栏加回最大化 / 还原按钮 (#185)", "双击托盘图标隐藏或显示管理器窗口 (#188)"],
                   "变更": ["没起名的实例显示 emu-N"], "修复": ["调高分辨率后开机不再卡死退出 (ModAVD/ModAVDManager#168)"]}
        changes_en = {"New": ["Windowed instances: the title bar has the maximize / restore button again (#185)",
                              "Double-click the tray icon to hide or show the manager (#188)"],
                      "Changed": ["An instance without a name shows as emu-N (#5)"],
                      "Fixed": ["Starting no longer hangs after raising the resolution (ModAVD/ModAVDManager#168)"]}
        component_updates = {"manager": {"from": "v0.41.0", "to": "v0.41.1",
                                         "items": {"新增": [1], "变更": [0], "修复": [0]}}}
        self.assertEqual(release.load(log), [{"version": "v0.41.1", "build": 41, "min_automas": "5.7.0", "changes": changes,
                                              "changes_en": changes_en, "component_updates": component_updates}, old])
        self.assertEqual(list(release.load(log)[0]["changes"]), ["新增", "变更", "修复"])
        self.assertEqual(list(release.load(log)[0]["changes_en"]), ["New", "Changed", "Fixed"])
        self.assertIn("ModAVDManager since v0.41.0: 3 new changelog.d files, 2 commits without one\n    补上英文 (#172)", said)
        self.assertIn("- 没起名的实例显示 emu-N", said)
        self.assertIn("## Component updates\n\n- **Manager v0.41.0 → "
                      "[v0.41.1](https://github.com/ModAVD/ModAVDManager/releases/tag/v0.41.1)**", said)
        self.assertNotIn("[Release]", said)
        self.assertIn("  - An instance without a name shows as emu-N (#5)", said)
        # collecting again replaces the entry; the hand-written 说明 (with its English) and the AUTO-MAS version stay
        # unless given anew
        with self.assertRaisesRegex(ValueError, "each --note needs its English --note-en"):
            collect("0.41.1", note=["更新前先把实例都关机"])
        collect("0.41.1", note=["更新前先把实例都关机"], note_en=["Shut down the instances before updating"], min_automas="5.8.0")
        collect("0.41.1")
        entry = release.load(log)[0]
        self.assertEqual((entry["min_automas"], entry["changes"], entry["changes_en"]),
                         ("5.8.0", {**changes, "说明": ["更新前先把实例都关机"]},
                          {**changes_en, "Notes": ["Shut down the instances before updating"]}))
        collect("0.41.1", min_automas="none", include_manager=False)
        entry = release.load(log)[0]
        self.assertEqual((entry["min_automas"], entry["changes"]), (None, {"新增": changes["新增"][:1], "说明": ["更新前先把实例都关机"]}))
        self.assertEqual(entry["changes_en"], {"New": changes_en["New"][:1], "Notes": ["Shut down the instances before updating"]})
        self.assertEqual([e["version"] for e in release.load(log)], ["v0.41.1", "v0.41.0"])
        # a version that is not the newest and has no entry is refused, and the file stays as it was
        before = log.read_bytes()
        with self.assertRaisesRegex(ValueError, "newest first"):
            release.collect_changelog(log, "0.40.9", 40, {"修复": [("x", "x")]})
        with self.assertRaisesRegex(ValueError, "Nothing to announce"):
            release.collect_changelog(log, "0.41.2", 41, {"修复": []})
        self.assertEqual(log.read_bytes(), before)
        # an entry whose 说明 has no English (written before 0.44) wants it given again
        release.save(log, [{**old, "version": "v0.41.1", "changes": {"说明": ["旧的说明"]}}, old])
        with self.assertRaisesRegex(ValueError, "have no English"):
            release.collect_changelog(log, "0.41.1", 41, {"修复": [("x", "x")]})

        # once released (tagged) nothing is new for the next version, while collecting the tagged version again still
        # compares with the one before; a released file whose Chinese line changes, or a file that is no fragment,
        # stops it; adding or changing the English line of a released file is fine
        git(mgr, "tag", "v0.41.1")
        self.assertEqual(release.new_fragments(mgr, "HEAD", "p", "0.41.2"), ([], "v0.41.1"))
        self.assertEqual(release.new_fragments(mgr, "HEAD", "p", "0.41.1")[1], "v0.41.0")
        self.assertEqual(len(release.new_fragments(mgr, "HEAD", "p", "0.41.1")[0]), 3)
        commit(mgr, {"changelog.d/210-resize.fix.md": "调高分辨率后开机不再卡死退出。\nNo more hang at start after a resolution change\n"},
               "英文改一下 (#10)")
        self.assertEqual(release.new_fragments(mgr, "HEAD", "p", "0.41.2"), ([], "v0.41.1"))
        commit(mgr, {"changelog.d/old.fix.md": "改了已经发过的\nFixed in the previous release", "changelog.d/notes.txt": "x",
                     "changelog.d/long.fix.md": "长" * 61 + "\nlong", "changelog.d/next.fix.md": "下一版修的",
                     "changelog.d/wide.fix.md": "下一版修的\n" + "e" * 121}, "下一版 (#9)")
        with self.assertRaises(ValueError) as stopped:
            release.new_fragments(mgr, "HEAD", "p", "0.41.2")
        for part in ["changelog.d/old.fix.md: 中文那一行和已经发过的 v0.41.1 不同", "its Chinese line differs from v0.41.1",
                     "changelog.d/notes.txt: 文件名要是", "the name must be", "changelog.d/long.fix.md: 第 1 行",
                     "changelog.d/next.fix.md: 要正好两行", "needs exactly two lines", "changelog.d/wide.fix.md: 第 2 行"]:
            self.assertIn(part, str(stopped.exception))
        with self.assertRaises(ValueError):
            checks.check_fragments(mgr)

    def test_changelog_held_back(self):
        """A changelog.d file a release holds back (--hold, kept in changelog-held.json next to changelog.json,
        ModAVD#354) stays in the tree but out of that release's notes, and counts as new for the next release; a rerun
        keeps the hold, "none" clears it, a file the release does not have is refused."""
        root = self.folder()
        git = release.git
        def commit(repo, files, message, tag=None):
            repo.mkdir(exist_ok=True)
            for rel, text in files.items():
                (repo / rel).parent.mkdir(parents=True, exist_ok=True)
                (repo / rel).write_bytes(text.encode("utf-8"))
            if not (repo / ".git").exists():
                git(repo, "init", "-q")
            git(repo, "add", "-A")
            git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", message)
            if tag:
                git(repo, "tag", tag)
        pub = root / "pub"
        commit(pub, {"changelog.d/README.md": "怎么写", "changelog.d/old.fix.md": "上一版修的\nFixed before"}, "上一版 (#1)", tag="v0.41.0")
        commit(pub, {"changelog.d/a.feat.md": "加了安装程序\nAn installer", "changelog.d/b.fix.md": "修好了\nFixed"}, "两条 (#2)")
        log = root / "config" / "changelog.json"
        log.parent.mkdir()
        held = log.with_name(release.HELD_FILE)
        release.save(log, [{"version": "v0.41.0", "build": 41, "min_automas": "5.7.0", "changes": {"修复": ["旧版"]}}])
        def collect(version, **more):
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                collect_fixture(SimpleNamespace(**{"build": "mas41", "patch": 0, "version": version, "changelog": str(log),
                                                           "repository": str(pub), "note": [], "note_en": [],
                                                           "min_automas": None, "hold": [], **more}))
            return printed.getvalue()
        said = collect("0.41.1", hold=["ModAVD:a.feat.md"])
        self.assertIn("held back for v0.41.1 (changelog-held.json): a.feat.md", said)
        self.assertEqual(release.load(log)[0]["changes"], {"修复": ["修好了 (#2)"]})
        self.assertEqual(release.load(held), {"v0.41.1": {"ModAVD": ["a.feat.md"]}})
        collect("0.41.1")
        self.assertEqual(release.load(log)[0]["changes"], {"修复": ["修好了 (#2)"]})
        before = (log.read_bytes(), held.read_bytes())
        for bad, why in [(["ModAVD:nope.fix.md"], "not in this release"), (["a.feat.md"], "--hold takes"),
                         (["ModAVDManager:a.feat.md"], "not in this release")]:
            with self.assertRaisesRegex(ValueError, why):
                collect("0.41.1", hold=bad)
        self.assertEqual((log.read_bytes(), held.read_bytes()), before)
        # released with the hold: the next release keeps holding it until --unhold, then announces it (it was not in
        # the notes), not the others
        git(pub, "tag", "v0.41.1")
        commit(pub, {"x.txt": "x"}, "别的 (#3)")
        said = collect("0.41.2", note=["更新前先关机"], note_en=["Shut down first"])
        self.assertIn("ModAVD: still held from v0.41.1 (changelog-held.json)", said)
        self.assertEqual(release.load(held)["v0.41.2"], {"ModAVD": ["a.feat.md"]})
        collect("0.41.2", unhold=["ModAVD:a.feat.md"])
        self.assertEqual(release.load(log)[0]["changes"], {"新增": ["加了安装程序 (#2)"], "说明": ["更新前先关机"]})
        self.assertEqual(release.load(log)[0]["changes_en"], {"New": ["An installer (#2)"], "Notes": ["Shut down first"]})
        # "none" clears this version's hold and keeps the others; no hold left removes the file
        release.save(held, {"v0.41.2": {"ModAVD": ["b.fix.md"]}, "v0.41.1": {"ModAVD": ["a.feat.md"]}})
        collect("0.41.2", hold=["none"])
        self.assertEqual(release.load(held), {"v0.41.1": {"ModAVD": ["a.feat.md"]}})
        release.save(held, {"v0.41.2": {"ModAVD": ["a.feat.md"]}})
        collect("0.41.2", hold=["none"], note=["更新前先关机"], note_en=["Shut down first"])
        self.assertFalse(held.exists())

    def test_changelog_hold_carries_over(self):
        """Files the previous release held by hand stay held in the next one until --unhold (0.54.0 -> 0.54.1: the
        manager's 576-next-keymap-live.fix.md came back); ones it held only automatically (-KeepIncoming) do not."""
        root = self.folder()
        pub, mgr, log = root / "pub", root / "mgr", root / "config" / "changelog.json"
        log.parent.mkdir()
        held = log.with_name(release.HELD_FILE)
        keymap = "576-next-keymap-live.fix.md"
        self.commit_files(pub, {"changelog.d/README.md": b"readme", "changelog.d/keep.feat.md": "保留的\nKept".encode(),
                                "changelog.d/auto.fix.md": "自动保留的\nAuto".encode()}, "v0.54.0", "上一版 (#1)")
        self.commit_files(pub, {"changelog.d/new.fix.md": "新修的\nNew fix".encode()}, message="新修 (#2)")
        self.commit_files(mgr, {"changelog.d/README.md": b"readme", f"changelog.d/{keymap}": "按键映射实时生效\nKeymap live".encode(),
                                "internal/buildinfo/buildinfo.go": b'package buildinfo\n\nvar Version = "0.54.0"\n'},
                          "v0.54.0", "按键映射 (#520)")
        self.commit_files(mgr, {"changelog.d/535-probe.fix.md": "联网检测修好了\nProbe fixed".encode(),
                                "internal/buildinfo/buildinfo.go": b'package buildinfo\n\nvar Version = "0.54.1"\n'},
                          message="联网检测 (#535)")
        release.save(log, [{"version": "v0.54.0", "build": "0.53.0", "min_automas": "5.9.0", "changes": {"修复": ["旧版"]}}])
        release.save(held, {"v0.54.0": {"ModAVD": ["auto.fix.md", "keep.feat.md"], "ModAVDManager": [keymap],
                                        release.AUTO_HELD: ["auto.fix.md"]}})

        def collect(**more):
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                collect_fixture(SimpleNamespace(**{"build": "0.53", "version": "0.54.1", "changelog": str(log),
                                                           "repository": str(pub), "note": [], "note_en": [],
                                                           "min_automas": None, "hold": [], **more}),
                                [("ModAVDManager", mgr, "HEAD", "ModAVD/ModAVDManager", "0.54.1", "v0.54.0")])
            return printed.getvalue()

        def notes():
            return sorted(line for lines in release.load(log)[0]["changes"].values() for line in lines)

        said = collect()
        self.assertIn(f"ModAVDManager: still held from v0.54.0 (changelog-held.json), let go with -Unhold "
                      f"ModAVDManager:<file>: {keymap}", said)
        self.assertEqual(release.load(held)["v0.54.1"], {"ModAVD": ["keep.feat.md"], "ModAVDManager": [keymap]})
        self.assertEqual(notes(), ["新修的 (#2)", "联网检测修好了 (ModAVD/ModAVDManager#535)", "自动保留的 (#1)"])
        # an explicit -Hold adds to what carries over
        collect(hold=["ModAVD:new.fix.md"])
        self.assertEqual(release.load(held)["v0.54.1"], {"ModAVD": ["keep.feat.md", "new.fix.md"], "ModAVDManager": [keymap]})
        # --unhold announces it and is remembered on a rerun without it
        collect(unhold=[f"ModAVDManager:{keymap}"])
        self.assertIn("按键映射实时生效 (ModAVD/ModAVDManager#520)", notes())
        self.assertEqual(release.load(held)["v0.54.1"], {"ModAVD": ["keep.feat.md", "new.fix.md"],
                                                         release.UNHELD: [f"ModAVDManager:{keymap}"]})
        collect()
        self.assertIn("按键映射实时生效 (ModAVD/ModAVDManager#520)", notes())
        # an explicit -Hold of the same file wins again
        collect(hold=[f"ModAVDManager:{keymap}"])
        self.assertEqual(release.load(held)["v0.54.1"], {"ModAVD": ["keep.feat.md"], "ModAVDManager": [keymap]})
        before = (log.read_bytes(), held.read_bytes())
        for bad, why in [(dict(unhold=["ModAVD:new.fix.md"]), "not held"),
                         (dict(hold=["ModAVD:new.fix.md"], unhold=["ModAVD:new.fix.md"]), "both held and unheld"),
                         (dict(unhold=["new.fix.md"]), "--unhold takes")]:
            with self.assertRaisesRegex(ValueError, why):
                collect(**bad)
        self.assertEqual((log.read_bytes(), held.read_bytes()), before)
        # "none" holds nothing, carried-over files included
        collect(hold=["none"])
        self.assertNotIn("v0.54.1", release.load(held))
        self.assertEqual(len(notes()), 5)

    def test_keep_incoming_pr(self):
        drag, socket = "window/windows-keymap-sequence-drag", "window/windows-socket-inheritance"
        keep = [drag, socket]
        patch = f"incoming/{drag}/0001-drag.patch"
        tests = [f"incoming/{socket}/0003-retry.patch", "package/tests/test-bridge-sync.ps1"]
        self.assertEqual(release.kept_topics(tests, keep), [socket])
        self.assertEqual(release.kept_topics([patch, *tests], keep), keep)
        for extra in ["docs/guide.md", "README.en.md", ".github/workflows/check.yml", "scripts/test_checks.py",
                      "assets/screenshot.png", "tests/check.py", "incoming/README.md"]:
            self.assertEqual(release.kept_topics([patch, extra], keep), [drag], extra)
        self.assertEqual(release.kept_topics(["docs/guide.md"], keep), [])
        self.assertEqual(release.kept_topics(tests, []), [])
        self.assertEqual(release.kept_topics(["changelog.d/x.fix.md", tests[1]], keep), [])
        for other in ["incoming/window/windows-keymap-sequence-drag-extra/x.patch", "package/modavd-bridge.ps1",
                      "package/LICENSE", "bridge/src/x.c", "prefetch/src/prefetch.c", "bridge/README.md",
                      "tools/pubrel/config/own-sources-NOTICE.txt", "docs-extra/guide.md"]:
            self.assertEqual(release.kept_topics([patch, other], keep), [], other)
        with mock.patch.object(release, "PACKAGE_TOOLS", [tests[1].removeprefix("package/")]):
            self.assertEqual(release.kept_topics(tests, keep), [])

    def test_keep_incoming_from_before_the_two_folders(self):
        """incoming/<topic> became incoming/engine/<topic> and incoming/window/<topic>. A held topic still holds the notes of the
        commit that brought it in, and the move is not taken for that commit."""
        keep = ["window/drag", "engine/spin"]
        self.assertEqual(release.kept_topics(["incoming/drag/0001.patch", "changelog.d/drag.fix.md"], keep), ["window/drag"])
        self.assertEqual(release.kept_topics(["incoming/drag/0001.patch", "incoming/engine/spin/0001.patch"], keep), ["engine/spin", "window/drag"])
        # moved to the other folder since, or kept by its plain name as on a release branch from before
        self.assertEqual(release.kept_topics(["incoming/engine/drag/0001.patch"], keep), ["window/drag"])
        self.assertEqual(release.kept_topics(["incoming/window/drag/0001.patch"], ["drag"]), ["drag"])
        self.assertTrue(release.is_kept("drag", keep) and release.is_kept("window/drag", ["drag"]) and release.is_kept("window/spin", keep))
        self.assertFalse(release.is_kept("drag-more", keep) or release.is_kept("window/other", keep) or release.is_kept("engine", keep))
        for path in ("incoming/other/0001.patch", "incoming/engine/other/0001.patch", "incoming/window/drag-more/0001.patch",
                     "incoming/window/drag", "incoming/drag", "incoming/README.txt"):
            self.assertEqual(release.kept_topics([path], keep), [], path)
        pub = self.folder() / "pub"
        self.commit_files(pub, {"changelog.d/README.md": b"notes"}, "v0.51.1")
        self.commit_files(pub, {"incoming/drag/0001.patch": b"drag", "changelog.d/drag.fix.md": "拖动\nDrag".encode()},
                          message="拖动 (#549)\n\nRefs ModAVD/ModAVD#5")
        (pub / "incoming/window").mkdir()
        release.git(pub, "mv", "incoming/drag", "incoming/window/drag")
        self.commit_files(pub, {}, message="分目录 (#550)")
        (pub / "incoming/engine").mkdir()
        release.git(pub, "mv", "incoming/window/drag", "incoming/engine/drag")
        self.commit_files(pub, {}, message="放错了 (#551)")
        release.git(pub, "mv", "incoming/engine/drag", "incoming/window/drag")
        self.commit_files(pub, {}, message="放回来 (#552)")
        held = set()
        self.assertEqual(release.new_fragments(pub, "HEAD", "", "0.52.0", keep_incoming=["window/drag"], auto_held=held), ([], "v0.51.1"))
        self.assertEqual(held, {"drag.fix.md"})
        self.assertEqual(release.classic_hold_context(pub, "window/drag"),
                         {"topic": "window/drag", "fragments": ["changelog.d/drag.fix.md"], "prs": [549], "refs": True})
        self.assertEqual(list(release.incoming_topics(pub)), ["window/drag"])

    def test_incoming_of_a_release_branch_from_before_the_two_folders(self):
        """The tools come from main, the package content from release/<X>.<Y> or a registered commit: release/0.59 still has its
        topics directly in incoming/, and the names given to --keep-incoming are the present ones."""
        root = self.folder()
        pub, src, out = self.next_incoming_fixture(root)
        for kind, topic in (("engine", "classic-only"), ("engine", "fix-engine"), ("window", "fix-window"), ("window", "window-reuse")):
            release.git(pub, "mv", f"incoming/{kind}/{topic}", f"incoming/{topic}")
        later = self.commit_patch(src, "later.txt", "later\n", "for a later package", self.CONTRIBUTOR)
        self.commit_files(pub, {"incoming/linux-window/0001-later.patch": later})
        args = SimpleNamespace(output=out, repository=pub, next_only=True, keep_incoming=[])
        with self.assertRaisesRegex(ValueError, r"\['linux-window/0001-later.patch'\]. Import group hints: linux-window -> unknown"):
            release.incoming(args)
        args.keep_incoming = ["window/linux-window"]
        release.incoming(args)
        log = {e["topic"]: e for e in release.load(out / "logs/incoming.json")}
        self.assertEqual(log["linux-window"], {"topic": "linux-window", "kept": True})
        self.assertEqual(log["classic-only"]["reason"], "classic-series-not-shipped")
        self.assertEqual(sorted(p.parent.name for p in (pub / "incoming").rglob("*.patch")), ["classic-only", "linux-window"])
        self.assertEqual(release.git(pub, "diff", "--cached", "--name-only").splitlines(),
                         ["incoming/fix-engine/0001-engine.patch", "incoming/fix-window/0001-window.patch",
                          "incoming/window-reuse/0001-gfxstream.patch"])

    def test_keep_incoming_renamed_fragment(self):
        pub = self.folder() / "pub"
        self.commit_files(pub, {"changelog.d/README.md": b"notes"}, "v0.51.1")
        self.commit_files(pub, {"incoming/window/drag/0001.patch": b"drag", "changelog.d/drag.fix.md": "拖动\nDrag".encode()},
                          message="拖动 (#549)")
        self.commit_files(pub, {"changelog.d/drag.fix.md": "拖动\nDrag a tap".encode()}, message="改措辞")
        renamed = "keymap.fix.md"
        (pub / "changelog.d/drag.fix.md").rename(pub / "changelog.d" / renamed)
        self.commit_files(pub, {}, message="只改文件名 (#550)")
        held = set()
        self.assertEqual(release.new_fragments(pub, "HEAD", "", "0.52.0", keep_incoming=["window/drag"], auto_held=held),
                         ([], "v0.51.1"))
        self.assertEqual(held, {renamed})
        # Shipping the topic later should credit the original PR, not the rename.
        self.assertEqual(release.new_fragments(pub, "HEAD", "", "0.52.0"),
                         ([("修复", "拖动 (#549)", "Drag a tap (#549)")], "v0.51.1"))

    def test_notes_wait_for_the_package_of_their_platform(self):
        pub = self.folder() / "pub"
        table = "tools/pubrel/config/package-inputs.json"
        self.commit_files(pub, {"changelog.d/README.md": b"notes", table: b'{"version": "0.59.0", "win-x64": {"a": 1}}'}, "v0.60.0")
        pin = lambda windows, linux, mac=None: json.dumps({"version": "0.59.0", "win-x64": {"a": windows}, "linux-x64": {"version": linux},
                                                           **({"macos-arm64": {"version": mac}} if mac else {})}).encode()
        for name, files, message in (
                ("update", {"ports/linux/update.py": b"x", "tests/linux/test_update.py": b"x", ".github/workflows/check.yml": b"x"}, "更新 (#8)"),
                ("package", {table: pin(1, "0.61.0"), "docs/linux.md": b"x"}, "登记 (#9)"),
                ("both", {"ports/linux/update.py": b"y", "package/a": b"x"}, "两边 (#10)"),
                ("engine", {table: pin(2, "0.61.0")}, "引擎 (#11)"),
                ("pins", {table: pin(3, "0.61.1"), "ports/linux/update.py": b"z"}, "都登记 (#12)"),
                ("app", {"ports/macos/package.py": b"x", "tests/macos/smoke.py": b"x", "tests/contracts/a.json": b"x", "docs/macos/a.md": b"x"}, "应用 (#14)"),
                ("dmg", {table: pin(3, "0.61.1", "0.61.0")}, "登记 Mac (#15)"),
                ("ports", {"ports/macos/package.py": b"y", "ports/linux/update.py": b"y"}, "两个平台 (#16)"),
                ("docs", {"docs/a.md": b"x"}, "只有文档 (#13)")):
            self.commit_files(pub, {**files, f"changelog.d/{name}.fix.md": f"{name} 的说明\n{name}".encode()}, message=message)
        items = lambda **more: {zh.split()[0] for _, zh, _ in release.new_fragments(pub, "HEAD", "", "0.61.0", **more)[0]}
        always, linux, mac = {"both", "docs", "engine", "pins"}, {"package", "update"}, {"app", "dmg"}
        for platforms, held_now in ((["win-x64"], linux | mac | {"ports"}), (["win-x64", "linux-x64"], mac), (["win-x64", "macos-arm64"], linux),
                                    (["win-x64", "linux-x64", "macos-arm64"], set()), (None, set())):
            held = set()
            with self.subTest(platforms=platforms):
                self.assertEqual(items(platforms=platforms, auto_held=held), (always | linux | mac | {"ports"}) - held_now)
                self.assertEqual(held, {f"{name}.fix.md" for name in held_now})

        # Held by the releases without the package, announced by the first one with it.
        log = pub.parent / "changelog.json"
        release.save(log, [{"version": "v0.60.0", "build": "0.51.0", "min_automas": "5.9.0-beta.1", "changes": {"修复": ["旧版"]}}])

        def collect(version, platforms, hold=()):
            collect_fixture(SimpleNamespace(build="0.51", version=version, changelog=str(log), repository=str(pub), note=[],
                                            min_automas=None, hold=hold, platforms=platforms))
            return {zh.split()[0] for zh in release.load(log)[0]["changes"]["修复"]}

        self.assertEqual(collect("0.61.0", ["win-x64"]), always)
        self.assertEqual(collect("0.61.0", ["win-x64"], ["none"]), always | linux | mac | {"ports"})
        collect("0.61.0", ["win-x64"])
        release.git(pub, "tag", "v0.61.0")
        self.commit_files(pub, {"package/b": b"x"})
        self.assertEqual(collect("0.61.1", ["win-x64", "linux-x64"]), linux | {"ports"})
        release.git(pub, "tag", "v0.61.1")
        self.commit_files(pub, {"package/c": b"x"})
        self.assertEqual(collect("0.61.2", ["win-x64", "macos-arm64"]), mac)

    def test_incoming_pr_names_the_platforms_it_is_only_for(self):
        pub = self.folder() / "pub"
        table = "tools/pubrel/config/package-inputs.json"
        self.commit_files(pub, {"README.md": b"x"})
        self.commit_files(pub, {table: b'{"linux-x64": {}}'})
        head = release.git(pub, "rev-parse", "HEAD")

        def ask(paths, commit=head):
            with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(paths))), contextlib.redirect_stdout(io.StringIO()) as printed:
                release.incoming_pr_command(SimpleNamespace(keep_incoming=[], repository=str(pub), commit=commit))
            return json.loads(printed.getvalue())["platforms"]
        self.assertEqual(ask([table, "changelog.d/a.feat.md"]), ["linux-x64"])
        self.assertEqual(ask(["ports/linux/a", "docs/a.md", "README.md"]), ["linux-x64"])
        self.assertEqual(ask(["ports/macos/a", "tests/macos/b", ".github/workflows/a.yml"]), ["macos-arm64"])
        self.assertEqual(ask(["ports/macos/a", table]), ["linux-x64", "macos-arm64"])
        self.assertEqual(ask([table], "f" * 40), [])
        for paths in (["changelog.d/a.fix.md"], ["tests/contracts/a.json"], ["ports/linux/a", "package/a"], ["ports/macos/a", "package/a"], ["ports/other/a"], ["ports/macos.md"]):
            self.assertEqual(ask(paths), [], paths)

    def test_keep_incoming_changelog(self):
        root = self.folder()
        pub, log = root / "pub", root / "changelog.json"
        held = log.with_name(release.HELD_FILE)
        release.save(log, [{"version": "v0.51.1", "build": "0.51.0", "min_automas": "5.9.0-beta.1",
                            "changes": {"修复": ["旧版"]}}])
        topic = "window/windows-keymap-sequence-drag"
        fragment = "483-sequence-drag.fix.md"
        self.commit_files(pub, {"changelog.d/README.md": b"readme"}, "v0.51.1")
        self.commit_files(pub, {f"incoming/{topic}/0001-drag.patch": b"drag",
                                f"changelog.d/{fragment}": "拖动 (#483)\nDrag".encode()}, message="拖动 (#549)")
        self.commit_files(pub, {f"changelog.d/{fragment}": "拖动 (#483)\nDrag a tap".encode()})
        self.commit_files(pub, {"incoming/window/windows-socket-inheritance/0003-retry.patch": b"retry",
                                "package/tests/test-bridge-sync.ps1": b"test"}, message="重试 (#563)")
        self.commit_files(pub, {f"incoming/{topic}/0002-mixed.patch": b"mixed", "package/modavd-bridge.ps1": b"ship",
                                "changelog.d/mixed.fix.md": "混合\nMixed".encode()}, message="混合 (#564)")
        self.commit_files(pub, {"changelog.d/manual.fix.md": "另一个\nAnother".encode()})

        def collect(version="0.52.0", keep=(), hold=()):
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                collect_fixture(SimpleNamespace(build="0.51", version=version, changelog=str(log),
                                                        repository=str(pub), note=[], min_automas=None,
                                                        keep_incoming=keep, hold=hold))
            return printed.getvalue()

        collect()
        self.assertFalse(held.exists())
        self.assertEqual(len(release.load(log)[0]["changes"]["修复"]), 3)
        keep = [topic, "window/windows-socket-inheritance"]
        said = collect(keep=keep, hold=["ModAVD:manual.fix.md"])
        self.assertIn(f"automatically held back {fragment} for v0.52.0: incoming/{topic}", said)
        self.assertEqual(release.load(held)["v0.52.0"]["ModAVD"], [fragment, "manual.fix.md"])
        self.assertEqual(release.load(log)[0]["changes"], {"修复": ["混合 (#564)"]})
        self.assertEqual(release.load(held)["v0.52.0"][release.AUTO_HELD], [fragment])
        # Rerun before tagging: ship drag, keep socket and retain the manual hold. Both languages must agree.
        collect(keep=keep[1:])
        self.assertEqual(release.load(held), {"v0.52.0": {"ModAVD": ["manual.fix.md"]}})
        self.assertEqual(release.load(log)[0]["changes"], {"修复": ["拖动 (#483)", "混合 (#564)"]})
        self.assertEqual(release.load(log)[0]["changes_en"], {"Fixed": ["Drag a tap (#483)", "Mixed (#564)"]})
        collect(keep=keep)
        before = (log.read_bytes(), held.read_bytes())
        collect(keep=keep)
        self.assertEqual((log.read_bytes(), held.read_bytes()), before)
        # An explicit hold on the very same file wins, even after all automatic holds are released.
        collect(keep=keep, hold=[f"ModAVD:{fragment}"])
        collect()
        self.assertEqual(release.load(held), {"v0.52.0": {"ModAVD": [fragment]}})
        collect(keep=keep, hold=["none"])
        self.assertFalse(held.exists())
        self.assertEqual(len(release.load(log)[0]["changes"]["修复"]), 3)
        collect(keep=keep)
        self.assertEqual(release.load(held)["v0.52.0"]["ModAVD"], [fragment])
        collect()
        self.assertFalse(held.exists())
        self.assertEqual(len(release.load(log)[0]["changes"]["修复"]), 3)
        collect(keep=keep)
        release.git(pub, "tag", "v0.52.0")
        prior = held.read_bytes()
        collect("0.52.1")
        self.assertEqual(held.read_bytes(), prior)
        self.assertEqual(release.load(log)[0]["changes_en"], {"Fixed": ["Drag a tap (#483)"]})

    def test_next_bridge_opt_out_holds_pending_notes(self):
        root = self.folder()
        repo, log = root / "modavd", root / "changelog.json"
        held = log.with_name(release.HELD_FILE)
        release.save(log, [{"version": "v0.51.0", "build": "0.51.0", "min_automas": "5.9.0-beta.1",
                            "changes": {"修复": ["旧版"]}}])
        self.commit_files(repo, {"a": b"base"}, "v0.51.0")
        fragment = release.NEXT_BRIDGE_FRAGMENT
        self.commit_files(repo, {f"changelog.d/{fragment}": "桥功能\nNext bridge feature\n".encode(),
                                 "changelog.d/manual.fix.md": "暂缓\nDeferred\n".encode(),
                                 "changelog.d/unrelated.fix.md": "其他\nOther\n".encode()}, message="Next bridge (#640)")
        args = SimpleNamespace(version="0.51.1", build="0.51", changelog=str(log), repository=str(repo),
                               note=[], min_automas=None, no_next_bridge=False, hold=["ModAVD:manual.fix.md"])
        with contextlib.redirect_stdout(io.StringIO()):
            collect_fixture(args)
            announced = release.load(log)[0]
            self.assertIn("Next bridge feature", str(announced["changes_en"]))
            args.no_next_bridge, args.hold = True, []
            with self.assertRaisesRegex(ValueError, "rerun collect-changelog.ps1 -NoNextBridge"):
                release.require_next_bridge_hold(args, announced)
            collect_fixture(args)
            current = release.load(log)[0]
            self.assertNotIn("桥功能", str(current))
            self.assertNotIn("Next bridge feature", str(current))
            self.assertEqual(release.load(held)["v0.51.1"], {"ModAVD": [fragment, "manual.fix.md"],
                                                             release.AUTO_HELD: [fragment]})
            frozen = log.read_bytes(), held.read_bytes()
            release.require_next_bridge_hold(args, current)
            with self.assertRaisesRegex(ValueError, "not held"):
                release.require_next_bridge_hold(args, announced)  # stale notes, despite a recorded hold
            collect_fixture(args)
            self.assertEqual((log.read_bytes(), held.read_bytes()), frozen)
            args.no_next_bridge = False
            collect_fixture(args)
            self.assertIn("Next bridge feature", str(release.load(log)[0]["changes_en"]))
            self.assertEqual(release.load(held)["v0.51.1"], {"ModAVD": ["manual.fix.md"]})
            # Explicit manual hold on the same fragment does not get turned into an automatic hold.
            args.no_next_bridge, args.hold = True, [f"ModAVD:{fragment}"]
            collect_fixture(args)
            args.no_next_bridge, args.hold = False, []
            collect_fixture(args)
            self.assertEqual(release.load(held)["v0.51.1"], {"ModAVD": [fragment]})
            # Clearing manual holds never forces an expressly omitted binary into the notes.
            args.no_next_bridge, args.hold = True, ["none"]
            collect_fixture(args)
            self.assertEqual(release.load(held)["v0.51.1"], {"ModAVD": [fragment], release.AUTO_HELD: [fragment]})
            release.git(repo, "tag", "v0.51.1")
            args.version, args.no_next_bridge, args.hold = "0.51.2", False, []
            collect_fixture(args)
            self.assertIn("Next bridge feature", str(release.load(log)[0]["changes_en"]))
            self.assertEqual(release.load(held)["v0.51.1"], {"ModAVD": [fragment], release.AUTO_HELD: [fragment]})

    def test_previous_release_by_version(self):
        """The previous release is the release tag of the highest version below this one, not the nearest tag going
        back: ModAVDManager's v0.43.0 is on release/0.43 only, so release/0.44, cut from main, does not descend from it
        (ModAVD#277). Legacy and suffixed tags are no release; a component at another version is not rebuilt; the host
        IME, which writes no version, is compared with its highest release tag that is not on the commit itself."""
        root = self.folder()
        git = release.git
        def commit(repo, files, message, tag=None):
            repo.mkdir(exist_ok=True)
            for rel, text in files.items():
                (repo / rel).parent.mkdir(parents=True, exist_ok=True)
                (repo / rel).write_bytes(text.encode("utf-8"))
            if not (repo / ".git").exists():
                git(repo, "init", "-q")
            git(repo, "add", "-A")
            git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", message)
            if tag:
                git(repo, "tag", tag)
            return git(repo, "rev-parse", "HEAD")
        def cut(repo, branch, files, message, tag=None):
            """a release commit on a new `branch` off the checked-out one, which stays checked out (squash merges only:
            it never comes back)"""
            main = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
            git(repo, "checkout", "-q", "-b", branch)
            head = commit(repo, files, message, tag)
            git(repo, "checkout", "-q", main)
            return head
        manager_version = lambda v: {"internal/buildinfo/buildinfo.go": f'package buildinfo\n\nvar Version = "{v}"\n'}

        # ModAVDManager: v0.42.0 is on main, v0.43.0 only on release/0.43
        mgr = root / "manager"
        commit(mgr, {"changelog.d/README.md": "怎么写", "changelog.d/a42.fix.md": "0.42 修的\nFixed in 0.42",
                     **manager_version("0.42.0")}, "0.42 (#1)", tag="v0.42.0")
        commit(mgr, {"changelog.d/a43.feat.md": "0.43 加的\nAdded in 0.43"}, "0.43 的功能 (#2)")
        cut(mgr, "release/0.43", {**manager_version("0.43.0"), "release/0.43.0.SHA256SUMS.txt": "x"}, "发版：0.43.0 (#3)",
            tag="v0.43.0")
        # main goes on: the English line of a released file may change, a new file is the next release's
        commit(mgr, {"changelog.d/a43.feat.md": "0.43 加的\nAdded in 0.43, in better English"}, "英文改一下 (#4)")
        commit(mgr, {"changelog.d/a44.fix.md": "0.44 修的\nFixed in 0.44"}, "0.44 的修复 (#5)")
        head = cut(mgr, "release/0.44", manager_version("0.44.0"), "发版：0.44.0 (#6)")
        git(mgr, "update-ref", "refs/remotes/upstream/release/0.44", head)
        # going back by ancestry finds v0.42.0, which would announce 0.43 again
        self.assertEqual(git(mgr, "describe", "--tags", "--abbrev=0", "--match", "v[0-9]*", head), "v0.42.0")
        self.assertEqual(release.previous_release(mgr, head, "0.44.0"), "v0.43.0")
        self.assertEqual(release.new_fragments(mgr, head, "ModAVD/ModAVDManager", "0.44.0"),
                         ([("修复", "0.44 修的 (ModAVD/ModAVDManager#5)", "Fixed in 0.44 (ModAVD/ModAVDManager#5)")], "v0.43.0"))

        # ModAVD: the legacy v37.2.10-masNN tags and a pre-release are no release (nor above the previous one)
        emu = root / "emu"
        commit(emu, {"changelog.d/README.md": "怎么写", "changelog.d/old.fix.md": "很早修的\nFixed long ago"}, "mas32",
               tag="v37.2.10-mas32")
        git(emu, "tag", "v37.2.10-mas30")
        commit(emu, {"changelog.d/b43.fix.md": "0.43 修的\nFixed in 0.43"}, "0.43 (#10)", tag="v0.43.0")
        commit(emu, {"changelog.d/b44.feat.md": "0.44 加的\nAdded in 0.44"}, "0.44 (#11)", tag="v0.44.0-rc1")
        git(emu, "tag", "v37.2.10-mas33")
        self.assertEqual(sorted(release.release_tags(emu)), ["v0.43.0"])
        self.assertEqual(release.new_fragments(emu, "HEAD", "", "0.44.0"),
                         ([("新增", "0.44 加的 (#11)", "Added in 0.44 (#11)")], "v0.43.0"))
        self.assertEqual(release.new_fragments(emu, "HEAD", "", None)[1], "v0.43.0")

        # The IME moved from standalone v1.0.0 to aligned releases. Its branch head is already tagged.
        ime = root / "ime"
        commit(ime, {"changelog.d/README.md": "怎么写", "changelog.d/d.feat.md": "输入法加的\nAdded in the IME",
                     release.IME_MANIFEST: '<manifest android:versionName="1.0" android:versionCode="1"/>'}, "1.0.0 (#1)",
               tag="v1.0.0")
        commit(ime, {"changelog.d/e.fix.md": "输入法修的\nFixed in the IME",
                     release.IME_MANIFEST: '<manifest android:versionName="0.44.0"/>'}, "输入法 (#13)", tag="v0.44.0")

        log = root / "changelog.json"
        released = {"version": "v0.43.0", "build": "0.43.0", "min_automas": "5.9.0-beta.1",
                    "changes": {"新增": ["0.43 加的"]}, "changes_en": {"New": ["Added in 0.43"]}}
        release.save(log, [released])
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            collect_fixture(SimpleNamespace(build="0.44", patch=0, version="0.44.0", changelog=str(log),
                                                    repository=emu, note=[], note_en=[], min_automas=None), [
                                ("ModAVDManager", mgr, head, "ModAVD/ModAVDManager", "0.44.0", "v0.43.0"),
                                ("ModAVDHostIME", ime, "HEAD", "ModAVD/ModAVDHostIME", "0.44.0", "v1.0.0"),
                            ])
        said = printed.getvalue()
        entry = release.load(log)[0]
        self.assertEqual((entry["version"], entry["changes"]),
                         ("v0.44.0", {"新增": ["0.44 加的 (#11)"],
                                      "修复": ["0.44 修的 (ModAVD/ModAVDManager#5)", "输入法修的 (ModAVD/ModAVDHostIME#13)"]}))
        self.assertEqual(release.load(log)[1:], [released])
        for part in ["ModAVD since v0.43.0: 1 new", "ModAVDManager since v0.43.0: 1 new", "ModAVDHostIME since v1.0.0: 1 new"]:
            self.assertIn(part, said)

        # a released Chinese line is still checked, against the new previous release
        commit(mgr, {"changelog.d/a43.feat.md": "0.43 加的，又改了\nAdded in 0.43"}, "改了发过的 (#7)")
        changed = cut(mgr, "release/0.44-again", manager_version("0.44.0"), "发版 (#8)")
        with self.assertRaisesRegex(ValueError, r"a43\.feat\.md: 中文那一行和已经发过的 v0\.43\.0 不同"):
            release.new_fragments(mgr, changed, "p", "0.44.0")
        # collected again once tagged, the release still compares with the one before
        git(emu, "tag", "v0.44.0")
        self.assertEqual(release.new_fragments(emu, "HEAD", "", "0.44.0")[1], "v0.43.0")
        # a release tag above the previous one that is not on the commit is refused, not compared against
        commit(emu, {"a.txt": "x"}, "发版以后")
        with self.assertRaisesRegex(ValueError, r"v0\.44\.0 is newer than the previous release v0\.43\.0 but not on the commit"):
            release.new_fragments(emu, "HEAD", "", "0.44.0")
        self.assertEqual(release.new_fragments(emu, "HEAD", "", "0.44.1"), ([], "v0.44.0"))
        git(emu, "tag", "v0.45.0", "HEAD~1")
        with self.assertRaisesRegex(ValueError, r"v0\.45\.0 比上一版 v0\.44\.0 新"):
            release.new_fragments(emu, "HEAD", "", "0.44.1")



    def test_changes_and_changelog(self):
        path = self.folder()
        log = path / "changelog.json"
        entry = lambda v, b: {"version": v, "build": b, "min_automas": None, "changes": {"修复": ["a"]}}
        release.save(log, [entry("v0.34.0", 34), entry("v0.33.0", 33), entry("v0.32.0", 32)])
        self.assertEqual([e["version"] for e in release.read_changelog(log, "0.33.0", 33)], ["v0.33.0", "v0.32.0"])
        for bad in [[entry("v0.32.0", 32)], [entry("v0.32.0", 32), entry("v0.33.0", 33)], [entry("v0.33.0", 34)]]:
            release.save(log, bad)
            with self.assertRaises(ValueError):
                release.read_changelog(log, "0.33.0", 33)
        # since 0.41 the version counts on its own; the entries up to 0.40 still have build == the middle
        release.save(log, [entry("v0.42.0", 41), entry("v0.41.1", 40), entry("v0.41.0", 40), entry("v0.40.0", 40),
                           entry("v0.39.0", 39)])
        self.assertEqual([e["version"] for e in release.read_changelog(log, "0.41.1", 40)],
                         ["v0.41.1", "v0.41.0", "v0.40.0", "v0.39.0"])
        self.assertEqual(release.read_changelog(log, "0.42.0", 41)[0]["build"], 41)
        self.assertEqual(release.read_changelog(log, "0.41.0", 40)[0]["version"], "v0.41.0")
        for version, number in [("0.41.1", 41), ("0.42.0", 40), ("0.41.0", 41)]:
            with self.assertRaisesRegex(ValueError, "differs from -Build"):
                release.read_changelog(log, version, number)
        for build in [0, "40", True, None]:
            release.save(log, [entry("v0.41.0", 40), entry("v0.40.0", build)])
            with self.assertRaisesRegex(ValueError, "positive integer"):
                release.read_changelog(log, "0.41.0", 40)
        # still newest first, without duplicates
        for bad in [[entry("v0.41.0", 40), entry("v0.41.1", 40)], [entry("v0.41.0", 40), entry("v0.41.0", 41)]]:
            release.save(log, bad)
            with self.assertRaises(ValueError):
                release.read_changelog(log, "0.41.0", 40)
        # changes_en, when there, is the English of every item: same categories by their English names, same counts
        release.save(log, [{**entry("v0.41.0", 40), "changes_en": {"Fixed": ["a"]}}, entry("v0.40.0", 40)])
        release.read_changelog(log, "0.41.0", 40)
        for english in [{}, {"修复": ["a"]}, {"Fixed": []}, {"Fixed": ["a", "b"]}, {"Fixed": ["a"], "New": ["b"]},
                        {"Fixed": ["a -- b"]}, {"Fixed": ["a\nb"]}, {"Fixed": [""]}, {"Fixed": "a"}, ["a"]]:
            release.save(log, [{**entry("v0.41.0", 40), "changes_en": english}])
            with self.assertRaises(ValueError, msg=english):
                release.read_changelog(log, "0.41.0", 40)
        release.save(log, [{**entry("v0.41.0", 40), "changes_en": {"Fixed": ["a"]}, "extra": 1}])
        with self.assertRaisesRegex(ValueError, "needs exactly"):
            release.read_changelog(log, "0.41.0", 40)


KSU_FILE = "a14-api34-6.1_kernelsu-v3.3.1_kernelsu.ko"
KSU_OLD, KSU_NEW = "1" * 64, "2" * 64


def profile_go(tag, size, digest):
    return (f'package kernelsu\n\nconst (\n\tComponentVersion  = "3.3.1"\n\tOfficialLKMSize        = {size}\n'
            f'\tOfficialLKMSHA256      = "{digest}"\n\tOfficialLKMDownloadURL = "https://github.com/ModAVD/ModAVDKernelSU/'
            f'releases/download/{tag}/{KSU_FILE}"\n)\n').encode()


def targets_json(size, digest):
    return json.dumps({"targets": [{"id": "a14-api34-6.1", "ksu_version": "v3.3.1", "lkm_size": size,
                                    "lkm_sha256": digest}]}).encode()


NEXT_KSU_FILE = "a17-api37-6.12_kernelsu-v3.3.2_kernelsu.ko"
NEXT_KSU_BYTES = {"ksuinit": b"init", "kernelsu.ko": b"module", "ksud": b"daemon", "manager.apk": b"testapk"}


def next_profile_go(*, manager=True):
    text = profile_go("v3.3.1-a14-6.1", 100, KSU_OLD).decode()
    text += 'const nextURL = "https://github.com/tiann/KernelSU/releases/download/v3.3.2/"\n'
    text += 'var WindowsX64API37Profile = Profile{Version: "3.3.2", KMI: "android16-6.12", Files: []File{\n'
    for name, blob in NEXT_KSU_BYTES.items():
        if name == "manager.apk" and not manager:
            continue
        flag = {"kernelsu.ko": "IsLKM: true, ", "manager.apk": "IsManager: true, "}.get(name, "")
        asset = {"manager.apk": "KernelSU_v3.3.2_32767-release.apk",
                 "kernelsu.ko": "lkm-x86_64-android16-6.12_kernelsu.ko",
                 "ksud": "ksud-x86_64-linux-android"}.get(name, name + "-x86_64")
        text += (f'\t{{Name: "{name}", {flag}Size: {len(blob)}, SHA256: "{hashlib.sha256(blob).hexdigest()}", '
                 f'DownloadURL: nextURL + "{asset}"}},\n')
    return text + "}}\n"


def next_targets_json(classic=True, pinned=True):
    data = json.loads(targets_json(200, KSU_NEW) if classic else targets_json(None, None))
    blob = NEXT_KSU_BYTES["kernelsu.ko"]
    data["targets"].append({"id": "a17-api37-6.12", "ksu_version": "v3.3.2", "kmi": "android16-6.12",
                            "lkm_size": len(blob) if pinned else None,
                            "lkm_sha256": hashlib.sha256(blob).hexdigest() if pinned else None})
    return json.dumps(data).encode()


def squash(text):
    """The error text PowerShell prints is wrapped at the console width (newline plus a "|" marker) and loses spaces there: compare without them."""
    return re.sub(r"[\s|]+", "", text)


class ChainRelease(unittest.TestCase):
    """ModAVD#341: the package version from the previous release, the component versions chain-components.ps1 moves,
    the KernelSU module recorded from the manager's pin, and the component table preflight prints."""
    commit_files = staticmethod(ReleaseChecks.commit_files)

    def folder(self):
        p = WORK / ("chain_" + self._testMethodName)
        p.mkdir(parents=True)
        return p

    def main_here(self, repo):
        release.git(repo, "update-ref", "refs/remotes/upstream/main", "HEAD")

    def repos(self, root):
        """manager v0.44.0 pinning KernelSU v3.3.1-a14-6.1; extras v0.3.1; ime v1.0.0; kernelsu with the old tag.
        upstream/main of each is its tag."""
        r = {k: root / k for k in ("manager", "extras", "ime", "kernelsu")}
        self.commit_files(r["manager"], {"internal/buildinfo/buildinfo.go": b'package buildinfo\n\nvar Version = "0.44.0"\n',
                                         "internal/kernelsu/profile.go": profile_go("v3.3.1-a14-6.1", 100, KSU_OLD)}, "v0.44.0")
        self.commit_files(r["extras"], {"CMakeLists.txt": b"project(ModAVDExtras VERSION 0.3.1 LANGUAGES C)\n"}, "v0.3.1")
        self.commit_files(r["ime"], {"ime/AndroidManifest.xml": b'<manifest\n    android:versionCode="1"\n    android:versionName="1.0">\n'}, "v1.0.0")
        self.commit_files(r["kernelsu"], {"targets.json": targets_json(100, KSU_OLD)}, "v3.3.1-a14-6.1")
        for repo in r.values():
            self.main_here(repo)
        return {k: str(v) for k, v in r.items()}

    def test_next_version(self):
        self.assertEqual(release.next_version("0.44", "v0.44.0", "0.44.0"), "0.44.1")
        self.assertEqual(release.next_version("0.45", "v0.44.0", "0.44.0"), "0.45.0")
        self.assertEqual(release.next_version("0.44", "v0.44.3", "0.44.0"), "0.44.4")
        self.assertEqual(release.next_version("0.46", "v0.44.3", "0.44.0"), "0.45.0")
        root = self.folder()
        self.commit_files(root / "modavd", {"a": b"1"}, "v0.44.0")
        log = root / "changelog.json"
        release.save(log, [{"version": "v0.44.0", "build": "0.44.0"}])
        self.assertEqual(release.previous_package(str(root / "modavd"), log), ("v0.44.0", "0.44.0"))
        release.save(log, [{"version": "v0.43.0", "build": "0.43.0"}])
        with self.assertRaisesRegex(ValueError, "no entry for v0.44.0"):
            release.previous_package(str(root / "modavd"), log)

    def test_minor_reason(self):
        root = self.folder()
        repo, log = root / "modavd", root / "changelog.json"
        prev = {"version": "v0.51.1", "build": "0.51.0"}
        self.commit_files(repo, {"a": b"1"}, prev["version"])
        release.save(log, [prev])
        cmd = [sys.executable, "-I", str(PUBREL / "release_tools.py"), "next-version", "--build", "0.51",
               "--repository", str(repo), "--changelog", str(log)]
        reason = "新引擎改用 Google Play 正式版系统镜像"
        for extra, expected in [([], "0.51.2"), (["--minor-reason", "  "], "0.51.2"),
                                (["--minor-reason", reason], "0.52.0")]:
            self.assertEqual(subprocess.check_output(cmd + extra, text=True).strip(), expected)

        entries = [{"version": "v0.52.0", "build": "0.51.0"}, prev]
        for value in ("", "  ", reason):
            _, stop = (None, release.emulator_version_problem("0.52.0", "0.51.0", entries, minor_reason=value))
            self.assertEqual(bool(stop), value != reason, stop)
        self.assertFalse(release.emulator_version_problem("0.51.2", "0.51.0", entries))
        for version in ("0.51.2", "0.52.1", "0.53.0", "1.0.0"):
            self.assertTrue(release.emulator_version_problem(version, "0.51.0", entries, reason), version)

    def test_emulator_version_rule(self):
        prev = {"version": "v0.44.0", "build": "0.44.0"}
        ok = [("0.44.1", "0.44.0"), ("0.45.0", "0.45.0")]
        bad = [("0.45.0", "0.44.0"), ("0.44.0", "0.44.0"), ("0.44.1", "0.45.0"), ("0.45.1", "0.45.0")]
        for version, build in ok:
            self.assertEqual(release.emulator_version_problem(version, build, [{}, prev]), "", (version, build))
        for version, build in bad:
            self.assertTrue(release.emulator_version_problem(version, build, [{}, prev]), (version, build))
        self.assertEqual(release.emulator_version_problem("0.1.0", "0.1.0", [{}]), "")

    def test_major_reason(self):
        prev = {"version": "v0.54.3", "build": "0.53.0"}
        entries = [{"version": "v1.0.0"}, prev]
        for no_reason in ("", "  "):
            self.assertIn("-MajorReason", release.emulator_version_problem("1.0.0", "0.53.0", entries, major_reason=no_reason))
        self.assertIn("-MajorReason", release.emulator_version_problem("1.0.0", "0.53.0", entries, engine_version="1.0.0"))
        self.assertIn("-MajorReason", release.emulator_version_problem("1.0.0", "0.53.0", entries, minor_reason="minor"))
        self.assertFalse(release.emulator_version_problem("1.0.0", "0.53.0", entries, major_reason=" new generation "))
        for version in ("2.0.0", "1.1.0", "1.0.1", "0.55.0", "0.53.0"):
            with self.subTest(version=version):
                self.assertTrue(release.emulator_version_problem(version, "0.53.0", entries, major_reason="explicit"))
        self.assertTrue(release.emulator_version_problem("1.0.0", "0.53.0", entries, minor_reason="minor", major_reason="major"))
        _, stop = (None, release.emulator_version_problem("1.0.0", "0.53.0", entries, major_reason="explicit"))
        self.assertFalse(stop, stop)
        _, stop = (None, release.emulator_version_problem("1.0.0", "0.53.0", entries))
        self.assertTrue(stop, stop)







    def test_classic_build_comparison(self):
        root = self.folder()
        repo, src = root / "modavd", root / "src/external/qemu"
        self.commit_files(src, {"a": b"1"}, message="historical")
        old = release.git(src, "rev-parse", "HEAD")
        self.commit_files(src, {"a": b"2"}, message="previously shipped")
        previous = release.git(src, "rev-parse", "HEAD")
        self.commit_files(src, {"a": b"3"}, message="in SDK")
        built = release.git(src, "rev-parse", "HEAD")
        self.commit_files(src, {"a": b"4"}, message="parked only")
        release.git(src, "branch", "mas/park")
        # A previous release can itself be a repack. Multiple historical exports of the
        # same repo (or a new export from a retry) must not override its build manifest.
        manifest = f'<manifest><project path="external/qemu" revision="{previous}"/></manifest>'.encode()
        series = [{"repo": "external/qemu", "head": built}]
        history = series + [{"repo": "external/qemu", "head": old}]
        self.commit_files(repo, {"README.md": b"ModAVD", "patches/BASE.md": b"",
                                 "patches/series.json": json.dumps(history).encode(),
                                 "manifests/manifest-0.51.0.xml": manifest,
                                 "manifests/manifest-mas41.xml": manifest})
        args = SimpleNamespace(emu_src=root / "src", repository=repo, aosp_park=["external/qemu=mas/park"])

        def compare(version, build, baseline="0.51.0"):
            entries = [{"version": "v" + version, "build": build}, {"version": "v0.52.0", "build": baseline}]
            return release.aosp_comparisons(args, series, entries)[0]

        for baseline in ("0.51.0", 41):
            state = compare("0.53.0", "0.53.0", baseline)
            self.assertEqual((state["head"], state["since"], state["branch"]), (built, previous, "mas/park"))
        state = compare("0.52.1", "0.51.0")
        self.assertEqual((state["head"], state["since"]), (None, previous))


    PWSH = shutil.which('pwsh')
    WINDOWS_PWSH = os.name == 'nt' and PWSH is not None

    def pwsh_script(self, text, *args):
        script = WORK / f"run_{self._testMethodName}.ps1"
        script.write_text(text, encoding="utf-8-sig")
        p = subprocess.run([self.PWSH, "-NoProfile", "-NonInteractive", "-File", str(script), *map(str, args)],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
        return p.returncode, p.stdout.decode("utf-8", "replace")

    @staticmethod
    def ps_functions(script, *names):
        """PowerShell source that defines those functions of release/pubrel/<script> (taken by the parser, so the real ones)."""
        path = (PUBREL / script).as_posix()
        return (f"$ast = [Management.Automation.Language.Parser]::ParseFile('{path}', [ref]$null, [ref]$null)\n"
                f"foreach ($f in $ast.FindAll({{ param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -in {','.join(repr(n) for n in names)} }}, $true)) "
                "{ . ([scriptblock]::Create($f.Extent.Text)) }\n")

    @staticmethod
    def package_files(out, version="0.50.0"):
        """The packages of an earlier run and the snapshot that lists them."""
        packages = release.release_records.release_packages(version)
        release.save(out / "snapshot.json", {"packages": packages})
        for p in packages:
            (out / p["file"]).write_bytes(b"old package")

    @unittest.skipUnless(PWSH, "needs pwsh")
    def test_tree_hash_follows_every_file(self):
        root = self.folder()
        base = root / "base"
        for rel, data in {"AGPL-3.0.txt": b"agpl\n", "NOTICE.txt": b"notice\n", "sub/x.txt": b"x\n"}.items():
            (base / rel).parent.mkdir(parents=True, exist_ok=True)
            (base / rel).write_bytes(data)
        variants = {"same": {}, "content": {"NOTICE.txt": b"notice 2\n"}, "added": {"new.txt": b"n"}, "moved": {"sub/y.txt": b"x\n"}}
        for name, change in variants.items():
            shutil.copytree(base, root / name)
            for rel, data in change.items():
                (root / name / rel).write_bytes(data)
        (root / "moved/sub/x.txt").unlink()
        text = self.ps_functions("release-chain.ps1", "Sha", "Get-TreeHash") + (
            "foreach ($d in $args) { \"$d=$(Get-TreeHash $d)\" }\n")
        code, out = self.pwsh_script(text, *[root / n for n in ("base", *variants)], root / "missing")
        self.assertEqual(code, 0, out)
        got = {Path(line.split("=", 1)[0]).name: line.split("=", 1)[1] for line in out.splitlines() if "=" in line}
        self.assertEqual(got["missing"], "")
        digest = hashlib.sha256(b"x\n").hexdigest()
        self.assertIn(f"sub/x.txt={digest}", got["base"])
        self.assertEqual(got["base"], got["same"])
        self.assertEqual(got["base"].split(";"), sorted(got["base"].split(";")))
        for name in ("content", "added", "moved"):
            self.assertNotEqual(got["base"], got[name], name)

    @unittest.skipUnless(PWSH, "needs pwsh")
    def test_package_fingerprint_follows_license_and_baseline(self):
        root = self.folder()
        sdk = root / "sdk"
        (sdk).mkdir()
        (root / "rules.json").write_bytes(b"{}")
        (sdk / "build-info.json").write_text("{}", encoding="utf-8")
        for rel, data in {"wt/package/LICENSES/AGPL-3.0.txt": b"agpl\n", "wt/package/LICENSES/NOTICE.txt": b"notice\n",
                          "wt/tools/pubrel/config/components.json": b"{}\n",
                          "base/SHA256SUMS-sources.txt": b"sums\n"}.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(data)
        text = self.ps_functions("release-chain.ps1", "Sha", "Get-TreeHash", "Get-PackageFingerprint") + f"""
$Utf8 = [Text.UTF8Encoding]::new($false); $BuildFull = '0.50.0'; $Version = '0.50.0'; $Sdk = '{sdk}'; $Wt = '{root / "wt"}'
$Components = [ordered]@{{ manager = @{{ Repo = 'm' }} }}; $KernelsuRepo = 'k'; $InstallerApk = ''; $CommunityManager = ''
$PrivateRules = '{root / "rules.json"}'
$LicensePackage = '{root / "lic"}'; $Baseline = '{root / "base"}'
$Changelog = Join-Path $Wt 'tools/pubrel/config/components.json'
function Try-Git {{ '' }}
function Get-LatestTag {{ 'v0.49.0' }}
$files = @{{ Launcher = [pscustomobject]@{{ commit = 'c'; filename = 'f.apk'; sha256 = 's' }} }}
function Show([string]$n) {{ $r = Get-PackageFingerprint $files; "$n $($r.hash) [$($r.inputs['license-package'].Length)] [$($r.inputs['baseline-sources'])]" }}
Show 'first'; Show 'again'
[IO.File]::WriteAllText('{root / "wt/package/LICENSES/NOTICE.txt"}', 'fixed notice')
Show 'license-edited'
[IO.File]::WriteAllText('{root / "wt/package/LICENSES/MIT.txt"}', 'mit')
Show 'license-added'
[IO.File]::WriteAllText('{root / "base/SHA256SUMS-sources.txt"}', 'other sums')
Show 'baseline-edited'
$Baseline = ''; $LicensePackage = ''
Show 'unset'
"""
        code, out = self.pwsh_script(text)
        self.assertEqual(code, 0, out)
        got = {line.split()[0]: line.split()[1] for line in out.splitlines() if re.match(r"^(first|again|license-\w+|baseline-\w+|unset) [0-9a-f]{64} ", line)}
        self.assertEqual(sorted(got), ["again", "baseline-edited", "first", "license-added", "license-edited", "unset"], out)
        self.assertEqual(got["first"], got["again"])
        self.assertEqual(len(set(got.values())), 5, out)
        self.assertIn(f"[{hashlib.sha256(b"sums\n").hexdigest()}]", out.split("first ")[1].splitlines()[0])

    @unittest.skipUnless(PWSH, "needs pwsh")
    def test_package_fingerprint_follows_optional_groups(self):
        """Carrying the new engine (and which ZIP/manifest) and the window program (present or not, which file)
        all change the fingerprint; the same inputs keep it. With the new engine, the planned engine/ series is
        an input too: another patch or another replayed tree changes the fingerprint."""
        root = self.folder()
        sdk = root / "sdk"
        (sdk / "emulator").mkdir(parents=True)
        (sdk / "build-info.json").write_text("{}", encoding="utf-8")
        engine, other = root / "engine.zip", root / "other.zip"
        engine.write_bytes(b"engine")
        other.write_bytes(b"other")
        manifest = root / "build-next-manifest.json"
        manifest.write_text("{}", encoding="utf-8")
        window = sdk / "emulator/fishtank.exe"
        wt = root / "wt"
        (wt / "patches").mkdir(parents=True)
        (wt / "tools/pubrel/config").mkdir(parents=True)
        (wt / "tools/pubrel/config/components.json").write_text("{}", encoding="utf-8")
        series = wt / "patches/series.json"
        rules = root / "rules.json"
        rules.write_text('{"rules": {}}\n', encoding="utf-8")
        text = self.ps_functions("release-chain.ps1", "Sha", "Get-TreeHash", "Get-NextSeriesKey", "Get-PackageFingerprint") + f"""
$Utf8 = [Text.UTF8Encoding]::new($false); $BuildFull = '0.50.0'; $Version = '0.50.0'; $Sdk = '{sdk}'; $Wt = '{wt}'
$Components = [ordered]@{{ manager = @{{ Repo = 'm' }} }}; $KernelsuRepo = 'k'; $InstallerApk = ''; $CommunityManager = ''
$LicensePackage = ''; $Baseline = ''; $PrivateRules = '{rules}'; $NextEngine = ''; $NextEngineManifest = ''
$Changelog = Join-Path $Wt 'tools/pubrel/config/components.json'
function Try-Git {{ '' }}
function Get-LatestTag {{ 'v0.49.0' }}
$files = @{{ Launcher = [pscustomobject]@{{ commit = 'c'; filename = 'f.apk'; sha256 = 's' }} }}
function F($v) {{ if ("$v") {{ "$v" }} else {{ '-' }} }}
function Show([string]$n) {{ $r = Get-PackageFingerprint $files $ksuProfile; "$n $($r.hash) $($r.inputs['next-engine']) $($r.inputs['window:fishtank']) $(F $r.inputs['file:NextEngine']) $(F $r.inputs['file:fishtank.exe'])" }}
function WriteSeries([string]$count, [string]$tree, [string]$repo = 'hardware/generic/goldfish') {{
    $base = 'a' * 40
    $rows = '[{{"dir":"qemu/0.50.0","base":"' + $base + '","count":9,"tree":"' + $base + '"}},{{"dir":"engine/goldfish/1","repo":"' + $repo + '","base":"' + $base + '","count":' + $count + ',"tree":"' + $tree + '"}}]'
    [IO.File]::WriteAllText('{series}', $rows)
}}
Show 'none'
Show 'none-again'
$other = '{sdk / "emulator/other.bin"}'
[IO.File]::WriteAllText($other, 'first')
Show 'sdk-other'
$stamp = [IO.File]::GetLastWriteTimeUtc($other)
[IO.File]::WriteAllText($other, 'other')
[IO.File]::SetLastWriteTimeUtc($other, $stamp)
Show 'sdk-changed'
[IO.File]::WriteAllText('{rules}', '{{"rules": {{"x": 1}}}}')
Show 'rules-edited'
[IO.File]::WriteAllText('{window}', 'window')
Show 'window'
[IO.File]::WriteAllText('{window}', 'window 2')
Show 'window-changed'
Remove-Item -LiteralPath '{window}'
Show 'window-removed'
$NextEngine = '{engine}'; $NextEngineManifest = '{manifest}'
WriteSeries 5 ('b' * 40)
Show 'engine'
$ComponentsDir = '{root / "cache"}'
New-Item -ItemType Directory -Force $ComponentsDir | Out-Null
$bridgePair = @((Join-Path $ComponentsDir 'shim.so'), (Join-Path $ComponentsDir 'gate.so'))
foreach ($file in $bridgePair) {{ [IO.File]::WriteAllText($file, 'first') }}
Show 'pair'
[IO.File]::WriteAllText($bridgePair[0], 'other')
Show 'shim-changed'
[IO.File]::WriteAllText($bridgePair[1], 'other')
Show 'gate-changed'
$ComponentsDir = ''
$KernelsuNextDir = '{root / "ksu"}'
New-Item -ItemType Directory -Force $KernelsuNextDir | Out-Null
$ksuProfile = [pscustomobject]@{{ files = [pscustomobject]@{{ ksuinit=1; ksud=1; 'kernelsu.ko'=1 }} }}
foreach ($file in 'ksuinit','ksud','kernelsu.ko') {{ [IO.File]::WriteAllText((Join-Path $KernelsuNextDir $file), 'first') }}
Show 'three'
[IO.File]::WriteAllText((Join-Path $KernelsuNextDir 'manager.apk'), 'first')
Show 'three-extra'
$ksuProfile.files | Add-Member -NotePropertyName 'manager.apk' -NotePropertyValue 1
Show 'offline'
[IO.File]::WriteAllText((Join-Path $KernelsuNextDir 'manager.apk'), 'other')
Show 'offline-changed'
$KernelsuNextDir = ''
WriteSeries 6 ('b' * 40)
Show 'series-patch'
WriteSeries 6 ('c' * 40)
Show 'series-tree'
WriteSeries 5 ('b' * 40) 'external/qemu'
Show 'series-repo'
WriteSeries 5 ('b' * 40)
Show 'series-back'
$NextEngine = '{other}'
Show 'engine-changed'
[IO.File]::WriteAllText('{manifest}', '{{}} ')
Show 'manifest-changed'
$NextEngine = ''; $NextEngineManifest = ''
Show 'no-engine-after-series'
"""
        code, out = self.pwsh_script(text)
        self.assertEqual(code, 0, out)
        names = ("none", "none-again", "sdk-other", "sdk-changed", "rules-edited", "window", "window-changed", "window-removed",
                 "engine", "pair", "shim-changed", "gate-changed", "three", "three-extra", "offline", "offline-changed",
                 "series-patch", "series-tree", "series-repo",
                 "series-back", "engine-changed", "manifest-changed",
                 "no-engine-after-series")
        rows = {p[0]: p for p in (line.split() for line in out.splitlines())
                if len(p) == 6 and p[0] in names and re.fullmatch(r"[0-9a-f]{64}", p[1])}
        self.assertEqual(sorted(rows), sorted(names), out)
        fp = {k: v[1] for k, v in rows.items()}
        self.assertEqual(fp["none"], fp["none-again"])
        self.assertEqual(len({fp["none"], fp["sdk-other"], fp["sdk-changed"], fp["rules-edited"]}), 4, out)
        self.assertEqual(fp["rules-edited"], fp["window-removed"])
        self.assertEqual(fp["rules-edited"], fp["no-engine-after-series"])
        self.assertEqual(len({fp["rules-edited"], fp["window"], fp["window-changed"]}), 3, out)
        self.assertEqual(len({fp["rules-edited"], fp["engine"], fp["engine-changed"], fp["manifest-changed"]}), 4, out)
        self.assertEqual(len({fp["engine"], fp["pair"], fp["shim-changed"], fp["gate-changed"]}), 4, out)
        self.assertNotEqual(fp["three"], fp["three-extra"])
        self.assertEqual(len({fp["engine"], fp["three"], fp["offline"], fp["offline-changed"]}), 4, out)
        self.assertEqual(fp["engine"], fp["series-back"])
        self.assertNotEqual(fp["engine"], fp["series-patch"], out)
        self.assertNotEqual(fp["engine"], fp["series-tree"], out)
        self.assertNotEqual(fp["engine"], fp["series-repo"], out)
        flags = {k: (v[2], v[3]) for k, v in rows.items()}
        self.assertEqual(flags["none"], ("False", "False"))
        self.assertEqual(flags["window"], ("False", "True"))
        self.assertEqual(flags["engine"], ("True", "False"))
        self.assertEqual(rows["window"][5], hashlib.sha256(b"window").hexdigest())
        self.assertEqual(rows["window-changed"][5], hashlib.sha256(b"window 2").hexdigest())
        self.assertEqual(rows["engine"][4], hashlib.sha256(b"engine").hexdigest())
        self.assertEqual(rows["engine-changed"][4], hashlib.sha256(b"other").hexdigest())

    @unittest.skipUnless(PWSH, "needs pwsh")
    def test_issue_only_for_unshipped_platform_is_held_without_network(self):
        root = self.folder()
        override = root / "issues.psd1"
        override.write_text("@{Issues=@(@{Issue=1008;Prs=@();Kind='close';Note='manual'})}", encoding="utf-8")
        text = self.ps_functions("release-chain.ps1", "Find-Issues") + r"""
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$IssueNumbers = @('1005','1006','1007','1008','1009','1010','1011')
$IssuesFile = $args[0]
$script:EngineReusePlan = [pscustomobject]@{omitted=@()}
$Org = 'ModAVD'
$Unattended = $true
function Note([string]$m) { Write-Host $m }
function Get-PreviousEngineRegistration { }
function Get-PreviousPublishedSeries { }
function Get-IssuePatchText { }
function Read-ReleaseComponents { @{components=@{manager=@{repo='ModAVD/ModAVDManager';commit=('b'*40)}}} }
function Get-GhJson {
    $labels = switch ($args[2]) {
        1005 { @('platform:linux','platform:macos','0-pending-release') }
        1006 { 'platform:macos' }
        1007 { @('platform:linux','platform:windows') }
        1008 { throw 'explicit override should not be queried' }
        1009 { '0-pending-release' }
        1010 { @('platform:linux','platform:unknown') }
        1011 { 'platform:linux' }
        default { throw 'unexpected issue' }
    }
    [pscustomobject]@{state='OPEN';title='fixture';labels=@($labels | ForEach-Object { @{name=$_} })}
}
function Invoke-GhRead {
    if ($args[1] -like '*/timeline') { 'ModAVD/ModAVDManager#796' }
    elseif ($args[1] -like '*/compare/*') { 'identical' }
    else { throw 'unexpected query' }
}
function Get-IssuePr { @{merge=('a'*40);topics=@();platforms=@();only_notes=$false} }
$PlatformAssets = [ordered]@{}
$windows = @(Find-Issues @())
$PlatformAssets = [ordered]@{'linux-x64'='fixture'}
$linux = @(Find-Issues @())
$PlatformAssets = [ordered]@{'macos-arm64'='fixture'}
$macos = @(Find-Issues @())
@{windows=$windows;linux=$linux;macos=$macos} | ConvertTo-Json -Depth 8 -Compress
"""
        code, got = self.pwsh_script(text, override)
        self.assertEqual(code, 0, got)
        rows = json.loads(got.strip().splitlines()[-1])
        def outcomes(group):
            for row in group[0]:
                if row["Kind"] == "hold":
                    self.assertEqual(row["Prs"], [])
                    self.assertTrue(row["Note"])
            return {r["Issue"]: r["Kind"] for r in group[0]}
        self.assertEqual(outcomes(rows["windows"]), {1005: "hold", 1006: "hold", 1007: "close",
                         1008: "close", 1009: "close", 1010: "close", 1011: "hold"})
        self.assertEqual(outcomes(rows["linux"]), {1005: "close", 1006: "hold", 1007: "close",
                         1008: "close", 1009: "close", 1010: "close", 1011: "close"})
        self.assertEqual(outcomes(rows["macos"]), {1005: "close", 1006: "close", 1007: "close",
                         1008: "close", 1009: "close", 1010: "close", 1011: "hold"})

    @unittest.skipUnless(PWSH, "needs pwsh")
    def test_issue_for_unshipped_engine_patch_is_held_without_network(self):
        self.folder()
        text = self.ps_functions("release-chain.ps1", "Find-Issues") + r"""
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$IssueNumbers = @('718')
$script:EngineReusePlan = [pscustomobject]@{version='0.54.0';omitted=@([pscustomobject]@{issues=@(718);pr=727})}
function Note([string]$m) { Write-Host $m }
function Get-GhJson { throw 'held issue should not be queried' }
function Get-PreviousEngineRegistration { }
function Get-PreviousPublishedSeries { }
function Get-IssuePatchText { }
function Read-ReleaseComponents { @{components=@{}} }
Find-Issues @() | ConvertTo-Json -Compress
"""
        code, got = self.pwsh_script(text)
        self.assertEqual(code, 0, got)
        self.assertIn("补丁没进这一版的引擎", got)
        rows = json.loads(got.strip().splitlines()[-1])
        self.assertEqual([(r["Issue"], r["Kind"], r["Prs"]) for r in rows], [(718, "hold", [])])

    @unittest.skipUnless(PWSH, "needs pwsh")
    def test_package_reuse_is_refused_when_the_patch_plan_changed(self):
        """A matching fingerprint is not the last word: carrying the new engine, the build manifest is checked
        against the current engine/ series again before the old package is reused. Only an unchanged plan reuses."""
        root = self.folder()
        out = root / "out"
        out.mkdir()
        (out / ".modavd-release.json").write_text("{}", encoding="utf-8")
        self.package_files(out)
        wt = root / "wt"
        (wt / "patches").mkdir(parents=True)
        ReleaseChecks().next_engine_base(wt / "patches")
        series = wt / "patches/series.json"
        base, tree = "a" * 40, "b" * 40
        rows = [{"dir": "qemu/0.50.0", "repo": "external/qemu", "base": base, "count": 9, "tree": base},
                {"dir": "engine/goldfish/1", "repo": "hardware/generic/goldfish", "base": base, "count": 5, "tree": tree}]

        def write_plan(rows):
            series.write_text(json.dumps(rows), encoding="utf-8")

        g = {**{k: v for k, v in rows[1].items() if k != "count"}, "patches": rows[1]["count"],
             "replayed": True, "head": "c" * 40}
        archive, manifest = ReleaseChecks().engine_artifact(root, groups=[g])
        original = release.load(manifest)

        def write_manifest(**group):
            release.save(manifest, {**original, "groups": [{**original["groups"][0], **group}]})

        write_plan(rows)
        text = self.ps_functions("release-chain.ps1", "Test-PackageReuse") + f"""
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$Output = '{out}'; $Version = '0.50.0'; $Wt = '{wt}'; $NextEngine = '{archive}'; $NextEngineManifest = '{manifest}'
$History = '{root / "history"}'; $Python = '{sys.executable}'; $Tool = '{PUBREL / "release_tools.py"}'
function Note([string]$m) {{ Write-Host "NOTE $m" }}
function Test-PackageWorktree {{ $true }}
$pk = @{{ data = @{{ fingerprint = 'fp' }} }}; $fp = @{{ hash = 'fp' }}
"match $(Test-PackageReuse $pk $fp)"
"again $(Test-PackageReuse $pk $fp)"
$fp = @{{ hash = 'other' }}
"fingerprint-differs $(Test-PackageReuse $pk $fp)"
$fp = @{{ hash = 'fp' }}
"""
        def run():
            code, got = self.pwsh_script(text)
            self.assertEqual(code, 0, got)
            return got

        got = run()
        self.assertEqual([l for l in got.splitlines() if l.startswith(("match ", "again "))], ["match True", "again True"], got)
        self.assertIn("fingerprint-differs False", got)
        # only the plan changes: a patch more, then another replayed tree; the old ZIP and manifest stay
        for changed in ({**rows[1], "count": 6}, {**rows[1], "tree": "c" * 40}):
            write_plan([rows[0], changed])
            got = run()
            self.assertIn("match False", got)
            self.assertIn("不沿用", got)
            self.assertNotIn("again True", got)
        # the manifest moves instead of the plan
        write_plan(rows)
        write_manifest(patches=6)
        got = run()
        self.assertIn("match False", got)
        # the plan is back: the old package is reused, and without the new engine the plan is not looked at
        write_manifest()
        got = run()
        self.assertIn("match True", got)
        write_plan([rows[0], {**rows[1], "count": 6}])
        text_engine = text.replace("$NextEngine = '" + str(archive) + "'", "$NextEngine = ''")
        code, got = self.pwsh_script(text_engine)
        self.assertEqual(code, 0, got)
        self.assertIn("match True", got)

    @unittest.skipUnless(PWSH, "needs pwsh")
    def test_package_reuse_only_accepts_recorded_outputs(self):
        root = self.folder()
        out, wt = root / "out", root / "wt"
        out.mkdir()
        (out / ".modavd-release.json").write_bytes(b"{}")
        self.package_files(out)
        self.commit_files(wt, {"patches/BASE.md": b"old", "tools/example": b"old",
                               "manifests/a.xml": b"old", "incoming/a/1.patch": b"old"})
        (wt / "release").mkdir()
        (root / "logs").mkdir()
        text = self.ps_functions("release-chain.ps1", "Test-PackageReuse", "Test-PackageWorktree", "Get-PackageWorktreeKey",
                                 "Invoke-Git", "Sha", "Invoke-Package", "Test-Privacy", "Stop-Chain",
                                 "Restore-PackageDirs", "Save-PackageTransition", "Try-Git", "Ok", "Save-State", "Write-Lf") + f"""
$ErrorActionPreference = 'Stop'
$ToolRoot = '{PUBREL}'; $Output = '{out}'; $Version = '0.50.0'; $Wt = '{wt}'; $WorkRoot = $OutputRoot = $Scanner = '{root}'
$GitExe = 'git'; $Utf8 = [Text.UTF8Encoding]::new($false)
$PrivateRules = '{root / "chosen rules.json"}'
$calls = @{{}}
$Python = {{ $calls.outer = $args[5] }}
$PwshExe = {{ $calls.inner = $args[$args.IndexOf('-PrivateRules') + 1] }}
$pk = @{{ data = @{{ fingerprint = 'fp' }} }}; $fp = @{{ hash = 'fp' }}
$State = @{{ stages = @{{ package = $pk }} }}
$LASTEXITCODE = 0
Test-Privacy @('body')
Invoke-Package @{{}} | Out-Null
"rules $($calls.outer -ceq $PrivateRules -and $calls.inner -ceq $PrivateRules)"
"clean $(Test-PackageReuse $pk $fp)"
Rename-Item -LiteralPath '{out / "ModAVD-0.50.0-win-x64-full.zip"}' full
"without-full $(Test-PackageReuse $pk $fp)"
Rename-Item -LiteralPath '{out / "full"}' ModAVD-0.50.0-win-x64-full.zip
[IO.File]::WriteAllText('{wt / "manifests/a.xml"}', 'generated')
Invoke-Git $Wt rm -q -- incoming/a/1.patch
"unrecorded $(Test-PackageReuse $pk $fp)"
$pk.data.worktree = Get-PackageWorktreeKey $false
"generated $(Test-PackageReuse $pk $fp)"
[IO.File]::WriteAllText('{wt / "manifests/a.xml"}', 'edited')
"edited $(Test-PackageReuse $pk $fp)"
try {{ Invoke-Package @{{}} | Out-Null }} catch {{ "preserved $([IO.File]::ReadAllText('{wt / "manifests/a.xml"}') -eq 'edited')" }}
Invoke-Git $Wt restore --staged --worktree -- manifests incoming
[IO.File]::WriteAllText('{wt / "patches/BASE.md"}', 'placeholder')
[IO.File]::WriteAllText('{wt / "release/0.50.0.md"}', 'notes')
$pk.data.filling = $true
$pk.data.worktree = Get-PackageWorktreeKey $true
[IO.File]::WriteAllText('{wt / "patches/BASE.md"}', 'filled')
"resume $(Test-PackageReuse $pk $fp)"
[IO.File]::WriteAllText('{wt / "release/other.md"}', 'other')
"extra $(Test-PackageReuse $pk $fp)"
Remove-Item -LiteralPath '{wt / "release/other.md"}'
[IO.File]::WriteAllText('{wt / "tools/example"}', 'changed')
"dirty $(Test-PackageReuse $pk $fp)"
Invoke-Git $Wt add -- tools/example
"staged $(Test-PackageReuse $pk $fp)"
"""
        code, result = self.pwsh_script(text)
        self.assertEqual(code, 0, result)
        for name in ("rules", "clean", "generated", "preserved", "resume"):
            self.assertIn(name + " True", result.splitlines(), result)
        for name in ("unrecorded", "edited", "extra", "dirty", "staged", "without-full"):
            self.assertIn(name + " False", result.splitlines(), result)

    def chain_env(self, root, extra=""):
        config = root / "local.psd1"
        config.write_text(f"@{{ EmuSrc = '{root / 'emu'}'; SrcRoot = '{root / 'src'}'; PrivateRules = '{root / 'rules.json'}'\n{extra}}}\n", encoding="utf-8")
        return {**os.environ, "MODAVD_TOOLS_CONFIG": str(config), "MODAVD_PRIVATE_RULES": str(root / "rules.json")}

    def run_script(self, root, env, script, *args):
        """A pubrel script on stand-in inputs (output as UTF-8, error text included)."""
        tokens = " ".join(a if re.fullmatch(r"-\w+", a) else "'" + a.replace("'", "''") + "'" for a in args)
        command = f"[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); & '{PUBREL / script}' {tokens}"
        p = subprocess.run([self.PWSH, "-NoProfile", "-NonInteractive", "-Command", command], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
        # PowerShell wraps an error's text at the console width and drops spaces there: compare with squash()
        return p.returncode, squash(p.stdout.decode("utf-8", "replace"))

    def run_chain(self, root, env, *args):
        retained = []
        i = 0
        while i < len(args):
            if args[i] in ("-ManagerRepo", "-ExtrasRepo", "-ImeRepo", "-KernelsuRepo",
                           "-LauncherRepo", "-LauncherApk", "-InstallerRepo", "-InstallerApk", "-Prefetch"):
                i += 2
            else:
                retained.append(args[i])
                i += 1
        return self.run_script(root, env, "release-chain.ps1", *retained)

    def test_consecutive_attachment_releases_reuse_original_sources(self):
        history = self.folder()
        # Only the last of two repacks has a cached attachment. Both share a head.
        tags = {f"v0.54.{n}": ((0, 54, n), "a" * 40 if n == 0 else "b" * 40) for n in (0, 3, 4)}
        release.save(history / "v0.54.4/0.54.4.engine-sources.json", {"tag": "v0.54.0"})
        series = [{"dir": f"engine/{name}/42", "repo": repo, "base": "1" * 40, "tree": "2" * 40, "count": 1}
                  for name, repo in release.NEXT_PATCH_REPOS.items()]
        groups = [dict(g, replayed=True, head="3" * 40) for g in release.next_series_rows(series, "fixture")]
        with (mock.patch.object(release, "HISTORY", history), mock.patch.object(release, "release_tags", return_value=tags),
              mock.patch.object(release, "git", return_value=""), mock.patch.object(release, "historic_json", return_value=series),
              mock.patch.object(release, "next_engine_row", return_value=["0.54.0", "0.54.0", "digest"])):
            source, _ = release.historical_next_sources(history, "0.54.5", "0.54.0", "digest", groups)
        self.assertEqual(source, {"tag": "v0.54.0", "commit": "a" * 40})

    def test_engine_registration_uses_lf(self):
        dest = self.folder()
        record = {"commit": "a" * 40, "tag": "v0.54.0", "series": []}
        with mock.patch.object(release, "reused_engine_registration", return_value=record):
            release.archive_reused_engine_sources(dest, dest, dest)
        raw = (dest / "engine-sources.json").read_bytes()
        self.assertNotIn(b"\r", raw)
        self.assertTrue(raw.endswith(b"\n"))
        self.assertEqual(json.loads(raw), record)

    def test_history_rejects_missing_records_and_discards_stale_downloads(self):
        root = self.folder()
        tag = "v1.0.0"
        args = SimpleNamespace(repository=root, output=root, offline_components=False)
        release.save(root / tag / "1.0.0.engine-sources.json", {"tag": "stale"})
        files = {"1.0.0.components.json": b"{}"}
        def gh(*args):
            if args[2] == "view":
                return json.dumps({"assets": [{"name": n} for n in files]}).encode()
            return files[args[args.index("--pattern") + 1]]
        with (mock.patch.object(release, "previous_release_tag", return_value=tag),
              mock.patch.object(release, "run", side_effect=gh), mock.patch.object(release, "git", return_value="")):
            with self.assertRaisesRegex(ValueError, "missing Release attachment 1.0.0.changelog.json"):
                release.prepare_history(args)
            self.assertFalse((root / tag / "1.0.0.engine-sources.json").exists())
            files["1.0.0.changelog.json"] = b"[]"
            with self.assertRaisesRegex(ValueError, "missing Release attachment 1.0.0.changelog-held.json"):
                release.prepare_history(args)
            files.clear()
            with self.assertRaisesRegex(ValueError, "no release record for this version.*release/1.0.0.md"):
                release.prepare_history(args)

    def test_history_compact_records_override_flat_and_do_not_fall_back(self):
        root = self.folder()
        version, tag = "1.0.0", "v1.0.0"
        archive = "ModAVD-1.0.0-release-record.zip"
        args = SimpleNamespace(repository=root, output=root, offline_components=False)
        files = {f"{version}.{suffix}": b"{}" for suffix in
                 ("md", "assets.json", "SHA256SUMS.txt", "sources.SHA256SUMS.txt", "components.json",
                  "issues.json", "changelog.json", "changelog-held.json", "engine-sources.json")}
        files["1.0.0.changelog.json"] = b'[{"source":"archive"}]'

        def pack():
            data = io.BytesIO()
            with zipfile.ZipFile(data, "w") as z:
                for name, value in files.items():
                    z.writestr(name, value)
            return data.getvalue()

        raw = pack()
        downloads = []
        def gh(*cmd):
            if cmd[2] == "view":
                return json.dumps({"assets": [{"name": n} for n in (archive, *files)]}).encode()
            downloads.append(cmd[cmd.index("--pattern") + 1])
            self.assertEqual(downloads[-1], archive)
            return raw

        with (mock.patch.object(release, "previous_release_tag", return_value=tag),
              mock.patch.object(release, "run", side_effect=gh),
              mock.patch.object(release, "historic_json", side_effect=AssertionError("unexpected tag fallback"))):
            release.prepare_history(args)
            self.assertEqual(downloads, [archive])
            self.assertEqual(release.load(root / tag / "changelog.json"), [{"source": "archive"}])
            self.assertEqual({p.name for p in (root / tag).iterdir()}, {
                "1.0.0.components.json", "1.0.0.engine-sources.json", "1.0.0.changelog.json",
                "1.0.0.changelog-held.json", "changelog.json", "changelog-held.json"})
            del files["1.0.0.issues.json"]
            for raw, error in [(pack(), "1.0.0.issues.json"), (b"not a zip", archive)]:
                with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                    release.prepare_history(args)

    def test_history_requires_exact_record_on_shared_tag_commit(self):
        root = self.folder()
        repo = root / "repo"
        self.commit_files(repo, {"release/0.55.0.md": b"old",
                                 "tools/pubrel/config/changelog.json": b'[{"version":"v0.55.0"}]',
                                 "tools/pubrel/config/changelog-held.json": b"{}"}, "v0.55.0")
        release.git(repo, "tag", "v0.55.1")
        for offline in (False, True):
            args = SimpleNamespace(repository=repo, output=root / str(offline), offline_components=offline)
            # Fake only the asset listing (no network); ls-tree and the tagged config read are real.
            real_run = release.run
            def command(*a, **k):
                return b'{"assets":[]}' if a[0] == "gh" else real_run(*a, **k)
            with mock.patch.object(release, "run", side_effect=command):
                with self.assertRaisesRegex(ValueError, "v0.55.1.*release/0.55.1.md"):
                    release.prepare_history(args)
                with mock.patch.object(release, "previous_release_tag", return_value="v0.55.0"):
                    release.prepare_history(args)
                self.assertEqual(release.load(args.output / "v0.55.0/changelog.json"), [{"version": "v0.55.0"}])

    def test_attachment_export_rejects_new_records(self):
        root = self.folder()
        repo = root / "repo"
        self.commit_files(repo, {"patches/series.json": b"[]\n", "patches/BASE.md": b"existing\n"})
        published = ([], "existing\n", repo)
        for series, text in [([{"dir": "window/qemu/1.0.1"}], "existing\n"), ([], "new row\n")]:
            with self.assertRaisesRegex(ValueError, "RequireReleasePr"):
                release.write_patch_records(root, published, series, text, True)
        release.write_patch_records(root, published, [], "existing\n", True)
        for name in ("BASE.md", "series.json"):
            self.assertEqual((root / "patches" / name).read_bytes(), (repo / "patches" / name).read_bytes())

    def test_previous_release_attachments(self):
        root = self.folder()
        version, tag = "1.0.0", "v1.0.0"
        history = root / "history"
        files = {
            "1.0.0.components.json": (PUBREL / "fixtures/components.resolved.fixture.json").read_bytes(),
            "1.0.0.changelog.json": b'[{"version":"v1.0.0","build":"0.53.0"}]',
            "1.0.0.changelog-held.json": b'{"v1.0.0":{"ModAVD":["held.fix.md"]}}',
            "1.0.0.engine-sources.json": b'{"tag":"v0.54.0"}',
        }

        def gh(*args):
            self.assertEqual(args[:2], ("gh", "release"))
            if args[2] == "view":
                return json.dumps({"assets": [{"name": name} for name in files]}).encode()
            self.assertEqual(args[2], "download")
            return files[args[args.index("--pattern") + 1]]

        with (mock.patch.object(release, "HISTORY", history),
              mock.patch.object(release, "release_tags", return_value={tag: ((1, 0, 0), "0" * 40)}),
              mock.patch.object(release, "run", side_effect=gh)):
            release.prepare_history(SimpleNamespace(repository=root, output=history, offline_components=False))
            self.assertEqual(release.previous_package(root, history / tag / "changelog.json"), (tag, "0.53.0"))
            self.assertEqual(release.load(history / tag / release.HELD_FILE)[tag]["ModAVD"], ["held.fix.md"])
            components = release.previous_component_records(root, tag)
            self.assertEqual(components["manager"]["tag"], tag)
            self.assertEqual(release.load(history / tag / "1.0.0.engine-sources.json")["tag"], "v0.54.0")
            with self.assertRaisesRegex(ValueError, "no earlier released tag"):
                release.historical_next_sources(root, "1.0.1", version, "digest", [])

    @unittest.skipUnless(WINDOWS_PWSH, "needs Windows PowerShell 7 (the scripts use backslash paths)")
    def test_window_argument_errors_precede_worktree_creation(self):
        root = self.folder()
        work = root / "work"
        env = self.chain_env(root)
        for extra, error in [
                (["-WindowArchive", "zip", "-WindowManifest", "json"], "requires explicit -Version"),
                (["-WindowArchive", "zip"], "go together"), (["-WindowManifest", "json"], "go together")]:
            with self.subTest(extra=extra):
                code, out = self.run_script(root, env, "release-chain.ps1", "-Build", "0.54", "-WorkRoot", str(work),
                                            "-Python", sys.executable, *extra)
                self.assertNotEqual(code, 0, out)
                self.assertIn(squash(error), out, out)
                self.assertFalse(work.exists())

    @unittest.skipUnless(WINDOWS_PWSH, "needs Windows PowerShell 7 (the scripts use backslash paths)")
    def test_independent_window_force_never_removes_its_input(self):
        root = self.folder()
        env = self.chain_env(root)
        (root / "rules.json").write_text("{}", encoding="utf-8")
        for conflict in ("WindowArchive", "WindowManifest", "WindowSource", "OutputInsideSource"):
            with self.subTest(conflict=conflict):
                case = root / conflict
                out_root = case / "out"
                output = out_root / "0.53.0-v1.0.0"
                output.mkdir(parents=True)
                owner = output / ".modavd-release.json"
                owner.write_bytes(b"synthetic owned output sentinel")
                ordinary_archive = case / "archive.zip"
                ordinary_manifest = case / "manifest.json"
                ordinary_source = case / "source"
                archive = output / ordinary_archive.name if conflict == "WindowArchive" else ordinary_archive
                manifest = output / ordinary_manifest.name if conflict == "WindowManifest" else ordinary_manifest
                source = output / "window-source" if conflict == "WindowSource" else (
                    case if conflict == "OutputInsideSource" else ordinary_source)
                archive.write_bytes(b"archive bytes")
                manifest.write_bytes(b"manifest bytes")
                source.mkdir(exist_ok=True)
                kept = source / "kept.txt"
                kept.write_bytes(b"precious source sentinel")
                dummy = str(case)
                # Provide input paths only; if the guard is missing, an absent test
                # Python executable guarantees the release tool cannot run.
                code, msg = self.run_script(
                    root, env, "release.ps1", "-Build", "0.53", "-Version", "1.0.0", "-Sdk", dummy,
                    "-ComponentsDir", dummy, "-Baseline", dummy, "-Package", dummy, "-Force",
                    "-OutputRoot", str(out_root), "-NextEngine", str(archive), "-NextEngineManifest", str(manifest),
                    "-WindowArchive", str(archive), "-WindowManifest", str(manifest), "-WindowSource", str(source),
                    "-Python", str(case / "must-not-run.exe"), "-SevenZip", str(case / "must-not-run-7z.exe"))
                self.assertNotEqual(code, 0, msg)
                expected = ("The release output directory cannot be inside -WindowSource"
                            if conflict == "OutputInsideSource" else f"-{conflict} cannot be inside the release output directory")
                self.assertIn(squash(expected), msg, msg)
                self.assertEqual(archive.read_bytes(), b"archive bytes")
                self.assertEqual(manifest.read_bytes(), b"manifest bytes")
                self.assertEqual(kept.read_bytes(), b"precious source sentinel")
                self.assertEqual(owner.read_bytes(), b"synthetic owned output sentinel")

    @unittest.skipUnless(WINDOWS_PWSH, "needs Windows PowerShell 7 (the scripts use backslash paths)")
    def test_independent_window_rechecks_actual_release_worktree_before_components(self):
        root = self.folder()
        fixture, baseline, source, lock = synthetic_window_source_baseline(root)
        qemu = next(p for p in lock["projects"] if p["path"] == window_source.QEMU)
        archive, manifest, descriptor = ReleaseChecks().standalone_window_fixture(
            root, lambda files: {**files, release.WINDOW_SOURCE_MEMBER: json.dumps(lock).encode()},
            version=lock["release_version"])
        descriptor["source"].update(repo=qemu["repo"], commit=qemu["commit"])
        release.save(manifest, descriptor)
        (fixture / "tools/pubrel/config/components.json").write_bytes(release.pins.PIN_PATH.read_bytes())
        shutil.copyfile(engine_notices.REGISTRY, fixture / "tools/pubrel/config" / engine_notices.REGISTRY.name)
        shutil.copytree(engine_notices.TEXTS, fixture / "tools/pubrel/config" / engine_notices.TEXTS.name)
        (fixture / "tools/pubrel/collect-changelog.ps1").write_text(
            "param([string]$Build, [string]$Version, [string]$Repository, [string]$Python, [string]$ComponentsDir, [string]$ComponentCache, [string]$ResolvedComponents, [string]$Changelog, [string]$History, [string]$Platforms)\n"
            "[IO.File]::WriteAllText($env:MODAVD_TEST_COMPONENT_SENTINEL, 'entered changelog')\n", encoding="utf-8")
        # Blank folders are not tracked: add a small stand-in to keep each patch group present.
        for record in lock["projects"]:
            if "patch_group" in record:
                (fixture / "patches" / record["patch_group"] / "fixture.txt").write_text("synthetic", encoding="utf-8")
        previous_tag = "v0.53.0"
        (fixture / "release").mkdir(exist_ok=True)
        (fixture / "release/0.53.0.md").write_bytes(b"Previous fixture release\n")
        release.save(fixture / "tools/pubrel/config/changelog-held.json", {})
        release.save(fixture / "tools/pubrel/config/changelog.json", [
            {"version": previous_tag, "build": "0.53.0", "min_automas": None,
             "changes": {"修复": ["Previous fixture release"]}},
        ])
        component_selection = root / release.pins.RESOLVED_NAME
        release.save(component_selection, release.load(PUBREL / "fixtures/components.resolved.fixture.json"))
        # Gate succeeds even if this major release also carries forward an older verified Next build.
        series_path = fixture / "patches/series.json"
        series = [r for r in release.load(series_path) if not r["dir"].startswith("engine/")]
        gold = {"dir": "engine/goldfish/fixture", "repo": "hardware/generic/goldfish", "base": "1" * 40,
                "head": "2" * 40, "tree": "3" * 40, "count": 1}
        release.save(series_path, series + [gold])
        mailbox = fixture / "patches" / gold["dir"] / "0001-fixture.patch"
        mailbox.parent.mkdir(parents=True)
        mailbox.write_bytes(b"diff --git a/file b/file\n--- a/file\n+++ b/file\n@@ -1 +1 @@\n-a\n+b\n")
        groups = [dict(g, replayed=True, head=gold["head"]) for g in release.next_series(series_path)]
        built = previous_tag[1:]
        engine, next_meta = ReleaseChecks().engine_artifact(root, version=built, groups=groups)
        base_path = fixture / "patches/BASE.md"
        text = base_path.read_text(encoding="utf-8")
        a, b = release.next_engine_bounds(text.splitlines())
        lines = text.splitlines()
        lines[a:b] = [line for line in lines[a:b] if not line.startswith(f"| {built} |")]
        base_path.write_text("\n".join(lines), encoding="utf-8")
        engine_info = release.next_engine_info(engine, next_meta, built, series_path)
        release.merge_next_engine_version(lines, engine_info, built)
        base_path.write_text("\n".join(lines), encoding="utf-8")
        files = {p.relative_to(fixture).as_posix(): p.read_bytes() for p in fixture.rglob("*") if p.is_file()}
        files[".gitignore"] = b"__pycache__/\n"
        # Deliberately incompatible caller lock and inventory must never be used for release content.
        self.commit_files(fixture, {".gitignore": files[".gitignore"], "tools/build/window-source-lock.json": b"{}",
                                    "tools/build/window-runtime-files.txt": b"wrong\n"})
        next_src = root / "next-source"
        next_src.mkdir()
        release.save(root / "rules.json", TEST_RULES)
        exe = fixture / "tools/pubrel/release-chain.ps1"
        modes = {
            "old-new": "独立窗口锁已用实际发版 worktree 核验",
            "stale-new": "source lock is for release",
            "stale-resume": "source lock is for release",
            "dirty-resume": "未提交改动",
            "foreign-resume": "不是此仓库的干净发版分支",
            "unsynced-resume": "未同步",
            "valid-new": "独立窗口锁已用实际发版 worktree 核验",
        }
        for mode, expected in modes.items():
            with self.subTest(mode=mode):
                case = root / ("unsynced resume's worktree" if mode == "unsynced-resume" else mode)
                repo, work = case / "repo", case / "work"
                wt = work / "ModAVD"
                sentinel = case / "entered"
                env = {**self.chain_env(root, f"Baseline = '{baseline}'\n"),
                       "GIT_ALLOW_PROTOCOL": "file", "MODAVD_TEST_COMPONENT_SENTINEL": str(sentinel),
                       # the chain commits the component table; GitHub's machines have no identity of their own
                       "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
                       "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid"}
                candidate = dict(files)
                if mode == "old-new":
                    candidate["tools/pubrel/release.ps1"] = b"throw 'old package tool'\n"
                    candidate["tools/pubrel/collect-changelog.ps1"] = b"throw 'old collector'\n"
                    candidate["tools/pubrel/release_tools.py"] = b"raise RuntimeError('old release tool')\n"
                elif mode in ("stale-new", "stale-resume"):
                    candidate["tools/build/window-source-lock.json"] = json.dumps({**lock, "release_version": "0.53.0"}).encode()
                self.commit_files(repo, candidate, previous_tag)
                self.main_here(repo)
                before = release.git(repo, "rev-parse", "HEAD")
                if mode.endswith("resume") and mode != "foreign-resume":
                    work.mkdir()
                    release.git(repo, "worktree", "add", "-q", "-b", "release-prep/1.0.0", str(wt), "HEAD")
                    if mode == "dirty-resume":
                        (wt / "patches/BASE.md").write_bytes(b"dirty registration\n")
                if mode == "foreign-resume":
                    self.commit_files(wt, {"tools/pubrel/release_tools.py":
                                           b"raise RuntimeError('unsafe foreign tool ran')\n"})
                if mode == "unsynced-resume":
                    self.commit_files(repo, {"upstream.txt": b"later synthetic release base"})
                    self.main_here(repo)
                    upstream = case / "upstream.git"
                    subprocess.run(["git", "init", "-q", "--bare", str(upstream)], env=env, check=True)
                    release.git(repo, "push", str(upstream), "HEAD:refs/heads/release/1.0")
                    release.git(repo, "remote", "add", "upstream", str(upstream))
                    release.git(repo, "config", "user.name", "t")
                    release.git(repo, "config", "user.email", "t@example.com")
                    release.git(repo, "update-ref", "refs/remotes/upstream/release/1.0", "HEAD")
                repo_before = release.git(repo, "rev-parse", "HEAD")
                args = (
                    "-Build", "0.53", "-Version", lock["release_version"],
                    "-MajorReason", "fixture major release", "-Repository", str(repo),
                    "-WorkRoot", str(work), "-Python", sys.executable,
                    "-NoFetch", "-DryRun", "-Until", "changelog", "-Sdk", str(root), "-NextSrc", str(next_src),
                    "-ResolvedComponents", str(component_selection), "-NextEngine", str(engine), "-NextEngineManifest", str(next_meta),
                    "-WindowArchive", str(archive), "-WindowManifest", str(manifest), "-WindowSource", str(source))
                code, out = self.run_script(root, env, exe, *args)
                self.assertIn(squash(expected), out, out)
                self.assertNotIn(squash("unsafe foreign tool ran"), out, out)
                self.assertNotIn(squash("unsafe edited tool ran"), out, out)
                if mode in ("valid-new", "old-new"):
                    self.assertEqual(code, 0, out)
                    self.assertEqual(sentinel.read_text(encoding="utf-8"), "entered changelog")
                else:
                    self.assertNotEqual(code, 0, out)
                    self.assertFalse(sentinel.exists())
                    self.assertNotIn(squash("1. ModAVD 发版 worktree"), out, out)
                if mode == "unsynced-resume":
                    self.assertEqual(release.git(wt, "rev-parse", "HEAD"), before)
                    quoted_worktree = "'" + str(wt).replace("'", "''") + "'"
                    prefix = f"git -C {quoted_worktree}"
                    commands = (
                        f"{prefix} status --short --branch",
                        f"{prefix} remote get-url upstream",
                        f"{prefix} fetch --no-tags upstream 'refs/heads/release/1.0:refs/remotes/upstream/release/1.0'",
                        f"{prefix} merge --no-ff --no-edit 'refs/remotes/upstream/release/1.0'",
                    )
                    self.assertIn(squash("原参数和 -WorkRoot 重跑"), out, out)
                    for command in commands:
                        self.assertIn(squash(command), out, out)
                        # Run the printed PowerShell commands against the private local remote, including a path with an apostrophe.
                        manual = subprocess.run([self.PWSH, "-NoProfile", "-NonInteractive", "-Command", command],
                                                env=env, capture_output=True, timeout=30)
                        self.assertEqual(manual.returncode, 0, manual.stdout + manual.stderr)
                    parents = release.git(wt, "log", "-1", "--format=%P").split()
                    self.assertEqual(parents, [before, repo_before])
                    self.assertEqual(release.git(wt, "status", "--porcelain"), "")
                    merged = release.git(wt, "rev-parse", "HEAD")
                    code, resumed = self.run_script(root, env, exe, *args)
                    self.assertEqual(code, 0, resumed)
                    # Only the component table is committed: a package is assembled from it on GitHub.
                    self.assertEqual(release.git(wt, "rev-parse", "HEAD^"), merged)
                    self.assertEqual(release.git(wt, "diff", "--name-only", "HEAD^", "HEAD"), "release/1.0.0.components.json")
                    self.assertEqual((wt / "release/1.0.0.components.json").read_bytes(), (work / "components.resolved.json").read_bytes())
                    self.assertEqual(sentinel.read_text(encoding="utf-8"), "entered changelog")
                self.assertEqual(release.git(repo, "rev-parse", "HEAD"), repo_before)
                if mode == "stale-resume":
                    self.assertEqual(release.git(wt, "rev-parse", "HEAD"), before)


    @unittest.skipUnless(WINDOWS_PWSH, "needs Windows PowerShell 7 (the scripts use backslash paths)")
    def test_chain_resume_reports_committed_withdrawal_at_changelog(self):
        root = self.folder()
        # Reach the real resume guard without old pre-component repositories or a network call.
        env = {**self.chain_env(root), "GIT_ALLOW_PROTOCOL": "file"}
        repo, work = root / "modavd", root / "work"
        self.commit_files(repo, {
            "release/0.44.0.md": b"Previous fixture release\n",
            "tools/pubrel/config/changelog.json": json.dumps([{"version": "v0.44.0", "build": "0.44.0"}]).encode(),
            "tools/pubrel/config/changelog-held.json": b"{}",
        }, "v0.44.0")
        release.git(repo, "update-ref", "refs/remotes/upstream/release/0.44", "HEAD")
        wt = work / "ModAVD"
        work.mkdir()
        release.git(repo, "worktree", "add", "-q", "-b", "release-prep/0.44.1", str(wt), "HEAD")
        self.commit_files(wt, {"patches/synthetic.patch": b"candidate"}, message="export candidate")
        exported = release.git(wt, "rev-parse", "HEAD")
        state = work / "chain-state.json"
        stages = dict.fromkeys(("components", "merge-prep", "artifacts"), {"at": "old", "data": None})
        stages["package"] = {"at": "old", "data": {"fingerprint": "previous",
                                                  "worktree": hashlib.sha256((exported + "\n").encode()).hexdigest().upper()}}
        before = dict(version="0.44.1", build="0.44.0", minor_reason="", stages=stages, artifacts={"retained": True})
        release.save(state, before)
        release.git(wt, "-c", "user.name=t", "-c", "user.email=t@example.com", "revert", "--no-edit", "HEAD")
        withdrawn = release.git(wt, "rev-parse", "HEAD")
        code, out = self.run_chain(
            root, env, "-Build", "0.44", "-Version", "0.44.1", "-WorkRoot", str(work), "-Repository", str(repo),
            "-NoFetch", "-DryRun", "-Until", "package", "-Python", sys.executable,
            "-RequireReleasePr", "-Sdk", str(root))
        self.assertNotEqual(code, 0, out)
        self.assertIn(squash(f"停在「changelog」：{wt} 工作树干净，但 HEAD {withdrawn} 和记录的打包状态不符"), out, out)
        self.assertIn(squash("请先核对 git log 和本轮状态文件"), out, out)
        self.assertNotIn(squash("git checkout HEAD -- manifests incoming"), out, out)
        self.assertNotIn(squash("2. 打包"), out, out)
        self.assertFalse((wt / "tools/pubrel/unexpected-stage").exists())
        self.assertEqual(release.git(wt, "rev-parse", "HEAD"), withdrawn)
        self.assertEqual(release.git(wt, "status", "--porcelain"), "")
        after = json.loads(state.read_text(encoding="utf-8"))
        # Stages 1–3 always refresh checkpoint timestamps; stage 4 must not write any resume data.
        for stage in ("components", "merge-prep", "artifacts"):
            after["stages"][stage]["at"] = "old"
        self.assertEqual(after, before)

    @unittest.skipUnless(WINDOWS_PWSH, "needs Windows PowerShell 7 (the scripts use backslash paths)")
    def test_chain_next_engine_args_must_be_a_pair_of_existing_files(self):
        """Only one of the two, or a path that is not there, stops before anything else: it must not read as "no engine"."""
        root = self.folder()
        modavd = root / "modavd"
        self.commit_files(modavd, {"a": b"1"}, "v0.49.0")
        env = self.chain_env(root)
        archive, manifest = root / "engine.zip", root / "build-next-manifest.json"
        archive.write_bytes(b"engine")
        manifest.write_text("{}", encoding="utf-8")
        base = ["-Build", "0.50", "-Version", "0.50.0", "-WorkRoot", str(root / "work"), "-Repository", str(modavd),
                "-NoFetch", "-DryRun", "-Python", sys.executable, "-ManagerRepo", str(root / "m"),
                "-ExtrasRepo", str(root / "e"), "-ImeRepo", str(root / "i"), "-KernelsuRepo", str(root / "k"),
                "-InstallerApk", str(root / "ix.apk"), "-InstallerRepo", str(root / "ix")]
        for extra, expect in [
                (["-NextEngine", str(archive)], "要一起给"),
                (["-NextEngine", str(archive)], "要一起给"),
                (["-NextEngineManifest", str(manifest)], "要一起给"),
                (["-NextEngine", str(root / "missing.zip"), "-NextEngineManifest", str(manifest)], "NextEngine 指的文件不存在"),
                (["-NextEngine", str(archive), "-NextEngineManifest", str(root / "missing.json")], "NextEngineManifest 指的文件不存在")]:
            code, out = self.run_chain(root, env, *base, *extra)
            self.assertNotEqual(code, 0, out)
            self.assertIn(squash("停在「preflight」"), out, out)
            self.assertIn(squash(expect), out, out)
            self.assertNotIn(squash("1. 组件"), out, out)
        # Before the manager is selected, check the common files only; a v0.52.0 directory reaches LauncherApk.
        offline = root / "offline"
        offline.mkdir()
        extra = ["-NextEngine", str(archive), "-NextEngineManifest", str(manifest), "-NextSrc", str(root),
                 "-KernelsuNextDir", str(offline)]
        for name in ("ksuinit", "ksud"):
            (offline / name).write_bytes(NEXT_KSU_BYTES[name])
        code, out = self.run_chain(root, env, *base, *extra)
        self.assertNotEqual(code, 0, out)
        self.assertIn(squash("-KernelsuNextDir 缺少 kernelsu.ko"), out, out)
        (offline / "kernelsu.ko").write_bytes(NEXT_KSU_BYTES["kernelsu.ko"])
        code, out = self.run_chain(root, env, *base, *extra)
        self.assertNotEqual(code, 0, out)
        # release.ps1 itself checks the same before it needs the SDK or the manager
        for extra, expect in [
                (["-NextEngine", str(archive)], "要一起给"),
                (["-NextEngine", str(archive)], "要一起给"),
                (["-NextEngine", str(root / "missing.zip"), "-NextEngineManifest", str(manifest)], "NextEngine 指的文件不存在"),
                (["-NextEngine", str(archive), "-NextEngineManifest", str(root / "missing.json")], "NextEngineManifest 指的文件不存在")]:
            code, out = self.run_script(root, env, "release.ps1", "-Build", "0.50", "-Version", "0.50.0",
                                        "-Sdk", str(root / "sdk"), *extra)
            self.assertNotEqual(code, 0, out)
            self.assertIn(squash(expect), out, out)



class WindowOnly(unittest.TestCase):
    """ModAVD/ModAVD#576 from 0.54: the classic engine stays at 0.53.0 and only its window program fishtank.exe is
    rebuilt (build-sdk.ps1 -WindowOnly) in a slim checkout (manifests/window.xml); the window's own patch groups are
    window/<repo>/<version>; the new engine's rebuild advances the minor version."""
    commit_files = staticmethod(ReleaseChecks.commit_files)

    def folder(self):
        p = WORK / ("window_" + self._testMethodName)
        p.mkdir(parents=True)
        return p

    # a tiny mas30 template and window manifest: the three classic repositories, one project only the classic engine
    # needs (droppable) and one the window program needs too (kept)
    PROJECTS = ["external/qemu", "hardware/google/gfxstream", "external/crashpad", "external/deqp", "external/zlib"]

    def manifests(self, root):
        projects = "".join(f'  <project name="platform/{p}" path="{p}" revision="{"0" * 40}"/>\n' for p in self.PROJECTS)
        template = root / "manifest-mas30.xml"
        template.write_text(f"<manifest>\n{projects}</manifest>\n", encoding="utf-8")
        window = root / "window.xml"
        window.write_text("<manifest>\n" + "".join(f'  <project name="x" path="{p}"/>\n' for p in self.PROJECTS
                                                  if p != "external/deqp") + "</manifest>\n", encoding="utf-8")
        return template, window

    def checkout(self, root, skip=()):
        src = root / "aosp"
        for p in self.PROJECTS:
            if p not in skip:
                self.commit_files(src / p, {"f": p.encode()})
        return src

    def args(self, **kw):
        return SimpleNamespace(**kw)

    def test_window_manifest_is_a_subset_that_keeps_what_fishtank_needs(self):
        """The slim manifest keeps the required projects and the registered organisation sources."""
        manifest = release.WINDOW_MANIFEST.read_bytes()
        window = ET.fromstring(manifest)
        full = {p.get("path") for p in ET.parse(release.REPO / "manifests/manifest-0.53.0.xml").getroot().findall("project")}
        paths = {p.get("path") for p in window.findall("project")}
        self.assertTrue(paths < full)
        dropped = {"prebuilts/studio/jdk", "external/deqp", "external/adt-infra", "prebuilts/android-emulator-build/archive",
                   "external/mesa3d", "prebuilts/android-emulator-build/mesa", "prebuilts/android-emulator-build/mesa-deps",
                   "tools/emulator", "prebuilts/android-emulator-build/system-images"}
        self.assertEqual(full - paths, dropped)
        for needed in ("prebuilts/android-emulator-build/qt", "prebuilts/android-emulator-build/common",
                       "prebuilts/clang/host/windows-x86", "prebuilts/cmake/windows-x86", "prebuilts/ninja/windows-x86",
                       "external/grpc", "external/webrtc", "device/google/cuttlefish", "hardware/google/aemu"):
            self.assertIn(needed, paths)
        remotes = {r.get("name"): r.get("fetch") for r in window.findall("remote")}
        self.assertEqual(remotes["modavd"], "https://github.com/ModAVD/")
        own = {p.get("path"): p for p in window.findall("project") if p.get("remote") == "modavd"}
        self.assertEqual({path: p.get("name") for path, p in own.items()},
                         {"external/qemu": "ModAVDQemu", "hardware/google/gfxstream": "ModAVDGfxstream",
                          "external/crashpad": "ModAVDCrashpad"})
        raw_lock = release.WINDOW_SOURCE_LOCK.read_text(encoding="utf-8")
        version = json.loads(raw_lock)["release_version"]
        _, records = window_source.read_lock(
            raw_lock, manifest, version, (release.REPO / "patches/BASE.md").read_text(encoding="utf-8"))
        for path, project in own.items():
            with self.subTest(path=path):
                record = records[path]
                revision = project.get("revision")
                if revision == "release/0.53":
                    if version != "0.53.0":
                        self.assertTrue(record.get("reuse", {}).get("no_new_patches"))
                else:
                    self.assertEqual(revision, record["commit"])
                    source_version = record.get("reuse", {}).get("from_release", version)
                    self.assertEqual(project.get("upstream"), "refs/heads/release/" + source_version.rsplit(".", 1)[0])
        # the snapshot template's projects a slim checkout may omit are exactly the dropped ones
        template = {p.get("path") for p in ET.parse(release.MANIFEST_MAS30).getroot().findall("project")}
        self.assertTrue(template - paths <= dropped | (template - full), template - paths)

    def test_snapshot_in_a_slim_checkout_records_what_is_left_out(self):
        root = self.folder()
        template, window = self.manifests(root)
        with mock.patch.object(release, "MANIFEST_MAS30", template), mock.patch.object(release, "WINDOW_MANIFEST", window):
            full = self.checkout(root / "full")
            release.snapshot_data(self.args(build="0.53", emu_src=str(full), snapshot=str(root / "full.json")))
            data = release.load(root / "full.json")
            self.assertNotIn("omitted", data)
            self.assertEqual(len(ET.fromstring(data["manifest_xml"]).findall("project")), 5)
            self.assertEqual({s["dir"] for s in data["series"]}, {"qemu/0.53.0", "gfxstream/0.53.0", "crashpad/0.53.0"})
            slim = self.checkout(root / "slim", skip=("external/deqp",))
            # the classic engine is not built in a slim checkout: the snapshot stops before the build (review P3-4)
            with self.assertRaisesRegex(RuntimeError, "slim checkout without external/deqp"):
                release.snapshot_data(self.args(build="0.53", emu_src=str(slim), snapshot=str(root / "slim.json")))
            self.assertFalse((root / "slim.json").exists())
            # what the window snapshot uses: the projects there with their heads, the missing one reported
            manifest, omitted = release.checkout_manifest(str(slim))
            self.assertEqual(omitted, ["external/deqp"])
            projects = {p.get("path"): p.get("revision") for p in manifest.findall("project")}
            self.assertNotIn("external/deqp", projects)
            self.assertEqual(projects["external/zlib"], release.git(slim / "external/zlib", "rev-parse", "HEAD"))
            # a project the window program needs must be there
            broken = self.checkout(root / "broken", skip=("external/zlib",))
            with self.assertRaisesRegex(RuntimeError, "external/zlib is missing"):
                release.snapshot_data(self.args(build="0.53", emu_src=str(broken), snapshot=str(root / "b.json")))

    def test_window_snapshot_adds_window_groups_on_top_of_the_classic_build(self):
        root = self.folder()
        template, window = self.manifests(root)
        with mock.patch.object(release, "MANIFEST_MAS30", template), mock.patch.object(release, "WINDOW_MANIFEST", window):
            src = self.checkout(root)
            release.snapshot_data(self.args(build="0.53", emu_src=str(src), snapshot=str(root / "base.json")))
            base = release.load(root / "base.json")
            # the window build happens in the slim checkout, with a new fishtank commit on qemu only
            shutil.rmtree(src / "external/deqp", onerror=lambda f, p, e: (os.chmod(p, 0o700), f(p)))
            self.commit_files(src / "external/qemu", {"fishtank.cpp": b"new"})
            head = release.git(src / "external/qemu", "rev-parse", "HEAD")
            common = dict(base_snapshot=str(root / "base.json"), emu_src=str(src), version="0.54.0", compare=None, fishtank=None)
            release.window_snapshot_data(self.args(**common, snapshot=str(root / "before.json")))
            data = release.load(root / "before.json")
            self.assertEqual({k: v for k, v in data.items() if k != "window_build"}, base)
            window_build = data["window_build"]
            self.assertEqual(window_build["version"], "0.54.0")
            self.assertEqual(window_build["omitted"], ["external/deqp"])
            qemu = next(s for s in base["series"] if s["repo"] == "external/qemu")
            self.assertEqual(window_build["series"], [{"repo": "external/qemu", "upstream": qemu["upstream"],
                                                       "base": qemu["base"], "head": head, "dir": "window/qemu/0.54.0"}])
            # recording the built exe, compared with the capture before the build
            exe = root / "fishtank.exe"
            exe.write_bytes(b"MZ new")
            release.window_snapshot_data(self.args(**{**common, "compare": str(root / "before.json"), "fishtank": str(exe)},
                                                   snapshot=str(root / "after.json")))
            after = release.load(root / "after.json")["window_build"]
            self.assertEqual(after["fishtank"], {"file": "fishtank.exe", "size": 6, "sha256": release.sha(exe)})
            # a source change during the build is refused
            self.commit_files(src / "external/qemu", {"fishtank.cpp": b"newer"})
            with self.assertRaisesRegex(ValueError, "sources changed during the build"):
                release.window_snapshot_data(self.args(**{**common, "compare": str(root / "before.json")},
                                                       snapshot=str(root / "x.json")))
            # a head that does not build on the classic one is refused, so is a window version not after the build
            release.git(src / "external/qemu", "checkout", "-q", "--orphan", "other")
            self.commit_files(src / "external/qemu", {"g": b"unrelated"})
            with self.assertRaisesRegex(ValueError, "does not build on the classic"):
                release.window_snapshot_data(self.args(**common, snapshot=str(root / "y.json")))
            with self.assertRaisesRegex(ValueError, "newer than the classic build"):
                release.window_snapshot_data(self.args(**{**common, "version": "0.53.0"}, snapshot=str(root / "z.json")))
            # an SDK whose classic engine was built in a slim checkout cannot be a base
            release.save(root / "slimbase.json", {**base, "omitted": ["external/deqp"]})
            with self.assertRaisesRegex(ValueError, "built in a slim checkout"):
                release.window_snapshot_data(self.args(**{**common, "base_snapshot": str(root / "slimbase.json")},
                                                       snapshot=str(root / "w.json")))

    def window_data(self, root, sha256):
        classic = [{"repo": "external/qemu", "upstream": "platform/external/qemu", "base": "a" * 40, "head": "b" * 40,
                    "dir": "qemu/0.53.0"}]
        manifest = f'<manifest><project path="external/qemu" revision="{"d" * 40}"/></manifest>'
        return {"build": "0.53.0", "series": classic,
                "window_build": {"version": "0.54.0", "manifest_xml": manifest,
                                 "series": [{**classic[0], "head": "d" * 40, "dir": "window/qemu/0.54.0"}],
                                 "fishtank": {"file": "fishtank.exe", "size": 2, "sha256": sha256}}}

    def test_preflight_checks_the_window_build_against_the_sdk(self):
        root = self.folder()
        exe = root / "sdk/emulator/fishtank.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"MZ")
        data = self.window_data(root, release.sha(exe))
        release.check_window_build(data, root / "sdk", "0.54.0")
        release.check_window_build(data, root / "sdk", "0.54.1")   # a later repack of the same window build
        with self.assertRaisesRegex(ValueError, "newer than this package"):
            release.check_window_build(data, root / "sdk", "0.53.9")
        exe.write_bytes(b"MZ other")
        with self.assertRaisesRegex(ValueError, "is not the fishtank.exe"):
            release.check_window_build(data, root / "sdk", "0.54.0")
        exe.write_bytes(b"MZ")
        for change in ({"dir": "window/qemu/0.55.0"}, {"base": "f" * 40}, {"head": "e" * 40}, {"dir": "qemu/0.54.0"}):
            bad = json.loads(json.dumps(data))
            bad["window_build"]["series"][0].update(change)
            with self.assertRaisesRegex(ValueError, "disagrees"):
                release.check_window_build(bad, root / "sdk", "0.54.0")

    def test_preflight_refuses_reusing_an_older_window_sdk(self):
        """Review round 3: a release that reuses a window SDK (built for an earlier version) must ship the fishtank.exe
        the newest released window build shipped (first row of BASE.md's window table); an older -w SDK picked with
        -Sdk is refused. Before any window shipped, and for this release's own window build, nothing is compared."""
        root = self.folder()
        exe = root / "sdk/emulator/fishtank.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"MZ 0.54.0")
        data = self.window_data(root, release.sha(exe))          # built for 0.54.0
        repo = root / "checkout"
        (repo / "patches").mkdir(parents=True)
        base = repo / "patches/BASE.md"
        table = lambda *rows: ("# ModAVD 补丁\n\n" + release.WINDOW_HEADING + "\n\n说明。\n\n| 窗口版本 | qemu | fishtank.exe SHA-256 |\n"
                               "| --- | --- | --- |\n" + "".join(f"| {v} | window/qemu/{v} | `{s}` |\n" for v, s in rows) +
                               "\n## 新一代引擎（`patches/engine/`）\n")
        # no window shipped yet (0.54 is the first): nothing to compare
        base.write_text("# ModAVD 补丁\n\n## 新一代引擎（`patches/engine/`）\n", encoding="utf-8")
        release.check_window_build(data, root / "sdk", "0.54.2", repo)
        # 0.54.1 shipped a newer window: reusing the 0.54.0 one in 0.54.2 is refused
        base.write_text(table(("0.54.1", "9" * 64), ("0.54.0", release.sha(exe))), encoding="utf-8")
        self.assertEqual(release.window_rows(base.read_text(encoding="utf-8"))[0], ["0.54.1", "window/qemu/0.54.1", "9" * 64])
        with self.assertRaisesRegex(ValueError, "newest released one was built for 0.54.1"):
            release.check_window_build(data, root / "sdk", "0.54.2", repo)
        # reusing exactly the newest released one passes
        base.write_text(table(("0.54.0", release.sha(exe))), encoding="utf-8")
        release.check_window_build(data, root / "sdk", "0.54.2", repo)
        # this release's own window build is not a reuse; without a release checkout there is nothing to compare
        base.write_text(table(("0.53.9", "9" * 64)), encoding="utf-8")
        release.check_window_build(data, root / "sdk", "0.54.0", repo)
        release.check_window_build(data, root / "sdk", "0.54.2")

    def test_preflight_refuses_a_classic_sdk_once_a_window_shipped(self):
        """Review P2-1: after a release shipped its own window program, an SDK without window_build (the classic
        sdk-0.53.0, carrying the old fishtank.exe) is refused; before that, or with no release checkout, it passes."""
        root = self.folder()
        base = root / "patches/BASE.md"
        base.parent.mkdir(parents=True)
        base.write_text("# ModAVD 补丁\n\n## 新一代引擎（`patches/engine/`）\n\n说明。\n", encoding="utf-8")
        release.check_window_carried(root)
        release.check_window_carried(None)
        base.write_text("# ModAVD 补丁\n\n" + release.WINDOW_HEADING + "\n\n| 窗口版本 | qemu | fishtank.exe SHA-256 |\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "no window_build"):
            release.check_window_carried(root)
        # preflight reaches the check for an SDK without window_build (it stops there, before the long steps)
        snapshot = root / "snap.json"
        series = [{"repo": r, "dir": r.rsplit("/", 1)[1] + "/0.53.0", "base": "a" * 40, "head": "b" * 40} for r in release.AOSP_REPOS]
        manifest = "<manifest>" + "".join(f'<project path="{r}" revision="{"b" * 40}"/>' for r in release.AOSP_REPOS) + "</manifest>"
        release.save(snapshot, {"build": "0.53.0", "series": series, "manifest_xml": manifest})
        sdk = root / "sdk/emulator"
        sdk.mkdir(parents=True)
        (sdk / "source.properties").write_text("Pkg.BuildId=0.53.0\n", encoding="utf-8")
        changelog = root / "changelog.json"
        release.save(changelog, [{"version": "v0.54.1", "build": "0.53.0", "min_automas": "5.9.0-beta.1",
                                  "changes": {"修复": ["夹具说明"]}}])
        args = SimpleNamespace(output=str(root / "out"), min_free_gb=0, changelog=changelog, snapshot=str(snapshot), build="0.53.0", series=[],
                               version="0.54.1", patch=0, sdk=str(root / "sdk"), repository=str(root))
        (root / "out").mkdir()
        with self.assertRaisesRegex(ValueError, "no window_build"):
            release.preflight(args)

    def test_patch_records_with_a_window_group(self):
        """A window-only build keeps the published classic qemu/0.53.0 (its row says 0.54.0 is the same build), adds
        window/qemu/0.54.0 as a new directory with a note, and writes the window program table; a rerun adds nothing."""
        root = self.folder()
        published = {"repo": "external/qemu", "upstream": "platform/external/qemu", "base": "a" * 40, "head": "b" * 40,
                     "dir": "qemu/0.53.0", "count": 2, "tree": "c" * 40, "platforms": [["windows"], ["all"]]}
        classic = {**published, "trees": [], "authors": [], "path": "patches/qemu/0.53.0"}
        window_series = {**published, "head": "d" * 40, "dir": "window/qemu/0.54.0", "count": 3, "tree": "e" * 40,
                         "platforms": [["windows"], ["all"], ["windows"]], "trees": [], "authors": [],
                         "path": "patches/window/qemu/0.54.0"}
        window = {"version": "0.54.0", "series": [window_series], "fishtank": {"sha256": "9" * 64}}
        base_md = ("# ModAVD 补丁\n\n| 版本 | qemu |\n| --- | --- |\n| 0.53.0（`Pkg.BuildId=0.53.0`） | qemu/0.53.0 |\n\n"
                   "| 目录 | AOSP 仓库 | 基准 | 补丁数 | 平台 | 回放后的树 | 许可证 |\n| --- | --- | --- | --- | --- | --- | --- |\n"
                   f"| `qemu/0.53.0` | `platform/external/qemu` | `{'a' * 40}` | 2 | windows / all | `{'b' * 40}` | GPL-2.0 |\n\n"
                   "- `qemu/0.53.0` 的说明。\n\n## 新一代引擎（`patches/engine/`）\n\n说明。\n")
        number = release.build_number("0.53")
        with mock.patch.object(release, "leading_same", return_value=2):
            records, text, dirs = release.merge_patch_records([classic, window_series], [published], base_md, root, root,
                                                              "0.54.0", number, window=window)
        self.assertEqual(dirs, {"external/qemu": {"dir": "qemu/0.53.0", "new": False},
                                "window:external/qemu": {"dir": "window/qemu/0.54.0", "new": True}})
        self.assertEqual([r["dir"] for r in records], ["window/qemu/0.54.0", "qemu/0.53.0"])
        self.assertIn("| 0.53.0（`Pkg.BuildId=0.53.0`；0.54.0 相同） | qemu/0.53.0 |", text)
        for r in records:
            checks.check_base_row(text, r)
        self.assertIn("- `window/qemu/0.54.0` 的 0001–0002 与 `qemu/0.53.0` 是同一批提交（补丁文件头里的序号不同），"
                      "0003–0003 是窗口程序 0.54.0 新增的：", text)
        self.assertIn("| 窗口版本 | qemu | fishtank.exe SHA-256 |", text)
        self.assertIn("| 0.54.0 | window/qemu/0.54.0 | `" + "9" * 64 + "` |", text)
        self.assertLess(text.index(release.WINDOW_HEADING), text.index(release.NEXT_ENGINE_HEADING))
        self.assertTrue(re.fullmatch(r"(?:engine/|window/)?[a-z0-9_-]+/[a-z0-9][a-z0-9_.-]*", "window/qemu/0.54.0"))
        with mock.patch.object(release, "leading_same", return_value=2):
            records2, text2, dirs2 = release.merge_patch_records([classic, window_series], records, text, root, root,
                                                                 "0.54.0", number, window=window)
        self.assertEqual(text2, text)
        self.assertEqual(records2, records)
        self.assertFalse(dirs2["window:external/qemu"]["new"])
        # the next window build (0.54.1, a patch release) adds its own row above, after the previous window group
        window2 = {"version": "0.54.1", "series": [{**window_series, "head": "f" * 40, "dir": "window/qemu/0.54.1",
                                                    "count": 4, "tree": "1" * 40}], "fishtank": {"sha256": "8" * 64}}
        with mock.patch.object(release, "leading_same", return_value=3):
            records3, text3, _ = release.merge_patch_records([classic, window2["series"][0]], records, text, root, root,
                                                             "0.54.1", number, window=window2)
        self.assertIn("- `window/qemu/0.54.1` 的 0001–0003 与 `window/qemu/0.54.0` 是同一批提交", text3)
        rows = [line for line in text3.split("\n") if line.startswith("| 0.54.")]
        self.assertEqual([line.split("|")[1].strip() for line in rows], ["0.54.1", "0.54.0"])
        # a different fishtank for an already recorded window version is refused
        with self.assertRaisesRegex(ValueError, "the window row for 0.54.0"):
            release.merge_patch_records([classic, window_series], records, text, root, root, "0.54.0", number,
                                        window={**window, "fishtank": {"sha256": "7" * 64}})

    def test_version_rules_from_0_54(self):
        """The new engine's rebuild advances the minor version; a release that only changes the window program,
        the manager or components advances the patch version; -MinorReason stays."""
        self.assertEqual(release.next_version("0.53", "v0.53.2", "0.53.0"), "0.53.3")
        self.assertEqual(release.next_version("0.53", "v0.53.2", "0.53.0", engine_rebuilt=True), "0.54.0")
        self.assertEqual(release.next_version("0.53", "v0.53.2", "0.53.0", minor_reason="理由"), "0.54.0")
        self.assertTrue(release.engine_rebuilt_since("0.54.0", "v0.53.2"))
        self.assertFalse(release.engine_rebuilt_since("0.53.0", "v0.53.2"))
        self.assertFalse(release.engine_rebuilt_since(None, "v0.53.2"))
        prev = {"version": "v0.53.2", "build": "0.53.0"}
        entries = lambda v: [{"version": "v" + v, "build": "0.53.0"}, prev]
        ok = [("0.54.0", "0.54.0"), ("0.53.3", "0.53.0"), ("0.53.3", None)]
        bad = [("0.53.3", "0.53.3"), ("0.54.1", "0.54.1"), ("0.54.0", None), ("0.54.0", "0.53.0"), ("0.53.2", None)]
        for version, engine in ok:
            self.assertEqual(release.emulator_version_problem(version, "0.53.0", entries(version), engine_version=engine), "",
                             (version, engine))
        for version, engine in bad:
            self.assertTrue(release.emulator_version_problem(version, "0.53.0", entries(version), engine_version=engine),
                            (version, engine))
        _, stop = (None, release.emulator_version_problem("0.53.3", "0.53.0", entries("0.53.3"), engine_version="0.54.0"))
        self.assertTrue(stop)
        lines, stop = (None, release.emulator_version_problem("0.54.0", "0.53.0", entries("0.54.0"), engine_version="0.54.0"))
        self.assertFalse(stop, stop)

    def test_next_version_command_reads_the_engine(self):
        root = self.folder()
        repo, log = root / "modavd", root / "changelog.json"
        self.commit_files(repo, {"a": b"1"}, "v0.53.2")
        release.save(log, [{"version": "v0.53.2", "build": "0.53.0"}])
        cmd = [sys.executable, "-I", "-X", "utf8", str(PUBREL / "release_tools.py"), "next-version", "--build", "0.53",
               "--repository", str(repo), "--changelog", str(log)]

        def manifest(version):
            path = root / f"engine-{version}.json"
            release.save(path, {"schema": 2, "artifact": {"marker": {"version": version}}})
            return ["--next-engine-manifest", str(path)]

        run = lambda extra: subprocess.run(cmd + extra, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                           encoding="utf-8")
        for extra, expected in [([], "0.53.3"), (["--engine-rebuilt"], "0.54.0"), (manifest("0.54.0"), "0.54.0"),
                                (manifest("0.53.0"), "0.53.3")]:
            p = run(extra)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, expected), p.stderr)
        p = run(manifest("0.54.1"))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("0.54.0", p.stderr)


class NextSourceClosureChecks(unittest.TestCase):
    """Scoped real verification of a source offer; no engine build or network."""

    def setUp(self):
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.baseline = self.work / "baseline"
        self.src = self.baseline / next_sources.BASELINE_DIR
        self.src.mkdir(parents=True)
        self.out = self.work / "out"
        (self.out / "logs").mkdir(parents=True)
        self.version = "1.0.0"
        self.digest = "a" * 64
        self.base, self.tree = "b" * 40, "c" * 40
        self.engine = {"artifact": {"sha256": self.digest}, "version": self.version, "base_commit": self.base,
                       "series": [{"repo": "third_party/qemu", "base": self.base, "tree": self.tree}]}
        self.firmware = self.out / "release" / release.package_name(self.version) / "sdk/emulator/engine-next/share/qemu"
        self.firmware.mkdir(parents=True)
        (self.firmware / "bios.bin").write_bytes(b"known firmware bytes")
        self.args = SimpleNamespace(output=self.out, baseline=self.baseline)

        def record(p):
            return {"url": "https://example.org/" + p.name, "size": p.stat().st_size, "sha256": release.sha(p)}

        self.record = record
        for name in ("7zip.tar.gz", "x264-aosp-patch.tar", "aosp-build-x264.sh"):
            (self.src / name).write_bytes(b"synthetic source fixture:" + name.encode("ascii"))
        self.x264 = self.src / "x264-src.tar.bz2"
        self.write_x264(148)

        def sri(data):
            import base64
            return "sha256-" + base64.b64encode(hashlib.sha256(data).digest()).decode("ascii")

        payload = {"patches/example.patch": b"patch", "overlay/BUILD.bazel": b"config", "MODULE.bazel": b"resolver"}
        self.seven = {"url": "https://example.org/7zip.tar.gz", "archive": "7zip.tar.gz", "module": "registry.tar.gz",
                      "sri": sri((self.src / "7zip.tar.gz").read_bytes()), "strip_prefix": "7zip-fixture", "patch_strip": 1}
        payload["source.json"] = json.dumps({"url": self.seven["url"], "integrity": self.seven["sri"],
                                             "strip_prefix": "7zip-fixture", "patch_strip": 1,
                                             "patches": {"example.patch": sri(payload["patches/example.patch"])},
                                             "overlay": {"BUILD.bazel": sri(payload["overlay/BUILD.bazel"])}}).encode()
        self.seven["members_sha256"] = {n: hashlib.sha256(b).hexdigest() for n, b in payload.items()}
        self.tar_payload = payload
        self.write_module()
        self.glib_source = self.baseline / "source"
        self.glib_source.mkdir()
        origin = self.glib_source / "glib.tar.xz"
        module = self.glib_source / "glib-registry.tar.xz"
        origin.write_bytes(b"synthetic GLib original")
        glib_version = "2.82.2.bcr.5.aemu"
        glib_module = b"synthetic GLib registry module"
        glib_pin = json.dumps({"url": record(origin)["url"], "integrity": sri(origin.read_bytes())}).encode()
        with tarfile.open(module, "w:xz") as tar:
            for name, body in (("MODULE.bazel", glib_module), ("source.json", glib_pin)):
                entry = tarfile.TarInfo(f"build/bazel/registry/modules/glib/{glib_version}/{name}")
                entry.size = len(body)
                tar.addfile(entry, io.BytesIO(body))
        self.glib_files = (origin, module)
        self.glib_zip = self.work / "published-shared.zip"
        self.write_shared_glib_zip()
        glib = {"version": glib_version, "shared_release": "0.53.0",
                "description": "GLib fixture",
                "module_sha256": hashlib.sha256(glib_module).hexdigest(),
                "registry_source_sha256": hashlib.sha256(glib_pin).hexdigest(),
                "resolved_build_sha256": "3" * 64,
                "archive": dict(record(origin), name=origin.name),
                "module": dict(record(module), name=module.name)}
        self.profile = next_sources.load_lock()["reviewed_build_inputs"]
        self.profile["glib"] = {k: glib[k] for k in next_sources.BUILD_INPUT_SHAPES["glib"]}
        self.profile["sevenzip"].update(module_sha256=self.seven["members_sha256"]["MODULE.bazel"],
                                        registry_source_sha256=self.seven["members_sha256"]["source.json"])
        self.lock = {
            "schema": 1, "platform": "windows-x86_64",
            "firmware": {"bios.bin": record(self.firmware / "bios.bin")},
            "aosp_source_bases": {self.base: {"reference_engine_zip_sha256": self.digest,
                                            "version": self.version}},
            "assets": {p.name: record(p) for p in self.src.iterdir()},
            "supplemental_mirrors": [{"label": "Supplemental source fixture",
                                      "release": "https://example.invalid/optional-release",
                                      "files": ["7zip.tar.gz"]}],
            "reviewed_build_inputs": self.profile,
            "components": {"ffmpeg": {"aosp_commit": self.profile["ffmpeg"]["commit"], "description": "FFmpeg fixture"},
                           "sevenzip": dict(self.seven, description="7-Zip fixture",
                                            upstream_tag=self.profile["sevenzip"]["version"]),
                           "glib": glib,
                           "x264": {"source_origin": "aosp-archive", "api_build": 148, "source_archive": self.x264.name,
                                    "prebuilt_sha256": self.profile["x264"]["prebuilt_sha256"],
                                    "patch_archive": "x264-aosp-patch.tar", "aosp_build_script": "aosp-build-x264.sh",
                                    "snapshot_prefix": "x264-fixture", "archive_revision": "d" * 40,
                                    "build_script_revision": "e" * 40, "description": "x264 API 148 fixture"}},
        }

    def write_shared_glib_zip(self, corrupted=None):
        with zipfile.ZipFile(self.glib_zip, "w") as z:
            for p in self.glib_files:
                data = p.read_bytes()
                if p.name == corrupted:
                    data = bytes([data[0] ^ 1]) + data[1:]
                z.writestr("ModAVD-0.53.0-sources/" + p.name, data)

    def write_x264(self, api):
        body = f"#define X264_BUILD {api}\n".encode("ascii")
        with tarfile.open(self.x264, "w:bz2") as tar:
            member = tarfile.TarInfo("x264-fixture/x264.h")
            member.size = len(body)
            tar.addfile(member, io.BytesIO(body))

    def write_module(self):
        with tarfile.open(self.src / "registry.tar.gz", "w:gz") as tar:
            for name, body in self.tar_payload.items():
                member = tarfile.TarInfo(name)
                member.size = len(body)
                tar.addfile(member, io.BytesIO(body))

    def test_next_source_x264_same_api_passes_without_exact_prebuilt_revision(self):
        with mock.patch.object(next_sources, "load_lock", return_value=self.lock):
            src, _ = release.next_source_inputs(self.baseline, self.engine)
            self.assertEqual(src, self.src)
        with mock.patch.object(release, "preflight") as preflight:
            args = SimpleNamespace()
            release.release_preflight(args)
            self.assertTrue(args.verify_next_source_offer)
            preflight.assert_called_once_with(args)

    def test_next_source_x264_requires_real_matching_archive_and_api(self):
        with mock.patch.object(next_sources, "load_lock", return_value=self.lock):
            original = self.x264.read_bytes()
            self.x264.unlink()
            with self.assertRaisesRegex(ValueError, "missing or changed pinned file"):
                release.next_source_inputs(self.baseline, self.engine)
            # Same byte count, altered digest; still fail before the inner tar/API check.
            self.x264.write_bytes(bytes([original[0] ^ 1]) + original[1:])
            with self.assertRaisesRegex(ValueError, "missing or changed pinned file"):
                release.next_source_inputs(self.baseline, self.engine)
            self.write_x264(149)
            self.lock["assets"][self.x264.name] = self.record(self.x264)
            with self.assertRaisesRegex(ValueError, "snapshot header is not API build 148"):
                release.next_source_inputs(self.baseline, self.engine)

    def test_next_source_rebuilt_engine_checks_base_and_firmware_at_preflight(self):
        stock = self.firmware.joinpath("bios.bin").read_bytes()
        def build_zip(label, firmware):
            path = self.work / f"{label}.zip"
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("emulator/bin/qemu-system-x86_64.exe", label.encode())
                z.writestr("emulator/share/qemu/bios.bin", firmware)
            return path

        old = build_zip("0.53.0", stock)
        new = build_zip("0.54.0", stock)
        self.lock["aosp_source_bases"][self.base] = {
            "reference_engine_zip_sha256": release.sha(old), "version": "0.53.0"
        }
        profile = self.profile
        old_info = dict(self.engine, artifact={"sha256": release.sha(old)}, version="0.53.0")
        new_info = dict(self.engine, artifact={"sha256": release.sha(new)}, version="0.54.0",
                        thirdPartyInputs=profile, series=[{"repo": "third_party/qemu", "tree": "d" * 40}])
        self.assertNotEqual(release.sha(old), release.sha(new))
        # This fixture already exercised archive registration separately. Only
        # the synthetic profile is shared with the real lock here.
        for engine_zip, info in ((old, old_info), (new, new_info)):
            with (mock.patch.object(next_sources, "load_lock", return_value=self.lock),
                  mock.patch.object(next_sources, "check_assets")):
                _, lock = release.next_source_inputs(self.baseline, info)
                next_sources.check_firmware_zip(engine_zip, lock)

        for component, field, value in (
                ("ffmpeg", "commit", "8" * 40),
                ("x264", "prebuilt_sha256", "7" * 64),
                ("x264", "version", "0.149"),
                ("glib", "version", "2.84.0.aemu"),
                ("glib", "registry_source_sha256", "4" * 64),
                ("glib", "resolved_build_sha256", "5" * 64),
                ("sevenzip", "version", "25.00"),
                ("sevenzip", "resolved_tree_sha256", "9" * 64)):
            with self.subTest(component=component, field=field):
                candidate = json.loads(json.dumps(profile))
                candidate[component][field] = value
                with self.assertRaisesRegex(ValueError, "selected third-party inputs changed: " + component):
                    next_sources.check_engine_base(self.lock, dict(new_info, thirdPartyInputs=candidate))

        absent = {key: val for key, val in new_info.items() if key != "thirdPartyInputs"}
        with self.assertRaisesRegex(ValueError, "not the exact registered legacy ZIP"):
            next_sources.check_engine_base(self.lock, absent)
        for malformed in (None, {}, [profile], {"x264": profile["x264"]},
                          {k: v for k, v in profile.items() if k != "glib"},
                          dict(profile, x264={**profile["x264"], "prebuilt_sha256": "x" * 64})):
            # Even the exact pinned ZIP cannot take the legacy path when its
            # manifest contains null, partial, or otherwise malformed IDs.
            with self.subTest(malformed=type(malformed)):
                with self.assertRaisesRegex(ValueError, "malformed or incomplete third-party input"):
                    next_sources.check_engine_base(self.lock, dict(old_info, thirdPartyInputs=malformed))
        changed = build_zip("changed-rom", bytes([stock[0] ^ 1]) + stock[1:])
        with self.assertRaisesRegex(ValueError, "changed firmware bios.bin.*update next-source-lock"):
            next_sources.check_firmware_zip(changed, self.lock)
        with self.assertRaisesRegex(ValueError, "unregistered AOSP Goldfish base.*update next-source-lock"):
            next_sources.check_engine_base(self.lock, dict(self.engine, base_commit="f" * 40))

    def test_x264_and_glib_selected_inputs_are_bound_to_source_records(self):
        accepted = dict(self.engine, thirdPartyInputs=self.profile)
        for field, wrong in (("prebuilt_sha256", "6" * 64), ("version", "0.149")):
            with self.subTest(field=field):
                altered = json.loads(json.dumps(self.lock))
                altered["reviewed_build_inputs"]["x264"][field] = wrong
                claimed = dict(accepted, thirdPartyInputs=altered["reviewed_build_inputs"])
                with self.assertRaisesRegex(ValueError, "x264.*disagrees"):
                    next_sources.check_engine_base(altered, claimed)
        altered = json.loads(json.dumps(self.lock))
        altered["components"]["x264"]["prebuilt_sha256"] = "6" * 64
        with self.assertRaisesRegex(ValueError, "x264.*disagrees"):
            next_sources.check_engine_base(altered, accepted)
        with self.assertRaisesRegex(ValueError, "x264.*disagrees"):
            next_sources.check_engine_base(altered, self.engine)  # legacy cannot skip source pairing
        altered = json.loads(json.dumps(self.lock))
        altered["reviewed_build_inputs"]["glib"]["registry_source_sha256"] = "8" * 64
        with self.assertRaisesRegex(ValueError, "do not match the pinned source registration"):
            next_sources.check_engine_base(altered, dict(accepted, thirdPartyInputs=altered["reviewed_build_inputs"]))

    def test_glib_shared_pair_is_checked_in_both_layouts(self):
        with mock.patch.object(next_sources, "load_lock", return_value=self.lock):
            release.next_source_inputs(self.baseline, self.engine)
            release.next_source_inputs(self.baseline, self.engine, shared_glib_zip=self.glib_zip)
            with self.assertRaisesRegex(ValueError, "needs the v0.53.0 shared source ZIP"):
                release.shared_glib_zip(self.args, True)
            self.write_shared_glib_zip(corrupted=self.glib_files[1].name)
            with self.assertRaisesRegex(ValueError, "changed shared GLib ZIP member"):
                release.next_source_inputs(self.baseline, self.engine, shared_glib_zip=self.glib_zip)
            self.glib_files[0].unlink()
            with self.assertRaisesRegex(ValueError, "missing or changed shared GLib source"):
                release.next_source_inputs(self.baseline, self.engine)

    def test_manifest_dependency_field_is_not_allowed_to_be_ambiguous(self):
        p = self.work / "manifest.json"
        for text in ('{"thirdPartyInputs":null,"thirdPartyInputs":{}}',
                     '{"ThirdPartyInputs":null}',
                     '{"thirdPartyInputs":{"x264":{},"X264":{}}}'):
            p.write_text(text, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate or noncanonical field"):
                release.load_next_build_manifest(p)

    def test_next_source_is_shared_by_dual_and_next_only(self):
        for next_only in (False, True):
            with self.subTest(next_only=next_only):
                release.save(self.out / "snapshot.json", {"version": self.version, "engine_next": self.engine,
                                                          "next_only": next_only})
                dest = self.out / "source"
                if dest.exists():
                    shutil.rmtree(dest)

                self.args.next_shared_sources = self.glib_zip if next_only else None

                def baseline(_args):
                    dest.mkdir()
                    for file in self.glib_files:
                        shutil.copyfile(file, dest / file.name)
                    previous = next_sources.describe(self.lock, dict(self.engine, artifact={"sha256": "z" * 64}))
                    (dest / "SOURCES.txt").write_text("Own source\n" + previous, encoding="utf-8")
                    release.save(self.out / "logs/source-assets.json", [])

                with (mock.patch.object(next_sources, "load_lock", return_value=self.lock),
                      mock.patch.object(release, "sources", side_effect=baseline) as stage):
                    release.release_sources(self.args)
                    stage.assert_called_once()
                    self.assertEqual(release.load(dest / next_sources.LOCK_NAME), self.lock)
                    text = (dest / "SOURCES.txt").read_text(encoding="utf-8")
                    self.assertIn("Own source", text)
                    self.assertNotIn("z" * 64, text)
                    self.assertIn(self.digest, text)
                    self.assertIn("https://example.invalid/optional-release", text)
                    self.assertIn("https://example.org/7zip.tar.gz", text)
                    self.assertEqual({p.name for p in dest.iterdir()}, set(self.lock["assets"]) |
                                     {"SOURCES.txt", next_sources.LOCK_NAME} | {p.name for p in self.glib_files})
                    self.assertIn("exact source artifacts retained from the v0.53.0 shared source offer", text)
                    shared = dest / self.glib_files[0].name
                    shared.write_bytes(b"edited GLib")
                    with self.assertRaisesRegex(ValueError, "missing or changed shared GLib source"):
                        release.bundle(self.args)
                    shutil.copyfile(self.glib_files[0], shared)
                    # Post-stage byte drift must fail before an archive is written.
                    (dest / self.x264.name).write_bytes(b"edited fixture")
                    with self.assertRaisesRegex(ValueError, "missing or changed pinned file"):
                        release.bundle(self.args)
                    self.assertFalse(any(self.out.glob("*-sources.zip")))

    def test_next_source_rejects_unknown_base_bad_source_and_incomplete_roms_before_stage(self):
        def attempt(snapshot_engine, pattern):
            release.save(self.out / "snapshot.json", {"version": self.version, "engine_next": snapshot_engine})
            with (mock.patch.object(next_sources, "load_lock", return_value=self.lock),
                  mock.patch.object(release, "sources") as stage):
                with self.assertRaisesRegex(ValueError, pattern):
                    release.release_sources(self.args)
                stage.assert_not_called()

        attempt(dict(self.engine, base_commit="f" * 40), "unregistered AOSP Goldfish base")
        self.tar_payload["patches/example.patch"] = b"changed"
        self.write_module()
        self.lock["assets"]["registry.tar.gz"] = self.record(self.src / "registry.tar.gz")
        attempt(self.engine, "7-Zip archive or registry module differs")
        self.tar_payload["patches/example.patch"] = b"patch"
        self.write_module()
        self.lock["assets"]["registry.tar.gz"] = self.record(self.src / "registry.tar.gz")
        (self.firmware / "extra.rom").write_bytes(b"unregistered")
        attempt(self.engine, "registered file set")
        (self.firmware / "extra.rom").unlink()
        (self.firmware / "bios.bin").write_bytes(b"edited firmware")
        attempt(self.engine, "shipped firmware does not match.*bios.bin")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("tests", nargs="*", help="Run the named unittest cases instead of the full suite.")
    args = parser.parse_args()
    WORK = args.work
    if WORK.exists():
        parser.error("--work must be a fresh directory")
    unittest.main(argv=[sys.argv[0], *args.tests], verbosity=2)
